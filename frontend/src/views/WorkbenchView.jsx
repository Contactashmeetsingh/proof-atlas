import { useEffect, useMemo, useState } from "react";
import {
  ArrowClockwiseIcon,
  ArrowSquareOutIcon,
  CheckCircleIcon,
  CircleNotchIcon,
  ClockIcon,
  FileTextIcon,
  HashIcon,
  LightbulbIcon,
  LinkSimpleIcon,
  PaperPlaneTiltIcon,
  PauseIcon,
  PlayIcon,
  ScalesIcon,
  TagIcon,
  TargetIcon,
  WarningIcon,
} from "@phosphor-icons/react";
import { ActivitySummaryPanel } from "../components/ActivitySummaryPanel.jsx";
import { AnswerSourceCard } from "../components/AnswerSourceCard.jsx";
import { ProgressiveHistoryControl } from "../components/ProgressiveHistoryControl.jsx";
import {
  LiteraturePanel,
  sourceCategory,
} from "../components/LiteraturePanel.jsx";
import {
  chronologicalEvents,
  formatChinaTime,
  localizedEventMessage,
  ReasoningProcessPanel,
  STAGE_LABELS,
  TOOL_LABELS,
} from "../components/ResearchTrace.jsx";
import { ProofPlanPanel } from "../components/ProofPlanPanel.jsx";
import { ScorePanel } from "../components/ScorePanel.jsx";
import { StageTracker } from "../components/StageTracker.jsx";
import {
  latestTimestamp,
  useRunElapsedTime,
} from "../hooks/useElapsedTime.js";
import { useProgressiveList } from "../hooks/useProgressiveList.js";
import {
  hasFinalReport,
  isTerminalRunStatus,
  projectStableProgress,
  projectTraceForDisplay,
  statusForTerminalPresentation,
} from "../lib/runProjection.js";
import {
  scoreCandidateKey,
  scoreCandidateRevisionKey,
  scoreEntryKey,
  scoreRevisionLabel,
  selectCurrentCandidateScore,
  uniqueCandidateCount,
} from "../lib/scoreProjection.js";
import {
  deriveKeywords,
  localizedDomain,
} from "../lib/problemMetadata.js";
import { targetQuestionDifficultyMeta } from "../lib/questionDesign.js";

const STATUS_LABELS = {
  queued: "排队中",
  running: "研究中",
  paused: "已暂停",
  awaiting_review: "等待评分确认",
  rescoring: "重新评分中",
  completed: "已完成",
  failed: "未完成",
};

function QuestionDesignOverview({ run }) {
  const directionPrompt = String(
    run.input?.question_direction_prompt || run.question_direction_prompt || "",
  ).trim();
  const difficulty = targetQuestionDifficultyMeta(
    run.input?.target_question_difficulty || run.target_question_difficulty,
  );

  return (
    <section className="question-design-overview" aria-label="新问题生成设置">
      <TargetIcon size={22} weight="duotone" aria-hidden="true" />
      <div>
        <span className="section-kicker">新问题生成设置</span>
        <strong>{difficulty.shortLabel}</strong>
        <p>
          {directionPrompt
            ? `人工方向：${directionPrompt}`
            : "未提供人工选题方向，Andy 将依据原题与参考文献生成新问题。"}
        </p>
        <small>这些设置从新问题生成阶段起生效，不参与原问题求解或答案核验。</small>
      </div>
    </section>
  );
}

function TimelineNode({ state, label, children, action }) {
  return (
    <div className={`proof-node proof-node-${state}`}>
      <span className="proof-node-marker" aria-hidden="true">
        {state === "done" && <CheckCircleIcon size={24} weight="light" />}
        {state === "running" && <CircleNotchIcon size={22} className="spin" />}
        {state === "blocked" && <WarningIcon size={22} weight="light" />}
        {state === "recorded" && <ClockIcon size={22} weight="light" />}
      </span>
      <article>
        <header>
          <strong>{label}</strong>
          {action}
        </header>
        <div>{children}</div>
      </article>
    </div>
  );
}

