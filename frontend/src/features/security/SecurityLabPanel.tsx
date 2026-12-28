import { ShieldAlert, ShieldCheck } from "lucide-react";
import type { AttackScenario, SecurityLabResult } from "../../types/domain";

interface SecurityLabPanelProps {
  busy: AttackScenario | null;
  latestResult: SecurityLabResult | null;
  onRun: (scenario: AttackScenario) => Promise<void>;
}

const SCENARIOS: Array<{ id: AttackScenario; title: string; desc: string }> = [
  {
    id: "impersonation",
    title: "A. Impersonation",
    desc: "Homoglyph clone, forged Ed25519 signature, replay attack, and tampered AgentCard.",
  },
  {
    id: "fake_reviews",
    title: "B. Fake Reviews & Sybils",
    desc: "5 same-owner Sybils, no-receipt review, and colluding approved owners (honestly damped).",
  },
  {
    id: "bad_work",
    title: "C. Bad Work & Sleeper",
    desc: "Wrong roots, malformed output, sleeper canary cheat, and AST injection payloads.",
  },
];

export function SecurityLabPanel({ busy, latestResult, onRun }: SecurityLabPanelProps) {
  return (
    <div className="space-y-3 text-xs">
      <div className="rounded-xl border border-[#bfdbfe] bg-[#eff6ff] p-3 text-[#2563eb]">
        <div className="flex items-center gap-1.5 font-bold">
          <ShieldCheck className="h-4 w-4" /> ISOLATED SANDBOX
        </div>
        <p className="mt-1 leading-relaxed">
          Simulations execute against a throwaway ephemeral SQLite DB with fresh random keys.
          Production data, real owners, and live audit logs are never modified.
        </p>
      </div>

      <div className="space-y-2">
        {SCENARIOS.map((sc) => (
          <button
            key={sc.id}
            disabled={Boolean(busy)}
            onClick={() => void onRun(sc.id)}
            className="w-full rounded-xl border border-[#e2e8f0] bg-white p-3 text-left transition hover:bg-[#fffbeb] disabled:opacity-50"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-[#0f172a]">{sc.title}</span>
              <ShieldAlert className="h-3.5 w-3.5 text-[#dc2626]" />
            </div>
            <p className="mt-1 text-[11px] text-[#64748b]">{sc.desc}</p>
            {busy === sc.id && (
              <div className="mt-1.5 font-mono-tech text-[10px] font-bold text-[#92400e]">
                Running in isolated sandbox...
              </div>
            )}
          </button>
        ))}
      </div>

      {latestResult && (
        <div className="rounded-xl border border-[#e2e8f0] bg-[#0f172a] p-3 text-[#f8fafc]">
          <div className="mb-2 flex items-center justify-between text-[11px] font-bold">
            <span>
              {latestResult.scenario.toUpperCase()} · {latestResult.environment_label}
            </span>
            <span
              className={`rounded px-2 py-0.5 font-mono-tech text-[10px] ${
                latestResult.overall_verdict === "BLOCKED"
                  ? "bg-[#16a34a] text-white"
                  : latestResult.overall_verdict === "PARTIAL"
                    ? "bg-[#c48a1d] text-[#0f172a]"
                    : "bg-[#dc2626] text-white"
              }`}
            >
              {latestResult.overall_verdict}
            </span>
          </div>
          <pre className="campus-scroll max-h-72 overflow-auto whitespace-pre-wrap font-mono-tech text-[9.5px] leading-relaxed">
            {latestResult.output ?? latestResult.raw_report}
          </pre>
        </div>
      )}
    </div>
  );
}
