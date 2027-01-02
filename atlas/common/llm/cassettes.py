import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from .base import LLM, Completion, LLMError, Message


class CassetteMiss(LLMError):
    """No unused reply matches the full request."""


def _request(model: str, messages: Sequence[Message], limit: int) -> dict:
    return dict(
        model=model, messages=list(map(asdict, messages)), max_output_tokens=limit
    )


class CassetteLLM:
    def __init__(self, path: Path, model: str) -> None:
        self.model = model
        self._calls = json.loads(path.read_text(encoding="utf-8"))

    def complete(
        self, messages: Sequence[Message], *, max_output_tokens: int
    ) -> Completion:
        """Consume the oldest matching call, leaving unrelated calls available."""
        request = _request(self.model, messages, max_output_tokens)
        for index, call in enumerate(self._calls):
            if call["request"] == request:
                return Completion(**self._calls.pop(index)["response"])
        raise CassetteMiss("No matching call left")


class RecordingLLM:
    def __init__(self, llm: LLM, path: Path, api_key: str) -> None:
        self.model = llm.model
        self._llm, self._path, self._key = llm, path, api_key
        self._calls: list[dict] = []

    def complete(
        self, messages: Sequence[Message], *, max_output_tokens: int
    ) -> Completion:
        """Save only public request and completion fields after checking for leaks."""
        request = _request(self.model, messages, max_output_tokens)
        reply = self._llm.complete(messages, max_output_tokens=max_output_tokens)
        calls = [*self._calls, {"request": request, "response": asdict(reply)}]
        text = json.dumps(calls, ensure_ascii=False, indent=2)
        escaped = json.dumps(self._key, ensure_ascii=False)[1:-1]
        if self._key in text or escaped in text:
            raise LLMError("Refusing to record a secret")
        self._path.write_text(text, encoding="utf-8")
        self._calls = calls
        return reply
