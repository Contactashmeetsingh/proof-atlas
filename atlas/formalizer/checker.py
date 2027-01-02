"""HTTP over the checker's private Unix socket."""

import json
import time
from collections.abc import Callable
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from socket import AF_UNIX, socket
from typing import Protocol

Wait = Callable[[float], None]
Clock = Callable[[], float]


class CheckerError(Exception):
    """One unsuccessful request, or no HTTP response when status is None."""

    def __init__(self, status: int | None) -> None:
        self.status = status
        super().__init__(f"Checker HTTP {status}" if status else "Checker unavailable")


class Checker(Protocol):
    def version(self) -> dict:
        """Identify the checker and toolchain."""
        ...

    def check(self, request: dict) -> dict:
        """Submit a statement or proof once."""
        ...


class SocketChecker:
    """Make one local connection per call so retries start cleanly."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)

    def version(self) -> dict:
        """Fetch the versions used for cache keys."""
        return self._call("GET", "/version", None, 10)

    def check(self, request: dict) -> dict:
        """Allow 30 seconds for the text check, cleanup and response delivery.

        Lean and the kernel recheck already share timeout_s.
        """
        return self._call(
            "POST", "/check", json.dumps(request), request.get("timeout_s", 60) + 30
        )

    def _call(self, method: str, path: str, body: str | None, timeout: int) -> dict:
        try:
            with closing(HTTPConnection("localhost")) as conn:
                conn.sock = socket(AF_UNIX)
                conn.sock.settimeout(timeout)
                conn.sock.connect(self.path)
                conn.request(method, path, body, {"Content-Type": "application/json"})
                with conn.getresponse() as reply:
                    if reply.status != 200:
                        raise CheckerError(reply.status)
                    return json.load(reply)
        except (OSError, HTTPException, ValueError) as error:
            raise CheckerError(None) from error


def retry(
    call: Callable[[], dict], sleep: Wait = time.sleep, clock: Clock = time.monotonic
) -> dict:
    """Start retries only within ten minutes of the first try, calls included."""
    deadline = clock() + 600
    crashed = False
    while True:
        try:
            return call()
        except CheckerError as error:
            if error.status == 500 and not crashed:
                crashed = True
            elif error.status in (503, None):
                remaining = deadline - clock()
                if remaining <= 0:
                    raise
                sleep(min(5, remaining))
            else:
                raise
            if clock() >= deadline:
                raise
