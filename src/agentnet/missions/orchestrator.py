"""MissionExecutor coordinating TaskAdapters, cancellation, stages, artifacts, & outbox."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import timedelta
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.db import utc_now, utc_now_iso
from agentnet.discovery import is_emergency_stopped
from agentnet.economy.contributions import record_contribution
from agentnet.events.outbox import emit_outbox_event
from agentnet.missions.adapters.education import EducationTaskAdapter
from agentnet.missions.adapters.limited import HonestLimitedAdapter
from agentnet.missions.adapters.mathematics import MathematicsTaskAdapter
from agentnet.missions.service import (
    _transition,
    get_mission,
    record_mission_artifact,
)
from agentnet.missions.workforce import validate_stage_dag
from agentnet.tasks import AgentInvoker, TaskEngine


def _build_adapters(engine: TaskEngine, invoker: AgentInvoker | None) -> dict[str, Any]:
    return {
        "education": EducationTaskAdapter(engine, invoker),
        "mathematics": MathematicsTaskAdapter(),
        "writing": HonestLimitedAdapter("writing", "human_review"),
        "research": HonestLimitedAdapter("research", "citation_unverified"),
        "coding": HonestLimitedAdapter("coding", "sandbox_unavailable"),
        "data_analysis": HonestLimitedAdapter("data_analysis", "structural_only"),
        "general": HonestLimitedAdapter("general", "unable_to_verify"),
    }


def _check_execution_allowed(conn: Any, workspace_id: str) -> None:
    if is_emergency_stopped(conn):
        raise HTTPException(
            status_code=423,
            detail="Global emergency stop is active. Resume network before launching missions.",
        )
    ws = conn.execute(
        "SELECT status, emergency_stop FROM workspaces WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if not ws:
        raise HTTPException(status_code=404, detail=f"Workspace {workspace_id!r} not found.")
    if str(ws["status"]) == "paused" or bool(ws["emergency_stop"]):
        raise HTTPException(
            status_code=423,
            detail="Workspace is paused or under emergency stop. Resume workspace first.",
        )


def _update_stage(
    conn: Any,
    mission_id: str,
    stage_name: str,
    status: str,
    *,
    agent_id: str | None = None,
    output_summary: str | None = None,
    evidence: dict[str, Any] | None = None,
) -> None:
    ts = utc_now_iso()
    if status == "running":
        conn.execute(
            """
            UPDATE mission_stages
            SET stage_status = ?, agent_id = COALESCE(?, agent_id), started_at = ?
            WHERE mission_id = ? AND stage_name = ?
            """,
            (status, agent_id, ts, mission_id, stage_name),
        )
    else:
        conn.execute(
            """
            UPDATE mission_stages
            SET stage_status = ?, agent_id = COALESCE(?, agent_id),
                output_summary = COALESCE(?, output_summary),
                evidence_json = ?, finished_at = ?
            WHERE mission_id = ? AND stage_name = ?
            """,
            (
                status,
                agent_id,
                output_summary,
                json.dumps(evidence or {}, separators=(",", ":")),
                ts,
                mission_id,
                stage_name,
            ),
        )
    conn.commit()


def claim_queued_mission(
    conn: Any,
    mission_id: str,
    workspace_id: str,
    *,
    claimed_by: str = "inline",
    lease_seconds: int = 180,
) -> bool:
    """Atomically claim a queued mission with lease expiration (prevents double execution)."""
    now = utc_now()
    ts = utc_now_iso(now)
    lease_exp = utc_now_iso(now + timedelta(seconds=lease_seconds))
    cur = conn.execute(
        """
        UPDATE missions
        SET status = 'running', started_at = ?, error_text = NULL,
            claimed_by = ?, lease_expires_at = ?, updated_at = ?
        WHERE mission_id = ? AND workspace_id = ? AND status = 'queued'
        """,
        (ts, claimed_by, lease_exp, ts, mission_id, workspace_id),
    )
    conn.commit()
    return int(cur.rowcount or 0) == 1


def _validate_mission_dag_if_present(conn: Any, mission_id: str) -> list[str]:
    stage_rows = conn.execute(
        "SELECT stage_name FROM mission_stages WHERE mission_id = ? ORDER BY stage_order ASC",
        (mission_id,),
    ).fetchall()
    dep_rows = conn.execute(
        "SELECT stage_name, depends_on_stage FROM mission_stage_dependencies WHERE mission_id = ?",
        (mission_id,),
    ).fetchall()
    if not stage_rows or not dep_rows:
        return [str(r["stage_name"]) for r in stage_rows]
    return validate_stage_dag(
        [str(r["stage_name"]) for r in stage_rows],
        [(str(r["stage_name"]), str(r["depends_on_stage"])) for r in dep_rows],
    )


def _release_assignments(conn: Any, mission_id: str, final_status: str) -> None:
    st = "completed" if final_status == "completed" else "released"
    conn.execute(
        """
        UPDATE mission_assignments
        SET status = ?, released_at = ?
        WHERE mission_id = ? AND status IN ('assigned', 'running')
        """,
        (st, utc_now_iso(), mission_id),
    )


async def execute_mission(
    conn: Any,
    *,
    engine: TaskEngine,
    invoker: AgentInvoker | None,
    mission_id: str,
    workspace_id: str,
    actor_id: str,
    bus: Any | None = None,
    already_claimed: bool = False,
    provider_mode: str = "standard",
    timeout_seconds: int = 120,
) -> dict[str, Any]:
    """Run one approved/queued mission inline (serverless-safe) or from standalone worker."""
    _check_execution_allowed(conn, workspace_id)
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["status"] in ("completed", "partially_verified", "unable_to_verify", "cancelled"):
        return mission
    # Validate stage dependency DAG before claiming execution.
    dag_order = _validate_mission_dag_if_present(conn, mission_id)
    if not already_claimed:
        if mission["status"] == "running":
            return mission
        if mission["status"] != "queued":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Mission must be approved/queued before launch "
                    f"(current={mission['status']!r})."
                ),
            )
        if not claim_queued_mission(conn, mission_id, workspace_id, claimed_by=actor_id):
            return get_mission(conn, mission_id, workspace_id)
    conn.execute(
        "UPDATE missions SET provider_mode = ? WHERE mission_id = ?",
        (provider_mode, mission_id),
    )
    conn.execute(
        "UPDATE mission_assignments SET status = 'running' "
        "WHERE mission_id = ? AND status = 'assigned'",
        (mission_id,),
    )
    conn.commit()
    mission = get_mission(conn, mission_id, workspace_id)
    emit_outbox_event(
        conn,
        event_type="mission.stage.started",
        actor_id=actor_id,
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={
            "stage": "execute",
            "task_type": mission["task_type"],
            "provider_mode": provider_mode,
            "dag_order": dag_order,
        },
        bus=bus,
    )

    adapters = _build_adapters(engine, invoker)
    adapter = adapters.get(mission["task_type"], adapters["general"])

    try:
        exec_output = await asyncio.wait_for(
            adapter.execute(mission, []), timeout=max(1, int(timeout_seconds))
        )
        # Link underlying AgentNet task if education adapter ran real ADK/A2A pipeline.
        underlying_task = exec_output.get("task") if isinstance(exec_output, dict) else None
        if isinstance(underlying_task, dict) and underlying_task.get("task_id"):
            conn.execute(
                """
                INSERT OR IGNORE INTO mission_task_links
                    (mission_id, task_id, stage_role, created_at)
                VALUES (?, ?, 'lesson_pipeline', ?)
                """,
                (mission_id, str(underlying_task["task_id"]), utc_now_iso()),
            )
            conn.commit()
            for stage_name, agent_key in (
                ("plan", "planner_id"),
                ("write", "writer_id"),
                ("solve", "solver_id"),
            ):
                aid = underlying_task.get(agent_key)
                st_ok = underlying_task.get("status") == "completed"
                _update_stage(
                    conn,
                    mission_id,
                    stage_name,
                    "completed"
                    if st_ok
                    else (
                        "cancelled" if underlying_task.get("status") == "cancelled" else "failed"
                    ),
                    agent_id=str(aid) if aid else None,
                    output_summary=(
                        f"Linked task {underlying_task['task_id']} "
                        f"({underlying_task.get('status')})"
                    ),
                    evidence={"task_id": underlying_task["task_id"]},
                )

        # Check cancellation before verification — never overwrite cancelled/cancel_requested.
        fresh = get_mission(conn, mission_id, workspace_id)
        if fresh["status"] == "cancelled":
            return fresh
        if fresh["status"] == "cancel_requested":
            return _transition(conn, mission_id, "cancelled", finished_at=utc_now_iso())
        if isinstance(underlying_task, dict) and underlying_task.get("status") == "cancelled":
            _transition(conn, mission_id, "cancel_requested", error_text="Linked task cancelled")
            return _transition(conn, mission_id, "cancelled", finished_at=utc_now_iso())

        _transition(conn, mission_id, "verifying")
        verification = await adapter.verify(mission, [exec_output])
        summary = await adapter.summarize(mission, verification)

        ver_status = str(verification["status"])
        if ver_status == "cancelled":
            _transition(conn, mission_id, "cancel_requested", error_text="Cancelled during verify")
            return _transition(conn, mission_id, "cancelled", finished_at=utc_now_iso())

        final_map = {
            "passed": "completed",
            "partially_verified": "partially_verified",
            "failed": "failed",
            "human_review_required": "human_review_required",
            "unable_to_verify": "unable_to_verify",
        }
        final_status = final_map.get(ver_status, "unable_to_verify")

        if mission["task_type"] == "education":
            _update_stage(
                conn,
                mission_id,
                "verify",
                "completed" if final_status == "completed" else "failed",
                output_summary=summary["summary"],
                evidence={"verification_status": ver_status},
            )
        elif mission["task_type"] == "mathematics":
            for st_name in ("parse_equation", "solve", "verify"):
                _update_stage(
                    conn,
                    mission_id,
                    st_name,
                    "completed"
                    if final_status == "completed"
                    else ("unable_to_verify" if final_status == "unable_to_verify" else "failed"),
                    output_summary=summary["summary"],
                    evidence={"verification_status": ver_status},
                )
        else:
            _update_stage(
                conn,
                mission_id,
                "policy_check",
                "human_review_required"
                if final_status == "human_review_required"
                else "unable_to_verify",
                output_summary=summary["summary"],
                evidence={"verification_status": ver_status},
            )

        bundle = {
            "output": exec_output,
            "verification": verification,
            "summary": summary,
            "provider_mode": provider_mode,
        }
        artifact = record_mission_artifact(
            conn,
            mission_id=mission_id,
            workspace_id=workspace_id,
            artifact_type=f"{mission['task_type']}_result",
            title=f"{mission['title']} ({final_status})",
            content=bundle,
            metadata={
                "verification_status": ver_status,
                "task_type": mission["task_type"],
                "provider_mode": provider_mode,
            },
        )
        _release_assignments(conn, mission_id, final_status)
        updated = _transition(
            conn,
            mission_id,
            final_status,
            result_json=json.dumps({**bundle, "artifact_id": artifact["artifact_id"]}, default=str),
            error_text=None
            if final_status == "completed"
            else "; ".join(verification.get("reasons") or []),
            finished_at=utc_now_iso(),
            claimed_by=None,
            lease_expires_at=None,
        )
        # Record strictly non-reputation contribution on verified mission completion.
        if final_status == "completed":
            with contextlib.suppress(HTTPException):
                record_contribution(
                    conn,
                    workspace_id=workspace_id,
                    actor_type="human",
                    actor_id=str(mission["created_by"]),
                    category="mission_completed",
                    units=15,
                    evidence_ref=mission_id,
                    note=f"Verified mission: {mission['title'][:80]}",
                    commit=False,
                )
        append_event(
            conn,
            f"mission.{final_status}",
            actor_id,
            {
                "mission_id": mission_id,
                "workspace_id": workspace_id,
                "verification_status": ver_status,
                "provider_mode": provider_mode,
            },
        )
        conn.commit()
        emit_outbox_event(
            conn,
            event_type="verification.completed",
            actor_id="verifier",
            workspace_id=workspace_id,
            mission_id=mission_id,
            data={
                "verification_status": ver_status,
                "limitations": verification.get("limitations", []),
            },
            bus=bus,
        )
        emit_outbox_event(
            conn,
            event_type=f"mission.{final_status}",
            actor_id=actor_id,
            workspace_id=workspace_id,
            mission_id=mission_id,
            data={
                "status": final_status,
                "summary": summary["summary"],
                "artifact_id": artifact["artifact_id"],
            },
            bus=bus,
        )
        return updated
    except Exception as exc:
        fresh = get_mission(conn, mission_id, workspace_id)
        if fresh["status"] == "cancelled":
            return fresh
        if fresh["status"] == "cancel_requested":
            return _transition(conn, mission_id, "cancelled", finished_at=utc_now_iso())
        err = f"{type(exc).__name__}: {exc}"
        _release_assignments(conn, mission_id, "failed")
        updated = _transition(
            conn,
            mission_id,
            "failed",
            error_text=err,
            finished_at=utc_now_iso(),
            claimed_by=None,
            lease_expires_at=None,
        )
        emit_outbox_event(
            conn,
            event_type="mission.failed",
            actor_id=actor_id,
            workspace_id=workspace_id,
            mission_id=mission_id,
            data={"error": err},
            bus=bus,
        )
        return updated


def cancel_mission(
    conn: Any,
    *,
    engine: TaskEngine,
    mission_id: str,
    workspace_id: str,
    actor_id: str,
    reason: str = "Cancelled by user",
    bus: Any | None = None,
) -> dict[str, Any]:
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["status"] in ("completed", "partially_verified", "cancelled", "unable_to_verify"):
        return mission
    prior_status = mission["status"]
    if prior_status != "cancel_requested":
        _transition(conn, mission_id, "cancel_requested", error_text=reason)
    emit_outbox_event(
        conn,
        event_type="mission.cancel_requested",
        actor_id=actor_id,
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={"reason": reason},
        bus=bus,
    )
    linked = conn.execute(
        "SELECT task_id FROM mission_task_links WHERE mission_id = ?",
        (mission_id,),
    ).fetchall()
    has_unstopped = False
    for row in linked:
        stop_res = engine.stop_task(str(row["task_id"]), actor_id=actor_id, reason=reason)
        if stop_res.get("status") not in ("cancelled", "completed", "failed"):
            has_unstopped = True

    if prior_status in ("running", "verifying") and (has_unstopped or not linked):
        return get_mission(conn, mission_id, workspace_id)

    updated = _transition(
        conn, mission_id, "cancelled", error_text=reason, finished_at=utc_now_iso()
    )
    emit_outbox_event(
        conn,
        event_type="mission.cancelled",
        actor_id=actor_id,
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={"reason": reason},
        bus=bus,
    )
    return updated
