import { useEffect, useMemo, useState } from "react";
import { BrainIcon, CaretDownIcon } from "@phosphor-icons/react";
import { ProgressiveHistoryControl } from "./ProgressiveHistoryControl.jsx";
import { useAutoFollow } from "../hooks/useAutoFollow.js";
import { useProgressiveList } from "../hooks/useProgressiveList.js";
import {
  proofBranchStatusLabel,
  proofGraphActionLabel,
  proofNodeStatusLabel,
} from "../lib/proofPlanProjection.js";
import { withContinuousDisplaySequence } from "../lib/runProjection.js";

export const STAGE_LABELS = {
  answer_extraction: "PDF 完整答案提取",
  queued: "任务排队",
  input: "输入识别",
  memory: "长期记忆",
  literature: "资料检索",
  reference_analysis: "参考论文逐篇分析",
  literature_synthesis: "跨论文综合",
  initial_solution: "原问题求解",
  initial_verification: "原答案核验",
  initial_correction: "原答案修正",
  question_generation: "新问题生成",
  question_refinement: "新问题精炼",
  question_scoring: "新问题评分",
  score_review: "评分审阅",
  guidance: "追加研究引导",
  route_exploration: "低成本路线探索",
  proof_planning: "DAG 证明规划",
  proof_node: "引理逐块证明",
  proof_node_verification: "引理逐块核验",
  proof_assembly: "冻结节点组装",
  proof: "新问题证明",
  proof_research: "多分支证明",
  proof_verification: "证明核验",
  proof_repair: "证明修正",
  simplification: "问题降级",
  question_simplification: "问题降级",
  report: "报告生成",
  control: "运行控制",
  research: "研究流程",
};

export const TOOL_LABELS = {
  structured_research_memory: "长期记忆",
  literature_retriever: "按需文献检索",
  correctness_verifier: "正确性核验器",
  structured_solver: "结构化求解器",
  question_generator: "新问题生成器",
  research_value_scorer: "研究价值评分器",
  proof_route_explorer: "低成本路线探索器",
  proof_graph_planner: "DAG 证明规划器",
  proof_node_generator: "引理证明生成器",
  proof_node_verifier: "引理核验器",
  proof_assembler: "冻结节点组装器",
  proof_and_verification: "证明与核验",
  controlled_proof_agent: "多分支证明代理",
  report_renderer: "报告生成器",
  assess_problem_quality: "问题质量评估",
  verify_overall: "综合正确性核验",
};

const STREAM_KINDS = new Set([
  "reasoning_delta",
  "text_delta",
  "verification_reasoning_delta",
]);

export function formatChinaTime(value) {
  if (!value) return "尚未记录";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return `${new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date)}（北京时间）`;
}

export function chronologicalEvents(events = []) {
  return [...events].sort((left, right) => {
    const leftTime = Date.parse(left.ts || left.timestamp || "") || 0;
    const rightTime = Date.parse(right.ts || right.timestamp || "") || 0;
    if (leftTime !== rightTime) return leftTime - rightTime;
    return Number(left.id || 0) - Number(right.id || 0);
  });
}

export function isStreamDeltaEvent(event) {
  return STREAM_KINDS.has(String(event?.summary?.reasoning_kind || ""));
}

export function localizedEventMessage(event) {
  const stage = STAGE_LABELS[event.stage] || "研究阶段";
  if (event.event_type === "proof_graph") {
    return proofGraphActionLabel(event.summary?.action);
  }
  if (event.summary?.reasoning_kind) {
    return event.message || `${stage}：分析进度`;
  }
  if (event.event_type === "agent_stage") return `${stage}：阶段代理已完成`;
  if (event.event_type === "tool" && event.tool) {
    return `${stage}：调用${TOOL_LABELS[event.tool] || "研究工具"}`;
  }
  return event.message || `${stage}：状态更新`;
}

