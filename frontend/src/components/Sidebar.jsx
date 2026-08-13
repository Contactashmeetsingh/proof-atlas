import {
  ArchiveIcon,
  ArrowClockwiseIcon,
  CheckCircleIcon,
  ClockIcon,
  PlusIcon,
  WarningIcon,
  XIcon,
} from "@phosphor-icons/react";
import { Brand } from "./Brand.jsx";

function HistoryStatus({ status, label }) {
  const verified = status === "verified" || status === "completed";
  const failed = status === "failed";
  return (
    <span
      className={`history-status ${
        verified ? "is-verified" : failed ? "is-failed" : "is-running"
      }`}
    >
      {verified ? (
        <CheckCircleIcon size={15} weight="fill" />
      ) : failed ? (
        <WarningIcon size={15} weight="fill" />
      ) : (
        <ClockIcon size={15} weight="regular" />
      )}
      {label}
    </span>
  );
}

export function Sidebar({
  history,
  activeId,
  tab,
  open,
  onClose,
  onNew,
  onRefresh,
  onSelect,
  onTabChange,
}) {
  const visibleItems =
    tab === "archive" ? history.filter((item) => item.status !== "running") : history;

  return (
    <>
      <button
        className={`sidebar-scrim ${open ? "is-open" : ""}`}
        aria-label="关闭研究历史"
        onClick={onClose}
        type="button"
      />
      <aside className={`sidebar ${open ? "is-open" : ""}`}>
        <header className="sidebar-header">
          <Brand />
          <button className="sidebar-close" type="button" onClick={onClose} aria-label="关闭侧栏">
            <XIcon size={20} />
          </button>
          <button className="gold-button new-research" type="button" onClick={onNew}>
            <PlusIcon size={18} weight="bold" />
            新建研究
          </button>
        </header>

        <div className="history-heading">
          <span>研究历史</span>
          <button className="ghost-button compact" type="button" onClick={onRefresh}>
            <ArrowClockwiseIcon size={16} />
            刷新
          </button>
        </div>

        <div className="segmented sidebar-tabs" role="tablist" aria-label="研究记录分类">
          <button
            className={tab === "history" ? "is-active" : ""}
            type="button"
            role="tab"
            aria-selected={tab === "history"}
            onClick={() => onTabChange("history")}
          >
            历史
          </button>
          <button
            className={tab === "archive" ? "is-active" : ""}
            type="button"
            role="tab"
            aria-selected={tab === "archive"}
            onClick={() => onTabChange("archive")}
          >
            <ArchiveIcon size={16} />
            归档
          </button>
        </div>

        <div className="history-list">
          {visibleItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`history-card ${activeId === item.id ? "is-active" : ""}`}
              onClick={() => onSelect(item)}
            >
              <strong>{item.title}</strong>
              <HistoryStatus status={item.status} label={item.statusLabel} />
              <span className="history-time">{item.timestamp}</span>
              {item.proofStrategyLabel && (
                <span className={`history-proof-strategy is-${item.proofStrategy}`}>
                  {item.proofStrategyLabel}
                </span>
              )}
              <span className="history-question-settings">
                <span className={`is-${item.questionDifficulty || "research"}`}>
                  {item.questionDifficultyLabel || "研究级新问题"}
                </span>
                {item.questionDirectionPrompt && <span>已设选题方向</span>}
              </span>
              {item.questionDirectionPrompt && (
                <span
                  className="history-question-direction"
                  title={item.questionDirectionPrompt}
                >
                  方向：{item.questionDirectionPrompt}
                </span>
              )}
              {item.level ? (
                <span className="history-meta">
                  问题层级：{item.level}
                  <i />
                  节点：{item.nodes}
                </span>
              ) : (
                <span className="history-summary">{item.summary}</span>
              )}
            </button>
          ))}
        </div>

        <footer className="sidebar-footer">
          <span className="service-dot" />
          本地科研引擎已连接
        </footer>
      </aside>
    </>
  );
}
