"""Phase 6 Autonomous Agent Workforce: availability, workload, capability match, DAG, leases."""

from __future__ import annotations

import json
import secrets
from collections import deque
from datetime import timedelta
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.auth.permissions import require_agent_access
from agentnet.config import Settings
from agentnet.db import utc_now, utc_now_iso
from agentnet.registry import get_agent_profile
from agentnet.reputation import beta_lcb, beta_mean


def ensure_workforce_profile(conn: Any, agent_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM agent_workforce_profiles WHERE agent_id = ?", (agent_id,)
    ).fetchone()
    if row:
        return {
            "agent_id": str(row["agent_id"]),
            "availability": str(row["availability"]),
            "max_concurrent_missions": int(row["max_concurrent_missions"]),
            "capabilities": json.loads(row["capabilities_json"] or "[]"),
            "cost_profile": json.loads(row["cost_profile_json"] or "{}"),
            "updated_at": str(row["updated_at"]),
        }
    ag = conn.execute(
        "SELECT skills_json, max_concurrency FROM agents WHERE agent_id = ?", (agent_id,)
    ).fetchone()
    if not ag:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id!r} not found.")
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO agent_workforce_profiles (
            agent_id, availability, max_concurrent_missions, capabilities_json,
            cost_profile_json, updated_at
        ) VALUES (?, 'available', ?, ?, '{}', ?)
        """,
        (agent_id, max(1, int(ag["max_concurrency"])), str(ag["skills_json"] or "[]"), ts),
    )
    conn.commit()
    return ensure_workforce_profile(conn, agent_id)


def update_workforce_profile(
    conn: Any,
    *,
    workspace_id: str,
    agent_id: str,
    actor_user_id: str,
    availability: str | None = None,
    max_concurrent_missions: int | None = None,
    capabilities: list[str] | None = None,
    cost_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # Mutating shared agent workforce availability requires agent-level 'admin' grant
    # so one workspace with default 'usable' access cannot disable shared agents globally.
    require_agent_access(conn, workspace_id, agent_id, "admin")
    current = ensure_workforce_profile(conn, agent_id)
    new_avail = availability or current["availability"]
    if new_avail not in ("available", "busy", "offline", "maintenance"):
        raise HTTPException(status_code=422, detail=f"Invalid availability {new_avail!r}.")
    new_max = (
        int(max_concurrent_missions)
        if max_concurrent_missions is not None
        else current["max_concurrent_missions"]
    )
    new_caps = capabilities if capabilities is not None else current["capabilities"]
    new_cost = cost_profile if cost_profile is not None else current["cost_profile"]
    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE agent_workforce_profiles
        SET availability = ?, max_concurrent_missions = ?, capabilities_json = ?,
            cost_profile_json = ?, updated_at = ?
        WHERE agent_id = ?
        """,
        (
            new_avail,
            max(1, min(20, new_max)),
            json.dumps([str(c).strip() for c in new_caps if str(c).strip()][:20]),
            json.dumps(new_cost, separators=(",", ":")),
            ts,
            agent_id,
        ),
    )
    append_event(
        conn,
        "workforce.profile_updated",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "agent_id": agent_id, "availability": new_avail},
        created_at=ts,
    )
    conn.commit()
    return ensure_workforce_profile(conn, agent_id)


def _active_workload_count(conn: Any, agent_id: str) -> int:
    m_cnt = int(
        conn.execute(
            """
            SELECT COUNT(*) AS c FROM mission_assignments
            WHERE agent_id = ? AND status IN ('assigned', 'running')
            """,
            (agent_id,),
        ).fetchone()["c"]
    )
    t_cnt = int(
        conn.execute(
            """
            SELECT COUNT(*) AS c FROM tasks
            WHERE status = 'running' AND (planner_id = ? OR writer_id = ? OR solver_id = ?)
            """,
            (agent_id, agent_id, agent_id),
        ).fetchone()["c"]
    )
    return m_cnt + t_cnt


