"""Structured-output schemas for Andy's research pipeline."""

from __future__ import annotations

from typing import Dict


STRING_ARRAY: Dict[str, object] = {"type": "array", "items": {"type": "string"}}


REFERENCE_PAPER_ANALYSIS_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "source_id": {"type": "string", "minLength": 1},
        "source_name": {"type": "string", "minLength": 1},
        "title": {"type": "string", "minLength": 1},
        "summary": {"type": "string", "minLength": 1},
        "main_results": STRING_ARRAY,
        "methods": STRING_ARRAY,
        "assumptions": STRING_ARRAY,
        "limitations": STRING_ARRAY,
        "open_directions": STRING_ARRAY,
        "relation_to_main": {"type": "string"},
        "size_bytes": {"type": "integer"},
        "content_type": {"type": "string"},
        "character_count": {"type": "integer"},
    },
    "required": [
        "source_id",
        "source_name",
        "title",
        "summary",
        "main_results",
        "methods",
        "assumptions",
        "limitations",
        "open_directions",
        "relation_to_main",
        "size_bytes",
        "content_type",
        "character_count",
    ],
}


LITERATURE_RELATION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "from_source_id": {"type": "string", "minLength": 1},
        "to_source_id": {"type": "string", "minLength": 1},
        "relation_type": {"type": "string", "minLength": 1},
        "explanation": {"type": "string", "minLength": 1},
        "evidence": STRING_ARRAY,
    },
    "required": [
        "from_source_id",
        "to_source_id",
        "relation_type",
        "explanation",
        "evidence",
    ],
}


RELATED_LITERATURE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "source_id": {"type": "string", "minLength": 1},
        "title": {"type": "string", "minLength": 1},
        "url": {"type": "string"},
        "summary": {"type": "string", "minLength": 1},
        "relation_to_corpus": {"type": "string", "minLength": 1},
        "difference": {"type": "string", "minLength": 1},
        "caveat": {"type": "string"},
    },
    "required": [
        "source_id",
        "title",
        "url",
        "summary",
        "relation_to_corpus",
        "difference",
        "caveat",
    ],
}


LITERATURE_SYNTHESIS_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "overview": {"type": "string", "minLength": 1},
        "common_themes": STRING_ARRAY,
        "differences": STRING_ARRAY,
        "complementary_connections": STRING_ARRAY,
        "research_gaps": STRING_ARRAY,
        "candidate_directions": STRING_ARRAY,
        "relations": {
            "type": "array",
            "items": LITERATURE_RELATION_SCHEMA,
        },
        "related_literature": {
            "type": "array",
            "items": RELATED_LITERATURE_SCHEMA,
        },
    },
    "required": [
        "overview",
        "common_themes",
        "differences",
        "complementary_connections",
        "research_gaps",
        "candidate_directions",
        "relations",
        "related_literature",
    ],
}


INPUT_ANALYSIS_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "problem": {"type": "string", "minLength": 1},
        "source_summary": {"type": "string"},
        "domain": {"type": "string"},
        "keywords": {
            "type": "array",
            "maxItems": 8,
            "items": {"type": "string"},
        },
        "assumptions": STRING_ARRAY,
    },
    "required": [
        "problem",
        "source_summary",
        "domain",
        "keywords",
        "assumptions",
    ],
}


SOURCE_PAGE_RANGE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "start_page": {"type": "integer", "minimum": 1},
        "end_page": {"type": "integer", "minimum": 1},
        "reason": {"type": "string"},
    },
    "required": ["start_page", "end_page", "reason"],
}


SUPPLIED_ANSWER_LOCATOR_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "answer_present": {"type": "boolean"},
        "answer_kind": {
            "type": "string",
            "enum": ["proof", "worked_solution", "final_answer_only", "none"],
        },
        "main_result": {"type": "boolean"},
        "theorem_page": {"type": "integer", "minimum": 0},
        "answer_start_page": {"type": "integer", "minimum": 0},
        "answer_end_page": {"type": "integer", "minimum": 0},
        "start_anchor": {"type": "string"},
        "end_anchor": {"type": "string"},
        "supporting_page_ranges": {
            "type": "array",
            "maxItems": 8,
            "items": SOURCE_PAGE_RANGE_SCHEMA,
        },
        "has_continuation": {"type": "boolean"},
        "complete": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "explanation": {"type": "string"},
        "incompleteness_reason": {"type": "string"},
    },
    "required": [
        "answer_present",
        "answer_kind",
        "main_result",
        "theorem_page",
        "answer_start_page",
        "answer_end_page",
        "start_anchor",
        "end_anchor",
        "supporting_page_ranges",
        "has_continuation",
        "complete",
        "confidence",
        "explanation",
        "incompleteness_reason",
    ],
}


