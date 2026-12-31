"""Keep the phase-zero commands honest until the services arrive."""

import subprocess
from pathlib import Path

import pytest

FUTURE_TARGETS = {
    "test-lean": "CX-02",
    "test-int": "CX-05",
    "e2e": "CX-07",
    "chaos-test": "CX-08",
    "chaos-demo": "CX-08",
    "sandbox-test": "CX-09",
    "label": "CX-10",
    "eval-checker": "CX-10",
    "gate": "CX-12",
    "promote": "CX-12",
    "rollback": "CX-12",
}


@pytest.mark.parametrize(("target", "task"), FUTURE_TARGETS.items())
def test_future_target(target: str, task: str) -> None:
    """An unavailable target must point to its task and fail the build."""
    result = subprocess.run(
        ["make", target],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert f"not implemented yet ({task})" in result.stdout