def list_workspace_workforce(
    conn: Any, workspace_id: str, settings: Settings
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT agent_id, access_level FROM workspace_agent_access
        WHERE workspace_id = ? ORDER BY agent_id ASC
        """,
        (workspace_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        aid = str(r["agent_id"])
        prof = get_agent_profile(conn, aid, settings)
        wf = ensure_workforce_profile(conn, aid)
        workload = _active_workload_count(conn, aid)
        out.append(
            {
                "agent_id": aid,
                "name": prof["name"],
                "owner_id": prof["owner_id"],
                "status": prof["status"],
                "workspace_access_level": str(r["access_level"]),
                "verified_identity": prof["verified_identity"],
                "skills": prof["skills"],
                "capabilities": wf["capabilities"],
                "availability": wf["availability"],
                "max_concurrent_missions": wf["max_concurrent_missions"],
                "active_workload": workload,
                "has_capacity": workload < wf["max_concurrent_missions"],
                "cost_profile": wf["cost_profile"],
                "reputation": prof["reputation"],
            }
        )
    return out


def match_agents_for_capabilities(
    conn: Any,
    *,
    workspace_id: str,
    required_capabilities: list[str],
    settings: Settings,
) -> list[dict[str, Any]]:
    """Rank workspace-granted agents strictly by crypto validity, availability, cap, & Beta LCB."""
    req = {c.strip() for c in required_capabilities if c.strip()}
    agents = list_workspace_workforce(conn, workspace_id, settings)
    ranked: list[dict[str, Any]] = []
    for ag in agents:
        all_caps = set(ag["skills"]) | set(ag["capabilities"])
        missing = sorted(req - all_caps)
        reasons: list[str] = []
        eligible = True
        if ag["status"] != "active":
            eligible = False
            reasons.append(f"agent status={ag['status']}")
        if not ag["verified_identity"]:
            eligible = False
            reasons.append("cryptographic identity unverified")
        if ag["availability"] != "available":
            eligible = False
            reasons.append(f"availability={ag['availability']}")
        if not ag["has_capacity"]:
            eligible = False
            reasons.append(f"at capacity ({ag['active_workload']}/{ag['max_concurrent_missions']})")
        if missing:
            eligible = False
            reasons.append(f"missing capabilities: {', '.join(missing)}")
        if ag["workspace_access_level"] not in ("usable", "admin"):
            eligible = False
            reasons.append(f"workspace access={ag['workspace_access_level']}")
        rep = ag["reputation"]
        score = round(beta_lcb(float(rep["alpha"]), float(rep["beta"]), settings.lcb_z), 4)
        ranked.append(
            {
                "agent_id": ag["agent_id"],
                "name": ag["name"],
                "eligible": eligible,
                "lcb_score": score,
                "mean_score": round(beta_mean(float(rep["alpha"]), float(rep["beta"])), 4),
                "verified_passes": int(rep["verified_passes"]),
                "verified_failures": int(rep["verified_failures"]),
                "active_workload": ag["active_workload"],
                "max_concurrent_missions": ag["max_concurrent_missions"],
                "availability": ag["availability"],
                "matched_capabilities": sorted(req & all_caps),
                "missing_capabilities": missing,
                "exclusion_reasons": reasons,
            }
        )
    ranked.sort(key=lambda x: (not x["eligible"], -x["lcb_score"], x["active_workload"]))
    return ranked


def validate_stage_dag(stage_names: list[str], edges: list[tuple[str, str]]) -> list[str]:
    """Validate stage dependency DAG and return deterministic topological execution order."""
    known = set(stage_names)
    indeg: dict[str, int] = {s: 0 for s in stage_names}
    adj: dict[str, list[str]] = {s: [] for s in stage_names}
    seen_edges: set[tuple[str, str]] = set()
    for stage_name, depends_on in edges:
        if stage_name not in known or depends_on not in known:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown stage in dependency edge: {stage_name!r} -> {depends_on!r}.",
            )
        if stage_name == depends_on:
            raise HTTPException(
                status_code=422, detail=f"Self-dependency forbidden on stage {stage_name!r}."
            )
        key = (stage_name, depends_on)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        adj[depends_on].append(stage_name)
        indeg[stage_name] += 1

    q = deque([s for s in stage_names if indeg[s] == 0])
    order: list[str] = []
    while q:
        node = q.popleft()
        order.append(node)
        for nxt in sorted(adj[node]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    if len(order) != len(stage_names):
        raise HTTPException(
            status_code=422, detail="Cyclic dependency detected in mission stage DAG."
        )
    return order


def set_mission_dependencies(
    conn: Any,
    *,
    workspace_id: str,
    mission_id: str,
    edges: list[dict[str, str]],
    actor_user_id: str,
) -> list[dict[str, str]]:
    m = conn.execute(
        "SELECT status FROM missions WHERE workspace_id = ? AND mission_id = ?",
        (workspace_id, mission_id),
    ).fetchone()
    if not m:
        raise HTTPException(status_code=404, detail="Mission not found.")
    if str(m["status"]) not in ("draft", "planning", "awaiting_approval", "queued"):
        raise HTTPException(
            status_code=409, detail="Cannot change dependencies after execution starts."
        )
    stage_rows = conn.execute(
        "SELECT stage_name FROM mission_stages WHERE mission_id = ? ORDER BY stage_order ASC",
        (mission_id,),
    ).fetchall()
    stage_names = [str(r["stage_name"]) for r in stage_rows]
    if not stage_names:
        raise HTTPException(status_code=409, detail="Plan mission before setting dependencies.")
    tuples = [(str(e["stage_name"]), str(e["depends_on_stage"])) for e in edges]
    topo = validate_stage_dag(stage_names, tuples)

    conn.execute("DELETE FROM mission_stage_dependencies WHERE mission_id = ?", (mission_id,))
    deps_map: dict[str, list[str]] = {s: [] for s in stage_names}
    for st, dep in tuples:
        conn.execute(
            """
            INSERT OR IGNORE INTO mission_stage_dependencies
                (mission_id, stage_name, depends_on_stage)
            VALUES (?, ?, ?)
            """,
            (mission_id, st, dep),
        )
        deps_map[st].append(dep)
    for st, dep_list in deps_map.items():
        conn.execute(
            "UPDATE mission_stages SET depends_on_json = ? WHERE mission_id = ? AND stage_name = ?",
            (json.dumps(sorted(set(dep_list))), mission_id, st),
        )
    append_event(
        conn,
        "workforce.dependencies_updated",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "mission_id": mission_id, "order": topo},
    )
    conn.commit()
    return get_mission_dependencies(conn, workspace_id, mission_id)


def get_mission_dependencies(conn: Any, workspace_id: str, mission_id: str) -> list[dict[str, str]]:
    m = conn.execute(
        "SELECT 1 FROM missions WHERE workspace_id = ? AND mission_id = ?",
        (workspace_id, mission_id),
    ).fetchone()
    if not m:
        raise HTTPException(status_code=404, detail="Mission not found.")
    rows = conn.execute(
        "SELECT stage_name, depends_on_stage FROM mission_stage_dependencies WHERE mission_id = ?",
        (mission_id,),
    ).fetchall()
    return [
        {"stage_name": str(r["stage_name"]), "depends_on_stage": str(r["depends_on_stage"])}
        for r in rows
    ]


def assign_agent_to_mission_stage(
    conn: Any,
    *,
    workspace_id: str,
    mission_id: str,
    stage_name: str,
    agent_id: str,
    role: str,
    actor_user_id: str,
) -> dict[str, Any]:
    require_agent_access(conn, workspace_id, agent_id, "usable")
    m = conn.execute(
        "SELECT status FROM missions WHERE workspace_id = ? AND mission_id = ?",
        (workspace_id, mission_id),
    ).fetchone()
    if not m:
        raise HTTPException(status_code=404, detail="Mission not found.")
    st = conn.execute(
        "SELECT 1 FROM mission_stages WHERE mission_id = ? AND stage_name = ?",
        (mission_id, stage_name),
    ).fetchone()
    if not st:
        raise HTTPException(status_code=404, detail=f"Stage {stage_name!r} not found.")
    wf = ensure_workforce_profile(conn, agent_id)
    if wf["availability"] in ("offline", "maintenance"):
        raise HTTPException(status_code=409, detail=f"Agent is unavailable ({wf['availability']}).")
    if _active_workload_count(conn, agent_id) >= wf["max_concurrent_missions"]:
        raise HTTPException(status_code=409, detail="Agent is at maximum concurrent workload.")

    assignment_id = f"asg_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO mission_assignments (
            assignment_id, workspace_id, mission_id, stage_name, agent_id,
            role, status, assigned_by, assigned_at, released_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'assigned', ?, ?, NULL)
        ON CONFLICT(mission_id, stage_name, agent_id) DO UPDATE SET
            status = 'assigned', role = excluded.role, released_at = NULL
        """,
        (
            assignment_id,
            workspace_id,
            mission_id,
            stage_name,
            agent_id,
            role[:40],
            actor_user_id,
            ts,
        ),
    )
    conn.execute(
        "UPDATE mission_stages SET agent_id = ? WHERE mission_id = ? AND stage_name = ?",
        (agent_id, mission_id, stage_name),
    )
    append_event(
        conn,
        "workforce.agent_assigned",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "mission_id": mission_id,
            "stage_name": stage_name,
            "agent_id": agent_id,
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "assignment_id": assignment_id,
        "mission_id": mission_id,
        "stage_name": stage_name,
        "agent_id": agent_id,
        "role": role[:40],
        "status": "assigned",
    }


