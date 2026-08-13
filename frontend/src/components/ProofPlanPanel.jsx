import { useEffect, useMemo, useState } from "react";
import {
  CaretDownIcon,
  CheckCircleIcon,
  CircleNotchIcon,
  ClockIcon,
  DatabaseIcon,
  GitBranchIcon,
  ListChecksIcon,
  LockIcon,
  ShieldCheckIcon,
  WarningIcon,
  WrenchIcon,
} from "@phosphor-icons/react";
import { formatChinaTime } from "./ResearchTrace.jsx";
import {
  normalizeProofPlans,
  proofBranchRoleLabel,
  proofBranchStatusLabel,
  proofNodeLevels,
  proofNodeStatusLabel,
  proofPlanExecutionProjection,
  verificationCertificateProjection,
  verificationDimensions,
} from "../lib/proofPlanProjection.js";
import {
  effectiveProofStrategyMeta,
  normalizeRouteExplorations,
  proofStrategyMeta,
} from "../lib/proofStrategy.js";
import {
  isTerminalRunStatus,
  statusForTerminalPresentation,
} from "../lib/runProjection.js";

const ACTIVE_STATUSES = new Set(["running", "active", "repairing"]);
const FAILED_STATUSES = new Set([
  "failed",
  "verification_failed",
  "invalidated",
]);
const VERIFIED_STATUSES = new Set(["verified", "passed", "frozen", "repaired"]);

function statusClass(status) {
  const normalized = String(status || "pending");
  if (VERIFIED_STATUSES.has(normalized)) return "is-verified";
  if (FAILED_STATUSES.has(normalized)) return "is-failed";
  if (ACTIVE_STATUSES.has(normalized)) return "is-active";
  if (normalized === "recorded") return "is-recorded";
  return "is-pending";
}

function StatusIcon({ status, size = 16 }) {
  const normalized = String(status || "pending");
  if (VERIFIED_STATUSES.has(normalized)) {
    return <CheckCircleIcon size={size} weight="fill" />;
  }
  if (FAILED_STATUSES.has(normalized)) {
    return <WarningIcon size={size} />;
  }
  if (ACTIVE_STATUSES.has(normalized)) {
    return <CircleNotchIcon size={size} className="spin" />;
  }
  if (normalized === "recorded") {
    return <ClockIcon size={size} weight="regular" />;
  }
  return <CircleNotchIcon size={size} />;
}

function textList(value) {
  if (Array.isArray(value)) {
    return value.map((item) => String(item || "").trim()).filter(Boolean);
  }
  if (typeof value === "string" && value.trim()) return [value.trim()];
  return [];
}

function failureDetails(node) {
  const failure = node.failure || {};
  return [
    ...textList(failure.reasons),
    ...textList(failure.difficulties),
    ...textList(failure.errors),
    ...textList(failure.reason),
    ...textList(failure.message),
    ...textList(failure.summary),
  ];
}

function cacheLabel(cache = {}) {
  const status = String(cache.status || "");
  const labels = {
    miss: "未命中缓存，本次重新证明",
    unavailable: "旧记录未保存缓存信息",
    hit: "命中历史证明，等待复核",
    hit_pending_recheck: "命中历史证明，等待上下文复核",
    hit_verified: "缓存证明已重新核验",
    revalidated: "缓存证明已重新核验",
    miss_context_changed: "研究要求或来源已变化，本次重新核验",
  };
  return labels[status] || (status ? `缓存状态：${status}` : "");
}

function displayValue(value) {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) return value.map(displayValue).filter(Boolean).join("、");
  if (typeof value === "object") {
    return Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined && item !== "")
      .map(([key, item]) => `${key}: ${displayValue(item)}`)
      .join("；");
  }
  return String(value);
}

function cacheSource(cache = {}) {
  const explicit = displayValue(cache.source);
  const identifiers = [cache.source_run_id, cache.source_node_id]
    .filter(Boolean)
    .join(" / ");
  return [explicit, identifiers].filter(Boolean).join(" · ");
}

function planQuestion(plan, run) {
  const outcome = (run.research_questions || []).find(
    (item) => item.question_id === plan.question_id,
  );
  const score = (run.candidate_scores || []).find(
    (item) => item.candidate_id === plan.candidate_id,
  );
  return (
    outcome?.question ||
    score?.question ||
    plan.question ||
    "当前研究问题"
  );
}

