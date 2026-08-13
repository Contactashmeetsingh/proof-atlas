"""Thread-safe orchestration for local Andy Web research jobs."""

from __future__ import annotations

import copy
import inspect
import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from andy.research.documents import document_from_payload
from andy.research.models import ResearchInput, ResearchRun
from andy.utils import slugify, utc_now, write_json


TERMINAL_STATUSES = frozenset({"completed", "failed"})
MAX_LIVE_GUIDANCE_ITEMS = 20
MAX_LIVE_GUIDANCE_CHARS = 20_000
MAX_PUBLIC_TRACE_EVENTS = 5_000
MAX_PERSISTED_STREAM_EVENTS = 1_200
STREAM_REASONING_KINDS = frozenset(
    {"reasoning_delta", "text_delta", "verification_reasoning_delta"}
)
PipelineFactory = Callable[[], object]
LOGGER = logging.getLogger(__name__)
USER_DOCUMENT_SOURCE_TYPES = frozenset(
    {"user_document", "user_reference_document"}
)
PUBLIC_STAGE_LABELS = {
    "answer_extraction": "PDF 完整答案提取",
    "queued": "任务排队",
    "control": "运行控制",
    "guidance": "追加研究引导",
    "input": "输入识别",
    "memory": "长期记忆",
    "literature": "资料检索",
    "reference_analysis": "参考论文逐篇分析",
    "literature_synthesis": "跨论文综合",
    "initial_solution": "原问题求解",
    "initial_verification": "原答案核验",
    "initial_correction": "原答案修正",
    "question_generation": "研究问题生成",
    "question_refinement": "研究问题精炼",
    "question_scoring": "研究价值评分",
    "score_review": "评分审阅",
    "proof": "研究问题证明",
    "proof_research": "多分支证明",
    "proof_verification": "证明核验",
    "proof_repair": "证明修正",
    "simplification": "问题降级",
    "question_simplification": "问题降级",
    "report": "报告生成",
    "run": "研究任务",
    "research": "研究流程",
}
PUBLIC_STAGE_LABELS.update(
    {
        "complexity_routing": "原问题复杂度路由",
        "initial_solution_light": "轻量原题求解",
        "route_exploration": "低成本多路线探索",
        "proof_graph": "证明计划与逐块核验",
        "proof_planning": "证明大纲与引理规划",
        "proof_node": "引理逐块证明",
        "proof_node_verification": "引理逐块核验",
        "proof_assembly": "冻结节点组装",
        "proof_final_verification": "最终完整核验",
    }
)
PUBLIC_STATUS_LABELS = {
    "queued": "已排队",
    "running": "进行中",
    "paused": "已暂停",
    "awaiting_review": "等待用户审阅",
    "rescoring": "重新评分中",
    "submitted": "已提交",
    "completed": "已完成",
    "failed": "未完成",
}


class RunNotFound(KeyError):
    """Raised when a Web or persisted research run does not exist."""


class ArtifactNotReady(RuntimeError):
    """Raised when a known run has not produced the requested artifact."""


class RunControlError(RuntimeError):
    """Raised when a pause, resume, or score-review action is not available."""


@dataclass
class WebRunState:
    """Mutable internal state for one queued Web request."""

    run_id: str
    research_input: ResearchInput
    mode: str
    created_at: str
    updated_at: str
    interactive_score_review: bool = False
    status: str = "queued"
    current_stage: str = "queued"
    research_run_id: str = ""
    error: str = ""
    result: Optional[Dict[str, object]] = None
    events: List[Dict[str, object]] = field(default_factory=list)
    pause_requested: bool = False
    pause_effective: bool = False
    review_round: int = 0
    review_decision: Optional[Dict[str, object]] = None
    last_score_feedback: str = ""
    guidance_entries: List[Dict[str, object]] = field(default_factory=list)
    pending_guidance: List[Dict[str, object]] = field(default_factory=list)
    live_result: Dict[str, object] = field(default_factory=dict)


def _result_summary(record: Dict[str, object]) -> Dict[str, object]:
    """Build a compact public summary without proof traces or model reasoning."""
    initial = dict(record.get("initial") or {})
    verification = dict(initial.get("verification") or {})
    correction_verification = dict(initial.get("correction_verification") or {})
    scores = [dict(item) for item in list(record.get("candidate_scores") or [])]
    questions = [dict(item) for item in list(record.get("research_questions") or [])]
    selected = next(
        (str(item.get("question") or "") for item in scores if item.get("selected")),
        "",
    )
    return {
        "initial_answer_verified": bool(
            verification.get("passed") or correction_verification.get("passed")
        ),
        "candidate_count": len(scores),
        "accepted_candidate_count": sum(1 for item in scores if item.get("passed")),
        "selected_question": selected,
        "research_question_count": len(questions),
        "verified_research_question_count": sum(
            1 for item in questions if item.get("status") == "verified"
        ),
    }


def _report_links(run_id: str, *, available: bool) -> Dict[str, object]:
    return {
        "available": available,
        "markdown_url": "/api/runs/%s/report.md" % run_id,
        "json_url": "/api/runs/%s/report.json" % run_id,
        "pdf_url": "/api/runs/%s/report.pdf" % run_id,
        "concise_pdf_url": "/api/runs/%s/report.concise.pdf" % run_id,
    }


def _mapping(value: object) -> Dict[str, object]:
    if isinstance(value, dict):
        return value
    return dict(getattr(value, "__dict__", {}) or {})


def _requested_proof_strategy(value: object) -> str:
    strategy = str(value or "dag").strip().lower()
    return strategy if strategy in {"dag", "deep_research"} else "dag"


def _effective_proof_strategy(
    value: object,
    *,
    requested: str,
) -> str:
    strategy = str(value or requested).strip().lower()
    return (
        strategy
        if strategy in {"dag", "deep_research", "legacy", "compat"}
        else requested
    )


def _retry_stage(record: object) -> str:
    """Project a persisted failed record onto one safe retry checkpoint."""
    payload = _mapping(record)
    stored_status = str(payload.get("status") or "").casefold()
    # A non-terminal record loaded from disk has no surviving worker after a
    # service restart.  Treat it as an interrupted failure for checkpoint
    # recovery; live runs are still protected by retry_run's state check.
    if stored_status not in {
        "failed",
        "running",
        "queued",
        "paused",
        "awaiting_review",
        "rescoring",
    }:
        return ""
    retry_checkpoint = _mapping(payload.get("retry_checkpoint"))
    if (
        str(retry_checkpoint.get("stage") or "").casefold()
        == "answer_extraction"
        and bool(_mapping(payload.get("source_document")))
    ):
        return "answer_extraction"
    initial = _mapping(payload.get("initial"))
    verification = _mapping(initial.get("verification"))
    correction = _mapping(initial.get("correction_verification"))
    if not bool(verification.get("passed") or correction.get("passed")):
        return ""
    questions = [
        _mapping(item) for item in list(payload.get("research_questions") or [])
    ]
    if any(str(item.get("status") or "") == "verified" for item in questions):
        return "report"
    scores = [
        _mapping(item) for item in list(payload.get("candidate_scores") or [])
    ]
    if any(bool(item.get("passed")) for item in scores):
        return "proof"
    if list(payload.get("candidate_drafts") or []):
        retry_checkpoint = _mapping(payload.get("retry_checkpoint"))
        checkpoint_stage = str(
            retry_checkpoint.get("stage") or ""
        ).casefold()
        if "refinement" in checkpoint_stage:
            return "question_refinement"
        failed_stage = str(payload.get("current_stage") or "").casefold()
        return (
            "question_refinement"
            if "refinement" in failed_stage
            else "question_scoring"
        )
    failed_stage = str(payload.get("current_stage") or "").casefold()
    if "question" in failed_stage or "candidate" in failed_stage:
        return "question_generation"
    return ""


def _http_url(value: object) -> str:
    candidate = str(value or "").strip()
    return (
        candidate[:4_000]
        if candidate.lower().startswith(("http://", "https://"))
        else ""
    )


def _looks_like_absolute_path(value: object) -> bool:
    candidate = str(value or "").strip()
    if not candidate:
        return False
    normalized = candidate.replace("\\", "/")
    return (
        normalized.startswith("/")
        or (
            len(normalized) >= 3
            and normalized[0].isalpha()
            and normalized[1] == ":"
            and normalized[2] == "/"
        )
    )


def _safe_public_filename(value: object, *, default: str = "") -> str:
    candidate = str(value or "").replace("\x00", "").replace("\\", "/")
    basename = candidate.rsplit("/", 1)[-1].strip()
    cleaned = "".join(
        character
        for character in basename
        if character.isprintable() and character not in {"\r", "\n", "\t"}
    ).strip(" .")
    return (cleaned or default)[:255]


def _safe_public_title(
    value: object,
    *,
    url: str = "",
    source_id: str = "",
    document: bool = False,
) -> str:
    candidate = str(value or "").strip()
    if _looks_like_absolute_path(candidate):
        candidate = ""
    fallback = source_id if document and source_id else ("Document source" if document else url)
    return str(candidate or fallback)[:500]


def _public_reference_documents(value: object) -> List[Dict[str, object]]:
    """Expose reference metadata without document text or filesystem paths."""
    documents: List[Dict[str, object]] = []
    for raw in list(value or []) if isinstance(value, (list, tuple)) else []:
        item = _mapping(raw)
        text = str(item.get("text") or "")
        character_count = item.get("character_count")
        if not isinstance(character_count, int) or isinstance(character_count, bool):
            character_count = len(text)
        size_bytes = item.get("size_bytes")
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool):
            size_bytes = 0
        documents.append(
            {
                "source_id": str(item.get("source_id") or "")[:200],
                "name": _safe_public_filename(
                    item.get("name") or item.get("source_name"),
                    default="reference",
                ),
                "size_bytes": max(0, size_bytes),
                "content_type": str(item.get("content_type") or "")[:255],
                "character_count": max(0, character_count),
            }
        )
    return documents[:8]


def _public_reference_papers(value: object) -> List[Dict[str, object]]:
    papers: List[Dict[str, object]] = []
    for raw in list(value or []) if isinstance(value, list) else []:
        item = _mapping(raw)
        source_id = str(item.get("source_id") or "")[:200]
        source_name = _safe_public_filename(
            item.get("source_name") or item.get("name"),
            default="reference",
        )
        paper = {
            key: copy.deepcopy(item[key])
            for key in (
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
            )
            if key in item
        }
        paper.update(
            {
                "source_id": source_id,
                "source_name": source_name,
                "title": _safe_public_title(
                    item.get("title"),
                    source_id=source_id,
                    document=True,
                )
                or source_name,
            }
        )
        papers.append(paper)
    return papers[:8]


def _public_literature_synthesis(value: object) -> Dict[str, object]:
    item = _mapping(value)
    if not item:
        return {}
    synthesis = {
        key: copy.deepcopy(item[key])
        for key in (
            "overview",
            "common_themes",
            "differences",
            "complementary_connections",
            "research_gaps",
            "candidate_directions",
        )
        if key in item
    }
    synthesis["relations"] = [
        {
            key: copy.deepcopy(relation[key])
            for key in (
                "from_source_id",
                "to_source_id",
                "relation_type",
                "explanation",
                "evidence",
            )
            if key in relation
        }
        for relation in list(item.get("relations") or [])[:50]
        if isinstance(relation, dict)
    ]
    related: List[Dict[str, object]] = []
    for raw in list(item.get("related_literature") or [])[:50]:
        if not isinstance(raw, dict):
            continue
        source_id = str(raw.get("source_id") or "")[:200]
        url = _http_url(raw.get("url"))
        if not source_id and not url:
            continue
        related.append(
            {
                "source_id": source_id,
                "title": _safe_public_title(
                    raw.get("title"),
                    url=url,
                    source_id=source_id,
                    document=bool(source_id and not url),
                ),
                "url": url,
                "summary": str(raw.get("summary") or "")[:8_000],
                "relation_to_corpus": str(
                    raw.get("relation_to_corpus") or ""
                )[:4_000],
                "difference": str(raw.get("difference") or "")[:4_000],
                "caveat": str(raw.get("caveat") or "")[:4_000],
            }
        )
    synthesis["related_literature"] = related
    return synthesis


def _public_sources(value: object) -> List[Dict[str, object]]:
    sources: List[Dict[str, object]] = []
    seen = set()
    for raw in list(value or []) if isinstance(value, list) else []:
        if not isinstance(raw, dict):
            continue
        source_type = str(raw.get("source_type") or "")[:100]
        source_id = str(raw.get("source_id") or "")[:200]
        url = _http_url(raw.get("url"))
        is_document = source_type in USER_DOCUMENT_SOURCE_TYPES or bool(source_id)
        if not url and not is_document:
            continue
        title = _safe_public_title(
            raw.get("title"),
            url=url,
            source_id=source_id,
            document=is_document,
        )
        identity = (source_id, url, title, source_type)
        if identity in seen:
            continue
        seen.add(identity)
        sources.append(
            {
                "source_id": source_id,
                "title": title,
                "url": url,
                "snippet": str(raw.get("snippet") or "")[:8_000],
                "source_type": source_type,
            }
        )
    return sources[:200]


def _search_summary(record: Dict[str, object]) -> Dict[str, object]:
    sources = _public_sources(record.get("sources"))
    external_sources = [
        item
        for item in sources
        if str(item.get("source_type") or "") not in USER_DOCUMENT_SOURCE_TYPES
    ]
    explicit_status = str(record.get("search_status") or "").strip()
    search_queries = [
        str(item)[:1_000]
        for item in list(record.get("search_queries") or [])[:20]
        if str(item).strip()
    ]
    status_messages = {
        "not_configured": "Tavily 尚未配置；本次研究使用用户材料、本地知识和长期记忆继续完成。",
        "not_needed": "Tavily 已可用，但现有证据足够，本次没有进行外部搜索。",
        "used": "Andy 在证据不足的阶段按需调用了外部搜索，并保留了来源。",
        "failed": "Andy 曾按需请求外部搜索，但检索失败；失败已记录，未伪造搜索结果。",
    }
    if explicit_status in status_messages:
        return {
            "status": explicit_status,
            "source_count": len(external_sources),
            "queries": search_queries,
            "message": status_messages[explicit_status],
        }
    if external_sources:
        return {
            "status": "used",
            "source_count": len(external_sources),
            "queries": search_queries,
            "message": "已取得可追溯的外部资料。",
        }
    return {
        "status": "unavailable_or_empty",
        "source_count": 0,
        "queries": search_queries,
        "message": "未取得外部检索结果；搜索 API 可能尚未配置。",
    }


