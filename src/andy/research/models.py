"""Typed records used by Andy's research pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


PROOF_STRATEGIES = ("dag", "deep_research")
EFFECTIVE_PROOF_STRATEGIES = (*PROOF_STRATEGIES, "legacy", "compat")
TARGET_QUESTION_DIFFICULTIES = ("simple", "standard", "research")


def normalize_proof_strategy(value: object) -> str:
    """Return one supported per-run proof strategy or raise a clear error."""

    strategy = str(value or "dag").strip().lower() or "dag"
    if strategy not in PROOF_STRATEGIES:
        raise ValueError(
            "proof_strategy must be one of: %s" % ", ".join(PROOF_STRATEGIES)
        )
    return strategy


def normalize_target_question_difficulty(value: object) -> str:
    """Return one supported new-question target difficulty.

    This is deliberately separate from the original problem's measured
    complexity profile.  It expresses what the researcher wants Andy to
    generate after the original problem has been solved and verified.
    """

    difficulty = str(value or "research").strip().lower() or "research"
    if difficulty not in TARGET_QUESTION_DIFFICULTIES:
        raise ValueError(
            "target_question_difficulty must be one of: %s"
            % ", ".join(TARGET_QUESTION_DIFFICULTIES)
        )
    return difficulty


def _string_list(value: object) -> List[str]:
    """Return a defensive string-list projection for persisted JSON values."""
    return [str(item) for item in list(value or [])]


def _dict_list(value: object) -> List[Dict[str, object]]:
    """Return only dictionary items from a persisted JSON array."""
    return [dict(item) for item in list(value or []) if isinstance(item, dict)]


def _string_dict(value: object) -> Dict[str, str]:
    """Return a defensive string-to-string projection for persisted maps."""
    if not isinstance(value, dict):
        return {}
    return {
        str(key): str(item)
        for key, item in value.items()
    }


@dataclass(frozen=True)
class EvidenceSource:
    """One external or user-provided source used by a research run."""

    title: str
    url: str = ""
    snippet: str = ""
    source_type: str = "reference"
    source_id: str = ""


@dataclass(frozen=True)
class ReferenceDocumentInput:
    """One user-supplied reference paper kept separate from the main material."""

    source_id: str
    name: str
    text: str
    size_bytes: int = 0
    content_type: str = ""

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "ReferenceDocumentInput":
        """Rebuild a reference input from persisted or API-normalized JSON."""
        source = dict(payload or {})
        return cls(
            source_id=str(source.get("source_id") or ""),
            name=str(source.get("name") or ""),
            text=str(source.get("text") or ""),
            size_bytes=int(source.get("size_bytes", 0) or 0),
            content_type=str(source.get("content_type") or ""),
        )


@dataclass
class ReferencePaperAnalysis:
    """Bounded structured analysis of one user-supplied reference paper."""

    source_id: str
    source_name: str
    title: str
    summary: str
    main_results: List[str] = field(default_factory=list)
    methods: List[str] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    open_directions: List[str] = field(default_factory=list)
    relation_to_main: str = ""
    size_bytes: int = 0
    content_type: str = ""
    character_count: int = 0

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "ReferencePaperAnalysis":
        """Rebuild one analysis while tolerating fields absent from old runs."""
        source = dict(payload or {})
        return cls(
            source_id=str(source.get("source_id") or ""),
            source_name=str(source.get("source_name") or ""),
            title=str(source.get("title") or ""),
            summary=str(source.get("summary") or ""),
            main_results=_string_list(source.get("main_results")),
            methods=_string_list(source.get("methods")),
            assumptions=_string_list(source.get("assumptions")),
            limitations=_string_list(source.get("limitations")),
            open_directions=_string_list(source.get("open_directions")),
            relation_to_main=str(source.get("relation_to_main") or ""),
            size_bytes=int(source.get("size_bytes", 0) or 0),
            content_type=str(source.get("content_type") or ""),
            character_count=int(source.get("character_count", 0) or 0),
        )


@dataclass
class LiteratureRelation:
    """One evidence-backed relation between two materials in the corpus."""

    from_source_id: str
    to_source_id: str
    relation_type: str
    explanation: str
    evidence: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "LiteratureRelation":
        """Rebuild one relation while tolerating old or partial JSON."""
        source = dict(payload or {})
        return cls(
            from_source_id=str(source.get("from_source_id") or ""),
            to_source_id=str(source.get("to_source_id") or ""),
            relation_type=str(source.get("relation_type") or ""),
            explanation=str(source.get("explanation") or ""),
            evidence=_string_list(source.get("evidence")),
        )


@dataclass
class LiteratureSynthesis:
    """Cross-paper synthesis persisted for generation, scoring, and re-scoring."""

    overview: str = ""
    common_themes: List[str] = field(default_factory=list)
    differences: List[str] = field(default_factory=list)
    complementary_connections: List[str] = field(default_factory=list)
    research_gaps: List[str] = field(default_factory=list)
    candidate_directions: List[str] = field(default_factory=list)
    relations: List[LiteratureRelation] = field(default_factory=list)
    related_literature: List[Dict[str, object]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: object) -> "LiteratureSynthesis":
        """Rebuild a synthesis and accept empty values from pre-literature runs."""
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return cls()
        source = dict(payload)
        related_literature = []
        for item in _dict_list(source.get("related_literature")):
            related_literature.append(
                {
                    "source_id": str(item.get("source_id") or ""),
                    "title": str(item.get("title") or ""),
                    "url": str(item.get("url") or ""),
                    "summary": str(item.get("summary") or ""),
                    "relation_to_corpus": str(
                        item.get("relation_to_corpus") or ""
                    ),
                    "difference": str(item.get("difference") or ""),
                    "caveat": str(item.get("caveat") or ""),
                }
            )
        return cls(
            overview=str(source.get("overview") or ""),
            common_themes=_string_list(source.get("common_themes")),
            differences=_string_list(source.get("differences")),
            complementary_connections=_string_list(
                source.get("complementary_connections")
            ),
            research_gaps=_string_list(source.get("research_gaps")),
            candidate_directions=_string_list(source.get("candidate_directions")),
            relations=[
                LiteratureRelation.from_dict(item)
                for item in _dict_list(source.get("relations"))
            ],
            related_literature=related_literature,
        )


@dataclass
class SuppliedAnswerLocator:
    """Model-proposed source coordinates; never the answer text itself."""

    answer_present: bool = False
    answer_kind: str = "none"
    main_result: bool = False
    theorem_page: int = 0
    answer_start_page: int = 0
    answer_end_page: int = 0
    start_anchor: str = ""
    end_anchor: str = ""
    supporting_page_ranges: List[Dict[str, object]] = field(default_factory=list)
    has_continuation: bool = False
    complete: bool = False
    confidence: float = 0.0
    explanation: str = ""
    incompleteness_reason: str = ""
    window_id: str = ""

    @classmethod
    def from_dict(cls, payload: object) -> "SuppliedAnswerLocator":
        source = dict(payload or {}) if isinstance(payload, dict) else {}
        return cls(
            answer_present=bool(source.get("answer_present")),
            answer_kind=str(source.get("answer_kind") or "none"),
            main_result=bool(source.get("main_result")),
            theorem_page=max(0, int(source.get("theorem_page", 0) or 0)),
            answer_start_page=max(
                0, int(source.get("answer_start_page", 0) or 0)
            ),
            answer_end_page=max(0, int(source.get("answer_end_page", 0) or 0)),
            start_anchor=str(source.get("start_anchor") or ""),
            end_anchor=str(source.get("end_anchor") or ""),
            supporting_page_ranges=_dict_list(
                source.get("supporting_page_ranges")
            ),
            has_continuation=bool(source.get("has_continuation")),
            complete=bool(source.get("complete")),
            confidence=max(0.0, min(1.0, float(source.get("confidence", 0) or 0))),
            explanation=str(source.get("explanation") or ""),
            incompleteness_reason=str(
                source.get("incompleteness_reason") or ""
            ),
            window_id=str(source.get("window_id") or ""),
        )


@dataclass
class AnswerExtractionStatus:
    """Durable state and provenance for one supplied-answer extraction."""

    status: str = "not_applicable"
    source_name: str = ""
    answer_kind: str = "none"
    page_ranges: List[Dict[str, object]] = field(default_factory=list)
    anchors: Dict[str, str] = field(default_factory=dict)
    complete: bool = False
    failure_reason: str = ""
    confidence: float = 0.0
    translation_performed: bool = False
    translation_complete: bool = False
    source_hash: str = ""
    extraction_attempts: int = 0
    extraction_history: List[Dict[str, object]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: object) -> "AnswerExtractionStatus":
        source = dict(payload or {}) if isinstance(payload, dict) else {}
        return cls(
            status=str(source.get("status") or "not_applicable"),
            source_name=str(source.get("source_name") or ""),
            answer_kind=str(source.get("answer_kind") or "none"),
            page_ranges=_dict_list(source.get("page_ranges")),
            anchors=_string_dict(source.get("anchors")),
            complete=bool(source.get("complete")),
            failure_reason=str(source.get("failure_reason") or ""),
            confidence=max(0.0, min(1.0, float(source.get("confidence", 0) or 0))),
            translation_performed=bool(source.get("translation_performed")),
            translation_complete=bool(source.get("translation_complete")),
            source_hash=str(source.get("source_hash") or ""),
            extraction_attempts=max(
                0, int(source.get("extraction_attempts", 0) or 0)
            ),
            extraction_history=_dict_list(source.get("extraction_history")),
        )


@dataclass
class InitialAnswerAttempt:
    """One immutable answer/proof revision paired with its exact certificate."""

    attempt_id: str
    origin: str
    answer: str
    proof: str
    source_answer_raw: str = ""
    verification: Dict[str, object] = field(default_factory=dict)
    created_at: str = ""
    source_page_ranges: List[Dict[str, object]] = field(default_factory=list)
    source_anchors: Dict[str, str] = field(default_factory=dict)
    extraction_complete: bool = True
    extraction_failure_reason: str = ""
    translation_performed: bool = False

    @classmethod
    def from_dict(cls, payload: object) -> "InitialAnswerAttempt":
        source = dict(payload or {}) if isinstance(payload, dict) else {}
        return cls(
            attempt_id=str(source.get("attempt_id") or ""),
            origin=str(source.get("origin") or "generated"),
            answer=str(source.get("answer") or ""),
            proof=str(source.get("proof") or ""),
            source_answer_raw=str(source.get("source_answer_raw") or ""),
            verification=dict(source.get("verification") or {}),
            created_at=str(source.get("created_at") or ""),
            source_page_ranges=_dict_list(source.get("source_page_ranges")),
            source_anchors=_string_dict(source.get("source_anchors")),
            extraction_complete=bool(
                source.get("extraction_complete", True)
            ),
            extraction_failure_reason=str(
                source.get("extraction_failure_reason") or ""
            ),
            translation_performed=bool(source.get("translation_performed")),
        )


@dataclass
class ResearchInput:
    """User input for one end-to-end Andy research run."""

    problem: str = ""
    provided_answer: str = ""
    source_text: str = ""
    source_name: str = ""
    source_document: Dict[str, object] = field(default_factory=dict)
    project_slug: str = "general"
    max_simplifications: int = 2
    research_instructions: str = ""
    question_direction_prompt: str = ""
    target_question_difficulty: str = "research"
    reference_documents: List[ReferenceDocumentInput] = field(default_factory=list)
    proof_strategy: str = "dag"


@dataclass
class InitialAnswerResult:
    """Answer handling for the user's original problem."""

    problem: str
    answer_origin: str
    answer: str
    proof: str
    methods: List[str] = field(default_factory=list)
    sources_used: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    verification: Dict[str, object] = field(default_factory=dict)
    corrected_answer: str = ""
    corrected_proof: str = ""
    correction_verification: Dict[str, object] = field(default_factory=dict)
    source_answer_raw: str = ""
    answer_zh: str = ""
    source_page_ranges: List[Dict[str, object]] = field(default_factory=list)
    source_anchors: Dict[str, str] = field(default_factory=dict)
    extraction_complete: bool = False
    extraction_failure_reason: str = ""
    translation_performed: bool = False
    answer_extraction: AnswerExtractionStatus = field(
        default_factory=AnswerExtractionStatus
    )
    attempts: List[InitialAnswerAttempt] = field(default_factory=list)
    active_attempt_id: str = ""

    @property
    def active_attempt(self) -> Optional[InitialAnswerAttempt]:
        """Return the latest passed attempt, otherwise the latest diagnostic."""

        for attempt in reversed(self.attempts):
            if attempt.verification.get("passed") and attempt.answer:
                return attempt
        return self.attempts[-1] if self.attempts else None

    @property
    def passed(self) -> bool:
        return bool(
            any(item.verification.get("passed") for item in self.attempts)
            or self.verification.get("passed")
            or self.correction_verification.get("passed")
        )

    @property
    def research_answer(self) -> str:
        """Return the strongest answer that may be used by later research stages."""
        active = self.active_attempt
        if active is not None and active.verification.get("passed"):
            return active.answer
        if self.correction_verification.get("passed") and self.corrected_answer:
            return self.corrected_answer
        if self.verification.get("passed"):
            return self.answer
        return ""

    @property
    def research_proof(self) -> str:
        """Return the proof paired with :attr:`research_answer`."""
        active = self.active_attempt
        if active is not None and active.verification.get("passed"):
            return active.proof
        if self.correction_verification.get("passed") and self.corrected_proof:
            return self.corrected_proof
        if self.verification.get("passed"):
            return self.proof
        return ""


