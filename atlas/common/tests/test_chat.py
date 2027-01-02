import json
import time
import traceback
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Barrier, Thread
from unittest.mock import patch

import pytest
from atlas.common import llm

KEY = "made-up-key"
USAGE = {"prompt_tokens": 8, "completion_tokens": 3, "prompt_cache_hit_tokens": 2}


def answer(reason: str = "stop", usage: dict = USAGE, text: str | None = "") -> bytes:
    message = {"content": text, "reasoning_content": "private"}
    choice = {"finish_reason": reason, "message": message}
    return json.dumps({"model": "served", "choices": [choice], "usage": usage}).encode()


@pytest.fixture
def server() -> Iterator[tuple[str, list, list]]:
    replies: list[tuple[int, bytes | None]] = []
    calls: list[tuple] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers["Authorization"], body))
            status, data = replies.pop(0)
            if status == 0:
                return  # Drop the connection before sending any headers.
            self.send_response(status)
            self.end_headers()
            if data is None:
                time.sleep(0.2)
                data = answer()
            if data == b"\n":
                for _ in range(40):
                    try:
                        self.wfile.write(data)
                    except ConnectionError:
                        return  # The client closed the connection at its deadline.
                    time.sleep(0.02)
                data = answer()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}/v1/", replies, calls
        finally:
            http.shutdown()
            thread.join()


@pytest.mark.parametrize(
    "status, data, attempts",
    [
        (0, b"", 1),
        (302, KEY.encode(), 1),
        (401, KEY.encode(), 1),
        (402, KEY.encode(), 1),
        (429, KEY.encode(), 3),
        (500, KEY.encode(), 3),
        (503, KEY.encode(), 3),
        (200, None, 1),
        (200, b"\n", 1),
        (200, KEY.encode(), 1),
        (200, answer(usage={}), 1),
        (200, answer("aborted"), 1),
        (200, answer("insufficient_system_resource"), 1),
    ],
)
def test_errors(server: tuple, status: int, data: bytes | None, attempts: int) -> None:
    url, replies, calls = server
    replies.extend([(status, data)] * attempts)
    waits: list[float] = []
    client = llm.ChatCompletionsLLM(
        url,
        "test",
        KEY,
        5,
        sleep=waits.append,
        read_timeout=0.1 if data in (None, b"\n") else 2,
    )
    expected = llm.LLMRefused if status in (401, 402) else llm.LLMUnavailable
    start = time.monotonic()
    with pytest.raises(expected) as error:
        client.complete([], max_output_tokens=5)
    if data == b"\n":
        assert time.monotonic() - start < 0.6
    assert KEY not in "".join(traceback.format_exception(error.value))
    assert waits == ([2, 8] if attempts == 3 else [])
    if status < 400:
        with pytest.raises(llm.BudgetExceeded):
            client.complete([], max_output_tokens=1)
        assert len(calls) == attempts
    else:
        replies.append((200, answer("length", text=None)))
        reply = client.complete([], max_output_tokens=5)
        assert reply == llm.Completion("", "length", "served", 8, 2, 3)
        assert len(calls) == attempts + 1


def test_budget(server: tuple) -> None:
    url, replies, calls = server
    waits: list[float] = []
    client = llm.ChatCompletionsLLM(url, "test", KEY, 5, sleep=waits.append)
    with pytest.raises(ValueError):
        client.complete([], max_output_tokens=-5)
    with patch(
        "socket.create_connection", side_effect=ConnectionRefusedError(KEY)
    ) as dial:
        with pytest.raises(llm.LLMUnavailable) as error:
            client.complete([], max_output_tokens=5)
    assert dial.call_args.args[1] == 10
    assert KEY not in "".join(traceback.format_exception(error.value))
    assert waits == [2, 8]
    replies.append((200, answer()))
    assert client.complete([], max_output_tokens=5).text == ""
    with pytest.raises(llm.BudgetExceeded):
        client.complete([], max_output_tokens=3)
    usage = {"prompt_tokens": 1, "completion_tokens": 2}
    replies.append((200, answer("tool_calls", usage)))
    reply = client.complete([], max_output_tokens=2)
    assert reply == llm.Completion("", "other", "served", 1, 0, 2)
    assert len(calls) == 2


def test_usage_above_limit(server: tuple) -> None:
    url, replies, calls = server
    client = llm.ChatCompletionsLLM(url, "test", KEY, 4)
    replies.append((200, answer()))
    assert client.complete([], max_output_tokens=2).output_tokens == 3
    with pytest.raises(llm.BudgetExceeded):
        client.complete([], max_output_tokens=2)
    assert len(calls) == 1


