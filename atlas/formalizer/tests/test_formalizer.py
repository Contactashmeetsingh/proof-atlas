import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from atlas.common.llm import BudgetExceeded, Completion, FakeLLM, Message
from atlas.formalizer import (
    Attempt,
    CheckerError,
    FormalizerStopped,
    Lemma,
    ProvedLemma,
    formalize_statement,
    prove,
)
from jsonschema import ValidationError

LEMMA = Lemma("node_2", "{{feedback}} and {{context}}", ("A", "B"), "Over the reals")
DEP = ProvedLemma("node_1", "First\nclaim", "True", "trivial")
PROOF = dict(informal_proof="Use the first claim.", dependencies=[DEP])
VERSION = dict(contract_version=2, lean_version="4.29.0", mathlib_rev="a" * 40)
OK = dict(
    VERSION,
    status="statement_ok",
    messages=[],
    axioms=None,
    duration_ms=12,
    rejected_reason=None,
    rejected_detail=None,
)
PROVED = dict(OK, status="proved", axioms=["propext"])
MESSAGE = dict(
    severity="error",
    part="statement",
    line=2,
    col=0,
    dependency=None,
    text="unknown name",
)
ERROR = dict(OK, status="error", messages=[MESSAGE])
BLOCK = "```lean\n\n  exact node_1\n\n```"
BAD = "```lean\nexact unknown\n```"


def reply(text: str) -> Completion:
    return Completion(text, "stop", "served", 2, 0, 1)


def checker(*answers: dict | BaseException) -> Mock:
    client = Mock()
    client.version.return_value = VERSION
    client.check.side_effect = [OK, *answers]
    return client


def test_repair() -> None:
    warning = dict(MESSAGE, severity="warning", part="proof_body", text="unused tactic")
    parent = dict(
        warning, part="dependency", dependency=DEP.name, text="unused argument"
    )
    error = dict(ERROR, messages=[warning, parent, dict(MESSAGE, part="proof_body")])
    client = checker(error, PROVED)
    llm = FakeLLM([reply(BAD), reply(BLOCK)])
    llm.complete = Mock(wraps=llm.complete)
    result = prove(
        LEMMA, " True ", **PROOF, checker=client, llm=llm, max_output_tokens=123
    )
    limits = [c.kwargs["max_output_tokens"] for c in llm.complete.call_args_list]
    assert limits == [123, 123]
    assert result.status == "proved" and result.axioms == ["propext"]
    assert result.proof_body == "  exact node_1"
    assert result.versions == dict(
        VERSION, model="fake", prompt_version="formalizer/v1-proof"
    )
    assert json.loads(json.dumps(result.to_dict()))["attempts"][0]["check"] == error
    assert llm.calls[1][:3] == [*llm.calls[0], Message("assistant", BAD)]
    assert result.attempts[0].feedback == "line 2, column 0: unknown name"
    assert result.attempts[0].feedback in llm.calls[1][3].content
    assert "unused" not in llm.calls[1][3].content
    task = llm.calls[0][1].content
    assert LEMMA.text in task and LEMMA.context in task and "- A\n- B" in task
    assert PROOF["informal_proof"] in task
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


@pytest.mark.parametrize(
    "reason, detail, expected",
    [
        ("banned_text", "sorry", "The text `sorry` is not allowed."),
        (
            "axiom_not_allowed",
            "foo",
            "The proof depends on the axiom `foo`, which is not allowed.",
        ),
        (
            "kernel_recheck",
            "x" * 2000 + "tail",
            "The kernel refused the compiled proof: " + "x" * 2000,
        ),
    ],
    ids=["banned_text", "axiom_not_allowed", "kernel_recheck"],
)
def test_rejected_then_proved(reason: str, detail: str, expected: str) -> None:
    rejected = dict(
        OK, status="rejected", rejected_reason=reason, rejected_detail=detail
    )
    llm = FakeLLM([reply(BAD), reply(BLOCK)])
    result = prove(LEMMA, "True", **PROOF, llm=llm, checker=checker(rejected, PROVED))
    first, last = result.attempts
    assert first.outcome == "rejected" and first.feedback == expected
    assert expected in llm.calls[1][3].content
    assert result.status == last.outcome == "proved" and last.feedback is None
    assert result.proof_body == "  exact node_1"