@dataclass
class QuestionScore:
    """Research-value score for one candidate question."""

    candidate_id: str
    question: str
    importance: float
    originality: float
    feasibility: float
    coherence: float
    total: float
    passed: bool
    is_existing_rewrite: bool
    is_simple_patchwork: bool
    has_feasible_method: bool
    rationale: str
    importance_reason: str = ""
    originality_reason: str = ""
    feasibility_reason: str = ""
    coherence_reason: str = ""
    plausible_methods: List[str] = field(default_factory=list)
    feasible_methods: List[str] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)
    required_refinements: List[str] = field(default_factory=list)
    modification_instructions: List[str] = field(default_factory=list)
    gate_failures: List[str] = field(default_factory=list)
    motivation: str = ""
    relation_to_input: str = ""
    novelty_claim: str = ""
    selected: bool = False
    revision: int = 0
    score_contract_version: str = "v1"
    literature_grounding: float = 0.0
    literature_grounding_reason: str = ""
    has_specific_literature_basis: bool = False
    literature_evidence: List[str] = field(default_factory=list)
    literature_links: List[Dict[str, object]] = field(default_factory=list)
    closest_prior_work: str = ""
    literature_caveats: List[str] = field(default_factory=list)
    has_single_research_objective: bool = True
    # A score without this field predates target-difficulty support and used
    # the 7.0 / 5.5 gate, which maps to the new ``standard`` policy.
    target_question_difficulty: str = "standard"
    score_threshold: float = 7.0
    min_dimension_score: float = 5.5
    evaluation_provider: str = ""
    evaluation_model: str = ""
    evaluation_fallback_used: bool = False
    evaluation_fallback_provider: str = ""
    evaluation_fallback_model: str = ""
    evaluation_fallback_reason: str = ""
    evaluation_partial_opinion: str = ""
    evaluation_handoff_id: str = ""

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "QuestionScore":
        """Rebuild one persisted score, including records from older runs."""
        source = dict(payload or {})
        return cls(
            candidate_id=str(source.get("candidate_id") or ""),
            question=str(source.get("question") or ""),
            importance=float(source.get("importance", 0.0) or 0.0),
            originality=float(source.get("originality", 0.0) or 0.0),
            feasibility=float(source.get("feasibility", 0.0) or 0.0),
            coherence=float(source.get("coherence", 0.0) or 0.0),
            total=float(source.get("total", 0.0) or 0.0),
            passed=bool(source.get("passed")),
            is_existing_rewrite=bool(source.get("is_existing_rewrite")),
            is_simple_patchwork=bool(source.get("is_simple_patchwork")),
            has_feasible_method=bool(source.get("has_feasible_method")),
            rationale=str(source.get("rationale") or ""),
            importance_reason=str(source.get("importance_reason") or ""),
            originality_reason=str(source.get("originality_reason") or ""),
            feasibility_reason=str(source.get("feasibility_reason") or ""),
            coherence_reason=str(source.get("coherence_reason") or ""),
            plausible_methods=[
                str(item) for item in list(source.get("plausible_methods") or [])
            ],
            feasible_methods=[
                str(item) for item in list(source.get("feasible_methods") or [])
            ],
            evidence=[str(item) for item in list(source.get("evidence") or [])],
            required_refinements=[
                str(item) for item in list(source.get("required_refinements") or [])
            ],
            modification_instructions=[
                str(item)
                for item in list(
                    source.get("modification_instructions")
                    or source.get("revision_instructions")
                    or source.get("required_refinements")
                    or []
                )
            ],
            gate_failures=[
                str(item) for item in list(source.get("gate_failures") or [])
            ],
            motivation=str(source.get("motivation") or ""),
            relation_to_input=str(source.get("relation_to_input") or ""),
            novelty_claim=str(source.get("novelty_claim") or ""),
            selected=bool(source.get("selected")),
            revision=int(source.get("revision", 0) or 0),
            score_contract_version=str(
                source.get("score_contract_version") or "v1"
            ),
            literature_grounding=float(
                source.get("literature_grounding", 0.0) or 0.0
            ),
            literature_grounding_reason=str(
                source.get("literature_grounding_reason") or ""
            ),
            has_specific_literature_basis=bool(
                source.get("has_specific_literature_basis")
            ),
            literature_evidence=_string_list(source.get("literature_evidence")),
            literature_links=_dict_list(source.get("literature_links")),
            closest_prior_work=str(source.get("closest_prior_work") or ""),
            literature_caveats=_string_list(source.get("literature_caveats")),
            has_single_research_objective=bool(
                source.get("has_single_research_objective", True)
            ),
            target_question_difficulty=normalize_target_question_difficulty(
                source.get("target_question_difficulty") or "standard"
            ),
            score_threshold=float(source.get("score_threshold", 7.0) or 7.0),
            min_dimension_score=float(
                source.get("min_dimension_score", 5.5) or 5.5
            ),
            evaluation_provider=str(source.get("evaluation_provider") or ""),
            evaluation_model=str(source.get("evaluation_model") or ""),
            evaluation_fallback_used=bool(
                source.get("evaluation_fallback_used")
            ),
            evaluation_fallback_provider=str(
                source.get("evaluation_fallback_provider") or ""
            ),
            evaluation_fallback_model=str(
                source.get("evaluation_fallback_model") or ""
            ),
            evaluation_fallback_reason=str(
                source.get("evaluation_fallback_reason") or ""
            ),
            evaluation_partial_opinion=str(
                source.get("evaluation_partial_opinion") or ""
            ),
            evaluation_handoff_id=str(
                source.get("evaluation_handoff_id") or ""
            ),
        )


