"""Without a node verifier, Andy does exactly what upstream does."""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def test_llm_mode_matches_upstream():
    """The saved run comes from an unmodified checkout, see scenario.py."""
    result = subprocess.run(
        [sys.executable, HERE / "scenario.py"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == (HERE / "upstream_llm_run.json").read_text()
