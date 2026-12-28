import type {
  AgentProfile,
  AuditVerifyResult,
  DecisionLog,
  HealthInfo,
  LiveEvent,
  QuestState,
  TaskRecord,
} from "./types";

const CORE_IDS = new Set(["planner-alpha", "writer-beta", "solver-gamma"]);

/** Classify whether an agent sits in Quarantine/Overflow vs its home building. */
export function isQuarantinedAgent(agent: AgentProfile): boolean {
  if (agent.status !== "active") return true;
  if (!agent.verified_identity) return true;
  if (agent.reputation.verified_failures > 0 && agent.reputation.mean < 0.45) return true;
  if (
    !CORE_IDS.has(agent.agent_id) &&
    /^(syb-|bad-|sleeper-|edgecase-|echo-|col-|ext-rev-|imp-|tamp-)/.test(agent.agent_id)
  ) {
    return true;
  }
  return false;
}

export function agentHealthState(agent: AgentProfile): "verified" | "locked" | "warn" {
  if (agent.status === "revoked" || agent.status === "paused") return "locked";
  if (!agent.verified_identity) return "warn";
  if (agent.reputation.verified_failures > 0 && agent.reputation.mean < 0.45) return "warn";
  return "verified";
}

function findAgentName(agents: AgentProfile[], id: string | null | undefined): string {
  if (!id) return "an agent";
  return agents.find((a) => a.agent_id === id)?.name ?? id;
}

function shortSecurityReason(eventType: string, reason: string): string {
  if (reason.toLowerCase().includes("homoglyph")) {
    return "Fake lookalike name blocked at Town Hall (homoglyph collision).";
  }
  if (reason.toLowerCase().includes("already registered")) {
    return "Duplicate agent name blocked — trusted identity cannot be cloned.";
  }
  if (reason.toLowerCase().includes("replay")) {
    return "Replayed old request blocked at South Gate — nonce already used.";
  }
  if (reason.toLowerCase().includes("signature")) {
    return "Impostor rejected at South Gate — Ed25519 signature mismatch.";
  }
  if (reason.toLowerCase().includes("same-owner")) {
    return "Sybil review blocked — same owner cannot upvote its own sibling agents.";
  }
  if (reason.toLowerCase().includes("no verified receipt")) {
    return "Fake review rejected — no real task receipt links both agents.";
  }
  if (eventType === "register.rejected") {
    return `Registration blocked: ${reason.slice(0, 95)}`;
  }
  return `Blocked (${eventType}): ${reason.slice(0, 95)}`;
}

