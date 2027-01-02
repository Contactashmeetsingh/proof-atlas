"""Run Andy's lemma executor with Lean's verdicts. No network, no Docker."""

import copy
import json
from dataclasses import asdict, replace

import pytest
from scenario import Andy, chain, reload, review

import andy.research.lean_verifier as lean_verifier
from andy.research.lean_verifier import LeanNodeVerifier
from andy.research.proof_graph import content_hash
from atlas.common.llm import Completion, FakeLLM

LABEL = "LLM-only, not checked by Lean"
STATEMENT = "```lean\nTrue\n```"
GOOD = "```lean\ntrivial\n```"
BAD = "```lean\nbad\n```"
CANNOT = "CANNOT: no definition in Mathlib"
VERSIONS = {"contract_version": 2, "lean_version": "4", "mathlib_rev": "1" * 40}


class FakeChecker:
    """Accept every statement, and every proof that is not ``bad``."""

    def __init__(self, *errors, **versions):
        self.versions = VERSIONS | versions
        self.errors = errors or ["unsolved goals"]
        self.proofs = []

    def version(self):
        return dict(self.versions)

    def check(self, request):
        if request["mode"] == "statement":
            return self.answer("statement_ok")
        self.proofs.append(request)
        if request["proof_body"] != "bad":
            return self.answer("proved", axioms=[])
        place = dict(
            severity="error", part="proof_body", line=2, col=4, dependency=None
        )
        return self.answer(
            "error", messages=[place | {"text": text} for text in self.errors]
        )

    def answer(self, status, **fields):
        """Fill every field that the checker's schema asks for."""
        empty = dict(axioms=None, rejected_reason=None, rejected_detail=None)
        rest = dict(messages=[], duration_ms=1, **empty)
        return self.versions | {"status": status} | rest | fields


def verifier(*replies, model="fake", checker=None):
    """Script the formalizer. It stops, as on a spent budget, when replies run out."""
    llm = FakeLLM([Completion(r, "stop", model, 0, 0, 1) for r in replies], model)
    lean = LeanNodeVerifier(llm=llm, checker=checker or FakeChecker())
    lean.llm = llm
    return lean


def run(*replies, saved=None, grade=None, **options):
    lean = verifier(*replies, **options)
    andy = Andy(chain(), grade, node_verifier=lean)
    andy.outcome = andy.resume(saved) if saved else andy.prove_question()
    return andy, lean


def records(andy):
    return {n.node_id: n.revisions[-1].cache["lean"] for n in andy.plan.nodes}


def lemmas_graded_by_llm(andy):
    return [item["claim"] for item in andy.graded if item["scope"] == "lemma"]


def test_proved_lemmas_are_frozen_without_the_llm_grader():
    checker = FakeChecker()
    andy, lean = run(*[STATEMENT, GOOD] * 3, checker=checker)
    assert andy.outcome.status == "verified"
    assert lemmas_graded_by_llm(andy) == []
    assert [item["scope"] for item in andy.graded] == ["final"]
    for number, node in enumerate(andy.plan.nodes, start=1):
        certificate = node.revisions[-1].verification_certificate
        record = node.revisions[-1].cache["lean"]
        assert node.is_frozen and certificate.passed
        assert certificate.verifier == f"lean|{lean.identity}"
        assert all(d["passed"] for d in certificate.dimensions.values())
        assert record["status"] == "proved" and record["name"] == f"node_{number}"
        assert record["statement"] == "True" and record["proof"] == "trivial"
        assert record["versions"] == VERSIONS | {
            "model": "fake",
            "statement_prompt": "formalizer/v1-statement",
            "proof_prompt": "formalizer/v1-proof",
        }
        assert record["identity"] == lean.identity == content_hash(record["versions"])
        assert certificate.verifier_model == "fake"
        assert certificate.prompt_version == "formalizer/v1-proof"
        assert certificate.reasoning_effort == ""
        summaries = {d["summary"] for d in certificate.dimensions.values()}
        assert summaries == {"Checked by Lean."}
    translate, prove = (call[1].content for call in lean.llm.calls[:2])
    for text in ("the question", "claim A", "assumption A"):
        assert text in translate
    assert "written proof 1" in prove
    # C depends on B only, but its check needs A as well, and A comes first.
    last = checker.proofs[-1]
    assert [d["name"] for d in last["dependencies"]] == ["node_1", "node_2"]
    assert last["timeout_s"] == 180


