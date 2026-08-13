"""Pessimistic proof-verification tools for Andy."""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from andy.json_schema import validate_json_schema
from andy.providers import OfflineProvider, ProviderStreamEvent
from andy.structured_tasks import register_structured_task
from andy.utils import estimate_token_count, shorten, trim_text_to_token_budget, utc_now


VERIFICATION_INPUT_TOKEN_BUDGET = 100000
VerificationProgress = Callable[[Dict[str, object]], None]


DIMENSION_NAMES_ZH = {
    "assumption": "前提与假设使用",
    "computation": "计算与符号推导",
    "logic": "逻辑链与结论",
}


PESSIMISTIC_REVIEW_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "reviewer_id": {"type": "string", "minLength": 1},
        "review_focus": {"type": "string", "minLength": 1},
        "verdict": {"type": "string", "enum": ["correct", "wrong", "inconclusive"]},
        "logical_chain_complete": {"type": "boolean"},
        "theorem_use_valid": {"type": "boolean"},
        "assumptions_explicit": {"type": "boolean"},
        "calculations_valid": {"type": "boolean"},
        "premise_conclusion_match": {"type": "boolean"},
        "critical_errors": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "hidden_assumptions": {"type": "array", "items": {"type": "string"}},
        "citation_issues": {"type": "array", "items": {"type": "string"}},
        "calculation_issues": {"type": "array", "items": {"type": "string"}},
        "repair_hints": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": [
        "reviewer_id",
        "review_focus",
        "verdict",
        "logical_chain_complete",
        "theorem_use_valid",
        "assumptions_explicit",
        "calculations_valid",
        "premise_conclusion_match",
        "critical_errors",
        "gaps",
        "hidden_assumptions",
        "citation_issues",
        "calculation_issues",
        "repair_hints",
        "rationale",
        "confidence",
    ],
}


PESSIMISTIC_VERIFICATION_RESULT_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "tool": {"type": "string", "enum": ["pessimistic_verify"]},
        "status": {"type": "string", "enum": ["completed"]},
        "passed": {"type": "boolean"},
        "overall_verdict": {"type": "string", "enum": ["passed", "failed"]},
        "failure_policy": {"type": "string"},
        "review_count": {"type": "integer"},
        "failed_reviewers": {"type": "array", "items": {"type": "string"}},
        "claim": {"type": "string"},
        "project_slug": {"type": "string"},
        "reviewed_at": {"type": "string"},
        "reviews": {"type": "array", "items": PESSIMISTIC_REVIEW_SCHEMA},
        "critical_errors": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "hidden_assumptions": {"type": "array", "items": {"type": "string"}},
        "citation_issues": {"type": "array", "items": {"type": "string"}},
        "calculation_issues": {"type": "array", "items": {"type": "string"}},
        "repair_hints": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": [
        "tool",
        "status",
        "passed",
        "overall_verdict",
        "failure_policy",
        "review_count",
        "failed_reviewers",
        "claim",
        "project_slug",
        "reviewed_at",
        "reviews",
        "critical_errors",
        "gaps",
        "hidden_assumptions",
        "citation_issues",
        "calculation_issues",
        "repair_hints",
        "summary",
    ],
}


DIMENSION_REVIEW_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "reviewer_id": {"type": "string", "minLength": 1},
        "dimension": {"type": "string", "enum": ["assumption", "computation", "logic"]},
        "review_focus": {"type": "string", "minLength": 1},
        "verdict": {"type": "string", "enum": ["correct", "incorrect", "inconclusive"]},
        "error_count": {"type": "integer", "minimum": 0},
        "errors": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": [
        "reviewer_id",
        "dimension",
        "review_focus",
        "verdict",
        "error_count",
        "errors",
        "rationale",
        "confidence",
    ],
}


DIMENSION_RESULT_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "tool": {
            "type": "string",
            "enum": [
                "verify_correctness_assumption",
                "verify_correctness_computation",
                "verify_correctness_logic",
            ],
        },
        "dimension": {"type": "string", "enum": ["assumption", "computation", "logic"]},
        "status": {"type": "string", "enum": ["completed"]},
        "passed": {"type": "boolean"},
        "overall_verdict": {
            "type": "string",
            "enum": [
                "assumption_correct",
                "assumption_incorrect",
                "calculation_correct",
                "calculation_incorrect",
                "logic_correct",
                "logic_incorrect",
            ],
        },
        "failure_policy": {"type": "string"},
        "review_count": {"type": "integer"},
        "failed_reviewers": {"type": "array", "items": {"type": "string"}},
        "claim": {"type": "string"},
        "project_slug": {"type": "string"},
        "reviewed_at": {"type": "string"},
        "scope": {"type": "string"},
        "blueprint_path": {"type": "string"},
        "reviews": {"type": "array", "items": DIMENSION_REVIEW_SCHEMA},
        "errors": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": [
        "tool",
        "dimension",
        "status",
        "passed",
        "overall_verdict",
        "failure_policy",
        "review_count",
        "failed_reviewers",
        "claim",
        "project_slug",
        "reviewed_at",
        "scope",
        "blueprint_path",
        "reviews",
        "errors",
        "summary",
    ],
}


OVERALL_VERIFICATION_RESULT_SCHEMA: Dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "tool": {"type": "string", "enum": ["verify_overall"]},
        "status": {"type": "string", "enum": ["completed"]},
        "passed": {"type": "boolean"},
        "overall_verdict": {"type": "string", "enum": ["correct", "incorrect"]},
        "failure_policy": {"type": "string"},
        "claim": {"type": "string"},
        "project_slug": {"type": "string"},
        "reviewed_at": {"type": "string"},
        "scope": {"type": "string"},
        "blueprint_path": {"type": "string"},
        "assumption_result": DIMENSION_RESULT_SCHEMA,
        "computation_result": DIMENSION_RESULT_SCHEMA,
        "logic_result": DIMENSION_RESULT_SCHEMA,
        "repair_targets": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": [
        "tool",
        "status",
        "passed",
        "overall_verdict",
        "failure_policy",
        "claim",
        "project_slug",
        "reviewed_at",
        "scope",
        "blueprint_path",
        "assumption_result",
        "computation_result",
        "logic_result",
        "repair_targets",
        "summary",
    ],
}


