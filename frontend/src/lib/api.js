import { normalizeProofPlans } from "./proofPlanProjection.js";
import {
  normalizeEffectiveProofStrategy,
  normalizeProofStrategy,
  normalizeRouteExploration,
  normalizeRouteExplorations,
} from "./proofStrategy.js";
import { normalizeTargetQuestionDifficulty } from "./questionDesign.js";

const API_ROOT = "/api/runs";

function safeJson(response) {
  return response.json().catch(() => ({}));
}

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const payload = await safeJson(response);
    throw new Error(payload.detail || payload.message || `请求失败（${response.status}）`);
  }
  return safeJson(response);
}

export async function listRuns(options = {}) {
  return request(API_ROOT, options);
}

export async function getRun(runId) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}`);
}

export async function createRun({
  problem,
  answer,
  mode,
  researchInstructions = "",
  questionDirectionPrompt = "",
  targetQuestionDifficulty = "research",
  proofStrategy = "dag",
  project,
  maxSimplifications,
  interactiveScoreReview = false,
  primaryFile,
  referenceFiles = [],
}) {
  const form = new FormData();
  form.set("problem", problem.trim());
  form.set("answer", mode === "paper" ? answer.trim() : "");
  form.set("mode", mode);
  form.set("research_instructions", researchInstructions.trim());
  form.set("question_direction_prompt", questionDirectionPrompt.trim());
  form.set(
    "target_question_difficulty",
    normalizeTargetQuestionDifficulty(targetQuestionDifficulty),
  );
  form.set("proof_strategy", normalizeProofStrategy(proofStrategy));
  form.set("project", project.trim() || "general");
  form.set("max_simplifications", String(maxSimplifications));
  form.set("interactive_score_review", String(Boolean(interactiveScoreReview)));
  if (primaryFile) form.set("file", primaryFile);
  referenceFiles.forEach((item) => form.append("reference_files", item));

  return request(API_ROOT, { method: "POST", body: form });
}

export function pauseRun(runId) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}/pause`, {
    method: "POST",
  });
}

export function resumeRun(runId) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}/resume`, {
    method: "POST",
  });
}

export function retryRun(runId) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}/retry`, {
    method: "POST",
  });
}

export function submitGuidance(runId, prompt) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}/guidance`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
}

export function submitScoreReview(runId, { action, feedback = "", candidateIds = [] }) {
  return request(`${API_ROOT}/${encodeURIComponent(runId)}/score-review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      action,
      feedback,
      candidate_ids: candidateIds,
    }),
  });
}

export function subscribeToRun(runId, handlers) {
  const source = new EventSource(`${API_ROOT}/${encodeURIComponent(runId)}/events`);
  source.onmessage = (event) => {
    try {
      handlers.onEvent?.(JSON.parse(event.data));
    } catch {
      handlers.onEvent?.({ message: event.data });
    }
  };
  source.addEventListener("progress", (event) => {
    try {
      handlers.onEvent?.(JSON.parse(event.data));
    } catch {
      handlers.onEvent?.({ message: event.data });
    }
  });
  source.addEventListener("completed", (event) => {
    try {
      handlers.onCompleted?.(JSON.parse(event.data));
    } catch {
      handlers.onCompleted?.({});
    }
  });
  source.addEventListener("failed", (event) => {
    try {
      handlers.onFailed?.(JSON.parse(event.data));
    } catch {
      handlers.onFailed?.({ message: "研究任务执行失败。" });
    }
  });
  source.onerror = () => handlers.onDisconnect?.();
  return () => source.close();
}

