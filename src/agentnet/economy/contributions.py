"""Server-verified contributions and cosmetic progression (STRICTLY separate from reputation).

Never reads or writes `reputation_state`, `reputation_events`, or `task_receipts`.
Clients CANNOT supply `verified_flag`; verification is derived exclusively from
authoritative backend records inside the same workspace.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.db import DbIntegrityError, utc_now_iso

XP_PER_TIER = 100
SKIN_UNLOCKS: tuple[tuple[int, str], ...] = (
    (1, "default"),
    (2, "timber_warm"),
    (3, "verdigris_copper"),
    (5, "imperial_linen"),
)


def ensure_cosmetic_progression(conn: Any, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM cosmetic_progression WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    if row:
        return {
            "workspace_id": str(row["workspace_id"]),
            "cosmetic_xp": int(row["cosmetic_xp"]),
            "town_tier": int(row["town_tier"]),
            "unlocked_skins": json.loads(row["unlocked_skins_json"] or '["default"]'),
            "badges": json.loads(row["badges_json"] or "[]"),
            "updated_at": str(row["updated_at"]),
            "reputation_impact": "NONE (cosmetic progression never alters agent Beta LCB)",
        }
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO cosmetic_progression (
            workspace_id, cosmetic_xp, town_tier, unlocked_skins_json, badges_json, updated_at
        ) VALUES (?, 0, 1, '["default"]', '[]', ?)
        """,
        (workspace_id, ts),
    )
    conn.commit()
    return ensure_cosmetic_progression(conn, workspace_id)


def _derive_evidence_verification(
    conn: Any, workspace_id: str, category: str, evidence_ref: str
) -> bool:
    """Server-only derivation of `verified_flag` strictly from workspace-owned records."""
    ref = evidence_ref.strip()
    if not ref:
        return False
    if category in ("mission_completed", "deliverable_verified"):
        m = conn.execute(
            "SELECT status FROM missions WHERE workspace_id = ? AND mission_id = ?",
            (workspace_id, ref),
        ).fetchone()
        if m and str(m["status"]) in ("completed", "partially_verified"):
            return True
        # Also allow receipt linked to a mission in THIS workspace.
        r = conn.execute(
            """
            SELECT tr.outcome
            FROM task_receipts tr
            JOIN mission_task_links mtl ON mtl.task_id = tr.task_id
            JOIN missions m ON m.mission_id = mtl.mission_id
            WHERE m.workspace_id = ? AND tr.receipt_id = ?
            """,
            (workspace_id, ref),
        ).fetchone()
        return bool(r and str(r["outcome"]) == "pass")
    if category == "building_developed":
        b = conn.execute(
            "SELECT status FROM building_upgrade_history WHERE workspace_id = ? AND upgrade_id = ?",
            (workspace_id, ref),
        ).fetchone()
        return bool(b and str(b["status"]) == "completed")
    if category == "resource_contributed":
        tx = conn.execute(
            "SELECT 1 FROM resource_ledger_entries WHERE workspace_id = ? AND tx_id = ? LIMIT 1",
            (workspace_id, ref),
        ).fetchone()
        return tx is not None
    if category == "governance_participation":
        v = conn.execute(
            "SELECT 1 FROM governance_votes WHERE workspace_id = ? AND vote_id = ? LIMIT 1",
            (workspace_id, ref),
        ).fetchone()
        return v is not None
    return False


