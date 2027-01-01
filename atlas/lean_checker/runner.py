"""Lean process lifetime and startup checks."""

import json
import logging
import os
import signal
import subprocess
import time
from tempfile import NamedTemporaryFile
from threading import Event


def run(text: str, timeout: int) -> tuple[list[dict], int]:
    """Run an isolated Lake process group and collect Lean JSON messages."""
    with NamedTemporaryFile(suffix=".lean", mode="w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        with subprocess.Popen(
            ["lake", "env", "lean", "--json", file.name],
            start_new_session=True,
            stdout=subprocess.PIPE,
        ) as proc:
            try:
                output, _ = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                # Lake launches Lean as a child. Killing only Lake leaks the proof.
                os.killpg(proc.pid, signal.SIGKILL)
                raise
    return [json.loads(line) for line in output.splitlines()], proc.returncode


def warm_up(ready: Event) -> None:
    """Signal readiness only after Mathlib loads successfully."""
    while True:
        try:
            raw, code = run("import Mathlib\n", 300)
            if code or any(m["severity"] == "error" for m in raw):
                raise RuntimeError(f"Mathlib import failed (exit {code})")
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError, KeyError):
            logging.exception("Mathlib warm-up failed. Retrying in 5 seconds.")
            time.sleep(5)
        else:
            ready.set()
            return
