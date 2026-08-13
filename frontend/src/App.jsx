import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ListIcon } from "@phosphor-icons/react";
import { Brand } from "./components/Brand.jsx";
import { DetailDialog } from "./components/DetailDialog.jsx";
import { Sidebar } from "./components/Sidebar.jsx";
import {
  demoHistory,
  demoReport,
  demoRunForId,
  demoWorkbench,
} from "./data/demo.js";
import {
  createRun,
  getRun,
  normalizeRun,
  pauseRun,
  retryRun,
  resumeRun,
  submitGuidance,
  submitScoreReview,
  subscribeToRun,
} from "./lib/api.js";
import { proofPlansFromEvent } from "./lib/proofPlanProjection.js";
import {
  projectHistoryItem,
  reconcileProjectedHistory,
  scheduleIdleWork,
  storeBoundedRunDetail,
} from "./lib/historyProjection.js";
import { loadHistoryCards } from "./lib/historyWorkerClient.js";
import { mergeRunSnapshot, runIdentity } from "./lib/runProjection.js";
import { IntakeView } from "./views/IntakeView.jsx";
import { ReportView } from "./views/ReportView.jsx";
import { WorkbenchView } from "./views/WorkbenchView.jsx";

function initialScreen() {
  const requested = new URLSearchParams(window.location.search).get("view");
  return ["intake", "workbench", "report"].includes(requested) ? requested : "intake";
}