function eventDetails(event) {
  const summary = event.summary || {};
  const details = [];
  if (summary.node_id || summary.proof_node_id) {
    details.push(
      `证明步骤：${summary.node_id || summary.proof_node_id}${
        summary.node_title ? ` · ${summary.node_title}` : ""
      }`,
    );
  }
  if (summary.node_status) {
    details.push(`步骤状态：${proofNodeStatusLabel(summary.node_status)}`);
  }
  if (summary.branch_role) {
    details.push(
      `分支角色：${
        summary.branch_role === "primary" ? "主分支" : "备用分支"
      }`,
    );
  }
  if (summary.branch_status) {
    details.push(`分支状态：${proofBranchStatusLabel(summary.branch_status)}`);
  }
  if (Array.isArray(summary.dependency_ids) && summary.dependency_ids.length) {
    details.push(`前置依赖：${summary.dependency_ids.join("、")}`);
  }
  if (summary.is_frozen === true) details.push("该步骤已通过核验并冻结保留");
  if (summary.cache_status) {
    const cacheLabels = {
      miss: "未命中缓存",
      hit: "命中缓存，等待复核",
      hit_pending_recheck: "命中缓存，等待上下文复核",
      hit_verified: "缓存证明已重新核验",
      revalidated: "缓存证明已重新核验",
    };
    details.push(`证明缓存：${cacheLabels[summary.cache_status] || summary.cache_status}`);
  }
  if (summary.reasoning_activity) details.push(summary.reasoning_activity);
  if (summary.branch_title) details.push(`当前分支：${summary.branch_title}`);
  if (summary.branch_approach) details.push(`分支方法：${summary.branch_approach}`);
  if (summary.branch_rationale) details.push(`选择依据：${summary.branch_rationale}`);
  if (summary.question) details.push(`当前问题：${summary.question}`);
  if (summary.level !== undefined) details.push(`研究层级：${Number(summary.level) + 1}`);
  if (summary.proof_status) details.push(`证明结果：${summary.proof_status}`);
  if (summary.passed !== undefined) details.push(`核验结果：${summary.passed ? "通过" : "未通过"}`);
  if (summary.verification_passed !== undefined) {
    details.push(`独立核验：${summary.verification_passed ? "通过" : "未通过"}`);
  }
  if (summary.verification_rationale) {
    details.push(`核验理由：${summary.verification_rationale}`);
  }
  if (summary.verification_conclusion) {
    details.push(`核验结论：${summary.verification_conclusion}`);
  }
  (summary.verification_errors || []).forEach((item) => {
    details.push(`核验发现：${item}`);
  });
  if (summary.source_count !== undefined) details.push(`证据来源：${summary.source_count} 项`);
  if (summary.accepted_count !== undefined) details.push(`通过评分：${summary.accepted_count} 个`);
  if (summary.branch_count !== undefined) details.push(`研究分支：${summary.branch_count} 条`);
  if (summary.model_round !== undefined) details.push(`当前模型轮次：${summary.model_round}`);
  if (summary.model_rounds !== undefined) details.push(`模型轮次：${summary.model_rounds}`);
  if (summary.tool_rounds !== undefined) details.push(`工具轮次：${summary.tool_rounds}`);
  if (summary.executed_tool_calls !== undefined) details.push(`工具调用：${summary.executed_tool_calls} 次`);
  if (summary.guidance_revision !== undefined) {
    details.push(`追加引导版本：R${summary.guidance_revision}`);
  }
  if (summary.guidance_text) details.push(`用户追加引导：${summary.guidance_text}`);
  if (summary.pending_count !== undefined) details.push(`待注入引导：${summary.pending_count} 条`);
  if (summary.selected_status) details.push(`选中分支状态：${summary.selected_status}`);
  return details;
}

function streamText(event) {
  const summary = event.summary || {};
  return String(summary.stream_delta || summary.reasoning_delta || event.message || "");
}

