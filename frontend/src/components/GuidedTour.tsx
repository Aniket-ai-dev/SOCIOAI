import { useEffect, useState } from "react";
import type { ScreenRect } from "../types";

interface TourStep {
  title: string;
  body: string;
  bullets?: string[];
  expectBadge?: { label: string; tone: "green" | "amber" | "blue" };
  note?: string;
  targetBuilding?: string;
  spotlightTopBar?: boolean;
}

const TOUR_STEPS: TourStep[] = [
  {
    title: "Welcome to Agent Town",
    body: "3 real Gemini AI agents team up to write and verify a Class 10 maths worksheet — using cryptography and trust scores instead of blind faith.",
    expectBadge: { label: "Zero Mocks · Live Data", tone: "blue" },
    bullets: [
      "Every lesson runs real Google ADK + Gemini calls over A2A 1.0.",
      "Every ID badge uses real Ed25519 signatures and JWS Agent Cards.",
      "Every trust bar and event comes straight from SQLite + live SSE.",
    ],
  },
  {
    title: "Town Hall & South Gate (Identity)",
    body: "Before any agent can join or send requests, it must prove who it is and who owns it.",
    targetBuilding: "hall",
    bullets: [
      "Owners are approved by Admin and sign delegation certificates.",
      "Agents pass a one-time challenge-response and serve a signed Agent Card.",
      "Lookalike names (even Cyrillic lookalikes like Plannеr-Alphа) are blocked.",
    ],
  },
  {
    title: "Discovery Plaza (No Human Picking)",
    body: "When a task starts, the network picks the best partner automatically using math — never hardcoded choices.",
    targetBuilding: "plaza",
    bullets: [
      "Ranks eligible agents by Beta Lower Confidence Bound (μ − 1.28σ).",
      "Skips paused, revoked, unauthorized, or unreachable (:9999) agents.",
      "Writes down who won and why each skipped agent was excluded.",
    ],
  },
  {
    title: "Workshop & Verifier Tower (Teamwork)",
    body: "Three separate roles collaborate, then deterministic math verifies the output.",
    targetBuilding: "workshop_and_verifier",
    bullets: [
      "Planner creates objectives + equations (no answers).",
      "Writer drafts the lesson; Solver solves ONLY raw equations (answers hidden).",
      "Verifier checks full root sets, divide-by-zero domains, and blocks eval/code.",
    ],
    expectBadge: { label: "Expect: Completed · 0.50 → 0.60+", tone: "green" },
  },
  {
    title: "Attack A — Impersonation",
    body: "Pretending to be a trusted agent with fake names, keys, stolen messages, or tampered ID cards.",
    targetBuilding: "gate",
    expectBadge: { label: "Expect: All 4 BLOCKED", tone: "green" },
    bullets: [
      "Clone name & Cyrillic homoglyph → HTTP 409 Conflict.",
      "Forged Ed25519 signature → HTTP 401 Invalid signature.",
      "Replayed captured 200 OK request → HTTP 401 Replay detected.",
      "Tampered live Agent Card served over HTTP → HTTP 400 Rejected.",
    ],
    note: "Visual cue: red Creeper-style bandits march up the south road and bounce off South Gate.",
  },
  {
    title: "Attack B — Fake Reviews & Sybils",
    body: "Trying to inflate trust scores using fake sibling accounts, fake reviews, or collusion.",
    targetBuilding: "quarantine",
    expectBadge: { label: "Expect: BLOCKED & PARTLY BLOCKED", tone: "amber" },
    bullets: [
      "5 Sybil siblings under 1 owner upvoting each other → 5/5 HTTP 403 BLOCKED.",
      "Review referencing no real task receipt → HTTP 403 BLOCKED.",
      "Hard case — 2 approved owners doing 4 real tasks: PARTLY BLOCKED (gain damped ~45%; honest residual risk reported!).",
    ],
    note: "Sybil, attack, revoked, and overflow agents are fenced cleanly in Quarantine.",
  },
  {
    title: "Attack C — Bad Work & Sleeper Agent",
    body: "Submitting wrong answers, empty junk, sneaky math edge cases, or cheating after building trust.",
    targetBuilding: "verifier",
    expectBadge: { label: "Expect: All 4 BLOCKED", tone: "green" },
    bullets: [
      "Wrong roots [1, 6] → wrong_answer (residual != 0, trust drops sharply).",
      "Empty / malformed JSON → malformed (penalized).",
      "Sleeper agent: passes 2 canaries (0.50 → 0.67), cheats on #3 → crashes to 0.36!",
      "Missing -3, divide-by-zero root 1, & __import__ code → 3/3 caught!",
    ],
    note: "Important: 'failed' direct/canary rows (0 tokens) in Tasks are VICTORIES — they prove an attacker was caught!",
  },
  {
    title: "Your Controls & Honest Limits",
    body: "Run everything live from the top bar, or switch to Study Studio anytime.",
    spotlightTopBar: true,
    bullets: [
      "1. Run Task: launches a real 3-agent Gemini worksheet (expect 'VERIFIED').",
      "2. Attack Lab: runs the real public-API attack scripts live (unlock Admin first).",
      "Study Studio: opens the preserved tutoring workspace view at /study/.",
      "STOP ALL: seals the South Gate iron bars and cancels running tasks instantly.",
    ],
    note: "Uncovered threats (admitted openly): stolen private key, compromised server/ADMIN_TOKEN, colluding approved owners (damped, not zero), and subtle prose errors.",
  },
];

interface GuidedTourProps {
  open: boolean;
  getBuildingRect: (id: string) => ScreenRect | null;
  onClose: () => void;
}

