import { useState } from "react";
import { Coins, MoreHorizontal } from "lucide-react";
import type { ResourceAccount, ResourceType } from "../../types/domain";
import { formatResourceLabel, summarizeResourceSplit } from "./activityMetrics";

interface ResourceTreasuryCardProps {
  accounts: ResourceAccount[];
  onOpenLedger: () => void;
}

const RESOURCE_ORDER: ResourceType[] = [
  "compute_units",
  "materials",
  "research_credits",
  "energy_units",
];

export function ResourceTreasuryCard({ accounts, onOpenLedger }: ResourceTreasuryCardProps) {
  const [selected, setSelected] = useState<ResourceType>("compute_units");
  const split = summarizeResourceSplit(accounts, selected);

  return (
    <section className="socio-card p-4" aria-label="Resource Treasury Ledger">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-bold text-[#0f172a]">Resource Treasury</h2>
        <button
          type="button"
          onClick={onOpenLedger}
          aria-label="Open double-entry ledger"
          className="rounded-full p-1 text-[#64748b] hover:bg-[#f1f5f9] hover:text-[#0f172a]"
        >
          <MoreHorizontal className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-2.5 flex items-center gap-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#eff6ff] text-[#2563eb]">
          <Coins className="h-4 w-4" />
        </span>
        <div>
          <div className="font-mono-tech text-xl font-extrabold leading-none text-[#0f172a]">
            {split.available.toLocaleString()}
          </div>
          <div className="mt-0.5 text-[10px] font-medium text-[#64748b]">
            {formatResourceLabel(selected)} available in treasury
          </div>
        </div>
      </div>

      {/* Resource Type Selector (avoids summing different unit types) */}
      <div className="mt-3 flex flex-wrap gap-1">
        {RESOURCE_ORDER.map((rt) => {
          const active = selected === rt;
          return (
            <button
              key={rt}
              type="button"
              aria-pressed={active}
              onClick={() => setSelected(rt)}
              className={`rounded-full px-2.5 py-1 text-[10.5px] font-semibold transition ${
                active
                  ? "bg-[#eff6ff] text-[#2563eb] ring-1 ring-[#bfdbfe]"
                  : "bg-[#f8fafc] text-[#64748b] hover:bg-[#f1f5f9]"
              }`}
            >
              {formatResourceLabel(rt)}
            </button>
          );
        })}
      </div>

      {/* Reference-inspired split bar: hatched blue vs striped gray */}
      <div className="mt-3 grid grid-cols-2 gap-3 text-[11px]">
        <div>
          <div className="font-semibold text-[#334155]">Available</div>
          <div className="font-mono-tech text-xs text-[#64748b]">
            {split.available.toLocaleString()} ({split.availablePct}%)
          </div>
        </div>
        <div className="border-l border-[#e2e8f0] pl-3">
          <div className="font-semibold text-[#334155]">Escrow / Spent</div>
          <div className="font-mono-tech text-xs text-[#64748b]">
            {split.allocated.toLocaleString()} ({split.allocatedPct}%)
          </div>
        </div>
      </div>

      <div
        className="mt-2.5 flex h-7 w-full gap-1 overflow-hidden rounded-lg"
        role="img"
        aria-label={`${formatResourceLabel(selected)} split: ${split.available} available, ${split.allocated} allocated or escrow`}
      >
        {split.totalTracked === 0 ? (
          <div className="socio-stripe-gray flex w-full items-center justify-center rounded-lg text-[10px] font-semibold text-[#64748b]">
            No ledger balance allocated
          </div>
        ) : (
          <>
            {split.available > 0 && (
              <div
                style={{ width: `${Math.max(8, split.availablePct)}%` }}
                className="socio-hatch-blue h-full rounded-lg transition-all"
              />
            )}
            {split.allocated > 0 && (
              <div
                style={{ width: `${Math.max(8, split.allocatedPct)}%` }}
                className="socio-stripe-gray h-full rounded-lg border border-[#e2e8f0] transition-all"
              />
            )}
          </>
        )}
      </div>

      <button
        type="button"
        onClick={onOpenLedger}
        className="mt-3 w-full rounded-xl border border-[#e2e8f0] bg-[#f8fafc] py-1.5 text-[11px] font-semibold text-[#334155] transition hover:bg-[#eff6ff] hover:text-[#2563eb]"
      >
        Open Ledger & Reconcile
      </button>
    </section>
  );
}
