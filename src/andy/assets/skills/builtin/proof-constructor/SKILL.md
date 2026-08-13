---
name: proof-constructor
description: Build a complete, independently checkable proof from established lemmas and solve steps. Use when Andy must turn partial mathematical progress into an actual proof or expose the precise gaps that prevent a proof from being complete.
allowed-tools: query_memory search_knowledge verify_overall verify_correctness_assumption verify_correctness_computation verify_correctness_logic
metadata:
  title: Proof Constructor
  category: builtin
  tags: research,proof,integration
---

# Proof Constructor

## Workflow

1. State the theorem with all hypotheses, domains, quantifiers, and notation.
2. Retrieve accepted lemmas, counterexample checks, computations, and verifier evidence.
3. Build a dependency graph and reject circular or unsupported dependencies.
4. For every lemma used:
   - give its exact statement;
   - provide a proof or a precise applicable citation;
   - verify that its hypotheses hold at the point of use.
5. Write the proof in dependency order with explicit transitions.
6. Audit boundary cases, degenerate cases, equality conditions, and hidden regularity assumptions.
7. List every unresolved gap. Never bridge one with phrases such as “clearly” or “standard” without support.
8. Run targeted verification when one dimension is risky, then run `verify_overall` on the complete standalone claim and proof.

## Status Rules

- Mark the result `verified` only after the final verification passes.
- Mark it `partial` if any required lemma or transition remains open.
- Mark it `disproved` if a valid counterexample defeats the statement.
- Route repairable gaps to `$proof-corrector`.
- Route an unrepaired blocker to failure recording and `$problem-simplifier`; do not weaken the theorem silently inside the proof.

## Output Contract

Return:

1. formal theorem statement;
2. dependency list;
3. complete proof draft;
4. unresolved-gap list;
5. verification evidence and final status.

The proof must be readable without hidden conversation context.
