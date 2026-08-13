const GENERIC_LABELS = new Set([
  "数学",
  "数学研究",
  "mathematics",
  "research",
]);

const KEYWORD_RULES = [
  ["三次多项式", /三次多项式|cubic polynomial|x\s*(?:\^|\*\*)\s*3|x³/i],
  ["函数零点", /零点|实根|根\b|zeros?|roots?/i],
  ["导数", /导数|f\s*[′']|derivative/i],
  ["单调区间", /单调|递增|递减|monotoni|increasing|decreasing/i],
  ["时滞系统", /时滞|延迟|time[- ]?delay|delay system/i],
  ["混杂系统", /混杂|混合动力|hybrid system/i],
  ["逻辑动力学", /逻辑动力|logical dynamics|boolean/i],
  ["输入状态稳定性", /\bISS\b|输入状态稳定/i],
  ["稳定性", /稳定|stability|asymptotic|exponential/i],
  ["网络系统", /网络|network|multi-agent/i],
  ["同步", /同步|synchroni[sz]/i],
  ["李雅普诺夫方法", /李雅普诺夫|lyapunov/i],
  ["半张量积", /半张量积|\bSTP\b|semi-tensor/i],
  ["脉冲系统", /脉冲|impulsive|jump condition/i],
  ["图论", /图论|graph|algebraic connectivity/i],
  ["控制理论", /控制|control theory|cyber-physical/i],
];

function metadataText(run = {}) {
  return [
    run.domain,
    run.input?.domain,
    run.input?.problem,
    run.input?.source_summary,
    ...(run.keywords || []),
    ...(run.candidate_drafts || []).map((item) => item.question),
    ...(run.candidate_scores || []).map((item) => item.question),
    ...(run.research_questions || []).map((item) => item.question),
  ]
    .filter(Boolean)
    .join(" ");
}

function isCubicCalculusProblem(text) {
  return (
    /三次多项式|cubic polynomial|x\s*(?:\^|\*\*)\s*3|x³/i.test(text) &&
    /零点|实根|根\b|导数|单调|递增|递减|zeros?|roots?|derivative|monotoni/i.test(
      text,
    )
  );
}

export function localizedDomain(run = {}) {
  const text = metadataText(run);
  if (isCubicCalculusProblem(text)) {
    return "一元多项式与初等微积分";
  }
  if (/time[- ]?delay|时滞|延迟/i.test(text) && /hybrid|混杂/i.test(text)) {
    return "时滞混杂系统与稳定性";
  }
  if (/graph|图论|谱图/i.test(text)) return "图论与网络系统";

  const domain = String(run.domain || run.input?.domain || "").trim();
  return domain && !/^[\x00-\x7F]+$/.test(domain) ? domain : "数学研究";
}

export function deriveKeywords(run = {}) {
  const text = metadataText(run);
  if (isCubicCalculusProblem(text)) {
    return ["三次多项式", "函数零点", "导数", "单调区间"];
  }

  const providedKeywords = (run.keywords || []).filter(
    (item) =>
      item && !GENERIC_LABELS.has(String(item).trim().toLowerCase()),
  );
  if (providedKeywords.length) return providedKeywords.slice(0, 6);

  const matched = KEYWORD_RULES
    .filter(([, pattern]) => pattern.test(text))
    .map(([label]) => label);
  return matched.length ? matched.slice(0, 6) : ["数学研究"];
}
