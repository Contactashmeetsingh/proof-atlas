import json
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from atlas.common.llm import (
    CassetteLLM,
    CassetteMiss,
    Completion,
    FakeLLM,
    LLMError,
    Message,
    RecordingLLM,
)

ASK = [Message("user", "2 + 2?")]
ANSWER = Completion("4", "stop", "served", 3, 1, 2)


def test_record_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("network"))
    path = tmp_path / "calls.json"
    replies = [ANSWER, replace(ANSWER, text="four")]
    fake = FakeLLM(replies, model="configured")
    recorder = RecordingLLM(fake, path, "test-key")
    for reply in replies:
        assert recorder.complete(ASK, max_output_tokens=5) == reply
    assert fake.calls == [ASK, ASK]
    with pytest.raises(LLMError):
        fake.complete(ASK, max_output_tokens=5)
    assert json.loads(path.read_text())[0]["request"] == {
        "model": "configured",
        "messages": [{"role": "user", "content": "2 + 2?"}],
        "max_output_tokens": 5,
    }
    replay = CassetteLLM(path, model="configured")
    with pytest.raises(CassetteMiss):
        CassetteLLM(path, model="served").complete(ASK, max_output_tokens=5)
    with pytest.raises(CassetteMiss):
        replay.complete([], max_output_tokens=5)
    with pytest.raises(CassetteMiss):
        replay.complete(ASK, max_output_tokens=6)
    for reply in replies:
        assert replay.complete(ASK, max_output_tokens=5) == reply
    with pytest.raises(CassetteMiss):
        replay.complete(ASK, max_output_tokens=5)


@pytest.mark.parametrize("in_prompt", [True, False])
def test_key_never_written(tmp_path: Path, in_prompt: bool) -> None:
    path = tmp_path / "calls.json"
    key = 'dummy"key'
    prompt = [Message("user", key)] if in_prompt else ASK
    reply = ANSWER if in_prompt else replace(ANSWER, text=f"echo {key}")
    recorder = RecordingLLM(FakeLLM([reply]), path, key)
    with pytest.raises(LLMError) as error:
        recorder.complete(prompt, max_output_tokens=5)
    assert key not in str(error.value)
    assert not path.exists()
