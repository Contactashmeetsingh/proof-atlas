const NODE_STATUS_LABELS = Object.freeze({
  pending: "等待开始",
  queued: "等待开始",
  running: "正在证明",
  active: "正在证明",
  verified: "已核验",
  passed: "已核验",
  frozen: "已冻结",
  failed: "证明失败",
  verification_failed: "核验未通过",
  invalidated: "已失效",
  repairing: "正在修复",
  repaired: "已修复",
  skipped: "已跳过",
  partial: "部分完成",
  planned: "已规划",
  nodes_verified: "节点已核验",
  execution_failed: "执行服务故障",
  legacy_verified: "旧链兜底已核验",
  legacy_failed: "旧链兜底未完成",
  legacy: "历史记录",
});

const BRANCH_STATUS_LABELS = Object.freeze({
  planned: "已规划",
  pending: "等待开始",
  queued: "等待开始",
  active: "正在执行",
  running: "正在执行",
  standby: "备用待命",
  activated: "备用已激活",
  verified: "已完成并核验",
  completed: "已完成",
  failed: "未完成",
  abandoned: "已停止",
  invalidated: "已失效",
  partial: "部分完成",
  verification_failed: "核验未通过",
  nodes_verified: "节点均已核验",
  execution_failed: "执行服务故障",
  legacy_verified: "旧链兜底已核验",
  legacy_failed: "旧链兜底未完成",
});

const PROOF_GRAPH_ACTION_LABELS = Object.freeze({
  plan_created: "证明计划已建立",
  plan_revised: "证明计划已修订",
  branch_activated: "证明分支已激活",
  branch_standby: "备用分支进入待命",
  branch_promoted: "备用分支已转为主分支",
  branch_completed: "证明分支处理完成",
  branch_nodes_verified: "分支必要节点均已核验",
  branch_failed: "当前证明分支未闭合",
  node_started: "开始证明当前步骤",
  node_verified: "当前步骤已通过核验",
  node_frozen: "正确步骤已冻结保留",
  node_failed: "当前步骤证明失败",
  node_invalidated: "依赖变化导致步骤失效",
  node_repair_started: "开始定向修复失败步骤",
  node_repaired: "失败步骤已完成修复",
  requirements_changed: "研究要求变化，受影响节点重新核验",
  bridge_node_added: "新增桥接命题已转为核验节点",
  cache_hit: "命中历史证明缓存",
  cache_miss: "未命中历史证明缓存",
  cache_revalidated: "缓存证明已重新核验",
  final_verification_started: "开始最终整体验证",
  final_verification_passed: "最终整体验证通过",
  final_verification_failed: "最终整体验证未通过",
  assembly_completed: "冻结节点已组装为最终证明",
  assembly_incomplete: "证明组装仍有缺口",
  assembly_failed: "证明组装服务执行失败",
  legacy_fallback_activated: "旧多分支执行器兜底已启动",
  legacy_fallback_completed: "旧多分支执行器兜底已完成",
  plan_completed: "证明计划执行完成",
});

const DIMENSION_DEFINITIONS = Object.freeze([
  {
    key: "assumption",
    label: "前提与假设",
    aliases: ["assumption", "assumptions", "premise", "premises", "前提", "假设"],
  },
  {
    key: "computation",
    label: "计算与推导",
    aliases: ["computation", "calculation", "algebra", "计算", "推导"],
  },
  {
    key: "logic",
    label: "逻辑与完备性",
    aliases: ["logic", "logical", "completeness", "逻辑", "完备"],
  },
]);

function isObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function objectValue(value) {
  return isObject(value) ? value : {};
}

function stringArray(value) {
  const values =
    typeof value === "string" && value.trim()
      ? [value]
      : Array.isArray(value)
        ? value
        : [];
  return values
    .map((item) => String(item || "").trim())
    .filter(Boolean);
}

