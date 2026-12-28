import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, SSE_EVENT_TYPES } from "./api";
import { GuidedTour } from "./components/GuidedTour";
import { QuestBanner } from "./components/QuestBanner";
import { SlideDrawer } from "./components/SlideDrawer";
import { TopHud } from "./components/TopHud";
import { TownCanvas, type TownCanvasHandle } from "./components/TownCanvas";
import { buildInitialQuest, narrateLiveEvent } from "./narrator";
import type {
  AgentProfile,
  AttackKind,
  AttackRunResponse,
  AuditVerifyResult,
  BuildingStatus,
  DecisionLog,
  DrawerMode,
  HealthInfo,
  LiveEvent,
  QuestState,
  QuestTarget,
  TaskRecord,
} from "./types";

const TOUR_STORAGE_KEY = "agentnet_tour_seen_v1";

function mapEventToBuilding(evt: LiveEvent): string | null {
  switch (evt.event_type) {
    case "agent.registered":
    case "owner.approved":
    case "owner.revoked":
      return "hall";
    case "discovery.decision":
      return "plaza";
    case "security.rejected":
      return "gate";
    case "task.verified":
    case "task.failed":
      return "verifier";
    case "task.stage": {
      const st = String(evt.data.stage ?? "");
      if (st === "plan") return "planner";
      if (st === "write") return "writer";
      if (st === "solve") return "solver";
      if (st === "verify") return "verifier";
      return null;
    }
    default:
      return null;
  }
}