function formatRouteScore(score) {
  if (score === null || score === undefined || score === "") return "";
  const number = Number(score);
  return Number.isFinite(number) ? number.toFixed(2) : "";
}

const ROUTE_SCORE_LABELS = {
  total: "总分",
  overall: "综合",
  promise: "研究潜力",
  potential: "研究潜力",
  feasibility: "可行性",
  novelty: "新颖性",
  rigor: "严谨性",
  fit: "目标匹配",
  risk: "风险控制",
  expected_value: "预期价值",
};

function routeScoreDetails(scores = {}) {
  return Object.entries(scores)
    .map(([key, value]) => ({
      key,
      label: ROUTE_SCORE_LABELS[key] || key,
      value: formatRouteScore(value),
    }))
    .filter((item) => item.value);
}

function RouteExplorationDetail({ exploration, sequence, runStatus }) {
  const explorationStatus = statusForTerminalPresentation(
    runStatus,
    exploration.status,
  );
  const routeCountLabel =
    explorationStatus === "degraded"
      ? "探索已退化，继续普通 DAG"
      : exploration.candidates.length
        ? `${exploration.candidates.length} 条候选路线${
            explorationStatus === "recorded" ? " · 已归档" : ""
          }`
        : explorationStatus === "running"
          ? "正在比较路线"
          : explorationStatus === "recorded"
            ? "本次运行未保存路线候选"
            : "等待路线候选";
  return (
    <div className="route-exploration">
      <header>
        <strong>
          {exploration.question ||
            (exploration.question_id
              ? `研究问题 ${exploration.question_id}`
              : `第 ${sequence + 1} 轮低成本路线探索`)}
        </strong>
        <span>{routeCountLabel}</span>
      </header>
      {!!exploration.candidates.length && (
        <div className="route-candidate-list">
          {exploration.candidates.map((route, index) => (
            <article
              className={route.selected ? "is-selected" : ""}
              key={route.route_id}
            >
              <header>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <strong>{route.title}</strong>
                {route.selected ? (
                  <em>
                        已选中
                        {formatRouteScore(route.score)
                          ? ` · 可行性 ${formatRouteScore(route.score)}`
                          : ""}
                  </em>
                ) : (
                  formatRouteScore(route.score) && (
                        <em>可行性 {formatRouteScore(route.score)}</em>
                  )
                )}
              </header>
              {route.summary && <p>{route.summary}</p>}
              {!!routeScoreDetails(route.scores).length && (
                <div className="route-score-breakdown" aria-label="路线评分明细">
                  {routeScoreDetails(route.scores).map((item) => (
                    <span key={item.key}>
                      {item.label} <b>{item.value}</b>
                    </span>
                  ))}
                </div>
              )}
              {!!route.outline.length && (
                <p>
                  <b>路线骨架：</b>
                  {route.outline.join(" → ")}
                </p>
              )}
              {!!route.risks.length && (
                <p className="is-risk">
                  <b>风险：</b>
                  {route.risks.join("；")}
                </p>
              )}
              {route.selection_reason && (
                <p>
                  <b>{route.selected ? "入选理由：" : "评估理由："}</b>
                  {route.selection_reason}
                </p>
              )}
            </article>
          ))}
        </div>
      )}
      {exploration.selection_reason && (
        <p className="route-selection-reason">
          <b>路线选择结论：</b>
          {exploration.selection_reason}
        </p>
      )}
      {!!exploration.risks.length && (
        <p className="route-selection-risk">
          <b>全局风险：</b>
          {exploration.risks.join("；")}
        </p>
      )}
    </div>
  );
}

