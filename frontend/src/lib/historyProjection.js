import {
  effectiveProofStrategyMeta,
  proofStrategyMeta,
} from "./proofStrategy.js";
import { targetQuestionDifficultyMeta } from "./questionDesign.js";

const DEFAULT_HISTORY_TITLE = "新数学研究";
const DEFAULT_HISTORY_SUMMARY = "数学研究";
const MAX_TITLE_LENGTH = 42;
const MAX_SUMMARY_LENGTH = 80;

function firstText(...values) {
  for (const value of values) {
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
}

function rawRun(payload) {
  return payload?.run || payload?.snapshot || payload || {};
}

function runId(run) {
  return firstText(run?.id, run?.job_id, run?.run_id, run?.research_run_id);
}

function statusLabel(status, verified) {
  if (status === "awaiting_review") return "等待评分审阅";
  if (status === "paused") return "已暂停";
  if (status === "rescoring") return "正在重新评分";
  if (status === "failed") return "运行未完成";
  if (status === "completed") {
    return verified ? "已完成并核验" : "报告已生成";
  }
  return "正在研究";
}

/**
 * Build the sidebar card without normalizing, cloning, sorting, or retaining
 * the large proof/trace payload returned by the legacy list endpoint.
 */
export function projectHistoryItem(payload) {
  const run = rawRun(payload);
  const id = runId(run);
  if (!id) return null;

  const input = run.input || {};
  const initial = run.initial || {};
  const questions = Array.isArray(run.research_questions)
    ? run.research_questions
    : Array.isArray(run.question_chain)
      ? run.question_chain
      : [];
  const verified = questions.some((item) => item?.status === "verified");
  const requestedStrategy = proofStrategyMeta(
    run.proof_strategy || input.proof_strategy,
  );
  const effectiveStrategy = effectiveProofStrategyMeta(
    run.effective_proof_strategy,
    requestedStrategy.value,
  );
  const targetDifficulty = targetQuestionDifficultyMeta(
    input.target_question_difficulty || run.target_question_difficulty,
  );
  const questionDirectionPrompt = firstText(
    input.question_direction_prompt,
    run.question_direction_prompt,
  );
  const status = firstText(run.status) || "queued";
  const title = firstText(
    run.problem_preview,
    input.problem,
    initial.problem,
    questions[0]?.question,
    DEFAULT_HISTORY_TITLE,
  ).slice(0, MAX_TITLE_LENGTH);
  const summary = firstText(
    input.domain,
    run.domain,
    run.project,
    DEFAULT_HISTORY_SUMMARY,
  ).slice(0, MAX_SUMMARY_LENGTH);

  return {
    id,
    title,
    status: status === "completed" && verified ? "verified" : status,
    statusLabel: statusLabel(status, verified),
    timestamp: firstText(run.updated_at, run.created_at, "刚刚"),
    summary,
    level: Math.max(1, questions.length || 1),
    nodes: questions.length,
    proofStrategy: requestedStrategy.value,
    proofStrategyLabel: firstText(run.override_reason)
      ? `${requestedStrategy.shortLabel} → ${effectiveStrategy.shortLabel}`
      : requestedStrategy.shortLabel,
    questionDifficulty: targetDifficulty.value,
    questionDifficultyLabel: targetDifficulty.shortLabel,
    questionDirectionPrompt: questionDirectionPrompt.slice(0, MAX_SUMMARY_LENGTH),
    screen: status === "completed" ? "report" : "workbench",
  };
}

function sameSummary(left, right) {
  if (!left || !right) return false;
  const keys = [
    "id",
    "title",
    "status",
    "statusLabel",
    "timestamp",
    "summary",
    "level",
    "nodes",
    "proofStrategy",
    "proofStrategyLabel",
    "questionDifficulty",
    "questionDifficultyLabel",
    "questionDirectionPrompt",
    "screen",
  ];
  return keys.every((key) => left[key] === right[key]);
}

/**
 * Reconcile lightweight cards while preserving object identity for unchanged
 * rows. The returned list never contains references to full run snapshots.
 */
export function projectHistoryPayload(payload, previous = [], fallbacks = []) {
  const rawItems = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.runs)
      ? payload.runs
      : [];
  const projected = rawItems.map(projectHistoryItem).filter(Boolean);
  return reconcileProjectedHistory(projected, previous, fallbacks);
}

/**
 * Reconcile cards that were already projected in a Web Worker. Keeping this
 * step on the UI thread is intentionally cheap: it only compares the compact
 * scalar DTOs and preserves React object identity for unchanged sidebar rows.
 */
export function reconcileProjectedHistory(
  projectedItems,
  previous = [],
  fallbacks = [],
) {
  const previousById = new Map(
    (Array.isArray(previous) ? previous : []).map((item) => [String(item.id), item]),
  );
  const seen = new Set();
  const reconciled = [];

  (Array.isArray(projectedItems) ? projectedItems : []).forEach((item) => {
    const next = item;
    if (!next || seen.has(next.id)) return;
    seen.add(next.id);
    const prior = previousById.get(next.id);
    reconciled.push(sameSummary(prior, next) ? prior : next);
  });

  (Array.isArray(fallbacks) ? fallbacks : []).forEach((item) => {
    const id = String(item?.id || "");
    if (!id || seen.has(id)) return;
    seen.add(id);
    reconciled.push(item);
  });

  return reconciled;
}

export function scheduleIdleWork(callback, target = globalThis, timeout = 900) {
  if (typeof target?.requestIdleCallback === "function") {
    const id = target.requestIdleCallback(callback, { timeout });
    return () => target.cancelIdleCallback?.(id);
  }
  const id = target?.setTimeout?.(callback, 0);
  return () => target?.clearTimeout?.(id);
}

/** Keep only a very small LRU of full snapshots; sidebar history is separate. */
export function storeBoundedRunDetail(
  cache,
  id,
  value,
  { maxEntries = 2, preserveIds = [] } = {},
) {
  if (!(cache instanceof Map) || !id) return value;
  const key = String(id);
  cache.delete(key);
  cache.set(key, value);

  const preserved = new Set(
    [...preserveIds, key].map((item) => String(item || "")).filter(Boolean),
  );
  const limit = Math.max(1, Number(maxEntries) || 1);
  for (const candidate of [...cache.keys()]) {
    if (cache.size <= limit) break;
    if (!preserved.has(candidate)) cache.delete(candidate);
  }
  return value;
}
