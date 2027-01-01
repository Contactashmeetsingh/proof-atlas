# Contract: Lean check (version 2)

The checker answers one question: does Lean accept this proof of this exact
statement? It calls no language model. CX-02 builds it, CL-03 and CX-03 use it.

- `lean_check.schema.json` is the exact shape of requests and responses.
- `lean_check.banned.json` is the text the checker refuses. Load it, don't copy it.
- `lean_check.cases.json` is the test suite: 22 requests with the answer each
  must get.
- `lean_check.commands.lean` prints every token that can start a Lean command.

Version 2 adds the kernel recheck and bans every Lean command. Version 1 could
mark `5 ≤ 3` as `proved` when a dependency used the command `dsimproc`.

## Endpoints

| Call | Answer |
|---|---|
| `POST /check` | 200 with a verdict, for every verdict including `error` and `timeout` |
| `GET /health` | 200 once Lean has loaded Mathlib once, 503 before that |
| `GET /version` | `contract_version`, `lean_version`, `mathlib_rev` |

A failure of the checker is not a verdict on the proof. Send 422 for a request
that breaks the schema or repeats a name, 503 when busy or not ready, and 500 if
Lean crashes, runs out of memory or gives no axiom report, or if the recheck
fails to run. Callers may retry 503 and 500, and must never record them as a
failed proof.

## Verdicts

Apply these in order; the first match wins.

| Status | When |
|---|---|
| `rejected`, reason `banned_text` | The text check below finds something. Lean is not run. |
| `timeout` | Lean and the recheck together ran longer than `timeout_s`. Kill the whole process group. |
| `error` | Lean reported at least one error. |
| `statement_ok` | Statement mode, no errors. |
| `rejected`, reason `axiom_not_allowed` | The proof uses an axiom other than `propext`, `Classical.choice`, `Quot.sound`. |
| `rejected`, reason `kernel_recheck` | The recheck below found a problem. |
| `proved` | Everything else. |

A proof that hits Lean's own heartbeat limit is an `error`. Time spent waiting
for a free slot does not count towards `timeout_s`.

## The file the checker writes

`statement` and `proof_body` arrive without extra indentation. The checker writes
everything else. For a proof with one dependency:

```lean
import Mathlib
set_option autoImplicit false
def atlas_statement : Prop :=
  (
    <statement>
  )
theorem <dependency name> :
  (
    <dependency statement>
  ) := by
  <dependency proof body>
theorem <name> :
  (
    <statement>
  ) := by
  <proof body>
theorem atlas_guard : atlas_statement := <name>
#print axioms atlas_guard
```

Dependencies keep the order they arrive in, ancestors first. In statement mode
there are no dependencies, the proof body is `sorry`, and the last two lines are
left out.

- **`autoImplicit false`**: otherwise Lean turns a mistyped name into a new
  variable, and `n + 0 = n` passes with no `n` defined.
- **`atlas_statement` comes first**, before any proof text. Lean then fixes its
  meaning while nothing can have changed the notation. `atlas_guard` makes Lean
  confirm that the theorem proves that same meaning.
- **Axiom report**: read only the message at the position of the last line. A
  tactic can print a line that looks like the report.

## Text check

Applied to every name, statement and proof body, dependencies included. Comments
are not exempt, because stripping them correctly is its own source of bugs.

`lean_check.banned.json` has three lists:

- `anywhere`: banned wherever the characters appear.
- `words`: banned as a word, by the rule below.
- `names_and_statements`: also banned in names and statements, but not in proofs.

`words` holds every word that can start a command in the pinned Lean and Mathlib,
plus `extern`, `run_tac` and `by_elab`. To keep it complete, `make test-lean`
must run `lean_check.commands.lean` and fail if the text check lets any printed
token through. The exceptions are `?`, `$`, `/--` and `/-!`: a search, a
placeholder and two kinds of comment, none of which can define anything. After a
Mathlib upgrade, this test names the words to add.

A word counts unless an ASCII letter or `_` comes right before it, or an ASCII
letter, digit or `_` right after it:
`(?<![A-Za-z_])(?:axiom|unsafe|...)(?![A-Za-z0-9_])`. Don't use `\b`. Lean reads
`1notation` as the number 1 and then the command `notation`, and does the same
after `⁻¹`, but `\b` sees one word. That gap got `5 ≤ 3` marked `proved`. Hex
numbers are banned because they can end in a letter.

This bans some honest proofs, such as ones using `open Real in`, `h.prefix` or
`set_option maxHeartbeats`. The detail names the banned text, so the prover can
try again without it.

## Kernel recheck

A tactic or a command can run code that adds a theorem without the kernel
checking it. The axiom report does not show this. So before answering `proved`,
check the compiled file again with `leanchecker`, which is part of the toolchain.

1. Give each request its own temporary directory `D` and write `D/Check.lean`.
2. Run `lake env lean --json --root=D -o D/Check.olean D/Check.lean`.
3. If the verdict would be `proved`, run `leanchecker Check` with `D` added to the
   `LEAN_PATH` that `lake env` sets.

Exit code 0 means `proved`. A non-zero exit with stderr that starts with
`leanchecker found a problem in` means `kernel_recheck`, with the first 4,000
characters of stderr as the detail. Anything else is a 500, because `leanchecker` also exits with 1 when it
can't find the file.

The text check stops `forged_theorem` first, so also test the recheck on its own:
build that case's file without the text check and expect `kernel_recheck`.

## Messages

Each message has a `part` (`statement`, `proof_body`, `dependency` or `checker`),
and `line` and `col` count within that part as the caller sent it. Lines start at
1 and columns at 0, as in Lean. `dependency` names the lemma when `part` is
`dependency`. A message outside all sent text is `checker`. Send at most 50
messages, errors first, each cut to 4,000 characters.

## Running it

Loading Mathlib takes about 5 to 10 seconds once it is in memory, and took over
45 seconds on a cold start. Right after an image build it has taken more than 180.
Load it once before reporting healthy. If that load fails or runs out of time, try
again or exit so the container restarts; never stay up and not ready for good.
Three checks at a time peaked at 2.5 GB before the recheck was added. The recheck
adds about 3 seconds to a proof, or 7 with three checks running. The container has
no network, runs as a non-root user and has a memory limit.

Cache keys must include `contract_version`, `lean_version` and `mathlib_rev`.

## What this does not promise

- `proved` means the Lean statement is true. Whether it says the same as the
  English lemma is the statement check's job (CL-04).
- The recheck confirms that each theorem follows from its own Lean statement. It
  can't see that a command changed what the guard means, so the text check still
  matters. Proofs here come from our own prover. To accept them from strangers,
  compare the compiled theorem outside the file.
