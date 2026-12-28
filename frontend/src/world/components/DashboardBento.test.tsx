import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CivilizationReportCard } from "./CivilizationReportCard";
import { NetworkAreasGrid } from "./NetworkAreasGrid";
import { ResourceTreasuryCard } from "./ResourceTreasuryCard";
import { WeeklyActivityCard } from "./WeeklyActivityCard";
import { buildWeeklyActivityBuckets } from "./activityMetrics";

describe("Bento Dashboard components", () => {
  it("clearly labels Cosmetic XP as separate from Beta LCB", () => {
    render(
      <CivilizationReportCard
        userName="Alice"
        workspace={{
          workspace_id: "ws_1",
          name: "Aurora",
          slug: "aurora",
          theme_id: "default",
          status: "active",
          emergency_stop: false,
          role: "owner",
        }}
        civilizationName="Aurora Civilization"
        motto="Evidence first"
        progression={{
          workspace_id: "ws_1",
          cosmetic_xp: 120,
          town_tier: 2,
          unlocked_skins: [],
          badges: [],
          updated_at: "",
          reputation_impact: "none",
        }}
        agentCount={3}
        auditOk={true}
        emergencyStopped={false}
        onOpenSettings={vi.fn()}
      />,
    );
    expect(screen.getByText(/Tier 2 · 120 XP/i)).toBeTruthy();
    expect(screen.getByText(/separate from Beta LCB/i)).toBeTruthy();
    expect(screen.getByText("—")).toBeTruthy(); // no trustOverview -> honest dash
  });

  it("shows honest zero state in WeeklyActivityCard and ResourceTreasuryCard", () => {
    const empty = buildWeeklyActivityBuckets({
      receipts: [],
      missions: [],
      contributions: [],
    });
    render(
      <WeeklyActivityCard
        buckets={empty}
        novaMessage="Nominal."
        onOpenTrust={vi.fn()}
      />,
    );
    expect(screen.getByText(/0 real events in the last 7 days/i)).toBeTruthy();

    render(<ResourceTreasuryCard accounts={[]} onOpenLedger={vi.fn()} />);
    expect(screen.getByText(/No ledger balance allocated/i)).toBeTruthy();
  });

  it("filters NetworkAreasGrid cards by category pill and search query", () => {
    const onOpenPanel = vi.fn();
    render(
      <NetworkAreasGrid
        searchQuery=""
        missions={[]}
        buildings={[
          {
            building_id: "b1",
            building_key: "town_hall",
            label: "Town Hall",
            tx: 21,
            ty: 9,
            foot_w: 5,
            foot_h: 4,
            level: 2,
            construction_state: "operational",
            cosmetic_skin: "default",
            capacity_agents: 4,
            next_upgrade_cost: {},
            assigned_agents: [],
            updated_at: "",
          },
        ]}
        listings={[]}
        workforce={[]}
        proposals={[]}
        auditOk={true}
        auditCount={5}
        emergencyStopped={false}
        onOpenPanel={onOpenPanel}
        onSelectAgent={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Missions" }));
    expect(screen.getByText(/No missions yet/i)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Buildings" }));
    expect(screen.getByText("Town Hall")).toBeTruthy();
    expect(screen.getByText("Lv.2/10")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Town Hall/i }));
    expect(onOpenPanel).toHaveBeenCalledWith("civilization");
  });
});
