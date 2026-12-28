import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Maximize2, Plus, Sparkles, X } from "lucide-react";
import { AgentDirectoryPanel } from "../features/agents/AgentDirectoryPanel";
import { CivilizationPanel } from "../features/civilization/CivilizationPanel";
import { DiscoveryPanel } from "../features/discovery/DiscoveryPanel";
import { ResourcesPanel } from "../features/economy/ResourcesPanel";
import { GovernancePanel } from "../features/governance/GovernancePanel";
import { MarketplacePanel } from "../features/marketplace/MarketplacePanel";
import { MissionComposer } from "../features/missions/MissionComposer";
import { MissionTimeline } from "../features/missions/MissionTimeline";
import { TownSettingsPanel } from "../features/owner-control/TownSettingsPanel";
import { TrustChecksPanel } from "../features/reputation/TrustChecksPanel";
import { SecurityLabPanel } from "../features/security/SecurityLabPanel";
import { WorkforcePanel } from "../features/workforce/WorkforcePanel";
import { socioApi } from "../services/api";
import type {
  AttackScenario,
  BuildingStatus,
  EmergencyStopResponse,
  SecurityLabResult,
  TaskCategory,
  WorldInteraction,
} from "../types/domain";
import { buildWeeklyActivityBuckets } from "../world/components/activityMetrics";
import { CivilizationReportCard } from "../world/components/CivilizationReportCard";
import { NetworkAreasGrid } from "../world/components/NetworkAreasGrid";
import { ResourceTreasuryCard } from "../world/components/ResourceTreasuryCard";
import { TopNavHeader, type NavAlertItem } from "../world/components/TopNavHeader";
import { WeeklyActivityCard } from "../world/components/WeeklyActivityCard";
import { TownCanvas } from "../world/TownCanvas";
import { MobileBottomNav, WorldHUD, type PanelKind } from "../world/WorldHUD";
import { useAuth } from "./providers/AuthProvider";
import { useEvents } from "./providers/EventProvider";
import { useWorkspace } from "./providers/WorkspaceProvider";

const WIDE_PANELS: PanelKind[] = [
  "trust",
  "verification",
  "civilization",
  "resources",
  "marketplace",
  "workforce",
  "governance",
];

const PANEL_TITLES: Record<Exclude<PanelKind, "none">, string> = {
  town_hall: "Town Hall · Workspace & Settings",
  civilization: "Civilization · Buildings & Occupancy",
  resources: "Economy · Double-Entry Ledger & XP",
  marketplace: "Marketplace · Agreements & Escrow",
  workforce: "Workforce · Capacity, Matching & DAG",
  discovery: "Discovery Plaza · Beta LCB Logs",
  composer: "New Mission · Ask Your Network",
  missions: "Workshop · Missions & Verification",
  agents: "Agents · Cryptographic Directory",
  verification: "Verification Tower & Trust",
  trust: "Trust Observatory",
  governance: "Governance · Policies & Network",
  security: "Security Gate · Isolated Sandbox Lab",
};