def get_evidence_based_performance(
    conn: Any, workspace_id: str, settings: Settings
) -> list[dict[str, Any]]:
    """Aggregate agent performance strictly from signed receipts & verified mission outcomes."""
    agents = list_workspace_workforce(conn, workspace_id, settings)
    out: list[dict[str, Any]] = []
    for ag in agents:
        aid = ag["agent_id"]
        rcpt_stats = conn.execute(
            """
            SELECT
                SUM(CASE WHEN r.outcome = 'pass' THEN 1 ELSE 0 END) AS passes,
                SUM(CASE WHEN r.outcome != 'pass' THEN 1 ELSE 0 END) AS failures
            FROM task_receipts r
            JOIN mission_task_links mtl ON mtl.task_id = r.task_id
            JOIN missions m ON m.mission_id = mtl.mission_id
            WHERE m.workspace_id = ? AND r.agent_id = ?
            """,
            (workspace_id, aid),
        ).fetchone()
        ws_passes = int(rcpt_stats["passes"] or 0)
        ws_fails = int(rcpt_stats["failures"] or 0)
        rep = ag["reputation"]
        out.append(
            {
                "agent_id": aid,
                "name": ag["name"],
                "availability": ag["availability"],
                "active_workload": ag["active_workload"],
                "max_concurrent_missions": ag["max_concurrent_missions"],
                "workspace_verified_passes": ws_passes,
                "workspace_verified_failures": ws_fails,
                "network_verified_passes": int(rep["verified_passes"]),
                "network_verified_failures": int(rep["verified_failures"]),
                "mean_reputation": round(float(rep["mean"]), 4),
                "lcb_reputation": round(float(rep["lcb"]), 4),
                "evidence_source": "signed_task_receipts_only",
            }
        )
    return out


