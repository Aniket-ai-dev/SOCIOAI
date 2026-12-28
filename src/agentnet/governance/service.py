"""Governance settings, policies, proposals, append-only voting, network & recovery controls.

Security guarantees:
- Strict workspace isolation by default; NO cross-workspace access without dual-consent
  `inter_civ_collaborations` (`status = 'active'`).
- Public directory projects ONLY safe fields for `visibility = 'public_directory'`
  civilizations (NEVER member emails, ledger balances, private missions, artifacts, or audits).
- Governance votes and decisions are append-only (enforced by DB triggers in Migration 008).
- Emergency stop blocks new sensitive actions across Phases 5–7; recovery checklist
  is enforced explicitly and auditable.
- NO unrestricted global administrator bypass anywhere.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event, verify_chain
from agentnet.auth.permissions import ROLE_RANK, get_workspace_role
from agentnet.db import DbIntegrityError, is_postgres, utc_now_iso

_PG_GOV_LOCK_ID = 741960


def _lock_governance(conn: Any) -> None:
    if is_postgres(conn):
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_GOV_LOCK_ID,))


def ensure_governance_settings(conn: Any, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM governance_settings WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    if row:
        return {
            "workspace_id": str(row["workspace_id"]),
            "quorum_count": int(row["quorum_count"]),
            "approval_threshold_pct": int(row["approval_threshold_pct"]),
            "allow_inter_civ": bool(row["allow_inter_civ"]),
            "max_auto_spend_units": int(row["max_auto_spend_units"]),
            "require_owner_for_high_risk": bool(row["require_owner_for_high_risk"]),
            "emergency_recovery_checklist_required": bool(
                row["emergency_recovery_checklist_required"]
            ),
            "updated_by": str(row["updated_by"]),
            "updated_at": str(row["updated_at"]),
        }
    ws = conn.execute(
        "SELECT created_by FROM workspaces WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO governance_settings (
            workspace_id, quorum_count, approval_threshold_pct, allow_inter_civ,
            max_auto_spend_units, require_owner_for_high_risk,
            emergency_recovery_checklist_required, updated_by, updated_at
        ) VALUES (?, 1, 51, 0, 0, 1, 1, ?, ?)
        """,
        (workspace_id, str(ws["created_by"]), ts),
    )
    conn.commit()
    return ensure_governance_settings(conn, workspace_id)


def update_governance_settings(
    conn: Any,
    *,
    workspace_id: str,
    actor_user_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    cur = ensure_governance_settings(conn, workspace_id)
    quorum = int(patch.get("quorum_count", cur["quorum_count"]))
    thresh = int(patch.get("approval_threshold_pct", cur["approval_threshold_pct"]))
    if quorum < 1 or quorum > 100:
        raise HTTPException(status_code=422, detail="quorum_count must be between 1 and 100.")
    if thresh < 1 or thresh > 100:
        raise HTTPException(
            status_code=422, detail="approval_threshold_pct must be between 1 and 100."
        )
    allow_inter = int(bool(patch.get("allow_inter_civ", cur["allow_inter_civ"])))
    max_spend = max(0, int(patch.get("max_auto_spend_units", cur["max_auto_spend_units"])))
    req_owner = int(
        bool(patch.get("require_owner_for_high_risk", cur["require_owner_for_high_risk"]))
    )
    req_chk = int(
        bool(
            patch.get(
                "emergency_recovery_checklist_required",
                cur["emergency_recovery_checklist_required"],
            )
        )
    )
    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE governance_settings
        SET quorum_count = ?, approval_threshold_pct = ?, allow_inter_civ = ?,
            max_auto_spend_units = ?, require_owner_for_high_risk = ?,
            emergency_recovery_checklist_required = ?, updated_by = ?, updated_at = ?
        WHERE workspace_id = ?
        """,
        (
            quorum,
            thresh,
            allow_inter,
            max_spend,
            req_owner,
            req_chk,
            actor_user_id,
            ts,
            workspace_id,
        ),
    )
    append_event(
        conn,
        "governance.settings_updated",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "quorum_count": quorum,
            "approval_threshold_pct": thresh,
            "allow_inter_civ": bool(allow_inter),
        },
        created_at=ts,
    )
    conn.commit()
    return ensure_governance_settings(conn, workspace_id)


def create_policy(
    conn: Any,
    *,
    workspace_id: str,
    actor_user_id: str,
    policy_key: str,
    rules: dict[str, Any],
) -> dict[str, Any]:
    clean_key = policy_key.strip().lower().replace(" ", "_")[:60]
    if not clean_key:
        raise HTTPException(status_code=422, detail="Invalid policy_key.")
    _lock_governance(conn)
    row = conn.execute(
        "SELECT MAX(version) AS mv FROM governance_policies "
        "WHERE workspace_id = ? AND policy_key = ?",
        (workspace_id, clean_key),
    ).fetchone()
    next_ver = (int(row["mv"]) + 1) if (row and row["mv"] is not None) else 1
    conn.execute(
        """
        UPDATE governance_policies
        SET status = 'superseded'
        WHERE workspace_id = ? AND policy_key = ? AND status = 'active'
        """,
        (workspace_id, clean_key),
    )
    policy_id = f"pol_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO governance_policies (
            policy_id, workspace_id, policy_key, version, rules_json,
            status, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        (
            policy_id,
            workspace_id,
            clean_key,
            next_ver,
            json.dumps(rules, separators=(",", ":")),
            actor_user_id,
            ts,
        ),
    )
    append_event(
        conn,
        "governance.policy_created",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "policy_id": policy_id,
            "policy_key": clean_key,
            "version": next_ver,
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "policy_id": policy_id,
        "workspace_id": workspace_id,
        "policy_key": clean_key,
        "version": next_ver,
        "rules": rules,
        "status": "active",
        "created_by": actor_user_id,
        "created_at": ts,
    }


def list_policies(conn: Any, workspace_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM governance_policies
        WHERE workspace_id = ?
        ORDER BY policy_key ASC, version DESC
        """,
        (workspace_id,),
    ).fetchall()
    return [{**dict(r), "rules": json.loads(r["rules_json"] or "{}")} for r in rows]


