---
name: proof-corrector
description: Repair a mathematical answer or proof after verifier feedback, a counterexample, or a discovered gap. Use when Andy must determine whether the original statement can still be proved, make a local correction, or record a fatal obstruction before simplifying the problem.
allowed-tools: query_memory search_knowledge verify_overall verify_correctness_assumption verify_correctness_computation verify_correctness_logic
metadata:
  title: Proof Corrector
  category: builtin
  tags: research,proof,repair
---

# Proof Corrector

## Workflow

1. Freeze the original statement and current proof version.
2. Restate each verifier finding or counterexample precisely.
3. Classify each issue:
   - expository: the argument is valid but omitted detail;
   - local: one lemma, calculation, or hypothesis application can be repaired;
   - structural: the proof architecture must change;
   - fatal: the statement is false or the required missing claim is unsupported.
4. Repair issues in severity order.
5. For every repair, state what changed and why it resolves the cited issue without introducing a new assumption.
6. Recheck dependent steps and rerun the relevant targeted verifier.
7. Run `verify_overall` on the complete corrected proof before marking it solved.

## Failure Routing

- If the statement is false, preserve the counterexample and mark it `disproved`.
- If the statement may be true but no repair closes the gap, preserve the attempted repairs and mark it `unresolved`.
- Do not smuggle a weaker conclusion or stronger hypothesis into the same problem identifier.
- When a changed statement is appropriate, record the original blocker and invoke `$problem-simplifier` to create a new child problem.

## Output Contract

Return the original defect list, classification, repaired proof fragments, dependency impact, remaining gaps, verification result, and one final status: `verified`, `disproved`, or `unresolved`.
