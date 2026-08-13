import { projectTraceForDisplay } from "./runProjection.js";
import {
  proofGraphActionLabel,
  proofNodeStatusLabel,
} from "./proofPlanProjection.js";

const STAGE_LABELS = Object.freeze({
  queued: "任务排队",
  run: "研究流程",
  input: "输入识别",
  memory: "长期记忆",
  literature: "资料检索",
  reference_analysis: "参考论文分析",
  literature_synthesis: "跨论文综合",
  initial_solution: "原问题求解",
  initial_verification: "原答案核验",
  initial_correction: "原答案修正",
  question_generation: "新问题生成",
  question_refinement: "新问题精炼",
  question_scoring: "新问题评分",
  score_review: "评分审阅",
  guidance: "研究引导",
  route_exploration: "低成本路线探索",
  proof_planning: "DAG 证明规划",
  proof_node: "引理逐块证明",
  proof_node_verification: "引理逐块核验",
  proof_assembly: "冻结节点组装",
  proof: "研究问题证明",
  proof_research: "多分支证明",
  proof_verification: "证明核验",
  proof_repair: "证明修正",
  simplification: "问题降级",
  question_simplification: "问题降级",
  report: "报告生成",
  control: "运行控制",
  research: "研究流程",
});

const TOOL_LABELS = Object.freeze({
  structured_research_memory: "读取长期记忆",
  literature_retriever: "按需检索文献",
  reference_paper_analyzer: "分析参考论文",
  literature_synthesizer: "综合论文关系",
  correctness_verifier: "执行正确性核验",
  structured_solver: "求解并整理原问题",
  question_generator: "生成研究问题",
  question_refiner: "精炼研究问题",
  research_value_scorer: "评估研究价值",
  proof_route_explorer: "低成本比较证明路线",
  proof_graph_planner: "规划引理依赖图",
  proof_node_generator: "构造当前引理证明",
  proof_node_verifier: "局部核验当前引理",
  proof_assembler: "组装已冻结证明节点",
  proof_and_verification: "构造并核验证明",
  controlled_proof_agent: "执行多分支证明",
  proof_corrector: "修正证明",
  problem_simplifier: "降低问题难度",
  report_renderer: "整理研究报告",
  assess_problem_quality: "检查问题质量",
  verify_overall: "执行综合核验",
});

const STATUS_LABELS = Object.freeze({
  queued: "等待",
  running: "进行中",
  started: "进行中",
  pending: "等待",
  completed: "已完成",
  passed: "已通过",
  verified: "已通过",
  failed: "未通过",
  partial: "部分完成",
  verification_failed: "核验未通过",
  score_rejected: "评分未通过",
  paused: "已暂停",
  awaiting_review: "等待审阅",
});

const STAGE_SUBJECTS = Object.freeze({
  queued: "当前研究任务",
  run: "完整研究流程",
  input: "用户提交的原问题与材料",
  memory: "研究者偏好与历史方法",
  literature: "当前问题所需的文献证据",
  reference_analysis: "用户提供的参考论文",
  literature_synthesis: "参考论文之间的关系与研究缺口",
  initial_solution: "原问题",
  initial_verification: "原问题答案",
  initial_correction: "未通过核验的原问题答案",
  question_generation: "当前新问题草稿",
  question_refinement: "当前新问题草稿",
  question_scoring: "当前新问题的研究价值",
  score_review: "新问题评分、理由与修改指令",
  guidance: "研究者追加的要求",
  route_exploration: "当前研究问题的候选证明路线",
  proof_planning: "当前研究问题的引理依赖图",
  proof_node: "当前引理或证明块",
  proof_node_verification: "当前引理的前提、计算与逻辑",
  proof_assembly: "全部已冻结的证明节点",
  proof: "当前选中的研究问题",
  proof_research: "当前研究问题的证明分支",
  proof_verification: "当前证明及其关键步骤",
  proof_repair: "核验指出的错误步骤",
  simplification: "尚未解决的研究问题",
  question_simplification: "尚未解决的研究问题",
  report: "本次研究的答案、证据与问题链",
  control: "当前研究任务",
  research: "当前研究任务",
});

function asSummary(event) {
  return event?.summary && typeof event.summary === "object"
    ? event.summary
    : {};
}

export function activitySubject(event) {
  const summary = asSummary(event);
  const nodeId = summary.node_id || summary.proof_node_id;
  if (nodeId) {
    return `证明步骤 ${nodeId}${
      summary.node_title ? ` · ${summary.node_title}` : ""
    }`;
  }
  const branch = summary.branch_title || summary.branch_approach;
  const question = summary.question;
  if (question && branch) return `${question} · 分支：${branch}`;
  if (question) return String(question);
  if (branch) return `证明分支：${branch}`;
  return STAGE_SUBJECTS[event?.stage] || "当前研究对象";
}

export function activityAction(event) {
  const summary = asSummary(event);
  if (event?.event_type === "proof_graph") {
    return proofGraphActionLabel(summary.action);
  }
  if (summary.dimension_label) {
    return `核验维度：${summary.dimension_label}`;
  }
  if (summary.reviewer_id) {
    return `独立核验：${summary.reviewer_id}`;
  }
  if (event?.tool) {
    return TOOL_LABELS[event.tool] || "调用研究工具";
  }
  if (event?.event_type === "agent_stage") return "完成本阶段代理检查";
  if (event?.event_type === "proof_branch") return "保存独立证明分支";
  return STAGE_LABELS[event?.stage] || "更新研究进度";
}