def create_proposal(
    conn: Any,
    *,
    workspace_id: str,
    proposer_user_id: str,
    proposal_type: str,
    title: str,
    description: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    settings = ensure_governance_settings(conn, workspace_id)
    proposal_id = f"prp_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO governance_proposals (
            proposal_id, workspace_id, proposer_user_id, proposal_type, title, description,
            payload_json, status, quorum_required, threshold_pct, expires_at, decided_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, NULL, NULL, ?)
        """,
        (
            proposal_id,
            workspace_id,
            proposer_user_id,
            proposal_type,
            title.strip()[:140],
            description.strip()[:1000],
            json.dumps(payload or {}, separators=(",", ":")),
            settings["quorum_count"],
            settings["approval_threshold_pct"],
            ts,
        ),
    )
    append_event(
        conn,
        "governance.proposal_created",
        f"user:{proposer_user_id}",
        {
            "workspace_id": workspace_id,
            "proposal_id": proposal_id,
            "proposal_type": proposal_type,
            "title": title.strip()[:100],
        },
        created_at=ts,
    )
    conn.commit()
    return get_proposal_detail(conn, workspace_id, proposal_id)


def cast_vote(
    conn: Any,
    *,
    workspace_id: str,
    proposal_id: str,
    voter_user_id: str,
    choice: str,
    rationale: str = "",
) -> dict[str, Any]:
    if choice not in ("yes", "no", "abstain"):
        raise HTTPException(status_code=422, detail="choice must be 'yes', 'no', or 'abstain'.")
    role = get_workspace_role(conn, workspace_id, voter_user_id)
    if ROLE_RANK.get(role or "", 0) < ROLE_RANK["operator"]:
        raise HTTPException(
            status_code=403, detail="Voting requires operator, admin, or owner role."
        )
    _lock_governance(conn)
    prop = conn.execute(
        "SELECT * FROM governance_proposals WHERE workspace_id = ? AND proposal_id = ?",
        (workspace_id, proposal_id),
    ).fetchone()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found.")
    if str(prop["status"]) != "open":
        raise HTTPException(
            status_code=409, detail=f"Proposal is {prop['status']!r}; voting closed."
        )
    vote_id = f"vot_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    try:
        conn.execute(
            """
            INSERT INTO governance_votes (
                vote_id, workspace_id, proposal_id, voter_user_id,
                choice, rationale, weight, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (vote_id, workspace_id, proposal_id, voter_user_id, choice, rationale[:300], ts),
        )
    except DbIntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="You have already voted on this proposal."
        ) from exc
    append_event(
        conn,
        "governance.vote_cast",
        f"user:{voter_user_id}",
        {"workspace_id": workspace_id, "proposal_id": proposal_id, "choice": choice},
        created_at=ts,
    )
    conn.commit()
    return get_proposal_detail(conn, workspace_id, proposal_id)