def test_failed_lemma_is_repaired_with_leans_message():
    replies = [STATEMENT, GOOD, STATEMENT, *[BAD] * 4, GOOD, STATEMENT, GOOD]
    andy, lean = run(*replies)
    assert andy.outcome.status == "verified"
    a, b, c = andy.plan.nodes
    assert [len(n.revisions) for n in (a, b, c)] == [1, 2, 1]
    rejected = b.revisions[0].verification_certificate
    assert rejected.status == "failed" and not rejected.passed
    assert [d["passed"] for d in rejected.dimensions.values()] == [True, True, False]
    message = "line 2, column 4: unsolved goals"
    assert rejected.repair_targets == [message]
    assert message in b.revisions[1].feedback
    assert message in andy.prompts[2]
    assert b.revisions[0].cache["lean"]["status"] == "failed"
    # Ten replies used: B's statement was not formalized a second time.
    assert len(lean.llm.calls) == len(replies)


def test_unformalized_lemma_falls_back_and_blocks_its_descendants():
    handoffs = [{"from": "grader", "to": "solver"}]
    andy, lean = run(
        STATEMENT,
        GOOD,
        CANNOT,
        grade=lambda claim, number: review(True, verification_handoffs=handoffs),
    )
    assert andy.outcome.status == "verified"
    assert lemmas_graded_by_llm(andy) == ["claim B", "claim C"]
    found = records(andy)
    assert [found[n]["status"] for n in "ABC"] == ["proved", "unformalized", "blocked"]
    assert found["B"]["reason"] == "no definition in Mathlib"
    assert found["C"]["reason"] == "Not proved in Lean: B"
    for node in andy.plan.nodes[1:]:
        certificate = node.revisions[-1].verification_certificate
        assert certificate.verifier == "llm-only|builtins.object|"
        assert found[node.node_id]["verification_handoffs"] == handoffs
        summaries = [d["summary"] for d in certificate.dimensions.values()]
        assert summaries == [f"{LABEL}. fine"] * 3
    # The label belongs to this certificate, not to Andy's cached LLM review.
    assert LABEL not in json.dumps(
        [c.result for c in andy._execution_cache._verification_results.values()]
    )


def test_llm_may_reject_a_lemma_that_lean_did_not_check():
    andy, lean = run(
        CANNOT,
        grade=lambda claim, number: review(claim != "claim A" or number > 1, "gap"),
    )
    a = andy.plan.nodes[0]
    assert "gap" in a.revisions[1].feedback
    assert not a.revisions[0].verification_certificate.passed
    assert a.is_frozen and records(andy)["A"]["status"] == "unformalized"
    assert records(andy)["A"]["reason"] == "no definition in Mathlib"
    # The same request would get the same kind of answer, so it is not paid twice.
    assert len(lean.llm.calls) == 1


def test_stopped_formalizer_keeps_the_proof_and_the_paid_statement(caplog):
    andy, _ = run(STATEMENT, GOOD, STATEMENT)
    b, c = andy.plan.nodes[1:]
    assert andy.outcome.status != "verified"
    assert b.revisions[-1].verification_certificate.status == "error"
    assert lemmas_graded_by_llm(andy) == [] and c.revisions == []
    record = b.revisions[-1].cache["lean"]
    assert record["status"] == "pending" and record["statement"] == "True"
    assert record["reason"] == "Stopped: No scripted replies left"
    assert "Lean check of B: Stopped: No scripted replies left" in caplog.text

    resumed, lean = run(GOOD, STATEMENT, GOOD, saved=reload(andy.plan))
    assert resumed.outcome.status == "verified"
    assert len(lean.llm.calls) == 3
    b = resumed.plan.nodes[1]
    assert [r.proof for r in b.revisions] == ["written proof 2"]


def test_record_survives_json():
    andy, _ = run(*[STATEMENT, GOOD] * 3)
    loaded = reload(andy.plan)
    assert asdict(loaded) == asdict(andy.plan)
    verdict, record = verifier(GOOD)(
        loaded, loaded.nodes[2], loaded.nodes[2].revisions[0]
    )
    assert verdict["passed"] and record["statement"] == "True"


