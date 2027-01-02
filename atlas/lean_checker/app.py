"""Local Lean checker. Run in the pinned Lake project directory."""

import json
import subprocess
import time
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore, Event, Thread

from fastapi import FastAPI, HTTPException
from jsonschema import Draft202012Validator

from .runner import check_source, warm_up
from .source import CONTRACTS, Source, banned_text

schema = json.loads((CONTRACTS / "lean_check.schema.json").read_text())
request = Draft202012Validator(schema | {"$ref": "#/$defs/request"})
defaults = dict(messages=[], axioms=None, rejected_reason=None, rejected_detail=None)
project = (
    Path.cwd()
    if Path("lakefile.toml").is_file()
    else CONTRACTS.parent / "atlas/lean_project"
)
mathlib = tomllib.loads((project / "lakefile.toml").read_text())["require"][0]
lean = (
    (project / "lean-toolchain").read_text().strip().removeprefix("leanprover/lean4:v")
)
ready = Event()
slots = BoundedSemaphore(3)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    Thread(target=warm_up, args=(ready,), daemon=True).start()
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
    return dict(contract_version=2, lean_version=lean, mathlib_rev=mathlib["rev"])


def _judge(query: dict) -> dict:
    if token := banned_text(query):
        return dict(
            status="rejected", rejected_reason="banned_text", rejected_detail=token
        )
    source = Source(query)
    try:
        return check_source(source, query.get("timeout_s", 60))
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    except (OSError, RuntimeError) as error:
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