function localizeLegacyProofGraphMessage(value) {
  const text = String(value || "").trim();
  let match = text.match(
    /^proof plan has (\d+) nodes?; hard maximum is (\d+)$/,
  );
  if (match) {
    return `证明计划包含 ${match[1]} 个节点，超过 ${match[2]} 个节点的硬上限`;
  }
  match = text.match(
    /^proof plan has (\d+) node; recommended minimum is (\d+)$/,
  );
  if (match) {
    return `证明计划仅包含 ${match[1]} 个节点，建议至少 ${match[2]} 个节点`;
  }
  match = text.match(
    /^proof plan has (\d+) nodes; recommended maximum is (\d+)$/,
  );
  if (match) {
    return `证明计划包含 ${match[1]} 个节点，建议最多 ${match[2]} 个节点`;
  }
  return text;
}

function firstText(...values) {
  for (const value of values) {
    if (value !== null && value !== undefined && String(value).trim()) {
      return String(value).trim();
    }
  }
  return "";
}

function firstFiniteNumber(...values) {
  for (const value of values) {
    if (value === null || value === undefined || value === "") continue;
    const numeric = Number(value);
    if (Number.isFinite(numeric)) return numeric;
  }
  return undefined;
}

function normalizeFailure(node) {
  const raw = node.failure;
  if (isObject(raw)) return { ...raw };
  if (Array.isArray(raw)) return { reasons: stringArray(raw) };
  if (typeof raw === "string" && raw.trim()) return { reason: raw.trim() };
  const reasons = stringArray(node.failure_reasons);
  const difficulties = stringArray(node.difficulties);
  return reasons.length || difficulties.length ? { reasons, difficulties } : {};
}

function normalizeCache(value) {
  if (isObject(value)) {
    const normalized = { ...value };
    if (!normalized.status && normalized.hit === true) {
      normalized.status = normalized.revalidated
        ? "hit_verified"
        : "hit_pending_recheck";
    }
    if (!normalized.status && normalized.hit === false) {
      normalized.status = "miss";
    }
    return normalized;
  }
  if (typeof value === "string" && value.trim()) return { status: value.trim() };
  return {};
}

export function proofNodeStatusLabel(status) {
  const normalized = String(status || "pending");
  return NODE_STATUS_LABELS[normalized] || "已记录";
}

export function proofBranchStatusLabel(status) {
  const normalized = String(status || "planned");
  return BRANCH_STATUS_LABELS[normalized] || "已记录";
}

export function proofGraphActionLabel(action) {
  const normalized = String(action || "");
  return PROOF_GRAPH_ACTION_LABELS[normalized] || "证明计划状态已更新";
}

