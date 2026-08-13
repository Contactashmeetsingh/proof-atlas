const STREAM_REASONING_KINDS = new Set([
  "reasoning_delta",
  "text_delta",
  "verification_reasoning_delta",
]);

const TERMINAL_RUN_STATUSES = new Set(["completed", "failed"]);
const REPORT_READY_RUN_STATUSES = new Set(["completed", "verified"]);
const SETTLED_ITEM_STATUSES = new Set([
  "assembled",
  "completed",
  "correct",
  "degraded",
  "failed",
  "frozen",
  "invalidated",
  "passed",
  "rejected",
  "repaired",
  "score_rejected",
  "selected",
  "skipped",
  "verification_failed",
  "verified",
]);

export function isTerminalRunStatus(status) {
  return TERMINAL_RUN_STATUSES.has(String(status || ""));
}

export function hasFinalReport(run = {}) {
  const status = String(run?.status || "").toLowerCase();
  if (status === "failed") return false;
  if (REPORT_READY_RUN_STATUSES.has(status)) return true;

  const stage = String(run?.current_stage || run?.stage || "").toLowerCase();
  return ["completed", "report"].includes(stage) || Boolean(run?.completed_at);
}

export function statusForTerminalPresentation(runStatus, itemStatus) {
  const normalized = String(itemStatus || "pending");
  if (!isTerminalRunStatus(runStatus) || SETTLED_ITEM_STATUSES.has(normalized)) {
    return normalized;
  }
  return "recorded";
}

export const DEFAULT_MAX_TRACE_EVENTS = 5_000;

export const PROGRESS_PHASES = Object.freeze([
  {
    key: "initial",
    label: "原题求解与核验",
    activeLabel: "正在求解并核验原问题",
    stages: [
      "queued",
      "run",
      "input",
      "answer_extraction",
      "memory",
      "initial_solution",
      "initial_verification",
      "initial_correction",
    ],
  },
  {
    key: "generation",
    label: "文献与新问题",
    activeLabel: "正在分析文献并构建新问题",
    stages: [
      "literature",
      "reference_analysis",
      "literature_synthesis",
      "question_generation",
      "question_refinement",
    ],
  },
  {
    key: "scoring",
    label: "新问题评分",
    activeLabel: "正在评估新问题的研究价值",
    stages: ["question_scoring", "score_review", "rescoring"],
  },
  {
    key: "proof",
    label: "证明规划与执行",
    activeLabel: "正在探索路线或逐块完成证明",
    stages: [
      "route_exploration",
      "proof_planning",
      "proof_node",
      "proof_assembly",
      "proof",
      "proof_attempt",
      "proof_research",
    ],
  },
  {
    key: "verification",
    label: "核验与降级",
    activeLabel: "正在核验证明并按需修正或降级",
    stages: [
      "proof_verification",
      "proof_node_verification",
      "proof_repair",
      "simplification",
      "question_simplification",
    ],
  },
  {
    key: "report",
    label: "生成报告",
    activeLabel: "正在整理研究报告",
    stages: ["report", "completed"],
  },
]);

const STATUS_LABELS = Object.freeze({
  queued: "排队中",
  running: "研究中",
  paused: "已暂停",
  awaiting_review: "等待评分审阅",
  rescoring: "重新评分中",
  completed: "已完成",
  failed: "未完成",
});

const ENTITY_ID_FIELDS = Object.freeze({
  sources: ["source_id", "document_id", "id", "url", "title", "source_name"],
  candidate_drafts: ["candidate_id", "draft_id", "id", "question"],
  candidate_scores: ["candidate_id", "draft_id", "id", "question"],
  research_questions: ["question_id", "candidate_id", "id", "question"],
  proof_plans: ["plan_id", "question_id", "id"],
  route_explorations: ["exploration_id", "question_id", "id"],
});

const PRESERVED_ENTITY_FIELDS = Object.keys(ENTITY_ID_FIELDS);

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function hasMeaningfulValue(value) {
  if (value === null || value === undefined) return false;
  if (typeof value === "string") return Boolean(value.trim());
  if (Array.isArray(value)) return value.length > 0;
  if (isPlainObject(value)) return Object.keys(value).length > 0;
  return true;
}

function cloneValue(value) {
  if (Array.isArray(value)) return value.map(cloneValue);
  if (!isPlainObject(value)) return value;
  return Object.fromEntries(
    Object.entries(value).map(([key, item]) => [key, cloneValue(item)]),
  );
}