function ScoreReviewPanel({
  run,
  pending,
  error,
  onScoreReview,
}) {
  const [feedback, setFeedback] = useState(run.score_review?.last_feedback || "");
  useEffect(() => {
    setFeedback(run.score_review?.last_feedback || "");
  }, [run.id, run.score_review?.round, run.score_review?.last_feedback]);
  if (run.status !== "awaiting_review") return null;

  return (
    <section className="score-review-panel" aria-live="polite">
      <div>
        <span className="section-kicker">交互评分审阅 · R{run.score_review?.round || 1}</span>
        <h2>确认评分，或告诉 Andy 应该怎样重新判断</h2>
        <p>重新评分只复用当前 Run 的原问题、新问题草稿与证据，不会重跑检索、问题生成或证明。</p>
      </div>
      <label>
        评分偏好反馈
        <textarea
          value={feedback}
          maxLength={4000}
          onChange={(event) => setFeedback(event.target.value)}
          placeholder="例如：原创性权重应更高；已有定理的直接参数替换必须判为改写；优先保留有明确证明路径的问题。"
        />
      </label>
      <div className="score-review-actions">
        <button
          type="button"
          disabled={pending}
          onClick={() => onScoreReview({ action: "continue", feedback: "", candidateIds: [] })}
        >
          <PlayIcon size={17} weight="fill" />
          接受评分并继续
        </button>
        <button
          className="gold-button"
          type="button"
          disabled={pending || !feedback.trim()}
          onClick={() =>
            onScoreReview({
              action: "rescore",
              feedback: feedback.trim(),
              candidateIds: [],
            })
          }
        >
          <ScalesIcon size={18} />
          同一 Run 重新评分
        </button>
      </div>
      {error && <p className="interaction-error" role="alert">{error}</p>}
    </section>
  );
}

function LiveGuidancePanel({
  run,
  pending,
  error,
  onGuidance,
}) {
  const [prompt, setPrompt] = useState("");
  const guidance = run.guidance || {};
  const lastEntry = guidance.entries?.at(-1);
  const isDemo = String(run.id || "").startsWith("demo-");
  const canSubmit = !isDemo && guidance.can_submit !== false;

  useEffect(() => {
    setPrompt("");
  }, [run.id, guidance.count]);

  if (run.status === "completed" || run.status === "failed") return null;

  return (
    <section className="live-guidance-panel" aria-live="polite">
      <div>
        <span className="section-kicker">运行中追加引导</span>
        <h2>告诉 Andy 后续轮次需要怎样调整</h2>
        <p>不会重启任务；当前模型或工具调用结束后，从下一次可用模型检查点开始生效。</p>
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (prompt.trim() && canSubmit && !pending) onGuidance(prompt.trim());
        }}
      >
        <label htmlFor="live-guidance-prompt">追加 Prompt</label>
        <textarea
          id="live-guidance-prompt"
          value={prompt}
          maxLength={4000}
          disabled={!canSubmit || pending}
          onChange={(event) => setPrompt(event.target.value)}
          placeholder="例如：下一轮优先检查等号条件；若谱方法受阻，转向极值构造；不要再使用数值实验作为依据……"
        />
        <footer>
          <small>
            {isDemo
              ? "演示任务不接受追加引导。"
              : lastEntry?.status === "applied"
                ? `最近一条已注入 · 共 ${guidance.count || 0} 条`
                : lastEntry
                  ? `最近一条等待注入 · 待处理 ${guidance.pending_count || 0} 条`
                  : "每条最多 4,000 字；同一任务累计最多 20,000 字。"}
          </small>
          <button
            className="gold-button"
            type="submit"
            disabled={!canSubmit || pending || !prompt.trim()}
          >
            {pending ? (
              <CircleNotchIcon size={17} className="spin" />
            ) : (
              <PaperPlaneTiltIcon size={17} weight="fill" />
            )}
            {pending ? "正在提交…" : "提交给后续轮次"}
          </button>
        </footer>
      </form>
      {error && <p className="interaction-error" role="alert">{error}</p>}
    </section>
  );
}

