"""Mission domain service: workspace-scoped CRUD, planning, approvals, artifacts, & timeline."""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.db import utc_now_iso
from agentnet.events.outbox import emit_outbox_event
from agentnet.missions.lifecycle import InvalidTransitionError, assert_transition
from agentnet.missions.planner import build_mission_plan, classify_mission
from agentnet.storage import InlineDatabaseArtifactStore


def _row_to_mission(row: Any) -> dict[str, Any]:
    return {
        "mission_id": str(row["mission_id"]),
        "workspace_id": str(row["workspace_id"]),
        "created_by": str(row["created_by"]),
        "title": str(row["title"]),
        "description": str(row["description"]),
        "task_type": str(row["task_type"]),
        "risk_level": str(row["risk_level"]),
        "status": str(row["status"]),
        "execution_mode": str(row["execution_mode"]),
        "verification_profile": str(row["verification_profile"]),
        "plan": json.loads(row["plan_json"]) if row["plan_json"] else None,
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error_text": row["error_text"],
        "idempotency_key": row["idempotency_key"],
        "created_at": str(row["created_at"]),
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "updated_at": str(row["updated_at"]),
    }


def _transition(conn: Any, mission_id: str, target_status: str, **fields: Any) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM missions WHERE mission_id = ?", (mission_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id!r} not found.")
    current = str(row["status"])
    try:
        assert_transition(current, target_status)
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    ts = utc_now_iso()
    sets = ["status = ?", "updated_at = ?"]
    params: list[Any] = [target_status, ts]
    for col, val in fields.items():
        sets.append(f"{col} = ?")
        params.append(val)
    params.append(mission_id)
    conn.execute(f"UPDATE missions SET {', '.join(sets)} WHERE mission_id = ?", params)
    conn.commit()
    updated = conn.execute("SELECT * FROM missions WHERE mission_id = ?", (mission_id,)).fetchone()
    return _row_to_mission(updated)


