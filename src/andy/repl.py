"""Compatibility export for the Andy CLI shell."""

from andy.andy_cli.main import AndyCLI

AndyREPL = AndyCLI

__all__ = ["AndyCLI", "AndyREPL"]
