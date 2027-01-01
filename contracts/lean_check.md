# Contract: Lean check (version 1)

The checker answers one question: does Lean accept this proof of this exact
statement? It calls no language model. CX-02 builds it, CL-03 and CX-03 use it.

- `lean_check.schema.json` is the exact shape of requests and responses.
- `lean_check.cases.json` is the test suite: 21 requests with the answer each
  must get. All of them were run on Lean 4.37.1.

## Endpoints

| Call | Answer |
|---|---|
| `POST /check` | 200 with a verdict, for every verdict including `error` and `timeout` |
| `GET /health` | 200 once Lean has loaded Mathlib once, 503 before that |
| `GET /version` | `contract_version`, `lean_version`, `mathlib_rev` |

A failure of the checker is not a verdict on the proof. Send 422 for a request
that breaks the schema or repeats a name, 503 when busy or not ready, and 500 if
Lean crashes, runs out of memory or gives no axiom report. Callers may retry 503
and 500, and must never record them as a failed proof.

## Verdicts

Apply these in order; the first match wins.

| Status | When |
|---|---|
| `rejected`, reason `banned_text` | The text check below finds something. Lean is not run. |
| `timeout` | Lean ran longer than `timeout_s`. Kill the whole process group. |
| `error` | Lean reported at least one error. |
| `statement_ok` | Statement mode, no errors. |
| `rejected`, reason `axiom_not_allowed` | The proof uses an axiom other than `propext`, `Classical.choice`, `Quot.sound`. |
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
left out. Run the file with `lake env lean --json`.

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

- **Anywhere in the text:** `sorry`, `admit`, `native_decide`, `skipKernelTC`,
  `implemented_by`, `atlas_`, `#`, `@[`, `0x`, `0X`.
- **As a word, by the rule below:** `axiom unsafe extern opaque theorem lemma def abbrev
  example instance structure class inductive coinductive mutual notation notation3
  infix infixl infixr prefix postfix syntax macro macro_rules elab elab_rules
  simproc declare_syntax_cat namespace section end open export universe variable
  include omit attribute set_option local scoped private protected noncomputable
  partial initialize import deriving run_tac run_cmd run_elab run_meta by_elab`.
- **In names and statements only:** `:=`, `--`, `/-`, `-/`.

A word counts unless an ASCII letter or `_` comes right before it, or an ASCII
letter, digit or `_` right after it:
`(?<![A-Za-z_])(?:axiom|unsafe|...)(?![A-Za-z0-9_])`. Don't use `\b`. Lean reads
`1notation` as the number 1 and then the command `notation`, and does the same
after `⁻¹`, but `\b` sees one word. That gap got `5 ≤ 3` marked `proved`. Hex
numbers are banned because they can end in a letter.

This bans some honest proofs, such as ones using `open Real in`, `h.prefix` or
`set_option maxHeartbeats`. The detail names the banned text, so the prover can
try again without it.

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
Three checks at a time peaked at 2.5 GB. The container has no network, runs as a non-root user
and has a memory limit.

Cache keys must include `contract_version`, `lean_version` and `mathlib_rev`.

## What this does not promise

- `proved` means the Lean statement is true. Whether it says the same as the
  English lemma is the statement check's job (CL-04).
- The guard and the axiom report are a second layer, not a full one. They stop a
  proof that changes the statement or adds an axiom. A command that gets past the
  text check can also redefine the guard. Proofs here come from our own prover. To
  accept them from strangers, compare the compiled theorem outside the file.
