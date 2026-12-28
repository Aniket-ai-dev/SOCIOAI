import { describe, expect, it } from "vitest";
import type { Mission, ResourceAccount, TrustAgentSummary, TrustReceiptSummary } from "../../types/domain";
import {
  buildWeeklyActivityBuckets,
  computeAverageLcb,
  missionProgressMeta,
  summarizeResourceSplit,
} from "./activityMetrics";

describe("activityMetrics (zero fabricated data)", () => {
  it("returns 7 zero-filled day buckets when workspace has no events", () => {
    const buckets = buildWeeklyActivityBuckets({
      receipts: [],
      missions: [],
      contributions: [],
      now: new Date("2026-12-28T12:00:00Z"),
    });
    expect(buckets).toHaveLength(7);
    expect(buckets.every((b) => b.total === 0 && b.ratio === 0)).toBe(true);
    expect(buckets[6].key).toBe("2026-12-28");
  });

  it("counts real receipts, missions, and contributions strictly on matching UTC days", () => {
    const receipts = [
      { issued_at: "2026-12-28T09:00:00Z" },
      { issued_at: "2026-12-28T10:00:00Z" },
    ] as TrustReceiptSummary[];
    const missions = [{ finished_at: "2026-12-27T08:00:00Z" }] as Mission[];
    const contributions = [
      { created_at: "2026-12-27T11:00:00Z" },
      { created_at: "2026-11-01T00:00:00Z" }, // outside rolling 7-day window
    ] as Parameters<typeof buildWeeklyActivityBuckets>[0]["contributions"];

    const buckets = buildWeeklyActivityBuckets({
      receipts,
      missions,
      contributions,
      now: new Date("2026-12-28T12:00:00Z"),
    });
    const today = buckets.find((b) => b.key === "2026-12-28")!;
    const yesterday = buckets.find((b) => b.key === "2026-12-27")!;
    expect(today.receipts).toBe(2);
    expect(today.total).toBe(2);
    expect(today.ratio).toBe(1);
    expect(yesterday.missions).toBe(1);
    expect(yesterday.contributions).toBe(1);
    expect(yesterday.total).toBe(2);
    expect(buckets.reduce((s, b) => s + b.total, 0)).toBe(4);
  });

  it("returns null average LCB when no agents exist and averages real LCB values", () => {
    expect(computeAverageLcb([])).toBeNull();
    expect(
      computeAverageLcb([{ lcb: 0.4 }, { lcb: 0.6 }] as TrustAgentSummary[]),
    ).toBeCloseTo(0.5);
  });

  it("derives truthful mission progress and ignores external_source in treasury split", () => {
    const done = missionProgressMeta({
      status: "completed",
      risk_level: "low",
      plan: { stages: [{}, {}, {}] },
    } as unknown as Mission);
    expect(done.pct).toBe(100);
    expect(done.countText).toBe("3/3 stages");

    const draft = missionProgressMeta({ status: "draft", risk_level: "low" } as Mission);
    expect(draft.pct).toBe(0);

    const split = summarizeResourceSplit(
      [
        {
          account_id: "src",
          workspace_id: "w",
          account_kind: "external_source",
          owner_ref: "seed",
          resource_type: "compute_units",
          balance_units: 9999,
          updated_at: "",
        },
        {
          account_id: "t",
          workspace_id: "w",
          account_kind: "treasury",
          owner_ref: "w",
          resource_type: "compute_units",
          balance_units: 300,
          updated_at: "",
        },
        {
          account_id: "e",
          workspace_id: "w",
          account_kind: "mission_escrow",
          owner_ref: "m1",
          resource_type: "compute_units",
          balance_units: 100,
          updated_at: "",
        },
      ] as ResourceAccount[],
      "compute_units",
    );
    expect(split.available).toBe(300);
    expect(split.allocated).toBe(100);
    expect(split.availablePct).toBe(75);
    expect(split.allocatedPct).toBe(25);
  });
});
