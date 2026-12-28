"""Mathematical agent discovery: hard filtering, Beta LCB ranking, and bounded exploration."""

from __future__ import annotations

import json
import random
import secrets
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Any

from agentnet.audit import append_event
from agentnet.config import Settings
from agentnet.db import utc_now_iso
from agentnet.identity import (
    IdentityError,
    card_from_dict,
    pubkey_from_b64,
    verify_agent_card,
    verify_delegation,
)
from agentnet.reputation import apply_decay, beta_lcb, beta_mean, beta_std


def is_emergency_stopped(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT value_json FROM control_state WHERE key = 'emergency_stop'"
    ).fetchone()
    if not row:
        return False
    return bool(json.loads(row["value_json"]))


def _running_task_count(conn: sqlite3.Connection, agent_id: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt FROM tasks
        WHERE status = 'running'
          AND (planner_id = ? OR writer_id = ? OR solver_id = ?)
        """,
        (agent_id, agent_id, agent_id),
    ).fetchone()
    return int(row["cnt"])


def discover_agent(
    conn: sqlite3.Connection,
    *,
    task_id: str,
    stage: str,
    required_skill: str,
    required_permission: str,
    risk: str = "high",
    exclude_agent_ids: set[str] | None = None,
    prefer_distinct_from_owner: str | None = None,
    workspace_id: str | None = None,
    mission_id: str | None = None,
    settings: Settings,
    rng: random.Random | None = None,
    card_verifier: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Select an eligible partner automatically using Beta LCB + bounded low-risk exploration."""
    excluded = exclude_agent_ids or set()
    stopped = is_emergency_stopped(conn)
    candidates: list[dict[str, Any]] = []
    eligible: list[dict[str, Any]] = []

    rows = conn.execute(
        """
        SELECT a.*, o.status AS owner_status, o.pubkey_b64 AS owner_pubkey_b64,
               r.alpha, r.beta, r.last_updated_at, r.verified_passes, r.verified_failures
        FROM agents a
        JOIN owners o ON o.owner_id = a.owner_id
        JOIN reputation_state r ON r.agent_id = a.agent_id
        ORDER BY a.agent_id ASC
        """
    ).fetchall()

    for row in rows:
        agent_id = str(row["agent_id"])
        owner_id = str(row["owner_id"])
        skills = json.loads(row["skills_json"])
        perms = json.loads(row["permissions_json"])
        alpha, beta = apply_decay(
            float(row["alpha"]),
            float(row["beta"]),
            str(row["last_updated_at"]),
            settings,
            now=now,
        )
        mean = beta_mean(alpha, beta)
        std = beta_std(alpha, beta)
        lcb = beta_lcb(alpha, beta, settings.lcb_z)
        total_verified = int(row["verified_passes"]) + int(row["verified_failures"])

        reason_out: str | None = None
        if stopped:
            reason_out = "global emergency stop is active"
        elif str(row["owner_status"]) != "approved":
            reason_out = f"owner status is {row['owner_status']}"
        elif str(row["status"]) != "active":
            reason_out = f"agent status is {row['status']}"
        elif agent_id in excluded:
            reason_out = "already assigned or excluded for this task"
        elif required_skill not in skills:
            reason_out = f"missing skill {required_skill!r}"
        elif required_permission not in perms:
            reason_out = f"missing permission {required_permission!r}"
        else:
            try:
                verify_delegation(
                    str(row["delegation_jws"]),
                    pubkey_from_b64(str(row["owner_pubkey_b64"])),
                    expected_owner_id=owner_id,
                    expected_agent_id=agent_id,
                    expected_pubkey_b64=str(row["pubkey_b64"]),
                    required_skills=[required_skill],
                    required_permissions=[required_permission],
                    max_ttl_hours=settings.delegation_max_ttl_hours,
                    now=now,
                )
            except IdentityError as exc:
                reason_out = f"delegation invalid: {exc}"

        if reason_out is None:
            if card_verifier is not None:
                ok, msg = card_verifier(dict(row))
                if not ok:
                    reason_out = f"live card check failed: {msg}"
            else:
                try:
                    card = card_from_dict(json.loads(row["card_json"]))
                    verify_agent_card(
                        card,
                        pubkey_from_b64(str(row["pubkey_b64"])),
                        expected_kid=agent_id,
                        expected_name=str(row["name"]),
                        expected_interface_url=str(row["endpoint_url"]),
                    )
                except (IdentityError, json.JSONDecodeError) as exc:
                    reason_out = f"AgentCard JWS invalid: {exc}"

        if reason_out is None and _running_task_count(conn, agent_id) >= int(
            row["max_concurrency"]
        ):
            reason_out = "at max concurrency"

        entry = {
            "agent_id": agent_id,
            "name": str(row["name"]),
            "owner_id": owner_id,
            "eligible": reason_out is None,
            "excluded_reason": reason_out,
            "alpha": round(alpha, 4),
            "beta": round(beta, 4),
            "mean": round(mean, 4),
            "std": round(std, 4),
            "lcb": round(lcb, 4),
            "verified_tasks": total_verified,
        }
        candidates.append(entry)
        if reason_out is None:
            eligible.append(entry)

    selected: dict[str, Any] | None = None
    mode = "none"
    reason = ""

    if not eligible:
        reason = (
            "Emergency stop blocked discovery."
            if stopped
            else f"No eligible verified agent found for skill={required_skill!r}."
        )
    else:
        pool = eligible
        owner_note = ""
        if prefer_distinct_from_owner:
            distinct = [c for c in eligible if c["owner_id"] != prefer_distinct_from_owner]
            if distinct:
                pool = distinct
                owner_note = f" Filtered to owners != {prefer_distinct_from_owner!r}."
            else:
                owner_note = (
                    f" Warning: only same-owner ({prefer_distinct_from_owner!r}) candidates exist."
                )

        chooser = rng if rng is not None else random.SystemRandom()
        probation = [
            c for c in pool if c["verified_tasks"] < settings.exploration_probation_max_tasks
        ]
        can_explore = risk == settings.exploration_max_risk and len(probation) > 0 and len(pool) > 1
        if can_explore and chooser.random() < settings.exploration_epsilon:
            selected = chooser.choice(probation)
            mode = "explore"
            reason = (
                f"Low-risk bounded exploration (epsilon={settings.exploration_epsilon}) picked "
                f"probation agent {selected['name']} ({selected['verified_tasks']} verified tasks, "
                f"LCB={selected['lcb']:.3f}).{owner_note}"
            )
        else:
            selected = max(
                pool,
                key=lambda c: (c["lcb"], c["mean"], c["verified_tasks"], -ord(c["agent_id"][0])),
            )
            mode = "exploit"
            reason = (
                f"Highest Beta LCB (z={settings.lcb_z}) selected {selected['name']} "
                f"(mean={selected['mean']:.3f}, std={selected['std']:.3f}, "
                f"LCB={selected['lcb']:.3f}) from {len(pool)} eligible candidate(s).{owner_note}"
            )

    decision_id = f"dec_{secrets.token_hex(8)}"
    ts = utc_now_iso(now)
    selected_id = selected["agent_id"] if selected else None
    conn.execute(
        """
        INSERT INTO decision_logs (
            decision_id, task_id, stage, required_skill,
            selected_agent_id, mode, candidates_json, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            decision_id,
            task_id,
            stage,
            required_skill,
            selected_id,
            mode,
            json.dumps(candidates),
            reason,
            ts,
        ),
    )
    decision_payload: dict[str, Any] = {
        "decision_id": decision_id,
        "task_id": task_id,
        "stage": stage,
        "required_skill": required_skill,
        "selected_agent_id": selected_id,
        "mode": mode,
        "reason": reason,
    }
    if workspace_id is not None:
        decision_payload["workspace_id"] = workspace_id
    if mission_id is not None:
        decision_payload["mission_id"] = mission_id
    append_event(
        conn,
        "discovery.decision",
        "discovery",
        decision_payload,
        created_at=ts,
    )
    conn.commit()
    return {
        "decision_id": decision_id,
        "task_id": task_id,
        "stage": stage,
        "required_skill": required_skill,
        "selected_agent_id": selected_id,
        "selected_agent": selected,
        "mode": mode,
        "candidates": candidates,
        "reason": reason,
        "created_at": ts,
    }


def list_decisions(
    conn: sqlite3.Connection,
    *,
    task_id: str | None = None,
    limit: int = 50,
    allowed_workspace_ids: set[str] | None = None,
    include_all: bool = True,
) -> list[dict[str, Any]]:
    """List Beta LCB decisions, excluding private workspace missions unless authorized."""
    if include_all:
        if task_id:
            rows = conn.execute(
                "SELECT * FROM decision_logs WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
                (task_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM decision_logs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
    elif allowed_workspace_ids:
        placeholders = ",".join("?" for _ in allowed_workspace_ids)
        ws_params = sorted(allowed_workspace_ids)
        if task_id:
            rows = conn.execute(
                f"""
                SELECT d.* FROM decision_logs d
                WHERE d.task_id = ?
                  AND (
                      NOT EXISTS (
                          SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = d.task_id
                      )
                      OR EXISTS (
                          SELECT 1 FROM mission_task_links mtl
                          JOIN missions m ON m.mission_id = mtl.mission_id
                          WHERE mtl.task_id = d.task_id AND m.workspace_id IN ({placeholders})
                      )
                  )
                ORDER BY d.created_at DESC LIMIT ?
                """,
                [task_id, *ws_params, limit],
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT d.* FROM decision_logs d
                WHERE NOT EXISTS (
                    SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = d.task_id
                )
                OR EXISTS (
                    SELECT 1 FROM mission_task_links mtl
                    JOIN missions m ON m.mission_id = mtl.mission_id
                    WHERE mtl.task_id = d.task_id AND m.workspace_id IN ({placeholders})
                )
                ORDER BY d.created_at DESC LIMIT ?
                """,
                [*ws_params, limit],
            ).fetchall()
    else:
        if task_id:
            rows = conn.execute(
                """
                SELECT d.* FROM decision_logs d
                WHERE d.task_id = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = d.task_id
                  )
                ORDER BY d.created_at DESC LIMIT ?
                """,
                (task_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT d.* FROM decision_logs d
                WHERE NOT EXISTS (
                    SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = d.task_id
                )
                ORDER BY d.created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [
        {
            "decision_id": str(r["decision_id"]),
            "task_id": str(r["task_id"]),
            "stage": str(r["stage"]),
            "required_skill": str(r["required_skill"]),
            "selected_agent_id": r["selected_agent_id"],
            "mode": str(r["mode"]),
            "candidates": json.loads(r["candidates_json"]),
            "reason": str(r["reason"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]
