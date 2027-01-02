"""Build the production research pipeline from one :class:`AndyApp`.

Keeping this wiring in one place prevents the Web and CLI entry points from
quietly drifting into different Agent, tool, Skill, memory, or session
behaviour.
"""

from __future__ import annotations

import os
from typing import Dict, Optional

from andy.research.memory import StructuredResearchMemory
from andy.research.pipeline import AndyResearchPipeline
from andy.research.retrieval import build_optional_retriever
from andy.research.stage_agent import ControlledResearchStageAgent


def research_runtime_context(app) -> Dict[str, object]:
    """Return the shared, tool-safe runtime services used by research stages."""
    exposure = getattr(getattr(app, "config", None), "exposure", None)
    return {
        "paths": app.paths,
        "config": app.config,
        "memory_manager": app.memory,
        "session_store": app.session_store,
        "agent_manager": app.agent_manager,
        "skill_manager": app.skill_manager,
        "skill_store": getattr(app, "skill_store", None),
        "tool_manager": app.tool_manager,
        "context_manager": getattr(app, "context_manager", None),
        "research_workflow": getattr(app, "research_workflow", None),
        "provider": app.provider,
        "verification_provider": app.verification_provider,
        "evaluation_provider": getattr(app, "evaluation_provider", app.provider),
        "evaluation_fallback_provider": getattr(
            app,
            "evaluation_fallback_provider",
            app.provider,
        ),
        "archival_provider": getattr(app, "archival_provider", app.provider),
        "mode": "research",
        "agent_slug": "research-control-loop",
        "exposure": {
            "tools_include": list(getattr(exposure, "tools_include", []) or []),
            "tools_exclude": list(getattr(exposure, "tools_exclude", []) or []),
            "skills_include": list(getattr(exposure, "skills_include", []) or []),
            "skills_exclude": list(getattr(exposure, "skills_exclude", []) or []),
        },
    }


# The formalizer sets aside this many output tokens for every call.
MIN_LEAN_BUDGET = 32_000


def lean_token_budget() -> Optional[int]:
    """Return the output token limit for Lean mode, or None in ``llm`` mode.

    Raises ``ValueError`` for an unknown verifier or a missing budget.
    """
    verifier = os.environ.get("ANDY_VERIFIER", "llm")
    if verifier == "llm":
        return None
    if verifier != "lean":
        raise ValueError("ANDY_VERIFIER must be llm or lean, not %r" % verifier)
    budget = os.environ.get("ANDY_LEAN_TOKEN_BUDGET", "")
    if not budget.isdecimal() or int(budget) < MIN_LEAN_BUDGET:
        raise ValueError(
            "ANDY_VERIFIER=lean needs ANDY_LEAN_TOKEN_BUDGET, a whole number of at"
            " least %d, which is what one model call sets aside" % MIN_LEAN_BUDGET
        )
    return int(budget)


def _build_node_verifier():
    budget = lean_token_budget()
    if budget is None:
        return None
    # Imported here because the module needs Atlas, which llm mode must not.
    from andy.research.lean_verifier import open_lean_verifier

    return open_lean_verifier(budget)


def build_research_pipeline(app) -> AndyResearchPipeline:
    """Create the same fully connected research Agent for Web and CLI."""
    return AndyResearchPipeline(
        paths=app.paths,
        provider=app.provider,
        verification_provider=app.verification_provider,
        evaluation_provider=getattr(app, "evaluation_provider", app.provider),
        evaluation_fallback_provider=getattr(
            app,
            "evaluation_fallback_provider",
            app.provider,
        ),
        retriever=build_optional_retriever(app),
        node_verifier=_build_node_verifier(),
        memory=StructuredResearchMemory(
            app.paths,
            memory_manager=app.memory,
        ),
        stage_agent=ControlledResearchStageAgent(
            provider=app.provider,
            tool_manager=app.tool_manager,
        ),
        session_store=app.session_store,
        runtime_context=research_runtime_context(app),
    )


__all__ = [
    "build_research_pipeline",
    "lean_token_budget",
    "research_runtime_context",
]