function TracePanel({ events = [], resetKey = "" }) {
  const visibleEvents = useMemo(
    () =>
      projectTraceForDisplay(events, {
        includeStreams: false,
        newestFirst: true,
      }),
    [events],
  );
  const {
    hiddenCount,
    items: renderedEvents,
    loadMore,
    shownCount,
    totalCount,
  } = useProgressiveList(visibleEvents, { resetKey });
  return (
    <section className="rail-section trace-section">
      <header className="trace-heading">
        <h2>可追溯事件</h2>
        <small>共 {visibleEvents.length} 条阶段事件 · 原始推理流见左侧</small>
      </header>
      {visibleEvents.length ? (
        <>
          <ol className="trace-list" tabIndex="0" aria-label="全部可追溯事件">
            {renderedEvents.map((event) => (
              <li key={`${event.id}-${event.ts || event.timestamp}`}>
                <span>{String(event.displaySequence).padStart(2, "0")}</span>
                <p>
                  <strong>{localizedEventMessage(event)}</strong>
                  <small>
                    {STAGE_LABELS[event.stage] || "研究阶段"}
                    {event.branch_id ? ` · ${event.branch_id}` : ""}
                    {event.tool ? ` · ${TOOL_LABELS[event.tool] || event.tool}` : ""}
                  </small>
                  <time>{formatChinaTime(event.ts || event.timestamp)}</time>
                </p>
              </li>
            ))}
          </ol>
          <ProgressiveHistoryControl
            hiddenCount={hiddenCount}
            loadMore={loadMore}
            noun="阶段事件"
            shownCount={shownCount}
            totalCount={totalCount}
          />
        </>
      ) : (
        <p className="empty-evidence">阶段事件将在研究开始后出现。</p>
      )}
    </section>
  );
}

function resolveVerifiedInitialAnswer(run) {
  const initial = run.initial || {};
  const correctionPassed = initial.correction_verification?.passed === true;
  const originalPassed = initial.verification?.passed === true;
  if (correctionPassed && initial.corrected_answer) {
    return {
      answer: initial.corrected_answer,
      proof: initial.corrected_proof || "",
      methods: initial.methods || [],
      label: "Andy 修正后的最终答案",
      verification: initial.correction_verification,
    };
  }
  if (originalPassed && initial.answer) {
    return {
      answer: initial.answer,
      proof: initial.proof || "",
      methods: initial.methods || [],
      label:
        ["provided", "pdf_source"].includes(initial.answer_origin)
          ? "用户答案（已通过独立核验）"
          : "Andy 给出的最终答案",
      verification: initial.verification,
    };
  }

  const liveEvent = chronologicalEvents(run.trace_events || [])
    .reverse()
    .find((event) => event.summary?.final_answer_available);
  if (!liveEvent) return null;
  return {
    answer: liveEvent.summary.final_answer || "",
    proof: liveEvent.summary.final_proof || "",
    methods: liveEvent.summary.final_methods || [],
    label:
      ["provided", "pdf_source"].includes(liveEvent.summary.answer_origin)
        ? "用户答案（已通过独立核验）"
        : "Andy 给出的最终答案",
    verification: {
      passed: true,
      summary: liveEvent.summary.verification_conclusion || "",
    },
  };
}

