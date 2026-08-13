import { projectHistoryPayload } from "../lib/historyProjection.js";

self.onmessage = async (event) => {
  if (event.data?.type !== "load") return;
  try {
    const response = await fetch(event.data.url || "/api/runs", {
      credentials: "same-origin",
    });
    if (!response.ok) {
      throw new Error(`研究历史请求失败（${response.status}）`);
    }
    const payload = await response.json();
    const items = projectHistoryPayload(payload);
    self.postMessage({ type: "history", items });
  } catch (error) {
    self.postMessage({
      type: "error",
      message: error instanceof Error ? error.message : "研究历史读取失败",
    });
  }
};
