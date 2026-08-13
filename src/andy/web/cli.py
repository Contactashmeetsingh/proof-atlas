"""CLI integration for Andy's local Web application."""

from __future__ import annotations

import argparse
import ipaddress


def _port(value: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535") from exc
    if not 1 <= parsed <= 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")
    return parsed


def _loopback_host(value: str) -> str:
    host = str(value or "").strip()
    normalized = host.strip("[]").rstrip(".").casefold()
    if normalized == "localhost":
        return host
    try:
        if ipaddress.ip_address(normalized).is_loopback:
            return host
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(
        "host must be a loopback address: 127.0.0.1, ::1, or localhost"
    )


def add_web_parser(subparsers) -> argparse.ArgumentParser:
    """Register the local `andy web` server command."""
    parser = subparsers.add_parser("web", help="Start Andy's local Web interface")
    parser.add_argument(
        "--host",
        type=_loopback_host,
        default="127.0.0.1",
        help="Interface to bind (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=8765,
        help="TCP port to bind (default: 8765).",
    )
    return parser


def run_web_command(andy_app, args) -> int:
    """Run one local Uvicorn process with a single research worker."""
    import uvicorn

    from andy.web.app import create_app

    uvicorn.run(
        create_app(andy_app),
        host=str(args.host),
        port=int(args.port),
        log_level="info",
    )
    return 0


__all__ = ["add_web_parser", "run_web_command"]
