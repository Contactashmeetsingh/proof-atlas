import json
from http.server import BaseHTTPRequestHandler
from socketserver import UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock

import pytest
from atlas.formalizer.checker import CheckerError, SocketChecker, retry


def test_socket() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response_only(503)
            self.end_headers()

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response_only(200)
            self.end_headers()
            self.wfile.write(json.dumps({self.path: json.loads(body)}).encode())

    with TemporaryDirectory(dir="/tmp") as folder:
        client = SocketChecker(folder + "/checker.sock")
        with UnixStreamServer(client.path, Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.01,))
            thread.start()
            try:
                with pytest.raises(CheckerError) as exc:
                    client.version()
                assert exc.value.status == 503
                assert client.check({"timeout_s": 300}) == {
                    "/check": {"timeout_s": 300}
                }
            finally:
                server.shutdown()
                thread.join()


def test_transient_failures() -> None:
    waits = []
    call = Mock(
        side_effect=[CheckerError(500), CheckerError(503), {"status": "proved"}]
    )
    assert retry(call, waits.append) == {"status": "proved"}
    assert waits == [5]


@pytest.mark.parametrize(
    "duration, starts, waits",
    [(330, [0, 335], [5]), (599, [0], [1]), (600, [0], [])],
)
def test_retry_counts_call_time(duration: int, starts: list, waits: list) -> None:
    calls, delays = [], []

    def clock() -> int:
        return duration * len(calls) + sum(delays)

    def silent() -> dict:
        calls.append(clock())
        raise CheckerError(None)

    with pytest.raises(CheckerError):
        retry(silent, delays.append, clock=clock)
    assert calls == starts
    assert delays == waits
