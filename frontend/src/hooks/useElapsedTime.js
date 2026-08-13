import { useEffect, useMemo, useState } from "react";

const TERMINAL_STATUSES = new Set(["completed", "failed"]);

export function parseTimeMilliseconds(value) {
  if (value instanceof Date) {
    const milliseconds = value.getTime();
    return Number.isFinite(milliseconds) ? milliseconds : null;
  }
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (!value) return null;
  const milliseconds = Date.parse(String(value));
  return Number.isFinite(milliseconds) ? milliseconds : null;
}

export function computeElapsedMilliseconds(
  startedAt,
  endedAt = null,
  now = Date.now(),
) {
  const start = parseTimeMilliseconds(startedAt);
  if (start === null) return null;
  const parsedEnd = parseTimeMilliseconds(endedAt);
  const fallbackNow = parseTimeMilliseconds(now);
  const end = parsedEnd ?? fallbackNow;
  if (end === null) return null;
  return Math.max(0, end - start);
}

export function latestTimestamp(...values) {
  let latestValue = "";
  let latestMilliseconds = null;
  for (const value of values.flat()) {
    const milliseconds = parseTimeMilliseconds(value);
    if (milliseconds === null) continue;
    if (latestMilliseconds === null || milliseconds > latestMilliseconds) {
      latestMilliseconds = milliseconds;
      latestValue = value;
    }
  }
  return latestValue;
}

export function formatElapsedTime(milliseconds) {
  const numeric = Number(milliseconds);
  if (!Number.isFinite(numeric) || numeric < 0) return "尚未记录";
  const totalSeconds = Math.floor(numeric / 1_000);
  const seconds = totalSeconds % 60;
  const totalMinutes = Math.floor(totalSeconds / 60);
  const minutes = totalMinutes % 60;
  const hours = Math.floor(totalMinutes / 60);
  const twoDigits = (value) => String(value).padStart(2, "0");
  return hours > 0
    ? `${twoDigits(hours)}:${twoDigits(minutes)}:${twoDigits(seconds)}`
    : `${twoDigits(minutes)}:${twoDigits(seconds)}`;
}

function wallSecondsToMilliseconds(value) {
  if (value === null || value === undefined || value === "") return null;
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds * 1_000 : null;
}

function fixedDurationMilliseconds(value) {
  if (value === null || value === undefined || value === "") return null;
  const milliseconds = Number(value);
  return Number.isFinite(milliseconds) && milliseconds >= 0
    ? milliseconds
    : null;
}

export function resolveRunTiming(run = {}, now = Date.now()) {
  const status = String(run.status || "");
  const terminal = TERMINAL_STATUSES.has(status);
  const executionStats =
    run.execution_stats && typeof run.execution_stats === "object"
      ? run.execution_stats
      : {};
  const startedAt =
    executionStats.started_at || run.started_at || run.created_at || "";
  const endedAt = terminal
    ? executionStats.completed_at ||
      run.completed_at ||
      run.finished_at ||
      run.updated_at ||
      ""
    : null;
  const authoritativeMilliseconds = terminal
    ? wallSecondsToMilliseconds(executionStats.wall_seconds)
    : null;
  const milliseconds =
    authoritativeMilliseconds ??
    computeElapsedMilliseconds(startedAt, endedAt, now);
  return {
    startedAt,
    endedAt,
    active: !terminal,
    fixedMilliseconds: authoritativeMilliseconds,
    milliseconds,
    formatted: formatElapsedTime(milliseconds),
    source:
      authoritativeMilliseconds !== null
        ? "execution_stats.wall_seconds"
        : "timestamps",
  };
}

export function useElapsedTime({
  startedAt,
  endedAt = null,
  active = endedAt == null,
  fixedMilliseconds = null,
  intervalMs = 1_000,
} = {}) {
  const [now, setNow] = useState(() => Date.now());
  const tick = Math.max(250, Number(intervalMs) || 1_000);
  const fixed = fixedDurationMilliseconds(fixedMilliseconds);
  const effectiveActive = Boolean(active) && fixed === null;

  useEffect(() => {
    setNow(Date.now());
    if (!effectiveActive || parseTimeMilliseconds(startedAt) === null) {
      return undefined;
    }
    const timer = window.setInterval(() => setNow(Date.now()), tick);
    return () => window.clearInterval(timer);
  }, [effectiveActive, startedAt, endedAt, tick]);

  return useMemo(() => {
    const milliseconds =
      fixed ??
      computeElapsedMilliseconds(
        startedAt,
        effectiveActive ? null : endedAt,
        now,
      );
    return {
      milliseconds,
      formatted: formatElapsedTime(milliseconds),
      active: effectiveActive,
      startedAt: parseTimeMilliseconds(startedAt),
      endedAt: effectiveActive ? null : parseTimeMilliseconds(endedAt),
    };
  }, [effectiveActive, endedAt, fixed, now, startedAt]);
}

export function useRunElapsedTime(run = {}, options = {}) {
  const timing = resolveRunTiming(run);
  return useElapsedTime({
    startedAt: timing.startedAt,
    endedAt: timing.endedAt,
    active: timing.active,
    fixedMilliseconds: timing.fixedMilliseconds,
    intervalMs: options.intervalMs,
  });
}