function InitialFinalAnswerPanel({ run }) {
  const result = resolveVerifiedInitialAnswer(run);
  const verificationFinished =
    typeof run.initial?.verification?.passed === "boolean" ||
    typeof run.initial?.correction_verification?.passed === "boolean";
  const stopped = run.status === "failed" || run.status === "completed";
  const pendingLabel = verificationFinished
    ? "原问题答案尚未通过独立核验"
    : stopped
      ? "本次运行未形成通过核验的原问题答案"
      : "正在求解并核验原问题答案";

  return (
    <section className="initial-final-answer" aria-live="polite">
      <header>
        <div>
          <span className="section-kicker">原问题最终结论</span>
          <h2>{result?.label || pendingLabel}</h2>
        </div>
        <span
          className={`verified-answer-badge ${
            result?.answer ? "" : "is-pending"
          }`}
        >
          {result?.answer ? (
            <CheckCircleIcon size={17} weight="fill" />
          ) : (
            <CircleNotchIcon size={17} className={stopped ? "" : "spin"} />
          )}
          {result?.answer ? "已通过独立核验" : stopped ? "未形成最终结论" : "核验中"}
        </span>
      </header>
      <div className="initial-final-answer-text">
        {result?.answer ||
          "最终答案通过独立核验后会固定保留在这里，不会因进入新问题生成、评分或证明阶段而消失。"}
      </div>
      {!!result?.methods?.length && (
        <p className="initial-final-methods">
          <strong>采用方法：</strong>
          {result.methods.join("、")}
        </p>
      )}
      {result?.verification?.summary && (
        <p className="initial-final-verification">
          <strong>核验结论：</strong>
          {result.verification.summary}
        </p>
      )}
      {result?.proof && result.proof.trim() !== result.answer.trim() && (
        <details>
          <summary>展开验证后的完整推导</summary>
          <div>{result.proof}</div>
        </details>
      )}
    </section>
  );
}