def test_exhaustion() -> None:
    replies = [reply(f"```lean\n{word}\n```") for word in ("Foo", "Bar", "Baz")]
    llm = FakeLLM(replies)
    first = dict(ERROR, messages=[dict(MESSAGE, text="first failure")])
    second = dict(ERROR, messages=[dict(MESSAGE, text="second failure")])
    result = formalize_statement(LEMMA, llm=llm, checker=checker(first, second, ERROR))
    assert result.status == "unformalized" and result.statement is None
    assert (
        result.reason == result.attempts[2].feedback == "line 2, column 0: unknown name"
    )
    assert llm.calls[2][:3] == [*llm.calls[0], Message("assistant", replies[1].text)]
    assert len(llm.calls[2]) == 4
    assert "line 2, column 0: second failure" in llm.calls[2][3].content
    assert "first failure" not in llm.calls[2][3].content
    assert replies[0].text not in llm.calls[2][3].content
    failed = prove(
        LEMMA,
        "True",
        **PROOF,
        llm=FakeLLM([reply(""), reply(BLOCK)]),
        checker=checker(dict(OK, status="timeout")),
        max_attempts=2,
    )
    assert failed.status == "failed" and failed.proof_body is None
    assert failed.attempts[1].messages[2].content == "(no answer)"
    assert failed.reason == "Lean did not finish within 60 seconds."


@pytest.mark.parametrize(
    "status,count",
    [(503, 120), (None, 120), (500, 2), (422, 1), ("dependency", 1), ("budget", 0)],
)
def test_stopped(status: int | str | None, count: int) -> None:
    failure = (
        CheckerError(status) if isinstance(status, int) or status is None else None
    )
    dependency = dict(
        ERROR,
        messages=[dict(MESSAGE, part="dependency", dependency=DEP.name)],
    )
    client = checker(ERROR, *([failure or dependency] * count))
    llm = FakeLLM([reply(BAD), reply(BLOCK)])
    if status == "budget":
        llm.complete = Mock(side_effect=[reply(BAD), BudgetExceeded()])
    waits = []
    with pytest.raises(FormalizerStopped) as stop:
        prove(
            LEMMA,
            "True",
            **PROOF,
            llm=llm,
            checker=client,
            sleep=waits.append,
            clock=lambda: sum(waits),
        )
    first, last = stop.value.attempts
    assert first.completion == reply(BAD) and first.outcome == "error"
    assert last.outcome is None
    assert last.completion == (None if status == "budget" else reply(BLOCK))
    if failure:
        assert stop.value.__cause__ is failure
    elif status == "budget":
        assert isinstance(stop.value.__cause__, BudgetExceeded)
    else:
        assert isinstance(stop.value.__cause__, RuntimeError)
        assert last.check == dependency
    assert client.check.call_count == 2 + count
    assert waits == [5] * (120 if status in (503, None) else 0)


