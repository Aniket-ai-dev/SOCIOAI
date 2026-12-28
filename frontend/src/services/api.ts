import type {
  AgentProfile,
  AgentTrustDetail,
  AttackScenario,
  AuditVerifyResult,
  AuthProviders,
  CivilizationDetail,
  CollaborationRecord,
  ContributionsOverview,
  DecisionLog,
  EmergencyStopResponse,
  FailedVerificationReport,
  GovernancePolicy,
  GovernanceProposal,
  GovernanceSettings,
  HealthInfo,
  LedgerEntry,
  MarketplaceOverview,
  Mission,
  MissionArtifact,
  MissionEvidenceReport,
  MissionStage,
  NormalizedEvent,
  PublicCivilization,
  ReconcileReport,
  ReputationEvent,
  ResourceAccount,
  ResourceType,
  SecurityLabResult,
  SecurityPostureSummary,
  TaskCategory,
  TownState,
  TrustCompareRow,
  TrustMissionSummary,
  TrustOverview,
  TrustReceiptDetail,
  TrustReceiptSummary,
  TrustReceiptVerification,
  UserPreferences,
  UserProfile,
  WorkforceAgent,
  WorkforceMatch,
  WorkforcePerformance,
  WorkspaceAuditReport,
  WorldSnapshot,
  WorkspaceSummary,
} from "../types/domain";

let inMemoryCsrfToken = "";