def finalize_proposal(
    conn: Any,
    *,
    workspace_id: str,
    proposal_id: str,
    actor_user_id: str,
    reason: str = "",
) -> dict[str, Any]:
    """Tally votes strictly against quorum & threshold and write append-only decision record."""
    _lock_governance(conn)
    prop = conn.execute(
        "SELECT * FROM governance_proposals WHERE workspace_id = ? AND proposal_id = ?",
        (workspace_id, proposal_id),
    ).fetchone()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found.")
    if str(prop["status"]) != "open":
        raise HTTPException(
            status_code=409, detail=f"Proposal already finalized ({prop['status']!r})."
        )
    votes = conn.execute(
        "SELECT choice, weight FROM governance_votes WHERE workspace_id = ? AND proposal_id = ?",
        (workspace_id, proposal_id),
    ).fetchall()
    yes_w = sum(int(v["weight"]) for v in votes if str(v["choice"]) == "yes")
    no_w = sum(int(v["weight"]) for v in votes if str(v["choice"]) == "no")
    abs_w = sum(int(v["weight"]) for v in votes if str(v["choice"]) == "abstain")
    total_votes = len(votes)
    quorum = int(prop["quorum_required"])
    thresh = int(prop["threshold_pct"])
    deciding = yes_w + no_w
    pct_yes = round((yes_w * 100.0 / deciding), 2) if deciding > 0 else 0.0
    passed = total_votes >= quorum and deciding > 0 and pct_yes >= thresh
    outcome = "passed" if passed else "rejected"

    tally = {
        "total_votes": total_votes,
        "yes_weight": yes_w,
        "no_weight": no_w,
        "abstain_weight": abs_w,
        "quorum_required": quorum,
        "threshold_pct": thresh,
        "yes_pct": pct_yes,
    }
    decision_id = f"gdc_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        "UPDATE governance_proposals SET status = ?, decided_at = ? "
        "WHERE workspace_id = ? AND proposal_id = ?",
        (outcome, ts, workspace_id, proposal_id),
    )
    conn.execute(
        """
        INSERT INTO governance_decisions (
            decision_id, workspace_id, proposal_id, outcome, tally_json,
            executed_by, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            decision_id,
            workspace_id,
            proposal_id,
            outcome,
            json.dumps(tally, separators=(",", ":")),
            actor_user_id,
            reason.strip()[:300] or f"Tallied: {outcome}",
            ts,
        ),
    )
    append_event(
        conn,
        "governance.proposal_decided",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "proposal_id": proposal_id,
            "outcome": outcome,
            "tally": tally,
        },
        created_at=ts,
    )
    conn.commit()
    return get_proposal_detail(conn, workspace_id, proposal_id)


def get_proposal_detail(conn: Any, workspace_id: str, proposal_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM governance_proposals WHERE workspace_id = ? AND proposal_id = ?",
        (workspace_id, proposal_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Proposal not found.")
    votes = [
        dict(r)
        for r in conn.execute(
            "SELECT vote_id, voter_user_id, choice, rationale, weight, created_at "
            "FROM governance_votes WHERE workspace_id = ? AND proposal_id = ? "
            "ORDER BY created_at ASC",
            (workspace_id, proposal_id),
        ).fetchall()
    ]
    decisions = [
        {**dict(r), "tally": json.loads(r["tally_json"] or "{}")}
        for r in conn.execute(
            "SELECT * FROM governance_decisions WHERE workspace_id = ? AND proposal_id = ? "
            "ORDER BY created_at ASC",
            (workspace_id, proposal_id),
        ).fetchall()
    ]
    return {
        **dict(row),
        "payload": json.loads(row["payload_json"] or "{}"),
        "votes": votes,
        "decisions": decisions,
    }


def list_proposals(conn: Any, workspace_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT proposal_id FROM governance_proposals "
        "WHERE workspace_id = ? ORDER BY created_at DESC",
        (workspace_id,),
    ).fetchall()
    return [get_proposal_detail(conn, workspace_id, str(r["proposal_id"])) for r in rows]


def list_decisions_history(conn: Any, workspace_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT d.*, p.title, p.proposal_type
        FROM governance_decisions d
        JOIN governance_proposals p ON p.proposal_id = d.proposal_id
        WHERE d.workspace_id = ?
        ORDER BY d.created_at DESC
        """,
        (workspace_id,),
    ).fetchall()
    return [{**dict(r), "tally": json.loads(r["tally_json"] or "{}")} for r in rows]


