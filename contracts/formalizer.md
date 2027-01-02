# Contract: formalizer (version 1)

The formalizer turns a lemma written in ordinary language into Lean, and then
proves it. A model writes the Lean and the checker ([lean_check.md](lean_check.md))
judges it. It is a Python library, `atlas/formalizer`. CX-03 builds it and the
adapter inside Andy (CL-03) uses it.

```
 lemma ──▶ formalize_statement ──▶ [statement check, CL-04] ──▶ prove ──▶ proved
              ▲        │                                       ▲     │
              └─ Lean ─┘                                       └ Lean┘
                errors                                         errors
```

There are two functions, so that the statement is fixed before anyone tries to
prove it. `prove` takes the statement as given and can never change it.

## Interface

```python
@dataclass(frozen=True)
class Lemma:
    name: str                          # made by the caller as `node_<number>`, see below
    text: str                          # the claim, in English or Chinese
    assumptions: tuple[str, ...] = ()
    context: str = ""                  # the problem and the definitions it uses

@dataclass(frozen=True)
class ProvedLemma:
    name: str
    text: str
    statement: str                     # Lean
    proof_body: str                    # Lean

def formalize_statement(lemma: Lemma, *, llm: LLM, checker: Checker,
                        max_attempts: int = 3) -> StatementResult: ...

def prove(lemma: Lemma, statement: str, *, informal_proof: str,
          dependencies: Sequence[ProvedLemma], llm: LLM, checker: Checker,
          max_attempts: int = 4) -> ProofResult: ...
```

- `name` is unique in the proof and never taken from a model's text. A name like
  `admits_zero` contains a banned word, and `add_comm` already exists in Mathlib.
- `dependencies` holds every ancestor, earliest first, as the checker needs them.
  The caller passes only lemmas proved under the current contract, Lean and
  Mathlib versions, because the model can't repair an older one.
- `LLM` is defined in [llm.md](llm.md).
- `Checker` has `check(request) -> dict` and `version() -> dict`. Each tries once
  and raises `CheckerError(status)`, where `status` is the HTTP code, or `None` if
  it can't be reached. The formalizer does the retrying. The real one is
  `SocketChecker(path)`, for the service's Unix socket.
- Both functions also take `max_output_tokens: int = 32000` and `timeout_s: int =
  60`. The time covers the dependencies too, so the caller raises it when there
  are many, up to the checker's limit of 300.

## Results

| Field | `StatementResult` | `ProofResult` |
|---|---|---|
| `status` | `formalized`, `unformalized` | `proved`, `failed` |
| the Lean text | `statement`, or `None` | `proof_body`, or `None` |
| `axioms` | | the list from the checker, or `None` |
| `reason` | why it did not succeed, or `None` | the same |
| `attempts` | list of `Attempt` | the same |
| `versions` | see below | the same |

`versions` has `prompt_version` (such as `formalizer/v1-proof`), `model` (from
`llm.model`), and `contract_version`, `lean_version` and `mathlib_rev` as
`checker.version()` gives them. The prompt versions are also the constants
`STATEMENT_PROMPT_VERSION` and `PROOF_PROMPT_VERSION`, so a caller can build a
cache key before calling. Results and attempts have `to_dict()`, which returns
plain JSON.

`status` is `proved` only if the checker answered `proved` for exactly the
`statement` passed in and the `proof_body` returned.

An `Attempt` has `number` (from 1), `messages` (as sent), `completion`, `lean`
(the extracted text or `None`), `outcome`, `check` (the checker's full answer or
`None`) and `feedback` (the text the next attempt sees, or `None` after success).

## Before the first model call

These steps are free, and catch faults that the model could never fix:

1. Raise `ValueError` if the names, statement, dependencies or `timeout_s` break
   the checker's schema, or if a name repeats.
2. Call `checker.version()`.
3. Check the lemma's name in `statement` mode, with the given statement in `prove`
   and with `True` in `formalize_statement`. Any answer but `statement_ok` raises
   `FormalizerStopped`.