register_structured_task(
    task_name="pessimistic-verification-review",
    schema_name="pessimistic_verification_review",
    schema=PESSIMISTIC_REVIEW_SCHEMA,
    description="One independent schema-constrained proof review for the pessimistic verifier.",
)

register_structured_task(
    task_name="pessimistic-verification-result",
    schema_name="pessimistic_verification_result",
    schema=PESSIMISTIC_VERIFICATION_RESULT_SCHEMA,
    description="Aggregated pessimistic-verifier result where any non-correct review fails.",
)

register_structured_task(
    task_name="verify-correctness-dimension-review",
    schema_name="verify_correctness_dimension_review",
    schema=DIMENSION_REVIEW_SCHEMA,
    description="One independent schema-constrained review for a single verification dimension.",
)

register_structured_task(
    task_name="verify-correctness-dimension-result",
    schema_name="verify_correctness_dimension_result",
    schema=DIMENSION_RESULT_SCHEMA,
    description="Aggregated result for one correctness dimension using pessimistic any-reviewer failure semantics.",
)

register_structured_task(
    task_name="verify-overall-result",
    schema_name="verify_overall_result",
    schema=OVERALL_VERIFICATION_RESULT_SCHEMA,
    description="Aggregated multidimensional verification result that passes only when assumption, computation, and logic all pass.",
)


REVIEWER_PROFILES: List[Tuple[str, str]] = [
    (
        "logic-chain-reviewer",
        "Audit whether every implication in the proof follows from stated assumptions, definitions, or cited results.",
    ),
    (
        "theorem-and-assumption-reviewer",
        "Audit theorem applicability, citation compatibility, hidden assumptions, and premise/conclusion alignment.",
    ),
    (
        "calculation-and-edge-case-reviewer",
        "Audit computations, algebraic transformations, edge cases, examples, and possible counterexamples.",
    ),
    (
        "adversarial-gap-reviewer",
        "Try to refute the proof by finding the most damaging missing lemma, unproved transition, or invalid reduction.",
    ),
    (
        "integration-reviewer",
        "Audit the whole proof blueprint for dependency order, circularity, and whether the final conclusion really follows.",
    ),
]


DIMENSION_REVIEWER_PROFILES: Dict[str, List[Tuple[str, str]]] = {
    "assumption": [
        (
            "assumption-usage-reviewer",
            "Independently verify that every assumption needed by the conclusion is stated, available, respected, and used where required. A harmless inherited or stronger-than-necessary assumption that is not needed by this local step is not an error unless the claim asserts necessity, minimality, sharpness, or equivalence.",
        ),
        (
            "premise-coverage-reviewer",
            "Independently verify premise coverage: reject missing, hidden, violated, or inapplicable assumptions, but do not reject a valid implication merely because its stated hypotheses are stronger than necessary.",
        ),
        (
            "hypothesis-tracking-reviewer",
            "Track which hypotheses each deduction actually relies on. Unused contextual hypotheses may be reported in the rationale, but are not correctness errors unless necessity or sharpness is part of the target claim.",
        ),
    ],
    "computation": [
        (
            "calculation-consistency-reviewer",
            "Independently verify all forms of computation and quantitative or formal manipulation in the solution process; ignore non-computational issues.",
        ),
        (
            "arithmetic-and-transform-reviewer",
            "Independently verify all forms of computation and quantitative or formal manipulation in the solution process; ignore non-computational issues.",
        ),
        (
            "computational-edge-reviewer",
            "Independently verify all forms of computation and quantitative or formal manipulation in the solution process; ignore non-computational issues.",
        ),
    ],
    "logic": [
        (
            "logical-chain-reviewer",
            "Independently verify all logical implications, proof structure, deductions, and premise-to-conclusion validity in the solution process; ignore non-logical issues.",
        ),
        (
            "gap-and-circularity-reviewer",
            "Independently verify all logical implications, proof structure, deductions, and premise-to-conclusion validity in the solution process; ignore non-logical issues.",
        ),
        (
            "premise-conclusion-reviewer",
            "Independently verify all logical implications, proof structure, deductions, and premise-to-conclusion validity in the solution process; ignore non-logical issues.",
        ),
    ],
}


DIMENSION_SPECS: Dict[str, Dict[str, str]] = {
    "assumption": {
        "tool": "verify_correctness_assumption",
        "label": "assumption",
        "pass_verdict": "assumption_correct",
        "fail_verdict": "assumption_incorrect",
        "focus_rule": (
            "Check that every assumption actually needed for the conclusion is stated, "
            "available, respected, and used where required. Reject missing, hidden, "
            "violated, or inapplicable assumptions. A stated inherited, redundant, or "
            "stronger-than-necessary hypothesis that this local proof does not need is "
            "not by itself a correctness error; it may be mentioned only in the rationale. "
            "Treat it as an error only when the target claims necessity, minimality, "
            "sharpness, or an equivalence that requires that hypothesis. Do not check "
            "other dimensions."
        ),
    },
    "computation": {
        "tool": "verify_correctness_computation",
        "label": "calculation",
        "pass_verdict": "calculation_correct",
        "fail_verdict": "calculation_incorrect",
        "focus_rule": "Only check all forms of computation and quantitative or formal manipulation, including but not limited to arithmetic, algebraic and symbolic transformations, analytic calculations, substitutions, simplifications, limits, derivatives, integrals, series, asymptotics, inequalities, estimates, interval bounds, numerical approximations, sign checks, monotonicity checks, boundary cases, and edge-case computations. Do not check logical or assumption-use errors unless the issue is itself a computation error.",
    },
    "logic": {
        "tool": "verify_correctness_logic",
        "label": "logic",
        "pass_verdict": "logic_correct",
        "fail_verdict": "logic_incorrect",
        "focus_rule": "Only check for logical errors and flaws. Do not check other kinds of errors unless they create a logical flaw.",
    },
}


