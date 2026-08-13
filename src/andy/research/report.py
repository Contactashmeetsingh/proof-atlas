"""Markdown rendering for Andy research reports."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Tuple

from andy.research.models import (
    ProofAttempt,
    ProofNode,
    ProofNodeRevision,
    ProofPlan,
    QuestionScore,
    ResearchQuestionOutcome,
    ResearchRun,
    ScoreRevision,
)


CONCISE_REPORT_CONTRACT_VERSION = "v3-reader-facing-complete-proofs"


def _lines(items: Iterable[str], empty: str = "无") -> str:
    values = [str(item).strip() for item in items if str(item).strip()]
    return "\n".join("- %s" % value for value in values) if values else empty


def _localize_legacy_proof_graph_message(value: object) -> str:
    """Render validation messages saved by pre-Chinese proof-graph runs."""

    text = str(value or "").strip()
    patterns = (
        (
            r"^proof plan has (\d+) nodes?; hard maximum is (\d+)$",
            "证明计划包含 %s 个节点，超过 %s 个节点的硬上限",
        ),
        (
            r"^proof plan has (\d+) node; recommended minimum is (\d+)$",
            "证明计划仅包含 %s 个节点，建议至少 %s 个节点",
        ),
        (
            r"^proof plan has (\d+) nodes; recommended maximum is (\d+)$",
            "证明计划包含 %s 个节点，建议最多 %s 个节点",
        ),
    )
    for pattern, template in patterns:
        match = re.match(pattern, text)
        if match:
            return template % match.groups()
    return text


def _localized_proof_graph_messages(value: object) -> List[str]:
    return [
        _localize_legacy_proof_graph_message(item)
        for item in _report_string_list(value)
    ]


def _verification_summary(payload: dict) -> str:
    if not payload:
        return "未执行"
    verdict = str(payload.get("overall_verdict") or payload.get("verdict") or "unknown")
    status = "通过" if payload.get("passed") else "未通过"
    summary = str(payload.get("summary") or "").strip()
    handoff_count = len(list(payload.get("verification_handoffs") or []))
    handoff_note = (
        "；Claude 额度耗尽后由 DeepSeek V4 Pro 续评 %d 次，中断前意见已保留"
        % handoff_count
        if handoff_count
        else ""
    )
    return "%s（%s）%s%s" % (
        status,
        verdict,
        "：" + summary if summary else "",
        handoff_note,
    )


def _score_table(scores: List[QuestionScore]) -> str:
    rows = [
        "| 新问题草稿 | 目标难度 / 评分契约 | 重要性 | 原创性 | 可行性 | 连贯性 | 文献依据 | 总分 | 结果 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for item in scores:
        literature_score = (
            "%.1f" % item.literature_grounding
            if item.score_contract_version == "v2-literature"
            else "—"
        )
        rows.append(
            "| %s | %s / `%s` | %.1f | %.1f | %.1f | %.1f | %s | %.2f | %s |"
            % (
                item.question.replace("|", "\\|"),
                {"simple": "简单", "standard": "标准", "research": "研究级"}.get(
                    item.target_question_difficulty,
                    item.target_question_difficulty or "未记录",
                ),
                item.score_contract_version,
                item.importance,
                item.originality,
                item.feasibility,
                item.coherence,
                literature_score,
                item.total,
                (
                    "通过，进入证明"
                    if item.selected
                    else ("通过，保留为历史评分" if item.passed else "未通过")
                ),
            )
        )
    return "\n".join(rows)


def _literature_link_lines(item: QuestionScore) -> str:
    if not item.literature_links:
        return "无可核验的具体文献链接。"
    blocks: List[str] = []
    for link in item.literature_links:
        blocks.append(
            "\n".join(
                [
                    "- `%s` %s（%s）"
                    % (
                        str(link.get("source_id") or "unknown"),
                        str(link.get("source_title") or "未命名来源"),
                        str(link.get("relation_type") or "未分类关系"),
                    ),
                    "  - 论文依据：%s"
                    % str(link.get("basis") or "未记录具体依据"),
                    "  - Andy 的实质修改：%s"
                    % str(link.get("modification") or "未记录具体修改"),
                    "  - 限制：%s"
                    % str(link.get("caveat") or "未记录额外限制"),
                ]
            )
        )
    return "\n".join(blocks)


def _score_details(scores: List[QuestionScore]) -> str:
    sections: List[str] = []
    for item in scores:
        gate_result = _lines(item.gate_failures, "通过全部门禁。")
        refinements = _lines(
            item.modification_instructions or item.required_refinements,
            "无需额外修订。",
        )
        methods = _lines(item.feasible_methods, "未提出具体方法。")
        difficulty_label = {
            "simple": "简单",
            "standard": "标准",
            "research": "研究级",
        }.get(
            item.target_question_difficulty,
            item.target_question_difficulty or "未记录",
        )
        evaluator_line = (
            "- 评分模型：`%s`（%s）"
            % (
                item.evaluation_model or "旧记录未保存模型名",
                item.evaluation_provider or "未记录提供器",
            )
        )
        if item.evaluation_fallback_used:
            evaluator_line += (
                "\n- 评估续接：主评估额度耗尽后，由 `%s`（%s）在保留中断前意见的基础上继续。"
                % (
                    item.evaluation_fallback_model or "未记录模型名",
                    item.evaluation_fallback_provider or "未记录提供器",
                )
            )
        partial_opinion = (
            "\n\n<details><summary>主评估器中断前已保存的意见</summary>\n\n%s\n\n</details>"
            % item.evaluation_partial_opinion
            if item.evaluation_partial_opinion
            else ""
        )
        sections.append(
            f"""
#### {item.question}

- 草稿定位：{"正式研究问题" if item.selected else "评估或返修历史版本"}
- 目标难度：{difficulty_label}
- 本次评分门槛：加权总分≥{item.score_threshold:.1f}/10，每个启用维度≥{item.min_dimension_score:.1f}/10
- 单一核心目标检查：{"通过" if item.has_single_research_objective else "未通过，题面包含多个并列小问"}
- 与输入的关系：{item.relation_to_input or "未记录"}
- 研究动机：{item.motivation or "未记录"}
- 新颖性主张：{item.novelty_claim or "未记录"}
- 评分契约：`{item.score_contract_version}`
{evaluator_line}
- 重要性 {item.importance:.1f}/10：{item.importance_reason or "未提供逐项理由"}
- 原创性 {item.originality:.1f}/10：{item.originality_reason or "未提供逐项理由"}
- 可行性 {item.feasibility:.1f}/10：{item.feasibility_reason or "未提供逐项理由"}
- 结构连贯性 {item.coherence:.1f}/10：{item.coherence_reason or "未提供逐项理由"}
{("- 文献依据充分度 %.1f/10：%s" % (item.literature_grounding, item.literature_grounding_reason or "未提供逐项理由")) if item.score_contract_version == "v2-literature" else "- 文献依据充分度：本候选使用不含参考语料的 v1 契约，不计入总分。"}
- 最近的已有工作：{item.closest_prior_work or "未记录"}
- 是否具有具体文献依据：{"是" if item.has_specific_literature_basis else "否"}
- 综合评分理由：{item.rationale or "未提供"}
- 评分器核对到的文献证据：
{_lines(item.literature_evidence, "未记录。")}
- 新问题与论文的逐条联系：
{_literature_link_lines(item)}
- 文献覆盖与新颖性限制：
{_lines(item.literature_caveats, "未记录额外限制。")}
- 可行方法：
{methods}
- 门禁结论：
{gate_result}
- 评估器的具体修改指令：
{refinements}
{partial_opinion}
""".strip()
        )
    return "\n\n".join(sections) if sections else "没有生成新问题草稿。"


def _score_revision_details(revisions: List[ScoreRevision]) -> str:
    sections: List[str] = []
    for revision in revisions:
        score_lines: List[str] = []
        for score in revision.updated_scores:
            score_lines.append(
                "\n".join(
                    [
                        "#### %s" % (str(score.get("question") or "未命名候选")),
                        "",
                        "- 重要性 %.1f/10：%s"
                        % (
                            float(score.get("importance", 0.0) or 0.0),
                            str(score.get("importance_reason") or "未提供逐项理由"),
                        ),
                        "- 原创性 %.1f/10：%s"
                        % (
                            float(score.get("originality", 0.0) or 0.0),
                            str(score.get("originality_reason") or "未提供逐项理由"),
                        ),
                        "- 可行性 %.1f/10：%s"
                        % (
                            float(score.get("feasibility", 0.0) or 0.0),
                            str(score.get("feasibility_reason") or "未提供逐项理由"),
                        ),
                        "- 结构连贯性 %.1f/10：%s"
                        % (
                            float(score.get("coherence", 0.0) or 0.0),
                            str(score.get("coherence_reason") or "未提供逐项理由"),
                        ),
                        *(
                            [
                                "- 文献依据充分度 %.1f/10：%s"
                                % (
                                    float(
                                        score.get("literature_grounding", 0.0)
                                        or 0.0
                                    ),
                                    str(
                                        score.get("literature_grounding_reason")
                                        or "未提供逐项理由"
                                    ),
                                ),
                                "- 具体文献依据：%s"
                                % (
                                    "是"
                                    if score.get("has_specific_literature_basis")
                                    else "否"
                                ),
                            ]
                            if score.get("score_contract_version")
                            == "v2-literature"
                            else []
                        ),
                        "- 加权总分：%.2f/10"
                        % float(score.get("total", 0.0) or 0.0),
                        "- 当前门禁：%s"
                        % ("通过" if score.get("passed") else "未通过"),
                    ]
                )
            )
        sections.append(
            f"""
