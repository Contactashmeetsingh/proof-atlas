import pytest
from atlas.common.llm import Completion
from atlas.formalizer.attempt import Attempt

BLOCK = "```lean\nTrue\n```"


@pytest.mark.parametrize(
    "text",
    ["", "  ", "x" * 20001, "a\n```\n```lean\nb"],
    ids=["empty", "blank", "oversize", "two"],
)
def test_bad_blocks(text: str) -> None:
    attempt = Attempt(1, [])
    attempt.read(Completion(BLOCK.replace("True", text), "stop", "served", 1, 0, 1))
    assert attempt.outcome == "bad_reply" and attempt.lean is None and attempt.feedback


def test_feedback_limits() -> None:
    attempt = Attempt(1, [])
    message = dict(severity="error", part="checker", text="x" * 2001)
    attempt.judge(dict(status="error", messages=[message] * 6), "proved", 60)
    assert attempt.feedback == "\n".join(["x" * 2000] * 5)
