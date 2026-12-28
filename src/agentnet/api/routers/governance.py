"""Phase 7 Governance, Public Directory & Inter-Civilization Collaboration API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.events.outbox import emit_outbox_event
from agentnet.governance.service import (
    cast_vote,
    controlled_emergency_resume,
    create_policy,
    create_proposal,
    decide_collaboration,
    ensure_governance_settings,
    finalize_proposal,
    get_proposal_detail,
    get_workspace_security_summary,
    list_collaborations,
    list_decisions_history,
    list_policies,
    list_proposals,
    list_public_civilization_directory,
    propose_collaboration,
    update_governance_settings,
)

router = APIRouter(tags=["governance"])


class UpdateGovernanceSettingsRequest(BaseModel):
    quorum_count: int | None = None
    approval_threshold_pct: int | None = None
    allow_inter_civ: bool | None = None
    max_auto_spend_units: int | None = None
    require_owner_for_high_risk: bool | None = None
    emergency_recovery_checklist_required: bool | None = None


class CreatePolicyRequest(BaseModel):
    policy_key: str = Field(min_length=2, max_length=60)
    rules: dict[str, Any] = Field(default_factory=dict)


class CreateProposalRequest(BaseModel):
    proposal_type: str = Field(
        pattern=r"^(policy_change|settings_change|agent_conduct|dispute_escalation|collab_policy|recovery_plan)$"
    )
    title: str = Field(min_length=3, max_length=140)
    description: str = Field(min_length=3, max_length=1000)
    payload: dict[str, Any] = Field(default_factory=dict)


class CastVoteRequest(BaseModel):
    choice: str = Field(pattern=r"^(yes|no|abstain)$")
    rationale: str = Field(default="", max_length=300)


class FinalizeProposalRequest(BaseModel):
    reason: str = Field(default="", max_length=300)


class ProposeCollabRequest(BaseModel):
    target_workspace_id: str
    scope: dict[str, Any] = Field(default_factory=dict)


class DecideCollabRequest(BaseModel):
    decision: str = Field(pattern=r"^(accept|reject|revoke)$")


class RecoveryResumeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    checklist: dict[str, bool] = Field(default_factory=dict)


@router.get("/api/network/civilizations")
async def api_public_directory(conn: Any = Depends(get_db)) -> list[dict[str, Any]]:
    """Public privacy-filtered civilization directory (zero private workspace data exposed)."""
    return list_public_civilization_directory(conn)


@router.get("/api/workspaces/{workspace_id}/governance/settings")
async def api_get_gov_settings(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return ensure_governance_settings(conn, workspace_id)


@router.patch("/api/workspaces/{workspace_id}/governance/settings")
async def api_update_gov_settings(
    workspace_id: str,
    body: UpdateGovernanceSettingsRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "owner")
    return update_governance_settings(
        conn,
        workspace_id=workspace_id,
        actor_user_id=user.user_id,
        patch=body.model_dump(exclude_none=True),
    )


@router.get("/api/workspaces/{workspace_id}/governance/policies")
async def api_list_policies(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_policies(conn, workspace_id)


@router.post("/api/workspaces/{workspace_id}/governance/policies")
async def api_create_policy(
    workspace_id: str,
    body: CreatePolicyRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return create_policy(
        conn,
        workspace_id=workspace_id,
        actor_user_id=user.user_id,
        policy_key=body.policy_key,
        rules=body.rules,
    )


@router.get("/api/workspaces/{workspace_id}/governance/proposals")
async def api_list_proposals(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_proposals(conn, workspace_id)


@router.get("/api/workspaces/{workspace_id}/governance/proposals/{proposal_id}")
async def api_get_proposal(
    workspace_id: str,
    proposal_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_proposal_detail(conn, workspace_id, proposal_id)


@router.post("/api/workspaces/{workspace_id}/governance/proposals")
async def api_create_proposal(
    workspace_id: str,
    body: CreateProposalRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return create_proposal(
        conn,
        workspace_id=workspace_id,
        proposer_user_id=user.user_id,
        proposal_type=body.proposal_type,
        title=body.title,
        description=body.description,
        payload=body.payload,
    )


@router.post("/api/workspaces/{workspace_id}/governance/proposals/{proposal_id}/vote")
async def api_vote_proposal(
    workspace_id: str,
    proposal_id: str,
    body: CastVoteRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return cast_vote(
        conn,
        workspace_id=workspace_id,
        proposal_id=proposal_id,
        voter_user_id=user.user_id,
        choice=body.choice,
        rationale=body.rationale,
    )


@router.post("/api/workspaces/{workspace_id}/governance/proposals/{proposal_id}/finalize")
async def api_finalize_proposal(
    workspace_id: str,
    proposal_id: str,
    body: FinalizeProposalRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return finalize_proposal(
        conn,
        workspace_id=workspace_id,
        proposal_id=proposal_id,
        actor_user_id=user.user_id,
        reason=body.reason,
    )


@router.get("/api/workspaces/{workspace_id}/governance/decisions")
async def api_list_decisions(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_decisions_history(conn, workspace_id)


@router.get("/api/workspaces/{workspace_id}/governance/collaborations")
async def api_list_collaborations(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_collaborations(conn, workspace_id)


@router.post("/api/workspaces/{workspace_id}/governance/collaborations")
async def api_propose_collaboration(
    workspace_id: str,
    body: ProposeCollabRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return propose_collaboration(
        conn,
        initiator_workspace_id=workspace_id,
        target_workspace_id=body.target_workspace_id,
        actor_user_id=user.user_id,
        scope=body.scope,
    )


@router.post("/api/workspaces/{workspace_id}/governance/collaborations/{collab_id}/decide")
async def api_decide_collaboration(
    workspace_id: str,
    collab_id: str,
    body: DecideCollabRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return decide_collaboration(
        conn,
        workspace_id=workspace_id,
        collab_id=collab_id,
        actor_user_id=user.user_id,
        decision=body.decision,
    )


@router.get("/api/workspaces/{workspace_id}/governance/security-summary")
async def api_governance_security_summary(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_workspace_security_summary(conn, workspace_id)


@router.post("/api/workspaces/{workspace_id}/governance/recovery/resume")
async def api_governance_recovery_resume(
    workspace_id: str,
    body: RecoveryResumeRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "owner")
    res = controlled_emergency_resume(
        conn,
        workspace_id=workspace_id,
        actor_user_id=user.user_id,
        reason=body.reason,
        checklist=body.checklist,
    )
    emit_outbox_event(
        conn,
        event_type="control.resumed",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={"status": "active", "recovery_event_id": res["recovery_event_id"]},
        bus=request.app.state.bus,
    )
    return res