### {revision.revision_id}

- 时间：{revision.created_at}
- 研究者评分反馈：{revision.feedback or "未提供额外反馈"}
- 重评分候选：{", ".join(revision.candidate_ids) or "全部候选"}
- 本轮正式问题草稿：{revision.recommended_candidate_id or "当前草稿未通过门禁"}
- 评分偏好已写入长期记忆：{"是" if revision.preference_saved else "否"}

{chr(10).join(score_lines)}
""".strip()
        )
    return "\n\n".join(sections) if sections else "本次运行没有追加重评分。"


def _trace_tool_count(value: object) -> int:
    if isinstance(value, dict):
        count = len(
            [
                item
                for item in list(value.get("tool_events") or [])
                if isinstance(item, dict)
            ]
        )
        return count + sum(
            _trace_tool_count(item)
            for key, item in value.items()
            if key != "tool_events"
        )
    if isinstance(value, list):
        return sum(_trace_tool_count(item) for item in value)
    return 0


def _agent_trace_summary(run: ResearchRun) -> str:
    if not run.agent_traces:
        return "本次运行未启用受控研究阶段代理。"
    lines: List[str] = []
    for index, trace in enumerate(run.agent_traces, start=1):
        stage = str(trace.get("stage") or "unknown")
        stop_reason = str(trace.get("stop_reason") or "completed")
        branch_count = int(trace.get("branch_count", 0) or 0)
        branch_note = "；分支数 %d" % branch_count if branch_count else ""
        lines.append(
            "- %d. 阶段 `%s`：停止原因 `%s`；工具调用 %d 次%s"
            % (
                index,
                stage,
                stop_reason,
                _trace_tool_count(trace),
                branch_note,
            )
        )
    return "\n".join(lines)


def _attempt_source_lines(item: ProofAttempt) -> str:
    if not item.source_refs:
        return "无"
    lines: List[str] = []
    for ref in item.source_refs:
        title = str(ref.get("title") or ref.get("url") or "未命名证据")
        url = str(ref.get("url") or "")
        tool = str(ref.get("tool") or ref.get("source") or "")
        label = "[%s](%s)" % (title, url) if url else title
        lines.append("- %s%s" % (label, "（%s）" % tool if tool else ""))
    return "\n".join(lines)


def _reference_corpus_section(run: ResearchRun) -> str:
    if not run.reference_papers:
        return "本次运行没有上传独立的参考论文语料，新问题草稿使用 `v1` 评分契约。"

    paper_blocks: List[str] = []
    titles: dict[str, str] = {}
    for paper in run.reference_papers:
        titles[paper.source_id] = paper.title or paper.source_name
        paper_blocks.append(
            f"""
### `{paper.source_id}` {paper.title or paper.source_name}

- 上传文件：{paper.source_name}
- 文件大小：{paper.size_bytes / (1024 * 1024):.2f} MiB
- 可分析字符：{paper.character_count}
- 与主问题的关系：{paper.relation_to_main or "未建立具体数学关系"}

摘要：

{paper.summary or "未形成摘要。"}

主要结果：

{_lines(paper.main_results, "未识别出可确认的主要结果。")}

方法：

{_lines(paper.methods, "未识别出具体方法。")}

关键假设：

{_lines(paper.assumptions, "未记录。")}

局限：

{_lines(paper.limitations, "未记录。")}

开放方向：

{_lines(paper.open_directions, "未记录。")}
""".strip()
        )

    related_blocks: List[str] = []
    for item in run.literature_synthesis.related_literature:
        source_id = str(item.get("source_id") or "unknown")
        title = str(item.get("title") or "未命名检索资料")
        titles[source_id] = title
        url = str(item.get("url") or "")
        label = "[%s](%s)" % (title, url) if url else title
        related_blocks.append(
            "\n".join(
                [
                    "- `%s` %s" % (source_id, label),
                    "  - 与用户语料的联系：%s"
                    % str(item.get("relation_to_corpus") or "未记录"),
                    "  - 关键差异：%s"
                    % str(item.get("difference") or "未记录"),
                    "  - 摘要：%s" % str(item.get("summary") or "未记录"),
                    "  - 限制：%s" % str(item.get("caveat") or "未记录"),
                ]
            )
        )

    relation_lines: List[str] = []
    for relation in run.literature_synthesis.relations:
        relation_lines.append(
            "- `%s` %s → `%s` %s（%s）：%s；证据：%s"
            % (
                relation.from_source_id,
                titles.get(relation.from_source_id, "未知来源"),
                relation.to_source_id,
                titles.get(relation.to_source_id, "未知来源"),
                relation.relation_type,
                relation.explanation,
                "；".join(relation.evidence) or "未单列",
            )
        )

    return f"""
本次共分析 {len(run.reference_papers)} 篇用户参考论文。它们只用于文献比较、新问题生成与评分，不参与原题答案核验。

{chr(10).join(paper_blocks)}

### 跨文献综合

总览：

{run.literature_synthesis.overview or "未形成跨文献总览。"}

共同主题：

{_lines(run.literature_synthesis.common_themes)}

实质差异：

{_lines(run.literature_synthesis.differences)}

互补联系：

{_lines(run.literature_synthesis.complementary_connections)}

研究缺口：

{_lines(run.literature_synthesis.research_gaps)}

可发展方向：

{_lines(run.literature_synthesis.candidate_directions)}

来源间关系：

{chr(10).join(relation_lines) if relation_lines else "没有形成可核验的来源间关系。"}

### Andy 按需检索到的相近文献

{chr(10).join(related_blocks) if related_blocks else "本阶段没有使用或记录外部相近文献。"}
""".strip()


def _attempt_section(item: ProofAttempt) -> str:
    return f"""
##### {item.attempt_id}

- 状态：{item.status}
- 是否选为本问题最终分支：{"是" if item.selected else "否"}
- 分支编号：`{item.branch_id or "legacy-single-branch"}`
- 分支标题：{item.branch_title or "单路径证明尝试"}
- 分支方法设计：{item.branch_approach or "未单独记录"}
- 分支选择理由：{item.branch_rationale or "未单独记录"}
- 核验：{_verification_summary(item.verification)}
- 方法：{", ".join(item.methods) if item.methods else "未记录"}
- 关键引理：{", ".join(item.key_lemmas) if item.key_lemmas else "未记录"}
- 该分支工具调用：{_trace_tool_count(item.agent_trace)} 次

该分支引用的证据：

{_attempt_source_lines(item)}

证明或最好进展：

{item.proof or "没有形成可核验的证明文本。"}

失败原因：

{_lines(item.failure_reasons, "无；本次尝试已通过。")}
""".strip()


def _outcome_section(item: ResearchQuestionOutcome) -> str:
    attempts = "\n\n".join(_attempt_section(attempt) for attempt in item.attempts)
    parent_label = "`%s`" % item.parent_id if item.parent_id else "用户原问题"
    return f"""
### {item.level + 1}. {item.question}

- 问题编号：`{item.question_id}`
- 父问题：{parent_label}
- 与上一级问题的关系：{item.relationship_to_previous or "原始研究问题"}
- 本次简化理由：{item.simplification_reason or "非简化问题"}
- 状态：{item.status}
- 最终采用的证明分支：`{item.selected_branch_id or "legacy-single-branch"}`
- 研究价值评分：{item.score.total:.2f}/10
- 评分契约：`{item.score.score_contract_version}`
- 正确性核验：{_verification_summary(item.verification)}

#### 本问题与论文的联系

{_literature_link_lines(item.score)}

#### 最终答案

{item.final_answer or "没有得到完整答案。"}

#### 证明或有效进展

{item.proof or "没有形成可核验的完整证明。"}

#### 使用方法

{_lines(item.methods)}

#### 未做出的原因

{_lines(item.failure_reasons, "该问题已解决。")}

#### 核心难点

{_lines(item.difficulties, "未记录额外难点。")}

#### 证明尝试记录

