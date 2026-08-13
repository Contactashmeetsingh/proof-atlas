"""Deterministic, low-cost metadata projection for mathematical problems."""

from __future__ import annotations

import re
from typing import Iterable, List, Sequence, Tuple


GENERIC_DOMAINS = {
    "",
    "math",
    "mathematics",
    "数学",
    "数学研究",
    "general mathematics",
}


def _dedupe(values: Iterable[str], *, limit: int = 6) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        item = str(value or "").strip()
        key = item.casefold()
        if not item or key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def _matches(text: str, patterns: Sequence[str]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def derive_problem_metadata(
    problem: str,
    *,
    declared_domain: str = "",
    declared_keywords: Iterable[str] = (),
    methods: Iterable[str] = (),
) -> Tuple[str, List[str]]:
    """Return a specific Chinese domain and concise keywords without another LLM call.

    Input analysis and solving already consume the expensive model calls. This
    projection deliberately uses transparent mathematical cues so metadata does
    not add latency or invent an unrelated field.
    """

    text = " ".join(
        [
            str(problem or ""),
            str(declared_domain or ""),
            *[str(item or "") for item in methods],
        ]
    )
    suggested = _dedupe(declared_keywords)

    cubic = _matches(text, (r"\bx\s*(?:\^|\*\*)\s*3\b", r"三次", r"\bcubic\b"))
    polynomial = cubic or _matches(
        text,
        (r"多项式", r"\bpolynomial\b", r"\bx\s*(?:\^|\*\*)\s*\d+"),
    )
    roots = _matches(text, (r"零点", r"实根", r"方程的根", r"\broots?\b", r"\bzeros?\b"))
    monotonicity = _matches(
        text,
        (r"单调", r"增区间", r"减区间", r"\bmonotoni", r"导数", r"derivative"),
    )
    if polynomial and (roots or monotonicity):
        keywords = [
            "三次多项式" if cubic else "一元多项式",
            *(["函数零点"] if roots else []),
            *(["导数", "单调区间"] if monotonicity else []),
        ]
        return "一元多项式与初等微积分", _dedupe([*keywords, *suggested])

    rules = (
        (
            "图论与离散数学",
            (r"图论", r"\bgraph\b", r"顶点", r"边集", r"连通"),
            ("图论", "离散结构"),
        ),
        (
            "数论",
            (r"数论", r"素数", r"整除", r"同余", r"丢番图", r"\bprime\b"),
            ("数论",),
        ),
        (
            "概率论与随机过程",
            (r"概率", r"随机", r"期望", r"方差", r"马尔可夫", r"\bstochastic\b"),
            ("概率论", "随机过程"),
        ),
        (
            "常微分方程与动力系统",
            (r"常微分", r"动力系统", r"相轨", r"平衡点", r"\bODE\b"),
            ("常微分方程", "动力系统"),
        ),
        (
            "偏微分方程",
            (r"偏微分", r"边值问题", r"弱解", r"\bPDE\b"),
            ("偏微分方程",),
        ),
        (
            "线性代数与矩阵分析",
            (r"矩阵", r"特征值", r"特征向量", r"线性空间", r"\bmatrix\b"),
            ("线性代数", "矩阵分析"),
        ),
        (
            "优化理论",
            (r"优化", r"极小值", r"极大值", r"凸函数", r"拉格朗日", r"\boptimization\b"),
            ("优化",),
        ),
        (
            "组合数学",
            (r"组合", r"排列", r"计数", r"生成函数", r"\bcombinator"),
            ("组合数学",),
        ),
        (
            "几何",
            (r"几何", r"三角形", r"圆锥曲线", r"曲率", r"\bgeometry\b"),
            ("几何",),
        ),
        (
            "控制理论",
            (r"控制系统", r"稳定性", r"李雅普诺夫", r"\bcontrol\b", r"\bLMI\b"),
            ("控制理论", "稳定性"),
        ),
    )
    for domain, patterns, keywords in rules:
        if _matches(text, patterns):
            return domain, _dedupe([*keywords, *suggested])

    clean_domain = str(declared_domain or "").strip()
    if clean_domain.casefold() not in GENERIC_DOMAINS:
        return clean_domain, suggested or [clean_domain]
    return "数学研究", suggested or ["数学研究"]


__all__ = ["derive_problem_metadata"]