const BADGE_CLASSES = {
  green: "bg-[#e3efe8] text-[#24553e] border-[#b8d4c5]",
  amber: "bg-[#f5ebd4] text-[#805510] border-[#dfc999]",
  blue: "bg-[#e1ecf2] text-[#234e68] border-[#b9cddd]",
} as const;

export function GuidedTour({ open, getBuildingRect, onClose }: GuidedTourProps) {
  const [stepIdx, setStepIdx] = useState(0);
  const [cutout, setCutout] = useState<ScreenRect | null>(null);

  useEffect(() => {
    if (!open) {
      setStepIdx(0);
      return;
    }
    const compute = () => {
      const step = TOUR_STEPS[stepIdx];
      if (step.spotlightTopBar) {
        setCutout({
          x: Math.max(8, window.innerWidth * 0.34),
          y: 6,
          width: Math.min(window.innerWidth - 16, window.innerWidth * 0.65),
          height: 54,
        });
      } else if (step.targetBuilding) {
        setCutout(getBuildingRect(step.targetBuilding));
      } else {
        setCutout(null);
      }
    };
    compute();
    window.addEventListener("resize", compute);
    return () => window.removeEventListener("resize", compute);
  }, [open, stepIdx, getBuildingRect]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") setStepIdx((i) => Math.min(TOUR_STEPS.length - 1, i + 1));
      if (e.key === "ArrowLeft") setStepIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  const step = TOUR_STEPS[stepIdx];
  const isLast = stepIdx === TOUR_STEPS.length - 1;

  const cardStyle: React.CSSProperties =
    cutout && cutout.y < window.innerHeight * 0.42
      ? {
          top: Math.min(window.innerHeight - 320, cutout.y + cutout.height + 16),
          left: "50%",
          transform: "translateX(-50%)",
        }
      : cutout
        ? { bottom: 84, left: "50%", transform: "translateX(-50%)" }
        : { top: "50%", left: "50%", transform: "translate(-50%, -50%)" };

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label={step.title}>
      <svg className="pointer-events-none absolute inset-0 h-full w-full">
        <defs>
          <mask id="tour-spotlight-mask">
            <rect width="100%" height="100%" fill="white" />
            {cutout && (
              <rect
                x={Math.max(4, cutout.x)}
                y={Math.max(4, cutout.y)}
                width={cutout.width}
                height={cutout.height}
                rx={12}
                fill="black"
              />
            )}
          </mask>
        </defs>
        <rect
          width="100%"
          height="100%"
          fill="rgba(22, 30, 38, 0.66)"
          mask="url(#tour-spotlight-mask)"
        />
        {cutout && (
          <rect
            x={Math.max(4, cutout.x)}
            y={Math.max(4, cutout.y)}
            width={cutout.width}
            height={cutout.height}
            rx={12}
            fill="none"
            stroke="#f2c94c"
            strokeWidth={3}
          />
        )}
      </svg>

      <div
        style={cardStyle}
        className="fixed w-[min(94vw,470px)] rounded-2xl border border-[#d4cab7] bg-[#fbf8f1] p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between text-[11px] font-semibold text-[#52606d]">
          <span className="font-mono-tech uppercase tracking-wide">
            Tour Step {stepIdx + 1} / {TOUR_STEPS.length}
          </span>
          <button onClick={onClose} className="text-[#52606d] underline hover:text-[#1f2933]">
            Skip (Esc)
          </button>
        </div>

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-bold text-[#1f2933]">{step.title}</h2>
          {step.expectBadge && (
            <span
              className={`rounded-full border px-2 py-0.5 font-mono-tech text-[10px] font-bold ${BADGE_CLASSES[step.expectBadge.tone]}`}
            >
              {step.expectBadge.label}
            </span>
          )}
        </div>

        <p className="mt-1.5 text-xs leading-relaxed text-[#334e68]">{step.body}</p>

        {step.bullets && (
          <ul className="mt-2.5 space-y-1.5 rounded-xl border border-[#e3d9c6] bg-white/80 p-3 text-[11.5px] leading-snug text-[#1f2933]">
            {step.bullets.map((line, i) => (
              <li key={i} className="flex items-start gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#2f4858]" />
                <span>{line}</span>
              </li>
            ))}
          </ul>
        )}

        {step.note && (
          <p className="mt-2.5 rounded-lg bg-[#f4eee2] px-2.5 py-1.5 text-[10.5px] font-medium leading-snug text-[#486581]">
            {step.note}
          </p>
        )}

        <div className="mt-4 flex items-center justify-between">
          <div className="flex gap-1">
            {TOUR_STEPS.map((_, i) => (
              <button
                key={i}
                onClick={() => setStepIdx(i)}
                aria-label={`Go to step ${i + 1}`}
                className={`h-1.5 rounded-full transition-all ${
                  i === stepIdx ? "w-5 bg-[#2f4858]" : "w-2 bg-[#d4cab7] hover:bg-[#b5a78f]"
                }`}
              />
            ))}
          </div>
          <div className="flex gap-2">
            {stepIdx > 0 && (
              <button
                onClick={() => setStepIdx((i) => i - 1)}
                className="rounded-lg border border-[#d4cab7] bg-[#f4eee2] px-3 py-1.5 text-xs font-semibold text-[#1f2933] hover:bg-[#e8decb]"
              >
                Back
              </button>
            )}
            <button
              onClick={() => (isLast ? onClose() : setStepIdx((i) => i + 1))}
              className="rounded-lg bg-[#2f4858] px-4 py-1.5 text-xs font-semibold text-[#fbf8f1] hover:bg-[#223541]"
            >
              {isLast ? "Done" : "Next"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
