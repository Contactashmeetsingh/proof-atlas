import { useMemo } from "react";
import {
  CheckCircleIcon,
  CircleNotchIcon,
  ClockIcon,
  ListChecksIcon,
  WarningIcon,
} from "@phosphor-icons/react";
import { projectActivitySummaries } from "../lib/activityProjection.js";
import { statusForTerminalPresentation } from "../lib/runProjection.js";
import { useProgressiveList } from "../hooks/useProgressiveList.js";
import { ProgressiveHistoryControl } from "./ProgressiveHistoryControl.jsx";
import { formatChinaTime } from "./ResearchTrace.jsx";

const ACTIVE_ACTIVITY_STATUSES = new Set([
  "active",
  "awaiting_review",
  "queued",
  "repairing",
  "running",
  "started",
]);

function ActivityStatusIcon({ status }) {
  if (["passed", "verified", "completed"].includes(status)) {
    return <CheckCircleIcon size={18} weight="fill" />;
  }
  if (["failed", "verification_failed", "score_rejected"].includes(status)) {
    return <WarningIcon size={18} weight="fill" />;
  }
  if (status === "recorded") {
    return <ClockIcon size={17} weight="regular" />;
  }
  if (ACTIVE_ACTIVITY_STATUSES.has(status)) {
    return <CircleNotchIcon size={17} className="spin" />;
  }
  return <ClockIcon size={17} weight="regular" />;
}

export function ActivitySummaryPanel({ run }) {
  const activities = useMemo(
    () => projectActivitySummaries(run.trace_events || []),
    [run.trace_events],
  );
  const {
    hiddenCount,
    items: visibleActivities,
    loadMore,
    shownCount,
    totalCount,
  } = useProgressiveList(activities, {
    fromEnd: true,
    resetKey: run.id,
  });
  const latestSequence = activities.at(-1)?.displaySequence;

  return (
    <section className="activity-summary-panel" aria-live="polite">
      <header>
        <span aria-hidden="true">
          <ListChecksIcon size={22} weight="light" />
        </span>
        <div>
          <span className="section-kicker">逐步研究摘要</span>
          <h2>当前在做什么、验证什么</h2>
        </div>
        <small>共 {activities.length} 个可追溯步骤</small>
      </header>

      {activities.length ? (
        <>
          <ProgressiveHistoryControl
            hiddenCount={hiddenCount}
            loadMore={loadMore}
            noun="研究步骤"
            shownCount={shownCount}
            totalCount={totalCount}
          />
          <ol className="activity-summary-list">
            {visibleActivities.map((activity) => {
              const isCurrent =
                run.status !== "completed" &&
                run.status !== "failed" &&
                activity.displaySequence === latestSequence;
              const settledStatus = statusForTerminalPresentation(
                run.status,
                activity.statusKey,
              );
              const presentationStatus =
                !isCurrent && ACTIVE_ACTIVITY_STATUSES.has(settledStatus)
                  ? "recorded"
                  : settledStatus;
              return (
                <li
                  className={`${isCurrent ? "is-current" : ""} activity-${presentationStatus}`}
                  key={`${activity.event.id}-${activity.timestamp}-${activity.displaySequence}`}
                >
                  <span className="activity-sequence">
                    {String(activity.displaySequence).padStart(2, "0")}
                  </span>
                  <article>
                    <header>
                      <div>
                        <strong>{activity.action}</strong>
                        <small>{activity.stageLabel}</small>
                      </div>
                      <em>
                        <ActivityStatusIcon status={presentationStatus} />
                        {isCurrent
                          ? "当前步骤"
                          : presentationStatus === "recorded"
                            ? "过程记录"
                            : activity.statusLabel}
                      </em>
                    </header>
                    <p>
                      <b>对象：</b>
                      {activity.subject}
                    </p>
                    <p>
                      <b>说明：</b>
                      {activity.detail}
                    </p>
                    <time>{formatChinaTime(activity.timestamp)}</time>
                  </article>
                </li>
              );
            })}
          </ol>
        </>
      ) : (
        <p className="empty-evidence">
          研究开始后，这里会按步骤概括当前对象、动作和核验结果。
        </p>
      )}
    </section>
  );
}
