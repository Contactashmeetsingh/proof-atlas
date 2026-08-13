export const PROOF_STRATEGY_OPTIONS = [
  {
    value: "dag",
    label: "DAG 严格证明",
    shortLabel: "DAG 严格证明",
    description: "逐引理证明、局部核验并冻结；失败后自动回退多分支证明。",
  },
  {
    value: "deep_research",
    label: "深度研究",
    shortLabel: "深度研究",
    description: "先低成本探索多条路线，选择最有希望的路线，再转为 DAG 严格完成。",
  },
];

export const EFFECTIVE_PROOF_STRATEGY_OPTIONS = [
  ...PROOF_STRATEGY_OPTIONS,
  {
    value: "legacy",
    label: "旧多分支证明",
    shortLabel: "多分支兼容链",
    description: "系统使用旧多分支执行器，不运行 DAG 或低成本路线探索。",
  },
  {
    value: "compat",
    label: "单分支兼容证明",
    shortLabel: "单分支兼容链",
    description: "系统未启用受控分阶段 Agent，使用单分支兼容执行器。",
  },
];

function objectValue(value) {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value
    : {};
}

function firstText(...values) {
  for (const value of values) {
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) {
      return String(value);
    }
  }
  return "";
}

function firstFiniteNumber(...values) {
  for (const value of values) {
    const number = Number(value);
    if (value !== "" && value !== null && value !== undefined && Number.isFinite(number)) {
      return number;
    }
  }
  return null;
}

function stringArray(...values) {
  const output = [];
  for (const value of values) {
    const items = Array.isArray(value) ? value : value ? [value] : [];
    for (const item of items) {
      const text =
        typeof item === "string"
          ? item.trim()
          : firstText(item?.summary, item?.message, item?.title, item?.name);
      if (text && !output.includes(text)) output.push(text);
    }
  }
  return output;
}

export function normalizeProofStrategy(...values) {
  const value = firstText(...values).toLowerCase().replace(/[\s-]+/g, "_");
  if (
    [
      "deep_research",
      "deep",
      "explore_then_dag",
      "route_exploration",
      "research",
    ].includes(value)
  ) {
    return "deep_research";
  }
  return "dag";
}

export function proofStrategyMeta(value) {
  const normalized = normalizeProofStrategy(value);
  return (
    PROOF_STRATEGY_OPTIONS.find((option) => option.value === normalized) ||
    PROOF_STRATEGY_OPTIONS[0]
  );
}

export function normalizeEffectiveProofStrategy(value, requested = "dag") {
  const normalized = firstText(value).toLowerCase().replace(/[\s-]+/g, "_");
  if (normalized === "legacy") return "legacy";
  if (["compat", "compatibility", "single_branch_compat"].includes(normalized)) {
    return "compat";
  }
  return normalizeProofStrategy(normalized, requested);
}

export function effectiveProofStrategyMeta(value, requested = "dag") {
  const normalized = normalizeEffectiveProofStrategy(value, requested);
  return (
    EFFECTIVE_PROOF_STRATEGY_OPTIONS.find(
      (option) => option.value === normalized,
    ) || EFFECTIVE_PROOF_STRATEGY_OPTIONS[0]
  );
}

function normalizeRouteCandidate(rawCandidate, index, selectedRouteId) {
  const candidate = objectValue(rawCandidate);
  const scoreBreakdown = objectValue(
    candidate.scores || candidate.score_breakdown || candidate.dimensions,
  );
  const routeId = firstText(
    candidate.route_id,
    candidate.candidate_id,
    candidate.branch_id,
    candidate.id,
    `route-${index + 1}`,
  );
  const score = firstFiniteNumber(
    candidate.total_score,
    candidate.score_total,
    candidate.selection_score,
    candidate.overall_score,
    candidate.feasibility_score,
    candidate.score,
    scoreBreakdown.total,
    scoreBreakdown.overall,
  );
  return {
    ...candidate,
    route_id: routeId,
    title: firstText(
      candidate.title,
      candidate.name,
      candidate.method,
      candidate.strategy,
      `候选路线 ${index + 1}`,
    ),
    summary: firstText(
      candidate.summary,
      candidate.approach,
      candidate.description,
      candidate.outline,
      candidate.plan_outline,
      candidate.method_outline,
    ),
    outline: stringArray(
      candidate.steps,
      candidate.key_steps,
      candidate.key_lemmas,
      candidate.lemmas,
    ),
    score,
    scores: scoreBreakdown,
    risks: stringArray(
      candidate.risks,
      candidate.risk_factors,
      candidate.caveats,
      candidate.obstacles,
    ),
    selection_reason: firstText(
      candidate.selection_reason,
      candidate.rationale,
      candidate.reason,
      candidate.feasibility_reason,
    ),
    status: firstText(candidate.status, "proposed"),
    selected:
      candidate.selected === true ||
      candidate.is_selected === true ||
      (selectedRouteId && routeId === selectedRouteId),
  };
}