@pytest.mark.parametrize(
    "change",
    [
        lambda plan: {"model": "other"},
        lambda plan: {"checker": FakeChecker(mathlib_rev="2" * 40)},
        lambda plan: {"checker": FakeChecker(lean_version="5")},
        lambda plan: {"checker": FakeChecker(contract_version=3)},
        lambda plan: setattr(plan.nodes[0], "statement", "claim A, revised"),
        lambda plan: plan.nodes[0].assumptions.append("one more"),
    ],
    ids=["model", "mathlib", "lean", "contract", "text", "assumptions"],
)
def test_only_an_unchanged_lemma_reuses_lean_work(change):
    andy, _ = run(*[STATEMENT, GOOD] * 3)
    plan = reload(andy.plan)
    options = change(plan) or {}
    a, b = plan.nodes[:2]
    lean = verifier("```lean\n1 = 1\n```", GOOD, **options)
    verdict, record = lean(plan, b, b.revisions[0])
    assert verdict is None and record["status"] == "blocked"
    assert lean.llm.calls == []
    verdict, record = lean(plan, a, a.revisions[0])
    assert verdict["passed"] and record["statement"] == "1 = 1"


@pytest.mark.parametrize("name", ["STATEMENT_PROMPT_VERSION", "PROOF_PROMPT_VERSION"])
def test_prompt_versions_are_part_of_the_identity(monkeypatch, name):
    before = verifier().identity
    monkeypatch.setattr(lean_verifier, name, "formalizer/v2")
    assert verifier().identity != before


def test_only_the_newest_record_of_an_ancestor_counts():
    andy, _ = run(*[STATEMENT, GOOD] * 3)
    a, b = andy.plan.nodes[:2]
    a.revisions.append(copy.deepcopy(a.revisions[0]))
    a.revisions[-1].cache["lean"]["status"] = "failed"
    verdict, record = verifier()(andy.plan, b, b.revisions[0])
    assert verdict is None and record["status"] == "blocked"


def test_lean_gets_at_most_the_contracts_time_limit():
    names = "ABCDEFG"
    plan = chain()
    plan.nodes = [
        replace(
            copy.deepcopy(plan.nodes[0]),
            node_id=name,
            depends_on=list(names[:i][-1:]),
        )
        for i, name in enumerate(names)
    ]
    plan.branches[0].node_ids, plan.branches[0].target_node_id = list(names), "G"
    plan.topological_order = list(names)
    checker = FakeChecker()
    andy = Andy(plan, node_verifier=verifier(*[STATEMENT, GOOD] * 7, checker=checker))
    assert andy.prove_question().status == "verified"
    limits = [request["timeout_s"] for request in checker.proofs]
    assert limits == [60, 120, 180, 240, 300, 300, 300]


def test_long_errors_reach_the_writer_but_are_cut_in_the_record():
    errors = [f"error {i} " + "x" * 1900 for i in range(5)]
    replies = [STATEMENT, *[BAD] * 4, GOOD, *[STATEMENT, GOOD] * 2]
    andy, _ = run(*replies, checker=FakeChecker(*errors))
    a = andy.plan.nodes[0]
    assert len(a.revisions[0].cache["lean"]["reason"]) == 2000
    assert "error 4" in andy.prompts[1]


@pytest.mark.parametrize("step", ["formalize_statement", "prove"])
def test_replaced_checker_stops_the_lemma(monkeypatch, step):
    checker = FakeChecker()
    lean = verifier(STATEMENT, GOOD, checker=checker)
    real = getattr(lean_verifier, step)

    def replace_checker(*args, **options):
        checker.versions["mathlib_rev"] = "2" * 40
        return real(*args, **options)

    monkeypatch.setattr(lean_verifier, step, replace_checker)
    plan = chain()
    andy = Andy(plan, node_verifier=lean)
    andy.prove_question()
    assert len(lean.llm.calls) == (1 if step == "formalize_statement" else 2)
    a = plan.nodes[0]
    assert a.revisions[0].verification_certificate.status == "error"
    assert "versions changed" in a.revisions[0].cache["lean"]["reason"]
