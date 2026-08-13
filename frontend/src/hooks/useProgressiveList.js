import { useCallback, useEffect, useMemo, useState } from "react";
import {
  DEFAULT_PROGRESSIVE_BATCH_SIZE,
  nextProgressiveCount,
  progressiveListWindow,
} from "../lib/progressiveList.js";

export function useProgressiveList(
  items,
  {
    batchSize = DEFAULT_PROGRESSIVE_BATCH_SIZE,
    fromEnd = false,
    resetKey = "",
  } = {},
) {
  const [windowState, setWindowState] = useState(() => ({
    count: batchSize,
    key: resetKey,
  }));
  const visibleCount =
    windowState.key === resetKey ? windowState.count : batchSize;
  const window = useMemo(
    () => progressiveListWindow(items, visibleCount, { fromEnd }),
    [fromEnd, items, visibleCount],
  );

  useEffect(() => {
    setWindowState((current) =>
      current.key === resetKey && current.count === batchSize
        ? current
        : { count: batchSize, key: resetKey },
    );
  }, [batchSize, resetKey]);

  const loadMore = useCallback(() => {
    setWindowState((current) => {
      const currentCount = current.key === resetKey ? current.count : batchSize;
      return {
        count: nextProgressiveCount(currentCount, items.length, batchSize),
        key: resetKey,
      };
    });
  }, [batchSize, items.length, resetKey]);

  return {
    ...window,
    batchSize,
    loadMore,
  };
}
