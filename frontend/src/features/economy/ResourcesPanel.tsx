import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Coins, Scale, ShieldAlert } from "lucide-react";
import { socioApi } from "../../services/api";
import type {
  ContributionsOverview,
  LedgerEntry,
  ReconcileReport,
  ResourceAccount,
  ResourceType,
} from "../../types/domain";

interface ResourcesPanelProps {
  workspaceId: string;
  role: string;
}

const RESOURCE_LABELS: Record<ResourceType, string> = {
  compute_units: "Compute Units",
  materials: "Materials",
  research_credits: "Research Credits",
  energy_units: "Energy Units",
};

export function ResourcesPanel({ workspaceId, role }: ResourcesPanelProps) {
  const [accounts, setAccounts] = useState<ResourceAccount[]>([]);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [contribs, setContribs] = useState<ContributionsOverview | null>(null);
  const [reconcile, setReconcile] = useState<ReconcileReport | null>(null);
  const [allocResource, setAllocResource] = useState<ResourceType>("materials");
  const [allocAmount, setAllocAmount] = useState("100");
  const [allocRef, setAllocRef] = useState("");
  const [allocReason, setAllocReason] = useState("Authorized town budget allocation");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isOwner = role === "owner";
  const isAdmin = role === "owner" || role === "admin";

  const load = async () => {
    const [a, l, c] = await Promise.all([
      socioApi.resources(workspaceId),
      socioApi.resourceLedger(workspaceId),
      socioApi.contributions(workspaceId),
    ]);
    setAccounts(a);
    setLedger(l);
    setContribs(c);
  };

  useEffect(() => {
    setError(null);
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  const handleAllocate = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await socioApi.allocateResources(
        workspaceId,
        {
          resource_type: allocResource,
          amount_units: Number(allocAmount),
          reason: allocReason.trim(),
          source_ref: allocRef.trim() || `grant-${Date.now()}`,
        },
        `alloc-${Date.now()}`,
      );
      setAllocRef("");
      await load();
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleReconcile = async () => {
    setError(null);
    try {
      const rep = await socioApi.reconcileLedger(workspaceId);
      setReconcile(rep);
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  const treasuries = accounts.filter((a) => a.account_kind === "treasury");

  return (
    <div className="space-y-3 text-xs">
      {error && (
        <div role="alert" className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        {(Object.keys(RESOURCE_LABELS) as ResourceType[]).map((rt) => {
          const acc = treasuries.find((t) => t.resource_type === rt);
          return (
            <div key={rt} className="rounded-xl border border-[#e2e8f0] bg-white p-3">
              <div className="text-[10px] font-semibold text-[#64748b]">{RESOURCE_LABELS[rt]}</div>
              <div className="mt-1 font-mono-tech text-base font-bold text-[#0f172a]">
                {acc ? acc.balance_units : 0}
              </div>
              <div className="text-[9.5px] text-[#7b8794]">treasury balance</div>
            </div>
          );
        })}
      </div>

      {isAdmin && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3">
          <div className="flex items-center gap-1.5 font-semibold text-[#0f172a]">
            <Scale className="h-3.5 w-3.5 text-[#2563eb]" /> Double-Entry Reconciliation
          </div>
          <button
            type="button"
            onClick={() => void handleReconcile()}
            className="rounded-lg bg-[#2563eb] px-3 py-1 text-[10.5px] font-semibold text-[#ffffff] hover:bg-[#1d4ed8]"
          >
            Run Audit Check
          </button>
          {reconcile && (
            <div
              className={`mt-1 w-full rounded-lg border px-2.5 py-1.5 text-[10.5px] font-semibold ${
                reconcile.ok
                  ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#166534]"
                  : "border-[#fecaca] bg-[#fef2f2] text-[#dc2626]"
              }`}
            >
              {reconcile.ok ? (
                <span className="inline-flex items-center gap-1">
                  <CheckCircle2 className="h-3.5 w-3.5" /> BALANCED ({reconcile.entry_count}{" "}
                  entries across {reconcile.account_count} accounts)
                </span>
              ) : (
                <span className="inline-flex items-center gap-1">
                  <ShieldAlert className="h-3.5 w-3.5" /> MISMATCH DETECTED — inspect ledger
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {isOwner && (
        <form onSubmit={handleAllocate} className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
          <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
            <Coins className="h-3.5 w-3.5 text-[#16a34a]" /> Authorized Treasury Allocation (Owner)
          </div>
          <div className="grid grid-cols-2 gap-2">
            <select
              value={allocResource}
              onChange={(e) => setAllocResource(e.target.value as ResourceType)}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            >
              {(Object.keys(RESOURCE_LABELS) as ResourceType[]).map((rt) => (
                <option key={rt} value={rt}>
                  {RESOURCE_LABELS[rt]}
                </option>
              ))}
            </select>
            <input
              type="number"
              min={1}
              value={allocAmount}
              onChange={(e) => setAllocAmount(e.target.value)}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            />
          </div>
          <input
            value={allocRef}
            onChange={(e) => setAllocRef(e.target.value)}
            placeholder="Provenance source_ref (e.g. Q1-budget-001)"
            className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
          />
          <input
            value={allocReason}
            onChange={(e) => setAllocReason(e.target.value)}
            className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
          />
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-lg bg-[#16a34a] px-3 py-1.5 font-bold text-[#ffffff] hover:bg-[#15803d] disabled:opacity-50"
          >
            {busy ? "Recording double-entry..." : "Allocate Balanced Units"}
          </button>
        </form>
      )}

      <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
        <div className="mb-1.5 font-bold text-[#0f172a]">
          Append-Only Ledger History ({ledger.length})
        </div>
        {ledger.length === 0 ? (
          <p className="text-[11px] text-[#64748b]">Zero entries recorded (all balances start at 0).</p>
        ) : (
          <div className="max-h-44 space-y-1 overflow-auto">
            {ledger.slice(0, 30).map((e) => (
              <div key={e.entry_id} className="rounded bg-[#f8fafc] px-2 py-1 font-mono-tech text-[9.5px]">
                <span className={e.delta_units > 0 ? "font-bold text-[#16a34a]" : "font-bold text-[#dc2626]"}>
                  {e.delta_units > 0 ? `+${e.delta_units}` : e.delta_units}
                </span>{" "}
                {e.resource_type} · {e.entry_kind} · {e.reason}
              </div>
            ))}
          </div>
        )}
      </div>

      {contribs && (
        <div className="space-y-1.5 rounded-xl border border-[#e2e8f0] bg-white p-3">
          <div className="flex items-center justify-between">
            <span className="font-bold text-[#0f172a]">Contributions &amp; Cosmetic XP</span>
            <span className="rounded-full bg-[#f1f5f9] px-2 py-0.5 font-mono-tech text-[9.5px] font-bold text-[#334155]">
              Tier {contribs.progression.town_tier} · {contribs.progression.cosmetic_xp} XP
            </span>
          </div>
          <p className="text-[10px] text-[#64748b]">{contribs.reputation_independence_note}</p>
          <div className="grid grid-cols-2 gap-2 pt-1 font-mono-tech text-[10.5px]">
            <div className="rounded bg-[#f8fafc] px-2 py-1.5">
              Human verified: <strong>{contribs.totals.human_verified_units}</strong>
            </div>
            <div className="rounded bg-[#f8fafc] px-2 py-1.5">
              Agent verified: <strong>{contribs.totals.agent_verified_units}</strong>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
