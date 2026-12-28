import { useEffect, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  FileCheck2,
  KeyRound,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { socioApi } from "../../services/api";
import type {
  AgentProfile,
  AgentTrustDetail,
  FailedVerificationReport,
  MissionEvidenceReport,
  TrustCompareRow,
  TrustMissionSummary,
  TrustOverview,
  TrustReceiptDetail,
  TrustReceiptSummary,
  TrustReceiptVerification,
  WorkspaceAuditReport,
} from "../../types/domain";

type ObservatoryTab = "overview" | "agent" | "receipts" | "evidence" | "failures";

interface TrustObservatoryPanelProps {
  workspaceId: string;
  agents: AgentProfile[];
  selectedAgentId: string | null;
  onSelectAgent: (id: string) => void;
}

const TABS: Array<{ id: ObservatoryTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "agent", label: "Agent Score" },
  { id: "receipts", label: "Receipts" },
  { id: "evidence", label: "Evidence" },
  { id: "failures", label: "Failures & Audit" },
];

export function TrustObservatoryPanel({
  workspaceId,
  agents,
  selectedAgentId,
  onSelectAgent,
}: TrustObservatoryPanelProps) {
  const [tab, setTab] = useState<ObservatoryTab>("overview");
  const [overview, setOverview] = useState<TrustOverview | null>(null);
  const [agentDetail, setAgentDetail] = useState<AgentTrustDetail | null>(null);
  const [receipts, setReceipts] = useState<TrustReceiptSummary[]>([]);
  const [receiptOutcomeFilter, setReceiptOutcomeFilter] = useState<string>("");
  const [activeReceipt, setActiveReceipt] = useState<TrustReceiptDetail | null>(null);
  const [receiptCheck, setReceiptCheck] = useState<TrustReceiptVerification | null>(null);
  const [missions, setMissions] = useState<TrustMissionSummary[]>([]);
  const [selectedMissionId, setSelectedMissionId] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<MissionEvidenceReport | null>(null);
  const [failures, setFailures] = useState<FailedVerificationReport | null>(null);
  const [audit, setAudit] = useState<WorkspaceAuditReport | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareRows, setCompareRows] = useState<TrustCompareRow[]>([]);
  const [busyVerify, setBusyVerify] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activeAgentId = selectedAgentId ?? agents[0]?.agent_id ?? null;

  useEffect(() => {
    setError(null);
    socioApi
      .trustOverview(workspaceId)
      .then((ov) => {
        setOverview(ov);
        if (compareIds.length === 0 && ov.agents.length > 0) {
          setCompareIds(ov.agents.map((a) => a.agent_id));
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  useEffect(() => {
    if (tab !== "overview" || compareIds.length === 0) return;
    socioApi
      .trustCompare(workspaceId, compareIds)
      .then(setCompareRows)
      .catch(() => {
        // fallback silently to overview agents
      });
  }, [tab, workspaceId, compareIds]);

  useEffect(() => {
    if (tab !== "agent" || !activeAgentId) return;
    setError(null);
    socioApi
      .trustAgentDetail(workspaceId, activeAgentId)
      .then(setAgentDetail)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [tab, workspaceId, activeAgentId]);

  useEffect(() => {
    if (tab !== "receipts") return;
    setError(null);
    socioApi
      .trustReceipts(workspaceId, {
        outcome: receiptOutcomeFilter || undefined,
      })
      .then(setReceipts)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [tab, workspaceId, receiptOutcomeFilter]);

  useEffect(() => {
    if (tab !== "evidence") return;
    setError(null);
    socioApi
      .trustMissions(workspaceId)
      .then((list) => {
        setMissions(list);
        if (list.length > 0 && !selectedMissionId) {
          setSelectedMissionId(list[0].mission_id);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [tab, workspaceId, selectedMissionId]);

  useEffect(() => {
    if (tab !== "evidence" || !selectedMissionId) return;
    socioApi
      .trustMissionEvidence(workspaceId, selectedMissionId)
      .then(setEvidence)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [tab, workspaceId, selectedMissionId]);

  useEffect(() => {
    if (tab !== "failures") return;
    setError(null);
    Promise.all([socioApi.trustFailures(workspaceId), socioApi.trustAudit(workspaceId)])
      .then(([f, a]) => {
        setFailures(f);
        setAudit(a);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [tab, workspaceId]);

  const handleOpenReceipt = async (receiptId: string) => {
    setError(null);
    setReceiptCheck(null);
    try {
      const detail = await socioApi.trustReceiptDetail(workspaceId, receiptId);
      setActiveReceipt(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleVerifyReceipt = async (receiptId: string) => {
    setBusyVerify(true);
    setError(null);
    try {
      const check = await socioApi.trustVerifyReceipt(workspaceId, receiptId);
      setReceiptCheck(check);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyVerify(false);
    }
  };

  const timelineData = agentDetail
    ? [
        {
          label: "prior",
          mean: Number(
            (
              agentDetail.explanation.prior_alpha /
              (agentDetail.explanation.prior_alpha + agentDetail.explanation.prior_beta)
            ).toFixed(4),
          ),
          lcb: 0.2138,
        },
        ...agentDetail.history.map((h, idx) => ({
          label: `#${idx + 1}`,
          mean: Number(h.mean_after.toFixed(4)),
          lcb: Number(h.lcb_after.toFixed(4)),
        })),
      ]
    : [];

  return (
    <div className="space-y-3 text-xs">
      <div
        role="tablist"
        aria-label="Trust Observatory sections"
        className="flex flex-wrap gap-1 rounded-xl border border-[#e2e8f0] bg-[#f1f5f9] p-1"
      >
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
              tab === t.id
                ? "bg-white text-[#0f172a] shadow-sm"
                : "text-[#64748b] hover:text-[#0f172a]"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]"
        >
          {error}
        </div>
      )}

      {tab === "overview" && (
        <div className="space-y-3">
          {overview && (
            <>
              <div className="rounded-xl border border-[#bfdbfe] bg-[#eff6ff] p-3 text-[11px] text-[#1e40af]">
                <div className="flex items-center gap-1.5 font-bold">
                  <Sparkles className="h-3.5 w-3.5" /> NOVA · Evidence Summary
                </div>
                <p className="mt-1 leading-relaxed">{overview.nova_explanation}</p>
              </div>

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <StatCard label="Granted Agents" value={String(overview.summary.agent_count)} />
                <StatCard label="Scoped Receipts" value={String(overview.summary.receipt_count)} />
                <StatCard
                  label="Failures / Flags"
                  value={String(overview.summary.failed_count)}
                  tone={overview.summary.failed_count > 0 ? "warn" : "ok"}
                />
                <StatCard
                  label="Audit Chain"
                  value={
                    overview.summary.audit_ok
                      ? `INTACT (${overview.summary.audit_count})`
                      : "TAMPERED"
                  }
                  tone={overview.summary.audit_ok ? "ok" : "bad"}
                />
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-bold text-[#0f172a]">
                    <BarChart3 className="h-3.5 w-3.5 text-[#2563eb]" /> Agent Trust Comparison (μ
                    vs LCB)
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {overview.agents.map((a) => {
                      const active = compareIds.includes(a.agent_id);
                      return (
                        <button
                          key={a.agent_id}
                          type="button"
                          onClick={() =>
                            setCompareIds((prev) =>
                              prev.includes(a.agent_id)
                                ? prev.length > 1
                                  ? prev.filter((x) => x !== a.agent_id)
                                  : prev
                                : [...prev, a.agent_id],
                            )
                          }
                          className={`rounded-full px-2 py-0.5 text-[9.5px] font-semibold ${
                            active
                              ? "bg-[#2563eb] text-[#ffffff]"
                              : "bg-[#f1f5f9] text-[#64748b]"
                          }`}
                        >
                          {a.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="h-44 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={(compareRows.length > 0 ? compareRows : overview.agents).map((a) => ({
                        name: a.name,
                        mean: Number(a.mean.toFixed(3)),
                        lcb: Number(a.lcb.toFixed(3)),
                      }))}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#64748b" }} />
                      <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#64748b" }} />
                      <Tooltip />
                      <Bar dataKey="mean" fill="#16a34a" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="lcb" fill="#2563eb" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                {overview.reputation_independence_note && (
                  <p className="mt-2 rounded-lg bg-[#f8fafc] px-2.5 py-1.5 text-[10px] text-[#334155]">
                    {overview.reputation_independence_note}
                  </p>
                )}
              </div>

              <div className="overflow-x-auto rounded-xl border border-[#e2e8f0] bg-white">
                <table className="w-full text-left text-[11px]">
                  <thead className="border-b border-[#e2e8f0] bg-[#f8fafc] text-[#64748b]">
                    <tr>
                      <th className="px-2.5 py-2 font-semibold">Agent</th>
                      <th className="px-2.5 py-2 font-semibold">Mean</th>
                      <th className="px-2.5 py-2 font-semibold">LCB</th>
                      <th className="px-2.5 py-2 font-semibold">Pass / Fail</th>
                      <th className="px-2.5 py-2 font-semibold">Confidence</th>
                      <th className="px-2.5 py-2 font-semibold">Identity</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.agents.map((a) => (
                      <tr
                        key={a.agent_id}
                        className="cursor-pointer border-b border-[#f0e9db] hover:bg-[#faf6ee]"
                        onClick={() => {
                          onSelectAgent(a.agent_id);
                          setTab("agent");
                        }}
                      >
                        <td className="px-2.5 py-2 font-semibold text-[#0f172a]">{a.name}</td>
                        <td className="px-2.5 py-2 font-mono-tech">{a.mean.toFixed(3)}</td>
                        <td className="px-2.5 py-2 font-mono-tech">{a.lcb.toFixed(3)}</td>
                        <td className="px-2.5 py-2 font-mono-tech">
                          {a.verified_passes} / {a.verified_failures}
                        </td>
                        <td className="px-2.5 py-2 capitalize">{a.confidence_tier}</td>
                        <td className="px-2.5 py-2">
                          {a.verified_identity && a.card_signature_valid ? (
                            <span className="inline-flex items-center gap-1 font-semibold text-[#16a34a]">
                              <ShieldCheck className="h-3 w-3" /> Verified
                            </span>
                          ) : (
                            <span className="font-semibold text-[#dc2626]">Check</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {tab === "agent" && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-1">
            {agents.map((a) => (
              <button
                key={a.agent_id}
                type="button"
                onClick={() => onSelectAgent(a.agent_id)}
                className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold ${
                  a.agent_id === activeAgentId
                    ? "bg-[#2563eb] text-[#ffffff]"
                    : "bg-[#f1f5f9] text-[#64748b]"
                }`}
              >
                {a.name}
              </button>
            ))}
          </div>

          {agentDetail && (
            <>
              <div className="rounded-xl border border-[#bfdbfe] bg-[#eff6ff] p-3 text-[11px] text-[#1e40af]">
                <div className="flex items-center gap-1.5 font-bold">
                  <Sparkles className="h-3.5 w-3.5" /> NOVA · Why this score?
                </div>
                <p className="mt-1 leading-relaxed">{agentDetail.nova_explanation}</p>
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="mb-2 flex items-center justify-between">
                  <span className="font-bold text-[#0f172a]">
                    Reputation Timeline · {agentDetail.agent.name}
                  </span>
                  <span className="font-mono-tech text-[10px] text-[#64748b]">
                    μ={agentDetail.explanation.mean.toFixed(3)} · LCB=
                    {agentDetail.explanation.lcb.toFixed(3)}
                  </span>
                </div>
                <div className="h-44 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={timelineData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748b" }} />
                      <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#64748b" }} />
                      <Tooltip />
                      <Line
                        type="monotone"
                        dataKey="mean"
                        stroke="#16a34a"
                        strokeWidth={2}
                        dot={{ r: 3 }}
                      />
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
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3">
                <div className="font-bold text-[#0f172a]">Beta LCB Calculation Breakdown</div>
                <code className="mt-1 block rounded bg-white px-2 py-1 font-mono-tech text-[10px]">
                  {agentDetail.explanation.formula}
                </code>
                <dl className="mt-2 grid grid-cols-2 gap-1 text-[11px] sm:grid-cols-3">
                  <dt className="text-[#64748b]">α / β (raw)</dt>
                  <dd className="font-mono-tech sm:col-span-2">
                    {agentDetail.explanation.alpha} / {agentDetail.explanation.beta}
                  </dd>
                  <dt className="text-[#64748b]">Std dev (σ) / z</dt>
                  <dd className="font-mono-tech sm:col-span-2">
                    {agentDetail.explanation.std} / {agentDetail.explanation.lcb_z}
                  </dd>
                  <dt className="text-[#64748b]">Confidence tier</dt>
                  <dd className="capitalize sm:col-span-2">
                    {agentDetail.explanation.confidence_tier}
                  </dd>
                  <dt className="text-[#64748b]">Decay half-life</dt>
                  <dd className="font-mono-tech sm:col-span-2">
                    {agentDetail.explanation.policy_weights.decay_half_life_hours} h
                  </dd>
                </dl>
                <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[10.5px] text-[#334155]">
                  {agentDetail.explanation.factors.map((f) => (
                    <li key={f}>{f}</li>
                  ))}
                </ul>
              </div>

              <div className="space-y-1">
                <div className="font-bold text-[#0f172a]">Reputation Event History</div>
                {agentDetail.history.length === 0 ? (
                  <p className="rounded-lg bg-white px-3 py-2 text-[11px] text-[#64748b]">
                    No verified receipt events recorded yet (still at neutral prior).
                  </p>
                ) : (
                  agentDetail.history
                    .slice(-12)
                    .reverse()
                    .map((ev) => (
                      <div
                        key={ev.event_id}
                        className="rounded-lg border border-[#f1f5f9] bg-white px-2.5 py-1.5 font-mono-tech text-[10px]"
                      >
                        <span
                          className={
                            ev.delta_beta > 0
                              ? "font-bold text-[#dc2626]"
                              : "font-bold text-[#16a34a]"
                          }
                        >
                          {ev.delta_beta > 0
                            ? `-β ${ev.delta_beta.toFixed(1)}`
                            : `+α ${ev.delta_alpha.toFixed(2)}`}
                        </span>{" "}
                        → μ={ev.mean_after.toFixed(3)}, LCB={ev.lcb_after.toFixed(3)} · {ev.reason}
                      </div>
                    ))
                )}
              </div>
            </>
          )}
        </div>
      )}

      {tab === "receipts" && (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-[#0f172a]">Workspace Signed Receipts</span>
            <select
              aria-label="Filter receipts by outcome"
              value={receiptOutcomeFilter}
              onChange={(e) => setReceiptOutcomeFilter(e.target.value)}
              className="rounded-lg border border-[#e2e8f0] bg-white px-2 py-1 text-[11px]"
            >
              <option value="">All outcomes</option>
              <option value="pass">pass</option>
              <option value="wrong_answer">wrong_answer</option>
              <option value="malformed">malformed</option>
              <option value="canary_fail">canary_fail</option>
              <option value="timeout">timeout</option>
              <option value="cancelled">cancelled</option>
            </select>
          </div>

          {receipts.length === 0 ? (
            <div className="rounded-xl border border-[#e2e8f0] bg-white p-3 text-[11px] text-[#64748b]">
              No signed receipts belong to missions in this workspace yet. Launch a verified
              mission to inspect Ed25519 receipts here.
            </div>
          ) : (
            <div className="space-y-1.5">
              {receipts.map((r) => (
                <button
                  key={r.receipt_id}
                  type="button"
                  onClick={() => void handleOpenReceipt(r.receipt_id)}
                  className="flex w-full items-center justify-between rounded-xl border border-[#e2e8f0] bg-white px-3 py-2 text-left hover:bg-[#faf6ee]"
                >
                  <div>
                    <div className="font-mono-tech text-[10.5px] font-bold text-[#0f172a]">
                      {r.receipt_id} · {r.agent_id} ({r.role})
                    </div>
                    <div className="text-[10.5px] text-[#64748b]">{r.mission_title}</div>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      r.outcome === "pass"
                        ? "bg-[#f0fdf4] text-[#166534]"
                        : "bg-[#fef2f2] text-[#dc2626]"
                    }`}
                  >
                    {r.outcome}
                  </span>
                </button>
              ))}
            </div>
          )}

          {activeReceipt && (
            <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 font-bold text-[#0f172a]">
                  <FileCheck2 className="h-3.5 w-3.5" /> {activeReceipt.receipt_id}
                </span>
                <button
                  type="button"
                  disabled={busyVerify}
                  onClick={() => void handleVerifyReceipt(activeReceipt.receipt_id)}
                  className="inline-flex items-center gap-1 rounded-lg bg-[#2563eb] px-2.5 py-1 text-[10.5px] font-semibold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50"
                >
                  <KeyRound className="h-3 w-3" />{" "}
                  {busyVerify ? "Verifying..." : "Verify Ed25519 Signature"}
                </button>
              </div>
              <div className="font-mono-tech text-[10px] break-all text-[#334155]">
                output_sha256: {activeReceipt.output_sha256}
              </div>
              <pre className="max-h-40 overflow-auto rounded-lg bg-white p-2 font-mono-tech text-[10px]">
                {JSON.stringify(activeReceipt.verifier_details, null, 2)}
              </pre>
              {receiptCheck && (
                <div
                  className={`rounded-lg border px-2.5 py-2 text-[11px] ${
                    receiptCheck.signature_valid
                      ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#166534]"
                      : "border-[#fecaca] bg-[#fef2f2] text-[#dc2626]"
                  }`}
                >
                  <div className="flex items-center gap-1.5 font-bold">
                    {receiptCheck.signature_valid ? (
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    ) : (
                      <ShieldAlert className="h-3.5 w-3.5" />
                    )}
                    {receiptCheck.signature_valid
                      ? "SIGNATURE VALID (Ed25519)"
                      : "SIGNATURE INVALID"}
                  </div>
                  <p className="mt-1">{receiptCheck.nova_explanation}</p>
                  <div className="mt-1 font-mono-tech text-[9.5px] break-all opacity-80">
                    server_pubkey_b64: {receiptCheck.server_pubkey_b64}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "evidence" && (
        <div className="space-y-3">
          {missions.length === 0 ? (
            <div className="rounded-xl border border-[#e2e8f0] bg-white p-3 text-[11px] text-[#64748b]">
              No workspace missions recorded yet.
            </div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {missions.map((m) => (
                <button
                  key={m.mission_id}
                  type="button"
                  onClick={() => setSelectedMissionId(m.mission_id)}
                  className={`rounded-lg border px-2.5 py-1.5 text-[10.5px] font-semibold ${
                    m.mission_id === selectedMissionId
                      ? "border-[#2563eb] bg-[#2563eb] text-[#ffffff]"
                      : "border-[#e2e8f0] bg-white text-[#0f172a]"
                  }`}
                >
                  {m.title.slice(0, 28)} ({m.status})
                </button>
              ))}
            </div>
          )}

          {evidence && (
            <div className="space-y-2.5">
              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="font-bold text-[#0f172a]">{evidence.mission.title}</div>
                <div className="mt-1 font-mono-tech text-[10px] text-[#64748b]">
                  {evidence.mission.mission_id} · {evidence.mission.task_type} ·{" "}
                  {evidence.mission.status} · profile={evidence.mission.verification_profile}
                </div>
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="mb-1.5 font-bold text-[#0f172a]">Stages ({evidence.stages.length})</div>
                <div className="space-y-1">
                  {evidence.stages.map((s) => (
                    <div key={s.stage_id} className="rounded bg-[#f8fafc] px-2 py-1 text-[10.5px]">
                      <strong>
                        {s.stage_order}. {s.stage_name}
                      </strong>{" "}
                      — {s.stage_status}
                      {s.output_summary ? ` · ${s.output_summary}` : ""}
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="mb-1.5 font-bold text-[#0f172a]">
                  Artifacts &amp; SHA-256 Integrity ({evidence.artifacts.length})
                </div>
                {evidence.artifacts.length === 0 ? (
                  <p className="text-[10.5px] text-[#64748b]">No artifacts stored.</p>
                ) : (
                  <div className="space-y-1.5">
                    {evidence.artifacts.map((a) => {
                      const status =
                        a.integrity_status ??
                        (a.integrity_ok === true
                          ? "verified"
                          : a.integrity_ok === false
                            ? "tampered"
                            : "unverifiable");
                      const badgeCls =
                        status === "verified"
                          ? "bg-[#f0fdf4] text-[#166534]"
                          : status === "tampered"
                            ? "bg-[#fef2f2] text-[#dc2626]"
                            : "bg-[#fffbeb] text-[#92400e]";
                      const badgeTxt =
                        status === "verified"
                          ? "VERIFIED · SHA-256 MATCH"
                          : status === "tampered"
                            ? "TAMPERED · HASH MISMATCH"
                            : "UNVERIFIABLE";
                      return (
                        <div
                          key={a.artifact_id}
                          className={`rounded border p-2 ${
                            status === "tampered"
                              ? "border-[#fecaca] bg-[#fbf0ee]"
                              : status === "unverifiable"
                                ? "border-[#fde68a] bg-[#faf3e3]"
                                : "border-[#f1f5f9]"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-[#0f172a]">{a.title}</span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[9.5px] font-bold ${badgeCls}`}
                            >
                              {badgeTxt}
                            </span>
                          </div>
                          {a.integrity_reason && (
                            <p className="mt-1 text-[10px] text-[#334155]">{a.integrity_reason}</p>
                          )}
                          <div className="mt-1 font-mono-tech text-[9.5px] break-all text-[#64748b]">
                            expected: {a.content_hash || "(missing)"}
                          </div>
                          {a.computed_hash && status === "tampered" && (
                            <div className="mt-0.5 font-mono-tech text-[9.5px] break-all font-semibold text-[#dc2626]">
                              computed: {a.computed_hash}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                <div className="mb-1.5 font-bold text-[#0f172a]">
                  Linked Signed Receipts ({evidence.receipts.length})
                </div>
                {evidence.receipts.length === 0 ? (
                  <p className="text-[10.5px] text-[#64748b]">
                    No signed execution receipts linked to this mission.
                  </p>
                ) : (
                  <div className="space-y-1">
                    {evidence.receipts.map((r) => (
                      <div
                        key={r.receipt_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded bg-[#f8fafc] px-2 py-1.5 font-mono-tech text-[10px]"
                      >
                        <span>
                          {r.receipt_id} · {r.agent_id} ({r.role}) · {r.outcome}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[9px] font-bold ${
                            r.signature_valid
                              ? "bg-[#f0fdf4] text-[#166534]"
                              : "bg-[#fef2f2] text-[#dc2626]"
                          }`}
                        >
                          {r.signature_valid ? "ED25519 VALID" : "ED25519 INVALID"}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {evidence.decisions.length > 0 && (
                <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
                  <div className="mb-1.5 font-bold text-[#0f172a]">
                    Discovery Decisions ({evidence.decisions.length})
                  </div>
                  <div className="space-y-1">
                    {evidence.decisions.map((d) => (
                      <div
                        key={d.decision_id}
                        className="rounded bg-[#f8fafc] px-2 py-1.5 text-[10px] text-[#334155]"
                      >
                        <strong className="text-[#0f172a]">
                          {d.stage} ({d.mode}) → {d.selected_agent_id ?? "none"}:
                        </strong>{" "}
                        {d.reason}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "failures" && failures && audit && (
        <div className="space-y-3">
          <div
            className={`rounded-xl border p-3 ${
              audit.ok
                ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#166534]"
                : "border-[#fecaca] bg-[#fef2f2] text-[#dc2626]"
            }`}
          >
            <div className="flex items-center gap-1.5 font-bold">
              {audit.ok ? (
                <ShieldCheck className="h-4 w-4" />
              ) : (
                <AlertTriangle className="h-4 w-4" />
              )}
              Audit Hash Chain: {audit.ok ? `INTACT (${audit.count} entries)` : "CHECK FAILED"}
            </div>
            <div className="mt-1 font-mono-tech text-[9.5px] break-all opacity-90">
              head_hash: {audit.head_hash}
            </div>
          </div>

          <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
            <div className="mb-1.5 font-bold text-[#0f172a]">
              Failed Verifications &amp; Flagged Missions ({failures.total_issues})
            </div>
            {failures.total_issues === 0 ? (
              <p className="text-[11px] text-[#64748b]">
                No failed verification receipts or limited-capability flags in this workspace.
              </p>
            ) : (
              <div className="space-y-1.5">
                {failures.failed_receipts.map((fr) => (
                  <div
                    key={fr.receipt_id}
                    className="rounded-lg border border-[#fecaca] bg-[#fbf0ee] px-2.5 py-1.5 text-[10.5px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <strong>
                        {fr.receipt_id} ({fr.outcome})
                      </strong>
                      {fr.failure_category && (
                        <span className="rounded bg-[#fef2f2] px-1.5 py-0.5 font-mono-tech text-[9px] font-bold text-[#dc2626]">
                          {fr.failure_category}
                        </span>
                      )}
                    </div>
                    <div>
                      {fr.agent_id} · {fr.mission_title}
                    </div>
                    {fr.remediation_hint && (
                      <div className="mt-0.5 text-[10px] text-[#64748b]">
                        Next step: {fr.remediation_hint}
                      </div>
                    )}
                  </div>
                ))}
                {failures.flagged_missions.map((fm) => (
                  <div
                    key={fm.mission_id}
                    className="rounded-lg border border-[#fde68a] bg-[#faf3e3] px-2.5 py-1.5 text-[10.5px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <strong>
                        {fm.title} ({fm.status})
                      </strong>
                      {fm.failure_category && (
                        <span className="rounded bg-[#efe2be] px-1.5 py-0.5 font-mono-tech text-[9px] font-bold text-[#92400e]">
                          {fm.failure_category}
                        </span>
                      )}
                    </div>
                    {fm.reasons.length > 0 && <div>{fm.reasons.join("; ")}</div>}
                    {fm.remediation_hint && (
                      <div className="mt-0.5 text-[10px] text-[#64748b]">
                        Next step: {fm.remediation_hint}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
            <div className="mb-1.5 font-bold text-[#0f172a]">
              Scoped Audit Events ({audit.events.length})
            </div>
            <div className="max-h-48 space-y-1 overflow-auto">
              {audit.events.map((ev) => (
                <div
                  key={ev.seq}
                  className="rounded bg-[#f8fafc] px-2 py-1 font-mono-tech text-[9.5px]"
                >
                  #{ev.seq} [{ev.scope}] {ev.event_type} · {ev.actor_id}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function StatCard({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: string;
  tone?: "neutral" | "ok" | "warn" | "bad";
}) {
  const cls =
    tone === "ok"
      ? "text-[#16a34a]"
      : tone === "warn"
        ? "text-[#8c5a08]"
        : tone === "bad"
          ? "text-[#dc2626]"
          : "text-[#0f172a]";
  return (
    <div className="rounded-xl border border-[#e2e8f0] bg-white p-2.5">
      <div className="text-[10px] text-[#64748b]">{label}</div>
      <div className={`mt-0.5 font-mono-tech text-xs font-bold ${cls}`}>{value}</div>
    </div>
  );
}
