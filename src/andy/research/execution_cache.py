"""Exact, run-scoped execution cache for retrieval and verification calls.

The cache deliberately performs no semantic matching.  A hit is possible only
when the canonicalized inputs are byte-for-byte equivalent after the small,
documented normalization applied by the corresponding key builder.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import threading
import unicodedata
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence


CACHE_KEY_VERSION = "run-execution-cache-v1"
DEFAULT_VERIFICATION_DIMENSIONS = ("assumption", "computation", "logic")

_SUCCESS_STATUSES = {"", "completed", "done", "ok", "success", "succeeded"}
_ERROR_STATUSES = {
    "cancelled",
    "canceled",
    "error",
    "failed",
    "offline",
    "timeout",
    "unavailable",
}
_ERROR_VERDICTS = {
    "error",
    "offline",
    "provider_error",
    "timeout",
    "unavailable",
    "verification_error",
}


def _canonical_value(value: Any) -> Any:
    """Return a JSON-safe value with deterministic container normalization."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Canonical cache inputs cannot contain NaN or infinity.")
        return value
    if isinstance(value, bytes):
        return {"__bytes_hex__": value.hex()}
    if isinstance(value, Enum):
        return _canonical_value(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return _canonical_value(asdict(value))
    if isinstance(value, Mapping):
        normalized: Dict[str, Any] = {}
        for raw_key, raw_value in value.items():
            key = str(raw_key)
            if key in normalized:
                raise ValueError(
                    "Canonical cache inputs contain mapping keys that collide "
                    "after string conversion: %s" % key
                )
            normalized[key] = _canonical_value(raw_value)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_canonical_value(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ),
        )
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return _canonical_value(to_dict())
    raise TypeError(
        "Unsupported cache-key value type: %s" % type(value).__name__
    )


def canonical_json(value: Any) -> str:
    """Serialize a value into deterministic, whitespace-free JSON."""
    return json.dumps(
        _canonical_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_sha256(value: Any) -> str:
    """Return the SHA-256 digest of :func:`canonical_json`."""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def normalize_search_query(query: str) -> str:
    """Normalize Unicode and insignificant whitespace without changing case."""
    normalized = unicodedata.normalize("NFKC", str(query or ""))
    return " ".join(normalized.split())


def _is_nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return bool(value)
    if isinstance(value, (list, tuple, set, frozenset, bytes, bytearray)):
        return bool(value)
    return True


def _search_result_has_payload(result: Any) -> bool:
    """Return whether a successful search result contains reusable evidence."""
    if isinstance(result, Mapping):
        status = str(result.get("status") or "").strip().lower()
        if status in _ERROR_STATUSES or result.get("error"):
            return False

        if "results" in result:
            return _is_nonempty(result.get("results"))
        data = result.get("data")
        if isinstance(data, Mapping) and "results" in data:
            return _is_nonempty(data.get("results"))

        for key in (
            "content",
            "items",
            "sources",
            "structured_content",
            "structuredContent",
        ):
            if key in result and _is_nonempty(result.get(key)):
                return True

        metadata_keys = {
            "error",
            "message",
            "provider",
            "query",
            "status",
            "tool",
        }
        return any(
            key not in metadata_keys and _is_nonempty(value)
            for key, value in result.items()
        )
    return _is_nonempty(result)


def _is_cacheable_verification_result(result: Any) -> bool:
    """Accept completed correctness verdicts, including legitimate failures."""
    if not isinstance(result, Mapping):
        return False
    if type(result.get("passed")) is not bool:
        return False
    if result.get("error"):
        return False

    status = str(result.get("status") or "").strip().lower()
    if status in _ERROR_STATUSES or status not in _SUCCESS_STATUSES:
        return False

    verdict = str(
        result.get("overall_verdict") or result.get("verdict") or ""
    ).strip().lower()
    if verdict in _ERROR_VERDICTS:
        return False
    for key in ("assumption_result", "computation_result", "logic_result"):
        dimension = result.get(key)
        if (
            not isinstance(dimension, Mapping)
            or type(dimension.get("passed")) is not bool
        ):
            return False
    return True


def _verification_result_passes_gate(result: Any) -> bool:
    """Return true only for a valid, affirmative verification certificate."""
    if not _is_cacheable_verification_result(result):
        return False
    if result.get("passed") is not True:
        return False

    for key in ("assumption_result", "computation_result", "logic_result"):
        if result[key].get("passed") is not True:
            return False
    return True


@dataclass(frozen=True)
class VerificationCertificate:
    """Immutable metadata around one cached verification result."""

    key: str
    result: Dict[str, Any]
    passed: bool
    stored_at: str

    @property
    def can_pass_gate(self) -> bool:
        """Whether this certificate may satisfy a correctness gate."""
        return bool(self.passed)

    def to_dict(self) -> Dict[str, Any]:
        """Return a detached JSON-friendly representation."""
        return {
            "key": self.key,
            "result": copy.deepcopy(self.result),
            "passed": self.passed,
            "can_pass_gate": self.can_pass_gate,
            "stored_at": self.stored_at,
        }


@dataclass
class ExecutionCacheStats:
    """Small serializable counter set for one run cache."""

    hits: int = 0
    misses: int = 0
    stores: int = 0
    search_calls_avoided: int = 0
    verification_calls_avoided: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "stores": self.stores,
            "search_calls_avoided": self.search_calls_avoided,
            "verification_calls_avoided": self.verification_calls_avoided,
        }


