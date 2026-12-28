"""Phase 5 Civilization & Town REST API routes (workspace-RBAC enforced)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from agentnet.api.dependencies import get_db, require_user, require_user_csrf
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.civilization.service import (
    assign_agent_to_building,
    get_civilization_detail,
    get_town_state,
    place_custom_building,
    update_civilization,
    update_member_civic_title,
    upgrade_building,
)
from agentnet.events.outbox import emit_outbox_event

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["civilization"])


class UpdateCivilizationRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    motto: str | None = Field(default=None, max_length=140)
    visibility: str | None = None
    banner_theme: str | None = None


class UpdateCivicTitleRequest(BaseModel):
    civic_title: str = Field(min_length=1, max_length=48)


class PlaceBuildingRequest(BaseModel):
    building_key: str = Field(min_length=2, max_length=40)
    label: str = Field(default="", max_length=60)
    tx: int = Field(ge=0, lt=48)
    ty: int = Field(ge=0, lt=36)
    foot_w: int = Field(default=3, ge=1, le=12)
    foot_h: int = Field(default=3, ge=1, le=12)
    capacity_agents: int = Field(default=2, ge=0, le=10)


class UpgradeBuildingRequest(BaseModel):
    cosmetic_skin: str | None = None


class AssignAgentRequest(BaseModel):
    building_key: str = Field(min_length=2, max_length=40)


@router.get("/civilization")
async def api_get_civilization(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_civilization_detail(conn, workspace_id)


@router.patch("/civilization")
async def api_update_civilization(
    workspace_id: str,
    body: UpdateCivilizationRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    res = update_civilization(
        conn,
        workspace_id=workspace_id,
        actor_user_id=user.user_id,
        name=body.name,
        description=body.description,
        motto=body.motto,
        visibility=body.visibility,
        banner_theme=body.banner_theme,
    )
    emit_outbox_event(
        conn,
        event_type="civilization.updated",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={"name": res["name"], "visibility": res["visibility"]},
        bus=request.app.state.bus,
    )
    return res


@router.patch("/civilization/members/{member_user_id}/title")
async def api_update_civic_title(
    workspace_id: str,
    member_user_id: str,
    body: UpdateCivicTitleRequest,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    return update_member_civic_title(
        conn,
        workspace_id=workspace_id,
        member_user_id=member_user_id,
        civic_title=body.civic_title,
        actor_user_id=user.user_id,
    )


@router.get("/town")
async def api_get_town(
    workspace_id: str,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "viewer")
    return get_town_state(conn, workspace_id)


@router.post("/town/buildings")
async def api_place_building(
    workspace_id: str,
    body: PlaceBuildingRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    town = place_custom_building(
        conn,
        workspace_id=workspace_id,
        owner_user_id=user.user_id,
        building_key=body.building_key,
        label=body.label,
        tx=body.tx,
        ty=body.ty,
        foot_w=body.foot_w,
        foot_h=body.foot_h,
        capacity_agents=body.capacity_agents,
    )
    emit_outbox_event(
        conn,
        event_type="building.placed",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={"building_key": body.building_key},
        bus=request.app.state.bus,
    )
    return town


@router.post("/town/buildings/{building_key}/upgrade")
async def api_upgrade_building(
    workspace_id: str,
    building_key: str,
    body: UpgradeBuildingRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "admin")
    res = upgrade_building(
        conn,
        workspace_id=workspace_id,
        building_key=building_key,
        actor_user_id=user.user_id,
        cosmetic_skin=body.cosmetic_skin,
        idempotency_key=idempotency_key,
    )
    if not res.get("idempotent_replay"):
        emit_outbox_event(
            conn,
            event_type="building.upgraded",
            actor_id=f"user:{user.user_id}",
            workspace_id=workspace_id,
            data={
                "building_key": building_key,
                "to_level": res["upgrade"]["to_level"],
            },
            bus=request.app.state.bus,
        )
    return res


@router.put("/town/assignments/{agent_id}")
async def api_assign_agent(
    workspace_id: str,
    agent_id: str,
    body: AssignAgentRequest,
    request: Request,
    conn: Any = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user_csrf),
) -> dict[str, Any]:
    require_workspace_role(conn, workspace_id, user.user_id, "operator")
    res = assign_agent_to_building(
        conn,
        workspace_id=workspace_id,
        agent_id=agent_id,
        building_key=body.building_key,
        actor_user_id=user.user_id,
    )
    emit_outbox_event(
        conn,
        event_type="building.assignment_changed",
        actor_id=f"user:{user.user_id}",
        workspace_id=workspace_id,
        data={"agent_id": agent_id, "building_key": body.building_key},
        bus=request.app.state.bus,
    )
    return res
