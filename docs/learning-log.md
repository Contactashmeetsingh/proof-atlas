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

## CX-01: containers, Lean and CI (merged 2026-12-31)

- **Built:** Andy and Lean each run in a container with one `make` command, and
  GitHub runs the linter and tests on every pull request.
- **Key idea:** test the thing you ship. On your Mac, tests import straight from
  the source folder. A container installs a built package, which can be missing
  files the source folder has.
- **Gotcha:** the first version left every future service out of the built
  package, and all 12 tests passed. The new tests build the package and look
  inside it.
- **Look at:** `atlas/tests/test_package.py:21` (builds the package the way a
  container would, then checks what is in it)
- **Check yourself:** `ci` is green on a pull request that changes
  `Dockerfile.lean`. Do you know that the Lean image still builds?

  <details><summary>Answer</summary>

  No. `ci` only runs the linter and the Python tests. Until CX-06 adds a Lean
  job, someone has to run `make lean-hello`.
  </details>

## CL-02: the rules for checking a proof (merged 2027-01-01)

- **Built:** the contract for the Lean checker: what goes in, what comes out, and
  22 test cases with the answer each one must get.
- **Key idea:** "Lean accepts it" is not enough. The person or model writing the
  proof can also try to change the question. So the checker writes the requested
  statement down first, lets the proof fill in only the part after `by`, and then
  makes Lean confirm that the two still match.
- **Gotcha:** my banned list was wrong twice. First `1notation` hid a command
  behind a number, then `dsimproc` was missing from the list. Each time, `5 ≤ 3`
  came back as `proved`. Now a test asks Lean for every command and fails if the
  list misses one that could define something.
- **Look at:** `contracts/lean_check.md:84` (the text check and the kernel
  recheck, about 45 lines)
- **Check yourself:** a proof passes the recheck. Name one thing that could still
  be wrong.

  <details><summary>Answer</summary>

  The Lean statement may not say what the English lemma says. The recheck only
  confirms that the proof fits the Lean statement. CL-04 checks the meaning.
  </details>

## CX-02: the Lean checker service (merged 2027-01-01)

- **Built:** a service with no network access that takes a statement and a proof,
  runs Lean, and answers with a verdict. It checks a proof a second time before
  calling it `proved`.
- **Key idea:** "the proof is wrong" and "the checker broke" are different
  answers. A wrong proof gets a verdict. A crash gets an HTTP error, so nobody
  records a good proof as failed because a machine ran out of memory.
- **Gotcha:** loading Mathlib once took longer than the three-minute limit. The
  loading thread died, and the service stayed up but never became ready. It now
  tries again.
- **Look at:** `atlas/lean_checker/runner.py:55` (compile, judge, then recheck
  a proof that looks good, all within one time limit)
- **Check yourself:** the service answers 503. Should Andy mark the lemma as
  failed?

  <details><summary>Answer</summary>

  No. 503 means busy or not ready yet, so wait and ask again. Only a 200 answer
  says anything about the proof.
  </details>

## YOU-03: three first Lean proofs (merged 2027-01-01)

- **Built:** three small proofs and one that must fail, added to the checker's
  tests.
- **Key idea:** a tactic works on the goal exactly as it stands. `positivity`
  proves `0 ≤ x ^ 2`, but not "for every real x, `0 ≤ x ^ 2`". `intro x` picks an
  arbitrary x and turns the second goal into the first.
- **Gotcha:** the right tactic can still fail. Lean answered "not a positivity
  goal" because the `∀` was still there, not because the math was wrong.
- **Look at:** `contracts/lean_check.cases.json:71` (the four cases)
- **Check yourself:** after `intro x`, why can't `ring` prove `0 ≤ x ^ 2`?

  <details><summary>Answer</summary>

  `ring` proves that two sides are equal. This goal is an inequality, so there
  is nothing for it to expand and compare.
  </details>
