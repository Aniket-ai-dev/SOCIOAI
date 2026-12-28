import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Pause,
  Play,
  ShieldAlert,
  ShieldCheck,
  Square,
  X,
  XCircle,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import { agentHealthState, BUILDING_INFO, isQuarantinedAgent } from "../narrator";
import type {
  AgentProfile,
  AttackRunResponse,
  AuditVerifyResult,
  BuildingStatus,
  DecisionLog,
  DrawerMode,
  LiveEvent,
  ReputationEvent,
  TaskRecord,
} from "../types";

interface SlideDrawerProps {
  open: boolean;
  mode: DrawerMode;
  onModeChange: (m: DrawerMode) => void;
  onClose: () => void;
  agents: AgentProfile[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
  selectedBuildingId: string | null;
  buildingStatuses: Record<string, BuildingStatus>;
  buildingLastEvent: Record<string, LiveEvent | undefined>;
  decisions: DecisionLog[];
  tasks: TaskRecord[];
  focusedTaskId: string | null;
  audit: AuditVerifyResult | null;
  attackOutput: AttackRunResponse | null;
  busyAttack: string | null;
  adminToken: string;
  onRefresh: () => void;
  onError: (msg: string) => void;
}

export function SlideDrawer({
  open,
  mode,
  onModeChange,
  onClose,
  agents,
  selectedAgentId,
  onSelectAgent,
  selectedBuildingId,
  buildingStatuses,
  buildingLastEvent,
  decisions,
  tasks,
  focusedTaskId,
  audit,
  attackOutput,
  busyAttack,
  adminToken,
  onRefresh,
  onError,
}: SlideDrawerProps) {
  const [agentFilter, setAgentFilter] = useState<"all" | "core" | "quarantine">("all");
  const [taskFilter, setTaskFilter] = useState<"lessons" | "attacks" | "all">("lessons");
  const [history, setHistory] = useState<ReputationEvent[]>([]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (selectedBuildingId === "quarantine" && mode === "building") {
      setAgentFilter("quarantine");
    }
  }, [selectedBuildingId, mode]);

  const selectedAgent = agents.find((a) => a.agent_id === selectedAgentId) ?? agents[0] ?? null;

  useEffect(() => {
    if (!selectedAgent || !open) return;
    api
      .repHistory(selectedAgent.agent_id)
      .then(setHistory)
      .catch(() => setHistory([]));
  }, [open, selectedAgent?.agent_id, selectedAgent?.reputation.mean, selectedAgent?.reputation.beta]);

  if (!open) return null;

  const quarantinedAgents = agents.filter(isQuarantinedAgent);
  const coreAgents = agents.filter((a) => !isQuarantinedAgent(a));
  const shownAgents =
    agentFilter === "quarantine"
      ? quarantinedAgents
      : agentFilter === "core"
        ? coreAgents
        : agents;

  const lessonTasks = tasks.filter((t) => t.kind === "lesson");
  const attackTasks = tasks.filter((t) => t.kind !== "lesson");
  const shownTasks =
    taskFilter === "lessons"
      ? lessonTasks
      : taskFilter === "attacks"
        ? attackTasks
        : tasks;

  const runAdmin = async (path: string, body?: Record<string, unknown>) => {
    if (!adminToken) {
      onError("Click Admin in the top bar and paste ADMIN_TOKEN first.");
      return;
    }
    try {
      await api.adminAction(path, adminToken, body);
      onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    }
  };

  const navItems: Array<{ id: DrawerMode; label: string }> = [
    { id: "agents", label: `Agents (${agents.length})` },
    { id: "discovery", label: `Logs (${decisions.length})` },
    { id: "tasks", label: `Tasks (${tasks.length})` },
    { id: "trust", label: "Trust" },
    { id: "audit", label: "Audit" },
    { id: "attack", label: "Lab" },
  ];

  const chartData = [
    { label: "prior", mean: 0.5, lcb: 0.214 },
    ...history.map((h, i) => ({
      label: `#${i + 1}`,
      mean: Number(h.mean_after.toFixed(4)),
      lcb: Number(h.lcb_after.toFixed(4)),
    })),
  ];

  const bMeta = selectedBuildingId ? BUILDING_INFO[selectedBuildingId] : null;
  const bStatus = selectedBuildingId ? (buildingStatuses[selectedBuildingId] ?? "OK") : "OK";
  const bEvt = selectedBuildingId ? buildingLastEvent[selectedBuildingId] : undefined;