class RunExecutionCache:
    """Thread-safe exact cache whose lifetime is scoped to one research run."""

    def __init__(self, run_id: str = ""):
        self.run_id = str(run_id or "")
        self._search_results: Dict[str, Any] = {}
        self._verification_results: Dict[str, VerificationCertificate] = {}
        self._stats = ExecutionCacheStats()
        self._lock = threading.RLock()

    @staticmethod
    def search_key(
        *,
        provider: str,
        tool: str,
        query: str,
        options: Optional[Mapping[str, Any]] = None,
        schema: Any = None,
    ) -> str:
        """Build an exact search key from provider, query and full call shape."""
        return canonical_sha256(
            {
                "cache_key_version": CACHE_KEY_VERSION,
                "kind": "search",
                "provider": str(provider or ""),
                "tool": str(tool or ""),
                "query": normalize_search_query(query),
                "options": dict(options or {}),
                "schema": schema,
            }
        )

    @staticmethod
    def verification_key(
        *,
        statement: str,
        proof: str,
        context: str = "",
        sources: Optional[Sequence[Any]] = None,
        research_instructions: str = "",
        live_guidance: Any = None,
        scope: str = "final",
        dimensions: Sequence[str] = DEFAULT_VERIFICATION_DIMENSIONS,
        provider: str = "",
        model: str = "",
        reasoning_effort: str = "",
        reviewer_count: int = 1,
        prompt_version: str = "verification-prompt-v1",
        schema_version: str = "verification-result-v1",
        code_version: str = "verification-code-v1",
        provider_options: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Build a content-addressed key for one complete verification request."""
        return canonical_sha256(
            {
                "cache_key_version": CACHE_KEY_VERSION,
                "kind": "verification",
                "statement": str(statement or ""),
                "proof": str(proof or ""),
                "context": str(context or ""),
                "sources": list(sources or []),
                "research_instructions": str(research_instructions or ""),
                "live_guidance": live_guidance,
                "scope": str(scope or ""),
                "dimensions": [str(item) for item in dimensions],
                "provider": str(provider or ""),
                "model": str(model or ""),
                "reasoning_effort": str(reasoning_effort or ""),
                "reviewer_count": int(reviewer_count),
                "prompt_version": str(prompt_version or ""),
                "schema_version": str(schema_version or ""),
                "code_version": str(code_version or ""),
                "provider_options": dict(provider_options or {}),
            }
        )

    def get_search(self, key: str) -> Optional[Any]:
        """Return a detached search result and record a saved external call."""
        normalized_key = str(key or "")
        with self._lock:
            if normalized_key not in self._search_results:
                self._stats.misses += 1
                return None
            self._stats.hits += 1
            self._stats.search_calls_avoided += 1
            return copy.deepcopy(self._search_results[normalized_key])

    def store_search(
        self,
        key: str,
        result: Any,
        *,
        successful: bool = True,
    ) -> bool:
        """Store only successful searches that contain reusable evidence."""
        normalized_key = str(key or "")
        if (
            not normalized_key
            or not successful
            or not _search_result_has_payload(result)
        ):
            return False
        with self._lock:
            self._search_results[normalized_key] = copy.deepcopy(result)
            self._stats.stores += 1
        return True

    def get_verification(
        self,
        key: str,
    ) -> Optional[VerificationCertificate]:
        """Return a detached certificate and record a saved verifier call."""
        normalized_key = str(key or "")
        with self._lock:
            certificate = self._verification_results.get(normalized_key)
            if certificate is None:
                self._stats.misses += 1
                return None
            self._stats.hits += 1
            self._stats.verification_calls_avoided += 1
            return VerificationCertificate(
                key=certificate.key,
                result=copy.deepcopy(certificate.result),
                passed=certificate.passed,
                stored_at=certificate.stored_at,
            )

    def store_verification(self, key: str, result: Mapping[str, Any]) -> bool:
        """Store a completed pass or fail, but never an execution error."""
        normalized_key = str(key or "")
        if not normalized_key or not _is_cacheable_verification_result(result):
            return False

        detached_result = copy.deepcopy(dict(result))
        certificate = VerificationCertificate(
            key=normalized_key,
            result=detached_result,
            passed=_verification_result_passes_gate(detached_result),
            stored_at=datetime.now(timezone.utc).isoformat().replace(
                "+00:00",
                "Z",
            ),
        )
        with self._lock:
            self._verification_results[normalized_key] = certificate
            self._stats.stores += 1
        return True

    @staticmethod
    def certificate_passes_gate(
        certificate: Optional[VerificationCertificate],
    ) -> bool:
        """Return true only for a valid cached passing certificate."""
        return bool(
            certificate is not None
            and certificate.can_pass_gate
            and _verification_result_passes_gate(certificate.result)
        )

    @property
    def stats(self) -> Dict[str, int]:
        """Return a detached snapshot of cache counters."""
        with self._lock:
            return self._stats.to_dict()

    @property
    def size(self) -> int:
        """Return the total number of stored search and verification entries."""
        with self._lock:
            return len(self._search_results) + len(
                self._verification_results
            )


__all__ = [
    "CACHE_KEY_VERSION",
    "DEFAULT_VERIFICATION_DIMENSIONS",
    "ExecutionCacheStats",
    "RunExecutionCache",
    "VerificationCertificate",
    "canonical_json",
    "canonical_sha256",
    "normalize_search_query",
]