/** Convert a real live SSE event into plain-English RPG quest narration. */
export function narrateLiveEvent(evt: LiveEvent, agents: AgentProfile[]): QuestState {
  const d = evt.data;
  const taskId = typeof d.task_id === "string" ? d.task_id : undefined;

  switch (evt.event_type) {
    case "control.emergency_stop":
      return {
        tone: "red",
        stepLabel: "HALTED",
        message: "EMERGENCY STOP active — iron gates sealed, running tasks cancelled.",
        target: { mode: "audit" },
      };
    case "control.resumed":
      return {
        tone: "green",
        stepLabel: "RESUMED",
        message: "Network gates reopened by admin. Ready for verified missions.",
        target: { mode: "audit" },
      };
    case "task.started":
      return {
        tone: "blue",
        stepLabel: "1/4 Started",
        message: `New ${String(d.kind ?? "lesson")} mission launched: "${String(d.topic ?? "math task").slice(0, 68)}"`,
        target: { mode: "tasks", taskId },
      };
    case "discovery.decision": {
      const candidates = Array.isArray(d.candidates) ? d.candidates.length : 0;
      const stage = String(d.stage ?? "select");
      const sel = findAgentName(
        agents,
        typeof d.selected_agent_id === "string" ? d.selected_agent_id : null,
      );
      const mode = String(d.mode ?? "exploit");
      return {
        tone: d.selected_agent_id ? "blue" : "amber",
        stepLabel: "2/4 Discovery",
        message: d.selected_agent_id
          ? `Checked ${candidates || 1} candidate(s) for ${stage} (${mode}) — picked ${sel}.`
          : `Discovery fallback: ${String(d.reason ?? "trying next candidate")}`,
        target: { mode: "discovery", taskId },
      };
    }
    case "task.stage": {
      const stage = String(d.stage ?? "");
      const name = String(d.agent_name ?? findAgentName(agents, String(d.agent_id ?? "")));
      if (stage === "plan") {
        return {
          tone: "blue",
          stepLabel: "1/4 Planning",
          message: `${name} is drafting the lesson outline and factorable equations...`,
          target: { mode: "tasks", taskId },
        };
      }
      if (stage === "write") {
        return {
          tone: "blue",
          stepLabel: "2/4 Writing",
          message: `${name} is writing the student explanation and practice solutions...`,
          target: { mode: "tasks", taskId },
        };
      }
      if (stage === "solve") {
        return {
          tone: "blue",
          stepLabel: "3/4 Solving",
          message: `${name} is solving the equations independently (Writer's answers hidden)...`,
          target: { mode: "tasks", taskId },
        };
      }
      return {
        tone: "blue",
        stepLabel: "4/4 Checking",
        message: "Verifier Tower is checking every root with safe SymPy math...",
        target: { mode: "tasks", taskId },
      };
    }
    case "task.retry":
      return {
        tone: "amber",
        stepLabel: "Retrying",
        message: `Rate limit on ${String(d.agent_id ?? "Gemini")} — backing off ${String(d.wait_s ?? "")}s (attempt ${String(d.attempt ?? "?")}).`,
        target: { mode: "tasks", taskId },
      };
    case "task.verified": {
      const ok = String(d.overall_outcome ?? "") === "pass";
      return {
        tone: ok ? "green" : "red",
        stepLabel: ok ? "4/4 Verified" : "CHECK FAILED",
        message: ok
          ? "SymPy checked all roots! Writer & Solver agreed — answer key VERIFIED."
          : `Verifier caught bad work (${String(d.overall_outcome)}): ${Array.isArray(d.reasons) ? String(d.reasons[0] ?? "") : ""}`.slice(
              0,
              125,
            ),
        target: { mode: "tasks", taskId },
      };
    }
    case "task.completed":
      return {
        tone: "green",
        stepLabel: "Complete",
        message: `Mission ${taskId ?? ""} completed! Signed receipts issued (${String(d.tokens_used ?? 0)} tokens).`,
        target: { mode: "tasks", taskId },
      };
    case "task.failed":
      return {
        tone: "red",
        stepLabel: "Task Caught",
        message: `Task ${taskId ?? ""} failed/blocked: ${String(d.reason ?? d.error ?? "check details").slice(0, 100)}`,
        target: { mode: "tasks", taskId },
      };
    case "task.cancelled":
      return {
        tone: "amber",
        stepLabel: "Stopped",
        message: `Task ${taskId ?? ""} was stopped by human control (no reputation penalty).`,
        target: { mode: "tasks", taskId },
      };
    case "reputation.updated": {
      const aid = typeof d.agent_id === "string" ? d.agent_id : "";
      const name = findAgentName(agents, aid);
      const da = Number(d.delta_alpha ?? 0);
      const db = Number(d.delta_beta ?? 0);
      const after = Number(d.mean_after ?? 0.5).toFixed(2);
      return {
        tone: db > 0 ? "red" : "green",
        stepLabel: db > 0 ? "Trust Drop" : "Trust Up",
        message:
          db > 0
            ? `${name} penalized (-β ${db.toFixed(1)}) — trust score dropped to ${after}.`
            : `${name} rewarded (+α ${da.toFixed(2)}) — trust score rose to ${after}.`,
        target: { mode: "trust", agentId: aid },
      };
    }
    case "security.rejected":
      return {
        tone: "red",
        stepLabel: "BLOCKED",
        message: shortSecurityReason(String(d.event_type ?? ""), String(d.reason ?? "")),
        target: { mode: "building", buildingId: "gate" },
      };
    case "agent.registered":
      return {
        tone: "green",
        stepLabel: "ID Verified",
        message: `${String(d.name ?? "New agent")} passed challenge, delegation & JWS card checks.`,
        target: { mode: "agents", agentId: String(d.agent_id ?? "") },
      };
    case "agent.paused":
    case "agent.revoked":
      return {
        tone: "amber",
        stepLabel: evt.event_type === "agent.revoked" ? "Revoked" : "Paused",
        message: `${findAgentName(agents, String(d.agent_id ?? ""))} was ${evt.event_type === "agent.revoked" ? "revoked" : "paused"} by admin.`,
        target: { mode: "agents", agentId: String(d.agent_id ?? "") },
      };
    case "review.accepted":
      return {
        tone: "amber",
        stepLabel: "Peer Review",
        message: `Verified peer review applied (damped weight +${Number(d.effective_weight ?? 0).toFixed(3)}).`,
        target: { mode: "trust", agentId: String(d.subject_id ?? "") },
      };
    default:
      return {
        tone: "blue",
        stepLabel: "Live",
        message: `${evt.event_type.replace(/\./g, " ")} recorded in audit log.`,
        target: { mode: "audit" },
      };
  }
}