function RouteExploration({ run }) {
  const requestedStrategy = proofStrategyMeta(
    run?.proof_strategy || run?.input?.proof_strategy,
  );
  const effectiveStrategy = effectiveProofStrategyMeta(
    run?.effective_proof_strategy,
    requestedStrategy.value,
  );
  const overrideReason =
    typeof run?.override_reason === "string" ? run.override_reason.trim() : "";
  const explorations = normalizeRouteExplorations({
    explorations: run?.route_explorations,
    exploration: run?.route_explorations?.length
      ? undefined
      : run?.route_exploration,
    proofPlans: run?.proof_plans,
  });
  const isDeepResearch =
    requestedStrategy.value === "deep_research" &&
    effectiveStrategy.value === "deep_research";

  return (
    <section
      className={`proof-strategy-overview is-${effectiveStrategy.value}`}
    >
      <header>
        <span>
          <GitBranchIcon size={18} />
          <span>
            <small>本任务证明模式</small>
            <strong>{requestedStrategy.label}</strong>
          </span>
        </span>
        <em>
          {overrideReason
            ? `实际：${effectiveStrategy.shortLabel}`
            : isDeepResearch
              ? "探索后转 DAG"
              : "DAG 优先"}
        </em>
      </header>
      <p>{requestedStrategy.description}</p>

      {overrideReason && (
        <div className="route-exploration proof-strategy-override">
          <header>
            <strong>系统已覆盖用户选择</strong>
            <span>{effectiveStrategy.label}</span>
          </header>
          <p>{overrideReason}</p>
        </div>
      )}

      {isDeepResearch &&
        (explorations.length ? (
          <div className="route-exploration-list">
            {explorations.map((exploration, index) => (
              <RouteExplorationDetail
                exploration={exploration}
                sequence={index}
                runStatus={run.status}
                key={
                  exploration.exploration_id ||
                  exploration.plan_id ||
                  exploration.question_id ||
                  index
                }
              />
            ))}
          </div>
        ) : (
          <div className="route-exploration">
            <header>
              <strong>低成本路线探索</strong>
              <span>尚未进入路线探索</span>
            </header>
            <p>
              原问题通过核验且新问题通过评分门槛后，才会开始生成和比较候选路线。
            </p>
          </div>
        ))}
    </section>
  );
}