def _bounded_review_count(review_count: int) -> int:
    """Keep verification useful without letting one tool call consume the whole run."""
    try:
        value = int(review_count)
    except (TypeError, ValueError):
        value = 3
    return max(1, min(value, len(REVIEWER_PROFILES)))


def _dimension_review_count(runtime: dict, explicit_count: int = 0) -> int:
    """Resolve the configured reviewer count for one verification dimension."""
    try:
        value = int(explicit_count or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        config = runtime.get("config") if isinstance(runtime, dict) else None
        agent_config = getattr(config, "agent", None)
        try:
            value = int(getattr(agent_config, "verification_dimension_review_count", 1))
        except (TypeError, ValueError):
            value = 1
    return max(1, min(value, max(len(items) for items in DIMENSION_REVIEWER_PROFILES.values())))


def _failure_review(*, reviewer_id: str, review_focus: str, reason: str) -> Dict[str, object]:
    """Return a schema-valid conservative failure review."""
    return {
        "reviewer_id": reviewer_id,
        "review_focus": review_focus,
        "verdict": "inconclusive",
        "logical_chain_complete": False,
        "theorem_use_valid": False,
        "assumptions_explicit": False,
        "calculations_valid": False,
        "premise_conclusion_match": False,
        "critical_errors": [],
        "gaps": [shorten(reason, 1500)],
        "hidden_assumptions": [],
        "citation_issues": [],
        "calculation_issues": [],
        "repair_hints": ["Run the verifier again with an available structured LLM reviewer."],
        "rationale": shorten(reason, 2200),
        "confidence": 0.0,
    }


def _failure_dimension_review(*, reviewer_id: str, dimension: str, review_focus: str, reason: str) -> Dict[str, object]:
    """Return a conservative schema-valid failure review for one single dimension."""
    return {
        "reviewer_id": reviewer_id,
        "dimension": dimension,
        "review_focus": review_focus,
        "verdict": "inconclusive",
        "error_count": 1,
        "errors": [shorten(reason, 1500)],
        "rationale": shorten(reason, 2200),
        "confidence": 0.0,
    }


def _normal_review_payload(payload: Dict[str, object], *, reviewer_id: str, review_focus: str) -> Dict[str, object]:
    """Normalize and validate one reviewer payload."""
    review = dict(payload or {})
    review["reviewer_id"] = str(review.get("reviewer_id") or reviewer_id)
    review["review_focus"] = str(review.get("review_focus") or review_focus)
    for key in [
        "critical_errors",
        "gaps",
        "hidden_assumptions",
        "citation_issues",
        "calculation_issues",
        "repair_hints",
    ]:
        value = review.get(key)
        if not isinstance(value, list):
            review[key] = [] if value in (None, "") else [str(value)]
        else:
            review[key] = [str(item) for item in value]
    for key in [
        "logical_chain_complete",
        "theorem_use_valid",
        "assumptions_explicit",
        "calculations_valid",
        "premise_conclusion_match",
    ]:
        if not isinstance(review.get(key), bool):
            review[key] = False
    if review.get("verdict") not in {"correct", "wrong", "inconclusive"}:
        review["verdict"] = "inconclusive"
    if not isinstance(review.get("confidence"), (int, float)) or isinstance(review.get("confidence"), bool):
        review["confidence"] = 0.0
    review["rationale"] = str(review.get("rationale") or "")
    validate_json_schema(review, PESSIMISTIC_REVIEW_SCHEMA)
    return review


def _normal_dimension_review_payload(
    payload: Dict[str, object],
    *,
    reviewer_id: str,
    dimension: str,
    review_focus: str,
) -> Dict[str, object]:
    """Normalize and validate one single-dimension reviewer payload."""
    review = dict(payload or {})
    review["reviewer_id"] = str(review.get("reviewer_id") or reviewer_id)
    review["dimension"] = str(review.get("dimension") or dimension)
    review["review_focus"] = str(review.get("review_focus") or review_focus)
    value = review.get("errors")
    if not isinstance(value, list):
        review["errors"] = [] if value in (None, "") else [str(value)]
    else:
        review["errors"] = [str(item) for item in value]
    if review.get("verdict") not in {"correct", "incorrect", "inconclusive"}:
        review["verdict"] = "inconclusive"
    try:
        review["error_count"] = max(0, int(review.get("error_count", len(review["errors"])) or 0))
    except (TypeError, ValueError):
        review["error_count"] = len(review["errors"])
    if review["error_count"] <= 0 and review["errors"]:
        review["error_count"] = len(review["errors"])
    if not isinstance(review.get("confidence"), (int, float)) or isinstance(review.get("confidence"), bool):
        review["confidence"] = 0.0
    review["rationale"] = str(review.get("rationale") or "")
    validate_json_schema(review, DIMENSION_REVIEW_SCHEMA)
    return review


def _provider_available(provider) -> bool:
    """Return True when the current provider can make structured review calls."""
    return provider is not None and not isinstance(provider, OfflineProvider) and hasattr(provider, "generate_structured")


def _require_verification_provider(provider) -> None:
    """Raise a fatal tool error when verification cannot call a structured provider."""
    if not _provider_available(provider):
        raise RuntimeError("verification provider is offline or unavailable")


def _progress_callback(runtime: dict) -> Optional[VerificationProgress]:
    callback = runtime.get("verification_progress") if isinstance(runtime, dict) else None
    return callback if callable(callback) else None


def _emit_verification_progress(
    progress: Optional[VerificationProgress],
    event: str,
    message: str,
    **payload: object,
) -> None:
    """Publish one verifier event without allowing UI failures to break proof checks."""
    if progress is None:
        return
    try:
        progress(
            {
                "event": event,
                "status": "running",
                "message": str(message or "")[:8_000],
                **payload,
            }
        )
    except Exception:
        pass


def _context_with_live_guidance(runtime: dict, context: str) -> str:
    """Apply guidance submitted between independent verification dimensions.

    An in-flight provider request is never interrupted. Newly submitted text is
    consumed immediately before the next dimension starts, then retained for
    the remaining dimensions in this verification pass.
    """
    provider = runtime.get("live_guidance_provider")
    new_items: List[str] = []
    if callable(provider):
        try:
            raw_items = provider()
        except Exception:
            raw_items = []
        if isinstance(raw_items, str):
            raw_items = [raw_items]
        new_items = [
            str(item).strip()[:4_000]
            for item in list(raw_items or [])[:20]
            if str(item).strip()
        ]

    history = runtime.setdefault("_verification_live_guidance_history", [])
    if not isinstance(history, list):
        history = []
        runtime["_verification_live_guidance_history"] = history
    history.extend(new_items)
    if new_items:
        _emit_verification_progress(
            _progress_callback(runtime),
            "live_guidance_applied",
            "用户追加引导已应用到下一项独立核验",
            reasoning_kind="live_guidance_applied",
            guidance_text="\n".join(new_items)[:8_000],
            guidance_count=len(new_items),
        )
    if not history:
        return str(context or "")
    guidance_block = "\n".join(
        "%d. %s" % (index, item)
        for index, item in enumerate(history, start=1)
    )
    return (
        "%s\n\n用户在本次核验过程中追加的要求（只约束核验方法，不作为数学证据）：\n%s"
        % (str(context or ""), guidance_block)
    ).strip()


def _streamed_structured_review(
    provider,
    *,
    system_prompt: str,
    messages: List[Dict[str, str]],
    response_schema: Dict[str, object],
    schema_name: str,
    progress: Optional[VerificationProgress],
    reviewer_id: str,
    dimension: str = "",
    verification_target: str = "",
) -> Dict[str, object]:
    """Run one structured review and relay coalesced reasoning deltas.

    Providers without structured streaming retain the original synchronous
    behavior.  JSON output deltas are deliberately not published because they
    are transport syntax; the validated verdict is emitted separately.
    """
    stream_method = getattr(provider, "stream_generate_structured", None)
    if progress is None or not callable(stream_method):
        return dict(
            provider.generate_structured(
                system_prompt=system_prompt,
                messages=messages,
                response_schema=response_schema,
                schema_name=schema_name,
            )
        )

    reasoning_parts: List[str] = []
    reasoning_length = 0
    output_started = False

    def flush_reasoning(*, force: bool = False) -> None:
        nonlocal reasoning_parts, reasoning_length
        if not reasoning_parts:
            return
        text = "".join(reasoning_parts)
        if not force and reasoning_length < 48 and not text.endswith(
            ("\n", "。", "！", "？", ".", "!", "?")
        ):
            return
        reasoning_parts = []
        reasoning_length = 0
        _emit_verification_progress(
            progress,
            "verification_reasoning_delta",
            text,
            reasoning_kind="verification_reasoning_delta",
            reasoning_delta=text[:8_000],
            reviewer_id=reviewer_id,
            dimension=dimension,
            dimension_label=DIMENSION_NAMES_ZH.get(dimension, "综合正确性"),
            verification_target=verification_target,
        )

    def on_event(event: ProviderStreamEvent) -> None:
        nonlocal reasoning_length, output_started
        event_type = str(getattr(event, "type", "") or "")
        text = str(getattr(event, "text", "") or "")
        if event_type == "reasoning_delta" and text:
            reasoning_parts.append(text)
            reasoning_length += len(text)
            flush_reasoning()
        elif event_type == "text_delta" and not output_started:
            output_started = True
            flush_reasoning(force=True)
            _emit_verification_progress(
                progress,
                "verification_structuring",
                "核验分析已完成，正在整理结构化核验结论",
                reasoning_kind="verification_structuring",
                reviewer_id=reviewer_id,
                dimension=dimension,
                dimension_label=DIMENSION_NAMES_ZH.get(
                    dimension, "综合正确性"
                ),
                verification_target=verification_target,
            )
        elif event_type == "response":
            flush_reasoning(force=True)
        elif event_type in {"stream_retry", "stream_fallback"}:
            flush_reasoning(force=True)
            notice = text or (
                "核验模型流中断，正在重试"
                if event_type == "stream_retry"
                else "核验模型流不可用，正在切换兼容请求"
            )
            _emit_verification_progress(
                progress,
                "verification_%s" % event_type,
                notice,
                reasoning_kind="verification_%s" % event_type,
                reviewer_id=reviewer_id,
                dimension=dimension,
                dimension_label=DIMENSION_NAMES_ZH.get(
                    dimension, "综合正确性"
                ),
                verification_target=verification_target,
                stream_notice=notice[:2_000],
            )

    try:
        result = stream_method(
            system_prompt=system_prompt,
            messages=messages,
            response_schema=response_schema,
            schema_name=schema_name,
            event_callback=on_event,
        )
        flush_reasoning(force=True)
        return dict(result)
    except TypeError as exc:
        # Third-party providers may expose an older same-named method without
        # the callback parameter. Preserve compatibility with their original
        # structured path instead of losing verification entirely.
        if "event_callback" not in str(exc):
            raise
        return dict(
            provider.generate_structured(
                system_prompt=system_prompt,
                messages=messages,
                response_schema=response_schema,
                schema_name=schema_name,
            )
        )


def _review_prompt(*, claim: str, proof: str, context: str, reviewer_id: str, review_focus: str) -> str:
    """Build an isolated reviewer prompt."""
    return (
        "You are one independent reviewer in Andy's pessimistic verification protocol.\n"
        "Write every user-visible rationale, error description, and conclusion in Simplified Chinese, "
        "even when the claim or proof is English. Preserve formulas and exact source attribution.\n"
        "Do not assume other reviewers will catch errors. Be adversarial and precise.\n"
        "Verdict policy:\n"
        "- Return correct only if the proof is complete and the focus area has no serious issue.\n"
        "- Return wrong if you find a fatal error, invalid citation, counterexample, or contradiction.\n"
        "- Return inconclusive if the proof lacks enough detail to establish correctness.\n\n"
        "Reviewer ID: {reviewer_id}\n"
        "Reviewer focus: {review_focus}\n\n"
        "Target claim:\n{claim}\n\n"
        "Proof or proof blueprint to audit:\n{proof}\n\n"
        "Additional context:\n{context}"
    ).format(
        reviewer_id=reviewer_id,
        review_focus=review_focus,
        claim=claim,
        proof=proof,
        context=context or "(none)",
    )


def _dimension_review_prompt(
    *,
    claim: str,
    proof: str,
    context: str,
    reviewer_id: str,
    review_focus: str,
    dimension: str,
) -> str:
    """Build an isolated one-dimension reviewer prompt."""
    focus_rule = DIMENSION_SPECS[dimension]["focus_rule"]
    return (
        "You are one independent reviewer in Andy's multidimensional correctness verification protocol.\n"
        "Write every user-visible rationale, error description, and conclusion in Simplified Chinese, "
        "even when the claim or proof is English. Preserve formulas and exact source attribution.\n"
        "Check exactly one dimension and ignore the others.\n"
        "Review the detailed solution process from beginning to end. If you find an error, record it and continue auditing the remaining steps.\n"
        "Verdict policy:\n"
        "- Return correct only if this dimension has no error at all.\n"
        "- Return incorrect if you find one or more errors in this dimension.\n"
        "- Return inconclusive if the proof lacks enough detail to establish correctness even for this single dimension.\n\n"
        "Reviewer ID: {reviewer_id}\n"
        "Dimension: {dimension}\n"
        "Reviewer focus: {review_focus}\n"
        "Dimension rule: {focus_rule}\n\n"
        "Target claim:\n{claim}\n\n"
        "Solution process or proof blueprint to audit:\n{proof}\n\n"
        "Additional context:\n{context}"
    ).format(
        reviewer_id=reviewer_id,
        dimension=dimension,
        review_focus=review_focus,
        focus_rule=focus_rule,
        claim=claim,
        proof=proof,
        context=context or "(none)",
    )


def _bounded_verification_inputs(claim: str, proof: str, context: str) -> Tuple[str, str, str]:
    """Bound verifier inputs by one total budget, without fixed per-field quotas."""
    bounded_claim = str(claim or "")
    bounded_proof = str(proof or "")
    bounded_context = str(context or "")

    def total_tokens() -> int:
        return (
            estimate_token_count(bounded_claim)
            + estimate_token_count(bounded_proof)
            + estimate_token_count(bounded_context)
        )

    if total_tokens() <= VERIFICATION_INPUT_TOKEN_BUDGET:
        return bounded_claim, bounded_proof, bounded_context

    context_budget = max(
        0,
        VERIFICATION_INPUT_TOKEN_BUDGET
        - estimate_token_count(bounded_claim)
        - estimate_token_count(bounded_proof),
    )
    bounded_context = trim_text_to_token_budget(bounded_context, context_budget, marker="")
    if total_tokens() <= VERIFICATION_INPUT_TOKEN_BUDGET:
        return bounded_claim, bounded_proof, bounded_context

    proof_budget = max(
        0,
        VERIFICATION_INPUT_TOKEN_BUDGET
        - estimate_token_count(bounded_claim)
        - estimate_token_count(bounded_context),
    )
    bounded_proof = trim_text_to_token_budget(bounded_proof, proof_budget, marker="")
    if total_tokens() <= VERIFICATION_INPUT_TOKEN_BUDGET:
        return bounded_claim, bounded_proof, bounded_context

    claim_budget = max(
        0,
        VERIFICATION_INPUT_TOKEN_BUDGET
        - estimate_token_count(bounded_proof)
        - estimate_token_count(bounded_context),
    )
    bounded_claim = trim_text_to_token_budget(bounded_claim, claim_budget, marker="")
    return bounded_claim, bounded_proof, bounded_context


def _run_one_review(
    provider,
    *,
    claim: str,
    proof: str,
    context: str,
    reviewer_id: str,
    review_focus: str,
    progress: Optional[VerificationProgress] = None,
) -> Dict[str, object]:
    """Run one independent structured review, falling back conservatively on errors."""
    if not _provider_available(provider):
        return _failure_review(
            reviewer_id=reviewer_id,
            review_focus=review_focus,
            reason="No structured LLM provider is available for independent pessimistic verification.",
        )
    bounded_claim, bounded_proof, bounded_context = _bounded_verification_inputs(claim, proof, context)
    try:
        payload = _streamed_structured_review(
            provider,
            system_prompt=(
                "You are an independent mathematical proof reviewer. "
                "You must return only a JSON object matching the supplied schema. "
                "Be pessimistic: incomplete proof detail is inconclusive, not correct. "
                "All user-visible text fields must be in Simplified Chinese."
            ),
            messages=[
                {
                    "role": "user",
                    "content": _review_prompt(
                        claim=bounded_claim,
                        proof=bounded_proof,
                        context=bounded_context,
                        reviewer_id=reviewer_id,
                        review_focus=review_focus,
                    ),
                }
            ],
            response_schema=PESSIMISTIC_REVIEW_SCHEMA,
            schema_name="pessimistic_verification_review",
            progress=progress,
            reviewer_id=reviewer_id,
            verification_target=shorten(bounded_claim, 1_000),
        )
        return _normal_review_payload(dict(payload), reviewer_id=reviewer_id, review_focus=review_focus)
    except Exception as exc:
        raise RuntimeError("verification provider is offline or unavailable: %s" % exc)


def _run_one_dimension_review(
    provider,
    *,
    claim: str,
    proof: str,
    context: str,
    reviewer_id: str,
    review_focus: str,
    dimension: str,
    progress: Optional[VerificationProgress] = None,
) -> Dict[str, object]:
    """Run one independent structured review for a single verification dimension."""
    if not _provider_available(provider):
        return _failure_dimension_review(
            reviewer_id=reviewer_id,
            dimension=dimension,
            review_focus=review_focus,
            reason="No structured LLM provider is available for independent multidimensional verification.",
        )
    bounded_claim, bounded_proof, bounded_context = _bounded_verification_inputs(claim, proof, context)
    try:
        payload = _streamed_structured_review(
            provider,
            system_prompt=(
                "You are an independent mathematical reviewer. "
                "You must return only a JSON object matching the supplied schema. "
                "Check only the assigned dimension and be pessimistic: incomplete detail is inconclusive. "
                "All user-visible text fields must be in Simplified Chinese."
            ),
            messages=[
                {
                    "role": "user",
                    "content": _dimension_review_prompt(
                        claim=bounded_claim,
                        proof=bounded_proof,
                        context=bounded_context,
                        reviewer_id=reviewer_id,
                        review_focus=review_focus,
                        dimension=dimension,
                    ),
                }
            ],
            response_schema=DIMENSION_REVIEW_SCHEMA,
            schema_name="verify_correctness_dimension_review",
            progress=progress,
            reviewer_id=reviewer_id,
            dimension=dimension,
            verification_target=shorten(bounded_claim, 1_000),
        )
        return _normal_dimension_review_payload(
            dict(payload),
            reviewer_id=reviewer_id,
            dimension=dimension,
            review_focus=review_focus,
        )
    except Exception as exc:
        raise RuntimeError("verification provider is offline or unavailable: %s" % exc)


def _dedupe(items: List[object]) -> List[str]:
    """Deduplicate strings while preserving order."""
    seen = set()
    result = []
    for item in items:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _review_failed(review: Dict[str, object]) -> bool:
    """Apply Andy's pessimistic aggregate policy to one review."""
    if review.get("verdict") != "correct":
        return True
    if any(review.get(key) for key in ["critical_errors", "gaps", "hidden_assumptions", "citation_issues", "calculation_issues"]):
        return True
    for key in [
        "logical_chain_complete",
        "theorem_use_valid",
        "assumptions_explicit",
        "calculations_valid",
        "premise_conclusion_match",
    ]:
        if review.get(key) is not True:
            return True
    return False


def _dimension_review_failed(review: Dict[str, object]) -> bool:
    """Apply pessimistic any-error semantics to one dimension review."""
    if review.get("verdict") != "correct":
        return True
    if int(review.get("error_count", 0) or 0) > 0:
        return True
    if list(review.get("errors") or []):
        return True
    return False


def _aggregate_reviews(*, claim: str, project_slug: str, reviews: List[Dict[str, object]]) -> Dict[str, object]:
    """Aggregate independent reviews with the any-failure rule."""
    failed_reviewers = [str(review["reviewer_id"]) for review in reviews if _review_failed(review)]
    passed = not failed_reviewers
    critical_errors = _dedupe([item for review in reviews for item in list(review.get("critical_errors") or [])])
    gaps = _dedupe([item for review in reviews for item in list(review.get("gaps") or [])])
    hidden_assumptions = _dedupe([item for review in reviews for item in list(review.get("hidden_assumptions") or [])])
    citation_issues = _dedupe([item for review in reviews for item in list(review.get("citation_issues") or [])])
    calculation_issues = _dedupe([item for review in reviews for item in list(review.get("calculation_issues") or [])])
    repair_hints = _dedupe([item for review in reviews for item in list(review.get("repair_hints") or [])])
    summary = (
        "对抗式核验通过：所有独立核验器均判定正确，且没有未解决的问题。"
        if passed
        else "对抗式核验未通过：%s 个核验器发现错误、缺口或无法确认的证据。"
        % len(failed_reviewers)
    )
    result = {
        "tool": "pessimistic_verify",
        "status": "completed",
        "passed": passed,
        "overall_verdict": "passed" if passed else "failed",
        "failure_policy": "Any reviewer with verdict other than correct, or any unresolved issue field, fails the aggregate.",
        "review_count": len(reviews),
        "failed_reviewers": failed_reviewers,
        "claim": shorten(claim, 5900),
        "project_slug": project_slug,
        "reviewed_at": utc_now(),
        "reviews": reviews,
        "critical_errors": critical_errors,
        "gaps": gaps,
        "hidden_assumptions": hidden_assumptions,
        "citation_issues": citation_issues,
        "calculation_issues": calculation_issues,
        "repair_hints": repair_hints,
        "summary": summary,
    }
    validate_json_schema(result, PESSIMISTIC_VERIFICATION_RESULT_SCHEMA)
    return result


def _aggregate_dimension_reviews(
    *,
    dimension: str,
    claim: str,
    project_slug: str,
    reviews: List[Dict[str, object]],
    scope: str,
    blueprint_path: str,
) -> Dict[str, object]:
    """Aggregate one correctness dimension using the any-non-correct-is-failure rule."""
    spec = DIMENSION_SPECS[dimension]
    failed_reviewers = [str(review["reviewer_id"]) for review in reviews if _dimension_review_failed(review)]
    passed = not failed_reviewers
    errors = _dedupe([item for review in reviews for item in list(review.get("errors") or [])])
    result = {
        "tool": spec["tool"],
        "dimension": dimension,
        "status": "completed",
        "passed": passed,
        "overall_verdict": spec["pass_verdict"] if passed else spec["fail_verdict"],
        "failure_policy": "Run the configured independent reviewer count for this dimension; any reviewer that is not correct, or any recorded error, fails the dimension.",
        "review_count": len(reviews),
        "failed_reviewers": failed_reviewers,
        "claim": shorten(claim, 5900),
        "project_slug": project_slug,
        "reviewed_at": utc_now(),
        "scope": str(scope or "intermediate"),
        "blueprint_path": str(blueprint_path or ""),
        "reviews": reviews,
        "errors": errors,
        "summary": (
            "%s核验通过：所有独立核验器均未发现该维度的错误。"
            % DIMENSION_NAMES_ZH[dimension]
            if passed
            else "%s核验未通过：至少一个核验器发现问题或无法确认正确性。"
            % DIMENSION_NAMES_ZH[dimension]
        ),
    }
    validate_json_schema(result, DIMENSION_RESULT_SCHEMA)
    return result


def _collect_dimension_reviews(
    provider,
    *,
    claim: str,
    proof: str,
    context: str,
    dimension: str,
    review_count: int = 1,
    progress: Optional[VerificationProgress] = None,
) -> List[Dict[str, object]]:
    """Run bounded independent reviews for one correctness dimension."""
    reviews = []
    verification_target = shorten(str(claim), 1_000)
    count = max(1, min(int(review_count or 1), len(DIMENSION_REVIEWER_PROFILES[dimension])))
    for reviewer_id, review_focus in DIMENSION_REVIEWER_PROFILES[dimension][:count]:
        _emit_verification_progress(
            progress,
            "verification_reviewer_started",
            "正在核验：%s" % DIMENSION_NAMES_ZH[dimension],
            reasoning_kind="verification_reviewer_started",
            reviewer_id=reviewer_id,
            dimension=dimension,
            dimension_label=DIMENSION_NAMES_ZH[dimension],
            verification_target=verification_target,
        )
        reviews.append(
            _run_one_dimension_review(
                provider,
                claim=claim,
                proof=proof,
                context=context,
                reviewer_id=reviewer_id,
                review_focus=review_focus,
                dimension=dimension,
                progress=progress,
            )
        )
        review = reviews[-1]
        errors = [
            str(item)
            for item in list(review.get("errors") or [])[:8]
            if str(item).strip()
        ]
        _emit_verification_progress(
            progress,
            "verification_reviewer_completed",
            "完成%s核验：%s"
            % (
                DIMENSION_NAMES_ZH[dimension],
                str(review.get("verdict") or "inconclusive"),
            ),
            reasoning_kind="verification_reviewer_completed",
            reviewer_id=reviewer_id,
            dimension=dimension,
            dimension_label=DIMENSION_NAMES_ZH[dimension],
            verification_verdict=str(review.get("verdict") or ""),
            verification_rationale=str(review.get("rationale") or "")[:8_000],
            verification_errors=errors,
            verification_target=verification_target,
        )
    return reviews


def pessimistic_verify(
    runtime: dict,
    claim: str,
    proof: str,
    context: str = "",
    project_slug: str = "",
    review_count: int = 3,
    scope: str = "intermediate",
    blueprint_path: str = "",
) -> Dict[str, object]:
    """Run independent LLM reviews and fail if any reviewer objects."""
    resolved_project = str(project_slug or runtime.get("project_slug") or "general")
    provider = runtime.get("provider")
    progress = _progress_callback(runtime)
    _require_verification_provider(provider)
    count = _bounded_review_count(review_count)
    reviews = []
    verification_target = shorten(str(claim), 1_000)
    for reviewer_id, review_focus in REVIEWER_PROFILES[:count]:
        _emit_verification_progress(
            progress,
            "verification_reviewer_started",
            "正在进行综合对抗核验：%s" % reviewer_id,
            reasoning_kind="verification_reviewer_started",
            reviewer_id=reviewer_id,
            dimension="overall",
            dimension_label="综合正确性",
            verification_target=verification_target,
        )
        reviews.append(
            _run_one_review(
                provider,
                claim=str(claim),
                proof=str(proof),
                context=str(context or ""),
                reviewer_id=reviewer_id,
                review_focus=review_focus,
                progress=progress,
            )
        )
    result = _aggregate_reviews(claim=str(claim), project_slug=resolved_project, reviews=reviews)
    result["scope"] = str(scope or "intermediate")
    result["blueprint_path"] = str(blueprint_path or "")
    return result


def verify_correctness_assumption(
    runtime: dict,
    claim: str,
    proof: str,
    context: str = "",
    project_slug: str = "",
    scope: str = "intermediate",
    blueprint_path: str = "",
    review_count: int = 0,
) -> Dict[str, object]:
    """Run the assumption-usage dimension of the multidimensional verifier."""
    resolved_project = str(project_slug or runtime.get("project_slug") or "general")
    provider = runtime.get("provider") if bool(runtime.get("verification_provider_inherit_from_main", True)) else (runtime.get("verification_provider") or runtime.get("provider"))
    progress = _progress_callback(runtime)
    _require_verification_provider(provider)
    count = _dimension_review_count(runtime, review_count)
    reviews = _collect_dimension_reviews(
        provider,
        claim=str(claim),
        proof=str(proof),
        context=str(context or ""),
        dimension="assumption",
        review_count=count,
        progress=progress,
    )
    return _aggregate_dimension_reviews(
        dimension="assumption",
        claim=str(claim),
        project_slug=resolved_project,
        reviews=reviews,
        scope=str(scope or "intermediate"),
        blueprint_path=str(blueprint_path or ""),
    )


def verify_correctness_computation(
    runtime: dict,
    claim: str,
    proof: str,
    context: str = "",
    project_slug: str = "",
    scope: str = "intermediate",
    blueprint_path: str = "",
    review_count: int = 0,
) -> Dict[str, object]:
    """Run the calculation-error dimension of the multidimensional verifier."""
    resolved_project = str(project_slug or runtime.get("project_slug") or "general")
    provider = runtime.get("provider") if bool(runtime.get("verification_provider_inherit_from_main", True)) else (runtime.get("verification_provider") or runtime.get("provider"))
    progress = _progress_callback(runtime)
    _require_verification_provider(provider)
    count = _dimension_review_count(runtime, review_count)
    reviews = _collect_dimension_reviews(
        provider,
        claim=str(claim),
        proof=str(proof),
        context=str(context or ""),
        dimension="computation",
        review_count=count,
        progress=progress,
    )
    return _aggregate_dimension_reviews(
        dimension="computation",
        claim=str(claim),
        project_slug=resolved_project,
        reviews=reviews,
        scope=str(scope or "intermediate"),
        blueprint_path=str(blueprint_path or ""),
    )


def verify_correctness_logic(
    runtime: dict,
    claim: str,
    proof: str,
    context: str = "",
    project_slug: str = "",
    scope: str = "intermediate",
    blueprint_path: str = "",
    review_count: int = 0,
) -> Dict[str, object]:
    """Run the logical-flaw dimension of the multidimensional verifier."""
    resolved_project = str(project_slug or runtime.get("project_slug") or "general")
    provider = runtime.get("provider") if bool(runtime.get("verification_provider_inherit_from_main", True)) else (runtime.get("verification_provider") or runtime.get("provider"))
    progress = _progress_callback(runtime)
    _require_verification_provider(provider)
    count = _dimension_review_count(runtime, review_count)
    reviews = _collect_dimension_reviews(
        provider,
        claim=str(claim),
        proof=str(proof),
        context=str(context or ""),
        dimension="logic",
        review_count=count,
        progress=progress,
    )
    return _aggregate_dimension_reviews(
        dimension="logic",
        claim=str(claim),
        project_slug=resolved_project,
        reviews=reviews,
        scope=str(scope or "intermediate"),
        blueprint_path=str(blueprint_path or ""),
    )


def verify_overall(
    runtime: dict,
    claim: str,
    proof: str,
    context: str = "",
    project_slug: str = "",
    scope: str = "intermediate",
    blueprint_path: str = "",
    review_count: int = 0,
) -> Dict[str, object]:
    """Run all three correctness dimensions and pass only if all pass."""
    verification_provider = (
        runtime.get("provider")
        if bool(runtime.get("verification_provider_inherit_from_main", True))
        else (runtime.get("verification_provider") or runtime.get("provider"))
    )
    handoff_marker = (
        verification_provider.handoff_count()
        if callable(getattr(verification_provider, "handoff_count", None))
        else 0
    )
    progress = _progress_callback(runtime)
    resolved_project = str(project_slug or runtime.get("project_slug") or "general")
    resolved_scope = str(scope or "intermediate")
    resolved_blueprint = str(blueprint_path or "")
    count = _dimension_review_count(runtime, review_count)
    verification_target = shorten(str(claim), 1_000)
    _emit_verification_progress(
        progress,
        "verification_started",
        "独立核验开始：将依次检查前提、计算和逻辑",
        reasoning_kind="verification_started",
        verification_dimensions=[
            DIMENSION_NAMES_ZH["assumption"],
            DIMENSION_NAMES_ZH["computation"],
            DIMENSION_NAMES_ZH["logic"],
        ],
        verification_target=verification_target,
    )
    assumption_result = verify_correctness_assumption(
        runtime,
        claim=str(claim),
        proof=str(proof),
        context=_context_with_live_guidance(runtime, str(context or "")),
        project_slug=resolved_project,
        scope=resolved_scope,
        blueprint_path=resolved_blueprint,
        review_count=count,
    )
    computation_result = verify_correctness_computation(
        runtime,
        claim=str(claim),
        proof=str(proof),
        context=_context_with_live_guidance(runtime, str(context or "")),
        project_slug=resolved_project,
        scope=resolved_scope,
        blueprint_path=resolved_blueprint,
        review_count=count,
    )
    logic_result = verify_correctness_logic(
        runtime,
        claim=str(claim),
        proof=str(proof),
        context=_context_with_live_guidance(runtime, str(context or "")),
        project_slug=resolved_project,
        scope=resolved_scope,
        blueprint_path=resolved_blueprint,
        review_count=count,
    )
    passed = bool(assumption_result.get("passed")) and bool(computation_result.get("passed")) and bool(logic_result.get("passed"))
    repair_targets = _dedupe(
        list(assumption_result.get("errors") or [])
        + list(computation_result.get("errors") or [])
        + list(logic_result.get("errors") or [])
    )
    if not passed:
        if not assumption_result.get("passed"):
            repair_targets.append("assumption_usage")
        if not computation_result.get("passed"):
            repair_targets.append("calculation")
        if not logic_result.get("passed"):
            repair_targets.append("logic")
        repair_targets = _dedupe(repair_targets)
    result = {
        "tool": "verify_overall",
        "status": "completed",
        "passed": passed,
        "overall_verdict": "correct" if passed else "incorrect",
        "failure_policy": "verify_overall always runs assumption, computation, and logic verification; all three dimensions must pass under pessimistic any-reviewer failure semantics.",
        "claim": shorten(str(claim), 5900),
        "project_slug": resolved_project,
        "reviewed_at": utc_now(),
        "scope": resolved_scope,
        "blueprint_path": resolved_blueprint,
        "assumption_result": assumption_result,
        "computation_result": computation_result,
        "logic_result": logic_result,
        "repair_targets": repair_targets,
        "summary": (
            "整体验证通过：前提使用、计算正确性与逻辑正确性均通过核验。"
            if passed
            else "整体验证未通过：前提使用、计算正确性或逻辑正确性中至少一项未通过。"
        ),
    }
    validate_json_schema(result, OVERALL_VERIFICATION_RESULT_SCHEMA)
    handoffs_since = getattr(verification_provider, "handoffs_since", None)
    if callable(handoffs_since):
        verification_handoffs = handoffs_since(handoff_marker)
        if verification_handoffs:
            result["verification_handoffs"] = verification_handoffs
    _emit_verification_progress(
        progress,
        "verification_completed",
        "独立核验完成：%s" % ("通过" if passed else "未通过"),
        reasoning_kind="verification_completed",
        verification_passed=passed,
        verification_verdict=str(result["overall_verdict"]),
        verification_conclusion=str(result["summary"]),
        verification_errors=[
            str(item) for item in repair_targets[:12] if str(item).strip()
        ],
        verification_target=verification_target,
    )
    return result