export function normalizeProofNode(rawNode, index = 0) {
  const node = objectValue(rawNode);
  const revisions = Array.isArray(node.revisions)
    ? node.revisions
        .filter(isObject)
        .map((item, revisionIndex) => {
          const failureReasons = stringArray(item.failure_reasons);
          const difficulties = stringArray(item.difficulties);
          const invalidatedBy = stringArray(item.invalidated_by);
          return {
            ...item,
            revision:
              firstFiniteNumber(
                item.revision,
                item.revision_index,
                revisionIndex + 1,
              ) ?? revisionIndex + 1,
            feedback: firstText(item.feedback),
            failure_reasons: failureReasons,
            difficulties,
            invalidated_by: invalidatedBy,
            verification: objectValue(
              item.verification ||
                item.verification_certificate ||
                item.certificate,
            ),
            cache: normalizeCache(item.cache),
            summary: firstText(
              item.summary,
              item.reason,
              item.feedback,
              failureReasons[0],
              difficulties[0],
              invalidatedBy.length
                ? `因 ${invalidatedBy.join("、")} 发生变化而失效`
                : "",
              item.status,
              "已保存该修订",
            ),
          };
        })
    : [];
  const selectedRevision =
    revisions.find(
      (item) =>
        node.current_revision_id &&
        String(item.revision_id || "") === String(node.current_revision_id),
    ) ||
    revisions.at(-1) ||
    {};
  const current = {
    ...selectedRevision,
    ...objectValue(node.current),
  };
  const nodeId = firstText(node.node_id, node.id, `step-${index + 1}`);
  const verification = objectValue(
    node.verification ||
      current.verification ||
      current.verification_certificate,
  );
  const proof = firstText(
    node.current_proof,
    current.proof,
    node.proof,
  );
  const finalAnswer = firstText(
    node.final_answer,
    current.final_answer,
    current.answer,
  );
  const status = firstText(
    node.status,
    node.is_frozen === true ? "frozen" : "",
    verification.passed === true ? "verified" : "",
    "pending",
  );
  const invalidatedBy = [
    ...stringArray(node.invalidated_by),
    ...stringArray(current.invalidated_by),
  ].filter((value, position, values) => values.indexOf(value) === position);

  return {
    ...node,
    node_id: nodeId,
    kind: firstText(node.kind, node.node_type, "lemma"),
    title: firstText(node.title, node.label, `证明步骤 ${index + 1}`),
    statement: firstText(node.statement, node.claim, node.description),
    depends_on: stringArray(node.depends_on || node.dependencies),
    branch_ids: stringArray(node.branch_ids),
    status,
    revision:
      firstFiniteNumber(
        node.revision,
        current.revision,
        current.revision_index,
        revisions.length || undefined,
      ) ?? 1,
    is_frozen: node.is_frozen === true,
    revisions,
    current: {
      ...current,
      proof,
      final_answer: finalAnswer,
    },
    proof,
    final_answer: finalAnswer,
    verification,
    failure: normalizeFailure({ ...node, ...current }),
    repair: objectValue(node.repair),
    invalidation: objectValue(node.invalidation),
    invalidated_by: invalidatedBy,
    cache: normalizeCache(
      Object.keys(objectValue(node.cache)).length ? node.cache : current.cache,
    ),
    updated_at: firstText(
      node.updated_at,
      current.updated_at,
      current.created_at,
    ),
  };
}

export function normalizeProofBranch(rawBranch, index = 0) {
  const branch = objectValue(rawBranch);
  const branchId = firstText(
    branch.branch_id,
    branch.id,
    `branch-${index + 1}`,
  );
  return {
    ...branch,
    branch_id: branchId,
    title: firstText(branch.title, branch.branch_title, branchId),
    role: firstText(branch.role, branch.primary ? "primary" : "backup"),
    status: firstText(branch.status, "planned"),
    node_ids: stringArray(branch.node_ids),
    selection_reason: firstText(
      branch.selection_reason,
      branch.rationale,
      branch.branch_rationale,
    ),
  };
}

export function normalizeProofPlan(rawPlan, index = 0) {
  const plan = objectValue(rawPlan);
  const legacyFallback = plan.legacy_fallback;
  const legacyFallbackDetail = isObject(legacyFallback)
    ? { ...legacyFallback }
    : {};
  const legacyProjection =
    legacyFallback === true && !firstText(plan.schema_version);
  const questionId = firstText(plan.question_id, `question-${index + 1}`);
  const graphRevision =
    firstFiniteNumber(plan.graph_revision, plan.revision) ?? 0;
  const branches = (Array.isArray(plan.branches) ? plan.branches : []).map(
    normalizeProofBranch,
  );
  const selectedBranchId = firstText(
    plan.selected_branch_id,
    legacyFallbackDetail.selected_branch_id,
    branches.find((branch) => branch.selected === true)?.branch_id,
  );
  return {
    ...plan,
    plan_id: firstText(
      plan.plan_id,
      `${questionId}-plan-${graphRevision || 1}`,
    ),
    question_id: questionId,
    candidate_id: firstText(plan.candidate_id),
    revision:
      firstFiniteNumber(plan.revision, plan.graph_revision) ??
      (legacyProjection ? 1 : 0),
    graph_revision: graphRevision,
    status: firstText(plan.status, "pending"),
    active_node_id: firstText(plan.active_node_id),
    primary_branch_id: firstText(
      plan.primary_branch_id,
      branches.find((branch) =>
        ["primary", "main"].includes(String(branch.role || "").toLowerCase()),
      )?.branch_id,
    ),
    selected_branch_id: selectedBranchId,
    assumptions: stringArray(plan.assumptions),
    planning_notes: stringArray(plan.planning_notes).map(
      localizeLegacyProofGraphMessage,
    ),
    topological_order: stringArray(plan.topological_order),
    failure_reasons: stringArray(plan.failure_reasons).map(
      localizeLegacyProofGraphMessage,
    ),
    branches,
    nodes: (Array.isArray(plan.nodes) ? plan.nodes : []).map(
      normalizeProofNode,
    ),
    final_certificate: objectValue(plan.final_certificate),
    final_assembly: objectValue(plan.final_assembly),
    legacy_fallback:
      legacyFallback === true ||
      (isObject(legacyFallback) && legacyFallback.activated === true),
    legacy_projection: legacyProjection,
    legacy_fallback_detail: legacyFallbackDetail,
  };
}

