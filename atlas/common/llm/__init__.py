"""Give Atlas one interface for scripted, recorded and live model calls.

Live calls deliberately require explicit consent and a token budget so a
configured API key alone cannot turn a test into a paid request.
"""

import json
import os
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager, suppress
from dataclasses import asdict, dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from socket import SHUT_RDWR, socket
from tempfile import TemporaryDirectory
from threading import Lock, Timer
from typing import Literal, Protocol
from urllib.parse import urlsplit

from ..config import llm_settings, validate_options


@dataclass(frozen=True)
class Message:
    """One turn in the conversation sent to a model."""

    role: Literal["system", "user", "assistant"]
    content: str


Messages = Sequence[Message]


@dataclass(frozen=True)
class Completion:
    """The answer, finish reason and token usage reported by the provider."""

    text: str
    finish_reason: Literal["stop", "length", "other"]
    model: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int


class LLM(Protocol):
    """Common interface for model calls and offline substitutes."""

    model: str

    def complete(self, messages: Messages, *, max_output_tokens: int) -> Completion:
        """Return just the answer and usage, excluding reasoning text."""
        ...


class LLMError(Exception):
    """A model call failed, independently of the proof."""


def _check_limit(limit: int) -> None:
    if type(limit) is not int or limit < 1:
        raise ValueError("Expected a positive output token limit")


class FakeLLM:
    """Capture prompts and return scripted replies in order."""

    def __init__(self, replies: Sequence[Completion], model: str = "fake") -> None:
        self.model = model
        self.calls: list[list[Message]] = []
        self._replies = iter(replies)

    def complete(self, messages: Messages, *, max_output_tokens: int) -> Completion:
        """Keep a snapshot of the prompt and consume one scripted reply."""
        _check_limit(max_output_tokens)
        self.calls.append(list(messages))
        reply = next(self._replies, None)
        if reply is None:
            raise LLMError("No scripted replies left")
        return reply


class CassetteMiss(LLMError):
    """No unused reply matches the full request."""


def _request(model: str, messages: Messages, limit: int) -> dict:
    _check_limit(limit)
    prompt = [asdict(m) for m in messages]
    return dict(model=model, messages=prompt, max_output_tokens=limit)


class CassetteLLM:
    """Replay each recorded request once without a network connection."""

    def __init__(self, path: Path, model: str) -> None:
        self.model = model
        self._calls = json.loads(path.read_text(encoding="utf-8"))

    def complete(self, messages: Messages, *, max_output_tokens: int) -> Completion:
        """Consume the oldest matching call, leaving unrelated calls available."""
        request = _request(self.model, messages, max_output_tokens)
        for index, call in enumerate(self._calls):
            if call["request"] == request:
                return Completion(**self._calls.pop(index)["response"])
        raise CassetteMiss("No matching call left")


class RecordingLLM:
    """Record another provider's calls in a new cassette for offline tests."""

    def __init__(self, llm: LLM, path: Path, api_key: str) -> None:
        if path.exists() or path.is_symlink():
            raise LLMError("Refusing to overwrite a cassette")
        self.model = llm.model
        self._llm, self._path, self._key = llm, path, api_key
        self._calls: list[dict] = []

    def complete(self, messages: Messages, *, max_output_tokens: int) -> Completion:
        """Save only public request and completion fields after checking for leaks."""
        request = _request(self.model, messages, max_output_tokens)
        reply = self._llm.complete(messages, max_output_tokens=max_output_tokens)
        calls = [*self._calls, {"request": request, "response": asdict(reply)}]
        text = json.dumps(calls, ensure_ascii=False, indent=2)
        escaped = json.dumps(self._key, ensure_ascii=False)[1:-1]
        if self._key in text or escaped in text:
            raise LLMError("Refusing to record a secret")
        data = text.encode("utf-8")
        with TemporaryDirectory(dir=self._path.parent) as folder:
            pending = Path(folder) / "calls.json"
            pending.write_bytes(data)
            if self._calls:
                os.replace(pending, self._path)
            else:
                # Only the first write must fail if another recorder got here first.
                try:
                    os.link(pending, self._path)
                except FileExistsError:
                    raise LLMError("Refusing to overwrite a cassette") from None
        self._calls = calls
        return reply


class LLMUnavailable(LLMError):
    """The provider could not return a usable answer."""


class LLMRefused(LLMError):
    """The provider rejected the request."""


class BudgetExceeded(LLMError):
    """The request could spend more tokens than remain."""


_BAD_RESPONSE = (ValueError, LookupError, TypeError, AttributeError, RecursionError)


def _valid_count(value: object) -> bool:
    return type(value) is int and value >= 0


