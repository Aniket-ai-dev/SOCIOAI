"""Workspace-authorized Trust Observatory API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from agentnet.api.dependencies import get_db, get_settings_dep, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.trust.observatory import (
    compare_workspace_agents,
    get_agent_trust_detail,
    get_receipt_detail,
    get_trust_overview,
    get_workspace_audit_report,
    get_workspace_mission_evidence,
    list_failed_verifications,
    list_workspace_missions_trust,
    list_workspace_receipts,
    verify_receipt_record,
)

router = APIRouter(prefix="/api/workspaces/{workspace_id}/trust", tags=["trust"])


@router.get("/overview")
async def api_trust_overview(
    workspace_id: str,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_trust_overview(conn, workspace_id, settings)


@router.get("/agents/{agent_id}")
async def api_trust_agent_detail(
    workspace_id: str,
    agent_id: str,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_agent_trust_detail(conn, workspace_id, agent_id, settings)


@router.get("/compare")
async def api_trust_compare(
    workspace_id: str,
    agent_ids: str | None = Query(default=None),
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    parsed = [s.strip() for s in agent_ids.split(",") if s.strip()] if agent_ids else None
    return compare_workspace_agents(conn, workspace_id, parsed, settings)


@router.get("/receipts")
async def api_trust_receipts(
    workspace_id: str,
    agent_id: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_receipts(
        conn, workspace_id, agent_id=agent_id, outcome=outcome, limit=limit
    )


@router.get("/receipts/{receipt_id}")
async def api_trust_receipt_detail(
    workspace_id: str,
    receipt_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_receipt_detail(conn, workspace_id, receipt_id)


@router.post("/receipts/{receipt_id}/verify")
async def api_trust_verify_receipt(
    workspace_id: str,
    receipt_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return verify_receipt_record(
        conn, workspace_id, receipt_id, str(request.app.state.server_pubkey_b64)
    )


@router.get("/missions")
async def api_trust_missions(
    workspace_id: str,
    limit: int = Query(default=40, ge=1, le=100),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_missions_trust(conn, workspace_id, limit=limit)


@router.get("/missions/{mission_id}/evidence")
async def api_trust_mission_evidence(
    workspace_id: str,
    mission_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_workspace_mission_evidence(
        conn, workspace_id, mission_id, str(request.app.state.server_pubkey_b64)
    )


@router.get("/failures")
async def api_trust_failures(
    workspace_id: str,
    limit: int = Query(default=40, ge=1, le=100),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_failed_verifications(conn, workspace_id, limit=limit)


@router.get("/audit")
async def api_trust_audit(
    workspace_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_workspace_audit_report(conn, workspace_id, limit=limit)