function legacyNodeStatus(attempt) {
  const verification = objectValue(attempt.verification);
  if (verification.passed === true || attempt.status === "verified") {
    return "verified";
  }
  if (
    attempt.status === "failed" ||
    attempt.status === "verification_failed"
  ) {
    return attempt.status;
  }
  return firstText(attempt.status, "legacy");
}

export function projectLegacyProofPlans(researchQuestions) {
  return (Array.isArray(researchQuestions) ? researchQuestions : [])
    .map((question, questionIndex) => {
      const attempts = Array.isArray(question?.attempts)
        ? question.attempts.filter(isObject)
        : [];
      if (!attempts.length) return null;
      const questionId = firstText(
        question.question_id,
        `legacy-question-${questionIndex + 1}`,
      );
      const selectedBranchId = firstText(question.selected_branch_id);
      const branches = attempts.map((attempt, attemptIndex) => {
        const branchId = firstText(
          attempt.branch_id,
          `legacy-branch-${attemptIndex + 1}`,
        );
        const selected =
          attempt.selected === true ||
          (selectedBranchId && branchId === selectedBranchId);
        return normalizeProofBranch(
          {
            branch_id: branchId,
            title: firstText(
              attempt.branch_title,
              `历史证明分支 ${attemptIndex + 1}`,
            ),
            role: selected ? "primary" : "legacy",
            status: legacyNodeStatus(attempt),
            node_ids: [`${branchId}-result`],
            selection_reason: firstText(attempt.branch_rationale),
          },
          attemptIndex,
        );
      });
      const nodes = attempts.map((attempt, attemptIndex) => {
        const branch = branches[attemptIndex];
        return normalizeProofNode(
          {
            node_id: `${branch.branch_id}-result`,
            kind: "legacy_attempt",
            title: branch.title,
            statement: firstText(question.question),
            depends_on: [],
            branch_ids: [branch.branch_id],
            status: legacyNodeStatus(attempt),
            revision: 1,
            is_frozen: false,
            proof: firstText(attempt.proof),
            final_answer: firstText(attempt.final_answer),
            current: {
              proof: firstText(attempt.proof),
              final_answer: firstText(attempt.final_answer),
              methods: stringArray(attempt.methods),
              key_lemmas: stringArray(attempt.key_lemmas),
            },
            verification: objectValue(attempt.verification),
            failure_reasons: stringArray(attempt.failure_reasons),
            difficulties: stringArray(attempt.difficulties),
            cache: { status: "unavailable" },
          },
          attemptIndex,
        );
      });
      return normalizeProofPlan(
        {
          plan_id: `${questionId}-legacy-plan`,
          question_id: questionId,
          candidate_id: firstText(question.score?.candidate_id),
          revision: 1,
          status: firstText(question.status, "legacy"),
          active_node_id: "",
          primary_branch_id:
            selectedBranchId ||
            branches.find((branch) => branch.role === "primary")?.branch_id ||
            "",
          selected_branch_id: selectedBranchId,
          branches,
          nodes,
          final_certificate: objectValue(question.verification),
          legacy_fallback: true,
        },
        questionIndex,
      );
    })
    .filter(Boolean);
}