ANSWER_COMPLETENESS_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "complete": {"type": "boolean"},
        "contains_statement": {"type": "boolean"},
        "contains_assumptions": {"type": "boolean"},
        "contains_full_proof": {"type": "boolean"},
        "missing_before": {"type": "boolean"},
        "missing_after": {"type": "boolean"},
        "suggested_start_page": {"type": "integer", "minimum": 0},
        "suggested_end_page": {"type": "integer", "minimum": 0},
        "suggested_start_anchor": {"type": "string"},
        "suggested_end_anchor": {"type": "string"},
        "additional_supporting_page_ranges": {
            "type": "array",
            "maxItems": 8,
            "items": SOURCE_PAGE_RANGE_SCHEMA,
        },
        "reason": {"type": "string", "minLength": 1},
    },
    "required": [
        "complete",
        "contains_statement",
        "contains_assumptions",
        "contains_full_proof",
        "missing_before",
        "missing_after",
        "suggested_start_page",
        "suggested_end_page",
        "suggested_start_anchor",
        "suggested_end_anchor",
        "additional_supporting_page_ranges",
        "reason",
    ],
}


ANSWER_TRANSLATION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "chunk_id": {"type": "string", "minLength": 1},
        "translated_text": {"type": "string", "minLength": 1},
        "coverage_complete": {"type": "boolean"},
        "formulas_preserved": {"type": "boolean"},
        "omissions": STRING_ARRAY,
    },
    "required": [
        "chunk_id",
        "translated_text",
        "coverage_complete",
        "formulas_preserved",
        "omissions",
    ],
}


SOLUTION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "claim": {"type": "string", "minLength": 1},
        "answer": {"type": "string", "minLength": 1},
        "proof": {"type": "string", "minLength": 1},
        "methods": STRING_ARRAY,
        "sources_used": STRING_ARRAY,
        "limitations": STRING_ARRAY,
    },
    "required": ["claim", "answer", "proof", "methods", "sources_used", "limitations"],
}


LITERATURE_LINK_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "source_id": {"type": "string", "minLength": 1},
        "source_title": {"type": "string", "minLength": 1},
        "relation_type": {"type": "string", "minLength": 1},
        "basis": {"type": "string", "minLength": 1},
        "modification": {"type": "string", "minLength": 1},
        "caveat": {"type": "string"},
    },
    "required": [
        "source_id",
        "source_title",
        "relation_type",
        "basis",
        "modification",
        "caveat",
    ],
}


CANDIDATE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "candidate_id": {"type": "string", "minLength": 1},
        "question": {"type": "string", "minLength": 1},
        "motivation": {"type": "string"},
        "relation_to_input": {"type": "string"},
        "plausible_methods": STRING_ARRAY,
        "novelty_claim": {"type": "string"},
        "literature_links": {
            "type": "array",
            "items": LITERATURE_LINK_SCHEMA,
        },
        "closest_prior_work": {"type": "string"},
        "literature_caveats": STRING_ARRAY,
    },
    "required": [
        "candidate_id",
        "question",
        "motivation",
        "relation_to_input",
        "plausible_methods",
        "novelty_claim",
    ],
}


CANDIDATE_SET_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "candidates": {
            "type": "array",
            "minItems": 1,
            "maxItems": 1,
            "items": CANDIDATE_SCHEMA,
        }
    },
    "required": ["candidates"],
}


