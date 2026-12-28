import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Building2,
  Coins,
  Compass,
  Home,
  Landmark,
  LogOut,
  OctagonX,
  Scale,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Store,
  Users,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import type {
  AgentProfile,
  Mission,
  TownBuildingState,
  WorkspaceSummary,
} from "../../types/domain";
import type { PanelKind } from "../WorldHUD";

export interface NavAlertItem {
  id: string;
  severity: "critical" | "warning" | "info";
  title: string;
  detail: string;
  panel: PanelKind;
}

interface TopNavHeaderProps {
  workspace: WorkspaceSummary;
  workspaces: WorkspaceSummary[];
  userName: string;
  userEmail: string | null;
  connected: boolean;
  transportMode: "sse" | "poll";
  emergencyStopped: boolean;
  activePanel: PanelKind;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  missions: Mission[];
  agents: AgentProfile[];
  buildings: TownBuildingState[];
  alerts: NavAlertItem[];
  onSwitchWorkspace: (workspaceId: string) => void;
  onOpenPanel: (panel: PanelKind) => void;
  onSelectAgent: (agentId: string) => void;
  onEmergencyToggle: () => void;
  onLogout: () => void;
  onLogoutAll: () => void;
}

const PRIMARY_NAV: Array<{ id: PanelKind; label: string; icon: typeof Home }> = [
  { id: "none", label: "Home", icon: Home },
  { id: "civilization", label: "Civilization", icon: Building2 },
  { id: "workforce", label: "Workforce", icon: Users },
  { id: "marketplace", label: "Marketplace", icon: Store },
  { id: "trust", label: "Trust", icon: Activity },
  { id: "governance", label: "Governance", icon: Scale },
];

