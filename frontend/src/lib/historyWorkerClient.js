import { listRuns } from "./api.js";
import { projectHistoryPayload } from "./historyProjection.js";

function abortError() {
  if (typeof DOMException === "function") {
    return new DOMException("历史读取已取消", "AbortError");
  }
  const error = new Error("历史读取已取消");
  error.name = "AbortError";
  return error;
}

async function loadOnCurrentThread(signal) {
  const payload = await listRuns({ signal });
  return projectHistoryPayload(payload);
}

/**
 * Fetch, parse and compact the legacy /api/runs response away from React's
 * main thread. A no-Worker fallback keeps tests and older browsers usable.
 */
export function loadHistoryCards({ signal, target = globalThis } = {}) {
  if (signal?.aborted) return Promise.reject(abortError());
  if (typeof target?.Worker !== "function") {
    return loadOnCurrentThread(signal);
  }

  return new Promise((resolve, reject) => {
    // Keep the browser construction in Vite's statically analyzable form so
    // the worker and all of its imports become a separate production chunk.
    const worker = target === globalThis
      ? new Worker(new URL("../workers/history.worker.js", import.meta.url), {
          name: "andy-history-loader",
          type: "module",
        })
      : new target.Worker(
          new URL("../workers/history.worker.js", import.meta.url),
          { name: "andy-history-loader", type: "module" },
        );
    let settled = false;

    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener?.("abort", handleAbort);
      worker.terminate();
      callback(value);
    };
    const handleAbort = () => finish(reject, abortError());

    worker.onmessage = (event) => {
      const message = event.data || {};
      if (message.type === "history") {
        finish(resolve, Array.isArray(message.items) ? message.items : []);
      } else if (message.type === "error") {
        finish(reject, new Error(message.message || "研究历史读取失败"));
      }
    };
    worker.onerror = () => finish(reject, new Error("研究历史后台整理失败"));
    signal?.addEventListener?.("abort", handleAbort, { once: true });
    worker.postMessage({ type: "load", url: "/api/runs" });
  });
}
