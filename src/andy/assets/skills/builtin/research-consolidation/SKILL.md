---
name: research-consolidation
description: Consolidate an Andy project into a paper-oriented report. Use after source-answer checking, source-problem solving, generated-problem attempts, verification, or simplification to preserve every problem, verified result, failed route, blocker, and parent-child relation without overstating unresolved work.
allowed-tools: query_memory search_knowledge read_runtime_file verify_overall
metadata:
  title: Research Consolidation
  category: builtin
  tags: research,reporting,continuation
---

# Research Consolidation

## Workflow

1. Retrieve the source input, research log, problem lineage, solve attempts, failed paths, and verification records.
2. Separate user-supplied content from Andy-generated work.
3. Reconcile conflicting statuses using the strongest available evidence.
4. Preserve every Andy-generated problem, even when a later simplified child was solved.
5. Check that every claimed final result has verification evidence.
6. Write the report in the structure below.

## Report Structure

### 1. Source Input

- State the original problem and whether an answer was supplied.
- If an answer was supplied, give the verification verdict and decisive evidence. Do not reproduce the supplied answer unless needed to explain an error.
- If no answer was supplied, include the original problem and Andy's verified answer or proof.

### 2. Research-Problem Lineage

Provide a chronological table with:

- problem identifier;
- formal statement;
- parent or source;
- quality-gate decision;
- final status;
- reason for simplification or stopping.

### 3. Per-Problem Disposition

For each Andy-generated problem:

- restate the final version of that problem;
- give the verified final answer/proof when solved;
- otherwise say explicitly that no valid final answer was obtained;
- preserve the attempted methods, useful partial results, exact blocker, and remaining difficulty;
- identify any simplified child without implying that the child solves the parent.

### 4. Research Contribution

- State the strongest verified theorem, construction, counterexample, or bound.
- Explain its relation to known work and any novelty uncertainty.
- Identify what is paper-ready and what still needs literature or proof work.

### 5. Unresolved Frontier

- List harder unresolved parents, why they remain difficult, and the next credible method.

## Integrity Rules

- Never turn a plausible blueprint into a proof.
- Never omit a failed parent because a child problem succeeded.
- Never describe an unverified answer as final.
- Use `inconclusive` when evidence is insufficient.

## Output Contract

Return one self-contained report that a researcher can audit without reading the raw transcript. Keep statements, evidence, status, and lineage explicit.
