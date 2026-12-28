"""World snapshot and landmark metadata routes (5 starter isometric buildings in slice 1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from agentnet.api.dependencies import get_db, get_optional_user, get_settings_dep
from agentnet.audit import verify_chain
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.discovery import is_emergency_stopped
from agentnet.events.outbox import latest_outbox_seq
from agentnet.missions.service import list_missions
from agentnet.registry import get_agent_profile, list_agent_profiles

router = APIRouter(prefix="/api/world", tags=["world"])

STARTER_BUILDINGS: tuple[dict[str, Any], ...] = (
    {
        "id": "town_hall",
        "label": "Town Hall",
        "subtitle": "Identity & Workspace",
        "interaction": "OPEN_TOWN_HALL",
        "tx": 22,
        "ty": 10,
        "foot_w": 5,
        "foot_h": 4,
        "enabled": True,
    },
    {
        "id": "discovery_plaza",
        "label": "Discovery Plaza",
        "subtitle": "Beta LCB Selection",
        "interaction": "OPEN_DISCOVERY",
        "tx": 22,
        "ty": 18,
        "foot_w": 5,
        "foot_h": 5,
        "enabled": True,
    },
    {
        "id": "workshop",
        "label": "Workshop",
        "subtitle": "Mission Board & ADK Team",
        "interaction": "OPEN_MISSION_COMPOSER",
        "tx": 13,
        "ty": 18,
        "foot_w": 5,
        "foot_h": 4,
        "enabled": True,
    },
    {
        "id": "verification_tower",
        "label": "Verification Tower",
        "subtitle": "SymPy & Receipts",
        "interaction": "OPEN_VERIFICATION",
        "tx": 31,
        "ty": 18,
        "foot_w": 4,
        "foot_h": 4,
        "enabled": True,
    },
    {
        "id": "security_gate",
        "label": "Security Gate",
        "subtitle": "Auth & Isolated Lab",
        "interaction": "OPEN_SECURITY",
        "tx": 22,
        "ty": 27,
        "foot_w": 4,
        "foot_h": 3,
        "enabled": True,
    },
)


@router.get("/buildings")
async def get_world_buildings(conn: Any = Depends(get_db)) -> list[dict[str, Any]]:
    stopped = is_emergency_stopped(conn)
    audit = verify_chain(conn)
    out: list[dict[str, Any]] = []
    for b in STARTER_BUILDINGS:
        status = "BLOCKED" if stopped else "OK"
        if b["id"] == "town_hall" and not audit.ok:
            status = "BLOCKED"
        out.append({**b, "status": status})
    return out


@router.get("/state")
async def get_world_state_snapshot(
    workspace_id: str | None = Query(default=None),
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> dict[str, Any]:
    """Authoritative world snapshot for instant recovery after browser refresh."""
    workspace: dict[str, Any] | None = None
    missions: list[dict[str, Any]] = []
    agents: list[dict[str, Any]]
    if workspace_id:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        role = require_workspace_role(conn, workspace_id, user.user_id, "viewer")
        ws_row = conn.execute(
            "SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,)
        ).fetchone()
        if ws_row:
            workspace = {
                "workspace_id": str(ws_row["workspace_id"]),
                "name": str(ws_row["name"]),
                "slug": str(ws_row["slug"]),
                "theme_id": str(ws_row["theme_id"]),
                "status": str(ws_row["status"]),
                "emergency_stop": bool(ws_row["emergency_stop"]),
                "role": role,
            }
            missions = list_missions(conn, workspace_id, limit=25)
        grant_rows = conn.execute(
            "SELECT agent_id, access_level FROM workspace_agent_access "
            "WHERE workspace_id = ? ORDER BY agent_id ASC",
            (workspace_id,),
        ).fetchall()
        agents = []
        for gr in grant_rows:
            prof = get_agent_profile(conn, str(gr["agent_id"]), settings)
            prof["workspace_access_level"] = str(gr["access_level"])
            agents.append(prof)
    else:
        agents = list_agent_profiles(conn, settings)

    audit = verify_chain(conn)
    return {
        "workspace": workspace,
        "global_emergency_stop": is_emergency_stopped(conn),
        "audit_ok": audit.ok,
        "audit_count": audit.count,
        "agents": agents,
        "missions": missions,
        "buildings": [
            {**b, "status": "BLOCKED" if is_emergency_stopped(conn) else "OK"}
            for b in STARTER_BUILDINGS
        ],
        "latest_outbox_seq": latest_outbox_seq(conn),
    }
