"""Workspace-scoped Mission API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from agentnet.api.dependencies import (
    get_db,
    get_settings_dep,
    require_user,
    require_user_csrf,
)
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.missions.models import (
    ApproveMissionRequest,
    CancelMissionRequest,
    CreateMissionRequest,
)
from agentnet.missions.orchestrator import cancel_mission, execute_mission
from agentnet.missions.service import (
    _transition,
    create_mission,
    decide_mission_approval,
    get_mission,
    get_mission_timeline,
    list_mission_artifacts,
    list_mission_stages,
    list_missions,
    plan_mission,
)
from agentnet.ratelimit import enforce_task_rate_limits

router = APIRouter(prefix="/api/workspaces/{workspace_id}/missions", tags=["missions"])


@router.post("")
async def api_create_mission(
    workspace_id: str,
    body: CreateMissionRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return create_mission(
        conn,
        workspace_id=workspace_id,
        user_id=user.user_id,
        title=body.title,
        description=body.description,
        task_type=body.task_type,
        risk_level=body.risk_level,
        execution_mode=body.execution_mode,
        idempotency_key=idempotency_key.strip()[:100] if idempotency_key else None,
        bus=request.app.state.bus,
    )


@router.get("")
async def api_list_missions(
    workspace_id: str,
    limit: int = Query(default=40, ge=1, le=200),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_missions(conn, workspace_id, limit=limit)


@router.get("/{mission_id}")
async def api_get_mission(
    workspace_id: str,
    mission_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_mission(conn, mission_id, workspace_id)


@router.post("/{mission_id}/plan")
async def api_plan_mission(
    workspace_id: str,
    mission_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return plan_mission(
        conn,
        mission_id=mission_id,
        workspace_id=workspace_id,
        user_id=user.user_id,
        bus=request.app.state.bus,
    )


@router.post("/{mission_id}/approve")
async def api_approve_mission(
    workspace_id: str,
    mission_id: str,
    body: ApproveMissionRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return decide_mission_approval(
        conn,
        mission_id=mission_id,
        workspace_id=workspace_id,
        user_id=user.user_id,
        decision=body.decision,
        note=body.note,
        bus=request.app.state.bus,
    )


@router.post("/{mission_id}/launch")
async def api_launch_mission(
    workspace_id: str,
    mission_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["task_type"] == "education":
        if not (settings.gemini_api_key and settings.gemini_model):
            raise HTTPException(
                status_code=503,
                detail="GEMINI_API_KEY and GEMINI_MODEL must be configured to run live AI lessons.",
            )
        enforce_task_rate_limits(conn, settings, request, authorization)

    if settings.mission_queue_backend == "db_worker" and not settings.is_serverless:
        return mission
    return await execute_mission(
        conn,
        engine=request.app.state.engine,
        invoker=request.app.state.a2a_invoker,
        mission_id=mission_id,
        workspace_id=workspace_id,
        actor_id=f"user:{user.user_id}",
        bus=request.app.state.bus,
    )


@router.post("/{mission_id}/cancel")
async def api_cancel_mission(
    workspace_id: str,
    mission_id: str,
    body: CancelMissionRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return cancel_mission(
        conn,
        engine=request.app.state.engine,
        mission_id=mission_id,
        workspace_id=workspace_id,
        actor_id=f"user:{user.user_id}",
        reason=body.reason,
        bus=request.app.state.bus,
    )


@router.post("/{mission_id}/retry")
async def api_retry_mission(
    workspace_id: str,
    mission_id: str,
    request: Request,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["status"] != "failed":
        raise HTTPException(
            status_code=409,
            detail=f"Only failed missions can be retried (current={mission['status']!r}).",
        )
    _transition(conn, mission_id, "queued", error_text=None)
    if settings.mission_queue_backend == "db_worker" and not settings.is_serverless:
        return get_mission(conn, mission_id, workspace_id)
    return await execute_mission(
        conn,
        engine=request.app.state.engine,
        invoker=request.app.state.a2a_invoker,
        mission_id=mission_id,
        workspace_id=workspace_id,
        actor_id=f"user:{user.user_id}",
        bus=request.app.state.bus,
    )


@router.get("/{mission_id}/stages")
async def api_mission_stages(
    workspace_id: str,
    mission_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_mission_stages(conn, mission_id, workspace_id)


@router.get("/{mission_id}/artifacts")
async def api_mission_artifacts(
    workspace_id: str,
    mission_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_mission_artifacts(conn, mission_id, workspace_id)


@router.get("/{mission_id}/timeline")
async def api_mission_timeline(
    workspace_id: str,
    mission_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_mission_timeline(conn, mission_id, workspace_id)
