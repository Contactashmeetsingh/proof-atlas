import {
  BooksIcon,
  LightbulbIcon,
  LinkSimpleIcon,
  StarIcon,
  TargetIcon,
} from "@phosphor-icons/react";
import { targetQuestionDifficultyMeta } from "../lib/questionDesign.js";

const scoreConfigV1 = [
  ["importance", "重要性", "30%", StarIcon],
  ["originality", "原创性", "30%", LightbulbIcon],
  ["feasibility", "可行性", "25%", TargetIcon],
  ["coherence", "连贯性", "15%", LinkSimpleIcon],
];

const scoreConfigV2 = [
  ["importance", "重要性", "25%", StarIcon],
  ["originality", "原创性", "25%", LightbulbIcon],
  ["feasibility", "可行性", "20%", TargetIcon],
  ["coherence", "连贯性", "15%", LinkSimpleIcon],
  ["literature_grounding", "文献依据", "15%", BooksIcon],
];

function dimensionReason(score, key) {
  if (key === "literature_grounding") {
    return (
      score?.literature_grounding_reason ||
      score?.literature_basis_reason ||
      score?.literature_reason ||
      score?.dimension_rationales?.literature_grounding ||
      "评分器未提供文献依据的独立说明。"
    );
  }
  return (
    score?.[`${key}_reason`] ||
    score?.dimension_rationales?.[key] ||
    score?.[`${key}_rationale`] ||
    "评分器未提供该维度的独立说明。"
  );
}

function dimensionValue(score, key) {
  if (key === "literature_grounding") {
    return (
      score?.literature_grounding ??
      score?.literature_basis ??
      score?.literature_coverage ??
      0
    );
  }
  return score?.[key] ?? 0;
}

export function ScorePanel({ score, variant = "stacked", detailed = false }) {
  const values = score || {};
  const difficulty = targetQuestionDifficultyMeta(
    values.target_question_difficulty,
  );
  const scoreThreshold = Number(values.score_threshold);
  const minDimensionScore = Number(values.min_dimension_score);
  const hasRecordedGate =
    Number.isFinite(scoreThreshold) && Number.isFinite(minDimensionScore);
  const modificationInstructions =
    values.modification_instructions?.length
      ? values.modification_instructions
      : values.required_refinements || [];
  const usesLiteratureContract =
    values.score_contract_version === "v2-literature";
  const scoreConfig = usesLiteratureContract ? scoreConfigV2 : scoreConfigV1;
  const gates = [
    values.is_existing_rewrite && "已有问题改写",
    values.is_simple_patchwork && "简单拼凑",
    values.has_feasible_method === false && "缺少可行方法",
    values.has_single_research_objective === false && "包含多个并列小问",
  ].filter(Boolean);
  return (
    <div
      className={`score-panel-wrap ${detailed ? "is-detailed" : ""} ${
        usesLiteratureContract ? "is-v2-literature" : "is-v1"
      }`}
    >
      <div className={`score-panel score-panel-${variant}`}>
        {scoreConfig.map(([key, label, weight, Icon]) => (
          <div className="score-item" key={key}>
            <span className="score-icon" aria-hidden="true">
              <Icon size={22} weight="light" />
            </span>
            <span className="score-label">
              {label}
              <small>{weight}</small>
            </span>
            <strong>
              {Number(dimensionValue(values, key)).toFixed(1)}
              {variant === "inline" && <small>/10</small>}
            </strong>
            {detailed && <p className="score-reason">{dimensionReason(values, key)}</p>}
          </div>
        ))}
      </div>

      {detailed && (
        <div className="score-audit">
          <div className="score-contract-note">
            <strong>
              {usesLiteratureContract ? "五维评分口径" : "四维评分口径"}
            </strong>
            <span>重要性看研究增量，不把难度或领域名气当作高分理由。</span>
            <span>原创性要求实质变化，不接受已有问题的改写或简单拼凑。</span>
            {usesLiteratureContract && (
              <span>文献依据要求可追溯的具体关系，不等于关键词相似。</span>
            )}
            {hasRecordedGate && (
              <span>
                {difficulty.label}目标的本次评分门槛：加权总分≥
                {scoreThreshold.toFixed(1)}，且每个启用维度≥
                {minDimensionScore.toFixed(1)}。
              </span>
            )}
          </div>
          <div className="score-total-line">
            <span>加权总分</span>
            <strong>{Number(values.total || 0).toFixed(2)} / 10</strong>
            <em className={values.passed ? "is-pass" : "is-reject"}>
              {values.passed ? "通过门禁" : "未通过门禁"}
            </em>
            {Number(values.revision || 0) > 0 && (
              <small>评分修订 R{values.revision}</small>
            )}
          </div>
          {(values.evaluation_model || values.evaluation_fallback_used) && (
            <div className="score-evaluator-audit">
              <strong>评分模型</strong>
              <span>{values.evaluation_model || "旧记录未保存模型名"}</span>
              {values.evaluation_fallback_used && (
                <span className="is-fallback">
                  主评估额度耗尽后，已保留中断前意见并由
                  {` ${values.evaluation_fallback_model || "兜底评估模型"} `}
                  续评
                </span>
              )}
              {values.evaluation_partial_opinion && (
                <details>
                  <summary>查看主评估器中断前意见</summary>
                  <pre>{values.evaluation_partial_opinion}</pre>
                </details>
              )}
            </div>
          )}
          <div className="gate-flags" aria-label="硬门禁">
            {gates.length ? (
              gates.map((gate) => <span className="gate-reject" key={gate}>{gate}</span>)
            ) : (
              <span className="gate-pass">改写 / 拼凑 / 方法门禁均通过</span>
            )}
          </div>
          {values.rationale && <p className="score-rationale">{values.rationale}</p>}
          {!!values.gate_failures?.length && (
            <ul className="score-list gate-failure-list">
              {values.gate_failures.map((item) => <li key={item}>{item}</li>)}
            </ul>
          )}
          {!!modificationInstructions.length && (
            <div className="score-evidence score-modification-instructions">
              <strong>评估器的具体修改指令</strong>
              <ol className="score-list">
                {modificationInstructions.map((item, index) => (
                  <li key={`${index}-${item}`}>{item}</li>
                ))}
              </ol>
            </div>
          )}
          {!!values.evidence?.length && (
            <div className="score-evidence">
              <strong>评分证据</strong>
              <ul className="score-list">
                {values.evidence.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          )}
          {!!values.literature_links?.length && (
            <div className="score-literature-links">
              <strong>参考论文关联</strong>
              <ul>
                {values.literature_links.map((link, index) => (
                  <li key={`${link.source_id || link.source_title}-${index}`}>
                    <header>
                      <span>{link.source_title || link.source_id || `参考论文 ${index + 1}`}</span>
                      {link.relation_type && <em>{link.relation_type}</em>}
                    </header>
                    {link.basis && <p><b>依据：</b>{link.basis}</p>}
                    {link.modification && <p><b>具体修改：</b>{link.modification}</p>}
                    {link.caveat && <p><b>局限：</b>{link.caveat}</p>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
