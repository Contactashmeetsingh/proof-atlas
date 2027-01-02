"""Exercise a private instance of the installed checker over its Unix socket."""

import json
import os
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from atlas.lean_checker.runner import check_source
from atlas.lean_checker.source import CONTRACTS, Source, banned_text
from jsonschema import Draft202012Validator

SOCKET = "/tmp/test.sock"
CURL = ["curl", "-sS", "--unix-socket", SOCKET]
PROOF = dict(mode="proof", name="demo", statement="True", proof_body="trivial")
CASES = json.loads(Path("/tmp/cases.json").read_text())


def call(path: str, body: dict | None = None, expected: int = 200) -> dict:
    """Fail on transport errors as well as unexpected HTTP statuses."""
    args = CURL + ["-w", "\n%{http_code}", "http://localhost/" + path]
    if body is not None:
        args += ["--json", json.dumps(body)]
    data, code = subprocess.check_output(args, text=True).rsplit("\n", 1)
    assert int(code) == expected, (code, data)
    return json.loads(data) if expected == 200 else {}


def _commands() -> None:
    output = subprocess.check_output(
        ["lake", "env", "lean", "/tmp/commands.lean"], text=True
    )
    tokens = set(output.splitlines()) - {"?", "$", "/--", "/-!"}
    assert tokens, "Lean returned an empty command inventory"
    missed = sorted(t for t in tokens if not banned_text(dict(PROOF, proof_body=t)))
    assert not missed, f"Unblocked command tokens: {missed}"
    print(f"{len(tokens)} command tokens blocked")


def _forged_theorem() -> None:
    # Exercise the second defense directly. HTTP always applies the text check.
    query = next(c["request"] for c in CASES if c["id"] == "forged_theorem")
    result = check_source(Source(query), query.get("timeout_s", 60))
    assert result["status"] == "rejected", result
    assert result["rejected_reason"] == "kernel_recheck", result
    assert result["rejected_detail"].startswith("leanchecker found a problem in")
    print("forged_theorem without text check:", result["rejected_reason"])


def _cases() -> None:
    schema = json.loads((CONTRACTS / "lean_check.schema.json").read_text())
    response = Draft202012Validator(schema | {"$ref": "#/$defs/response"})
    version = call("version")
    assert set(version) == {"lean_version", "mathlib_rev", "contract_version"}
    assert version["contract_version"] == 2
    durations, compiled = [], []
    for case in CASES:
        result = call("check", case["request"])
        response.validate(result)
        ms = result["duration_ms"]
        print(case["id"], result["status"], ms, "ms")
        assert (case["expect"] | version).items() <= result.items(), result
        durations.append(ms)
        if result["rejected_reason"] != "banned_text":
            compiled.append(ms)
    print(f"{len(durations)} cases passed, p50 {median(durations)} ms")
    print(f"{len(compiled)} Lean invocations, p50 {median(compiled)} ms")


def _positions() -> None:
    body = "skip\nexact unknownName"
    parent = dict(name="parent", statement="True", proof_body=body)
    for changes, part, dep, line, col in [
        ({"statement": "True ∧\n  unknownName"}, "statement", None, 2, 2),
        ({"proof_body": body}, "proof_body", None, 2, 6),
        ({"dependencies": [parent]}, "dependency", "parent", 2, 6),
        ({}, "checker", None, 13, 0),
    ]:
        messages = call("check", PROOF | changes)["messages"]
        assert any(
            (m["part"], m["dependency"], m["line"], m["col"]) == (part, dep, line, col)
            for m in messages
        ), messages
    print("all four message positions passed")


def _crash() -> None:
    # This test runs alone in a disposable PID namespace after warm-up.
    with ThreadPoolExecutor() as pool:
        request = pool.submit(call, "check", PROOF, 500)
        for _ in range(200):
            for path in Path("/proc").glob("[0-9]*/comm"):
                try:
                    if path.read_text().strip() == "lean":
                        os.kill(int(path.parent.name), signal.SIGKILL)
                        request.result()
                        print("Lean crash: 500")
                        return
                except FileNotFoundError:
                    continue
            time.sleep(0.05)
        raise AssertionError("Lean process not found")


command = ["uvicorn", "atlas.lean_checker.app:app", "--uds", SOCKET, "--no-access-log"]
with subprocess.Popen(command) as server:
    try:
        for _ in range(200):
            if Path(SOCKET).exists():
                break
            time.sleep(0.05)
        call("health", expected=503)
        call("check", PROOF, 503)
        print("pre-warm health and check: 503")
        retry = ["-f", "--retry", "310", "--retry-delay", "2", "-o", "/dev/null"]
        subprocess.run(CURL + retry + ["http://localhost/health"], check=True)
        call("check", dict(PROOF, timeout_s=0), 422)
        duplicate = dict(name="demo", statement="True", proof_body="trivial")
        call("check", dict(PROOF, dependencies=[duplicate]), 422)
        _cases()
        _commands()
        _forged_theorem()
        _positions()
        _crash()
    finally:
        server.terminate()