QUESTION_SCORE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "importance": {"type": "number"},
        "importance_reason": {"type": "string"},
        "originality": {"type": "number"},
        "originality_reason": {"type": "string"},
        "feasibility": {"type": "number"},
        "feasibility_reason": {"type": "string"},
        "coherence": {"type": "number"},
        "coherence_reason": {"type": "string"},
        "score_contract_version": {
            "type": "string",
            "enum": ["v1", "v2-literature"],
        },
        "literature_grounding": {"type": "number"},
        # This diagnostic is intentionally allowed to be empty under the v1
        # contract, where no reference corpus exists and literature grounding
        # is not an active scoring dimension.  Active v2 semantics are enforced
        # after decoding in the pipeline instead of making a v1 placeholder a
        # schema-level execution failure.
        "literature_grounding_reason": {"type": "string"},
        "has_specific_literature_basis": {"type": "boolean"},
        "literature_evidence": STRING_ARRAY,
        "is_existing_rewrite": {"type": "boolean"},
        "is_simple_patchwork": {"type": "boolean"},
        "has_feasible_method": {"type": "boolean"},
        "has_single_research_objective": {"type": "boolean"},
        "independent_answer_directives": STRING_ARRAY,
        "rationale": {"type": "string"},
        "feasible_methods": STRING_ARRAY,
        "evidence": STRING_ARRAY,
        "required_refinements": STRING_ARRAY,
        "modification_instructions": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
    },
    "required": [
        "importance",
        "importance_reason",
        "originality",
        "originality_reason",
        "feasibility",
        "feasibility_reason",
        "coherence",
        "coherence_reason",
        "is_existing_rewrite",
        "is_simple_patchwork",
        "has_feasible_method",
        "has_single_research_objective",
        "independent_answer_directives",
        "rationale",
        "feasible_methods",
        "evidence",
        "required_refinements",
        "modification_instructions",
    ],
}


PROOF_ATTEMPT_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["solved", "partial", "failed"]},
        "final_answer": {"type": "string"},
        "proof": {"type": "string"},
        "methods": STRING_ARRAY,
        "key_lemmas": STRING_ARRAY,
        "failure_reasons": STRING_ARRAY,
        "difficulties": STRING_ARRAY,
    },
    "required": [
        "status",
        "final_answer",
        "proof",
        "methods",
        "key_lemmas",
        "failure_reasons",
        "difficulties",
    ],
}


PROOF_ROUTE_SKETCH_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "route_id": {"type": "string", "minLength": 1, "maxLength": 120},
        "title": {"type": "string", "minLength": 1, "maxLength": 300},
        "method_outline": {
            "type": "string",
            "minLength": 1,
            "maxLength": 1_200,
        },
        "key_lemmas": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {"type": "string", "minLength": 1, "maxLength": 500},
        },
        "risks": {
            "type": "array",
            "minItems": 1,
            "maxItems": 6,
            "items": {"type": "string", "minLength": 1, "maxLength": 500},
        },
        "feasibility_score": {
            "type": "number",
            "minimum": 0,
            "maximum": 10,
        },
        "feasibility_reason": {
            "type": "string",
            "minLength": 1,
            "maxLength": 800,
        },
    },
    "required": [
        "route_id",
        "title",
        "method_outline",
        "key_lemmas",
        "risks",
        "feasibility_score",
        "feasibility_reason",
    ],
}


PROOF_ROUTE_EXPLORATION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "routes": {
            "type": "array",
            "minItems": 2,
            "maxItems": 4,
            "items": PROOF_ROUTE_SKETCH_SCHEMA,
        },
    },
    "required": ["routes"],
}


SIMPLIFIED_QUESTION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "question": {"type": "string", "minLength": 1},
        "relationship_to_previous": {"type": "string", "minLength": 1},
        "why_easier": {"type": "string", "minLength": 1},
        "retained_significance": {"type": "string", "minLength": 1},
        "plausible_methods": STRING_ARRAY,
        "literature_links": {
            "type": "array",
            "items": LITERATURE_LINK_SCHEMA,
        },
        "closest_prior_work": {"type": "string"},
        "literature_caveats": STRING_ARRAY,
    },
    "required": [
        "question",
        "relationship_to_previous",
        "why_easier",
        "retained_significance",
        "plausible_methods",
    ],
}


