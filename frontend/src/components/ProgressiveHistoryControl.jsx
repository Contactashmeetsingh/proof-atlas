export function ProgressiveHistoryControl({
  hiddenCount,
  loadMore,
  noun = "记录",
  shownCount,
  totalCount,
}) {
  if (!hiddenCount) return null;

  return (
    <button
      className="history-load-more"
      type="button"
      onClick={loadMore}
      aria-label={`加载更早${noun}，尚有 ${hiddenCount} 条`}
    >
      <span>加载更早{noun}</span>
      <small>
        已显示 {shownCount} / {totalCount} 条
      </small>
    </button>
  );
}