export function setCsrfToken(token: string | null | undefined): void {
  inMemoryCsrfToken = token ?? "";
}

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && inMemoryCsrfToken) {
    headers.set("X-CSRF-Token", inMemoryCsrfToken);
  }
  const res = await fetch(path, {
    ...init,
    method,
    headers,
    credentials: "include",
  });
  if (!res.ok) {
    const raw = await res.text();
    let msg = raw;
    let code: string | undefined;
    try {
      const parsed = JSON.parse(raw) as {
        detail?: string;
        code?: string;
        error?: { message?: string; code?: string };
      };
      msg = parsed.detail ?? parsed.error?.message ?? raw;
      code = parsed.code ?? parsed.error?.code;
    } catch {
      // keep raw
    }
    throw new ApiError(res.status, msg || `HTTP ${res.status}`, code);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const socioApi = {
  health: () => req<HealthInfo>("/api/health"),
  authProviders: () => req<AuthProviders>("/api/auth/providers"),
  me: () => req<UserProfile>("/api/me"),
  updateMe: (patch: { display_name?: string; avatar_id?: string }) =>
    req<UserProfile>("/api/me", { method: "PATCH", body: JSON.stringify(patch) }),
  updatePreferences: (patch: Partial<UserPreferences>) =>
    req<UserPreferences>("/api/me/preferences", { method: "PATCH", body: JSON.stringify(patch) }),
  firebaseSession: (idToken: string) =>
    req<{ user: UserProfile }>("/api/auth/session", {
      method: "POST",
      body: JSON.stringify({ id_token: idToken }),
    }),
  linkFirebaseMethod: (idToken: string) =>
    req<{ ok: boolean; linked_methods: string[] }>("/api/auth/link", {
      method: "POST",
      body: JSON.stringify({ id_token: idToken }),
    }),
  devLogin: (body: { display_name: string; email: string; avatar_id?: string }) =>
    req<{ user: UserProfile }>("/api/auth/dev-login", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  logout: () => req<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  logoutAll: () =>
    req<{ ok: boolean; revoked_sessions: number; firebase_tokens_revoked: boolean }>(
      "/api/auth/logout-all",
      { method: "POST" },
    ),

  workspaces: () => req<WorkspaceSummary[]>("/api/workspaces"),
  createWorkspace: (body: { name: string; theme_id?: string }) =>
    req<WorkspaceSummary>("/api/workspaces", { method: "POST", body: JSON.stringify(body) }),
  workspaceAgents: (workspaceId: string) =>
    req<AgentProfile[]>(`/api/workspaces/${encodeURIComponent(workspaceId)}/agents`),
  workspaceStop: (workspaceId: string) =>
    req<EmergencyStopResponse>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/emergency-stop`,
      { method: "POST" },
    ),
  workspaceResume: (workspaceId: string) =>
    req<{ workspace_id: string; status: string; emergency_stop: boolean }>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/resume`,
      { method: "POST" },
    ),

  worldState: (workspaceId?: string | null) =>
    req<WorldSnapshot>(
      workspaceId
        ? `/api/world/state?workspace_id=${encodeURIComponent(workspaceId)}`
        : "/api/world/state",
    ),

  missions: (workspaceId: string) =>
    req<Mission[]>(`/api/workspaces/${encodeURIComponent(workspaceId)}/missions`),
  createMission: (
    workspaceId: string,
    body: {
      title?: string;
      description: string;
      task_type?: TaskCategory;
      risk_level?: "low" | "high";
      execution_mode?: "standard" | "strict_verified";
    },
    idempotencyKey?: string,
  ) =>
    req<Mission>(`/api/workspaces/${encodeURIComponent(workspaceId)}/missions`, {
      method: "POST",
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      body: JSON.stringify(body),
    }),
  planMission: (workspaceId: string, missionId: string) =>
    req<Mission>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/plan`,
      { method: "POST" },
    ),
  approveMission: (
    workspaceId: string,
    missionId: string,
    decision: "approved" | "rejected",
    note = "",
  ) =>
    req<Mission>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/approve`,
      { method: "POST", body: JSON.stringify({ decision, note }) },
    ),
  launchMission: (workspaceId: string, missionId: string) =>
    req<Mission>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/launch`,
      { method: "POST" },
    ),
  cancelMission: (workspaceId: string, missionId: string, reason = "Cancelled by user") =>
    req<Mission>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/cancel`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  retryMission: (workspaceId: string, missionId: string) =>
    req<Mission>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/retry`,
      { method: "POST" },
    ),
  missionStages: (workspaceId: string, missionId: string) =>
    req<MissionStage[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/stages`,
    ),
  missionArtifacts: (workspaceId: string, missionId: string) =>
    req<MissionArtifact[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/missions/${encodeURIComponent(missionId)}/artifacts`,
    ),

  agents: () => req<AgentProfile[]>("/api/agents"),
  decisions: () => req<DecisionLog[]>("/api/decisions?limit=40"),
  repHistory: (agentId: string) =>
    req<ReputationEvent[]>(`/api/reputation/${encodeURIComponent(agentId)}/history?limit=100`),
  auditVerify: () => req<AuditVerifyResult>("/api/audit/verify"),

  agentControl: (agentId: string, action: "pause" | "resume" | "revoke", reason: string) =>
    req<Record<string, unknown>>(`/api/agents/${encodeURIComponent(agentId)}/${action}`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  runIsolatedLab: (scenario: AttackScenario, workspaceId?: string | null) =>
    req<SecurityLabResult>("/api/security/lab/run", {
      method: "POST",
      body: JSON.stringify({ scenario, workspace_id: workspaceId ?? null }),
    }),
  labResults: (workspaceId?: string | null) =>
    req<SecurityLabResult[]>(
      workspaceId
        ? `/api/security/lab/results?workspace_id=${encodeURIComponent(workspaceId)}`
        : "/api/security/lab/results",
    ),

  pollOutbox: (sinceSeq: number, workspaceId?: string | null) => {
    const qs = new URLSearchParams({ since_seq: String(sinceSeq), limit: "50" });
    if (workspaceId) qs.set("workspace_id", workspaceId);
    return req<{ events: NormalizedEvent[]; latest_seq: number }>(
      `/api/events/outbox?${qs.toString()}`,
    );
  },

  trustOverview: (workspaceId: string) =>
    req<TrustOverview>(`/api/workspaces/${encodeURIComponent(workspaceId)}/trust/overview`),
  trustAgentDetail: (workspaceId: string, agentId: string) =>
    req<AgentTrustDetail>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/agents/${encodeURIComponent(agentId)}`,
    ),
  trustCompare: (workspaceId: string, agentIds?: string[]) => {
    const qs = agentIds?.length ? `?agent_ids=${encodeURIComponent(agentIds.join(","))}` : "";
    return req<TrustCompareRow[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/compare${qs}`,
    );
  },
  trustReceipts: (workspaceId: string, filters?: { agent_id?: string; outcome?: string }) => {
    const qs = new URLSearchParams();
    if (filters?.agent_id) qs.set("agent_id", filters.agent_id);
    if (filters?.outcome) qs.set("outcome", filters.outcome);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<TrustReceiptSummary[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/receipts${suffix}`,
    );
  },
  trustReceiptDetail: (workspaceId: string, receiptId: string) =>
    req<TrustReceiptDetail>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/receipts/${encodeURIComponent(receiptId)}`,
    ),
  trustVerifyReceipt: (workspaceId: string, receiptId: string) =>
    req<TrustReceiptVerification>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/receipts/${encodeURIComponent(receiptId)}/verify`,
      { method: "POST" },
    ),
  trustMissions: (workspaceId: string) =>
    req<TrustMissionSummary[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/missions`,
    ),
  trustMissionEvidence: (workspaceId: string, missionId: string) =>
    req<MissionEvidenceReport>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/missions/${encodeURIComponent(missionId)}/evidence`,
    ),
  trustFailures: (workspaceId: string) =>
    req<FailedVerificationReport>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/trust/failures`,
    ),
  trustAudit: (workspaceId: string) =>
    req<WorkspaceAuditReport>(`/api/workspaces/${encodeURIComponent(workspaceId)}/trust/audit`),

  // Phase 5: Civilization & Town
  civilization: (workspaceId: string) =>
    req<CivilizationDetail>(`/api/workspaces/${encodeURIComponent(workspaceId)}/civilization`),
  updateCivilization: (
    workspaceId: string,
    patch: {
      name?: string;
      description?: string;
      motto?: string;
      visibility?: string;
      banner_theme?: string;
    },
  ) =>
    req<CivilizationDetail>(`/api/workspaces/${encodeURIComponent(workspaceId)}/civilization`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  town: (workspaceId: string) =>
    req<TownState>(`/api/workspaces/${encodeURIComponent(workspaceId)}/town`),
  upgradeBuilding: (
    workspaceId: string,
    buildingKey: string,
    cosmeticSkin?: string,
    idempotencyKey?: string,
  ) =>
    req<{ upgrade: Record<string, unknown>; town: TownState }>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/town/buildings/${encodeURIComponent(buildingKey)}/upgrade`,
      {
        method: "POST",
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        body: JSON.stringify({ cosmetic_skin: cosmeticSkin || null }),
      },
    ),
  assignAgentToBuilding: (workspaceId: string, agentId: string, buildingKey: string) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/town/assignments/${encodeURIComponent(agentId)}`,
      { method: "PUT", body: JSON.stringify({ building_key: buildingKey }) },
    ),

  // Phase 5: Resource Ledger & Contributions
  resources: (workspaceId: string) =>
    req<ResourceAccount[]>(`/api/workspaces/${encodeURIComponent(workspaceId)}/resources`),
  resourceLedger: (workspaceId: string, resourceType?: ResourceType) => {
    const suffix = resourceType ? `?resource_type=${encodeURIComponent(resourceType)}` : "";
    return req<LedgerEntry[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/resources/ledger${suffix}`,
    );
  },
  allocateResources: (
    workspaceId: string,
    body: {
      resource_type: ResourceType;
      amount_units: number;
      reason: string;
      source_ref: string;
    },
    idempotencyKey?: string,
  ) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/resources/allocate`,
      {
        method: "POST",
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        body: JSON.stringify(body),
      },
    ),
  transferResources: (
    workspaceId: string,
    body: {
      from_account_id: string;
      to_account_id: string;
      resource_type: ResourceType;
      amount_units: number;
      reason: string;
      source_ref?: string;
    },
    idempotencyKey?: string,
  ) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/resources/transfer`,
      {
        method: "POST",
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        body: JSON.stringify(body),
      },
    ),
  reconcileLedger: (workspaceId: string) =>
    req<ReconcileReport>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/resources/reconcile`,
    ),
  contributions: (workspaceId: string) =>
    req<ContributionsOverview>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/contributions`,
    ),

  // Phase 5: Marketplace
  marketplaceOverview: (workspaceId: string) =>
    req<MarketplaceOverview>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/overview`,
    ),
  createListing: (
    workspaceId: string,
    body: {
      agent_id: string;
      title: string;
      description: string;
      capability_tags: string[];
      resource_type: ResourceType;
      price_units: number;
      visibility: "workspace" | "network_public";
    },
  ) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/listings`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  submitOffer: (
    workspaceId: string,
    body: {
      listing_id: string;
      scope_summary: string;
      offered_resource_type: ResourceType;
      offered_units: number;
    },
    idempotencyKey?: string,
  ) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/offers`,
      {
        method: "POST",
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        body: JSON.stringify(body),
      },
    ),
  decideOffer: (workspaceId: string, offerId: string, decision: "accept" | "reject") =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/offers/${encodeURIComponent(offerId)}/decide`,
      { method: "POST", body: JSON.stringify({ decision }) },
    ),
  settleAgreement: (workspaceId: string, agreementId: string) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/agreements/${encodeURIComponent(agreementId)}/settle`,
      { method: "POST" },
    ),
  openDispute: (workspaceId: string, agreementId: string, reason: string) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/marketplace/agreements/${encodeURIComponent(agreementId)}/dispute`,
      { method: "POST", body: JSON.stringify({ reason, evidence: {} }) },
    ),

  // Phase 6: Workforce
  workforceAgents: (workspaceId: string) =>
    req<WorkforceAgent[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/workforce/agents`,
    ),
  updateWorkforceAgent: (
    workspaceId: string,
    agentId: string,
    patch: { availability?: string; max_concurrent_missions?: number },
  ) =>
    req<Record<string, unknown>>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/workforce/agents/${encodeURIComponent(agentId)}`,
      { method: "PATCH", body: JSON.stringify(patch) },
    ),
  matchWorkforce: (workspaceId: string, requiredCapabilities: string[]) =>
    req<WorkforceMatch[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/workforce/match`,
      {
        method: "POST",
        body: JSON.stringify({ required_capabilities: requiredCapabilities }),
      },
    ),
  workforcePerformance: (workspaceId: string) =>
    req<WorkforcePerformance[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/workforce/performance`,
    ),
  recoverLeases: (workspaceId: string) =>
    req<{ requeued: string[]; failed: string[] }>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/workforce/recover`,
      { method: "POST" },
    ),

  // Phase 7: Governance & Network
  publicDirectory: () => req<PublicCivilization[]>("/api/network/civilizations"),
  governanceSettings: (workspaceId: string) =>
    req<GovernanceSettings>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/settings`,
    ),
  updateGovernanceSettings: (workspaceId: string, patch: Partial<GovernanceSettings>) =>
    req<GovernanceSettings>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/settings`,
      { method: "PATCH", body: JSON.stringify(patch) },
    ),
  governancePolicies: (workspaceId: string) =>
    req<GovernancePolicy[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/policies`,
    ),
  createGovernancePolicy: (workspaceId: string, policyKey: string, rules: Record<string, unknown>) =>
    req<GovernancePolicy>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/policies`,
      { method: "POST", body: JSON.stringify({ policy_key: policyKey, rules }) },
    ),
  governanceProposals: (workspaceId: string) =>
    req<GovernanceProposal[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/proposals`,
    ),
  createGovernanceProposal: (
    workspaceId: string,
    body: { proposal_type: string; title: string; description: string },
  ) =>
    req<GovernanceProposal>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/proposals`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  voteGovernanceProposal: (
    workspaceId: string,
    proposalId: string,
    choice: "yes" | "no" | "abstain",
    rationale = "",
  ) =>
    req<GovernanceProposal>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/proposals/${encodeURIComponent(proposalId)}/vote`,
      { method: "POST", body: JSON.stringify({ choice, rationale }) },
    ),
  finalizeGovernanceProposal: (workspaceId: string, proposalId: string, reason = "") =>
    req<GovernanceProposal>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/proposals/${encodeURIComponent(proposalId)}/finalize`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  collaborations: (workspaceId: string) =>
    req<CollaborationRecord[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/collaborations`,
    ),
  proposeCollaboration: (workspaceId: string, targetWorkspaceId: string) =>
    req<CollaborationRecord>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/collaborations`,
      { method: "POST", body: JSON.stringify({ target_workspace_id: targetWorkspaceId, scope: {} }) },
    ),
  decideCollaboration: (
    workspaceId: string,
    collabId: string,
    decision: "accept" | "reject" | "revoke",
  ) =>
    req<CollaborationRecord>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/collaborations/${encodeURIComponent(collabId)}/decide`,
      { method: "POST", body: JSON.stringify({ decision }) },
    ),
  securitySummary: (workspaceId: string) =>
    req<SecurityPostureSummary>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/security-summary`,
    ),
  controlledRecoveryResume: (
    workspaceId: string,
    reason: string,
    checklist: Record<string, boolean>,
  ) =>
    req<{ workspace_id: string; status: string; emergency_stop: boolean }>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/governance/recovery/resume`,
      { method: "POST", body: JSON.stringify({ reason, checklist }) },
    ),
};