VERIFICATION_CERTIFICATE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "certificate_id": {"type": "string", "minLength": 1},
        "target_id": {"type": "string", "minLength": 1},
        "target_type": {
            "type": "string",
            "enum": ["node", "assembly"],
        },
        "scope": {"type": "string", "minLength": 1},
        "status": {
            "type": "string",
            "enum": [
                "pending",
                "running",
                "passed",
                "failed",
                "inconclusive",
                "invalidated",
                "error",
            ],
        },
        "passed": {"type": "boolean"},
        "verdict": {"type": "string"},
        "interface_hash": {"type": "string"},
        "proof_hash": {"type": "string"},
        "context_hash": {"type": "string"},
        "dependency_hashes": {
            "type": "object",
            "additionalProperties": True,
        },
        "problem_version": {"type": "string"},
        "source_manifest_hash": {"type": "string"},
        "research_instructions_hash": {"type": "string"},
        "live_guidance_version": {"type": "integer", "minimum": 0},
        "dimensions": {
            "type": "object",
            "additionalProperties": True,
        },
        "errors": STRING_ARRAY,
        "repair_targets": STRING_ARRAY,
        "verifier": {"type": "string"},
        "verifier_model": {"type": "string"},
        "reasoning_effort": {"type": "string"},
        "prompt_version": {"type": "string"},
        "verified_at": {"type": "string"},
        "schema_version": {"type": "string", "minLength": 1},
    },
    "required": [
        "certificate_id",
        "target_id",
        "target_type",
        "scope",
        "status",
        "passed",
        "verdict",
        "interface_hash",
        "proof_hash",
        "context_hash",
        "dependency_hashes",
        "problem_version",
        "source_manifest_hash",
        "research_instructions_hash",
        "live_guidance_version",
        "dimensions",
        "errors",
        "repair_targets",
        "verifier",
        "verifier_model",
        "reasoning_effort",
        "prompt_version",
        "verified_at",
        "schema_version",
    ],
}


PROOF_PLANNING_NODE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "node_id": {"type": "string", "minLength": 1, "maxLength": 160},
        "statement": {
            "type": "string",
            "minLength": 1,
            "maxLength": 2_000,
        },
        "node_type": {
            "type": "string",
            "enum": [
                "assumption",
                "definition",
                "lemma",
                "computation",
                "reduction",
                "bridge",
                "case",
                "target",
            ],
        },
        "depends_on": {
            "type": "array",
            "maxItems": 11,
            "items": {"type": "string", "minLength": 1},
        },
        "method": {"type": "string", "maxLength": 800},
        "rationale": {"type": "string", "maxLength": 800},
        "assumptions": {
            "type": "array",
            "maxItems": 12,
            "items": {"type": "string", "maxLength": 500},
        },
        "acceptance_criteria": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {
                "type": "string",
                "minLength": 1,
                "maxLength": 500,
            },
        },
        "verification_dimensions": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": {
                "type": "string",
                "enum": ["assumption", "computation", "logic"],
            },
        },
        "required": {"type": "boolean"},
    },
    "required": [
        "node_id",
        "statement",
        "node_type",
        "depends_on",
        "method",
        "rationale",
        "assumptions",
        "acceptance_criteria",
        "verification_dimensions",
        "required",
    ],
}


PROOF_BRANCH_PLAN_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "branch_id": {"type": "string", "minLength": 1, "maxLength": 160},
        "source_route_id": {"type": "string", "maxLength": 120},
        "title": {"type": "string", "minLength": 1, "maxLength": 300},
        "approach": {
            "type": "string",
            "minLength": 1,
            "maxLength": 800,
        },
        "rationale": {
            "type": "string",
            "minLength": 1,
            "maxLength": 800,
        },
        "node_ids": {
            "type": "array",
            "minItems": 1,
            "maxItems": 12,
            "items": {"type": "string", "minLength": 1},
        },
        "target_node_id": {"type": "string", "minLength": 1},
    },
    "required": [
        "branch_id",
        "source_route_id",
        "title",
        "approach",
        "rationale",
        "node_ids",
        "target_node_id",
    ],
}


PROOF_PLANNING_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "plan_id": {"type": "string", "minLength": 1},
        "question_id": {"type": "string", "minLength": 1},
        # The pipeline replaces this field with the immutable research
        # question before graph validation.  A generous compatibility limit
        # keeps older planners that echo a long theorem readable; the current
        # prompt asks for a short placeholder to avoid wasting output tokens.
        "question": {"type": "string", "minLength": 1, "maxLength": 50_000},
        "schema_version": {
            "type": "string",
            "enum": ["proof-graph-v1"],
        },
        "nodes": {
            "type": "array",
            "minItems": 1,
            "maxItems": 12,
            "items": PROOF_PLANNING_NODE_SCHEMA,
        },
        "branches": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": PROOF_BRANCH_PLAN_SCHEMA,
        },
        "assumptions": {
            "type": "array",
            "maxItems": 16,
            "items": {"type": "string", "maxLength": 500},
        },
        "planning_notes": {
            "type": "array",
            "maxItems": 8,
            "items": {"type": "string", "maxLength": 600},
        },
    },
    "required": [
        "plan_id",
        "question_id",
        "question",
        "schema_version",
        "nodes",
        "branches",
        "assumptions",
        "planning_notes",
    ],
}


