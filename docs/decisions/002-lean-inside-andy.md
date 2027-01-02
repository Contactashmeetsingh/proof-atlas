# ADR-002: Where Lean plugs into Andy

Status: accepted when its pull request is merged (2027-01)

`P:` means `src/andy/research/pipeline.py`.

## Context

Andy grades with a language model in nine places. One of them grades a single
lemma (`P:4557`). The other eight grade prose for a whole problem, and Lean has
nothing to check there. [architecture.md](../architecture.md) lists what makes
the swap risky: Andy's fallback path can overrule Lean, lemmas frozen by one
grader are reused under another, and certificates can name the wrong grader.

## Decision

**1. Swap the lemma grader only.** The pipeline gets one new optional argument,
`node_verifier`. If it is set, `_verify_proof_node_revision` (`P:4520`) calls it
with the plan, the node and the revision. If it gives no verdict, the method goes
on to `_verify` as upstream does. The eight prose checks stay with the LLM. Lean
results never enter Andy's verification cache, whose key does not say who graded.

**2. One switch.** `ANDY_VERIFIER` is `llm` or `lean`. Anything else stops the
program. Only `factory.py` reads it. With `llm`, `node_verifier` is `None`, Atlas
is never imported, and every path is the upstream one. The default stays `llm`
until CL-03 is done.

**3. What a lemma goes through.** The adapter is `src/andy/research/lean_verifier.py`.

```
 an ancestor is not proved in Lean ──▶ blocked ──────▶ LLM grades it, label "LLM-only"
 formalize_statement ─ unformalized ─────────────────▶ LLM grades it, label "LLM-only"
         │ formalized (kept while text, assumptions and identity stay the same)
         ▼
       prove ── proved ──▶ Andy freezes the lemma
         └───── failed ──▶ Andy repairs it, with Lean's message as the advice
```

| Lean status | What Andy gets |
|---|---|
| `proved` | `completed`, `passed: true`, all three dimensions true |
| `failed` | `completed`, `passed: false`, logic false, and the `reason` in the top-level `repair_targets` |
| `unformalized`, `blocked` | no verdict, so the LLM grades it. `unformalized` is kept as long as a statement would be, because asking again sends the same request. |
| none, because `FormalizerStopped` was raised | `status: error`. Andy stops and keeps the written proof. In `lean` mode the run is saved as `failed`, not `completed` (`P:8576`), so the web app's Retry can continue it. |

`blocked` here means that Lean did not check the lemma. Andy may still continue
with the LLM's grade, but nothing may show such a lemma as proved in Lean.

**4. Every result says who graded it.** `revision.cache["lean"]` holds the Lean
status, statement, proof, versions and an `identity`: a hash of the model, prompt
versions, contract, Lean and Mathlib versions. Andy already saves `cache` with
the run. The certificate's `verifier` is `lean|<identity>`, or
`llm-only|<provider>|<model>` after a fallback. Then the cache also keeps the
grader's `verification_handoffs`, because Andy may have swapped models, and each
dimension's `summary` starts with `LLM-only, not checked by Lean`. Andy's web page
and full report already show that text.

**5. Saved lemmas are reused only under the same identity.** When a `lean` run
resumes, every frozen lemma with another `identity`, or none, is unfrozen once
before the plan continues. The restore check (`P:5459`) requires it too. Checking
only the lemmas a run reaches would leave old LLM passes marked as verified.

**6. Lean's answer cannot be overruled.** In `lean` mode:
- The legacy executor is off. All routes to it pass through
  `_attempt_question_with_stage_agent` or the code below it in `_attempt_question`.
  Both return a failed question.
- The final check always uses the original question. Upstream uses the target
  lemma's rewritten statement, so a weaker claim could pass as the question.
- A Lean proof is kept while the statement, ancestors and identity stay the same,
  so repairing the prose costs no formalizer calls.
- If Andy's writer calls its prose partial, Andy repairs it as usual. If the last
  version is still partial but Lean proved the lemma, the lemma is frozen, and
  its statement is not rewritten.
- The short PDF prints the assembled proof, which was graded, and not the prose of
  each lemma, which was not.

**7. Spending.** `lean` mode needs `ANDY_LEAN_TOKEN_BUDGET`, an output token limit
for the whole run, and stops at startup without it or if it is too small for one
call (32,000). `andy solve` has no `--live`
flag and always calls paid models, so choosing `lean` and setting a budget is the
owner's permission. `contracts/llm.md` names this one exception.

## Options considered

| Option | Why not |
|---|---|
| Pass our function as Andy's existing `verifier` | It would also receive the eight prose checks, and it gets the lemma's ancestors only as text inside a prompt. |
| Treat `unformalized` as a failed lemma | Andy would rewrite lemmas that are correct but hard to express in Lean. |
| Stop the run at the first `blocked` lemma | One lemma that Lean can't express would end every run. |
| Keep the legacy executor and label its result | It grades one long text. A question whose lemmas Lean refused could still end as verified. |

## Consequences

- `proved` means the lemma's Lean statement is true. It does not mean that Andy's
  written argument is right, because the formalizer may find another proof.
- The final answer is still graded by an LLM. A report must not call the whole
  question proved in Lean.
- More questions will end as failed than upstream.
- One stubborn lemma can use up to 30 model calls: 2 versions of the statement,
  each with 3 attempts to formalize and 3 proofs of up to 4 attempts. Each other
  branch that shares it can add 24. The budget is the real limit.
- Andy's own "verified" badge and count do not separate the two graders. Atlas
  must read `cache["lean"]`.
- Lemmas in a branch that Andy never tried stay `pending`. The Phase 2 check
  applies to the branch that ran.
- Andy's container needs the Atlas package and the checker's socket (CX-03).
- Merges from upstream may conflict where we edit `pipeline.py`, about ten places.