export function WorldPage() {
  const { user, preferences, logout, logoutAll, linkFirebaseToken, updatePreferences } = useAuth();
  const { workspaces, activeWorkspace, selectWorkspace, refreshWorkspaces } = useWorkspace();
  const { connected, transportMode, latestEvent } = useEvents();
  const qc = useQueryClient();

  const [panel, setPanel] = useState<PanelKind>("none");
  const [mapFullscreen, setMapFullscreen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [composerBusy, setComposerBusy] = useState(false);
  const [missionBusyId, setMissionBusyId] = useState<string | null>(null);
  const [labBusy, setLabBusy] = useState<AttackScenario | null>(null);
  const [labResult, setLabResult] = useState<SecurityLabResult | null>(null);
  const [stopReport, setStopReport] = useState<EmergencyStopResponse | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const wsId = activeWorkspace?.workspace_id ?? null;

  const worldQuery = useQuery({
    queryKey: ["worldState", wsId],
    queryFn: () => socioApi.worldState(wsId),
    enabled: Boolean(wsId),
  });

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => socioApi.health(),
    staleTime: 60_000,
  });

  const townQuery = useQuery({
    queryKey: ["town", wsId],
    queryFn: () => socioApi.town(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const resourcesQuery = useQuery({
    queryKey: ["resources", wsId],
    queryFn: () => socioApi.resources(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const contributionsQuery = useQuery({
    queryKey: ["contributions", wsId],
    queryFn: () => socioApi.contributions(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const trustOverviewQuery = useQuery({
    queryKey: ["trustOverview", wsId],
    queryFn: () => socioApi.trustOverview(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const trustReceiptsQuery = useQuery({
    queryKey: ["trustReceipts", wsId],
    queryFn: () => socioApi.trustReceipts(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const marketplaceQuery = useQuery({
    queryKey: ["marketplaceOverview", wsId],
    queryFn: () => socioApi.marketplaceOverview(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const workforceQuery = useQuery({
    queryKey: ["workforceAgents", wsId],
    queryFn: () => socioApi.workforceAgents(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const governanceProposalsQuery = useQuery({
    queryKey: ["governanceProposals", wsId],
    queryFn: () => socioApi.governanceProposals(wsId!),
    enabled: Boolean(wsId),
    staleTime: 30_000,
  });

  const decisionsQuery = useQuery({
    queryKey: ["decisions"],
    queryFn: () => socioApi.decisions(),
    enabled: panel === "discovery",
  });

  const agents = worldQuery.data?.agents ?? [];
  const missions = worldQuery.data?.missions ?? [];
  const emergencyStopped = Boolean(
    worldQuery.data?.global_emergency_stop || worldQuery.data?.workspace?.emergency_stop,
  );
  const auditOk = worldQuery.data?.audit_ok ?? true;
  const auditCount = worldQuery.data?.audit_count ?? 0;

  const activeMissionCount = missions.filter((m) =>
    ["queued", "running", "verifying", "awaiting_approval"].includes(m.status),
  ).length;
  const pendingApprovalCount = missions.filter((m) => m.status === "awaiting_approval").length;
  const failedMissionCount = missions.filter((m) => m.status === "failed").length;

  const canManage =
    activeWorkspace?.role === "owner" || activeWorkspace?.role === "admin";

  const buildingStatuses = useMemo<Record<string, BuildingStatus>>(() => {
    const anyFailed = failedMissionCount > 0;
    const anyRunning = missions.some((m) => m.status === "running" || m.status === "verifying");
    return {
      town_hall: auditOk ? "OK" : "BLOCKED",
      discovery_plaza: "OK",
      workshop: anyRunning ? "ACTIVE" : "OK",
      verification_tower: anyFailed ? "WARNING" : "OK",
      security_gate: emergencyStopped ? "BLOCKED" : "OK",
    };
  }, [auditOk, failedMissionCount, missions, emergencyStopped]);

  const weeklyBuckets = useMemo(
    () =>
      buildWeeklyActivityBuckets({
        receipts: trustReceiptsQuery.data ?? [],
        missions,
        contributions: contributionsQuery.data?.events ?? [],
      }),
    [trustReceiptsQuery.data, missions, contributionsQuery.data?.events],
  );

  const novaMessage = useMemo(() => {
    if (emergencyStopped) {
      return "Emergency stop is active. Complete the Governance recovery checklist before launching new work.";
    }
    if (!auditOk) {
      return "Audit hash-chain warning detected. Open Trust Observatory to inspect workspace events.";
    }
    if (pendingApprovalCount > 0) {
      return `${pendingApprovalCount} mission${pendingApprovalCount === 1 ? "" : "s"} await human approval in Workshop.`;
    }
    return (
      trustOverviewQuery.data?.nova_explanation ??
      "All ledger and audit checks nominal. Select a building pin or create a mission to begin."
    );
  }, [emergencyStopped, auditOk, pendingApprovalCount, trustOverviewQuery.data?.nova_explanation]);

  const alerts = useMemo<NavAlertItem[]>(() => {
    const list: NavAlertItem[] = [];
    if (emergencyStopped) {
      list.push({
        id: "stop",
        severity: "critical",
        title: "Emergency Stop Active",
        detail: "New mission execution is blocked server-side.",
        panel: "governance",
      });
    }
    if (!auditOk) {
      list.push({
        id: "audit",
        severity: "critical",
        title: "Audit Integrity Warning",
        detail: "Inspect the workspace audit chain in Trust Observatory.",
        panel: "trust",
      });
    }
    if (pendingApprovalCount > 0) {
      list.push({
        id: "approval",
        severity: "warning",
        title: `${pendingApprovalCount} Mission${pendingApprovalCount === 1 ? "" : "s"} Need Approval`,
        detail: "Review and approve before execution.",
        panel: "missions",
      });
    }
    if (failedMissionCount > 0) {
      list.push({
        id: "failed",
        severity: "warning",
        title: `${failedMissionCount} Failed Verification${failedMissionCount === 1 ? "" : "s"}`,
        detail: "Inspect failure taxonomy and evidence.",
        panel: "trust",
      });
    }
    return list;
  }, [emergencyStopped, auditOk, pendingApprovalCount, failedMissionCount]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (panel !== "none") setPanel("none");
        else if (mapFullscreen) setMapFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [panel, mapFullscreen]);

  const handleWorldInteract = useCallback((interaction: WorldInteraction) => {
    switch (interaction.type) {
      case "OPEN_TOWN_HALL":
        setPanel("town_hall");
        break;
      case "OPEN_DISCOVERY":
        setPanel("discovery");
        break;
      case "OPEN_MISSION_COMPOSER":
        setPanel("composer");
        break;
      case "OPEN_VERIFICATION":
        setPanel("verification");
        break;
      case "OPEN_SECURITY":
        setPanel("security");
        break;
      case "OPEN_AGENT":
        setSelectedAgentId(interaction.agentId);
        setPanel("agents");
        break;
      default:
        setPanel("agents");
        break;
    }
  }, []);

  const refreshWorld = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["worldState"] }),
      qc.invalidateQueries({ queryKey: ["town"] }),
      qc.invalidateQueries({ queryKey: ["resources"] }),
      qc.invalidateQueries({ queryKey: ["contributions"] }),
      qc.invalidateQueries({ queryKey: ["trustOverview"] }),
      qc.invalidateQueries({ queryKey: ["trustReceipts"] }),
      qc.invalidateQueries({ queryKey: ["marketplaceOverview"] }),
      qc.invalidateQueries({ queryKey: ["workforceAgents"] }),
      qc.invalidateQueries({ queryKey: ["governanceProposals"] }),
      qc.invalidateQueries({ queryKey: ["decisions"] }),
      refreshWorkspaces(),
    ]);
  }, [qc, refreshWorkspaces]);

  const handleCreateMission = async (input: {
    title: string;
    description: string;
    task_type?: TaskCategory;
    risk_level: "low" | "high";
  }) => {
    if (!wsId) return;
    setComposerBusy(true);
    setBannerError(null);
    try {
      const created = await socioApi.createMission(wsId, input);
      await socioApi.planMission(wsId, created.mission_id);
      await refreshWorld();
      setPanel("missions");
    } finally {
      setComposerBusy(false);
    }
  };

  const handleApproveAndLaunch = async (missionId: string) => {
    if (!wsId) return;
    setMissionBusyId(missionId);
    setBannerError(null);
    try {
      await socioApi.approveMission(wsId, missionId, "approved", "Approved via Workshop UI");
      await socioApi.launchMission(wsId, missionId);
      await refreshWorld();
    } catch (ex) {
      setBannerError(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setMissionBusyId(null);
    }
  };

  const handleReject = async (missionId: string) => {
    if (!wsId) return;
    setMissionBusyId(missionId);
    try {
      await socioApi.approveMission(wsId, missionId, "rejected", "Rejected in preview");
      await refreshWorld();
    } finally {
      setMissionBusyId(null);
    }
  };

  const handleCancel = async (missionId: string) => {
    if (!wsId) return;
    setMissionBusyId(missionId);
    try {
      await socioApi.cancelMission(wsId, missionId, "Cancelled by user");
      await refreshWorld();
    } finally {
      setMissionBusyId(null);
    }
  };

  const handleRetry = async (missionId: string) => {
    if (!wsId) return;
    setMissionBusyId(missionId);
    try {
      await socioApi.retryMission(wsId, missionId);
      await refreshWorld();
    } catch (ex) {
      setBannerError(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setMissionBusyId(null);
    }
  };

  const handleEmergencyToggle = async () => {
    if (!wsId) return;
    setBannerError(null);
    try {
      if (emergencyStopped) {
        await socioApi.workspaceResume(wsId);
        setStopReport(null);
      } else {
        if (
          !window.confirm(
            "Activate emergency stop for this workspace? New work will be blocked immediately.",
          )
        ) {
          return;
        }
        const rep = await socioApi.workspaceStop(wsId);
        setStopReport(rep);
      }
      await refreshWorld();
    } catch (ex) {
      setBannerError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  const handleRunLab = async (scenario: AttackScenario) => {
    setLabBusy(scenario);
    setBannerError(null);
    try {
      const res = await socioApi.runIsolatedLab(scenario, wsId);
      setLabResult(res);
    } catch (ex) {
      setBannerError(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setLabBusy(null);
    }
  };

  if (!user || !activeWorkspace) return null;

  const civName = townQuery.data?.civilization.name ?? activeWorkspace.name;
  const civMotto = townQuery.data?.civilization.motto ?? "";

  return (
    <div className="min-h-screen w-full bg-[#e3f0f4] pb-20 lg:px-3.5 lg:py-3 lg:pb-4">
      {/* Main Soft Rounded App Frame */}
      <div className="mx-auto max-w-[1440px] bg-[#f4f7fa] px-3 py-3 sm:px-5 sm:py-3.5 lg:rounded-[28px] lg:border lg:border-white/80 lg:p-4 lg:shadow-[0_18px_60px_rgba(15,23,42,0.08)]">
        {!mapFullscreen && (
          <TopNavHeader
            workspace={activeWorkspace}
            workspaces={workspaces}
            userName={user.display_name}
            userEmail={user.email}
            connected={connected}
            transportMode={transportMode}
            emergencyStopped={emergencyStopped}
            activePanel={panel}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            missions={missions}
            agents={agents}
            buildings={townQuery.data?.buildings ?? []}
            alerts={alerts}
            onSwitchWorkspace={(id) => {
              selectWorkspace(id);
              setPanel("none");
            }}
            onOpenPanel={setPanel}
            onSelectAgent={setSelectedAgentId}
            onEmergencyToggle={() => void handleEmergencyToggle()}
            onLogout={() => void logout()}
            onLogoutAll={() => void logoutAll()}
          />
        )}

        {bannerError && (
          <div
            role="alert"
            className="mt-3 flex items-center justify-between gap-3 rounded-2xl border border-[#fecaca] bg-[#fef2f2] px-4 py-2.5 text-xs font-medium text-[#991b1b]"
          >
            <span>{bannerError}</span>
            <button
              type="button"
              onClick={() => setBannerError(null)}
              className="shrink-0 font-bold underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {stopReport && (
          <div className="mt-3 rounded-2xl border border-[#fecaca] bg-[#fef2f2] px-4 py-3 text-xs text-[#991b1b]">
            <div className="flex items-center justify-between font-bold">
              <span>Emergency Stop Active (Backend Enforced)</span>
              <button type="button" onClick={() => setStopReport(null)} className="underline">
                Hide
              </button>
            </div>
            <p className="mt-1">
              Acknowledged stops: {stopReport.acknowledged_cancellations.length} · Outstanding
              in-flight stops: {stopReport.outstanding_cancellations.length}
            </p>
          </div>
        )}

        {/* Two-Column Bento Grid */}
        <main className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_336px]">
          {/* Left Column: Hero Phaser World + Network Areas Grid */}
          <div className="min-w-0 space-y-4">
            {/* Hero Civilization World Card */}
            <section
              aria-label="Interactive civilization map"
              className="socio-card overflow-hidden p-3.5 sm:p-4"
            >
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2.5">
                  <h1 className="truncate text-lg font-extrabold tracking-tight text-[#0f172a]">
                    {civName}
                  </h1>
                  <span
                    className={`hidden shrink-0 items-center gap-1 rounded-full px-2.5 py-0.5 text-[10.5px] font-bold sm:inline-flex ${
                      emergencyStopped
                        ? "bg-[#fef2f2] text-[#dc2626]"
                        : activeMissionCount > 0
                          ? "bg-[#eff6ff] text-[#2563eb]"
                          : "bg-[#f0fdf4] text-[#16a34a]"
                    }`}
                  >
                    <Sparkles className="h-3 w-3" />
                    {emergencyStopped
                      ? "Paused"
                      : activeMissionCount > 0
                        ? `${activeMissionCount} active`
                        : `${agents.length} agents`}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setPanel("composer")}
                    disabled={emergencyStopped}
                    className="inline-flex items-center gap-1.5 rounded-full bg-[#2563eb] px-3.5 py-1.5 text-xs font-bold text-white shadow-sm transition hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>New Mission</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setMapFullscreen(true)}
                    aria-label="Expand world map to fullscreen"
                    className="inline-flex items-center gap-1 rounded-full border border-[#e2e8f0] bg-white px-3 py-1.5 text-xs font-semibold text-[#334155] transition hover:bg-[#eff6ff] hover:text-[#2563eb]"
                  >
                    <Maximize2 className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Expand</span>
                  </button>
                </div>
              </div>

              {/* Embedded Live Phaser 4.3.0 Canvas */}
              <div
                className={
                  mapFullscreen
                    ? "fixed inset-0 z-50 h-screen w-screen bg-[#8ed0eb]"
                    : "relative h-[260px] w-full overflow-hidden rounded-2xl border border-[#e2e8f0] sm:h-[320px] xl:h-[350px]"
                }
              >
                <TownCanvas
                  key={mapFullscreen ? "map-full" : "map-card"}
                  agents={agents}
                  missions={missions}
                  buildingStatuses={buildingStatuses}
                  townBuildings={townQuery.data?.buildings}
                  emergencyStopped={emergencyStopped}
                  selectedAgentId={selectedAgentId}
                  latestEvent={latestEvent}
                  reducedMotion={preferences.reduced_motion}
                  lowPerformance={preferences.low_performance}
                  className="h-full w-full"
                  onInteract={handleWorldInteract}
                  onEscape={() => {
                    if (panel !== "none") setPanel("none");
                    else if (mapFullscreen) setMapFullscreen(false);
                  }}
                />
              </div>
              {mapFullscreen && (
                <WorldHUD
                  workspace={activeWorkspace}
                  userName={user.display_name}
                  agentCount={agents.length}
                  activeMissionCount={activeMissionCount}
                  connected={connected}
                  transportMode={transportMode}
                  emergencyStopped={emergencyStopped}
                  activePanel={panel}
                  onOpenPanel={setPanel}
                  onEmergencyToggle={() => void handleEmergencyToggle()}
                  onExitFullscreen={() => setMapFullscreen(false)}
                />
              )}
            </section>

            {/* Bottom Category Pills & Illustrated Card Grid */}
            <NetworkAreasGrid
              searchQuery={searchQuery}
              missions={missions}
              buildings={townQuery.data?.buildings ?? []}
              listings={marketplaceQuery.data?.listings ?? []}
              workforce={workforceQuery.data ?? []}
              proposals={governanceProposalsQuery.data ?? []}
              trustOverview={trustOverviewQuery.data}
              auditOk={auditOk}
              auditCount={auditCount}
              emergencyStopped={emergencyStopped}
              onOpenPanel={setPanel}
              onSelectAgent={setSelectedAgentId}
            />
          </div>

          {/* Right Column: 3 Stacked Rounded Cards */}
          <aside className="flex min-w-0 flex-col gap-4" aria-label="Workspace telemetry summary">
            <CivilizationReportCard
              userName={user.display_name}
              workspace={activeWorkspace}
              civilizationName={civName}
              motto={civMotto}
              progression={townQuery.data?.progression}
              trustOverview={trustOverviewQuery.data}
              agentCount={agents.length}
              auditOk={auditOk}
              emergencyStopped={emergencyStopped}
              onOpenSettings={() => setPanel("town_hall")}
            />

            <WeeklyActivityCard
              buckets={weeklyBuckets}
              novaMessage={novaMessage}
              onOpenTrust={() => setPanel("trust")}
            />

            <ResourceTreasuryCard
              accounts={resourcesQuery.data ?? []}
              onOpenLedger={() => setPanel("resources")}
            />
          </aside>
        </main>
      </div>

      {/* Mobile Bottom Tab Bar */}
      {!mapFullscreen && <MobileBottomNav activePanel={panel} onOpenPanel={setPanel} />}

      {/* Slide-Over Rounded White Drawer (All Existing Verified Phase 4–7 Panels) */}
      {panel !== "none" && (
        <>
          <div
            aria-hidden="true"
            onClick={() => setPanel("none")}
            className="fixed inset-0 z-[60] bg-[#0f172a]/20 backdrop-blur-[2px]"
          />
          <aside
            role="dialog"
            aria-label={PANEL_TITLES[panel]}
            className={`fixed bottom-3 right-3 top-3 z-[70] flex flex-col overflow-hidden rounded-3xl border border-[#e2e8f0] bg-white shadow-2xl ${
              WIDE_PANELS.includes(panel)
                ? "w-[min(95vw,680px)]"
                : "w-[min(94vw,460px)]"
            }`}
          >
            <div className="flex items-center justify-between border-b border-[#e2e8f0] bg-[#f8fafc] px-5 py-3.5">
              <h2 className="text-sm font-bold text-[#0f172a]">{PANEL_TITLES[panel]}</h2>
              <button
                type="button"
                onClick={() => setPanel("none")}
                aria-label="Close panel"
                className="rounded-full p-1.5 text-[#64748b] transition hover:bg-[#e2e8f0] hover:text-[#0f172a]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="campus-scroll flex-1 overflow-y-auto p-5">
              {panel === "town_hall" && (
                <TownSettingsPanel
                  user={user}
                  workspace={activeWorkspace}
                  preferences={preferences}
                  auditOk={auditOk}
                  auditCount={auditCount}
                  onUpdatePrefs={updatePreferences}
                  onLinkFirebaseToken={linkFirebaseToken}
                  onLogoutAll={logoutAll}
                />
              )}
              {panel === "civilization" && (
                <CivilizationPanel
                  workspaceId={wsId!}
                  agents={agents}
                  canManage={canManage}
                  onTownChanged={() => void refreshWorld()}
                />
              )}
              {panel === "resources" && (
                <ResourcesPanel workspaceId={wsId!} role={activeWorkspace.role} />
              )}
              {panel === "marketplace" && (
                <MarketplacePanel
                  workspaceId={wsId!}
                  agents={agents}
                  canManage={canManage}
                />
              )}
              {panel === "workforce" && (
                <WorkforcePanel workspaceId={wsId!} canManage={canManage} />
              )}
              {panel === "governance" && (
                <GovernancePanel
                  workspaceId={wsId!}
                  role={activeWorkspace.role}
                  onRecovered={() => void refreshWorld()}
                />
              )}
              {panel === "composer" && (
                <MissionComposer
                  busy={composerBusy}
                  geminiConfigured={Boolean(healthQuery.data?.gemini_configured)}
                  onSubmit={handleCreateMission}
                />
              )}
              {panel === "missions" && (
                <MissionTimeline
                  workspaceId={wsId!}
                  missions={missions}
                  busyId={missionBusyId}
                  onApproveAndLaunch={handleApproveAndLaunch}
                  onLaunchQueued={async (missionId) => {
                    if (!wsId) return;
                    setMissionBusyId(missionId);
                    setBannerError(null);
                    try {
                      await socioApi.launchMission(wsId, missionId);
                      await refreshWorld();
                    } catch (ex) {
                      setBannerError(ex instanceof Error ? ex.message : String(ex));
                    } finally {
                      setMissionBusyId(null);
                    }
                  }}
                  onReject={handleReject}
                  onCancel={handleCancel}
                  onRetry={handleRetry}
                />
              )}
              {panel === "agents" && (
                <AgentDirectoryPanel
                  agents={agents}
                  selectedAgentId={selectedAgentId}
                  canManage={canManage}
                  onSelect={setSelectedAgentId}
                  onControl={async (id, action) => {
                    await socioApi.agentControl(
                      id,
                      action,
                      `Updated via SocioAI by ${user.display_name}`,
                    );
                    await refreshWorld();
                  }}
                />
              )}
              {panel === "discovery" && (
                <DiscoveryPanel decisions={decisionsQuery.data ?? []} />
              )}
              {(panel === "verification" || panel === "trust") && (
                <TrustChecksPanel
                  workspaceId={wsId}
                  agents={agents}
                  selectedAgentId={selectedAgentId}
                  onSelectAgent={setSelectedAgentId}
                />
              )}
              {panel === "security" && (
                <SecurityLabPanel
                  busy={labBusy}
                  latestResult={labResult}
                  onRun={handleRunLab}
                />
              )}
            </div>
          </aside>
        </>
      )}
    </div>
  );
}