export function activityStatus(event) {
  const summary = asSummary(event);
  if (summary.node_status) {
    return {
      key: String(summary.node_status),
      label: proofNodeStatusLabel(summary.node_status),
    };
  }
  if (summary.verification_passed === true || summary.passed === true) {
    return { key: "passed", label: "已通过" };
  }
  if (summary.verification_passed === false || summary.passed === false) {
    return { key: "failed", label: "未通过" };
  }
  const proofStatus = String(summary.proof_status || "");
  if (proofStatus) {
    return {
      key: proofStatus,
      label: STATUS_LABELS[proofStatus] || "已记录",
    };
  }
  const status = String(event?.status || "running");
  return {
    key: status,
    label: STATUS_LABELS[status] || "已记录",
  };
}

export function activityDetail(event) {
  const summary = asSummary(event);
  if (summary.action === "node_frozen" || summary.is_frozen === true) {
    return "该步骤已经通过独立核验，后续修复会保留这部分正确结果。";
  }
  if (summary.action === "node_invalidated") {
    return `依赖变化导致该步骤失效${
      summary.invalidation_reason ? `：${summary.invalidation_reason}` : "，将只重做受影响的后续部分。"
    }`;
  }
  if (summary.action === "node_repair_started") {
    return `正在定向修复 ${
      summary.node_id || summary.proof_node_id || "当前步骤"
    }，已验证的其他步骤保持不变。`;
  }
  if (summary.action === "branch_promoted") {
    return "主分支遇到阻碍，Andy 已激活备用分支继续研究。";
  }
  if (summary.cache_status) {
    const cacheLabels = {
      miss: "没有可复用的历史证明，本次从头证明并核验。",
      hit: "已找到相同证明步骤的历史记录，正在重新核验当前上下文。",
      hit_pending_recheck: "已命中历史证明，但尚未完成当前上下文复核。",
      hit_verified: "历史证明已经在当前上下文中重新核验通过。",
      revalidated: "历史证明已经在当前上下文中重新核验通过。",
    };
    if (cacheLabels[summary.cache_status]) {
      return cacheLabels[summary.cache_status];
    }
  }
  const errors = Array.isArray(summary.verification_errors)
    ? summary.verification_errors.filter(Boolean)
    : [];
  if (errors.length) return `核验发现：${errors.slice(0, 2).join("；")}`;
  if (summary.verification_conclusion) {
    return `核验结论：${summary.verification_conclusion}`;
  }
  if (summary.verification_rationale) {
    return `核验依据：${summary.verification_rationale}`;
  }
  if (summary.reasoning_conclusion) {
    return `阶段结论：${summary.reasoning_conclusion}`;
  }
  if (summary.accepted_count !== undefined) {
    return summary.accepted_count
      ? "当前新问题已通过评分门槛。"
      : "当前新问题尚未通过评分门槛。";
  }
  if (summary.branch_count !== undefined) {
    return `已规划 ${summary.branch_count} 条独立证明分支。`;
  }
  if (summary.executed_tool_calls !== undefined) {
    return `本阶段已执行 ${summary.executed_tool_calls} 次工具调用。`;
  }
  if (summary.source_count !== undefined) {
    return `当前已取得 ${summary.source_count} 项可追溯来源。`;
  }
  const stage = String(event?.stage || "");
  const fixedDetails = {
    initial_solution: "正在形成原问题的候选答案与推导。",
    initial_verification: "正在检查原答案的前提、计算和逻辑。",
    initial_correction: "正在依据核验意见修正原答案。",
    question_generation: "正在依据原题、文献和人工选题方向构建一个新问题草稿。",
    question_refinement: "正在排除简单改写并收紧问题陈述。",
    question_scoring: "正在检查重要性、原创性、可行性和连贯性。",
    route_exploration: "正在低成本比较证明路线，并评估可行性与风险。",
    proof_planning: "正在把选中路线转换为引理依赖图。",
    proof_node: "正在只使用已冻结依赖构造当前证明块。",
    proof_node_verification: "正在局部核验当前证明块的前提、计算与逻辑。",
    proof_assembly: "正在只使用已冻结节点组装完整证明。",
    proof: "正在构造当前研究问题的证明。",
    proof_research: "正在比较不同证明路径并保存有效部分。",
    proof_verification: "正在逐项核验当前证明的正确性。",
    proof_repair: "正在只修正核验未通过的证明步骤。",
    report: "正在汇总最终答案、未完成原因和证据来源。",
  };
  return fixedDetails[stage] || "该步骤已写入可追溯研究记录。";
}

export function projectActivitySummaries(
  events,
  { newestFirst = false } = {},
) {
  const projected = projectTraceForDisplay(events, {
    includeStreams: false,
    newestFirst: false,
  }).map((event) => {
    const status = activityStatus(event);
    return {
      displaySequence: event.displaySequence,
      event,
      stageLabel: STAGE_LABELS[event.stage] || "研究流程",
      action: activityAction(event),
      subject: activitySubject(event),
      detail: activityDetail(event),
      statusKey: status.key,
      statusLabel: status.label,
      timestamp: event.ts || event.timestamp || "",
    };
  });
  return newestFirst ? projected.reverse() : projected;
}