export default function App() {
  const canvasRef = useRef<TownCanvasHandle | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [agents, setAgents] = useState<AgentProfile[]>([]);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [decisions, setDecisions] = useState<DecisionLog[]>([]);
  const [audit, setAudit] = useState<AuditVerifyResult | null>(null);
  const [latestEvent, setLatestEvent] = useState<LiveEvent | null>(null);
  const [liveQuest, setLiveQuest] = useState<QuestState | null>(null);
  const [buildingLastEvent, setBuildingLastEvent] = useState<Record<string, LiveEvent | undefined>>({});
  const [sseConnected, setSseConnected] = useState(false);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerMode, setDrawerMode] = useState<DrawerMode>("agents");
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [selectedBuildingId, setSelectedBuildingId] = useState<string | null>(null);
  const [focusedTaskId, setFocusedTaskId] = useState<string | null>(null);

  const [tourOpen, setTourOpen] = useState<boolean>(
    () => localStorage.getItem(TOUR_STORAGE_KEY) !== "1",
  );
  const [adminToken, setAdminToken] = useState<string>(
    () => sessionStorage.getItem("agentnet_admin_token") || "",
  );
  const [busyTask, setBusyTask] = useState(false);
  const [busyAttack, setBusyAttack] = useState<AttackKind | null>(null);
  const [attackOutput, setAttackOutput] = useState<AttackRunResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [h, ag, tk, dc, au] = await Promise.all([
        api.health(),
        api.agents(),
        api.tasks(),
        api.decisions(),
        api.auditVerify(),
      ]);
      setHealth(h);
      setAgents(ag);
      setTasks(tk);
      setDecisions(dc);
      setAudit(au);
      setSelectedAgentId((prev) => prev ?? ag[0]?.agent_id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const agentsRef = useRef(agents);
  agentsRef.current = agents;
  const pollCursorRef = useRef<number>(-1);
  const [usePolling, setUsePolling] = useState<boolean>(
    () => import.meta.env.VITE_EVENT_MODE === "poll",
  );

  useEffect(() => {
    if (health?.serverless) setUsePolling(true);
  }, [health?.serverless]);

  const handleIncomingEvent = useCallback(
    (evt: LiveEvent) => {
      setLatestEvent(evt);
      setLiveQuest(narrateLiveEvent(evt, agentsRef.current));
      const bId = mapEventToBuilding(evt);
      if (bId) {
        setBuildingLastEvent((prev) => ({ ...prev, [bId]: evt }));
      }
      refreshAll();
    },
    [refreshAll],
  );

  useEffect(() => {
    if (usePolling) {
      let stopped = false;
      const tick = async () => {
        try {
          const res = await api.pollEvents(pollCursorRef.current);
          if (stopped) return;
          setSseConnected(true);
          pollCursorRef.current = res.latest_seq;
          for (const evt of res.events) {
            handleIncomingEvent(evt);
          }
        } catch {
          if (!stopped) setSseConnected(false);
        }
      };
      void tick();
      const timer = window.setInterval(() => void tick(), 2000);
      return () => {
        stopped = true;
        window.clearInterval(timer);
      };
    }

    const es = new EventSource("/api/events");
    let failedCount = 0;
    es.onopen = () => {
      failedCount = 0;
      setSseConnected(true);
    };
    es.onerror = () => {
      failedCount += 1;
      setSseConnected(false);
      // Serverless hosts without shared SSE memory fall back cleanly to DB polling.
      if (failedCount >= 2) {
        es.close();
        setUsePolling(true);
      }
    };

    const onEvt = (type: string): EventListener => (rawEvent: Event) => {
      const msg = rawEvent as MessageEvent<string>;
      try {
        const parsed = JSON.parse(msg.data) as Record<string, unknown>;
        const evt: LiveEvent = {
          event_id: Number(msg.lastEventId) || Date.now(),
          event_type: type,
          data: parsed,
          created_at: String(parsed.created_at ?? new Date().toISOString()),
        };
        handleIncomingEvent(evt);
      } catch {
        // Ignore keepalive frames
      }
    };

    const listeners: Array<[string, EventListener]> = SSE_EVENT_TYPES.map((t) => [t, onEvt(t)]);
    for (const [t, fn] of listeners) es.addEventListener(t, fn);
    return () => {
      for (const [t, fn] of listeners) es.removeEventListener(t, fn);
      es.close();
    };
  }, [usePolling, handleIncomingEvent]);

  const latestFailedTask = useMemo(
    () => tasks.find((t) => t.kind === "lesson" && t.status === "failed") ?? null,
    [tasks],
  );

  const buildingStatuses = useMemo<Record<string, BuildingStatus>>(() => {
    const gateEvt = buildingLastEvent.gate;
    const anyFailed = tasks.some((t) => t.status === "failed" && t.kind === "lesson");
    const quarantinedCount = agents.filter((a) => a.status !== "active" || !a.verified_identity).length;
    return {
      hall: audit && !audit.ok ? "BLOCKED" : "OK",
      plaza: "OK",
      planner: "OK",
      writer: "OK",
      solver: "OK",
      verifier: anyFailed ? "WARNING" : "OK",
      gate: gateEvt?.event_type === "security.rejected" ? "BLOCKED" : "OK",
      quarantine: quarantinedCount > 0 ? "WARNING" : "OK",
    };
  }, [audit, buildingLastEvent.gate, tasks, agents]);

  const activeQuest = useMemo(
    () => liveQuest ?? buildInitialQuest(health, tasks, decisions, audit, agents),
    [liveQuest, health, tasks, decisions, audit, agents],
  );

  const saveAdminToken = (val: string) => {
    setAdminToken(val);
    if (val) sessionStorage.setItem("agentnet_admin_token", val);
    else sessionStorage.removeItem("agentnet_admin_token");
  };

  const closeTour = () => {
    localStorage.setItem(TOUR_STORAGE_KEY, "1");
    setTourOpen(false);
  };

  const handleLaunchTask = async (topic: string, risk: "high" | "low") => {
    setBusyTask(true);
    setError(null);
    if (health?.serverless) {
      setLiveQuest({
        tone: "blue",
        stepLabel: "Running",
        message: `Running 3-agent team live on "${topic.slice(0, 64)}" (usually ~15–30s)...`,
        target: { mode: "tasks" },
      });
    }
    try {
      await api.launchTask(topic, risk, adminToken || undefined);
      refreshAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(
        msg.includes("HTTP 429")
          ? `Rate limit reached — ${msg.replace(/^HTTP 429:\s*/, "")}`
          : msg,
      );
    } finally {
      setBusyTask(false);
    }
  };

  const handleRunAttack = async (attack: AttackKind) => {
    if (!adminToken) {
      setError("Click the Key icon in the top bar and paste ADMIN_TOKEN to run Attack Lab.");
      return;
    }
    setBusyAttack(attack);
    setError(null);
    setAttackOutput(null);
    setDrawerMode("attack");
    setDrawerOpen(true);
    try {
      const res = await api.runAttack(attack, adminToken);
      setAttackOutput(res);
      refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAttack(null);
    }
  };

  const handleEmergencyToggle = async () => {
    if (!adminToken) {
      setError("Click the Key icon in the top bar and paste ADMIN_TOKEN to use STOP ALL / Resume.");
      return;
    }
    setError(null);
    try {
      const path = health?.emergency_stop ? "/api/control/resume" : "/api/control/emergency-stop";
      await api.adminAction(path, adminToken, { reason: "Toggled from Top HUD" });
      refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const openFromQuest = (target: QuestTarget) => {
    if (target.agentId) setSelectedAgentId(target.agentId);
    if (target.buildingId) setSelectedBuildingId(target.buildingId);
    if (target.taskId) setFocusedTaskId(target.taskId);
    setDrawerMode(target.mode);
    setDrawerOpen(true);
  };

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#5e933b]">
      {/* Full-Viewport 2D Minecraft-Style Agent Town */}
      <TownCanvas
        ref={canvasRef}
        agents={agents}
        buildingStatuses={buildingStatuses}
        emergencyStopped={Boolean(health?.emergency_stop)}
        selectedAgentId={selectedAgentId}
        latestEvent={latestEvent}
        onSelectAgent={(id) => {
          setSelectedAgentId(id);
          setDrawerMode("agents");
          setDrawerOpen(true);
        }}
        onSelectBuilding={(bId) => {
          setSelectedBuildingId(bId);
          setDrawerMode("building");
          setDrawerOpen(true);
        }}
      />

      {/* Slim Floating Top HUD */}
      <TopHud
        health={health}
        audit={audit}
        latestFailedTask={latestFailedTask}
        sseConnected={sseConnected}
        adminToken={adminToken}
        busyTask={busyTask}
        busyAttack={busyAttack}
        onLaunchTask={handleLaunchTask}
        onRunAttack={handleRunAttack}
        onStartTour={() => setTourOpen(true)}
        onEmergencyToggle={handleEmergencyToggle}
        onOpenDrawer={(mode, taskId) => {
          if (taskId) setFocusedTaskId(taskId);
          setDrawerMode(mode);
          setDrawerOpen(true);
        }}
        onSaveAdminToken={saveAdminToken}
      />

      {/* Subtle Floating Error Toast */}
      {error && (
        <div className="fixed left-1/2 top-[72px] z-50 flex w-[min(92vw,540px)] -translate-x-1/2 items-center justify-between gap-3 rounded-xl border border-[#dfb7b0] bg-[#fbf8f1] px-3.5 py-2 text-xs text-[#a63d2f] shadow-lg">
          <span className="truncate font-medium">{error}</span>
          <button onClick={() => setError(null)} className="shrink-0 font-bold underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Bottom-Center RPG Quest / Narrator Bar */}
      <QuestBanner quest={activeQuest} drawerOpen={drawerOpen} onViewDetails={openFromQuest} />

      {/* Slide-Over Inspector Drawer (Closed by Default!) */}
      <SlideDrawer
        open={drawerOpen}
        mode={drawerMode}
        onModeChange={setDrawerMode}
        onClose={() => setDrawerOpen(false)}
        agents={agents}
        selectedAgentId={selectedAgentId}
        onSelectAgent={setSelectedAgentId}
        selectedBuildingId={selectedBuildingId}
        buildingStatuses={buildingStatuses}
        buildingLastEvent={buildingLastEvent}
        decisions={decisions}
        tasks={tasks}
        focusedTaskId={focusedTaskId}
        audit={audit}
        attackOutput={attackOutput}
        busyAttack={busyAttack}
        adminToken={adminToken}
        onRefresh={refreshAll}
        onError={setError}
      />

      {/* 5-Step Interactive Spotlight Guided Tour */}
      <GuidedTour
        open={tourOpen}
        getBuildingRect={(id) => canvasRef.current?.getBuildingRect(id) ?? null}
        onClose={closeTour}
      />
    </div>
  );
}
