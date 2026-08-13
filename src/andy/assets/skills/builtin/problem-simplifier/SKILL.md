---
name: problem-simplifier
description: Turn a genuinely blocked, disproved, or currently infeasible research problem into a strictly easier but still meaningful child problem. Use only after preserving the parent statement, attempted methods, exact failure reason, and useful partial results; then re-assess and solve the child as a distinct problem.
---

# Problem Simplifier

## Workflow

1. Freeze the parent problem and assign it an explicit `unresolved` or `disproved` status.
2. Record:
   - attempted methods;
   - useful partial results;
   - the earliest decisive blocker;
   - why correction did not close the proof.
3. Identify the smallest meaningful change that removes or isolates that blocker.
4. Produce child candidates by changing one axis at a time:
   - restrict the object class or parameter range;
   - add a natural, independently motivated hypothesis;
   - weaken the conclusion while preserving its mathematical content;
   - prove a special, finite-dimensional, or extremal case;
   - replace an exact classification with a useful upper or lower bound.
5. Reject a child that is tautological, already settled, disconnected from the parent, or made easy by deleting the phenomenon of interest.
6. Select the closest nontrivial child and state:
   - its complete formal statement;
   - the exact delta from the parent;
   - the blocker it removes;
   - the significance it retains;
   - a credible proof or computation route.
7. Give the child a new problem identifier and explicit parent link.
8. Send the child through `$quality-assessor` before solving it.

## Output Contract

Return:

1. parent problem and status;
2. failure certificate;
3. simplification candidates;
4. selected child statement;
5. parent-child delta;
6. retained significance;
7. credible method;
8. quality-gate handoff.

Never claim that solving the child solves the parent. Preserve both in the final research report.