def list_public_civilization_directory(conn: Any) -> list[dict[str, Any]]:
    """Privacy-safe public projection — NEVER exposes emails, balances, missions, or audit data."""
    rows = conn.execute(
        """
        SELECT c.civilization_id, c.name, c.description, c.motto, c.banner_theme,
               COALESCE(cp.town_tier, 1) AS town_tier,
               (SELECT COUNT(*) FROM civilization_buildings b WHERE b.workspace_id = c.workspace_id)
                   AS building_count,
               (SELECT COUNT(*) FROM marketplace_listings l
                WHERE l.workspace_id = c.workspace_id
                  AND l.visibility = 'network_public' AND l.status = 'active')
                   AS public_listing_count
        FROM civilizations c
        LEFT JOIN cosmetic_progression cp ON cp.workspace_id = c.workspace_id
        WHERE c.visibility = 'public_directory' AND c.status = 'active'
        ORDER BY c.name ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def propose_collaboration(
    conn: Any,
    *,
    initiator_workspace_id: str,
    target_workspace_id: str,
    actor_user_id: str,
    scope: dict[str, Any],
) -> dict[str, Any]:
    if initiator_workspace_id == target_workspace_id:
        raise HTTPException(
            status_code=422, detail="Cannot propose collaboration with the same workspace."
        )
    init_settings = ensure_governance_settings(conn, initiator_workspace_id)
    if not init_settings["allow_inter_civ"]:
        raise HTTPException(
            status_code=403,
            detail="Enable allow_inter_civ in governance settings before proposing collaborations.",
        )
    target_civ = conn.execute(
        "SELECT visibility, status FROM civilizations WHERE workspace_id = ?",
        (target_workspace_id,),
    ).fetchone()
    if not target_civ or str(target_civ["status"]) != "active":
        raise HTTPException(status_code=404, detail="Target civilization not found.")
    if str(target_civ["visibility"]) == "private":
        raise HTTPException(
            status_code=403,
            detail="Target civilization is private and does not accept external proposals.",
        )
    target_settings = ensure_governance_settings(conn, target_workspace_id)
    if not target_settings["allow_inter_civ"]:
        raise HTTPException(
            status_code=403,
            detail="Target civilization has inter-civilization collaboration disabled.",
        )
    collab_id = f"col_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO inter_civ_collaborations (
            collab_id, initiator_workspace_id, target_workspace_id, scope_json,
            status, proposed_by, accepted_by, revoked_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'proposed', ?, NULL, NULL, ?, ?)
        """,
        (
            collab_id,
            initiator_workspace_id,
            target_workspace_id,
            json.dumps(scope, separators=(",", ":")),
            actor_user_id,
            ts,
            ts,
        ),
    )
    append_event(
        conn,
        "collab.proposed",
        f"user:{actor_user_id}",
        {
            "workspace_id": initiator_workspace_id,
            "target_workspace_id": target_workspace_id,
            "collab_id": collab_id,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_collab(conn, collab_id, initiator_workspace_id)


def _get_collab(conn: Any, collab_id: str, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT * FROM inter_civ_collaborations
        WHERE collab_id = ?
          AND (initiator_workspace_id = ? OR target_workspace_id = ?)
        """,
        (collab_id, workspace_id, workspace_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Collaboration not found.")
    return {**dict(row), "scope": json.loads(row["scope_json"] or "{}")}


def decide_collaboration(
    conn: Any,
    *,
    workspace_id: str,
    collab_id: str,
    actor_user_id: str,
    decision: str,
) -> dict[str, Any]:
    if decision not in ("accept", "reject", "revoke"):
        raise HTTPException(status_code=422, detail="decision must be accept, reject, or revoke.")
    row = conn.execute(
        "SELECT * FROM inter_civ_collaborations WHERE collab_id = ?", (collab_id,)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Collaboration not found.")
    init_ws = str(row["initiator_workspace_id"])
    tgt_ws = str(row["target_workspace_id"])
    if workspace_id not in (init_ws, tgt_ws):
        raise HTTPException(status_code=404, detail="Collaboration not found.")

    ts = utc_now_iso()
    if decision in ("accept", "reject"):
        if workspace_id != tgt_ws:
            raise HTTPException(
                status_code=403,
                detail="Only the target civilization can accept or reject a collaboration invite.",
            )
        if str(row["status"]) != "proposed":
            raise HTTPException(status_code=409, detail=f"Collaboration is {row['status']!r}.")
        new_status = "active" if decision == "accept" else "rejected"
        conn.execute(
            """
            UPDATE inter_civ_collaborations
            SET status = ?, accepted_by = ?, updated_at = ?
            WHERE collab_id = ?
            """,
            (new_status, actor_user_id, ts, collab_id),
        )
    else:
        conn.execute(
            """
            UPDATE inter_civ_collaborations
            SET status = 'revoked', revoked_by = ?, updated_at = ?
            WHERE collab_id = ?
            """,
            (actor_user_id, ts, collab_id),
        )
        new_status = "revoked"
    append_event(
        conn,
        f"collab.{new_status}",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "collab_id": collab_id, "status": new_status},
        created_at=ts,
    )
    conn.commit()
    return _get_collab(conn, collab_id, workspace_id)


def list_collaborations(conn: Any, workspace_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM inter_civ_collaborations
        WHERE initiator_workspace_id = ? OR target_workspace_id = ?
        ORDER BY updated_at DESC
        """,
        (workspace_id, workspace_id),
    ).fetchall()
    return [{**dict(r), "scope": json.loads(r["scope_json"] or "{}")} for r in rows]


def get_workspace_security_summary(conn: Any, workspace_id: str) -> dict[str, Any]:
    """Workspace-scoped security observability without leaking foreign private payloads."""
    chain = verify_chain(conn)
    ws = conn.execute(
        "SELECT status, emergency_stop FROM workspaces WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    rows = conn.execute(
        "SELECT event_type, payload_json FROM audit_log ORDER BY seq DESC LIMIT 500"
    ).fetchall()
    ws_counts: dict[str, int] = {
        "emergency_events": 0,
        "governance_events": 0,
        "marketplace_disputes": 0,
        "ledger_events": 0,
    }
    for r in rows:
        try:
            pl = json.loads(r["payload_json"] or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(pl, dict) or pl.get("workspace_id") != workspace_id:
            continue
        et = str(r["event_type"])
        if et.startswith("control."):
            ws_counts["emergency_events"] += 1
        elif et.startswith("governance."):
            ws_counts["governance_events"] += 1
        elif et.startswith("marketplace.dispute"):
            ws_counts["marketplace_disputes"] += 1
        elif et.startswith("resource."):
            ws_counts["ledger_events"] += 1

    rec_events = [
        {**dict(r), "checklist": json.loads(r["checklist_json"] or "{}")}
        for r in conn.execute(
            "SELECT * FROM emergency_recovery_events WHERE workspace_id = ? "
            "ORDER BY created_at DESC LIMIT 20",
            (workspace_id,),
        ).fetchall()
    ]
    return {
        "workspace_id": workspace_id,
        "workspace_status": str(ws["status"]),
        "emergency_stop": bool(ws["emergency_stop"]),
        "audit_chain_ok": chain.ok,
        "audit_entry_count": chain.count,
        "audit_head_hash": chain.head_hash,
        "workspace_event_counts": ws_counts,
        "recovery_history": rec_events,
    }


def controlled_emergency_resume(
    conn: Any,
    *,
    workspace_id: str,
    actor_user_id: str,
    reason: str,
    checklist: dict[str, bool],
) -> dict[str, Any]:
    """Resume workspace only after required safety checklist items & intact audit chain."""
    settings = ensure_governance_settings(conn, workspace_id)
    if not reason.strip():
        raise HTTPException(status_code=422, detail="Recovery reason is required.")
    chain = verify_chain(conn)
    if settings["emergency_recovery_checklist_required"]:
        required = ("audit_reviewed", "no_active_threats", "operator_acknowledged")
        missing = [k for k in required if not bool(checklist.get(k))]
        if missing:
            raise HTTPException(
                status_code=409,
                detail=f"Recovery checklist incomplete: missing {', '.join(missing)}.",
            )
        if not chain.ok:
            raise HTTPException(
                status_code=409,
                detail="Cannot complete recovery while audit hash chain check fails.",
            )
    ts = utc_now_iso()
    conn.execute(
        "UPDATE workspaces SET status = 'active', emergency_stop = 0, updated_at = ? "
        "WHERE workspace_id = ?",
        (ts, workspace_id),
    )
    event_id = f"rec_{secrets.token_hex(6)}"
    conn.execute(
        """
        INSERT INTO emergency_recovery_events (
            event_id, workspace_id, action, actor_user_id, checklist_json, reason, created_at
        ) VALUES (?, ?, 'resumed', ?, ?, ?, ?)
        """,
        (
            event_id,
            workspace_id,
            actor_user_id,
            json.dumps({**checklist, "audit_ok": chain.ok}),
            reason.strip()[:300],
            ts,
        ),
    )
    append_event(
        conn,
        "control.workspace_resumed",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "recovery_event_id": event_id, "reason": reason[:160]},
        created_at=ts,
    )
    conn.commit()
    return {
        "workspace_id": workspace_id,
        "status": "active",
        "emergency_stop": False,
        "recovery_event_id": event_id,
        "audit_chain_ok": chain.ok,
    }