@dataclass
class ScoreRevision:
    """One score-only revision that leaves the original research work untouched."""

    revision_id: str
    created_at: str
    feedback: str
    candidate_ids: List[str]
    previous_scores: List[Dict[str, object]]
    updated_scores: List[Dict[str, object]]
    recommended_candidate_id: str = ""
    preference_saved: bool = False


@dataclass
class VerificationCertificate:
    """Version-bound evidence that one proof node or assembly was checked."""

    certificate_id: str = ""
    target_id: str = ""
    target_type: str = "node"
    scope: str = "lemma"
    status: str = "pending"
    passed: bool = False
    verdict: str = ""
    interface_hash: str = ""
    proof_hash: str = ""
    context_hash: str = ""
    dependency_hashes: Dict[str, str] = field(default_factory=dict)
    problem_version: str = ""
    source_manifest_hash: str = ""
    research_instructions_hash: str = ""
    live_guidance_version: int = 0
    dimensions: Dict[str, Dict[str, object]] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    repair_targets: List[str] = field(default_factory=list)
    verifier: str = ""
    verifier_model: str = ""
    reasoning_effort: str = ""
    prompt_version: str = ""
    verified_at: str = ""
    schema_version: str = "proof-verification-v1"

    @classmethod
    def from_dict(
        cls,
        payload: object,
    ) -> Optional["VerificationCertificate"]:
        """Rebuild a certificate while accepting a missing legacy value."""
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return None
        source = dict(payload)
        return cls(
            certificate_id=str(source.get("certificate_id") or ""),
            target_id=str(source.get("target_id") or ""),
            target_type=str(source.get("target_type") or "node"),
            scope=str(source.get("scope") or "lemma"),
            status=str(source.get("status") or "pending"),
            passed=bool(source.get("passed")),
            verdict=str(source.get("verdict") or ""),
            interface_hash=str(source.get("interface_hash") or ""),
            proof_hash=str(source.get("proof_hash") or ""),
            context_hash=str(source.get("context_hash") or ""),
            dependency_hashes=_string_dict(
                source.get("dependency_hashes")
            ),
            problem_version=str(source.get("problem_version") or ""),
            source_manifest_hash=str(
                source.get("source_manifest_hash") or ""
            ),
            research_instructions_hash=str(
                source.get("research_instructions_hash") or ""
            ),
            live_guidance_version=int(
                source.get("live_guidance_version", 0) or 0
            ),
            dimensions={
                str(key): dict(value)
                for key, value in dict(
                    source.get("dimensions") or {}
                ).items()
                if isinstance(value, dict)
            },
            errors=_string_list(source.get("errors")),
            repair_targets=_string_list(source.get("repair_targets")),
            verifier=str(source.get("verifier") or ""),
            verifier_model=str(source.get("verifier_model") or ""),
            reasoning_effort=str(source.get("reasoning_effort") or ""),
            prompt_version=str(source.get("prompt_version") or ""),
            verified_at=str(source.get("verified_at") or ""),
            schema_version=str(
                source.get("schema_version")
                or "proof-verification-v1"
            ),
        )