function streamLabel(event) {
  const summary = event.summary || {};
  const kind = String(summary.reasoning_kind || "");
  if (kind === "verification_reasoning_delta") {
    return `独立核验深度思考${summary.dimension_label ? ` · ${summary.dimension_label}` : ""}`;
  }
  if (kind === "text_delta") return "阶段输出草稿（尚未核验）";
  return "模型深度思考（reasoning_content）";
}

function streamGroupKey(event) {
  const summary = event.summary || {};
  return [
    event.stage || "",
    summary.reasoning_kind || "",
    summary.model_round || "",
    summary.reviewer_id || "",
    summary.dimension || "",
    summary.finalization ? "finalization" : "ordinary",
  ].join("|");
}

function buildReasoningEntries(events) {
  const entries = [];
  for (const event of chronologicalEvents(events)) {
    const summary = event.summary || {};
    const kind = String(summary.reasoning_kind || "");
    const isStructuredJsonTransport =
      kind === "text_delta" && summary.finalization === true;

    if (isStreamDeltaEvent(event) && !isStructuredJsonTransport) {
      const text = streamText(event);
      if (!text) continue;
      const key = streamGroupKey(event);
      const previous = entries.at(-1);
      if (previous?.type === "stream" && previous.groupKey === key) {
        previous.text += text;
        previous.lastEvent = event;
        previous.deltaCount += 1;
      } else {
        entries.push({
          type: "stream",
          groupKey: key,
          event,
          lastEvent: event,
          text,
          deltaCount: 1,
        });
      }
      continue;
    }

    if (isStructuredJsonTransport) continue;
    entries.push({ type: "event", event });
  }
  return entries;
}

function StreamEntry({ entry }) {
  const event = entry.event;
  const summary = event.summary || {};
  return (
    <li className={`reasoning-stream-item reasoning-stream-${summary.stream_channel || "reasoning"}`}>
      <span>{String(entry.displaySequence).padStart(2, "0")}</span>
      <article>
        <header>
          <strong>{streamLabel(event)}</strong>
          <time>{formatChinaTime(entry.lastEvent.ts || entry.lastEvent.timestamp)}</time>
        </header>
        <small>
          {STAGE_LABELS[event.stage] || "研究流程"}
          {summary.model_round ? ` · 第 ${summary.model_round} 轮` : ""}
          {summary.reviewer_id ? ` · ${summary.reviewer_id}` : ""}
          {entry.deltaCount > 1 ? ` · ${entry.deltaCount} 个实时片段` : ""}
        </small>
        <pre>{entry.text}</pre>
      </article>
    </li>
  );
}

function MilestoneEntry({ entry }) {
  const event = entry.event;
  const details = eventDetails(event);
  return (
    <li>
      <span>{String(entry.displaySequence).padStart(2, "0")}</span>
      <article>
        <header>
          <strong>{localizedEventMessage(event)}</strong>
          <time>{formatChinaTime(event.ts || event.timestamp)}</time>
        </header>
        <small>
          {STAGE_LABELS[event.stage] || "研究流程"}
          {event.tool ? ` · ${TOOL_LABELS[event.tool] || event.tool}` : ""}
          {event.branch_id ? ` · 分支 ${event.branch_id}` : ""}
        </small>
        {details.length > 0 && (
          <ul>
            {details.map((detail, index) => (
              <li key={`${event.id}-detail-${index}`}>{detail}</li>
            ))}
          </ul>
        )}
        {event.summary?.reasoning_title && (
          <section className="public-derivation">
            <strong>{event.summary.reasoning_title}</strong>
            {(event.summary.reasoning_steps || []).length > 0 && (
              <ol>
                {event.summary.reasoning_steps.map((step, index) => (
                  <li key={`${event.id}-step-${index}`}>
                    <span>{index + 1}</span>
                    <p>{step}</p>
                  </li>
                ))}
              </ol>
            )}
            {event.summary.reasoning_conclusion && (
              <p className="public-derivation-conclusion">
                <b>阶段结论：</b>
                {event.summary.reasoning_conclusion}
              </p>
            )}
          </section>
        )}
      </article>
    </li>
  );
}

