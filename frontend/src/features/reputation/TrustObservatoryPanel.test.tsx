import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { TrustObservatoryPanel } from "./TrustObservatoryPanel";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as typeof ResizeObserver;
});

vi.mock("../../services/api", () => ({
  socioApi: {
    trustOverview: vi.fn().mockResolvedValue({
      workspace_id: "ws_1",
      summary: {
        agent_count: 1,
        receipt_count: 1,
        failed_count: 0,
        audit_ok: true,
        audit_count: 12,
        audit_head_hash: "abc123",
      },
      agents: [
        {
          agent_id: "solver-gamma",
          name: "Solver-Gamma",
          owner_id: "vertex-math",
          owner_display_name: "Vertex Math",
          owner_status: "approved",
          skills: ["math_solving"],
          status: "active",
          verified_identity: true,
          delegation_valid: true,
          card_signature_valid: true,
          mean: 0.6,
          lcb: 0.344,
          std: 0.2,
          verified_passes: 1,
          verified_failures: 0,
          pass_rate: 1,
          confidence_tier: "unproven",
          recent_streak: { kind: "pass", count: 1 },
          last_updated_at: "2026-12-28T00:00:00Z",
        },
      ],
      nova_explanation: "Showing 1 granted agent(s) and 1 workspace-scoped signed receipt(s).",
    }),
    trustCompare: vi.fn().mockResolvedValue([
      {
        agent_id: "solver-gamma",
        name: "Solver-Gamma",
        owner_id: "vertex-math",
        skills: ["math_solving"],
        status: "active",
        verified_identity: true,
        mean: 0.6,
        lcb: 0.344,
        std: 0.2,
        verified_passes: 1,
        verified_failures: 0,
        pass_rate: 1,
        confidence_tier: "unproven",
      },
    ]),
    trustAgentDetail: vi.fn().mockResolvedValue({
      agent: {
        agent_id: "solver-gamma",
        name: "Solver-Gamma",
      },
      explanation: {
        formula: "mean = alpha / (alpha + beta); lcb = clamp(mean - z * std, 0, 1)",
        prior_alpha: 2,
        prior_beta: 2,
        alpha: 3,
        beta: 2,
        mean: 0.6,
        std: 0.2,
        lcb_z: 1.28,
        lcb: 0.344,
        alpha_decayed: 3,
        beta_decayed: 2,
        mean_decayed: 0.6,
        lcb_decayed: 0.344,
        verified_passes: 1,
        verified_failures: 0,
        pass_rate: 1,
        confidence_tier: "unproven",
        recent_streak: { kind: "pass", count: 1 },
        peer_review_count: 0,
        same_owner_blocked_count: 0,
        policy_weights: { decay_half_life_hours: 168 },
        factors: ["Recorded 1 verified pass receipt(s) and 0 verified failure receipt(s)"],
      },
      history: [],
      recent_receipts: [],
      nova_explanation: "Solver-Gamma holds Beta mean 0.600 and lower confidence bound 0.344.",
    }),
    trustReceipts: vi.fn().mockResolvedValue([
      {
        receipt_id: "rcpt_abc",
        task_id: "t1",
        mission_id: "m1",
        mission_title: "Quadratic Mission",
        agent_id: "solver-gamma",
        role: "solver",
        owner_id: "vertex-math",
        partner_owner_id: "aurora-edu",
        outcome: "pass",
        output_sha256: "deadbeef",
        issued_at: "2026-12-28T00:00:00Z",
      },
    ]),
    trustReceiptDetail: vi.fn().mockResolvedValue({
      receipt_id: "rcpt_abc",
      task_id: "t1",
      mission_id: "m1",
      mission_title: "Quadratic Mission",
      agent_id: "solver-gamma",
      role: "solver",
      owner_id: "vertex-math",
      partner_owner_id: "aurora-edu",
      outcome: "pass",
      output_sha256: "deadbeef",
      issued_at: "2026-12-28T00:00:00Z",
      verifier_details: { passed: true },
      server_sig_b64: "sig",
      canonical_body: {},
    }),
    trustVerifyReceipt: vi.fn().mockResolvedValue({
      receipt_id: "rcpt_abc",
      task_id: "t1",
      mission_id: "m1",
      agent_id: "solver-gamma",
      outcome: "pass",
      output_sha256: "deadbeef",
      signature_valid: true,
      server_pubkey_b64: "pub_xyz",
      canonical_body: {},
      verifier_details: {},
      error: null,
      nova_explanation: "Ed25519 signature check PASSED for receipt rcpt_abc.",
    }),
    trustMissions: vi.fn().mockResolvedValue([]),
    trustFailures: vi.fn().mockResolvedValue({
      failed_receipts: [],
      flagged_missions: [],
      total_issues: 0,
    }),
    trustAudit: vi.fn().mockResolvedValue({
      ok: true,
      count: 12,
      head_hash: "abc123",
      error_seq: null,
      error_reason: null,
      events: [],
    }),
  },
}));

describe("TrustObservatoryPanel", () => {
  const agents = [
    {
      agent_id: "solver-gamma",
      name: "Solver-Gamma",
      owner_id: "vertex-math",
      owner_display_name: "Vertex Math",
      owner_status: "approved",
      pubkey_b64: "pk",
      skills: ["math_solving"],
      permissions: ["task:solve"],
      endpoint_url: "https://example.test",
      status: "active" as const,
      verified_identity: true,
      delegation_valid: true,
      delegation_exp: null,
      card_signature_valid: true,
      reputation: {
        alpha: 3,
        beta: 2,
        mean: 0.6,
        lcb: 0.344,
        verified_passes: 1,
        verified_failures: 0,
        last_updated_at: "2026-12-28T00:00:00Z",
      },
      created_at: "2026-12-28T00:00:00Z",
      updated_at: "2026-12-28T00:00:00Z",
    },
  ];

  it("renders NOVA overview, score explanation, and live receipt verification", async () => {
    render(
      <TrustObservatoryPanel
        workspaceId="ws_1"
        agents={agents}
        selectedAgentId="solver-gamma"
        onSelectAgent={() => {}}
      />,
    );
    expect(
      await screen.findByText(/Showing 1 granted agent\(s\) and 1 workspace-scoped signed receipt/i),
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /agent score/i }));
    expect(await screen.findByText(/Beta LCB Calculation Breakdown/i)).toBeTruthy();
    expect(screen.getByText(/holds Beta mean 0.600/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /^receipts$/i }));
    fireEvent.click(await screen.findByText(/rcpt_abc/i));
    fireEvent.click(await screen.findByRole("button", { name: /verify ed25519 signature/i }));
    await waitFor(() => {
      expect(screen.getByText(/SIGNATURE VALID \(Ed25519\)/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("tab", { name: /failures & audit/i }));
    expect(await screen.findByText(/INTACT \(12 entries\)/i)).toBeTruthy();
  });
});
