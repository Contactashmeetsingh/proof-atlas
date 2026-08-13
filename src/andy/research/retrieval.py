"""Optional literature retrieval for the structured Andy research pipeline."""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from andy.credentials import get_credential
from andy.research.models import EvidenceSource


DEFAULT_MAX_RESULTS = 5
MAX_SNIPPET_CHARACTERS = 4_000


def _content_text(result: Dict[str, object]) -> str:
    """Flatten common MCP text-content envelopes."""
    content = result.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                chunks.append(str(item["text"]))
            elif isinstance(item, str):
                chunks.append(item)
        return "\n".join(chunks).strip()
    return ""


def _structured_payload(result: Dict[str, object]) -> Dict[str, object]:
    """Return the structured Tavily payload from a normalized MCP result."""
    payload = result.get("structured_content")
    if isinstance(payload, dict):
        return dict(payload)

    raw_result = result.get("mcp_result")
    if isinstance(raw_result, dict):
        payload = raw_result.get("structuredContent")
        if isinstance(payload, dict):
            return dict(payload)

    content = _content_text(result)
    if not content:
        return {}
    try:
        payload = json.loads(content)
    except (TypeError, ValueError):
        return {}
    return dict(payload) if isinstance(payload, dict) else {}


def _result_rows(payload: Dict[str, object]) -> List[Dict[str, object]]:
    """Extract result rows from common Tavily response envelopes."""
    rows = payload.get("results")
    if isinstance(rows, list):
        return [dict(item) for item in rows if isinstance(item, dict)]

    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return [dict(item) for item in data["results"] if isinstance(item, dict)]
    return []


def _evidence_from_result(result: Dict[str, object], *, max_results: int) -> List[EvidenceSource]:
    """Convert a normalized Tavily result into pipeline evidence records."""
    if str(result.get("status") or "").strip().lower() not in {"", "ok", "completed", "success"}:
        return []

    evidence: List[EvidenceSource] = []
    seen = set()
    rows = _result_rows(_structured_payload(result))
    for index, item in enumerate(rows, start=1):
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or url or "Tavily result %s" % index).strip()
        snippet = str(
            item.get("content")
            or item.get("snippet")
            or item.get("raw_content")
            or item.get("description")
            or ""
        ).strip()
        identity = url or title.casefold()
        if not identity or identity in seen:
            continue
        seen.add(identity)
        evidence.append(
            EvidenceSource(
                title=title,
                url=url,
                snippet=snippet[:MAX_SNIPPET_CHARACTERS],
                source_type="web_search",
            )
        )
        if len(evidence) >= max_results:
            break
    if not evidence:
        summary = _content_text(result)
        if summary:
            evidence.append(
                EvidenceSource(
                    title="Tavily search summary",
                    snippet=summary[:MAX_SNIPPET_CHARACTERS],
                    source_type="web_search_summary",
                )
            )
    return evidence


class TavilyRetriever:
    """Small adapter from Andy's optional Tavily MCP server to EvidenceSource."""

    def __init__(self, *, tool_manager, paths, max_results: int = DEFAULT_MAX_RESULTS):
        self.tool_manager = tool_manager
        self.paths = paths
        self.max_results = max(1, int(max_results or DEFAULT_MAX_RESULTS))

    def available(self) -> bool:
        """Return whether Tavily can be called without probing the network."""
        try:
            server = self.tool_manager.get_mcp_server("tavily")
        except Exception:
            return False
        return bool(
            server is not None
            and getattr(server, "enabled", False)
            and get_credential(self.paths, "TAVILY_API_KEY")
            and getattr(self.tool_manager, "mcp_registry", None) is not None
        )

    def __call__(self, query: str) -> List[EvidenceSource]:
        """Search Tavily, returning no evidence on any optional-integration failure."""
        normalized_query = str(query or "").strip()
        if not normalized_query or not self.available():
            return []
        try:
            result = self.tool_manager.mcp_registry.call_tool(
                "tavily",
                "tavily-search",
                {
                    "query": normalized_query,
                    "topic": "general",
                    "search_depth": "advanced",
                    "max_results": self.max_results,
                    "include_answer": False,
                    "include_raw_content": False,
                    "include_images": False,
                },
            )
        except Exception:
            return []
        if not isinstance(result, dict):
            return []
        return _evidence_from_result(result, max_results=self.max_results)


def build_optional_retriever(app, *, max_results: int = DEFAULT_MAX_RESULTS) -> Optional[TavilyRetriever]:
    """Build a Tavily retriever only when local configuration is complete."""
    retriever = TavilyRetriever(
        tool_manager=getattr(app, "tool_manager", None),
        paths=getattr(app, "paths", None),
        max_results=max_results,
    )
    return retriever if retriever.available() else None


__all__ = ["TavilyRetriever", "build_optional_retriever"]