export function normalizeProofPlans(
  rawPlans,
  researchQuestions = [],
) {
  const plans = Array.isArray(rawPlans)
    ? rawPlans
    : isObject(rawPlans)
      ? [rawPlans]
      : [];
  if (plans.length) return plans.map(normalizeProofPlan);
  return projectLegacyProofPlans(researchQuestions);
}

function sparseNodePatch(summary) {
  const nodeId = firstText(summary.node_id, summary.proof_node_id);
  if (!nodeId) return null;
  const node = { node_id: nodeId };
  const copyFields = {
    node_kind: "kind",
    node_title: "title",
    node_statement: "statement",
    node_status: "status",
    node_revision: "revision",
    node_proof: "proof",
    updated_at: "updated_at",
  };
  for (const [source, target] of Object.entries(copyFields)) {
    if (summary[source] !== undefined && summary[source] !== "") {
      node[target] = summary[source];
    }
  }
  if (Array.isArray(summary.dependency_ids)) {
    node.depends_on = summary.dependency_ids;
  }
  if (Array.isArray(summary.branch_ids)) node.branch_ids = summary.branch_ids;
  if (Array.isArray(summary.invalidated_by)) {
    node.invalidated_by = summary.invalidated_by;
  }
  if (typeof summary.is_frozen === "boolean") {
    node.is_frozen = summary.is_frozen;
  }
  if (isObject(summary.node_verification)) {
    node.verification = summary.node_verification;
  } else if (typeof summary.verification_passed === "boolean") {
    node.verification = {
      passed: summary.verification_passed,
      summary: firstText(
        summary.verification_conclusion,
        summary.verification_rationale,
      ),
    };
  }
  if (isObject(summary.repair)) node.repair = summary.repair;
  if (isObject(summary.failure)) node.failure = summary.failure;
  if (isObject(summary.invalidation)) {
    node.invalidation = summary.invalidation;
  } else if (summary.invalidation_reason || summary.caused_by_node_id) {
    node.invalidation = {
      reason: firstText(summary.invalidation_reason),
      caused_by_node_id: firstText(summary.caused_by_node_id),
      invalidated_by: stringArray(summary.invalidated_by),
    };
  }
  if (isObject(summary.cache)) {
    node.cache = summary.cache;
  } else if (summary.cache_status) {
    node.cache = {
      status: summary.cache_status,
      source: summary.cache_source,
    };
  }
  return node;
}

function sparseBranchPatch(summary) {
  const branchId = firstText(summary.branch_id);
  if (!branchId) return null;
  const branch = { branch_id: branchId };
  if (summary.branch_title) branch.title = summary.branch_title;
  if (summary.branch_role) branch.role = summary.branch_role;
  if (summary.branch_status) branch.status = summary.branch_status;
  if (summary.branch_selection_reason) {
    branch.selection_reason = summary.branch_selection_reason;
  }
  if (Array.isArray(summary.branch_node_ids)) {
    branch.node_ids = summary.branch_node_ids;
  }
  return branch;
}