function VerificationGrid({ verification }) {
  const dimensions = verificationDimensions(verification);
  return (
    <section className="proof-node-verification">
      <header>
        <ShieldCheckIcon size={16} />
        <strong>三维独立核验</strong>
      </header>
      <div>
        {dimensions.map((dimension) => (
          <article
            className={statusClass(dimension.status)}
            key={dimension.key}
          >
            <span>{dimension.label}</span>
            <strong>
              {dimension.status === "passed"
                ? "通过"
                : dimension.status === "failed"
                  ? "未通过"
                  : "待核验"}
            </strong>
            <small>{dimension.summary}</small>
            {!!dimension.errors.length && (
              <ul>
                {dimension.errors.map((error, index) => (
                  <li key={`${dimension.key}-error-${index}`}>{error}</li>
                ))}
              </ul>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

function NodeDetails({ node, plan, runStatus }) {
  const terminal = isTerminalRunStatus(runStatus);
  const displayStatus = statusForTerminalPresentation(runStatus, node.status);
  const isActive = !terminal && node.node_id === plan.active_node_id;
  const [open, setOpen] = useState(isActive);
  const failures = failureDetails(node);
  const proof = node.proof || node.current?.proof || "";
  const finalAnswer = node.final_answer || node.current?.final_answer || "";
  const cache = node.cache || {};
  const cacheText = cacheLabel(cache);
  const repair = node.repair || {};
  const invalidation = node.invalidation || {};
  const invalidatedBy = textList(node.invalidated_by);
  const cacheSourceText = cacheSource(cache);

  useEffect(() => {
    if (isActive) setOpen(true);
  }, [isActive, node.node_id]);

  return (
    <details
      className={`proof-dag-node ${statusClass(displayStatus)} ${
        isActive ? "is-current" : ""
      }`}
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <span className="proof-node-code">{node.node_id}</span>
        <span className="proof-node-copy">
          <strong>{node.title}</strong>
          <small>{node.statement || "该步骤尚未记录正式命题。"}</small>
        </span>
        <span className={`proof-node-state ${statusClass(displayStatus)}`}>
          <StatusIcon status={displayStatus} />
          {isActive
            ? "当前步骤"
            : displayStatus === "recorded"
              ? "已归档"
              : proofNodeStatusLabel(displayStatus)}
        </span>
        {node.is_frozen && (
          <span className="proof-node-lock" title="该步骤已经独立核验并冻结">
            <LockIcon size={14} />
            已冻结
          </span>
        )}
        <CaretDownIcon className="proof-node-caret" size={15} />
      </summary>

      <div className="proof-node-body">
        <div className="proof-node-dependencies">
          <strong>依赖关系</strong>
          <span>
            {node.depends_on.length
              ? node.depends_on.join("、")
              : "无前置依赖，可独立检查"}
          </span>
          {!!node.branch_ids.length && (
            <small>所属分支：{node.branch_ids.join("、")}</small>
          )}
        </div>

        {(proof || finalAnswer) && (
          <section className="proof-node-proof">
            <strong>当前修订 R{node.revision}</strong>
            {finalAnswer && <p className="proof-node-answer">{finalAnswer}</p>}
            {proof && <pre>{proof}</pre>}
          </section>
        )}

        <VerificationGrid verification={node.verification} />

        {!!failures.length && (
          <section className="proof-node-alert is-failure">
            <WarningIcon size={16} />
            <div>
              <strong>失败或核验问题</strong>
              <ul>
                {failures.map((item, index) => (
                  <li key={`${node.node_id}-failure-${index}`}>{item}</li>
                ))}
              </ul>
            </div>
          </section>
        )}

        {!!Object.keys(repair).length && (
          <section className="proof-node-alert is-repair">
            <WrenchIcon size={16} />
            <div>
              <strong>定向修复</strong>
              <p>
                {repair.summary ||
                  repair.reason ||
                  `由 ${repair.from_node_id || "上一修订"} 修复得到`}
              </p>
            </div>
          </section>
        )}

        {!!Object.keys(invalidation).length && (
          <section className="proof-node-alert is-invalidation">
            <WarningIcon size={16} />
            <div>
              <strong>失效原因</strong>
              <p>
                {invalidation.reason ||
                  `依赖 ${invalidation.caused_by_node_id || "前置步骤"} 发生变化`}
              </p>
            </div>
          </section>
        )}

        {!!invalidatedBy.length && (
          <section className="proof-node-alert is-invalidation">
            <WarningIcon size={16} />
            <div>
              <strong>失效链</strong>
              <p>{invalidatedBy.join(" → ")}</p>
            </div>
          </section>
        )}

        {cacheText && (
          <section className="proof-node-cache">
            <DatabaseIcon size={16} />
            <span>
              <strong>{cacheText}</strong>
              {cacheSourceText && <small>来源：{cacheSourceText}</small>}
            </span>
          </section>
        )}

        {!!node.revisions.length && (
          <details className="proof-node-revisions">
            <summary>查看 {node.revisions.length} 条修订记录</summary>
            <ol>
              {node.revisions.map((revision, index) => (
                <li key={revision.revision_id || revision.revision || index}>
                  <strong>R{revision.revision || index + 1}</strong>
                  <div>
                    <span>
                      {revision.feedback ||
                        revision.summary ||
                        revision.reason ||
                        revision.status ||
                        "已保存该修订"}
                    </span>
                    {!!textList(revision.failure_reasons).length && (
                      <small>
                        失败原因：
                        {textList(revision.failure_reasons).join("；")}
                      </small>
                    )}
                    {!!textList(revision.difficulties).length && (
                      <small>
                        难点：{textList(revision.difficulties).join("；")}
                      </small>
                    )}
                    {!!textList(revision.invalidated_by).length && (
                      <small>
                        失效链：{textList(revision.invalidated_by).join(" → ")}
                      </small>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          </details>
        )}

        {node.updated_at && (
          <time>最近更新：{formatChinaTime(node.updated_at)}</time>
        )}
      </div>
    </details>
  );
}

function BranchStrip({ plan, runStatus }) {
  if (!plan.branches.length) {
    return <p className="proof-plan-empty">证明分支尚未形成。</p>;
  }
  return (
    <div className="proof-plan-branches" aria-label="证明分支">
      {plan.branches.map((branch) => {
        const displayStatus = statusForTerminalPresentation(
          runStatus,
          branch.status,
        );
        const role = proofBranchRoleLabel(branch, plan);
        const activeBackup =
          branch.role !== "primary" &&
          ["active", "running", "activated"].includes(displayStatus);
        return (
          <article
            className={`${statusClass(displayStatus)} ${
              activeBackup ? "is-backup-active" : ""
            }`}
            key={branch.branch_id}
          >
            <span>
              <GitBranchIcon size={15} />
              {role}
            </span>
            <strong>{branch.title}</strong>
            <small>
              {displayStatus === "recorded"
                ? "已归档，不再执行"
                : proofBranchStatusLabel(displayStatus)}
              {branch.selection_reason
                ? ` · ${branch.selection_reason}`
                : ""}
            </small>
          </article>
        );
      })}
    </div>
  );
}

function PlanList({ label, items, tone = "" }) {
  const values = textList(items);
  if (!values.length) return null;
  return (
    <section className={`proof-plan-detail ${tone}`.trim()}>
      <strong>{label}</strong>
      <ul>
        {values.map((item, index) => (
          <li key={`${label}-${index}`}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function FinalAssembly({ assembly }) {
  const value = assembly || {};
  if (!Object.keys(value).length) return null;
  const status = String(value.status || "已记录");
  const statusLabel =
    {
      assembled: "组装完成",
      completed: "组装完成",
      partial: "组装不完整",
      failed: "组装失败",
      execution_failed: "组装服务故障",
    }[status] || "已记录";
  const unresolved = textList(value.unresolved_node_ids);
  const newClaims = textList(value.new_claims);
  const usedNodes = textList(
    value.node_revision_ids ||
      value.used_node_revision_ids ||
      value.used_node_ids,
  );
  const methods = textList(value.methods);
  const keyLemmas = textList(value.key_lemmas);
  const failureReasons = textList(value.failure_reasons);
  const difficulties = textList(value.difficulties);
  return (
    <details
      className="proof-plan-result"
      open={status === "partial" || status === "failed"}
    >
      <summary>
        <strong>最终组装</strong>
        <span>{statusLabel}</span>
      </summary>
      <div>
        {value.final_answer && (
          <p className="proof-node-answer">{value.final_answer}</p>
        )}
        {value.proof && <pre>{value.proof}</pre>}
        {(value.branch_id || value.target_node_id) && (
          <small>
            采用分支：{value.branch_id || "未记录"}
            {value.target_node_id ? ` · 目标节点：${value.target_node_id}` : ""}
          </small>
        )}
        {!!usedNodes.length && <small>使用节点：{usedNodes.join("、")}</small>}
        {!!methods.length && <small>证明方法：{methods.join("、")}</small>}
        {!!keyLemmas.length && <small>关键引理：{keyLemmas.join("、")}</small>}
        {!!failureReasons.length && (
          <small className="is-failed">
            失败原因：{failureReasons.join("；")}
          </small>
        )}
        {!!difficulties.length && (
          <small className="is-failed">遗留难点：{difficulties.join("；")}</small>
        )}
        {!!unresolved.length && (
          <small className="is-failed">
            未闭合项：{unresolved.join("；")}
          </small>
        )}
        {!!newClaims.length && (
          <small className="is-failed">
            待转为桥接节点：{newClaims.join("；")}
          </small>
        )}
      </div>
    </details>
  );
}

function LegacyFallbackDetail({ detail }) {
  const value = detail || {};
  if (!Object.keys(value).length) return null;
  const reasons = textList(
    value.failure_reasons || value.reasons,
  );
  const reasonLabels = {
    all_dag_branches_failed: "主分支和备用分支均未闭合",
    planning_failed: "证明图规划未通过结构检查",
  };
  return (
    <section className="proof-plan-fallback-detail">
      <strong>旧链兜底记录</strong>
      <div>
        <span>已启动：{value.activated === true ? "是" : "否"}</span>
        {value.reason && (
          <span>启动原因：{reasonLabels[value.reason] || value.reason}</span>
        )}
        {value.activated_at && (
          <span>启动时间：{formatChinaTime(value.activated_at)}</span>
        )}
        {value.status && (
          <span>状态：{proofNodeStatusLabel(value.status)}</span>
        )}
        {typeof value.completed === "boolean" && (
          <span>已完成：{value.completed ? "是" : "否"}</span>
        )}
        {value.completed_at && (
          <span>完成时间：{formatChinaTime(value.completed_at)}</span>
        )}
        {value.selected_branch_id && (
          <span>采用分支：{value.selected_branch_id}</span>
        )}
      </div>
      {!!reasons.length && (
        <p>
          {reasons.map((reason) => reasonLabels[reason] || reason).join("；")}
        </p>
      )}
    </section>
  );
}

function FinalCertificate({ certificate }) {
  const value = verificationCertificateProjection(certificate);
  if (!value.known) return null;
  const metadata = [
    value.certificate_id ? `证书：${value.certificate_id}` : "",
    value.verifier ? `核验器：${value.verifier}` : "",
    value.scope ? `范围：${value.scope}` : "",
    value.verified_at ? `时间：${formatChinaTime(value.verified_at)}` : "",
  ].filter(Boolean);
  return (
    <section className="proof-plan-certificate">
      <header>
        <span>
          <ShieldCheckIcon size={17} />
          <strong>最终核验证书</strong>
        </span>
        <em className={value.passed ? "is-pass" : "is-reject"}>
          {value.passed ? "通过" : "未通过"}
        </em>
      </header>
      {value.verdict && <p>{value.verdict}</p>}
      {!!metadata.length && (
        <p className="proof-plan-certificate-meta">{metadata.join(" · ")}</p>
      )}
      <VerificationGrid verification={value} />
      {!!value.errors.length && (
        <div className="proof-plan-certificate-alert">
          <strong>整体验证错误</strong>
          <ul>
            {value.errors.map((error, index) => (
              <li key={`certificate-error-${index}`}>{error}</li>
            ))}
          </ul>
        </div>
      )}
      {!!value.repair_targets.length && (
        <div className="proof-plan-certificate-alert is-repair">
          <strong>定向修复目标</strong>
          <ul>
            {value.repair_targets.map((target, index) => (
              <li key={`certificate-repair-${index}`}>{target}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function PlanCard({ plan, run }) {
  const terminal = isTerminalRunStatus(run.status);
  const levels = proofNodeLevels(plan.nodes, plan.topological_order);
  const execution = proofPlanExecutionProjection(plan);
  const verifiedCount = plan.nodes.filter((node) =>
    VERIFIED_STATUSES.has(node.status),
  ).length;
  const failedCount = plan.nodes.filter((node) =>
    FAILED_STATUSES.has(node.status),
  ).length;
  const activeNode = terminal
    ? null
    : plan.nodes.find((node) => node.node_id === plan.active_node_id);
  const certificate = plan.final_certificate || {};
  const certificateState = verificationCertificateProjection(certificate);
  const certificateKnown = certificateState.known;

  return (
    <article className="proof-plan-card">
      <header className="proof-plan-card-header">
        <div>
          <span>
            {plan.legacy_projection
              ? "旧 Run 兼容视图 · 无证明图修订记录"
              : `证明图 G${plan.graph_revision}`}
          </span>
          <h3>{planQuestion(plan, run)}</h3>
        </div>
        <div className="proof-plan-metrics">
          <span className={verifiedCount ? "" : "is-pending"}>
            {verifiedCount ? (
              <CheckCircleIcon size={14} weight="fill" />
            ) : terminal ? (
              <ClockIcon size={14} weight="regular" />
            ) : (
              <CircleNotchIcon size={14} />
            )}
            已核验 {verifiedCount}/{plan.nodes.length}
          </span>
          {!!failedCount && (
            <span className="is-failed">
              <WarningIcon size={14} />
              问题 {failedCount}
            </span>
          )}
        </div>
      </header>

      {plan.legacy_projection && (
        <p className="proof-plan-legacy-note">
          这是由旧 Run 的完整分支结果生成的兼容视图。旧记录没有逐引理依赖、
          冻结、修复或证明缓存信息，Andy 不会推断不存在的过程。
        </p>
      )}
      {plan.legacy_fallback && !plan.legacy_projection && (
        <p className="proof-plan-legacy-note">
          新版引理 DAG 路线已经耗尽，Andy 按能力保护规则启用了旧多分支证明链兜底。
          DAG 中已通过的节点、失败原因和兜底结果都会继续保留。
        </p>
      )}

      <div className="proof-plan-details">
        <PlanList label="共同假设" items={plan.assumptions} />
        <PlanList label="规划说明" items={plan.planning_notes} />
        {!!execution.node_ids.length && (
          <section className="proof-plan-detail is-order">
            <strong>
              {execution.is_terminal ? "实际执行顺序" : "当前分支执行顺序"}
            </strong>
            <p>{execution.node_ids.join(" → ")}</p>
            <small>
              {proofBranchRoleLabel(execution.branch, plan)} ·{" "}
              {proofBranchStatusLabel(execution.branch.status)}
              {!!execution.pending_node_ids.length &&
                ` · 其中 ${execution.pending_node_ids.length} 个步骤尚未执行`}
            </small>
          </section>
        )}
        {!!execution.global_node_ids.length &&
          !!execution.other_planned_node_ids.length && (
            <section className="proof-plan-detail is-order">
              <strong>完整计划拓扑</strong>
              <details>
                <summary>
                  展开查看全图顺序（含待命备用分支）
                </summary>
                <p>{execution.global_node_ids.join(" → ")}</p>
                <small>
                  这是依赖图的规划顺序，不表示待命备用节点已经执行。
                </small>
              </details>
            </section>
          )}
        <PlanList
          label="计划失败原因"
          items={plan.failure_reasons}
          tone="is-failure"
        />
      </div>

      <LegacyFallbackDetail detail={plan.legacy_fallback_detail} />

      <section className="proof-plan-current">
        <ListChecksIcon size={18} />
        <span>
          <strong>
            {activeNode
              ? `当前步骤：${activeNode.node_id} · ${activeNode.title}`
              : certificateKnown
                ? "所有步骤已经结束"
                : terminal
                  ? "本任务的证明步骤已经归档"
                  : "等待确定当前证明步骤"}
          </strong>
          <small>
            {activeNode
              ? proofNodeStatusLabel(activeNode.status)
              : terminal &&
                  statusForTerminalPresentation(run.status, plan.status) ===
                    "recorded"
                ? "计划状态：已归档"
                : `计划状态：${proofNodeStatusLabel(plan.status)}`}
          </small>
        </span>
        <em className={certificateState.passed === true ? "is-pass" : certificateKnown ? "is-reject" : ""}>
          {certificateState.status_label}
        </em>
      </section>

      <BranchStrip plan={plan} runStatus={run.status} />

      {levels.length ? (
        <div
          className="proof-dag-grid"
          style={{ "--proof-level-count": levels.length }}
        >
          {levels.map(({ level, nodes, cycle_fallback: cycleFallback }) => (
            <section className="proof-dag-level" key={level}>
              <header>
                <span>{String(level + 1).padStart(2, "0")}</span>
                <strong>
                  {cycleFallback
                    ? "依赖存在循环，按记录顺序展示"
                    : level === 0
                      ? "基础步骤"
                      : `依赖层 ${level}`}
                </strong>
              </header>
              <div>
                {nodes.map((node) => (
                  <NodeDetails
                    key={`${node.node_id}-${node.revision}`}
                    node={node}
                    plan={plan}
                    runStatus={run.status}
                  />
                ))}
              </div>
            </section>
          ))}
        </div>
      ) : (
        <p className="proof-plan-empty">
          证明计划已进入准备阶段，逐块命题和依赖关系尚未返回。
        </p>
      )}

      <FinalAssembly assembly={plan.final_assembly} />
      <FinalCertificate certificate={certificate} />
    </article>
  );
}

export function ProofPlanPanel({
  run,
  collapsible = false,
  defaultOpen = true,
  variant = "workbench",
}) {
  const [open, setOpen] = useState(defaultOpen);
  const plans = useMemo(
    () => normalizeProofPlans(run?.proof_plans, run?.research_questions),
    [run?.proof_plans, run?.research_questions],
  );

  useEffect(() => {
    setOpen(defaultOpen);
  }, [defaultOpen, run?.id]);

  const content = (
    <>
      <RouteExploration run={run} />
      {plans.length ? (
        <div className="proof-plan-list">
          {plans.map((plan) => (
            <PlanCard key={plan.plan_id} plan={plan} run={run} />
          ))}
        </div>
      ) : (
        <p className="proof-plan-empty">
          新问题草稿通过评分后，这里会先展示证明大纲、引理依赖和逐块核验状态。
        </p>
      )}
    </>
  );

  if (collapsible) {
    return (
      <details
        className={`proof-plan-panel proof-plan-panel-${variant}`}
        open={open}
        onToggle={(event) => setOpen(event.currentTarget.open)}
      >
        <summary>
          <span>
            <ListChecksIcon size={20} />
            <span>
              <strong>证明计划与逐块核验</strong>
              <small>引理依赖、分支选择、修复和最终证书</small>
            </span>
          </span>
          <em>{plans.length} 份计划</em>
          <CaretDownIcon size={17} />
        </summary>
        <div className="proof-plan-panel-body">{content}</div>
      </details>
    );
  }

  return (
    <section className={`proof-plan-panel proof-plan-panel-${variant}`}>
      <header className="proof-plan-panel-heading">
        <span>
          <ListChecksIcon size={20} />
          <span>
            <small>可追溯证明结构</small>
            <h2>证明计划与逐块核验</h2>
          </span>
        </span>
        <em>{plans.length ? `${plans.length} 份计划` : "等待计划"}</em>
      </header>
      <div className="proof-plan-panel-body">{content}</div>
    </section>
  );
}
