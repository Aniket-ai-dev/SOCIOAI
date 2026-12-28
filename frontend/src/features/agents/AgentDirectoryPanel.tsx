import { Pause, Play, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import type { AgentProfile } from "../../types/domain";

interface AgentDirectoryPanelProps {
  agents: AgentProfile[];
  selectedAgentId: string | null;
  canManage: boolean;
  onSelect: (id: string) => void;
  onControl: (agentId: string, action: "pause" | "resume" | "revoke") => Promise<void>;
}

export function AgentDirectoryPanel({
  agents,
  selectedAgentId,
  canManage,
  onSelect,
  onControl,
}: AgentDirectoryPanelProps) {
  const selected = agents.find((a) => a.agent_id === selectedAgentId) ?? agents[0] ?? null;

  return (
    <div className="space-y-3 text-xs">
      <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
        {agents.map((a) => (
          <button
            key={a.agent_id}
            onClick={() => onSelect(a.agent_id)}
            className={`w-full rounded-lg border p-2 text-left transition ${
              selected?.agent_id === a.agent_id
                ? "border-[#2563eb] bg-[#f1f5f9]"
                : "border-[#e2e8f0] bg-white hover:bg-[#f7f2e8]"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-[#0f172a]">{a.name}</span>
              <span className="font-mono-tech text-[10px] font-semibold text-[#334155]">
                LCB {a.reputation.lcb.toFixed(2)} · μ {a.reputation.mean.toFixed(2)}
              </span>
            </div>
            <div className="text-[10.5px] text-[#64748b]">
              {a.owner_display_name} · {a.status} · {a.skills.join(", ")}
            </div>
          </button>
        ))}
      </div>

      {selected && (
        <div className="space-y-2.5 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3.5">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#0f172a]">{selected.name}</h3>
              <div className="font-mono-tech text-[10px] text-[#64748b]">
                {selected.agent_id}
              </div>
            </div>
            {selected.verified_identity ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-[#f0fdf4] px-2 py-0.5 text-[10px] font-bold text-[#16a34a]">
                <ShieldCheck className="h-3 w-3" /> Ed25519 Verified
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full bg-[#fef2f2] px-2 py-0.5 text-[10px] font-bold text-[#dc2626]">
                <ShieldAlert className="h-3 w-3" /> Unverified
              </span>
            )}
          </div>

          <dl className="grid grid-cols-2 gap-1 text-[11px]">
            <dt className="text-[#64748b]">Owner</dt>
            <dd className="font-semibold">{selected.owner_display_name}</dd>
            <dt className="text-[#64748b]">Delegation / Card</dt>
            <dd className="font-mono-tech">
              {selected.delegation_valid ? "valid" : "invalid"} /{" "}
              {selected.card_signature_valid ? "signed" : "invalid"}
            </dd>
            <dt className="text-[#64748b]">Beta (α, β)</dt>
            <dd className="font-mono-tech">
              ({selected.reputation.alpha.toFixed(2)}, {selected.reputation.beta.toFixed(2)})
            </dd>
            <dt className="text-[#64748b]">Verified W/L</dt>
            <dd className="font-mono-tech">
              {selected.reputation.verified_passes} pass /{" "}
              {selected.reputation.verified_failures} fail
            </dd>
          </dl>

          {canManage && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {selected.status === "active" && (
                <button
                  onClick={() => void onControl(selected.agent_id, "pause")}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#9c6a1c] bg-[#fffbeb] px-2.5 py-1 font-semibold text-[#92400e]"
                >
                  <Pause className="h-3 w-3" /> Pause
                </button>
              )}
              {selected.status === "paused" && (
                <button
                  onClick={() => void onControl(selected.agent_id, "resume")}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#16a34a] bg-[#f0fdf4] px-2.5 py-1 font-semibold text-[#16a34a]"
                >
                  <Play className="h-3 w-3" /> Resume
                </button>
              )}
              {selected.status !== "revoked" && (
                <button
                  onClick={() => {
                    if (window.confirm(`Permanently revoke ${selected.name}?`)) {
                      void onControl(selected.agent_id, "revoke");
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#dc2626] bg-[#fef2f2] px-2.5 py-1 font-semibold text-[#dc2626]"
                >
                  <XCircle className="h-3 w-3" /> Revoke
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