{attempts or "该问题未通过评分门禁，因此没有开始证明。"}
""".strip()


def _report_mapping(value: object) -> Dict[str, object]:
    """Return a shallow mapping for dataclasses and legacy dictionaries."""
    if isinstance(value, dict):
        return value
    return dict(getattr(value, "__dict__", {}) or {})


def _report_string_list(value: object) -> List[str]:
    return [
        str(item).strip()
        for item in list(value or [])
        if str(item).strip()
    ]


def _proof_plan_topology(plan: object) -> Tuple[List[str], bool]:
    """Return a stable topological order without making report rendering fail."""
    source = _report_mapping(plan)
    nodes = [
        _report_mapping(item)
        for item in list(source.get("nodes") or [])
        if _report_mapping(item)
    ]
    node_ids = [
        str(node.get("node_id") or "").strip()
        for node in nodes
        if str(node.get("node_id") or "").strip()
    ]
    node_set = set(node_ids)
    dependencies = {
        str(node.get("node_id") or "").strip(): _report_string_list(
            node.get("depends_on")
        )
        for node in nodes
        if str(node.get("node_id") or "").strip()
    }
    valid = len(node_ids) == len(node_set) and all(
        dependency in node_set
        for node_dependencies in dependencies.values()
        for dependency in node_dependencies
    )
    remaining = list(node_ids)
    completed = set()
    order: List[str] = []
    while remaining:
        ready = [
            node_id
            for node_id in remaining
            if all(
                dependency in completed or dependency not in node_set
                for dependency in dependencies.get(node_id, [])
            )
        ]
        if not ready:
            valid = False
            order.extend(remaining)
            break
        for node_id in ready:
            order.append(node_id)
            completed.add(node_id)
            remaining.remove(node_id)
    return order, valid


def _is_valid_recorded_topology(plan: object, order: List[str]) -> bool:
    """Validate a persisted order by dependency semantics.

    A DAG can have multiple valid topological orders.  Branches may also
    intentionally reference the same globally defined node, so repeated
    branch references are not duplicate node definitions.
    """
    source = _report_mapping(plan)
    nodes = [
        _report_mapping(item)
        for item in list(source.get("nodes") or [])
        if _report_mapping(item)
    ]
    node_ids = [
        str(node.get("node_id") or "").strip()
        for node in nodes
        if str(node.get("node_id") or "").strip()
    ]
    if (
        len(node_ids) != len(nodes)
        or len(node_ids) != len(set(node_ids))
        or len(order) != len(node_ids)
        or len(order) != len(set(order))
        or set(order) != set(node_ids)
    ):
        return False

    position = {node_id: index for index, node_id in enumerate(order)}
    for node in nodes:
        node_id = str(node.get("node_id") or "").strip()
        dependencies = _report_string_list(node.get("depends_on"))
        if len(dependencies) != len(set(dependencies)):
            return False
        if any(
            dependency not in position
            or position[dependency] >= position[node_id]
            for dependency in dependencies
        ):
            return False
    return True


def _latest_node_revision(node: object) -> Dict[str, object]:
    source = _report_mapping(node)
    revisions = [
        _report_mapping(item)
        for item in list(source.get("revisions") or [])
        if _report_mapping(item)
    ]
    current_revision_id = str(source.get("current_revision_id") or "")
    for revision in revisions:
        if (
            current_revision_id
            and str(revision.get("revision_id") or "") == current_revision_id
        ):
            return revision
    if not revisions:
        return {}
    return max(
        revisions,
        key=lambda item: (
            int(item.get("revision_index", 0) or 0),
            str(item.get("created_at") or ""),
        ),
    )


def _certificate_cache_source(
    certificate: object,
    *records: object,
) -> str:
    for source in [
        *[_report_mapping(item) for item in records],
        _report_mapping(certificate),
    ]:
        cache = _report_mapping(source.get("cache"))
        nested_source = str(
            cache.get("source")
            or cache.get("cache_source")
            or cache.get("origin")
            or ""
        ).strip()
        if nested_source:
            return nested_source
        cache_status = str(cache.get("status") or "").strip().casefold()
        if cache_status in {"hit", "hit_verified"}:
            return "RunExecutionCache（精确输入命中）"
        if cache_status == "stored":
            return "本轮核验后写入 RunExecutionCache"
        if cache_status == "not_cacheable":
            return "本轮结果不满足缓存条件"
        if cache.get("hit") is True:
            return "RunExecutionCache（精确输入命中）"
        cache_source = str(
            source.get("cache_source")
            or source.get("cache_origin")
            or ""
        ).strip()
        if cache_source:
            return cache_source
        if source.get("cache_hit") is True:
            return "RunExecutionCache（精确输入命中）"
    verifier = str(
        _report_mapping(certificate).get("verifier") or ""
    ).strip()
    if "cache" in verifier.casefold():
        return verifier
    return "未标记为缓存复用"


def _legacy_fallback_summary(value: object, *, no_nodes: bool) -> Tuple[bool, str]:
    """Describe the explicit fallback checkpoint and tolerate legacy booleans."""
    source = _report_mapping(value)
    if source:
        activated = source.get("activated") is True
        details = [
            "- 是否启动：%s" % ("是" if activated else "否"),
            "- 原因：`%s`" % str(source.get("reason") or "未记录"),
            "- 状态：`%s`" % str(source.get("status") or "未记录"),
            "- 选定分支：`%s`"
            % str(source.get("selected_branch_id") or "未记录"),
            "- 启动时间：%s" % str(source.get("activated_at") or "未记录"),
            "- 完成时间：%s" % str(source.get("completed_at") or "未记录"),
        ]
        if isinstance(source.get("completed"), bool):
            details.append(
                "- 是否完成：%s"
                % ("是" if source.get("completed") is True else "否")
            )
        return activated or no_nodes, "\n".join(details)
    if isinstance(value, bool):
        return value or no_nodes, (
            "- 旧记录仅保存布尔标记；没有独立的回退原因与时间。"
        )
    return no_nodes, (
        "- 未启动旧证明链回退。"
        if not no_nodes
        else "- 没有节点级计划，按旧运行记录解释。"
    )


def _proof_certificate_section(certificate: object) -> str:
    source = _report_mapping(certificate)
    if not source:
        return "未生成核验证书。"
    passed = source.get("passed") is True
    verdict = str(
        source.get("verdict")
        or source.get("overall_verdict")
        or "unknown"
    )
    status = str(source.get("status") or "completed")
    certificate_id = str(source.get("certificate_id") or "未记录")
    dimensions = _report_mapping(source.get("dimensions"))
    if not dimensions:
        for key, label in (
            ("assumption_result", "前提"),
            ("computation_result", "计算"),
            ("logic_result", "逻辑"),
        ):
            dimension = _report_mapping(source.get(key))
            if dimension:
                dimensions[label] = dimension
    dimension_lines = []
    for name, raw_dimension in dimensions.items():
        dimension = _report_mapping(raw_dimension)
        dimension_lines.append(
            "- %s：%s（%s）"
            % (
                str(name),
                "通过" if dimension.get("passed") else "未通过",
                str(
                    dimension.get("verdict")
                    or dimension.get("overall_verdict")
                    or dimension.get("status")
                    or "unknown"
                ),
            )
        )
        summary = str(dimension.get("summary") or "").strip()
        if summary:
            dimension_lines.append("  - 摘要：%s" % summary)
        dimension_errors = _report_string_list(dimension.get("errors"))
        dimension_lines.append(
            "  - 错误：%s"
            % ("；".join(dimension_errors) if dimension_errors else "无")
        )
        dimension_repairs = _report_string_list(
            dimension.get("repair_targets")
        )
        dimension_lines.append(
            "  - 返修目标：%s"
            % ("；".join(dimension_repairs) if dimension_repairs else "无")
        )
    errors = _report_string_list(source.get("errors"))
    repair_targets = _report_string_list(source.get("repair_targets"))
    dependency_hashes = _report_mapping(source.get("dependency_hashes"))
    dependency_summary = "；".join(
        "%s=`%s`" % (str(node_id), str(value))
        for node_id, value in dependency_hashes.items()
    )
    return "\n".join(
        [
            "- 证书编号：`%s`" % certificate_id,
            "- 核验目标：`%s`（`%s`）"
            % (
                str(source.get("target_id") or "未记录"),
                str(source.get("target_type") or "未记录"),
            ),
            "- 状态：`%s`" % status,
            "- 是否通过：%s" % ("是" if passed else "否"),
            "- 结论：`%s`" % verdict,
            "- 核验范围：`%s`" % str(source.get("scope") or "未记录"),
            "- 核验器：%s" % str(source.get("verifier") or "未记录"),
            "- 核验时间：%s" % str(source.get("verified_at") or "未记录"),
            "- 接口哈希：`%s`"
            % str(source.get("interface_hash") or "未记录"),
            "- 证明哈希：`%s`"
            % str(source.get("proof_hash") or "未记录"),
            "- 上下文哈希：`%s`"
            % str(source.get("context_hash") or "未记录"),
            "- 问题/命题版本：`%s`"
            % str(source.get("problem_version") or "未记录"),
            "- 来源清单哈希：`%s`"
            % str(source.get("source_manifest_hash") or "未记录"),
            "- 研究要求哈希：`%s`"
            % str(source.get("research_instructions_hash") or "未记录"),
            "- 实时引导版本：`%s`"
            % str(source.get("live_guidance_version", 0)),
            "- 依赖哈希：%s" % (dependency_summary or "无"),
            "- 缓存来源：%s" % _certificate_cache_source(source),
            "- 核验模型：`%s`"
            % str(source.get("verifier_model") or "未记录"),
            "- 推理强度：`%s`"
            % str(source.get("reasoning_effort") or "未记录"),
            "- 提示词版本：`%s`"
            % str(source.get("prompt_version") or "未记录"),
            "- 证书 Schema：`%s`"
            % str(source.get("schema_version") or "未记录"),
            "- 维度结论：",
            *(
                dimension_lines
                if dimension_lines
                else ["- 未单独保存维度级结论。"]
            ),
            "- 错误：",
            *(
                ["- %s" % item for item in errors]
                if errors
                else ["- 无。"]
            ),
            "- 返修目标：",
            *(
                ["- %s" % item for item in repair_targets]
                if repair_targets
                else ["- 无。"]
            ),
        ]
    )


def _proof_node_report(node: object) -> str:
    source = _report_mapping(node)
    node_id = str(source.get("node_id") or "unnamed-node")
    revision = _latest_node_revision(source)
    certificate = _report_mapping(
        revision.get("verification_certificate")
        or revision.get("certificate")
    )
    invalidated_by = list(
        dict.fromkeys(
            _report_string_list(source.get("invalidated_by"))
            + _report_string_list(revision.get("invalidated_by"))
        )
    )
    revision_status = str(revision.get("status") or "未执行")
    node_status = str(source.get("status") or "planned")
    explicit_frozen = source.get("is_frozen")
    frozen = (
        explicit_frozen
        if isinstance(explicit_frozen, bool)
        else bool(
            certificate.get("passed") is True
            and str(certificate.get("status") or "") != "invalidated"
            and revision_status in {"verified", "proved"}
            and node_status in {"locally_verified", "assembled"}
            and not invalidated_by
        )
    )
    invalidation_chain = (
        " → ".join([*invalidated_by, node_id])
        if invalidated_by
        else "无；当前修订仍有效。"
    )
    latest_proof = str(revision.get("proof") or "").strip()
    revisions = [
        _report_mapping(item)
        for item in list(source.get("revisions") or [])
        if _report_mapping(item)
    ]
    current_revision_id = str(
        source.get("current_revision_id")
        or revision.get("revision_id")
        or ""
    )
    revision_blocks: List[str] = []
    for item in revisions:
        item_id = str(item.get("revision_id") or "未命名修订")
        item_certificate = _report_mapping(
            item.get("verification_certificate")
            or item.get("certificate")
        )
        item_feedback = str(item.get("feedback") or "").strip()
        item_invalidated = _report_string_list(
            item.get("invalidated_by")
        )
        item_proof = str(item.get("proof") or "").strip()
        revision_blocks.append(
            f"""
