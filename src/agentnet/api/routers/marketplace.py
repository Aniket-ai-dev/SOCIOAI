"""Phase 5 Controlled Internal Marketplace API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.economy.marketplace import (
    cancel_agreement,
    create_listing,
    decide_amendment,
    decide_offer,
    list_listings_for_workspace,
    list_workspace_marketplace_overview,
    open_dispute,
    propose_amendment,
    resolve_dispute,
    settle_agreement,
    submit_completion_proof,
    submit_offer,
)

router = APIRouter(prefix="/api/workspaces/{workspace_id}/marketplace", tags=["marketplace"])


class CreateListingRequest(BaseModel):
    agent_id: str
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=2, max_length=600)
    capability_tags: list[str] = Field(default_factory=list)
    resource_type: str = "compute_units"
    price_units: int = Field(ge=0, le=1_000_000_000)
    visibility: str = "workspace"


class SubmitOfferRequest(BaseModel):
    listing_id: str
    scope_summary: str = Field(min_length=2, max_length=500)
    offered_resource_type: str = "compute_units"
    offered_units: int = Field(ge=0, le=1_000_000_000)


class DecideOfferRequest(BaseModel):
    decision: str = Field(pattern=r"^(accept|reject)$")


class ProposeAmendmentRequest(BaseModel):
    summary: str = Field(min_length=2, max_length=300)
    changes: dict[str, Any] = Field(default_factory=dict)


class DecideAmendmentRequest(BaseModel):
    decision: str = Field(pattern=r"^(accepted|rejected)$")


class CompletionProofRequest(BaseModel):
    mission_id: str
    receipt_id: str


class CancelAgreementRequest(BaseModel):
    reason: str = Field(default="Cancelled by participant", max_length=240)


class OpenDisputeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    evidence: dict[str, Any] = Field(default_factory=dict)


class ResolveDisputeRequest(BaseModel):
    resolution: str = Field(pattern=r"^(upheld_provider|refund_requester|dismissed)$")
    resolution_note: str = Field(min_length=3, max_length=500)


@router.get("/overview")
async def api_marketplace_overview(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_marketplace_overview(conn, workspace_id)


@router.get("/listings")
async def api_list_marketplace_listings(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_listings_for_workspace(conn, workspace_id)


@router.post("/listings")
async def api_create_listing(
    workspace_id: str,
    body: CreateListingRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return create_listing(
        conn,
        workspace_id=workspace_id,
        user_id=user.user_id,
        agent_id=body.agent_id,
        title=body.title,
        description=body.description,
        capability_tags=body.capability_tags,
        resource_type=body.resource_type,
        price_units=body.price_units,
        visibility=body.visibility,
    )


@router.post("/offers")
async def api_submit_offer(
    workspace_id: str,
    body: SubmitOfferRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return submit_offer(
        conn,
        requester_workspace_id=workspace_id,
        requester_user_id=user.user_id,
        listing_id=body.listing_id,
        scope_summary=body.scope_summary,
        offered_resource_type=body.offered_resource_type,
        offered_units=body.offered_units,
        idempotency_key=idempotency_key,
    )


@router.post("/offers/{offer_id}/decide")
async def api_decide_offer(
    workspace_id: str,
    offer_id: str,
    body: DecideOfferRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return decide_offer(
        conn,
        provider_workspace_id=workspace_id,
        offer_id=offer_id,
        user_id=user.user_id,
        decision=body.decision,
    )


@router.post("/agreements/{agreement_id}/amendments")
async def api_propose_amendment(
    workspace_id: str,
    agreement_id: str,
    body: ProposeAmendmentRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return propose_amendment(
        conn,
        workspace_id=workspace_id,
        agreement_id=agreement_id,
        user_id=user.user_id,
        summary=body.summary,
        changes=body.changes,
    )


@router.post("/amendments/{amendment_id}/decide")
async def api_decide_amendment(
    workspace_id: str,
    amendment_id: str,
    body: DecideAmendmentRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return decide_amendment(
        conn,
        workspace_id=workspace_id,
        amendment_id=amendment_id,
        user_id=user.user_id,
        decision=body.decision,
    )


@router.post("/agreements/{agreement_id}/complete")
async def api_complete_agreement(
    workspace_id: str,
    agreement_id: str,
    body: CompletionProofRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return submit_completion_proof(
        conn,
        provider_workspace_id=workspace_id,
        agreement_id=agreement_id,
        user_id=user.user_id,
        mission_id=body.mission_id,
        receipt_id=body.receipt_id,
        server_pubkey_b64=str(request.app.state.server_pubkey_b64),
    )


@router.post("/agreements/{agreement_id}/settle")
async def api_settle_agreement(
    workspace_id: str,
    agreement_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return settle_agreement(
        conn,
        requester_workspace_id=workspace_id,
        agreement_id=agreement_id,
        user_id=user.user_id,
    )


@router.post("/agreements/{agreement_id}/cancel")
async def api_cancel_agreement(
    workspace_id: str,
    agreement_id: str,
    body: CancelAgreementRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return cancel_agreement(
        conn,
        workspace_id=workspace_id,
        agreement_id=agreement_id,
        user_id=user.user_id,
        reason=body.reason,
    )


@router.post("/agreements/{agreement_id}/dispute")
async def api_open_dispute(
    workspace_id: str,
    agreement_id: str,
    body: OpenDisputeRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return open_dispute(
        conn,
        workspace_id=workspace_id,
        agreement_id=agreement_id,
        user_id=user.user_id,
        reason=body.reason,
        evidence=body.evidence,
    )


@router.post("/disputes/{dispute_id}/resolve")
async def api_resolve_dispute(
    workspace_id: str,
    dispute_id: str,
    body: ResolveDisputeRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "owner")
    # Never grant unrestricted platform moderation automatically to a workspace owner!
    return resolve_dispute(
        conn,
        workspace_id=workspace_id,
        dispute_id=dispute_id,
        actor_user_id=user.user_id,
        resolution=body.resolution,
        resolution_note=body.resolution_note,
        is_platform_moderator=False,
    )