def create_mission(
    conn: Any,
    *,
    workspace_id: str,
    user_id: str,
    title: str,
    description: str,
    task_type: str | None = None,
    risk_level: str | None = None,
    execution_mode: str = "standard",
    idempotency_key: str | None = None,
    bus: Any | None = None,
) -> dict[str, Any]:
    if idempotency_key:
        existing = conn.execute(
            "SELECT * FROM missions WHERE workspace_id = ? AND idempotency_key = ?",
            (workspace_id, idempotency_key),
        ).fetchone()
        if existing:
            return _row_to_mission(existing)

    profile = classify_mission(
        description,
        override_type=task_type,  # type: ignore[arg-type]
        override_risk=risk_level,
    )
    clean_title = (title.strip() or description.strip()[:72]).strip()
    mission_id = f"msn_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO missions (
            mission_id, workspace_id, created_by, title, description,
            task_type, risk_level, status, execution_mode, verification_profile,
            plan_json, result_json, error_text, idempotency_key,
            created_at, started_at, finished_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, NULL, NULL, NULL, ?, ?, NULL, NULL, ?)
        """,
        (
            mission_id,
            workspace_id,
            user_id,
            clean_title,
            description.strip(),
            profile.task_type,
            profile.risk_level,
            execution_mode,
            profile.verification_profile,
            idempotency_key,
            ts,
            ts,
        ),
    )
    append_event(
        conn,
        "mission.created",
        f"user:{user_id}",
        {"mission_id": mission_id, "workspace_id": workspace_id, "task_type": profile.task_type},
        created_at=ts,
    )
    conn.commit()
    emit_outbox_event(
        conn,
        event_type="mission.created",
        actor_id=f"user:{user_id}",
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={"title": clean_title, "task_type": profile.task_type, "status": "draft"},
        bus=bus,
    )
    return get_mission(conn, mission_id, workspace_id)


def get_mission(conn: Any, mission_id: str, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM missions WHERE mission_id = ? AND workspace_id = ?",
        (mission_id, workspace_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id!r} not found.")
    return _row_to_mission(row)


def list_missions(conn: Any, workspace_id: str, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM missions
        WHERE workspace_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    return [_row_to_mission(r) for r in rows]


def plan_mission(
    conn: Any,
    *,
    mission_id: str,
    workspace_id: str,
    user_id: str,
    bus: Any | None = None,
) -> dict[str, Any]:
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["status"] == "awaiting_approval" and mission["plan"]:
        return mission
    _transition(conn, mission_id, "planning")
    profile = classify_mission(
        mission["description"],
        override_type=mission["task_type"],  # type: ignore[arg-type]
        override_risk=mission["risk_level"],
    )
    plan = build_mission_plan(mission["title"], mission["description"], profile)

    # Seed mission_stages rows cleanly for progress visibility.
    conn.execute("DELETE FROM mission_stages WHERE mission_id = ?", (mission_id,))
    for st in plan["stages"]:
        conn.execute(
            """
            INSERT INTO mission_stages (
                stage_id, mission_id, stage_order, stage_name, stage_status,
                agent_id, input_summary, output_summary, evidence_json, started_at, finished_at
            ) VALUES (?, ?, ?, ?, 'pending', NULL, ?, NULL, '{}', NULL, NULL)
            """,
            (
                f"stg_{secrets.token_hex(6)}",
                mission_id,
                int(st["order"]),
                str(st["name"]),
                str(st["description"]),
            ),
        )
    conn.commit()
    updated = _transition(
        conn,
        mission_id,
        "awaiting_approval",
        plan_json=json.dumps(plan, separators=(",", ":")),
    )
    emit_outbox_event(
        conn,
        event_type="mission.plan.ready",
        actor_id=f"user:{user_id}",
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={
            "task_type": profile.task_type,
            "verification_profile": profile.verification_profile,
            "supported_fully": profile.supported_fully,
            "stage_count": len(plan["stages"]),
        },
        bus=bus,
    )
    return updated


def decide_mission_approval(
    conn: Any,
    *,
    mission_id: str,
    workspace_id: str,
    user_id: str,
    decision: str,
    note: str = "",
    bus: Any | None = None,
) -> dict[str, Any]:
    mission = get_mission(conn, mission_id, workspace_id)
    if mission["status"] != "awaiting_approval":
        raise HTTPException(
            status_code=409,
            detail=f"Mission must be awaiting_approval (current={mission['status']!r}).",
        )
    # Enforce workspace governance policy for high-risk approvals when configured.
    if decision == "approved" and mission["risk_level"] == "high":
        gov_row = conn.execute(
            "SELECT require_owner_for_high_risk FROM governance_settings WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        if gov_row and bool(gov_row["require_owner_for_high_risk"]):
            from agentnet.auth.permissions import get_workspace_role

            if get_workspace_role(conn, workspace_id, user_id) != "owner":
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Governance policy requires workspace owner approval "
                        "for high-risk missions."
                    ),
                )
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO mission_approvals
            (approval_id, mission_id, decided_by, decision, note, policy_snapshot_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"apr_{secrets.token_hex(6)}",
            mission_id,
            user_id,
            decision,
            note[:500],
            json.dumps(
                {
                    "risk_level": mission["risk_level"],
                    "verification_profile": mission["verification_profile"],
                }
            ),
            ts,
        ),
    )
    append_event(
        conn,
        f"mission.approval.{decision}",
        f"user:{user_id}",
        {"mission_id": mission_id, "workspace_id": workspace_id, "note": note[:200]},
        created_at=ts,
    )
    conn.commit()
    target = "queued" if decision == "approved" else "cancelled"
    updated = _transition(conn, mission_id, target)
    emit_outbox_event(
        conn,
        event_type=f"mission.{target}",
        actor_id=f"user:{user_id}",
        workspace_id=workspace_id,
        mission_id=mission_id,
        data={"decision": decision, "note": note[:200]},
        bus=bus,
    )
    return updated


def list_mission_stages(conn: Any, mission_id: str, workspace_id: str) -> list[dict[str, Any]]:
    get_mission(conn, mission_id, workspace_id)
    rows = conn.execute(
        """
        SELECT * FROM mission_stages
        WHERE mission_id = ?
        ORDER BY stage_order ASC
        """,
        (mission_id,),
    ).fetchall()
    return [
        {
            "stage_id": str(r["stage_id"]),
            "mission_id": str(r["mission_id"]),
            "stage_order": int(r["stage_order"]),
            "stage_name": str(r["stage_name"]),
            "stage_status": str(r["stage_status"]),
            "agent_id": r["agent_id"],
            "input_summary": r["input_summary"],
            "output_summary": r["output_summary"],
            "evidence": json.loads(r["evidence_json"] or "{}"),
            "started_at": r["started_at"],
            "finished_at": r["finished_at"],
        }
        for r in rows
    ]


def list_mission_artifacts(conn: Any, mission_id: str, workspace_id: str) -> list[dict[str, Any]]:
    get_mission(conn, mission_id, workspace_id)
    rows = conn.execute(
        """
        SELECT artifact_id, mission_id, artifact_type, title, storage_backend,
               storage_key, inline_content, content_hash, metadata_json, created_at
        FROM mission_artifacts
        WHERE mission_id = ? AND workspace_id = ?
        ORDER BY created_at DESC
        """,
        (mission_id, workspace_id),
    ).fetchall()
    return [
        {
            "artifact_id": str(r["artifact_id"]),
            "mission_id": str(r["mission_id"]),
            "artifact_type": str(r["artifact_type"]),
            "title": str(r["title"]),
            "storage_backend": str(r["storage_backend"]),
            "storage_key": str(r["storage_key"]),
            "content": r["inline_content"],
            "content_hash": str(r["content_hash"]),
            "metadata": json.loads(r["metadata_json"] or "{}"),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def get_mission_timeline(conn: Any, mission_id: str, workspace_id: str) -> list[dict[str, Any]]:
    get_mission(conn, mission_id, workspace_id)
    rows = conn.execute(
        """
        SELECT seq, event_id, type, timestamp, actor_id, data_json
        FROM outbox_events
        WHERE mission_id = ? AND workspace_id = ?
        ORDER BY seq ASC
        """,
        (mission_id, workspace_id),
    ).fetchall()
    return [
        {
            "seq": int(r["seq"]),
            "event_id": str(r["event_id"]),
            "type": str(r["type"]),
            "timestamp": str(r["timestamp"]),
            "actor_id": str(r["actor_id"]),
            "data": json.loads(r["data_json"]),
        }
        for r in rows
    ]


def record_mission_artifact(
    conn: Any,
    *,
    mission_id: str,
    workspace_id: str,
    artifact_type: str,
    title: str,
    content: dict[str, Any] | str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    store = InlineDatabaseArtifactStore()
    return store.save(
        conn,
        mission_id=mission_id,
        workspace_id=workspace_id,
        artifact_type=artifact_type,
        title=title,
        content=content,
        metadata=metadata,
    )