export function proofPlansFromEvent(event) {
  const summary = objectValue(event?.summary);
  if (Array.isArray(summary.proof_plans)) return summary.proof_plans;
  if (isObject(summary.proof_plan)) return [summary.proof_plan];
  if (isObject(summary.proof_plan_patch)) return [summary.proof_plan_patch];

  const planId = firstText(summary.plan_id, summary.proof_plan_id);
  const isGraphEvent =
    event?.event_type === "proof_graph" ||
    Boolean(planId || summary.node_id || summary.proof_node_id);
  if (!isGraphEvent) return [];

  const patch = {
    plan_id: planId || `${firstText(summary.question_id, "active-question")}-plan`,
  };
  for (const key of [
    "question_id",
    "candidate_id",
    "primary_branch_id",
    "selected_branch_id",
    "active_node_id",
  ]) {
    if (summary[key] !== undefined && summary[key] !== "") {
      patch[key] = summary[key];
    }
  }
  if (summary.graph_revision !== undefined) {
    patch.graph_revision = summary.graph_revision;
  }
  if (summary.plan_status) patch.status = summary.plan_status;
  for (const key of [
    "assumptions",
    "planning_notes",
    "topological_order",
    "failure_reasons",
  ]) {
    if (Array.isArray(summary[key])) patch[key] = summary[key];
  }
  if (isObject(summary.final_assembly)) {
    patch.final_assembly = summary.final_assembly;
  }
  if (summary.legacy_fallback !== undefined) {
    patch.legacy_fallback = summary.legacy_fallback;
  }
  if (isObject(summary.final_certificate)) {
    patch.final_certificate = summary.final_certificate;
  }
  const node = sparseNodePatch(summary);
  const branch = sparseBranchPatch(summary);
  if (node) patch.nodes = [node];
  if (branch) patch.branches = [branch];
  return [patch];
}

export function proofNodeLevels(nodes, topologicalOrder = []) {
  const normalized = (Array.isArray(nodes) ? nodes : []).map(
    normalizeProofNode,
  );
  const byId = new Map(normalized.map((node) => [node.node_id, node]));
  const explicitOrder = stringArray(topologicalOrder).filter((nodeId) =>
    byId.has(nodeId),
  );
  const preference = new Map();
  explicitOrder.forEach((nodeId, index) => {
    if (!preference.has(nodeId)) preference.set(nodeId, index);
  });
  normalized.forEach((node, index) => {
    if (!preference.has(node.node_id)) {
      preference.set(node.node_id, explicitOrder.length + index);
    }
  });
  const comparePreference = (left, right) =>
    (preference.get(left.node_id) ?? Number.MAX_SAFE_INTEGER) -
      (preference.get(right.node_id) ?? Number.MAX_SAFE_INTEGER) ||
    left.node_id.localeCompare(right.node_id, "zh-CN");

  const indegree = new Map(
    normalized.map((node) => [
      node.node_id,
      node.depends_on.filter((dependencyId) => byId.has(dependencyId)).length,
    ]),
  );
  const children = new Map(
    normalized.map((node) => [node.node_id, []]),
  );
  normalized.forEach((node) => {
    node.depends_on.forEach((dependencyId) => {
      if (children.has(dependencyId)) {
        children.get(dependencyId).push(node.node_id);
      }
    });
  });
  const available = normalized
    .filter((node) => indegree.get(node.node_id) === 0)
    .sort(comparePreference);
  const ordered = [];
  while (available.length) {
    const node = available.shift();
    ordered.push(node);
    for (const childId of children.get(node.node_id) || []) {
      indegree.set(childId, indegree.get(childId) - 1);
      if (indegree.get(childId) === 0) {
        available.push(byId.get(childId));
        available.sort(comparePreference);
      }
    }
  }

  if (ordered.length !== normalized.length) {
    return normalized.length
      ? [
          {
            level: 0,
            nodes: [...normalized].sort(comparePreference),
            cycle_fallback: true,
          },
        ]
      : [];
  }

  const grouped = new Map();
  const depthById = new Map();
  ordered.forEach((node) => {
    const dependencyDepths = node.depends_on
      .filter((dependencyId) => depthById.has(dependencyId))
      .map((dependencyId) => depthById.get(dependencyId));
    const depth = dependencyDepths.length
      ? Math.max(...dependencyDepths) + 1
      : 0;
    depthById.set(node.node_id, depth);
    if (!grouped.has(depth)) grouped.set(depth, []);
    grouped.get(depth).push(node);
  });
  return [...grouped.entries()]
    .sort(([left], [right]) => left - right)
    .map(([level, levelNodes]) => ({ level, nodes: levelNodes }));
}

