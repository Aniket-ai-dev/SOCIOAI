import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CivilizationPanel } from "./CivilizationPanel";

vi.mock("../../services/api", () => ({
  socioApi: {
    civilization: vi.fn().mockResolvedValue({
      civilization_id: "civ_1",
      workspace_id: "ws_1",
      name: "Aurora Town",
      description: "",
      motto: "Truth first",
      owner_user_id: "u1",
      status: "active",
      visibility: "private",
      banner_theme: "linen_teal",
      building_count: 5,
      progression: {
        workspace_id: "ws_1",
        cosmetic_xp: 25,
        town_tier: 1,
        unlocked_skins: ["default"],
        badges: [],
        updated_at: "2026-12-28T00:00:00Z",
        reputation_impact: "NONE (cosmetic progression never alters agent Beta LCB)",
      },
      members: [],
      rbac_authority: "workspace_members (civic_title is display-only)",
    }),
    town: vi.fn().mockResolvedValue({
      workspace_id: "ws_1",
      civilization: {
        civilization_id: "civ_1",
        name: "Aurora Town",
        motto: "Truth first",
        visibility: "private",
        banner_theme: "linen_teal",
        status: "active",
      },
      progression: {
        workspace_id: "ws_1",
        cosmetic_xp: 25,
        town_tier: 1,
        unlocked_skins: ["default"],
        badges: [],
        updated_at: "2026-12-28T00:00:00Z",
        reputation_impact: "NONE",
      },
      buildings: [
        {
          building_id: "bld_1",
          building_key: "workshop",
          label: "Workshop",
          tx: 12,
          ty: 17,
          foot_w: 5,
          foot_h: 4,
          level: 2,
          construction_state: "operational",
          cosmetic_skin: "default",
          capacity_agents: 4,
          next_upgrade_cost: { materials: 40, energy_units: 20, compute_units: 10 },
          assigned_agents: [],
          updated_at: "2026-12-28T00:00:00Z",
        },
      ],
      upgrade_history: [],
    }),
  },
}));

describe("CivilizationPanel", () => {
  it("renders authoritative building level and cosmetic XP disclaimer", async () => {
    render(
      <CivilizationPanel
        workspaceId="ws_1"
        agents={[]}
        canManage={true}
        onTownChanged={() => undefined}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText("Aurora Town")).toBeTruthy();
      expect(screen.getByText("Lv.2")).toBeTruthy();
      expect(screen.getByText(/never alters agent Beta LCB/i)).toBeTruthy();
    });
  });
});
