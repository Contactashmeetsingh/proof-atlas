"""Minimal gateway runner scaffold."""

from __future__ import annotations

from andy.app import AndyApp, ShellState


class GatewayRunner(object):
    """Dispatch inbound messages into the Andy core."""

    def __init__(self, app: AndyApp):
        self.app = app

    def handle_message(self, message: str, *, mode: str = "chat", project_slug: str = "general") -> str:
        """Process one gateway message."""
        state = ShellState(
            mode=mode,
            project_slug=project_slug,
            session_id=self.app.session_store.create_session(mode, project_slug),
        )
        reply = self.app.ask(message, state)
        self.app.close_session(state)
        return reply