def _question_summaries(record: Dict[str, object]) -> List[Dict[str, object]]:
    questions = record.get("research_questions")
    if not isinstance(questions, list):
        return []
    return [
        {
            key: copy.deepcopy(item[key])
            for key in ("question_id", "question", "status", "level")
            if key in item
        }
        for item in questions
        if isinstance(item, dict)
    ]


def _public_verification(payload: object) -> Dict[str, object]:
    """Keep verifier conclusions while dropping internal reviewer traces."""
    source = dict(payload or {}) if isinstance(payload, dict) else {}
    public: Dict[str, object] = {}
    if isinstance(source.get("passed"), bool):
        public["passed"] = source["passed"]
    verdict = str(source.get("overall_verdict") or source.get("verdict") or "")
    if verdict in {"verification_error", "error"}:
        public["overall_verdict"] = "verification_error"
        public["summary"] = "核验过程发生内部错误；具体异常已隐藏。"
        public["repair_targets"] = []
        return public
    for key in ("overall_verdict", "verdict", "summary"):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            public[key] = value[:4_000]
    repairs = source.get("repair_targets")
    if isinstance(repairs, list):
        public["repair_targets"] = [
            str(item)[:1_000]
            for item in repairs[:20]
            if str(item).strip()
        ]
    if isinstance(source.get("verification_handoffs"), list):
        public["verification_handoffs"] = _public_evaluation_handoffs(
            source.get("verification_handoffs")
        )
    return public


PUBLIC_SCORE_FIELDS = (
    "candidate_id",
    "question",
    "importance",
    "originality",
    "feasibility",
    "coherence",
    "total",
    "passed",
    "is_existing_rewrite",
    "is_simple_patchwork",
    "has_feasible_method",
    "rationale",
    "dimension_rationales",
    "importance_reason",
    "originality_reason",
    "feasibility_reason",
    "coherence_reason",
    "importance_rationale",
    "originality_rationale",
    "feasibility_rationale",
    "coherence_rationale",
    "feasible_methods",
    "plausible_methods",
    "evidence",
    "required_refinements",
    "modification_instructions",
    "gate_failures",
    "motivation",
    "relation_to_input",
    "novelty_claim",
    "selected",
    "revision",
    "score_contract_version",
    "literature_grounding",
    "literature_grounding_reason",
    "has_specific_literature_basis",
    "literature_links",
    "closest_prior_work",
    "literature_caveats",
    "literature_evidence",
    "has_single_research_objective",
    "target_question_difficulty",
    "score_threshold",
    "min_dimension_score",
    "evaluation_provider",
    "evaluation_model",
    "evaluation_fallback_used",
    "evaluation_fallback_provider",
    "evaluation_fallback_model",
    "evaluation_fallback_reason",
    "evaluation_partial_opinion",
    "evaluation_handoff_id",
)


def _public_score(value: object) -> Dict[str, object]:
    item = _mapping(value)
    score = {
        key: copy.deepcopy(item[key])
        for key in PUBLIC_SCORE_FIELDS
        if key in item
    }
    if "literature_links" in item:
        links: List[Dict[str, object]] = []
        for raw in list(item.get("literature_links") or [])[:50]:
            if not isinstance(raw, dict):
                continue
            source_id = str(raw.get("source_id") or "")[:200]
            links.append(
                {
                    "source_id": source_id,
                    "source_title": _safe_public_title(
                        raw.get("source_title"),
                        source_id=source_id,
                        document=bool(source_id),
                    ),
                    "relation_type": str(raw.get("relation_type") or "")[:500],
                    "basis": str(raw.get("basis") or "")[:4_000],
                    "modification": str(raw.get("modification") or "")[:4_000],
                    "caveat": str(raw.get("caveat") or "")[:4_000],
                }
            )
        score["literature_links"] = links
    if _looks_like_absolute_path(score.get("closest_prior_work")):
        score["closest_prior_work"] = ""
    if "evaluation_partial_opinion" in score:
        score["evaluation_partial_opinion"] = str(
            score.get("evaluation_partial_opinion") or ""
        )[:40_000]
    return score


def _public_evaluation_handoffs(value: object) -> List[Dict[str, object]]:
    """Expose interrupted evaluator work without credentials or raw errors."""

    public: List[Dict[str, object]] = []
    for raw in list(value or [])[-20:]:
        if not isinstance(raw, dict):
            continue
        item = {
            key: copy.deepcopy(raw.get(key))
            for key in (
                "handoff_id",
                "created_at",
                "completed_at",
                "status",
                "reason",
                "partial_reasoning",
                "partial_output",
            )
            if key in raw
        }
        for identity_name in ("primary", "fallback"):
            identity = raw.get(identity_name)
            if isinstance(identity, dict):
                item[identity_name] = {
                    key: str(identity.get(key) or "")[:1_000]
                    for key in ("provider", "model", "base_url")
                }
        item["partial_reasoning"] = str(
            item.get("partial_reasoning") or ""
        )[:40_000]
        item["partial_output"] = str(
            item.get("partial_output") or ""
        )[:40_000]
        public.append(item)
    return public


def _public_candidate(value: object) -> Dict[str, object]:
    """Expose one proposed question using the same bounded literature fields."""
    item = _public_score(value)
    return {
        key: item[key]
        for key in (
            "candidate_id",
            "question",
            "motivation",
            "relation_to_input",
            "plausible_methods",
            "novelty_claim",
            "literature_links",
            "closest_prior_work",
            "literature_caveats",
        )
        if key in item
    }


def _bounded_public_strings(
    value: object,
    *,
    limit: int = 50,
    char_limit: int = 4_000,
) -> List[str]:
    return [
        str(item)[:char_limit]
        for item in list(value or [])[:limit]
        if str(item).strip()
    ]


def _public_complexity_profile(value: object) -> Dict[str, object]:
    """Expose deterministic routing reasons without arbitrary metadata."""
    source = _mapping(value)
    if not source:
        return {}
    profile: Dict[str, object] = {}
    for key in (
        "level",
        "tier",
        "classifier_version",
        "skill_slug",
        "skill_version",
    ):
        raw = source.get(key)
        if isinstance(raw, str) and raw.strip():
            profile[key] = raw[:200]
    confidence = source.get("confidence")
    if (
        isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
    ):
        profile["confidence"] = float(confidence)
    for key in (
        "light_path_eligible",
        "light_path_used",
        "light_path_passed",
        "escalated_to_standard",
    ):
        if isinstance(source.get(key), bool):
            profile[key] = source[key]
    for key in ("node_budget", "branch_budget"):
        raw = source.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool):
            profile[key] = raw
    profile["reasons"] = _bounded_public_strings(
        source.get("reasons"),
        limit=20,
        char_limit=1_000,
    )
    profile["blockers"] = _bounded_public_strings(
        source.get("blockers"),
        limit=20,
        char_limit=1_000,
    )
    return profile


