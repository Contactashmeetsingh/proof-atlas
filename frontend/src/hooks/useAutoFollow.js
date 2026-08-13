import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

export const DEFAULT_BOTTOM_THRESHOLD = 32;

export function distanceFromBottom(metrics) {
  if (!metrics) return Number.POSITIVE_INFINITY;
  const scrollHeight = Number(metrics.scrollHeight);
  const scrollTop = Number(metrics.scrollTop);
  const clientHeight = Number(metrics.clientHeight);
  if (![scrollHeight, scrollTop, clientHeight].every(Number.isFinite)) {
    return Number.POSITIVE_INFINITY;
  }
  return Math.max(0, scrollHeight - scrollTop - clientHeight);
}

export function isNearBottom(
  metrics,
  threshold = DEFAULT_BOTTOM_THRESHOLD,
) {
  const numericThreshold = Math.max(0, Number(threshold) || 0);
  return distanceFromBottom(metrics) <= numericThreshold;
}

export function scrollElementToBottom(element, behavior = "auto") {
  if (!element) return false;
  const top = Number(element.scrollHeight) || 0;
  if (typeof element.scrollTo === "function") {
    try {
      element.scrollTo({ top, behavior });
      return true;
    } catch {
      // Older WebViews may only support positional scrollTo.
      try {
        element.scrollTo(0, top);
        return true;
      } catch {
        // Fall back to assigning scrollTop below.
      }
    }
  }
  try {
    element.scrollTop = top;
    return true;
  } catch {
    return false;
  }
}

function scheduleFrame(callback) {
  if (
    typeof window !== "undefined" &&
    typeof window.requestAnimationFrame === "function"
  ) {
    const frame = window.requestAnimationFrame(callback);
    return () => window.cancelAnimationFrame(frame);
  }
  callback();
  return undefined;
}

export function useAutoFollow({
  followKey,
  resetKey,
  enabled = true,
  threshold = DEFAULT_BOTTOM_THRESHOLD,
  behavior = "auto",
} = {}) {
  const containerRef = useRef(null);
  const followingRef = useRef(true);
  const [isFollowing, setIsFollowing] = useState(true);

  const setFollowing = useCallback((next) => {
    const normalized = Boolean(next);
    followingRef.current = normalized;
    setIsFollowing(normalized);
  }, []);

  const scrollToLatest = useCallback(
    (nextBehavior = behavior) =>
      scrollElementToBottom(containerRef.current, nextBehavior),
    [behavior],
  );

  const resumeFollowing = useCallback(
    (nextBehavior = behavior) => {
      setFollowing(true);
      return scrollToLatest(nextBehavior);
    },
    [behavior, scrollToLatest, setFollowing],
  );

  const pauseFollowing = useCallback(() => setFollowing(false), [setFollowing]);

  const onScroll = useCallback(
    (event) => {
      const element = event?.currentTarget || containerRef.current;
      setFollowing(isNearBottom(element, threshold));
    },
    [setFollowing, threshold],
  );

  useLayoutEffect(() => {
    setFollowing(true);
    if (!enabled) return undefined;
    return scheduleFrame(() => scrollElementToBottom(containerRef.current, behavior));
  }, [behavior, enabled, resetKey, setFollowing]);

  useLayoutEffect(() => {
    if (!enabled || !followingRef.current) return undefined;
    return scheduleFrame(() => scrollElementToBottom(containerRef.current, behavior));
  }, [behavior, enabled, followKey]);

  return {
    containerRef,
    isFollowing,
    onScroll,
    pauseFollowing,
    resumeFollowing,
    scrollToLatest,
  };
}
