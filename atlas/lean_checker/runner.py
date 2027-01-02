"""Lean process lifetime and startup checks."""

import json
import logging
import os
import signal
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from .source import Source, verdict


def _process(
    args: list[str], deadline: float, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    if time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(args, 0)
    with subprocess.Popen(
        args,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    ) as proc:
        try:
            output, errors = proc.communicate(timeout=deadline - time.monotonic())
        except subprocess.TimeoutExpired:
            # Lake launches child processes. Killing only Lake leaks the proof.
            os.killpg(proc.pid, signal.SIGKILL)
            raise
    return subprocess.CompletedProcess(args, proc.returncode, output, errors)


def run(text: str, directory: Path, deadline: float) -> tuple[list[dict], int]:
    """Compile the supplied text into a private Check module."""
    source = directory / "Check.lean"
    source.write_text(text, encoding="utf-8")
    args = [
        "lake",
        "env",
        "lean",
        "--json",
        f"--root={directory}",
        "-o",
        str(source.with_suffix(".olean")),
        str(source),
    ]
    result = _process(args, deadline)
    return [json.loads(line) for line in result.stdout.splitlines()], result.returncode


def check_source(source: Source, timeout: int) -> dict:
    """Recheck only candidate proofs, using the remaining compilation budget."""
    deadline = time.monotonic() + timeout
    with TemporaryDirectory() as tmp:
        result = verdict(source, *run(source.text, Path(tmp), deadline))
        if result["status"] != "proved":
            return result

        # Lake adds its project paths to the inherited LEAN_PATH.
        env = dict(os.environ, LEAN_PATH=tmp)
        checked = _process(["lake", "env", "leanchecker", "Check"], deadline, env)
        if checked.returncode == 0:
            return result
        detail = checked.stderr.decode(errors="replace")
        if not detail.startswith("leanchecker found a problem in"):
            raise RuntimeError(f"leanchecker failed (exit {checked.returncode})")
        return result | dict(
            status="rejected",
            rejected_reason="kernel_recheck",
            rejected_detail=detail[:4000],
        )


def warm_up(ready: Event) -> None:
    """Signal readiness only after Mathlib loads successfully."""
    while True:
        try:
            with TemporaryDirectory() as tmp:
                raw, code = run("import Mathlib\n", Path(tmp), time.monotonic() + 300)
            if code or any(m["severity"] == "error" for m in raw):
                raise RuntimeError(f"Mathlib import failed (exit {code})")
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError, KeyError):
            logging.exception("Mathlib warm-up failed. Retrying in 5 seconds.")
            time.sleep(5)
        else:
            ready.set()
            return