@dataclass
class ProofNodeRevision:
    """One immutable-in-intent proof attempt for a single DAG node."""

    revision_id: str = ""
    node_id: str = ""
    revision_index: int = 0
    created_at: str = ""
    status: str = "draft"
    proof: str = ""
    methods: List[str] = field(default_factory=list)
    feedback: str = ""
    failure_reasons: List[str] = field(default_factory=list)
    difficulties: List[str] = field(default_factory=list)
    source_refs: List[Dict[str, object]] = field(default_factory=list)
    interface_hash: str = ""
    proof_hash: str = ""
    verification_certificate: Optional[VerificationCertificate] = None
    invalidated_by: List[str] = field(default_factory=list)
    cache: Dict[str, object] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: object) -> "ProofNodeRevision":
        """Rebuild a node revision from checkpoint JSON."""
        source = dict(payload) if isinstance(payload, dict) else {}
        return cls(
            revision_id=str(source.get("revision_id") or ""),
            node_id=str(source.get("node_id") or ""),
            revision_index=int(source.get("revision_index", 0) or 0),
            created_at=str(source.get("created_at") or ""),
            status=str(source.get("status") or "draft"),
            proof=str(source.get("proof") or ""),
            methods=_string_list(source.get("methods")),
            feedback=str(source.get("feedback") or ""),
            failure_reasons=_string_list(
                source.get("failure_reasons")
            ),
            difficulties=_string_list(source.get("difficulties")),
            source_refs=_dict_list(source.get("source_refs")),
            interface_hash=str(source.get("interface_hash") or ""),
            proof_hash=str(source.get("proof_hash") or ""),
            verification_certificate=VerificationCertificate.from_dict(
                source.get("verification_certificate")
                or source.get("certificate")
            ),
            invalidated_by=_string_list(
                source.get("invalidated_by")
            ),
            cache=dict(source.get("cache") or {}),
        )


