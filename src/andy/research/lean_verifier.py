"""Ask Lean about a lemma before Andy's own grader (ADR-002).

Only ``factory.py`` imports this module, and only when ``ANDY_VERIFIER=lean``,
because it needs the Atlas package.
"""

from __future__ import annotations

import logging

from andy.research.models import (
    ProofNode,
    ProofNodeRevision,
    ProofPlan,
    VerificationCertificate,
)
from andy.research.proof_graph import content_hash, topological_sort
from atlas.common.llm import LLM, open_llm
from atlas.formalizer import (
    PROOF_PROMPT_VERSION,
    STATEMENT_PROMPT_VERSION,
    Checker,
    CheckerError,
    FormalizerStopped,
    Lemma,
    ProofResult,
    ProvedLemma,
    SocketChecker,
    StatementResult,
    formalize_statement,
    prove,
)

logger = logging.getLogger(__name__)

CHECKER_SOCKET = "/home/lean/run/checker.sock"
LLM_ONLY = "LLM-only, not checked by Lean"
# Andy copies a lemma's cache into the next prompt, so a long error costs money.
MAX_REASON = 2_000


class LeanNodeVerifier:
    """Formalize and prove one lemma at a time for Andy's proof graph."""

    def __init__(self, *, llm: LLM, checker: Checker) -> None:
        self._llm = llm
        self._checker = checker
        self._tools = {**checker.version(), "model": llm.model}
        self._versions = {
            **self._tools,
            "statement_prompt": STATEMENT_PROMPT_VERSION,
            "proof_prompt": PROOF_PROMPT_VERSION,
        }
        self.identity = content_hash(self._versions)

    def __call__(
        self, plan: ProofPlan, node: ProofNode, revision: ProofNodeRevision
    ) -> tuple[dict[str, object] | None, dict[str, object]]:
        """Return Andy's review, or None if the LLM must grade, and the Lean record.

        The record goes into ``revision.cache["lean"]``, so it is plain JSON.
        """
        record: dict[str, object] = {
            "status": "pending",
            "name": _lean_name(plan, node),
            "text": node.statement,
            "assumptions": list(node.assumptions),
            "statement": None,
            "proof": None,
            "reason": None,
            "versions": dict(self._versions),
            "identity": self.identity,
        }
        unproved, dependencies = self._ancestors(plan, node)
        if unproved:
            record["status"] = "blocked"
            record["reason"] = "Not proved in Lean: " + ", ".join(unproved)
            return None, record
        known = self._known_translation(node)
        record["statement"] = known.get("statement")
        if known.get("status") == "unformalized":
            # The request would be the same, so asking again only costs money.
            record["status"], record["reason"] = known["status"], known["reason"]
            return None, record
        try:
            self._ask_lean(record, plan.question, revision.proof, dependencies)
        except FormalizerStopped as stopped:
            record["reason"] = f"Stopped: {stopped.__cause__}"[:MAX_REASON]
            logger.warning("Lean check of %s: %s", node.node_id, record["reason"])
            return {"status": "error", "passed": False}, record
        # The next attempt gets the whole reason as advice, the record a short one.
        review = None if record["status"] == "unformalized" else _review(record)
        record["reason"] = record["reason"] and record["reason"][:MAX_REASON]
        return review, record

    def sign(
        self,
        certificate: VerificationCertificate,
        record: dict[str, object],
        verification: dict[str, object],
    ) -> None:
        """Name the real grader, and label a lemma that Lean did not check."""
        if record["status"] in {"blocked", "unformalized"}:
            certificate.verifier = f"llm-only|{certificate.verifier}"
            for dimension in certificate.dimensions.values():
                summary = f"{LLM_ONLY}. {dimension['summary']}"
                dimension["summary"] = summary.strip()
            # Andy may have swapped models, which the certificate can't show.
            record["verification_handoffs"] = list(
                verification.get("verification_handoffs") or []
            )
            return
        certificate.verifier = f"lean|{self.identity}"
        certificate.verifier_model = self._llm.model
        certificate.reasoning_effort = ""
        certificate.prompt_version = PROOF_PROMPT_VERSION

    def _ask_lean(
        self,
        record: dict[str, object],
        question: str,
        informal_proof: str,
        dependencies: list[ProvedLemma],
    ) -> None:
        """Fill in the record step by step, so a stop keeps the paid statement."""
        lemma = Lemma(
            name=record["name"],
            text=record["text"],
            assumptions=tuple(record["assumptions"]),
            context=question,
        )
        tools = {"llm": self._llm, "checker": self._checker}
        if record["statement"] is None:
            result = formalize_statement(lemma, **tools)
            self._same_versions(result)
            if result.status == "unformalized":
                record["status"] = result.status
                record["reason"] = result.reason
                return
            record["statement"] = result.statement
        result = prove(
            lemma,
            record["statement"],
            informal_proof=informal_proof,
            dependencies=dependencies,
            # Lean checks the dependencies again within the same limit.
            timeout_s=min(300, 60 * (1 + len(dependencies))),
            **tools,
        )
        self._same_versions(result)
        record["status"] = result.status
        record["proof"] = result.proof_body
        record["reason"] = result.reason

    def _same_versions(self, result: StatementResult | ProofResult) -> None:
        """Stop if the checker was replaced during the run.

        The identity was fixed at the start and would name the old versions.
        """
        found = {key: result.versions.get(key) for key in self._tools}
        if found != self._tools:
            raise FormalizerStopped(result.attempts) from RuntimeError(
                f"versions changed from {self._tools} to {found}"
            )

    def _matches(self, node: ProofNode, record: object) -> bool:
        return (
            isinstance(record, dict)
            and record.get("text") == node.statement
            and record.get("assumptions") == node.assumptions
            and record.get("identity") == self.identity
        )

    def _known_translation(self, node: ProofNode) -> dict[str, object]:
        """Find the record that already translated, or gave up on, this lemma."""
        for revision in reversed(node.revisions):
            record = revision.cache.get("lean")
            if self._matches(node, record) and (
                record["statement"] or record["status"] == "unformalized"
            ):
                return record
        return {}

    def _ancestors(
        self, plan: ProofPlan, node: ProofNode
    ) -> tuple[list[str], list[ProvedLemma]]:
        """Return the ancestors Lean has not proved, and those it has, in order."""
        index = {item.node_id: item for item in plan.nodes}
        needed = set(node.depends_on)
        unproved: list[str] = []
        proved: list[ProvedLemma] = []
        for node_id in reversed(topological_sort(plan)):
            if node_id not in needed:
                continue
            ancestor = index[node_id]
            needed.update(ancestor.depends_on)
            # Only the newest record counts. An older proof may use older ancestors.
            record = ancestor.revisions and ancestor.revisions[-1].cache.get("lean")
            if self._matches(ancestor, record) and record["status"] == "proved":
                fields = ("name", "text", "statement", "proof")
                proved.insert(0, ProvedLemma(*(record[key] for key in fields)))
            else:
                unproved.insert(0, node_id)
        return unproved, proved