###### 修订 `{item_id}`{"（当前）" if item_id == current_revision_id else ""}

- 修订序号：`{item.get("revision_index", "未记录")}`
- 修订状态：`{item.get("status") or "未记录"}`
- 创建时间：{item.get("created_at") or "未记录"}
- 定向修复反馈：{item_feedback or "无。"}
- 失效原因：{"；".join(item_invalidated) or "无。"}
- 缓存来源：{_certificate_cache_source(item_certificate, item, source)}

该修订的证明或进展：

{item_proof or "未保存证明文本。"}

该修订的核验证书：

{_proof_certificate_section(item_certificate)}
""".strip()
        )
    revision_history = (
        "\n\n".join(revision_blocks)
        if revision_blocks
        else "该节点尚无修订历史。"
    )
    return f"""
##### 节点 `{node_id}`：{source.get("statement") or "未记录节点陈述"}

- 节点类型：`{source.get("node_type") or "lemma"}`
- 节点状态：`{node_status}`
- 节点更新时间：{source.get("updated_at") or "未记录"}
- 依赖节点：{", ".join(_report_string_list(source.get("depends_on"))) or "无"}
- 计划方法：{source.get("method") or "未记录"}
- 验收标准：{", ".join(_report_string_list(source.get("acceptance_criteria"))) or "未记录"}
- 最新修订：`{revision.get("revision_id") or "尚无修订"}`（状态 `{revision_status}`）
- 当前修订是否冻结：{"是" if frozen else "否"}
- 失效链：{invalidation_chain}
- 缓存来源：{_certificate_cache_source(certificate, revision, source)}

最新修订的证明或进展：

{latest_proof or "尚未形成节点级证明文本。"}

节点核验证书：

{_proof_certificate_section(certificate)}

全部节点修订历史：

{revision_history}
""".strip()


def _matching_final_certificate(run: ResearchRun, plan: object) -> Dict[str, object]:
    source = _report_mapping(plan)
    for key in (
        "final_certificate",
        "assembly_certificate",
        "verification_certificate",
    ):
        certificate = _report_mapping(source.get(key))
        if certificate:
            return certificate
    question_id = str(source.get("question_id") or "")
    question_text = str(source.get("question") or "")
    for outcome in list(getattr(run, "research_questions", []) or []):
        if (
            question_id
            and str(getattr(outcome, "question_id", "") or "") == question_id
        ) or (
            question_text
            and str(getattr(outcome, "question", "") or "") == question_text
        ):
            return _report_mapping(getattr(outcome, "verification", {}))
    return {}


def _proof_plan_report(run: ResearchRun) -> str:
    """Render DAG checkpoints while remaining compatible with legacy runs."""
    plans = list(getattr(run, "proof_plans", []) or [])
    graph_schema = str(
        getattr(run, "proof_graph_schema_version", "") or "未记录"
    )
    if not plans:
        legacy_certificates = [
            _report_mapping(getattr(item, "verification", {}))
            for item in list(getattr(run, "research_questions", []) or [])
            if _report_mapping(getattr(item, "verification", {}))
        ]
        final_certificate = (
            _proof_certificate_section(legacy_certificates[-1])
            if legacy_certificates
            else "旧 Run 未保存独立最终证书。"
        )
        return f"""
- 证明图 Schema：`{graph_schema}`
- `legacy_fallback`：是
- 说明：该记录没有 `proof_plans`。Andy 保留原有单路径/多分支结果，不把旧记录误报为经过节点级冻结与局部核验。

#### 最终证书

{final_certificate}
""".strip()

    plan_blocks: List[str] = []
    for index, raw_plan in enumerate(plans, start=1):
        plan = _report_mapping(raw_plan)
        nodes = [
            _report_mapping(item)
            for item in list(plan.get("nodes") or [])
            if _report_mapping(item)
        ]
        branches = [
            _report_mapping(item)
            for item in list(plan.get("branches") or [])
            if _report_mapping(item)
        ]
        selected_branch_id = str(plan.get("selected_branch_id") or "")
        if not selected_branch_id:
            selected_branch_id = next(
                (
                    str(branch.get("branch_id") or "")
                    for branch in branches
                    if branch.get("selected")
                ),
                str(branches[0].get("branch_id") or "") if branches else "",
            )
        computed_topology, valid_topology = _proof_plan_topology(plan)
        stored_topology = _report_string_list(
            plan.get("topological_order")
        )
        topology = stored_topology or computed_topology
        if stored_topology:
            valid_topology = (
                valid_topology
                and _is_valid_recorded_topology(plan, stored_topology)
            )
        outline = [
            "`%s`（%s）：%s；依赖 %s"
            % (
                str(node.get("node_id") or "unnamed-node"),
                str(node.get("node_type") or "lemma"),
                str(node.get("statement") or "未记录节点陈述"),
                "、".join(_report_string_list(node.get("depends_on")))
                or "无",
            )
            for node in nodes
        ]
        branch_lines = []
        backup_lines = []
        for branch in branches:
            branch_id = str(branch.get("branch_id") or "unnamed-branch")
            selected = bool(
                branch.get("selected") or branch_id == selected_branch_id
            )
            raw_role = str(branch.get("role") or "").strip()
            role = {
                "main": "主分支",
                "backup": "备用分支",
            }.get(raw_role.casefold(), raw_role) or (
                "主分支" if selected else "备用分支"
            )
            source_route_id = str(
                branch.get("source_route_id") or ""
            ).strip()
            line = (
                "`%s`（%s，状态 `%s`）：%s；探索来源路线 `%s`；"
                "节点 %s；启动 %s；完成 %s"
                % (
                    branch_id,
                    role,
                    str(branch.get("status") or "planned"),
                    str(
                        branch.get("title")
                        or branch.get("approach")
                        or "未命名分支"
                    ),
                    source_route_id or "未绑定（普通 DAG）",
                    " → ".join(
                        _report_string_list(branch.get("node_ids"))
                    )
                    or "未记录",
                    str(branch.get("activated_at") or "未记录"),
                    str(branch.get("completed_at") or "未记录"),
                )
            )
            branch_lines.append(line)
            if not selected:
                backup_lines.append(line)
        node_blocks = "\n\n".join(
            _proof_node_report(node) for node in nodes
        )
        final_certificate = _matching_final_certificate(run, plan)
        legacy_fallback, legacy_fallback_details = (
            _legacy_fallback_summary(
                plan.get("legacy_fallback"),
                no_nodes=not nodes,
            )
        )
        final_assembly = _report_mapping(plan.get("final_assembly"))
        final_assembly_summary = (
            "\n".join(
                [
                    "- 状态：`%s`"
                    % str(final_assembly.get("status") or "未记录"),
                    "- 分支：`%s`"
                    % str(final_assembly.get("branch_id") or "未记录"),
                    "- 目标节点：`%s`"
                    % str(
                        final_assembly.get("target_node_id")
                        or "未记录"
                    ),
                    "- 节点修订：%s"
                    % (
                        " → ".join(
                            _report_string_list(
                                final_assembly.get(
                                    "node_revision_ids"
                                )
                            )
                        )
                        or "未记录"
                    ),
                    "- 最终答案：%s"
                    % str(
                        final_assembly.get("final_answer")
                        or "未记录"
                    ),
                    "- 未闭合节点：%s"
                    % (
                        "；".join(
                            _report_string_list(
                                final_assembly.get(
                                    "unresolved_node_ids"
                                )
                            )
                        )
                        or "无"
                    ),
                    "- 待核验桥接命题：%s"
                    % (
                        "；".join(
                            _report_string_list(
                                final_assembly.get("new_claims")
                            )
                        )
                        or "无"
                    ),
                ]
            )
            if final_assembly
            else "尚未形成最终组装记录。"
        )
        plan_blocks.append(
            f"""
