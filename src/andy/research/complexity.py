"""Deterministic, explainable routing for original-problem effort.

The profile only selects an execution budget.  It never weakens the
verification gate: every successful light-path answer still receives the same
three-dimensional final verification as the standard path.
"""

from __future__ import annotations

import re
from typing import Dict, Sequence


COMPLEXITY_CLASSIFIER_SKILL_SLUG = "classify-problem-complexity"
COMPLEXITY_CLASSIFIER_SKILL_VERSION = "1.0.0"
COMPLEXITY_CLASSIFIER_VERSION = "deterministic-v2"


_RESEARCH_MARKERS: Sequence[str] = (
    "开放问题",
    "尚未解决",
    "研究现状",
    "文献",
    "论文",
    "最新",
    "推广",
    "一般化",
    "充要条件",
    "分类",
    "构造反例",
    "open problem",
    "state of the art",
    "literature",
    "paper",
    "generalize",
    "necessary and sufficient",
)

_ELEMENTARY_MARKERS: Sequence[str] = (
    "化简",
    "计算",
    "求值",
    "因式分解",
    "求根",
    "零点",
    "求导",
    "导数",
    "单调",
    "极值",
    "积分",
    "解方程",
    "解不等式",
    "factor",
    "root",
    "derivative",
    "integral",
    "solve",
)

_POLYNOMIAL_PATTERN = re.compile(
    r"(?<![A-Za-z])(?:[a-zA-Z]\s*\^\s*[2-6]|[a-zA-Z][²³⁴⁵⁶])"
)
_LONG_PROOF_MARKERS = re.compile(
    r"(证明如下|proof\s*:|lemma|theorem|引理|定理)",
    re.IGNORECASE,
)
_BROAD_QUANTIFIER_PATTERN = re.compile(
    r"(?:对\s*)?任意(?:正|非负|实|复|整数|自然数|有理数)?\s*[a-zA-Z]"
    r"|所有\s*[a-zA-Z]\b"
    r"|\bfor\s+all\s+[a-zA-Z]\b",
    re.IGNORECASE,
)
_ORIGINAL_STAGE_RESEARCH_REQUEST = re.compile(
    r"(?:原题|原问题|当前问题).{0,24}(?:必须|需要|请).{0,12}"
    r"(?:查阅|检索|引用|依据).{0,10}(?:文献|论文|资料)"
    r"|(?:文献|论文|资料).{0,10}(?:查阅|检索|引用|依据).{0,12}"
    r"(?:原题|原问题|当前问题)",
    re.IGNORECASE,
)


def classify_problem_complexity(
    *,
    problem: str,
    source_text: str = "",
    provided_answer: str = "",
    reference_document_count: int = 0,
    research_instructions: str = "",
) -> Dict[str, object]:
    """Return an explainable ``simple / standard / research`` profile.

    The rules deliberately bias uncertain inputs away from ``simple``.  A
    simple classification requires a short, self-contained elementary target
    and no attachment, reference corpus, long supplied proof, current-literature
    request, or broad quantified/generalisation requirement.
    """

    problem_text = str(problem or "").strip()
    source = str(source_text or "").strip()
    supplied = str(provided_answer or "").strip()
    instructions = str(research_instructions or "").strip()
    # The profile routes only the original problem.  Global research
    # instructions also govern later candidate generation and proof stages, so
    # words such as "推广" or "分类" there must not turn an elementary original
    # problem into a research-level one.  Only an explicit request to research
    # literature for the original problem participates in this routing gate.
    folded = problem_text.casefold()
    reasons = []
    blockers = []

    if source:
        blockers.append("包含上传材料，需保留完整文档上下文")
    if int(reference_document_count or 0) > 0:
        blockers.append("包含参考论文语料，需走研究级文献分析")
    if len(supplied) > 1_500 or _LONG_PROOF_MARKERS.search(supplied):
        blockers.append("用户提供了较长答案或证明，不能按简单计算题处理")
    matched_research = [
        marker for marker in _RESEARCH_MARKERS if marker.casefold() in folded
    ]
    original_stage_research_request = bool(
        _ORIGINAL_STAGE_RESEARCH_REQUEST.search(instructions)
    )
    if _BROAD_QUANTIFIER_PATTERN.search(problem_text):
        matched_research.append("广泛量化命题")
    if matched_research:
        blockers.append(
            "原题题面含研究级目标：%s"
            % "、".join(matched_research[:4])
        )
    if original_stage_research_request:
        blockers.append("研究要求明确要求原题先查阅或检索文献")
    if len(problem_text) > 800:
        blockers.append("题面较长，简单分类置信度不足")

    elementary_markers = [
        marker for marker in _ELEMENTARY_MARKERS if marker.casefold() in folded
    ]
    has_short_polynomial = bool(
        len(problem_text) <= 180
        and _POLYNOMIAL_PATTERN.search(problem_text)
        and not re.search(r"\b(?:deg|degree)\s*[>=]", folded)
    )
    looks_elementary = bool(elementary_markers or has_short_polynomial)

    if not blockers and looks_elementary and problem_text:
        reasons.append("题面短且自包含")
        if elementary_markers:
            reasons.append(
                "目标属于可直接核对的初等任务：%s"
                % "、".join(elementary_markers[:4])
            )
        if has_short_polynomial:
            reasons.append("仅涉及显式低次多项式，可用有限步骤完整求解")
        reasons.append("不依赖论文、实时资料或开放问题判断")
        return {
            "level": "simple",
            "confidence": 0.96 if elementary_markers else 0.9,
            "reasons": reasons,
            "blockers": [],
            "light_path_eligible": True,
            "classifier_version": COMPLEXITY_CLASSIFIER_VERSION,
            "skill_slug": COMPLEXITY_CLASSIFIER_SKILL_SLUG,
            "skill_version": COMPLEXITY_CLASSIFIER_SKILL_VERSION,
        }

    research_level = bool(
        source
        or int(reference_document_count or 0) > 0
        or matched_research
        or original_stage_research_request
        or len(problem_text) > 2_000
    )
    if research_level:
        reasons.extend(blockers or ["问题需要研究级上下文与方法选择"])
        level = "research"
        confidence = 0.94
    else:
        reasons.extend(blockers)
        if not looks_elementary:
            reasons.append("未满足可解释的初等快速路径条件")
        level = "standard"
        confidence = 0.82

    return {
        "level": level,
        "confidence": confidence,
        "reasons": reasons,
        "blockers": blockers,
        "light_path_eligible": False,
        "classifier_version": COMPLEXITY_CLASSIFIER_VERSION,
        "skill_slug": COMPLEXITY_CLASSIFIER_SKILL_SLUG,
        "skill_version": COMPLEXITY_CLASSIFIER_SKILL_VERSION,
    }


__all__ = [
    "COMPLEXITY_CLASSIFIER_SKILL_SLUG",
    "COMPLEXITY_CLASSIFIER_SKILL_VERSION",
    "COMPLEXITY_CLASSIFIER_VERSION",
    "classify_problem_complexity",
]
