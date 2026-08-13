"""Build the production research pipeline from one :class:`AndyApp`.

Keeping this wiring in one place prevents the Web and CLI entry points from
quietly drifting into different Agent, tool, Skill, memory, or session
behaviour.
"""

from __future__ import annotations

from typing import Dict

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


__all__ = ["build_research_pipeline", "research_runtime_context"]
