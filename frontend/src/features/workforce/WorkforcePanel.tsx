import { useEffect, useState } from "react";
import { Briefcase, Cpu, RefreshCcw } from "lucide-react";
import { socioApi } from "../../services/api";
import type {
  WorkforceAgent,
  WorkforceMatch,
  WorkforcePerformance,
} from "../../types/domain";

interface WorkforcePanelProps {
  workspaceId: string;
  canManage: boolean;
}

export function WorkforcePanel({ workspaceId, canManage }: WorkforcePanelProps) {
  const [agents, setAgents] = useState<WorkforceAgent[]>([]);
  const [perf, setPerf] = useState<WorkforcePerformance[]>([]);
  const [capInput, setCapInput] = useState("math_solving");
  const [matches, setMatches] = useState<WorkforceMatch[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const [a, p] = await Promise.all([
      socioApi.workforceAgents(workspaceId),
      socioApi.workforcePerformance(workspaceId),
    ]);
    setAgents(a);
    setPerf(p);
  };

  useEffect(() => {
    setError(null);
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  const handleMatch = async () => {
    const caps = capInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (caps.length === 0) return;
    setError(null);
    try {
      const res = await socioApi.matchWorkforce(workspaceId, caps);
      setMatches(res);
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  const handleRecover = async () => {
    setError(null);
    setMsg(null);
    try {
      const res = await socioApi.recoverLeases(workspaceId);
      setMsg(`Lease recovery: requeued=${res.requeued.length}, failed=${res.failed.length}`);
      await load();
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {msg && (
        <div className="rounded-lg border border-[#bbf7d0] bg-[#f0fdf4] px-3 py-2 text-[11px] font-semibold text-[#166534]">
          {msg}
        </div>
      )}
      {error && (
        <div role="alert" className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]">
          {error}
        </div>
      )}

      <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 font-bold text-[#0f172a]">
            <Briefcase className="h-3.5 w-3.5 text-[#2563eb]" /> Agent Availability &amp; Workload
          </span>
          {canManage && (
            <button
              type="button"
              onClick={() => void handleRecover()}
              className="inline-flex items-center gap-1 rounded-lg border border-[#e2e8f0] bg-[#f8fafc] px-2 py-1 text-[10px] font-semibold hover:bg-[#e8decb]"
            >
              <RefreshCcw className="h-3 w-3" /> Recover Leases
            </button>
          )}
        </div>
        {agents.map((ag) => (
          <div key={ag.agent_id} className="rounded-lg border border-[#f1f5f9] p-2.5">
            <div className="flex items-center justify-between gap-2">
              <strong className="text-[#0f172a]">{ag.name}</strong>
              <span
                className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${
                  ag.availability === "available"
                    ? "bg-[#f0fdf4] text-[#166534]"
                    : "bg-[#fffbeb] text-[#92400e]"
                }`}
              >
                {ag.availability} · {ag.active_workload}/{ag.max_concurrent_missions}
              </span>
            </div>
            <div className="mt-1 font-mono-tech text-[9.5px] text-[#64748b]">
              {ag.skills.join(", ")} · μ={ag.reputation.mean.toFixed(3)} · LCB=
              {ag.reputation.lcb.toFixed(3)}
            </div>
          </div>
        ))}
      </div>

      <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
          <Cpu className="h-3.5 w-3.5 text-[#2563eb]" /> Capability Matcher (Beta LCB Ranked)
        </div>
        <div className="flex gap-1.5">
          <input
            value={capInput}
            onChange={(e) => setCapInput(e.target.value)}
            placeholder="e.g. math_solving, lesson_writing"
            className="flex-1 rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={() => void handleMatch()}
            className="rounded-lg bg-[#2563eb] px-3 py-1.5 text-[11px] font-semibold text-[#ffffff]"
          >
            Match
          </button>
        </div>
        {matches.map((m) => (
          <div key={m.agent_id} className="rounded bg-[#f8fafc] px-2.5 py-1.5 text-[10.5px]">
            <div className="flex justify-between font-semibold">
              <span>{m.name}</span>
              <span className={m.eligible ? "text-[#16a34a]" : "text-[#dc2626]"}>
                {m.eligible ? `ELIGIBLE · LCB ${m.lcb_score.toFixed(3)}` : "EXCLUDED"}
              </span>
            </div>
            {m.exclusion_reasons.length > 0 && (
              <div className="text-[9.5px] text-[#64748b]">{m.exclusion_reasons.join(" · ")}</div>
            )}
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="mb-1.5 font-bold text-[#0f172a]">
          Verified Evidence Performance (Signed Receipts Only)
        </div>
        <table className="w-full text-left text-[10.5px]">
          <thead className="border-b border-[#e2e8f0] text-[#64748b]">
            <tr>
              <th className="py-1">Agent</th>
              <th className="py-1">WS Pass/Fail</th>
              <th className="py-1">Network Pass/Fail</th>
              <th className="py-1">LCB</th>
            </tr>
          </thead>
          <tbody>
            {perf.map((p) => (
              <tr key={p.agent_id} className="border-b border-[#f0e9db]">
                <td className="py-1.5 font-semibold">{p.name}</td>
                <td className="py-1.5 font-mono-tech">
                  {p.workspace_verified_passes}/{p.workspace_verified_failures}
                </td>
                <td className="py-1.5 font-mono-tech">
                  {p.network_verified_passes}/{p.network_verified_failures}
                </td>
                <td className="py-1.5 font-mono-tech">{p.lcb_reputation.toFixed(3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
