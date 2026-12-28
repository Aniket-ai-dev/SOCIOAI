import { useEffect, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { socioApi } from "../../services/api";
import type { AgentProfile, ReputationEvent } from "../../types/domain";

import { TrustObservatoryPanel } from "./TrustObservatoryPanel";

export function TrustChecksPanel({
  workspaceId,
  agents,
  selectedAgentId,
  onSelectAgent,
}: {
  workspaceId?: string | null;
  agents: AgentProfile[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}) {
  if (workspaceId) {
    return (
      <TrustObservatoryPanel
        workspaceId={workspaceId}
        agents={agents}
        selectedAgentId={selectedAgentId}
        onSelectAgent={onSelectAgent}
      />
    );
  }
  const active = agents.find((a) => a.agent_id === selectedAgentId) ?? agents[0] ?? null;
  const [history, setHistory] = useState<ReputationEvent[]>([]);

  useEffect(() => {
    if (!active) return;
    socioApi
      .repHistory(active.agent_id)
      .then(setHistory)
      .catch(() => setHistory([]));
  }, [active?.agent_id, active?.reputation.mean, active?.reputation.beta]);

  if (!active) {
    return <p className="text-xs text-[#64748b]">No agents registered yet.</p>;
  }

  const data = [
    { label: "prior", mean: 0.5, lcb: 0.214 },
    ...history.map((h, i) => ({
      label: `#${i + 1}`,
      mean: Number(h.mean_after.toFixed(4)),
      lcb: Number(h.lcb_after.toFixed(4)),
    })),
  ];

  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap gap-1">
        {agents.slice(0, 6).map((a) => (
          <button
            key={a.agent_id}
            onClick={() => onSelectAgent(a.agent_id)}
            className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold ${
              a.agent_id === active.agent_id
                ? "bg-[#2563eb] text-[#ffffff]"
                : "bg-[#f1f5f9] text-[#64748b]"
            }`}
          >
            {a.name}
          </button>
        ))}
      </div>

      <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="font-bold text-[#0f172a]">Evidence Trust Curve · {active.name}</span>
          <span className="font-mono-tech text-[10px] text-[#64748b]">
            μ={active.reputation.mean.toFixed(3)} · LCB={active.reputation.lcb.toFixed(3)}
          </span>
        </div>
        <div className="h-44 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748b" }} />
              <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#64748b" }} />
              <Tooltip />
              <Line type="monotone" dataKey="mean" stroke="#16a34a" strokeWidth={2} dot={{ r: 3 }} />
              <Line
                type="monotone"
                dataKey="lcb"
                stroke="#2563eb"
                strokeWidth={1.75}
                strokeDasharray="4 3"
                dot={{ r: 2 }}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <p className="mt-2 text-[10.5px] text-[#64748b]">
          Trust is earned exclusively from signed task receipts and damped peer reviews — never
          bought or altered by cosmetic XP.
        </p>
      </div>

      <div className="space-y-1">
        {history.slice(-8).reverse().map((ev) => (
          <div key={ev.event_id} className="rounded-lg bg-white px-2.5 py-1.5 font-mono-tech text-[10px]">
            <span className={ev.delta_beta > 0 ? "font-bold text-[#dc2626]" : "font-bold text-[#16a34a]"}>
              {ev.delta_beta > 0 ? `-β ${ev.delta_beta.toFixed(1)}` : `+α ${ev.delta_alpha.toFixed(2)}`}
            </span>{" "}
            → {ev.mean_after.toFixed(3)} · {ev.reason}
          </div>
        ))}
      </div>
    </div>
  );
}
