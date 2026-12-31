# Learning log

One short lesson per merged task.

## CL-00: repository and identity guardrails (merged 2026-12-30)

- **Built:** a public fork where local hooks and a GitHub check reject any commit
  that isn't the owner's.
- **Key idea:** a rule only counts if something enforces it. The hooks give fast
  feedback on your machine, and the GitHub check covers the case where someone
  skips the hooks.
- **Gotcha:** the GitHub check runs the script from the pull request itself, so a
  PR that edits `.githooks/` could weaken its own check. Read changes to those
  files with extra care.
- **Look at:** `.githooks/check-commits:15` (the loop that inspects each commit)
- **Check yourself:** you clone the repo on a new laptop and commit with the wrong
  email. Which of the three checks catches it?

  <details><summary>Answer</summary>

  Only the GitHub check. Git doesn't turn on a repo's hooks in a fresh clone; you
  have to run `git config core.hooksPath .githooks` first.
  </details>

## CL-01: map of Andy and repo setup (merged 2026-12-30)

- **Built:** a checked map of how Andy solves, grades and caches, the first
  decision record (ADR-001), and the guide for the baseline run.
- **Key idea:** a *seam* is a place where you can swap one part without touching
  the rest. Andy's grader is passed in as an argument and called in one place, so
  Lean can take over there while the 9,600-line pipeline stays as it is.
- **Gotcha:** fallbacks can hide failures. With no grader key, Andy let the
  solver's model grade its own proof and still reported "passed". A crash would
  have been safer, because you would have noticed it.
- **Look at:** `src/andy/research/pipeline.py:2674` (the one call to the grader,
  and what happens to its answer in the next 25 lines)
- **Check yourself:** Lean rejects every lemma of a question, yet the run ends as
  verified. How could that happen if we only swapped the lemma grader?

  <details><summary>Answer</summary>

  When every lemma route fails, Andy falls back to an older path that writes one
  long proof and grades it whole. If an LLM still grades that path, it can
  overrule Lean. ADR-002 has to close this.
  </details>
