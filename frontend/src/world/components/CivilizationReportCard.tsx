import { Award, MoreHorizontal } from "lucide-react";
import type { CosmeticProgression, TrustOverview, WorkspaceSummary } from "../../types/domain";
import { computeAverageLcb } from "./activityMetrics";

interface CivilizationReportCardProps {
  userName: string;
  workspace: WorkspaceSummary;
  civilizationName: string;
  motto: string;
  progression?: CosmeticProgression;
  trustOverview?: TrustOverview;
  agentCount: number;
  auditOk: boolean;
  emergencyStopped: boolean;
  onOpenSettings: () => void;
}

export function CivilizationReportCard({
  userName,
  workspace,
  civilizationName,
  motto,
  progression,
  trustOverview,
  agentCount,
  auditOk,
  emergencyStopped,
  onOpenSettings,
}: CivilizationReportCardProps) {
  const avgLcb = computeAverageLcb(trustOverview?.agents ?? []);
  const receiptCount = trustOverview?.summary.receipt_count ?? 0;
  const initials =
    userName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((s) => s[0]?.toUpperCase() ?? "")
      .join("") || "SO";

  const ringClass = emergencyStopped
    ? "ring-[#dc2626] bg-[#fef2f2] text-[#991b1b]"
    : auditOk
      ? "ring-[#2563eb] bg-[#eff6ff] text-[#1d4ed8]"
      : "ring-[#d97706] bg-[#fffbeb] text-[#92400e]";

  return (
    <section className="socio-card p-4" aria-label="Civilization Report">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-bold text-[#0f172a]">Civilization Report</h2>
        <button
          type="button"
          onClick={onOpenSettings}
          aria-label="Open civilization settings"
          className="rounded-full p-1 text-[#64748b] hover:bg-[#f1f5f9] hover:text-[#0f172a]"
        >
          <MoreHorizontal className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-2.5 flex flex-col items-center text-center">
        <div
          className={`flex h-14 w-14 items-center justify-center rounded-full text-lg font-extrabold ring-4 ${ringClass}`}
        >
          {initials}
        </div>
        <div className="mt-2 text-sm font-bold text-[#0f172a]">{userName}</div>
        <div className="mt-0.5 text-xs text-[#64748b]">
          {civilizationName} · {workspace.role}
        </div>
        {motto && (
          <p className="mt-1 line-clamp-1 max-w-[240px] text-[11px] italic text-[#64748b]">
            &ldquo;{motto}&rdquo;
          </p>
        )}

        <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-full bg-[#fef3c7] px-3 py-1 text-[11px] font-bold text-[#92400e]">
          <Award className="h-3.5 w-3.5" />
          <span>
            Tier {progression?.town_tier ?? 1} · {progression?.cosmetic_xp ?? 0} XP
          </span>
        </div>
        <p className="mt-1 text-[10px] text-[#64748b]">
          Cosmetic progression only — separate from Beta LCB
        </p>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-2">
        <div className="rounded-2xl bg-[#f4f7fb] px-2 py-2 text-center">
          <div className="text-[10px] font-semibold text-[#64748b]">Agents</div>
          <div className="mt-0.5 text-sm font-extrabold text-[#0f172a]">
            {agentCount}
          </div>
        </div>
        <div className="rounded-2xl bg-[#f4f7fb] px-2 py-2.5 text-center">
          <div className="text-[10px] font-semibold text-[#64748b]">Receipts</div>
          <div className="mt-0.5 text-sm font-extrabold text-[#0f172a]">
            {receiptCount}
          </div>
        </div>
        <div className="rounded-2xl bg-[#f4f7fb] px-2 py-2.5 text-center">
          <div className="text-[10px] font-semibold text-[#64748b]">Avg LCB</div>
          <div className="mt-0.5 font-mono-tech text-sm font-extrabold text-[#2563eb]">
            {avgLcb !== null ? avgLcb.toFixed(2) : "—"}
          </div>
        </div>
      </div>
    </section>
  );
}
