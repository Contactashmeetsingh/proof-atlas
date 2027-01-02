from time import process_time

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


def test_trim_only_outer_blank_lines() -> None:
    attempt = Attempt(1, [])
    lean = "  constructor  \r\n\r\n    trivial"
    text = BLOCK.replace("True", "\u3000\r\n" + lean + "\r\n \t\r\n")
    attempt.read(Completion(text, "stop", "served", 1, 0, 1))
    assert attempt.lean == lean


def test_long_run_of_internal_blank_lines() -> None:
    attempt = Attempt(1, [])
    text = BLOCK.replace("True", "first" + "\n" * 20000 + "last")
    start = process_time()
    attempt.read(Completion(text, "stop", "served", 1, 0, 1))
    # The old regex spent several CPU seconds retrying each possible suffix.
    assert process_time() - start < 1
    assert attempt.outcome == "bad_reply"