#### 计划 {index}：{plan.get("question") or plan.get("plan_id") or "未命名证明计划"}

- 计划编号：`{plan.get("plan_id") or "未记录"}`
- 计划状态：`{plan.get("status") or "planned"}`
- 图 Schema：`{plan.get("schema_version") or graph_schema}`
- 图修订号：`{plan.get("graph_revision", "未记录")}`
- `legacy_fallback`：{"是" if legacy_fallback else "否"}
- 选定分支：`{selected_branch_id or "未选择"}`
- 当前活动节点：`{plan.get("active_node_id") or "无"}`
- 拓扑顺序：{" → ".join(topology) or "没有节点"}
- 拓扑核对：{"通过" if valid_topology else "记录存在缺失依赖、重复节点或循环；以下顺序仅作保底展示"}

计划大纲：

{_lines(outline, "没有保存节点级计划。")}

全局假设：

{_lines(_report_string_list(plan.get("assumptions")), "未单独记录。")}

规划备注：

{_lines(_localized_proof_graph_messages(plan.get("planning_notes")), "未单独记录。")}

计划失败原因：

{_lines(_localized_proof_graph_messages(plan.get("failure_reasons")), "无。")}

旧证明链回退详情：

{legacy_fallback_details}

分支角色与状态：

{_lines(branch_lines, "没有保存分支计划。")}

备用分支：

{_lines(backup_lines, "没有备用分支，或备用分支未被规划。")}

逐块修订、冻结与核验：

{node_blocks or "没有节点级执行记录。"}

最终组装：

{final_assembly_summary}

最终证书：

{_proof_certificate_section(final_certificate)}
""".strip()
        )
    return "\n\n".join(plan_blocks)


def _route_exploration_report(run: ResearchRun) -> str:
    explorations = list(getattr(run, "route_explorations", []) or [])
    if not explorations:
        requested_strategy = (
            str(getattr(run, "proof_strategy", "dag") or "dag").strip()
        )
        effective_strategy = (
            str(
                getattr(
                    run,
                    "effective_proof_strategy",
                    requested_strategy,
                )
                or requested_strategy
            ).strip()
        )
        override_reason = str(
            getattr(run, "override_reason", "") or ""
        ).strip()
        if override_reason:
            return (
                "本次未执行低成本多路线探索。用户请求 `%s`，"
                "系统实际采用 `%s`；覆盖原因：%s"
                % (
                    requested_strategy,
                    effective_strategy,
                    override_reason,
                )
            )
        if requested_strategy == "deep_research":
            return (
                "用户请求了深度研究模式，但本次尚未进入路线探索阶段；"
                "通常表示原问题核验或新问题评分门槛尚未通过。"
            )
        return (
            "本次采用普通 DAG 模式，未执行低成本多路线探索；"
            "主分支失败时仍会依次启动备用分支和旧多分支兜底。"
        )
    blocks: List[str] = []
    for exploration in explorations:
        route_lines: List[str] = []
        for route in list(getattr(exploration, "routes", []) or []):
            route_lines.append(
                "\n".join(
                    [
                        "#### %s%s"
                        % (
                            str(getattr(route, "title", "") or "未命名路线"),
                            (
                                "（程序选中）"
                                if bool(getattr(route, "selected", False))
                                else ""
                            ),
                        ),
                        "",
                        "- 路线编号：`%s`"
                        % str(getattr(route, "route_id", "") or "未记录"),
                        "- 可行性：%.1f/10"
                        % float(getattr(route, "feasibility_score", 0.0) or 0.0),
                        "- 方法草图：%s"
                        % str(getattr(route, "method_outline", "") or "未记录"),
                        "- 评分理由：%s"
                        % str(
                            getattr(route, "feasibility_reason", "")
                            or "未记录"
                        ),
                        "- 预期关键引理：\n%s"
                        % _lines(
                            getattr(route, "key_lemmas", []),
                            "未记录。",
                        ),
                        "- 主要风险：\n%s"
                        % _lines(
                            getattr(route, "risks", []),
                            "未记录。",
                        ),
                    ]
                )
            )
        blocks.append(
            f"""
### {getattr(exploration, "question_id", "") or "未编号问题"} 的路线探索

- 状态：`{getattr(exploration, "status", "unknown")}`
- 选中路线：`{getattr(exploration, "selected_route_id", "") or "未选中；按普通 DAG 继续"}`
- 选择依据：{getattr(exploration, "selection_reason", "") or "路线探索执行退化或未形成有效选择。"}
- 退化类型：`{getattr(exploration, "failure_kind", "") or "无"}`
- 退化原因：
{_lines(getattr(exploration, "failure_reasons", []), "无。")}

{chr(10).join(route_lines) or "没有保存有效路线草图。"}
""".strip()
        )
    return "\n\n".join(blocks)


def render_research_report(run: ResearchRun) -> str:
    """Render the complete report required by the Andy product contract."""
    answer_attempt_lines = []
    for attempt in run.initial.attempts:
        page_text = "、".join(
            "第 %s-%s 页"
            % (item.get("start_page", "?"), item.get("end_page", "?"))
            for item in attempt.source_page_ranges
        ) or "无页码记录"
        answer_attempt_lines.append(
            "- `%s`：来源 `%s`；%s；完整性 `%s`；核验 `%s`。"
            % (
                attempt.attempt_id or "未编号版本",
                attempt.origin,
                page_text,
                "通过" if attempt.extraction_complete else "未通过",
                _verification_summary(attempt.verification),
            )
        )
    answer_attempt_audit = (
        "### 原题答案提取与修订历史\n\n%s"
        % ("\n".join(answer_attempt_lines) or "未记录答案修订版本。")
    )
    active_attempt = run.initial.active_attempt
    active_verification = (
        active_attempt.verification
        if active_attempt is not None
        else run.initial.verification
    )
    initial_answer_section = ""
    if run.initial.answer_origin == "generated":
        answer_heading = (
            "### Andy 给出的答案（已通过核验）"
            if run.initial.verification.get("passed")
            else "### Andy 给出的答案（未通过核验，仅为解答尝试）"
        )
        initial_answer_section = f"""
{answer_heading}

{run.initial.answer}

### 解答过程

{run.initial.proof}

### 局限与未决事项

{_lines(run.initial.limitations, "未记录额外局限。")}
""".rstrip()

    if run.initial.answer_origin == "generated" and active_attempt is not None:
        initial_answer_section = f"""
### Andy 给出的答案（{"已通过核验" if active_attempt.verification.get("passed") else "未通过核验，仅为解答尝试"}）

{active_attempt.answer}

### 解答过程

{active_attempt.proof}

### 局限与未决事项

{_lines(run.initial.limitations, "未记录额外局限。")}
""".rstrip()
    elif run.initial.answer_origin == "pdf_source":
        extraction = run.initial.answer_extraction
        extraction_history = "\n".join(
            "  - 第 %s 次：第 %s-%s 页；状态 `%s`；%s"
            % (
                item.get("attempt", "定位"),
                item.get("start_page", "?"),
                item.get("end_page", "?"),
                item.get("status", item.get("step", "记录")),
                item.get("reason", "无补充说明。"),
            )
            for item in extraction.extraction_history
        ) or "  - 未记录扩页审查历史。"
        display_answer = (
            active_attempt.answer if active_attempt is not None else run.initial.answer
        )
        display_proof = (
            active_attempt.proof if active_attempt is not None else run.initial.proof
        )
        display_version = (
            active_attempt.attempt_id if active_attempt is not None else "未编号版本"
        )
        ranges = "、".join(
            "第 %s-%s 页"
            % (item.get("start_page", "?"), item.get("end_page", "?"))
            for item in extraction.page_ranges
        ) or "未形成可靠页码范围"
        initial_answer_section = f"""
### 论文中提取的已有答案

- 来源：{extraction.source_name or run.source_name or "用户上传的论文"}
- 页码：{ranges}
- 完整性：{"已确认完整" if extraction.complete else "尚未确认完整"}
- 中文呈现：{"已进行忠实翻译" if extraction.translation_performed else "原文已是中文或无需翻译"}
- 当前展示版本：`{display_version}`
- 提取说明：{extraction.failure_reason or "页码与原文锚点均已复核。"}
- 定位、扩页与完整性审查历史：
{extraction_history}

{display_answer or "尚未形成可展示的完整中文答案。"}

