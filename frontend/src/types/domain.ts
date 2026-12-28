export interface AuthProviders {
  app_env: string;
  auth_mode: string;
  firebase_configured: boolean;
  firebase_project_id: string | null;
  require_email_verified: boolean;
  dev_auth_enabled: boolean;
}

export interface UserPreferences {
  reduced_motion: boolean;
  low_performance: boolean;
  sound_enabled: boolean;
  onboarding_step: string;
}

export interface WorkspaceSummary {
  workspace_id: string;
  name: string;
  slug: string;
  theme_id: string;
  status: "active" | "paused";
  emergency_stop: boolean;
  role: "owner" | "admin" | "operator" | "viewer";
  created_at?: string;
}

export interface UserProfile {
  user_id: string;
  identity_provider: string;
  email: string | null;
  email_verified?: boolean;
  display_name: string;
  avatar_id: string;
  linked_methods?: string[];
  csrf_token: string;
  preferences?: UserPreferences;
  workspaces?: WorkspaceSummary[];
}

export interface HealthInfo {
  status: string;
  app_env?: string;
  auth_mode?: string;
  worker_mode?: string;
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
  workspace_access_level?: "visible" | "usable" | "admin";
  reputation: AgentReputation;
  created_at: string;
  updated_at: string;
}

export type TaskCategory =
  | "education"
  | "mathematics"
  | "research"
  | "coding"
  | "data_analysis"
  | "writing"
  | "general";

export type MissionStatus =
  | "draft"
  | "planning"
  | "awaiting_approval"
  | "queued"
  | "running"
  | "verifying"
  | "completed"
  | "partially_verified"
  | "failed"
  | "cancel_requested"
  | "cancelled"
  | "human_review_required"
  | "unable_to_verify";

export interface MissionPlanStage {
  order: number;
  name: string;
  required_skill: string;
  description: string;
}

export interface MissionPlan {
  title: string;
  description: string;
  task_type: TaskCategory;
  risk_level: "low" | "high";
  verification_profile: string;
  supported_fully: boolean;
  required_skills: string[];
  limitations: string[];
  planner_note: string;
  stages: MissionPlanStage[];
  approval_required: boolean;
}

export interface MissionVerification {
  status: "passed" | "partially_verified" | "failed" | "human_review_required" | "unable_to_verify";
  verifier_version: string;
  checks_performed: string[];
  reasons: string[];
  limitations: string[];
  details?: Record<string, unknown>;
}

export interface Mission {
  mission_id: string;
  workspace_id: string;
  created_by: string;
  title: string;
  description: string;
  task_type: TaskCategory;
  risk_level: "low" | "high";
  status: MissionStatus;
  execution_mode: "standard" | "strict_verified";
  verification_profile: string;
  plan: MissionPlan | null;
  result: {
    output?: Record<string, unknown>;
    verification?: MissionVerification;
    summary?: { title: string; verification_status: string; summary: string };
    artifact_id?: string;
  } | null;
  error_text: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
}

export interface MissionStage {
  stage_id: string;
  mission_id: string;
  stage_order: number;
  stage_name: string;
  stage_status: string;
  agent_id: string | null;
  input_summary: string | null;
  output_summary: string | null;
  evidence: Record<string, unknown>;
  started_at: string | null;
  finished_at: string | null;
}

