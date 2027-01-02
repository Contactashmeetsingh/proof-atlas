"""Exercise verdict and HTTP failure paths without a Lean installation."""

import json
import subprocess
from unittest.mock import patch

import pytest
from atlas.lean_checker import app
from atlas.lean_checker.source import Source
from fastapi import HTTPException

PROOF = dict(mode="proof", name="demo", statement="True", proof_body="trivial")
REPORT = dict(
    pos=Source(PROOF).report,
    severity="information",
    data="'atlas_guard' does not depend on any axioms",
)
COMPILED = subprocess.CompletedProcess([], 0, json.dumps(REPORT).encode(), b"")


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("leanchecker"),
        subprocess.CompletedProcess([], 1, b"", b"module Check not found"),
        subprocess.CompletedProcess([], -9, b"", b""),
    ],
)
def test_recheck_failure(failure: Exception | subprocess.CompletedProcess) -> None:
    """A broken installation or crash must never become a proof verdict."""
    with (
        patch.object(app.ready, "is_set", return_value=True),
        patch("atlas.lean_checker.runner._process", side_effect=[COMPILED, failure]),
    ):
        with pytest.raises(HTTPException) as error:
            app.check(PROOF)
    assert error.value.status_code == 500


def test_kernel_rejection() -> None:
    """Only the documented stderr prefix indicates an invalid proof."""
    detail = "leanchecker found a problem in Check" + "!" * 4000
    invalid = subprocess.CompletedProcess([], 1, b"", detail.encode())
    with patch(
        "atlas.lean_checker.runner._process", side_effect=[COMPILED, invalid]
    ) as run:
        result = app._judge(PROOF)
    assert result["status"] == "rejected"
    assert result["rejected_reason"] == "kernel_recheck"
    assert result["rejected_detail"] == detail[:4000]
    assert result["axioms"] == []
    first, second = run.call_args_list
    assert first.args[1] == second.args[1]  # Both processes have the same deadline.


def test_recheck_timeout() -> None:
    """Running out of time in the second process still times out the request."""
    timeout = subprocess.TimeoutExpired("leanchecker", 1)
    with patch("atlas.lean_checker.runner._process", side_effect=[COMPILED, timeout]):
        assert app._judge(PROOF)["status"] == "timeout"
