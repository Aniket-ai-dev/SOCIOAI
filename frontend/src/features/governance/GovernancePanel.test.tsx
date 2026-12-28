import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GovernancePanel } from "./GovernancePanel";

vi.mock("../../services/api", () => ({
  socioApi: {
    governanceSettings: vi.fn().mockResolvedValue({
      workspace_id: "ws_1",
      quorum_count: 1,
      approval_threshold_pct: 51,
      allow_inter_civ: false,
      max_auto_spend_units: 0,
      require_owner_for_high_risk: true,
      emergency_recovery_checklist_required: true,
      updated_by: "u1",
      updated_at: "2026-12-28T00:00:00Z",
    }),
    governanceProposals: vi.fn().mockResolvedValue([]),
    publicDirectory: vi.fn().mockResolvedValue([
      {
        civilization_id: "civ_pub",
        name: "Open Science",
        description: "",
        motto: "Verified math",
        banner_theme: "linen_teal",
        town_tier: 2,
        building_count: 5,
        public_listing_count: 1,
      },
    ]),
    collaborations: vi.fn().mockResolvedValue([]),
    securitySummary: vi.fn().mockResolvedValue({
      workspace_id: "ws_1",
      workspace_status: "paused",
      emergency_stop: true,
      audit_chain_ok: true,
      audit_entry_count: 12,
      audit_head_hash: "abc",
      workspace_event_counts: { governance_events: 1, marketplace_disputes: 0 },
      recovery_history: [],
    }),
  },
}));

describe("GovernancePanel", () => {
  it("renders emergency recovery checklist when stopped and privacy-filtered directory", async () => {
    render(<GovernancePanel workspaceId="ws_1" role="owner" onRecovered={() => undefined} />);
    await waitFor(() => {
      expect(screen.getByText("Emergency Recovery Checklist")).toBeTruthy();
      expect(screen.getByText("Open Science")).toBeTruthy();
    });
  });
});