function ReasoningProcessBody({ run, onEntryCount }) {
  const entries = useMemo(
    () =>
      withContinuousDisplaySequence(
        buildReasoningEntries(run.trace_events || []),
      ),
    [run.trace_events],
  );
  const {
    hiddenCount,
    items: visibleEntries,
    loadMore,
    shownCount,
    totalCount,
  } = useProgressiveList(entries, {
    fromEnd: true,
    resetKey: run.id,
  });
  const lastEntry = entries.at(-1);
  const followKey = [
    lastEntry?.lastEvent?.id || lastEntry?.event?.id || "",
    lastEntry?.text?.length || 0,
    entries.length,
  ].join(":");
  const {
    containerRef,
    isFollowing,
    onScroll,
    resumeFollowing,
  } = useAutoFollow({
    followKey,
    resetKey: run.id,
    enabled: true,
  });

  useEffect(() => {
    onEntryCount(entries.length);
  }, [entries.length, onEntryCount]);

  return (
    <div
      className="reasoning-process-body"
      aria-live="polite"
      onScroll={onScroll}
      ref={containerRef}
    >
      {!isFollowing && (
        <button
          className="reasoning-follow-latest"
          type="button"
          onClick={() => resumeFollowing("smooth")}
        >
          回到最新
        </button>
      )}
      <p className="reasoning-safety-note">
        下方按收到顺序展示模型 API 返回的原始推理文本和可审计事件。实时推理尚未核验，
        可能存在错误或跑偏；只有独立核验通过后展示的最终答案才是本阶段结论。
      </p>
      {entries.length ? (
        <>
          <ProgressiveHistoryControl
            hiddenCount={hiddenCount}
            loadMore={loadMore}
            noun="推理记录"
            shownCount={shownCount}
            totalCount={totalCount}
          />
          <ol>
            {visibleEntries.map((entry) =>
              entry.type === "stream" ? (
                <StreamEntry
                  key={`stream-${entry.event.id}-${entry.lastEvent.id}`}
                  entry={entry}
                />
              ) : (
                <MilestoneEntry
                  key={`event-${entry.event.id}-${entry.event.ts || entry.event.timestamp}`}
                  entry={entry}
                />
              ),
            )}
          </ol>
        </>
      ) : (
        <p className="empty-evidence">研究开始后，这里会实时出现模型推理与验证步骤。</p>
      )}
    </div>
  );
}

export function ReasoningProcessPanel({ run }) {
  const completed = run.status === "completed";
  const [open, setOpen] = useState(!completed);
  const [loadedEntryCount, setLoadedEntryCount] = useState(null);
  const rawEventCount = run.trace_events?.length || 0;

  useEffect(() => {
    setOpen(!completed);
    setLoadedEntryCount(null);
  }, [run.id, completed]);

  return (
    <details
      className="reasoning-process"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <span>
          <BrainIcon size={21} />
          <span>
            <strong>模型深度思考与验证过程</strong>
            <small>
              {completed
                ? "最终答案和核验已生成，过程已自动折叠，可点击展开"
                : run.status === "failed"
                  ? "任务已停止，保留停止前收到的推理、验证与失败位置"
                  : "实时显示模型返回的 reasoning_content、阶段输出与独立核验"}
            </small>
          </span>
        </span>
        <em>
          {open && loadedEntryCount !== null
            ? `${loadedEntryCount} 段`
            : `${rawEventCount} 条记录${open ? "" : " · 展开后加载"}`}
        </em>
        <CaretDownIcon size={17} />
      </summary>
      {open && (
        <ReasoningProcessBody
          run={run}
          onEntryCount={setLoadedEntryCount}
        />
      )}
    </details>
  );
}
