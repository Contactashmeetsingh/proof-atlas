import { useMemo } from "react";
import {
  ArrowDownIcon,
  ArrowLeftIcon,
  ArrowSquareOutIcon,
  BracketsCurlyIcon,
  CheckCircleIcon,
  DownloadSimpleIcon,
  FilePdfIcon,
  FileTextIcon,
  SealCheckIcon,
  WarningIcon,
} from "@phosphor-icons/react";
import { MathContent } from "../components/MathContent.jsx";
import { ProgressiveHistoryControl } from "../components/ProgressiveHistoryControl.jsx";
import { AnswerSourceCard } from "../components/AnswerSourceCard.jsx";
import {
  LiteraturePanel,
  sourceCategory,
} from "../components/LiteraturePanel.jsx";
import {
  formatChinaTime,
  localizedEventMessage,
  ReasoningProcessPanel,
  STAGE_LABELS,
  TOOL_LABELS,
} from "../components/ResearchTrace.jsx";
import { ProofPlanPanel } from "../components/ProofPlanPanel.jsx";
import { ScorePanel } from "../components/ScorePanel.jsx";
import { useRunElapsedTime } from "../hooks/useElapsedTime.js";
import { useProgressiveList } from "../hooks/useProgressiveList.js";
import { conciseReportPdfUrl, reportUrl } from "../lib/api.js";
import { localizedDomain } from "../lib/problemMetadata.js";
import { targetQuestionDifficultyMeta } from "../lib/questionDesign.js";
import { projectTraceForDisplay } from "../lib/runProjection.js";
import {
  scoreEntryKey,
  scoreRevisionLabel,
  selectCurrentCandidateScore,
} from "../lib/scoreProjection.js";

function StatusBadge({ status }) {
  if (status === "verified") {
    return (
      <span className="status-badge is-verified">
        <CheckCircleIcon size={17} weight="fill" />
        已证明并核验
      </span>
    );
  }
  return (
    <span className="status-badge is-unresolved">
      <WarningIcon size={17} />
      未解决
    </span>
  );
}

function VerificationResult({ label, verification = {} }) {
  const known =
    typeof verification.passed === "boolean" ||
    Boolean(verification.verdict || verification.overall_verdict);
  const passed = verification.passed === true;

  return (
    <div className={`verification-result ${passed ? "is-passed" : known ? "is-failed" : "is-pending"}`}>
      {passed ? (
        <CheckCircleIcon size={18} weight="fill" />
      ) : (
        <WarningIcon size={18} />
      )}
      <span>
        <strong>{label}</strong>
        <small>{verification.summary || (known ? "未通过核验" : "没有可展示的核验结论")}</small>
      </span>
      <em>{passed ? "通过" : known ? "未通过" : "无结论"}</em>
    </div>
  );
}