### 论文答案的完整证明

{display_proof or "答案提取尚未通过完整性门禁，因此未进入数学核验。"}
""".rstrip()
    elif run.initial.answer_origin == "provided":
        display_answer = (
            active_attempt.answer if active_attempt is not None else run.initial.answer
        )
        display_proof = (
            active_attempt.proof if active_attempt is not None else run.initial.proof
        )
        initial_answer_section = f"""
### 用户手工提供的答案及当前采用版本

{display_answer or "尚未形成可展示的完整答案。"}

### 完整解答过程

{display_proof or "尚未形成完整证明。"}
""".rstrip()

    correction_section = ""
    if (
        run.initial.answer_origin in {"provided", "pdf_source"}
        and not run.initial.verification.get("passed")
        and run.initial.corrected_answer
    ):
        correction_section = f"""
### 所给答案未通过后的修正尝试

{run.initial.corrected_answer}

### 修正证明

{run.initial.corrected_proof or "未形成完整修正证明。"}

- 修正核验：{_verification_summary(run.initial.correction_verification)}
- 使用限制：未通过核验的修正不得作为后续研究前提。
""".rstrip()

    source_lines = []
    for item in run.sources:
        label = "[%s](%s)" % (item.title, item.url) if item.url else item.title
        source_lines.append(
            "- `%s` %s（%s）：%s"
            % (
                item.source_id or "unregistered",
                label,
                item.source_type,
                item.snippet,
            )
        )
    outcomes = "\n\n".join(_outcome_section(item) for item in run.research_questions)
    proof_plan_report = _proof_plan_report(run)
    route_exploration_report = _route_exploration_report(run)
    corpus_section = _reference_corpus_section(run)
    score_threshold, dimension_threshold = {
        "simple": (6.0, 4.5),
        "standard": (7.0, 5.5),
        "research": (7.5, 6.0),
    }.get(
        str(getattr(run, "target_question_difficulty", "standard") or "standard"),
        (7.0, 5.5),
    )
    score_contract_explanation = (
        f"""
本次因上传了独立参考论文，使用 `v2-literature`：重要性 25%、原创性 25%、可行性 20%、结构连贯性 15%、文献依据充分度 15%。

- **重要性**：问题若解决，是否会澄清真实数学机制、移除有意义的障碍、给出有用的尖锐边界、统一已有结果，或打开非平凡的后续工作。范围写得大、话题热门、引用多或题目很难，本身都不等于重要。
- **原创性**：相对最近已有问题是否存在实质数学增量，而不是换符号、改参数名、自动推论或包装后的改写。
- **可行性**：当前是否存在可执行的证明路线、关键引理、可计算特例、反例检验或分阶段方法。
- **结构连贯性**：题目中的对象、条件与结论是否由同一数学机制自然联系，而不是把几个概念简单拼接。
- **文献依据充分度**：是否准确指向具体论文及其中的结果、方法、假设、局限或缺口，并明确说明 Andy 做了什么实质修改、对比、推广或综合。相似关键词、泛泛的“相关”或引用数量不计分。

总分需达到 {score_threshold:.1f}/10，五个维度均不得低于 {dimension_threshold:.1f}/10；没有可核验的具体论文依据时，即使总分足够也直接不通过。
""".strip()
        if run.reference_papers
        else f"""
本次没有独立参考论文，沿用 `v1`：重要性 30%、原创性 30%、可行性 25%、结构连贯性 15%。

- **重要性**：问题若解决，是否会澄清真实数学机制、移除有意义的障碍、给出有用的尖锐边界、统一已有结果，或打开非平凡的后续工作；它不是热度、引用数、宏大措辞或难度的同义词。
- **原创性**：是否具有实质数学增量，而不是已有问题的换皮改写或自动推论。
- **可行性**：是否存在当前可执行的证明、计算、特例或反例路线。
- **结构连贯性**：所有成分是否通过真实数学机制发生作用，而不是简单拼凑。

总分需达到 {score_threshold:.1f}/10，四个维度均不得低于 {dimension_threshold:.1f}/10。
""".strip()
    )
    solved = [item for item in run.research_questions if item.status == "verified"]
    final_summary = (
        "Andy 最终完成并通过核验的问题是：%s" % solved[-1].question
        if solved
        else "Andy 尚未得到通过核验的完整证明；所有失败原因、难点和降级问题已保留。"
    )
    requested_proof_strategy = (
        str(getattr(run, "proof_strategy", "dag") or "dag").strip()
    )
    effective_proof_strategy = (
        str(
            getattr(
                run,
                "effective_proof_strategy",
                requested_proof_strategy,
            )
            or requested_proof_strategy
        ).strip()
    )
    override_reason = str(
        getattr(run, "override_reason", "") or ""
    ).strip()
    strategy_override_line = (
        "\n- 系统覆盖原因：%s" % override_reason
        if override_reason
        else ""
    )
    target_difficulty_label = {
        "simple": "简单",
        "standard": "标准",
        "research": "研究级",
    }.get(
        str(getattr(run, "target_question_difficulty", "standard") or "standard"),
        "标准",
    )

    return f"""
# Andy 数学研究报告

- 运行编号：`{run.run_id}`
- 研究会话编号：`{run.session_id or "未创建独立会话"}`
- 生成时间：{run.created_at}
- 项目：`{run.project_slug}`
- 输入来源：{run.source_name or "直接输入"}
- 数学领域：{run.domain or "未分类"}
- 用户请求的证明策略：`{requested_proof_strategy}`
- 实际执行的证明策略：`{effective_proof_strategy}`{strategy_override_line}
- 运行状态：{run.status}
- 最后阶段：{run.current_stage}

## 一、用户最初的问题

{run.initial.problem}

### 原题研究要求 / Prompt

{run.research_instructions or "未提供额外研究要求。"}

### 新问题生成设置（不参与原题求解）

- 目标难度：{target_difficulty_label}
- 生成方向：{run.question_direction_prompt or "未指定，由 Andy 依据已核验结果和证据选择。"}
- 题面约束：只允许一个核心结论；多个前提可以保留，多个可独立作答的小问不能进入证明。

### 运行中追加引导（仅影响尚未执行的后续轮次）

{_lines(getattr(run, "live_guidance_history", []), "本次没有追加运行中引导。")}

### 研究会话、检索与代理轨迹概览

- 检索状态：`{run.search_status}`
- 检索查询：
{_lines(run.search_queries, "未执行检索；受控代理判断当前阶段不需要检索，或检索未配置。")}
- 结构化阶段轨迹：
{_agent_trace_summary(run)}

### 本次使用的长期记忆

- 研究者方法偏好：
{_lines(run.memory_preference_titles, "没有匹配到长期方法偏好。")}
- 研究者评分偏好：
{_lines(run.scoring_preference_titles, "没有匹配到长期评分偏好。")}
- 相似项目记录：
{_lines(run.memory_project_record_titles, "没有匹配到相似历史研究。")}
- 本次新增记忆记录：{run.memory_records_written}

## 二、原问题处理结果

- 输入是否自带答案：{"是" if run.initial.answer_origin in {"provided", "pdf_source"} else "否"}
- 正确性核验：{_verification_summary(active_verification)}

{initial_answer_section}

{correction_section}

{answer_attempt_audit}

## 三、参考论文语料与跨文献分析

{corpus_section}

## 四、新研究问题评分

{_score_table(run.candidate_scores)}

### 评分门禁说明

{score_contract_explanation}

无论使用哪个版本，“已有问题改写”“简单拼凑”或“没有可执行方法”都会被直接否决。未通过的问题不会进入证明阶段，其原因保留在结构化运行记录中。

Andy 对同一个活动问题草稿逐轮评分和定向返修；最终通过门禁的版本进入证明，先前版本只作为可追溯的修订历史保留，不会被当作多个候选问题重复求解。

### 新问题草稿的评分与返修结论

{_score_details(run.candidate_scores)}

### 重评分历史

{_score_revision_details(run.score_revisions)}

## 五、Andy 的证明与降级问题链

### 低成本多路线探索

{route_exploration_report}

### 证明计划与逐块核验

{proof_plan_report}

### 问题结果、证明正文与降级链

{outcomes or "新问题草稿没有通过研究价值评分，因此未进入证明阶段。"}

## 六、资料与证据

{chr(10).join(source_lines) if source_lines else "本次运行没有可用的外部资料；新颖性判断应视为低置信度。"}

## 七、最终结论

{final_summary}

## 八、运行异常

