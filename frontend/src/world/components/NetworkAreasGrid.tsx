import { useState } from "react";
import {
  Activity,
  Briefcase,
  Building2,
  LayoutGrid,
  Scale,
  ShieldAlert,
  Sparkles,
  Store,
} from "lucide-react";
import type {
  GovernanceProposal,
  MarketplaceListing,
  Mission,
  TownBuildingState,
  TrustOverview,
  WorkforceAgent,
} from "../../types/domain";
import type { PanelKind } from "../WorldHUD";
import { formatResourceLabel, missionProgressMeta } from "./activityMetrics";

export type AreaCategory =
  | "all"
  | "missions"
  | "buildings"
  | "marketplace"
  | "workforce"
  | "trust"
  | "governance"
  | "security";

interface NetworkCardItem {
  id: string;
  category: Exclude<AreaCategory, "all">;
  title: string;
  subtitle: string;
  image: string;
  imagePos?: string;
  pct: number;
  leftMeta: string;
  rightMeta: string;
  badge: string;
  panel: PanelKind;
  accentBg: string;
}

interface NetworkAreasGridProps {
  searchQuery: string;
  missions: Mission[];
  buildings: TownBuildingState[];
  listings: MarketplaceListing[];
  workforce: WorkforceAgent[];
  proposals: GovernanceProposal[];
  trustOverview?: TrustOverview;
  auditOk: boolean;
  auditCount: number;
  emergencyStopped: boolean;
  onOpenPanel: (panel: PanelKind) => void;
  onSelectAgent: (agentId: string) => void;
}

const CATEGORIES: Array<{ id: AreaCategory; label: string; icon: typeof LayoutGrid }> = [
  { id: "all", label: "All", icon: LayoutGrid },
  { id: "missions", label: "Missions", icon: Sparkles },
  { id: "buildings", label: "Buildings", icon: Building2 },
  { id: "marketplace", label: "Marketplace", icon: Store },
  { id: "workforce", label: "Workforce", icon: Briefcase },
  { id: "trust", label: "Trust", icon: Activity },
  { id: "governance", label: "Governance", icon: Scale },
  { id: "security", label: "Security Lab", icon: ShieldAlert },
];

const CATEGORY_PANEL: Record<AreaCategory, PanelKind> = {
  all: "missions",
  missions: "missions",
  buildings: "civilization",
  marketplace: "marketplace",
  workforce: "workforce",
  trust: "trust",
  governance: "governance",
  security: "security",
};

function CardArtwork({
  src,
  alt,
  accentBg,
  objectPosition = "object-center",
}: {
  src: string;
  alt: string;
  accentBg: string;
  objectPosition?: string;
}) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <div className={`flex h-full w-full items-center justify-center ${accentBg}`}>
        <svg viewBox="0 0 240 150" className="h-full w-full" aria-hidden="true">
          <rect width="240" height="150" fill="transparent" />
          <circle cx="190" cy="36" r="24" fill="rgba(255,255,255,0.45)" />
          <path d="M0 112 Q60 72 128 96 T240 82 L240 150 L0 150 Z" fill="rgba(22,163,74,0.22)" />
          <path d="M0 126 Q72 98 144 118 T240 104 L240 150 L0 150 Z" fill="rgba(37,99,235,0.18)" />
        </svg>
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={alt}
      loading="lazy"
      onError={() => setFailed(true)}
      className={`h-full w-full object-cover ${objectPosition} transition-transform duration-300 group-hover:scale-[1.03]`}
    />
  );
}

