import { ArrowRight } from "lucide-react";
import type { QuestState, QuestTarget } from "../types";

interface QuestBannerProps {
  quest: QuestState;
  drawerOpen: boolean;
  onViewDetails: (target: QuestTarget) => void;
}

const TONE_STYLES: Record<QuestState["tone"], { dot: string; badge: string; border: string }> = {
  blue: { dot: "bg-[#316a8c]", badge: "bg-[#e1ecf2] text-[#234e68]", border: "border-[#b9cddd]" },
  green: { dot: "bg-[#2f6b4f]", badge: "bg-[#e3efe8] text-[#24553e]", border: "border-[#b8d4c5]" },
  amber: { dot: "bg-[#c48a1d]", badge: "bg-[#f5ebd4] text-[#805510]", border: "border-[#dfc999]" },
  red: {
    dot: "bg-[#a63d2f] animate-pulse",
    badge: "bg-[#f5deda] text-[#8f2d23]",
    border: "border-[#dfb7b0]",
  },
};

export function QuestBanner({ quest, drawerOpen, onViewDetails }: QuestBannerProps) {
  const s = TONE_STYLES[quest.tone];
  const positionClass = drawerOpen
    ? "fixed bottom-3 left-3 right-3 z-30 lg:right-[456px] flex justify-center"
    : "fixed bottom-3 left-1/2 z-30 w-[min(92vw,700px)] -translate-x-1/2";

  return (
    <>
      <div className="pointer-events-none fixed bottom-16 left-3 z-30 hidden rounded-lg border border-[#d4cab7]/40 bg-[#1f2933]/80 px-2.5 py-1 font-mono-tech text-[9.5px] font-medium text-[#fbf8f1] backdrop-blur-sm md:block">
        WASD / Arrows: Walk · E or Click: Inspect · Scroll: Zoom
      </div>
      <div className={`pointer-events-none ${positionClass} transition-all duration-200`}>
        <div
          className={`pointer-events-auto flex w-full max-w-[700px] items-center justify-between gap-3 rounded-xl border ${s.border} bg-[#fbf8f1]/95 px-4 py-2.5 shadow-md backdrop-blur-md`}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${s.dot}`} />
            <span
              className={`shrink-0 rounded-md px-2 py-0.5 font-mono-tech text-[10px] font-bold uppercase ${s.badge}`}
            >
              {quest.stepLabel}
            </span>
            <p className="truncate text-xs font-medium text-[#1f2933] sm:text-[12.5px]">
              {quest.message}
            </p>
          </div>
          <button
            onClick={() => onViewDetails(quest.target)}
            className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-2.5 py-1 text-[11px] font-semibold text-[#2f4858] hover:bg-[#e8decb]"
          >
            View Details <ArrowRight className="h-3 w-3" />
          </button>
        </div>
      </div>
    </>
  );
}