function downloadDemo(run, format) {
  const content =
    format === "json"
      ? JSON.stringify(run, null, 2)
      : `# Andy 数学研究报告\n\n## 最初问题\n\n${run.input?.problem || ""}\n\n## 最终结论\n\n${
          run.research_questions?.find((item) => item.status === "verified")?.final_answer ||
          "尚无通过核验的完整证明。"
        }\n`;
  const blob = new Blob([content], {
    type: format === "json" ? "application/json" : "text/markdown",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `andy-research-report.${format === "json" ? "json" : "md"}`;
  anchor.click();
  URL.revokeObjectURL(url);
}

const VERIFIED_STATUSES = new Set(["verified", "solved"]);

function proofStatusLabel(status) {
  const labels = {
    execution_failed: "执行故障",
    failed: "未通过核验",
    pending: "等待执行",
    running: "执行中",
    solved: "已完成",
    verified: "已通过核验",
  };
  return labels[status] || status || "状态未知";
}

function completeProofFor(run, outcome) {
  const attempts = outcome?.attempts || [];
  const selectedAttempt =
    attempts.find(
      (attempt) =>
        attempt.selected === true &&
        VERIFIED_STATUSES.has(attempt.status) &&
        attempt.proof,
    ) || attempts.find((attempt) => VERIFIED_STATUSES.has(attempt.status) && attempt.proof);
  const proofPlan = (run.proof_plans || [])
    .filter((plan) => plan.question_id === outcome?.question_id)
    .at(-1);
  return (
    selectedAttempt?.proof ||
    proofPlan?.final_assembly?.proof ||
    proofPlan?.final_assembly?.assembled_proof ||
    outcome?.proof ||
    ""
  );
}

function groupedProofAttempts(attempts = []) {
  const groups = new Map();
  attempts.forEach((attempt, index) => {
    const key = attempt.branch_id || `branch-${index + 1}`;
    const current = groups.get(key) || {
      branchId: key,
      attempts: [],
      selected: false,
      title: attempt.branch_title || key,
    };
    current.attempts.push(attempt);
    current.selected = current.selected || attempt.selected === true;
    current.title = attempt.branch_title || current.title;
    groups.set(key, current);
  });
  return [...groups.values()];
}

function branchHistoryMarkdown(group, outcome) {
  return group.attempts
    .map((attempt, index) => {
      const sections = [
        `## 第 ${index + 1} 次执行：${proofStatusLabel(attempt.status)}`,
        attempt.branch_approach ? `**路线方法**\n\n${attempt.branch_approach}` : "",
        attempt.branch_rationale ? `**选择依据**\n\n${attempt.branch_rationale}` : "",
        attempt.final_answer ? `**本次结论**\n\n${attempt.final_answer}` : "",
        attempt.proof ? `**证明记录**\n\n${attempt.proof}` : "",
        attempt.failure_reasons?.length
          ? `**失败原因**\n\n${attempt.failure_reasons.map((item) => `- ${item}`).join("\n")}`
          : "",
        attempt.difficulties?.length
          ? `**技术难点或保守性**\n\n${attempt.difficulties.map((item) => `- ${item}`).join("\n")}`
          : "",
      ];
      return sections.filter(Boolean).join("\n\n");
    })
    .join("\n\n---\n\n") || `没有保存 ${outcome.question} 的分支执行正文。`;
}

export function ReportView({ run, onBackToResearch, onOpenDetail }) {
  const domain = localizedDomain(run);
  const candidate = selectCurrentCandidateScore(run.candidate_scores);
  const questionDirectionPrompt =
    run.input?.question_direction_prompt || run.question_direction_prompt || "";
  const targetDifficulty = targetQuestionDifficultyMeta(
    run.input?.target_question_difficulty || run.target_question_difficulty,
  );
  const outcomes = run.research_questions || [];
  const solved = [...outcomes].reverse().find((item) => item.status === "verified") || {};
  const isDemo = String(run.id || "").startsWith("demo-");
  const elapsed = useRunElapsedTime(run);
  const traceEvents = useMemo(
    () =>
      projectTraceForDisplay(run.trace_events || [], {
        includeStreams: false,
        newestFirst: true,
      }),
    [run.trace_events],
  );
  const {
    hiddenCount: hiddenTraceCount,
    items: renderedTraceEvents,
    loadMore: loadMoreTraceEvents,
    shownCount: shownTraceCount,
    totalCount: totalTraceCount,
  } = useProgressiveList(traceEvents, { resetKey: run.id });
  const originalVerification = run.initial?.verification || {};
  const correctionVerification = run.initial?.correction_verification || {};
  const correctionPassed = Boolean(
    correctionVerification.passed === true && run.initial?.corrected_answer,
  );
  const originalPassed = Boolean(
    originalVerification.passed === true && run.initial?.answer,
  );
  const hasVerifiedInitialAnswer = correctionPassed || originalPassed;
  const displayedInitialAnswer = correctionPassed
    ? run.initial.corrected_answer
    : originalPassed
      ? run.initial.answer
      : "";
  const displayedInitialProof = correctionPassed
    ? run.initial?.corrected_proof || ""
    : originalPassed
      ? run.initial?.proof || ""
      : "";
  const displayedInitialVerification = correctionPassed
    ? correctionVerification
    : originalPassed
      ? originalVerification
      : Object.keys(correctionVerification).length
        ? correctionVerification
        : originalVerification;
  const displayedInitialLabel = correctionPassed
    ? "Andy 修正后的最终答案"
    : originalPassed && run.input?.has_provided_answer
      ? "用户答案（已通过独立核验）"
      : originalPassed
        ? "Andy 给出的最终答案"
        : "未形成通过核验的最终答案";
  const verificationRecords = [
    {
      label: run.input?.has_provided_answer ? "用户提供的答案" : "Andy 初始答案",
      verification: originalVerification,
    },
    ...(Object.keys(correctionVerification).length
      ? [
          {
            label: "Andy 修正答案",
            verification: correctionVerification,
          },
        ]
      : []),
    ...outcomes.map((outcome, index) => ({
      label: `研究问题 ${index + 1}`,
      verification: outcome.verification || {},
    })),
  ];

  const exportReport = (format, variant = "full") => {
    if (isDemo && format === "pdf") {
      if (variant === "concise") {
        const root = document.documentElement;
        const cleanup = () => root.classList.remove("print-concise-report");
        root.classList.add("print-concise-report");
        window.addEventListener("afterprint", cleanup, { once: true });
      }
      window.print();
      return;
    }
    if (isDemo) {
      downloadDemo(run, format);
      return;
    }
    window.location.assign(
      variant === "concise"
        ? conciseReportPdfUrl(run.id)
        : reportUrl(run.id, format),
    );
  };

  return (
    <main className="view report-view">
      <header className="report-header">
        <FileTextIcon size={22} weight="light" />
        <span>研究报告</span>
        <i>/</i>
        <h1>{`关于${domain}的新问题研究`}</h1>
        <button
          className="report-back-button"
          type="button"
          onClick={onBackToResearch}
        >
          <ArrowLeftIcon size={17} />
          返回研究过程
        </button>
      </header>

      {!!run.candidate_scores?.length && <ScorePanel score={candidate} variant="inline" />}

      <div
        className={`report-grid ${
          run.candidate_scores?.length ? "" : "without-score-summary"
        }`}
      >
        <section className="report-canvas">
          <div className="report-section-title">
            <span>01</span>
            <strong>最初问题</strong>
          </div>
          <article className="report-node original-node">
            <MathContent className="report-primary-math" value={run.input?.problem} />
            <div className="generated-answer">
              <strong>{displayedInitialLabel}</strong>
              <MathContent
                value={
                  displayedInitialAnswer ||
                  "原问题的已有答案与修正答案均未通过独立核验。"
                }
              />
              <VerificationResult
                label={
                  correctionPassed
                    ? "修正答案核验"
                    : originalPassed && run.input?.has_provided_answer
                      ? "用户答案核验"
                      : originalPassed
                        ? "Andy 答案核验"
                        : "最近一次答案核验"
                }
                verification={displayedInitialVerification}
              />
              {hasVerifiedInitialAnswer &&
                displayedInitialProof &&
                displayedInitialProof.trim() !== displayedInitialAnswer.trim() && (
                  <details className="report-initial-proof">
                    <summary>展开验证后的完整推导</summary>
                    <MathContent value={displayedInitialProof} />
                  </details>
                )}
              {!hasVerifiedInitialAnswer && run.initial?.answer && (
                <details className="report-initial-proof">
                  <summary>查看未通过核验的原始答案记录</summary>
                  <MathContent value={run.initial.answer} />
                </details>
              )}
            </div>
          </article>

          <AnswerSourceCard initial={run.initial} sourceName={run.input?.source_name} />

          {!!run.trace_events?.length && <ReasoningProcessPanel run={run} />}

          <ProofPlanPanel
            collapsible
            defaultOpen={false}
            run={run}
            variant="report"
          />

          <LiteraturePanel
            collapsible
            defaultOpen={false}
            referencePapers={run.reference_papers || []}
            referenceDocuments={run.input?.reference_documents || []}
            resetKey={run.id}
            synthesis={run.literature_synthesis || {}}
            sources={run.sources || []}
          />

          <div className="lineage-connector">
            <ArrowDownIcon size={20} weight="light" />
          </div>

          <div className="report-section-title">
            <span>02</span>
            <strong>Andy 研究问题与证明结果</strong>
          </div>
          <div className="report-question-list">
            {outcomes.length ? (
              outcomes.map((outcome, index) => {
                const completeProof = completeProofFor(run, outcome);
                const branchGroups = groupedProofAttempts(outcome.attempts);
                const verified = outcome.status === "verified";
                return (
                  <article className="report-node research-node" key={outcome.question_id || index}>
                    <header>
                      <div className="question-heading">
                        <small>
                          {index === 0 ? "原始研究问题" : `降阶问题 L${outcome.level ?? index}`}
                        </small>
                        <MathContent value={outcome.question} />
                      </div>
                      <StatusBadge status={outcome.status} />
                    </header>
                    {outcome.relationship_to_previous && (
                      <MathContent
                        className="question-relation"
                        value={outcome.relationship_to_previous}
                      />
                    )}
                    <div className="node-divider" />
                    <div className="question-result-grid">
                      <div className="final-answer-panel">
                        <strong className="subheading">最终答案</strong>
                        <MathContent
                          value={
                            outcome.final_answer ||
                            "尚未得到通过独立核验的最终答案；当前问题已保留。"
                          }
                        />
                        {completeProof && (
                          <button
                            className="proof-link proof-link-with-answer"
                            type="button"
                            onClick={() =>
                              onOpenDetail({
                                eyebrow: verified ? "通过独立核验" : "保留的证明进展",
                                title: "新问题的完整证明",
                                body: `## 研究问题\n\n${outcome.question || ""}\n\n## 最终答案\n\n${outcome.final_answer || ""}\n\n## 完整证明\n\n${completeProof}`,
                              })
                            }
                          >
                            <FileTextIcon size={18} />
                            查看最终答案的完整证明
                            <ArrowSquareOutIcon size={15} />
                          </button>
                        )}
                      </div>
                      <div className={verified ? "final-limitations-panel" : "unresolved-panel"}>
                        <strong className="subheading">
                          {verified ? "最终证明的限制与显式条件" : "未完成原因"}
                        </strong>
                        {verified ? (
                          outcome.difficulties?.length ? (
                            <ul>
                              {outcome.difficulties.map((reason, reasonIndex) => (
                                <li key={`${reason}-${reasonIndex}`}>
                                  <MathContent inline value={reason} />
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="muted">本问题已完成证明，未记录额外限制。</p>
                          )
                        ) : outcome.failure_reasons?.length ? (
                          <ul>
                            {outcome.failure_reasons.map((reason, reasonIndex) => (
                              <li key={`${reason}-${reasonIndex}`}>
                                <MathContent inline value={reason} />
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="muted">尚未记录具体失败原因。</p>
                        )}
                        {!verified && outcome.difficulties?.length > 0 && (
                          <>
                            <strong className="subheading subheading-secondary">技术难点</strong>
                            <ul>
                              {outcome.difficulties.map((reason, reasonIndex) => (
                                <li key={`${reason}-${reasonIndex}`}>
                                  <MathContent inline value={reason} />
                                </li>
                              ))}
                            </ul>
                          </>
                        )}
                      </div>
                    </div>
                    {!!branchGroups.length && (
                      <div className="branch-audit">
                        <strong className="subheading">证明路线及执行记录</strong>
                        <p className="branch-audit-note">
                          同一路线的重试已合并；失败卡片表示未采用路线，不代表最终证明失败。
                        </p>
                        <div className="branch-audit-list">
                          {branchGroups.map((group) => {
                            const lastAttempt = group.attempts.at(-1) || {};
                            return (
                              <button
                                type="button"
                                key={group.branchId}
                                className={group.selected ? "is-selected" : ""}
                                onClick={() =>
                                  onOpenDetail({
                                    eyebrow: `${group.branchId} · ${group.attempts.length} 次执行`,
                                    title: group.title,
                                    body: branchHistoryMarkdown(group, outcome),
                                  })
                                }
                              >
                                <span>{group.title}</span>
                                <small>
                                  {group.selected ? "最终采用 · " : ""}
                                  {proofStatusLabel(lastAttempt.status)}
                                  {group.attempts.length > 1 ? ` · ${group.attempts.length} 次记录` : ""}
                                </small>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </article>
                );
              })
            ) : (
              <article className="report-node report-empty-node">
                尚未形成可展示的研究问题链。
              </article>
            )}
          </div>

          <div className="lineage-connector">
            <ArrowDownIcon size={20} weight="light" />
          </div>

          <div className="report-section-title">
            <span>03</span>
            <strong>新问题评分与返修审计</strong>
          </div>
          <div className="report-score-audit">
            <div className="score-contract-note">
              <strong>新问题生成设置（不参与原题求解）</strong>
              <span>
                目标难度：{targetDifficulty.label}；生成方向：
                {questionDirectionPrompt || "未指定，由 Andy 依据已核验结果和证据选择。"}
              </span>
            </div>
            {(run.candidate_scores || []).map((score, index) => (
              <details
                key={scoreEntryKey(score, index)}
                open={Boolean(score.selected || index === 0)}
              >
                <summary>
                  <span>
                    {scoreRevisionLabel(score, index, run.candidate_scores)}
                  </span>
                  <strong>{score.question}</strong>
                  <em className={score.passed ? "is-pass" : "is-reject"}>
                    {Number(score.total || 0).toFixed(2)}
                  </em>
                </summary>
                <ScorePanel score={score} detailed />
              </details>
            ))}
            {!run.candidate_scores?.length && (
              <p className="empty-evidence">本次记录中没有新问题评分。</p>
            )}
          </div>
        </section>

        <aside className="report-rail">
          <section className="completion-card">
            <SealCheckIcon size={27} weight="fill" />
            <div>
              <strong>{solved.status === "verified" ? "已完成并核验" : "报告已生成"}</strong>
              <span>
                完成时间：{formatChinaTime(run.completed_at || run.updated_at)}
              </span>
              <span>总运行时间：{elapsed.formatted}</span>
            </div>
          </section>

          <section className="rail-card source-summary">
            <h2>主要材料与按需来源</h2>
            {(run.sources || []).length ? (
              <>
                {(run.sources || []).map((source, index) => {
                  const [category, categoryLabel] = sourceCategory(source);
                  return (
                    <a
                      href={source.url || undefined}
                      target={source.url ? "_blank" : undefined}
                      rel="noreferrer noopener"
                      key={`${source.title}-${index}`}
                    >
                      <span>
                        <em className={`source-kind source-kind-${category}`}>
                          {categoryLabel}
                        </em>
                        {source.title}
                      </span>
                      <strong>{index + 1}</strong>
                    </a>
                  );
                })}
                <p>共 {run.sources.length} 条证据来源</p>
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

          <section className="rail-card verification-card">
            <h2>真实核验记录</h2>
            {verificationRecords.map(({ label, verification }, index) => (
              <VerificationResult
                key={`${label}-${index}`}
                label={label}
                verification={verification}
              />
            ))}
          </section>

          {!!run.score_revisions?.length && (
            <section className="rail-card revision-card">
              <h2>评分修订</h2>
              {run.score_revisions.map((revision, index) => (
                <article key={revision.revision_id || index}>
                  <strong>R{index + 1} · 同一 Run 重评分</strong>
                  <p>{revision.feedback}</p>
                  <small>
                    当前问题草稿：{revision.recommended_candidate_id || "未指定"}
                    {revision.preference_saved ? " · 偏好已保存" : ""}
                  </small>
                </article>
              ))}
            </section>
          )}

          <section className="rail-card report-trace-card">
            <h2>完整阶段与工具事件</h2>
            {traceEvents.length ? (
              <>
                <ol tabIndex="0" aria-label="完整阶段与工具事件">
                  {renderedTraceEvents.map((event) => (
                    <li key={`${event.id}-${event.ts || event.timestamp}-${event.displaySequence}`}>
                      <strong>
                        {String(event.displaySequence).padStart(2, "0")} ·{" "}
                        {localizedEventMessage(event)}
                      </strong>
                      <small>
                        {STAGE_LABELS[event.stage] || "研究阶段"}
                        {event.branch_id ? ` · ${event.branch_id}` : ""}
                        {event.tool ? ` · ${TOOL_LABELS[event.tool] || "研究工具"}` : ""}
                      </small>
                    </li>
                  ))}
                </ol>
                <ProgressiveHistoryControl
                  hiddenCount={hiddenTraceCount}
                  loadMore={loadMoreTraceEvents}
                  noun="阶段事件"
                  shownCount={shownTraceCount}
                  totalCount={totalTraceCount}
                />
              </>
            ) : (
              <p className="empty-evidence">本次报告未附带实时事件快照。</p>
            )}
          </section>

          <div className="report-actions">
            <button type="button" onClick={() => exportReport("md")}>
              <DownloadSimpleIcon size={19} />
              导出 Markdown
            </button>
            <button type="button" onClick={() => exportReport("json")}>
              <BracketsCurlyIcon size={19} />
              导出 JSON
            </button>
            <button
              type="button"
              title="仅省略审计元数据；保留原题与新问题的完整答案和完整证明"
              onClick={() => exportReport("pdf", "concise")}
            >
              <FilePdfIcon size={19} />
              导出精简版 PDF
            </button>
            <button
              type="button"
              title="包含评分、核验、证明计划和完整研究过程"
              onClick={() => exportReport("pdf")}
            >
              <FilePdfIcon size={19} />
              导出完整版 PDF
            </button>
          </div>
        </aside>
      </div>

      <section className="concise-print-report" aria-hidden="true">
        <h1>Andy 数学研究精简报告</h1>
        <article>
          <h2>一、原题</h2>
          <p>{run.input?.problem || "本次未保存原题文本。"}</p>
          <h3>原题解答</h3>
          <p>{displayedInitialAnswer || "本次未形成完整解答。"}</p>
          {displayedInitialProof &&
            displayedInitialProof.trim() !== displayedInitialAnswer.trim() && (
              <p>{displayedInitialProof}</p>
            )}
        </article>
        <article>
          <h2>二、Andy 生成的题目及解答</h2>
          {outcomes.length ? (
            outcomes.map((outcome, index) => {
              const verified =
                typeof outcome.verification?.passed === "boolean"
                  ? outcome.verification.passed === true
                  : outcome.status === "verified";
              const verifiedAttempts = (outcome.attempts || []).filter(
                (attempt) =>
                  attempt.verification?.passed === true ||
                  attempt.status === "verified" ||
                  attempt.status === "solved",
              );
              const selectedAttempt =
                verifiedAttempts.find((attempt) => attempt.selected === true) ||
                verifiedAttempts[0];
              const proofPlan = (run.proof_plans || []).find(
                (plan) => plan.question_id === outcome.question_id,
              );
              const completeProof =
                outcome.proof ||
                selectedAttempt?.proof ||
                proofPlan?.final_assembly?.proof ||
                proofPlan?.final_assembly?.assembled_proof ||
                "";
              return (
                <section key={outcome.question_id || index}>
                  <h3>题目 {index + 1}</h3>
                  <p>{outcome.question || "本次未保存题目文本。"}</p>
                  <h4>最终答案</h4>
                  <p>{verified && outcome.final_answer ? outcome.final_answer : "本次未形成完整解答。"}</p>
                  {verified && completeProof && (
                    <>
                      <h4>完整证明</h4>
                      <p>{completeProof}</p>
                    </>
                  )}
                </section>
              );
            })
          ) : (
            <p>本次尚未形成进入解答阶段的新问题。</p>
          )}
        </article>
      </section>
    </main>
  );
}
