export const DEFAULT_PROGRESSIVE_BATCH_SIZE = 50;

function normalizedBatchSize(value) {
  const size = Math.floor(Number(value));
  return Number.isFinite(size) && size > 0
    ? size
    : DEFAULT_PROGRESSIVE_BATCH_SIZE;
}

export function progressiveListWindow(
  items = [],
  visibleCount = DEFAULT_PROGRESSIVE_BATCH_SIZE,
  { fromEnd = false } = {},
) {
  const source = Array.isArray(items) ? items : [];
  const requestedCount = normalizedBatchSize(visibleCount);
  const shownCount = Math.min(source.length, requestedCount);
  const start = fromEnd ? source.length - shownCount : 0;

  return {
    items: source.slice(start, start + shownCount),
    shownCount,
    hiddenCount: Math.max(0, source.length - shownCount),
    totalCount: source.length,
  };
}

export function nextProgressiveCount(
  currentCount,
  totalCount,
  batchSize = DEFAULT_PROGRESSIVE_BATCH_SIZE,
) {
  const safeCurrent = Math.max(0, Math.floor(Number(currentCount)) || 0);
  const safeTotal = Math.max(0, Math.floor(Number(totalCount)) || 0);
  return Math.min(safeTotal, safeCurrent + normalizedBatchSize(batchSize));
}
