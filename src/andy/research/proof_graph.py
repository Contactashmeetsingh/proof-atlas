"""Deterministic proof-DAG validation and version-binding helpers.

This module deliberately has no model-provider or pipeline dependencies.  A
planner may create a :class:`~andy.research.models.ProofPlan`, while the
pipeline can use the pure functions here to reject malformed plans, schedule
nodes deterministically, invalidate only downstream work, and bind a
verification certificate to the exact interface it checked.
"""

from __future__ import annotations

import hashlib
import heapq
import json
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Dict, Iterable, List, Set, Tuple, Union

from .models import ProofNode, ProofPlan


PROOF_GRAPH_SCHEMA_VERSION = "proof-graph-v1"
RECOMMENDED_MIN_NODES = 2
RECOMMENDED_MAX_NODES = 8
HARD_MAX_NODES = 12

_FORBIDDEN_PLANNING_KEYS = frozenset(
    {
        "complete_proof",
        "derivation",
        "final_answer",
        "full_proof",
        "proof",
        "proof_text",
        "solution",
    }
)
_MAX_STATEMENT_LENGTH = 2_000
_MAX_METHOD_LENGTH = 800
_MAX_RATIONALE_LENGTH = 800
_MAX_PLANNING_TEXT_LENGTH = 16_000

ProofPlanLike = Union[ProofPlan, Mapping[str, object]]
ProofNodesLike = Union[
    ProofPlan,
    Mapping[str, object],
    Sequence[Union[ProofNode, Mapping[str, object]]],
]


class ProofGraphValidationError(ValueError):
    """Raised when a proof plan cannot represent a safe executable DAG."""

    def __init__(self, errors: Iterable[str]) -> None:
        normalized = tuple(str(error) for error in errors if str(error))
        self.errors: Tuple[str, ...] = normalized or (
            "证明图结构校验失败",
        )
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class ProofGraphValidationResult:
    """Successful deterministic validation metadata."""

    topological_order: Tuple[str, ...]
    warnings: Tuple[str, ...]
    node_count: int

    @property
    def valid(self) -> bool:
        """A result object is only returned for a valid graph."""
        return True

    def to_dict(self) -> Dict[str, object]:
        """Return a JSON-safe representation for event or checkpoint records."""
        return {
            "valid": True,
            "topological_order": list(self.topological_order),
            "warnings": list(self.warnings),
            "node_count": self.node_count,
        }


def _coerce_plan(plan: ProofPlanLike) -> ProofPlan:
    if isinstance(plan, ProofPlan):
        return plan
    if isinstance(plan, Mapping):
        return ProofPlan.from_dict(dict(plan))
    raise TypeError("证明计划必须是 ProofPlan 实例或映射对象")


def _coerce_nodes(nodes_or_plan: ProofNodesLike) -> List[ProofNode]:
    if isinstance(nodes_or_plan, ProofPlan):
        return list(nodes_or_plan.nodes)
    if isinstance(nodes_or_plan, Mapping):
        return list(ProofPlan.from_dict(dict(nodes_or_plan)).nodes)
    if isinstance(nodes_or_plan, (str, bytes)) or not isinstance(
        nodes_or_plan,
        Sequence,
    ):
        raise TypeError("证明节点必须以证明计划、映射对象或序列的形式提供")
    nodes: List[ProofNode] = []
    for item in nodes_or_plan:
        if isinstance(item, ProofNode):
            nodes.append(item)
        elif isinstance(item, Mapping):
            nodes.append(ProofNode.from_dict(dict(item)))
        else:
            raise TypeError("每个证明节点都必须是 ProofNode 实例或映射对象")
    return nodes


def _node_index(nodes: Sequence[ProofNode]) -> Dict[str, ProofNode]:
    errors: List[str] = []
    index: Dict[str, ProofNode] = {}
    for position, node in enumerate(nodes):
        node_id = str(node.node_id)
        if not node_id:
            errors.append(f"索引 {position} 处的节点缺少 node_id")
            continue
        if node_id in index:
            errors.append(f"节点 ID 重复：{node_id}")
            continue
        index[node_id] = node
    if errors:
        raise ProofGraphValidationError(errors)
    return index