export function NetworkAreasGrid({
  searchQuery,
  missions,
  buildings,
  listings,
  workforce,
  proposals,
  trustOverview,
  auditOk,
  auditCount,
  emergencyStopped,
  onOpenPanel,
  onSelectAgent,
}: NetworkAreasGridProps) {
  const [category, setCategory] = useState<AreaCategory>("all");

  const cards: NetworkCardItem[] = [];

  for (const m of missions.slice(0, 6)) {
    const meta = missionProgressMeta(m);
    cards.push({
      id: `m-${m.mission_id}`,
      category: "missions",
      title: m.title,
      subtitle: m.task_type.replace(/_/g, " "),
      image: "/assets/cards/missions.jpg",
      pct: meta.pct,
      leftMeta: meta.label,
      rightMeta: meta.countText,
      badge: "Mission",
      panel: "missions",
      accentBg: "bg-gradient-to-br from-[#dbeafe] via-[#eff6ff] to-[#dcfce7]",
    });
  }

  for (const b of buildings) {
    cards.push({
      id: `b-${b.building_id}`,
      category: "buildings",
      title: b.label,
      subtitle: b.construction_state,
      image: "/assets/cards/buildings.jpg",
      pct: Math.min(100, Math.round((b.level / 10) * 100)),
      leftMeta: `Lv.${b.level}/10`,
      rightMeta: `${b.assigned_agents.length}/${b.capacity_agents} agents`,
      badge: "Building",
      panel: "civilization",
      accentBg: "bg-gradient-to-br from-[#e0f2fe] via-[#f0f9ff] to-[#dcfce7]",
    });
  }

  for (const l of listings.slice(0, 6)) {
    cards.push({
      id: `l-${l.listing_id}`,
      category: "marketplace",
      title: l.title,
      subtitle: l.visibility === "network_public" ? "Public listing" : "Workspace only",
      image: "/assets/cards/buildings.jpg",
      imagePos: "object-right",
      pct: l.status === "active" ? 100 : 0,
      leftMeta: `${l.price_units} ${formatResourceLabel(l.resource_type)}`,
      rightMeta: l.status,
      badge: "Market",
      panel: "marketplace",
      accentBg: "bg-gradient-to-br from-[#fef3c7] via-[#fffbeb] to-[#e0f2fe]",
    });
  }

  for (const w of workforce.slice(0, 6)) {
    const capPct =
      w.max_concurrent_missions > 0
        ? Math.min(100, Math.round((w.active_workload / w.max_concurrent_missions) * 100))
        : 0;
    cards.push({
      id: `w-${w.agent_id}`,
      category: "workforce",
      title: w.name,
      subtitle: w.availability,
      image: "/assets/cards/workforce.jpg",
      pct: capPct,
      leftMeta: `LCB: ${w.reputation.lcb.toFixed(2)}`,
      rightMeta: `Load: ${w.active_workload}/${w.max_concurrent_missions}`,
      badge: "Agent",
      panel: "workforce",
      accentBg: "bg-gradient-to-br from-[#dcfce7] via-[#f0fdf4] to-[#dbeafe]",
    });
  }

  cards.push({
    id: "trust-summary",
    category: "trust",
    title: "Trust Observatory",
    subtitle: auditOk ? "Audit hash-chain valid" : "Audit warning detected",
    image: "/assets/cards/workforce.jpg",
    imagePos: "object-left",
    pct:
      trustOverview && trustOverview.summary.receipt_count > 0
        ? Math.round(
            ((trustOverview.summary.receipt_count - trustOverview.summary.failed_count) /
              trustOverview.summary.receipt_count) *
              100,
          )
        : 0,
    leftMeta: `${trustOverview?.summary.receipt_count ?? 0} receipts`,
    rightMeta: `${auditCount} audit rows`,
    badge: "Trust",
    panel: "trust",
    accentBg: "bg-gradient-to-br from-[#dbeafe] via-[#f0f9ff] to-[#e0f2fe]",
  });

  const openProposals = proposals.filter((p) => p.status === "open").length;
  cards.push({
    id: "gov-summary",
    category: "governance",
    title: "Governance & Policies",
    subtitle: `${openProposals} open proposal${openProposals === 1 ? "" : "s"}`,
    image: "/assets/cards/buildings.jpg",
    imagePos: "object-left",
    pct:
      proposals.length > 0
        ? Math.round(((proposals.length - openProposals) / proposals.length) * 100)
        : 0,
    leftMeta: `${proposals.length} total proposals`,
    rightMeta: emergencyStopped ? "Stop Active" : "Nominal",
    badge: "Governance",
    panel: "governance",
    accentBg: "bg-gradient-to-br from-[#e0e7ff] via-[#eff6ff] to-[#f1f5f9]",
  });

  cards.push({
    id: "sec-summary",
    category: "security",
    title: "Isolated Security Lab",
    subtitle: "Attack & defense sandboxes",
    image: "/assets/cards/missions.jpg",
    imagePos: "object-right",
    pct: emergencyStopped ? 0 : 100,
    leftMeta: "No prod side-effects",
    rightMeta: emergencyStopped ? "Paused" : "Ready",
    badge: "Security",
    panel: "security",
    accentBg: "bg-gradient-to-br from-[#fee2e2] via-[#fef2f2] to-[#f1f5f9]",
  });

  const q = searchQuery.trim().toLowerCase();
  const filtered = cards.filter((c) => {
    const matchCat = category === "all" || c.category === category;
    const matchQ =
      !q ||
      c.title.toLowerCase().includes(q) ||
      c.subtitle.toLowerCase().includes(q) ||
      c.badge.toLowerCase().includes(q);
    return matchCat && matchQ;
  });

  // In "All" overview, show a curated 3-card row matching the clean reference balance
  const visible =
    category === "all" && !q
      ? [
          cards.find((c) => c.category === "missions"),
          cards.find((c) => c.category === "buildings"),
          cards.find((c) => c.category === "workforce") ??
            cards.find((c) => c.category === "trust"),
        ].filter((c): c is NetworkCardItem => Boolean(c))
      : filtered.slice(0, 6);

  return (
    <section aria-label="Network Areas">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-bold text-[#0f172a]">Network Areas</h2>
        <button
          type="button"
          onClick={() => onOpenPanel(CATEGORY_PANEL[category])}
          className="text-xs font-semibold text-[#2563eb] hover:text-[#1d4ed8]"
        >
          See more
        </button>
      </div>

      {/* Category Filter Pills */}
      <div className="campus-scroll mb-4 flex gap-2 overflow-x-auto pb-1">
        {CATEGORIES.map(({ id, label, icon: Icon }) => {
          const active = category === id;
          return (
            <button
              key={id}
              type="button"
              aria-pressed={active}
              onClick={() => setCategory(id)}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition ${
                active
                  ? "border-[#2563eb] bg-[#eff6ff] text-[#1d4ed8] shadow-sm"
                  : "border-[#e2e8f0] bg-white text-[#475569] hover:border-[#cbd5e1] hover:bg-[#f8fafc]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{label}</span>
            </button>
          );
        })}
      </div>

      {/* 3-Column Illustrated Card Grid */}
      {visible.length === 0 ? (
        <div className="socio-card flex flex-col items-center justify-center p-8 text-center">
          <p className="text-sm font-semibold text-[#0f172a]">
            No {category === "all" ? "items" : category} yet
          </p>
          <p className="mt-1 text-xs text-[#64748b]">
            {q
              ? `No cards match "${searchQuery}". Try clearing the search filter.`
              : "Real backend records will appear here once created."}
          </p>
          <button
            type="button"
            onClick={() => onOpenPanel(category === "missions" ? "composer" : CATEGORY_PANEL[category])}
            className="mt-4 rounded-full bg-[#2563eb] px-4 py-2 text-xs font-bold text-white hover:bg-[#1d4ed8]"
          >
            {category === "missions" ? "Create first mission" : `Open ${category}`}
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {visible.map((card, idx) => (
            <button
              key={card.id}
              type="button"
              onClick={() => {
                if (card.category === "workforce") {
                  onSelectAgent(card.id.replace(/^w-/, ""));
                }
                onOpenPanel(card.panel);
              }}
              className="group socio-card flex flex-col overflow-hidden p-2.5 text-left transition hover:-translate-y-0.5 hover:border-[#bfdbfe] hover:shadow-[0_10px_28px_rgba(37,99,235,0.08)]"
            >
              <div className="relative aspect-[16/10] w-full overflow-hidden rounded-2xl">
                <CardArtwork
                  src={card.image}
                  alt={card.title}
                  accentBg={card.accentBg}
                  objectPosition={
                    card.imagePos ??
                    (["object-center", "object-left", "object-right"][idx % 3] as string)
                  }
                />
                <span className="absolute left-2.5 top-2.5 rounded-full bg-white/92 px-2.5 py-0.5 text-[10px] font-bold text-[#0f172a] shadow-sm backdrop-blur-sm">
                  {card.badge}
                </span>
              </div>
              <div className="px-1 pb-1 pt-2.5">
                <div className="truncate text-sm font-bold text-[#0f172a]">{card.title}</div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#e2e8f0]">
                  <div
                    style={{ width: `${Math.max(card.pct > 0 ? 4 : 0, card.pct)}%` }}
                    className="h-full rounded-full bg-[#2563eb] transition-all"
                  />
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-2 text-[10.5px] font-medium text-[#64748b]">
                  <span className="truncate capitalize">{card.leftMeta}</span>
                  <span className="shrink-0 font-mono-tech text-[#334155]">{card.rightMeta}</span>
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
