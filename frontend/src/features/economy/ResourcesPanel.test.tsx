import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ResourcesPanel } from "./ResourcesPanel";

vi.mock("../../services/api", () => ({
  socioApi: {
    resources: vi.fn().mockResolvedValue([
      {
        account_id: "acc_1",
        workspace_id: "ws_1",
        account_kind: "treasury",
        owner_ref: "ws_1",
        resource_type: "materials",
        balance_units: 80,
        updated_at: "2026-12-28T00:00:00Z",
      },
    ]),
    resourceLedger: vi.fn().mockResolvedValue([]),
    contributions: vi.fn().mockResolvedValue({
      workspace_id: "ws_1",
      progression: {
        workspace_id: "ws_1",
        cosmetic_xp: 25,
        town_tier: 1,
        unlocked_skins: ["default"],
        badges: [],
        updated_at: "2026-12-28T00:00:00Z",
        reputation_impact: "NONE",
      },
      totals: { human_verified_units: 25, agent_verified_units: 0, event_count: 1 },
      events: [],
      reputation_independence_note:
        "Cosmetic XP and contribution totals are strictly independent from evidence-based Beta LCB agent reputation.",
    }),
    reconcileLedger: vi.fn(),
  },
}));

describe("ResourcesPanel", () => {
  it("displays treasury balance and reputation independence notice", async () => {
    render(<ResourcesPanel workspaceId="ws_1" role="owner" />);
    await waitFor(() => {
      expect(screen.getByText("80")).toBeTruthy();
      expect(screen.getByText(/strictly independent/i)).toBeTruthy();
    });
  });
});