def test_shared_budget(server: tuple) -> None:
    url, replies, calls = server
    client = llm.ChatCompletionsLLM(url, "test", KEY, 6)
    replies.extend([(200, answer())] * 5)
    start = Barrier(5)

    def request() -> llm.Completion:
        start.wait(timeout=5)
        return client.complete([], max_output_tokens=3)

    with ThreadPoolExecutor(5) as pool:
        jobs = [pool.submit(request) for _ in range(5)]
    errors = [job.exception() for job in jobs]
    assert errors.count(None) == len(calls) == 2
    assert sum(isinstance(e, llm.BudgetExceeded) for e in errors) == 3


def test_interrupt_keeps_reservation(server: tuple) -> None:
    url, replies, calls = server
    client = llm.ChatCompletionsLLM(url, "test", KEY, 3)
    replies.append((200, answer()))
    with patch("http.client.HTTPResponse.read", side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            client.complete([], max_output_tokens=3)
    with pytest.raises(llm.BudgetExceeded):
        client.complete([], max_output_tokens=1)
    assert len(calls) == 1


def test_http_only_on_local_hosts() -> None:
    for host in ("example.invalid", "localhost.example.invalid", "127.0.0.2"):
        with pytest.raises(ValueError):
            llm.ChatCompletionsLLM(f"http://{host}", "test", KEY, 5)
    llm.ChatCompletionsLLM("http://localhost:8000", "test", KEY, 5)
    llm.ChatCompletionsLLM("https://example.invalid", "test", KEY, 5)


@pytest.mark.parametrize(
    "host, key",
    [
        (f"user:{KEY}@localhost", KEY),
        (f"{KEY}@localhost", KEY),
        (f"localhost:{KEY}", KEY),
        ("localhost:65536", KEY),
        ("localhost", KEY + "\n"),
        ("localhost", KEY + "é"),
    ],
)
def test_invalid_credentials_and_ports(host: str, key: str) -> None:
    with pytest.raises(ValueError) as error:
        llm.ChatCompletionsLLM(f"https://{host}", "test", key, 5)
    assert KEY not in "".join(traceback.format_exception(error.value))


def test_settings(server: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    url, replies, calls = server
    monkeypatch.setenv("ATLAS_TEST_BASE_URL", url)
    monkeypatch.setenv("ATLAS_TEST_MODEL", "test")
    monkeypatch.delenv("CX03_DUMMY_SECRET", raising=False)
    monkeypatch.setenv(KEY, "dummy")
    for value in (KEY, "CX03_DUMMY_SECRET"):
        monkeypatch.setenv("ATLAS_TEST_API_KEY_ENV", value)
        with pytest.raises(ValueError, match="ATLAS_TEST_API_KEY_ENV") as error:
            llm.open_llm("test", live=True, output_token_budget=5)
        assert value not in "".join(traceback.format_exception(error.value))
    monkeypatch.setenv("CX03_DUMMY_SECRET", KEY)
    with pytest.raises(ValueError):
        llm.open_llm("test", output_token_budget=5)
    with pytest.raises(ValueError):
        llm.open_llm("test", live=True)
    fields = ("n", "max_completion_tokens", "model", "messages", "max_tokens", "stream")
    for field in fields:
        monkeypatch.setenv("ATLAS_TEST_OPTIONS", json.dumps({field: True}))
        with pytest.raises(ValueError, match="ATLAS_TEST_OPTIONS"):
            llm.open_llm("test", live=True, output_token_budget=5)
        with pytest.raises(ValueError):
            llm.ChatCompletionsLLM(url, "test", KEY, 5, options={field: 2})
    monkeypatch.setenv("ATLAS_TEST_OPTIONS", '{"reasoning_effort":"high"}')
    replies.append((200, answer()))
    client = llm.open_llm("test", live=True, output_token_budget=5)
    client.complete([llm.Message("user", "hello")], max_output_tokens=5)
    ((path, auth, body),) = calls
    assert (path, auth) == ("/v1/chat/completions", f"Bearer {KEY}")
    assert body.pop("messages") == [dict(role="user", content="hello")]
    assert body == dict(
        model="test", stream=False, reasoning_effort="high", max_tokens=5
    )


def test_budget_rechecked_after_wait(server: tuple) -> None:
    url, replies, calls = server
    replies.extend([(429, b""), (200, answer())])

    def spend_during_wait(delay: float) -> None:
        client.complete([], max_output_tokens=3)

    client = llm.ChatCompletionsLLM(url, "test", KEY, 5, sleep=spend_during_wait)
    with pytest.raises(llm.BudgetExceeded):
        client.complete([], max_output_tokens=5)
    assert len(calls) == 2
