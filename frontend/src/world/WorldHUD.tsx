import {
  Activity,
  Briefcase,
  Building2,
  Home,
  Minimize2,
  OctagonX,
  Plus,
  Scale,
  Store,
  Users,
} from "lucide-react";
import type { WorkspaceSummary } from "../types/domain";

export type PanelKind =
  | "none"
  | "town_hall"
  | "civilization"
  | "resources"
  | "marketplace"
  | "workforce"
  | "discovery"
  | "composer"
  | "missions"
  | "agents"
  | "verification"
  | "trust"
  | "governance"
  | "security";

interface WorldHUDProps {
  workspace: WorkspaceSummary;
  userName: string;
  agentCount: number;
  activeMissionCount: number;
  connected: boolean;
  transportMode: "sse" | "poll";
  emergencyStopped: boolean;
  activePanel: PanelKind;
  onOpenPanel: (panel: PanelKind) => void;
  onEmergencyToggle: () => void;
  onExitFullscreen: () => void;
}

/** Compact floating HUD shown strictly when the user expands the Phaser world to fullscreen. */
export function WorldHUD({
  workspace,
  agentCount,
  activeMissionCount,
  emergencyStopped,
  activePanel,
  onOpenPanel,
  onEmergencyToggle,
  onExitFullscreen,
}: WorldHUDProps) {
  return (
    <>
      <div className="pointer-events-none fixed left-4 right-4 top-4 z-[60] flex items-center justify-between gap-2">
        <div className="pointer-events-auto flex items-center gap-2.5 rounded-full border border-[#e2e8f0] bg-white/95 px-3.5 py-2 shadow-md backdrop-blur-md">
          <span className="h-2.5 w-2.5 rounded-full bg-[#2563eb]" />
          <span className="text-xs font-bold text-[#0f172a]">{workspace.name}</span>
          <span className="hidden text-[11px] text-[#64748b] sm:inline">
            {agentCount} agents · {activeMissionCount} active
          </span>
        </div>

        <div className="pointer-events-auto flex items-center gap-2">
          <button
            type="button"
            onClick={onEmergencyToggle}
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-xs font-bold text-white shadow-md ${
              emergencyStopped
                ? "bg-[#16a34a] hover:bg-[#15803d]"
                : "bg-[#dc2626] hover:bg-[#b91c1c]"
            }`}
          >
            <OctagonX className="h-3.5 w-3.5" />
            <span>{emergencyStopped ? "Resume" : "Stop"}</span>
          </button>
          <button
            type="button"
            onClick={onExitFullscreen}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e2e8f0] bg-white/95 px-3.5 py-2 text-xs font-semibold text-[#0f172a] shadow-md hover:bg-[#eff6ff] hover:text-[#2563eb]"
          >
            <Minimize2 className="h-3.5 w-3.5" />
            <span>Exit Map</span>
          </button>
        </div>
      </div>

      <div className="pointer-events-none fixed bottom-4 left-1/2 z-[60] -translate-x-1/2">
        <button
          type="button"
          onClick={() => onOpenPanel(activePanel === "composer" ? "none" : "composer")}
          disabled={emergencyStopped}
          className="pointer-events-auto inline-flex items-center gap-2 rounded-full bg-[#2563eb] px-5 py-2.5 text-sm font-bold text-white shadow-lg transition hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Plus className="h-4 w-4" />
          <span>{emergencyStopped ? "Workspace Paused" : "New Mission"}</span>
        </button>
      </div>
    </>
  );
}

/** Sticky compact bottom tab bar used exclusively on small viewports (< lg). */
export function MobileBottomNav({
  activePanel,
  onOpenPanel,
}: {
  activePanel: PanelKind;
  onOpenPanel: (panel: PanelKind) => void;
}) {
  const items: Array<{ id: PanelKind; label: string; icon: typeof Home }> = [
    { id: "none", label: "Home", icon: Home },
    { id: "civilization", label: "Town", icon: Building2 },
    { id: "workforce", label: "Work", icon: Briefcase },
    { id: "marketplace", label: "Market", icon: Store },
    { id: "trust", label: "Trust", icon: Activity },
    { id: "governance", label: "Gov", icon: Scale },
    { id: "agents", label: "Agents", icon: Users },
  ];

  return (
    <nav
      aria-label="Mobile workspace navigation"
      className="fixed bottom-2.5 left-2.5 right-2.5 z-40 flex items-center justify-between gap-0.5 rounded-full border border-[#e2e8f0] bg-white/96 p-1.5 shadow-[0_8px_28px_rgba(15,23,42,0.12)] backdrop-blur-md lg:hidden"
    >
      {items.map(({ id, label, icon: Icon }) => {
        const active =
          activePanel === id || (id === "trust" && activePanel === "verification");
        return (
          <button
            key={id}
            type="button"
            onClick={() => onOpenPanel(id === "none" ? "none" : activePanel === id ? "none" : id)}
            aria-current={active ? "page" : undefined}
            className={`flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-full py-1 text-[9.5px] font-semibold transition ${
              active ? "bg-[#eff6ff] text-[#2563eb]" : "text-[#64748b]"
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            <span className="truncate">{label}</span>
          </button>
        );
      })}
    </nav>
  );
}