@dataclass
class ProofNode:
    """One planned claim in a proof DAG plus its versioned revisions."""

    node_id: str = ""
    statement: str = ""
    node_type: str = "lemma"
    depends_on: List[str] = field(default_factory=list)
    method: str = ""
    rationale: str = ""
    assumptions: List[str] = field(default_factory=list)
    acceptance_criteria: List[str] = field(default_factory=list)
    verification_dimensions: List[str] = field(default_factory=list)
    required: bool = True
    status: str = "planned"
    is_frozen: bool = False
    current_revision_id: str = ""
    revisions: List[ProofNodeRevision] = field(default_factory=list)
    invalidated_by: List[str] = field(default_factory=list)
    cache: Dict[str, object] = field(default_factory=dict)
    updated_at: str = ""

    @classmethod
    def from_dict(cls, payload: object) -> "ProofNode":
        """Rebuild one node while tolerating planning-only records."""
        source = dict(payload) if isinstance(payload, dict) else {}
        return cls(
            node_id=str(source.get("node_id") or ""),
            statement=str(source.get("statement") or ""),
            node_type=str(source.get("node_type") or "lemma"),
            depends_on=_string_list(source.get("depends_on")),
            method=str(source.get("method") or ""),
            rationale=str(source.get("rationale") or ""),
            assumptions=_string_list(source.get("assumptions")),
            acceptance_criteria=_string_list(
                source.get("acceptance_criteria")
            ),
            verification_dimensions=_string_list(
                source.get("verification_dimensions")
            ),
            required=bool(source.get("required", True)),
            status=str(source.get("status") or "planned"),
            is_frozen=bool(source.get("is_frozen")),
            current_revision_id=str(
                source.get("current_revision_id") or ""
            ),
            revisions=[
                ProofNodeRevision.from_dict(item)
                for item in list(source.get("revisions") or [])
                if isinstance(item, dict)
            ],
            invalidated_by=_string_list(
                source.get("invalidated_by")
            ),
            cache=dict(source.get("cache") or {}),
            updated_at=str(source.get("updated_at") or ""),
        )


@dataclass
class ProofBranchPlan:
    """One mathematically distinct branch through a shared proof DAG."""

    branch_id: str = ""
    source_route_id: str = ""
    title: str = ""
    approach: str = ""
    rationale: str = ""
    node_ids: List[str] = field(default_factory=list)
    target_node_id: str = ""
    status: str = "planned"
    selected: bool = False
    role: str = "backup"
    activated_at: str = ""
    completed_at: str = ""

    @classmethod
    def from_dict(cls, payload: object) -> "ProofBranchPlan":
        """Rebuild a branch plan from persisted JSON."""
        source = dict(payload) if isinstance(payload, dict) else {}
        return cls(
            branch_id=str(source.get("branch_id") or ""),
            source_route_id=str(source.get("source_route_id") or ""),
            title=str(source.get("title") or ""),
            approach=str(source.get("approach") or ""),
            rationale=str(source.get("rationale") or ""),
            node_ids=_string_list(source.get("node_ids")),
            target_node_id=str(source.get("target_node_id") or ""),
            status=str(source.get("status") or "planned"),
            selected=bool(source.get("selected")),
            role=str(source.get("role") or "backup"),
            activated_at=str(source.get("activated_at") or ""),
            completed_at=str(source.get("completed_at") or ""),
        )


@dataclass
class ProofRouteSketch:
    """One deliberately low-cost proof-method sketch, not a proof attempt."""

    route_id: str = ""
    title: str = ""
    method_outline: str = ""
    key_lemmas: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    feasibility_score: float = 0.0
    feasibility_reason: str = ""
    selected: bool = False

    @classmethod
    def from_dict(cls, payload: object) -> "ProofRouteSketch":
        source = dict(payload) if isinstance(payload, dict) else {}
        try:
            feasibility_score = float(source.get("feasibility_score", 0.0) or 0.0)
        except (TypeError, ValueError):
            feasibility_score = 0.0
        return cls(
            route_id=str(source.get("route_id") or ""),
            title=str(source.get("title") or ""),
            method_outline=str(source.get("method_outline") or ""),
            key_lemmas=_string_list(source.get("key_lemmas")),
            risks=_string_list(source.get("risks")),
            feasibility_score=feasibility_score,
            feasibility_reason=str(source.get("feasibility_reason") or ""),
            selected=bool(source.get("selected")),
        )


@dataclass
class RouteExploration:
    """Auditable method exploration performed before strict DAG planning."""

    exploration_id: str = ""
    question_id: str = ""
    question: str = ""
    schema_version: str = "proof-route-exploration-v1"
    status: str = "pending"
    routes: List[ProofRouteSketch] = field(default_factory=list)
    selected_route_id: str = ""
    selection_reason: str = ""
    failure_kind: str = ""
    failure_reasons: List[str] = field(default_factory=list)
    created_at: str = ""
    completed_at: str = ""

    @classmethod
    def from_dict(cls, payload: object) -> "RouteExploration":
        source = dict(payload) if isinstance(payload, dict) else {}
        return cls(
            exploration_id=str(source.get("exploration_id") or ""),
            question_id=str(source.get("question_id") or ""),
            question=str(source.get("question") or ""),
            schema_version=str(
                source.get("schema_version") or "proof-route-exploration-v1"
            ),
            status=str(source.get("status") or "pending"),
            routes=[
                ProofRouteSketch.from_dict(item)
                for item in list(source.get("routes") or [])
                if isinstance(item, dict)
            ],
            selected_route_id=str(source.get("selected_route_id") or ""),
            selection_reason=str(source.get("selection_reason") or ""),
            failure_kind=str(source.get("failure_kind") or ""),
            failure_reasons=_string_list(source.get("failure_reasons")),
            created_at=str(source.get("created_at") or ""),
            completed_at=str(source.get("completed_at") or ""),
        )

    @property
    def selected_route(self) -> Optional[ProofRouteSketch]:
        return next(
            (
                route
                for route in self.routes
                if route.route_id == self.selected_route_id
            ),
            None,
        )


