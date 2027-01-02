import json
from http.server import BaseHTTPRequestHandler
from socket import AF_UNIX, socket
from socketserver import UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch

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
            request = json.loads(body)
            data = json.dumps({self.path: request}) if request else "not JSON"
            self.wfile.write(data.encode())

    with TemporaryDirectory(dir="/tmp") as folder:
        client = SocketChecker(folder + "/checker.sock")
        with pytest.raises(CheckerError) as exc:
            client.check({})
        assert exc.value.status is None
        assert isinstance(exc.value.__cause__, FileNotFoundError)
        with UnixStreamServer(client.path, Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.01,))
            thread.start()
            try:
                with pytest.raises(CheckerError) as exc:
                    client.version()
                assert exc.value.status == 503
                with pytest.raises(CheckerError) as exc:
                    client.check({})
                assert exc.value.status is None
                assert isinstance(exc.value.__cause__, json.JSONDecodeError)
                for seconds in (37, 300):
                    request = {"timeout_s": seconds}
                    with (
                        socket(AF_UNIX) as sock,
                        patch("atlas.formalizer.checker.socket", return_value=sock),
                    ):
                        assert client.check(request) == {"/check": request}
                        assert sock.gettimeout() == seconds + 30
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
