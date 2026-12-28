import type {
  AgentProfile,
  AttackKind,
  AttackRunResponse,
  AuditVerifyResult,
  DecisionLog,
  HealthInfo,
  LiveEvent,
  ReputationEvent,
  TaskRecord,
} from "./types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    const text = await res.text();
    let msg = text;
    try {
      const parsed = JSON.parse(text);
      if (parsed?.detail) msg = String(parsed.detail);
    } catch {
      // keep raw text
    }
    throw new Error(`HTTP ${res.status}: ${msg}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => req<HealthInfo>("/api/health"),
  agents: () => req<AgentProfile[]>("/api/agents"),
  tasks: () => req<TaskRecord[]>("/api/tasks?limit=40"),
  decisions: () => req<DecisionLog[]>("/api/decisions?limit=60"),
  auditVerify: () => req<AuditVerifyResult>("/api/audit/verify"),
  recentEvents: () => req<LiveEvent[]>("/api/events/recent?limit=40"),
  pollEvents: (sinceSeq: number) =>
    req<{ events: LiveEvent[]; latest_seq: number }>(
      `/api/events/poll?since_seq=${encodeURIComponent(String(sinceSeq))}&limit=50`,
    ),
  repHistory: (agentId: string) =>
    req<ReputationEvent[]>(`/api/reputation/${encodeURIComponent(agentId)}/history?limit=100`),

  launchTask: (topic: string, risk: "high" | "low" = "high", adminToken?: string) =>
    req<{ task_id: string; status: string; topic: string }>("/api/tasks", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(adminToken ? { Authorization: `Bearer ${adminToken}` } : {}),
      },
      body: JSON.stringify({ topic, risk }),
    }),

  adminAction: (path: string, token: string, body?: Record<string, unknown>) =>
    req<Record<string, unknown>>(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(body ?? {}),
    }),

  runAttack: (attack: AttackKind, token: string) =>
    req<AttackRunResponse>("/api/lab/run-attack", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ attack }),
    }),
};

export const SSE_EVENT_TYPES = [
  "task.started",
  "task.stage",
  "task.retry",
  "task.verified",
  "task.completed",
  "task.failed",
  "task.cancelled",
  "discovery.decision",
  "reputation.updated",
  "agent.registered",
  "agent.paused",
  "agent.resumed",
  "agent.revoked",
  "owner.approved",
  "owner.revoked",
  "review.accepted",
  "security.rejected",
  "control.emergency_stop",
  "control.resumed",
] as const;
