"""Shared research-question scoring contract for every Andy workflow."""

from __future__ import annotations

from typing import Dict, List, Optional


SCORE_CONTRACT_V1 = "v1"
SCORE_CONTRACT_V2_LITERATURE = "v2-literature"

SCORE_DIMENSIONS_BY_CONTRACT = {
    SCORE_CONTRACT_V1: (
        "importance",
        "originality",
        "feasibility",
        "coherence",
    ),
    SCORE_CONTRACT_V2_LITERATURE: (
        "importance",
        "originality",
        "feasibility",
        "coherence",
        "literature_grounding",
    ),
}
SCORE_WEIGHTS_BY_CONTRACT: Dict[str, Dict[str, float]] = {
    SCORE_CONTRACT_V1: {
        "importance": 0.30,
        "originality": 0.30,
        "feasibility": 0.25,
        "coherence": 0.15,
    },
    SCORE_CONTRACT_V2_LITERATURE: {
        "importance": 0.25,
        "originality": 0.25,
        "feasibility": 0.20,
        "coherence": 0.15,
        "literature_grounding": 0.15,
    },
}
# Backwards-compatible aliases used by the existing pipeline and legacy workflow.
SCORE_DIMENSIONS = SCORE_DIMENSIONS_BY_CONTRACT[SCORE_CONTRACT_V1]
SCORE_WEIGHTS = SCORE_WEIGHTS_BY_CONTRACT[SCORE_CONTRACT_V1]
SCORE_THRESHOLD = 7.0
MIN_DIMENSION_SCORE = 5.5

# Target difficulty changes the research-value gate for the *generated* question,
# not the correctness standard.  Every accepted target still receives the same
# complete assumption/computation/logic verification after it is proved.
QUESTION_DIFFICULTY_GATE_POLICY: Dict[str, Dict[str, float]] = {
    "simple": {"score_threshold": 6.0, "min_dimension_score": 4.5},
    "standard": {"score_threshold": 7.0, "min_dimension_score": 5.5},
    "research": {"score_threshold": 7.5, "min_dimension_score": 6.0},
}


def normalize_score(value: object, *, legacy_fraction: bool = False) -> float:
    """Normalize one dimension to Andy's public 0-10 scale."""
    text = str(value or "").strip()
    percent = text.endswith("%")
    if percent:
        text = text[:-1].strip()
    try:
        number = float(text or 0.0)
    except (TypeError, ValueError):
        number = 0.0
    if percent:
        number = number / 10.0
    elif legacy_fraction and 0.0 <= number <= 1.0:
        number *= 10.0
    return max(0.0, min(number, 10.0))


def resolve_score_contract(
    scores: Optional[Dict[str, object]] = None,
    *,
    contract_version: Optional[str] = None,
) -> str:
    """Resolve an explicit contract or infer v2 from a literature score field."""
    source = dict(scores or {})
    requested = str(
        contract_version or source.get("score_contract_version") or ""
    ).strip().casefold()
    aliases = {
        "v1": SCORE_CONTRACT_V1,
        "legacy": SCORE_CONTRACT_V1,
        "v2": SCORE_CONTRACT_V2_LITERATURE,
        "literature": SCORE_CONTRACT_V2_LITERATURE,
        "v2-literature": SCORE_CONTRACT_V2_LITERATURE,
    }
    if requested:
        if requested not in aliases:
            raise ValueError("Unknown Andy score contract: %s" % requested)
        return aliases[requested]
    if "literature_grounding" in source and source.get("literature_grounding") is not None:
        return SCORE_CONTRACT_V2_LITERATURE
    return SCORE_CONTRACT_V1


def weighted_total(
    scores: Dict[str, object],
    *,
    contract_version: Optional[str] = None,
) -> float:
    """Calculate the versioned canonical weighted score."""
    version = resolve_score_contract(scores, contract_version=contract_version)
    weights = SCORE_WEIGHTS_BY_CONTRACT[version]
    return round(
        sum(
            normalize_score(scores.get(dimension)) * weight
            for dimension, weight in weights.items()
        ),
        2,
    )


def gate_failures(
    scores: Dict[str, object],
    *,
    is_existing_rewrite: bool,
    is_simple_patchwork: bool,
    has_feasible_method: bool,
    contract_version: Optional[str] = None,
    requires_literature_basis: bool = False,
    has_specific_literature_basis: Optional[bool] = None,
    target_question_difficulty: str = "standard",
    has_single_research_objective: bool = True,
) -> List[str]:
    """Apply Andy's deterministic research-value hard gates."""
    version = resolve_score_contract(scores, contract_version=contract_version)
    dimensions = SCORE_DIMENSIONS_BY_CONTRACT[version]
    normalized = {
        dimension: normalize_score(scores.get(dimension))
        for dimension in dimensions
    }
    total = weighted_total(normalized, contract_version=version)
    policy = QUESTION_DIFFICULTY_GATE_POLICY.get(
        str(target_question_difficulty or "").strip().lower(),
        QUESTION_DIFFICULTY_GATE_POLICY["standard"],
    )
    score_threshold = float(policy["score_threshold"])
    min_dimension_score = float(policy["min_dimension_score"])
    failures: List[str] = []
    if total < score_threshold:
        failures.append("总分低于 %.1f/10。" % score_threshold)
    if min(normalized.values()) < min_dimension_score:
        failures.append(
            "至少一个评分维度低于 %.1f/10。" % min_dimension_score
        )
    if is_existing_rewrite:
        failures.append("该问题被判定为已有问题的改写。")
    if is_simple_patchwork:
        failures.append("该问题被判定为缺少内在机制的简单拼凑。")
    if not has_feasible_method:
        failures.append("没有可立即执行的具体研究方法。")
    if not has_single_research_objective:
        failures.append(
            "问题包含多个并列小问；必须改写为一个可用单一结论回答的核心目标。"
        )
    specific_basis = (
        bool(scores.get("has_specific_literature_basis"))
        if has_specific_literature_basis is None
        else bool(has_specific_literature_basis)
    )
    if (
        version == SCORE_CONTRACT_V2_LITERATURE
        and requires_literature_basis
        and not specific_basis
    ):
        failures.append("要求具体文献依据，但候选没有可核验的有效来源。")
    return failures


__all__ = [
    "MIN_DIMENSION_SCORE",
    "QUESTION_DIFFICULTY_GATE_POLICY",
    "SCORE_CONTRACT_V1",
    "SCORE_CONTRACT_V2_LITERATURE",
    "SCORE_DIMENSIONS",
    "SCORE_DIMENSIONS_BY_CONTRACT",
    "SCORE_THRESHOLD",
    "SCORE_WEIGHTS",
    "SCORE_WEIGHTS_BY_CONTRACT",
    "gate_failures",
    "normalize_score",
    "resolve_score_contract",
    "weighted_total",
]