PROOF_NODE_REVISION_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "revision_id": {"type": "string", "minLength": 1},
        "node_id": {"type": "string", "minLength": 1},
        "revision_index": {"type": "integer", "minimum": 0},
        "created_at": {"type": "string"},
        "status": {
            "type": "string",
            "enum": [
                "draft",
                "proving",
                "proved",
                "partial",
                "failed",
                "verified",
                "invalidated",
            ],
        },
        "proof": {"type": "string"},
        "methods": STRING_ARRAY,
        "feedback": {"type": "string"},
        "failure_reasons": STRING_ARRAY,
        "difficulties": STRING_ARRAY,
        "source_refs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": True,
            },
        },
        "interface_hash": {"type": "string"},
        "proof_hash": {"type": "string"},
        "verification_certificate": {
            "type": ["object", "null"],
            "properties": VERIFICATION_CERTIFICATE_SCHEMA["properties"],
            "required": VERIFICATION_CERTIFICATE_SCHEMA["required"],
            "additionalProperties": False,
        },
        "invalidated_by": STRING_ARRAY,
    },
    "required": [
        "revision_id",
        "node_id",
        "revision_index",
        "status",
        "proof",
        "methods",
        "failure_reasons",
        "difficulties",
    ],
}


PROOF_NODE_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        **dict(PROOF_PLANNING_NODE_SCHEMA["properties"]),
        "status": {
            "type": "string",
            "enum": [
                "pending",
                "running",
                "verified",
                "skipped",
                "planned",
                "ready",
                "proving",
                "locally_verified",
                "blocked",
                "failed",
                "invalidated",
                "assembled",
            ],
        },
        "current_revision_id": {"type": "string"},
        "is_frozen": {"type": "boolean"},
        "revisions": {
            "type": "array",
            "items": PROOF_NODE_REVISION_SCHEMA,
        },
        "invalidated_by": STRING_ARRAY,
    },
    "required": [
        *list(PROOF_PLANNING_NODE_SCHEMA["required"]),
        "status",
        "current_revision_id",
        "is_frozen",
        "revisions",
        "invalidated_by",
    ],
}


PROOF_ASSEMBLY_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "plan_id": {"type": "string", "minLength": 1},
        "branch_id": {"type": "string", "minLength": 1},
        "target_node_id": {"type": "string", "minLength": 1},
        "status": {
            "type": "string",
            "enum": ["assembled", "partial", "failed"],
        },
        "node_revision_ids": {
            "type": "array",
            "minItems": 1,
            "maxItems": 12,
            "items": {"type": "string", "minLength": 1},
        },
        "final_answer": {"type": "string"},
        "proof": {"type": "string"},
        "methods": STRING_ARRAY,
        "unresolved_node_ids": STRING_ARRAY,
        "new_claims": STRING_ARRAY,
        "interface_hash": {"type": "string"},
        "proof_hash": {"type": "string"},
    },
    "required": [
        "plan_id",
        "branch_id",
        "target_node_id",
        "status",
        "node_revision_ids",
        "final_answer",
        "proof",
        "methods",
        "unresolved_node_ids",
        "new_claims",
        "interface_hash",
        "proof_hash",
    ],
}


# Stable aliases for callers that use shorter contract names.
PROOF_PLAN_SCHEMA = PROOF_PLANNING_SCHEMA
PROOF_NODE_EXECUTION_SCHEMA = PROOF_NODE_REVISION_SCHEMA


PROOF_NODE_INTERFACE_REPAIR_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {
            "type": "string",
            "enum": ["revised", "unresolved"],
        },
        "statement": {"type": "string", "minLength": 1},
        "assumptions": STRING_ARRAY,
        "acceptance_criteria": STRING_ARRAY,
        "method": {"type": "string", "minLength": 1},
        "rationale": {"type": "string", "minLength": 1},
        "relationship_to_original": {"type": "string", "minLength": 1},
        "question_impact": {"type": "string", "minLength": 1},
    },
    "required": [
        "status",
        "statement",
        "assumptions",
        "acceptance_criteria",
        "method",
        "rationale",
        "relationship_to_original",
        "question_impact",
    ],
}
