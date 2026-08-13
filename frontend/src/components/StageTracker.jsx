import { CheckIcon } from "@phosphor-icons/react";

const stages = [
  { key: "initial", label: "原题求解与核验", running: "求解 / 核验中" },
  { key: "generation", label: "文献与新问题", running: "分析生成中" },
  { key: "scoring", label: "新问题评分", running: "评分中" },
  { key: "proof", label: "证明规划与执行", running: "探索 / 证明中" },
  { key: "verification", label: "核验与降级", running: "核验调整中" },
  { key: "report", label: "生成报告", running: "生成中" },
];

const stageIndex = {
  answer_extraction: 0,
  queued: 0,
  input: 0,
  memory: 0,
  initial_solution: 0,
  initial_verification: 0,
  initial_correction: 0,
  literature: 1,
  reference_analysis: 1,
  literature_synthesis: 1,
  question_generation: 1,
  question_refinement: 1,
  question_scoring: 2,
  score_review: 2,
  route_exploration: 3,
  proof_planning: 3,
  proof_node: 3,
  proof_assembly: 3,
  proof: 3,
  proof_attempt: 3,
  proof_research: 3,
  proof_verification: 4,
  proof_node_verification: 4,
  proof_repair: 4,
  simplification: 4,
  question_simplification: 4,
  report: 5,
};

export function StageTracker({ currentStage = "proof", runStatus = "running" }) {
  const current = runStatus === "completed" ? stages.length : (stageIndex[currentStage] ?? 0);

  return (
    <ol className="stage-tracker" aria-label="研究进度">
      {stages.map((stage, index) => {
        const completed = index < current || runStatus === "completed";
        const active = index === current && runStatus !== "completed";
        return (
          <li
            className={`${completed ? "is-completed" : ""} ${active ? "is-active" : ""}`}
            key={stage.key}
          >
            <span className="stage-node" aria-hidden="true">
              {completed ? <CheckIcon size={17} weight="bold" /> : index + 1}
            </span>
            <span className="stage-copy">
              <strong>{stage.label}</strong>
              <small>{completed ? "已完成" : active ? stage.running : "待开始"}</small>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