def _parse(data: bytes) -> Completion:
    result = json.loads(data)
    choice, usage = result["choices"][0], result["usage"]
    reason = choice["finish_reason"]
    if reason in ("aborted", "insufficient_system_resource"):
        raise LLMUnavailable("Provider stopped early")
    text, model = choice["message"]["content"], result["model"]
    if text is None:
        text = ""
    if not all(isinstance(s, str) for s in (text, model, reason)):
        raise LLMUnavailable("Invalid completion")
    inputs, outputs = usage["prompt_tokens"], usage["completion_tokens"]
    details = usage.get("prompt_tokens_details") or {}
    cached = usage.get("prompt_cache_hit_tokens", details.get("cached_tokens", 0))
    if not all(map(_valid_count, (inputs, outputs, cached))) or cached > inputs:
        raise LLMUnavailable("Invalid token counts")
    finish = reason if reason in ("stop", "length") else "other"
    return Completion(text, finish, model, inputs, cached, outputs)


@contextmanager
def _deadline(sock: socket, seconds: float) -> Iterator[None]:
    # Blank lines reset a socket's idle timeout. Interrupt even a busy read.
    def interrupt() -> None:
        with suppress(OSError):  # The peer may already have closed the socket.
            sock.shutdown(SHUT_RDWR)

    sock.settimeout(seconds)
    end = time.monotonic() + seconds
    timer = Timer(seconds, interrupt)
    timer.start()
    try:
        yield
        if time.monotonic() >= end:
            raise LLMUnavailable("Answer deadline exceeded")
    finally:
        timer.cancel()


class ChatCompletionsLLM:
    """Call a chat completions endpoint within a lifetime output token budget."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        output_token_budget: int,
        *,
        options: dict | None = None,
        sleep: Callable[[float], None] = time.sleep,
        read_timeout: float = 600,
    ) -> None:
        if not _valid_count(output_token_budget):
            raise ValueError("Expected a nonnegative token budget")
        if not api_key or not api_key.isascii() or not api_key.isprintable():
            raise ValueError("Invalid API key for Authorization header")
        try:
            url = urlsplit(base_url)
            port = url.port
        except ValueError:
            raise ValueError("Invalid base URL or port") from None
        if url.username is not None or port == 0 or url.netloc.endswith(":"):
            raise ValueError("Invalid base URL credentials or port")
        local_http = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")
        if not url.hostname or (url.scheme != "https" and not local_http):
            raise ValueError("Base URL must use HTTPS except on localhost or 127.0.0.1")
        self.model = model
        self._connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
        self._host = url.netloc
        self._path = url.path.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._headers["Content-Type"] = "application/json"
        if options is not None:
            validate_options(options)
        self._options = dict(options or {}, stream=False)
        self._sleep, self._timeout = sleep, read_timeout
        self._remaining = output_token_budget
        self._lock = Lock()

    def complete(self, messages: Messages, *, max_output_tokens: int) -> Completion:
        """Retry only failures known to be free, checking the budget on every try."""
        _check_limit(max_output_tokens)
        body = dict(self._options, model=self.model, max_tokens=max_output_tokens)
        body["messages"] = [asdict(m) for m in messages]
        data = json.dumps(body).encode()
        for delay in (0, 2, 8):
            if delay:
                self._sleep(delay)
            with self._lock:
                if max_output_tokens > self._remaining:
                    raise BudgetExceeded("Output token budget exceeded")
                # An interrupted request may already have been billed.
                self._remaining -= max_output_tokens
                try:
                    reply = self._post(data)
                except LLMRefused:
                    self._remaining += max_output_tokens
                    raise
                used = 0 if reply is None else reply.output_tokens
                self._remaining += max_output_tokens - used
                if reply is not None:
                    return reply
        raise LLMUnavailable("Provider unavailable after three attempts")

    def _post(self, data: bytes) -> Completion | None:
        # None means the call is safe to retry. Once connected, a dropped
        # response may still have been billed, even if no headers arrived.
        with closing(self._connection(self._host, timeout=10)) as conn:
            try:
                conn.connect()
            except OSError:
                return None
            try:
                with _deadline(conn.sock, self._timeout):
                    conn.request("POST", self._path, data, self._headers)
                    with conn.getresponse() as response:
                        status = response.status
                        if status == 429 or 500 <= status < 600:
                            return None
                        if 400 <= status < 500:
                            raise LLMRefused(f"Request refused (HTTP {status})")
                        if not 200 <= status < 300:
                            raise LLMUnavailable("Unexpected HTTP status")
                        body = response.read()
                return _parse(body)
            except (OSError, HTTPException, *_BAD_RESPONSE):
                raise LLMUnavailable("Unreadable provider response") from None


def open_llm(
    role: str, *, live: bool = False, output_token_budget: int | None = None
) -> ChatCompletionsLLM:
    """Require explicit consent and a budget before reading any key."""
    if live is not True or output_token_budget is None:
        raise ValueError("Live access and an output token budget are required")
    settings = llm_settings(role)
    return ChatCompletionsLLM(**settings, output_token_budget=output_token_budget)
