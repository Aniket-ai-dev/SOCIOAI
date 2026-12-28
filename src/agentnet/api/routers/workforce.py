"""Phase 6 Autonomous Agent Workforce API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, get_settings_dep, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.economy.ledger import assert_workspace_not_stopped
from agentnet.events.outbox import list_outbox_deliveries, process_outbox_deliveries
from agentnet.missions.workforce import (
    assign_agent_to_mission_stage,
    get_evidence_based_performance,
    get_mission_dependencies,
    list_workspace_workforce,
    match_agents_for_capabilities,
    recover_expired_leases,
    set_mission_dependencies,
    update_workforce_profile,
)

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["workforce"])


class UpdateWorkforceProfileRequest(BaseModel):
    availability: str | None = None
    max_concurrent_missions: int | None = Field(default=None, ge=1, le=20)
    capabilities: list[str] | None = None
    cost_profile: dict[str, Any] | None = None


class MatchCapabilitiesRequest(BaseModel):
    required_capabilities: list[str] = Field(min_length=1, max_length=20)


class AssignStageRequest(BaseModel):
    stage_name: str
    agent_id: str
    role: str = "worker"


class DependencyEdge(BaseModel):
    stage_name: str
    depends_on_stage: str


class SetDependenciesRequest(BaseModel):
    edges: list[DependencyEdge]


@router.get("/workforce/agents")
async def api_workforce_agents(
    workspace_id: str,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return list_workspace_workforce(conn, workspace_id, settings)


@router.patch("/workforce/agents/{agent_id}")
async def api_update_workforce_agent(
    workspace_id: str,
    agent_id: str,
    body: UpdateWorkforceProfileRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return update_workforce_profile(
        conn,
        workspace_id=workspace_id,
        agent_id=agent_id,
        actor_user_id=user.user_id,
        availability=body.availability,
        max_concurrent_missions=body.max_concurrent_missions,
        capabilities=body.capabilities,
        cost_profile=body.cost_profile,
    )


@router.post("/workforce/match")
async def api_match_workforce(
    workspace_id: str,
    body: MatchCapabilitiesRequest,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    return match_agents_for_capabilities(
        conn,
        workspace_id=workspace_id,
        required_capabilities=body.required_capabilities,
        settings=settings,
    )


@router.get("/workforce/performance")
async def api_workforce_performance(
    workspace_id: str,
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_evidence_based_performance(conn, workspace_id, settings)


@router.post("/workforce/recover")
async def api_workforce_recover(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return recover_expired_leases(conn, workspace_id=workspace_id)


@router.post("/missions/{mission_id}/assign")
async def api_assign_mission_stage(
    workspace_id: str,
    mission_id: str,
    body: AssignStageRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    assert_workspace_not_stopped(conn, workspace_id)
    return assign_agent_to_mission_stage(
        conn,
        workspace_id=workspace_id,
        mission_id=mission_id,
        stage_name=body.stage_name,
        agent_id=body.agent_id,
        role=body.role,
        actor_user_id=user.user_id,
    )


@router.get("/missions/{mission_id}/dependencies")
async def api_get_mission_deps(
    workspace_id: str,
    mission_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, str]]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_mission_dependencies(conn, workspace_id, mission_id)


@router.put("/missions/{mission_id}/dependencies")
async def api_set_mission_deps(
    workspace_id: str,
    mission_id: str,
    body: SetDependenciesRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> list[dict[str, str]]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    assert_workspace_not_stopped(conn, workspace_id)
    return set_mission_dependencies(
        conn,
        workspace_id=workspace_id,
        mission_id=mission_id,
        edges=[e.model_dump() for e in body.edges],
        actor_user_id=user.user_id,
    )


@router.get("/outbox/deliveries")
async def api_list_outbox_deliveries(
    workspace_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> list[dict[str, Any]]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return list_outbox_deliveries(conn, workspace_id=workspace_id, limit=limit)


@router.post("/outbox/deliveries/process")
async def api_process_outbox_deliveries(
    workspace_id: str,
    consumer_name: str = Query(default="default_audit_sink", min_length=2, max_length=60),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, int]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    if consumer_name.strip().startswith("__"):
        raise HTTPException(status_code=422, detail="Invalid consumer_name.")
    return process_outbox_deliveries(
        conn,
        consumer_name=consumer_name.strip(),
        workspace_id=workspace_id,
        handler=lambda _evt: None,
    )