export function mergePreservingNonEmpty(previous, incoming) {
  if (!hasMeaningfulValue(incoming)) return cloneValue(previous);
  if (!isPlainObject(incoming)) return cloneValue(incoming);

  const prior = isPlainObject(previous) ? previous : {};
  const result = cloneValue(prior);
  for (const [key, nextValue] of Object.entries(incoming)) {
    const previousValue = prior[key];
    if (!hasMeaningfulValue(nextValue)) {
      if (!(key in result)) result[key] = cloneValue(nextValue);
      continue;
    }
    result[key] =
      isPlainObject(nextValue) && isPlainObject(previousValue)
        ? mergePreservingNonEmpty(previousValue, nextValue)
        : cloneValue(nextValue);
  }
  return result;
}

export function runIdentity(run) {
  if (!isPlainObject(run)) return "";
  return String(run.id || run.job_id || run.run_id || "").trim();
}

function entityIdentity(item, field, index) {
  if (!isPlainObject(item)) return `value:${String(item)}`;
  if (
    field === "candidate_scores" &&
    item.candidate_id !== null &&
    item.candidate_id !== undefined &&
    String(item.candidate_id).trim() &&
    item.revision !== null &&
    item.revision !== undefined &&
    String(item.revision).trim()
  ) {
    return `candidate_id:${String(item.candidate_id).trim()}|revision:${String(
      item.revision,
    ).trim()}`;
  }
  for (const key of ENTITY_ID_FIELDS[field] || []) {
    const value = item[key];
    if (value !== null && value !== undefined && String(value).trim()) {
      return `${key}:${String(value).trim()}`;
    }
  }
  return `index:${index}`;
}

export function mergeEntityArray(previous, incoming, field) {
  const prior = Array.isArray(previous) ? previous : [];
  const next = Array.isArray(incoming) ? incoming : [];
  if (!next.length) return prior.map(cloneValue);
  if (!prior.length) return next.map(cloneValue);

  const priorByIdentity = new Map(
    prior.map((item, index) => [entityIdentity(item, field, index), item]),
  );
  const consumed = new Set();
  const merged = next.map((item, index) => {
    const identity = entityIdentity(item, field, index);
    consumed.add(identity);
    const previousItem = priorByIdentity.get(identity);
    return isPlainObject(item)
      ? mergePreservingNonEmpty(previousItem, item)
      : cloneValue(item);
  });

  prior.forEach((item, index) => {
    const identity = entityIdentity(item, field, index);
    if (!consumed.has(identity)) merged.push(cloneValue(item));
  });
  return merged;
}

function graphEntityIdentity(item, keys, index) {
  if (!isPlainObject(item)) return `value:${index}:${String(item)}`;
  for (const key of keys) {
    const value = item[key];
    if (value !== null && value !== undefined && String(value).trim()) {
      return `${key}:${String(value).trim()}`;
    }
  }
  return `index:${index}`;
}

function mergeGraphEntities(previous, incoming, keys, mergeItem) {
  const prior = Array.isArray(previous) ? previous : [];
  const next = Array.isArray(incoming) ? incoming : [];
  if (!next.length) return prior.map(cloneValue);
  if (!prior.length) return next.map(cloneValue);
  const priorByIdentity = new Map(
    prior.map((item, index) => [
      graphEntityIdentity(item, keys, index),
      item,
    ]),
  );
  const consumed = new Set();
  const merged = next.map((item, index) => {
    const identity = graphEntityIdentity(item, keys, index);
    consumed.add(identity);
    return mergeItem(priorByIdentity.get(identity), item);
  });
  prior.forEach((item, index) => {
    const identity = graphEntityIdentity(item, keys, index);
    if (!consumed.has(identity)) merged.push(cloneValue(item));
  });
  return merged;
}

function mergeProofNode(previous, incoming) {
  const merged = mergePreservingNonEmpty(previous, incoming);
  merged.revisions = mergeGraphEntities(
    previous?.revisions,
    incoming?.revisions,
    ["revision", "revision_id", "id"],
    mergePreservingNonEmpty,
  );
  return merged;
}

function mergeProofPlan(previous, incoming) {
  const merged = mergePreservingNonEmpty(previous, incoming);
  merged.branches = mergeGraphEntities(
    previous?.branches,
    incoming?.branches,
    ["branch_id", "id"],
    mergePreservingNonEmpty,
  );
  merged.nodes = mergeGraphEntities(
    previous?.nodes,
    incoming?.nodes,
    ["node_id", "id"],
    mergeProofNode,
  );
  return merged;
}