export interface MissionArtifact {
  artifact_id: string;
  mission_id: string;
  artifact_type: string;
  title: string;
  storage_backend: string;
  storage_key: string;
  content: string | null;
  content_hash: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface DecisionLog {
  decision_id: string;
  task_id: string;
  stage: string;
  required_skill: string;
  selected_agent_id: string | null;
  mode: "exploit" | "explore" | "none";
  candidates: Array<{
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
  }>;
  reason: string;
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

export interface NormalizedEvent {
  seq?: number;
  event_id: string;
  type: string;
  timestamp: string;
  workspace_id: string | null;
  mission_id: string | null;
  actor_id: string;
  data: Record<string, unknown>;
}

export type BuildingStatus = "OK" | "WARNING" | "BLOCKED" | "ACTIVE";

export interface WorldBuilding {
  id: string;
  label: string;
  subtitle: string;
  interaction: WorldInteraction["type"];
  tx: number;
  ty: number;
  foot_w: number;
  foot_h: number;
  enabled: boolean;
  status: BuildingStatus;
}

export interface WorldSnapshot {
  workspace: WorkspaceSummary | null;
  global_emergency_stop: boolean;
  audit_ok: boolean;
  audit_count: number;
  agents: AgentProfile[];
  missions: Mission[];
  buildings: WorldBuilding[];
  latest_outbox_seq: number;
}

export type WorldInteraction =
  | { type: "OPEN_TOWN_HALL" }
  | { type: "OPEN_DISCOVERY" }
  | { type: "OPEN_MISSION_COMPOSER" }
  | { type: "OPEN_VERIFICATION" }
  | { type: "OPEN_SECURITY" }
  | { type: "OPEN_TRUST" }
  | { type: "OPEN_AGENTS" }
  | { type: "OPEN_LIBRARY" }
  | { type: "OPEN_AGENT"; agentId: string };

export type AttackScenario = "impersonation" | "fake_reviews" | "bad_work";

export interface SecurityLabResult {
  run_id: string;
  workspace_id?: string | null;
  scenario: AttackScenario;
  environment_label: string;
  overall_verdict: "BLOCKED" | "PARTIAL" | "SUCCESS" | "ERROR";
  results: Array<{
    attack_id: string;
    name: string;
    attempt: string;
    network_response: string;
    reason: string;
    rep_before: string;
    rep_after: string;
    verdict: string;
  }>;
  output?: string;
  raw_report?: string;
  created_at: string;
}

export interface EmergencyStopResponse {
  workspace_id: string;
  emergency_stop: boolean;
  new_work_blocked: boolean;
  acknowledged_cancellations: string[];
  outstanding_cancellations: string[];
}

export type CharacterState =
  | "idle"
  | "walking"
  | "working"
  | "thinking"
  | "verified_success"
  | "failed"
  | "paused"
  | "quarantined"
  | "revoked";

export interface TrustAgentSummary {
  agent_id: string;
  name: string;
  owner_id: string;
  owner_display_name: string;
  owner_status: string;
  skills: string[];
  status: string;
  verified_identity: boolean;
  delegation_valid: boolean;
  card_signature_valid: boolean;
  mean: number;
  lcb: number;
  std: number;
  verified_passes: number;
  verified_failures: number;
  pass_rate: number | null;
  confidence_tier: "unproven" | "developing" | "established";
  recent_streak: { kind: "none" | "pass" | "penalty"; count: number };
  last_updated_at: string;
}

export interface TrustOverview {
  workspace_id: string;
  summary: {
    agent_count: number;
    receipt_count: number;
    failed_count: number;
    audit_ok: boolean;
    audit_count: number;
    audit_head_hash: string;
  };
  agents: TrustAgentSummary[];
  nova_explanation: string;
  reputation_independence_note?: string;
}

export interface TrustCompareRow {
  agent_id: string;
  name: string;
  owner_id: string;
  skills: string[];
  status: string;
  verified_identity: boolean;
  mean: number;
  lcb: number;
  std: number;
  verified_passes: number;
  verified_failures: number;
  pass_rate: number | null;
  confidence_tier: "unproven" | "developing" | "established";
}

export interface TrustScoreExplanation {
  formula: string;
  prior_alpha: number;
  prior_beta: number;
  alpha: number;
  beta: number;
  mean: number;
  std: number;
  lcb_z: number;
  lcb: number;
  alpha_decayed: number;
  beta_decayed: number;
  mean_decayed: number;
  lcb_decayed: number;
  verified_passes: number;
  verified_failures: number;
  pass_rate: number | null;
  confidence_tier: "unproven" | "developing" | "established";
  recent_streak: { kind: "none" | "pass" | "penalty"; count: number };
  peer_review_count: number;
  same_owner_blocked_count: number;
  policy_weights: Record<string, number>;
  factors: string[];
}

export interface TrustReceiptSummary {
  receipt_id: string;
  task_id: string;
  mission_id: string;
  mission_title: string;
  agent_id: string;
  role: string;
  owner_id: string;
  partner_owner_id: string | null;
  outcome: string;
  output_sha256: string;
  issued_at: string;
}

export interface TrustReceiptDetail extends TrustReceiptSummary {
  verifier_details: Record<string, unknown>;
  server_sig_b64: string;
  canonical_body: Record<string, unknown>;
}

export interface TrustReceiptVerification {
  receipt_id: string;
  task_id: string;
  mission_id: string;
  agent_id: string;
  outcome: string;
  output_sha256: string;
  signature_valid: boolean;
  server_pubkey_b64: string;
  canonical_body: Record<string, unknown>;
  verifier_details: Record<string, unknown>;
  error: string | null;
  nova_explanation: string;
}

export interface AgentTrustDetail {
  agent: AgentProfile;
  explanation: TrustScoreExplanation;
  history: ReputationEvent[];
  recent_receipts: TrustReceiptSummary[];
  nova_explanation: string;
}

export interface TrustMissionSummary {
  mission_id: string;
  title: string;
  task_type: string;
  risk_level: string;
  status: string;
  verification_profile: string;
  verification_status: string | null;
  receipt_count: number;
  artifact_count: number;
  error_text: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface MissionEvidenceArtifact {
  artifact_id: string;
  artifact_type: string;
  title: string;
  storage_backend: string;
  storage_key: string;
  content_hash: string;
  computed_hash: string | null;
  integrity_ok: boolean | null;
  integrity_status?: "verified" | "tampered" | "unverifiable";
  integrity_reason?: string;
  content: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface MissionEvidenceReceipt {
  receipt_id: string;
  task_id: string;
  agent_id: string;
  role: string;
  outcome: string;
  output_sha256: string;
  issued_at: string;
  signature_valid: boolean;
  verifier_details: Record<string, unknown>;
}

export interface MissionEvidenceReport {
  mission: {
    mission_id: string;
    title: string;
    task_type: string;
    risk_level: string;
    status: string;
    verification_profile: string;
    result: Record<string, unknown> | null;
    error_text: string | null;
    created_at: string;
    finished_at: string | null;
  };
  stages: Array<{
    stage_id: string;
    stage_order: number;
    stage_name: string;
    stage_status: string;
    agent_id: string | null;
    input_summary: string | null;
    output_summary: string | null;
    evidence: Record<string, unknown>;
    started_at: string | null;
    finished_at: string | null;
  }>;
  artifacts: MissionEvidenceArtifact[];
  receipts: MissionEvidenceReceipt[];
  decisions: DecisionLog[];
}

export interface FailedVerificationReport {
  failed_receipts: Array<
    TrustReceiptSummary & {
      verifier_details: Record<string, unknown>;
      failure_category?: string;
      remediation_hint?: string;
    }
  >;
  flagged_missions: Array<{
    mission_id: string;
    title: string;
    task_type: string;
    status: string;
    verification_profile: string;
    error_text: string | null;
    reasons: string[];
    failure_category?: string;
    remediation_hint?: string;
    updated_at: string;
  }>;
  total_issues: number;
}

export interface WorkspaceAuditReport {
  ok: boolean;
  count: number;
  head_hash: string;
  error_seq: number | null;
  error_reason: string | null;
  events: Array<{
    seq: number;
    event_type: string;
    actor_id: string;
    scope: "workspace" | "network_public";
    payload: Record<string, unknown>;
    entry_hash: string;
    created_at: string;
  }>;
}

// ---------- Phase 5: Civilization, Ledger, Contributions & Marketplace ----------
export type ResourceType =
  | "compute_units"
  | "materials"
  | "research_credits"
  | "energy_units";

export interface CosmeticProgression {
  workspace_id: string;
  cosmetic_xp: number;
  town_tier: number;
  unlocked_skins: string[];
  badges: string[];
  updated_at: string;
  reputation_impact: string;
}

export interface CivilizationDetail {
  civilization_id: string;
  workspace_id: string;
  name: string;
  description: string;
  motto: string;
  owner_user_id: string;
  status: string;
  visibility: "private" | "unlisted" | "public_directory";
  banner_theme: string;
  building_count: number;
  progression: CosmeticProgression;
  members: Array<{
    user_id: string;
    role: string;
    display_name: string;
    avatar_id: string;
    civic_title: string;
  }>;
  rbac_authority: string;
}

export interface TownBuildingState {
  building_id: string;
  building_key: string;
  label: string;
  tx: number;
  ty: number;
  foot_w: number;
  foot_h: number;
  level: number;
  construction_state: "operational" | "upgrading" | "paused" | "locked";
  cosmetic_skin: string;
  capacity_agents: number;
  next_upgrade_cost: Record<string, number>;
  assigned_agents: Array<{
    agent_id: string;
    name: string;
    status: string;
    slot_index: number;
  }>;
  updated_at: string;
}

export interface TownState {
  workspace_id: string;
  civilization: {
    civilization_id: string;
    name: string;
    motto: string;
    visibility: string;
    banner_theme: string;
    status: string;
  };
  progression: CosmeticProgression;
  buildings: TownBuildingState[];
  upgrade_history: Array<{
    upgrade_id: string;
    building_key: string;
    from_level: number;
    to_level: number;
    cost_ledger_tx_id: string | null;
    status: string;
    created_at: string;
  }>;
}

export interface ResourceAccount {
  account_id: string;
  workspace_id: string;
  account_kind: "treasury" | "building" | "mission_escrow" | "external_source" | "sink";
  owner_ref: string;
  resource_type: ResourceType;
  balance_units: number;
  updated_at: string;
}

export interface LedgerEntry {
  entry_id: string;
  seq: number;
  tx_id: string;
  workspace_id: string;
  account_id: string;
  resource_type: ResourceType;
  delta_units: number;
  entry_kind: string;
  reason: string;
  source_ref: string;
  actor_id: string;
  created_at: string;
}

export interface ReconcileReport {
  ok: boolean;
  workspace_id: string;
  account_count: number;
  entry_count: number;
  account_mismatches: Array<Record<string, unknown>>;
  unbalanced_transactions: Array<Record<string, unknown>>;
  negative_balance_violations: Array<Record<string, unknown>>;
  checked_at: string;
}

export interface ContributionsOverview {
  workspace_id: string;
  progression: CosmeticProgression;
  totals: {
    human_verified_units: number;
    agent_verified_units: number;
    event_count: number;
  };
  events: Array<{
    contrib_id: string;
    actor_type: "human" | "agent";
    actor_id: string;
    category: string;
    units: number;
    is_reversal: boolean;
    reversal_of_contrib_id: string | null;
    evidence_ref: string;
    verified: boolean;
    note: string;
    created_at: string;
  }>;
  reputation_independence_note: string;
}

export interface MarketplaceListing {
  listing_id: string;
  workspace_id: string;
  agent_id: string;
  agent_name?: string;
  title: string;
  description: string;
  capability_tags: string[];
  resource_type: ResourceType;
  price_units: number;
  visibility: "workspace" | "network_public";
  status: string;
  created_at: string;
}

export interface MarketplaceOffer {
  offer_id: string;
  listing_id: string;
  provider_workspace_id: string;
  requester_workspace_id: string;
  scope_summary: string;
  offered_resource_type: ResourceType;
  offered_units: number;
  status: string;
  created_at: string;
}

export interface MarketplaceAgreement {
  agreement_id: string;
  offer_id: string;
  listing_id: string;
  provider_workspace_id: string;
  requester_workspace_id: string;
  agent_id: string;
  resource_type: ResourceType;
  amount_units: number;
  terms_hash: string;
  escrow_tx_id: string | null;
  linked_mission_id: string | null;
  completion_receipt_id: string | null;
  status: string;
  amendments: Array<Record<string, unknown>>;
  disputes: Array<{
    dispute_id: string;
    authority_scope: string;
    reason: string;
    status: string;
    resolution: string | null;
  }>;
  receipts: Array<{
    mkt_receipt_id: string;
    settlement_kind: string;
    amount_units: number;
    receipt_hash: string;
  }>;
  created_at: string;
}

export interface MarketplaceOverview {
  workspace_id: string;
  listings: MarketplaceListing[];
  offers: MarketplaceOffer[];
  agreements: MarketplaceAgreement[];
  reputation_independence_note: string;
}

// ---------- Phase 6: Workforce ----------
export interface WorkforceAgent {
  agent_id: string;
  name: string;
  owner_id: string;
  status: string;
  workspace_access_level: string;
  verified_identity: boolean;
  skills: string[];
  capabilities: string[];
  availability: "available" | "busy" | "offline" | "maintenance";
  max_concurrent_missions: number;
  active_workload: number;
  has_capacity: boolean;
  reputation: AgentReputation;
}

export interface WorkforceMatch {
  agent_id: string;
  name: string;
  eligible: boolean;
  lcb_score: number;
  mean_score: number;
  verified_passes: number;
  verified_failures: number;
  active_workload: number;
  max_concurrent_missions: number;
  availability: string;
  matched_capabilities: string[];
  missing_capabilities: string[];
  exclusion_reasons: string[];
}

export interface WorkforcePerformance {
  agent_id: string;
  name: string;
  availability: string;
  active_workload: number;
  max_concurrent_missions: number;
  workspace_verified_passes: number;
  workspace_verified_failures: number;
  network_verified_passes: number;
  network_verified_failures: number;
  mean_reputation: number;
  lcb_reputation: number;
  evidence_source: string;
}

// ---------- Phase 7: Governance & Network ----------
export interface GovernanceSettings {
  workspace_id: string;
  quorum_count: number;
  approval_threshold_pct: number;
  allow_inter_civ: boolean;
  max_auto_spend_units: number;
  require_owner_for_high_risk: boolean;
  emergency_recovery_checklist_required: boolean;
  updated_by: string;
  updated_at: string;
}

export interface GovernancePolicy {
  policy_id: string;
  policy_key: string;
  version: number;
  rules: Record<string, unknown>;
  status: string;
  created_by: string;
  created_at: string;
}

export interface GovernanceProposal {
  proposal_id: string;
  proposal_type: string;
  title: string;
  description: string;
  status: string;
  quorum_required: number;
  threshold_pct: number;
  votes: Array<{
    vote_id: string;
    voter_user_id: string;
    choice: "yes" | "no" | "abstain";
    rationale: string;
  }>;
  decisions: Array<{
    decision_id: string;
    outcome: string;
    tally: Record<string, number>;
    reason: string;
    created_at: string;
  }>;
  created_at: string;
}

export interface PublicCivilization {
  civilization_id: string;
  name: string;
  description: string;
  motto: string;
  banner_theme: string;
  town_tier: number;
  building_count: number;
  public_listing_count: number;
}

export interface CollaborationRecord {
  collab_id: string;
  initiator_workspace_id: string;
  target_workspace_id: string;
  scope: Record<string, unknown>;
  status: "proposed" | "active" | "rejected" | "revoked";
  proposed_by: string;
  accepted_by: string | null;
  revoked_by: string | null;
  updated_at: string;
}

export interface SecurityPostureSummary {
  workspace_id: string;
  workspace_status: string;
  emergency_stop: boolean;
  audit_chain_ok: boolean;
  audit_entry_count: number;
  audit_head_hash: string;
  workspace_event_counts: Record<string, number>;
  recovery_history: Array<{
    event_id: string;
    action: string;
    actor_user_id: string;
    reason: string;
    created_at: string;
  }>;
}
