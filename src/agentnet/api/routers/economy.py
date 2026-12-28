"""Phase 5 Double-Entry Resource Ledger & Contributions API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.economy.contributions import (
    list_workspace_contributions,
    record_contribution,
    reverse_contribution,
)
from agentnet.economy.ledger import (
    allocate_resources,
    list_workspace_accounts,
    list_workspace_ledger,
    reconcile_workspace_ledger,
    transfer_internal_resources,
)
from agentnet.events.outbox import emit_outbox_event

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["economy"])


class AllocateResourceRequest(BaseModel):
    resource_type: str
    amount_units: int = Field(gt=0, le=1_000_000_000)
    reason: str = Field(min_length=2, max_length=240)
    source_ref: str = Field(min_length=2, max_length=140)


class TransferResourceRequest(BaseModel):
    from_account_id: str
    to_account_id: str
    resource_type: str
    amount_units: int = Field(gt=0, le=1_000_000_000)
    reason: str = Field(min_length=2, max_length=240)
    source_ref: str = Field(default="internal_transfer", max_length=140)


class RecordContributionRequest(BaseModel):
    actor_type: str = Field(pattern=r"^(human|agent)$")
    actor_id: str = Field(min_length=1, max_length=80)
    category: str
    units: int = Field(gt=0, le=100_000)
    evidence_ref: str = Field(min_length=1, max_length=140)
    note: str = Field(default="", max_length=240)
    # Note: verified_flag is deliberately NOT accepted from client bodies!


class ReverseContributionRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=240)


@router.get("/resources")
async def api_list_resources(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_accounts(conn, workspace_id)


@router.get("/resources/ledger")
async def api_list_ledger(
    workspace_id: str,
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_ledger(conn, workspace_id, limit=limit, resource_type=resource_type)


@router.post("/resources/allocate")
async def api_allocate_resources(
    workspace_id: str,
    body: AllocateResourceRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "owner")
    res = allocate_resources(
        conn,
        workspace_id=workspace_id,
        resource_type=body.resource_type,
        amount_units=body.amount_units,
        reason=body.reason,
        source_ref=body.source_ref,
        actor_id=f"user:{user.user_id}",
        idempotency_key=idempotency_key,
    )
    if not res.get("idempotent_replay"):
        emit_outbox_event(
            conn,
            event_type="resource.allocated",
            actor_id=f"user:{user.user_id}",
            workspace_id=workspace_id,
            data={"tx_id": res["tx_id"], "resource_type": body.resource_type},
            bus=request.app.state.bus,
        )
    return res


@router.post("/resources/transfer")
async def api_transfer_resources(
    workspace_id: str,
    body: TransferResourceRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    res = transfer_internal_resources(
        conn,
        workspace_id=workspace_id,
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        resource_type=body.resource_type,
        amount_units=body.amount_units,
        reason=body.reason,
        source_ref=body.source_ref,
        actor_id=f"user:{user.user_id}",
        idempotency_key=idempotency_key,
    )
    if not res.get("idempotent_replay"):
        emit_outbox_event(
            conn,
            event_type="resource.transferred",
            actor_id=f"user:{user.user_id}",
            workspace_id=workspace_id,
            data={"tx_id": res["tx_id"], "resource_type": body.resource_type},
            bus=request.app.state.bus,
        )
    return res


@router.get("/resources/reconcile")
async def api_reconcile_resources(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return reconcile_workspace_ledger(conn, workspace_id)


@router.get("/contributions")
async def api_list_contributions(
    workspace_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_contributions(conn, workspace_id, limit=limit)


@router.post("/contributions")
async def api_record_contribution(
    workspace_id: str,
    body: RecordContributionRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return record_contribution(
        conn,
        workspace_id=workspace_id,
        actor_type=body.actor_type,
        actor_id=body.actor_id,
        category=body.category,
        units=body.units,
        evidence_ref=body.evidence_ref,
        note=body.note,
    )


@router.post("/contributions/{contrib_id}/reverse")
async def api_reverse_contribution(
    workspace_id: str,
    contrib_id: str,
    body: ReverseContributionRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return reverse_contribution(
        conn,
        workspace_id=workspace_id,
        contrib_id=contrib_id,
        actor_user_id=user.user_id,
        reason=body.reason,
    )
