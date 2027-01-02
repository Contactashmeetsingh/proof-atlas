import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from atlas.common.llm import BudgetExceeded, Completion, FakeLLM, Message
from atlas.formalizer import (
    CheckerError,
    FormalizerStopped,
    Lemma,
    ProvedLemma,
    formalize_statement,
    prove,
)

LEMMA = Lemma("node_2", "{{feedback}}", ("A", "B"))
DEP = ProvedLemma("node_1", "First\nclaim", "True", "trivial")
PROOF = dict(informal_proof="", dependencies=[DEP])
OK = {"status": "statement_ok"}
ERROR = dict(
    status="error",
    messages=[
        dict(severity="error", part="statement", line=2, col=0, text="unknown name")
    ],
)
BLOCK = "```lean\n\n  exact node_1\n\n```"


def reply(text: str) -> Completion:
    return Completion(text, "stop", "served", 2, 0, 1)


def checker(*answers: dict | Exception) -> Mock:
    client = Mock()
    client.version.return_value = {"contract_version": 2}
    client.check.side_effect = [OK, *answers]
    return client


def test_repair() -> None:
    client = checker(ERROR, dict(status="proved", axioms=[]))
    llm = FakeLLM([reply(BLOCK)] * 2)
    result = prove(LEMMA, " True ", **PROOF, checker=client, llm=llm)
    assert result.status == "proved" and result.axioms == []
    assert result.proof_body == "  exact node_1"
    assert result.versions["model"] == "fake"
    assert json.loads(json.dumps(result.to_dict()))["attempts"][0]["check"] == ERROR
    assert llm.calls[1][:3] == [*llm.calls[0], Message("assistant", BLOCK)]
    assert "line 2, column 0: unknown name" in llm.calls[1][3].content
    task = llm.calls[0][1].content
    assert "{{feedback}}" in task and "- A\n- B" in task
    assert "theorem node_1 : True\n-- First\n-- claim" in task and "trivial" not in task
    client.check.assert_called_with(
        dict(
            mode="proof",
            name=LEMMA.name,
            statement=" True ",
            proof_body=result.proof_body,
            timeout_s=60,
            dependencies=[dict(name=DEP.name, statement="True", proof_body="trivial")],
        )
    )


def test_exhaustion() -> None:
    llm = FakeLLM([reply(BLOCK)] * 3)
    result = formalize_statement(LEMMA, llm=llm, checker=checker(ERROR, ERROR, ERROR))
    assert result.status == "unformalized" and result.statement is None
    assert (
        result.reason == result.attempts[2].feedback == "line 2, column 0: unknown name"
    )
    assert len(llm.calls[2]) == 4
    failed = prove(
        LEMMA,
        "True",
        **PROOF,
        llm=FakeLLM([reply(""), reply(BLOCK)]),
        checker=checker({"status": "timeout"}),
        max_attempts=2,
    )
    assert failed.status == "failed" and failed.proof_body is None
    assert failed.attempts[1].messages[2].content == "(no answer)"
    assert failed.reason == "Lean did not finish within 60 seconds."


@pytest.mark.parametrize(
    "status,count",
    [(503, 121), (None, 121), (500, 2), (422, 1), ("dependency", 1), ("budget", 0)],
)
def test_stopped(status: int | str | None, count: int) -> None:
    failure = (
        CheckerError(status) if isinstance(status, int) or status is None else None
    )
    dependency = dict(
        status="error",
        messages=[dict(part="dependency", severity="error", text="oops")],
    )
    client = checker(ERROR, *([failure or dependency] * count))
    llm = FakeLLM([reply(BLOCK)] * 2)
    if status == "budget":
        llm.complete = Mock(side_effect=[reply(BLOCK), BudgetExceeded()])
    waits = []
    with pytest.raises(FormalizerStopped) as stop:
        prove(LEMMA, "True", **PROOF, llm=llm, checker=client, sleep=waits.append)
    first, last = stop.value.attempts
    assert first.completion == reply(BLOCK) and first.outcome == "error"
    assert last.outcome is None
    assert last.completion == (None if status == "budget" else reply(BLOCK))
    assert stop.value.__cause__ is not None
    assert client.check.call_count == 2 + count
    assert waits == [5] * (120 if count == 121 else 0)


def test_preflight() -> None:
    llm = FakeLLM([])
    client = checker()
    for name in ("atlas_guard", DEP.name):
        with pytest.raises(ValueError):
            prove(Lemma(name, ""), "True", **PROOF, llm=llm, checker=client)
    with pytest.raises(ValueError):
        formalize_statement(LEMMA, llm=llm, checker=client, timeout_s=301)
    client.version.assert_not_called()
    client.check.side_effect = [ERROR]
    with pytest.raises(FormalizerStopped) as stop:
        formalize_statement(LEMMA, llm=llm, checker=client)
    assert not llm.calls and not stop.value.attempts


def test_reply_rules() -> None:
    llm = FakeLLM(
        [
            Completion("CANNOT: no", "length", "served", 1, 0, 1),
            reply(BLOCK + "\n" + BLOCK),
            reply("CANNOT: too vague"),
        ]
    )
    client = checker()
    result = formalize_statement(LEMMA, llm=llm, checker=client)
    assert result.reason == "too vague"
    assert [a.outcome for a in result.attempts] == ["bad_reply", "bad_reply", "gave_up"]
    assert client.check.call_count == 1
    result = formalize_statement(
        LEMMA, llm=FakeLLM([reply("```lean\nTrue\n```")]), checker=checker(OK)
    )
    assert result.status == "formalized" and result.statement == "True"


def test_missing_retry_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("atlas.formalizer._ROOT", tmp_path / "formalizer")
    template = tmp_path / "prompts/formalizer/v1-statement.md"
    template.parent.mkdir(parents=True)
    template.write_text("<!-- system -->\n<!-- task -->\n<!-- retry -->\n{{missing}}")
    llm = FakeLLM([reply(BLOCK)])
    with pytest.raises(KeyError, match="missing"):
        formalize_statement(LEMMA, checker=checker(OK), llm=llm)
    assert not llm.calls