## One attempt

1. Build the messages and call the model.
2. Read the reply. The Lean text is the content of the only code block marked
   `lean`, without blank lines at either end. Keep its indentation.
3. Send it to the checker, in `statement` or `proof` mode.
4. On `statement_ok` or `proved`, return. Otherwise write the feedback and go on
   to the next attempt.

The first match wins:

| `outcome` | When | Next |
|---|---|---|
| `gave_up` | `finish_reason` is `stop`, there is no `lean` block and a line starts with `CANNOT:`. The rest of that line is the `reason`. | return `unformalized` or `failed` |
| `bad_reply` | `finish_reason` is not `stop`, there is not exactly one `lean` block, or its text is empty or over 20,000 characters. The checker is not called. | next attempt |
| `statement_ok`, `proved` | the checker said so | return |
| `error`, `rejected`, `timeout` | the checker said so | next attempt |

After `max_attempts`, return `unformalized` or `failed`, with the last feedback as
the `reason`.

## Messages

A prompt file has three parts, each after a line of its own: `<!-- system -->`,
`<!-- task -->` and `<!-- retry -->`.

- First attempt: system, then task as the user.
- Later attempts: the same two, then the previous reply's text as the assistant,
  then retry as the user. Only the last failure is sent, so the cost of an
  attempt doesn't grow. If that reply was empty, send `(no answer)` in its place.

Fill in each `{{placeholder}}` in one pass, so that text from a lemma is never
treated as a placeholder. A placeholder in the prompt file that has no value is
an error.

| Placeholder | Value |
|---|---|
| `{{lemma}}`, `{{context}}`, `{{informal_proof}}` | the text, or `(none)` if blank |
| `{{assumptions}}` | one `- ` line each, or `(none)` |
| `{{statement}}` | the Lean statement |
| `{{dependencies}}` | for each: `theorem <name> : <statement>`, then its text as a `--` comment on every line; blank line between; or `(none)`. Proofs are left out. |
| `{{feedback}}` | below |

## Feedback

| Outcome | Text |
|---|---|
| `error` | The first 5 messages with severity `error`, each as `line L, column C: <text>`, or `<text>` alone when `part` is `checker`. Cut each text to 2,000 characters. |
| `rejected`, `banned_text` | ``The text `<detail>` is not allowed.`` |
| `rejected`, `axiom_not_allowed` | ``The proof depends on the axiom `<detail>`, which is not allowed.`` |
| `rejected`, `kernel_recheck` | `The kernel refused the compiled proof: <first 2,000 characters>` |
| `timeout` | `Lean did not finish within <timeout_s> seconds.` |
| `bad_reply` | One sentence naming the problem. |

## When there is no answer

A broken tool is not a failed proof. In these cases raise `FormalizerStopped`,
with the original error as its cause, and never return `failed` or `unformalized`.
It carries the `attempts` so far, including the unfinished one with `outcome`
`None`, so that no paid reply is lost.

- any `LLMError`, including a spent budget
- the checker answers 503 or gives no answer, tried every 5 seconds until 10
  minutes have passed since the first try of that request. Time spent inside the
  calls counts, so a checker that hangs can't hold a run for hours.
- the checker answers 500 twice for the same request
- the checker answers 422, which means a bug on our side
- a 200 answer to `check` breaks the response schema in `lean_check.schema.json`.
  The raw answer is kept in the attempt's `check`. Before the first attempt there
  is nothing to keep, so `attempts` is empty.
- any other `Exception` once the first model call has started. Every completion
  that `llm.complete` returned is kept. Ctrl-C is not caught.
- an error has `part` `dependency`, because the model can't fix an earlier lemma

## What this does not promise

- `formalized` means the statement is valid Lean. It may still say something
  different from the lemma. CL-04 checks that.
- `failed` means no proof was found within the attempts. The lemma may be true.
