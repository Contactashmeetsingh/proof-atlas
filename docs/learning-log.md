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