def _public_route_sketch(value: object) -> Dict[str, object]:
    source = _mapping(value)
    route: Dict[str, object] = {}
    for key in (
        "route_id",
        "title",
        "method_outline",
        "feasibility_reason",
    ):
        raw = source.get(key)
        if isinstance(raw, str) and not _looks_like_absolute_path(raw):
            route[key] = raw[:4_000]
    route["key_lemmas"] = _bounded_public_strings(
        source.get("key_lemmas"),
        limit=12,
        char_limit=1_000,
    )
    route["risks"] = _bounded_public_strings(
        source.get("risks"),
        limit=12,
        char_limit=1_000,
    )
    score = source.get("feasibility_score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        route["feasibility_score"] = float(score)
    if isinstance(source.get("selected"), bool):
        route["selected"] = source["selected"]
    return route


def _public_route_exploration(value: object) -> Dict[str, object]:
    source = _mapping(value)
    if not source:
        return {}
    exploration: Dict[str, object] = {}
    for key in (
        "exploration_id",
        "question_id",
        "question",
        "schema_version",
        "status",
        "selected_route_id",
        "selection_reason",
        "failure_kind",
        "created_at",
        "completed_at",
    ):
        raw = source.get(key)
        if (
            isinstance(raw, str)
            and not _looks_like_absolute_path(raw)
        ):
            exploration[key] = raw[:10_000]
    exploration["routes"] = [
        _public_route_sketch(item)
        for item in list(source.get("routes") or [])[:4]
        if _mapping(item)
    ]
    exploration["failure_reasons"] = _bounded_public_strings(
        source.get("failure_reasons"),
        limit=10,
        char_limit=2_000,
    )
    return exploration


def _public_route_explorations(value: object) -> List[Dict[str, object]]:
    return [
        _public_route_exploration(item)
        for item in list(value or [])[:10]
        if _mapping(item)
    ]


PUBLIC_EXECUTION_STAT_FIELDS = frozenset(
    {
        "model_calls_estimated",
        "verifier_model_calls_estimated",
        "search_requests",
        "search_cache_hits",
        "search_executions",
        "search_errors",
        "search_tool_calls",
        "verification_requests",
        "verification_cache_hits",
        "verification_executions",
        "verification_errors",
        "proved_nodes",
        "frozen_nodes",
        "invalidated_nodes",
        "repair_rounds",
        "proof_branches_opened",
        "proof_branches_activated",
        "proof_nodes_started",
        "proof_nodes_verified",
        "legacy_fallback_count",
        "route_exploration_requests",
        "route_exploration_executions",
        "route_exploration_routes_generated",
        "route_exploration_failures",
        "initial_light_generations",
        "initial_light_escalations",
        "verification_input_truncations",
        "stage_tool_calls",
        "wall_seconds",
    }
)
PUBLIC_CACHE_STAT_FIELDS = frozenset(
    {
        "hits",
        "misses",
        "stores",
        "search_calls_avoided",
        "verification_calls_avoided",
    }
)


def _public_execution_stats(value: object) -> Dict[str, object]:
    """Expose allowlisted counters/timestamps, never arbitrary execution state."""
    source = _mapping(value)
    stats: Dict[str, object] = {}
    for key in ("schema_version", "started_at", "completed_at"):
        raw = source.get(key)
        if isinstance(raw, str) and not _looks_like_absolute_path(raw):
            stats[key] = raw[:500]
    external_search_policy = source.get("external_search_policy")
    if isinstance(external_search_policy, str):
        stats["external_search_policy"] = external_search_policy[:100]
    for key in PUBLIC_EXECUTION_STAT_FIELDS:
        raw = source.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            stats[key] = raw
    cache_source = _mapping(source.get("cache"))
    if cache_source:
        stats["cache"] = {
            key: raw
            for key in PUBLIC_CACHE_STAT_FIELDS
            for raw in [cache_source.get(key)]
            if isinstance(raw, (int, float)) and not isinstance(raw, bool)
        }
    return stats


def _public_verification_certificate(value: object) -> Dict[str, object]:
    """Expose certificate identity and verdict, never raw reviewer payloads."""
    source = _mapping(value)
    if not source:
        return {}
    certificate: Dict[str, object] = {}
    for key in (
        "certificate_id",
        "target_id",
        "target_type",
        "scope",
        "status",
        "verdict",
        "interface_hash",
        "proof_hash",
        "context_hash",
        "problem_version",
        "source_manifest_hash",
        "research_instructions_hash",
        "verifier_model",
        "reasoning_effort",
        "prompt_version",
        "verified_at",
        "schema_version",
    ):
        raw = source.get(key)
        if isinstance(raw, str) and raw.strip():
            certificate[key] = raw[:4_000]
    verifier = str(source.get("verifier") or "")
    if verifier and not _looks_like_absolute_path(verifier):
        certificate["verifier"] = verifier[:500]
    if isinstance(source.get("passed"), bool):
        certificate["passed"] = source["passed"]
    live_guidance_version = source.get("live_guidance_version")
    if isinstance(live_guidance_version, int) and not isinstance(
        live_guidance_version,
        bool,
    ):
        certificate["live_guidance_version"] = live_guidance_version
    certificate["errors"] = _bounded_public_strings(
        source.get("errors"),
        limit=20,
        char_limit=2_000,
    )
    certificate["repair_targets"] = _bounded_public_strings(
        source.get("repair_targets"),
        limit=20,
        char_limit=2_000,
    )
    dependency_hashes = _mapping(source.get("dependency_hashes"))
    certificate["dependency_hashes"] = {
        str(key)[:200]: str(raw)[:500]
        for key, raw in list(dependency_hashes.items())[:100]
        if str(key).strip() and str(raw).strip()
    }
    public_dimensions: Dict[str, Dict[str, object]] = {}
    dimensions = _mapping(source.get("dimensions"))
    for name, raw_dimension in list(dimensions.items())[:10]:
        dimension = _mapping(raw_dimension)
        public_dimension: Dict[str, object] = {}
        if isinstance(dimension.get("passed"), bool):
            public_dimension["passed"] = dimension["passed"]
        for key in ("status", "verdict", "overall_verdict", "summary"):
            raw = dimension.get(key)
            if isinstance(raw, str) and raw.strip():
                public_dimension[key] = raw[:4_000]
        public_dimension["errors"] = _bounded_public_strings(
            dimension.get("errors"),
            limit=20,
            char_limit=2_000,
        )
        public_dimension["repair_targets"] = _bounded_public_strings(
            dimension.get("repair_targets"),
            limit=20,
            char_limit=2_000,
        )
        public_dimensions[str(name)[:100]] = public_dimension
    certificate["dimensions"] = public_dimensions
    cache_source = str(
        source.get("cache_source") or source.get("cache_origin") or ""
    )
    if cache_source and not _looks_like_absolute_path(cache_source):
        certificate["cache_source"] = cache_source[:500]
    if isinstance(source.get("cache_hit"), bool):
        certificate["cache_hit"] = source["cache_hit"]
    return certificate


def _public_proof_revision(value: object) -> Dict[str, object]:
    source = _mapping(value)
    revision: Dict[str, object] = {}
    for key in (
        "revision_id",
        "node_id",
        "created_at",
        "status",
        "proof",
        "feedback",
        "interface_hash",
        "proof_hash",
    ):
        raw = source.get(key)
        if isinstance(raw, str):
            limit = 100_000 if key == "proof" else 10_000
            revision[key] = raw[:limit]
    revision_index = source.get("revision_index")
    if isinstance(revision_index, int) and not isinstance(
        revision_index,
        bool,
    ):
        revision["revision_index"] = revision_index
    for key in (
        "methods",
        "failure_reasons",
        "difficulties",
        "invalidated_by",
    ):
        revision[key] = _bounded_public_strings(
            source.get(key),
            limit=50,
            char_limit=4_000,
        )
    revision["source_refs"] = _public_source_refs(source.get("source_refs"))
    revision["verification_certificate"] = (
        _public_verification_certificate(
            source.get("verification_certificate")
            or source.get("certificate")
        )
    )
    cache = _mapping(source.get("cache"))
    if cache:
        revision["cache"] = {
            key: copy.deepcopy(cache[key])
            for key in (
                "hit",
                "key",
                "source",
                "status",
                "stored_at",
                "can_pass_gate",
                "requirements_hash",
                "source_manifest_hash",
                "source_cache_schema_version",
                "input_source_manifest_hash",
                "used_source_manifest_hash",
                "branch_id",
            )
            if key in cache
            and not _looks_like_absolute_path(cache.get(key))
        }
        used_fingerprints = cache.get("used_source_fingerprints")
        if isinstance(used_fingerprints, list):
            revision["cache"]["used_source_fingerprints"] = [
                {
                    str(key)[:200]: str(raw)[:1_000]
                    for key, raw in item.items()
                    if not _looks_like_absolute_path(raw)
                }
                for item in used_fingerprints[:100]
                if isinstance(item, dict)
            ]
    return revision


def _public_proof_node(value: object) -> Dict[str, object]:
    source = _mapping(value)
    node: Dict[str, object] = {}
    for key in (
        "node_id",
        "statement",
        "node_type",
        "method",
        "rationale",
        "status",
        "current_revision_id",
        "updated_at",
    ):
        raw = source.get(key)
        if isinstance(raw, str):
            node[key] = raw[:10_000]
    for key in (
        "depends_on",
        "assumptions",
        "acceptance_criteria",
        "verification_dimensions",
        "invalidated_by",
    ):
        node[key] = _bounded_public_strings(
            source.get(key),
            limit=100,
            char_limit=4_000,
        )
    for key in ("required", "is_frozen"):
        if isinstance(source.get(key), bool):
            node[key] = source[key]
    raw_revisions = source.get("revisions")
    node["revisions"] = [
        _public_proof_revision(item)
        for item in list(raw_revisions or [])[:100]
        if _mapping(item)
    ]
    cache = _mapping(source.get("cache"))
    if cache:
        node["cache"] = {
            key: copy.deepcopy(cache[key])
            for key in (
                "hit",
                "key",
                "source",
                "status",
                "stored_at",
                "can_pass_gate",
                "requirements_hash",
                "source_manifest_hash",
                "source_cache_schema_version",
                "input_source_manifest_hash",
                "used_source_manifest_hash",
                "branch_id",
            )
            if key in cache
            and not _looks_like_absolute_path(cache.get(key))
        }
        used_fingerprints = cache.get("used_source_fingerprints")
        if isinstance(used_fingerprints, list):
            node["cache"]["used_source_fingerprints"] = [
                {
                    str(key)[:200]: str(raw)[:1_000]
                    for key, raw in item.items()
                    if not _looks_like_absolute_path(raw)
                }
                for item in used_fingerprints[:100]
                if isinstance(item, dict)
            ]
    return node


def _public_proof_branch(value: object) -> Dict[str, object]:
    source = _mapping(value)
    branch: Dict[str, object] = {}
    for key in (
        "branch_id",
        "source_route_id",
        "title",
        "approach",
        "rationale",
        "target_node_id",
        "status",
        "role",
        "activated_at",
        "completed_at",
    ):
        raw = source.get(key)
        if isinstance(raw, str):
            branch[key] = raw[:10_000]
    branch["node_ids"] = _bounded_public_strings(
        source.get("node_ids"),
        limit=100,
        char_limit=200,
    )
    if isinstance(source.get("selected"), bool):
        branch["selected"] = source["selected"]
    return branch


def _public_proof_plan(value: object) -> Dict[str, object]:
    source = _mapping(value)
    plan: Dict[str, object] = {}
    for key in (
        "plan_id",
        "question_id",
        "question",
        "schema_version",
        "status",
        "selected_branch_id",
        "active_branch_id",
        "active_node_id",
        "created_at",
        "updated_at",
    ):
        raw = source.get(key)
        if isinstance(raw, str):
            plan[key] = raw[:20_000]
    for key in (
        "execution_context_hash",
        "input_source_manifest_hash",
        "source_cache_schema_version",
    ):
        raw = source.get(key)
        if isinstance(raw, str) and not _looks_like_absolute_path(raw):
            plan[key] = raw[:2_000]
    input_fingerprints = source.get("input_source_fingerprints")
    if isinstance(input_fingerprints, list):
        plan["input_source_fingerprints"] = [
            {
                str(key)[:200]: str(raw)[:1_000]
                for key, raw in item.items()
                if not _looks_like_absolute_path(raw)
            }
            for item in input_fingerprints[:100]
            if isinstance(item, dict)
        ]
    graph_revision = source.get("graph_revision")
    if isinstance(graph_revision, int) and not isinstance(
        graph_revision,
        bool,
    ):
        plan["graph_revision"] = graph_revision
    raw_legacy_fallback = source.get("legacy_fallback")
    legacy_fallback = _mapping(raw_legacy_fallback)
    if legacy_fallback:
        public_fallback: Dict[str, object] = {}
        for key in ("activated", "completed"):
            if isinstance(legacy_fallback.get(key), bool):
                public_fallback[key] = legacy_fallback[key]
        for key in (
            "reason",
            "status",
            "selected_branch_id",
            "activated_at",
            "completed_at",
        ):
            raw = legacy_fallback.get(key)
            if (
                isinstance(raw, str)
                and not _looks_like_absolute_path(raw)
            ):
                public_fallback[key] = raw[:4_000]
        plan["legacy_fallback"] = public_fallback
    elif isinstance(raw_legacy_fallback, bool):
        # Keep old checkpoint JSON readable while current models use a mapping.
        plan["legacy_fallback"] = raw_legacy_fallback
    for key in (
        "assumptions",
        "planning_notes",
        "topological_order",
        "failure_reasons",
    ):
        plan[key] = _bounded_public_strings(
            source.get(key),
            limit=100,
            char_limit=4_000,
        )
    plan["nodes"] = [
        _public_proof_node(item)
        for item in list(source.get("nodes") or [])[:100]
        if _mapping(item)
    ]
    plan["branches"] = [
        _public_proof_branch(item)
        for item in list(source.get("branches") or [])[:20]
        if _mapping(item)
    ]
    plan["route_exploration"] = _public_route_exploration(
        source.get("route_exploration")
    )
    plan["final_certificate"] = _public_verification_certificate(
        source.get("final_certificate")
        or source.get("verification_certificate")
    )
    final_assembly = _mapping(source.get("final_assembly"))
    if final_assembly:
        plan["final_assembly"] = {
            key: copy.deepcopy(final_assembly[key])
            for key in (
                "plan_id",
                "branch_id",
                "target_node_id",
                "status",
                "node_revision_ids",
                "final_answer",
                "proof",
                "methods",
                "key_lemmas",
                "failure_reasons",
                "difficulties",
                "unresolved_node_ids",
                "new_claims",
            )
            if key in final_assembly
        }
    return plan


def _public_proof_plans(value: object) -> List[Dict[str, object]]:
    return [
        _public_proof_plan(item)
        for item in list(value or [])[:20]
        if _mapping(item)
    ]


def _is_stream_trace_event(event: object) -> bool:
    item = _mapping(event)
    summary = _mapping(item.get("summary"))
    if summary.get("finalization") is True or summary.get("final_answer_available") is True:
        return False
    return str(summary.get("reasoning_kind") or "") in STREAM_REASONING_KINDS


def _bounded_trace_events(events: object) -> List[Dict[str, object]]:
    """Keep every milestone and a bounded tail of raw reasoning chunks."""
    items = [
        copy.deepcopy(item)
        for item in list(events or [])
        if isinstance(item, dict)
    ]
    milestones = [item for item in items if not _is_stream_trace_event(item)]
    stream_tail = [
        item for item in items if _is_stream_trace_event(item)
    ][-MAX_PERSISTED_STREAM_EVENTS:]
    selected_ids = {id(item) for item in [*milestones, *stream_tail]}
    # ``deepcopy`` objects have unique identities, so selecting in the original
    # copied order preserves chronology while retaining milestone events.
    selected = [item for item in items if id(item) in selected_ids]
    if len(selected) <= MAX_PUBLIC_TRACE_EVENTS:
        return selected
    milestone_tail = milestones[-(MAX_PUBLIC_TRACE_EVENTS - len(stream_tail)) :]
    keep = {id(item) for item in [*milestone_tail, *stream_tail]}
    return [item for item in items if id(item) in keep][-MAX_PUBLIC_TRACE_EVENTS:]


def _nested_tool_events(value: object) -> List[Dict[str, object]]:
    """Collect tool events from ordinary and aggregate proof traces."""
    events: List[Dict[str, object]] = []
    if isinstance(value, dict):
        raw_events = value.get("tool_events")
        if isinstance(raw_events, list):
            events.extend(item for item in raw_events if isinstance(item, dict))
        for key, item in value.items():
            if key != "tool_events":
                events.extend(_nested_tool_events(item))
    elif isinstance(value, list):
        for item in value:
            events.extend(_nested_tool_events(item))
    return events


def _public_source_refs(value: object) -> List[Dict[str, object]]:
    """Expose source labels and Web links without leaking local tool payloads."""
    refs: List[Dict[str, object]] = []
    seen = set()
    for item in list(value or []) if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        raw_location = str(
            item.get("url")
            or item.get("location")
            or item.get("source_url")
            or ""
        ).strip()
        url = _http_url(raw_location)
        source_id = str(
            item.get("source_id")
            or item.get("document_id")
            or ""
        )[:200]
        if not url and not source_id:
            continue
        title = _safe_public_title(
            item.get("title"),
            url=url,
            source_id=source_id,
            document=bool(source_id),
        )
        identity = (title, url, source_id)
        if identity in seen:
            continue
        seen.add(identity)
        refs.append(
            {
                "title": title,
                "url": url,
                "source_id": source_id,
                "tool": str(item.get("tool") or "")[:200],
                "source": str(item.get("source") or "")[:200],
            }
        )
    return refs[:20]


def _public_agent_traces(record: Dict[str, object]) -> List[Dict[str, object]]:
    """Return bounded Agent provenance without prompts, messages, or reasoning."""
    traces: List[Dict[str, object]] = []
    for raw_trace in list(record.get("agent_traces") or [])[:100]:
        if not isinstance(raw_trace, dict):
            continue
        trace = {
            key: copy.deepcopy(raw_trace[key])
            for key in (
                "stage",
                "policy_name",
                "started_at",
                "completed_at",
                "stop_reason",
                "search_available",
                "model_rounds",
                "tool_rounds",
                "executed_tool_calls",
                "branch_count",
                "selected_branch_id",
            )
            if key in raw_trace
        }
        trace["loaded_skills"] = [
            str(item)[:200]
            for item in list(raw_trace.get("loaded_skills") or [])[:20]
        ]
        trace["allowed_tools"] = [
            str(item)[:200]
            for item in list(raw_trace.get("allowed_tools") or [])[:50]
        ]
        trace["tool_events"] = []
        for raw_event in _nested_tool_events(raw_trace)[:100]:
            trace["tool_events"].append(
                {
                    "model_round": raw_event.get("model_round"),
                    "tool_round": raw_event.get("tool_round"),
                    "name": str(raw_event.get("name") or "")[:200],
                    "source": str(raw_event.get("source") or "")[:200],
                    "status": str(raw_event.get("status") or "")[:100],
                    "source_refs": _public_source_refs(raw_event.get("source_refs")),
                    "has_error": bool(raw_event.get("error")),
                }
            )
        branches = raw_trace.get("branches")
        if isinstance(branches, list):
            trace["branches"] = [
                {
                    "branch_id": str(item.get("branch_id") or "")[:200],
                    "title": str(item.get("title") or "")[:500],
                    "status": str(item.get("status") or "")[:100],
                    "methods": [
                        str(method)[:500]
                        for method in list(item.get("methods") or [])[:20]
                    ],
                }
                for item in branches[:10]
                if isinstance(item, dict)
            ]
        traces.append(trace)
    return traces


def _agent_trace_events(
    record: Dict[str, object],
    *,
    first_id: int = 1,
) -> List[Dict[str, object]]:
    """Project persisted Agent traces into the Workbench event timeline."""
    events: List[Dict[str, object]] = []
    next_id = max(1, int(first_id))
    run_status = str(record.get("status") or "running")
    created_at = str(record.get("created_at") or "")
    for trace in _public_agent_traces(record):
        stage = str(trace.get("stage") or "research")
        rounds = int(trace.get("model_rounds", 0) or 0)
        tool_count = int(trace.get("executed_tool_calls", 0) or 0)
        events.append(
            {
                "id": next_id,
                "timestamp": str(trace.get("completed_at") or created_at),
                "ts": str(trace.get("completed_at") or created_at),
                "stage": stage,
                "status": "completed",
                "run_status": run_status,
                "message": "阶段 Agent 已完成：%s（模型 %d 轮，工具 %d 次）"
                % (stage, rounds, tool_count),
                "summary": {
                    "loaded_skills": list(trace.get("loaded_skills") or []),
                    "stop_reason": str(trace.get("stop_reason") or ""),
                },
                "event_type": "agent_stage",
            }
        )
        next_id += 1
        for tool_event in list(trace.get("tool_events") or []):
            name = str(tool_event.get("name") or "unknown_tool")
            events.append(
                {
                    "id": next_id,
                    "timestamp": str(trace.get("completed_at") or created_at),
                    "ts": str(trace.get("completed_at") or created_at),
                    "stage": stage,
                    "status": str(tool_event.get("status") or "completed"),
                    "run_status": run_status,
                    "message": "阶段 Agent 调用工具：%s" % name,
                    "summary": {
                        "source": str(tool_event.get("source") or ""),
                        "source_refs": list(tool_event.get("source_refs") or []),
                        "model_round": tool_event.get("model_round"),
                        "tool_round": tool_event.get("tool_round"),
                    },
                    "event_type": "tool",
                    "tool": name,
                }
            )
            next_id += 1
        for branch in list(trace.get("branches") or []):
            branch_id = str(branch.get("branch_id") or "")
            events.append(
                {
                    "id": next_id,
                    "timestamp": str(trace.get("completed_at") or created_at),
                    "ts": str(trace.get("completed_at") or created_at),
                    "stage": "proof",
                    "status": str(branch.get("status") or "completed"),
                    "run_status": run_status,
                    "message": "独立证明分支：%s"
                    % (str(branch.get("title") or branch_id)),
                    "summary": {"methods": list(branch.get("methods") or [])},
                    "event_type": "proof_branch",
                    "branch_id": branch_id,
                }
            )
            next_id += 1
    return events[:MAX_PUBLIC_TRACE_EVENTS]


def public_research_record(
    record: Dict[str, object],
    *,
    api_run_id: str,
) -> Dict[str, object]:
    """Return an explicit HTTP DTO without internal verifier or provider fields."""

    def selected(source: object, fields: Tuple[str, ...]) -> Dict[str, object]:
        if not isinstance(source, dict):
            return {}
        return {
            key: copy.deepcopy(source[key])
            for key in fields
            if key in source
        }

    attempt_fields = (
        "attempt_id",
        "branch_id",
        "branch_title",
        "branch_approach",
        "branch_rationale",
        "selected",
        "source_refs",
        "status",
        "final_answer",
        "proof",
        "methods",
        "key_lemmas",
        "failure_reasons",
        "difficulties",
    )
    question_fields = (
        "question_id",
        "parent_id",
        "selected_branch_id",
        "level",
        "question",
        "relationship_to_previous",
        "simplification_reason",
        "status",
        "final_answer",
        "proof",
        "methods",
        "failure_reasons",
        "difficulties",
    )
    initial_fields = (
        "problem",
        "answer_origin",
        "answer",
        "proof",
        "methods",
        "sources_used",
        "limitations",
        "corrected_answer",
        "corrected_proof",
        "answer_zh",
        "source_page_ranges",
        "source_anchors",
        "extraction_complete",
        "extraction_failure_reason",
        "translation_performed",
        "answer_extraction",
        "active_attempt_id",
    )
    root_fields = (
        "run_id",
        "session_id",
        "project_slug",
        "created_at",
        "source_name",
        "source_summary",
        "domain",
        "keywords",
        "research_instructions",
        "question_direction_prompt",
        "target_question_difficulty",
        "live_guidance_history",
        "proof_strategy",
        "effective_proof_strategy",
        "override_reason",
        "memory_preference_titles",
        "scoring_preference_titles",
        "memory_project_record_titles",
        "memory_records_written",
        "search_status",
        "search_queries",
        "status",
        "current_stage",
        "completed_at",
    )
    payload = selected(record, root_fields)
    payload["proof_strategy"] = _requested_proof_strategy(
        record.get("proof_strategy")
    )
    payload["effective_proof_strategy"] = _effective_proof_strategy(
        record.get("effective_proof_strategy"),
        requested=payload["proof_strategy"],
    )
    payload["override_reason"] = str(
        record.get("override_reason") or ""
    )[:2_000]
    payload["live_guidance_history"] = [
        str(item).strip()[:4_000]
        for item in list(record.get("live_guidance_history") or [])[-20:]
        if str(item).strip()
    ]

    raw_initial = record.get("initial")
    initial = selected(raw_initial, initial_fields)
    if isinstance(raw_initial, dict):
        initial["verification"] = _public_verification(raw_initial.get("verification"))
        initial["correction_verification"] = _public_verification(
            raw_initial.get("correction_verification")
        )
    payload["initial"] = initial

    payload["sources"] = _public_sources(record.get("sources"))
    payload["reference_papers"] = _public_reference_papers(
        record.get("reference_papers")
    )
    payload["literature_synthesis"] = _public_literature_synthesis(
        record.get("literature_synthesis")
    )
    raw_input = record.get("input")
    input_references = (
        raw_input.get("reference_documents")
        if isinstance(raw_input, dict)
        else None
    )
    payload["input"] = {
        "proof_strategy": payload["proof_strategy"],
        "question_direction_prompt": str(
            record.get("question_direction_prompt") or ""
        ),
        "target_question_difficulty": str(
            record.get("target_question_difficulty") or "standard"
        ),
        "reference_documents": _public_reference_documents(
            input_references
            or record.get("reference_documents")
            or record.get("reference_papers")
        )
    }

    raw_scores = record.get("candidate_scores")
    payload["candidate_scores"] = [
        _public_score(item)
        for item in raw_scores
        if isinstance(item, dict)
    ] if isinstance(raw_scores, list) else []
    payload["evaluation_handoffs"] = _public_evaluation_handoffs(
        record.get("evaluation_handoffs")
    )
    raw_candidates = record.get("candidate_drafts")
    payload["candidate_drafts"] = [
        _public_candidate(item)
        for item in raw_candidates
        if isinstance(item, dict)
    ] if isinstance(raw_candidates, list) else []

    public_revisions: List[Dict[str, object]] = []
    raw_revisions = record.get("score_revisions")
    if isinstance(raw_revisions, list):
        for raw_revision in raw_revisions:
            if not isinstance(raw_revision, dict):
                continue
            revision = selected(
                raw_revision,
                (
                    "revision_id",
                    "created_at",
                    "feedback",
                    "candidate_ids",
                    "recommended_candidate_id",
                    "preference_saved",
                ),
            )
            for score_list_name in ("previous_scores", "updated_scores"):
                revision_scores = raw_revision.get(score_list_name)
                if not isinstance(revision_scores, list):
                    continue
                revision[score_list_name] = [
                    _public_score(item)
                    for item in revision_scores
                    if isinstance(item, dict)
                ]
            public_revisions.append(revision)
    payload["score_revisions"] = public_revisions

    public_questions: List[Dict[str, object]] = []
    raw_questions = record.get("research_questions")
    if isinstance(raw_questions, list):
        for raw_question in raw_questions:
            if not isinstance(raw_question, dict):
                continue
            question = selected(raw_question, question_fields)
            question["score"] = _public_score(raw_question.get("score"))
            question["verification"] = _public_verification(
                raw_question.get("verification")
            )
            raw_attempts = raw_question.get("attempts")
            attempts: List[Dict[str, object]] = []
            if isinstance(raw_attempts, list):
                for raw_attempt in raw_attempts:
                    if not isinstance(raw_attempt, dict):
                        continue
                    attempt = selected(raw_attempt, attempt_fields)
                    attempt["verification"] = _public_verification(
                        raw_attempt.get("verification")
                    )
                    attempts.append(attempt)
            question["attempts"] = attempts
            public_questions.append(question)
    payload["research_questions"] = public_questions
    for question in payload["research_questions"]:
        for attempt in list(question.get("attempts") or []):
            attempt["source_refs"] = _public_source_refs(attempt.get("source_refs"))

    payload["agent_traces"] = _public_agent_traces(record)
    payload["complexity_profile"] = _public_complexity_profile(
        record.get("complexity_profile")
    )
    graph_schema_version = str(
        record.get("proof_graph_schema_version") or ""
    )
    payload["proof_graph_schema_version"] = graph_schema_version[:200]
    payload["proof_plans"] = _public_proof_plans(
        record.get("proof_plans")
    )
    payload["route_explorations"] = _public_route_explorations(
        record.get("route_explorations")
    )
    payload["route_exploration"] = (
        copy.deepcopy(payload["route_explorations"][-1])
        if payload["route_explorations"]
        else {}
    )
    payload["execution_stats"] = _public_execution_stats(
        record.get("execution_stats")
    )

    errors = record.get("errors")
    if isinstance(errors, list) and errors:
        payload["errors"] = [
            "运行过程中记录到内部错误；具体异常仅保留在本地服务器日志中。"
        ]
    else:
        payload["errors"] = []
    payload["search"] = _search_summary(record)
    payload["report_path"] = "/api/runs/%s/report.md" % api_run_id
    payload["record_path"] = "/api/runs/%s/report.json" % api_run_id
    payload["pdf_path"] = "/api/runs/%s/report.pdf" % api_run_id
    payload["concise_pdf_path"] = (
        "/api/runs/%s/report.concise.pdf" % api_run_id
    )
    return payload


class ResearchRunManager:
    """Queue research jobs on one worker and expose safe progress snapshots."""

    def __init__(
        self,
        *,
        paths,
        pipeline_factory: PipelineFactory,
        default_project: str = "general",
    ) -> None:
        self.paths = paths
        self.pipeline_factory = pipeline_factory
        self.default_project = default_project or "general"
        self._runs: Dict[str, WebRunState] = {}
        self._condition = threading.Condition(threading.RLock())
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="andy-web-research",
        )
        self._closed = False

    def submit(
        self,
        research_input: ResearchInput,
        *,
        mode: str,
        interactive_score_review: bool = False,
    ) -> Dict[str, object]:
        """Queue one run and immediately return its public detail."""
        now = utc_now()
        web_run_id = "web-%s" % uuid.uuid4().hex
        state = WebRunState(
            run_id=web_run_id,
            research_input=research_input,
            mode=mode,
            created_at=now,
            updated_at=now,
            interactive_score_review=bool(interactive_score_review),
        )
        with self._condition:
            if self._closed:
                raise RuntimeError("Andy Web is shutting down.")
            self._runs[web_run_id] = state
            self._append_event_locked(
                state,
                stage="queued",
                status="queued",
                message="研究任务已进入队列",
                summary={"queue": "single-worker"},
                event_type="stage",
            )
            self._executor.submit(self._execute, web_run_id)
            return self._state_detail_locked(state)

    def _append_event_locked(
        self,
        state: WebRunState,
        *,
        stage: str,
        status: str,
        message: str,
        summary: Optional[Dict[str, object]] = None,
        event_type: str = "stage",
        branch_id: str = "",
        parent_id: str = "",
        tool_name: str = "",
    ) -> None:
        if (
            event_type not in {"control", "score_review", "guidance"}
            and (stage != "run" or state.current_stage in {"queued", "run"})
        ):
            state.current_stage = stage
        state.updated_at = utc_now()
        event = {
            "id": max(
                (
                    item.get("id")
                    if isinstance(item.get("id"), int)
                    and not isinstance(item.get("id"), bool)
                    else 0
                    for item in state.events
                ),
                default=0,
            )
            + 1,
            "timestamp": state.updated_at,
            "ts": state.updated_at,
            "stage": stage,
            "status": status,
            "run_status": state.status,
            "message": message,
            "summary": dict(summary or {}),
            "event_type": event_type,
        }
        if branch_id:
            event["branch_id"] = branch_id
        if parent_id:
            event["parent_id"] = parent_id
        if tool_name:
            event["tool"] = tool_name
        state.events.append(event)
        self._condition.notify_all()

    @staticmethod
    def _trace_context(
        stage: str,
        summary: Dict[str, object],
    ) -> Tuple[str, str, str]:
        """Return safe branch and tool labels for one public trace event."""
        level = summary.get("level")
        branch_id = str(
            summary.get("branch_id")
            or summary.get("selected_branch_id")
            or ""
        )[:200]
        if not branch_id and isinstance(level, int) and not isinstance(level, bool):
            branch_id = "research-level-%d" % int(level)
        parent_id = (
            "research-level-%d" % (int(level) - 1)
            if isinstance(level, int) and not isinstance(level, bool) and level > 0
            else ""
        )
        tool_by_stage = {
            "literature": "literature_retriever",
            "reference_analysis": "reference_paper_analyzer",
            "literature_synthesis": "literature_synthesizer",
            "initial_verification": "correctness_verifier",
            "initial_correction": "structured_solver",
            "question_generation": "question_generator",
            "question_refinement": "question_refiner",
            "question_scoring": "research_value_scorer",
            "route_exploration": "proof_route_explorer",
            "proof": "proof_and_verification",
            "proof_graph": "proof_graph_executor",
            "proof_planning": "proof_graph_planner",
            "proof_node": "proof_node_generator",
            "proof_node_verification": "proof_node_verifier",
            "proof_assembly": "proof_assembler",
            "proof_final_verification": "correctness_verifier",
            "proof_research": "controlled_proof_agent",
            "proof_verification": "correctness_verifier",
            "proof_repair": "proof_corrector",
            "simplification": "problem_simplifier",
            "question_simplification": "problem_simplifier",
            "report": "report_renderer",
            "memory": "structured_research_memory",
        }
        return branch_id, parent_id, tool_by_stage.get(stage, "")

    @staticmethod
    def _public_progress_summary(payload: Dict[str, object]) -> Dict[str, object]:
        """Allow only explicit stage-result fields from pipeline callbacks."""
        summary: Dict[str, object] = {}
        if isinstance(payload.get("passed"), bool):
            summary["passed"] = payload["passed"]
        for key in (
            "verification_passed",
            "final_answer_available",
            "finalization",
            "is_frozen",
            "infrastructure_error",
        ):
            if isinstance(payload.get(key), bool):
                summary[key] = payload[key]
        if payload.get("answer_origin") in {"provided", "pdf_source", "generated"}:
            summary["answer_origin"] = payload["answer_origin"]
        for key in (
            "source_count",
            "accepted_count",
            "level",
            "preference_count",
            "project_memory_count",
            "memory_records_written",
            "branch_count",
            "guidance_count",
            "model_round",
            "model_rounds",
            "tool_rounds",
            "executed_tool_calls",
            "refinement_round",
            "graph_revision",
            "local_attempt",
            "planning_revision",
            "final_round",
            "guidance_version",
            "route_count",
        ):
            value = payload.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                summary[key] = value
        for key in (
            "branch_id",
            "branch_title",
            "branch_approach",
            "branch_rationale",
            "selected_branch_id",
            "selected_status",
            "stop_reason",
            "reasoning_kind",
            "reasoning_activity",
            "reasoning_title",
            "reasoning_conclusion",
            "tool_name",
            "tool_status",
            "stream_channel",
            "stream_delta",
            "reasoning_delta",
            "stream_notice",
            "guidance_checkpoint",
            "guidance_text",
            "reviewer_id",
            "dimension",
            "dimension_label",
            "verification_verdict",
            "verification_rationale",
            "verification_conclusion",
            "verification_error",
            "question",
            "final_answer",
            "final_proof",
            "domain",
            "subject_kind",
            "subject_id",
            "subject_title",
            "verification_target",
            "verification_focus",
            "phase",
            "conclusion",
            "candidate_id",
            "event_type",
            "action",
            "plan_id",
            "question_id",
            "node_id",
            "node_status",
            "cache_status",
            "failure_kind",
            "branch_status",
            "branch_role",
            "exploration_id",
            "selected_route_id",
            "selection_reason",
            "proof_strategy",
            "effective_proof_strategy",
            "override_reason",
        ):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                if key == "final_proof":
                    limit = 40_000
                elif key == "final_answer":
                    limit = 20_000
                elif key in {
                    "reasoning_conclusion",
                    "stream_delta",
                    "reasoning_delta",
                    "guidance_text",
                    "verification_rationale",
                    "verification_conclusion",
                }:
                    limit = 8_000
                else:
                    limit = 2_000
                summary[key] = value[:limit]
        reasoning_steps = payload.get("reasoning_steps")
        if isinstance(reasoning_steps, list):
            summary["reasoning_steps"] = [
                str(item)[:2_000]
                for item in reasoning_steps[:12]
                if str(item).strip()
            ]
        loaded_skills = payload.get("loaded_skills")
        if isinstance(loaded_skills, list):
            summary["loaded_skills"] = [
                str(item)[:200]
                for item in loaded_skills[:12]
                if str(item).strip()
            ]
        for source_key, public_key in (
            ("verification_errors", "verification_errors"),
            ("verification_dimensions", "verification_dimensions"),
            ("final_methods", "final_methods"),
            ("keywords", "keywords"),
            ("gate_failures", "gate_failures"),
            ("required_refinements", "required_refinements"),
            ("dependency_ids", "dependency_ids"),
            ("topological_order", "topological_order"),
            ("invalidated_node_ids", "invalidated_node_ids"),
        ):
            values = payload.get(source_key)
            if isinstance(values, list):
                summary[public_key] = [
                    str(item)[:2_000]
                    for item in values[:20]
                    if str(item).strip()
                ]
        raw_sources = payload.get("sources")
        if isinstance(raw_sources, list):
            summary["sources"] = _public_sources(raw_sources)
        raw_candidates = payload.get("candidate_drafts")
        if not isinstance(raw_candidates, list):
            raw_candidates = payload.get("candidates")
        if isinstance(raw_candidates, list):
            summary["candidate_drafts"] = [
                _public_candidate(item)
                for item in raw_candidates[:20]
                if isinstance(item, dict)
            ]
        if isinstance(payload.get("complexity_profile"), dict):
            summary["complexity_profile"] = _public_complexity_profile(
                payload.get("complexity_profile")
            )
        if isinstance(payload.get("proof_graph_schema_version"), str):
            summary["proof_graph_schema_version"] = str(
                payload.get("proof_graph_schema_version") or ""
            )[:200]
        if isinstance(payload.get("proof_plans"), list):
            summary["proof_plans"] = _public_proof_plans(
                payload.get("proof_plans")
            )
        if isinstance(payload.get("proof_plan"), dict):
            public_plan = _public_proof_plan(payload.get("proof_plan"))
            if public_plan:
                summary["proof_plan"] = public_plan
                summary["proof_plans"] = [public_plan]
        if isinstance(payload.get("exploration"), dict):
            public_exploration = _public_route_exploration(
                payload.get("exploration")
            )
            if public_exploration:
                summary["route_exploration"] = public_exploration
                summary["route_explorations"] = [public_exploration]
        if isinstance(payload.get("execution_stats"), dict):
            summary["execution_stats"] = _public_execution_stats(
                payload.get("execution_stats")
            )
        raw_scores = payload.get("scores")
        if isinstance(raw_scores, list):
            summary["scores"] = []
            for item in raw_scores[:20]:
                if not isinstance(item, dict):
                    continue
                public_score = _public_score(item)
                # Live score cards need every dimension reason, but the
                # provider's free-form aggregate rationale may contain
                # unreviewed internal material. The completed record still
                # exposes its separately sanitized report value.
                public_score.pop("rationale", None)
                summary["scores"].append(public_score)
        raw_score = payload.get("score")
        if isinstance(raw_score, dict):
            public_score = _public_score(raw_score)
            public_score.pop("rationale", None)
            summary["score"] = public_score
        if payload.get("proof_status") in {
            "verified",
            "failed",
            "partial",
            "verification_failed",
            "score_rejected",
            "solved",
            "execution_failed",
        }:
            summary["proof_status"] = payload["proof_status"]
        if payload.get("report_path"):
            summary["report_available"] = True
        return summary

    @staticmethod
    def _proof_plan_checkpoint_rank(plan: Dict[str, object]) -> tuple[int, int, int]:
        """Rank public/internal graph snapshots without trusting list order."""

        nodes = [
            item
            for item in list(plan.get("nodes") or [])
            if isinstance(item, dict)
        ]
        revision_count = sum(
            len(
                [
                    revision
                    for revision in list(node.get("revisions") or [])
                    if isinstance(revision, dict)
                ]
            )
            for node in nodes
        )
        proof_chars = sum(
            len(str(revision.get("proof") or ""))
            for node in nodes
            for revision in list(node.get("revisions") or [])
            if isinstance(revision, dict)
        )
        return (
            int(plan.get("graph_revision", 0) or 0),
            revision_count,
            proof_chars,
        )

    @classmethod
    def _merge_proof_plan_snapshots(
        cls,
        *collections: object,
    ) -> List[Dict[str, object]]:
        """Keep the newest checkpoint for every proof graph identity."""

        order: List[str] = []
        selected: Dict[str, Dict[str, object]] = {}
        for collection in collections:
            for raw in list(collection or []):
                if not isinstance(raw, dict):
                    continue
                plan = copy.deepcopy(raw)
                identity = str(
                    plan.get("plan_id")
                    or plan.get("question_id")
                    or ""
                ).strip()
                if not identity:
                    continue
                if identity not in order:
                    order.append(identity)
                current = selected.get(identity)
                if (
                    current is None
                    or cls._proof_plan_checkpoint_rank(plan)
                    > cls._proof_plan_checkpoint_rank(current)
                ):
                    selected[identity] = plan
        return [selected[identity] for identity in order if identity in selected]

    @classmethod
    def _restore_trace_proof_checkpoints(
        cls,
        record: Dict[str, object],
    ) -> Dict[str, object]:
        """Recover graph state when a Web failure raced a pipeline checkpoint.

        Every proof-graph milestone already carries a bounded, credential-free
        graph snapshot.  A terminal Web write must not discard that newer
        snapshot merely because an older disk record won a write race.
        """

        restored = copy.deepcopy(record)
        trace_plans: List[Dict[str, object]] = []
        for event in list(restored.get("public_trace_events") or []):
            if not isinstance(event, dict):
                continue
            summary = event.get("summary")
            if not isinstance(summary, dict):
                continue
            plan = summary.get("proof_plan")
            if isinstance(plan, dict):
                trace_plans.append(plan)
            plans = summary.get("proof_plans")
            if isinstance(plans, list):
                trace_plans.extend(
                    item for item in plans if isinstance(item, dict)
                )
        merged = cls._merge_proof_plan_snapshots(
            restored.get("proof_plans"),
            trace_plans,
        )
        if merged:
            restored["proof_plans"] = merged
        return restored

    @classmethod
    def _merge_live_checkpoint(
        cls,
        record: Dict[str, object],
        live: Dict[str, object],
    ) -> Dict[str, object]:
        """Merge durable stage products without replacing older rich fields."""

        merged = copy.deepcopy(record)
        identities = {
            "candidate_drafts": ("candidate_id", "question"),
            "candidate_scores": ("candidate_id", "revision"),
            "evaluation_handoffs": ("handoff_id",),
            "research_questions": ("question_id",),
            "sources": ("source_id", "url"),
            "route_explorations": ("exploration_id", "question_id"),
        }
        for key, identity_fields in identities.items():
            prior = [
                copy.deepcopy(item)
                for item in list(merged.get(key) or [])
                if isinstance(item, dict)
            ]
            incoming = [
                copy.deepcopy(item)
                for item in list(live.get(key) or [])
                if isinstance(item, dict)
            ]
            if not incoming:
                continue

            def identity(item: Dict[str, object]) -> tuple[str, ...]:
                values = tuple(
                    str(item.get(field) or "") for field in identity_fields
                )
                return values if any(values) else (repr(sorted(item.items())),)

            incoming_by_id = {identity(item): item for item in incoming}
            combined = [
                item for item in prior if identity(item) not in incoming_by_id
            ]
            combined.extend(incoming)
            merged[key] = combined
        if isinstance(live.get("execution_stats"), dict):
            merged["execution_stats"] = copy.deepcopy(live["execution_stats"])
        plans = cls._merge_proof_plan_snapshots(
            merged.get("proof_plans"),
            live.get("proof_plans"),
        )
        if plans:
            merged["proof_plans"] = plans
        return cls._restore_trace_proof_checkpoints(merged)

    @staticmethod
    def _update_live_result_locked(
        state: WebRunState,
        *,
        stage: str,
        summary: Dict[str, object],
    ) -> None:
        """Retain completed stage products before the final pipeline result exists."""
        live = state.live_result
        live.setdefault("run_id", state.run_id)
        live.setdefault("project_slug", state.research_input.project_slug)
        live.setdefault("created_at", state.created_at)
        live.setdefault("source_name", state.research_input.source_name)
        live.setdefault("source_summary", "")
        live.setdefault("research_instructions", state.research_input.research_instructions)
        live.setdefault(
            "question_direction_prompt",
            state.research_input.question_direction_prompt,
        )
        live.setdefault(
            "target_question_difficulty",
            state.research_input.target_question_difficulty,
        )
        live.setdefault("proof_strategy", state.research_input.proof_strategy)
        live.setdefault(
            "initial",
            {
                "problem": state.research_input.problem,
                "answer_origin": (
                    "provided"
                    if state.research_input.provided_answer
                    else "generated"
                ),
                "answer": state.research_input.provided_answer,
                "proof": state.research_input.provided_answer,
                "verification": {},
                "corrected_answer": "",
                "corrected_proof": "",
                "correction_verification": {},
            },
        )
        live["current_stage"] = stage
        live["status"] = state.status
        for key in (
            "domain",
            "keywords",
            "sources",
            "candidate_drafts",
            "complexity_profile",
            "proof_graph_schema_version",
            "execution_stats",
            "proof_strategy",
            "effective_proof_strategy",
            "override_reason",
        ):
            value = summary.get(key)
            if value not in (None, "", []):
                live[key] = copy.deepcopy(value)
        if isinstance(summary.get("proof_plans"), list):
            incoming_plans = [
                copy.deepcopy(item)
                for item in summary["proof_plans"]
                if isinstance(item, dict)
            ]
            existing_plans = [
                copy.deepcopy(item)
                for item in list(live.get("proof_plans") or [])
                if isinstance(item, dict)
            ]
            for incoming in incoming_plans:
                identity = str(
                    incoming.get("plan_id")
                    or incoming.get("question_id")
                    or ""
                )
                existing_plans = [
                    item
                    for item in existing_plans
                    if str(
                        item.get("plan_id")
                        or item.get("question_id")
                        or ""
                    )
                    != identity
                ]
                existing_plans.append(incoming)
            if existing_plans:
                live["proof_plans"] = existing_plans
        if isinstance(summary.get("route_explorations"), list):
            incoming_explorations = [
                copy.deepcopy(item)
                for item in summary["route_explorations"]
                if isinstance(item, dict)
            ]
            existing_explorations = [
                copy.deepcopy(item)
                for item in list(live.get("route_explorations") or [])
                if isinstance(item, dict)
            ]
            for incoming in incoming_explorations:
                identity = str(
                    incoming.get("exploration_id")
                    or incoming.get("question_id")
                    or ""
                )
                existing_explorations = [
                    item
                    for item in existing_explorations
                    if str(
                        item.get("exploration_id")
                        or item.get("question_id")
                        or ""
                    )
                    != identity
                ]
                existing_explorations.append(incoming)
            if existing_explorations:
                live["route_explorations"] = existing_explorations
        if isinstance(summary.get("scores"), list) and summary["scores"]:
            live["candidate_scores"] = copy.deepcopy(summary["scores"])
        elif isinstance(summary.get("score"), dict) and summary["score"]:
            scores = [
                dict(item)
                for item in list(live.get("candidate_scores") or [])
                if isinstance(item, dict)
            ]
            new_score = dict(summary["score"])
            identity = (
                str(new_score.get("candidate_id") or ""),
                int(new_score.get("revision", 0) or 0),
            )
            scores = [
                item
                for item in scores
                if (
                    str(item.get("candidate_id") or ""),
                    int(item.get("revision", 0) or 0),
                )
                != identity
            ]
            scores.append(new_score)
            live["candidate_scores"] = scores
        if summary.get("final_answer_available") and summary.get("final_answer"):
            initial = dict(live.get("initial") or {})
            initial.update(
                {
                    "answer_origin": str(
                        summary.get("answer_origin")
                        or initial.get("answer_origin")
                        or "generated"
                    ),
                    "answer": str(summary.get("final_answer") or ""),
                    "proof": str(summary.get("final_proof") or ""),
                    "methods": list(summary.get("final_methods") or []),
                    "verification": {
                        "passed": True,
                        "summary": str(
                            summary.get("verification_conclusion") or ""
                        ),
                    },
                }
            )
            live["initial"] = initial

    def _on_progress(self, web_run_id: str, payload: Dict[str, object]) -> None:
        with self._condition:
            state = self._runs.get(web_run_id)
            if state is None:
                return
            stage = str(payload.get("stage") or "research")
            if stage not in PUBLIC_STAGE_LABELS:
                stage = "research"
            status = str(payload.get("status") or "running")
            if status not in PUBLIC_STATUS_LABELS:
                status = "running"
            summary = self._public_progress_summary(payload)
            self._update_live_result_locked(
                state,
                stage=stage,
                summary=summary,
            )
            supplied_message = str(payload.get("message") or "").strip()
            message = (
                supplied_message[:1_000]
                if supplied_message
                else "%s：%s"
                % (
                    PUBLIC_STAGE_LABELS[stage],
                    PUBLIC_STATUS_LABELS[status],
                )
            )
            branch_id, parent_id, tool_name = self._trace_context(stage, summary)
            payload_event_type = str(payload.get("event_type") or "")
            event_type = (
                payload_event_type
                if payload_event_type in {"proof_graph", "route_exploration"}
                else ("tool" if tool_name else "stage")
            )
            self._append_event_locked(
                state,
                stage=stage,
                status=status,
                message=message,
                summary=summary,
                event_type=event_type,
                branch_id=branch_id,
                parent_id=parent_id,
                tool_name=tool_name,
            )
            if state.pause_requested and state.status not in TERMINAL_STATUSES:
                state.pause_effective = True
                state.status = "paused"
                self._append_event_locked(
                    state,
                    stage=state.current_stage,
                    status="paused",
                    message="研究已在阶段边界暂停",
                    summary={"pause_effective": True},
                    event_type="control",
                )
                while (
                    state.pause_requested
                    and not self._closed
                    and state.status not in TERMINAL_STATUSES
                ):
                    self._condition.wait()
                state.pause_effective = False

    def _score_review_callback(
        self,
        web_run_id: str,
        run: ResearchRun,
    ) -> Dict[str, object]:
        """Block the research worker at the scoring checkpoint for user review."""
        with self._condition:
            state = self._runs.get(web_run_id)
            if state is None or not state.interactive_score_review or self._closed:
                return {"action": "continue"}
            state.result = run.to_dict()
            state.research_run_id = str(run.run_id or "")
            state.current_stage = "question_scoring"
            state.status = "awaiting_review"
            state.review_round += 1
            state.review_decision = None
            self._append_event_locked(
                state,
                stage="score_review",
                status="awaiting_review",
                message="评分已完成，等待用户审阅",
                summary={
                    "review_round": state.review_round,
                    "candidate_count": len(run.candidate_scores),
                },
                event_type="score_review",
                tool_name="research_value_scorer",
            )
            while state.review_decision is None and not self._closed:
                self._condition.wait()
            if self._closed:
                state.status = "running"
                return {"action": "continue"}
            decision = dict(state.review_decision or {"action": "continue"})
            state.review_decision = None
            return decision

    def _live_state_locked(self, run_id: str) -> Optional[WebRunState]:
        state = self._runs.get(run_id)
        if state is not None:
            return state
        return next(
            (
                candidate
                for candidate in self._runs.values()
                if candidate.research_run_id == run_id
            ),
            None,
        )

    def _consume_live_guidance(self, web_run_id: str) -> List[str]:
        """Return and mark only guidance not consumed at an earlier checkpoint."""
        with self._condition:
            state = self._runs.get(web_run_id)
            if (
                state is None
                or state.status in TERMINAL_STATUSES
                or not state.pending_guidance
            ):
                return []
            pending = list(state.pending_guidance)
            state.pending_guidance.clear()
            applied_at = utc_now()
            for entry in pending:
                entry["applied_at"] = applied_at
                entry["status"] = "applied"
            self._append_event_locked(
                state,
                stage="guidance",
                status="applied",
                message="追加引导已注入后续模型轮次",
                summary={
                    "guidance_count": len(pending),
                    "guidance_revision": len(state.guidance_entries),
                },
                event_type="guidance",
            )
            return [str(entry.get("prompt") or "") for entry in pending]

    @staticmethod
    def _close_pending_guidance_locked(state: WebRunState) -> None:
        """Mark guidance honestly when a run ends before another model call."""
        for entry in state.pending_guidance:
            entry["status"] = "not_applied"
        state.pending_guidance.clear()

    def submit_guidance(
        self,
        run_id: str,
        *,
        prompt: str,
    ) -> Dict[str, object]:
        """Queue user guidance for the next model checkpoint of a live run."""
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise ValueError("prompt is required")
        if len(clean_prompt) > 4_000:
            raise ValueError("prompt must not exceed 4,000 characters")
        with self._condition:
            state = self._live_state_locked(run_id)
            if state is None:
                raise RunNotFound(run_id)
            if state.status in TERMINAL_STATUSES:
                raise RunControlError(
                    "Completed runs cannot accept additional guidance."
                )
            if state.current_stage == "report":
                raise RunControlError(
                    "This run has no remaining model round for additional guidance."
                )
            if len(state.guidance_entries) >= MAX_LIVE_GUIDANCE_ITEMS:
                raise RunControlError(
                    "This run has reached the live-guidance update limit."
                )
            current_chars = sum(
                len(str(entry.get("prompt") or ""))
                for entry in state.guidance_entries
            )
            if current_chars + len(clean_prompt) > MAX_LIVE_GUIDANCE_CHARS:
                raise RunControlError(
                    "Live guidance exceeds the 20,000 character run limit."
                )
            submitted_at = utc_now()
            entry: Dict[str, object] = {
                "id": len(state.guidance_entries) + 1,
                "prompt": clean_prompt,
                "submitted_at": submitted_at,
                "applied_at": "",
                "status": "pending",
            }
            state.guidance_entries.append(entry)
            state.pending_guidance.append(entry)
            self._append_event_locked(
                state,
                stage="guidance",
                status="submitted",
                message="追加引导已接收，将在后续模型轮次生效",
                summary={
                    "guidance_revision": len(state.guidance_entries),
                    "pending_count": len(state.pending_guidance),
                },
                event_type="guidance",
            )
            return self._state_detail_locked(state)

    def pause_run(self, run_id: str) -> Dict[str, object]:
        """Request a cooperative pause at the next public stage boundary."""
        with self._condition:
            state = self._live_state_locked(run_id)
            if state is None:
                raise RunNotFound(run_id)
            if state.status in TERMINAL_STATUSES:
                raise RunControlError("Completed runs cannot be paused.")
            if state.status == "awaiting_review":
                return self._state_detail_locked(state)
            if not state.pause_requested:
                state.pause_requested = True
                state.status = "paused"
                self._append_event_locked(
                    state,
                    stage=state.current_stage,
                    status="paused",
                    message="暂停请求已记录；当前步骤结束后生效",
                    summary={"pause_effective": state.pause_effective},
                    event_type="control",
                )
            return self._state_detail_locked(state)

    def resume_run(self, run_id: str) -> Dict[str, object]:
        """Resume a manually paused run without bypassing score review."""
        with self._condition:
            state = self._live_state_locked(run_id)
            if state is None:
                raise RunNotFound(run_id)
            if state.status in TERMINAL_STATUSES:
                raise RunControlError("Completed runs cannot be resumed.")
            if state.status == "awaiting_review":
                raise RunControlError(
                    "Use the score-review action to continue this run."
                )
            if state.pause_requested or state.status == "paused":
                state.pause_requested = False
                state.pause_effective = False
                state.status = (
                    "queued" if state.current_stage == "queued" else "running"
                )
                self._append_event_locked(
                    state,
                    stage=state.current_stage,
                    status="running",
                    message="研究任务已恢复",
                    summary={"pause_effective": False},
                    event_type="control",
                )
                self._condition.notify_all()
            return self._state_detail_locked(state)

    @staticmethod
    def _research_input_from_record(record: Dict[str, object]) -> ResearchInput:
        """Rebuild persisted inputs, including page-aware extraction checkpoints."""
        initial = _mapping(record.get("initial"))
        source_document = _mapping(record.get("source_document"))
        restored_document = document_from_payload(
            source_document,
            filename=str(record.get("source_name") or "upload"),
        )
        return ResearchInput(
            problem=str(initial.get("problem") or ""),
            provided_answer=(
                str(initial.get("answer") or "")
                if str(initial.get("answer_origin") or "") == "provided"
                else ""
            ),
            source_text=restored_document.text,
            source_name=str(record.get("source_name") or ""),
            source_document=source_document,
            project_slug=str(record.get("project_slug") or "general"),
            max_simplifications=int(record.get("max_simplifications", 2) or 2),
            research_instructions=str(record.get("research_instructions") or ""),
            question_direction_prompt=str(
                record.get("question_direction_prompt") or ""
            ),
            target_question_difficulty=str(
                record.get("target_question_difficulty") or "standard"
            ),
            proof_strategy=_requested_proof_strategy(
                record.get("proof_strategy")
            ),
        )

    def retry_run(self, run_id: str) -> Dict[str, object]:
        """Queue a failed checkpoint retry without changing pause semantics."""
        with self._condition:
            state = self._live_state_locked(run_id)
            record: Optional[Dict[str, object]] = None
            if state is not None:
                if state.status != "failed":
                    raise RunControlError(
                        "Only a failed research run can be retried from a checkpoint."
                    )
                record = dict(state.result or {})
            else:
                disk = self._find_disk_record(run_id)
                if disk is None:
                    raise RunNotFound(run_id)
                record = dict(disk[0])
            record = self._restore_trace_proof_checkpoints(record)
            if state is not None:
                state.result = copy.deepcopy(record)
                state.live_result = copy.deepcopy(record)
            retry_stage = _retry_stage(record)
            if not retry_stage:
                raise RunControlError(
                    "This failed run has no safe persisted checkpoint to retry."
                )
            if state is None:
                research_run_id = str(record.get("run_id") or run_id)
                state = WebRunState(
                    run_id=research_run_id,
                    research_input=self._research_input_from_record(record),
                    mode="research",
                    created_at=str(record.get("created_at") or utc_now()),
                    updated_at=utc_now(),
                    status="failed",
                    current_stage=str(record.get("current_stage") or retry_stage),
                    research_run_id=research_run_id,
                    result=record,
                    events=_bounded_trace_events(
                        record.get("public_trace_events")
                    ),
                    live_result=copy.deepcopy(record),
                )
                self._runs[state.run_id] = state
            state.pause_requested = False
            state.pause_effective = False
            state.review_decision = None
            state.error = ""
            state.status = "queued"
            state.current_stage = retry_stage
            self._append_event_locked(
                state,
                stage=retry_stage,
                status="queued",
                message="失败任务已从检查点重新进入队列",
                summary={
                    "retry_from_stage": retry_stage,
                    "failed_stage": str(record.get("current_stage") or ""),
                },
                event_type="control",
            )
            retry_record = copy.deepcopy(record)
            # Queue/run state belongs to WebRunState.  The pipeline checkpoint
            # must remain a failed ResearchRun or retry_stage_for will correctly
            # reject it before any model call.  Keep the two state machines
            # isolated even when the public record object is updated in place.
            retry_record["status"] = "failed"
            self._executor.submit(self._execute, state.run_id, retry_record)
            return self._state_detail_locked(state)

    def submit_score_review(
        self,
        run_id: str,
        *,
        action: str,
        feedback: str = "",
        candidate_ids: Optional[List[str]] = None,
    ) -> Dict[str, object]:
        """Release one live score checkpoint with continue or rescore feedback."""
        clean_action = str(action or "").strip().casefold()
        clean_feedback = str(feedback or "").strip()
        requested_ids = [
            str(item).strip()
            for item in list(candidate_ids or [])
            if str(item).strip()
        ]
        if clean_action not in {"continue", "rescore"}:
            raise ValueError("action must be continue or rescore")
        if clean_action == "rescore" and not clean_feedback:
            raise ValueError("feedback is required when action is rescore")
        with self._condition:
            state = self._live_state_locked(run_id)
            if state is None:
                raise RunNotFound(run_id)
            if state.status != "awaiting_review" or state.review_decision is not None:
                raise RunControlError(
                    "This run is not waiting for a score-review decision."
                )
            available_ids = {
                str(item.get("candidate_id") or "")
                for item in list((state.result or {}).get("candidate_scores") or [])
                if isinstance(item, dict)
            }
            if requested_ids and not set(requested_ids).issubset(available_ids):
                raise ValueError("candidate_ids contains an unknown candidate")
            decision: Dict[str, object] = {"action": clean_action}
            if clean_action == "rescore":
                decision["feedback"] = clean_feedback
                if requested_ids:
                    decision["candidate_ids"] = requested_ids
                state.last_score_feedback = clean_feedback
                state.status = "rescoring"
                message = "评分偏好已提交，正在同一 Run 重新评分"
            else:
                state.status = "running"
                message = "当前评分已接受，研究继续"
            state.review_decision = decision
            self._append_event_locked(
                state,
                stage="score_review",
                status="submitted",
                message=message,
                summary={
                    "action": clean_action,
                    "review_round": state.review_round,
                    "candidate_count": len(requested_ids) or len(available_ids),
                },
                event_type="score_review",
                tool_name="research_value_scorer",
            )
            self._condition.notify_all()
            return self._state_detail_locked(state)

    @staticmethod
    def _read_record(path: Path) -> Optional[Dict[str, object]]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        return payload if isinstance(payload, dict) and payload.get("run_id") else None

    def _partial_record_from_exception(
        self,
        exc: Exception,
        project_slug: str,
    ) -> Optional[Dict[str, object]]:
        """Resolve the exact partial record named by a pipeline failure."""
        marker = "Partial report:"
        message = str(exc)
        if marker not in message:
            return None
        raw_report_path = message.split(marker, 1)[1].strip()
        if not raw_report_path:
            return None
        try:
            report_path = Path(raw_report_path).resolve()
            project_dir = self.paths.project_dir(project_slug).resolve()
        except OSError:
            return None
        suffix = "-andy-research-report.md"
        if report_path.parent != project_dir / "reports" or not report_path.name.endswith(suffix):
            return None
        research_run_id = report_path.name[: -len(suffix)]
        record_path = project_dir / "research_runs" / ("%s.json" % research_run_id)
        record = self._read_record(record_path)
        if record is None:
            return None
        if (
            str(record.get("run_id") or "") != research_run_id
            or str(record.get("project_slug") or "") != project_slug
        ):
            return None
        return record

    @staticmethod
    def _public_error(exc: Exception) -> str:
        messages: List[str] = []
        current: Optional[BaseException] = exc
        for _depth in range(8):
            if current is None:
                break
            messages.append(str(current))
            current = current.__cause__ or current.__context__
        diagnostic = "\n".join(messages).casefold()
        if "insufficient balance" in diagnostic or "402" in diagnostic:
            return (
                "DeepSeek API 余额不足（HTTP 402），原问题尚未开始生成答案。"
                "请充值或更换可用模型/API 后重试。"
            )
        if "401" in diagnostic or "unauthorized" in diagnostic:
            return "模型 API 密钥无效或已失效（HTTP 401），请检查后重试。"
        if "429" in diagnostic or "rate limit" in diagnostic:
            return "模型 API 当前触发限流（HTTP 429），请稍后重试。"
        if "timed out" in diagnostic or "timeout" in diagnostic:
            return "模型 API 调用超时，原问题求解未完成，请检查网络或模型服务。"
        return "研究任务执行失败。请检查本地模型配置或服务器日志后重试。"

    def _persist_public_trace_locked(
        self,
        state: WebRunState,
        record: Dict[str, object],
    ) -> None:
        """Persist the bounded public timeline so task switching is lossless."""
        record["public_trace_events"] = _bounded_trace_events(state.events)
        if state.status in TERMINAL_STATUSES and not record.get("completed_at"):
            record["completed_at"] = state.updated_at
        try:
            record_path = self._record_artifact(record, "json")
            if record_path is not None:
                write_json(record_path, record)
        except Exception:
            LOGGER.warning(
                "Could not persist public trace for Andy run %s",
                state.run_id,
            )

    def _execute(
        self,
        web_run_id: str,
        retry_record: Optional[Dict[str, object]] = None,
    ) -> None:
        with self._condition:
            state = self._runs.get(web_run_id)
            if state is None:
                return
            while state.pause_requested and not self._closed:
                state.pause_effective = True
                state.status = "paused"
                self._condition.wait()
            if self._closed:
                return
            state.pause_effective = False
            state.status = "running"
            self._append_event_locked(
                state,
                stage="run",
                status="running",
                message=(
                    "Andy 已从失败检查点继续处理研究任务"
                    if retry_record is not None
                    else "Andy 已开始处理研究任务"
                ),
            )
            research_input = state.research_input
            project_slug = research_input.project_slug

        try:
            pipeline = self.pipeline_factory()
            set_guidance_provider = getattr(
                pipeline,
                "set_live_guidance_provider",
                None,
            )
            if callable(set_guidance_provider):
                set_guidance_provider(
                    lambda: self._consume_live_guidance(web_run_id)
                )
            run_kwargs = {
                "progress": lambda event: self._on_progress(
                    web_run_id,
                    dict(event or {}),
                ),
            }
            runner = (
                getattr(pipeline, "retry_failed", None)
                if retry_record is not None
                else pipeline.run
            )
            if not callable(runner):
                raise RuntimeError(
                    "The configured research pipeline does not support checkpoint retry."
                )
            try:
                supports_score_review = (
                    "score_review" in inspect.signature(runner).parameters
                )
            except (TypeError, ValueError):
                supports_score_review = False
            if supports_score_review:
                run_kwargs["score_review"] = lambda run: self._score_review_callback(
                    web_run_id,
                    run,
                )
            if retry_record is not None:
                result = runner(
                    ResearchRun.from_dict(retry_record),
                    research_input,
                    **run_kwargs,
                )
            else:
                result = runner(research_input, **run_kwargs)
        except Exception as exc:
            # Keep the full local traceback for checkpoint-resume diagnostics.
            # The public response remains sanitized by ``_public_error`` below,
            # so provider credentials and local implementation details are not
            # exposed to the browser.
            LOGGER.exception(
                "Andy Web research job %s failed with %s",
                web_run_id,
                exc.__class__.__name__,
            )
            partial_record = self._partial_record_from_exception(exc, project_slug)
            latest_disk_record: Optional[Dict[str, object]] = None
            if retry_record is not None:
                retry_run_id = str(retry_record.get("run_id") or web_run_id)
                disk = self._find_disk_record(retry_run_id)
                if disk is not None:
                    latest_disk_record = dict(disk[0])
            with self._condition:
                state = self._runs.get(web_run_id)
                if state is None:
                    return
                live = dict(state.live_result or {})
                checkpoint_record = partial_record or latest_disk_record
                if checkpoint_record is None:
                    checkpoint_record = copy.deepcopy(
                        state.result or retry_record or state.live_result or {}
                    )
                    # Preserve any stage product that reached the public live
                    # projection when no pipeline record could be written.
                    for key in (
                        "candidate_drafts",
                        "candidate_scores",
                        "evaluation_handoffs",
                        "research_questions",
                        "sources",
                        "proof_plans",
                        "retry_checkpoint",
                        "execution_stats",
                    ):
                        if live.get(key) not in (None, "", []):
                            checkpoint_record[key] = copy.deepcopy(live[key])
                if checkpoint_record:
                    checkpoint_record = self._merge_live_checkpoint(
                        checkpoint_record,
                        live,
                    )
                    checkpoint_record["status"] = "failed"
                    checkpoint_record["current_stage"] = str(
                        checkpoint_record.get("current_stage")
                        or state.current_stage
                        or "run"
                    )
                    checkpoint_record["completed_at"] = utc_now()
                    errors = [
                        str(item)
                        for item in list(checkpoint_record.get("errors") or [])
                    ]
                    public_error = self._public_error(exc)
                    if public_error not in errors:
                        errors.append(public_error)
                    checkpoint_record["errors"] = errors
                    state.result = checkpoint_record
                    state.live_result = copy.deepcopy(checkpoint_record)
                    state.research_run_id = str(
                        checkpoint_record.get("run_id") or state.research_run_id
                    )
                state.pause_requested = False
                state.pause_effective = False
                state.review_decision = None
                self._close_pending_guidance_locked(state)
                state.status = "failed"
                state.error = self._public_error(exc)
                self._append_event_locked(
                    state,
                    stage="run",
                    status="failed",
                    message="研究任务未能完成",
                    summary={
                        "partial_report_available": bool(checkpoint_record),
                    },
                )
                if checkpoint_record:
                    self._persist_public_trace_locked(state, checkpoint_record)
            return

        record = result.to_dict() if isinstance(result, ResearchRun) else dict(result)
        with self._condition:
            state = self._runs.get(web_run_id)
            if state is None:
                return
            state.result = record
            state.research_run_id = str(record.get("run_id") or "")
            state.pause_requested = False
            state.pause_effective = False
            state.review_decision = None
            self._close_pending_guidance_locked(state)
            state.status = str(record.get("status") or "completed")
            if state.status not in TERMINAL_STATUSES:
                state.status = "completed"
            self._append_event_locked(
                state,
                stage="run",
                status=state.status,
                message="研究任务已完成" if state.status == "completed" else "研究任务未能完成",
                summary=_result_summary(record),
            )
            self._persist_public_trace_locked(state, record)

    @staticmethod
    def _interaction_summary_locked(state: WebRunState) -> Dict[str, object]:
        terminal = state.status in TERMINAL_STATUSES
        record = state.result or state.live_result
        retry_stage = _retry_stage(record) if state.status == "failed" else ""
        if state.status == "failed":
            control_note = "任务已停止；失败位置、公开进度和错误原因保留在下方。"
        elif state.status == "completed":
            control_note = "任务已经完成，公开推导可点击展开复核。"
        elif state.status == "paused":
            control_note = "任务已在安全的阶段边界暂停。"
        elif state.status == "awaiting_review":
            control_note = "任务正在等待研究者确认或修正新问题评分。"
        else:
            control_note = "暂停在当前模型或工具调用结束后的阶段边界生效。"
        return {
            "control": {
                "can_pause": not terminal
                and state.status not in {"paused", "awaiting_review", "rescoring"},
                "can_resume": not terminal
                and state.status == "paused",
                "can_retry": bool(retry_stage),
                "retry_stage": retry_stage,
                "retry_note": (
                    "将保留已完成内容，并从失败检查点继续。"
                    if retry_stage
                    else ""
                ),
                "pause_requested": state.pause_requested,
                "pause_effective": state.pause_effective,
                "note": control_note,
            },
            "score_review": {
                "enabled": state.interactive_score_review,
                "status": (
                    "awaiting_review"
                    if state.status == "awaiting_review"
                    else (
                        "rescoring"
                        if state.status == "rescoring"
                        else "inactive"
                    )
                ),
                "round": state.review_round,
                "can_submit": state.status == "awaiting_review",
                "last_feedback": state.last_score_feedback,
            },
            "guidance": {
                "can_submit": (
                    not terminal
                    and state.current_stage != "report"
                ),
                "count": len(state.guidance_entries),
                "pending_count": len(state.pending_guidance),
                "last_prompt": (
                    str(state.guidance_entries[-1].get("prompt") or "")
                    if state.guidance_entries
                    else ""
                ),
                "last_submitted_at": (
                    str(
                        state.guidance_entries[-1].get("submitted_at")
                        or ""
                    )
                    if state.guidance_entries
                    else ""
                ),
                "entries": [
                    copy.deepcopy(entry)
                    for entry in state.guidance_entries
                ],
            },
            "trace_events": _bounded_trace_events(state.events),
        }

    def _state_summary_locked(self, state: WebRunState) -> Dict[str, object]:
        available = bool(state.result and self._record_artifact(state.result, "json"))
        record = state.result or state.live_result
        requested_proof_strategy = _requested_proof_strategy(
            record.get("proof_strategy")
            or state.research_input.proof_strategy
        )
        effective_proof_strategy = _effective_proof_strategy(
            record.get("effective_proof_strategy"),
            requested=requested_proof_strategy,
        )
        override_reason = str(record.get("override_reason") or "")[:2_000]
        initial = dict(record.get("initial") or {})
        resolved_problem = str(initial.get("problem") or state.research_input.problem)
        answer_provided = (
            initial.get("answer_origin") in {"provided", "pdf_source"}
            if initial
            else bool(state.research_input.provided_answer)
        )
        summary: Dict[str, object] = {
            "id": state.run_id,
            "research_run_id": state.research_run_id or None,
            "status": state.status,
            "stage": state.current_stage,
            "current_stage": state.current_stage,
            "created_at": state.created_at,
            "updated_at": state.updated_at,
            "mode": state.mode,
            "proof_strategy": requested_proof_strategy,
            "effective_proof_strategy": effective_proof_strategy,
            "override_reason": override_reason,
            "project": state.research_input.project_slug,
            "source_name": state.research_input.source_name or None,
            "answer_provided": answer_provided,
            "problem_preview": resolved_problem[:240],
            "completed_at": str(record.get("completed_at") or ""),
            "input": {
                "problem": resolved_problem,
                "answer_provided": answer_provided,
                "has_provided_answer": answer_provided,
                "source_name": state.research_input.source_name or None,
                "source_summary": str(record.get("source_summary") or ""),
                "domain": str(record.get("domain") or "mathematics"),
                "keywords": [
                    str(item)
                    for item in list(record.get("keywords") or [])
                ],
                "research_instructions": str(
                    record.get("research_instructions")
                    or state.research_input.research_instructions
                ),
                "question_direction_prompt": str(
                    record.get("question_direction_prompt")
                    or state.research_input.question_direction_prompt
                ),
                "target_question_difficulty": str(
                    record.get("target_question_difficulty")
                    or state.research_input.target_question_difficulty
                    or "research"
                ),
                "proof_strategy": requested_proof_strategy,
                "reference_documents": _public_reference_documents(
                    state.research_input.reference_documents
                ),
            },
            "research_questions": _question_summaries(record),
            "report": _report_links(state.run_id, available=available),
        }
        if record:
            summary["result_summary"] = _result_summary(record)
        if state.error:
            summary["error"] = state.error
        summary.update(self._interaction_summary_locked(state))
        summary["failed_stage"] = (
            str(record.get("current_stage") or "")
            if state.status == "failed"
            else ""
        )
        summary["retry_stage"] = str(
            _mapping(summary.get("control")).get("retry_stage") or ""
        )
        summary["retry_from_stage"] = summary["retry_stage"]
        summary["search"] = _search_summary(record)
        return summary

    def _state_detail_locked(self, state: WebRunState) -> Dict[str, object]:
        detail = self._state_summary_locked(state)
        record = state.result or state.live_result
        initial = dict(record.get("initial") or {})
        detail["input"] = {
            "problem": str(initial.get("problem") or state.research_input.problem),
            "answer_provided": detail["answer_provided"],
            "has_provided_answer": detail["answer_provided"],
            "source_name": state.research_input.source_name or None,
            "source_summary": str(record.get("source_summary") or ""),
            "domain": str(record.get("domain") or "mathematics"),
            "keywords": [
                str(item)
                for item in list(record.get("keywords") or [])
            ],
            "max_simplifications": state.research_input.max_simplifications,
            "research_instructions": str(
                record.get("research_instructions")
                or state.research_input.research_instructions
            ),
            "question_direction_prompt": str(
                record.get("question_direction_prompt")
                or state.research_input.question_direction_prompt
            ),
            "target_question_difficulty": str(
                record.get("target_question_difficulty")
                or state.research_input.target_question_difficulty
                or "research"
            ),
            "proof_strategy": state.research_input.proof_strategy,
            "reference_documents": _public_reference_documents(
                state.research_input.reference_documents
            ),
        }
        if record:
            public = public_research_record(
                record,
                api_run_id=state.run_id,
            )
            for key in (
                "initial",
                "sources",
                "reference_papers",
                "literature_synthesis",
                "candidate_drafts",
                "candidate_scores",
                "evaluation_handoffs",
                "research_questions",
                "domain",
                "keywords",
                "source_summary",
                "research_instructions",
                "question_direction_prompt",
                "target_question_difficulty",
                "memory_preference_titles",
                "scoring_preference_titles",
                "memory_project_record_titles",
                "memory_records_written",
                "score_revisions",
                "session_id",
                "agent_traces",
                "complexity_profile",
                "proof_graph_schema_version",
                "proof_plans",
                "proof_strategy",
                "effective_proof_strategy",
                "override_reason",
                "route_exploration",
                "route_explorations",
                "execution_stats",
                "completed_at",
                "errors",
            ):
                detail[key] = public.get(key)
            if not detail.get("trace_events"):
                detail["trace_events"] = _agent_trace_events(
                    record,
                    first_id=1,
                )
        return detail

    def _disk_summary(
        self,
        record: Dict[str, object],
        record_path: Path,
    ) -> Dict[str, object]:
        run_id = str(record.get("run_id") or record_path.stem)
        requested_proof_strategy = _requested_proof_strategy(
            record.get("proof_strategy")
        )
        effective_proof_strategy = _effective_proof_strategy(
            record.get("effective_proof_strategy"),
            requested=requested_proof_strategy,
        )
        initial = dict(record.get("initial") or {})
        stored_status = str(record.get("status") or "completed")
        interrupted = stored_status not in TERMINAL_STATUSES
        public_status = "failed" if interrupted else stored_status
        report_available = bool(self._record_artifact(record, "markdown", record_path))
        try:
            updated_at = datetime.fromtimestamp(
                record_path.stat().st_mtime,
                tz=timezone.utc,
            ).isoformat().replace("+00:00", "Z")
        except OSError:
            updated_at = ""
        summary = {
            "id": run_id,
            "research_run_id": run_id,
            "status": public_status,
            "stage": str(record.get("current_stage") or "report"),
            "current_stage": str(record.get("current_stage") or "report"),
            "created_at": str(record.get("created_at") or ""),
            "completed_at": str(record.get("completed_at") or updated_at),
            "updated_at": updated_at,
            "mode": "research",
            "proof_strategy": requested_proof_strategy,
            "effective_proof_strategy": effective_proof_strategy,
            "override_reason": str(
                record.get("override_reason") or ""
            )[:2_000],
            "project": str(record.get("project_slug") or record_path.parents[1].name),
            "source_name": record.get("source_name") or None,
            "answer_provided": initial.get("answer_origin") in {"provided", "pdf_source"},
            "problem_preview": str(initial.get("problem") or "")[:240],
            "input": {
                "problem": str(initial.get("problem") or ""),
                "answer_provided": initial.get("answer_origin") in {"provided", "pdf_source"},
                "has_provided_answer": initial.get("answer_origin") in {"provided", "pdf_source"},
                "source_name": record.get("source_name") or None,
                "source_summary": str(record.get("source_summary") or ""),
                "domain": str(record.get("domain") or "mathematics"),
                "keywords": [
                    str(item)
                    for item in list(record.get("keywords") or [])
                ],
                "research_instructions": str(
                    record.get("research_instructions") or ""
                ),
                "proof_strategy": requested_proof_strategy,
                "reference_documents": _public_reference_documents(
                    record.get("reference_documents")
                    or record.get("reference_papers")
                ),
            },
            "research_questions": _question_summaries(record),
            "result_summary": _result_summary(record),
            "report": _report_links(run_id, available=report_available),
        }
        if interrupted:
            summary["error"] = (
                "该历史任务在本地服务上次停止前没有完成，且没有可恢复的执行线程。"
                "已按“运行中断”显示；可以新建任务重新运行。"
            )
        summary["control"] = {
            "can_pause": False,
            "can_resume": False,
            "can_retry": bool(_retry_stage(record)),
            "retry_stage": _retry_stage(record),
            "retry_note": (
                "将保留已完成内容，并从失败检查点继续。"
                if _retry_stage(record)
                else ""
            ),
            "pause_requested": False,
            "pause_effective": False,
            "note": (
                "持久化失败记录可从安全检查点重试；普通暂停和恢复不适用。"
                if _retry_stage(record)
                else "持久化研究记录不能暂停或恢复。"
            ),
        }
        summary["failed_stage"] = (
            str(record.get("current_stage") or "")
            if public_status == "failed"
            else ""
        )
        summary["retry_stage"] = _retry_stage(record)
        summary["retry_from_stage"] = summary["retry_stage"]
        summary["score_review"] = {
            "enabled": False,
            "status": "inactive",
            "round": len(list(record.get("score_revisions") or [])),
            "can_submit": False,
            "last_feedback": "",
        }
        summary["guidance"] = {
            "can_submit": False,
            "count": 0,
            "pending_count": 0,
            "last_prompt": "",
            "last_submitted_at": "",
            "entries": [],
        }
        persisted_events = _bounded_trace_events(
            record.get("public_trace_events")
        )
        summary["trace_events"] = persisted_events or (
            [
                {
                    "id": 1,
                    "timestamp": str(record.get("created_at") or ""),
                    "ts": str(record.get("created_at") or ""),
                    "stage": str(record.get("current_stage") or "report"),
                    "status": public_status,
                    "run_status": public_status,
                    "message": (
                        "服务重启前的研究任务已中断"
                        if interrupted
                        else "已加载持久化研究记录"
                    ),
                    "summary": _result_summary(record),
                    "event_type": "stage",
                }
            ]
            + _agent_trace_events(
                {**record, "status": public_status},
                first_id=2,
            )
        )
        summary["search"] = _search_summary(record)
        return summary

    def _all_disk_records(self) -> Iterator[Tuple[Dict[str, object], Path]]:
        projects_dir = self.paths.projects_dir
        if not projects_dir.is_dir():
            return
        for path in projects_dir.glob("*/research_runs/*.json"):
            if not path.is_file():
                continue
            record = self._read_record(path.resolve())
            if record is not None:
                yield record, path.resolve()

    def list_runs(self) -> List[Dict[str, object]]:
        """Return in-memory and persisted runs, newest first."""
        with self._condition:
            items = [self._state_summary_locked(state) for state in self._runs.values()]
            live_research_ids = {
                state.research_run_id for state in self._runs.values() if state.research_run_id
            }
        for record, path in self._all_disk_records():
            if str(record.get("run_id") or "") in live_research_ids:
                continue
            items.append(self._disk_summary(record, path))
        items.sort(
            key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")),
            reverse=True,
        )
        return items

    def _find_disk_record(
        self,
        run_id: str,
    ) -> Optional[Tuple[Dict[str, object], Path]]:
        for record, path in self._all_disk_records():
            if str(record.get("run_id") or "") == run_id:
                return record, path
        return None

    def get_run(self, run_id: str) -> Dict[str, object]:
        """Return a public run detail by Web id or persisted research id."""
        with self._condition:
            state = self._runs.get(run_id)
            if state is None:
                state = next(
                    (
                        candidate
                        for candidate in self._runs.values()
                        if candidate.research_run_id == run_id
                    ),
                    None,
                )
            if state is not None:
                return self._state_detail_locked(state)
        disk = self._find_disk_record(run_id)
        if disk is None:
            raise RunNotFound(run_id)
        record, path = disk
        detail = self._disk_summary(record, path)
        detail["input"] = {
            "problem": str(dict(record.get("initial") or {}).get("problem") or ""),
            "answer_provided": detail["answer_provided"],
            "has_provided_answer": detail["answer_provided"],
            "source_name": detail["source_name"],
            "source_summary": str(record.get("source_summary") or ""),
            "domain": str(record.get("domain") or "mathematics"),
            "max_simplifications": int(
                record.get("max_simplifications", 2) or 0
            ),
            "research_instructions": str(
                record.get("research_instructions") or ""
            ),
            "question_direction_prompt": str(
                record.get("question_direction_prompt") or ""
            ),
            "target_question_difficulty": str(
                record.get("target_question_difficulty") or "standard"
            ),
            "proof_strategy": detail.get("proof_strategy") or "dag",
            "reference_documents": _public_reference_documents(
                record.get("reference_documents")
                or record.get("reference_papers")
            ),
        }
        public = public_research_record(record, api_run_id=run_id)
        for key in (
            "initial",
            "sources",
            "reference_papers",
            "literature_synthesis",
            "candidate_drafts",
            "candidate_scores",
            "evaluation_handoffs",
            "research_questions",
            "domain",
            "keywords",
            "source_summary",
            "research_instructions",
            "question_direction_prompt",
            "target_question_difficulty",
            "memory_preference_titles",
            "scoring_preference_titles",
            "memory_project_record_titles",
            "memory_records_written",
            "score_revisions",
            "session_id",
            "agent_traces",
            "complexity_profile",
            "proof_graph_schema_version",
            "proof_plans",
            "proof_strategy",
            "effective_proof_strategy",
            "override_reason",
            "route_exploration",
            "route_explorations",
            "execution_stats",
            "completed_at",
            "errors",
        ):
            detail[key] = public.get(key)
        return detail

    def _record_artifact(
        self,
        record: Dict[str, object],
        kind: str,
        record_path: Optional[Path] = None,
    ) -> Optional[Path]:
        research_run_id = str(record.get("run_id") or "")
        project_slug = str(record.get("project_slug") or "")
        if (
            not research_run_id
            or Path(research_run_id).name != research_run_id
            or "/" in research_run_id
            or "\\" in research_run_id
            or not project_slug
            or slugify(project_slug) != project_slug
        ):
            return None
        try:
            projects_root = self.paths.projects_dir.resolve()
            project_dir = self.paths.project_dir(project_slug).resolve()
        except OSError:
            return None
        if project_dir.parent != projects_root:
            return None
        expected_record = (
            project_dir / "research_runs" / ("%s.json" % research_run_id)
        ).resolve()
        if record_path is not None:
            try:
                if record_path.resolve() != expected_record:
                    return None
            except OSError:
                return None
        candidate = (
            expected_record
            if kind == "json"
            else (
                project_dir
                / "reports"
                / ("%s-andy-research-report.md" % research_run_id)
            ).resolve()
        )
        return candidate if candidate.is_file() else None

    def artifact_path(self, run_id: str, kind: str) -> Path:
        """Resolve one report artifact without accepting arbitrary filesystem paths."""
        with self._condition:
            state = self._runs.get(run_id)
            if state is None:
                state = next(
                    (
                        candidate
                        for candidate in self._runs.values()
                        if candidate.research_run_id == run_id
                    ),
                    None,
                )
            if state is not None:
                artifact = self._record_artifact(state.result or {}, kind)
                if artifact is not None:
                    return artifact
                raise ArtifactNotReady(run_id)
        disk = self._find_disk_record(run_id)
        if disk is None:
            raise RunNotFound(run_id)
        record, record_path = disk
        artifact = self._record_artifact(record, kind, record_path)
        if artifact is None:
            raise ArtifactNotReady(run_id)
        return artifact

    def event_batches(
        self,
        run_id: str,
        *,
        after_id: int = 0,
        heartbeat_seconds: float = 15.0,
    ) -> Iterator[Optional[List[Dict[str, object]]]]:
        """Yield event batches, with ``None`` representing an SSE heartbeat."""
        disk = None
        with self._condition:
            state = self._runs.get(run_id)
            if state is None:
                state = next(
                    (
                        candidate
                        for candidate in self._runs.values()
                        if candidate.research_run_id == run_id
                    ),
                    None,
                )
        if state is None:
            disk = self._find_disk_record(run_id)
            if disk is None:
                raise RunNotFound(run_id)
            record, _ = disk
            if after_id < 1:
                yield [
                    {
                        "id": 1,
                        "timestamp": str(record.get("created_at") or ""),
                        "ts": str(record.get("created_at") or ""),
                        "stage": str(record.get("current_stage") or "report"),
                        "status": str(record.get("status") or "completed"),
                        "run_status": str(record.get("status") or "completed"),
                        "message": "已加载持久化研究记录",
                        "summary": _result_summary(record),
                    }
                ]
            return

        cursor = max(0, int(after_id))
        while True:
            with self._condition:
                current = self._runs.get(state.run_id)
                if current is None:
                    return
                pending = [
                    dict(event)
                    for event in current.events
                    if int(event.get("id") or 0) > cursor
                ]
                terminal = current.status in TERMINAL_STATUSES
                if not pending and not terminal:
                    self._condition.wait(timeout=heartbeat_seconds)
                    pending = [
                        dict(event)
                        for event in current.events
                        if int(event.get("id") or 0) > cursor
                    ]
                    terminal = current.status in TERMINAL_STATUSES
                if pending:
                    cursor = int(pending[-1]["id"])
            if pending:
                yield pending
            elif not terminal:
                yield None
            if terminal and not pending:
                return
            if terminal:
                with self._condition:
                    if not any(
                        int(event.get("id") or 0) > cursor
                        for event in current.events
                    ):
                        return

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop accepting jobs and close the single worker."""
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._executor.shutdown(wait=wait, cancel_futures=True)


__all__ = [
    "ArtifactNotReady",
    "ResearchRunManager",
    "RunControlError",
    "RunNotFound",
    "TERMINAL_STATUSES",
    "public_research_record",
]
