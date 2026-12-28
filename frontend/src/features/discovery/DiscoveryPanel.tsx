import type { DecisionLog } from "../../types/domain";

export function DiscoveryPanel({ decisions }: { decisions: DecisionLog[] }) {
  if (decisions.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-[#e2e8f0] p-4 text-center text-xs text-[#64748b]">
        No discovery logs recorded yet. Run a 3-agent ADK mission to watch Beta LCB selection live.
      </p>
    );
  }
  return (
    <div className="space-y-2.5 text-xs">
      {decisions.slice(0, 15).map((d) => (
        <div key={d.decision_id} className="rounded-xl border border-[#e2e8f0] bg-white p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold uppercase text-[#2563eb]">
              {d.stage} · {d.required_skill}
            </span>
            <span className="rounded bg-[#f0fdf4] px-1.5 py-0.5 font-mono-tech text-[10px] font-bold text-[#16a34a]">
              {d.mode}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-[#334155]">{d.reason}</p>
          <div className="mt-2 space-y-1">
            {d.candidates.slice(0, 6).map((c) => (
              <div
                key={c.agent_id}
                className={`flex items-center justify-between rounded px-2 py-1 font-mono-tech text-[9.5px] ${
                  c.agent_id === d.selected_agent_id
                    ? "bg-[#f0fdf4] font-bold text-[#1f3b2e]"
                    : c.eligible
                      ? "bg-[#f8fafc] text-[#334155]"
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
      ))}
    </div>
  );
}