export function mergeProofPlans(previous, incoming) {
  const priorPlans = Array.isArray(previous) ? previous : [];
  const incomingPlans = Array.isArray(incoming) ? incoming : [];
  const existingRealQuestions = new Set(
    priorPlans
      .filter((plan) => isPlainObject(plan) && plan.legacy_fallback !== true)
      .map((plan) => String(plan.question_id || "").trim())
      .filter(Boolean),
  );
  const next = incomingPlans.filter(
    (plan) =>
      !(
        plan?.legacy_fallback === true &&
        existingRealQuestions.has(String(plan.question_id || "").trim())
      ),
  );
  if (!next.length) return (Array.isArray(previous) ? previous : []).map(cloneValue);

  const incomingRealQuestions = new Set(
    next
      .filter((plan) => isPlainObject(plan) && plan.legacy_fallback !== true)
      .map((plan) => String(plan.question_id || "").trim())
      .filter(Boolean),
  );
  const compatiblePrevious = priorPlans.filter(
    (plan) =>
      !(
        plan?.legacy_fallback === true &&
        incomingRealQuestions.has(String(plan.question_id || "").trim())
      ),
  );
  return mergeGraphEntities(
    compatiblePrevious,
    next,
    ["plan_id", "question_id", "id"],
    mergeProofPlan,
  );
}

export function isTraceStreamEvent(event) {
  const summary = isPlainObject(event?.summary) ? event.summary : {};
  if (summary.finalization === true || summary.final_answer_available === true) {
    return false;
  }
  const kind = String(
    summary.reasoning_kind || event?.reasoning_kind || event?.event_type || "",
  );
  return STREAM_REASONING_KINDS.has(kind);
}

function traceTimestamp(event) {
  return String(event?.ts || event?.timestamp || "");
}

export function traceEventIdentity(event, fallbackIndex = 0) {
  if (!isPlainObject(event)) return `trace-value:${fallbackIndex}:${String(event)}`;
  const explicit = event.event_uid || event.event_id || event.uid;
  if (explicit !== null && explicit !== undefined && String(explicit).trim()) {
    return `uid:${String(explicit).trim()}`;
  }

  const id = event.id;
  const timestamp = traceTimestamp(event);
  if (id !== null && id !== undefined && timestamp) {
    return `id:${String(id)}|ts:${timestamp}`;
  }

  const summary = isPlainObject(event.summary) ? event.summary : {};
  return [
    "trace",
    id ?? "",
    timestamp,
    event.stage || "",
    event.event_type || "",
    event.tool || "",
    summary.reasoning_kind || "",
    summary.model_round || "",
    summary.reviewer_id || "",
    summary.dimension || "",
    event.message || summary.stream_delta || summary.reasoning_delta || "",
    fallbackIndex,
  ].join("|");
}

function mergeTraceEvent(previous, incoming) {
  if (!isPlainObject(previous)) return cloneValue(incoming);
  if (!isPlainObject(incoming)) return cloneValue(previous);
  return {
    ...previous,
    ...incoming,
    summary: mergePreservingNonEmpty(previous.summary, incoming.summary),
  };
}

export function sortTraceEvents(events = []) {
  return events
    .map((event, index) => ({ event, index }))
    .sort((left, right) => {
      const leftTime = Date.parse(traceTimestamp(left.event));
      const rightTime = Date.parse(traceTimestamp(right.event));
      const leftValid = Number.isFinite(leftTime);
      const rightValid = Number.isFinite(rightTime);
      if (leftValid && rightValid && leftTime !== rightTime) {
        return leftTime - rightTime;
      }
      if (leftValid !== rightValid) return leftValid ? -1 : 1;
      return left.index - right.index;
    })
    .map(({ event }) => event);
}

export function mergeTraceEvents(
  previous,
  incoming,
  { maxEvents = DEFAULT_MAX_TRACE_EVENTS } = {},
) {
  const combined = [
    ...(Array.isArray(previous) ? previous : []),
    ...(Array.isArray(incoming) ? incoming : []),
  ];
  const byIdentity = new Map();
  combined.forEach((event, index) => {
    const identity = traceEventIdentity(event, index);
    byIdentity.set(
      identity,
      byIdentity.has(identity)
        ? mergeTraceEvent(byIdentity.get(identity), event)
        : cloneValue(event),
    );
  });

  const ordered = sortTraceEvents([...byIdentity.values()]);
  const numericLimit = Number(maxEvents);
  if (!Number.isFinite(numericLimit) || numericLimit < 0) return ordered;
  const limit = Math.floor(numericLimit);
  if (limit === 0) return [];
  if (ordered.length <= limit) return ordered;

  const milestones = ordered.filter((event) => !isTraceStreamEvent(event));
  if (milestones.length >= limit) return milestones.slice(-limit);

  const milestoneKeys = new Set(
    milestones.map((event, index) => traceEventIdentity(event, index)),
  );
  const availableStreamSlots = limit - milestones.length;
  const recentStreams = ordered
    .filter((event, index) => {
      const identity = traceEventIdentity(event, index);
      return !milestoneKeys.has(identity) && isTraceStreamEvent(event);
    })
    .slice(-availableStreamSlots);

  return sortTraceEvents([...milestones, ...recentStreams]);
}

