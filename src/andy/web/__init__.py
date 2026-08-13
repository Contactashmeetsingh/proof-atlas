"""Local Web API for Andy research runs."""

from __future__ import annotations

from typing import Any


def create_app(*args: Any, **kwargs: Any):
    """Build the FastAPI application without importing Web dependencies eagerly."""
    from andy.web.app import create_app as _create_app

    return _create_app(*args, **kwargs)


__all__ = ["create_app"]