def test_preflight() -> None:
    llm = FakeLLM([])
    client = checker()
    for name in ("atlas_guard", DEP.name):
        with pytest.raises(ValueError):
            prove(Lemma(name, ""), "True", **PROOF, llm=llm, checker=client)
    invalid = ProvedLemma("node_1", "Earlier claim", "True", " ")
    with pytest.raises(ValueError):
        prove(
            LEMMA,
            "True",
            informal_proof="",
            dependencies=[invalid],
            llm=llm,
            checker=client,
        )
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
    result = formalize_statement(LEMMA, llm=llm, checker=client, max_attempts=4)
    assert len(llm.calls) == 3
    assert result.reason == "too vague"
    assert [a.outcome for a in result.attempts] == ["bad_reply", "bad_reply", "gave_up"]
    assert client.check.call_count == 1
    client = checker(OK)
    llm = FakeLLM([reply("CANNOT: unsure\n```lean\n1 = 1\n```")])
    llm.complete = Mock(wraps=llm.complete)
    result = formalize_statement(LEMMA, llm=llm, checker=client, max_output_tokens=456)
    assert llm.complete.call_args.kwargs["max_output_tokens"] == 456
    assert client.check.call_count == 2
    assert client.check.call_args.args[0]["statement"] == "1 = 1"
    assert result.status == "formalized" and result.statement == "1 = 1"
    assert result.versions == dict(
        VERSION, model="fake", prompt_version="formalizer/v1-statement"
    )


def test_missing_retry_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("atlas.formalizer._ROOT", tmp_path / "formalizer")
    template = tmp_path / "prompts/formalizer/v1-statement.md"
    template.parent.mkdir(parents=True)
    template.write_text("<!-- system -->\n<!-- task -->\n<!-- retry -->\n{{missing}}")
    llm = FakeLLM([reply(BLOCK)])
    with pytest.raises(KeyError, match="missing"):
        formalize_statement(LEMMA, checker=checker(OK), llm=llm)
    assert not llm.calls


def test_feedback_limits() -> None:
    attempt = Attempt(1, [])
    message = dict(MESSAGE, part="checker", text="x" * 2001)
    attempt.judge(dict(ERROR, messages=[message] * 6), "proved", 60)
    assert attempt.feedback == "\n".join(["x" * 2000] * 5)


def test_invalid_preflight() -> None:
    client = checker()
    client.check.side_effect = [dict(OK, duration_ms=-1)]
    llm = FakeLLM([reply(BLOCK)])
    with pytest.raises(FormalizerStopped) as stop:
        formalize_statement(LEMMA, llm=llm, checker=client)
    assert isinstance(stop.value.__cause__, ValidationError)
    assert not llm.calls and not stop.value.attempts


@pytest.mark.parametrize(
    "raw",
    [
        dict(PROVED, axioms="propext"),
        dict(ERROR, messages=[dict(MESSAGE, line=0)]),
        {"status": "timeout"},
    ],
)
def test_invalid_verdict(raw: dict) -> None:
    llm = FakeLLM([reply(BLOCK)])
    with pytest.raises(FormalizerStopped) as stop:
        prove(LEMMA, "True", **PROOF, llm=llm, checker=checker(raw))
    assert isinstance(stop.value.__cause__, ValidationError)
    (attempt,) = stop.value.attempts
    assert attempt.check == raw and attempt.outcome is None
    assert attempt.completion == reply(BLOCK)


def test_unexpected_error_in_first_call() -> None:
    failure = ValueError("malformed provider reply")
    llm = FakeLLM([])
    llm.complete = Mock(side_effect=failure)
    with pytest.raises(FormalizerStopped) as stop:
        formalize_statement(LEMMA, llm=llm, checker=checker())
    assert stop.value.__cause__ is failure
    (attempt,) = stop.value.attempts
    assert attempt.completion is None and attempt.outcome is None


def test_unexpected_error_after_reply() -> None:
    failure = OSError("socket closed")
    with pytest.raises(FormalizerStopped) as stop:
        formalize_statement(
            LEMMA, llm=FakeLLM([reply(BLOCK)]), checker=checker(failure)
        )
    assert stop.value.__cause__ is failure
    (attempt,) = stop.value.attempts
    assert attempt.completion == reply(BLOCK) and attempt.outcome is None
    with pytest.raises(KeyboardInterrupt):
        formalize_statement(
            LEMMA, llm=FakeLLM([reply(BLOCK)]), checker=checker(KeyboardInterrupt())
        )