def _apply_cosmetic_xp(conn: Any, workspace_id: str, delta_xp: int) -> dict[str, Any]:
    prog = ensure_cosmetic_progression(conn, workspace_id)
    new_xp = max(0, int(prog["cosmetic_xp"]) + int(delta_xp))
    new_tier = max(1, min(20, 1 + (new_xp // XP_PER_TIER)))
    skins = list(prog["unlocked_skins"])
    for req_tier, skin in SKIN_UNLOCKS:
        if new_tier >= req_tier and skin not in skins:
            skins.append(skin)
    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE cosmetic_progression
        SET cosmetic_xp = ?, town_tier = ?, unlocked_skins_json = ?, updated_at = ?
        WHERE workspace_id = ?
        """,
        (new_xp, new_tier, json.dumps(skins), ts, workspace_id),
    )
    return {"cosmetic_xp": new_xp, "town_tier": new_tier, "unlocked_skins": skins}


def record_contribution(
    conn: Any,
    *,
    workspace_id: str,
    actor_type: str,
    actor_id: str,
    category: str,
    units: int,
    evidence_ref: str,
    note: str = "",
    commit: bool = True,
) -> dict[str, Any]:
    """Record an append-only contribution event with server-derived verification flag."""
    if actor_type not in ("human", "agent"):
        raise HTTPException(status_code=422, detail="actor_type must be 'human' or 'agent'.")
    if units <= 0:
        raise HTTPException(status_code=422, detail="units must be strictly positive.")
    verified = _derive_evidence_verification(conn, workspace_id, category, evidence_ref)
    contrib_id = f"ctr_{secrets.token_hex(8)}"
    ts = utc_now_iso()
    try:
        conn.execute(
            """
            INSERT INTO contribution_events (
                contrib_id, workspace_id, actor_type, actor_id, category, units,
                is_reversal, reversal_of_contrib_id, evidence_ref, verified_flag, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?, ?)
            """,
            (
                contrib_id,
                workspace_id,
                actor_type,
                actor_id,
                category,
                int(units),
                evidence_ref.strip()[:140],
                int(verified),
                note[:240],
                ts,
            ),
        )
    except DbIntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="Contribution for this evidence_ref was already recorded.",
        ) from exc

    xp_delta = int(units) if verified else 0
    prog = _apply_cosmetic_xp(conn, workspace_id, xp_delta)
    append_event(
        conn,
        "contribution.recorded",
        f"{actor_type}:{actor_id}",
        {
            "workspace_id": workspace_id,
            "contrib_id": contrib_id,
            "category": category,
            "units": int(units),
            "verified": verified,
        },
        created_at=ts,
    )
    if commit:
        conn.commit()
    return {
        "contrib_id": contrib_id,
        "workspace_id": workspace_id,
        "actor_type": actor_type,
        "actor_id": actor_id,
        "category": category,
        "units": int(units),
        "is_reversal": False,
        "evidence_ref": evidence_ref.strip()[:140],
        "verified": verified,
        "note": note[:240],
        "created_at": ts,
        "progression": prog,
    }


def reverse_contribution(
    conn: Any,
    *,
    workspace_id: str,
    contrib_id: str,
    actor_user_id: str,
    reason: str,
) -> dict[str, Any]:
    """Append an auditable reversal countering an earlier contribution record."""
    if not reason.strip():
        raise HTTPException(status_code=422, detail="Reversal reason is required.")
    orig = conn.execute(
        """
        SELECT * FROM contribution_events
        WHERE workspace_id = ? AND contrib_id = ? AND is_reversal = 0
        """,
        (workspace_id, contrib_id),
    ).fetchone()
    if not orig:
        raise HTTPException(status_code=404, detail="Contribution event not found in workspace.")
    existing_rev = conn.execute(
        "SELECT 1 FROM contribution_events WHERE workspace_id = ? AND reversal_of_contrib_id = ?",
        (workspace_id, contrib_id),
    ).fetchone()
    if existing_rev:
        raise HTTPException(status_code=409, detail="Contribution has already been reversed.")

    rev_id = f"ctr_{secrets.token_hex(8)}"
    neg_units = -int(orig["units"])
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO contribution_events (
            contrib_id, workspace_id, actor_type, actor_id, category, units,
            is_reversal, reversal_of_contrib_id, evidence_ref, verified_flag, note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
        """,
        (
            rev_id,
            workspace_id,
            str(orig["actor_type"]),
            str(orig["actor_id"]),
            str(orig["category"]),
            neg_units,
            contrib_id,
            str(orig["evidence_ref"]),
            int(orig["verified_flag"]),
            f"Reversal: {reason.strip()[:220]}",
            ts,
        ),
    )
    xp_delta = neg_units if bool(orig["verified_flag"]) else 0
    prog = _apply_cosmetic_xp(conn, workspace_id, xp_delta)
    append_event(
        conn,
        "contribution.reversed",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "reversal_id": rev_id,
            "reversal_of_contrib_id": contrib_id,
            "units": neg_units,
            "reason": reason.strip()[:200],
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "contrib_id": rev_id,
        "reversal_of_contrib_id": contrib_id,
        "units": neg_units,
        "reason": reason.strip()[:220],
        "progression": prog,
        "created_at": ts,
    }


def list_workspace_contributions(
    conn: Any, workspace_id: str, *, limit: int = 100
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT * FROM contribution_events
        WHERE workspace_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    events = [
        {
            "contrib_id": str(r["contrib_id"]),
            "workspace_id": str(r["workspace_id"]),
            "actor_type": str(r["actor_type"]),
            "actor_id": str(r["actor_id"]),
            "category": str(r["category"]),
            "units": int(r["units"]),
            "is_reversal": bool(r["is_reversal"]),
            "reversal_of_contrib_id": r["reversal_of_contrib_id"],
            "evidence_ref": str(r["evidence_ref"]),
            "verified": bool(r["verified_flag"]),
            "note": str(r["note"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]
    human_total = sum(e["units"] for e in events if e["actor_type"] == "human" and e["verified"])
    agent_total = sum(e["units"] for e in events if e["actor_type"] == "agent" and e["verified"])
    return {
        "workspace_id": workspace_id,
        "progression": ensure_cosmetic_progression(conn, workspace_id),
        "totals": {
            "human_verified_units": human_total,
            "agent_verified_units": agent_total,
            "event_count": len(events),
        },
        "events": events,
        "reputation_independence_note": (
            "Cosmetic XP and contribution totals are strictly independent from "
            "evidence-based Beta LCB agent reputation."
        ),
    }