@dataclass
class ProofPlan:
    """Versioned proof-graph plan shared by all branches for one question."""

    plan_id: str = ""
    question_id: str = ""
    question: str = ""
    schema_version: str = "proof-graph-v1"
    nodes: List[ProofNode] = field(default_factory=list)
    branches: List[ProofBranchPlan] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)
    planning_notes: List[str] = field(default_factory=list)
    status: str = "planned"
    selected_branch_id: str = ""
    active_branch_id: str = ""
    active_node_id: str = ""
    topological_order: List[str] = field(default_factory=list)
    final_certificate: Optional[VerificationCertificate] = None
    final_assembly: Dict[str, object] = field(default_factory=dict)
    legacy_fallback: Dict[str, object] = field(default_factory=dict)
    graph_revision: int = 0
    failure_reasons: List[str] = field(default_factory=list)
    execution_context_hash: str = ""
    input_source_manifest_hash: str = ""
    input_source_fingerprints: List[Dict[str, str]] = field(
        default_factory=list
    )
    source_cache_schema_version: str = ""
    route_exploration: Dict[str, object] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, payload: object) -> "ProofPlan":
        """Rebuild a proof plan, including execution checkpoints when present."""
        source = dict(payload) if isinstance(payload, dict) else {}
        return cls(
            plan_id=str(source.get("plan_id") or ""),
            question_id=str(source.get("question_id") or ""),
            question=str(source.get("question") or ""),
            schema_version=str(
                source.get("schema_version") or "proof-graph-v1"
            ),
            nodes=[
                ProofNode.from_dict(item)
                for item in list(source.get("nodes") or [])
                if isinstance(item, dict)
            ],
            branches=[
                ProofBranchPlan.from_dict(item)
                for item in list(source.get("branches") or [])
                if isinstance(item, dict)
            ],
            assumptions=_string_list(source.get("assumptions")),
            planning_notes=_string_list(
                source.get("planning_notes")
            ),
            status=str(source.get("status") or "planned"),
            selected_branch_id=str(
                source.get("selected_branch_id") or ""
            ),
            active_branch_id=str(source.get("active_branch_id") or ""),
            active_node_id=str(source.get("active_node_id") or ""),
            topological_order=_string_list(
                source.get("topological_order")
            ),
            final_certificate=VerificationCertificate.from_dict(
                source.get("final_certificate")
            ),
            final_assembly=dict(source.get("final_assembly") or {}),
            legacy_fallback=dict(source.get("legacy_fallback") or {}),
            graph_revision=int(source.get("graph_revision", 0) or 0),
            failure_reasons=_string_list(
                source.get("failure_reasons")
            ),
            execution_context_hash=str(
                source.get("execution_context_hash") or ""
            ),
            input_source_manifest_hash=str(
                source.get("input_source_manifest_hash") or ""
            ),
            input_source_fingerprints=[
                {
                    str(key): str(value)
                    for key, value in item.items()
                }
                for item in list(
                    source.get("input_source_fingerprints") or []
                )
                if isinstance(item, dict)
            ],
            source_cache_schema_version=str(
                source.get("source_cache_schema_version") or ""
            ),
            route_exploration=(
                dict(source.get("route_exploration") or {})
                if isinstance(source.get("route_exploration"), dict)
                else {}
            ),
            created_at=str(source.get("created_at") or ""),
            updated_at=str(source.get("updated_at") or ""),
        )


@dataclass
class ProofAttempt:
    """One preserved attempt to prove an Andy-generated research question."""

    attempt_id: str
    status: str
    final_answer: str
    proof: str
    methods: List[str] = field(default_factory=list)
    key_lemmas: List[str] = field(default_factory=list)
    verification: Dict[str, object] = field(default_factory=dict)
    failure_reasons: List[str] = field(default_factory=list)
    difficulties: List[str] = field(default_factory=list)
    branch_id: str = ""
    branch_title: str = ""
    branch_approach: str = ""
    branch_rationale: str = ""
    selected: bool = False
    source_refs: List[Dict[str, object]] = field(default_factory=list)
    agent_trace: Dict[str, object] = field(default_factory=dict)


@dataclass
class ResearchQuestionOutcome:
    """Final disposition of one question in the proof/simplification ladder."""

    question_id: str
    parent_id: str
    level: int
    question: str
    relationship_to_previous: str
    simplification_reason: str
    score: QuestionScore
    status: str
    final_answer: str
    proof: str
    selected_branch_id: str = ""
    methods: List[str] = field(default_factory=list)
    verification: Dict[str, object] = field(default_factory=dict)
    failure_reasons: List[str] = field(default_factory=list)
    difficulties: List[str] = field(default_factory=list)
    attempts: List[ProofAttempt] = field(default_factory=list)


