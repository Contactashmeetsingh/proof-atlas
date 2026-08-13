export function scoreCandidateKey(score, fallbackIndex = 0) {
  return String(
    score?.candidate_id ||
      score?.id ||
      score?.question ||
      `candidate-${fallbackIndex + 1}`,
  );
}

export function scoreRevision(score, fallbackIndex = 0) {
  const value = Number(score?.revision);
  return Number.isFinite(value) && value >= 0
    ? Math.floor(value)
    : Math.max(0, Number(fallbackIndex) || 0);
}

export function scoreCandidateRevisionKey(score, fallbackIndex = 0) {
  const explicitRevision = Number(score?.revision);
  const identityRevision =
    Number.isFinite(explicitRevision) && explicitRevision >= 0
      ? Math.floor(explicitRevision)
      : 0;
  return `${scoreCandidateKey(score, fallbackIndex)}|revision:${identityRevision}`;
}

export function scoreEntryKey(score, index = 0) {
  return `${scoreCandidateRevisionKey(score, index)}|index:${index}`;
}

export function selectCurrentCandidateScore(scores = []) {
  const entries = (Array.isArray(scores) ? scores : []).map((score, index) => ({
    score,
    index,
    revision: scoreRevision(score, index),
  }));
  const selected = entries.filter(({ score }) => score?.selected);
  const source = selected.length ? selected : entries;
  return (
    [...source]
      .sort(
        (left, right) =>
          right.revision - left.revision || right.index - left.index,
      )
      .at(0)?.score || {}
  );
}

export function uniqueCandidateCount(scores = [], drafts = []) {
  const identities = new Set();
  (Array.isArray(scores) ? scores : []).forEach((score, index) => {
    identities.add(scoreCandidateKey(score, index));
  });
  (Array.isArray(drafts) ? drafts : []).forEach((draft, index) => {
    identities.add(scoreCandidateKey(draft, scores.length + index));
  });
  return identities.size;
}

export function scoreRevisionLabel(score, index, scores = []) {
  const candidateKey = scoreCandidateKey(score, index);
  const sameCandidate = (Array.isArray(scores) ? scores : []).filter(
    (item, itemIndex) => scoreCandidateKey(item, itemIndex) === candidateKey,
  );
  const revision = scoreRevision(score, sameCandidate.indexOf(score));
  if (score?.selected) return `正式新问题 · 第 ${revision + 1} 轮评分`;
  if (sameCandidate.length > 1 || revision > 0) {
    return `同一问题返修 · 第 ${revision + 1} 轮评分`;
  }
  return "新问题草稿 · 首轮评分";
}
