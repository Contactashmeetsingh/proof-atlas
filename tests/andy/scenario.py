"""Drive Andy's own lemma executor with fake models.

Run as a script, it prints what llm mode does for a fixed problem. The saved
output of an unmodified upstream checkout is ``upstream_llm_run.json``:

    PYTHONPATH=<upstream>/src python tests/andy/scenario.py > upstream_llm_run.json
"""

import json
import re
import uuid
from dataclasses import asdict
from itertools import count
from types import SimpleNamespace

import andy.research.pipeline as pipeline
from andy.research.models import (
    ProofBranchPlan,
    ProofNode,
    ProofPlan,
    ResearchQuestionOutcome,
    ResearchRun,
)
from andy.research.proof_graph import validate_proof_plan


def review(passed, reason="", **extra):
    """Answer in the format of Andy's grader."""
    good = {"passed": True, "summary": "fine", "errors": []}
    return {
        "status": "completed",
        "passed": passed,
        "overall_verdict": "correct" if passed else "incorrect",
        "assumption_result": dict(good),
        "computation_result": dict(good),
        "logic_result": {**good, "passed": passed},
        "repair_targets": [reason] if reason else [],
        **extra,
    }


def chain():
    """Plan A, B and C, where each lemma needs the one before it."""
    nodes = [
        ProofNode(
            node_id=name,
            statement=f"claim {name}",
            depends_on=needs,
            assumptions=[f"assumption {name}"],
            method="m",
            rationale="r",
            verification_dimensions=["logic"],
            status="pending",
        )
        for name, needs in (("A", []), ("B", ["A"]), ("C", ["B"]))
    ]
    plan = ProofPlan(
        plan_id="p",
        question_id="q",
        question="the question",
        nodes=nodes,
        branches=[
            ProofBranchPlan(branch_id="b", node_ids=["A", "B", "C"], target_node_id="C")
        ],
    )
    plan.topological_order = list(validate_proof_plan(plan).topological_order)
    return plan


def reload(plan):
    """Save and load the plan the way a resumed run does."""
    return ProofPlan.from_dict(json.loads(json.dumps(asdict(plan))))


class Andy(pipeline.AndyResearchPipeline):
    """Andy with a scripted writer and grader. Everything between them is real."""

    def __init__(self, plan, grade=None, **options):
        super().__init__(
            paths=None,
            provider=object(),
            memory=object(),
            verifier=self._grade,
            **options,
        )
        self.plan = plan
        self.grade = grade or (lambda claim, number: review(True))
        self.graded = []
        self.prompts = []
        self.events = []

    def _grade(self, runtime, **request):
        self.graded.append(request)
        claims = [item["claim"] for item in self.graded]
        return self.grade(request["claim"], claims.count(request["claim"]))

    def _plan_proof_graph(self, **_):
        return self.plan

    def _emit(self, progress, stage, status, message, **payload):
        self.events.append([stage, status, payload.get("action", "")])

    def _structured(self, name, schema, prompt, **_):
        self.prompts.append(prompt)
        if "assembly" not in name:
            # Andy's cache answers for the grader if two proofs are equal.
            return {
                "status": "proved",
                "proof": f"written proof {len(self.prompts)}",
                "methods": [],
                "failure_reasons": [],
                "difficulties": [],
            }
        return {
            "status": "assembled",
            "final_answer": "answer",
            "proof": "assembled proof",
            "node_revision_ids": [
                node.current_revision_id for node in self.plan.nodes if node.is_frozen
            ],
            "new_claims": [],
            "unresolved_node_ids": [],
        }

    def _attempt_question_with_stage_agent(self, **_):
        """Stand in for the legacy executor, which is not under test."""
        return ResearchQuestionOutcome(
            question_id="q",
            parent_id="",
            level=0,
            question="",
            relationship_to_previous="",
            simplification_reason="",
            score=None,
            status="failed",
            final_answer="",
            proof="",
        )

    def _persist(self, run):
        """Write nothing to disk."""

    def resume(self, plan):
        """Continue a saved plan, as the web app's Retry does."""
        self.plan = plan
        self._active_run = ResearchRun.from_dict({"run_id": "r"})
        self._active_run.proof_plans = [plan]
        return self.prove_question()

    def prove_question(self):
        """Run the whole proof graph once."""
        return self._attempt_question_with_dag(
            question_id="q",
            parent_id="",
            level=0,
            question="the question",
            relationship="",
            simplification_reason="",
            score=None,
            context="context",
            sources=[],
            project_slug="g",
            research_instructions="",
            memory_context="",
            progress=None,
        )


def llm_run():
    """Record a run where the grader rejects B once, then a resumed run."""

    def grade(claim, number):
        if claim == "claim B" and number == 1:
            return review(False, "gap in step 2")
        return review(True)

    andy = Andy(chain(), grade)
    first = andy.prove_question()
    outcomes = [asdict(first), asdict(andy.resume(reload(andy.plan)))]
    record = {
        "events": andy.events,
        "graded": andy.graded,
        "prompts": andy.prompts,
        "outcomes": outcomes,
        "plan": asdict(andy.plan),
    }
    text = json.dumps(record, ensure_ascii=False, sort_keys=True, indent=0)
    return re.sub(r"\d{4}-\d\d-\d\dT[0-9:.]+(?:Z|\+00:00)", "TIME", text)


if __name__ == "__main__":
    # Random certificate ids end up inside hashes, so count instead.
    numbers = count(1)
    pipeline.uuid = SimpleNamespace(uuid4=lambda: uuid.UUID(int=next(numbers) << 90))
    print(llm_run())
