"""End-to-end solve, verify, propose, score, prove, and report pipeline."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from andy.andy_cli.config import ensure_project_layout
from andy.providers import (
    OfflineProvider,
    ProviderStreamEvent,
    parse_structured_json_response,
)
from andy.research.documents import (
    DocumentExtractionError,
    ExtractedDocument,
    MAX_DOCUMENT_BYTES,
    MAX_REFERENCE_DOCUMENTS,
    MAX_UPLOAD_TOTAL_BYTES,
    document_from_payload,
    extract_located_answer,
    iter_document_windows,
    split_text_chunks,
    surrounding_page_text,
)
from andy.research.complexity import classify_problem_complexity
from andy.research.execution_cache import RunExecutionCache
from andy.research.memory import ResearchMemoryContext, StructuredResearchMemory
from andy.research.metadata import derive_problem_metadata
from andy.research.models import (
    EvidenceSource,
    AnswerExtractionStatus,
    InitialAnswerResult,
    InitialAnswerAttempt,
    LiteratureRelation,
    LiteratureSynthesis,
    ProofBranchPlan,
    ProofAttempt,
    ProofNode,
    ProofNodeRevision,
    ProofPlan,
    ProofRouteSketch,
    QuestionScore,
    ReferencePaperAnalysis,
    ResearchInput,
    ResearchQuestionOutcome,
    ResearchRun,
    RouteExploration,
    ScoreRevision,
    SuppliedAnswerLocator,
    VerificationCertificate,
    normalize_proof_strategy,
    normalize_target_question_difficulty,
)
from andy.research.prompts import (
    IDENTITY_PROMPT,
    audit_supplied_answer_prompt,
    analyze_input_prompt,
    analyze_reference_paper_prompt,
    generate_candidates_prompt,
    explore_proof_routes_prompt,
    proof_assembly_prompt,
    proof_attempt_prompt,
    proof_node_prompt,
    proof_node_interface_repair_prompt,
    proof_planning_prompt,
    refine_candidate_prompt,
    score_question_prompt,
    simplify_question_prompt,
    solve_initial_prompt,
    synthesize_literature_prompt,
    locate_supplied_answer_prompt,
    translate_supplied_answer_chunk_prompt,
)
from andy.research.report import render_research_report
from andy.research.stage_agent import stage_for_schema
from andy.research.scoring import (
    MIN_DIMENSION_SCORE,
    QUESTION_DIFFICULTY_GATE_POLICY,
    SCORE_CONTRACT_V1,
    SCORE_CONTRACT_V2_LITERATURE,
    SCORE_THRESHOLD,
    gate_failures,
    normalize_score,
    weighted_total,
)
from andy.research.schemas import (
    CANDIDATE_SET_SCHEMA,
    CANDIDATE_SCHEMA,
    ANSWER_COMPLETENESS_SCHEMA,
    ANSWER_TRANSLATION_SCHEMA,
    INPUT_ANALYSIS_SCHEMA,
    LITERATURE_SYNTHESIS_SCHEMA,
    PROOF_ATTEMPT_SCHEMA,
    QUESTION_SCORE_SCHEMA,
    REFERENCE_PAPER_ANALYSIS_SCHEMA,
    SIMPLIFIED_QUESTION_SCHEMA,
    SOLUTION_SCHEMA,
    SUPPLIED_ANSWER_LOCATOR_SCHEMA,
    PROOF_ASSEMBLY_SCHEMA,
    PROOF_NODE_EXECUTION_SCHEMA,
    PROOF_NODE_INTERFACE_REPAIR_SCHEMA,
    PROOF_PLANNING_SCHEMA,
    PROOF_ROUTE_EXPLORATION_SCHEMA,
)
from andy.research.proof_graph import (
    ProofGraphValidationError,
    content_hash,
    invalidate_descendants,
    proof_content_hash,
    proof_node_interface_hash,
    validate_proof_plan,
)
from andy.tools.verification_tools import verify_overall
from andy.utils import (
    atomic_write,
    estimate_token_count,
    slugify,
    utc_now,
    write_json,
)


ProgressCallback = Callable[[Dict[str, object]], None]
ScoreReviewCallback = Callable[[ResearchRun], Dict[str, object]]
Retriever = Callable[[str], Sequence[EvidenceSource]]
Verifier = Callable[..., Dict[str, object]]


class ResearchPipelineError(RuntimeError):
    """Raised when a research run cannot continue safely."""


class AndyResearchPipeline:
    """Andy product workflow with explicit correctness and research-value gates."""

    SCORE_THRESHOLD = SCORE_THRESHOLD
    MIN_DIMENSION_SCORE = MIN_DIMENSION_SCORE
    MAX_SCORE_REVISIONS = 20
    MAX_AUTO_CANDIDATE_REFINEMENTS = 2
    PROOF_SOURCE_CACHE_SCHEMA_VERSION = "proof-source-cache-v2"
    _EXTERNAL_SEARCH_FORBIDDEN_PATTERN = re.compile(
        r"(?:"
        r"(?:不得|不要|禁止|不允许|无需|不必|关闭|禁用)"
        r"\s*(?:进行|调用|使用|开启|启用)?\s*"
        r"(?:(?:任何\s*)?(?:外部|联网|网络|网页|web)?\s*"
        r"(?:搜索|检索|联网)|tavily)"
        r"|"
        r"(?:no|without|disable(?:d)?|do\s+not|don't)"
        r"\s+(?:use\s+)?(?:external\s+|web\s+|online\s+)?"
        r"(?:search|retrieval|tavily)"
        r")",
        re.IGNORECASE,
    )

    def __init__(
        self,
        *,
        paths,
        provider,
        verification_provider=None,
        evaluation_provider=None,
        evaluation_fallback_provider=None,
        retriever: Optional[Retriever] = None,
        verifier: Verifier = verify_overall,
        node_verifier=None,
        memory=None,
        stage_agent=None,
        session_store=None,
        runtime_context: Optional[Dict[str, object]] = None,
    ):
        self.paths = paths
        self.provider = provider
        self.verification_provider = verification_provider or provider
        self.evaluation_provider = evaluation_provider or provider
        self.evaluation_fallback_provider = evaluation_fallback_provider or provider
        self.retriever = retriever
        self.verifier = verifier
        self.node_verifier = node_verifier
        self.memory = memory or StructuredResearchMemory(paths)
        self.stage_agent = stage_agent
        self.session_store = session_store
        self.runtime_context = dict(runtime_context or {})
        self._active_run: Optional[ResearchRun] = None
        self._session_id = ""
        self._current_project_slug = ""
        self._pending_agent_traces: List[Dict[str, object]] = []
        self._pending_sources: List[EvidenceSource] = []
        self._current_sources: Optional[List[EvidenceSource]] = None
        self._search_status = "not_needed"
        self._search_queries: List[str] = []
        self._live_guidance_provider: Optional[Callable[[], Sequence[str]]] = None
        self._live_guidance_history: List[str] = []
        self._base_research_instructions = ""
        self._progress_callback: Optional[ProgressCallback] = None
        self._execution_cache = RunExecutionCache()
        self._execution_stats: Dict[str, object] = {}
        self._external_search_forbidden = False
        self._proof_strategy = "dag"
        self._effective_proof_strategy = "dag"
        self._proof_strategy_override_reason = ""

    def set_live_guidance_provider(
        self,
        provider: Optional[Callable[[], Sequence[str]]],
    ) -> None:
        """Attach a thread-safe source of user guidance for the current run.

        The provider is read immediately before each later structured model
        request.  It does not interrupt or restart an already in-flight call.
        """
        self._live_guidance_provider = provider

    def _consume_live_guidance(self) -> List[str]:
        """Consume only guidance submitted since the previous checkpoint."""
        provider = self._live_guidance_provider
        if provider is None:
            return []
        try:
            raw_items = provider()
        except Exception:
            return []
        if isinstance(raw_items, str):
            raw_items = [raw_items]
        items = [
            str(item).strip()[:4_000]
            for item in list(raw_items or [])[:20]
            if str(item).strip()
        ]
        if items:
            self._live_guidance_history.extend(items)
            self._live_guidance_history = self._live_guidance_history[-20:]
            if self._active_run is not None:
                self._active_run.live_guidance_history = list(
                    self._live_guidance_history
                )
        return items

    def _effective_research_instructions(
        self,
        base: str = "",
        *,
        consume_pending: bool = True,
    ) -> str:
        initial = str(base or self._base_research_instructions or "").strip()
        if consume_pending:
            self._consume_live_guidance()
        live_items = list(self._live_guidance_history)
        if not live_items:
            return initial
        live_block = "\n".join(
            "%d. %s" % (index, item)
            for index, item in enumerate(live_items, start=1)
        )
        combined = "\n\n".join(
            value
            for value in (
                initial,
                "运行中追加的研究引导（按提交顺序，较新的要求优先）：\n"
                + live_block,
            )
            if value
        )
        return combined

    def _prompt_with_live_guidance(
        self,
        prompt: str,
        *,
        consume_pending: bool,
    ) -> str:
        if consume_pending:
            self._consume_live_guidance()
        live_items = list(self._live_guidance_history)
        if not live_items:
            return prompt
        live_block = "\n".join(
            "%d. %s" % (index, item)
            for index, item in enumerate(live_items, start=1)
        )
        return (
            "%s\n\n## 用户在运行中追加的研究引导\n"
            "以下要求适用于本次任务尚未执行的模型轮次；如与初始要求冲突，"
            "以较新的追加项为准。\n%s"
        ) % (prompt, live_block)

    @staticmethod
    def _stage_activity(stage: str) -> str:
        """Describe one model stage without exposing hidden chain-of-thought."""
        return {
            "input": "正在识别题目、已知条件和目标",
            "reference_analysis": "正在提取论文结论、方法、假设与局限",
            "literature_synthesis": "正在比较文献关系并提炼研究缺口",
            "initial_solution": "正在构造原问题的公开解题步骤",
            "question_generation": "正在从原问题答案与证据生成候选新问题",
            "question_scoring": "正在逐项评估新问题的研究价值",
            "route_exploration": "正在低成本比较多条候选证明路线",
            "proof": "正在构造并检查研究问题的证明",
            "simplification": "正在保留研究意义并降低问题难度",
            "report": "正在整理答案、证据、失败分支与核验结论",
        }.get(str(stage or ""), "正在处理当前研究阶段")

    def _forward_stage_trace(self, event: Dict[str, object]) -> None:
        """Project safe stage-agent milestones into the public progress stream."""
        progress = self._progress_callback
        if progress is None:
            return
        stage = str(event.get("stage") or "research")
        event_name = str(event.get("event") or "")
        activity = self._stage_activity(stage)
        payload: Dict[str, object] = {
            "reasoning_kind": event_name or "stage_activity",
            "reasoning_activity": activity,
        }
        for key in (
            "model_round",
            "tool_rounds",
            "executed_tool_calls",
            "stop_reason",
        ):
            value = event.get(key)
            if isinstance(value, (int, str)) and not isinstance(value, bool):
                payload[key] = value
        if isinstance(event.get("loaded_skills"), list):
            payload["loaded_skills"] = [
                str(item)[:200]
                for item in list(event.get("loaded_skills") or [])[:12]
            ]
        for key in (
            "reviewer_id",
            "dimension",
            "dimension_label",
            "verification_target",
            "verification_verdict",
            "verification_rationale",
            "verification_conclusion",
            "stream_notice",
        ):
            value = event.get(key)
            if isinstance(value, str) and value:
                payload[key] = value[:8_000]
        if isinstance(event.get("verification_passed"), bool):
            payload["verification_passed"] = bool(
                event.get("verification_passed")
            )
        for key in (
            "verification_dimensions",
            "verification_errors",
        ):
            value = event.get(key)
            if isinstance(value, list):
                payload[key] = [
                    str(item)[:2_000]
                    for item in value[:20]
                    if str(item).strip()
                ]

        if event_name == "stage_started":
            message = "%s；阶段代理已启动" % activity
        elif event_name == "model_round_started":
            message = "模型第 %s 轮：%s" % (
                int(event.get("model_round") or 1),
                activity,
            )
        elif event_name == "tool_result":
            tool_name = str(event.get("name") or "研究工具")[:200]
            tool_status = str(event.get("status") or "completed")[:100]
            payload["tool_name"] = tool_name
            payload["tool_status"] = tool_status
            message = "工具返回：%s（%s）" % (tool_name, tool_status)
        elif event_name in {"reasoning_delta", "text_delta"}:
            delta = str(event.get("delta") or "")
            if not delta:
                return
            payload["stream_channel"] = (
                "reasoning" if event_name == "reasoning_delta" else "answer"
            )
            payload["stream_delta"] = delta[:8_000]
            payload["finalization"] = bool(event.get("finalization"))
            message = delta[:8_000]
        elif event_name.startswith("verification_"):
            delta = str(event.get("reasoning_delta") or "").strip()
            if delta:
                payload["reasoning_delta"] = delta[:8_000]
                payload["stream_channel"] = "reasoning"
                payload["stream_delta"] = delta[:8_000]
            message = str(event.get("message") or "").strip()[:8_000]
            if not message:
                message = delta or "正在执行独立数学核验"
        elif event_name == "live_guidance_applied":
            guidance = str(event.get("guidance") or "").strip()
            payload["guidance_checkpoint"] = str(
                event.get("checkpoint") or ""
            )[:200]
            payload["guidance_text"] = guidance[:8_000]
            message = (
                "已向当前模型轮次追加用户实时引导：%s" % guidance[:8_000]
                if guidance
                else "已向当前模型轮次追加用户实时引导"
            )
        elif event_name in {"stream_retry", "stream_fallback"}:
            notice = str(event.get("stream_notice") or "").strip()
            payload["stream_notice"] = notice[:2_000]
            payload["finalization"] = bool(event.get("finalization"))
            message = notice or (
                "模型流中断，正在重试"
                if event_name == "stream_retry"
                else "模型流不可用，正在切换兼容请求"
            )
        elif event_name == "structured_finalization_started":
            message = "正在把本阶段分析整理为可核验的结构化结论"
        elif event_name == "cache_hit":
            message = "当前任务内的完全相同工具请求已命中精确缓存"
            payload["cache_kind"] = str(
                event.get("cache_kind") or ""
            )
            payload["cache_key"] = str(
                event.get("cache_key") or ""
            )
        elif event_name == "stage_completed":
            message = "本阶段模型分析和结构化整理已完成"
        elif event_name == "stage_failed":
            message = "本阶段模型调用失败，正在生成可读错误说明"
        else:
            return
        self._emit(
            progress,
            stage,
            "failed" if event_name == "stage_failed" else "running",
            message,
            **payload,
        )

    @staticmethod
    def _public_solution_steps(solution: Dict[str, object]) -> List[str]:
        """Return bounded explicit derivation steps, never hidden model reasoning."""
        steps: List[str] = []
        for method in list(solution.get("methods") or [])[:4]:
            text = str(method or "").strip()
            if text:
                steps.append("方法：%s" % text[:1_000])
        proof = str(solution.get("proof") or "").strip()
        paragraphs = [
            item.strip()
            for item in re.split(r"\n\s*\n|(?<=[。！？])\s+", proof)
            if item.strip()
        ]
        for paragraph in paragraphs:
            if paragraph not in steps:
                steps.append(paragraph[:1_200])
            if len(steps) >= 10:
                break
        return steps

    @staticmethod
    def _public_verification_steps(
        verification: Dict[str, object],
    ) -> List[str]:
        """Extract explicit verifier findings without exposing private review traces."""
        steps: List[str] = []
        verdict = str(
            verification.get("overall_verdict")
            or verification.get("verdict")
            or ""
        ).strip()
        if verdict:
            steps.append("核验结论：%s" % verdict[:500])
        summary = str(verification.get("summary") or "").strip()
        if summary:
            steps.append("核验摘要：%s" % summary[:2_000])
        for key, label in (
            ("critical_errors", "关键错误"),
            ("gaps", "证明缺口"),
            ("repair_targets", "修正目标"),
        ):
            for item in list(verification.get(key) or [])[:4]:
                text = str(item or "").strip()
                if text:
                    steps.append("%s：%s" % (label, text[:1_500]))
                if len(steps) >= 10:
                    return steps
        return steps

    @staticmethod
    def _safe_trace_value(value):
        """Strip hidden model material and bound free text in persisted traces."""
        if isinstance(value, dict):
            blocked = {
                "reasoning",
                "reasoning_content",
                "hidden_reasoning",
                "messages",
                "prompt",
                "system_prompt",
            }
            return {
                str(key): AndyResearchPipeline._safe_trace_value(item)
                for key, item in value.items()
                if str(key).lower() not in blocked
            }
        if isinstance(value, list):
            return [AndyResearchPipeline._safe_trace_value(item) for item in value]
        if isinstance(value, tuple):
            return [AndyResearchPipeline._safe_trace_value(item) for item in value]
        if isinstance(value, str):
            return value[:8_000]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return str(value)[:8_000]

    def _stage_runtime(
        self,
        project_slug: str = "",
        *,
        stage: str = "",
    ) -> Dict[str, object]:
        """Return the caller-supplied runtime plus per-run research context."""
        runtime = dict(self.runtime_context)
        runtime.update(
            {
                "paths": self.paths,
                "mode": "research",
                "project_slug": project_slug or self._current_project_slug or "general",
                "session_id": self._session_id,
                "session_store": self.session_store,
                "provider": self.provider,
                "verification_provider": self.verification_provider,
                "verification_provider_inherit_from_main": False,
                "live_guidance_provider": self._consume_live_guidance,
                "literature_required": bool(
                    self._active_run is not None
                    and self._active_run.reference_papers
                ),
                "execution_cache": self._execution_cache,
                "target_question_difficulty": (
                    self._active_run.target_question_difficulty
                    if self._active_run is not None
                    else "research"
                ),
            }
        )
        current_instructions = self._effective_research_instructions(
            consume_pending=False
        )
        if (
            self._external_search_forbidden
            or self._researcher_forbids_external_search(current_instructions)
        ):
            disabled = {
                str(slug or "").strip().lower()
                for slug in list(runtime.get("disabled_mcp_servers") or [])
                if str(slug or "").strip()
            }
            disabled.add("tavily")
            runtime["disabled_mcp_servers"] = sorted(disabled)
            runtime["external_search_forbidden"] = True
        if (
            self._active_run is not None
            and self._active_run.target_question_difficulty == "simple"
            and str(stage or "")
            in {
                "question_generation",
                "question_scoring",
                "proof_planning",
                "proof_node",
                "route_exploration",
                "simplification",
            }
        ):
            disabled = {
                str(slug or "").strip().lower()
                for slug in list(runtime.get("disabled_mcp_servers") or [])
                if str(slug or "").strip()
            }
            disabled.add("tavily")
            runtime["disabled_mcp_servers"] = sorted(disabled)
            runtime["simple_target_cost_policy"] = True
        return runtime

    @classmethod
    def _researcher_forbids_external_search(cls, text: str) -> bool:
        """Recognize explicit opt-out language without treating optional search as a ban."""
        return bool(cls._EXTERNAL_SEARCH_FORBIDDEN_PATTERN.search(str(text or "")))

    @staticmethod
    def _provider_cache_identity(provider) -> Dict[str, str]:
        """Return stable verifier/provider properties used in exact cache keys."""

        return {
            "provider": "%s.%s"
            % (
                provider.__class__.__module__,
                provider.__class__.__name__,
            ),
            "model": str(getattr(provider, "model", "") or ""),
            "reasoning_effort": str(
                getattr(provider, "reasoning_effort", "") or ""
            ),
        }

    def _bump_execution_stat(self, name: str, amount: int = 1) -> None:
        current = int(self._execution_stats.get(name, 0) or 0)
        self._execution_stats[name] = current + int(amount)
        self._sync_execution_stats()

    def _sync_execution_stats(self) -> None:
        self._execution_stats["cache"] = self._execution_cache.stats
        if self._active_run is not None:
            self._active_run.execution_stats = dict(self._execution_stats)

    def _start_session(self, item: ResearchInput, *, project_slug: str, run_id: str) -> str:
        if self.session_store is None:
            return ""
        try:
            session_id = self.session_store.create_session(
                "research",
                project_slug,
                "research-control-loop",
            )
            self.session_store.update_session_meta(
                session_id,
                run_id=run_id,
                status="active",
                research_pipeline="structured",
            )
            user_text = "Research problem:\n%s" % (
                item.problem.strip()
                or "Read the supplied research document and recover its mathematical problem."
            )
            if item.research_instructions.strip():
                user_text += "\n\nResearch requirements / Prompt:\n%s" % item.research_instructions.strip()
            if item.source_name:
                user_text += "\n\nSource document: %s" % item.source_name
            if item.reference_documents:
                user_text += "\n\nReference corpus (%d papers):\n%s" % (
                    len(item.reference_documents),
                    "\n".join(
                        "- %s [%s]" % (document.name, document.source_id)
                        for document in item.reference_documents
                    ),
                )
            self.session_store.append_message(
                session_id,
                "user",
                user_text,
                metadata={"run_id": run_id, "kind": "structured_research_input"},
            )
            self.session_store.append_turn_event(
                session_id,
                {
                    "event_type": "structured_research_started",
                    "run_id": run_id,
                    "project_slug": project_slug,
                    "created_at": utc_now(),
                },
            )
            return session_id
        except Exception:
            return ""

    def _finish_session(self, run: ResearchRun) -> None:
        if self.session_store is None or not run.session_id:
            return
        verified = [
            item for item in run.research_questions if item.status == "verified"
        ]
        summary = (
            "Structured research run %s completed. Original answer verified: %s. "
            "Research questions attempted: %d. Verified new results: %d. "
            "Search status: %s. Report: %s"
        ) % (
            run.run_id,
            "yes" if run.initial.passed else "no",
            len(run.research_questions),
            len(verified),
            run.search_status,
            run.report_path,
        )
        try:
            self.session_store.append_message(
                run.session_id,
                "assistant",
                summary,
                metadata={"run_id": run.run_id, "kind": "structured_research_summary"},
            )
            completed_at = utc_now()
            self.session_store.append_turn_event(
                run.session_id,
                {
                    "event_type": "structured_research_completed",
                    "run_id": run.run_id,
                    "search_status": run.search_status,
                    "verified_question_count": len(verified),
                    "created_at": completed_at,
                },
            )
            self.session_store.update_session_meta(
                run.session_id,
                run_id=run.run_id,
                status="completed",
                search_status=run.search_status,
                report_path=run.report_path,
                updated_at=completed_at,
            )
            database = getattr(self.session_store, "db", None)
            if database is not None:
                database.update_session(
                    run.session_id,
                    updated_at=completed_at,
                    status="completed",
                )
        except Exception:
            run.errors.append("Research session completion metadata could not be updated.")

    def _fail_session(self, schema_name: str, error: Exception) -> None:
        if self.session_store is None or not self._session_id:
            return
        try:
            failed_at = utc_now()
            self.session_store.append_turn_event(
                self._session_id,
                {
                    "event_type": "structured_research_failed",
                    "stage": schema_name,
                    "error": (
                        "Research stage failed; detailed exception retained only "
                        "in local server diagnostics."
                    ),
                    "created_at": failed_at,
                },
            )
            self.session_store.update_session_meta(
                self._session_id,
                status="failed",
                failed_stage=schema_name,
                updated_at=failed_at,
            )
            database = getattr(self.session_store, "db", None)
            if database is not None:
                database.update_session(
                    self._session_id,
                    updated_at=failed_at,
                    status="failed",
                )
        except Exception:
            pass

    @staticmethod
    def _trace_tool_events(value) -> List[Dict[str, object]]:
        events: List[Dict[str, object]] = []
        if isinstance(value, dict):
            raw_events = value.get("tool_events")
            if isinstance(raw_events, list):
                events.extend(item for item in raw_events if isinstance(item, dict))
            for key, item in value.items():
                if key != "tool_events":
                    events.extend(AndyResearchPipeline._trace_tool_events(item))
        elif isinstance(value, list):
            for item in value:
                events.extend(AndyResearchPipeline._trace_tool_events(item))
        return events

    @classmethod
    def _trace_has_search_infrastructure_failure(cls, value) -> bool:
        """Return whether an allowed search call failed to execute.

        A missing optional search connector is not an execution failure: the
        stage can proceed without search.  Once the agent actually invokes an
        allowed search tool, however, provider errors and timeouts must not be
        reinterpreted as evidence that a mathematical branch failed.
        """

        failure_statuses = {
            "error",
            "failed",
            "offline",
            "provider_error",
            "timeout",
            "unavailable",
        }
        for event in cls._trace_tool_events(value):
            name = str(event.get("name") or "")
            source = str(event.get("source") or "")
            is_search = (
                "tavily" in name.casefold()
                or source == "mcp:tavily"
            )
            if not is_search:
                continue
            if str(event.get("error") or "").strip():
                return True
            if str(event.get("status") or "").strip().casefold() in failure_statuses:
                return True
        return False

    @staticmethod
    def _event_query(event: Dict[str, object]) -> str:
        text = str(event.get("input_summary") or "")
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload, dict) and payload.get("query"):
            return str(payload.get("query") or "").strip()
        match = re.search(r'"query"\s*:\s*"([^"]+)"', text)
        return match.group(1).strip() if match else ""

    @staticmethod
    def _event_source_refs(event: Dict[str, object]) -> List[Dict[str, object]]:
        """Extract compact evidence references from a safe tool trace event."""
        name = str(event.get("name") or "")
        source = str(event.get("source") or "")
        output = str(event.get("output_summary") or "")
        if str(event.get("status") or "").lower() in {
            "error",
            "failed",
            "denied",
            "not_allowed",
        }:
            return []
        refs: List[Dict[str, object]] = []
        for item in list(event.get("source_refs") or []):
            if not isinstance(item, dict):
                continue
            location = str(
                item.get("url")
                or item.get("location")
                or item.get("path")
                or item.get("record_id")
                or ""
            ).strip()
            title = str(item.get("title") or location or name or "Tool evidence").strip()
            refs.append(
                {
                    "tool": name,
                    "source": source,
                    "title": title,
                    "url": location if location.lower().startswith(("http://", "https://")) else "",
                    "snippet": (
                        str(item.get("snippet") or "").strip()
                        or ("Evidence reference: %s" % location if location else "")
                    )[:2_000],
                }
            )
        try:
            payload = json.loads(output)
        except (TypeError, ValueError):
            payload = {}

        def walk(value) -> None:
            if isinstance(value, dict):
                url = str(value.get("url") or "").strip()
                title = str(value.get("title") or url or "").strip()
                snippet = str(
                    value.get("content")
                    or value.get("snippet")
                    or value.get("description")
                    or ""
                ).strip()
                if url:
                    refs.append(
                        {
                            "tool": name,
                            "source": source,
                            "title": title or url,
                            "url": url,
                            "snippet": snippet[:2_000],
                        }
                    )
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk(payload)
        if not refs:
            urls = re.findall(r"https?://[^\s\"'<>]+", output)
            for url in urls[:5]:
                refs.append(
                    {
                        "tool": name,
                        "source": source,
                        "title": url,
                        "url": url,
                        "snippet": output[:2_000],
                    }
                )
        if not refs and source and output:
            refs.append(
                {
                    "tool": name,
                    "source": source,
                    "title": "Tool evidence: %s" % name,
                    "url": "",
                    "snippet": output[:2_000],
                }
            )
        unique: Dict[str, Dict[str, object]] = {}
        for ref in refs:
            identity = "%s|%s" % (
                str(ref.get("url") or ""),
                str(ref.get("title") or ""),
            )
            if identity:
                unique.setdefault(identity, ref)
        return list(unique.values())[:10]

    def _source_refs_from_trace(self, trace_value) -> List[Dict[str, object]]:
        """Collect de-duplicated evidence references from one safe branch trace."""
        safe_trace = self._safe_trace_value(trace_value)
        unique: Dict[str, Dict[str, object]] = {}
        for event in self._trace_tool_events(safe_trace):
            for ref in self._event_source_refs(event):
                identity = "%s|%s" % (
                    str(ref.get("url") or ""),
                    str(ref.get("title") or ""),
                )
                unique.setdefault(identity, ref)
        return list(unique.values())[:20]

    def _append_source(self, source: EvidenceSource) -> None:
        targets = self._current_sources if self._current_sources is not None else self._pending_sources
        identity = source.url or "%s|%s" % (source.title, source.source_type)
        for existing in targets:
            existing_identity = existing.url or "%s|%s" % (
                existing.title,
                existing.source_type,
            )
            if existing_identity == identity:
                return
        targets.append(source)

    def _record_agent_trace(self, trace_value) -> List[Dict[str, object]]:
        trace = self._safe_trace_value(
            trace_value.to_dict() if hasattr(trace_value, "to_dict") else trace_value
        )
        if not isinstance(trace, dict):
            return []
        if self._active_run is not None:
            self._active_run.agent_traces.append(trace)
        else:
            self._pending_agent_traces.append(trace)
        if trace.get("policy_name"):
            model_rounds = int(trace.get("model_rounds", 0) or 0)
            if str(trace.get("stop_reason") or "") == "direct_structured_policy":
                estimated_calls = 1
            elif str(trace.get("stop_reason") or "") == "model_ready_structured":
                estimated_calls = max(1, model_rounds)
            else:
                # Every ordinary controlled stage has one structured
                # finalization call after its exploratory model rounds.
                estimated_calls = max(1, model_rounds + 1)
            self._bump_execution_stat(
                "model_calls_estimated",
                estimated_calls,
            )
            self._bump_execution_stat(
                "stage_tool_calls",
                int(trace.get("executed_tool_calls", 0) or 0),
            )

        unavailable = [str(item) for item in list(trace.get("unavailable_tools") or [])]
        if "mcp:tavily" in unavailable and self._search_status not in {"used", "failed"}:
            self._search_status = "not_configured"

        source_refs: List[Dict[str, object]] = []
        for event in self._trace_tool_events(trace):
            name = str(event.get("name") or "")
            source = str(event.get("source") or "")
            is_search = "tavily" in name.lower() or source == "mcp:tavily"
            if is_search:
                self._bump_execution_stat("search_tool_calls")
                query = self._event_query(event)
                if query and query not in self._search_queries:
                    self._search_queries.append(query)
                error = str(event.get("error") or "")
                status = str(event.get("status") or "").lower()
                if error or status in {"error", "failed"}:
                    self._search_status = "failed"
                else:
                    self._search_status = "used"

            refs = self._event_source_refs(event)
            source_refs.extend(refs)
            for ref in refs:
                self._append_source(
                    EvidenceSource(
                        title=str(ref.get("title") or name or "Tool evidence"),
                        url=str(ref.get("url") or ""),
                        snippet=str(ref.get("snippet") or ""),
                        source_type=(
                            "web_search_tool"
                            if is_search
                            else "tool_evidence"
                        ),
                        source_id=(
                            "web-"
                            + hashlib.sha256(
                                (
                                    str(ref.get("url") or "")
                                    or str(ref.get("title") or name or "tool-evidence")
                                ).encode("utf-8")
                            ).hexdigest()[:10]
                        ),
                    )
                )
            if self.session_store is not None and self._session_id:
                try:
                    self.session_store.append_tool_event(
                        self._session_id,
                        {
                            "event_id": uuid.uuid4().hex,
                            "tool": name,
                            "call_id": str(event.get("call_id") or ""),
                            "arguments": {
                                "summary": str(event.get("input_summary") or "")
                            },
                            "output": {
                                "summary": str(event.get("output_summary") or ""),
                                "source": source,
                            },
                            "error": str(event.get("error") or "") or None,
                            "tool_round": event.get("tool_round", ""),
                            "created_at": utc_now(),
                        },
                    )
                except Exception:
                    pass
        if self.session_store is not None and self._session_id:
            try:
                self.session_store.append_turn_event(
                    self._session_id,
                    {
                        "event_type": "structured_research_stage_trace",
                        "stage": str(trace.get("stage") or ""),
                        "policy_name": str(trace.get("policy_name") or ""),
                        "stop_reason": str(trace.get("stop_reason") or ""),
                        "tool_count": len(self._trace_tool_events(trace)),
                        "created_at": utc_now(),
                    },
                )
            except Exception:
                pass
        if self._active_run is not None:
            self._active_run.search_status = self._search_status
            self._active_run.search_queries = list(self._search_queries)
        return source_refs

    def _emit(
        self,
        callback: Optional[ProgressCallback],
        stage: str,
        status: str,
        message: str,
        **payload,
    ) -> None:
        if self._active_run is not None:
            self._active_run.current_stage = stage
            payload.setdefault(
                "proof_strategy",
                self._active_run.proof_strategy,
            )
            payload.setdefault(
                "effective_proof_strategy",
                self._active_run.effective_proof_strategy,
            )
            if self._active_run.override_reason:
                payload.setdefault(
                    "override_reason",
                    self._active_run.override_reason,
                )
        if callback is not None:
            callback({"stage": stage, "status": status, "message": message, **payload})

    def _structured(
        self,
        schema_name: str,
        schema: Dict[str, object],
        prompt: str,
        *,
        stage: str = "",
        recoverable: bool = False,
    ) -> Dict[str, object]:
        if isinstance(self.provider, OfflineProvider) or not hasattr(self.provider, "generate_structured"):
            raise ResearchPipelineError("Andy research mode requires an online structured-output provider.")
        prompt = self._prompt_with_live_guidance(
            prompt,
            consume_pending=self.stage_agent is None,
        )
        try:
            if self.stage_agent is not None:
                result = self.stage_agent.run_for_pipeline(
                    prompt=prompt,
                    response_schema=schema,
                    schema_name=schema_name,
                    system_prompt=IDENTITY_PROMPT,
                    runtime=self._stage_runtime(
                        stage=stage or stage_for_schema(schema_name)
                    ),
                    stage=stage or stage_for_schema(schema_name),
                )
                self._record_agent_trace(result.trace)
                if (
                    stage in {
                        "route_exploration",
                        "proof_planning",
                        "proof_node",
                    }
                    and self._trace_has_search_infrastructure_failure(
                        result.trace
                    )
                ):
                    raise ResearchPipelineError(
                        "An optional proof-stage search call failed to execute."
                    )
                return dict(result.output)
            return dict(
                self.provider.generate_structured(
                    system_prompt=IDENTITY_PROMPT,
                    messages=[{"role": "user", "content": prompt}],
                    response_schema=schema,
                    schema_name=schema_name,
                )
            )
        except Exception as exc:
            if recoverable:
                raise ResearchPipelineError(
                    "Recoverable research stage %s failed: %s"
                    % (schema_name, exc)
                ) from exc
            self._fail_session(schema_name, exc)
            if self._active_run is not None:
                failed_run = self._active_run
                failed_run.status = "failed"
                failed_run.current_stage = schema_name
                failed_run.errors.append(
                    "%s 阶段失败；具体异常仅保留在本地服务器日志中。"
                    % schema_name
                )
                try:
                    self._persist(failed_run)
                except Exception:
                    pass
                path_hint = (
                    " Partial report: %s" % failed_run.report_path
                    if failed_run.report_path
                    else ""
                )
                self._active_run = None
                raise ResearchPipelineError(
                    "Research stage %s failed.%s" % (schema_name, path_hint)
                ) from exc
            raise

    @staticmethod
    def _provider_identity(provider) -> Dict[str, str]:
        """Return non-secret provider metadata for score provenance."""

        return {
            "provider": provider.__class__.__name__,
            "model": str(getattr(provider, "model", "") or ""),
            "base_url": str(getattr(provider, "base_url", "") or ""),
        }

    @staticmethod
    def _is_quota_exhaustion_error(exc: Exception) -> bool:
        """Distinguish exhausted credit from auth, rate-limit, and network errors."""

        message = str(exc or "").lower()
        if "http error 402" in message or "http 402" in message:
            return True
        quota_markers = (
            "insufficient_quota",
            "insufficient quota",
            "quota exceeded",
            "quota_exceeded",
            "insufficient balance",
            "balance insufficient",
            "credit balance",
            "credits exhausted",
            "out of credits",
            "账户余额不足",
            "余额不足",
            "额度不足",
            "额度已用尽",
        )
        return any(marker in message for marker in quota_markers)

    def _call_evaluation_provider(
        self,
        *,
        provider,
        prompt: str,
        schema: Dict[str, object],
        partial_reasoning: List[str],
        partial_output: List[str],
        progress_label: str,
    ) -> Dict[str, object]:
        """Call one evaluator while retaining every delivered stream fragment."""

        self._bump_execution_stat("model_calls_estimated", 1)
        self._bump_execution_stat("evaluation_model_calls", 1)

        def capture(event: ProviderStreamEvent) -> None:
            event_type = str(getattr(event, "type", "") or "")
            text = str(getattr(event, "text", "") or "")
            if not text:
                return
            if event_type == "reasoning_delta":
                partial_reasoning.append(text)
            elif event_type == "text_delta":
                partial_output.append(text)
            else:
                return
            self._emit(
                self._progress_callback,
                "question_scoring",
                "running",
                progress_label,
                reasoning_kind="evaluation_stream",
                reasoning_title="独立评估模型正在审查新问题",
                reasoning_delta=text,
                reasoning_stream=event_type,
            )

        stream_method = getattr(provider, "stream_generate_structured", None)
        if callable(stream_method):
            return dict(
                stream_method(
                    system_prompt=IDENTITY_PROMPT,
                    messages=[{"role": "user", "content": prompt}],
                    response_schema=schema,
                    schema_name="andy_research_question_score",
                    event_callback=capture,
                )
            )
        return dict(
            provider.generate_structured(
                system_prompt=IDENTITY_PROMPT,
                messages=[{"role": "user", "content": prompt}],
                response_schema=schema,
                schema_name="andy_research_question_score",
            )
        )

    def _score_payload_with_evaluator(
        self,
        *,
        prompt: str,
    ) -> Tuple[Dict[str, object], Dict[str, object]]:
        """Score once, handing an interrupted quota-limited draft to the fallback."""

        primary = getattr(self, "evaluation_provider", None)
        main_provider = getattr(self, "provider", None)
        primary_identity = self._provider_identity(primary)
        if primary is None or primary is main_provider:
            return (
                self._structured(
                    "andy_research_question_score",
                    QUESTION_SCORE_SCHEMA,
                    prompt,
                    stage="question_scoring",
                ),
                {
                    "primary": primary_identity,
                    "fallback_used": False,
                    "fallback": {},
                    "fallback_reason": "",
                    "partial_opinion": "",
                    "handoff_id": "",
                },
            )

        prompt = self._prompt_with_live_guidance(prompt, consume_pending=True)

        primary_reasoning: List[str] = []
        primary_output: List[str] = []
        try:
            payload = self._call_evaluation_provider(
                provider=primary,
                prompt=prompt,
                schema=QUESTION_SCORE_SCHEMA,
                partial_reasoning=primary_reasoning,
                partial_output=primary_output,
                progress_label="独立评估模型正在评分",
            )
            return payload, {
                "primary": primary_identity,
                "fallback_used": False,
                "fallback": {},
                "fallback_reason": "",
                "partial_opinion": "",
                "handoff_id": "",
            }
        except Exception as exc:
            if not self._is_quota_exhaustion_error(exc):
                raise ResearchPipelineError(
                    "独立评估模型调用失败；由于错误不是额度耗尽，未自动改用其他模型。"
                ) from exc

        fallback = self.evaluation_fallback_provider
        if fallback is primary:
            raise ResearchPipelineError(
                "独立评估模型额度已耗尽，但兜底评估模型与主评估模型相同，无法安全续接。"
            )
        fallback_identity = self._provider_identity(fallback)
        partial_reasoning_text = "".join(primary_reasoning).strip()
        partial_output_text = "".join(primary_output).strip()
        partial_opinion = "\n\n".join(
            value
            for value in (
                "【主评估器已产生的分析】\n" + partial_reasoning_text
                if partial_reasoning_text
                else "",
                "【主评估器已产生的结构化草稿】\n" + partial_output_text
                if partial_output_text
                else "",
            )
            if value
        ).strip()
        handoff_id = "evaluation-handoff-%s" % uuid.uuid4().hex[:10]
        handoff = {
            "handoff_id": handoff_id,
            "created_at": utc_now(),
            "status": "running",
            "reason": "primary_quota_exhausted",
            "primary": primary_identity,
            "fallback": fallback_identity,
            "partial_reasoning": partial_reasoning_text,
            "partial_output": partial_output_text,
        }
        if self._active_run is not None:
            self._active_run.evaluation_handoffs.append(handoff)
            try:
                self._persist(self._active_run)
            except Exception:
                pass
        self._emit(
            self._progress_callback,
            "scoring",
            "running",
            "主评估模型额度已耗尽；已保存其中断前意见，正在交由兜底评估模型续评",
            reasoning_kind="evaluation_handoff",
            handoff_id=handoff_id,
            primary_model=primary_identity.get("model", ""),
            fallback_model=fallback_identity.get("model", ""),
            partial_opinion=partial_opinion,
        )
        continuation_prompt = f"""
