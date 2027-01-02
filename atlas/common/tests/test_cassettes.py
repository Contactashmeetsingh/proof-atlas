import json
import socket
import traceback
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from atlas.common import llm

ASK = [llm.Message("user", "2 + 2?")]
ANSWER = llm.Completion("4", "stop", "served", 3, 1, 2)


def test_record_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("network"))
    path = tmp_path / "calls.json"
    replies = [ANSWER, replace(ANSWER, text="four")]
    fake = llm.FakeLLM(replies, model="configured")
    recorder = llm.RecordingLLM(fake, path, "test-key")
    competing = llm.RecordingLLM(llm.FakeLLM([ANSWER]), path, "test-key")
    for reply in replies:
        assert recorder.complete(ASK, max_output_tokens=5) == reply
    with pytest.raises(llm.LLMError):
        llm.RecordingLLM(fake, path, "test-key")
    with pytest.raises(llm.LLMError):
        competing.complete(ASK, max_output_tokens=5)
    assert fake.calls == [ASK, ASK]
    with pytest.raises(llm.LLMError):
        fake.complete(ASK, max_output_tokens=5)
    assert json.loads(path.read_text())[0]["request"] == {
        "model": "configured",
        "messages": [{"role": "user", "content": "2 + 2?"}],
        "max_output_tokens": 5,
    }
    replay = llm.CassetteLLM(path, model="configured")
    with pytest.raises(llm.CassetteMiss):
        llm.CassetteLLM(path, model="served").complete(ASK, max_output_tokens=5)
    with pytest.raises(llm.CassetteMiss):
        replay.complete([], max_output_tokens=5)
    with pytest.raises(llm.CassetteMiss):
        replay.complete(ASK, max_output_tokens=6)
    for reply in replies:
        assert replay.complete(ASK, max_output_tokens=5) == reply
    with pytest.raises(llm.CassetteMiss):
        replay.complete(ASK, max_output_tokens=5)


def test_failed_update_preserves_recording(tmp_path: Path) -> None:
    path = tmp_path / "calls.json"
    fake = llm.FakeLLM([ANSWER, replace(ANSWER, text="\ud800"), ANSWER, ANSWER])
    recorder = llm.RecordingLLM(fake, path, "test-key")
    recorder.complete(ASK, max_output_tokens=5)
    original = path.read_bytes()
    with pytest.raises(UnicodeEncodeError):
        recorder.complete(ASK, max_output_tokens=5)
    assert path.read_bytes() == original
    for operation in ("pathlib.Path.write_bytes", "os.replace"):
        with patch(operation, side_effect=OSError), pytest.raises(OSError):
            recorder.complete(ASK, max_output_tokens=5)
        assert path.read_bytes() == original
        assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("in_prompt", [True, False])
def test_key_never_written(tmp_path: Path, in_prompt: bool) -> None:
    path = tmp_path / "calls.json"
    key = 'dummy"key'
    prompt = [llm.Message("user", key)] if in_prompt else ASK
    reply = ANSWER if in_prompt else replace(ANSWER, text=f"echo {key}")
    recorder = llm.RecordingLLM(llm.FakeLLM([reply]), path, key)
    with pytest.raises(llm.LLMError) as error:
        recorder.complete(prompt, max_output_tokens=5)
    assert key not in "".join(traceback.format_exception(error.value))
    assert not path.exists()


@pytest.mark.parametrize("limit", [0, -1])
def test_positive_limit(tmp_path: Path, limit: int) -> None:
    path = tmp_path / "calls.json"
    fake = llm.FakeLLM([ANSWER])
    recorder = llm.RecordingLLM(fake, path, "test-key")
    recorder.complete(ASK, max_output_tokens=1)
    replay = llm.CassetteLLM(path, fake.model)
    chat = llm.ChatCompletionsLLM("http://localhost", "test", "test-key", 1)
    with patch.object(chat, "_post") as post:
        for provider in (chat, fake, recorder, replay):
            with pytest.raises(ValueError):
                provider.complete(ASK, max_output_tokens=limit)
        post.assert_not_called()
    assert fake.calls == [ASK]
