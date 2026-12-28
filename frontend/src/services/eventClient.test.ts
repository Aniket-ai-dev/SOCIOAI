import { describe, expect, it } from "vitest";
import { parseNormalizedEvent } from "./eventClient";

describe("eventClient", () => {
  it("validates well-formed normalized event envelopes", () => {
    const evt = parseNormalizedEvent({
      seq: 7,
      event_id: "evt_1001",
      type: "mission.completed",
      timestamp: "2026-12-28T12:00:00Z",
      workspace_id: "ws_123",
      mission_id: "msn_123",
      actor_id: "user:u1",
      data: { status: "completed" },
    });
    expect(evt?.event_id).toBe("evt_1001");
    expect(evt?.workspace_id).toBe("ws_123");
  });

  it("rejects malformed event payloads cleanly", () => {
    expect(parseNormalizedEvent({ type: "oops" })).toBeNull();
  });
});