你正在续接另一个评估模型因账户额度耗尽而中断的新问题评分。

要求：
1. 下方原始评分任务仍是完整约束。
2. 下方已产生意见是前一个评估器的工作成果，必须逐条保留、核对并继续；不得假装从未处理过，也不得无理由推翻。
3. 如果结构化草稿在 JSON 中途截断，请补全它；如果某一维度已经形成明确意见，应在最终字段中忠实继承。
4. 最终必须返回符合既定 JSON Schema 的完整评分对象。

## 原始评分任务

{prompt}

## 中断前已保存的全部意见

{partial_opinion or "主评估器在产生可见文本前即报告额度耗尽；请从原始任务继续。"}
""".strip()
        fallback_reasoning: List[str] = []
        fallback_output: List[str] = []
        try:
            payload = self._call_evaluation_provider(
                provider=fallback,
                prompt=continuation_prompt,
                schema=QUESTION_SCORE_SCHEMA,
                partial_reasoning=fallback_reasoning,
                partial_output=fallback_output,
                progress_label="%s 正在续接评估"
                % (fallback_identity.get("model") or "兜底评估模型"),
            )
        except Exception as fallback_exc:
            handoff["status"] = "failed"
            handoff["completed_at"] = utc_now()
            if self._active_run is not None:
                try:
                    self._persist(self._active_run)
                except Exception:
                    pass
            raise ResearchPipelineError(
                "主评估模型额度已耗尽，且兜底评估模型续接失败；中断前意见已保存。"
            ) from fallback_exc
        handoff["status"] = "completed"
        handoff["completed_at"] = utc_now()
        return payload, {
            "primary": primary_identity,
            "fallback_used": True,
            "fallback": fallback_identity,
            "fallback_reason": "primary_quota_exhausted",
            "partial_opinion": partial_opinion,
            "handoff_id": handoff_id,
        }

    def _analyze_input(self, item: ResearchInput) -> Dict[str, object]:
        if not item.source_text and item.problem:
            domain, keywords = derive_problem_metadata(item.problem)
            return {
                "problem": item.problem.strip(),
                "source_summary": "",
                "domain": domain,
                "keywords": keywords,
                "assumptions": [],
            }
        return self._structured(
            "andy_input_analysis",
            INPUT_ANALYSIS_SCHEMA,
            analyze_input_prompt(
                problem=item.problem,
                provided_answer=item.provided_answer,
                source_text=item.source_text,
                source_name=item.source_name,
                research_instructions=item.research_instructions,
            ),
        )

    @staticmethod
    def _source_is_mostly_chinese(text: str) -> bool:
        value = str(text or "")
        if not value:
            return True
        cjk = len(re.findall(r"[\u3400-\u9fff]", value))
        letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", value))
        return bool(letters and cjk / letters >= 0.35)

    @staticmethod
    def _locator_rank(locator: SuppliedAnswerLocator) -> Tuple[int, int, float, int]:
        page_span = max(
            0,
            int(locator.answer_end_page or 0)
            - int(locator.answer_start_page or 0),
        )
        return (
            1 if locator.main_result else 0,
            1 if locator.complete else 0,
            float(locator.confidence or 0.0),
            page_span,
        )

    def _translate_supplied_answer(
        self,
        *,
        source_text: str,
        source_name: str,
        progress: Optional[ProgressCallback],
    ) -> Tuple[str, bool, str]:
        """Return a complete Chinese display copy or one explicit failure."""

        if self._source_is_mostly_chinese(source_text):
            return source_text, False, ""
        translated: List[str] = []
        chunks = split_text_chunks(source_text)
        for index, chunk in enumerate(chunks, start=1):
            chunk_id = "answer-chunk-%d-of-%d" % (index, len(chunks))
            try:
                payload = self._structured(
                    "andy_answer_translation",
                    ANSWER_TRANSLATION_SCHEMA,
                    translate_supplied_answer_chunk_prompt(
                        chunk_id=chunk_id,
                        chunk_text=chunk,
                        source_name=source_name,
                    ),
                    stage="answer_extraction",
                    recoverable=True,
                )
            except ResearchPipelineError as exc:
                return "", True, "答案中文翻译执行失败：%s" % exc
            omissions = self._string_items(payload.get("omissions"))
            translated_text = str(payload.get("translated_text") or "").strip()
            if (
                str(payload.get("chunk_id") or "") != chunk_id
                or not translated_text
                or payload.get("coverage_complete") is not True
                or payload.get("formulas_preserved") is not True
                or omissions
            ):
                reason = "；".join(omissions) or "翻译未确认完整覆盖并保留全部公式"
                return "", True, "答案中文翻译不完整：%s" % reason
            translated.append(translated_text)
            self._emit(
                progress,
                "answer_extraction",
                "running",
                "正在忠实翻译论文答案（%d/%d）" % (index, len(chunks)),
                translation_chunk=index,
                translation_chunk_count=len(chunks),
            )
        return "\n\n".join(translated).strip(), True, ""

    def _extract_supplied_answer(
        self,
        *,
        document: ExtractedDocument,
        problem: str,
        progress: Optional[ProgressCallback],
    ) -> Dict[str, object]:
        """Locate source coordinates, slice source text, and enforce completeness."""

        base_status = AnswerExtractionStatus(
            status="not_found",
            source_name=document.filename,
            complete=True,
            translation_complete=True,
            source_hash=document.sha256,
        )
        windows = iter_document_windows(document)
        locators: List[SuppliedAnswerLocator] = []
        locator_errors: List[str] = []
        self._emit(
            progress,
            "answer_extraction",
            "running",
            "正在按 PDF 页码定位主定理及其完整证明",
            page_count=document.page_count,
            window_count=len(windows),
        )
        for window in windows:
            try:
                payload = self._structured(
                    "andy_supplied_answer_locator",
                    SUPPLIED_ANSWER_LOCATOR_SCHEMA,
                    locate_supplied_answer_prompt(
                        problem=problem,
                        source_name=document.filename,
                        window_id=str(window.get("window_id") or ""),
                        start_page=int(window.get("start_page", 1) or 1),
                        end_page=int(window.get("end_page", 1) or 1),
                        window_text=str(window.get("text") or ""),
                    ),
                    stage="answer_extraction",
                    recoverable=True,
                )
            except ResearchPipelineError as exc:
                locator_errors.append(str(exc))
                continue
            locator = SuppliedAnswerLocator.from_dict(payload)
            locator.window_id = str(window.get("window_id") or "")
            if locator.answer_present:
                locators.append(locator)
        if locator_errors:
            status = AnswerExtractionStatus(
                status="incomplete",
                source_name=document.filename,
                complete=False,
                failure_reason="部分 PDF 页窗的答案定位调用失败，不能排除遗漏完整证明。",
                source_hash=document.sha256,
                extraction_attempts=len(windows),
            )
            return {"present": True, "status": status}
        if not locators:
            base_status.extraction_attempts = len(windows)
            return {"present": False, "status": base_status}

        locator = max(locators, key=self._locator_rank)
        extraction_history: List[Dict[str, object]] = [
            {
                "step": "locator_selected",
                "window_id": locator.window_id,
                "start_page": locator.answer_start_page,
                "end_page": locator.answer_end_page,
                "confidence": locator.confidence,
                "reason": locator.explanation,
            }
        ]
        status = AnswerExtractionStatus(
            status="incomplete",
            source_name=document.filename,
            answer_kind=locator.answer_kind,
            anchors={
                "start": locator.start_anchor,
                "end": locator.end_anchor,
            },
            complete=False,
            confidence=locator.confidence,
            source_hash=document.sha256,
            extraction_attempts=len(windows),
            extraction_history=extraction_history,
        )
        if document.truncated:
            status.failure_reason = (
                "PDF 文本超过 Andy 的字符上限并发生裁剪，无法确认答案没有缺页。"
            )
            return {"present": True, "locator": locator, "status": status}
        if locator.answer_kind == "final_answer_only":
            status.failure_reason = "论文窗口只有结论，没有可独立核验的完整证明。"
            return {"present": True, "locator": locator, "status": status}

        page_count = max(1, document.page_count)
        raw_answer = ""
        page_ranges: List[Dict[str, object]] = []
        audit_reason = locator.incompleteness_reason or locator.explanation
        for audit_index in range(3):
            history_item: Dict[str, object] = {
                "step": "completeness_audit",
                "attempt": audit_index + 1,
                "start_page": locator.answer_start_page,
                "end_page": locator.answer_end_page,
            }
            try:
                raw_answer, page_ranges = extract_located_answer(
                    document,
                    start_page=locator.answer_start_page,
                    end_page=locator.answer_end_page,
                    start_anchor=locator.start_anchor,
                    end_anchor=locator.end_anchor,
                    supporting_page_ranges=locator.supporting_page_ranges,
                )
            except DocumentExtractionError as exc:
                audit_reason = str(exc)
                history_item.update(
                    {"status": "anchor_failed", "reason": audit_reason}
                )
                extraction_history.append(history_item)
                if audit_index >= 2:
                    break
                locator.answer_start_page = max(
                    1, int(locator.answer_start_page or locator.theorem_page or 1) - 1
                )
                locator.answer_end_page = min(
                    page_count,
                    max(locator.answer_start_page, int(locator.answer_end_page or 1) + 1),
                )
                continue
            try:
                audit = self._structured(
                    "andy_answer_completeness",
                    ANSWER_COMPLETENESS_SCHEMA,
                    audit_supplied_answer_prompt(
                        problem=problem,
                        source_name=document.filename,
                        locator=asdict(locator),
                        extracted_answer=raw_answer,
                        neighboring_pages=surrounding_page_text(
                            document,
                            start_page=locator.answer_start_page,
                            end_page=locator.answer_end_page,
                        ),
                    ),
                    stage="answer_extraction",
                    recoverable=True,
                )
            except ResearchPipelineError as exc:
                audit_reason = "答案完整性审查执行失败：%s" % exc
                history_item.update(
                    {"status": "audit_error", "reason": audit_reason}
                )
                extraction_history.append(history_item)
                break
            complete = all(
                audit.get(field) is True
                for field in (
                    "complete",
                    "contains_statement",
                    "contains_assumptions",
                    "contains_full_proof",
                )
            ) and not bool(audit.get("missing_before") or audit.get("missing_after"))
            audit_reason = str(audit.get("reason") or "").strip()
            history_item.update(
                {
                    "status": "complete" if complete else "expand_required",
                    "reason": audit_reason,
                    "contains_statement": audit.get("contains_statement") is True,
                    "contains_assumptions": audit.get("contains_assumptions") is True,
                    "contains_full_proof": audit.get("contains_full_proof") is True,
                    "missing_before": bool(audit.get("missing_before")),
                    "missing_after": bool(audit.get("missing_after")),
                }
            )
            extraction_history.append(history_item)
            if complete:
                locator.complete = True
                break
            if audit_index >= 2:
                break
            suggested_start = int(audit.get("suggested_start_page", 0) or 0)
            suggested_end = int(audit.get("suggested_end_page", 0) or 0)
            if suggested_start:
                locator.answer_start_page = max(1, min(page_count, suggested_start))
            elif audit.get("missing_before"):
                locator.answer_start_page = max(1, locator.answer_start_page - 1)
            if suggested_end:
                locator.answer_end_page = max(
                    locator.answer_start_page, min(page_count, suggested_end)
                )
            elif audit.get("missing_after"):
                locator.answer_end_page = min(page_count, locator.answer_end_page + 1)
            suggested_start_anchor = str(
                audit.get("suggested_start_anchor") or ""
            ).strip()
            suggested_end_anchor = str(
                audit.get("suggested_end_anchor") or ""
            ).strip()
            if suggested_start_anchor:
                locator.start_anchor = suggested_start_anchor
            if suggested_end_anchor:
                locator.end_anchor = suggested_end_anchor
            locator.supporting_page_ranges.extend(
                list(audit.get("additional_supporting_page_ranges") or [])
            )

        status.anchors = {"start": locator.start_anchor, "end": locator.end_anchor}
        status.page_ranges = page_ranges
        status.extraction_attempts += min(3, audit_index + 1)
        if not locator.complete or not raw_answer:
            status.failure_reason = audit_reason or "无法确认论文答案覆盖了完整证明。"
            return {
                "present": True,
                "locator": locator,
                "source_answer_raw": raw_answer,
                "status": status,
            }

        answer_zh, translation_performed, translation_error = (
            self._translate_supplied_answer(
                source_text=raw_answer,
                source_name=document.filename,
                progress=progress,
            )
        )
        status.translation_performed = translation_performed
        status.translation_complete = not bool(translation_error)
        if translation_error:
            extraction_history.append(
                {
                    "step": "translation",
                    "status": "incomplete",
                    "reason": translation_error,
                }
            )
            status.failure_reason = translation_error
            return {
                "present": True,
                "locator": locator,
                "source_answer_raw": raw_answer,
                "status": status,
            }
        status.status = "complete"
        status.complete = True
        status.failure_reason = ""
        extraction_history.append(
            {
                "step": "translation",
                "status": "complete",
                "reason": (
                    "已完成忠实中文翻译并通过覆盖率与公式一致性门禁。"
                    if translation_performed
                    else "原文主要为中文，无需翻译。"
                ),
            }
        )
        return {
            "present": True,
            "locator": locator,
            "source_answer_raw": raw_answer,
            "answer_zh": answer_zh,
            "page_ranges": page_ranges,
            "status": status,
        }

    @staticmethod
    def _string_items(value: object) -> List[str]:
        return [
            str(item).strip()
            for item in list(value or [])
            if str(item).strip()
        ]

    @staticmethod
    def _candidate_refinement_budget(target_question_difficulty: str) -> int:
        """Bound design-loop cost without changing proof verification depth."""

        return {
            "simple": 1,
            "standard": 2,
            "research": 2,
        }.get(str(target_question_difficulty or "research"), 2)

    @staticmethod
    def _question_has_single_research_objective(question: str) -> bool:
        """Conservatively reject an obvious bundle of independently answerable parts."""

        text = str(question or "").strip()
        if not text:
            return False
        if len(re.findall(r"[?？]", text)) > 1:
            return False
        numbered_segments = re.split(
            r"(?:^|[\s；;])(?:\([1-9]\d*\)|（[1-9]\d*）|[1-9]\d*[.)、])",
            text,
        )[1:]
        directive_start_pattern = re.compile(
            r"^\s*(?:(?:[-*#>]+|\*\*)\s*)?"
            r"(?:求|证明|分类|计算|确定|给出|判断|比较|推导|"
            r"(?:prove|show|find|classify|determine|compute|compare)\b)",
            re.IGNORECASE,
        )
        # Numbered assumptions are valid.  Reject only when at least two
        # numbered segments each contain their own answer directive.
        directive_segments = sum(
            1 for segment in numbered_segments if directive_start_pattern.match(segment)
        )
        if directive_segments >= 2:
            return False

        # Also reject unnumbered bundles such as ``证明 A，并计算 B，再比较
        # C``.  A connector only starts a new segment when the following text
        # begins with another answer directive, so ordinary compound premises
        # and phrases such as ``并由此推出`` remain valid.
        directive_clause_pattern = re.compile(
            r"(?:^|[；;。.!?\n：:]|[，,]\s*|\b(?:and|then)\s+|"
            r"(?:并且|同时|以及|且|再|并)\s*)"
            r"\s*(?:(?:[-*#>]+|\*\*)\s*)?"
            r"(?:求|证明|分类|计算|确定|给出|判断|比较|推导|"
            r"(?:prove|show|find|classify|determine|compute|compare)\b)",
            re.IGNORECASE,
        )
        parallel_directives = len(directive_clause_pattern.findall(text))
        return parallel_directives < 2

    @staticmethod
    def _matching_independent_answer_directives(
        question: str,
        directives: object,
    ) -> List[str]:
        """Keep only distinct evaluator quotes that occur verbatim in the question."""

        normalized_question = re.sub(r"\s+", "", str(question or "")).casefold()
        matches: List[str] = []
        seen = set()
        for item in list(directives or []):
            text = str(item or "").strip()
            normalized = re.sub(r"\s+", "", text).casefold()
            if len(normalized) < 4 or normalized not in normalized_question:
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            matches.append(text)
        return matches

    @classmethod
    def _single_objective_conflict_needs_rescore(
        cls,
        score: QuestionScore,
        *,
        literature_required: bool,
    ) -> bool:
        """Rescore a legacy false boolean when it is the sole failing gate."""

        if score.has_single_research_objective:
            return False
        if not cls._question_has_single_research_objective(score.question):
            return False
        score_values = {
            "importance": score.importance,
            "originality": score.originality,
            "feasibility": score.feasibility,
            "coherence": score.coherence,
        }
        if literature_required:
            score_values["literature_grounding"] = score.literature_grounding
        remaining_failures = gate_failures(
            score_values,
            is_existing_rewrite=score.is_existing_rewrite,
            is_simple_patchwork=score.is_simple_patchwork,
            has_feasible_method=score.has_feasible_method,
            contract_version=score.score_contract_version,
            requires_literature_basis=literature_required,
            has_specific_literature_basis=score.has_specific_literature_basis,
            target_question_difficulty=score.target_question_difficulty,
            has_single_research_objective=True,
        )
        return not remaining_failures

    @classmethod
    def _actionable_modification_instructions(
        cls,
        *,
        payload: Dict[str, object],
        gate_failure_items: Sequence[str],
        candidate: Dict[str, object],
        has_single_research_objective: bool,
        target_question_difficulty: str,
    ) -> List[str]:
        """Return explicit generator edits even when a model supplied vague advice."""

        raw_items = cls._string_items(payload.get("modification_instructions"))
        instructions: List[str] = []
        seen = set()

        def add(value: str) -> None:
            text = str(value or "").strip()
            if not text or text in seen:
                return
            seen.add(text)
            instructions.append(text)

        def is_actionable(value: str) -> bool:
            text = str(value or "").strip()
            edit_terms = (
                "删除",
                "改为",
                "限定",
                "补充",
                "引入",
                "替换",
                "保留",
                "合并",
                "收窄",
                "明确",
                "增加",
            )
            target_terms = (
                "题面",
                "核心结论",
                "前提",
                "假设",
                "量词",
                "参数",
                "对象",
                "方法",
                "引理",
                "文献",
                "literature_links",
                "relation_to_input",
            )
            acceptance_terms = (
                "验收标准",
                "验收条件",
                "下一轮",
                "通过条件",
                "必须能够",
                "必须能",
            )
            return (
                len(text) >= 30
                and any(term in text for term in edit_terms)
                and any(term in text for term in target_terms)
                and any(term in text for term in acceptance_terms)
            )

        for index, item in enumerate(raw_items, start=1):
            # Do not disguise advice such as ``提高原创性`` with generic
            # boilerplate.  Only instructions that already contain a concrete
            # edit target, mathematical action and observable acceptance test
            # are allowed to reach the generator verbatim.
            if is_actionable(item):
                add("修改指令 %d：%s" % (index, item.rstrip("。；;") + "。"))

        if not has_single_research_objective:
            add(
                "修改指令：删除题面中的编号小问和并列任务，只保留一个核心定理或"
                "结论；将其余内容改写为前提、定义或该结论的从属条件。验收标准是"
                "整道题可由一个主要结论回答，且不含两个以上可独立作答的问句。"
            )
        if bool(payload.get("is_existing_rewrite")):
            add(
                "修改指令：不要只替换原题参数或记号；明确引入一个改变证明机制的"
                "新结构、边界条件或对象，并在 relation_to_input 中逐字说明新增机制。"
                "验收标准是去掉新记号后仍不能还原为原题。"
            )
        if bool(payload.get("is_simple_patchwork")):
            add(
                "修改指令：删除彼此无推导关系的拼接条件，保留一个统一数学机制，"
                "并让全部前提服务于同一结论。验收标准是 plausible_methods 中至少"
                "有一条方法能解释各前提如何共同导向该结论。"
            )
        if not bool(payload.get("has_feasible_method")):
            add(
                "修改指令：把题面收窄到当前证据可处理的范围，并补充一个可立即执行"
                "的证明入口及其关键中间目标。验收标准是评估器能列出至少一种具体"
                "方法及第一条待证引理，而不是只给出研究领域名称。"
            )

        gate_policy = QUESTION_DIFFICULTY_GATE_POLICY[
            normalize_target_question_difficulty(target_question_difficulty)
        ]
        minimum = float(gate_policy["min_dimension_score"])
        dimension_specs = {
            "importance": (
                "重要性",
                "删除只重复原题结论的表述，把核心结论改成能够解决 "
                "relation_to_input 中一个明确缺口、并严格推出一个可复用数学后果的命题",
                "题面只有一个核心结论，且 motivation 明确写出该结论成立后新增的具体推论",
            ),
            "originality": (
                "原创性",
                "不要只替换参数或记号；在题面中引入 novelty_claim 所述、会改变证明机制的"
                "结构条件、边界情形或对象，并在 relation_to_input 中逐项写出与最近问题的实质差异",
                "去掉新符号后仍不能还原为原题或已知问题，且至少有一个必要引理与原路线不同",
            ),
            "feasibility": (
                "可行性",
                "收窄题面的量词、参数范围或研究对象，使 plausible_methods 中的一种方法可直接启动；"
                "同时明确该方法首先需要证明的一个关键引理",
                "评估器能够从题面和方法说明中指出第一条待证引理以及完成证明所需的有限步骤",
            ),
            "coherence": (
                "连贯性",
                "删除不能被同一证明方法使用的拼接前提，只保留服务于核心结论的假设；"
                "在 plausible_methods 中逐项说明每个保留前提在哪个证明步骤被使用",
                "每个前提都能映射到同一条证明链，且不存在可独立作答的第二个问题",
            ),
            "literature_grounding": (
                "文献依据",
                "在 literature_links 中绑定一个有效 source_id，写明该文献的具体定理、方法或缺口，"
                "再把核心结论改成对该结果作出的实质推广、限制或反向检验",
                "文献标识可在来源清单中核对，basis 与 modification 都指向题面中的同一数学改动",
            ),
        }
        active_dimensions = ["importance", "originality", "feasibility", "coherence"]
        if str(payload.get("score_contract_version") or "v1") == "v2-literature":
            active_dimensions.append("literature_grounding")
        low_dimensions = [
            name
            for name in active_dimensions
            if float(payload.get(name, 0.0) or 0.0) < minimum
        ]
        if gate_failure_items and not low_dimensions:
            low_dimensions = [
                min(
                    active_dimensions,
                    key=lambda name: float(payload.get(name, 0.0) or 0.0),
                )
            ]
        for name in low_dimensions:
            label, mathematical_edit, acceptance = dimension_specs[name]
            reason = str(payload.get("%s_reason" % name) or "未给出可核对理由").strip()
            add(
                "修改指令：缺陷是%s维度仅得 %.1f 分（评估理由：%s）。数学修改：%s。"
                "验收标准：%s。"
                % (
                    label,
                    float(payload.get(name, 0.0) or 0.0),
                    reason[:500],
                    mathematical_edit,
                    acceptance,
                )
            )
        if gate_failure_items and not instructions:
            add(
                "修改指令：缺陷是以下门禁仍未通过：%s。数学修改：将题面限定为一个"
                "可由当前可行方法直接处理的核心结论，删除与该结论无依赖关系的前提，"
                "并明确第一条待证引理。验收标准：下一轮这些失败项全部消失，且每项"
                "都有可在题面或方法说明中定位的证据。"
                % "；".join(str(item) for item in gate_failure_items)
            )
        if str(target_question_difficulty) == "simple":
            add(
                "修改指令：保持简单级目标为一个边界明确、可用标准工具完整证明的"
                "结论；删除非必要的全分类或开放式扩展。验收标准是存在短而完整的"
                "证明路线，但仍不是原题的直接改写。"
            )
        return instructions

    @staticmethod
    def _preserve_active_candidate_identity(
        previous: Dict[str, object],
        refined: Dict[str, object],
    ) -> Dict[str, object]:
        """Keep every refinement on one logical question instead of forking IDs."""

        result = dict(refined or {})
        stable_id = str(previous.get("candidate_id") or "").strip()
        if stable_id:
            result["candidate_id"] = stable_id
        return result

    @staticmethod
    def _memory_without_original_prompt(memory_text: str, original_prompt: str) -> str:
        """Prevent the current original-problem prompt re-entering later stages."""

        text = str(memory_text or "")
        excluded = str(original_prompt or "").strip()
        if not excluded:
            return text
        return text.replace(excluded, "[当前原题专用提示已从新问题阶段隔离]")

    @staticmethod
    def _web_source_id(url: str, title: str) -> str:
        seed = str(url or "").strip() or str(title or "").strip()
        return "web-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]

    @staticmethod
    def _literature_registry(
        reference_papers: Sequence[ReferencePaperAnalysis],
        synthesis: LiteratureSynthesis,
    ) -> Dict[str, str]:
        registry = {
            item.source_id: (item.title or item.source_name)
            for item in reference_papers
            if item.source_id
        }
        for item in synthesis.related_literature:
            source_id = str(item.get("source_id") or "").strip()
            title = str(item.get("title") or "").strip()
            if source_id and title:
                registry[source_id] = title
        return registry

    @classmethod
    def _normalize_candidate_literature(
        cls,
        candidate: Dict[str, object],
        registry: Dict[str, str],
        *,
        inherited_links: Optional[Sequence[Dict[str, object]]] = None,
    ) -> Dict[str, object]:
        """Keep only source-level links that resolve to the persisted registry."""
        normalized = dict(candidate or {})
        raw_links = list(normalized.get("literature_links") or [])
        if not raw_links and inherited_links:
            raw_links = list(inherited_links)
        links: List[Dict[str, object]] = []
        seen = set()
        for raw in raw_links:
            if not isinstance(raw, dict):
                continue
            source_id = str(raw.get("source_id") or "").strip()
            basis = str(raw.get("basis") or "").strip()
            modification = str(raw.get("modification") or "").strip()
            if source_id not in registry or not basis or not modification:
                continue
            identity = (source_id, basis.casefold(), modification.casefold())
            if identity in seen:
                continue
            seen.add(identity)
            links.append(
                {
                    "source_id": source_id,
                    "source_title": registry[source_id],
                    "relation_type": str(
                        raw.get("relation_type") or "derived_from"
                    ).strip(),
                    "basis": basis,
                    "modification": modification,
                    "caveat": str(raw.get("caveat") or "").strip(),
                }
            )
        normalized["literature_links"] = links
        normalized["closest_prior_work"] = str(
            normalized.get("closest_prior_work") or ""
        ).strip()
        normalized["literature_caveats"] = cls._string_items(
            normalized.get("literature_caveats")
        )
        return normalized

    def _analyze_reference_corpus(
        self,
        *,
        item: ResearchInput,
        problem: str,
        source_summary: str,
        sources: List[EvidenceSource],
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> tuple[List[ReferencePaperAnalysis], LiteratureSynthesis]:
        """Analyze supplied papers separately, then build one traceable synthesis."""
        documents = list(item.reference_documents or [])
        if not documents:
            return [], LiteratureSynthesis()
        if len(documents) > MAX_REFERENCE_DOCUMENTS:
            raise ValueError("At most 8 reference papers may be analyzed in one run.")
        source_ids = [str(document.source_id or "").strip() for document in documents]
        if any(not source_id for source_id in source_ids):
            raise ValueError("Every reference paper requires a stable source_id.")
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("Reference paper source_id values must be unique.")
        if any(not str(document.text or "").strip() for document in documents):
            raise ValueError("Every reference paper must contain extractable text.")

        analyses: List[ReferencePaperAnalysis] = []
        self._emit(
            progress,
            "reference_analysis",
            "running",
            "正在逐篇分析参考论文",
            paper_count=len(documents),
        )
        for index, document in enumerate(documents, start=1):
            payload = self._structured(
                "andy_reference_paper_analysis",
                REFERENCE_PAPER_ANALYSIS_SCHEMA,
                analyze_reference_paper_prompt(
                    source_id=document.source_id,
                    source_name=document.name,
                    source_text=document.text,
                    main_problem=problem,
                    main_source_summary=source_summary,
                    size_bytes=document.size_bytes,
                    content_type=document.content_type,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                ),
                stage="reference_analysis",
            )
            # Provenance always comes from the uploaded-file metadata, never
            # from document text or a model-produced identifier.
            analysis = ReferencePaperAnalysis(
                source_id=document.source_id,
                source_name=document.name,
                title=str(payload.get("title") or document.name).strip(),
                summary=str(payload.get("summary") or "").strip(),
                main_results=self._string_items(payload.get("main_results")),
                methods=self._string_items(payload.get("methods")),
                assumptions=self._string_items(payload.get("assumptions")),
                limitations=self._string_items(payload.get("limitations")),
                open_directions=self._string_items(payload.get("open_directions")),
                relation_to_main=str(payload.get("relation_to_main") or "").strip(),
                size_bytes=max(0, int(document.size_bytes or 0)),
                content_type=str(document.content_type or ""),
                character_count=len(str(document.text or "")),
            )
            analyses.append(analysis)
            self._append_source(
                EvidenceSource(
                    source_id=analysis.source_id,
                    title=analysis.title or analysis.source_name,
                    snippet=analysis.summary or "用户上传的参考论文",
                    source_type="user_reference_document",
                )
            )
            self._emit(
                progress,
                "reference_analysis",
                "running",
                "参考论文分析完成 %d/%d" % (index, len(documents)),
                source_id=analysis.source_id,
                title=analysis.title,
            )
        self._emit(
            progress,
            "reference_analysis",
            "completed",
            "参考论文逐篇分析完成",
            paper_count=len(analyses),
        )

        self._emit(
            progress,
            "literature_synthesis",
            "running",
            "正在比较论文异同、互补方向与研究缺口",
        )
        payload = self._structured(
            "andy_literature_synthesis",
            LITERATURE_SYNTHESIS_SCHEMA,
            synthesize_literature_prompt(
                main_problem=problem,
                main_source_summary=source_summary,
                reference_papers=[asdict(analysis) for analysis in analyses],
                related_literature=(),
                research_instructions=research_instructions,
                memory_context=memory_context,
            ),
            stage="literature_synthesis",
        )

        reference_registry = {
            analysis.source_id: (analysis.title or analysis.source_name)
            for analysis in analyses
        }
        raw_to_canonical = {source_id: source_id for source_id in reference_registry}
        related_literature: List[Dict[str, object]] = []
        related_by_url: Dict[str, Dict[str, object]] = {}
        for raw in list(payload.get("related_literature") or []):
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            url = str(raw.get("url") or "").strip()
            if not title:
                continue
            canonical_id = self._web_source_id(url, title)
            raw_id = str(raw.get("source_id") or "").strip()
            if raw_id:
                raw_to_canonical[raw_id] = canonical_id
            record = {
                "source_id": canonical_id,
                "title": title,
                "url": url,
                "summary": str(raw.get("summary") or "").strip(),
                "relation_to_corpus": str(
                    raw.get("relation_to_corpus") or ""
                ).strip(),
                "difference": str(raw.get("difference") or "").strip(),
                "caveat": str(raw.get("caveat") or "").strip(),
            }
            identity = url or canonical_id
            if identity not in related_by_url:
                related_by_url[identity] = record
                related_literature.append(record)

        # If the controlled literature stage used Tavily but omitted a result
        # from its structured list, preserve the hit honestly as an
        # unsynthesized search source instead of silently dropping it.
        for source in sources:
            if source.source_type != "web_search_tool" or not source.url:
                continue
            canonical_id = source.source_id or self._web_source_id(
                source.url, source.title
            )
            if source.url in related_by_url:
                continue
            record = {
                "source_id": canonical_id,
                "title": source.title,
                "url": source.url,
                "summary": source.snippet,
                "relation_to_corpus": "文献综合阶段按需检索到的相近资料。",
                "difference": "尚未形成经结构化综合确认的差异结论。",
                "caveat": "仅记录检索命中；不能据此证明新颖性或数学结论。",
            }
            related_by_url[source.url] = record
            related_literature.append(record)

        full_registry = {
            **reference_registry,
            **{
                str(record["source_id"]): str(record["title"])
                for record in related_literature
            },
        }
        relations: List[LiteratureRelation] = []
        for raw in list(payload.get("relations") or []):
            if not isinstance(raw, dict):
                continue
            from_id = raw_to_canonical.get(
                str(raw.get("from_source_id") or "").strip(),
                str(raw.get("from_source_id") or "").strip(),
            )
            to_id = raw_to_canonical.get(
                str(raw.get("to_source_id") or "").strip(),
                str(raw.get("to_source_id") or "").strip(),
            )
            explanation = str(raw.get("explanation") or "").strip()
            if from_id not in full_registry or to_id not in full_registry or not explanation:
                continue
            relations.append(
                LiteratureRelation(
                    from_source_id=from_id,
                    to_source_id=to_id,
                    relation_type=str(
                        raw.get("relation_type") or "mathematical_relation"
                    ).strip(),
                    explanation=explanation,
                    evidence=self._string_items(raw.get("evidence")),
                )
            )

        synthesis = LiteratureSynthesis(
            overview=str(payload.get("overview") or "").strip(),
            common_themes=self._string_items(payload.get("common_themes")),
            differences=self._string_items(payload.get("differences")),
            complementary_connections=self._string_items(
                payload.get("complementary_connections")
            ),
            research_gaps=self._string_items(payload.get("research_gaps")),
            candidate_directions=self._string_items(
                payload.get("candidate_directions")
            ),
            relations=relations,
            related_literature=related_literature,
        )
        for record in related_literature:
            self._append_source(
                EvidenceSource(
                    source_id=str(record["source_id"]),
                    title=str(record["title"]),
                    url=str(record["url"]),
                    snippet=str(record["summary"]),
                    source_type="retrieved_literature",
                )
            )
        self._emit(
            progress,
            "literature_synthesis",
            "completed",
            "跨文献综合完成",
            relation_count=len(relations),
            research_gap_count=len(synthesis.research_gaps),
            related_literature_count=len(related_literature),
        )
        return analyses, synthesis

    def _retrieve(self, query: str) -> List[EvidenceSource]:
        if self.retriever is None or self._external_search_forbidden:
            return []
        self._bump_execution_stat("search_requests")
        provider_name = "%s.%s" % (
            self.retriever.__class__.__module__,
            self.retriever.__class__.__name__,
        )
        key = self._execution_cache.search_key(
            provider=provider_name,
            tool="pipeline_retriever",
            query=query,
            options={
                "result_type": "EvidenceSource[]",
                "run_scope": True,
            },
            schema="andy-search-v1",
        )
        cached = self._execution_cache.get_search(key)
        if cached is not None:
            self._bump_execution_stat("search_cache_hits")
            return list(cached)
        try:
            self._bump_execution_stat("search_executions")
            result = list(self.retriever(query))
            self._execution_cache.store_search(
                key,
                result,
                successful=bool(result),
            )
            self._sync_execution_stats()
            return result
        except Exception:
            self._bump_execution_stat("search_errors")
            return []

    @staticmethod
    def _verification_dimensions_complete(
        verification: object,
    ) -> bool:
        if not isinstance(verification, dict):
            return False
        return all(
            isinstance(verification.get(key), dict)
            and type(verification[key].get("passed")) is bool
            for key in (
                "assumption_result",
                "computation_result",
                "logic_result",
            )
        )

    @classmethod
    def _verification_passes_complete_gate(
        cls,
        verification: object,
    ) -> bool:
        return bool(
            isinstance(verification, dict)
            and verification.get("passed") is True
            and cls._verification_dimensions_complete(verification)
            and all(
                verification[key].get("passed") is True
                for key in (
                    "assumption_result",
                    "computation_result",
                    "logic_result",
                )
            )
        )

    @staticmethod
    def _verification_is_execution_error(
        verification: object,
    ) -> bool:
        if not isinstance(verification, dict):
            return True
        if (
            verification.get("execution_failed") is True
            or verification.get("infrastructure_error") is True
            or verification.get("input_truncated") is True
            or bool(verification.get("error"))
        ):
            return True
        execution_error_values = {
            "verification_error",
            "verification_contract_error",
            "provider_error",
            "timeout",
            "unavailable",
            "verification_input_truncated",
            "execution_failed",
            "error",
        }
        # Inspect every status-bearing field independently.  A provider may
        # return a mathematical verdict alongside ``status=error``; using the
        # first non-empty field would incorrectly turn that infrastructure
        # failure into a mathematical rejection and permit fallback/downgrade.
        return any(
            str(verification.get(key) or "").strip().lower()
            in execution_error_values
            for key in ("overall_verdict", "verdict", "status")
        )

    def _normalize_verification_contract(
        self,
        verification: Dict[str, object],
        *,
        progress: Optional[ProgressCallback],
        stage: str,
        scope: str,
    ) -> Dict[str, object]:
        """Reject partial reviewer payloads as infrastructure errors."""
        if self._verification_dimensions_complete(verification):
            normalized = dict(verification)
            if not self._verification_passes_complete_gate(normalized):
                normalized["passed"] = False
            return normalized
        self._bump_execution_stat("verification_errors")
        self._emit(
            progress,
            stage,
            "failed",
            "核验器没有返回完整的前提、计算、逻辑三维结果；已按执行故障停止放行",
            reasoning_kind="verification_contract_error",
            scope=scope,
        )
        return {
            "status": "error",
            "passed": False,
            "overall_verdict": "verification_contract_error",
            "summary": (
                "核验器返回的数据缺少完整的前提、计算或逻辑维度；"
                "该结果未缓存，也没有被解释为数学错误。"
            ),
            "repair_targets": [],
        }

    def _verify(
        self,
        *,
        claim: str,
        proof: str,
        context: str,
        project_slug: str,
        research_instructions: str = "",
        progress: Optional[ProgressCallback] = None,
        stage: str = "proof_verification",
        scope: str = "final",
    ) -> Dict[str, object]:
        def forward_verification(event: Dict[str, object]) -> None:
            payload = dict(event or {})
            message = str(
                payload.pop("message", "")
                or "正在执行独立数学核验"
            )
            status = str(payload.pop("status", "") or "running")
            payload.pop("stage", None)
            event_name = str(payload.pop("event", "") or "")
            if event_name and not payload.get("reasoning_kind"):
                payload["reasoning_kind"] = event_name
            self._emit(
                progress,
                stage,
                status,
                message,
                **payload,
            )

        verification_context = str(context or "")
        effective_instructions = self._effective_research_instructions(
            research_instructions,
        )
        frozen_live_guidance = list(self._live_guidance_history)
        if effective_instructions.strip():
            verification_context = (
                verification_context
                + "\n\nResearcher requirements (constraints to check, not mathematical evidence):\n"
                + effective_instructions.strip()[:20_000]
            ).strip()
        if (
            estimate_token_count(str(claim or ""))
            + estimate_token_count(str(proof or ""))
            + estimate_token_count(verification_context)
            > 100_000
        ):
            self._bump_execution_stat("verification_input_truncations")
            self._emit(
                progress,
                stage,
                "failed",
                "核验输入超过完整审查预算，已保留检查点并停止；不会把裁剪后的结果当作数学失败",
                reasoning_kind="verification_input_truncated",
                scope=scope,
            )
            return {
                "passed": False,
                "overall_verdict": "verification_input_truncated",
                "summary": "完整输入超过核验预算，未执行裁剪后的不完整核验。",
                "repair_targets": [],
                "input_truncated": True,
            }
        provider_identity = self._provider_cache_identity(
            self.verification_provider
        )
        source_manifest = [
            asdict(source)
            for source in list(self._current_sources or [])
        ]
        cache_key = self._execution_cache.verification_key(
            statement=claim,
            proof=proof,
            context=verification_context,
            sources=source_manifest,
            research_instructions=effective_instructions,
            live_guidance=frozen_live_guidance,
            scope=scope,
            dimensions=("assumption", "computation", "logic"),
            provider=provider_identity["provider"],
            model=provider_identity["model"],
            reasoning_effort=provider_identity["reasoning_effort"],
            reviewer_count=1,
            prompt_version="andy-verification-prompts-v2",
            schema_version="andy-verification-result-v1",
            code_version="andy-verification-code-v1",
            provider_options={
                "inherit_from_main": True,
            },
        )
        self._bump_execution_stat("verification_requests")
        cached_certificate = self._execution_cache.get_verification(cache_key)
        if cached_certificate is not None:
            self._bump_execution_stat("verification_cache_hits")
            cached_result = dict(cached_certificate.result)
            cached_result["_cache"] = {
                "status": "hit",
                "key": cache_key,
                "stored_at": cached_certificate.stored_at,
                "can_pass_gate": bool(
                    self._execution_cache.certificate_passes_gate(
                        cached_certificate
                    )
                ),
            }
            self._emit(
                progress,
                stage,
                "running",
                "完全相同的核验输入已命中当前任务缓存，复用版本绑定的核验证书",
                reasoning_kind="verification_cache_hit",
                cache_key=cache_key[:16],
                scope=scope,
                passed=bool(cached_result.get("passed")),
            )
            return self._normalize_verification_contract(
                cached_result,
                progress=progress,
                stage=stage,
                scope=scope,
            )

        runtime = {
            "provider": self.verification_provider,
            "verification_provider": self.verification_provider,
            "verification_provider_inherit_from_main": True,
            "verification_dimension_review_count": 1,
            "project_slug": project_slug,
            "verification_progress": forward_verification,
            # Freeze the context snapshot for all three dimensions.  Guidance
            # submitted after verification starts applies at the next
            # checkpoint instead of changing the target mid-certificate.
            "live_guidance_provider": lambda: [],
        }
        try:
            self._bump_execution_stat("verification_executions")
            self._bump_execution_stat("verifier_model_calls_estimated", 3)
            self._bump_execution_stat("model_calls_estimated", 3)
            result = dict(
                self.verifier(
                    runtime,
                    claim=claim,
                    proof=proof,
                    context=verification_context,
                    project_slug=project_slug,
                    scope=scope,
                    review_count=1,
                )
            )
            result = self._normalize_verification_contract(
                result,
                progress=progress,
                stage=stage,
                scope=scope,
            )
            if self._verification_is_execution_error(result):
                return result
            stored = self._execution_cache.store_verification(
                cache_key,
                result,
            )
            result["_cache"] = {
                "status": "stored" if stored else "not_cacheable",
                "key": cache_key,
                "can_pass_gate": bool(
                    stored
                    and self._verification_passes_complete_gate(result)
                ),
            }
            self._sync_execution_stats()
            return result
        except Exception as exc:
            self._bump_execution_stat("verification_errors")
            self._emit(
                progress,
                stage,
                "failed",
                "独立核验调用失败",
                reasoning_kind="verification_failed",
                verification_error="核验服务执行失败",
            )
            return {
                "passed": False,
                "overall_verdict": "verification_error",
                "summary": "核验服务执行失败；具体异常仅保留在本地服务器日志中。",
                "repair_targets": [],
            }

    @staticmethod
    def _verification_feedback(payload: Dict[str, object]) -> str:
        details: List[str] = []
        for key in ["repair_targets", "critical_errors", "gaps", "errors"]:
            value = payload.get(key)
            if isinstance(value, list):
                details.extend(str(item) for item in value if str(item).strip())
        if not details and payload.get("summary"):
            details.append(str(payload["summary"]))
        return "\n".join("- %s" % item for item in details)

    @staticmethod
    def _normalized_problem(text: str) -> str:
        """Normalize a problem statement for deterministic duplicate checks."""
        return "".join(str(text or "").casefold().split())

    @staticmethod
    def _initial_stage_research_instructions(text: str) -> str:
        """Keep future research requirements without executing them in the original stage."""
        requirements = str(text or "").strip()
        boundary = (
            "【当前阶段边界】只求解或核验用户的原问题。"
            "仅立即应用与原题的语言、格式、方法、检索限制和正确性有关的要求；"
            "凡是要求在原题通过后生成、评分、规划或证明新研究问题的内容，"
            "必须保留到后续阶段，本阶段不得执行，也不得把后续证明大纲写入原题解答。"
        )
        if not requirements:
            return boundary
        return "%s\n\n【完整研究要求】\n%s" % (boundary, requirements)

    def _solve_initial_light(
        self,
        *,
        problem: str,
        source_text: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback] = None,
    ) -> InitialAnswerResult:
        """Generate once without search/tools, then run one complete final check."""

        initial_requirements = self._initial_stage_research_instructions(
            research_instructions
        )
        solution = self._structured(
            "andy_initial_solution_light",
            SOLUTION_SCHEMA,
            solve_initial_prompt(
                problem=problem,
                source_text=source_text,
                sources=sources,
                research_instructions=initial_requirements,
                memory_context=memory_context,
            )
            + (
                "\n\n这是经过确定性复杂度路由的轻量原题阶段。"
                "只生成一次完整结构化解答；不要检索、不要调用工具、"
                "不要在本阶段自行重复核验。"
            ),
            stage="initial_solution_light",
        )
        self._bump_execution_stat("initial_light_generations")
        self._emit(
            progress,
            "initial_solution",
            "running",
            "轻量路径已一次生成原问题解答，正在执行完整三维终验",
            reasoning_kind="public_derivation",
            reasoning_title="原问题的公开解题步骤",
            reasoning_steps=self._public_solution_steps(solution),
            reasoning_conclusion=str(solution.get("answer") or "")[:8_000],
            execution_path="initial_solution_light",
        )
        verification = self._verify(
            claim=problem,
            proof="%s\n\n%s" % (solution["answer"], solution["proof"]),
            context=source_text,
            project_slug=project_slug,
            research_instructions=initial_requirements,
            progress=progress,
            stage="initial_verification",
            scope="initial_final",
        )
        self._emit(
            progress,
            "initial_verification",
            "running",
            (
                "轻量解答通过完整三维终验"
                if verification.get("passed")
                else "轻量解答未通过完整三维终验，将升级到标准原题路径"
            ),
            reasoning_kind="verification_result",
            reasoning_title="轻量解答的完整三维终验",
            reasoning_steps=self._public_verification_steps(verification),
            reasoning_conclusion=str(
                verification.get("summary") or ""
            )[:8_000],
            passed=bool(verification.get("passed")),
            execution_path="initial_solution_light",
        )
        return InitialAnswerResult(
            problem=problem,
            answer_origin="generated",
            answer=str(solution.get("answer") or ""),
            proof=str(solution.get("proof") or ""),
            methods=[str(item) for item in solution.get("methods", [])],
            sources_used=[
                str(item) for item in solution.get("sources_used", [])
            ],
            limitations=[
                str(item) for item in solution.get("limitations", [])
            ],
            verification=verification,
            attempts=[
                InitialAnswerAttempt(
                    attempt_id="initial-generated-light-1",
                    origin="generated",
                    answer=str(solution.get("answer") or ""),
                    proof=str(solution.get("proof") or ""),
                    verification=dict(verification),
                    created_at=utc_now(),
                )
            ],
            active_attempt_id="initial-generated-light-1",
        )

    def _solve_initial(
        self,
        *,
        problem: str,
        source_text: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback] = None,
    ) -> InitialAnswerResult:
        initial_requirements = self._initial_stage_research_instructions(
            research_instructions
        )
        solution = self._structured(
            "andy_initial_solution",
            SOLUTION_SCHEMA,
            solve_initial_prompt(
                problem=problem,
                source_text=source_text,
                sources=sources,
                research_instructions=initial_requirements,
                memory_context=memory_context,
            ),
        )
        self._emit(
            progress,
            "initial_solution",
            "running",
            "已生成原问题的初步解答，正在进行独立核验",
            reasoning_kind="public_derivation",
            reasoning_title="原问题的公开解题步骤",
            reasoning_steps=self._public_solution_steps(solution),
            reasoning_conclusion=str(solution.get("answer") or "")[:8_000],
        )
        verification = self._verify(
            claim=problem,
            proof="%s\n\n%s" % (solution["answer"], solution["proof"]),
            context=source_text,
            project_slug=project_slug,
            research_instructions=initial_requirements,
            progress=progress,
            stage="initial_verification",
        )
        self._emit(
            progress,
            "initial_verification",
            "running",
            "独立核验已返回，正在根据结论决定是否修正",
            reasoning_kind="verification_result",
            reasoning_title="原问题答案的独立核验",
            reasoning_steps=self._public_verification_steps(verification),
            reasoning_conclusion=(
                "原问题答案通过独立核验。"
                if verification.get("passed")
                else "原问题答案未通过独立核验，将进入修正。"
            ),
            passed=bool(verification.get("passed")),
        )
        attempts = [
            InitialAnswerAttempt(
                attempt_id="initial-generated-1",
                origin="generated",
                answer=str(solution.get("answer") or ""),
                proof=str(solution.get("proof") or ""),
                verification=dict(verification),
                created_at=utc_now(),
            )
        ]
        repaired_answer = ""
        repaired_proof = ""
        repaired_verification: Dict[str, object] = {}
        if (
            not verification.get("passed")
            and not self._verification_is_execution_error(verification)
        ):
            repaired = self._structured(
                "andy_initial_solution_repair",
                SOLUTION_SCHEMA,
                solve_initial_prompt(
                    problem=problem,
                    source_text=source_text,
                    sources=sources,
                    feedback=self._verification_feedback(verification),
                    research_instructions=initial_requirements,
                    memory_context=memory_context,
                ),
            )
            self._emit(
                progress,
                "initial_correction",
                "running",
                "已根据核验反馈修正原问题解答，正在再次核验",
                reasoning_kind="public_derivation",
                reasoning_title="原问题修正后的公开推导",
                reasoning_steps=self._public_solution_steps(repaired),
                reasoning_conclusion=str(repaired.get("answer") or "")[:8_000],
            )
            repaired_verification = self._verify(
                claim=problem,
                proof="%s\n\n%s" % (repaired["answer"], repaired["proof"]),
                context=source_text,
                project_slug=project_slug,
                research_instructions=initial_requirements,
                progress=progress,
                stage="initial_verification",
            )
            self._emit(
                progress,
                "initial_verification",
                "running",
                "修正答案的独立核验已返回",
                reasoning_kind="verification_result",
                reasoning_title="修正答案的独立核验",
                reasoning_steps=self._public_verification_steps(
                    repaired_verification
                ),
                reasoning_conclusion=(
                    "修正答案通过独立核验。"
                    if repaired_verification.get("passed")
                    else "修正答案仍未通过独立核验；报告将保留具体缺口。"
                ),
                passed=bool(repaired_verification.get("passed")),
            )
            repaired_answer = str(repaired.get("answer") or "")
            repaired_proof = str(repaired.get("proof") or "")
            attempts.append(
                InitialAnswerAttempt(
                    attempt_id="initial-generated-repair-2",
                    origin="repaired",
                    answer=repaired_answer,
                    proof=repaired_proof,
                    verification=dict(repaired_verification),
                    created_at=utc_now(),
                )
            )
        active_attempt = next(
            (
                attempt
                for attempt in reversed(attempts)
                if attempt.verification.get("passed")
            ),
            attempts[-1],
        )
        return InitialAnswerResult(
            problem=problem,
            answer_origin="generated",
            answer=str(solution.get("answer") or ""),
            proof=str(solution.get("proof") or ""),
            methods=[str(item) for item in solution.get("methods", [])],
            sources_used=[str(item) for item in solution.get("sources_used", [])],
            limitations=[str(item) for item in solution.get("limitations", [])],
            verification=verification,
            corrected_answer=repaired_answer,
            corrected_proof=repaired_proof,
            correction_verification=dict(repaired_verification),
            attempts=attempts,
            active_attempt_id=active_attempt.attempt_id,
        )

    def _score_candidate(
        self,
        *,
        candidate: Dict[str, object],
        original_problem: str,
        sources: Sequence[EvidenceSource],
        research_instructions: str,
        memory_context: str,
        scoring_feedback: str = "",
        revision: int = 0,
        literature_context: object = None,
        literature_required: bool = False,
        question_direction_prompt: str = "",
        target_question_difficulty: str = "standard",
    ) -> QuestionScore:
        target_question_difficulty = normalize_target_question_difficulty(
            target_question_difficulty
        )
        scoring_prompt = score_question_prompt(
            question=str(candidate.get("question") or ""),
            original_problem=original_problem,
            candidate_context=candidate,
            sources=sources,
            research_instructions=research_instructions,
            memory_context=memory_context,
            scoring_feedback=scoring_feedback,
            literature_context=literature_context,
            literature_required=literature_required,
            question_direction_prompt=question_direction_prompt,
            target_question_difficulty=target_question_difficulty,
        )
        payload, evaluation_audit = self._score_payload_with_evaluator(
            prompt=scoring_prompt
        )

        score_contract = (
            SCORE_CONTRACT_V2_LITERATURE
            if literature_required
            else SCORE_CONTRACT_V1
        )
        importance = normalize_score(payload.get("importance"))
        originality = normalize_score(payload.get("originality"))
        feasibility = normalize_score(payload.get("feasibility"))
        coherence = normalize_score(payload.get("coherence"))
        literature_grounding = (
            normalize_score(payload.get("literature_grounding"))
            if literature_required
            else 0.0
        )
        literature_grounding_reason = str(
            payload.get("literature_grounding_reason") or ""
        ).strip()
        if literature_required:
            literature_grounding_reason = (
                literature_grounding_reason
                or (
                    "评分模型未提供文献依据充分度文字理由；系统保留其 "
                    "%.1f/10 数值评分，并将缺失理由明确记录。"
                    % literature_grounding
                )
            )
        else:
            literature_grounding_reason = (
                literature_grounding_reason
                or "本任务未提供参考论文；v1 评分契约不启用文献依据充分度维度。"
            )
        score_values = {
            "importance": importance,
            "originality": originality,
            "feasibility": feasibility,
            "coherence": coherence,
        }
        if literature_required:
            score_values["literature_grounding"] = literature_grounding
        dimension_reasons = {
            "importance": str(payload.get("importance_reason") or "").strip()
            or "评分模型未提供重要性文字理由；系统保留其 %.1f/10 数值评分。"
            % importance,
            "originality": str(payload.get("originality_reason") or "").strip()
            or "评分模型未提供原创性文字理由；系统保留其 %.1f/10 数值评分。"
            % originality,
            "feasibility": str(payload.get("feasibility_reason") or "").strip()
            or "评分模型未提供可行性文字理由；系统保留其 %.1f/10 数值评分。"
            % feasibility,
            "coherence": str(payload.get("coherence_reason") or "").strip()
            or "评分模型未提供连贯性文字理由；系统保留其 %.1f/10 数值评分。"
            % coherence,
        }
        total = weighted_total(
            score_values,
            contract_version=score_contract,
        )
        existing_rewrite = bool(payload.get("is_existing_rewrite"))
        patchwork = bool(payload.get("is_simple_patchwork"))
        feasible_method = bool(payload.get("has_feasible_method"))
        question_text = str(candidate.get("question") or "")
        model_single_objective = bool(payload.get("has_single_research_objective"))
        deterministic_single_objective = self._question_has_single_research_objective(
            question_text
        )
        quoted_parallel_directives = self._matching_independent_answer_directives(
            question_text,
            payload.get("independent_answer_directives"),
        )
        # A deterministic multi-directive finding always rejects.  When the
        # evaluator alone says false, require the two exact question quotes
        # promised by the scoring contract; this prevents a stray/contradictory
        # boolean from vetoing an otherwise single-theorem draft.
        has_single_research_objective = deterministic_single_objective and (
            model_single_objective or len(quoted_parallel_directives) < 2
        )
        literature_links = [
            dict(item)
            for item in list(candidate.get("literature_links") or [])
            if isinstance(item, dict)
        ]
        has_specific_literature_basis = bool(literature_links) and bool(
            payload.get("has_specific_literature_basis")
        )
        failures = gate_failures(
            score_values,
            is_existing_rewrite=existing_rewrite,
            is_simple_patchwork=patchwork,
            has_feasible_method=feasible_method,
            contract_version=score_contract,
            requires_literature_basis=literature_required,
            has_specific_literature_basis=has_specific_literature_basis,
            target_question_difficulty=target_question_difficulty,
            has_single_research_objective=has_single_research_objective,
        )
        passed = not failures
        modification_instructions = self._actionable_modification_instructions(
            payload=payload,
            gate_failure_items=failures,
            candidate=candidate,
            has_single_research_objective=has_single_research_objective,
            target_question_difficulty=target_question_difficulty,
        )
        if passed:
            modification_instructions = []
        gate_policy = QUESTION_DIFFICULTY_GATE_POLICY[
            target_question_difficulty
        ]
        return QuestionScore(
            candidate_id=str(candidate.get("candidate_id") or uuid.uuid4().hex[:8]),
            question=str(candidate.get("question") or ""),
            importance=importance,
            originality=originality,
            feasibility=feasibility,
            coherence=coherence,
            total=total,
            passed=passed,
            is_existing_rewrite=existing_rewrite,
            is_simple_patchwork=patchwork,
            has_feasible_method=feasible_method,
            rationale=str(payload.get("rationale") or ""),
            importance_reason=dimension_reasons["importance"],
            originality_reason=dimension_reasons["originality"],
            feasibility_reason=dimension_reasons["feasibility"],
            coherence_reason=dimension_reasons["coherence"],
            plausible_methods=[
                str(item) for item in candidate.get("plausible_methods", [])
            ],
            feasible_methods=self._string_items(payload.get("feasible_methods")),
            evidence=self._string_items(payload.get("evidence")),
            required_refinements=self._string_items(
                modification_instructions
            ),
            modification_instructions=modification_instructions,
            gate_failures=failures,
            motivation=str(candidate.get("motivation") or ""),
            relation_to_input=str(candidate.get("relation_to_input") or ""),
            novelty_claim=str(candidate.get("novelty_claim") or ""),
            revision=revision,
            score_contract_version=score_contract,
            literature_grounding=literature_grounding,
            literature_grounding_reason=literature_grounding_reason,
            has_specific_literature_basis=has_specific_literature_basis,
            literature_evidence=self._string_items(
                payload.get("literature_evidence")
            ),
            literature_links=literature_links,
            closest_prior_work=str(
                candidate.get("closest_prior_work") or ""
            ).strip(),
            literature_caveats=self._string_items(
                candidate.get("literature_caveats")
            ),
            has_single_research_objective=has_single_research_objective,
            target_question_difficulty=target_question_difficulty,
            score_threshold=float(gate_policy["score_threshold"]),
            min_dimension_score=float(gate_policy["min_dimension_score"]),
            evaluation_provider=str(
                dict(evaluation_audit.get("primary") or {}).get("provider") or ""
            ),
            evaluation_model=str(
                dict(evaluation_audit.get("primary") or {}).get("model") or ""
            ),
            evaluation_fallback_used=bool(
                evaluation_audit.get("fallback_used")
            ),
            evaluation_fallback_provider=str(
                dict(evaluation_audit.get("fallback") or {}).get("provider") or ""
            ),
            evaluation_fallback_model=str(
                dict(evaluation_audit.get("fallback") or {}).get("model") or ""
            ),
            evaluation_fallback_reason=str(
                evaluation_audit.get("fallback_reason") or ""
            ),
            evaluation_partial_opinion=str(
                evaluation_audit.get("partial_opinion") or ""
            ),
            evaluation_handoff_id=str(
                evaluation_audit.get("handoff_id") or ""
            ),
        )

    @staticmethod
    def _candidate_from_score(score: QuestionScore) -> Dict[str, object]:
        """Recover the original candidate context without generating it again."""
        return {
            "candidate_id": score.candidate_id,
            "question": score.question,
            "motivation": score.motivation,
            "relation_to_input": score.relation_to_input,
            "plausible_methods": list(score.plausible_methods),
            "novelty_claim": score.novelty_claim,
            "literature_links": [dict(item) for item in score.literature_links],
            "closest_prior_work": score.closest_prior_work,
            "literature_caveats": list(score.literature_caveats),
        }

    @staticmethod
    def _recommended_candidate_id(scores: Sequence[QuestionScore]) -> str:
        accepted = sorted(
            (item for item in scores if item.passed),
            key=lambda value: value.total,
            reverse=True,
        )
        return accepted[0].candidate_id if accepted else ""

    @staticmethod
    def _latest_score_for_candidate(
        scores: Sequence[QuestionScore],
        candidate_id: str,
    ) -> Optional[QuestionScore]:
        """Return the newest score for one stable draft identifier."""

        stable_id = str(candidate_id or "").strip()
        for item in reversed(list(scores or [])):
            if not stable_id or item.candidate_id == stable_id:
                return item
        return None

    def _rescore_existing_candidates(
        self,
        run: ResearchRun,
        *,
        scoring_feedback: str,
        candidate_ids: Optional[Sequence[str]],
        preserve_selection: bool,
        persist: bool,
    ) -> ResearchRun:
        """Re-score persisted candidates while reusing the original run context."""
        if not run.candidate_scores:
            raise ValueError("This research run has no candidate scores to revise.")
        feedback = str(scoring_feedback or "").strip()
        if len(feedback) > 8_000:
            raise ValueError("Scoring feedback must not exceed 8,000 characters.")
        requested_ids = {
            str(item).strip() for item in list(candidate_ids or []) if str(item).strip()
        }
        known_ids = {item.candidate_id for item in run.candidate_scores}
        unknown_ids = sorted(requested_ids - known_ids)
        if unknown_ids:
            raise ValueError(
                "Unknown candidate ids: %s" % ", ".join(unknown_ids)
            )
        target_ids = requested_ids or known_ids
        latest_index_by_id: Dict[str, int] = {}
        for index, item in enumerate(run.candidate_scores):
            latest_index_by_id[item.candidate_id] = index
        target_indexes = {
            latest_index_by_id[candidate_id]
            for candidate_id in target_ids
            if candidate_id in latest_index_by_id
        }
        target_questions = [
            item.question
            for index, item in enumerate(run.candidate_scores)
            if index in target_indexes
        ]
        preference_saved = False
        if feedback:
            preference_saved = bool(
                self.memory.remember_scoring_preference(
                    feedback,
                    candidate="\n".join(target_questions),
                    context=run.initial.problem,
                )
            )
        preference_context = self.memory.load_scoring_preferences(
            query="\n".join(
                [
                    run.initial.problem,
                    run.source_summary,
                    run.literature_synthesis.overview,
                    *run.literature_synthesis.research_gaps,
                    feedback,
                    *target_questions,
                ]
            )
        )
        run.scoring_preference_titles = list(
            dict.fromkeys(
                [
                    *run.scoring_preference_titles,
                    *preference_context.scoring_preference_titles,
                ]
            )
        )
        memory_context = "\n\n".join(
            value
            for value in (
                run.scoring_memory_context,
                preference_context.scoring_preferences_text,
            )
            if str(value or "").strip()
        )
        memory_context = self._memory_without_original_prompt(
            memory_context,
            run.research_instructions,
        )
        revision_number = len(run.score_revisions) + 1
        previous_scores = [
            asdict(item)
            for index, item in enumerate(run.candidate_scores)
            if index in target_indexes
        ]
        selected_before = {
            item.candidate_id for item in run.candidate_scores if item.selected
        }
        literature_required = bool(run.reference_papers)
        literature_context = asdict(run.literature_synthesis)
        rescored: List[QuestionScore] = []
        for index, item in enumerate(run.candidate_scores):
            if index not in target_indexes:
                rescored.append(item)
                continue
            revised = self._score_candidate(
                candidate=self._candidate_from_score(item),
                original_problem=run.initial.problem,
                sources=run.sources,
                research_instructions="",
                memory_context=memory_context,
                scoring_feedback=feedback,
                revision=revision_number,
                literature_context=literature_context,
                literature_required=literature_required,
                question_direction_prompt=run.question_direction_prompt,
                target_question_difficulty=run.target_question_difficulty,
            )
            revised.selected = (
                item.candidate_id in selected_before if preserve_selection else False
            )
            rescored.append(revised)
        if not preserve_selection:
            for item in rescored:
                item.selected = False
            recommended = self._recommended_candidate_id(rescored)
            for item in rescored:
                if item.candidate_id == recommended:
                    item.selected = True
                    break
        run.candidate_scores = rescored
        recommended = self._recommended_candidate_id(rescored)
        revision = ScoreRevision(
            revision_id="%s-score-r%d" % (run.run_id, revision_number),
            created_at=utc_now(),
            feedback=feedback,
            candidate_ids=sorted(target_ids),
            previous_scores=previous_scores,
            updated_scores=[
                asdict(item)
                for item in rescored
                if item.candidate_id in target_ids
            ],
            recommended_candidate_id=recommended,
            preference_saved=preference_saved,
        )
        run.score_revisions.append(revision)
        run.current_stage = "question_scoring"
        if persist:
            self._persist(run)
        return run

    def rescore_current_candidates(
        self,
        run: ResearchRun,
        *,
        scoring_feedback: str,
        candidate_ids: Optional[Sequence[str]] = None,
    ) -> ResearchRun:
        """Re-score an in-flight run before any candidate enters proof."""
        if run.status != "running":
            raise ValueError("Live candidate rescoring requires a running research run.")
        if run.research_questions:
            raise ValueError("Live candidate rescoring is closed after proof work starts.")
        return self._rescore_existing_candidates(
            run,
            scoring_feedback=scoring_feedback,
            candidate_ids=candidate_ids,
            preserve_selection=False,
            persist=True,
        )

    def rescore_run(
        self,
        run: ResearchRun,
        *,
        scoring_feedback: str,
        candidate_ids: Optional[Sequence[str]] = None,
        progress: Optional[ProgressCallback] = None,
    ) -> ResearchRun:
        """Revise scores on a completed run without repeating research stages."""
        if run.status not in {"completed", "failed"}:
            raise ValueError("Only completed or failed persisted runs can be re-scored.")
        self._emit(
            progress,
            "question_scoring",
            "running",
            "正在基于原运行上下文重新评分",
        )
        result = self._rescore_existing_candidates(
            run,
            scoring_feedback=scoring_feedback,
            candidate_ids=candidate_ids,
            preserve_selection=True,
            persist=True,
        )
        self._emit(
            progress,
            "question_scoring",
            "completed",
            "重新评分完成；未重跑原题、问题生成或证明",
            revision=len(result.score_revisions),
        )
        return result

    def _proof_execution_mode(self) -> str:
        config = self.runtime_context.get("config")
        agent_config = getattr(config, "agent", None)
        mode = str(
            getattr(
                agent_config,
                "proof_execution_mode",
                "dag_v1_with_legacy_fallback",
            )
            or "dag_v1_with_legacy_fallback"
        ).strip()
        if mode not in {"dag_v1_with_legacy_fallback", "legacy"}:
            return "dag_v1_with_legacy_fallback"
        return mode

    def _resolve_effective_proof_strategy(
        self,
        requested_strategy: str,
    ) -> Tuple[str, str]:
        """Describe the executor that the existing runtime will actually use.

        This resolver mirrors :meth:`_attempt_question` without changing its
        routing.  Keeping the requested and effective values separate prevents
        a deep-research request from being reported as executed when the
        runtime can only use a compatibility executor.
        """

        if self.stage_agent is None:
            return (
                "compat",
                "当前运行未启用受控分阶段 Agent；证明阶段将使用单分支兼容执行器。",
            )
        if self._proof_execution_mode() == "legacy":
            return (
                "legacy",
                "全局配置 proof_execution_mode=legacy；DAG 与深度路线探索已被系统关闭。",
            )
        if not bool(
            getattr(
                self.stage_agent,
                "supports_proof_graph_v1",
                False,
            )
        ):
            return (
                "legacy",
                "当前分阶段 Agent 不支持 proof_graph_v1；证明阶段将使用旧多分支执行器。",
            )
        return requested_strategy, ""

    def _proof_requirements_hash(
        self,
        *,
        context: str,
        research_instructions: str,
        consume_pending: bool = True,
    ) -> str:
        effective = self._effective_research_instructions(
            research_instructions,
            consume_pending=consume_pending,
        )
        return proof_content_hash(
            json.dumps(
                {
                    "context": context,
                    "research_instructions": effective,
                    "live_guidance_version": len(
                        self._live_guidance_history
                    ),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )

    def _source_manifest_hash(self) -> str:
        return proof_content_hash(
            json.dumps(
                [
                    asdict(source)
                    for source in list(self._current_sources or [])
                ],
                ensure_ascii=False,
                sort_keys=True,
            )
        )

    def _source_fingerprint(
        self,
        source: EvidenceSource,
    ) -> Dict[str, str]:
        """Return an order-independent identity/content binding for one source."""

        return {
            "identity": self._source_identity(source),
            "content_hash": content_hash(asdict(source)),
        }

    def _source_fingerprints(
        self,
        sources: Sequence[EvidenceSource],
    ) -> List[Dict[str, str]]:
        """Fingerprint a source set without treating list order as content."""

        unique: Dict[Tuple[str, str], Dict[str, str]] = {}
        for source in list(sources or []):
            if not isinstance(source, EvidenceSource):
                continue
            fingerprint = self._source_fingerprint(source)
            identity = str(fingerprint.get("identity") or "")
            digest = str(fingerprint.get("content_hash") or "")
            if not identity or not digest:
                continue
            unique[(identity, digest)] = fingerprint
        return [
            unique[key]
            for key in sorted(unique)
        ]

    @staticmethod
    def _source_fingerprint_manifest_hash(
        fingerprints: Sequence[Dict[str, str]],
    ) -> str:
        return content_hash(
            sorted(
                [
                    {
                        "identity": str(item.get("identity") or ""),
                        "content_hash": str(
                            item.get("content_hash") or ""
                        ),
                    }
                    for item in list(fingerprints or [])
                    if isinstance(item, dict)
                ],
                key=lambda item: (
                    item["identity"],
                    item["content_hash"],
                ),
            )
        )

    def _used_source_fingerprints(
        self,
        source_refs: Sequence[Dict[str, object]],
        sources: Sequence[EvidenceSource],
    ) -> List[Dict[str, str]]:
        """Bind a revision only to evidence it actually cites or retrieves."""

        by_source_id: Dict[str, EvidenceSource] = {}
        by_url: Dict[str, EvidenceSource] = {}
        by_title: Dict[str, EvidenceSource] = {}
        for source in list(sources or []):
            if not isinstance(source, EvidenceSource):
                continue
            if source.source_id:
                by_source_id.setdefault(str(source.source_id), source)
            if source.url:
                by_url.setdefault(str(source.url), source)
            if source.title:
                by_title.setdefault(str(source.title), source)

        fingerprints: List[Dict[str, str]] = []
        for raw_ref in list(source_refs or []):
            if not isinstance(raw_ref, dict):
                continue
            ref = dict(raw_ref)
            matched = (
                by_source_id.get(str(ref.get("source_id") or ""))
                or by_url.get(str(ref.get("url") or ""))
                or by_title.get(str(ref.get("title") or ""))
            )
            if matched is not None:
                fingerprints.append(self._source_fingerprint(matched))
                continue
            identity = str(
                ref.get("source_id")
                or ref.get("url")
                or ref.get("title")
                or ref.get("source")
                or ref.get("tool")
                or ""
            ).strip()
            if not identity:
                continue
            normalized = {
                "source_id": str(ref.get("source_id") or ""),
                "url": str(ref.get("url") or ""),
                "title": str(ref.get("title") or ""),
                "source": str(ref.get("source") or ""),
                "tool": str(ref.get("tool") or ""),
                "snippet": str(ref.get("snippet") or ""),
            }
            fingerprints.append(
                {
                    "identity": "unresolved:%s" % identity,
                    "content_hash": content_hash(normalized),
                }
            )
        unique = {
            (
                str(item.get("identity") or ""),
                str(item.get("content_hash") or ""),
            ): item
            for item in fingerprints
            if item.get("identity") and item.get("content_hash")
        }
        return [unique[key] for key in sorted(unique)]

    def _ensure_proof_source_cache(
        self,
        *,
        plan: ProofPlan,
        sources: Sequence[EvidenceSource],
    ) -> bool:
        """Install or upgrade the v2 source cache without replaying proofs.

        A legacy checkpoint did not distinguish input evidence from sources
        discovered later.  Its first v2 resume therefore snapshots the current
        source set as a conservative stable superset and derives each verified
        revision's actual evidence dependencies from its persisted provenance.
        Future additions are harmless, while removals/content changes remain
        detectable.
        """

        available = list(
            self._current_sources
            if self._current_sources is not None
            else sources
        )
        changed = False
        if (
            plan.source_cache_schema_version
            != self.PROOF_SOURCE_CACHE_SCHEMA_VERSION
        ):
            plan.input_source_fingerprints = self._source_fingerprints(
                available
            )
            plan.input_source_manifest_hash = (
                self._source_fingerprint_manifest_hash(
                    plan.input_source_fingerprints
                )
            )
            plan.source_cache_schema_version = (
                self.PROOF_SOURCE_CACHE_SCHEMA_VERSION
            )
            changed = True
        elif not plan.input_source_manifest_hash:
            plan.input_source_manifest_hash = (
                self._source_fingerprint_manifest_hash(
                    plan.input_source_fingerprints
                )
            )
            changed = True

        for node in plan.nodes:
            for revision in node.revisions:
                cache = dict(revision.cache or {})
                if (
                    str(cache.get("source_cache_schema_version") or "")
                    == self.PROOF_SOURCE_CACHE_SCHEMA_VERSION
                ):
                    continue
                used = self._used_source_fingerprints(
                    revision.source_refs,
                    available,
                )
                cache.update(
                    {
                        "source_cache_schema_version": (
                            self.PROOF_SOURCE_CACHE_SCHEMA_VERSION
                        ),
                        "input_source_manifest_hash": (
                            plan.input_source_manifest_hash
                        ),
                        "used_source_fingerprints": used,
                        "used_source_manifest_hash": (
                            self._source_fingerprint_manifest_hash(used)
                        ),
                        "legacy_source_cache_upgraded": True,
                    }
                )
                revision.cache = cache
                if revision.revision_id == node.current_revision_id:
                    revision.cache.update(
                        self._proof_node_interface_cache(node)
                    )
                    node.cache = dict(revision.cache)
                changed = True
        return changed

    def _source_fingerprints_are_current(
        self,
        fingerprints: Sequence[Dict[str, str]],
        sources: Sequence[EvidenceSource],
    ) -> bool:
        current = {
            (
                str(item.get("identity") or ""),
                str(item.get("content_hash") or ""),
            )
            for item in self._source_fingerprints(sources)
        }
        expected = {
            (
                str(item.get("identity") or ""),
                str(item.get("content_hash") or ""),
            )
            for item in list(fingerprints or [])
            if isinstance(item, dict)
        }
        return expected.issubset(current)

    def _proof_source_invalidation_reason(
        self,
        *,
        plan: ProofPlan,
        revision: ProofNodeRevision,
        sources: Sequence[EvidenceSource],
    ) -> str:
        available = list(
            self._current_sources
            if self._current_sources is not None
            else sources
        )
        if not self._source_fingerprints_are_current(
            plan.input_source_fingerprints,
            available,
        ):
            return "proof_input_sources_changed"
        used = list(
            dict(revision.cache or {}).get("used_source_fingerprints")
            or []
        )
        current_used = self._used_source_fingerprints(
            revision.source_refs,
            available,
        )
        if {
            (
                str(item.get("identity") or ""),
                str(item.get("content_hash") or ""),
            )
            for item in used
            if isinstance(item, dict)
        } != {
            (
                str(item.get("identity") or ""),
                str(item.get("content_hash") or ""),
            )
            for item in current_used
            if isinstance(item, dict)
        }:
            return "proof_used_sources_changed"
        return ""

    def _checkpoint_proof_plan(
        self,
        *,
        plan: ProofPlan,
        action: str,
        message: str,
        progress: Optional[ProgressCallback],
        branch: Optional[ProofBranchPlan] = None,
        node: Optional[ProofNode] = None,
        **payload: object,
    ) -> None:
        """Atomically persist one graph transition and publish its SSE state."""

        plan.graph_revision += 1
        plan.updated_at = utc_now()
        self._sync_execution_stats()
        if self._active_run is not None:
            self._active_run.current_stage = "proof_graph"
            checkpoint = dict(self._active_run.retry_checkpoint or {})
            if not checkpoint.get("question_id"):
                checkpoint["question_id"] = plan.question_id
            if str(checkpoint.get("question_id") or "") == plan.question_id:
                checkpoint["plan_id"] = plan.plan_id
                checkpoint["updated_at"] = plan.updated_at
                self._active_run.retry_checkpoint = checkpoint
            try:
                self._persist(self._active_run)
            except Exception:
                self._active_run.errors.append(
                    "证明图检查点写入失败；内存中的当前执行仍继续。"
                )
        self._emit(
            progress,
            "proof_graph",
            "running",
            message,
            event_type="proof_graph",
            reasoning_kind="proof_graph",
            action=action,
            plan_id=plan.plan_id,
            question_id=plan.question_id,
            branch_id=branch.branch_id if branch is not None else "",
            node_id=node.node_id if node is not None else "",
            graph_revision=plan.graph_revision,
            node_status=node.status if node is not None else "",
            is_frozen=bool(node.is_frozen) if node is not None else False,
            dependency_ids=(
                list(node.depends_on) if node is not None else []
            ),
            proof_plan=asdict(plan),
            **payload,
        )

    @staticmethod
    def _latest_node_revision(
        node: ProofNode,
    ) -> Optional[ProofNodeRevision]:
        if node.current_revision_id:
            selected = next(
                (
                    revision
                    for revision in node.revisions
                    if revision.revision_id == node.current_revision_id
                ),
                None,
            )
            if selected is not None:
                return selected
        return node.revisions[-1] if node.revisions else None

    def _verification_certificate(
        self,
        *,
        target_id: str,
        target_type: str,
        scope: str,
        verification: Dict[str, object],
        interface_hash: str,
        proof_hash: str,
        context: str,
        dependency_hashes: Dict[str, str],
        problem_version: str = "",
        research_instructions: str = "",
    ) -> VerificationCertificate:
        dimensions: Dict[str, Dict[str, object]] = {}
        missing_dimensions: List[str] = []
        for dimension, key in (
            ("assumption", "assumption_result"),
            ("computation", "computation_result"),
            ("logic", "logic_result"),
        ):
            raw = verification.get(key)
            if not isinstance(raw, dict) or type(raw.get("passed")) is not bool:
                missing_dimensions.append(dimension)
                continue
            dimensions[dimension] = {
                "passed": bool(raw.get("passed")),
                "verdict": str(
                    raw.get("verdict")
                    or raw.get("status")
                    or ""
                )[:500],
                "summary": str(
                    raw.get("summary")
                    or raw.get("rationale")
                    or raw.get("conclusion")
                    or ""
                )[:4_000],
                "errors": [
                    str(item)[:2_000]
                    for item in list(
                        raw.get("errors")
                        or raw.get("critical_errors")
                        or []
                    )[:8]
                ],
            }
        errors: List[str] = []
        for key in ("critical_errors", "gaps", "errors"):
            errors.extend(
                str(item)[:2_000]
                for item in list(verification.get(key) or [])[:8]
            )
        repair_targets = [
            str(item)[:2_000]
            for item in list(verification.get("repair_targets") or [])[:12]
        ]
        verdict = str(
            verification.get("overall_verdict")
            or verification.get("verdict")
            or verification.get("summary")
            or ""
        )
        infrastructure_error = self._verification_is_execution_error(
            verification
        )
        if missing_dimensions:
            infrastructure_error = True
            verdict = (
                "核验结果缺少完整的前提、计算或逻辑维度；该结果属于核验契约故障，"
                "不能冻结节点或放行最终答案。"
            )
        if infrastructure_error:
            if not missing_dimensions:
                verdict = "核验服务执行失败；具体异常仅保留在本地服务器日志中。"
            errors = []
            repair_targets = []
        dimensions_passed = (
            len(dimensions) == 3
            and all(
                dimension.get("passed") is True
                for dimension in dimensions.values()
            )
        )
        passed = (
            verification.get("passed") is True
            and dimensions_passed
            and not infrastructure_error
        )
        provider_identity = self._provider_cache_identity(
            self.verification_provider
        )
        effective_instructions = self._effective_research_instructions(
            research_instructions,
            consume_pending=False,
        )
        return VerificationCertificate(
            certificate_id="%s-%s"
            % (target_id, uuid.uuid4().hex[:10]),
            target_id=target_id,
            target_type=target_type,
            scope=scope,
            status=(
                "passed"
                if passed
                else ("error" if infrastructure_error else "failed")
            ),
            passed=passed,
            verdict=verdict[:4_000],
            interface_hash=interface_hash,
            proof_hash=proof_hash,
            context_hash=proof_content_hash(context),
            dependency_hashes=dict(dependency_hashes),
            problem_version=problem_version or interface_hash,
            source_manifest_hash=self._source_manifest_hash(),
            research_instructions_hash=proof_content_hash(
                effective_instructions
            ),
            live_guidance_version=len(self._live_guidance_history),
            dimensions=dimensions,
            errors=list(dict.fromkeys(errors)),
            repair_targets=list(dict.fromkeys(repair_targets)),
            verifier="%s|%s"
            % (
                provider_identity["provider"],
                provider_identity["model"],
            ),
            verifier_model=provider_identity["model"],
            reasoning_effort=provider_identity["reasoning_effort"],
            prompt_version="andy-verification-prompts-v2",
            verified_at=utc_now(),
            schema_version="proof-verification-v2",
        )

    def _record_route_exploration(
        self,
        exploration: RouteExploration,
    ) -> None:
        """Persist one per-question exploration without overwriting prior levels."""

        if self._active_run is None:
            return
        self._active_run.route_explorations.append(exploration)
        self._persist(self._active_run)

    def _explore_proof_routes(
        self,
        *,
        question_id: str,
        question: str,
        score: QuestionScore,
        context: str,
        sources: Sequence[EvidenceSource],
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> RouteExploration:
        """Compare cheap method sketches and deterministically select one route."""

        exploration = RouteExploration(
            exploration_id="%s-routes-1" % question_id,
            question_id=question_id,
            question=question,
            status="running",
            created_at=utc_now(),
        )
        self._bump_execution_stat("route_exploration_requests")
        self._emit(
            progress,
            "route_exploration",
            "running",
            "深度研究模式正在低成本比较 2–4 条证明路线",
            event_type="route_exploration",
            exploration_id=exploration.exploration_id,
            question_id=question_id,
        )
        try:
            payload = self._structured(
                "andy_proof_route_exploration_v1",
                PROOF_ROUTE_EXPLORATION_SCHEMA,
                explore_proof_routes_prompt(
                    question_id=question_id,
                    question=question,
                    original_context=context,
                    sources=sources,
                    score=asdict(score),
                    research_instructions=self._effective_research_instructions(
                        research_instructions,
                        consume_pending=False,
                    ),
                    memory_context=memory_context,
                ),
                stage="route_exploration",
                recoverable=True,
            )
            self._bump_execution_stat("route_exploration_executions")
            raw_routes = [
                dict(item)
                for item in list(payload.get("routes") or [])
                if isinstance(item, dict)
            ]
            if not 2 <= len(raw_routes) <= 4:
                raise ResearchPipelineError(
                    "Route exploration must return between 2 and 4 routes."
                )
            routes = [ProofRouteSketch.from_dict(item) for item in raw_routes]
            route_ids = [route.route_id.strip() for route in routes]
            if (
                any(not route_id for route_id in route_ids)
                or len(route_ids) != len(set(route_ids))
            ):
                raise ResearchPipelineError(
                    "Route exploration route_id values must be non-empty and unique."
                )
            if any(
                route.feasibility_score < 0
                or route.feasibility_score > 10
                or not route.method_outline.strip()
                or not route.key_lemmas
                or not route.risks
                for route in routes
            ):
                raise ResearchPipelineError(
                    "Route exploration returned an invalid bounded route sketch."
                )

            selected = sorted(
                routes,
                key=lambda route: (
                    -route.feasibility_score,
                    route.route_id.casefold(),
                ),
            )[0]
            selected.selected = True
            exploration.routes = routes
            exploration.selected_route_id = selected.route_id
            exploration.selection_reason = (
                "程序按可行性评分确定性选择最高分路线 `%s`（%.1f/10）；"
                "同分时按 route_id 排序。"
                % (selected.route_id, selected.feasibility_score)
            )
            exploration.status = "completed"
            exploration.completed_at = utc_now()
            self._bump_execution_stat(
                "route_exploration_routes_generated",
                amount=len(routes),
            )
            self._record_route_exploration(exploration)
            self._emit(
                progress,
                "route_exploration",
                "completed",
                "低成本路线探索完成，最高可行性路线已交给 DAG 规划器",
                event_type="route_exploration",
                exploration=asdict(exploration),
                exploration_id=exploration.exploration_id,
                question_id=question_id,
                selected_route_id=selected.route_id,
                route_count=len(routes),
                selection_reason=exploration.selection_reason,
            )
            return exploration
        except ResearchPipelineError:
            exploration.status = "degraded"
            exploration.failure_kind = (
                "route_exploration_model_tool_or_schema_error"
            )
            exploration.failure_reasons = [
                "低成本路线探索发生模型、工具或结构化输出故障；"
                "已保存退化记录，并继续普通 DAG，不解释为数学失败。"
            ]
            exploration.completed_at = utc_now()
            self._bump_execution_stat("route_exploration_failures")
            self._record_route_exploration(exploration)
            self._emit(
                progress,
                "route_exploration",
                "completed",
                "路线探索执行退化，Andy 将继续普通 DAG 证明",
                event_type="route_exploration",
                exploration=asdict(exploration),
                exploration_id=exploration.exploration_id,
                question_id=question_id,
                infrastructure_error=True,
                failure_kind=exploration.failure_kind,
            )
            return exploration

    def _plan_proof_graph(
        self,
        *,
        question_id: str,
        question: str,
        score: QuestionScore,
        context: str,
        sources: Sequence[EvidenceSource],
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
        route_exploration: Optional[RouteExploration] = None,
    ) -> ProofPlan:
        plan_id = "%s-plan-1" % question_id
        feedback = ""
        failures: List[str] = []
        selected_route_payload = (
            asdict(route_exploration.selected_route)
            if route_exploration is not None
            and route_exploration.selected_route is not None
            else None
        )
        expected_primary_source_route_id = str(
            (selected_route_payload or {}).get("route_id") or ""
        ).strip()
        recovered_payload = self._recover_saved_structured_stage_output(
            stage="proof_planning",
            schema=PROOF_PLANNING_SCHEMA,
        )
        for planning_revision in range(2):
            try:
                if planning_revision == 0 and recovered_payload is not None:
                    payload = dict(recovered_payload)
                    self._emit(
                        progress,
                        "proof_planning",
                        "running",
                        "已从上次故障前的完整流式输出恢复证明计划，无需重新调用规划模型",
                        reasoning_kind="structured_stream_recovered",
                        plan_id=plan_id,
                    )
                else:
                    payload = self._structured(
                        "andy_proof_plan_v1",
                        PROOF_PLANNING_SCHEMA,
                        proof_planning_prompt(
                            plan_id=plan_id,
                            question_id=question_id,
                            question=question,
                            original_context=context,
                            sources=sources,
                            score=asdict(score),
                            research_instructions=self._effective_research_instructions(
                                research_instructions,
                                consume_pending=False,
                            ),
                            memory_context=memory_context,
                            feedback=feedback,
                            selected_route=selected_route_payload,
                        ),
                        stage="proof_planning",
                        recoverable=True,
                    )
                payload["plan_id"] = plan_id
                payload["question_id"] = question_id
                payload["question"] = question
                payload["schema_version"] = "proof-graph-v1"
                validation = validate_proof_plan(
                    payload,
                    planning_only=True,
                    expected_primary_source_route_id=(
                        expected_primary_source_route_id
                    ),
                )
                plan = ProofPlan.from_dict(payload)
                plan.status = "planned"
                plan.topological_order = list(
                    validation.topological_order
                )
                plan.created_at = utc_now()
                plan.updated_at = plan.created_at
                plan.execution_context_hash = (
                    self._proof_requirements_hash(
                        context=context,
                        research_instructions=research_instructions,
                        consume_pending=True,
                    )
                )
                if route_exploration is not None:
                    plan.route_exploration = asdict(route_exploration)
                self._ensure_proof_source_cache(
                    plan=plan,
                    sources=sources,
                )
                for node in plan.nodes:
                    node.status = "pending"
                    node.is_frozen = False
                for index, branch in enumerate(plan.branches):
                    branch.role = "primary" if index == 0 else "backup"
                    branch.status = (
                        "planned" if index == 0 else "standby"
                    )
                plan.planning_notes.extend(
                    str(item) for item in validation.warnings
                )
                if self._active_run is not None:
                    self._active_run.proof_plans.append(plan)
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="plan_created",
                    message="证明大纲与引理依赖图已经生成并通过确定性检查",
                    progress=progress,
                    planning_revision=planning_revision,
                    topological_order=list(plan.topological_order),
                )
                return plan
            except ResearchPipelineError:
                failures = [
                    "证明规划发生模型、搜索或结构化输出故障；"
                    "已保留检查点，未解释为数学失败。"
                ]
                failed_plan = ProofPlan(
                    plan_id=plan_id,
                    question_id=question_id,
                    question=question,
                    status="execution_failed",
                    failure_reasons=failures,
                    legacy_fallback={
                        "activated": False,
                        "reason": "proof_planning_infrastructure_error",
                    },
                    route_exploration=(
                        asdict(route_exploration)
                        if route_exploration is not None
                        else {}
                    ),
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
                if self._active_run is not None:
                    self._active_run.proof_plans.append(failed_plan)
                self._checkpoint_proof_plan(
                    plan=failed_plan,
                    action="planning_execution_failed",
                    message=(
                        "证明规划发生基础设施故障，已保存检查点；"
                        "不会切换问题降级或把它当作不可证明"
                    ),
                    progress=progress,
                    errors=failures,
                    infrastructure_error=True,
                    failure_kind="model_search_or_structured_output_error",
                )
                return failed_plan
            except ProofGraphValidationError as exc:
                failures = list(exc.errors)
                feedback = "\n".join(
                    "- %s" % item for item in failures
                )
                self._emit(
                    progress,
                    "proof_planning",
                    "running",
                    (
                        "证明计划未通过确定性检查，正在进行唯一一次定向修订"
                        if planning_revision == 0
                        else "证明计划两次均未通过检查，将启用旧证明链兜底"
                    ),
                    reasoning_kind="proof_plan_validation",
                    plan_id=plan_id,
                    errors=failures,
                    planning_revision=planning_revision,
                )
        failed_plan = ProofPlan(
            plan_id=plan_id,
            question_id=question_id,
            question=question,
            status="planning_failed",
            failure_reasons=failures,
            legacy_fallback={
                "activated": True,
                "reason": "proof_planning_failed",
            },
            route_exploration=(
                asdict(route_exploration)
                if route_exploration is not None
                else {}
            ),
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        if self._active_run is not None:
            self._active_run.proof_plans.append(failed_plan)
        self._checkpoint_proof_plan(
            plan=failed_plan,
            action="legacy_fallback_activated",
            message="证明计划无法形成安全 DAG，已保留失败原因并切换旧多分支证明链",
            progress=progress,
            errors=failures,
        )
        return failed_plan

    @staticmethod
    def _recover_structured_output_from_trace_events(
        events: Sequence[Dict[str, object]],
        *,
        stage: str,
        schema: Dict[str, object],
    ) -> Optional[Dict[str, object]]:
        """Recover the newest complete structured attempt from public traces.

        Failed stage traces are intentionally persisted for observability.  A
        transport or fallback failure may occur after all text deltas have
        arrived, so retry can safely reuse the newest schema-valid attempt
        instead of making the model repeat completed planning work.
        """

        stage_events = [
            dict(event)
            for event in events
            if str(event.get("stage") or "") == str(stage)
        ]
        starts = [
            index
            for index, event in enumerate(stage_events)
            if str(dict(event.get("summary") or {}).get("reasoning_kind") or "")
            == "structured_finalization_started"
        ]
        if not starts:
            return None
        relevant = stage_events[starts[-1] + 1 :]
        attempts: List[List[str]] = [[]]
        for event in relevant:
            summary = dict(event.get("summary") or {})
            kind = str(summary.get("reasoning_kind") or "")
            if kind == "stream_retry":
                attempts.append([])
                continue
            if kind in {"stage_completed"}:
                break
            if (
                kind == "text_delta"
                and bool(summary.get("finalization"))
            ):
                delta = str(
                    summary.get("stream_delta")
                    or summary.get("delta")
                    or event.get("message")
                    or ""
                )
                if delta:
                    attempts[-1].append(delta)
        for parts in reversed(attempts):
            if not parts:
                continue
            try:
                return parse_structured_json_response("".join(parts), schema)
            except (TypeError, ValueError):
                continue
        return None

    def _recover_saved_structured_stage_output(
        self,
        *,
        stage: str,
        schema: Dict[str, object],
    ) -> Optional[Dict[str, object]]:
        run = self._active_run
        if run is None or not str(run.record_path or "").strip():
            return None
        record_path = Path(str(run.record_path))
        if not record_path.exists():
            return None
        try:
            payload = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, TypeError, ValueError):
            return None
        events = payload.get("public_trace_events")
        if not isinstance(events, list):
            return None
        return self._recover_structured_output_from_trace_events(
            events,
            stage=stage,
            schema=schema,
        )

    def _node_dependency_records(
        self,
        *,
        plan: ProofPlan,
        node: ProofNode,
    ) -> tuple[List[Dict[str, object]], Dict[str, str]]:
        index = {item.node_id: item for item in plan.nodes}
        records: List[Dict[str, object]] = []
        hashes: Dict[str, str] = {}
        for dependency_id in node.depends_on:
            dependency = index[dependency_id]
            revision = self._latest_node_revision(dependency)
            if (
                revision is None
                or not dependency.is_frozen
                or revision.verification_certificate is None
                or not revision.verification_certificate.passed
            ):
                raise ProofGraphValidationError(
                    [
                        "节点 %s 的依赖 %s 尚未冻结并取得通过证书"
                        % (node.node_id, dependency_id)
                    ]
                )
            dependency_interface_hash = str(
                revision.interface_hash
                or revision.verification_certificate.interface_hash
                or ""
            )
            if not dependency_interface_hash:
                raise ProofGraphValidationError(
                    [
                        "节点 %s 的依赖 %s 缺少版本绑定的接口哈希"
                        % (node.node_id, dependency_id)
                    ]
                )
            hashes[dependency_id] = dependency_interface_hash
            records.append(
                {
                    "node_id": dependency_id,
                    "statement": dependency.statement,
                    "revision_id": revision.revision_id,
                    "proof": revision.proof,
                    "proof_hash": revision.proof_hash,
                    "interface_hash": dependency_interface_hash,
                    "certificate_id": (
                        revision.verification_certificate.certificate_id
                    ),
                    "verification_verdict": (
                        revision.verification_certificate.verdict
                    ),
                }
            )
        return records, hashes

    def _verify_proof_node_revision(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        node: ProofNode,
        revision: ProofNodeRevision,
        dependency_records: Sequence[Dict[str, object]],
        dependency_hashes: Dict[str, str],
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        progress: Optional[ProgressCallback],
    ) -> tuple[Dict[str, object], VerificationCertificate]:
        """Verify one immutable node revision and bind its exact certificate."""

        verification_context = (
            "当前研究问题（完整题面）：\n%s\n\n"
            "原始问题与已核验背景：\n%s\n\n"
            "当前节点假设与验收条件：\n%s\n\n"
            "已冻结依赖及其公开证明：\n%s"
        ) % (
            plan.question,
            context,
            json.dumps(
                {
                    "assumptions": node.assumptions,
                    "acceptance_criteria": node.acceptance_criteria,
                },
                ensure_ascii=False,
            ),
            json.dumps(
                list(dependency_records),
                ensure_ascii=False,
            ),
        )
        lean_review, lean_record = None, None
        if self.node_verifier is not None:
            lean_review, lean_record = self.node_verifier(plan, node, revision)
        verification = lean_review or self._verify(
            claim=node.statement,
            proof=revision.proof,
            context=verification_context,
            project_slug=project_slug,
            research_instructions=research_instructions,
            progress=progress,
            stage="proof_node_verification",
            scope="lemma",
        )
        certificate = self._verification_certificate(
            target_id=node.node_id,
            target_type="node",
            scope="lemma",
            verification=verification,
            interface_hash=revision.interface_hash,
            proof_hash=revision.proof_hash,
            context=verification_context,
            dependency_hashes=dependency_hashes,
            problem_version=revision.interface_hash,
            research_instructions=research_instructions,
        )
        revision.verification_certificate = certificate
        revision.cache = dict(verification.get("_cache") or {})
        if lean_record is not None:
            self.node_verifier.sign(certificate, lean_record, verification)
            revision.cache["lean"] = lean_record
        used_source_fingerprints = self._used_source_fingerprints(
            revision.source_refs,
            list(
                self._current_sources
                if self._current_sources is not None
                else sources
            ),
        )
        revision.cache.update(
            {
                "requirements_hash": self._proof_requirements_hash(
                    context=context,
                    research_instructions=research_instructions,
                    consume_pending=False,
                ),
                "source_manifest_hash": self._source_manifest_hash(),
                "source_cache_schema_version": (
                    self.PROOF_SOURCE_CACHE_SCHEMA_VERSION
                ),
                "input_source_manifest_hash": (
                    plan.input_source_manifest_hash
                ),
                "used_source_fingerprints": used_source_fingerprints,
                "used_source_manifest_hash": (
                    self._source_fingerprint_manifest_hash(
                        used_source_fingerprints
                    )
                ),
                "branch_id": branch.branch_id,
            }
        )
        revision.cache.update(
            self._proof_node_interface_cache(node)
        )
        node.cache = dict(revision.cache)
        return verification, certificate

    @staticmethod
    def _proof_node_interface_diagnostics(node: ProofNode) -> List[str]:
        """Collect bounded diagnostics that concern the latest node interface."""

        if not node.revisions:
            return []
        revision = node.revisions[-1]
        values: List[str] = [
            *revision.failure_reasons,
            *revision.difficulties,
        ]
        certificate = revision.verification_certificate
        if certificate is not None:
            values.extend(certificate.errors)
            values.extend(certificate.repair_targets)
            for dimension in dict(certificate.dimensions or {}).values():
                if not isinstance(dimension, dict):
                    continue
                values.extend(
                    str(item)
                    for item in list(dimension.get("errors") or [])
                )
                values.extend(
                    str(item)
                    for item in list(
                        dimension.get("repair_targets") or []
                    )
                )
        return list(
            dict.fromkeys(
                str(value).strip()
                for value in values
                if str(value).strip()
            )
        )[:24]

    @staticmethod
    def _proof_node_interface_was_revised(node: ProofNode) -> bool:
        """Detect a prior interface repair even in older lossy checkpoints."""

        if int(node.cache.get("interface_repair_count", 0) or 0) >= 1:
            return True
        # Early v1 checkpoints replaced ``node.cache`` with the verification
        # cache after a successful revision.  ``invalidate_descendants`` still
        # left an immutable marker on the superseded revision, so recover the
        # one-shot guard from that history instead of allowing another repair.
        return any(
            node.node_id in set(revision.invalidated_by)
            for revision in node.revisions[:-1]
        )

    @classmethod
    def _proof_node_interface_cache(
        cls,
        node: ProofNode,
    ) -> Dict[str, object]:
        """Return interface metadata that must survive verifier cache writes."""

        keys = (
            "interface_history",
            "interface_repair_count",
            "interface_repair_rationale",
            "relationship_to_original",
            "question_impact",
        )
        metadata = {
            key: node.cache[key]
            for key in keys
            if key in node.cache
        }
        if (
            "interface_repair_count" not in metadata
            and cls._proof_node_interface_was_revised(node)
        ):
            metadata["interface_repair_count"] = 1
            metadata["interface_repair_recovered"] = True
        return metadata

    @classmethod
    def _effective_branch_claim(
        cls,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        original_question: str,
    ) -> str:
        """Bind assembly/final verification to a revised target interface."""

        target = next(
            (
                node
                for node in plan.nodes
                if node.node_id == branch.target_node_id
            ),
            None,
        )
        if (
            target is not None
            and cls._proof_node_interface_was_revised(target)
            and target.statement.strip()
        ):
            return target.statement.strip()
        return str(original_question or plan.question)

    @classmethod
    def _proof_node_needs_interface_repair(cls, node: ProofNode) -> bool:
        """Return true only when evidence points at the claim interface itself."""

        if cls._proof_node_interface_was_revised(node):
            return False
        if not node.revisions:
            return False
        revision = node.revisions[-1]
        certificate = revision.verification_certificate
        if (
            revision.status
            not in {"partial", "failed", "invalidated"}
            and not (
                certificate is not None
                and certificate.status != "error"
                and not certificate.passed
            )
        ):
            return False
        if certificate is not None and certificate.passed:
            # A mathematically correct partial result that still cannot claim
            # completion is strong evidence that the requested interface is
            # too strong or underspecified.
            return True
        diagnostic_text = "\n".join(
            cls._proof_node_interface_diagnostics(node)
        ).lower()
        interface_markers = (
            "目标声明",
            "目标仅声明",
            "目标命题",
            "命题本身",
            "节点陈述",
            "接口本身",
            "假设使用不闭合",
            "statement itself",
            "target statement",
            "claim itself",
            "unprovable as stated",
            "missing assumption",
            "未陈述假设",
            "隐藏假设",
            "无法从已列假设",
        )
        return any(marker in diagnostic_text for marker in interface_markers)

    def _repair_proof_node_interface(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        node: ProofNode,
        dependency_records: Sequence[Dict[str, object]],
        context: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> bool:
        """Apply at most one minimal, versioned repair to a failed node claim."""

        if not self._proof_node_needs_interface_repair(node):
            return False
        diagnostics = self._proof_node_interface_diagnostics(node)
        old_interface = {
            "statement": node.statement,
            "assumptions": list(node.assumptions),
            "acceptance_criteria": list(node.acceptance_criteria),
            "method": node.method,
            "rationale": node.rationale,
            "current_revision_id": node.current_revision_id,
        }
        try:
            repaired = self._structured(
                "andy_proof_plan_interface_repair_v1",
                PROOF_NODE_INTERFACE_REPAIR_SCHEMA,
                proof_node_interface_repair_prompt(
                    question=plan.question,
                    node=asdict(node),
                    dependency_records=dependency_records,
                    diagnostics=diagnostics,
                    original_context=context,
                    research_instructions=(
                        self._effective_research_instructions(
                            research_instructions,
                            consume_pending=False,
                        )
                    ),
                    memory_context=memory_context,
                ),
                stage="proof_planning",
                recoverable=True,
            )
        except ResearchPipelineError:
            return False
        if str(repaired.get("status") or "") != "revised":
            return False
        new_statement = str(repaired.get("statement") or "").strip()
        new_method = str(repaired.get("method") or "").strip()
        new_rationale = str(repaired.get("rationale") or "").strip()
        if not new_statement or not new_method or not new_rationale:
            return False
        new_assumptions = [
            str(item).strip()
            for item in list(repaired.get("assumptions") or [])
            if str(item).strip()
        ]
        new_acceptance = [
            str(item).strip()
            for item in list(
                repaired.get("acceptance_criteria") or []
            )
            if str(item).strip()
        ]
        if (
            new_statement == node.statement
            and new_assumptions == node.assumptions
            and new_acceptance == node.acceptance_criteria
            and new_method == node.method
        ):
            return False

        history = list(node.cache.get("interface_history") or [])
        history.append(
            {
                **old_interface,
                "revised_at": utc_now(),
                "diagnostics": diagnostics,
                "relationship_to_original": str(
                    repaired.get("relationship_to_original") or ""
                ),
                "question_impact": str(
                    repaired.get("question_impact") or ""
                ),
            }
        )
        node.cache["interface_history"] = history
        node.cache["interface_repair_count"] = int(
            node.cache.get("interface_repair_count", 0) or 0
        ) + 1
        node.cache["interface_repair_rationale"] = new_rationale
        node.cache["relationship_to_original"] = str(
            repaired.get("relationship_to_original") or ""
        )
        node.cache["question_impact"] = str(
            repaired.get("question_impact") or ""
        )
        node.statement = new_statement
        node.assumptions = new_assumptions
        node.acceptance_criteria = new_acceptance
        node.method = new_method
        node.rationale = new_rationale
        node.updated_at = utc_now()
        affected = invalidate_descendants(
            plan,
            [node.node_id],
            include_changed=True,
            reason="node_interface_revised_after_exhausted_local_repairs",
        )
        self._bump_execution_stat("proof_node_interface_repairs")
        self._bump_execution_stat("invalidated_nodes", len(affected))
        self._checkpoint_proof_plan(
            plan=plan,
            action="node_interface_revised",
            message=(
                "局部证明反复表明原节点接口不可成立；已做一次最小命题修订，"
                "并且只失效该节点及其后代"
            ),
            progress=progress,
            branch=branch,
            node=node,
            previous_interface=old_interface,
            revised_interface={
                "statement": node.statement,
                "assumptions": list(node.assumptions),
                "acceptance_criteria": list(
                    node.acceptance_criteria
                ),
                "method": node.method,
                "rationale": node.rationale,
            },
            invalidated_node_ids=affected,
            relationship_to_original=str(
                repaired.get("relationship_to_original") or ""
            ),
            question_impact=str(
                repaired.get("question_impact") or ""
            ),
        )
        return True

    def _execute_proof_node(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        node: ProofNode,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
        initial_feedback: str = "",
        max_revisions: int = 3,
    ) -> tuple[bool, bool]:
        """Return ``(verified, infrastructure_error)`` for one DAG node."""

        self._ensure_proof_source_cache(
            plan=plan,
            sources=sources,
        )
        current = self._latest_node_revision(node)
        current_requirements_hash = self._proof_requirements_hash(
            context=context,
            research_instructions=research_instructions,
            consume_pending=True,
        )
        source_invalidation_reason = (
            self._proof_source_invalidation_reason(
                plan=plan,
                revision=current,
                sources=sources,
            )
            if current is not None
            else ""
        )
        requirements_changed = bool(
            current is not None
            and str(current.cache.get("requirements_hash") or "")
            != current_requirements_hash
        )
        if (
            node.is_frozen
            and current is not None
            and (requirements_changed or source_invalidation_reason)
        ):
            node.is_frozen = False
            node.status = "invalidated"
            invalidation_reason = (
                "proof_execution_context_changed"
                if requirements_changed
                else source_invalidation_reason
            )
            node.invalidated_by = list(
                dict.fromkeys(
                    [*node.invalidated_by, invalidation_reason]
                )
            )
            current.invalidated_by = list(
                dict.fromkeys(
                    [
                        *current.invalidated_by,
                        invalidation_reason,
                    ]
                )
            )
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_invalidated",
                message="节点的研究要求或来源上下文已变化，精确缓存失效并重新核验",
                progress=progress,
                branch=branch,
                node=node,
                cache_status=(
                    "miss_context_changed"
                    if requirements_changed
                    else "miss_source_changed"
                ),
                invalidation_reason=invalidation_reason,
            )

        try:
            dependency_records, dependency_hashes = (
                self._node_dependency_records(plan=plan, node=node)
            )
        except ProofGraphValidationError as exc:
            node.status = "failed"
            node.is_frozen = False
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_failed",
                message="节点依赖尚未通过，当前节点不能执行",
                progress=progress,
                branch=branch,
                node=node,
                errors=list(exc.errors),
            )
            return False, False

        feedback = str(initial_feedback or "")
        interface_hash = proof_node_interface_hash(
            node,
            dependency_hashes,
        )
        previous_interface_hash = (
            str(current.interface_hash or "")
            if current is not None
            else ""
        )
        resumed_infrastructure_revision = False
        if (
            current is not None
            and previous_interface_hash
            and previous_interface_hash != interface_hash
        ):
            affected = invalidate_descendants(
                plan,
                [node.node_id],
                include_changed=True,
                reason="节点命题、假设、依赖或接口发生变化，旧证书已失效",
            )
            self._bump_execution_stat(
                "invalidated_nodes",
                len(affected),
            )
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_invalidated",
                message="节点接口发生变化；仅递归失效该节点及其后代，其他冻结节点继续复用",
                progress=progress,
                branch=branch,
                node=node,
                invalidated_node_ids=affected,
                previous_interface_hash=previous_interface_hash,
                current_interface_hash=interface_hash,
            )
        if (
            node.is_frozen
            and current is not None
            and current.interface_hash == interface_hash
            and current.verification_certificate is not None
            and current.verification_certificate.passed
        ):
            self._checkpoint_proof_plan(
                plan=plan,
                action="cache_hit",
                message="共享引理的接口与上下文完全一致，复用当前任务内已冻结节点",
                progress=progress,
                branch=branch,
                node=node,
                cache_status="hit_verified",
                revision_id=current.revision_id,
            )
            return True, False

        if (
            current is not None
            and bool(current.proof.strip())
            and current.interface_hash == interface_hash
            and current.proof_hash == proof_content_hash(current.proof)
            and current.verification_certificate is not None
            and current.verification_certificate.status == "error"
        ):
            resumed_infrastructure_revision = True
            # An infrastructure failure happened after the immutable proof was
            # already generated.  Re-run only the missing certificate call;
            # creating a new proof revision here would discard useful work and
            # could change mathematics for a purely transport-level reason.
            node.status = "running"
            node.is_frozen = False
            plan.active_node_id = node.node_id
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_verification_resumed",
                message="已恢复上次生成的证明块；仅重新执行未完成的局部核验",
                progress=progress,
                branch=branch,
                node=node,
                revision_id=current.revision_id,
                reused_proof=True,
            )
            verification, certificate = self._verify_proof_node_revision(
                plan=plan,
                branch=branch,
                node=node,
                revision=current,
                dependency_records=dependency_records,
                dependency_hashes=dependency_hashes,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                progress=progress,
            )
            if certificate.status == "error":
                current.status = "failed"
                node.status = "failed"
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="node_failed",
                    message="节点核验服务再次执行失败；证明正文继续保留，未解释为数学失败",
                    progress=progress,
                    branch=branch,
                    node=node,
                    infrastructure_error=True,
                    certificate=asdict(certificate),
                    reused_revision_id=current.revision_id,
                )
                return False, True
            if certificate.passed:
                current.status = "verified"
                node.status = "verified"
                node.is_frozen = True
                node.invalidated_by = []
                plan.active_node_id = ""
                self._bump_execution_stat("proof_nodes_verified")
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="node_frozen",
                    message="保留的证明块已通过三维局部核验并冻结；没有重新生成证明",
                    progress=progress,
                    branch=branch,
                    node=node,
                    certificate=asdict(certificate),
                    reused_revision_id=current.revision_id,
                    cache_status=str(current.cache.get("status") or "miss"),
                )
                return True, False
            current.status = "failed"
            node.status = "failed"
            feedback = self._verification_feedback(verification)
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_failed",
                message="保留的证明块未通过数学核验；后续只定向修复当前节点",
                progress=progress,
                branch=branch,
                node=node,
                certificate=asdict(certificate),
                reused_revision_id=current.revision_id,
            )

        if (
            len(node.revisions) >= max(1, max_revisions)
            and self._repair_proof_node_interface(
                plan=plan,
                branch=branch,
                node=node,
                dependency_records=dependency_records,
                context=context,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
        ):
            return self._execute_proof_node(
                plan=plan,
                branch=branch,
                node=node,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
                max_revisions=max_revisions,
            )

        first_revision_index = len(node.revisions) + 1
        generation_budget = max(1, max_revisions)
        if resumed_infrastructure_revision:
            # The preserved revision already consumed the original proof
            # attempt.  A mathematical rejection may still use the remaining
            # directed-repair budget, while an ordinary interface invalidation
            # retains the caller's full per-invocation budget.
            generation_budget = max(0, generation_budget - 1)
        for revision_index in range(
            first_revision_index,
            first_revision_index + generation_budget,
        ):
            local_attempt = revision_index
            node.status = "running"
            node.is_frozen = False
            node.updated_at = utc_now()
            plan.active_node_id = node.node_id
            self._bump_execution_stat("proof_nodes_started")
            self._checkpoint_proof_plan(
                plan=plan,
                action=(
                    "node_started"
                    if local_attempt == 1 and not node.revisions
                    else "node_repair_started"
                ),
                message=(
                    "开始证明当前引理节点"
                    if local_attempt == 1 and not node.revisions
                    else "只修复未通过的当前节点，其他冻结节点保持不变"
                ),
                progress=progress,
                branch=branch,
                node=node,
                local_attempt=local_attempt,
            )
            trace_count = (
                len(self._active_run.agent_traces)
                if self._active_run is not None
                else 0
            )
            try:
                raw_revision = self._structured(
                    "andy_proof_node_revision_v1",
                    PROOF_NODE_EXECUTION_SCHEMA,
                    proof_node_prompt(
                        plan_id=plan.plan_id,
                        branch_id=branch.branch_id,
                        question=plan.question,
                        node=asdict(node),
                        dependency_records=dependency_records,
                        original_context=context,
                        sources=sources,
                        research_instructions=self._effective_research_instructions(
                            research_instructions,
                            consume_pending=False,
                        ),
                        memory_context=memory_context,
                        feedback=feedback,
                        revision_index=revision_index,
                    ),
                    stage="proof_node",
                    recoverable=True,
                )
            except ResearchPipelineError as exc:
                node.status = "failed"
                node.is_frozen = False
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="node_failed",
                    message="当前节点因模型、工具或结构化输出故障而停止；这不是数学失败",
                    progress=progress,
                    branch=branch,
                    node=node,
                    infrastructure_error=True,
                    failure_kind="model_or_structured_output_error",
                )
                return False, True

            raw_status = str(
                raw_revision.get("status") or "failed"
            ).strip()
            proof_text = str(raw_revision.get("proof") or "")
            source_refs: List[Dict[str, object]] = []
            if (
                self._active_run is not None
                and len(self._active_run.agent_traces) > trace_count
            ):
                source_refs = self._source_refs_from_trace(
                    self._active_run.agent_traces[-1]
                )
            revision = ProofNodeRevision(
                revision_id="%s-r%d" % (
                    node.node_id,
                    revision_index,
                ),
                node_id=node.node_id,
                revision_index=revision_index,
                created_at=utc_now(),
                status=raw_status,
                proof=proof_text,
                methods=[
                    str(item)
                    for item in list(
                        raw_revision.get("methods") or []
                    )
                ],
                feedback=feedback,
                failure_reasons=[
                    str(item)
                    for item in list(
                        raw_revision.get("failure_reasons") or []
                    )
                ],
                difficulties=[
                    str(item)
                    for item in list(
                        raw_revision.get("difficulties") or []
                    )
                ],
                source_refs=source_refs,
                interface_hash=interface_hash,
                proof_hash=proof_content_hash(proof_text),
            )
            node.revisions.append(revision)
            node.current_revision_id = revision.revision_id
            node.updated_at = utc_now()

            verification, certificate = self._verify_proof_node_revision(
                plan=plan,
                branch=branch,
                node=node,
                revision=revision,
                dependency_records=dependency_records,
                dependency_hashes=dependency_hashes,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                progress=progress,
            )

            if certificate.status == "error":
                revision.status = "failed"
                node.status = "failed"
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="node_failed",
                    message="节点核验服务执行失败，已保存检查点且不会解释为数学路线失败",
                    progress=progress,
                    branch=branch,
                    node=node,
                    infrastructure_error=True,
                    certificate=asdict(certificate),
                )
                return False, True

            if (
                certificate.passed
                and raw_status in {"proved", "verified"}
            ):
                revision.status = "verified"
                node.status = "verified"
                node.is_frozen = True
                node.invalidated_by = []
                plan.active_node_id = ""
                self._bump_execution_stat("proof_nodes_verified")
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="node_frozen",
                    message="当前节点通过前提、计算和逻辑三维局部核验，已经冻结",
                    progress=progress,
                    branch=branch,
                    node=node,
                    certificate=asdict(certificate),
                    cache_status=str(
                        revision.cache.get("status") or "miss"
                    ),
                )
                return True, False

            revision.status = (
                raw_status
                if raw_status in {"partial", "failed"}
                else "failed"
            )
            node.status = "failed"
            node.is_frozen = False
            feedback_parts = [
                self._verification_feedback(verification),
                *revision.failure_reasons,
                *revision.difficulties,
            ]
            feedback = "\n".join(
                part for part in feedback_parts if str(part).strip()
            )
            self._checkpoint_proof_plan(
                plan=plan,
                action="node_failed",
                message=(
                    "当前节点未通过局部核验；将定向修复该节点"
                    if local_attempt < max_revisions
                    else "当前节点已达到两次定向修复上限"
                ),
                progress=progress,
                branch=branch,
                node=node,
                certificate=asdict(certificate),
                local_attempt=local_attempt,
            )
        if self._repair_proof_node_interface(
            plan=plan,
            branch=branch,
            node=node,
            dependency_records=dependency_records,
            context=context,
            research_instructions=research_instructions,
            memory_context=memory_context,
            progress=progress,
        ):
            return self._execute_proof_node(
                plan=plan,
                branch=branch,
                node=node,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
                max_revisions=max_revisions,
            )
        return False, False

    def _restore_interrupted_verified_nodes(
        self,
        *,
        plan: ProofPlan,
        context: str,
        sources: Sequence[EvidenceSource],
        research_instructions: str,
    ) -> List[str]:
        """Restore a pre-call checkpoint that still has a valid certificate.

        ``node_started`` is persisted before the model request.  If the process
        is paused or terminated in that small window, the node can say
        ``running`` even though its latest immutable revision is the already
        verified revision from an earlier branch.  Reusing that certificate is
        safe only when every version binding is still current.
        """

        self._ensure_proof_source_cache(plan=plan, sources=sources)
        requirements_hash = self._proof_requirements_hash(
            context=context,
            research_instructions=research_instructions,
            consume_pending=False,
        )
        index = {node.node_id: node for node in plan.nodes}
        ordered_ids = [
            node_id
            for node_id in plan.topological_order
            if node_id in index
        ]
        ordered_ids.extend(
            node.node_id
            for node in plan.nodes
            if node.node_id not in set(ordered_ids)
        )
        restored: List[str] = []
        for node_id in ordered_ids:
            node = index[node_id]
            if node.status not in {"running", "invalidated"} or node.is_frozen:
                continue
            revision = self._latest_node_revision(node)
            certificate = (
                revision.verification_certificate
                if revision is not None
                else None
            )
            if (
                revision is None
                or revision.status != "verified"
                or certificate is None
                or not certificate.passed
                or str(revision.cache.get("requirements_hash") or "")
                != requirements_hash
                or self._proof_source_invalidation_reason(
                    plan=plan,
                    revision=revision,
                    sources=sources,
                )
            ):
                continue
            try:
                _, dependency_hashes = self._node_dependency_records(
                    plan=plan,
                    node=node,
                )
            except ProofGraphValidationError:
                continue
            interface_hash = proof_node_interface_hash(
                node,
                dependency_hashes,
            )
            if (
                revision.interface_hash != interface_hash
                or (
                    certificate.interface_hash
                    and certificate.interface_hash != interface_hash
                )
                or (
                    certificate.proof_hash
                    and revision.proof_hash
                    and certificate.proof_hash != revision.proof_hash
                )
            ):
                continue
            node.status = "verified"
            node.is_frozen = True
            node.invalidated_by = []
            revision.cache.update(
                self._proof_node_interface_cache(node)
            )
            node.cache = dict(revision.cache)
            node.updated_at = utc_now()
            restored.append(node.node_id)
        if plan.active_node_id in set(restored):
            plan.active_node_id = ""
        return restored

    @staticmethod
    def _branch_execution_node_ids(
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
    ) -> List[str]:
        """Return only the target and its transitive dependency closure."""
        index = {node.node_id: node for node in plan.nodes}
        if branch.target_node_id not in index:
            raise ProofGraphValidationError(
                [
                    "分支 %s 的目标节点不存在：%s"
                    % (branch.branch_id, branch.target_node_id)
                ]
            )
        branch_ids = set(branch.node_ids)
        required_ids = set()
        pending = [branch.target_node_id]
        while pending:
            node_id = pending.pop()
            if node_id in required_ids:
                continue
            if node_id not in branch_ids or node_id not in index:
                raise ProofGraphValidationError(
                    [
                        "分支 %s 缺少目标依赖节点：%s"
                        % (branch.branch_id, node_id)
                    ]
                )
            required_ids.add(node_id)
            pending.extend(index[node_id].depends_on)
        return [
            node_id
            for node_id in plan.topological_order
            if node_id in required_ids
        ]

    def _execute_proof_branch(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> tuple[bool, bool]:
        resumed_branch = branch.status in {"active", "nodes_verified"}
        branch.status = "active"
        plan.active_branch_id = branch.branch_id
        if not branch.activated_at:
            branch.activated_at = utc_now()
        if not resumed_branch:
            self._bump_execution_stat("proof_branches_activated")
        self._checkpoint_proof_plan(
            plan=plan,
            action=("branch_resumed" if resumed_branch else "branch_activated"),
            message=(
                "主证明分支已启动"
                if branch.role == "primary"
                else "前一分支未闭合，备用证明分支现在才启动"
            ),
            progress=progress,
            branch=branch,
            resumed=resumed_branch,
        )
        index = {node.node_id: node for node in plan.nodes}
        try:
            ordered_ids = self._branch_execution_node_ids(
                plan=plan,
                branch=branch,
            )
        except ProofGraphValidationError as exc:
            branch.status = "failed"
            branch.completed_at = utc_now()
            self._checkpoint_proof_plan(
                plan=plan,
                action="branch_failed",
                message="分支目标的依赖闭包不完整，无法安全执行",
                progress=progress,
                branch=branch,
                errors=list(exc.errors),
            )
            return False, False
        skipped_ids = [
            node_id
            for node_id in branch.node_ids
            if node_id not in set(ordered_ids)
        ]
        for node_id in skipped_ids:
            skipped = index[node_id]
            if not skipped.is_frozen and skipped.status in {
                "pending",
                "planned",
                "ready",
            }:
                skipped.status = "skipped"
                skipped.updated_at = utc_now()
        if skipped_ids:
            self._checkpoint_proof_plan(
                plan=plan,
                action="optional_nodes_skipped",
                message="与分支目标无依赖关系的可选节点已跳过，不会阻塞主证明",
                progress=progress,
                branch=branch,
                skipped_node_ids=skipped_ids,
            )
        position = 0
        context_restarts = 0
        while position < len(ordered_ids):
            requirements_hash = self._proof_requirements_hash(
                context=context,
                research_instructions=research_instructions,
                consume_pending=True,
            )
            if (
                plan.execution_context_hash
                and requirements_hash
                != plan.execution_context_hash
            ):
                invalidated: List[str] = []
                for branch_node_id in ordered_ids:
                    branch_node = index[branch_node_id]
                    if not branch_node.is_frozen:
                        continue
                    branch_node.is_frozen = False
                    branch_node.status = "invalidated"
                    revision = self._latest_node_revision(
                        branch_node
                    )
                    if revision is not None:
                        revision.invalidated_by = list(
                            dict.fromkeys(
                                [
                                    *revision.invalidated_by,
                                    "research_requirements_changed",
                                ]
                            )
                        )
                    invalidated.append(branch_node_id)
                plan.execution_context_hash = requirements_hash
                context_restarts += 1
                position = 0
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="requirements_changed",
                    message="研究者实时引导发生变化；已保留历史修订并从受影响分支检查点重新核验",
                    progress=progress,
                    branch=branch,
                    invalidated_node_ids=invalidated,
                    guidance_version=len(
                        self._live_guidance_history
                    ),
                )
                if context_restarts > 5:
                    branch.status = "execution_failed"
                    branch.completed_at = utc_now()
                    return False, True
                continue
            if not plan.execution_context_hash:
                plan.execution_context_hash = requirements_hash
            node_id = ordered_ids[position]
            verified, infrastructure_error = self._execute_proof_node(
                plan=plan,
                branch=branch,
                node=index[node_id],
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
            if not verified:
                branch.status = (
                    "execution_failed"
                    if infrastructure_error
                    else "failed"
                )
                branch.completed_at = utc_now()
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="branch_failed",
                    message=(
                        "分支因基础设施故障停止"
                        if infrastructure_error
                        else "分支存在未能证明的节点"
                    ),
                    progress=progress,
                    branch=branch,
                    node=index[node_id],
                    infrastructure_error=infrastructure_error,
                )
                return False, infrastructure_error
            position += 1
        branch.status = "nodes_verified"
        self._checkpoint_proof_plan(
            plan=plan,
            action="branch_nodes_verified",
            message="当前分支的必要节点均已局部核验并冻结",
            progress=progress,
            branch=branch,
        )
        return True, False

    def _reexecute_invalidated_branch_nodes(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> tuple[bool, bool]:
        """Rebuild only stale nodes after an upstream interface change."""
        index = {node.node_id: node for node in plan.nodes}
        for node_id in self._branch_execution_node_ids(
            plan=plan,
            branch=branch,
        ):
            node = index[node_id]
            if node.is_frozen:
                continue
            verified, infrastructure_error = self._execute_proof_node(
                plan=plan,
                branch=branch,
                node=node,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
            if not verified:
                return False, infrastructure_error
        return True, False

    def _assemble_proof_branch(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        question: str,
        research_instructions: str,
        progress: Optional[ProgressCallback],
    ) -> tuple[Optional[Dict[str, object]], bool]:
        index = {node.node_id: node for node in plan.nodes}
        effective_claim = self._effective_branch_claim(
            plan=plan,
            branch=branch,
            original_question=question,
        )
        verified_nodes: List[Dict[str, object]] = []
        frozen_revision_ids = set()
        required_revision_ids = set()
        try:
            assembly_node_ids = self._branch_execution_node_ids(
                plan=plan,
                branch=branch,
            )
        except ProofGraphValidationError:
            return None, False
        for node_id in assembly_node_ids:
            node = index[node_id]
            revision = self._latest_node_revision(node)
            if (
                revision is None
                or not node.is_frozen
                or revision.verification_certificate is None
                or not revision.verification_certificate.passed
            ):
                return None, False
            frozen_revision_ids.add(revision.revision_id)
            # Every node in the target's dependency closure is mathematically
            # necessary even when its planning-level ``required`` flag is
            # false.  The flag may distinguish reusable/optional planning
            # nodes, but it cannot let the assembler omit an actual dependency.
            required_revision_ids.add(revision.revision_id)
            verified_nodes.append(
                {
                    "node_id": node.node_id,
                    "statement": node.statement,
                    "depends_on": list(node.depends_on),
                    "required": bool(node.required),
                    "revision_id": revision.revision_id,
                    "proof": revision.proof,
                    "proof_hash": revision.proof_hash,
                    "certificate_id": (
                        revision.verification_certificate.certificate_id
                    ),
                }
            )
        assembly: Dict[str, object] = {}
        used_ids: set[str] = set()
        assembly_feedback = ""
        for assembly_attempt in range(2):
            try:
                assembly = self._structured(
                    "andy_proof_assembly_v1",
                    PROOF_ASSEMBLY_SCHEMA,
                    proof_assembly_prompt(
                        plan_id=plan.plan_id,
                        branch_id=branch.branch_id,
                        question=effective_claim,
                        target_node_id=branch.target_node_id,
                        verified_nodes=verified_nodes,
                        research_instructions=self._effective_research_instructions(
                            research_instructions,
                            consume_pending=False,
                        ),
                        feedback=assembly_feedback,
                    ),
                    stage="proof_assembly",
                    recoverable=True,
                )
            except ResearchPipelineError:
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="assembly_failed",
                    message="证明组装阶段发生模型或结构化输出故障；不会解释为数学失败",
                    progress=progress,
                    branch=branch,
                    infrastructure_error=True,
                    failure_kind="model_or_structured_output_error",
                )
                return None, True
            assembly["plan_id"] = plan.plan_id
            assembly["branch_id"] = branch.branch_id
            assembly["target_node_id"] = branch.target_node_id
            used_ids = {
                str(item)
                for item in list(
                    assembly.get("node_revision_ids") or []
                )
            }
            unknown_ids = sorted(
                used_ids.difference(frozen_revision_ids)
            )
            missing_required_ids = sorted(
                required_revision_ids.difference(used_ids)
            )
            if (
                not unknown_ids
                and not missing_required_ids
            ):
                break
            if assembly_attempt == 0:
                self._bump_execution_stat(
                    "proof_assembly_repairs"
                )
                assembly_feedback = (
                    "上一次 node_revision_ids 与冻结节点接口不一致。"
                    "缺少的 required 修订：%s；未知或未冻结的修订：%s。"
                    "请重新组装：在证明正文中实际使用所有 required 节点，"
                    "并准确列出修订 ID；不要只修改元数据。"
                ) % (
                    ", ".join(missing_required_ids) or "无",
                    ", ".join(unknown_ids) or "无",
                )
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="assembly_repair_requested",
                    message="组装元数据遗漏必要冻结节点，正在对同一证明做一次定向修复",
                    progress=progress,
                    branch=branch,
                    missing_required_revision_ids=(
                        missing_required_ids
                    ),
                    unknown_revision_ids=unknown_ids,
                )
                continue
            assembly["status"] = "partial"
            assembly.setdefault("new_claims", [])
            assembly.setdefault("unresolved_node_ids", [])
            assembly["unresolved_node_ids"] = list(
                dict.fromkeys(
                    [
                        *list(assembly["unresolved_node_ids"]),
                        "组装结果没有逐项使用全部必要的冻结节点",
                    ]
                )
            )
        proof_text = str(assembly.get("proof") or "")
        assembly["proof_hash"] = proof_content_hash(proof_text)
        assembly["original_question"] = question
        assembly["effective_question"] = effective_claim
        assembly["question_interface_revised"] = (
            effective_claim != question
        )
        assembly["interface_hash"] = proof_content_hash(
            json.dumps(
                {
                    "question": effective_claim,
                    "original_question": question,
                    "branch_id": branch.branch_id,
                    "target_node_id": branch.target_node_id,
                    "node_revision_ids": sorted(used_ids),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        plan.final_assembly = dict(assembly)
        self._checkpoint_proof_plan(
            plan=plan,
            action=(
                "assembly_completed"
                if assembly.get("status") == "assembled"
                else "assembly_incomplete"
            ),
            message=(
                "已只使用冻结节点组装最终证明"
                if assembly.get("status") == "assembled"
                else "组装发现缺少桥接命题或依赖，尚不能进入最终核验"
            ),
            progress=progress,
            branch=branch,
            assembly=dict(assembly),
        )
        return dict(assembly), False

    def _add_bridge_nodes(
        self,
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        claims: Sequence[str],
        progress: Optional[ProgressCallback],
    ) -> List[ProofNode]:
        added: List[ProofNode] = []
        for claim in list(claims)[:2]:
            statement = str(claim or "").strip()
            if not statement or len(plan.nodes) >= 12:
                continue
            previous_target = branch.target_node_id
            node = ProofNode(
                node_id="%s-bridge-%d"
                % (
                    branch.branch_id,
                    sum(
                        1
                        for item in plan.nodes
                        if item.node_type == "bridge"
                    )
                    + 1,
                ),
                statement=statement,
                node_type="bridge",
                depends_on=[previous_target],
                method="从已冻结的分支目标推出报告所需的桥接结论",
                rationale="组装器发现该结论不可被隐式引入，故显式建模并单独核验",
                assumptions=[],
                acceptance_criteria=[
                    "桥接结论必须严格由上一目标节点推出",
                    "不得引入新的未声明假设",
                ],
                verification_dimensions=[
                    "assumption",
                    "computation",
                    "logic",
                ],
                required=True,
                status="pending",
                updated_at=utc_now(),
            )
            plan.nodes.append(node)
            branch.node_ids.append(node.node_id)
            branch.target_node_id = node.node_id
            plan.topological_order.append(node.node_id)
            added.append(node)
            self._checkpoint_proof_plan(
                plan=plan,
                action="bridge_node_added",
                message="组装器提出的新桥接命题已转成独立节点，先局部证明和核验",
                progress=progress,
                branch=branch,
                node=node,
            )
        return added

    @staticmethod
    def _map_final_error_to_node(
        *,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        verification: Dict[str, object],
    ) -> Optional[ProofNode]:
        feedback = json.dumps(
            verification,
            ensure_ascii=False,
        )
        index = {node.node_id: node for node in plan.nodes}
        for node_id in reversed(branch.node_ids):
            node = index[node_id]
            if (
                node_id in feedback
                or node.statement[:80] in feedback
            ):
                return node
        return index.get(branch.target_node_id)

    def _dag_attempt(
        self,
        *,
        question_id: str,
        plan: ProofPlan,
        branch: ProofBranchPlan,
        status: str,
        assembly: Optional[Dict[str, object]] = None,
        verification: Optional[Dict[str, object]] = None,
        failure_reasons: Optional[Sequence[str]] = None,
        selected: bool = False,
    ) -> ProofAttempt:
        index = {node.node_id: node for node in plan.nodes}
        source_refs: List[Dict[str, object]] = []
        proofs: List[str] = []
        key_lemmas: List[str] = []
        methods: List[str] = []
        difficulties: List[str] = []
        for node_id in branch.node_ids:
            node = index[node_id]
            key_lemmas.append(node.statement)
            revision = self._latest_node_revision(node)
            if revision is None:
                continue
            if revision.proof:
                proofs.append(
                    "### %s\n%s" % (node.statement, revision.proof)
                )
            methods.extend(revision.methods)
            source_refs.extend(revision.source_refs)
            difficulties.extend(revision.difficulties)
        assembly_payload = dict(assembly or {})
        return ProofAttempt(
            attempt_id="%s-%s-dag" % (
                question_id,
                branch.branch_id,
            ),
            status=status,
            final_answer=str(
                assembly_payload.get("final_answer") or ""
            ),
            proof=str(
                assembly_payload.get("proof")
                or "\n\n".join(proofs)
            ),
            methods=list(dict.fromkeys(methods)),
            key_lemmas=key_lemmas,
            verification=dict(verification or {}),
            failure_reasons=list(failure_reasons or []),
            difficulties=list(dict.fromkeys(difficulties)),
            branch_id=branch.branch_id,
            branch_title=branch.title,
            branch_approach=branch.approach,
            branch_rationale=branch.rationale,
            selected=selected,
            source_refs=source_refs,
            agent_trace={
                "stage": "proof_graph",
                "plan_id": plan.plan_id,
                "graph_revision": plan.graph_revision,
                "node_count": len(branch.node_ids),
            },
        )

    def _attempt_question_with_dag(
        self,
        *,
        question_id: str,
        parent_id: str,
        level: int,
        question: str,
        relationship: str,
        simplification_reason: str,
        score: QuestionScore,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> ResearchQuestionOutcome:
        existing_plan = next(
            (
                item
                for item in reversed(
                    list(self._active_run.proof_plans)
                    if self._active_run is not None
                    else []
                )
                if item.question_id == question_id and item.nodes and item.branches
            ),
            None,
        )
        route_exploration = self._latest_reusable_route_exploration(
            question_id
        )
        if existing_plan is not None:
            plan = existing_plan
            if not plan.active_branch_id:
                plan.active_branch_id = next(
                    (
                        branch.branch_id
                        for branch in plan.branches
                        if branch.status
                        in {"active", "nodes_verified", "execution_failed"}
                    ),
                    "",
                )
            source_cache_upgraded = self._ensure_proof_source_cache(
                plan=plan,
                sources=sources,
            )
            restored_interrupted_node_ids = (
                self._restore_interrupted_verified_nodes(
                    plan=plan,
                    context=context,
                    sources=sources,
                    research_instructions=research_instructions,
                )
            )
            plan.status = "running"
            self._checkpoint_proof_plan(
                plan=plan,
                action="plan_resumed",
                message="已恢复既有证明图；冻结节点保持复用，仅继续未完成部分",
                progress=progress,
                resumed_frozen_node_ids=[
                    node.node_id for node in plan.nodes if node.is_frozen
                ],
                restored_interrupted_node_ids=(
                    restored_interrupted_node_ids
                ),
                source_cache_upgraded=source_cache_upgraded,
                active_branch_id=plan.active_branch_id,
            )
        elif route_exploration is not None:
            self._emit(
                progress,
                "route_exploration",
                "completed",
                "已复用该问题先前完成的路线探索，不再重复调用模型",
                reasoning_kind="route_exploration_reused",
                exploration_id=route_exploration.exploration_id,
                question_id=question_id,
                selected_route_id=route_exploration.selected_route_id,
            )
        elif (
            self._proof_strategy == "deep_research"
            and score.target_question_difficulty != "simple"
        ):
            route_exploration = self._explore_proof_routes(
                question_id=question_id,
                question=question,
                score=score,
                context=context,
                sources=sources,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
        if existing_plan is None:
            plan = self._plan_proof_graph(
                question_id=question_id,
                question=question,
                score=score,
                context=context,
                sources=sources,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
                route_exploration=route_exploration,
            )
        if plan.status == "execution_failed":
            return ResearchQuestionOutcome(
                question_id=question_id,
                parent_id=parent_id,
                level=level,
                question=question,
                relationship_to_previous=relationship,
                simplification_reason=simplification_reason,
                score=score,
                status="execution_failed",
                final_answer="",
                proof="",
                selected_branch_id="",
                failure_reasons=list(plan.failure_reasons),
                difficulties=[],
                attempts=[],
            )
        if plan.status == "planning_failed":
            self._bump_execution_stat("legacy_fallback_count")
            legacy = self._attempt_question_with_stage_agent(
                question_id=question_id,
                parent_id=parent_id,
                level=level,
                question=question,
                relationship=relationship,
                simplification_reason=simplification_reason,
                score=score,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
            plan.legacy_fallback.update(
                {
                    "completed": True,
                    "status": legacy.status,
                    "selected_branch_id": legacy.selected_branch_id,
                }
            )
            plan.status = "legacy_verified" if legacy.status == "verified" else "legacy_failed"
            self._checkpoint_proof_plan(
                plan=plan,
                action="legacy_fallback_completed",
                message="旧多分支证明链兜底已经完成",
                progress=progress,
                legacy_status=legacy.status,
            )
            return legacy

        dag_attempts: List[ProofAttempt] = []
        for branch_index, branch in enumerate(plan.branches):
            if branch.status == "failed":
                node_index = {
                    node.node_id: node for node in plan.nodes
                }
                failed_target = node_index.get(
                    branch.target_node_id
                )
                if (
                    failed_target is not None
                    and self._proof_node_needs_interface_repair(
                        failed_target
                    )
                ):
                    # A persisted branch may have exhausted all proof-text
                    # revisions before a later verifier diagnosis made clear
                    # that the *claim interface* was underspecified.  Reopen
                    # only that branch once, immediately before the expensive
                    # legacy fallback.  The node-level repair counter remains
                    # the hard bound, and all unrelated frozen nodes are kept.
                    branch.status = "active"
                    branch.completed_at = ""
                    plan.status = "running"
                    plan.active_branch_id = branch.branch_id
                    plan.active_node_id = failed_target.node_id
                    if plan.legacy_fallback.get("activated"):
                        plan.legacy_fallback.update(
                            {
                                "deferred": True,
                                "deferred_reason": (
                                    "node_interface_repair_available"
                                ),
                                "deferred_at": utc_now(),
                            }
                        )
                    self._checkpoint_proof_plan(
                        plan=plan,
                        action=(
                            "branch_reopened_for_interface_repair"
                        ),
                        message=(
                            "旧链兜底前发现目标节点的声明或假设接口仍可做一次受限修订；"
                            "已重开当前分支并保留全部已冻结证明块"
                        ),
                        progress=progress,
                        branch=branch,
                        node=failed_target,
                        reused_frozen_node_ids=[
                            node.node_id
                            for node in plan.nodes
                            if node.is_frozen
                        ],
                    )
                else:
                    dag_attempts.append(
                        self._dag_attempt(
                            question_id=question_id,
                            plan=plan,
                            branch=branch,
                            status="failed",
                            failure_reasons=[
                                "该分支此前已经耗尽局部修复或终验修复；恢复时保留其结果并跳过重复执行。"
                            ],
                        )
                    )
                    self._checkpoint_proof_plan(
                        plan=plan,
                        action="exhausted_branch_reused",
                        message="已失败且数学修复轮次耗尽的分支保持封存，恢复时不重复执行",
                        progress=progress,
                        branch=branch,
                    )
                    continue
            if branch_index > 0 and branch.status in {"", "planned"}:
                branch.status = "standby"
            nodes_ready, infrastructure_error = self._execute_proof_branch(
                plan=plan,
                branch=branch,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )
            if infrastructure_error:
                plan.status = "execution_failed"
                attempt = self._dag_attempt(
                    question_id=question_id,
                    plan=plan,
                    branch=branch,
                    status="execution_failed",
                    failure_reasons=[
                        "模型、搜索、解析或核验服务执行故障；未解释为数学上不可证明。"
                    ],
                )
                dag_attempts.append(attempt)
                return ResearchQuestionOutcome(
                    question_id=question_id,
                    parent_id=parent_id,
                    level=level,
                    question=question,
                    relationship_to_previous=relationship,
                    simplification_reason=simplification_reason,
                    score=score,
                    status="execution_failed",
                    final_answer="",
                    proof=attempt.proof,
                    selected_branch_id=branch.branch_id,
                    methods=attempt.methods,
                    failure_reasons=list(attempt.failure_reasons),
                    difficulties=list(attempt.difficulties),
                    attempts=dag_attempts,
                )
            if not nodes_ready:
                dag_attempts.append(
                    self._dag_attempt(
                        question_id=question_id,
                        plan=plan,
                        branch=branch,
                        status="failed",
                        failure_reasons=[
                            "该分支至少有一个必要节点在两次定向修复后仍未通过。"
                        ],
                    )
                )
                continue

            assembly: Optional[Dict[str, object]] = None
            assembly_failed = False
            for assembly_round in range(3):
                assembly, assembly_infrastructure_error = (
                    self._assemble_proof_branch(
                        plan=plan,
                        branch=branch,
                        question=question,
                        research_instructions=research_instructions,
                        progress=progress,
                    )
                )
                if assembly_infrastructure_error:
                    plan.status = "execution_failed"
                    attempt = self._dag_attempt(
                        question_id=question_id,
                        plan=plan,
                        branch=branch,
                        status="execution_failed",
                        failure_reasons=[
                            "证明组装服务执行故障；未解释为数学失败。"
                        ],
                    )
                    dag_attempts.append(attempt)
                    return ResearchQuestionOutcome(
                        question_id=question_id,
                        parent_id=parent_id,
                        level=level,
                        question=question,
                        relationship_to_previous=relationship,
                        simplification_reason=simplification_reason,
                        score=score,
                        status="execution_failed",
                        final_answer="",
                        proof=attempt.proof,
                        selected_branch_id=branch.branch_id,
                        methods=attempt.methods,
                        failure_reasons=list(attempt.failure_reasons),
                        difficulties=list(attempt.difficulties),
                        attempts=dag_attempts,
                    )
                if (
                    assembly is not None
                    and assembly.get("status") == "assembled"
                    and not assembly.get("new_claims")
                    and not assembly.get("unresolved_node_ids")
                ):
                    break
                claims = [
                    str(item)
                    for item in list(
                        (assembly or {}).get("new_claims") or []
                    )
                    if str(item).strip()
                ]
                if not claims:
                    assembly_failed = True
                    break
                bridge_nodes = self._add_bridge_nodes(
                    plan=plan,
                    branch=branch,
                    claims=claims,
                    progress=progress,
                )
                if not bridge_nodes:
                    assembly_failed = True
                    break
                for bridge in bridge_nodes:
                    bridge_verified, bridge_infra = (
                        self._execute_proof_node(
                            plan=plan,
                            branch=branch,
                            node=bridge,
                            context=context,
                            sources=sources,
                            project_slug=project_slug,
                            research_instructions=research_instructions,
                            memory_context=memory_context,
                            progress=progress,
                        )
                    )
                    if bridge_infra:
                        plan.status = "execution_failed"
                        return ResearchQuestionOutcome(
                            question_id=question_id,
                            parent_id=parent_id,
                            level=level,
                            question=question,
                            relationship_to_previous=relationship,
                            simplification_reason=simplification_reason,
                            score=score,
                            status="execution_failed",
                            final_answer="",
                            proof="",
                            selected_branch_id=branch.branch_id,
                            failure_reasons=[
                                "桥接节点执行发生基础设施故障。"
                            ],
                            attempts=dag_attempts,
                        )
                    if not bridge_verified:
                        assembly_failed = True
                        break
                if assembly_failed:
                    break

            if assembly_failed or assembly is None or assembly.get("status") != "assembled":
                branch.status = "failed"
                dag_attempts.append(
                    self._dag_attempt(
                        question_id=question_id,
                        plan=plan,
                        branch=branch,
                        status="failed",
                        assembly=assembly,
                        failure_reasons=[
                            "冻结节点无法在不引入未经核验结论的条件下组装为完整证明。"
                        ],
                    )
                )
                continue

            final_verification: Dict[str, object] = {}
            final_passed = False
            final_infrastructure_error = False
            effective_claim = str(
                assembly.get("effective_question")
                or self._effective_branch_claim(
                    plan=plan,
                    branch=branch,
                    original_question=question,
                )
            )
            for final_round in range(3):
                proof_text = "%s\n\n%s" % (
                    str(assembly.get("final_answer") or ""),
                    str(assembly.get("proof") or ""),
                )
                final_verification = self._verify(
                    claim=effective_claim,
                    proof=proof_text,
                    context=context,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    progress=progress,
                    stage="proof_final_verification",
                    scope="final",
                )
                final_certificate = self._verification_certificate(
                    target_id=branch.branch_id,
                    target_type="assembly",
                    scope="final",
                    verification=final_verification,
                    interface_hash=str(
                        assembly.get("interface_hash") or ""
                    ),
                    proof_hash=str(assembly.get("proof_hash") or ""),
                    context=context,
                    dependency_hashes={
                        revision.revision_id: revision.interface_hash
                        for node in plan.nodes
                        for revision in [
                            self._latest_node_revision(node)
                        ]
                        if (
                            revision is not None
                            and revision.revision_id
                            in set(
                                str(item)
                                for item in list(
                                    assembly.get(
                                        "node_revision_ids"
                                    )
                                    or []
                                )
                            )
                        )
                    },
                    problem_version=proof_content_hash(
                        effective_claim
                    ),
                    research_instructions=research_instructions,
                )
                plan.final_certificate = final_certificate
                self._checkpoint_proof_plan(
                    plan=plan,
                    action=(
                        "final_verification_passed"
                        if final_certificate.passed
                        else "final_verification_failed"
                    ),
                    message=(
                        "冻结后的最终证明通过唯一一次当前版本的完整三维终验"
                        if final_certificate.passed
                        else "最终终验发现局部问题，正在映射到具体节点修复"
                    ),
                    progress=progress,
                    branch=branch,
                    certificate=asdict(final_certificate),
                    final_round=final_round,
                )
                if final_certificate.status == "error":
                    final_infrastructure_error = True
                    break
                if final_certificate.passed:
                    final_passed = True
                    break
                if final_round >= 2:
                    break
                repair_node = self._map_final_error_to_node(
                    plan=plan,
                    branch=branch,
                    verification=final_verification,
                )
                if repair_node is None:
                    break
                repair_node.is_frozen = False
                repair_node.status = "pending"
                repaired, repair_infrastructure_error = (
                    self._execute_proof_node(
                        plan=plan,
                        branch=branch,
                        node=repair_node,
                        context=context,
                        sources=sources,
                        project_slug=project_slug,
                        research_instructions=research_instructions,
                        memory_context=memory_context,
                        progress=progress,
                        initial_feedback=self._verification_feedback(
                            final_verification
                        ),
                        max_revisions=1,
                    )
                )
                if repair_infrastructure_error:
                    final_infrastructure_error = True
                    break
                if not repaired:
                    break
                descendants_ready, descendants_infrastructure_error = (
                    self._reexecute_invalidated_branch_nodes(
                        plan=plan,
                        branch=branch,
                        context=context,
                        sources=sources,
                        project_slug=project_slug,
                        research_instructions=research_instructions,
                        memory_context=memory_context,
                        progress=progress,
                    )
                )
                if descendants_infrastructure_error:
                    final_infrastructure_error = True
                    break
                if not descendants_ready:
                    break
                assembly, assembly_infrastructure_error = (
                    self._assemble_proof_branch(
                        plan=plan,
                        branch=branch,
                        question=question,
                        research_instructions=research_instructions,
                        progress=progress,
                    )
                )
                if assembly_infrastructure_error:
                    final_infrastructure_error = True
                    break
                if assembly is None or assembly.get("status") != "assembled":
                    break

            if final_infrastructure_error:
                plan.status = "execution_failed"
                attempt = self._dag_attempt(
                    question_id=question_id,
                    plan=plan,
                    branch=branch,
                    status="execution_failed",
                    assembly=assembly,
                    verification=final_verification,
                    failure_reasons=[
                        "最终核验服务执行故障；未解释为数学失败。"
                    ],
                )
                dag_attempts.append(attempt)
                return ResearchQuestionOutcome(
                    question_id=question_id,
                    parent_id=parent_id,
                    level=level,
                    question=question,
                    relationship_to_previous=relationship,
                    simplification_reason=simplification_reason,
                    score=score,
                    status="execution_failed",
                    final_answer=attempt.final_answer,
                    proof=attempt.proof,
                    selected_branch_id=branch.branch_id,
                    methods=attempt.methods,
                    verification=final_verification,
                    failure_reasons=attempt.failure_reasons,
                    difficulties=attempt.difficulties,
                    attempts=dag_attempts,
                )
            if final_passed:
                branch.status = "verified"
                branch.selected = True
                branch.completed_at = utc_now()
                plan.status = "verified"
                plan.selected_branch_id = branch.branch_id
                plan.active_branch_id = ""
                plan.active_node_id = ""
                attempt = self._dag_attempt(
                    question_id=question_id,
                    plan=plan,
                    branch=branch,
                    status="verified",
                    assembly=assembly,
                    verification=final_verification,
                    selected=True,
                )
                dag_attempts.append(attempt)
                self._checkpoint_proof_plan(
                    plan=plan,
                    action="plan_completed",
                    message=(
                        "主证明分支已经闭合，备用分支保持未执行"
                        if branch.role == "primary"
                        else "已激活的备用分支完成闭合并被选为最终证明"
                    ),
                    progress=progress,
                    branch=branch,
                    selected_branch_id=branch.branch_id,
                )
                return ResearchQuestionOutcome(
                    question_id=question_id,
                    parent_id=parent_id,
                    level=level,
                    question=question,
                    relationship_to_previous=relationship,
                    simplification_reason=simplification_reason,
                    score=score,
                    status="verified",
                    final_answer=attempt.final_answer,
                    proof=attempt.proof,
                    selected_branch_id=branch.branch_id,
                    methods=attempt.methods,
                    verification=final_verification,
                    failure_reasons=[],
                    difficulties=attempt.difficulties,
                    attempts=dag_attempts,
                )

            branch.status = "failed"
            branch.completed_at = utc_now()
            dag_attempts.append(
                self._dag_attempt(
                    question_id=question_id,
                    plan=plan,
                    branch=branch,
                    status="verification_failed",
                    assembly=assembly,
                    verification=final_verification,
                    failure_reasons=[
                        self._verification_feedback(final_verification)
                        or "最终完整三维核验未通过。"
                    ],
                )
            )

        plan.status = "dag_failed"
        plan.active_branch_id = ""
        plan.active_node_id = ""
        plan.legacy_fallback = {
            "activated": True,
            "reason": "all_dag_branches_failed",
            "activated_at": utc_now(),
        }
        self._bump_execution_stat("legacy_fallback_count")
        self._checkpoint_proof_plan(
            plan=plan,
            action="legacy_fallback_activated",
            message="主分支和备用分支的数学路线均未闭合，开始旧多分支执行器最终兜底",
            progress=progress,
        )
        legacy = self._attempt_question_with_stage_agent(
            question_id=question_id,
            parent_id=parent_id,
            level=level,
            question=question,
            relationship=relationship,
            simplification_reason=simplification_reason,
            score=score,
            context=context,
            sources=sources,
            project_slug=project_slug,
            research_instructions=research_instructions,
            memory_context=memory_context,
            progress=progress,
        )
        legacy.attempts = [*dag_attempts, *legacy.attempts]
        plan.legacy_fallback.update(
            {
                "completed": True,
                "status": legacy.status,
                "selected_branch_id": legacy.selected_branch_id,
                "completed_at": utc_now(),
            }
        )
        plan.status = (
            "legacy_verified"
            if legacy.status == "verified"
            else "legacy_failed"
        )
        self._checkpoint_proof_plan(
            plan=plan,
            action="legacy_fallback_completed",
            message="旧多分支证明链兜底已经完成",
            progress=progress,
            legacy_status=legacy.status,
        )
        return legacy

    def _latest_reusable_route_exploration(
        self,
        question_id: str,
    ) -> Optional[RouteExploration]:
        """Return a completed route decision that belongs to this question."""

        run = self._active_run
        if run is None:
            return None
        return next(
            (
                exploration
                for exploration in reversed(list(run.route_explorations))
                if exploration.question_id == str(question_id)
                and exploration.status == "completed"
                and bool(exploration.selected_route_id)
                and exploration.selected_route is not None
            ),
            None,
        )

    def _attempt_question_with_stage_agent(
        self,
        *,
        question_id: str,
        parent_id: str,
        level: int,
        question: str,
        relationship: str,
        simplification_reason: str,
        score: QuestionScore,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback],
    ) -> ResearchQuestionOutcome:
        """Pursue, verify, and preserve independent controlled proof branches."""

        def forward_progress(event: Dict[str, object]) -> None:
            if progress is not None:
                progress(dict(event))

        proof_result = self.stage_agent.run_proof(
            question=question,
            context=context,
            sources=sources,
            score=asdict(score),
            research_instructions=self._effective_research_instructions(
                research_instructions,
                consume_pending=False,
            ),
            memory_context=memory_context,
            runtime=self._stage_runtime(project_slug),
            progress=forward_progress,
            max_branches=3,
        )
        self._record_agent_trace(proof_result.trace)

        attempts: List[ProofAttempt] = []
        for index, branch in enumerate(proof_result.branches, start=1):
            payload = dict(branch.attempt or {})
            branch_status = str(payload.get("status") or "failed")
            verification: Dict[str, object] = {}
            if branch_status in {"solved", "verified"}:
                verification = self._verify(
                    claim=question,
                    proof="%s\n\n%s"
                    % (
                        str(payload.get("final_answer") or ""),
                        str(payload.get("proof") or ""),
                    ),
                    context=context,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    progress=progress,
                    stage="proof_verification",
                )
                if self._verification_is_execution_error(verification):
                    branch_status = "execution_failed"
                else:
                    branch_status = (
                        "verified"
                        if verification.get("passed")
                        else "verification_failed"
                    )

            failure_reasons = [
                str(item) for item in list(payload.get("failure_reasons") or [])
            ]
            verification_feedback = self._verification_feedback(verification)
            if (
                verification_feedback
                and not verification.get("passed")
                and not self._verification_is_execution_error(
                    verification
                )
            ):
                failure_reasons.append(verification_feedback)

            branch_trace = self._safe_trace_value(branch.trace)
            if not isinstance(branch_trace, dict):
                branch_trace = {}
            attempts.append(
                ProofAttempt(
                    attempt_id="%s-%s-attempt-%d"
                    % (
                        question_id,
                        str(branch.branch_id or "branch"),
                        index,
                    ),
                    status=branch_status,
                    final_answer=str(payload.get("final_answer") or ""),
                    proof=str(payload.get("proof") or ""),
                    methods=[
                        str(item) for item in list(payload.get("methods") or [])
                    ],
                    key_lemmas=[
                        str(item)
                        for item in list(payload.get("key_lemmas") or [])
                    ],
                    verification=verification,
                    failure_reasons=failure_reasons,
                    difficulties=[
                        str(item)
                        for item in list(payload.get("difficulties") or [])
                    ],
                    branch_id=str(branch.branch_id or "branch-%d" % index),
                    branch_title=str(branch.title or ""),
                    branch_approach=str(branch.approach or ""),
                    branch_rationale=str(branch.rationale or ""),
                    source_refs=self._source_refs_from_trace(branch_trace),
                    agent_trace=branch_trace,
                )
            )
            if self.session_store is not None and self._session_id:
                try:
                    self.session_store.append_turn_event(
                        self._session_id,
                        {
                            "event_type": "structured_research_proof_branch",
                            "question_id": question_id,
                            "branch_id": attempts[-1].branch_id,
                            "branch_title": attempts[-1].branch_title,
                            "status": attempts[-1].status,
                            "verification_passed": bool(
                                attempts[-1].verification.get("passed")
                            ),
                            "created_at": utc_now(),
                        },
                    )
                except Exception:
                    pass

        if not attempts:
            attempts.append(
                ProofAttempt(
                    attempt_id="%s-empty-attempt" % question_id,
                    status="failed",
                    final_answer="",
                    proof="",
                    failure_reasons=[
                        "The controlled proof stage returned no proof branches."
                    ],
                )
            )

        preferred_branch_id = str(proof_result.selected_branch_id or "")
        verified_attempts = [
            attempt for attempt in attempts if attempt.status == "verified"
        ]
        if verified_attempts:
            chosen = next(
                (
                    attempt
                    for attempt in verified_attempts
                    if attempt.branch_id == preferred_branch_id
                ),
                None,
            )
            if chosen is None:
                chosen = max(
                    verified_attempts,
                    key=lambda attempt: (
                        len(attempt.key_lemmas),
                        len(attempt.proof),
                        -len(attempt.failure_reasons),
                    ),
                )
        else:
            execution_failed_attempts = [
                attempt
                for attempt in attempts
                if attempt.status == "execution_failed"
            ]
            if execution_failed_attempts:
                # Without a verified proof, any unfinished infrastructure
                # branch means the mathematical routes were not all exhausted.
                # Preserve that failure instead of letting a preferred
                # verification-failed branch trigger problem simplification.
                chosen = next(
                    (
                        attempt
                        for attempt in execution_failed_attempts
                        if attempt.branch_id == preferred_branch_id
                    ),
                    execution_failed_attempts[0],
                )
            else:
                chosen = next(
                    (
                        attempt
                        for attempt in attempts
                        if attempt.branch_id == preferred_branch_id
                    ),
                    None,
                )
            if chosen is None:
                status_rank = {
                    "verification_failed": 3,
                    "partial": 2,
                    "failed": 1,
                }
                chosen = max(
                    attempts,
                    key=lambda attempt: (
                        status_rank.get(attempt.status, 0),
                        len(attempt.key_lemmas),
                        len(attempt.proof),
                        -len(attempt.failure_reasons),
                    ),
                )
        chosen.selected = True

        return ResearchQuestionOutcome(
            question_id=question_id,
            parent_id=parent_id,
            level=level,
            question=question,
            relationship_to_previous=relationship,
            simplification_reason=simplification_reason,
            score=score,
            status=chosen.status,
            final_answer=chosen.final_answer,
            proof=chosen.proof,
            selected_branch_id=chosen.branch_id,
            methods=list(chosen.methods),
            verification=dict(chosen.verification),
            failure_reasons=list(chosen.failure_reasons),
            difficulties=list(chosen.difficulties),
            attempts=attempts,
        )

    def _attempt_question(
        self,
        *,
        question_id: str,
        parent_id: str,
        level: int,
        question: str,
        relationship: str,
        simplification_reason: str,
        score: QuestionScore,
        context: str,
        sources: Sequence[EvidenceSource],
        project_slug: str,
        research_instructions: str,
        memory_context: str,
        progress: Optional[ProgressCallback] = None,
    ) -> ResearchQuestionOutcome:
        if self.stage_agent is not None:
            if (
                self._proof_execution_mode()
                == "dag_v1_with_legacy_fallback"
                and bool(
                    getattr(
                        self.stage_agent,
                        "supports_proof_graph_v1",
                        False,
                    )
                )
            ):
                return self._attempt_question_with_dag(
                    question_id=question_id,
                    parent_id=parent_id,
                    level=level,
                    question=question,
                    relationship=relationship,
                    simplification_reason=simplification_reason,
                    score=score,
                    context=context,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                    progress=progress,
                )
            return self._attempt_question_with_stage_agent(
                question_id=question_id,
                parent_id=parent_id,
                level=level,
                question=question,
                relationship=relationship,
                simplification_reason=simplification_reason,
                score=score,
                context=context,
                sources=sources,
                project_slug=project_slug,
                research_instructions=research_instructions,
                memory_context=memory_context,
                progress=progress,
            )

        raw_attempts: List[Dict[str, object]] = []
        attempt = self._structured(
            "andy_research_proof_attempt",
            PROOF_ATTEMPT_SCHEMA,
            proof_attempt_prompt(
                question=question,
                original_context=context,
                sources=sources,
                score=asdict(score),
                research_instructions=research_instructions,
                memory_context=memory_context,
            ),
        )
        verification: Dict[str, object] = {}
        status = str(attempt.get("status") or "failed")
        if status == "solved":
            verification = self._verify(
                claim=question,
                proof="%s\n\n%s" % (attempt.get("final_answer", ""), attempt.get("proof", "")),
                context=context,
                project_slug=project_slug,
                research_instructions=research_instructions,
                progress=progress,
                stage="proof_verification",
            )
            if self._verification_is_execution_error(verification):
                status = "execution_failed"
            elif verification.get("passed"):
                status = "verified"
            else:
                status = "verification_failed"
        raw_attempts.append({**attempt, "status": status, "verification": verification})

        # A claimed proof that fails verification gets one focused repair before
        # Andy gives up on the current question and moves to a simpler child.
        if status == "verification_failed":
            repair_feedback = self._verification_feedback(verification)
            repaired = self._structured(
                "andy_research_proof_repair",
                PROOF_ATTEMPT_SCHEMA,
                proof_attempt_prompt(
                    question=question,
                    original_context=context,
                    sources=sources,
                    score=asdict(score),
                    feedback=repair_feedback,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                ),
            )
            repaired_verification: Dict[str, object] = {}
            repaired_status = str(repaired.get("status") or "failed")
            if repaired_status == "solved":
                repaired_verification = self._verify(
                    claim=question,
                    proof="%s\n\n%s" % (repaired.get("final_answer", ""), repaired.get("proof", "")),
                    context=context,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    progress=progress,
                    stage="proof_verification",
                )
                if self._verification_is_execution_error(
                    repaired_verification
                ):
                    repaired_status = "execution_failed"
                else:
                    repaired_status = (
                        "verified"
                        if repaired_verification.get("passed")
                        else "verification_failed"
                    )
            raw_attempts.append(
                {**repaired, "status": repaired_status, "verification": repaired_verification}
            )
            attempt = repaired
            verification = repaired_verification
            status = repaired_status

        attempts: List[ProofAttempt] = []
        for index, payload in enumerate(raw_attempts, start=1):
            attempt_verification = dict(payload.get("verification") or {})
            attempt_failures = [str(item) for item in payload.get("failure_reasons", [])]
            feedback = self._verification_feedback(attempt_verification)
            if (
                feedback
                and not attempt_verification.get("passed")
                and not self._verification_is_execution_error(
                    attempt_verification
                )
            ):
                attempt_failures.append(feedback)
            attempts.append(
                ProofAttempt(
                    attempt_id="%s-attempt-%d" % (question_id, index),
                    status=str(payload.get("status") or "failed"),
                    final_answer=str(payload.get("final_answer") or ""),
                    proof=str(payload.get("proof") or ""),
                    methods=[str(item) for item in payload.get("methods", [])],
                    key_lemmas=[str(item) for item in payload.get("key_lemmas", [])],
                    verification=attempt_verification,
                    failure_reasons=attempt_failures,
                    difficulties=[str(item) for item in payload.get("difficulties", [])],
                )
            )

        failure_reasons = list(attempts[-1].failure_reasons)
        difficulties = list(attempts[-1].difficulties)
        attempts[-1].selected = True
        return ResearchQuestionOutcome(
            question_id=question_id,
            parent_id=parent_id,
            level=level,
            question=question,
            relationship_to_previous=relationship,
            simplification_reason=simplification_reason,
            score=score,
            status=status,
            final_answer=str(attempt.get("final_answer") or ""),
            proof=str(attempt.get("proof") or ""),
            selected_branch_id=attempts[-1].branch_id,
            methods=[str(item) for item in attempt.get("methods", [])],
            verification=verification,
            failure_reasons=failure_reasons,
            difficulties=difficulties,
            attempts=attempts,
        )

    @staticmethod
    def _source_identity(source: EvidenceSource) -> str:
        return str(
            source.source_id
            or source.url
            or "%s|%s|%s"
            % (source.title, source.source_type, source.snippet[:200])
        ).strip()

    def _sync_run_sources(self, run: ResearchRun) -> None:
        """Copy every successfully collected source into the durable run.

        Tool calls append to ``_current_sources`` during a retry.  The list is
        intentionally detached from the dataclass while a stage is running,
        so it must be reconciled before every checkpoint write.
        """

        merged: List[EvidenceSource] = []
        seen = set()
        for source in [
            *list(run.sources or []),
            *list(self._pending_sources or []),
            *list(self._current_sources or []),
        ]:
            if not isinstance(source, EvidenceSource):
                continue
            identity = self._source_identity(source)
            if not identity or identity in seen:
                continue
            seen.add(identity)
            merged.append(source)
        # Mutate existing lists rather than rebinding them.  Normal runs keep
        # a local ``sources`` reference that is later passed into candidate
        # prompts; rebinding here would make newly analyzed papers invisible
        # to that later stage.
        run.sources[:] = merged
        if self._current_sources is not None and self._current_sources is not run.sources:
            self._current_sources[:] = merged
        if self._pending_sources is not run.sources:
            self._pending_sources[:] = merged

    @staticmethod
    def _upsert_candidate_draft(
        run: ResearchRun,
        candidate: Dict[str, object],
        *,
        revision: int,
    ) -> Dict[str, object]:
        """Persist one candidate revision without erasing earlier drafts."""

        draft = dict(candidate or {})
        draft["revision"] = max(0, int(revision))
        draft.setdefault("created_at", utc_now())
        identity = (
            str(draft.get("candidate_id") or ""),
            int(draft.get("revision", 0) or 0),
        )
        for index, existing in enumerate(list(run.candidate_drafts or [])):
            if not isinstance(existing, dict):
                continue
            existing_identity = (
                str(existing.get("candidate_id") or ""),
                int(existing.get("revision", index) or 0),
            )
            if existing_identity == identity:
                preserved_created_at = str(existing.get("created_at") or "")
                if preserved_created_at:
                    draft["created_at"] = preserved_created_at
                run.candidate_drafts[index] = draft
                return draft
        run.candidate_drafts.append(draft)
        return draft

    def _checkpoint_score_rejection(
        self,
        run: ResearchRun,
        *,
        candidate: Dict[str, object],
        score: QuestionScore,
    ) -> None:
        """Record an honest no-accepted-candidate outcome and keep it retryable."""

        run.retry_checkpoint = {
            "stage": "question_refinement",
            "outcome_status": "score_rejected",
            "candidate_id": score.candidate_id,
            "candidate_revision": max(0, int(score.revision or 0)),
            "question": score.question or str(candidate.get("question") or ""),
            "failure_reasons": list(score.gate_failures),
            "required_refinements": list(score.required_refinements),
            "updated_at": utc_now(),
        }
        run.status = "failed"
        run.current_stage = "question_scoring"
        run.completed_at = utc_now()
        diagnostic = (
            "新问题草稿尚未通过评分门槛；已保留原题结果、草稿版本和评分理由，"
            "可从问题精炼阶段继续。"
        )
        if diagnostic not in run.errors:
            run.errors.append(diagnostic)
        self._persist(run)

    def _release_failed_checkpoint(self, run: ResearchRun) -> ResearchRun:
        """Release runtime handles without converting a failed run to completed."""

        run.search_status = self._search_status
        run.search_queries = list(self._search_queries)
        self._sync_execution_stats()
        self._persist(run)
        self._fail_session(run.current_stage, ResearchPipelineError("checkpoint"))
        self._active_run = None
        self._current_sources = None
        self._session_id = ""
        self._current_project_slug = ""
        self._progress_callback = None
        return run

    def _checkpoint_answer_extraction_failure(
        self,
        *,
        run_id: str,
        created_at: str,
        item: ResearchInput,
        analysis: Dict[str, object],
        extraction: Dict[str, object],
        document: ExtractedDocument,
        project_slug: str,
        proof_strategy: str,
        max_simplifications: int,
        progress: Optional[ProgressCallback],
        prior_run: Optional[ResearchRun] = None,
    ) -> ResearchRun:
        """Persist a resumable document-processing failure before verification."""

        status_value = extraction.get("status")
        status = (
            status_value
            if isinstance(status_value, AnswerExtractionStatus)
            else AnswerExtractionStatus.from_dict(status_value)
        )
        raw_answer = str(extraction.get("source_answer_raw") or "")
        answer_zh = str(extraction.get("answer_zh") or "")
        previous_attempts = (
            list(prior_run.initial.attempts)
            if prior_run is not None
            else []
        )
        attempt = InitialAnswerAttempt(
            attempt_id="initial-pdf-extraction-%d" % (len(previous_attempts) + 1),
            origin="pdf_source",
            answer=answer_zh,
            proof=answer_zh,
            source_answer_raw=raw_answer,
            created_at=utc_now(),
            source_page_ranges=list(status.page_ranges),
            source_anchors=dict(status.anchors),
            extraction_complete=False,
            extraction_failure_reason=status.failure_reason,
            translation_performed=status.translation_performed,
        )
        previous_attempts.append(attempt)
        initial = InitialAnswerResult(
            problem=str(analysis.get("problem") or item.problem or "").strip(),
            answer_origin="pdf_source",
            answer=answer_zh,
            proof=answer_zh,
            source_answer_raw=raw_answer,
            answer_zh=answer_zh,
            source_page_ranges=list(status.page_ranges),
            source_anchors=dict(status.anchors),
            extraction_complete=False,
            extraction_failure_reason=status.failure_reason,
            translation_performed=status.translation_performed,
            answer_extraction=status,
            attempts=previous_attempts,
            active_attempt_id=attempt.attempt_id,
        )
        domain, keywords = derive_problem_metadata(
            initial.problem,
            declared_domain=str(analysis.get("domain") or ""),
            declared_keywords=self._string_items(analysis.get("keywords")),
        )
        run = ResearchRun(
            run_id=run_id,
            project_slug=project_slug,
            created_at=created_at,
            source_name=item.source_name,
            source_summary=str(analysis.get("source_summary") or ""),
            domain=domain,
            research_instructions=item.research_instructions,
            initial=initial,
            sources=[],
            candidate_scores=[],
            research_questions=[],
            source_document=document.to_dict(),
            question_direction_prompt=item.question_direction_prompt,
            target_question_difficulty=item.target_question_difficulty,
            proof_strategy=proof_strategy,
            effective_proof_strategy=self._effective_proof_strategy,
            override_reason=self._proof_strategy_override_reason,
            keywords=keywords,
            session_id=self._session_id,
            agent_traces=list(self._pending_agent_traces),
            status="failed",
            current_stage="answer_extraction",
            completed_at=utc_now(),
            errors=[
                status.failure_reason
                or "PDF 答案提取不完整；尚未进入数学核验。"
            ],
            execution_stats=dict(self._execution_stats),
            max_simplifications=max_simplifications,
            retry_checkpoint={
                "stage": "answer_extraction",
                "input_analysis": dict(analysis),
                "extraction_status": asdict(status),
                "updated_at": utc_now(),
            },
        )
        self._active_run = run
        self._persist(run)
        self._emit(
            progress,
            "answer_extraction",
            "failed",
            "PDF 中检测到已有答案，但尚未能确认提取完整；任务已保存，可从本阶段继续。",
            extraction_status=asdict(status),
            retry_from_stage="answer_extraction",
        )
        return self._release_failed_checkpoint(run)

    def _persist(self, run: ResearchRun) -> ResearchRun:
        ensure_project_layout(self.paths, run.project_slug)
        project_dir = self.paths.project_dir(run.project_slug)
        report_dir = project_dir / "reports"
        record_dir = project_dir / "research_runs"
        report_dir.mkdir(parents=True, exist_ok=True)
        record_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / ("%s-andy-research-report.md" % run.run_id)
        record_path = record_dir / ("%s.json" % run.run_id)
        run.report_path = str(report_path)
        run.record_path = str(record_path)
        self._sync_run_sources(run)
        atomic_write(report_path, render_research_report(run))
        payload = run.to_dict()
        # The Web manager owns the public SSE timeline.  ResearchRun.from_dict
        # deliberately ignores that projection, so a pipeline checkpoint must
        # merge it from disk instead of silently deleting it.
        if record_path.is_file():
            try:
                previous = json.loads(record_path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError):
                previous = {}
            if isinstance(previous, dict) and isinstance(
                previous.get("public_trace_events"), list
            ):
                payload["public_trace_events"] = list(
                    previous.get("public_trace_events") or []
                )
        write_json(record_path, payload)
        return run

    def run(
        self,
        item: ResearchInput,
        *,
        progress: Optional[ProgressCallback] = None,
        score_review: Optional[ScoreReviewCallback] = None,
        _resume_checkpoint: Optional[ResearchRun] = None,
    ) -> ResearchRun:
        """Execute the complete Andy research product contract."""
        source_document = document_from_payload(
            item.source_document,
            fallback_text=item.source_text,
            filename=item.source_name or "upload",
        )
        if not item.source_text and source_document.text:
            item.source_text = source_document.text
        if not item.source_document and source_document.text:
            item.source_document = source_document.to_dict()
        if not item.problem.strip() and not item.source_text.strip():
            raise ValueError("Provide a mathematical problem or a source document.")
        reference_documents = list(item.reference_documents or [])
        if len(reference_documents) > MAX_REFERENCE_DOCUMENTS:
            raise ValueError("At most 8 reference papers may be analyzed in one run.")
        reference_ids = [
            str(document.source_id or "").strip()
            for document in reference_documents
        ]
        if any(not source_id for source_id in reference_ids):
            raise ValueError("Every reference paper requires a stable source_id.")
        if len(reference_ids) != len(set(reference_ids)):
            raise ValueError("Reference paper source_id values must be unique.")
        if any(
            max(0, int(document.size_bytes or 0)) > MAX_DOCUMENT_BYTES
            for document in reference_documents
        ):
            raise ValueError("Each reference paper must not exceed 25 MiB.")
        if sum(
            max(0, int(document.size_bytes or 0))
            for document in reference_documents
        ) > MAX_UPLOAD_TOTAL_BYTES:
            raise ValueError("Reference papers must not exceed 64 MiB in total.")
        project_slug = slugify(item.project_slug or "general") or "general"
        max_simplifications = max(0, min(5, int(item.max_simplifications or 0)))
        proof_strategy = normalize_proof_strategy(item.proof_strategy)
        item.proof_strategy = proof_strategy
        self._proof_strategy = proof_strategy
        (
            self._effective_proof_strategy,
            self._proof_strategy_override_reason,
        ) = self._resolve_effective_proof_strategy(proof_strategy)
        research_instructions = str(item.research_instructions or "").strip()
        if len(research_instructions) > 20_000:
            raise ValueError("Research instructions must not exceed 20,000 characters.")
        item.research_instructions = research_instructions
        question_direction_prompt = str(
            item.question_direction_prompt or ""
        ).strip()
        if len(question_direction_prompt) > 20_000:
            raise ValueError(
                "Question direction prompt must not exceed 20,000 characters."
            )
        target_question_difficulty = normalize_target_question_difficulty(
            item.target_question_difficulty
        )
        item.question_direction_prompt = question_direction_prompt
        item.target_question_difficulty = target_question_difficulty
        self._base_research_instructions = research_instructions
        self._external_search_forbidden = (
            self._researcher_forbids_external_search(research_instructions)
        )
        self._live_guidance_history = []
        ensure_project_layout(self.paths, project_slug)
        generated_run_id = utc_now().replace("-", "").replace(":", "").replace("T", "-").replace("Z", "") + "-" + uuid.uuid4().hex[:6]
        run_id = (
            str(_resume_checkpoint.run_id)
            if _resume_checkpoint is not None
            else generated_run_id
        )
        run_created_at = (
            str(_resume_checkpoint.created_at or utc_now())
            if _resume_checkpoint is not None
            else utc_now()
        )
        run_started_monotonic = time.monotonic()
        self._active_run = None
        self._current_project_slug = project_slug
        self._pending_agent_traces = []
        self._pending_sources = []
        self._current_sources = None
        self._search_queries = []
        self._progress_callback = progress
        self._execution_cache = RunExecutionCache(run_id)
        self._execution_stats = {
            "schema_version": "andy-execution-stats-v1",
            "started_at": utc_now(),
            "model_calls_estimated": 0,
            "verification_requests": 0,
            "verification_executions": 0,
            "search_requests": 0,
            "search_executions": 0,
            "proof_branches_activated": 0,
            "proof_nodes_started": 0,
            "proof_nodes_verified": 0,
            "legacy_fallback_count": 0,
            "route_exploration_requests": 0,
            "route_exploration_executions": 0,
            "route_exploration_routes_generated": 0,
            "route_exploration_failures": 0,
            "requested_proof_strategy": proof_strategy,
            "effective_proof_strategy": self._effective_proof_strategy,
            "proof_strategy_overridden": bool(
                self._proof_strategy_override_reason
            ),
            "external_search_policy": (
                "forbidden_by_researcher"
                if self._external_search_forbidden
                else "on_demand"
            ),
        }
        self._sync_execution_stats()
        if self.stage_agent is not None and progress is not None:
            self.stage_agent.trace_callback = self._forward_stage_trace
        self._search_status = (
            "not_needed"
            if self.stage_agent is not None or self._external_search_forbidden
            else ("not_configured" if self.retriever is None else "not_needed")
        )
        self._session_id = self._start_session(
            item,
            project_slug=project_slug,
            run_id=run_id,
        )

        self._emit(
            progress,
            "input",
            "running",
            "正在识别问题与答案",
            proof_strategy=proof_strategy,
            effective_proof_strategy=self._effective_proof_strategy,
            override_reason=self._proof_strategy_override_reason,
        )
        resumed_analysis = (
            dict(_resume_checkpoint.retry_checkpoint or {}).get("input_analysis")
            if _resume_checkpoint is not None
            else None
        )
        analysis = (
            dict(resumed_analysis)
            if isinstance(resumed_analysis, dict) and resumed_analysis.get("problem")
            else self._analyze_input(item)
        )
        problem = str(analysis.get("problem") or item.problem).strip()
        explicit_answer = str(item.provided_answer or "").strip()
        answer_extraction = AnswerExtractionStatus()
        extracted_answer_raw = ""
        extracted_answer_zh = ""
        extracted_page_ranges: List[Dict[str, object]] = []
        extracted_anchors: Dict[str, str] = {}
        if explicit_answer:
            provided_answer = explicit_answer
        elif item.source_text.strip():
            extraction = self._extract_supplied_answer(
                document=source_document,
                problem=problem,
                progress=progress,
            )
            extraction_status = extraction.get("status")
            answer_extraction = (
                extraction_status
                if isinstance(extraction_status, AnswerExtractionStatus)
                else AnswerExtractionStatus.from_dict(extraction_status)
            )
            if extraction.get("present") and not answer_extraction.complete:
                return self._checkpoint_answer_extraction_failure(
                    run_id=run_id,
                    created_at=run_created_at,
                    item=item,
                    analysis=analysis,
                    extraction=extraction,
                    document=source_document,
                    project_slug=project_slug,
                    proof_strategy=proof_strategy,
                    max_simplifications=max_simplifications,
                    progress=progress,
                    prior_run=_resume_checkpoint,
                )
            extracted_answer_raw = str(
                extraction.get("source_answer_raw") or ""
            ).strip()
            extracted_answer_zh = str(extraction.get("answer_zh") or "").strip()
            extracted_page_ranges = [
                dict(value)
                for value in list(extraction.get("page_ranges") or [])
                if isinstance(value, dict)
            ]
            extracted_anchors = dict(answer_extraction.anchors)
            provided_answer = (
                extracted_answer_zh
                if extraction.get("present") and answer_extraction.complete
                else ""
            )
        else:
            provided_answer = ""
        source_summary = str(analysis.get("source_summary") or "").strip()
        complexity_profile = classify_problem_complexity(
            problem=problem,
            source_text=item.source_text,
            provided_answer=provided_answer,
            reference_document_count=len(reference_documents),
            research_instructions=research_instructions,
        )
        complexity_profile.update(
            {
                "light_path_used": False,
                "light_path_passed": False,
                "escalated_to_standard": False,
            }
        )
        self._emit(
            progress,
            "input",
            "completed",
            "已识别原问题",
            problem=problem,
            domain=str(analysis.get("domain") or ""),
            keywords=self._string_items(analysis.get("keywords")),
        )
        self._emit(
            progress,
            "complexity_routing",
            "completed",
            "已完成可解释的原问题复杂度路由",
            complexity_profile=dict(complexity_profile),
        )

        memory_context = ResearchMemoryContext()
        self._emit(progress, "memory", "running", "正在检索研究者偏好与相似研究记录")
        try:
            memory_context = self.memory.load(
                query="\n".join(
                    value
                    for value in (problem, research_instructions, source_summary)
                    if value
                ),
                project_slug=project_slug,
            )
            # Save a durable preference only after this run's retrieval so the
            # current original-problem prompt cannot echo into question design.
            self.memory.remember_researcher_preference(research_instructions)
        except Exception:
            memory_context = ResearchMemoryContext()
        self._emit(
            progress,
            "memory",
            "completed",
            "长期记忆检索完成",
            preference_count=len(memory_context.preference_titles),
            project_memory_count=len(memory_context.project_record_titles),
        )

        self._emit(progress, "literature", "running", "正在查阅可用资料")
        if self.stage_agent is None:
            if (
                complexity_profile.get("light_path_eligible")
                or self._external_search_forbidden
            ):
                sources = []
                self._search_status = "not_needed"
            else:
                sources = self._retrieve(problem)
                if self.retriever is not None:
                    self._search_queries.append(problem)
                    self._search_status = "used" if sources else "failed"
        else:
            # Controlled research stages decide when web search is useful.
            # Evidence already gathered by an earlier stage is preserved here.
            sources = self._pending_sources
        self._current_sources = sources
        if item.source_text.strip():
            sources.insert(
                0,
                EvidenceSource(
                    source_id="main-document",
                    title=item.source_name or "用户提供的材料",
                    snippet=source_summary or "用户上传的论文或问题材料",
                    source_type="user_document",
                ),
            )
        self._emit(
            progress,
            "literature",
            "completed",
            "资料检索完成",
            source_count=len(sources),
            sources=[asdict(source) for source in sources],
        )

        if provided_answer:
            answer_origin = "provided" if explicit_answer else "pdf_source"
            proof_for_verification = extracted_answer_raw or provided_answer
            self._emit(
                progress,
                "initial_verification",
                "running",
                (
                    "正在核验用户手工提供的答案"
                    if explicit_answer
                    else "正在依据 PDF 原文核验已完整提取的论文答案"
                ),
            )
            initial_verification = self._verify(
                claim=problem,
                proof=proof_for_verification,
                context=item.source_text,
                project_slug=project_slug,
                research_instructions=(
                    self._initial_stage_research_instructions(
                        research_instructions
                    )
                ),
                progress=progress,
                stage="initial_verification",
            )
            initial_attempt = InitialAnswerAttempt(
                attempt_id=(
                    "initial-user-provided-1"
                    if explicit_answer
                    else "initial-pdf-source-1"
                ),
                origin=answer_origin,
                answer=provided_answer,
                proof=provided_answer,
                source_answer_raw=extracted_answer_raw,
                verification=initial_verification,
                created_at=utc_now(),
                source_page_ranges=list(extracted_page_ranges),
                source_anchors=dict(extracted_anchors),
                extraction_complete=(
                    True if explicit_answer else answer_extraction.complete
                ),
                translation_performed=answer_extraction.translation_performed,
            )
            initial = InitialAnswerResult(
                problem=problem,
                answer_origin=answer_origin,
                answer=provided_answer,
                proof=provided_answer,
                verification=initial_verification,
                source_answer_raw=extracted_answer_raw,
                answer_zh=extracted_answer_zh,
                source_page_ranges=list(extracted_page_ranges),
                source_anchors=dict(extracted_anchors),
                extraction_complete=(
                    True if explicit_answer else answer_extraction.complete
                ),
                translation_performed=answer_extraction.translation_performed,
                answer_extraction=answer_extraction,
                attempts=(
                    list(_resume_checkpoint.initial.attempts)
                    if _resume_checkpoint is not None
                    else []
                )
                + [initial_attempt],
                active_attempt_id=initial_attempt.attempt_id,
            )
            self._emit(
                progress,
                "initial_verification",
                "running",
                "用户所给答案的独立核验已返回",
                reasoning_kind="verification_result",
                reasoning_title="用户所给答案的独立核验",
                reasoning_steps=self._public_verification_steps(
                    initial.verification
                ),
                reasoning_conclusion=(
                    "用户所给答案通过独立核验。"
                    if initial.verification.get("passed")
                    else "用户所给答案未通过独立核验，将尝试生成修正答案。"
                ),
                passed=bool(initial.verification.get("passed")),
            )
            if (
                not initial.verification.get("passed")
                and not self._verification_is_execution_error(
                    initial.verification
                )
            ):
                self._emit(
                    progress,
                    "initial_correction",
                    "running",
                    "所给答案未通过核验，Andy 正在尝试给出可核验的修正",
                )
                correction = self._solve_initial(
                    problem=problem,
                    source_text=item.source_text,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    memory_context=memory_context.text,
                    progress=progress,
                )
                correction_attempt = correction.active_attempt
                if correction_attempt is not None:
                    initial.corrected_answer = correction_attempt.answer
                    initial.corrected_proof = correction_attempt.proof
                    initial.correction_verification = dict(
                        correction_attempt.verification
                    )
                    initial.attempts.extend(correction.attempts)
                    initial.active_attempt_id = correction_attempt.attempt_id
        else:
            self._emit(progress, "initial_solution", "running", "正在求解原问题")
            if complexity_profile.get("light_path_eligible"):
                complexity_profile["light_path_used"] = True
                light_initial = self._solve_initial_light(
                    problem=problem,
                    source_text=item.source_text,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    memory_context=memory_context.text,
                    progress=progress,
                )
                complexity_profile["light_path_passed"] = bool(
                    light_initial.passed
                )
                if light_initial.passed:
                    initial = light_initial
                else:
                    complexity_profile["escalated_to_standard"] = True
                    self._bump_execution_stat(
                        "initial_light_escalations"
                    )
                    self._emit(
                        progress,
                        "initial_solution",
                        "running",
                        "轻量路径未形成通过证书，已自动升级到标准原题求解",
                        execution_path="standard_after_light",
                    )
                    initial = self._solve_initial(
                        problem=problem,
                        source_text=item.source_text,
                        sources=sources,
                        project_slug=project_slug,
                        research_instructions=research_instructions,
                        memory_context=memory_context.text,
                        progress=progress,
                    )
            else:
                initial = self._solve_initial(
                    problem=problem,
                    source_text=item.source_text,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    memory_context=memory_context.text,
                    progress=progress,
                )
        final_answer = initial.research_answer
        final_proof = initial.research_proof
        final_verification = (
            initial.correction_verification
            if initial.correction_verification
            else initial.verification
        )
        self._emit(
            progress,
            "initial_verification",
            "completed",
            (
                "原问题处理完成，已生成通过独立核验的最终答案"
                if initial.passed
                else "原问题处理完成，但尚未形成通过独立核验的最终答案"
            ),
            passed=initial.passed,
            answer_origin=initial.answer_origin,
            final_answer_available=bool(initial.passed and final_answer),
            final_answer=final_answer,
            final_proof=final_proof,
            final_methods=list(initial.methods or []),
            verification_conclusion=str(
                final_verification.get("summary") or ""
            )[:8_000],
        )
        self._emit(
            progress,
            "complexity_routing",
            "completed",
            "原问题执行路径已经确认",
            complexity_profile=dict(complexity_profile),
            execution_path=(
                "standard_after_light"
                if complexity_profile.get("escalated_to_standard")
                else (
                    "initial_solution_light"
                    if complexity_profile.get("light_path_used")
                    else "standard"
                )
            ),
        )

        domain, keywords = derive_problem_metadata(
            problem,
            declared_domain=str(analysis.get("domain") or ""),
            declared_keywords=self._string_items(analysis.get("keywords")),
            methods=initial.methods,
        )
        run = ResearchRun(
            run_id=run_id,
            project_slug=project_slug,
            created_at=run_created_at,
            source_name=item.source_name,
            source_summary=source_summary,
            domain=domain,
            keywords=keywords,
            research_instructions=research_instructions,
            question_direction_prompt=question_direction_prompt,
            target_question_difficulty=target_question_difficulty,
            initial=initial,
            sources=sources,
            candidate_scores=[],
            research_questions=[],
            source_document=source_document.to_dict(),
            proof_strategy=proof_strategy,
            effective_proof_strategy=self._effective_proof_strategy,
            override_reason=self._proof_strategy_override_reason,
            session_id=self._session_id,
            agent_traces=(
                list(_resume_checkpoint.agent_traces)
                if _resume_checkpoint is not None
                else []
            )
            + list(self._pending_agent_traces),
            search_status=self._search_status,
            search_queries=list(self._search_queries),
            memory_preference_titles=list(memory_context.preference_titles),
            scoring_preference_titles=list(
                memory_context.scoring_preference_titles
            ),
            scoring_memory_context=memory_context.text,
            memory_project_record_titles=list(memory_context.project_record_titles),
            status="running",
            current_stage="initial_verification",
            complexity_profile=dict(complexity_profile),
            proof_graph_schema_version="v1",
            execution_stats=dict(self._execution_stats),
            max_simplifications=max_simplifications,
        )
        self._active_run = run
        self._persist(run)

        if not initial.passed:
            initial_execution_error = self._verification_is_execution_error(
                final_verification
            )
            run.status = "failed" if initial_execution_error else "completed"
            run.current_stage = "report"
            run.completed_at = utc_now()
            if initial_execution_error:
                run.errors.append(
                    "原问题核验发生执行故障；未生成新问题，也未把该故障解释为数学失败。"
                )
            else:
                run.errors.append(
                    "原问题尚未形成通过三维核验的答案；按照阶段门槛，未生成或证明新问题。"
                )
            self._execution_stats["completed_at"] = run.completed_at
            self._execution_stats["wall_seconds"] = round(
                time.monotonic() - run_started_monotonic,
                3,
            )
            self._sync_execution_stats()
            try:
                run.memory_records_written = self.memory.archive_run(run)
            except Exception:
                run.errors.append("长期记忆写入失败；原问题结果本身不受影响。")
            run.search_status = self._search_status
            run.search_queries = list(self._search_queries)
            self._persist(run)
            self._finish_session(run)
            self._persist(run)
            self._emit(
                progress,
                "report",
                "completed",
                (
                    "原问题核验发生执行故障，已保存检查点并停止后续研究"
                    if initial_execution_error
                    else "原问题未通过核验，已生成诊断报告并停止后续研究"
                ),
                report_path=run.report_path,
                initial_verified=False,
                infrastructure_error=initial_execution_error,
            )
            self._active_run = None
            self._current_sources = None
            self._session_id = ""
            self._current_project_slug = ""
            self._progress_callback = None
            return run

        # The start-screen research prompt belongs to the original problem.
        # Once that checkpoint is verified, do not carry its method/search
        # constraints into new-question design or proof.  The separate
        # direction prompt now owns the downstream search opt-out semantics.
        self._base_research_instructions = ""
        downstream_memory_context = self._memory_without_original_prompt(
            memory_context.text,
            research_instructions,
        )
        self._external_search_forbidden = self._researcher_forbids_external_search(
            question_direction_prompt
        )
        self._execution_stats["external_search_policy"] = (
            "forbidden_by_question_direction"
            if self._external_search_forbidden
            else "on_demand"
        )
        self._sync_execution_stats()

        reference_papers, literature_synthesis = self._analyze_reference_corpus(
            item=item,
            problem=problem,
            source_summary=source_summary,
            sources=sources,
            research_instructions=question_direction_prompt,
            memory_context=downstream_memory_context,
            progress=progress,
        )
        run.reference_papers = reference_papers
        run.literature_synthesis = literature_synthesis
        run.search_status = self._search_status
        run.search_queries = list(self._search_queries)
        self._persist(run)

        literature_required = bool(reference_papers)
        literature_context = asdict(literature_synthesis)
        literature_registry = self._literature_registry(
            reference_papers,
            literature_synthesis,
        )
        self._emit(progress, "question_generation", "running", "正在生成具有研究意义的新问题")
        candidate_payload = self._structured(
            "andy_research_question_candidates",
            CANDIDATE_SET_SCHEMA,
            generate_candidates_prompt(
                original_problem=problem,
                initial_answer=initial.research_answer
                or "(原问题尚无通过核验的答案；不得把失败尝试当作研究前提。)",
                source_summary=source_summary,
                sources=sources,
                research_instructions="",
                memory_context=downstream_memory_context,
                literature_context=literature_context,
                literature_required=literature_required,
                question_direction_prompt=question_direction_prompt,
                target_question_difficulty=target_question_difficulty,
            ),
        )
        candidates = [
            self._normalize_candidate_literature(
                dict(candidate),
                literature_registry,
            )
            for candidate in candidate_payload.get("candidates", [])
            if isinstance(candidate, dict)
        ]
        if not candidates:
            raise ResearchPipelineError("问题生成阶段没有返回可评分的新问题草稿。")
        current_candidate = candidates[0]
        self._upsert_candidate_draft(run, current_candidate, revision=0)
        run.retry_checkpoint = {
            "stage": "question_scoring",
            "candidate_id": str(current_candidate.get("candidate_id") or ""),
            "candidate_revision": 0,
            "question": str(current_candidate.get("question") or ""),
            "updated_at": utc_now(),
        }
        self._persist(run)
        self._emit(
            progress,
            "question_generation",
            "completed",
            "已生成一个新问题草稿，开始执行研究价值评分",
            reasoning_kind="candidate_proposed",
            reasoning_title="从原问题答案导出的新问题草稿",
            reasoning_steps=[
                "%s：%s%s"
                % (
                    str(current_candidate.get("candidate_id") or "候选"),
                    str(current_candidate.get("question") or "")[:2_000],
                    (
                        "\n可行方法：%s"
                        % "、".join(
                            str(method)
                            for method in list(
                                current_candidate.get("plausible_methods") or []
                            )[:4]
                        )
                        if current_candidate.get("plausible_methods")
                        else ""
                    ),
                ),
            ],
            candidate_drafts=[dict(current_candidate)],
            scores=[],
            gate_failures=[],
            revision=0,
        )
        scores = run.candidate_scores
        accepted: List[QuestionScore] = []
        latest_score: Optional[QuestionScore] = None
        refinement_budget = self._candidate_refinement_budget(
            target_question_difficulty
        )
        for revision in range(refinement_budget + 1):
            run.retry_checkpoint = {
                "stage": "question_scoring",
                "candidate_id": str(current_candidate.get("candidate_id") or ""),
                "candidate_revision": revision,
                "question": str(current_candidate.get("question") or ""),
                "updated_at": utc_now(),
            }
            run.current_stage = "question_scoring"
            self._persist(run)
            latest_score = self._score_candidate(
                candidate=current_candidate,
                original_problem=problem,
                sources=sources,
                research_instructions="",
                memory_context=downstream_memory_context,
                revision=revision,
                literature_context=literature_context,
                literature_required=literature_required,
                question_direction_prompt=question_direction_prompt,
                target_question_difficulty=target_question_difficulty,
            )
            scores.append(latest_score)
            self._persist(run)
            score_payload = asdict(latest_score)
            self._emit(
                progress,
                "question_scoring",
                "completed",
                "当前新问题第 %d 轮评分完成" % (revision + 1),
                reasoning_kind="candidate_scored",
                candidate_drafts=[dict(current_candidate)],
                scores=[score_payload],
                gate_failures=list(latest_score.gate_failures),
                required_refinements=list(latest_score.required_refinements),
                revision=revision,
            )
            if latest_score.passed:
                latest_score.selected = True
                accepted = [latest_score]
                run.retry_checkpoint = {}
                self._persist(run)
                self._emit(
                    progress,
                    "question_scoring",
                    "completed",
                    "当前新问题已通过评分门槛，现进入证明",
                    reasoning_kind="candidate_selected",
                    candidate_drafts=[dict(current_candidate)],
                    scores=[asdict(latest_score)],
                    gate_failures=[],
                    required_refinements=[],
                    revision=revision,
                )
                break

            self._emit(
                progress,
                "question_scoring",
                "completed",
                "当前新问题未通过评分门槛：%s"
                % (
                    "；".join(latest_score.gate_failures)
                    or "评分门槛未满足"
                ),
                reasoning_kind="candidate_rejected",
                candidate_drafts=[dict(current_candidate)],
                scores=[score_payload],
                gate_failures=list(latest_score.gate_failures),
                required_refinements=list(latest_score.required_refinements),
                revision=revision,
            )
            if revision >= refinement_budget:
                break

            self._emit(
                progress,
                "question_refinement",
                "running",
                "正在依据评估器的修改指令定向返修新问题（第 %d/%d 次）"
                % (
                    revision + 1,
                    refinement_budget,
                ),
                reasoning_kind="candidate_refining",
                candidate_drafts=[dict(current_candidate)],
                scores=[score_payload],
                gate_failures=list(latest_score.gate_failures),
                required_refinements=list(latest_score.required_refinements),
                revision=revision + 1,
            )
            run.retry_checkpoint = {
                "stage": "question_refinement",
                "candidate_id": str(current_candidate.get("candidate_id") or ""),
                "candidate_revision": revision,
                "question": str(current_candidate.get("question") or ""),
                "updated_at": utc_now(),
            }
            run.current_stage = "question_refinement"
            self._persist(run)
            previous_candidate = dict(current_candidate)
            current_candidate = self._structured(
                "andy_research_question_refinement",
                CANDIDATE_SCHEMA,
                refine_candidate_prompt(
                    candidate_context=current_candidate,
                    score_context=score_payload,
                    original_problem=problem,
                    sources=sources,
                    research_instructions="",
                    memory_context=downstream_memory_context,
                    literature_context=literature_context,
                    literature_required=literature_required,
                    question_direction_prompt=question_direction_prompt,
                    target_question_difficulty=target_question_difficulty,
                ),
            )
            current_candidate = self._preserve_active_candidate_identity(
                previous_candidate,
                current_candidate,
            )
            current_candidate = self._normalize_candidate_literature(
                current_candidate,
                literature_registry,
            )
            self._upsert_candidate_draft(
                run,
                current_candidate,
                revision=revision + 1,
            )
            run.retry_checkpoint = {
                "stage": "question_scoring",
                "candidate_id": str(current_candidate.get("candidate_id") or ""),
                "candidate_revision": revision + 1,
                "question": str(current_candidate.get("question") or ""),
                "updated_at": utc_now(),
            }
            self._persist(run)
            self._emit(
                progress,
                "question_generation",
                "completed",
                "已生成第 %d 次定向返修版本，开始重新评分"
                % (revision + 1),
                reasoning_kind="candidate_proposed",
                candidate_drafts=[dict(current_candidate)],
                scores=[score_payload],
                gate_failures=list(latest_score.gate_failures),
                required_refinements=list(latest_score.required_refinements),
                revision=revision + 1,
            )

        self._emit(
            progress,
            "question_scoring",
            "completed",
            (
                "新问题已确立并进入证明"
                if accepted
                else "研究问题草稿经过 %d 次定向返修后仍未通过评分门槛"
                % refinement_budget
            ),
            reasoning_kind="candidate_selection_completed",
            accepted_count=len(accepted),
            candidate_drafts=[dict(current_candidate)],
            scores=[asdict(item) for item in scores],
            gate_failures=(
                list(latest_score.gate_failures)
                if latest_score is not None
                else []
            ),
        )
        self._persist(run)

        score_review_count = 0
        while score_review is not None:
            review_action = dict(score_review(run) or {"action": "continue"})
            action = str(review_action.get("action") or "continue").strip().lower()
            if action == "continue":
                break
            if action != "rescore":
                raise ValueError("Score review action must be 'continue' or 'rescore'.")
            score_review_count += 1
            if score_review_count > self.MAX_SCORE_REVISIONS:
                raise ValueError(
                    "Score review exceeded the maximum of %d revisions."
                    % self.MAX_SCORE_REVISIONS
                )
            self._emit(
                progress,
                "question_scoring",
                "running",
                "正在根据研究者反馈重新评分",
                revision=score_review_count,
            )
            self.rescore_current_candidates(
                run,
                scoring_feedback=str(review_action.get("feedback") or ""),
                candidate_ids=[
                    str(item)
                    for item in list(review_action.get("candidate_ids") or [])
                ]
                or None,
            )
            scores = run.candidate_scores
            latest_score = self._latest_score_for_candidate(
                scores,
                str(current_candidate.get("candidate_id") or ""),
            )
            accepted = sorted(
                (item for item in scores if item.passed),
                key=lambda value: value.total,
                reverse=True,
            )
            self._emit(
                progress,
                "question_scoring",
                "completed",
                "新问题重新评分完成",
                accepted_count=len(accepted),
                revision=score_review_count,
                scores=[asdict(item) for item in scores],
            )

        accepted = sorted(
            (item for item in run.candidate_scores if item.passed),
            key=lambda value: value.total,
            reverse=True,
        )
        if accepted:
            selected_id = next(
                (
                    item.candidate_id
                    for item in run.candidate_scores
                    if item.selected
                ),
                accepted[0].candidate_id,
            )
            accepted = sorted(
                accepted,
                key=lambda value: (
                    value.candidate_id == selected_id,
                    value.total,
                ),
                reverse=True,
            )

        if not accepted:
            final_rejected_score = latest_score or (
                run.candidate_scores[-1] if run.candidate_scores else None
            )
            if final_rejected_score is None:
                run.status = "failed"
                run.current_stage = "question_scoring"
                run.completed_at = utc_now()
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "outcome_status": "missing_score",
                    "candidate_id": str(
                        current_candidate.get("candidate_id") or ""
                    ),
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                return self._release_failed_checkpoint(run)
            self._checkpoint_score_rejection(
                run,
                candidate=current_candidate,
                score=final_rejected_score,
            )
            self._emit(
                progress,
                "question_refinement",
                "failed",
                "新问题草稿尚未通过评分门槛；已保留检查点，可继续定向精炼",
                candidate_drafts=[dict(current_candidate)],
                scores=[asdict(final_rejected_score)],
                gate_failures=list(final_rejected_score.gate_failures),
                required_refinements=list(
                    final_rejected_score.required_refinements
                ),
            )
            return self._release_failed_checkpoint(run)

        outcomes = run.research_questions
        if accepted:
            current_score = accepted[0]
            current_question = current_score.question
            current_question_id = "rq-%s" % slugify(current_score.candidate_id, prefix="candidate")
            current_parent_id = ""
            relationship = "由用户原问题和核验结果导出的首个研究问题"
            simplification_reason = ""
            context = "%s\n\n%s\n\n%s" % (
                problem,
                initial.research_answer,
                initial.research_proof,
            )
            if literature_required:
                context += "\n\n结构化文献依据（不是数学证明）：\n%s" % json.dumps(
                    literature_context,
                    ensure_ascii=False,
                )
            for level in range(max_simplifications + 1):
                matching_plan = next(
                    (
                        plan
                        for plan in reversed(run.proof_plans)
                        if plan.question_id == current_question_id
                    ),
                    None,
                )
                run.retry_checkpoint = {
                    "stage": "proof",
                    "question_id": current_question_id,
                    "parent_id": current_parent_id,
                    "level": level,
                    "question": current_question,
                    "relationship_to_previous": relationship,
                    "simplification_reason": simplification_reason,
                    "candidate_id": current_score.candidate_id,
                    "plan_id": (
                        matching_plan.plan_id if matching_plan is not None else ""
                    ),
                    "updated_at": utc_now(),
                }
                run.current_stage = "proof"
                self._persist(run)
                self._emit(
                    progress,
                    "proof",
                    "running",
                    "正在证明研究问题",
                    level=level,
                    question=current_question,
                )
                outcome = self._attempt_question(
                    question_id=current_question_id,
                    parent_id=current_parent_id,
                    level=level,
                    question=current_question,
                    relationship=relationship,
                    simplification_reason=simplification_reason,
                    score=current_score,
                    context=context,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions="",
                    memory_context=downstream_memory_context,
                    progress=progress,
                )
                outcomes.append(outcome)
                self._persist(run)
                self._emit(
                    progress,
                    "proof",
                    "completed",
                    "本级问题处理完成",
                    level=level,
                    proof_status=outcome.status,
                )
                if outcome.status in {"verified", "execution_failed"}:
                    if outcome.status == "verified":
                        run.retry_checkpoint = {}
                        self._persist(run)
                    break
                if level >= max_simplifications:
                    break
                simplified = self._structured(
                    "andy_simplified_research_question",
                    SIMPLIFIED_QUESTION_SCHEMA,
                    simplify_question_prompt(
                        question=current_question,
                        failure_reasons=outcome.failure_reasons,
                        difficulties=outcome.difficulties,
                        previous_score=asdict(current_score),
                        research_instructions="",
                        memory_context=downstream_memory_context,
                        literature_context=literature_context,
                        literature_required=literature_required,
                    ),
                )
                previous_question_id = current_question_id
                current_question = str(simplified.get("question") or "").strip()
                relationship = str(simplified.get("relationship_to_previous") or "").strip()
                simplification_reason = str(simplified.get("why_easier") or "").strip()
                current_parent_id = previous_question_id
                current_question_id = "%s-s%d" % (previous_question_id, level + 1)
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "question_id": current_question_id,
                    "parent_id": current_parent_id,
                    "level": level + 1,
                    "question": current_question,
                    "relationship_to_previous": relationship,
                    "simplification_reason": simplification_reason,
                    "candidate_id": current_question_id,
                    "plan_id": "",
                    "updated_at": utc_now(),
                }
                self._persist(run)
                synthetic_candidate = {
                    "candidate_id": current_question_id,
                    "question": current_question,
                    "motivation": simplified.get("retained_significance", ""),
                    "relation_to_input": relationship,
                    "plausible_methods": simplified.get("plausible_methods", []),
                    "novelty_claim": simplified.get("retained_significance", ""),
                    "literature_links": simplified.get("literature_links", []),
                    "closest_prior_work": simplified.get(
                        "closest_prior_work",
                        current_score.closest_prior_work,
                    ),
                    "literature_caveats": simplified.get(
                        "literature_caveats",
                        current_score.literature_caveats,
                    ),
                }
                if (
                    literature_required
                    and not synthetic_candidate["literature_links"]
                ):
                    synthetic_candidate["literature_links"] = [
                        {
                            **dict(link),
                            "modification": (
                                "%s；本级问题进一步作了可追踪的降级：%s"
                                % (
                                    str(link.get("modification") or ""),
                                    relationship or simplification_reason,
                                )
                            ).strip("；"),
                        }
                        for link in current_score.literature_links
                    ]
                synthetic_candidate = self._normalize_candidate_literature(
                    synthetic_candidate,
                    literature_registry,
                )
                current_score = self._score_candidate(
                    candidate=synthetic_candidate,
                    original_problem=problem,
                    sources=sources,
                    research_instructions="",
                    memory_context=downstream_memory_context,
                    literature_context=literature_context,
                    literature_required=literature_required,
                    question_direction_prompt=question_direction_prompt,
                    target_question_difficulty=target_question_difficulty,
                )
                if self._normalized_problem(current_question) == self._normalized_problem(
                    outcome.question
                ):
                    current_score.passed = False
                    current_score.gate_failures.append(
                        "简化后的题面与父问题相同，没有形成严格更容易的子问题。"
                    )
                scores.append(current_score)
                if not current_score.passed:
                    outcomes.append(
                        ResearchQuestionOutcome(
                            question_id=current_question_id,
                            parent_id=current_parent_id,
                            level=level + 1,
                            question=current_question,
                            relationship_to_previous=relationship,
                            simplification_reason=simplification_reason,
                            score=current_score,
                            status="score_rejected",
                            final_answer="",
                            proof="",
                            failure_reasons=list(current_score.gate_failures),
                            difficulties=list(current_score.required_refinements),
                        )
                    )
                    self._emit(
                        progress,
                        "question_scoring",
                        "completed",
                        "简化问题未通过研究价值门禁，停止证明链",
                        level=level + 1,
                        score=asdict(current_score),
                    )
                    break

        self._emit(progress, "report", "running", "正在生成最终研究报告")
        run.live_guidance_history = list(self._live_guidance_history)
        run.status = "completed"
        run.completed_at = utc_now()
        self._execution_stats["completed_at"] = run.completed_at
        self._execution_stats["wall_seconds"] = round(
            time.monotonic() - run_started_monotonic,
            3,
        )
        self._sync_execution_stats()
        try:
            run.memory_records_written = self.memory.archive_run(run)
        except Exception:
            run.errors.append("长期记忆写入失败；研究结果本身不受影响。")
        run.search_status = self._search_status
        run.search_queries = list(self._search_queries)
        self._persist(run)
        self._finish_session(run)
        self._persist(run)
        self._emit(progress, "report", "completed", "研究报告已生成", report_path=run.report_path)
        self._active_run = None
        self._current_sources = None
        self._session_id = ""
        self._current_project_slug = ""
        self._progress_callback = None
        return run

    @staticmethod
    def retry_stage_for(run: ResearchRun) -> str:
        """Return the first safe stage that can continue a failed checkpoint.

        New page-aware runs persist the extracted document, so answer extraction
        may resume before verification. Legacy runs retain the older rule.
        """
        if run.status != "failed":
            return ""
        checkpoint_stage = str(
            dict(run.retry_checkpoint or {}).get("stage") or ""
        ).casefold()
        if (
            checkpoint_stage == "answer_extraction"
            and bool(run.source_document)
        ):
            return "answer_extraction"
        if not run.initial.passed:
            return ""
        if any(item.status == "verified" for item in run.research_questions):
            return "report"
        accepted = any(item.passed for item in run.candidate_scores)
        if accepted:
            return "proof"
        if run.candidate_drafts:
            checkpoint_stage = str(
                dict(run.retry_checkpoint or {}).get("stage") or ""
            ).casefold()
            if "refinement" in checkpoint_stage:
                return "question_refinement"
            stage = str(run.current_stage or "").casefold()
            if "refinement" in stage:
                return "question_refinement"
            return "question_scoring"
        stage = str(run.current_stage or "").casefold()
        if "question" in stage or "candidate" in stage:
            return "question_generation"
        return ""

    def _prepare_retry_runtime(
        self,
        run: ResearchRun,
        item: ResearchInput,
        *,
        progress: Optional[ProgressCallback],
        retry_stage: str,
    ) -> float:
        """Restore mutable pipeline state without replaying completed stages."""
        project_slug = slugify(run.project_slug or item.project_slug or "general") or "general"
        ensure_project_layout(self.paths, project_slug)
        proof_strategy = normalize_proof_strategy(
            run.proof_strategy or item.proof_strategy
        )
        self._proof_strategy = proof_strategy
        (
            self._effective_proof_strategy,
            self._proof_strategy_override_reason,
        ) = self._resolve_effective_proof_strategy(proof_strategy)
        run.question_direction_prompt = str(
            run.question_direction_prompt or item.question_direction_prompt or ""
        ).strip()
        run.target_question_difficulty = normalize_target_question_difficulty(
            run.target_question_difficulty or item.target_question_difficulty
        )
        # A retry starts after the verified-original checkpoint.  The original
        # problem prompt is therefore out of scope; only live guidance can
        # become proof instructions, while the direction field controls
        # downstream search opt-out.
        self._base_research_instructions = ""
        self._external_search_forbidden = self._researcher_forbids_external_search(
            run.question_direction_prompt
        )
        self._live_guidance_history = list(run.live_guidance_history or [])[-20:]
        run.live_guidance_history = list(self._live_guidance_history)
        self._active_run = run
        self._current_project_slug = project_slug
        self._pending_agent_traces = list(run.agent_traces)
        self._pending_sources = list(run.sources)
        self._current_sources = list(run.sources)
        self._search_status = str(run.search_status or "not_needed")
        self._search_queries = list(run.search_queries)
        self._progress_callback = progress
        self._execution_cache = RunExecutionCache(run.run_id)
        self._execution_stats = dict(run.execution_stats or {})
        self._execution_stats["accumulated_wall_seconds"] = float(
            self._execution_stats.get(
                "accumulated_wall_seconds",
                self._execution_stats.get("wall_seconds", 0.0),
            )
            or 0.0
        )
        self._execution_stats.setdefault(
            "schema_version", "andy-execution-stats-v1"
        )
        self._execution_stats["retry_count"] = int(
            self._execution_stats.get("retry_count", 0) or 0
        ) + 1
        self._execution_stats["retry_started_at"] = utc_now()
        self._execution_stats["external_search_policy"] = (
            "forbidden_by_question_direction"
            if self._external_search_forbidden
            else "on_demand"
        )
        self._execution_stats.pop("completed_at", None)
        self._execution_stats.pop("wall_seconds", None)
        self._session_id = str(run.session_id or "")
        if not self._session_id:
            self._session_id = self._start_session(
                item,
                project_slug=project_slug,
                run_id=run.run_id,
            )
            run.session_id = self._session_id
        if self.stage_agent is not None and progress is not None:
            self.stage_agent.trace_callback = self._forward_stage_trace
        run.status = "running"
        run.completed_at = ""
        run.current_stage = retry_stage
        run.max_simplifications = max(
            0,
            min(5, int(item.max_simplifications or 0)),
        )
        self._sync_execution_stats()
        self._persist(run)
        return time.monotonic()

    def _finish_retried_run(
        self,
        run: ResearchRun,
        *,
        progress: Optional[ProgressCallback],
        started_monotonic: float,
    ) -> ResearchRun:
        """Finalize a checkpoint retry while keeping the original run id."""
        self._emit(progress, "report", "running", "正在生成最终研究报告")
        run.live_guidance_history = list(self._live_guidance_history)
        run.status = "completed"
        run.completed_at = utc_now()
        self._execution_stats["completed_at"] = run.completed_at
        retry_seconds = round(time.monotonic() - started_monotonic, 3)
        self._execution_stats["retry_wall_seconds"] = retry_seconds
        self._execution_stats["wall_seconds"] = round(
            float(self._execution_stats.get("accumulated_wall_seconds", 0.0) or 0.0)
            + retry_seconds,
            3,
        )
        self._sync_execution_stats()
        try:
            run.memory_records_written = self.memory.archive_run(run)
        except Exception:
            run.errors.append("长期记忆写入失败；研究结果本身不受影响。")
        run.search_status = self._search_status
        run.search_queries = list(self._search_queries)
        self._persist(run)
        self._finish_session(run)
        self._persist(run)
        self._emit(
            progress,
            "report",
            "completed",
            "研究报告已生成",
            report_path=run.report_path,
        )
        self._active_run = None
        self._current_sources = None
        self._session_id = ""
        self._current_project_slug = ""
        self._progress_callback = None
        return run

    def retry_failed(
        self,
        checkpoint: ResearchRun,
        item: ResearchInput,
        *,
        progress: Optional[ProgressCallback] = None,
        score_review: Optional[ScoreReviewCallback] = None,
    ) -> ResearchRun:
        """Continue a failed persisted run from its last safe checkpoint.

        Completed original-problem work, reference analysis, candidate drafts,
        scores, proof artifacts and public trace records remain attached to the
        same run id.  This method never calls :meth:`run`, so completed early
        stages are not regenerated or re-verified.
        """
        run = checkpoint
        retry_stage = self.retry_stage_for(run)
        if not retry_stage:
            raise ResearchPipelineError(
                "该失败任务没有可安全恢复的后续检查点；原问题必须先通过核验。"
            )
        if (
            retry_stage == "question_refinement"
            and run.candidate_scores
            and self._single_objective_conflict_needs_rescore(
                run.candidate_scores[-1],
                literature_required=bool(run.reference_papers),
            )
        ):
            # Older evaluator payloads could contradict their own rationale by
            # returning a lone false boolean without two checkable directives.
            # Re-evaluate the preserved draft under the evidence-bearing schema
            # instead of spending another generation call rewriting it.
            retry_stage = "question_scoring"
        if retry_stage == "answer_extraction":
            return self.run(
                item,
                progress=progress,
                score_review=score_review,
                _resume_checkpoint=run,
            )
        project_slug = slugify(run.project_slug or item.project_slug or "general") or "general"
        max_simplifications = max(
            0,
            min(5, int(checkpoint.max_simplifications or 0)),
        )
        started_monotonic = self._prepare_retry_runtime(
            run,
            item,
            progress=progress,
            retry_stage=retry_stage,
        )
        problem = run.initial.problem
        sources = run.sources
        initial = run.initial
        # ``research_instructions`` belongs to the already completed original
        # problem.  It remains persisted for audit, but is intentionally not
        # supplied to resumed question design or proof stages.
        research_instructions = ""
        question_direction_prompt = run.question_direction_prompt
        target_question_difficulty = run.target_question_difficulty
        memory_context = self._memory_without_original_prompt(
            str(run.scoring_memory_context or ""),
            run.research_instructions,
        )
        literature_required = bool(run.reference_papers)
        literature_context = asdict(run.literature_synthesis)
        literature_registry = self._literature_registry(
            run.reference_papers,
            run.literature_synthesis,
        )
        self._emit(
            progress,
            retry_stage,
            "running",
            "已载入失败检查点；保留既有结果并从%s继续"
            % {
                "question_generation": "新问题生成阶段",
                "question_refinement": "新问题精炼阶段",
                "question_scoring": "新问题评分阶段",
                "proof": "研究问题证明阶段",
                "report": "报告阶段",
            }.get(retry_stage, "失败阶段"),
            retry_from_stage=retry_stage,
        )

        if retry_stage == "report":
            return self._finish_retried_run(
                run,
                progress=progress,
                started_monotonic=started_monotonic,
            )

        current_candidate: Dict[str, object] = {}
        if run.candidate_drafts:
            current_candidate = dict(run.candidate_drafts[-1])
        elif run.candidate_scores:
            current_candidate = self._candidate_from_score(run.candidate_scores[-1])
        if not current_candidate and retry_stage == "question_generation":
            candidate_payload = self._structured(
                "andy_research_question_candidates",
                CANDIDATE_SET_SCHEMA,
                generate_candidates_prompt(
                    original_problem=problem,
                    initial_answer=initial.research_answer,
                    source_summary=run.source_summary,
                    sources=sources,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                    literature_context=literature_context,
                    literature_required=literature_required,
                    question_direction_prompt=question_direction_prompt,
                    target_question_difficulty=target_question_difficulty,
                ),
            )
            candidates = [
                self._normalize_candidate_literature(
                    dict(candidate), literature_registry
                )
                for candidate in candidate_payload.get("candidates", [])
                if isinstance(candidate, dict)
            ]
            if not candidates:
                raise ResearchPipelineError(
                    "问题生成阶段没有返回可评分的新问题草稿。"
                )
            current_candidate = candidates[0]
            self._upsert_candidate_draft(run, current_candidate, revision=0)
            run.retry_checkpoint = {
                "stage": "question_scoring",
                "candidate_id": str(current_candidate.get("candidate_id") or ""),
                "candidate_revision": 0,
                "question": str(current_candidate.get("question") or ""),
                "updated_at": utc_now(),
            }
            self._persist(run)

        accepted = sorted(
            (item for item in run.candidate_scores if item.passed),
            key=lambda value: value.total,
            reverse=True,
        )
        latest_score: Optional[QuestionScore] = (
            run.candidate_scores[-1] if run.candidate_scores else None
        )
        if not accepted:
            if not current_candidate:
                raise ResearchPipelineError(
                    "失败检查点缺少可继续评分的新问题草稿。"
                )
            previous_revision = max(
                (int(item.revision) for item in run.candidate_scores),
                default=-1,
            )
            next_revision = previous_revision + 1
            if retry_stage == "question_refinement" and latest_score is not None:
                run.retry_checkpoint = {
                    "stage": "question_refinement",
                    "candidate_id": str(current_candidate.get("candidate_id") or ""),
                    "candidate_revision": previous_revision,
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                run.current_stage = "question_refinement"
                self._persist(run)
                previous_candidate = dict(current_candidate)
                current_candidate = self._structured(
                    "andy_research_question_refinement",
                    CANDIDATE_SCHEMA,
                    refine_candidate_prompt(
                        candidate_context=current_candidate,
                        score_context=asdict(latest_score),
                        original_problem=problem,
                        sources=sources,
                        research_instructions=research_instructions,
                        memory_context=memory_context,
                        literature_context=literature_context,
                        literature_required=literature_required,
                        question_direction_prompt=question_direction_prompt,
                        target_question_difficulty=target_question_difficulty,
                    ),
                )
                current_candidate = self._preserve_active_candidate_identity(
                    previous_candidate,
                    current_candidate,
                )
                current_candidate = self._normalize_candidate_literature(
                    current_candidate,
                    literature_registry,
                )
                self._upsert_candidate_draft(
                    run,
                    current_candidate,
                    revision=next_revision,
                )
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "candidate_id": str(current_candidate.get("candidate_id") or ""),
                    "candidate_revision": next_revision,
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                self._persist(run)

            revision_limit = max(
                self._candidate_refinement_budget(
                    target_question_difficulty
                ),
                next_revision,
            )
            for revision in range(
                next_revision,
                revision_limit + 1,
            ):
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "candidate_id": str(current_candidate.get("candidate_id") or ""),
                    "candidate_revision": revision,
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                run.current_stage = "question_scoring"
                self._persist(run)
                latest_score = self._score_candidate(
                    candidate=current_candidate,
                    original_problem=problem,
                    sources=sources,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                    revision=revision,
                    literature_context=literature_context,
                    literature_required=literature_required,
                    question_direction_prompt=question_direction_prompt,
                    target_question_difficulty=target_question_difficulty,
                )
                run.candidate_scores.append(latest_score)
                self._persist(run)
                score_payload = asdict(latest_score)
                self._emit(
                    progress,
                    "question_scoring",
                    "completed",
                    "当前新问题第 %d 轮评分完成" % (revision + 1),
                    reasoning_kind="candidate_scored",
                    candidate_drafts=[dict(current_candidate)],
                    scores=[score_payload],
                    gate_failures=list(latest_score.gate_failures),
                    required_refinements=list(latest_score.required_refinements),
                    revision=revision,
                )
                if latest_score.passed:
                    latest_score.selected = True
                    accepted = [latest_score]
                    run.retry_checkpoint = {}
                    self._persist(run)
                    self._emit(
                        progress,
                        "question_scoring",
                        "completed",
                        "当前新问题已通过评分门槛，现进入证明",
                        reasoning_kind="candidate_selected",
                        candidate_drafts=[dict(current_candidate)],
                        scores=[asdict(latest_score)],
                        gate_failures=[],
                        required_refinements=[],
                        revision=revision,
                    )
                    break
                if revision >= revision_limit:
                    break
                self._emit(
                    progress,
                    "question_refinement",
                    "running",
                    "正在依据评估器的修改指令定向返修新问题（第 %d/%d 次）"
                    % (
                        revision + 1,
                        self._candidate_refinement_budget(
                            target_question_difficulty
                        ),
                    ),
                    candidate_drafts=[dict(current_candidate)],
                    scores=[score_payload],
                    gate_failures=list(latest_score.gate_failures),
                    required_refinements=list(latest_score.required_refinements),
                    revision=revision + 1,
                )
                run.retry_checkpoint = {
                    "stage": "question_refinement",
                    "candidate_id": str(current_candidate.get("candidate_id") or ""),
                    "candidate_revision": revision,
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                run.current_stage = "question_refinement"
                self._persist(run)
                previous_candidate = dict(current_candidate)
                current_candidate = self._structured(
                    "andy_research_question_refinement",
                    CANDIDATE_SCHEMA,
                    refine_candidate_prompt(
                        candidate_context=current_candidate,
                        score_context=score_payload,
                        original_problem=problem,
                        sources=sources,
                        research_instructions=research_instructions,
                        memory_context=memory_context,
                        literature_context=literature_context,
                        literature_required=literature_required,
                        question_direction_prompt=question_direction_prompt,
                        target_question_difficulty=target_question_difficulty,
                    ),
                )
                current_candidate = self._preserve_active_candidate_identity(
                    previous_candidate,
                    current_candidate,
                )
                current_candidate = self._normalize_candidate_literature(
                    current_candidate,
                    literature_registry,
                )
                self._upsert_candidate_draft(
                    run,
                    current_candidate,
                    revision=revision + 1,
                )
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "candidate_id": str(current_candidate.get("candidate_id") or ""),
                    "candidate_revision": revision + 1,
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                self._persist(run)

        if score_review is not None:
            score_review_count = 0
            while True:
                review_action = dict(score_review(run) or {"action": "continue"})
                action = str(review_action.get("action") or "continue").strip().lower()
                if action == "continue":
                    break
                if action != "rescore":
                    raise ValueError(
                        "Score review action must be 'continue' or 'rescore'."
                    )
                score_review_count += 1
                if score_review_count > self.MAX_SCORE_REVISIONS:
                    raise ValueError(
                        "Score review exceeded the maximum of %d revisions."
                        % self.MAX_SCORE_REVISIONS
                    )
                self.rescore_current_candidates(
                    run,
                    scoring_feedback=str(review_action.get("feedback") or ""),
                    candidate_ids=[
                        str(value)
                        for value in list(review_action.get("candidate_ids") or [])
                    ]
                    or None,
                )
                latest_score = self._latest_score_for_candidate(
                    run.candidate_scores,
                    str(current_candidate.get("candidate_id") or ""),
                )

        accepted = sorted(
            (item for item in run.candidate_scores if item.passed),
            key=lambda value: value.total,
            reverse=True,
        )
        if accepted:
            selected_id = next(
                (
                    item.candidate_id
                    for item in run.candidate_scores
                    if item.selected
                ),
                accepted[0].candidate_id,
            )
            accepted.sort(
                key=lambda value: (
                    value.candidate_id == selected_id,
                    value.total,
                ),
                reverse=True,
            )

        if not accepted:
            final_rejected_score = latest_score or (
                run.candidate_scores[-1] if run.candidate_scores else None
            )
            if final_rejected_score is None:
                run.status = "failed"
                run.current_stage = "question_scoring"
                run.completed_at = utc_now()
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "outcome_status": "missing_score",
                    "candidate_id": str(
                        current_candidate.get("candidate_id") or ""
                    ),
                    "question": str(current_candidate.get("question") or ""),
                    "updated_at": utc_now(),
                }
                return self._release_failed_checkpoint(run)
            self._checkpoint_score_rejection(
                run,
                candidate=current_candidate,
                score=final_rejected_score,
            )
            self._emit(
                progress,
                "question_refinement",
                "failed",
                "新问题草稿尚未通过评分门槛；已保留检查点，可再次继续精炼",
                candidate_drafts=[dict(current_candidate)],
                scores=[asdict(final_rejected_score)],
                gate_failures=list(final_rejected_score.gate_failures),
                required_refinements=list(
                    final_rejected_score.required_refinements
                ),
            )
            return self._release_failed_checkpoint(run)

        if accepted and not any(
            item.status == "verified" for item in run.research_questions
        ):
            checkpoint_state = dict(run.retry_checkpoint or {})
            active_outcome: Optional[ResearchQuestionOutcome] = None
            checkpoint_question_id = str(
                checkpoint_state.get("question_id") or ""
            )
            if checkpoint_question_id:
                active_outcome = next(
                    (
                        existing
                        for existing in reversed(run.research_questions)
                        if existing.question_id == checkpoint_question_id
                        and existing.status != "verified"
                    ),
                    None,
                )
            if active_outcome is None:
                # Compatibility for checkpoints written before retry_checkpoint
                # existed: the deepest execution failure is the active problem,
                # not its accepted level-zero ancestor.
                active_outcome = next(
                    (
                        existing
                        for existing in reversed(run.research_questions)
                        if existing.status == "execution_failed"
                    ),
                    None,
                )
            if active_outcome is not None:
                current_score = active_outcome.score
                current_question = active_outcome.question
                current_question_id = active_outcome.question_id
                current_parent_id = active_outcome.parent_id
                current_level = max(0, int(active_outcome.level or 0))
                relationship = active_outcome.relationship_to_previous
                simplification_reason = active_outcome.simplification_reason
            else:
                current_score = accepted[0]
                current_question = current_score.question
                current_question_id = "rq-%s" % slugify(
                    current_score.candidate_id,
                    prefix="candidate",
                )
                current_parent_id = ""
                current_level = 0
                relationship = "由用户原问题和核验结果导出的首个研究问题"
                simplification_reason = ""
            matching_plan = next(
                (
                    plan
                    for plan in reversed(run.proof_plans)
                    if plan.question_id == current_question_id
                ),
                None,
            )
            run.retry_checkpoint = {
                "stage": "proof",
                "question_id": current_question_id,
                "parent_id": current_parent_id,
                "level": current_level,
                "question": current_question,
                "relationship_to_previous": relationship,
                "simplification_reason": simplification_reason,
                "candidate_id": current_score.candidate_id,
                "plan_id": (
                    matching_plan.plan_id if matching_plan is not None else ""
                ),
                "updated_at": utc_now(),
            }
            self._persist(run)
            context = "%s\n\n%s\n\n%s" % (
                problem,
                initial.research_answer,
                initial.research_proof,
            )
            if literature_required:
                context += "\n\n结构化文献依据（不是数学证明）：\n%s" % json.dumps(
                    literature_context,
                    ensure_ascii=False,
                )
            for level in range(
                current_level,
                max(max_simplifications, current_level) + 1,
            ):
                run.retry_checkpoint.update(
                    {
                        "stage": "proof",
                        "question_id": current_question_id,
                        "parent_id": current_parent_id,
                        "level": level,
                        "question": current_question,
                        "relationship_to_previous": relationship,
                        "simplification_reason": simplification_reason,
                        "candidate_id": current_score.candidate_id,
                        "updated_at": utc_now(),
                    }
                )
                self._persist(run)
                self._emit(
                    progress,
                    "proof",
                    "running",
                    "正在证明研究问题",
                    level=level,
                    question=current_question,
                )
                outcome = self._attempt_question(
                    question_id=current_question_id,
                    parent_id=current_parent_id,
                    level=level,
                    question=current_question,
                    relationship=relationship,
                    simplification_reason=simplification_reason,
                    score=current_score,
                    context=context,
                    sources=sources,
                    project_slug=project_slug,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                    progress=progress,
                )
                replace_index = next(
                    (
                        index
                        for index, existing in enumerate(run.research_questions)
                        if existing.question_id == current_question_id
                        and existing.status == "execution_failed"
                    ),
                    None,
                )
                if replace_index is None:
                    run.research_questions.append(outcome)
                else:
                    previous = run.research_questions[replace_index]
                    outcome.attempts = [*previous.attempts, *outcome.attempts]
                    run.research_questions[replace_index] = outcome
                self._persist(run)
                self._emit(
                    progress,
                    "proof",
                    "completed",
                    "本级问题处理完成",
                    level=level,
                    proof_status=outcome.status,
                )
                if outcome.status == "execution_failed":
                    run.status = "failed"
                    run.current_stage = "proof"
                    run.errors.append(
                        "研究问题证明发生执行故障；已保留检查点，可再次从证明阶段继续。"
                    )
                    self._persist(run)
                    raise ResearchPipelineError(
                        "研究问题证明发生执行故障。 Partial report: %s"
                        % run.report_path
                    )
                if outcome.status == "verified":
                    run.retry_checkpoint = {}
                    self._persist(run)
                    break
                if level >= max_simplifications:
                    break
                simplified = self._structured(
                    "andy_simplified_research_question",
                    SIMPLIFIED_QUESTION_SCHEMA,
                    simplify_question_prompt(
                        question=current_question,
                        failure_reasons=outcome.failure_reasons,
                        difficulties=outcome.difficulties,
                        previous_score=asdict(current_score),
                        research_instructions=research_instructions,
                        memory_context=memory_context,
                        literature_context=literature_context,
                        literature_required=literature_required,
                    ),
                )
                previous_question_id = current_question_id
                current_question = str(simplified.get("question") or "").strip()
                relationship = str(
                    simplified.get("relationship_to_previous") or ""
                ).strip()
                simplification_reason = str(
                    simplified.get("why_easier") or ""
                ).strip()
                current_parent_id = previous_question_id
                current_question_id = "%s-s%d" % (
                    previous_question_id,
                    level + 1,
                )
                run.retry_checkpoint = {
                    "stage": "question_scoring",
                    "question_id": current_question_id,
                    "parent_id": current_parent_id,
                    "level": level + 1,
                    "question": current_question,
                    "relationship_to_previous": relationship,
                    "simplification_reason": simplification_reason,
                    "candidate_id": current_question_id,
                    "plan_id": "",
                    "updated_at": utc_now(),
                }
                self._persist(run)
                synthetic_candidate = {
                    "candidate_id": current_question_id,
                    "question": current_question,
                    "motivation": simplified.get("retained_significance", ""),
                    "relation_to_input": relationship,
                    "plausible_methods": simplified.get("plausible_methods", []),
                    "novelty_claim": simplified.get("retained_significance", ""),
                    "literature_links": simplified.get("literature_links", []),
                    "closest_prior_work": simplified.get(
                        "closest_prior_work",
                        current_score.closest_prior_work,
                    ),
                    "literature_caveats": simplified.get(
                        "literature_caveats",
                        current_score.literature_caveats,
                    ),
                }
                if literature_required and not synthetic_candidate["literature_links"]:
                    synthetic_candidate["literature_links"] = [
                        {
                            **dict(link),
                            "modification": (
                                "%s；本级问题进一步作了可追踪的降级：%s"
                                % (
                                    str(link.get("modification") or ""),
                                    relationship or simplification_reason,
                                )
                            ).strip("；"),
                        }
                        for link in current_score.literature_links
                    ]
                synthetic_candidate = self._normalize_candidate_literature(
                    synthetic_candidate,
                    literature_registry,
                )
                current_score = self._score_candidate(
                    candidate=synthetic_candidate,
                    original_problem=problem,
                    sources=sources,
                    research_instructions=research_instructions,
                    memory_context=memory_context,
                    literature_context=literature_context,
                    literature_required=literature_required,
                    question_direction_prompt=question_direction_prompt,
                    target_question_difficulty=target_question_difficulty,
                )
                if self._normalized_problem(
                    current_question
                ) == self._normalized_problem(outcome.question):
                    current_score.passed = False
                    current_score.gate_failures.append(
                        "简化后的题面与父问题相同，没有形成严格更容易的子问题。"
                    )
                run.candidate_scores.append(current_score)
                self._persist(run)
                if not current_score.passed:
                    run.research_questions.append(
                        ResearchQuestionOutcome(
                            question_id=current_question_id,
                            parent_id=current_parent_id,
                            level=level + 1,
                            question=current_question,
                            relationship_to_previous=relationship,
                            simplification_reason=simplification_reason,
                            score=current_score,
                            status="score_rejected",
                            final_answer="",
                            proof="",
                            failure_reasons=list(current_score.gate_failures),
                            difficulties=list(
                                current_score.required_refinements
                            ),
                        )
                    )
                    self._persist(run)
                    self._emit(
                        progress,
                        "question_scoring",
                        "completed",
                        "简化问题未通过研究价值门禁，停止证明链",
                        level=level + 1,
                        score=asdict(current_score),
                    )
                    break

        return self._finish_retried_run(
            run,
            progress=progress,
            started_monotonic=started_monotonic,
        )
