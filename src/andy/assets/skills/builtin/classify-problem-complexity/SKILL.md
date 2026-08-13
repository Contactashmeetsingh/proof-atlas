---
name: classify-problem-complexity
description: Conservatively classify Andy's original mathematical problem as simple, standard, or research level before selecting an execution budget. Use when routing an initial problem, deciding whether the light solution path is safe, explaining why research context blocks that path, or auditing a saved complexity profile.
---

# Classify Problem Complexity

## Version

Use specification version `1.0.0`.

## Workflow

1. Classify only the original user problem. Do not let later instructions about generating, generalizing, or classifying a new research question inflate the original problem's level.
2. Read the original problem, uploaded source text, supplied answer, reference-paper count, and any instruction that explicitly changes how the original problem must be solved.
3. Prefer the safer level when evidence is incomplete or conflicting.
4. Return the structured profile in the output contract below. Treat Andy's deterministic classifier as the routing authority; do not add a model call merely to apply this skill.

## Classification Rules

- Choose `simple` only for a short, self-contained elementary target with a finite, directly checkable solution, such as routine simplification, roots, derivatives, monotonicity, elementary integration, or a low-degree explicit polynomial.
- Choose `standard` when the problem is closed and answerable but does not satisfy every light-path condition, or when confidence in `simple` is insufficient.
- Choose `research` when research context or open-ended mathematical work is intrinsic to the original problem.

Treat any of the following as a hard blocker for `simple`:

- uploaded source material or one or more reference papers;
- a long supplied proof that requires substantive verification;
- an open problem, state-of-the-art request, broad generalization, classification, necessary-and-sufficient-condition task, or broad quantified theorem;
- an explicit instruction to search or cite literature while solving the original problem;
- a long or ambiguous statement whose elementary classification is not reliable.

Do not treat a style instruction, output-language request, or a request to generate a research question only after solving the original problem as a hard blocker.

## Safety Invariants

- Use the level only to select an execution budget; never present it as a correctness judgment.
- Never weaken Andy's final assumption, computation, and logic verification gate.
- Escalate a light-path answer to the standard path when its complete verification fails or classification confidence becomes insufficient.
- Treat API, timeout, parsing, and infrastructure failures as execution failures, not evidence that the mathematics is difficult or false.

## Output Contract

Return:

- `level`: exactly `simple`, `standard`, or `research`;
- `confidence`: a number from `0` to `1`;
- `reasons`: concise, user-readable reasons supporting the selected level;
- `blockers`: concrete conditions that prevent the light path;
- `light_path_eligible`: `true` only when `level` is `simple` and no blocker remains.

Also preserve the classifier version and this skill's slug/version in the saved complexity profile for auditability.
