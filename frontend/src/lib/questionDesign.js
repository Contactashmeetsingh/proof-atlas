export const TARGET_QUESTION_DIFFICULTY_OPTIONS = [
  {
    value: "simple",
    label: "简单",
    shortLabel: "简单新问题",
    budgetLabel: "轻量预算",
    description: "聚焦范围清楚、可直接严谨求解的问题，减少不必要的检索与修订。",
  },
  {
    value: "standard",
    label: "标准",
    shortLabel: "标准新问题",
    budgetLabel: "均衡预算",
    description: "兼顾研究增量与可完成性，使用标准的生成、评分和证明预算。",
  },
  {
    value: "research",
    label: "研究级",
    shortLabel: "研究级新问题",
    budgetLabel: "充分预算",
    description: "面向论文级研究增量，允许更深入的文献比较、问题修订和证明探索。",
  },
];

function firstText(...values) {
  for (const value of values) {
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return "";
}

export function normalizeTargetQuestionDifficulty(...values) {
  const value = firstText(...values).toLowerCase().replace(/[\s-]+/g, "_");
  // Runs created before this control existed used the former 7.0 / 5.5
  // score gate, which is now the standard policy. New intake still passes
  // its explicit research default from IntakeView.
  if (!value) return "standard";
  if (["simple", "easy", "basic", "light"].includes(value)) return "simple";
  if (["standard", "normal", "balanced", "medium"].includes(value)) {
    return "standard";
  }
  return "research";
}

export function targetQuestionDifficultyMeta(value) {
  const normalized = normalizeTargetQuestionDifficulty(value);
  return (
    TARGET_QUESTION_DIFFICULTY_OPTIONS.find(
      (option) => option.value === normalized,
    ) || TARGET_QUESTION_DIFFICULTY_OPTIONS.at(-1)
  );
}