const ACTIVE_BRANCH_STATUSES = new Set([
  "active",
  "running",
  "activated",
]);
const TERMINAL_BRANCH_STATUSES = new Set([
  "verified",
  "completed",
  "failed",
  "abandoned",
  "verification_failed",
  "nodes_verified",
  "execution_failed",
  "legacy_verified",
  "legacy_failed",
]);
const UNEXECUTED_NODE_STATUSES = new Set([
  "pending",
  "planned",
  "queued",
  "skipped",
]);

export function proofPlanExecutionProjection(plan = {}) {
  const branches = Array.isArray(plan.branches) ? plan.branches : [];
  const nodes = Array.isArray(plan.nodes) ? plan.nodes : [];
  const activeBranch = branches.find((branch) =>
    ACTIVE_BRANCH_STATUSES.has(String(branch.status || "").toLowerCase()),
  );
  const selectedBranch = branches.find(
    (branch) =>
      branch.branch_id === plan.selected_branch_id ||
      branch.selected === true,
  );
  const primaryBranch = branches.find(
    (branch) =>
      branch.branch_id === plan.primary_branch_id ||
      ["primary", "main"].includes(String(branch.role || "").toLowerCase()),
  );
  const branch =
    activeBranch ||
    selectedBranch ||
    primaryBranch ||
    branches.find(
      (item) =>
        !["standby", "planned", "pending", "queued"].includes(
          String(item.status || "").toLowerCase(),
        ),
    ) ||
    branches[0] ||
    null;

  const globalNodeIds = [
    ...stringArray(plan.topological_order),
    ...nodes.map((node) => firstText(node.node_id, node.id)),
  ].filter(
    (nodeId, index, values) =>
      nodeId && values.indexOf(nodeId) === index,
  );
  if (!branch) {
    return {
      branch: null,
      node_ids: [],
      executed_node_ids: [],
      pending_node_ids: [],
      global_node_ids: globalNodeIds,
      other_planned_node_ids: globalNodeIds,
      is_terminal: false,
    };
  }

  const explicitBranchNodeIds = stringArray(branch.node_ids);
  const inferredBranchNodeIds = nodes
    .filter((node) =>
      stringArray(node.branch_ids).includes(branch.branch_id),
    )
    .map((node) => node.node_id);
  const branchNodeIds = new Set([
    ...explicitBranchNodeIds,
    ...inferredBranchNodeIds,
  ]);
  const orderedBranchNodeIds = [
    ...globalNodeIds.filter((nodeId) => branchNodeIds.has(nodeId)),
    ...explicitBranchNodeIds,
    ...inferredBranchNodeIds,
  ].filter(
    (nodeId, index, values) =>
      nodeId && values.indexOf(nodeId) === index,
  );
  const nodesById = new Map(nodes.map((node) => [node.node_id, node]));
  const executedNodeIds = orderedBranchNodeIds.filter((nodeId) => {
    const status = String(nodesById.get(nodeId)?.status || "pending").toLowerCase();
    return !UNEXECUTED_NODE_STATUSES.has(status);
  });

  return {
    branch,
    node_ids: orderedBranchNodeIds,
    executed_node_ids: executedNodeIds,
    pending_node_ids: orderedBranchNodeIds.filter(
      (nodeId) => !executedNodeIds.includes(nodeId),
    ),
    global_node_ids: globalNodeIds,
    other_planned_node_ids: globalNodeIds.filter(
      (nodeId) => !branchNodeIds.has(nodeId),
    ),
    is_terminal: TERMINAL_BRANCH_STATUSES.has(
      String(branch.status || "").toLowerCase(),
    ),
  };
}

