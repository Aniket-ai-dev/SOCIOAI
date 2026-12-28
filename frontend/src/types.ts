export interface HealthInfo {
  status: string;
  gemini_configured: boolean;
  gemini_model: string | null;
  emergency_stop: boolean;
  agent_count: number;
  task_count: number;
  server_pubkey_b64: string;
  serverless?: boolean;
}

export interface AgentReputation {
  alpha: number;
  beta: number;
  mean: number;
  lcb: number;
  verified_passes: number;
  verified_failures: number;
  last_updated_at: string;
}

export interface AgentProfile {
  agent_id: string;
  name: string;
  owner_id: string;
  owner_display_name: string;
  owner_status: string;
  pubkey_b64: string;
  skills: string[];
  permissions: string[];
  endpoint_url: string;
  status: "active" | "paused" | "revoked";
  verified_identity: boolean;
  delegation_valid: boolean;
  delegation_exp: number | null;
  card_signature_valid: boolean;
  reputation: AgentReputation;
  created_at: string;
  updated_at: string;
}

export interface DiscoveryCandidate {
  agent_id: string;
  name: string;
  owner_id: string;
  eligible: boolean;
  excluded_reason: string | null;
  alpha: number;
  beta: number;
  mean: number;
  std: number;
  lcb: number;
  verified_tasks: number;
}

export interface DecisionLog {
  decision_id: string;
  task_id: string;
  stage: string;
  required_skill: string;
  selected_agent_id: string | null;
  mode: "exploit" | "explore" | "none";
  candidates: DiscoveryCandidate[];
  reason: string;
  created_at: string;
}

export interface TaskReceipt {
  receipt_id: string;
  agent_id: string;
  role: string;
  outcome: string;
  output_sha256: string;
  issued_at: string;
}

export interface TaskRecord {
  task_id: string;
  topic: string;
  kind: "lesson" | "canary" | "direct";
  risk: "low" | "high";
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  planner_id: string | null;
  writer_id: string | null;
  solver_id: string | null;
  tokens_used: number;
  steps_used: number;
  started_at: string | null;
  finished_at: string | null;
  error_text: string | null;
  problem: Record<string, unknown> | null;
  result: {
    plan?: Record<string, unknown>;
    writer_output?: Record<string, unknown> | string;
    solver_output?: Record<string, unknown> | string;
    verification?: {
      overall_outcome?: string;
      writer_outcome?: string;
      solver_outcome?: string;
      outcome?: string;
      reasons?: string[];
      reason?: string;
      per_problem?: Array<{
        problem_id: string;
        equation: string;
        writer_solver_agree: boolean;
        writer_check: { ok: boolean; claimed: string[]; expected: string[]; reason: string };
        solver_check: { ok: boolean; claimed: string[]; expected: string[]; reason: string };
      }>;
    };
  } | null;
  receipts: TaskReceipt[];
  created_at: string;
}

export interface ReputationEvent {
  event_id: string;
  agent_id: string;
  receipt_id: string | null;
  reviewer_id: string | null;
  delta_alpha: number;
  delta_beta: number;
  effective_weight: number;
  reason: string;
  alpha_after: number;
  beta_after: number;
  mean_after: number;
  lcb_after: number;
  created_at: string;
}

export interface AuditVerifyResult {
  ok: boolean;
  count: number;
  head_hash: string;
  error_seq: number | null;
  error_reason: string | null;
}

export interface LiveEvent {
  event_id: number;
  event_type: string;
  data: Record<string, unknown>;
  created_at: string;
}

export type AttackKind = "impersonation" | "fake_reviews" | "bad_work";

export interface AttackRunResponse {
  attack: AttackKind;
  exit_code: number;
  output: string;
}

export type BuildingStatus = "OK" | "WARNING" | "BLOCKED";

export type DrawerMode =
  | "agents"
  | "building"
  | "discovery"
  | "tasks"
  | "trust"
  | "audit"
  | "attack";

export interface QuestTarget {
  mode: DrawerMode;
  agentId?: string;
  buildingId?: string;
  taskId?: string;
}

export interface QuestState {
  tone: "blue" | "green" | "amber" | "red";
  stepLabel: string;
  message: string;
  target: QuestTarget;
}

export interface ScreenRect {
  x: number;
  y: number;
  width: number;
  height: number;
}