  return (
    <aside className="fixed bottom-3 right-3 top-[68px] z-40 flex w-[min(94vw,430px)] flex-col overflow-hidden rounded-2xl border border-[#d4cab7] bg-[#fbf8f1]/97 shadow-2xl backdrop-blur-md">
      <div className="flex items-center justify-between border-b border-[#d4cab7] bg-[#ede5d4] px-3 py-2">
        <div className="flex flex-wrap gap-1">
          {navItems.map((item) => (
            <button
              key={item.id}
              onClick={() => onModeChange(item.id)}
              className={`rounded-md px-2 py-1 text-[11px] font-semibold transition-colors ${
                mode === item.id
                  ? "bg-[#2f4858] text-[#fbf8f1]"
                  : "text-[#52606d] hover:bg-[#e1d7c4] hover:text-[#1f2933]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
        <button
          onClick={onClose}
          className="rounded-lg p-1 text-[#52606d] hover:bg-[#dfd5c0] hover:text-[#1f2933]"
          aria-label="Close drawer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="campus-scroll flex-1 overflow-y-auto p-3.5 text-xs">
        {mode === "building" && bMeta && (
          <div className="space-y-3">
            <div className="rounded-xl border border-[#d4cab7] bg-white p-3.5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-[#1f2933]">{bMeta.name}</h3>
                <span
                  className={`rounded-full px-2 py-0.5 font-mono-tech text-[10px] font-bold ${
                    bStatus === "BLOCKED"
                      ? "bg-[#f5deda] text-[#a63d2f]"
                      : bStatus === "WARNING"
                        ? "bg-[#f5ebd4] text-[#8a5b12]"
                        : "bg-[#e3efe8] text-[#2f6b4f]"
                  }`}
                >
                  {bStatus}
                </span>
              </div>
              <p className="mt-2 leading-relaxed text-[#334e68]">{bMeta.purpose}</p>
              <p className="mt-2 rounded-lg bg-[#f4eee2] p-2 text-[11px] font-medium text-[#1f2933]">
                {bMeta.plainTip}
              </p>
              <div className="mt-3 border-t border-[#e7dfd0] pt-2">
                <div className="text-[10px] font-bold uppercase tracking-wide text-[#52606d]">
                  Latest Real Event
                </div>
                <div className="mt-1 font-mono-tech text-[10.5px] text-[#334e68]">
                  {bEvt
                    ? `${bEvt.event_type} · ${JSON.stringify(bEvt.data).slice(0, 140)}`
                    : "No live SSE event recorded for this building yet during this session."}
                </div>
              </div>
            </div>

            {selectedBuildingId === "quarantine" && (
              <div className="space-y-1.5">
                <div className="text-[11px] font-bold text-[#1f2933]">
                  All Quarantined / Overflow Agents ({quarantinedAgents.length})
                </div>
                {quarantinedAgents.map((a) => (
                  <button
                    key={a.agent_id}
                    onClick={() => {
                      onSelectAgent(a.agent_id);
                      onModeChange("agents");
                    }}
                    className="flex w-full items-center justify-between rounded-lg border border-[#dfd6c4] bg-white px-3 py-2 text-left hover:bg-[#f4eee2]"
                  >
                    <span className="font-semibold">{a.name}</span>
                    <span className="font-mono-tech text-[10px] text-[#52606d]">
                      {a.status} · μ={a.reputation.mean.toFixed(2)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {mode === "agents" && (
          <div className="space-y-3">
            <div className="flex gap-1.5">
              {(
                [
                  ["all", `All (${agents.length})`],
                  ["core", `Core (${coreAgents.length})`],
                  ["quarantine", `Quarantine (${quarantinedAgents.length})`],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  onClick={() => setAgentFilter(k)}
                  className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold ${
                    agentFilter === k ? "bg-[#2f4858] text-[#fbf8f1]" : "bg-[#ede5d4] text-[#52606d]"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="max-h-56 space-y-1 overflow-y-auto pr-1">
              {shownAgents.map((a) => {
                const h = agentHealthState(a);
                const sel = selectedAgent?.agent_id === a.agent_id;
                return (
                  <button
                    key={a.agent_id}
                    onClick={() => onSelectAgent(a.agent_id)}
                    className={`w-full rounded-lg border px-2.5 py-1.5 text-left ${
                      sel
                        ? "border-[#2f4858] bg-[#f0eae0]"
                        : "border-[#e3d9c6] bg-white hover:bg-[#f7f2e8]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-semibold text-[#1f2933]">
                        {h === "verified" ? "✓ " : h === "locked" ? "🔒 " : "! "}
                        {a.name}
                      </span>
                      <span className="font-mono-tech text-[10px] font-semibold text-[#334e68]">
                        μ={a.reputation.mean.toFixed(2)}
                      </span>
                    </div>
                    <div className="text-[10px] text-[#52606d]">
                      owner: {a.owner_id} · {a.status} · {a.skills.join(", ")}
                    </div>
                  </button>
                );
              })}
            </div>

            {selectedAgent && (
              <div className="rounded-xl border border-[#d4cab7] bg-[#f4eee2] p-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-[#1f2933]">{selectedAgent.name}</div>
                    <div className="font-mono-tech text-[10px] text-[#52606d]">
                      {selectedAgent.agent_id}
                    </div>
                  </div>
                  {selectedAgent.verified_identity ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#e3efe8] px-2 py-0.5 text-[10px] font-bold text-[#2f6b4f]">
                      <ShieldCheck className="h-3 w-3" /> Verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#f5deda] px-2 py-0.5 text-[10px] font-bold text-[#a63d2f]">
                      <ShieldAlert className="h-3 w-3" /> Unverified
                    </span>
                  )}
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-1 text-[11px]">
                  <dt className="text-[#52606d]">Owner</dt>
                  <dd className="font-medium">{selectedAgent.owner_display_name}</dd>
                  <dt className="text-[#52606d]">Beta (α, β)</dt>
                  <dd className="font-mono-tech">
                    ({selectedAgent.reputation.alpha.toFixed(2)},{" "}
                    {selectedAgent.reputation.beta.toFixed(2)})
                  </dd>
                  <dt className="text-[#52606d]">Mean / LCB</dt>
                  <dd className="font-mono-tech">
                    {selectedAgent.reputation.mean.toFixed(3)} /{" "}
                    {selectedAgent.reputation.lcb.toFixed(3)}
                  </dd>
                  <dt className="text-[#52606d]">Verified W/L</dt>
                  <dd className="font-mono-tech">
                    {selectedAgent.reputation.verified_passes} pass /{" "}
                    {selectedAgent.reputation.verified_failures} fail
                  </dd>
                </dl>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {selectedAgent.status === "active" && (
                    <button
                      onClick={() =>
                        runAdmin(`/api/agents/${selectedAgent.agent_id}/pause`, {
                          reason: "Paused via Agent Town",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-[#9c6a1c] bg-[#f5ebd4] px-2.5 py-1 font-semibold text-[#7a5214]"
                    >
                      <Pause className="h-3 w-3" /> Pause
                    </button>
                  )}
                  {selectedAgent.status === "paused" && (
                    <button
                      onClick={() =>
                        runAdmin(`/api/agents/${selectedAgent.agent_id}/resume`, {
                          reason: "Resumed via Agent Town",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-[#2f6b4f] bg-[#e3efe8] px-2.5 py-1 font-semibold text-[#2f6b4f]"
                    >
                      <Play className="h-3 w-3" /> Resume
                    </button>
                  )}
                  {selectedAgent.status !== "revoked" && (
                    <button
                      onClick={() =>
                        runAdmin(`/api/agents/${selectedAgent.agent_id}/revoke`, {
                          reason: "Revoked via Agent Town",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-[#a63d2f] bg-[#f5deda] px-2.5 py-1 font-semibold text-[#a63d2f]"
                    >
                      <XCircle className="h-3 w-3" /> Revoke
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {mode === "discovery" && (
          <div className="space-y-2.5">
            {decisions.length === 0 ? (
              <p className="rounded-lg border border-dashed border-[#d4cab7] p-4 text-center text-[#52606d]">
                No discovery logs yet. Launch a 3-agent task to watch Beta LCB selection live.
              </p>
            ) : (
              decisions.map((d) => (
                <div key={d.decision_id} className="rounded-xl border border-[#d4cab7] bg-white p-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold uppercase text-[#2f4858]">
                      {d.stage} · {d.required_skill}
                    </span>
                    <span className="rounded bg-[#e3efe8] px-1.5 py-0.5 font-mono-tech text-[10px] font-bold text-[#2f6b4f]">
                      {d.mode}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-[#334e68]">{d.reason}</p>
                  <div className="mt-1.5 space-y-1">
                    {d.candidates.slice(0, 6).map((c) => (
                      <div
                        key={c.agent_id}
                        className={`flex items-center justify-between rounded px-2 py-1 font-mono-tech text-[9.5px] ${
                          c.agent_id === d.selected_agent_id
                            ? "bg-[#e3efe8] font-bold text-[#1f3b2e]"
                            : c.eligible
                              ? "bg-[#f4eee2] text-[#334e68]"
                              : "bg-[#f7ecea] text-[#8d3327]"
                        }`}
                      >
                        <span className="truncate">{c.name}</span>
                        <span className="ml-2 shrink-0">
                          {c.eligible ? `LCB ${c.lcb.toFixed(2)}` : c.excluded_reason}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {mode === "tasks" && (
          <div className="space-y-2.5">
            <div className="flex gap-1.5">
              {(
                [
                  ["lessons", `Lessons (${lessonTasks.length})`],
                  ["attacks", `Attacks & Canaries (${attackTasks.length})`],
                  ["all", `All (${tasks.length})`],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  onClick={() => setTaskFilter(k)}
                  className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold ${
                    taskFilter === k ? "bg-[#2f4858] text-[#fbf8f1]" : "bg-[#ede5d4] text-[#52606d]"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            {taskFilter === "attacks" && (
              <p className="rounded-lg bg-[#e3efe8] px-2.5 py-1.5 text-[10.5px] text-[#24553e]">
                Note: <strong>failed</strong> rows with <strong>0 tokens</strong> mean Attack C /
                canary checks <strong>caught</strong> a cheater!
              </p>
            )}

            {shownTasks.length === 0 ? (
              <p className="rounded-lg border border-dashed border-[#d4cab7] p-4 text-center text-[#52606d]">
                No matching tasks in this view.
              </p>
            ) : (
              shownTasks.map((t) => (
                <div
                  key={t.task_id}
                  className={`rounded-xl border bg-white p-2.5 ${
                    focusedTaskId === t.task_id
                      ? "border-[#2f4858] ring-2 ring-[#2f4858]/20"
                      : "border-[#d4cab7]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold text-[#1f2933]">{t.topic}</div>
                      <div className="font-mono-tech text-[10px] text-[#52606d]">
                        {t.task_id} · {t.kind} · {t.tokens_used} tokens
                      </div>
                    </div>
                    <div className="flex items-center gap-1">
                      {t.status === "running" && (
                        <button
                          onClick={() =>
                            runAdmin(`/api/tasks/${t.task_id}/stop`, { reason: "Human stop" })
                          }
                          className="inline-flex items-center gap-1 rounded border border-[#a63d2f] bg-[#f5deda] px-2 py-0.5 text-[10px] font-bold text-[#a63d2f]"
                        >
                          <Square className="h-2.5 w-2.5" /> Stop
                        </button>
                      )}
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono-tech text-[10px] font-bold ${
                          t.status === "completed"
                            ? "bg-[#e3efe8] text-[#2f6b4f]"
                            : t.status === "running"
                              ? "bg-[#e1ecf2] text-[#2f4858]"
                              : "bg-[#f5deda] text-[#a63d2f]"
                        }`}
                      >
                        {t.kind !== "lesson" && t.status === "failed" ? "blocked" : t.status}
                      </span>
                    </div>
                  </div>
                  {t.error_text && (
                    <p className="mt-1.5 rounded bg-[#f7ecea] p-1.5 font-mono-tech text-[10px] text-[#a63d2f]">
                      {t.error_text}
                    </p>
                  )}
                  {t.result?.verification?.per_problem && (
                    <div className="mt-2 space-y-1">
                      {t.result.verification.per_problem.map((pp) => (
                        <div
                          key={pp.problem_id}
                          className="rounded bg-[#f4eee2] p-1.5 font-mono-tech text-[10px]"
                        >
                          <div className="font-bold">{pp.equation}</div>
                          <div>
                            Writer [{pp.writer_check.claimed.join(", ")}] · Solver [
                            {pp.solver_check.claimed.join(", ")}]
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {mode === "trust" && selectedAgent && (
          <div className="space-y-3">
            <div className="rounded-xl border border-[#d4cab7] bg-white p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="font-bold text-[#1f2933]">Trust Curve · {selectedAgent.name}</span>
                <span className="font-mono-tech text-[10px] text-[#52606d]">
                  μ={selectedAgent.reputation.mean.toFixed(3)}
                </span>
              </div>
              <div className="h-44 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e3d9c6" />
                    <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#52606d" }} />
                    <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#52606d" }} />
                    <Tooltip />
                    <Line
                      type="monotone"
                      dataKey="mean"
                      stroke="#2f6b4f"
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                    <Line
                      type="monotone"
                      dataKey="lcb"
                      stroke="#2f4858"
                      strokeWidth={1.75}
                      strokeDasharray="4 3"
                      dot={{ r: 2 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="space-y-1">
              {history
                .slice(-10)
                .reverse()
                .map((ev) => (
                  <div
                    key={ev.event_id}
                    className="rounded-lg bg-white px-2.5 py-1.5 font-mono-tech text-[10px]"
                  >
                    <span
                      className={
                        ev.delta_beta > 0
                          ? "font-bold text-[#a63d2f]"
                          : "font-bold text-[#2f6b4f]"
                      }
                    >
                      {ev.delta_beta > 0
                        ? `-β ${ev.delta_beta.toFixed(1)}`
                        : `+α ${ev.delta_alpha.toFixed(2)}`}
                    </span>{" "}
                    → {ev.mean_after.toFixed(3)} · {ev.reason}
                  </div>
                ))}
            </div>
          </div>
        )}

        {mode === "audit" && (
          <div className="space-y-3">
            <div className="rounded-xl border border-[#d4cab7] bg-white p-3.5">
              <div className="flex items-center justify-between">
                <span className="font-bold text-[#1f2933]">SHA-256 Hash-Chained Audit Log</span>
                {audit?.ok ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#e3efe8] px-2 py-0.5 font-mono-tech text-[10px] font-bold text-[#2f6b4f]">
                    <CheckCircle2 className="h-3 w-3" /> INTACT ({audit.count})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#f5deda] px-2 py-0.5 font-mono-tech text-[10px] font-bold text-[#a63d2f]">
                    <XCircle className="h-3 w-3" /> BROKEN
                  </span>
                )}
              </div>
              {audit && (
                <div className="mt-2 break-all rounded bg-[#f4eee2] p-2 font-mono-tech text-[10px] text-[#52606d]">
                  head: {audit.head_hash}
                </div>
              )}
              <button
                onClick={onRefresh}
                className="mt-2.5 rounded-lg bg-[#2f4858] px-3 py-1.5 text-[11px] font-semibold text-[#fbf8f1]"
              >
                Re-verify Chain
              </button>
            </div>
          </div>
        )}

        {mode === "attack" && (
          <div className="space-y-2.5">
            {busyAttack && (
              <div className="rounded-xl border border-[#dfc999] bg-[#f5ebd4] p-3 text-xs font-semibold text-[#805510]">
                Running real attack script `{busyAttack}` against the public HTTP API... watch South
                Gate!
              </div>
            )}
            {attackOutput ? (
              <div className="rounded-xl border border-[#d4cab7] bg-[#1f2933] p-3 text-[#f4eee2]">
                <div className="mb-2 flex items-center justify-between text-[11px] font-bold">
                  <span>{attackOutput.attack.toUpperCase()} Report</span>
                  <span className="font-mono-tech text-[#5be39d]">
                    exit {attackOutput.exit_code}
                  </span>
                </div>
                <pre className="campus-scroll max-h-[60vh] overflow-auto whitespace-pre-wrap font-mono-tech text-[9.5px] leading-relaxed">
                  {attackOutput.output}
                </pre>
              </div>
            ) : (
              !busyAttack && (
                <p className="rounded-lg border border-dashed border-[#d4cab7] p-4 text-center text-[#52606d]">
                  Choose an attack from <strong>2. Attack Lab</strong> in the top bar to run the
                  real CLI script against this live server and watch bandits bounce off South Gate.
                </p>
              )
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