export function App() {
  const startingScreen = useMemo(initialScreen, []);
  const initialRun = useMemo(
    () => (startingScreen === "report" ? demoReport : demoWorkbench),
    [startingScreen],
  );
  const [screen, setScreen] = useState(startingScreen);
  const [activeRun, setActiveRun] = useState(initialRun);
  const [history, setHistory] = useState(demoHistory);
  const [historyTab, setHistoryTab] = useState("history");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState(null);
  const [interactionPending, setInteractionPending] = useState(false);
  const [interactionError, setInteractionError] = useState("");
  const [guidancePending, setGuidancePending] = useState(false);
  const [guidanceError, setGuidanceError] = useState("");
  const [retryStreamRunId, setRetryStreamRunId] = useState("");
  const runCacheRef = useRef(
    new Map(initialRun?.id ? [[String(initialRun.id), initialRun]] : []),
  );
  const activeRunRef = useRef(initialRun);
  const activeRunIdRef = useRef(runIdentity(initialRun));
  const selectionRequestRef = useRef(0);
  const historyRequestRef = useRef(null);
  const historyLoadedRef = useRef(false);

  const mergeIntoRunCache = useCallback((incoming) => {
    const incomingId = runIdentity(incoming);
    if (!incomingId) return incoming;
    if (runCacheRef.current.get(incomingId) === incoming) return incoming;
    const merged = mergeRunSnapshot(
      runCacheRef.current.get(incomingId),
      incoming,
    );
    storeBoundedRunDetail(runCacheRef.current, incomingId, merged, {
      preserveIds: [activeRunIdRef.current],
    });
    return merged;
  }, []);

  const commitRunForId = useCallback(
    (runId, incoming) => {
      if (!runId || runIdentity(incoming) !== runId) return null;
      const merged = mergeIntoRunCache(incoming);
      if (activeRunIdRef.current === runId) {
        activeRunRef.current = merged;
        setActiveRun(merged);
      }
      return merged;
    },
    [mergeIntoRunCache],
  );

  const navigate = useCallback((nextScreen, run) => {
    const requestedRun = run === undefined ? activeRunRef.current : run;
    const nextRun = requestedRun ? mergeIntoRunCache(requestedRun) : null;
    setScreen(nextScreen);
    activeRunRef.current = nextRun;
    activeRunIdRef.current = runIdentity(nextRun);
    if (nextRun) setActiveRun(nextRun);
    setSidebarOpen(false);
    const url = new URL(window.location.href);
    url.searchParams.set("view", nextScreen);
    window.history.replaceState({}, "", url);
  }, [mergeIntoRunCache]);

  const refreshHistory = useCallback(async () => {
    historyRequestRef.current?.abort();
    const controller = new AbortController();
    historyRequestRef.current = controller;
    try {
      const cards = await loadHistoryCards({ signal: controller.signal });
      if (controller.signal.aborted || historyRequestRef.current !== controller) {
        return;
      }
      setHistory((previous) =>
        reconcileProjectedHistory(cards, previous, demoHistory),
      );
      historyLoadedRef.current = true;
    } catch (requestError) {
      if (requestError?.name === "AbortError") return;
      // The three realistic demo records remain available when the local API
      // has not been started yet.
    } finally {
      if (historyRequestRef.current === controller) {
        historyRequestRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    const cancelIdle = scheduleIdleWork(() => {
      if (!historyLoadedRef.current && !historyRequestRef.current) {
        refreshHistory();
      }
    }, window);
    return () => {
      cancelIdle();
      historyRequestRef.current?.abort();
    };
  }, [refreshHistory]);

  useEffect(() => {
    const selectedRunId = runIdentity(activeRun);
    const retryStreamRequested = retryStreamRunId === selectedRunId;
    if (
      screen !== "workbench" ||
      !activeRun?.id ||
      String(activeRun.id).startsWith("demo-") ||
      activeRun.status === "completed" ||
      (activeRun.status === "failed" && !retryStreamRequested)
    ) {
      return undefined;
    }

    const subscribedRunId = runIdentity(activeRun);
    let cancelled = false;
    let refreshTimer;
    const refreshSnapshot = async () => {
      try {
        const snapshot = normalizeRun(await getRun(subscribedRunId));
        if (cancelled) return;
        const merged = commitRunForId(subscribedRunId, snapshot);
        if (!merged) return;
        if (retryStreamRunId === subscribedRunId) {
          setRetryStreamRunId("");
        }
        setHistory((items) => [
          projectHistoryItem(merged),
          ...items.filter((item) => item.id !== merged.id),
        ]);
        if (
          merged.status === "completed" &&
          activeRunIdRef.current === subscribedRunId
        ) {
          navigate("report", merged);
        }
      } catch {
        // A transient refresh failure should not close the live workbench.
      }
    };

    const unsubscribe = subscribeToRun(subscribedRunId, {
      onEvent: (event) => {
        const summary = event.summary || {};
        const proofPlans = proofPlansFromEvent(event);
        const candidateDrafts =
          summary.candidate_drafts || summary.candidates || [];
        const candidateScores = summary.scores?.length
          ? summary.scores
          : summary.score
            ? [summary.score]
            : [];
        const routeExploration =
          summary.exploration ||
          summary.route_exploration ||
          summary.proof_route_exploration ||
          (event.event_type === "route_exploration"
            ? {
                exploration_id: summary.exploration_id || "",
                question_id: summary.question_id || "",
                status: event.status || summary.status || "running",
                selected_route_id: summary.selected_route_id || "",
                selection_reason: summary.selection_reason || "",
              }
            : null);
        const initialStage = String(event.stage || "").startsWith("initial_");
        const liveInitial =
          initialStage && summary.final_answer_available
            ? {
                answer: summary.final_answer || "",
                proof: summary.final_proof || "",
                methods: summary.final_methods || [],
                answer_origin: summary.answer_origin || "generated",
                verification: {
                  passed:
                    summary.verification_passed ??
                    summary.passed ??
                    true,
                  summary:
                    summary.verification_conclusion ||
                    summary.reasoning_conclusion ||
                    "",
                },
              }
            : {};
        commitRunForId(subscribedRunId, {
          id: subscribedRunId,
          current_stage:
            event.stage || activeRunRef.current?.current_stage || "research",
          status: event.run_status || activeRunRef.current?.status || "running",
          updated_at: event.ts || event.timestamp || "",
          initial: liveInitial,
          sources: Array.isArray(summary.sources) ? summary.sources : [],
          candidate_drafts: Array.isArray(candidateDrafts)
            ? candidateDrafts
            : [],
          candidate_scores: candidateScores,
          research_questions: Array.isArray(summary.research_questions)
            ? summary.research_questions
            : [],
          proof_graph_schema_version:
            summary.proof_graph_schema_version ||
            (proofPlans.length ? "v1" : ""),
          proof_plans: proofPlans,
          proof_strategy:
            summary.proof_strategy ||
            activeRunRef.current?.proof_strategy ||
            activeRunRef.current?.input?.proof_strategy ||
            "dag",
          effective_proof_strategy:
            summary.effective_proof_strategy ||
            activeRunRef.current?.effective_proof_strategy ||
            "",
          override_reason:
            summary.override_reason ||
            activeRunRef.current?.override_reason ||
            "",
          route_exploration:
            routeExploration || {},
          route_explorations:
            summary.route_explorations ||
            summary.proof_route_explorations ||
            (routeExploration ? [routeExploration] : []),
          trace_events: [event],
        });
        window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(refreshSnapshot, 240);
      },
      onCompleted: refreshSnapshot,
      onFailed: (event) => {
        setRetryStreamRunId((current) =>
          current === subscribedRunId ? "" : current,
        );
        commitRunForId(subscribedRunId, {
          id: subscribedRunId,
          status: "failed",
          current_stage:
            event.stage || activeRunRef.current?.current_stage || "research",
          updated_at: event.ts || event.timestamp || "",
          trace_events: [event],
        });
        refreshSnapshot();
      },
      onDisconnect: () => {
        window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(refreshSnapshot, 900);
      },
    });

    return () => {
      cancelled = true;
      window.clearTimeout(refreshTimer);
      unsubscribe();
    };
  }, [
    activeRun?.id,
    activeRun?.status,
    commitRunForId,
    navigate,
    retryStreamRunId,
    screen,
  ]);

  const handleCreate = async (values) => {
    setSubmitting(true);
    setError("");
    try {
      const created = mergeIntoRunCache(
        normalizeRun(await createRun(values)),
      );
      setHistory((items) => [
        projectHistoryItem(created),
        ...items.filter((item) => item.id !== created.id),
      ]);
      navigate("workbench", created);
    } catch (requestError) {
      setError(requestError.message || "无法创建研究任务，请检查本地服务。");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSelectHistory = async (item) => {
    const requestToken = ++selectionRequestRef.current;
    setRetryStreamRunId("");
    setInteractionError("");
    if (String(item.id).startsWith("demo-")) {
      navigate(item.screen, demoRunForId(item.id));
      return;
    }
    const cached = runCacheRef.current.get(String(item.id));
    if (cached) {
      navigate(cached.status === "completed" ? "report" : "workbench", cached);
    }
    try {
      const run = mergeIntoRunCache(normalizeRun(await getRun(item.id)));
      if (requestToken !== selectionRequestRef.current) return;
      navigate(run.status === "completed" ? "report" : "workbench", run);
    } catch (requestError) {
      if (requestToken !== selectionRequestRef.current) return;
      setError(requestError.message);
      navigate("intake", null);
    }
  };

  const runInteraction = async (requestAction, { onSuccess } = {}) => {
    if (!activeRun?.id || String(activeRun.id).startsWith("demo-")) return;
    const runId = runIdentity(activeRun);
    setInteractionPending(true);
    setInteractionError("");
    try {
      const snapshot = commitRunForId(
        runId,
        normalizeRun(await requestAction(runId)),
      );
      if (!snapshot) return;
      setHistory((items) => [
        projectHistoryItem(snapshot),
        ...items.filter((item) => item.id !== snapshot.id),
      ]);
      onSuccess?.(snapshot, runId);
    } catch (requestError) {
      setInteractionError(requestError.message || "研究控制请求失败。");
    } finally {
      setInteractionPending(false);
    }
  };

  const handlePause = () => runInteraction(pauseRun);
  const handleResume = () => runInteraction(resumeRun);
  const handleRetry = () =>
    runInteraction(retryRun, {
      onSuccess: (snapshot, runId) => {
        setRetryStreamRunId(runId);
        if (screen !== "workbench") navigate("workbench", snapshot);
      },
    });
  const handleGuidance = async (prompt) => {
    if (!activeRun?.id || String(activeRun.id).startsWith("demo-")) return;
    const runId = runIdentity(activeRun);
    setGuidancePending(true);
    setGuidanceError("");
    try {
      const snapshot = commitRunForId(
        runId,
        normalizeRun(await submitGuidance(runId, prompt)),
      );
      if (!snapshot) return;
      setHistory((items) => [
        projectHistoryItem(snapshot),
        ...items.filter((item) => item.id !== snapshot.id),
      ]);
    } catch (requestError) {
      setGuidanceError(requestError.message || "追加引导提交失败。");
    } finally {
      setGuidancePending(false);
    }
  };
  const handleScoreReview = ({ action, feedback, candidateIds }) =>
    runInteraction((runId) =>
      submitScoreReview(runId, {
        action,
        feedback,
        candidateIds,
      }),
    );
  const handleNew = () => {
    selectionRequestRef.current += 1;
    setRetryStreamRunId("");
    setInteractionError("");
    navigate("intake", null);
  };

  return (
    <div className="app-shell">
      <Sidebar
        history={history}
        activeId={screen === "intake" ? "" : activeRun?.id}
        tab={historyTab}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onNew={handleNew}
        onRefresh={refreshHistory}
        onSelect={handleSelectHistory}
        onTabChange={setHistoryTab}
      />

      <div className="app-main">
        <header className="mobile-header">
          <button type="button" onClick={() => setSidebarOpen(true)} aria-label="打开研究历史">
            <ListIcon size={23} />
          </button>
          <Brand />
          <button className="mobile-new" type="button" onClick={handleNew}>
            新建
          </button>
        </header>

        {screen === "intake" && (
          <IntakeView submitting={submitting} error={error} onSubmit={handleCreate} />
        )}
        {screen === "workbench" && (
          <WorkbenchView
            run={activeRun || demoWorkbench}
            interactionPending={interactionPending}
            interactionError={interactionError}
            guidancePending={guidancePending}
            guidanceError={guidanceError}
            onPause={handlePause}
            onResume={handleResume}
            onRetry={handleRetry}
            onGuidance={handleGuidance}
            onScoreReview={handleScoreReview}
            onOpenReport={() => navigate("report", activeRun)}
            onOpenDetail={setDetail}
          />
        )}
        {screen === "report" && (
          <ReportView
            run={activeRun || demoReport}
            onBackToResearch={() => navigate("workbench", activeRun)}
            onOpenDetail={setDetail}
          />
        )}
      </div>

      <DetailDialog detail={detail} onClose={() => setDetail(null)} />
    </div>
  );
}
