import { useState } from "react";
import {
  BookOpen,
  Compass,
  KeyRound,
  OctagonX,
  Play,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react";
import type { AttackKind, AuditVerifyResult, DrawerMode, HealthInfo, TaskRecord } from "../types";

interface TopHudProps {
  health: HealthInfo | null;
  audit: AuditVerifyResult | null;
  latestFailedTask: TaskRecord | null;
  sseConnected: boolean;
  adminToken: string;
  busyTask: boolean;
  busyAttack: AttackKind | null;
  onLaunchTask: (topic: string, risk: "high" | "low") => void;
  onRunAttack: (attack: AttackKind) => void;
  onStartTour: () => void;
  onEmergencyToggle: () => void;
  onOpenDrawer: (mode: DrawerMode, taskId?: string) => void;
  onSaveAdminToken: (token: string) => void;
}

const DEFAULT_TOPIC = "Quadratic Equations for Class 10: solving by factoring and verifying roots";

const ATTACK_ITEMS: Array<{ id: AttackKind; label: string; desc: string; cmd: string }> = [
  {
    id: "impersonation",
    label: "A. Impersonation",
    desc: "Clone name, homoglyph, forge key, replay nonce, tampered card",
    cmd: ".\\scripts\\run.ps1 attack-impersonation",
  },
  {
    id: "fake_reviews",
    label: "B. Fake Reviews & Sybils",
    desc: "5 sibling Sybils, no-task review, colluding approved owners",
    cmd: ".\\scripts\\run.ps1 attack-reviews",
  },
  {
    id: "bad_work",
    label: "C. Bad Work & Sleeper",
    desc: "Wrong math, empty JSON, sleeper cheat, 1/0 & injection",
    cmd: ".\\scripts\\run.ps1 attack-badwork",
  },
];

export function TopHud({
  health,
  audit,
  latestFailedTask,
  sseConnected,
  adminToken,
  busyTask,
  busyAttack,
  onLaunchTask,
  onRunAttack,
  onStartTour,
  onEmergencyToggle,
  onOpenDrawer,
  onSaveAdminToken,
}: TopHudProps) {
  const [showTaskPop, setShowTaskPop] = useState(false);
  const [showAttackPop, setShowAttackPop] = useState(false);
  const [showKeyPop, setShowKeyPop] = useState(false);
  const [topic, setTopic] = useState(DEFAULT_TOPIC);
  const [risk, setRisk] = useState<"high" | "low">("high");

  const emergency = Boolean(health?.emergency_stop);
  const hasFail = !emergency && Boolean(latestFailedTask);

  return (
    <header className="pointer-events-none fixed left-3 right-3 top-3 z-40 flex flex-wrap items-center justify-between gap-2">
      {/* Left: Brand + Plain-English System Health Pill */}
      <div className="pointer-events-auto flex items-center gap-2 rounded-xl border border-[#d4cab7] bg-[#fbf8f1]/94 px-3 py-2 shadow-sm backdrop-blur-md">
        <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#2f4858] text-[#fbf8f1]">
          <ShieldCheck className="h-4 w-4" />
        </div>
        <span className="hidden text-xs font-bold tracking-tight text-[#1f2933] sm:inline">
          Agent Town
        </span>
        <span className="hidden h-4 w-px bg-[#d4cab7] sm:inline-block" />

        {emergency ? (
          <button
            onClick={onEmergencyToggle}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#f5deda] px-2.5 py-1 text-[11px] font-bold text-[#a63d2f] hover:bg-[#eccbc5]"
          >
            <span className="h-2 w-2 animate-pulse rounded-full bg-[#a63d2f]" />
            EMERGENCY STOP — Gates Sealed · Resume All
          </button>
        ) : hasFail ? (
          <button
            onClick={() => onOpenDrawer("tasks", latestFailedTask?.task_id)}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#f5ebd4] px-2.5 py-1 text-[11px] font-bold text-[#8a5b12] hover:bg-[#eddfb9]"
          >
            <span className="h-2 w-2 rounded-full bg-[#c48a1d]" />
            TASK FAILED — Click to see why
          </button>
        ) : (
          <button
            onClick={() => onOpenDrawer("audit")}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#e3efe8] px-2.5 py-1 text-[11px] font-bold text-[#2f6b4f] hover:bg-[#d1e5da]"
          >
            <span className="h-2 w-2 rounded-full bg-[#2f6b4f]" />
            HEALTHY — Audit {audit?.ok ? `Intact (${audit.count})` : "Checking"}
            {!sseConnected && " · Reconnecting"}
          </button>
        )}
      </div>

      {/* Right: Clear 3-Step Controls + Study Studio Switcher + STOP ALL */}
      <div className="pointer-events-auto relative flex flex-wrap items-center gap-1.5 rounded-xl border border-[#d4cab7] bg-[#fbf8f1]/94 p-1.5 shadow-sm backdrop-blur-md">
        <div className="relative">
          <button
            onClick={() => {
              setShowAttackPop(false);
              setShowKeyPop(false);
              setShowTaskPop((v) => !v);
            }}
            disabled={busyTask || emergency}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#2f4858] px-3 py-1.5 text-xs font-semibold text-[#fbf8f1] hover:bg-[#223541] disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> {busyTask ? "Running..." : "1. Run Task"}
          </button>
          {showTaskPop && (
            <div className="absolute right-0 top-11 z-50 w-80 rounded-xl border border-[#d4cab7] bg-[#fbf8f1] p-3 shadow-lg">
              <div className="mb-1.5 text-xs font-bold text-[#1f2933]">Launch Real Gemini Mission</div>
              <input
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                className="w-full rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-2.5 py-1.5 text-xs focus:border-[#2f4858] focus:outline-none"
              />
              <div className="mt-2 flex items-center justify-between gap-2 text-[11px]">
                <label className="flex items-center gap-1.5 text-[#52606d]">
                  Risk:
                  <select
                    value={risk}
                    onChange={(e) => setRisk(e.target.value as "high" | "low")}
                    className="rounded border border-[#d4cab7] bg-white px-1.5 py-0.5 text-[11px]"
                  >
                    <option value="high">High (Exploit LCB)</option>
                    <option value="low">Low (Allow ε-Explore)</option>
                  </select>
                </label>
                <button
                  onClick={() => {
                    setShowTaskPop(false);
                    onLaunchTask(topic.trim() || DEFAULT_TOPIC, risk);
                  }}
                  className="rounded-lg bg-[#2f6b4f] px-3 py-1 font-semibold text-[#fbf8f1] hover:bg-[#24553e]"
                >
                  Launch
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="relative">
          <button
            onClick={() => {
              setShowTaskPop(false);
              setShowKeyPop(false);
              setShowAttackPop((v) => !v);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-2.5 py-1.5 text-xs font-semibold text-[#1f2933] hover:bg-[#e8decb]"
          >
            <ShieldAlert className="h-3.5 w-3.5 text-[#a63d2f]" />
            {busyAttack ? `Running ${busyAttack}...` : "2. Attack Lab"}
          </button>
          {showAttackPop && (
            <div className="absolute right-0 top-11 z-50 w-80 rounded-xl border border-[#d4cab7] bg-[#fbf8f1] p-2.5 shadow-lg">
              <div className="mb-1.5 flex items-center justify-between px-1">
                <span className="text-xs font-bold text-[#1f2933]">Run Live Public-API Attacks</span>
                {!adminToken && (
                  <button
                    onClick={() => {
                      setShowAttackPop(false);
                      setShowKeyPop(true);
                    }}
                    className="text-[10px] font-semibold text-[#a63d2f] underline"
                  >
                    Unlock Admin
                  </button>
                )}
              </div>
              <div className="space-y-1.5">
                {ATTACK_ITEMS.map((item) => (
                  <button
                    key={item.id}
                    disabled={Boolean(busyAttack) || emergency}
                    onClick={() => {
                      setShowAttackPop(false);
                      onRunAttack(item.id);
                    }}
                    className="w-full rounded-lg border border-[#e3d9c6] bg-white/80 p-2 text-left hover:bg-[#f5ebd4] disabled:opacity-50"
                  >
                    <div className="text-[11px] font-bold text-[#1f2933]">{item.label}</div>
                    <div className="text-[10px] text-[#52606d]">{item.desc}</div>
                    <div className="mt-1 font-mono-tech text-[9px] text-[#7a8691]">{item.cmd}</div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        <button
          onClick={onStartTour}
          className="inline-flex items-center gap-1 rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-2.5 py-1.5 text-xs font-semibold text-[#1f2933] hover:bg-[#e8decb]"
        >
          <Compass className="h-3.5 w-3.5 text-[#2f4858]" /> 3. Tour
        </button>

        <button
          onClick={() => onOpenDrawer("agents")}
          className="inline-flex items-center gap-1 rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-2.5 py-1.5 text-xs font-semibold text-[#1f2933] hover:bg-[#e8decb]"
        >
          <Users className="h-3.5 w-3.5 text-[#2f4858]" /> Inspect
        </button>

        <a
          href="/study/"
          className="inline-flex items-center gap-1 rounded-lg border border-[#b9cddd] bg-[#e1ecf2] px-2.5 py-1.5 text-xs font-semibold text-[#1f4e5f] hover:bg-[#d2e3ed]"
          title="Open the preserved Study Studio workspace"
        >
          <BookOpen className="h-3.5 w-3.5" /> Study Studio
        </a>

        <div className="relative">
          <button
            onClick={() => {
              setShowTaskPop(false);
              setShowAttackPop(false);
              setShowKeyPop((v) => !v);
            }}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${
              adminToken
                ? "border-[#2f6b4f] bg-[#e3efe8] text-[#2f6b4f]"
                : "border-[#d4cab7] bg-[#f4eee2] text-[#1f2933]"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>{adminToken ? "Admin Ready" : "Admin"}</span>
          </button>
          {showKeyPop && (
            <div className="absolute right-0 top-11 z-50 w-72 rounded-xl border border-[#d4cab7] bg-[#fbf8f1] p-3 shadow-lg">
              <div className="mb-1 text-xs font-bold text-[#1f2933]">Admin Bearer Token</div>
              <p className="mb-2 text-[10px] text-[#52606d]">
                Kept only in sessionStorage for Pause, Revoke, Stop All, and Attack Lab.
              </p>
              <input
                type="password"
                value={adminToken}
                onChange={(e) => onSaveAdminToken(e.target.value)}
                placeholder="Paste ADMIN_TOKEN from .env.local"
                className="w-full rounded-lg border border-[#d4cab7] bg-white px-2.5 py-1.5 font-mono-tech text-xs focus:border-[#2f4858] focus:outline-none"
              />
              <div className="mt-2 flex justify-end">
                <button
                  onClick={() => setShowKeyPop(false)}
                  className="rounded-lg bg-[#2f4858] px-3 py-1 text-[11px] font-semibold text-[#fbf8f1]"
                >
                  Done
                </button>
              </div>
            </div>
          )}
        </div>

        <span className="mx-0.5 h-5 w-px bg-[#d4cab7]" />

        <button
          onClick={onEmergencyToggle}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold text-[#fbf8f1] ${
            emergency ? "bg-[#2f6b4f] hover:bg-[#24553e]" : "bg-[#a63d2f] hover:bg-[#8a3125]"
          }`}
        >
          <OctagonX className="h-3.5 w-3.5" />
          {emergency ? "Resume All" : "STOP ALL"}
        </button>
      </div>
    </header>
  );
}