{_lines(run.errors, "无。")}
""".strip() + "\n"


def _concise_solution(
    answer: object,
    proof: object,
    *,
    proof_node_ids: Iterable[str] = (),
    node_aliases: Dict[str, str] | None = None,
) -> str:
    """Render the complete stored conclusion and proof without length limits."""
    answer_text = _concise_mathematical_proof(
        answer,
        proof_node_ids=proof_node_ids,
        node_aliases=node_aliases,
    )
    proof_text = _concise_mathematical_proof(
        proof,
        proof_node_ids=proof_node_ids,
        node_aliases=node_aliases,
    )
    if answer_text and proof_text and answer_text != proof_text:
        return (
            "#### 结论\n\n%s\n\n#### 解答过程\n\n%s"
            % (answer_text, proof_text)
        )
    return answer_text or proof_text or "本次未形成完整解答。"


_CONCISE_AUDIT_SECTION_TITLES = {
    "评分",
    "评分结果",
    "评分明细",
    "评分审计",
    "评分门禁",
    "门禁",
    "门禁记录",
    "工具",
    "工具调用",
    "工具记录",
    "提示词",
    "提示词与版本",
    "版本",
    "版本信息",
    "过程追踪",
    "运行追踪",
    "可追溯事件",
    "失败分支",
    "备用分支",
    "核验证书",
    "验证证书",
    "核验记录",
    "证明图",
}


def _concise_heading(line: str) -> Tuple[int, str]:
    match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
    if not match:
        return 0, ""
    return len(match.group(1)), match.group(2).strip().rstrip("：:")


def _concise_dependency_row(line: str) -> List[str]:
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")):
        return []
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def _concise_proof_line(
    line: str,
    *,
    node_aliases: Dict[str, str],
) -> str:
    """Remove proof-executor labels while preserving the mathematical sentence."""
    for node_id in sorted(node_aliases, key=len, reverse=True):
        alias = node_aliases[node_id]
        text_pattern = re.escape(node_id)
        line = re.sub(
            r"(?<![A-Za-z0-9_])%s\s*[-‑–—]\s*r\d+(?![A-Za-z0-9_])"
            % text_pattern,
            alias,
            line,
            flags=re.IGNORECASE,
        )
    text = re.sub(
        r"[（(]\s*节点\s+[A-Za-z][A-Za-z0-9_.-]*\s*[）)]",
        "",
        line,
    )
    text = re.sub(
        r"由\s+\*\*[A-Za-z]+\d+\*\*\s*[（(]\s*已核验\s*[）)]",
        "由上述已证结论",
        text,
    )
    node_choices = sorted(node_aliases, key=len, reverse=True)
    if node_choices:
        node_pattern = "(?:%s)" % "|".join(
            re.escape(node_id) for node_id in node_choices
        )
        text = re.sub(
            r"(?<![A-Za-z0-9_])%s\s*[–—-]\s*%s(?![A-Za-z0-9_])"
            % (node_pattern, node_pattern),
            "上述各项前置结论",
            text,
        )
        for node_id in node_choices:
            text = re.sub(
                r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
                % re.escape(node_id),
                node_aliases[node_id],
                text,
            )
    text = re.sub(
        r"[（(]由\s+[A-Za-z]+\d+\s+情形",
        "（由上述分类的情形",
        text,
    )
    text = re.sub(
        r"由\s+[A-Za-z]+\d+\s+确认为",
        "可确认其",
        text,
    )
    text = re.sub(
        r"\b[A-Za-z]+\d+\s*[–—-]\s*[A-Za-z]+\d+\s+的分类",
        "上述分类",
        text,
    )
    text = text.replace("已冻结且通过核验的结论", "已经证明的结论")
    text = text.replace("已冻结且通过核验的", "已经证明的")
    text = text.replace("已冻结的", "前述")
    text = text.replace("冻结的", "前述")
    text = text.replace("冻结节点", "前述")
    text = text.replace("冻结依赖", "前述")
    text = text.replace("已通过核验的", "已经证明的")
    text = re.sub(
        r"\s*[（(][^（）)]*已(?:通过)?核验[^（）)]*[）)]",
        "",
        text,
    )
    text = re.sub(
        r"\s*[（(]\s*verified\s*[）)]",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = text.replace("已冻结核验", "前文所述")
    text = text.replace("核验通过的证明", "完整证明")
    text = text.replace("核验提示：", "说明：")
    text = text.replace("核验时请确认这个修正，不要把", "这里采用上述修正，不应把")
    text = re.sub(r"[（(]\s*已(?:通过)?核验\s*[）)]", "", text)
    text = re.sub(
        r"[（(]\s*修订版\s*r?\d+[^）)]*[）)]",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"[（(]\s*验收条件\s*[①②③④⑤⑥⑦⑧⑨⑩0-9]+\s*[）)]",
        "",
        text,
    )
    text = text.replace("本节点", "本步")
    text = text.replace("节点陈述", "本步结论")
    text = re.sub(r"依赖\s+(第\s*\d+\s*步)", r"根据\1", text)
    text = re.sub(
        r"(?:四个|所有|全部|\d+\s*个)?\s*验收条件(?:全部|均)?满足",
        "上述各项结论均已证明",
        text,
    )
    text = text.replace("验收条件", "推导细节")
    return text


def _concise_mathematical_proof(
    proof: object,
    *,
    proof_node_ids: Iterable[str] = (),
    node_aliases: Dict[str, str] | None = None,
) -> str:
    """Keep the full mathematical proof while removing embedded audit wrappers.

    The proof body is never summarized or length-capped.  Only explicitly
    labelled executor metadata is omitted.  A dependency table is converted to
    a one-column list of mathematical conclusions so its substantive lemmas are
    retained while node IDs and verification certificates are not.
    """

    proof_text = str(proof or "").strip()
    if not proof_text:
        return ""
    rendered: List[str] = []
    skipped_audit_level = 0
    dependency_section = False
    dependency_summary_index = -1
    dependency_separator_written = False
    aliases = dict(node_aliases or {})
    aliases.update(
        {
            node_id: "上文第 %d 项结论" % index
            for index, node_id in enumerate(
                [
                    str(item).strip()
                    for item in proof_node_ids
                    if str(item).strip()
                ],
                start=1,
            )
            if node_id not in aliases
        }
    )
    dependency_row_number = 0
    for line in proof_text.splitlines():
        heading_level, heading_title = _concise_heading(line)
        if skipped_audit_level:
            if line.strip() == "---":
                skipped_audit_level = 0
                rendered.append(line)
                continue
            if heading_level and heading_level <= skipped_audit_level:
                skipped_audit_level = 0
            else:
                continue

        if heading_level:
            dependency_section = heading_title in {
                "依赖声明",
                "依赖与证书",
            }
            dependency_summary_index = -1
            dependency_separator_written = False
            if dependency_section:
                rendered.append("%s 已用数学结论" % ("#" * heading_level))
                continue
            if heading_title in _CONCISE_AUDIT_SECTION_TITLES:
                skipped_audit_level = heading_level
                continue

        if re.match(
            r"^\s*(?:✅|✓)?\s*验收条件\s*\d+\s*(?:满足|通过)?[。.]?\s*$",
            line,
        ):
            continue

        if dependency_section:
            cells = _concise_dependency_row(line)
            if cells:
                if any("结论" in cell or "命题" in cell for cell in cells):
                    dependency_summary_index = next(
                        index
                        for index, cell in enumerate(cells)
                        if "结论" in cell or "命题" in cell
                    )
                    rendered.append("| 已用数学结论 |")
                    continue
                if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                    if not dependency_separator_written:
                        rendered.append("|---|")
                        dependency_separator_written = True
                    continue
                if 0 <= dependency_summary_index < len(cells):
                    conclusion = cells[dependency_summary_index]
                    if conclusion:
                        dependency_row_number += 1
                        node_id = str(cells[0] if cells else "").strip()
                        if node_id:
                            aliases[node_id] = "上文第 %d 项结论" % (
                                dependency_row_number
                            )
                        rendered.append("| %s |" % conclusion)
                    continue
            if "本证明仅使用以下" in line:
                rendered.append("本证明使用以下已经证明的数学结论：")
                continue
            line = re.sub(
                r"^(\s*[-*]\s*)(?:节点\s*)?[A-Za-z]+\d+\s*[:：]\s*",
                r"\1",
                line,
            )
            line = re.sub(
                r"\s*[（(](?:证书|核验)[^）)]*[）)]\s*$",
                "",
                line,
            )

        rendered.append(
            _concise_proof_line(
                line,
                node_aliases=aliases,
            )
        )

    return "\n".join(rendered).strip()


def _concise_verification_passed(
    verification: object,
    *,
    status: object = "",
) -> bool:
    payload = verification if isinstance(verification, dict) else {}
    if "passed" in payload:
        return payload.get("passed") is True
    verdict = str(
        payload.get("overall_verdict")
        or payload.get("verdict")
        or ""
    ).strip().casefold()
    if verdict in {"correct", "passed", "verified", "valid"}:
        return True
    return str(status or "").strip().casefold() == "verified"


def _concise_initial_solution(run: ResearchRun) -> str:
    initial = run.initial
    active_attempt = initial.active_attempt
    if (
        active_attempt is not None
        and _concise_verification_passed(active_attempt.verification)
    ):
        return _concise_solution(active_attempt.answer, active_attempt.proof)
    if (
        _concise_verification_passed(initial.correction_verification)
        and initial.corrected_answer
    ):
        return _concise_solution(
            initial.corrected_answer,
            initial.corrected_proof,
        )
    if _concise_verification_passed(initial.verification):
        return _concise_solution(initial.answer, initial.proof)
    return "本次未形成完整解答。"


def _concise_selected_attempt(
    outcome: ResearchQuestionOutcome,
) -> ProofAttempt | None:
    verified = [
        attempt
        for attempt in outcome.attempts
        if _concise_verification_passed(
            attempt.verification,
            status=attempt.status,
        )
    ]
    if not verified:
        return None
    if outcome.selected_branch_id:
        matching = [
            attempt
            for attempt in verified
            if attempt.branch_id == outcome.selected_branch_id
        ]
        if matching:
            return matching[-1]
    selected = [attempt for attempt in verified if attempt.selected]
    return selected[-1] if selected else verified[-1]


def _concise_final_outcome(run: ResearchRun) -> ResearchQuestionOutcome | None:
    verified = [
        outcome
        for outcome in run.research_questions
        if _concise_verification_passed(
            outcome.verification,
            status=outcome.status,
        )
    ]
    return verified[-1] if verified else None


def _concise_current_verified_revision(
    node: ProofNode,
) -> ProofNodeRevision | None:
    """Return only the active proof revision that is safe to publish."""

    current = next(
        (
            revision
            for revision in node.revisions
            if revision.revision_id == node.current_revision_id
        ),
        None,
    )
    candidates = [current] if current is not None else []
    candidates.extend(
        revision
        for revision in reversed(node.revisions)
        if revision is not current
    )
    for revision in candidates:
        certificate = revision.verification_certificate
        if certificate is not None and certificate.passed is True:
            return revision
        if (
            revision.status.strip().casefold() == "verified"
            and node.status.strip().casefold()
            in {"verified", "locally_verified", "assembled"}
        ):
            return revision
    return None


def _concise_node_title(node: ProofNode) -> str:
    """Give one proof block a mathematical title instead of an executor ID."""

    statement = str(node.statement or "").strip()
    if node.node_id:
        statement = re.sub(
            r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
            % re.escape(node.node_id),
            "",
            statement,
        )
    lowered = statement.casefold()
    if node.node_type.strip().casefold() == "target":
        if "同步" in statement:
            return "全局指数领导–跟随同步结论"
        return "最终定理结论"
    if "同步误差" in statement and "脉冲" in statement:
        return "同步误差动力学与脉冲映射"
    if "正常阶段" in statement and (
        "lyapunov" in lowered or "lkf" in lowered or "dini" in lowered
    ):
        return "正常阶段的 Lyapunov–Krasovskii 估计"
    if "脉冲执行" in statement and ("收缩" in statement or "eta" in lowered):
        return "脉冲时刻的收缩估计"
    if "相位切换" in statement or "chi" in lowered or "χ" in statement:
        return "恢复窗末端的相位切换估计"
    if "恢复窗" in statement and ("dini" in lowered or "增长" in statement):
        return "恢复窗内的增长估计"
    if "halanay" in lowered or "gronwall" in lowered or "指数衰减" in statement:
        return "逐周期递推与整体指数衰减"

    first_sentence = re.split(r"[。；\n]", statement, maxsplit=1)[0].strip()
    first_sentence = re.sub(r"^[*#\s]+|[*#\s]+$", "", first_sentence)
    if len(first_sentence) > 54:
        shortened = re.split(r"[，,：:]", first_sentence, maxsplit=1)[0].strip()
        first_sentence = shortened if len(shortened) >= 8 else first_sentence[:54]
    return first_sentence or "数学推导"


def _concise_heading_key(title: str) -> str:
    return re.sub(
        r"^[〇一二三四五六七八九十百0-9]+\s*[、.．]\s*",
        "",
        str(title or "").strip(),
    )


def _concise_prepare_node_proof(proof: object) -> str:
    """Remove revision/audit wrappers before publishing one verified proof."""

    audit_headings = {
        "修订说明",
        "依赖声明",
        "依赖与证书",
        "前提与已冻结依赖",
        "核验记录",
        "验证记录",
        "修复记录",
    }
    audit_heading_fragments = {
        "接口注记",
        "依赖与接口",
        "接口协调",
        "状态判定",
        "未解决问题与注意事项",
        "假设使用清单",
        "与 N8 的一致性",
        "与N8的一致性",
    }
    rendered: List[str] = []
    skipped_level = 0
    first_heading_seen = False
    for line in str(proof or "").splitlines():
        level, title = _concise_heading(line)
        if skipped_level:
            if level and level <= skipped_level:
                skipped_level = 0
            else:
                continue
        if level:
            heading_key = _concise_heading_key(title)
            if (
                heading_key in audit_headings
                or heading_key.startswith(("验收条件", "验收汇总"))
                or any(
                    fragment in heading_key
                    for fragment in audit_heading_fragments
                )
            ):
                skipped_level = level
                continue
            if not first_heading_seen:
                first_heading_seen = True
                continue
        stripped = line.strip()
        if re.match(r"^\*\*唯一依赖\*\*\s*[：:]", stripped):
            continue
        if stripped.startswith("**本证明新增量**"):
            continue
        if re.search(r"\bcertificate\b|\bverdict\s*:", stripped, re.I):
            continue
        rendered.append(line)
    return "\n".join(rendered).strip()


def _concise_selected_dag_proof(
    run: ResearchRun,
    outcome: ResearchQuestionOutcome,
) -> Tuple[str, Dict[str, str]]:
    """Expand the selected verified DAG into a standalone reader proof."""

    plans = [
        plan for plan in run.proof_plans if plan.question_id == outcome.question_id
    ]
    if not plans:
        return "", {}
    plan: ProofPlan = plans[-1]
    branch_id = outcome.selected_branch_id or plan.selected_branch_id
    branch = next(
        (item for item in plan.branches if item.branch_id == branch_id),
        None,
    )
    if branch is None:
        branch = next((item for item in plan.branches if item.selected), None)
    if branch is None or not branch.node_ids:
        return "", {}

    node_by_id = {node.node_id: node for node in plan.nodes}
    branch_ids = set(branch.node_ids)
    ordered_ids = [
        node_id for node_id in plan.topological_order if node_id in branch_ids
    ]
    ordered_ids.extend(
        node_id for node_id in branch.node_ids if node_id not in ordered_ids
    )
    nodes = [node_by_id[node_id] for node_id in ordered_ids if node_id in node_by_id]
    if len(nodes) != len(branch_ids):
        return "", {}

    revisions = [_concise_current_verified_revision(node) for node in nodes]
    if any(revision is None or not revision.proof.strip() for revision in revisions):
        return "", {}

    aliases = {
        node.node_id: "第 %d 步“%s”" % (index, _concise_node_title(node))
        for index, node in enumerate(nodes, start=1)
    }
    blocks: List[str] = []
    for index, (node, revision) in enumerate(zip(nodes, revisions), start=1):
        assert revision is not None
        statement = _concise_proof_line(
            str(node.statement or "").strip(),
            node_aliases=aliases,
        )
        proof_text = _concise_mathematical_proof(
            _concise_prepare_node_proof(revision.proof),
            node_aliases=aliases,
        )
        blocks.append(
            "#### 第 %d 步：%s\n\n**本步结论：** %s\n\n%s"
            % (index, _concise_node_title(node), statement, proof_text)
        )
    return "\n\n".join(blocks).strip(), aliases


def _concise_final_question_solution(
    run: ResearchRun,
    outcome: ResearchQuestionOutcome,
) -> str:
    answer = str(outcome.final_answer or "").strip()
    proof = str(outcome.proof or "").strip()
    matching_plans = [
        plan
        for plan in run.proof_plans
        if plan.question_id == outcome.question_id
    ]
    selected_attempt = _concise_selected_attempt(outcome)
    if selected_attempt is not None:
        answer = answer or str(selected_attempt.final_answer or "").strip()
        proof = proof or str(selected_attempt.proof or "").strip()
    if not answer or not proof:
        if matching_plans:
            assembly = dict(matching_plans[-1].final_assembly or {})
            answer = answer or str(assembly.get("final_answer") or "").strip()
            proof = proof or str(assembly.get("proof") or "").strip()
    dag_proof, aliases = _concise_selected_dag_proof(run, outcome)
    if dag_proof:
        answer_text = _concise_mathematical_proof(
            answer,
            node_aliases=aliases,
        )
        return (
            "### 最终结论\n\n%s\n\n### 完整证明\n\n%s"
            % (answer_text or "结论见完整证明末尾。", dag_proof)
        )
    proof_node_ids = (
        [node.node_id for node in matching_plans[-1].nodes]
        if matching_plans
        else []
    )
    return "### 完整证明\n\n%s" % _concise_solution(
        answer,
        proof,
        proof_node_ids=proof_node_ids,
    )


def render_concise_research_report(run: ResearchRun) -> str:
    """Render only both final questions and their complete verified proofs."""
    outcome = _concise_final_outcome(run)
    generated_question = (
        "### 题目\n\n%s\n\n%s"
        % (
            outcome.question or "本次未保存题目文本。",
            _concise_final_question_solution(run, outcome),
        )
        if outcome is not None
        else "本次尚未形成通过核验并最终采用的新问题。"
    )
    return f"""
# Andy 数学研究精简报告

## 一、原题及解答

### 原题

{run.initial.problem or "本次未保存原题文本。"}

### 解答

{_concise_initial_solution(run)}

## 二、Andy 生成的题目及证明

{generated_question}
""".strip() + "\n"
