import { describe, expect, it } from "vitest";
import type { AgentProfile, Mission } from "../../types/domain";
import { deriveCharacterState } from "./AgentCharacterManager";

const baseAgent: AgentProfile = {
  agent_id: "planner-alpha",
  name: "Planner-Alpha",
  owner_id: "aurora-edu",
  owner_display_name: "Aurora Edu",
  owner_status: "approved",
  pubkey_b64: "abc",
  skills: ["lesson_planning"],
  permissions: ["task:plan"],
  endpoint_url: "https://example.com",
  status: "active",
  verified_identity: true,
  delegation_valid: true,
  delegation_exp: null,
  card_signature_valid: true,
  reputation: {
    alpha: 2,
    beta: 2,
    mean: 0.5,
    lcb: 0.21,
    verified_passes: 0,
    verified_failures: 0,
    last_updated_at: "2026-12-28T00:00:00Z",
  },
  created_at: "2026-12-28T00:00:00Z",
  updated_at: "2026-12-28T00:00:00Z",
};

const baseMission: Mission = {
  mission_id: "msn_1",
  workspace_id: "ws_1",
  created_by: "usr_1",
  title: "Test",
  description: "Test mission",
  task_type: "education",
  risk_level: "high",
  status: "completed",
  execution_mode: "standard",
  verification_profile: "sympy_lesson_crosscheck",
  plan: null,
  result: null,
  error_text: null,
  created_at: "2026-12-28T00:00:00Z",
  started_at: null,
  finished_at: null,
  updated_at: "2026-12-28T00:00:00Z",
};

describe("deriveCharacterState", () => {
  it("never shows working when no mission is actively running or verifying", () => {
    expect(deriveCharacterState(baseAgent, [baseMission], false)).toBe("idle");
  });

  it("reflects paused, revoked, quarantined, and emergency stop truthfully", () => {
    expect(deriveCharacterState(baseAgent, [{ ...baseMission, status: "running" }], true)).toBe(
      "paused",
    );
    expect(deriveCharacterState({ ...baseAgent, status: "revoked" }, [], false)).toBe("revoked");
    expect(
      deriveCharacterState({ ...baseAgent, verified_identity: false }, [], false),
    ).toBe("quarantined");
  });

  it("shows working only during education missions, not mathematics missions", () => {
    expect(
      deriveCharacterState(
        baseAgent,
        [{ ...baseMission, task_type: "mathematics", status: "running" }],
        false,
      ),
    ).toBe("idle");
    expect(
      deriveCharacterState(baseAgent, [{ ...baseMission, status: "running" }], false),
    ).toBe("working");
    expect(
      deriveCharacterState(baseAgent, [{ ...baseMission, status: "verifying" }], false),
    ).toBe("thinking");
  });
});