export function TopNavHeader({
  workspace,
  workspaces,
  userName,
  userEmail,
  connected,
  transportMode,
  emergencyStopped,
  activePanel,
  searchQuery,
  onSearchChange,
  missions,
  agents,
  buildings,
  alerts,
  onSwitchWorkspace,
  onOpenPanel,
  onSelectAgent,
  onEmergencyToggle,
  onLogout,
  onLogoutAll,
}: TopNavHeaderProps) {
  const [bellOpen, setBellOpen] = useState(false);
  const [avatarOpen, setAvatarOpen] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) {
        setBellOpen(false);
        setAvatarOpen(false);
        setSearchFocused(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setBellOpen(false);
        setAvatarOpen(false);
        setSearchFocused(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const q = searchQuery.trim().toLowerCase();
  const quickMissions = q
    ? missions.filter((m) => m.title.toLowerCase().includes(q)).slice(0, 3)
    : [];
  const quickAgents = q
    ? agents.filter((a) => a.name.toLowerCase().includes(q) || a.agent_id.toLowerCase().includes(q)).slice(0, 3)
    : [];
  const quickBuildings = q
    ? buildings.filter((b) => b.label.toLowerCase().includes(q)).slice(0, 3)
    : [];
  const hasQuickMatches =
    quickMissions.length > 0 || quickAgents.length > 0 || quickBuildings.length > 0;

  const initials = userName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((s) => s[0]?.toUpperCase() ?? "")
    .join("") || "SO";

  const criticalCount = alerts.filter((a) => a.severity === "critical").length;

  return (
    <header
      ref={rootRef}
      className="relative z-40 flex flex-wrap items-center justify-between gap-2 lg:flex-nowrap"
    >
      {/* Brand + Workspace Pill */}
      <div className="flex shrink-0 items-center gap-2 rounded-full border border-[#e2e8f0] bg-white px-2.5 py-1.5 shadow-[0_2px_10px_rgba(15,23,42,0.04)]">
        <button
          type="button"
          onClick={() => onOpenPanel("none")}
          className="flex shrink-0 items-center gap-2 rounded-full pr-1 text-left"
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#2563eb] text-white shadow-sm">
            <ShieldCheck className="h-4 w-4" />
          </span>
          <span className="text-sm font-extrabold tracking-tight text-[#0f172a]">
            SocioAI
          </span>
        </button>
        <span className="hidden h-5 w-px bg-[#e2e8f0] xl:inline-block" />
        {workspaces.length > 1 ? (
          <select
            aria-label="Switch workspace"
            value={workspace.workspace_id}
            onChange={(e) => onSwitchWorkspace(e.target.value)}
            className="hidden max-w-[140px] truncate rounded-full bg-[#f1f5f9] px-2.5 py-1 text-[11px] font-semibold text-[#334155] focus:outline-none xl:block"
          >
            {workspaces.map((ws) => (
              <option key={ws.workspace_id} value={ws.workspace_id}>
                {ws.name}
              </option>
            ))}
          </select>
        ) : (
          <span className="hidden max-w-[130px] truncate rounded-full bg-[#f1f5f9] px-2.5 py-1 text-[11px] font-semibold text-[#334155] xl:inline-block">
            {workspace.name}
          </span>
        )}
        <span
          title={connected ? `Live (${transportMode.toUpperCase()})` : "Reconnecting"}
          className={`hidden h-6 w-6 shrink-0 items-center justify-center rounded-full 2xl:inline-flex ${
            connected ? "bg-[#dcfce7] text-[#15803d]" : "bg-[#fef3c7] text-[#b45309]"
          }`}
        >
          {connected ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
        </span>
      </div>

      {/* Center Rounded Pill Navigation (Desktop) */}
      <nav
        aria-label="Primary workspace navigation"
        className="hidden shrink-0 items-center gap-0.5 rounded-full border border-[#e2e8f0] bg-white px-1.5 py-1.5 shadow-[0_2px_10px_rgba(15,23,42,0.04)] lg:flex xl:px-2"
      >
        {PRIMARY_NAV.map(({ id, label, icon: Icon }) => {
          const isActive =
            activePanel === id || (id === "trust" && activePanel === "verification");
          return (
            <button
              key={id}
              type="button"
              onClick={() => onOpenPanel(id === "none" ? "none" : activePanel === id ? "none" : id)}
              aria-current={isActive ? "page" : undefined}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1.5 text-[11.5px] font-semibold transition-colors xl:px-3 xl:text-xs ${
                isActive
                  ? "bg-[#eff6ff] text-[#2563eb]"
                  : "text-[#64748b] hover:bg-[#f8fafc] hover:text-[#0f172a]"
              }`}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" />
              <span>{label}</span>
            </button>
          );
        })}
      </nav>

      {/* Right Utility Cluster */}
      <div className="flex shrink-0 items-center gap-1.5 rounded-full border border-[#e2e8f0] bg-white p-1.5 shadow-[0_2px_10px_rgba(15,23,42,0.04)]">
        {/* Search Pill */}
        <div className="relative hidden xl:block">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#64748b]" />
          <input
            type="search"
            value={searchQuery}
            onFocus={() => setSearchFocused(true)}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search network..."
            aria-label="Search missions, agents, and buildings"
            className="w-[140px] rounded-full bg-[#f1f5f9] py-1.5 pl-8 pr-6 text-xs text-[#0f172a] placeholder-[#64748b] transition focus:w-[190px] focus:bg-[#eff6ff] focus:outline-none xl:w-[176px]"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => onSearchChange("")}
              aria-label="Clear search"
              className="absolute right-2 top-1/2 -translate-y-1/2 text-[#64748b] hover:text-[#0f172a]"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          {searchFocused && q.length > 0 && (
            <div className="absolute right-0 top-10 z-50 w-64 rounded-2xl border border-[#e2e8f0] bg-white p-2 shadow-xl">
              {!hasQuickMatches ? (
                <div className="px-2 py-3 text-center text-xs text-[#64748b]">
                  No matches for &ldquo;{searchQuery}&rdquo;
                </div>
              ) : (
                <div className="space-y-1 text-xs">
                  {quickMissions.map((m) => (
                    <button
                      key={m.mission_id}
                      type="button"
                      onClick={() => {
                        onOpenPanel("missions");
                        setSearchFocused(false);
                      }}
                      className="flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-left hover:bg-[#f1f5f9]"
                    >
                      <span className="truncate font-semibold text-[#0f172a]">{m.title}</span>
                      <span className="ml-2 shrink-0 text-[10px] text-[#2563eb]">Mission</span>
                    </button>
                  ))}
                  {quickAgents.map((a) => (
                    <button
                      key={a.agent_id}
                      type="button"
                      onClick={() => {
                        onSelectAgent(a.agent_id);
                        onOpenPanel("agents");
                        setSearchFocused(false);
                      }}
                      className="flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-left hover:bg-[#f1f5f9]"
                    >
                      <span className="truncate font-semibold text-[#0f172a]">{a.name}</span>
                      <span className="ml-2 shrink-0 text-[10px] text-[#16a34a]">Agent</span>
                    </button>
                  ))}
                  {quickBuildings.map((b) => (
                    <button
                      key={b.building_id}
                      type="button"
                      onClick={() => {
                        onOpenPanel("civilization");
                        setSearchFocused(false);
                      }}
                      className="flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-left hover:bg-[#f1f5f9]"
                    >
                      <span className="truncate font-semibold text-[#0f172a]">{b.label}</span>
                      <span className="ml-2 shrink-0 text-[10px] text-[#64748b]">Lv.{b.level}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Always-Visible Emergency Stop / Resume Control */}
        <button
          type="button"
          onClick={onEmergencyToggle}
          title={emergencyStopped ? "Resume workspace operations" : "Emergency Stop"}
          aria-label={emergencyStopped ? "Resume Town" : "Emergency Stop"}
          className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1.5 text-[11px] font-bold text-white transition ${
            emergencyStopped
              ? "bg-[#16a34a] hover:bg-[#15803d]"
              : "bg-[#dc2626] hover:bg-[#b91c1c]"
          }`}
        >
          <OctagonX className="h-3.5 w-3.5 shrink-0" />
          <span className="hidden sm:inline">
            {emergencyStopped ? "Resume" : "Stop"}
          </span>
        </button>

        {/* Notifications Bell */}
        <div className="relative">
          <button
            type="button"
            onClick={() => {
              setBellOpen((v) => !v);
              setAvatarOpen(false);
            }}
            aria-label={`Notifications (${alerts.length})`}
            aria-expanded={bellOpen}
            className="relative flex h-8 w-8 items-center justify-center rounded-full bg-[#f1f5f9] text-[#334155] transition hover:bg-[#e2e8f0]"
          >
            <Bell className="h-4 w-4" />
            {alerts.length > 0 && (
              <span
                className={`absolute right-1 top-1 flex h-2 w-2 rounded-full ring-2 ring-white ${
                  criticalCount > 0 ? "bg-[#dc2626]" : "bg-[#f59e0b]"
                }`}
              />
            )}
          </button>
          {bellOpen && (
            <div className="absolute right-0 top-10 z-50 w-72 rounded-2xl border border-[#e2e8f0] bg-white p-3 shadow-xl">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold text-[#0f172a]">Network Alerts</span>
                <span className="rounded-full bg-[#f1f5f9] px-2 py-0.5 text-[10px] font-semibold text-[#475569]">
                  {alerts.length}
                </span>
              </div>
              {alerts.length === 0 ? (
                <p className="rounded-xl bg-[#f8fafc] px-3 py-4 text-center text-xs text-[#64748b]">
                  No active alerts. Audit and verification status are nominal.
                </p>
              ) : (
                <ul className="max-h-64 space-y-1.5 overflow-y-auto">
                  {alerts.map((a) => (
                    <li key={a.id}>
                      <button
                        type="button"
                        onClick={() => {
                          onOpenPanel(a.panel);
                          setBellOpen(false);
                        }}
                        className={`w-full rounded-xl border p-2 text-left text-[11px] transition hover:brightness-95 ${
                          a.severity === "critical"
                            ? "border-[#fecaca] bg-[#fef2f2] text-[#991b1b]"
                            : a.severity === "warning"
                              ? "border-[#fde68a] bg-[#fffbeb] text-[#92400e]"
                              : "border-[#dbeafe] bg-[#eff6ff] text-[#1e40af]"
                        }`}
                      >
                        <div className="font-bold">{a.title}</div>
                        <div className="mt-0.5 opacity-85">{a.detail}</div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>

        {/* Circular Owner Avatar Menu */}
        <div className="relative">
          <button
            type="button"
            onClick={() => {
              setAvatarOpen((v) => !v);
              setBellOpen(false);
            }}
            aria-label={`Account menu for ${userName}`}
            aria-expanded={avatarOpen}
            className="flex h-8 w-8 items-center justify-center rounded-full bg-[#2563eb] text-[11px] font-bold text-white ring-2 ring-[#dbeafe] transition hover:bg-[#1d4ed8]"
          >
            {initials}
          </button>
          {avatarOpen && (
            <div className="absolute right-0 top-10 z-50 w-60 rounded-2xl border border-[#e2e8f0] bg-white p-2 shadow-xl">
              <div className="border-b border-[#f1f5f9] px-2.5 pb-2 pt-1">
                <div className="truncate text-xs font-bold text-[#0f172a]">{userName}</div>
                <div className="truncate text-[10.5px] text-[#64748b]">
                  {userEmail ?? workspace.role} · {workspace.role}
                </div>
              </div>
              <div className="space-y-0.5 py-1.5 text-xs">
                {[
                  { id: "town_hall" as PanelKind, label: "Town Hall & Settings", icon: Landmark },
                  { id: "resources" as PanelKind, label: "Resource Ledger", icon: Coins },
                  { id: "missions" as PanelKind, label: "Missions & Timeline", icon: Sparkles },
                  { id: "agents" as PanelKind, label: "Agent Directory", icon: Users },
                  { id: "discovery" as PanelKind, label: "Discovery Plaza", icon: Compass },
                  { id: "security" as PanelKind, label: "Security Gate Lab", icon: ShieldAlert },
                ].map(({ id, label, icon: Icon }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => {
                      onOpenPanel(id);
                      setAvatarOpen(false);
                    }}
                    className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left font-medium text-[#334155] hover:bg-[#f1f5f9] hover:text-[#0f172a]"
                  >
                    <Icon className="h-3.5 w-3.5 text-[#64748b]" />
                    <span>{label}</span>
                  </button>
                ))}
                <a
                  href="/study/"
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 font-medium text-[#1d4ed8] hover:bg-[#eff6ff]"
                >
                  <BookOpen className="h-3.5 w-3.5" />
                  <span>Study Studio (/study/)</span>
                </a>
              </div>
              <div className="space-y-0.5 border-t border-[#f1f5f9] pt-1.5 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setAvatarOpen(false);
                    onLogout();
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left font-semibold text-[#334155] hover:bg-[#f1f5f9]"
                >
                  <LogOut className="h-3.5 w-3.5" /> Sign out
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAvatarOpen(false);
                    onLogoutAll();
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left font-semibold text-[#dc2626] hover:bg-[#fef2f2]"
                >
                  <LogOut className="h-3.5 w-3.5" /> Sign out all devices
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
