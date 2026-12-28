import { Check, MoreHorizontal, Sparkles } from "lucide-react";
import type { DailyActivityBucket } from "./activityMetrics";

interface WeeklyActivityCardProps {
  buckets: DailyActivityBucket[];
  novaMessage: string;
  onOpenTrust: () => void;
}

const RADIUS = 15;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

export function WeeklyActivityCard({
  buckets,
  novaMessage,
  onOpenTrust,
}: WeeklyActivityCardProps) {
  const totalEvents = buckets.reduce((acc, b) => acc + b.total, 0);

  return (
    <section className="socio-card p-4" aria-label="Weekly Verification Activity">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-bold text-[#0f172a]">Weekly Activity</h2>
          <p className="text-[10.5px] text-[#64748b]">
            {totalEvents} real event{totalEvents === 1 ? "" : "s"} in the last 7 days (UTC)
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenTrust}
          aria-label="Open Trust Observatory"
          className="rounded-full p-1 text-[#64748b] hover:bg-[#f1f5f9] hover:text-[#0f172a]"
        >
          <MoreHorizontal className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-3 grid grid-cols-7 gap-1">
        {buckets.map((b) => {
          const strokeDashoffset = CIRCUMFERENCE * (1 - b.ratio);
          const isPeak = b.total > 0 && b.ratio >= 0.99;
          const title = `${b.key}: ${b.receipts} receipt(s), ${b.missions} mission update(s), ${b.contributions} contribution(s)`;
          return (
            <div key={b.key} title={title} className="flex flex-col items-center gap-1">
              <span className="text-[10px] font-medium text-[#64748b]">{b.label}</span>
              <div className="relative flex h-9 w-9 items-center justify-center">
                <svg
                  width="36"
                  height="36"
                  viewBox="0 0 36 36"
                  className="-rotate-90"
                  aria-hidden="true"
                >
                  <circle
                    cx="18"
                    cy="18"
                    r={RADIUS}
                    fill={isPeak ? "#2563eb" : "#f1f5f9"}
                    stroke="#e2e8f0"
                    strokeWidth="3"
                  />
                  {b.ratio > 0 && !isPeak && (
                    <circle
                      cx="18"
                      cy="18"
                      r={RADIUS}
                      fill="none"
                      stroke="#2563eb"
                      strokeWidth="3"
                      strokeLinecap="round"
                      strokeDasharray={CIRCUMFERENCE}
                      strokeDashoffset={strokeDashoffset}
                    />
                  )}
                </svg>
                <span
                  className={`absolute text-[10px] font-bold ${
                    isPeak ? "text-white" : b.total > 0 ? "text-[#1d4ed8]" : "text-[#94a3b8]"
                  }`}
                >
                  {isPeak ? <Check className="h-3.5 w-3.5 stroke-[3]" /> : b.total}
                </span>
              </div>
              <span className="font-mono-tech text-[9px] text-[#64748b]">{b.total}</span>
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex items-start gap-2 rounded-2xl bg-[#fff7ed] px-3 py-2 text-[10.5px] leading-snug text-[#9a3412]">
        <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#ea580c]" />
        <span>
          <strong className="font-bold">NOVA:</strong> {novaMessage}
        </span>
      </div>
    </section>
  );
}