function prepareStandaloneRun(run, options) {
  if (!isPlainObject(run)) return {};
  const prepared = mergePreservingNonEmpty({}, run);
  for (const field of PRESERVED_ENTITY_FIELDS) {
    prepared[field] =
      field === "proof_plans"
        ? mergeProofPlans([], run[field])
        : mergeEntityArray([], run[field], field);
  }
  prepared.initial = mergePreservingNonEmpty({}, run.initial);
  prepared.input = mergePreservingNonEmpty({}, run.input);
  prepared.trace_events = mergeTraceEvents([], run.trace_events, options);
  return prepared;
}

export function mergeRunSnapshot(
  previous,
  incoming,
  { maxTraceEvents = DEFAULT_MAX_TRACE_EVENTS } = {},
) {
  const prior = isPlainObject(previous) ? previous : null;
  const next = isPlainObject(incoming) ? incoming : null;
  if (!next) return prior ? prepareStandaloneRun(prior, { maxEvents: maxTraceEvents }) : {};
  if (!prior) return prepareStandaloneRun(next, { maxEvents: maxTraceEvents });

  const previousId = runIdentity(prior);
  const incomingId = runIdentity(next);
  if (previousId && !incomingId) {
    return prepareStandaloneRun(prior, { maxEvents: maxTraceEvents });
  }
  if (previousId && incomingId && previousId !== incomingId) {
    return prepareStandaloneRun(next, { maxEvents: maxTraceEvents });
  }

  const merged = mergePreservingNonEmpty(prior, next);
  merged.initial = mergePreservingNonEmpty(prior.initial, next.initial);
  merged.input = mergePreservingNonEmpty(prior.input, next.input);
  for (const field of PRESERVED_ENTITY_FIELDS) {
    merged[field] =
      field === "proof_plans"
        ? mergeProofPlans(prior[field], next[field])
        : mergeEntityArray(prior[field], next[field], field);
  }
  merged.trace_events = mergeTraceEvents(prior.trace_events, next.trace_events, {
    maxEvents: maxTraceEvents,
  });
  return merged;
}

export function withContinuousDisplaySequence(
  items,
  { start = 1, property = "displaySequence" } = {},
) {
  const numericStart = Number.isFinite(Number(start)) ? Number(start) : 1;
  return (Array.isArray(items) ? items : []).map((item, index) => ({
    ...(isPlainObject(item) ? item : { value: item }),
    [property]: numericStart + index,
  }));
}

export function projectTraceForDisplay(
  events,
  {
    includeStreams = true,
    newestFirst = false,
    start = 1,
    property = "displaySequence",
  } = {},
) {
  const ordered = sortTraceEvents(Array.isArray(events) ? events : []).filter(
    (event) => includeStreams || !isTraceStreamEvent(event),
  );
  const sequenced = withContinuousDisplaySequence(ordered, { start, property });
  return newestFirst ? sequenced.reverse() : sequenced;
}

function phaseIndexForStage(stage) {
  const normalized = String(stage || "");
  const index = PROGRESS_PHASES.findIndex((phase) =>
    phase.stages.includes(normalized),
  );
  return index >= 0 ? index : 0;
}

export function projectStableProgress(run = {}) {
  const status = String(run.status || "queued");
  const stage = String(run.current_stage || run.stage || "queued");
  const terminalCompleted = status === "completed";
  const phaseIndex = terminalCompleted
    ? PROGRESS_PHASES.length - 1
    : phaseIndexForStage(stage);
  const phase = PROGRESS_PHASES[phaseIndex];
  const latestMilestone =
    sortTraceEvents(run.trace_events || [])
      .filter((event) => !isTraceStreamEvent(event))
      .at(-1) || null;
  const completedPhaseCount = terminalCompleted
    ? PROGRESS_PHASES.length
    : phaseIndex;

  let detail = phase.activeLabel;
  if (status === "queued") detail = "任务正在等待开始";
  if (status === "paused") detail = `已暂停在“${phase.label}”阶段`;
  if (status === "awaiting_review") detail = "评分已完成，等待研究者审阅";
  if (status === "rescoring") detail = "正在依据研究者反馈重新评分";
  if (status === "failed") detail = `任务在“${phase.label}”阶段停止`;
  if (terminalCompleted) detail = "研究流程已完成，报告已经生成";

  return {
    stage,
    status,
    statusLabel: STATUS_LABELS[status] || "研究中",
    phaseKey: phase.key,
    phaseLabel: phase.label,
    phaseNumber: phaseIndex + 1,
    phaseCount: PROGRESS_PHASES.length,
    completedPhaseCount,
    percent: Math.round(
      (completedPhaseCount / PROGRESS_PHASES.length) * 100,
    ),
    detail,
    message: `${phase.label} · ${detail}`,
    latestMilestone,
  };
}