def topological_sort(nodes_or_plan: ProofNodesLike) -> List[str]:
    """Return a stable lexicographic topological order.

    Duplicate identifiers, duplicate dependencies, missing dependencies, and
    cycles are rejected.  Lexicographic tie-breaking makes scheduling and
    persisted traces reproducible across runs.
    """

    nodes = _coerce_nodes(nodes_or_plan)
    index = _node_index(nodes)
    errors: List[str] = []
    indegree = {node_id: 0 for node_id in index}
    children: Dict[str, Set[str]] = defaultdict(set)

    for node_id, node in index.items():
        seen_dependencies: Set[str] = set()
        for dependency_id in node.depends_on:
            if dependency_id in seen_dependencies:
                errors.append(
                    f"节点 {node_id} 重复声明依赖：{dependency_id}"
                )
                continue
            seen_dependencies.add(dependency_id)
            if dependency_id == node_id:
                errors.append(
                    f"检测到循环依赖：节点 {node_id} 依赖自身"
                )
                continue
            if dependency_id not in index:
                errors.append(
                    f"缺少依赖节点：节点 {node_id} 依赖不存在的节点 "
                    f"{dependency_id}"
                )
                continue
            children[dependency_id].add(node_id)
            indegree[node_id] += 1

    if errors:
        raise ProofGraphValidationError(errors)

    ready = [node_id for node_id, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    order: List[str] = []
    while ready:
        node_id = heapq.heappop(ready)
        order.append(node_id)
        for child_id in sorted(children.get(node_id, ())):
            indegree[child_id] -= 1
            if indegree[child_id] == 0:
                heapq.heappush(ready, child_id)

    if len(order) != len(index):
        cyclic = sorted(
            node_id for node_id, degree in indegree.items() if degree > 0
        )
        raise ProofGraphValidationError(
            [f"检测到循环依赖，涉及节点：{', '.join(cyclic)}"]
        )
    return order


def _forbidden_planning_paths(value: object, path: str = "$") -> List[str]:
    violations: List[str] = []
    if isinstance(value, Mapping):
        for raw_key, nested in value.items():
            key = str(raw_key)
            child_path = f"{path}.{key}"
            if key.lower() in _FORBIDDEN_PLANNING_KEYS:
                violations.append(child_path)
            violations.extend(_forbidden_planning_paths(nested, child_path))
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            violations.extend(
                _forbidden_planning_paths(nested, f"{path}[{index}]")
            )
    return violations


def _planning_text_size(plan: ProofPlan) -> int:
    # ``question`` is immutable input copied into the checkpoint by the
    # pipeline, not proof text authored by the planner.  Counting a long
    # theorem against the planning budget made otherwise compact DAGs
    # impossible to validate.  Node/branch/assumption text remains capped.
    values: List[str] = [
        *plan.assumptions,
        *plan.planning_notes,
    ]
    for node in plan.nodes:
        values.extend(
            [
                node.statement,
                node.method,
                node.rationale,
                *node.assumptions,
                *node.acceptance_criteria,
            ]
        )
    for branch in plan.branches:
        values.extend(
            [
                branch.title,
                branch.approach,
                branch.rationale,
            ]
        )
    return sum(len(str(value)) for value in values)


def _ancestors(
    target_id: str,
    index: Mapping[str, ProofNode],
) -> Set[str]:
    found: Set[str] = set()
    pending = [target_id]
    while pending:
        node_id = pending.pop()
        if node_id in found or node_id not in index:
            continue
        found.add(node_id)
        pending.extend(index[node_id].depends_on)
    return found


def validate_proof_plan(
    plan: ProofPlanLike,
    *,
    planning_only: bool = True,
    expected_primary_source_route_id: str = "",
) -> ProofGraphValidationResult:
    """Validate an executable proof plan and return deterministic metadata.

    The recommended plan size is two to eight nodes.  Plans with one or nine
    to twelve nodes remain valid but carry a warning; more than twelve nodes is
    a hard error.  When ``planning_only`` is true, execution revisions and
    proof-bearing keys are prohibited so a planner cannot smuggle an entire
    proof into the planning stage.
    """

    errors: List[str] = []
    warnings: List[str] = []

    if planning_only and isinstance(plan, Mapping):
        forbidden_paths = _forbidden_planning_paths(plan)
        if forbidden_paths:
            errors.append(
                "规划数据包含只应在执行阶段出现的证明字段："
                + ", ".join(sorted(forbidden_paths))
            )

    proof_plan = _coerce_plan(plan)
    expected_route_id = str(expected_primary_source_route_id or "").strip()
    if proof_plan.schema_version != PROOF_GRAPH_SCHEMA_VERSION:
        errors.append(
            "不支持的证明图 Schema 版本："
            f"{proof_plan.schema_version or '<空>'}"
        )

    node_count = len(proof_plan.nodes)
    if node_count == 0:
        errors.append("证明计划至少需要包含 1 个节点")
    elif node_count > HARD_MAX_NODES:
        errors.append(
            f"证明计划包含 {node_count} 个节点，超过硬上限 "
            f"{HARD_MAX_NODES} 个节点"
        )
    elif node_count < RECOMMENDED_MIN_NODES:
        warnings.append(
            f"证明计划包含 {node_count} 个节点，建议至少 "
            f"{RECOMMENDED_MIN_NODES} 个节点"
        )
    elif node_count > RECOMMENDED_MAX_NODES:
        warnings.append(
            f"证明计划包含 {node_count} 个节点，建议最多 "
            f"{RECOMMENDED_MAX_NODES} 个节点"
        )

    if not proof_plan.branches:
        errors.append("证明计划至少需要包含 1 个证明分支")
    if len(proof_plan.branches) > 3:
        errors.append("证明计划最多允许 3 个证明分支")
    if expected_route_id and proof_plan.branches:
        actual_route_id = str(
            proof_plan.branches[0].source_route_id or ""
        ).strip()
        if actual_route_id != expected_route_id:
            errors.append(
                "深度研究主分支 source_route_id 必须与程序选中的路线一致："
                f"期望 {expected_route_id}，实际 "
                f"{actual_route_id or '<空>'}"
            )

    try:
        index = _node_index(proof_plan.nodes)
    except ProofGraphValidationError as exc:
        errors.extend(exc.errors)
        index = {}

    order: List[str] = []
    if index:
        try:
            order = topological_sort(proof_plan.nodes)
        except ProofGraphValidationError as exc:
            errors.extend(exc.errors)

    if planning_only:
        for node in proof_plan.nodes:
            if node.revisions:
                errors.append(
                    f"规划节点 {node.node_id or '<空>'} 不应包含执行阶段的"
                    "修订记录"
                )
            if node.current_revision_id:
                errors.append(
                    f"规划节点 {node.node_id or '<空>'} 不应预先选定执行阶段的"
                    "修订版本"
                )
        if _planning_text_size(proof_plan) > _MAX_PLANNING_TEXT_LENGTH:
            errors.append(
                "规划文本长度超过上限 "
                f"{_MAX_PLANNING_TEXT_LENGTH} 个字符"
            )

    for node in proof_plan.nodes:
        if len(node.statement) > _MAX_STATEMENT_LENGTH:
            errors.append(
                f"节点 {node.node_id or '<空>'} 的命题文本超过 "
                f"{_MAX_STATEMENT_LENGTH} 个字符"
            )
        if len(node.method) > _MAX_METHOD_LENGTH:
            errors.append(
                f"节点 {node.node_id or '<空>'} 的方法说明超过 "
                f"{_MAX_METHOD_LENGTH} 个字符"
            )
        if len(node.rationale) > _MAX_RATIONALE_LENGTH:
            errors.append(
                f"节点 {node.node_id or '<空>'} 的理由说明超过 "
                f"{_MAX_RATIONALE_LENGTH} 个字符"
            )

    branch_ids: Set[str] = set()
    required_assignments: Set[str] = set()
    for position, branch in enumerate(proof_plan.branches):
        branch_id = branch.branch_id
        if not branch_id:
            errors.append(f"索引 {position} 处的分支缺少 branch_id")
        elif branch_id in branch_ids:
            errors.append(f"分支 ID 重复：{branch_id}")
        branch_ids.add(branch_id)

        branch_nodes = set(branch.node_ids)
        if len(branch_nodes) != len(branch.node_ids):
            errors.append(
                f"分支 {branch_id or position} 包含重复的节点 ID"
            )
        missing_nodes = sorted(branch_nodes.difference(index))
        if missing_nodes:
            errors.append(
                f"分支 {branch_id or position} 引用了不存在的节点："
                + ", ".join(missing_nodes)
            )

        target_id = branch.target_node_id
        if not target_id:
            errors.append(
                f"分支 {branch_id or position} 缺少 target_node_id"
            )
            continue
        if target_id not in index:
            errors.append(
                f"分支 {branch_id or position} 的目标节点不存在："
                f"{target_id}"
            )
            continue
        if target_id not in branch_nodes:
            errors.append(
                f"分支 {branch_id or position} 的目标节点不在 node_ids 中："
                f"{target_id}"
            )

        ancestors = _ancestors(target_id, index)
        missing_dependencies = sorted(ancestors.difference(branch_nodes))
        if missing_dependencies:
            errors.append(
                f"分支 {branch_id or position} 缺少目标节点所依赖的节点："
                + ", ".join(missing_dependencies)
            )

        disconnected_required = sorted(
            node_id
            for node_id in branch_nodes.intersection(index)
            if index[node_id].required and node_id not in ancestors
        )
        if disconnected_required:
            errors.append(
                f"分支 {branch_id or position} 包含无法通向目标节点 "
                f"{target_id} 的必需节点："
                + ", ".join(disconnected_required)
            )

        required_assignments.update(
            node_id
            for node_id in branch_nodes.intersection(index)
            if index[node_id].required
        )

    unassigned_required = sorted(
        node_id
        for node_id, node in index.items()
        if node.required and node_id not in required_assignments
    )
    if unassigned_required:
        errors.append(
            "以下必需节点未分配到任何分支："
            + ", ".join(unassigned_required)
        )

    if errors:
        raise ProofGraphValidationError(errors)
    return ProofGraphValidationResult(
        topological_order=tuple(order),
        warnings=tuple(warnings),
        node_count=node_count,
    )


def descendant_ids(
    nodes_or_plan: ProofNodesLike,
    changed_node_ids: Iterable[str],
    *,
    include_changed: bool = False,
) -> List[str]:
    """Return changed nodes' transitive descendants in topological order."""

    nodes = _coerce_nodes(nodes_or_plan)
    index = _node_index(nodes)
    order = topological_sort(nodes)
    changed = {str(node_id) for node_id in changed_node_ids}
    missing = sorted(changed.difference(index))
    if missing:
        raise ProofGraphValidationError(
            ["无法使不存在的节点失效：" + ", ".join(missing)]
        )

    children: Dict[str, Set[str]] = defaultdict(set)
    for node in nodes:
        for dependency_id in node.depends_on:
            children[dependency_id].add(node.node_id)

    affected: Set[str] = set(changed if include_changed else ())
    pending = deque(sorted(changed))
    visited = set(changed)
    while pending:
        node_id = pending.popleft()
        for child_id in sorted(children.get(node_id, ())):
            affected.add(child_id)
            if child_id not in visited:
                visited.add(child_id)
                pending.append(child_id)
    return [node_id for node_id in order if node_id in affected]


def invalidate_descendants(
    plan: ProofPlan,
    changed_node_ids: Iterable[str],
    *,
    include_changed: bool = False,
    reason: str = "",
) -> List[str]:
    """Mark only downstream nodes and their current certificates stale.

    The plan is mutated in place so callers can checkpoint it immediately.  A
    historical non-current revision remains untouched.
    """

    changed = {str(node_id) for node_id in changed_node_ids}
    affected = descendant_ids(
        plan,
        changed,
        include_changed=include_changed,
    )
    index = _node_index(plan.nodes)

    source_by_node: Dict[str, Set[str]] = defaultdict(set)
    for source_id in sorted(changed):
        for node_id in descendant_ids(
            plan,
            [source_id],
            include_changed=include_changed,
        ):
            source_by_node[node_id].add(source_id)

    stale_reason = reason.strip() or "上游证明接口已变更"
    for node_id in affected:
        node = index[node_id]
        invalidators = sorted(source_by_node[node_id])
        node.status = "invalidated"
        node.is_frozen = False
        node.invalidated_by = sorted(
            set(node.invalidated_by).union(invalidators)
        )

        current_revision = next(
            (
                revision
                for revision in node.revisions
                if revision.revision_id == node.current_revision_id
            ),
            None,
        )
        if current_revision is None:
            continue
        current_revision.status = "invalidated"
        current_revision.invalidated_by = sorted(
            set(current_revision.invalidated_by).union(invalidators)
        )
        certificate = current_revision.verification_certificate
        if certificate is None:
            continue
        certificate.status = "invalidated"
        certificate.passed = False
        certificate.verdict = stale_reason
        certificate.errors = list(
            dict.fromkeys([*certificate.errors, stale_reason])
        )
        certificate.repair_targets = sorted(
            set(certificate.repair_targets).union(invalidators)
        )
    return affected


def _canonicalize(value: object) -> object:
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if isinstance(value, Mapping):
        return {
            str(key): _canonicalize(nested)
            for key, nested in sorted(
                value.items(),
                key=lambda item: str(item[0]),
            )
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    if isinstance(value, set):
        canonical_items = [_canonicalize(item) for item in value]
        return sorted(
            canonical_items,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
        )
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise TypeError(
        f"{type(value).__name__} 类型的值无法进行规范化序列化"
    )


def canonical_json(value: object) -> str:
    """Serialize JSON-compatible data with stable keys and normalized text."""

    return json.dumps(
        _canonicalize(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def content_hash(value: object) -> str:
    """Return a SHA-256 hash over canonical JSON-compatible content."""

    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def proof_content_hash(proof: str) -> str:
    """Hash proof text after only line-ending and outer-space normalization."""

    return content_hash({"proof": proof})


def proof_node_interface_payload(
    node: ProofNode,
    dependency_hashes: Mapping[str, str] | None = None,
) -> Dict[str, object]:
    """Build the exact dependency-bound interface checked for one node."""

    expected_dependencies = set(node.depends_on)
    provided = {
        str(key): str(value)
        for key, value in dict(dependency_hashes or {}).items()
    }
    missing = sorted(expected_dependencies.difference(provided))
    extra = sorted(set(provided).difference(expected_dependencies))
    errors: List[str] = []
    if missing:
        errors.append(
            f"节点 {node.node_id} 缺少以下依赖哈希："
            + ", ".join(missing)
        )
    if extra:
        errors.append(
            f"节点 {node.node_id} 收到意外的依赖哈希："
            + ", ".join(extra)
        )
    if errors:
        raise ProofGraphValidationError(errors)

    return {
        "schema_version": PROOF_GRAPH_SCHEMA_VERSION,
        "node_id": node.node_id,
        "statement": node.statement,
        "node_type": node.node_type,
        "depends_on": sorted(expected_dependencies),
        "dependency_hashes": {
            dependency_id: provided[dependency_id]
            for dependency_id in sorted(expected_dependencies)
        },
        "method": node.method,
        "rationale": node.rationale,
        "assumptions": sorted(set(node.assumptions)),
        "acceptance_criteria": sorted(
            set(node.acceptance_criteria)
        ),
        "verification_dimensions": sorted(
            set(node.verification_dimensions)
        ),
        "required": node.required,
    }


def proof_node_interface_hash(
    node: ProofNode,
    dependency_hashes: Mapping[str, str] | None = None,
) -> str:
    """Hash a node's complete interface plus exact dependency proof hashes."""

    return content_hash(
        proof_node_interface_payload(node, dependency_hashes)
    )


__all__ = [
    "HARD_MAX_NODES",
    "PROOF_GRAPH_SCHEMA_VERSION",
    "RECOMMENDED_MAX_NODES",
    "RECOMMENDED_MIN_NODES",
    "ProofGraphValidationError",
    "ProofGraphValidationResult",
    "canonical_json",
    "content_hash",
    "descendant_ids",
    "invalidate_descendants",
    "proof_content_hash",
    "proof_node_interface_hash",
    "proof_node_interface_payload",
    "topological_sort",
    "validate_proof_plan",
]
