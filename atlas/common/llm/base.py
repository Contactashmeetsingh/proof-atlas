from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class Completion:
    text: str
    finish_reason: Literal["stop", "length", "other"]
    model: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


class LLM(Protocol):
    model: str

    def complete(
        self, messages: Sequence[Message], *, max_output_tokens: int
    ) -> Completion:
        """Return just the answer and usage, excluding reasoning text."""
        ...


class LLMError(Exception):
    """A model call failed, independently of the proof."""


class FakeLLM:
    def __init__(self, replies: Sequence[Completion], model: str = "fake") -> None:
        self.model = model
        self.calls: list[list[Message]] = []
        self._replies = iter(replies)

    def complete(
        self, messages: Sequence[Message], *, max_output_tokens: int
    ) -> Completion:
        """Keep a snapshot of the prompt and consume one scripted reply."""
        self.calls.append(list(messages))
        try:
            return next(self._replies)
        except StopIteration:
            raise LLMError("No scripted replies left") from None