export function WorkbenchView({
  run,
  interactionPending,
  interactionError,
  guidancePending,
  guidanceError,
  onPause,
  onResume,
  onRetry,
  onGuidance,
  onScoreReview,
  onOpenReport,
  onOpenDetail,
}) {
  const candidate = selectCurrentCandidateScore(run.candidate_scores);
  const candidateDrafts = run.candidate_drafts || [];
  const scoredCandidateRevisionKeys = new Set(
    (run.candidate_scores || []).map((item, index) =>
      scoreCandidateRevisionKey(item, index),
    ),
  );
  const pendingCandidateDrafts = candidateDrafts.filter(
    (item, index) =>
      !scoredCandidateRevisionKeys.has(
        scoreCandidateRevisionKey(item, index),
      ),
  );
  const candidateCount = uniqueCandidateCount(
    run.candidate_scores,
    candidateDrafts,
  );
  const outcome = run.research_questions?.[0] || {};
  const methods = candidate.feasible_methods?.length
    ? candidate.feasible_methods.join("、")
    : outcome.methods?.join("、") || "等待评分或证明阶段给出";
  const proofNodes = (run.research_questions || []).flatMap((question) =>
    (question.attempts || []).map((item) => ({ question, attempt: item })),
  );
  const initialVerification =
    run.initial?.correction_verification?.passed
      ? run.initial.correction_verification
      : run.initial?.verification || {};
  const initialVerificationKnown =
    typeof initialVerification.passed === "boolean" ||
    Boolean(initialVerification.verdict || initialVerification.overall_verdict);
  const domain = localizedDomain(run);
  const keywords = deriveKeywords(run);
  const effectiveStatus = run.control?.can_resume ? "paused" : run.status;
  const terminal = isTerminalRunStatus(run.status);
  const reportReady = hasFinalReport(run);
  const canRetry = run.status === "failed" && run.control?.can_retry === true;
  const retryStage =
    run.control?.retry_stage ||
    run.control?.retry_from_stage ||
    run.control?.failed_stage ||
    run.current_stage;
  const retryStageLabel = STAGE_LABELS[retryStage] || retryStage || "失败阶段";
  const progress = projectStableProgress({
    ...run,
    status: effectiveStatus,
  });
  const elapsed = useRunElapsedTime(run);
  const latestTraceEvent = chronologicalEvents(run.trace_events || []).at(-1);
  const latestEventTime = latestTraceEvent?.ts || latestTraceEvent?.timestamp;
  const latestUpdate = latestTimestamp(
    latestEventTime,
    run.updated_at,
    run.completed_at,
  );

  return (
    <main className="view workbench-view">
      <StageTracker currentStage={run.current_stage} runStatus={run.status} />

      <div className={`run-control-bar${reportReady ? " is-report-ready" : ""}`}>
        <div className="run-control-copy">
          <span className={`run-state run-state-${effectiveStatus}`}>
            {progress.statusLabel || STATUS_LABELS[effectiveStatus] || "研究中"}
          </span>
          <small>{progress.message}</small>
          <span className="run-elapsed-time">
            <ClockIcon size={15} />
            总运行时间：{elapsed.formatted}
          </span>
        </div>
        {reportReady ? (
          <button
            className="return-report-button"
            type="button"
            onClick={onOpenReport}
            aria-label="返回最终研究报告"
          >
            <FileTextIcon size={17} weight="fill" />
            返回最终报告
          </button>
        ) : run.control?.can_resume ? (
          <button type="button" disabled={interactionPending} onClick={onResume}>
            <PlayIcon size={17} weight="fill" />
            恢复研究
          </button>
        ) : canRetry ? null : (
          <button
            type="button"
            disabled={interactionPending || !run.control?.can_pause}
            onClick={onPause}
          >
            <PauseIcon size={17} weight="fill" />
            {run.control?.pause_requested ? "等待阶段边界" : "暂停"}
          </button>
        )}
      </div>

      <LiveGuidancePanel
        run={run}
        pending={guidancePending}
        error={guidanceError}
        onGuidance={onGuidance}
      />

      <ScoreReviewPanel
        run={run}
        pending={interactionPending}
        error={interactionError}
        onScoreReview={onScoreReview}
      />

      {run.status === "failed" && (
        <section
          className={`run-failure-diagnostic${canRetry ? " is-retryable" : ""}`}
          role="alert"
        >
          <WarningIcon size={24} weight="duotone" />
          <div className="run-failure-copy">
            <strong>任务在{STAGE_LABELS[run.current_stage] || "当前阶段"}停止</strong>
            <p>{run.error || "模型调用失败，原问题尚未完成求解。"}</p>
            {canRetry && (
              <p className="run-retry-preservation">
                已完成并保存的原题解答、核验结果、文献与新问题草稿都会保留；Andy
                将从「{retryStageLabel}」继续，不会从头运行。
              </p>
            )}
          </div>
          {canRetry && (
            <div className="run-retry-action">
              <span>可恢复检查点：{retryStageLabel}</span>
              <button
                type="button"
                disabled={interactionPending}
                onClick={onRetry}
                aria-label={`从${retryStageLabel}继续研究`}
              >
                {interactionPending ? (
                  <CircleNotchIcon size={18} className="spin" />
                ) : (
                  <ArrowClockwiseIcon size={18} weight="bold" />
                )}
                {interactionPending ? "正在恢复…" : "从失败阶段继续"}
              </button>
              {interactionError && (
                <p className="interaction-error" role="alert">
                  {interactionError}
                </p>
              )}
            </div>
          )}
        </section>
      )}

      <div className="workbench-grid">
        <section className="research-canvas">
          <div className="section-kicker">研究问题</div>
          <h1>{domain}</h1>

          <article className="problem-statement">
            <strong className="problem-statement-label">原问题（持续保留）</strong>
            <p>{run.input?.problem}</p>
            {run.input?.has_provided_answer && (
              <span
                className={`verified-line ${
                  !initialVerificationKnown
                    ? "is-pending"
                    : initialVerification.passed
                      ? "is-passed"
                      : "is-failed"
                }`}
              >
                {initialVerification.passed ? (
                  <CheckCircleIcon size={18} weight="fill" />
                ) : initialVerificationKnown ? (
                  <WarningIcon size={18} weight="fill" />
                ) : terminal ? (
                  <ClockIcon size={18} weight="regular" />
                ) : (
                  <CircleNotchIcon size={18} className="spin" />
                )}
                {!initialVerificationKnown
                  ? terminal
                    ? "任务已结束，未保存独立核验记录"
                    : "用户答案等待独立核验"
                  : initialVerification.passed
                    ? "用户答案已通过独立核验"
                    : "用户答案未通过独立核验，Andy 将保留核验结论"}
              </span>
            )}
          </article>

          <div className="method-strip">
            <LightbulbIcon size={21} weight="light" />
            <strong>可行方法</strong>
            <span>{methods}</span>
          </div>

          <InitialFinalAnswerPanel run={run} />
          <AnswerSourceCard initial={run.initial} sourceName={run.input?.source_name} />

          <QuestionDesignOverview run={run} />

          <ActivitySummaryPanel run={run} />

          <section className="candidate-audit">
            <div className="candidate-audit-heading">
              <div>
                <span className="section-kicker">评分审计</span>
                <h2>评分维度、理由与硬门禁</h2>
              </div>
              <small>
                {candidateCount === 1
                  ? `单一新问题 · 已记录 ${run.candidate_scores?.length || 0} 轮评估`
                  : candidateCount > 1
                    ? `历史多候选记录 · 共 ${candidateCount} 个`
                  : "新问题尚未生成"}
              </small>
            </div>
            {candidateCount ? (
              <div className="candidate-score-list">
                {(run.candidate_scores || []).map((item, index) => (
                  <details
                    key={scoreEntryKey(item, index)}
                    open={Boolean(item.selected || index === 0)}
                  >
                    <summary>
                      <span>
                        {scoreRevisionLabel(
                          item,
                          index,
                          run.candidate_scores,
                        )}
                      </span>
                      <strong>{item.question}</strong>
                      <em className={item.passed ? "is-pass" : "is-reject"}>
                        {Number(item.total || 0).toFixed(2)}
                      </em>
                    </summary>
                    <ScorePanel score={item} detailed />
                  </details>
                ))}
                {pendingCandidateDrafts.map((item, index) => (
                  <article
                    className="candidate-draft-card"
                    key={
                      item.candidate_id ||
                      item.id ||
                      `${item.question}-${index}`
                    }
                  >
                    <header>
                      <span>
                        新问题草稿 · 第{" "}
                        {(run.candidate_scores?.length || 0) + index + 1} 版
                      </span>
                      <em>等待评分</em>
                    </header>
                    <strong>{item.question || item.title}</strong>
                    {(item.rationale ||
                      item.research_gap ||
                      item.relationship_to_sources) && (
                      <p>
                        {item.rationale ||
                          item.research_gap ||
                          item.relationship_to_sources}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            ) : (
              <p className="empty-evidence">新问题草稿和评估将在问题生成阶段完成后出现。</p>
            )}
            {!!run.score_revisions?.length && (
              <div className="candidate-revision-status">
                <strong>评分修订记录</strong>
                <span>
                  已完成 {run.score_revisions.length} 轮修订；最新偏好和理由已保留在当前任务中。
                </span>
              </div>
            )}
          </section>

          <ProofPlanPanel run={run} />

          <ReasoningProcessPanel run={run} />

          <LiteraturePanel
            referencePapers={run.reference_papers || []}
            referenceDocuments={run.input?.reference_documents || []}
            synthesis={run.literature_synthesis || {}}
            sources={run.sources || []}
            variant="compact"
          />

          <div className="attempt-heading">
            <span className="attempt-number">02</span>
            <strong>分支最终结果</strong>
            <small>{progress.detail}</small>
          </div>

          <div className="proof-timeline">
            {proofNodes.map(({ question, attempt: proofAttempt }, index) => {
              const attemptStatus = statusForTerminalPresentation(
                run.status,
                proofAttempt.status,
              );
              const timelineState = ["verified", "completed"].includes(
                attemptStatus,
              )
                ? "done"
                : ["failed", "verification_failed"].includes(attemptStatus)
                  ? "blocked"
                  : attemptStatus === "recorded"
                    ? "recorded"
                    : "running";
              return (
                <TimelineNode
                  state={timelineState}
                  label={`${
                    proofAttempt.branch_title ||
                    proofAttempt.branch_id ||
                    question.question_id ||
                    `分支 ${index + 1}`
                  }${proofAttempt.selected ? " · 已采用" : ""}`}
                  key={
                    proofAttempt.attempt_id ||
                    `${question.question_id}-${index}`
                  }
                  action={
                    <button
                      type="button"
                      onClick={() =>
                        onOpenDetail({
                          eyebrow: `证明分支 ${proofAttempt.branch_id || index + 1} · ${proofAttempt.status}`,
                          title: question.question,
                          body: [
                            proofAttempt.branch_approach,
                            proofAttempt.branch_rationale,
                            proofAttempt.final_answer,
                            proofAttempt.proof,
                            ...(proofAttempt.failure_reasons || []),
                          ]
                            .filter(Boolean)
                            .join("\n\n"),
                        })
                      }
                    >
                      查看记录
                      <ArrowSquareOutIcon size={15} />
                    </button>
                  }
                >
                  {proofAttempt.branch_approach && (
                    <small className="branch-approach">
                      {proofAttempt.branch_approach}
                    </small>
                  )}
                  <p>
                    {proofAttempt.proof ||
                      proofAttempt.failure_reasons?.[0] ||
                      "尚无证明文本。"}
                  </p>
                </TimelineNode>
              );
            })}
            {!proofNodes.length && (
              <TimelineNode
                state={
                  run.status === "completed"
                    ? "done"
                    : run.status === "failed"
                      ? "blocked"
                      : "running"
                }
                label={`当前进度：${progress.phaseLabel}`}
                action={
                  run.status === "completed" ? (
                    <span className="completed-label">
                      研究流程已完成
                      <CheckCircleIcon size={17} weight="fill" />
                    </span>
                  ) : run.status !== "failed" ? (
                    <span className="running-label">
                      {run.status === "awaiting_review" ? "等待评分确认" : "进行中"}
                      <CircleNotchIcon size={17} className="spin" />
                    </span>
                  ) : (
                    <span className="blocked-label">运行未完成</span>
                  )
                }
              >
                <p>
                  {outcome.difficulties?.[0] ||
                    outcome.failure_reasons?.[0] ||
                    "这里只展示已保存的证明尝试；不会用示例内容冒充真实研究进展。"}
                </p>
              </TimelineNode>
            )}
          </div>
        </section>

        <aside className="insight-rail">
          <section className="rail-section">
            <h2>问题评分</h2>
            {candidate.question ? (
              <>
                <p className="rail-selected-question">{candidate.question}</p>
                <ScorePanel score={candidate} />
              </>
            ) : (
              <p className="empty-evidence">
                新问题草稿形成后，这里会固定展示最新一轮评分及门槛状态。
              </p>
            )}
          </section>

          <section className="rail-section evidence-section">
            <div className="rail-section-heading">
              <h2>关键证据</h2>
              <small>共 {run.sources?.length || 0} 条</small>
            </div>
            {(run.sources || []).length ? (
              <>
                <div className="evidence-scroll-list" tabIndex="0">
                  {(run.sources || []).map((source, index) => {
                    const [category, categoryLabel] = sourceCategory(source);
                    return (
                      <a
                        className="evidence-item"
                        key={`${source.source_id || source.title}-${index}`}
                        href={source.url || undefined}
                        target={source.url ? "_blank" : undefined}
                        rel="noreferrer noopener"
                      >
                        <span>{index + 1}</span>
                        <p>
                          <em className={`source-kind source-kind-${category}`}>
                            {categoryLabel}
                          </em>
                          <strong>{source.title}</strong>
                          <small>{source.snippet}</small>
                        </p>
                        {source.url && <ArrowSquareOutIcon size={15} />}
                      </a>
                    );
                  })}
                </div>
                {run.search?.message && (
                  <p className="search-status-note">{run.search.message}</p>
                )}
              </>
            ) : (
              <p className="empty-evidence">
                {run.search?.message || "未取得外部检索结果；搜索 API 可能尚未配置。"}
              </p>
            )}
          </section>

          <TracePanel events={run.trace_events || []} resetKey={run.id} />

          <section className="rail-section overview-section">
            <h2>问题概览</h2>
            <p>
              <TagIcon size={18} /> 领域：{domain}
            </p>
            <p>
              <HashIcon size={18} /> 关键词：{keywords.join("、")}
            </p>
            <p>
              <ClockIcon size={18} /> 创建时间：{formatChinaTime(run.created_at)}
            </p>
            <p>
              <LinkSimpleIcon size={18} /> 最近更新：{formatChinaTime(latestUpdate)}
            </p>
            <p>
              <ClockIcon size={18} /> 总运行时间：{elapsed.formatted}
            </p>
          </section>
        </aside>
      </div>
    </main>
  );
}
