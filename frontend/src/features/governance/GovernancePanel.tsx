import { useEffect, useState, type FormEvent } from "react";
import { Globe2, ShieldCheck, Vote } from "lucide-react";
import { socioApi } from "../../services/api";
import type {
  CollaborationRecord,
  GovernanceProposal,
  GovernanceSettings,
  PublicCivilization,
  SecurityPostureSummary,
} from "../../types/domain";

interface GovernancePanelProps {
  workspaceId: string;
  role: string;
  onRecovered: () => void;
}

export function GovernancePanel({ workspaceId, role, onRecovered }: GovernancePanelProps) {
  const [settings, setSettings] = useState<GovernanceSettings | null>(null);
  const [proposals, setProposals] = useState<GovernanceProposal[]>([]);
  const [directory, setDirectory] = useState<PublicCivilization[]>([]);
  const [collabs, setCollabs] = useState<CollaborationRecord[]>([]);
  const [posture, setPosture] = useState<SecurityPostureSummary | null>(null);
  const [propTitle, setPropTitle] = useState("");
  const [propDesc, setPropDesc] = useState("");
  const [chkAudit, setChkAudit] = useState(false);
  const [chkThreats, setChkThreats] = useState(false);
  const [chkAck, setChkAck] = useState(false);
  const [recReason, setRecReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const isOwner = role === "owner";
  const isAdmin = role === "owner" || role === "admin";

  const load = async () => {
    const [s, p, d, c, sec] = await Promise.all([
      socioApi.governanceSettings(workspaceId),
      socioApi.governanceProposals(workspaceId),
      socioApi.publicDirectory(),
      socioApi.collaborations(workspaceId),
      socioApi.securitySummary(workspaceId),
    ]);
    setSettings(s);
    setProposals(p);
    setDirectory(d);
    setCollabs(c);
    setPosture(sec);
  };

  useEffect(() => {
    setError(null);
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  const handleCreateProposal = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await socioApi.createGovernanceProposal(workspaceId, {
        proposal_type: "agent_conduct",
        title: propTitle.trim(),
        description: propDesc.trim(),
      });
      setPropTitle("");
      setPropDesc("");
      await load();
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  const handleRecover = async () => {
    setError(null);
    try {
      await socioApi.controlledRecoveryResume(workspaceId, recReason.trim() || "Safety check passed", {
        audit_reviewed: chkAudit,
        no_active_threats: chkThreats,
        operator_acknowledged: chkAck,
      });
      setRecReason("");
      await load();
      onRecovered();
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {error && (
        <div role="alert" className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]">
          {error}
        </div>
      )}

      {posture && (
        <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-bold text-[#0f172a]">
              <ShieldCheck className="h-3.5 w-3.5 text-[#16a34a]" /> Security Posture
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${
                posture.emergency_stop
                  ? "bg-[#fef2f2] text-[#dc2626]"
                  : "bg-[#f0fdf4] text-[#166534]"
              }`}
            >
              {posture.emergency_stop ? "STOPPED" : "ACTIVE"}
            </span>
          </div>
          <div className="mt-1.5 font-mono-tech text-[10px] text-[#64748b]">
            Audit chain: {posture.audit_chain_ok ? "INTACT" : "FAILED"} ({posture.audit_entry_count}{" "}
            entries) · gov={posture.workspace_event_counts.governance_events ?? 0} · disputes=
            {posture.workspace_event_counts.marketplace_disputes ?? 0}
          </div>

          {posture.emergency_stop && isOwner && (
            <div className="mt-2.5 space-y-1.5 rounded-lg border border-[#fde68a] bg-[#faf3e3] p-2.5 text-[10.5px]">
              <div className="font-bold text-[#92400e]">Emergency Recovery Checklist</div>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={chkAudit} onChange={(e) => setChkAudit(e.target.checked)} />
                Audit chain verified intact
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={chkThreats} onChange={(e) => setChkThreats(e.target.checked)} />
                No active security threats remain
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={chkAck} onChange={(e) => setChkAck(e.target.checked)} />
                Owner acknowledges resumption
              </label>
              <input
                value={recReason}
                onChange={(e) => setRecReason(e.target.value)}
                placeholder="Recovery reason (required)"
                className="w-full rounded border border-[#e2e8f0] bg-white px-2 py-1 text-xs"
              />
              <button
                type="button"
                onClick={() => void handleRecover()}
                className="w-full rounded bg-[#16a34a] px-2.5 py-1 font-bold text-white"
              >
                Complete Controlled Recovery
              </button>
            </div>
          )}
        </div>
      )}

      {settings && isOwner && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3 text-[11px]">
          <span>
            Quorum: <strong>{settings.quorum_count}</strong> · Threshold:{" "}
            <strong>{settings.approval_threshold_pct}%</strong> · Inter-civ:{" "}
            <strong>{settings.allow_inter_civ ? "Allowed" : "Closed"}</strong>
          </span>
          <button
            type="button"
            onClick={() =>
              void socioApi
                .updateGovernanceSettings(workspaceId, {
                  allow_inter_civ: !settings.allow_inter_civ,
                })
                .then(setSettings)
                .catch((ex) => setError(String(ex)))
            }
            className="rounded-lg border border-[#e2e8f0] bg-white px-2.5 py-1 text-[10px] font-semibold"
          >
            Toggle Inter-Civ
          </button>
        </div>
      )}

      <form onSubmit={handleCreateProposal} className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
          <Vote className="h-3.5 w-3.5 text-[#2563eb]" /> Proposals &amp; Voting
        </div>
        <input
          value={propTitle}
          onChange={(e) => setPropTitle(e.target.value)}
          required
          placeholder="Proposal title"
          className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
        />
        <textarea
          value={propDesc}
          onChange={(e) => setPropDesc(e.target.value)}
          required
          rows={2}
          placeholder="Describe conduct or policy change"
          className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
        />
        <button
          type="submit"
          className="w-full rounded-lg bg-[#2563eb] px-3 py-1.5 font-bold text-[#ffffff]"
        >
          Submit Proposal
        </button>

        <div className="space-y-1.5 pt-1">
          {proposals.map((p) => (
            <div key={p.proposal_id} className="rounded-lg bg-[#f8fafc] p-2 text-[10.5px]">
              <div className="flex items-center justify-between gap-2">
                <strong>{p.title}</strong>
                <span className="font-mono-tech text-[9.5px] font-bold">{p.status}</span>
              </div>
              <div className="mt-0.5 text-[10px] text-[#64748b]">
                votes={p.votes.length} (quorum {p.quorum_required}, {p.threshold_pct}%)
              </div>
              {p.status === "open" && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {(["yes", "no", "abstain"] as const).map((choice) => (
                    <button
                      key={choice}
                      type="button"
                      onClick={() =>
                        void socioApi
                          .voteGovernanceProposal(workspaceId, p.proposal_id, choice)
                          .then(load)
                          .catch((ex) => setError(String(ex)))
                      }
                      className="rounded border border-[#cbd5e1] bg-white px-2 py-0.5 text-[10px] font-semibold capitalize"
                    >
                      Vote {choice}
                    </button>
                  ))}
                  {isAdmin && (
                    <button
                      type="button"
                      onClick={() =>
                        void socioApi
                          .finalizeGovernanceProposal(workspaceId, p.proposal_id, "Finalized via UI")
                          .then(load)
                          .catch((ex) => setError(String(ex)))
                      }
                      className="ml-auto rounded bg-[#2563eb] px-2 py-0.5 text-[10px] font-bold text-white"
                    >
                      Finalize Tally
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      </form>

      <div className="space-y-1.5 rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
          <Globe2 className="h-3.5 w-3.5 text-[#2563eb]" /> Public Network Directory ({directory.length})
        </div>
        <p className="text-[10px] text-[#64748b]">
          Privacy-filtered: emails, private missions, ledger balances, and audit records are never exposed.
        </p>
        {directory.length === 0 ? (
          <p className="text-[10.5px] text-[#64748b]">No civilizations have opted into public listing yet.</p>
        ) : (
          directory.map((c) => (
            <div key={c.civilization_id} className="rounded bg-[#f8fafc] px-2.5 py-1.5 text-[10.5px]">
              <strong>{c.name}</strong> · Tier {c.town_tier} · {c.building_count} buildings ·{" "}
              {c.public_listing_count} public listings
              {c.motto && <div className="text-[9.5px] text-[#64748b]">“{c.motto}”</div>}
            </div>
          ))
        )}
        {collabs.length > 0 && (
          <div className="pt-2">
            <div className="font-semibold text-[#334155]">Collaborations ({collabs.length})</div>
            {collabs.map((col) => (
              <div key={col.collab_id} className="mt-1 flex items-center justify-between rounded bg-[#f8fafc] px-2 py-1 font-mono-tech text-[9.5px]">
                <span>{col.collab_id} · {col.status}</span>
                {isAdmin && col.status === "proposed" && col.target_workspace_id === workspaceId && (
                  <button
                    type="button"
                    onClick={() => void socioApi.decideCollaboration(workspaceId, col.collab_id, "accept").then(load).catch((ex) => setError(String(ex)))}
                    className="rounded bg-[#16a34a] px-1.5 py-0.5 text-white"
                  >
                    Accept
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