export function normalizeRun(payload) {
  const raw = payload?.run || payload?.snapshot || payload || {};
  const id = raw.job_id || raw.id || raw.run_id;
  const rawInput = raw.input || {};
  const rawControl =
    raw.control && typeof raw.control === "object" ? raw.control : {};
  const retryStage =
    rawControl.retry_stage ||
    rawControl.retry_from_stage ||
    rawControl.failed_stage ||
    raw.retry_stage ||
    raw.retry_from_stage ||
    raw.failed_stage ||
    "";
  const referenceDocuments =
    rawInput.reference_documents || raw.reference_documents || [];
  const researchQuestions =
    raw.research_questions || raw.question_chain || [];
  const rawProofPlans =
    raw.proof_plans || raw.proof_plan || [];
  const proofStrategy = normalizeProofStrategy(
    raw.proof_strategy,
    rawInput.proof_strategy,
    raw.research_mode?.proof_strategy,
    raw.execution_strategy,
  );
  const questionDirectionPrompt =
    typeof (
      rawInput.question_direction_prompt ?? raw.question_direction_prompt
    ) === "string"
      ? String(
          rawInput.question_direction_prompt ?? raw.question_direction_prompt,
        ).trim()
      : "";
  const persistedTargetQuestionDifficulty =
    rawInput.target_question_difficulty || raw.target_question_difficulty;
  const targetQuestionDifficulty = persistedTargetQuestionDifficulty
    ? normalizeTargetQuestionDifficulty(persistedTargetQuestionDifficulty)
    : "standard";
  const effectiveProofStrategy = normalizeEffectiveProofStrategy(
    raw.effective_proof_strategy,
    proofStrategy,
  );
  const overrideReason =
    typeof raw.override_reason === "string" ? raw.override_reason.trim() : "";
  const proofPlans = normalizeProofPlans(
    rawProofPlans,
    researchQuestions,
  );
  const routeExplorations = normalizeRouteExplorations({
    explorations:
      raw.route_explorations ||
      raw.proof_route_explorations ||
      raw.research_mode?.route_explorations,
    exploration:
      raw.route_exploration ||
      raw.proof_route_exploration ||
      raw.research_mode?.route_exploration ||
      raw.execution_stats?.route_exploration,
    proofPlans,
  });
  const routeExploration =
    routeExplorations.at(-1) || normalizeRouteExploration();
  const proofGraphVersion =
    raw.proof_graph_schema_version ||
    ((Array.isArray(rawProofPlans) && rawProofPlans.length) ||
    (rawProofPlans &&
      typeof rawProofPlans === "object" &&
      !Array.isArray(rawProofPlans))
      ? "v1"
      : "");
  return {
    ...raw,
    id,
    job_id: id,
    current_stage: raw.current_stage || raw.stage || "queued",
    input: {
      problem: raw.initial?.problem || "",
      has_provided_answer: ["provided", "pdf_source"].includes(
        raw.initial?.answer_origin,
      ),
      source_name: raw.source_name || "",
      source_summary: raw.source_summary || "",
      domain: raw.domain || "数学",
      ...rawInput,
      reference_documents: referenceDocuments,
      proof_strategy: proofStrategy,
      question_direction_prompt: questionDirectionPrompt,
      target_question_difficulty: targetQuestionDifficulty,
    },
    initial: raw.initial || {},
    sources: raw.sources || [],
    reference_papers: raw.reference_papers || [],
    literature_synthesis: raw.literature_synthesis || {},
    candidate_scores: raw.candidate_scores || raw.candidates || [],
    research_questions: researchQuestions,
    proof_graph_schema_version: proofGraphVersion,
    proof_plans: proofPlans,
    proof_strategy: proofStrategy,
    effective_proof_strategy: effectiveProofStrategy,
    override_reason: overrideReason,
    route_explorations: routeExplorations,
    route_exploration: routeExploration,
    score_revisions: raw.score_revisions || [],
    trace_events: raw.trace_events || [],
    control: {
      can_pause: false,
      can_resume: false,
      can_retry: false,
      pause_requested: false,
      pause_effective: false,
      ...rawControl,
      can_retry: Boolean(rawControl.can_retry ?? raw.can_retry ?? false),
      retry_stage: retryStage,
      retry_from_stage: retryStage,
    },
    score_review: raw.score_review || {
      enabled: false,
      status: "inactive",
      round: 0,
      can_submit: false,
    },
    guidance: raw.guidance || {
      can_submit: false,
      count: 0,
      pending_count: 0,
      last_prompt: "",
      last_submitted_at: "",
      entries: [],
    },
    search: raw.search || {
      status: (raw.sources || []).length ? "available" : "unavailable_or_empty",
      source_count: (raw.sources || []).length,
      message: "未取得外部检索结果；搜索 API 可能尚未配置。",
    },
  };
}

export function reportUrl(runId, format) {
  return `${API_ROOT}/${encodeURIComponent(runId)}/report.${format}`;
}

export function conciseReportPdfUrl(runId) {
  return `${API_ROOT}/${encodeURIComponent(runId)}/report.concise.pdf`;
}