def recover_expired_leases(
    conn: Any, *, workspace_id: str | None = None, lease_minutes: int = 0
) -> dict[str, Any]:
    """Re-queue or fail missions whose worker lease expired without completion."""
    cutoff = utc_now_iso(utc_now() - timedelta(minutes=lease_minutes))
    if workspace_id:
        rows = conn.execute(
            """
            SELECT mission_id, workspace_id, retry_count, max_retries
            FROM missions
            WHERE workspace_id = ? AND status = 'running'
              AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?
            """,
            (workspace_id, cutoff),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT mission_id, workspace_id, retry_count, max_retries
            FROM missions
            WHERE status = 'running'
              AND lease_expires_at IS NOT NULL AND lease_expires_at <= ?
            """,
            (cutoff,),
        ).fetchall()

    requeued: list[str] = []
    failed: list[str] = []
    ts = utc_now_iso()
    for r in rows:
        mid = str(r["mission_id"])
        wid = str(r["workspace_id"])
        rc = int(r["retry_count"] or 0)
        mr = int(r["max_retries"] or 2)
        if rc < mr:
            conn.execute(
                """
                UPDATE missions
                SET status = 'queued', claimed_by = NULL, lease_expires_at = NULL,
                    retry_count = ?, error_text = 'Recovered from expired worker lease',
                    updated_at = ?
                WHERE mission_id = ?
                """,
                (rc + 1, ts, mid),
            )
            requeued.append(mid)
            event_type = "workforce.lease_recovered"
        else:
            conn.execute(
                """
                UPDATE missions
                SET status = 'failed', claimed_by = NULL, lease_expires_at = NULL,
                    error_text = 'Exceeded max retries after expired worker lease',
                    finished_at = ?, updated_at = ?
                WHERE mission_id = ?
                """,
                (ts, ts, mid),
            )
            failed.append(mid)
            event_type = "workforce.lease_exhausted"
        conn.execute(
            """
            UPDATE mission_assignments
            SET status = 'released', released_at = ?
            WHERE mission_id = ? AND status IN ('assigned', 'running')
            """,
            (ts, mid),
        )
        append_event(
            conn,
            event_type,
            "workforce_recovery",
            {"workspace_id": wid, "mission_id": mid, "retry_count": rc + 1},
            created_at=ts,
        )
    conn.commit()
    return {"requeued": requeued, "failed": failed, "checked_at": ts}