@dataclass
class ResearchRun:
    """Complete persisted result of Andy's research workflow."""

    run_id: str
    project_slug: str
    created_at: str
    source_name: str
    source_summary: str
    domain: str
    research_instructions: str
    initial: InitialAnswerResult
    sources: List[EvidenceSource]
    candidate_scores: List[QuestionScore]
    research_questions: List[ResearchQuestionOutcome]
    source_document: Dict[str, object] = field(default_factory=dict)
    question_direction_prompt: str = ""
    target_question_difficulty: str = "research"
    live_guidance_history: List[str] = field(default_factory=list)
    proof_strategy: str = "dag"
    effective_proof_strategy: str = "dag"
    override_reason: str = ""
    route_explorations: List[RouteExploration] = field(default_factory=list)
    candidate_drafts: List[Dict[str, object]] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    session_id: str = ""
    agent_traces: List[Dict[str, object]] = field(default_factory=list)
    search_status: str = "not_needed"
    search_queries: List[str] = field(default_factory=list)
    memory_preference_titles: List[str] = field(default_factory=list)
    scoring_preference_titles: List[str] = field(default_factory=list)
    scoring_memory_context: str = ""
    memory_project_record_titles: List[str] = field(default_factory=list)
    memory_records_written: int = 0
    score_revisions: List[ScoreRevision] = field(default_factory=list)
    evaluation_handoffs: List[Dict[str, object]] = field(default_factory=list)
    status: str = "running"
    current_stage: str = "input"
    completed_at: str = ""
    errors: List[str] = field(default_factory=list)
    report_path: str = ""
    record_path: str = ""
    reference_papers: List[ReferencePaperAnalysis] = field(default_factory=list)
    literature_synthesis: LiteratureSynthesis = field(
        default_factory=LiteratureSynthesis
    )
    complexity_profile: Dict[str, object] = field(default_factory=dict)
    proof_graph_schema_version: str = ""
    proof_plans: List[ProofPlan] = field(default_factory=list)
    execution_stats: Dict[str, object] = field(default_factory=dict)
    # These values are execution checkpoints, rather than presentation-only
    # metadata.  Keeping them on the persisted run lets a service restart
    # resume the exact simplified question with the original retry budget.
    max_simplifications: int = 2
    retry_checkpoint: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, object]:
        """Return a JSON-serializable representation."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, object]) -> "ResearchRun":
        """Rebuild a persisted run for score-only operations."""
        source = dict(payload or {})
        raw_initial = dict(source.get("initial") or {})
        initial = InitialAnswerResult(
            problem=str(raw_initial.get("problem") or ""),
            answer_origin=str(raw_initial.get("answer_origin") or "generated"),
            answer=str(raw_initial.get("answer") or ""),
            proof=str(raw_initial.get("proof") or ""),
            methods=[str(item) for item in list(raw_initial.get("methods") or [])],
            sources_used=[
                str(item) for item in list(raw_initial.get("sources_used") or [])
            ],
            limitations=[
                str(item) for item in list(raw_initial.get("limitations") or [])
            ],
            verification=dict(raw_initial.get("verification") or {}),
            corrected_answer=str(raw_initial.get("corrected_answer") or ""),
            corrected_proof=str(raw_initial.get("corrected_proof") or ""),
            correction_verification=dict(
                raw_initial.get("correction_verification") or {}
            ),
            source_answer_raw=str(raw_initial.get("source_answer_raw") or ""),
            answer_zh=str(raw_initial.get("answer_zh") or ""),
            source_page_ranges=_dict_list(
                raw_initial.get("source_page_ranges")
            ),
            source_anchors=_string_dict(raw_initial.get("source_anchors")),
            extraction_complete=bool(
                raw_initial.get("extraction_complete", False)
            ),
            extraction_failure_reason=str(
                raw_initial.get("extraction_failure_reason") or ""
            ),
            translation_performed=bool(
                raw_initial.get("translation_performed")
            ),
            answer_extraction=AnswerExtractionStatus.from_dict(
                raw_initial.get("answer_extraction")
            ),
            attempts=[
                InitialAnswerAttempt.from_dict(item)
                for item in list(raw_initial.get("attempts") or [])
                if isinstance(item, dict)
            ],
            active_attempt_id=str(raw_initial.get("active_attempt_id") or ""),
        )
        sources = [
            EvidenceSource(
                title=str(item.get("title") or ""),
                url=str(item.get("url") or ""),
                snippet=str(item.get("snippet") or ""),
                source_type=str(item.get("source_type") or "reference"),
                source_id=str(item.get("source_id") or ""),
            )
            for item in list(source.get("sources") or [])
            if isinstance(item, dict)
        ]
        scores = [
            QuestionScore.from_dict(item)
            for item in list(source.get("candidate_scores") or [])
            if isinstance(item, dict)
        ]
        questions: List[ResearchQuestionOutcome] = []
        for raw_question in list(source.get("research_questions") or []):
            if not isinstance(raw_question, dict):
                continue
            raw_attempts = raw_question.get("attempts") or []
            attempts = [
                ProofAttempt(
                    attempt_id=str(item.get("attempt_id") or ""),
                    status=str(item.get("status") or "failed"),
                    final_answer=str(item.get("final_answer") or ""),
                    proof=str(item.get("proof") or ""),
                    methods=[
                        str(value) for value in list(item.get("methods") or [])
                    ],
                    key_lemmas=[
                        str(value) for value in list(item.get("key_lemmas") or [])
                    ],
                    verification=dict(item.get("verification") or {}),
                    failure_reasons=[
                        str(value)
                        for value in list(item.get("failure_reasons") or [])
                    ],
                    difficulties=[
                        str(value)
                        for value in list(item.get("difficulties") or [])
                    ],
                    branch_id=str(item.get("branch_id") or ""),
                    branch_title=str(item.get("branch_title") or ""),
                    branch_approach=str(item.get("branch_approach") or ""),
                    branch_rationale=str(item.get("branch_rationale") or ""),
                    selected=bool(item.get("selected")),
                    source_refs=[
                        dict(value)
                        for value in list(item.get("source_refs") or [])
                        if isinstance(value, dict)
                    ],
                    agent_trace=dict(item.get("agent_trace") or {}),
                )
                for item in raw_attempts
                if isinstance(item, dict)
            ]
            questions.append(
                ResearchQuestionOutcome(
                    question_id=str(raw_question.get("question_id") or ""),
                    parent_id=str(raw_question.get("parent_id") or ""),
                    level=int(raw_question.get("level", 0) or 0),
                    question=str(raw_question.get("question") or ""),
                    relationship_to_previous=str(
                        raw_question.get("relationship_to_previous") or ""
                    ),
                    simplification_reason=str(
                        raw_question.get("simplification_reason") or ""
                    ),
                    score=QuestionScore.from_dict(
                        dict(raw_question.get("score") or {})
                    ),
                    status=str(raw_question.get("status") or "failed"),
                    final_answer=str(raw_question.get("final_answer") or ""),
                    proof=str(raw_question.get("proof") or ""),
                    selected_branch_id=str(
                        raw_question.get("selected_branch_id") or ""
                    ),
                    methods=[
                        str(item)
                        for item in list(raw_question.get("methods") or [])
                    ],
                    verification=dict(raw_question.get("verification") or {}),
                    failure_reasons=[
                        str(item)
                        for item in list(raw_question.get("failure_reasons") or [])
                    ],
                    difficulties=[
                        str(item)
                        for item in list(raw_question.get("difficulties") or [])
                    ],
                    attempts=attempts,
                )
            )
        revisions = [
            ScoreRevision(
                revision_id=str(item.get("revision_id") or ""),
                created_at=str(item.get("created_at") or ""),
                feedback=str(item.get("feedback") or ""),
                candidate_ids=[
                    str(value) for value in list(item.get("candidate_ids") or [])
                ],
                previous_scores=[
                    dict(value)
                    for value in list(item.get("previous_scores") or [])
                    if isinstance(value, dict)
                ],
                updated_scores=[
                    dict(value)
                    for value in list(item.get("updated_scores") or [])
                    if isinstance(value, dict)
                ],
                recommended_candidate_id=str(
                    item.get("recommended_candidate_id") or ""
                ),
                preference_saved=bool(item.get("preference_saved")),
            )
            for item in list(source.get("score_revisions") or [])
            if isinstance(item, dict)
        ]
        raw_route_explorations = list(source.get("route_explorations") or [])
        if (
            not raw_route_explorations
            and isinstance(source.get("route_exploration"), dict)
        ):
            raw_route_explorations = [source["route_exploration"]]
        requested_proof_strategy = (
            str(source.get("proof_strategy") or "dag").strip().lower()
        )
        if requested_proof_strategy not in PROOF_STRATEGIES:
            requested_proof_strategy = "dag"
        effective_proof_strategy = str(
            source.get("effective_proof_strategy")
            or requested_proof_strategy
        ).strip().lower()
        if effective_proof_strategy not in EFFECTIVE_PROOF_STRATEGIES:
            effective_proof_strategy = requested_proof_strategy
        return cls(
            run_id=str(source.get("run_id") or ""),
            project_slug=str(source.get("project_slug") or "general"),
            created_at=str(source.get("created_at") or ""),
            source_name=str(source.get("source_name") or ""),
            source_summary=str(source.get("source_summary") or ""),
            domain=str(source.get("domain") or "mathematics"),
            research_instructions=str(source.get("research_instructions") or ""),
            question_direction_prompt=str(
                source.get("question_direction_prompt") or ""
            ),
            target_question_difficulty=normalize_target_question_difficulty(
                source.get("target_question_difficulty")
                if "target_question_difficulty" in source
                else "standard"
            ),
            live_guidance_history=_string_list(
                source.get("live_guidance_history")
            )[-20:],
            initial=initial,
            sources=sources,
            candidate_scores=scores,
            research_questions=questions,
            source_document=dict(source.get("source_document") or {}),
            proof_strategy=requested_proof_strategy,
            effective_proof_strategy=effective_proof_strategy,
            override_reason=str(source.get("override_reason") or ""),
            route_explorations=[
                RouteExploration.from_dict(item)
                for item in raw_route_explorations
                if isinstance(item, dict)
            ],
            candidate_drafts=_dict_list(source.get("candidate_drafts")),
            keywords=_string_list(source.get("keywords")),
            session_id=str(source.get("session_id") or ""),
            agent_traces=[
                dict(item)
                for item in list(source.get("agent_traces") or [])
                if isinstance(item, dict)
            ],
            search_status=str(source.get("search_status") or "not_needed"),
            search_queries=[
                str(item) for item in list(source.get("search_queries") or [])
            ],
            memory_preference_titles=[
                str(item)
                for item in list(source.get("memory_preference_titles") or [])
            ],
            scoring_preference_titles=[
                str(item)
                for item in list(source.get("scoring_preference_titles") or [])
            ],
            scoring_memory_context=str(source.get("scoring_memory_context") or ""),
            memory_project_record_titles=[
                str(item)
                for item in list(source.get("memory_project_record_titles") or [])
            ],
            memory_records_written=int(
                source.get("memory_records_written", 0) or 0
            ),
            score_revisions=revisions,
            evaluation_handoffs=_dict_list(source.get("evaluation_handoffs")),
            status=str(source.get("status") or "completed"),
            current_stage=str(source.get("current_stage") or "report"),
            completed_at=str(source.get("completed_at") or ""),
            errors=[str(item) for item in list(source.get("errors") or [])],
            report_path=str(source.get("report_path") or ""),
            record_path=str(source.get("record_path") or ""),
            reference_papers=[
                ReferencePaperAnalysis.from_dict(item)
                for item in _dict_list(source.get("reference_papers"))
            ],
            literature_synthesis=LiteratureSynthesis.from_dict(
                source.get("literature_synthesis")
            ),
            complexity_profile=(
                dict(source.get("complexity_profile") or {})
                if isinstance(
                    source.get("complexity_profile"),
                    dict,
                )
                else {}
            ),
            proof_graph_schema_version=str(
                source.get("proof_graph_schema_version") or ""
            ),
            proof_plans=[
                ProofPlan.from_dict(item)
                for item in list(source.get("proof_plans") or [])
                if isinstance(item, dict)
            ],
            execution_stats=(
                dict(source.get("execution_stats") or {})
                if isinstance(source.get("execution_stats"), dict)
                else {}
            ),
            max_simplifications=max(
                0,
                min(5, int(source.get("max_simplifications", 2) or 0)),
            ),
            retry_checkpoint=(
                dict(source.get("retry_checkpoint") or {})
                if isinstance(source.get("retry_checkpoint"), dict)
                else {}
            ),
        )