export function normalizeRouteExploration(rawValue) {
  const raw = Array.isArray(rawValue)
    ? { candidates: rawValue }
    : objectValue(rawValue);
  const rawSelected = objectValue(
    raw.selected_route || raw.selected_candidate || raw.winner,
  );
  const selectedRouteId = firstText(
    raw.selected_route_id,
    raw.selected_candidate_id,
    raw.selected_id,
    raw.winner_id,
    rawSelected.route_id,
    rawSelected.candidate_id,
    rawSelected.branch_id,
    rawSelected.id,
  );
  let rawCandidates =
    raw.candidates ||
    raw.route_candidates ||
    raw.routes ||
    raw.strategies ||
    raw.branches ||
    [];
  if (!Array.isArray(rawCandidates)) rawCandidates = [];
  if (
    Object.keys(rawSelected).length &&
    !rawCandidates.some((candidate) => {
      const item = objectValue(candidate);
      return (
        firstText(item.route_id, item.candidate_id, item.branch_id, item.id) ===
        selectedRouteId
      );
    })
  ) {
    rawCandidates = [...rawCandidates, rawSelected];
  }
  const candidates = rawCandidates.map((candidate, index) =>
    normalizeRouteCandidate(candidate, index, selectedRouteId),
  );
  const selected =
    candidates.find((candidate) => candidate.selected) ||
    candidates.find((candidate) => candidate.route_id === selectedRouteId) ||
    null;
  return {
    ...raw,
    exploration_id: firstText(
      raw.exploration_id,
      raw.id,
      raw.plan_id,
      raw.question_id,
    ),
    plan_id: firstText(raw.plan_id),
    question_id: firstText(raw.question_id, raw.research_question_id),
    question: firstText(raw.question, raw.problem, raw.title),
    status: firstText(
      raw.status,
      selected ? "selected" : candidates.length ? "exploring" : "not_started",
    ),
    candidates,
    selected_route_id: selected?.route_id || selectedRouteId,
    selected_route: selected,
    selection_reason: firstText(
      raw.selection_reason,
      raw.selection_rationale,
      raw.reason,
      selected?.selection_reason,
    ),
    risks: stringArray(
      raw.risks,
      raw.risk_notes,
      raw.global_risks,
      raw.failure_reasons,
    ),
  };
}

export function normalizeRouteExplorations({
  explorations,
  exploration,
  proofPlans = [],
} = {}) {
  const values = [];
  if (Array.isArray(explorations)) {
    values.push(...explorations);
  } else if (explorations && typeof explorations === "object") {
    const nested = explorations.explorations || explorations.items;
    if (Array.isArray(nested)) values.push(...nested);
    else values.push(explorations);
  }
  if (exploration !== undefined && exploration !== null) {
    values.push(exploration);
  }
  for (const plan of Array.isArray(proofPlans) ? proofPlans : []) {
    if (Array.isArray(plan?.route_explorations)) {
      values.push(
        ...plan.route_explorations.map((item) => ({
          plan_id: plan.plan_id,
          question_id: plan.question_id,
          ...objectValue(item),
        })),
      );
    } else if (plan?.route_exploration) {
      values.push({
        plan_id: plan.plan_id,
        question_id: plan.question_id,
        ...objectValue(plan.route_exploration),
      });
    }
  }

  const normalized = values.map(normalizeRouteExploration);
  const byScope = new Map();
  normalized.forEach((item, index) => {
    const scope = firstText(
      item.exploration_id,
      item.plan_id,
      item.question_id,
      `route-exploration-${index + 1}`,
    );
    const previous = byScope.get(scope);
    if (!previous) {
      byScope.set(scope, item);
      return;
    }
    const preferIncoming =
      item.candidates.length >= previous.candidates.length ||
      (!previous.selected_route_id && item.selected_route_id);
    const preferred = preferIncoming ? item : previous;
    const fallback = preferIncoming ? previous : item;
    byScope.set(scope, {
      ...fallback,
      ...preferred,
      candidates:
        preferred.candidates.length > 0
          ? preferred.candidates
          : fallback.candidates,
      selection_reason:
        preferred.selection_reason || fallback.selection_reason,
      risks: stringArray(fallback.risks, preferred.risks),
    });
  });
  return [...byScope.values()];
}