def open_lean_verifier(output_token_budget: int) -> LeanNodeVerifier:
    """Connect to the checker and the paid formalizer model.

    Setting the budget is the owner's permission to spend (ADR-002, decision 7).
    """
    llm = open_llm("formalizer", live=True, output_token_budget=output_token_budget)
    try:
        return LeanNodeVerifier(llm=llm, checker=SocketChecker(CHECKER_SOCKET))
    except CheckerError as error:
        raise RuntimeError(
            f"ANDY_VERIFIER=lean needs the Lean checker at {CHECKER_SOCKET}: {error}"
        ) from error


def _lean_name(plan: ProofPlan, node: ProofNode) -> str:
    """Number lemmas by position, which is stable because Andy only appends."""
    position = [item.node_id for item in plan.nodes].index(node.node_id)
    return f"node_{position + 1}"


def _review(record: dict[str, object]) -> dict[str, object]:
    """Turn a Lean verdict into the review format of Andy's grader."""
    passed = record["status"] == "proved"
    reason = record["reason"] or "Lean found no proof."
    summary = "Checked by Lean." if passed else "No proof that Lean accepts."
    result = {"passed": True, "summary": summary}
    return {
        "status": "completed",
        "passed": passed,
        "overall_verdict": "correct" if passed else "incorrect",
        "assumption_result": dict(result),
        "computation_result": dict(result),
        "logic_result": {**result, "passed": passed},
        # Andy reads advice for the next attempt only from the top level.
        "repair_targets": [] if passed else [reason],
    }