export function buildInitialQuest(
  health: HealthInfo | null,
  tasks: TaskRecord[],
  decisions: DecisionLog[],
  audit: AuditVerifyResult | null,
  agents: AgentProfile[],
): QuestState {
  if (health?.emergency_stop) {
    return {
      tone: "red",
      stepLabel: "HALTED",
      message: "EMERGENCY STOP active — iron gates sealed. Click Resume All to reopen.",
      target: { mode: "audit" },
    };
  }
  const latestLesson = tasks.find((t) => t.kind === "lesson");
  if (latestLesson?.status === "running") {
    return {
      tone: "blue",
      stepLabel: "Running",
      message: `Live mission in progress: "${latestLesson.topic.slice(0, 72)}"`,
      target: { mode: "tasks", taskId: latestLesson.task_id },
    };
  }
  if (latestLesson?.status === "completed") {
    const p = findAgentName(agents, latestLesson.planner_id);
    const w = findAgentName(agents, latestLesson.writer_id);
    const s = findAgentName(agents, latestLesson.solver_id);
    return {
      tone: "green",
      stepLabel: "Verified",
      message: `${p} → ${w} → ${s} verified "${latestLesson.topic.slice(0, 44)}" (${latestLesson.tokens_used.toLocaleString()} tokens).`,
      target: { mode: "tasks", taskId: latestLesson.task_id },
    };
  }
  const latestTask = tasks[0];
  if (latestTask?.status === "failed") {
    return {
      tone: "amber",
      stepLabel: "Attention",
      message: `Latest task ${latestTask.task_id} failed: ${(latestTask.error_text ?? "see details").slice(0, 88)}`,
      target: { mode: "tasks", taskId: latestTask.task_id },
    };
  }
  if (decisions.length > 0) {
    const d = decisions[0];
    return {
      tone: "blue",
      stepLabel: "Discovery",
      message: `Last discovery selected ${findAgentName(agents, d.selected_agent_id)} (${d.mode}).`,
      target: { mode: "discovery" },
    };
  }
  return {
    tone: "blue",
    stepLabel: "Ready",
    message: `Town healthy${audit ? ` (${audit.count} audit records intact)` : ""}. Click "1. Run Task" to start a real mission!`,
    target: { mode: "agents" },
  };
}

export interface BuildingMeta {
  id: string;
  name: string;
  purpose: string;
  plainTip: string;
}

export const BUILDING_INFO: Record<string, BuildingMeta> = {
  hall: {
    id: "hall",
    name: "Town Hall (Registry & CA)",
    purpose:
      "Approves owners, issues Ed25519 challenge-response checks, validates delegations, and blocks homoglyph/clone names.",
    plainTip: "Every robot must show a valid signed ID badge here before joining Agent Town.",
  },
  plaza: {
    id: "plaza",
    name: "Discovery Plaza (Beta LCB)",
    purpose:
      "Automatically picks the best verified partner using Beta Lower Confidence Bound (μ − 1.28σ) plus bounded low-risk exploration.",
    plainTip: "No human manually picks who works on a task — the math chooses and logs why.",
  },
  planner: {
    id: "planner",
    name: "Planner Studio",
    purpose:
      "Home to lesson-planning agents (Google ADK + Gemini). Breaks a topic into objectives, outline, and factorable equations.",
    plainTip: "Plans the problems without revealing answers.",
  },
  writer: {
    id: "writer",
    name: "Writer Library",
    purpose:
      "Home to lesson-writing agents (Google ADK + Gemini). Produces student explanations, worked examples, and claimed roots.",
    plainTip: "Writes the worksheet before independent checking happens.",
  },
  solver: {
    id: "solver",
    name: "Solver Lab",
    purpose:
      "Home to math-solving agents (Google ADK + Gemini). Receives ONLY raw equations — Writer's answers are stripped completely.",
    plainTip: "Solves independently so two agents can't copy the same mistake.",
  },
  verifier: {
    id: "verifier",
    name: "Verifier Tower (AST + SymPy)",
    purpose:
      "Deterministic math verifier using an AST allowlist (never eval) + SymPy substitution, domain checks, and Writer-vs-Solver cross-check.",
    plainTip: "Bad math, empty output, and sneaky code injection all get caught here.",
  },
  gate: {
    id: "gate",
    name: "South Gate (Auth & Replay Guard)",
    purpose:
      "Checks Ed25519 request signatures, 300s timestamp freshness, and one-time replay nonces on every agent call.",
    plainTip: "Attackers trying forged keys or replayed requests bounce right off this gate.",
  },
  quarantine: {
    id: "quarantine",
    name: "Quarantine & Overflow Yard",
    purpose:
      "Keeps extra, Sybil, attack-test, revoked, paused, or low-trust agents neatly fenced away so core cottages stay readable.",
    plainTip: "Click to inspect every single agent stored in the database — nothing is hidden.",
  },
};
