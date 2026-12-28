import type {
  ContributionsOverview,
  Mission,
  ResourceAccount,
  ResourceType,
  TrustAgentSummary,
  TrustReceiptSummary,
} from "../../types/domain";

export interface DailyActivityBucket {
  key: string; // YYYY-MM-DD (UTC)
  label: string; // Mon, Tue, ...
  receipts: number;
  missions: number;
  contributions: number;
  total: number;
  ratio: number; // 0..1 relative to weekly max; 0 if week has no events
}

const DAY_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function toUtcDayKey(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString().slice(0, 10);
}

/**
 * Computes rolling 7-day activity strictly from real backend timestamps.
 * Never fabricates streaks or percentages — empty days stay at 0.
 */
export function buildWeeklyActivityBuckets(input: {
  receipts: TrustReceiptSummary[];
  missions: Mission[];
  contributions: ContributionsOverview["events"];
  now?: Date;
}): DailyActivityBucket[] {
  const now = input.now ?? new Date();
  const baseUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const days: DailyActivityBucket[] = [];
  const byKey = new Map<string, DailyActivityBucket>();

  for (let offset = 6; offset >= 0; offset -= 1) {
    const d = new Date(baseUtc - offset * 86_400_000);
    const key = d.toISOString().slice(0, 10);
    const bucket: DailyActivityBucket = {
      key,
      label: DAY_LABELS[d.getUTCDay()],
      receipts: 0,
      missions: 0,
      contributions: 0,
      total: 0,
      ratio: 0,
    };
    days.push(bucket);
    byKey.set(key, bucket);
  }

  for (const r of input.receipts) {
    const key = toUtcDayKey(r.issued_at);
    const b = key ? byKey.get(key) : undefined;
    if (b) b.receipts += 1;
  }

  for (const m of input.missions) {
    const key = toUtcDayKey(m.finished_at ?? m.updated_at ?? m.created_at);
    const b = key ? byKey.get(key) : undefined;
    if (b) b.missions += 1;
  }

  for (const c of input.contributions) {
    const key = toUtcDayKey(c.created_at);
    const b = key ? byKey.get(key) : undefined;
    if (b) b.contributions += 1;
  }

  let maxTotal = 0;
  for (const b of days) {
    b.total = b.receipts + b.missions + b.contributions;
    if (b.total > maxTotal) maxTotal = b.total;
  }

  for (const b of days) {
    b.ratio = maxTotal > 0 ? b.total / maxTotal : 0;
  }

  return days;
}

/** Evidence-based average Beta LCB across granted agents; null when no agents exist. */
export function computeAverageLcb(agents: TrustAgentSummary[]): number | null {
  if (!agents.length) return null;
  let sum = 0;
  let count = 0;
  for (const a of agents) {
    if (typeof a.lcb === "number" && Number.isFinite(a.lcb)) {
      sum += a.lcb;
      count += 1;
    }
  }
  return count > 0 ? sum / count : null;
}

/** Truthful mission stage progress derived only from actual mission status/plan. */
export function missionProgressMeta(mission: Mission): {
  pct: number;
  label: string;
  countText: string;
} {
  const totalStages = Math.max(mission.plan?.stages?.length ?? 0, 1);
  switch (mission.status) {
    case "completed":
      return {
        pct: 100,
        label: "Verified",
        countText: `${totalStages}/${totalStages} stages`,
      };
    case "partially_verified":
      return {
        pct: 75,
        label: "Partial",
        countText: `${Math.max(1, totalStages - 1)}/${totalStages} stages`,
      };
    case "verifying":
      return { pct: 80, label: "Verifying", countText: `Stage ${totalStages}/${totalStages}` };
    case "running":
      return { pct: 50, label: "Running", countText: `${totalStages} stages` };
    case "queued":
      return { pct: 30, label: "Queued", countText: `${totalStages} stages` };
    case "awaiting_approval":
      return { pct: 20, label: "Needs approval", countText: `${totalStages} stages` };
    case "planning":
      return { pct: 15, label: "Planning", countText: "Drafting DAG" };
    case "failed":
    case "cancelled":
    case "cancel_requested":
    case "unable_to_verify":
    case "human_review_required":
      return {
        pct: 0,
        label: mission.status.replace(/_/g, " "),
        countText: mission.risk_level,
      };
    default:
      return { pct: 0, label: "Draft", countText: `${totalStages} stages` };
  }
}

export interface ResourceSplitSummary {
  resourceType: ResourceType;
  available: number;
  allocated: number;
  totalTracked: number;
  availablePct: number;
  allocatedPct: number;
}

/** Computes truthful split between treasury available and allocated/escrow/sink accounts. */
export function summarizeResourceSplit(
  accounts: ResourceAccount[],
  resourceType: ResourceType,
): ResourceSplitSummary {
  let available = 0;
  let allocated = 0;
  for (const acc of accounts) {
    if (acc.resource_type !== resourceType) continue;
    if (acc.account_kind === "external_source") continue;
    const val = Math.max(0, acc.balance_units);
    if (acc.account_kind === "treasury") {
      available += val;
    } else {
      // building, mission_escrow, sink
      allocated += val;
    }
  }
  const totalTracked = available + allocated;
  return {
    resourceType,
    available,
    allocated,
    totalTracked,
    availablePct: totalTracked > 0 ? Math.round((available / totalTracked) * 100) : 0,
    allocatedPct: totalTracked > 0 ? Math.round((allocated / totalTracked) * 100) : 0,
  };
}

export function formatResourceLabel(resourceType: ResourceType): string {
  switch (resourceType) {
    case "compute_units":
      return "Compute";
    case "materials":
      return "Materials";
    case "research_credits":
      return "Research";
    case "energy_units":
      return "Energy";
  }
}
