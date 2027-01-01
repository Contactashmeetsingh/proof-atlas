"""Local Lean checker. Run in the pinned Lake project directory."""

import json
import os
import signal
import subprocess
import time
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore, Event, Thread

from fastapi import FastAPI, HTTPException
from jsonschema import Draft202012Validator

from .source import Source, banned_text, verdict

schema = json.loads(Path("lean_check.schema.json").read_text())
request = Draft202012Validator(schema | {"$ref": "#/$defs/request"})
defaults = dict(messages=[], axioms=None, rejected_reason=None, rejected_detail=None)
mathlib = tomllib.loads(Path("lakefile.toml").read_text())["require"][0]
lean = Path("lean-toolchain").read_text().strip().removeprefix("leanprover/lean4:v")
ready = Event()
slots = BoundedSemaphore(3)


def _run(text: str, timeout: int) -> tuple[list[dict], int]:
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


def _warm() -> None:
    raw, code = _run("import Mathlib\n", 180)
    if code or any(m["severity"] == "error" for m in raw):
        raise RuntimeError("Mathlib warm-up failed")
    ready.set()


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    Thread(target=_warm, daemon=True).start()
    yield


app = FastAPI(lifespan=_lifespan)


@app.get("/health")
def health() -> dict:
    """Answer probes while the first Mathlib import is still running."""
    if not ready.is_set():
        raise HTTPException(503, "Mathlib is not ready")
    return {"status": "ok"}


@app.get("/version")
def version() -> dict:
    """Identify the contract and the exact pinned Lake environment."""
    return dict(contract_version=1, lean_version=lean, mathlib_rev=mathlib["rev"])


def _judge(query: dict) -> dict:
    if token := banned_text(query):
        return dict(
            status="rejected", rejected_reason="banned_text", rejected_detail=token
        )
    source = Source(query)
    try:
        return verdict(source, *_run(source.text, query.get("timeout_s", 60)))
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    except RuntimeError as error:
        raise HTTPException(500, str(error)) from error


@app.post("/check")
def check(query: dict) -> dict:
    """Return a verdict only for valid requests handled by a healthy compiler."""
    if error := next(request.iter_errors(query), None):
        raise HTTPException(422, error.message)
    names = [item["name"] for item in [query, *query.get("dependencies", [])]]
    if len(set(names)) != len(names):
        raise HTTPException(422, "Duplicate theorem name")
    health()
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Checker busy")
    try:
        start = time.monotonic()
        result = _judge(query)
        result["duration_ms"] = round((time.monotonic() - start) * 1000)
        return version() | defaults | result
    finally:
        slots.release()