function dimensionMatch(value, definition) {
  const text = [
    value?.key,
    value?.id,
    value?.name,
    value?.label,
    value?.dimension,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return definition.aliases.some((alias) =>
    text.includes(alias.toLowerCase()),
  );
}

function dimensionProjection(rawValue, definition) {
  if (typeof rawValue === "boolean") {
    return {
      key: definition.key,
      label: definition.label,
      passed: rawValue,
      status: rawValue ? "passed" : "failed",
      summary: rawValue ? "该维度已通过核验。" : "该维度未通过核验。",
      errors: [],
    };
  }
  const value = objectValue(rawValue);
  const passed =
    typeof value.passed === "boolean"
      ? value.passed
      : typeof value.valid === "boolean"
        ? value.valid
        : undefined;
  const status = firstText(
    value.status,
    passed === true ? "passed" : "",
    passed === false ? "failed" : "",
    "pending",
  );
  return {
    key: definition.key,
    label: definition.label,
    passed,
    status,
    summary: firstText(
      value.summary,
      value.reason,
      value.rationale,
      value.conclusion,
      status === "passed"
        ? "该维度已通过核验。"
        : "尚未单独记录该维度的核验结论。",
    ),
    errors: stringArray(value.errors || value.critical_errors),
  };
}

export function proofBranchRoleLabel(branch, plan = {}) {
  const selected =
    branch?.selected === true ||
    branch?.branch_id === plan.selected_branch_id;
  const primary =
    branch?.branch_id === plan.primary_branch_id ||
    ["primary", "main"].includes(String(branch?.role || "").toLowerCase());
  const legacy =
    ["legacy", "history"].includes(String(branch?.role || "").toLowerCase()) ||
    plan.legacy_projection === true;
  const active =
    branch?.status === "active" ||
    branch?.status === "running" ||
    branch?.status === "activated";
  const baseRole = legacy
    ? "历史分支"
    : primary
      ? "主分支"
      : "备用分支";
  if (selected) return `${baseRole} · 最终采用`;
  if (!primary && !legacy && active) return "备用分支 · 已激活";
  return baseRole;
}

export function verificationDimensions(verification) {
  const source = objectValue(verification);
  const dimensionMap = objectValue(source.dimensions);
  const rawDimensions = Array.isArray(source.dimensions)
    ? source.dimensions
    : Array.isArray(source.verification_dimensions)
      ? source.verification_dimensions
      : Array.isArray(source.checks)
        ? source.checks
        : [];
  return DIMENSION_DEFINITIONS.map((definition, index) => {
    const direct = definition.aliases
      .map((alias) =>
        source[alias] !== undefined ? source[alias] : dimensionMap[alias],
      )
      .find((value) => value !== undefined);
    const matched = rawDimensions.find(
      (item) => isObject(item) && dimensionMatch(item, definition),
    );
    const fallback =
      matched ??
      direct ??
      (isObject(rawDimensions[index]) ? rawDimensions[index] : undefined);
    return dimensionProjection(fallback, definition);
  });
}

export function verificationCertificateProjection(rawCertificate) {
  const certificate = objectValue(rawCertificate);
  const verdict = firstText(
    certificate.verdict,
    certificate.overall_verdict,
    certificate.status,
  ).toLowerCase();
  const positive = new Set([
    "passed",
    "pass",
    "correct",
    "verified",
    "valid",
    "success",
  ]);
  const negative = new Set([
    "failed",
    "fail",
    "incorrect",
    "invalid",
    "rejected",
    "verification_failed",
  ]);
  const passed =
    typeof certificate.passed === "boolean"
      ? certificate.passed
      : positive.has(verdict)
        ? true
        : negative.has(verdict)
          ? false
          : undefined;
  return {
    ...certificate,
    known: typeof passed === "boolean",
    passed,
    status_label:
      passed === true
        ? "最终核验通过"
        : passed === false
          ? "最终核验未通过"
          : "最终核验待完成",
    dimensions: verificationDimensions(certificate),
    errors: stringArray(certificate.errors),
    repair_targets: stringArray(certificate.repair_targets),
  };
}

export function proofPlanForQuestion(run, questionId) {
  return normalizeProofPlans(
    run?.proof_plans,
    run?.research_questions,
  ).find((plan) => plan.question_id === questionId);
}
