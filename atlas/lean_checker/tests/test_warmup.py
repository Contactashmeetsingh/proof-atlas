"""Exercise the cold-start failure path without running Lean."""

import subprocess
from threading import Event
from unittest.mock import patch

from atlas.lean_checker.runner import warm_up


def test_warmup_recovers() -> None:
    """A timeout and a failed import must not permanently disable the service."""
    ready = Event()

    def check_wait(seconds: int) -> None:
        assert seconds > 0
        assert not ready.is_set()

    outcomes = [subprocess.TimeoutExpired("lake", 180), ([], 1), ([], 0)]
    with patch("atlas.lean_checker.runner.run", side_effect=outcomes) as run:
        with patch("time.sleep", side_effect=check_wait) as delay:
            warm_up(ready)
    assert ready.is_set()
    assert run.call_count == 3
    assert delay.call_count == 2
