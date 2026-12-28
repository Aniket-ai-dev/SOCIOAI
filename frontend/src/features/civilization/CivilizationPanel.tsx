import { useEffect, useState } from "react";
import { ArrowUpCircle, Building2, CheckCircle2, Users } from "lucide-react";
import { socioApi } from "../../services/api";
import type { AgentProfile, CivilizationDetail, TownState } from "../../types/domain";

interface CivilizationPanelProps {
  workspaceId: string;
  agents: AgentProfile[];
  canManage: boolean;
  onTownChanged: () => void;
}

export function CivilizationPanel({
  workspaceId,
  agents,
  canManage,
  onTownChanged,
}: CivilizationPanelProps) {
  const [civ, setCiv] = useState<CivilizationDetail | null>(null);
  const [town, setTown] = useState<TownState | null>(null);
  const [motto, setMotto] = useState("");
  const [visibility, setVisibility] = useState("private");
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const [c, t] = await Promise.all([
      socioApi.civilization(workspaceId),
      socioApi.town(workspaceId),
    ]);
    setCiv(c);
    setTown(t);
    setMotto(c.motto);
    setVisibility(c.visibility);
  };

  useEffect(() => {
    setError(null);
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  const handleSaveProfile = async () => {
    setBusyKey("profile");
    setMsg(null);
    setError(null);
    try {
      const updated = await socioApi.updateCivilization(workspaceId, { motto, visibility });
      setCiv(updated);
      setMsg("Civilization profile updated.");
      onTownChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyKey(null);
    }
  };

  const handleUpgrade = async (buildingKey: string) => {
    setBusyKey(buildingKey);
    setMsg(null);
    setError(null);
    try {
      const res = await socioApi.upgradeBuilding(
        workspaceId,
        buildingKey,
        undefined,
        `upg-${buildingKey}-${Date.now()}`,
      );
      setTown(res.town);
      setMsg(`Upgraded ${buildingKey.replaceAll("_", " ")}.`);
      onTownChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyKey(null);
    }
  };

  const handleAssign = async (buildingKey: string, agentId: string) => {
    if (!agentId) return;
    setBusyKey(`assign-${buildingKey}`);
    setError(null);
    try {
      await socioApi.assignAgentToBuilding(workspaceId, agentId, buildingKey);
      await load();
      onTownChanged();
      setMsg(`Assigned ${agentId} to ${buildingKey}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {msg && (
        <div className="flex items-center gap-1.5 rounded-lg border border-[#bbf7d0] bg-[#f0fdf4] px-3 py-2 text-[11px] font-semibold text-[#166534]">
          <CheckCircle2 className="h-3.5 w-3.5" /> {msg}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]">
          {error}
        </div>
      )}

      {civ && (
        <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-[#0f172a]">{civ.name}</h3>
              <p className="font-mono-tech text-[10px] text-[#64748b]">
                {civ.civilization_id} · Town Tier {civ.progression.town_tier} ·{" "}
                {civ.progression.cosmetic_xp} Cosmetic XP
              </p>
            </div>
            <span className="rounded-full bg-[#f0fdf4] px-2 py-0.5 text-[10px] font-bold text-[#16a34a]">
              {civ.visibility}
            </span>
          </div>
          <p className="rounded-lg bg-[#f8fafc] px-2.5 py-1.5 text-[10px] text-[#334155]">
            {civ.progression.reputation_impact} · RBAC authority: {civ.rbac_authority}.
          </p>
          {canManage && (
            <div className="grid grid-cols-1 gap-2 pt-1 sm:grid-cols-2">
              <label className="space-y-1 font-semibold text-[#334155]">
                <span>Motto</span>
                <input
                  value={motto}
                  onChange={(e) => setMotto(e.target.value)}
                  placeholder="Built on verifiable truth"
                  className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs font-normal"
                />
              </label>
              <label className="space-y-1 font-semibold text-[#334155]">
                <span>Directory Visibility</span>
                <select
                  value={visibility}
                  onChange={(e) => setVisibility(e.target.value)}
                  className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs font-normal"
                >
                  <option value="private">Private (hidden)</option>
                  <option value="unlisted">Unlisted (direct collab only)</option>
                  <option value="public_directory">Public Directory</option>
                </select>
              </label>
              <button
                type="button"
                disabled={busyKey === "profile"}
                onClick={() => void handleSaveProfile()}
                className="rounded-lg bg-[#2563eb] px-3 py-1.5 font-semibold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50 sm:col-span-2"
              >
                Save Civilization Profile
              </button>
            </div>
          )}
        </div>
      )}

      {town && (
        <div className="space-y-2">
          <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
            <Building2 className="h-3.5 w-3.5 text-[#2563eb]" /> Town Buildings (Authoritative State)
          </div>
          {town.buildings.map((b) => {
            const costEntries = Object.entries(b.next_upgrade_cost);
            return (
              <div key={b.building_id} className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-bold text-[#0f172a]">
                      {b.label}{" "}
                      <span className="ml-1 rounded bg-[#eff6ff] px-1.5 py-0.5 font-mono-tech text-[10px] text-[#1e40af]">
                        Lv.{b.level}
                      </span>
                    </div>
                    <div className="font-mono-tech text-[10px] text-[#64748b]">
                      tile ({b.tx},{b.ty}) · {b.construction_state} · capacity{" "}
                      {b.assigned_agents.length}/{b.capacity_agents}
                    </div>
                  </div>
                  {canManage && b.level < 10 && (
                    <button
                      type="button"
                      disabled={busyKey === b.building_key}
                      onClick={() => void handleUpgrade(b.building_key)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#16a34a] px-2.5 py-1 text-[10.5px] font-bold text-[#ffffff] hover:bg-[#15803d] disabled:opacity-50"
                    >
                      <ArrowUpCircle className="h-3 w-3" />
                      {busyKey === b.building_key ? "Upgrading..." : "Upgrade"}
                    </button>
                  )}
                </div>
                {costEntries.length > 0 && (
                  <div className="font-mono-tech text-[10px] text-[#64748b]">
                    Next upgrade cost:{" "}
                    {costEntries.map(([k, v]) => `${v} ${k.replaceAll("_", " ")}`).join(" · ")}
                  </div>
                )}
                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-[#64748b]">
                    <Users className="h-3 w-3" /> Assigned:
                  </span>
                  {b.assigned_agents.length === 0 ? (
                    <span className="text-[10px] text-[#7b8794]">None</span>
                  ) : (
                    b.assigned_agents.map((ag) => (
                      <span
                        key={ag.agent_id}
                        className="rounded-full bg-[#f8fafc] px-2 py-0.5 text-[10px] font-medium text-[#0f172a]"
                      >
                        {ag.name}
                      </span>
                    ))
                  )}
                  <select
                    aria-label={`Assign agent to ${b.label}`}
                    defaultValue=""
                    onChange={(e) => {
                      const aid = e.target.value;
                      e.target.value = "";
                      void handleAssign(b.building_key, aid);
                    }}
                    className="ml-auto rounded border border-[#e2e8f0] bg-[#ffffff] px-2 py-0.5 text-[10px]"
                  >
                    <option value="">+ Assign agent</option>
                    {agents.map((a) => (
                      <option key={a.agent_id} value={a.agent_id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
