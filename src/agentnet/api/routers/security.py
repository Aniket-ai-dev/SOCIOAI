"""Isolated Security Lab API routes (never mutate live/production DB)."""

from __future__ import annotations

import asyncio
import json
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel

from agentnet.api.dependencies import (
    get_db,
    get_optional_user,
    get_settings_dep,
    require_admin_or_workspace_operator,
)
from agentnet.audit import append_event
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings
from agentnet.db import utc_now_iso
from agentnet.security.isolation import run_isolated_simulation

router = APIRouter(prefix="/api/security", tags=["security"])

_SIM_LOCK = asyncio.Lock()


class LabRunRequest(BaseModel):
    scenario: Literal["impersonation", "fake_reviews", "bad_work"]
    workspace_id: str | None = None


@router.post("/lab/run")
async def api_run_isolated_lab(
    body: LabRunRequest,
    request: Request,
    authorization: str | None = Header(default=None),
    conn: Any = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    actor = require_admin_or_workspace_operator(
        request,
        conn,
        settings,
        authorization=authorization,
        workspace_id=body.workspace_id,
        min_role="admin",
    )
    if _SIM_LOCK.locked():
        raise HTTPException(
            status_code=409,
            detail="Another isolated simulation is currently running. Please wait.",
        )
    async with _SIM_LOCK:
        report = await run_isolated_simulation(body.scenario)

    run_id = f"sim_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO security_lab_runs (
            run_id, workspace_id, requested_by, scenario, environment_label,
            overall_verdict, results_json, raw_report, created_at
        ) VALUES (?, ?, ?, ?, 'ISOLATED_SANDBOX', ?, ?, ?, ?)
        """,
        (
            run_id,
            body.workspace_id,
            actor,
            body.scenario,
            report["overall_verdict"],
            report["results_json"],
            report["output"],
            ts,
        ),
    )
    audit_payload: dict[str, Any] = {
        "run_id": run_id,
        "scenario": body.scenario,
        "environment": "ISOLATED_SANDBOX",
        "overall_verdict": report["overall_verdict"],
    }
    if body.workspace_id is not None:
        audit_payload["workspace_id"] = body.workspace_id
    append_event(
        conn,
        "security.simulation_completed",
        actor,
        audit_payload,
        created_at=ts,
    )
    conn.commit()
    return {
        "run_id": run_id,
        "scenario": body.scenario,
        "environment_label": "ISOLATED_SANDBOX",
        "overall_verdict": report["overall_verdict"],
        "results": report["results"],
        "output": report["output"],
        "created_at": ts,
    }


@router.get("/lab/results")
async def api_list_lab_results(
    workspace_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> list[dict[str, Any]]:
    if workspace_id:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        require_workspace_role(conn, workspace_id, user.user_id, "viewer")
        rows = conn.execute(
            """
            SELECT * FROM security_lab_runs
            WHERE workspace_id = ?
            ORDER BY created_at DESC LIMIT ?
            """,
            (workspace_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM security_lab_runs
            WHERE workspace_id IS NULL
            ORDER BY created_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            "run_id": str(r["run_id"]),
            "workspace_id": r["workspace_id"],
            "requested_by": str(r["requested_by"]),
            "scenario": str(r["scenario"]),
            "environment_label": str(r["environment_label"]),
            "overall_verdict": str(r["overall_verdict"]),
            "results": json.loads(r["results_json"]),
            "raw_report": str(r["raw_report"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]
