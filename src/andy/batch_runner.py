"""Batch runner for Andy."""

from __future__ import annotations

from typing import Iterable, List

from andy.app import AndyApp


def run_batch(prompts: Iterable[str], *, home: str = "", mode: str = "research", project_slug: str = "general") -> List[str]:
    """Run a batch of prompts through Andy."""
    app = AndyApp(home=home or None)
    state = app.start_shell_state(mode=mode, project_slug=project_slug)
    outputs = [app.ask(prompt, state) for prompt in prompts]
    app.close_session(state)
    return outputs
