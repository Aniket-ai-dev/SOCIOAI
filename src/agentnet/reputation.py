"""Receipt-backed Beta reputation engine with asymmetric penalty, decay, and pair damping."""

from __future__ import annotations

import json
import math
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from agentnet.audit import append_event
from agentnet.config import Settings
from agentnet.db import is_postgres, parse_iso, utc_now, utc_now_iso
from agentnet.identity import IdentityError, sign_receipt_payload, verify_receipt_signature

_PG_REP_SEQ_LOCK_ID = 741930


class ReputationError(ValueError):
    """Domain error carrying an HTTP status code."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _lock_reputation_updates(conn: Any) -> None:
    if is_postgres(conn):
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_REP_SEQ_LOCK_ID,))


def _next_rep_event_seq(conn: Any) -> int:
    _lock_reputation_updates(conn)
    row = conn.execute("SELECT MAX(event_seq) AS max_seq FROM reputation_events").fetchone()
    if not row or row["max_seq"] is None:
        return 1
    return int(row["max_seq"]) + 1


def beta_mean(alpha: float, beta: float) -> float:
    return alpha / (alpha + beta)


def beta_std(alpha: float, beta: float) -> float:
    total = alpha + beta
    var = (alpha * beta) / ((total * total) * (total + 1.0))
    return math.sqrt(max(0.0, var))


def beta_lcb(alpha: float, beta: float, z: float) -> float:
    raw = beta_mean(alpha, beta) - z * beta_std(alpha, beta)
    return max(0.0, min(1.0, raw))


def apply_decay(
    alpha: float,
    beta: float,
    last_updated_at: str,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> tuple[float, float]:
    """Exponentially decay (alpha, beta) back toward the neutral prior."""
    current = now or utc_now()
    elapsed_hours = (current - parse_iso(last_updated_at)).total_seconds() / 3600.0
    if elapsed_hours <= 0.0:
        return alpha, beta
    factor = 0.5 ** (elapsed_hours / settings.decay_half_life_hours)
    new_alpha = settings.prior_alpha + (alpha - settings.prior_alpha) * factor
    new_beta = settings.prior_beta + (beta - settings.prior_beta) * factor
    return new_alpha, new_beta


def owner_pair_weight(
    conn: sqlite3.Connection,
    owner_a: str,
    owner_b: str,
    settings: Settings,
    *,
    exclude_task_id: str | None = None,
    now: datetime | None = None,
) -> tuple[float, int]:
    """Compute diminishing-returns damping weight for repeated interactions between two owners."""
    cutoff = utc_now_iso((now or utc_now()) - timedelta(hours=settings.owner_pair_window_hours))
    if exclude_task_id is not None:
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT task_id) AS cnt
            FROM task_receipts
            WHERE outcome = 'pass'
              AND issued_at >= ?
              AND task_id != ?
              AND (
                  (owner_id = ? AND partner_owner_id = ?)
                  OR (owner_id = ? AND partner_owner_id = ?)
              )
            """,
            (cutoff, exclude_task_id, owner_a, owner_b, owner_b, owner_a),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT task_id) AS cnt
            FROM task_receipts
            WHERE outcome = 'pass'
              AND issued_at >= ?
              AND (
                  (owner_id = ? AND partner_owner_id = ?)
                  OR (owner_id = ? AND partner_owner_id = ?)
              )
            """,
            (cutoff, owner_a, owner_b, owner_b, owner_a),
        ).fetchone()
    review_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM peer_reviews pr
        JOIN agents ar ON ar.agent_id = pr.reviewer_id
        JOIN agents asu ON asu.agent_id = pr.subject_id
        WHERE pr.created_at >= ?
          AND pr.rating = 1
          AND pr.effective_weight > 0
          AND (
              (ar.owner_id = ? AND asu.owner_id = ?)
              OR (ar.owner_id = ? AND asu.owner_id = ?)
          )
        """,
        (cutoff, owner_a, owner_b, owner_b, owner_a),
    ).fetchone()
    pair_count = int(row["cnt"]) + int(review_row["cnt"])
    weight = 1.0 / (1.0 + settings.owner_pair_damping_k * pair_count)
    return weight, pair_count


def reviewer_weight(reviewer_lcb_val: float, settings: Settings) -> float:
    """Map reviewer LCB reputation to bounded vote weight."""
    return max(settings.reviewer_weight_floor, min(settings.reviewer_weight_cap, reviewer_lcb_val))


def _canonical_receipt_body(row_or_dict: dict[str, Any]) -> dict[str, Any]:
    return {
        "receipt_id": row_or_dict["receipt_id"],
        "task_id": row_or_dict["task_id"],
        "agent_id": row_or_dict["agent_id"],
        "role": row_or_dict["role"],
        "owner_id": row_or_dict["owner_id"],
        "partner_owner_id": row_or_dict["partner_owner_id"],
        "outcome": row_or_dict["outcome"],
        "output_sha256": row_or_dict["output_sha256"],
        "issued_at": row_or_dict["issued_at"],
    }


def issue_signed_receipt(
    conn: sqlite3.Connection,
    *,
    server_private_key: Ed25519PrivateKey,
    task_id: str,
    agent_id: str,
    role: str,
    owner_id: str,
    partner_owner_id: str | None,
    outcome: str,
    output_sha256: str,
    verifier_details: dict[str, Any],
    workspace_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create and Ed25519-sign a task receipt authorizing a reputation update."""
    receipt_id = f"rcpt_{secrets.token_hex(8)}"
    issued_at = utc_now_iso(now)
    record = {
        "receipt_id": receipt_id,
        "task_id": task_id,
        "agent_id": agent_id,
        "role": role,
        "owner_id": owner_id,
        "partner_owner_id": partner_owner_id,
        "outcome": outcome,
        "output_sha256": output_sha256,
        "issued_at": issued_at,
    }
    sig_b64 = sign_receipt_payload(server_private_key, _canonical_receipt_body(record))
    conn.execute(
        """
        INSERT INTO task_receipts (
            receipt_id, task_id, agent_id, role, owner_id, partner_owner_id,
            outcome, output_sha256, verifier_json, issued_at, server_sig_b64
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            task_id,
            agent_id,
            role,
            owner_id,
            partner_owner_id,
            outcome,
            output_sha256,
            json.dumps(verifier_details),
            issued_at,
            sig_b64,
        ),
    )
    audit_payload: dict[str, Any] = {
        "receipt_id": receipt_id,
        "task_id": task_id,
        "agent_id": agent_id,
        "outcome": outcome,
    }
    if workspace_id is not None:
        audit_payload["workspace_id"] = workspace_id
    append_event(
        conn,
        "receipt.issued",
        "server",
        audit_payload,
        created_at=issued_at,
    )
    conn.commit()
    return {**record, "verifier_details": verifier_details, "server_sig_b64": sig_b64}


def apply_receipt_to_reputation(
    conn: sqlite3.Connection,
    *,
    receipt_id: str,
    server_pubkey: Ed25519PublicKey,
    settings: Settings,
    workspace_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Update an agent's Beta reputation strictly from a verified server-signed receipt."""
    rcpt = conn.execute(
        "SELECT * FROM task_receipts WHERE receipt_id = ?",
        (receipt_id,),
    ).fetchone()
    if not rcpt:
        raise ReputationError(404, f"Receipt {receipt_id!r} not found.")

    body = _canonical_receipt_body(dict(rcpt))
    try:
        verify_receipt_signature(server_pubkey, body, str(rcpt["server_sig_b64"]))
    except IdentityError as exc:
        raise ReputationError(403, f"Receipt signature invalid: {exc}") from exc

    # Serialize concurrent read-modify-write + event_seq + timestamp on Postgres.
    _lock_reputation_updates(conn)

    already = conn.execute(
        "SELECT 1 FROM reputation_events WHERE receipt_id = ? AND reviewer_id IS NULL",
        (receipt_id,),
    ).fetchone()
    if already:
        raise ReputationError(409, f"Receipt {receipt_id!r} was already applied to reputation.")

    agent_id = str(rcpt["agent_id"])
    state = conn.execute(
        "SELECT * FROM reputation_state WHERE agent_id = ?", (agent_id,)
    ).fetchone()
    if not state:
        raise ReputationError(404, f"Reputation state missing for {agent_id!r}.")

    alpha, beta = apply_decay(
        float(state["alpha"]),
        float(state["beta"]),
        str(state["last_updated_at"]),
        settings,
        now=now,
    )
    passes = int(state["verified_passes"])
    failures = int(state["verified_failures"])
    outcome = str(rcpt["outcome"])
    owner_id = str(rcpt["owner_id"])
    partner_owner_id = str(rcpt["partner_owner_id"]) if rcpt["partner_owner_id"] else None

    delta_alpha = 0.0
    delta_beta = 0.0
    eff_weight = 1.0
    reason = f"receipt:{outcome}"

    if outcome == "pass":
        if partner_owner_id and partner_owner_id == owner_id:
            eff_weight = 0.0
            reason = "receipt:pass (same-owner task blocked from farming)"
        elif partner_owner_id:
            eff_weight, pair_cnt = owner_pair_weight(
                conn,
                owner_id,
                partner_owner_id,
                settings,
                exclude_task_id=str(rcpt["task_id"]),
                now=now,
            )
            reason = f"receipt:pass (owner-pair damping={eff_weight:.3f}, prior_pair={pair_cnt})"
        delta_alpha = settings.reward_alpha * eff_weight
        passes += 1
    elif outcome == "wrong_answer":
        delta_beta = settings.penalty_beta_wrong_answer
        failures += 1
    elif outcome == "malformed":
        delta_beta = settings.penalty_beta_malformed
        failures += 1
    elif outcome == "canary_fail":
        delta_beta = settings.penalty_beta_canary_fail
        failures += 1
    elif outcome == "timeout":
        # Unreachable endpoint / live AgentCard timeout lowers reliability LCB naturally.
        delta_beta = settings.penalty_beta_unreachable
        failures += 1
        reason = "receipt:timeout (endpoint unreachable or live AgentCard check failed)"
    else:
        # cancelled is neutral (human stop never wrecks trust)
        eff_weight = 0.0

    new_alpha = alpha + delta_alpha
    new_beta = beta + delta_beta
    new_mean = beta_mean(new_alpha, new_beta)
    new_lcb = beta_lcb(new_alpha, new_beta, settings.lcb_z)
    ts = utc_now_iso(now)

    conn.execute(
        """
        UPDATE reputation_state
        SET alpha = ?, beta = ?, last_updated_at = ?, verified_passes = ?, verified_failures = ?
        WHERE agent_id = ?
        """,
        (new_alpha, new_beta, ts, passes, failures, agent_id),
    )
    event_id = f"rep_{secrets.token_hex(8)}"
    event_seq = _next_rep_event_seq(conn)
    conn.execute(
        """
        INSERT INTO reputation_events (
            event_id, agent_id, receipt_id, reviewer_id,
            delta_alpha, delta_beta, effective_weight, reason,
            alpha_after, beta_after, mean_after, lcb_after, created_at, event_seq
        ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            agent_id,
            receipt_id,
            delta_alpha,
            delta_beta,
            eff_weight,
            reason,
            new_alpha,
            new_beta,
            new_mean,
            new_lcb,
            ts,
            event_seq,
        ),
    )
    rep_audit: dict[str, Any] = {
        "event_id": event_id,
        "receipt_id": receipt_id,
        "outcome": outcome,
        "delta_alpha": round(delta_alpha, 4),
        "delta_beta": round(delta_beta, 4),
        "mean_after": round(new_mean, 4),
        "lcb_after": round(new_lcb, 4),
        "reason": reason,
    }
    if workspace_id is not None:
        rep_audit["workspace_id"] = workspace_id
    append_event(
        conn,
        "reputation.updated",
        agent_id,
        rep_audit,
        created_at=ts,
    )
    conn.commit()
    return {
        "event_id": event_id,
        "agent_id": agent_id,
        "receipt_id": receipt_id,
        "outcome": outcome,
        "delta_alpha": round(delta_alpha, 4),
        "delta_beta": round(delta_beta, 4),
        "effective_weight": round(eff_weight, 4),
        "alpha_after": round(new_alpha, 4),
        "beta_after": round(new_beta, 4),
        "mean_after": round(new_mean, 4),
        "lcb_after": round(new_lcb, 4),
        "reason": reason,
    }


def submit_peer_review(
    conn: sqlite3.Connection,
    *,
    task_id: str,
    reviewer_id: str,
    subject_id: str,
    rating: int,
    comment: str,
    server_pubkey: Ed25519PublicKey,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Process a signed peer review gated on verified receipts, owner independence, & damping."""
    if rating not in (-1, 1):
        raise ReputationError(400, "rating must be 1 or -1.")
    if reviewer_id == subject_id:
        raise ReputationError(403, "Self-reviews are forbidden.")

    rev_agent = conn.execute(
        "SELECT agent_id, owner_id, status FROM agents WHERE agent_id = ?", (reviewer_id,)
    ).fetchone()
    sub_agent = conn.execute(
        "SELECT agent_id, owner_id, status FROM agents WHERE agent_id = ?", (subject_id,)
    ).fetchone()
    if not rev_agent or not sub_agent:
        raise ReputationError(404, "Reviewer or subject agent not found.")
    if str(rev_agent["owner_id"]) == str(sub_agent["owner_id"]):
        raise ReputationError(
            403,
            f"Same-owner review blocked ({rev_agent['owner_id']} owns both agents — Sybil).",
        )

    # Require verified server-signed receipts for BOTH participants on this real task.
    rev_rcpt = conn.execute(
        "SELECT * FROM task_receipts WHERE task_id = ? AND agent_id = ? LIMIT 1",
        (task_id, reviewer_id),
    ).fetchone()
    sub_rcpt = conn.execute(
        "SELECT * FROM task_receipts WHERE task_id = ? AND agent_id = ? LIMIT 1",
        (task_id, subject_id),
    ).fetchone()
    if not rev_rcpt or not sub_rcpt:
        raise ReputationError(
            403,
            "Review rejected: no verified receipt proves both agents completed this task together.",
        )

    for rcpt in (rev_rcpt, sub_rcpt):
        try:
            verify_receipt_signature(
                server_pubkey, _canonical_receipt_body(dict(rcpt)), str(rcpt["server_sig_b64"])
            )
        except IdentityError as exc:
            raise ReputationError(403, f"Forged or invalid receipt signature: {exc}") from exc

    # Serialize concurrent peer-review duplicate checks, state updates, and event_seq on Postgres.
    _lock_reputation_updates(conn)

    dup = conn.execute(
        "SELECT 1 FROM peer_reviews WHERE task_id = ? AND reviewer_id = ? AND subject_id = ?",
        (task_id, reviewer_id, subject_id),
    ).fetchone()
    if dup:
        raise ReputationError(409, "Duplicate review for this (task, reviewer, subject) tuple.")

    if rating == 1 and str(sub_rcpt["outcome"]) != "pass":
        raise ReputationError(
            403,
            f"Positive review cannot override failed verifier outcome ({sub_rcpt['outcome']}).",
        )

    rev_state = conn.execute(
        "SELECT * FROM reputation_state WHERE agent_id = ?", (reviewer_id,)
    ).fetchone()
    sub_state = conn.execute(
        "SELECT * FROM reputation_state WHERE agent_id = ?", (subject_id,)
    ).fetchone()
    rev_a, rev_b = apply_decay(
        float(rev_state["alpha"]),
        float(rev_state["beta"]),
        str(rev_state["last_updated_at"]),
        settings,
        now=now,
    )
    sub_a, sub_b = apply_decay(
        float(sub_state["alpha"]),
        float(sub_state["beta"]),
        str(sub_state["last_updated_at"]),
        settings,
        now=now,
    )
    mean_before = beta_mean(sub_a, sub_b)
    lcb_before = beta_lcb(sub_a, sub_b, settings.lcb_z)

    rev_lcb_val = beta_lcb(rev_a, rev_b, settings.lcb_z)
    w_rev = reviewer_weight(rev_lcb_val, settings)
    w_pair, pair_count = owner_pair_weight(
        conn, str(rev_agent["owner_id"]), str(sub_agent["owner_id"]), settings, now=now
    )
    eff_weight = settings.review_bonus_scale * w_rev * w_pair
    delta_alpha = eff_weight if rating == 1 else 0.0
    delta_beta = eff_weight if rating == -1 else 0.0

    new_a = sub_a + delta_alpha
    new_b = sub_b + delta_beta
    mean_after = beta_mean(new_a, new_b)
    lcb_after = beta_lcb(new_a, new_b, settings.lcb_z)
    ts = utc_now_iso(now)

    review_id = f"rev_{secrets.token_hex(8)}"
    conn.execute(
        """
        INSERT INTO peer_reviews (
            review_id, task_id, reviewer_id, subject_id,
            rating, comment, effective_weight, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (review_id, task_id, reviewer_id, subject_id, rating, comment[:500], eff_weight, ts),
    )
    conn.execute(
        """
        UPDATE reputation_state
        SET alpha = ?, beta = ?, last_updated_at = ?
        WHERE agent_id = ?
        """,
        (new_a, new_b, ts, subject_id),
    )
    reason = (
        f"peer_review:{rating:+d} (rev_w={w_rev:.3f}, pair_damp={w_pair:.3f}, "
        f"prior_pair={pair_count}, scale={settings.review_bonus_scale})"
    )
    event_id = f"rep_{secrets.token_hex(8)}"
    event_seq = _next_rep_event_seq(conn)
    conn.execute(
        """
        INSERT INTO reputation_events (
            event_id, agent_id, receipt_id, reviewer_id,
            delta_alpha, delta_beta, effective_weight, reason,
            alpha_after, beta_after, mean_after, lcb_after, created_at, event_seq
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            subject_id,
            str(sub_rcpt["receipt_id"]),
            reviewer_id,
            delta_alpha,
            delta_beta,
            eff_weight,
            reason,
            new_a,
            new_b,
            mean_after,
            lcb_after,
            ts,
            event_seq,
        ),
    )
    append_event(
        conn,
        "review.accepted",
        reviewer_id,
        {
            "review_id": review_id,
            "task_id": task_id,
            "subject_id": subject_id,
            "rating": rating,
            "effective_weight": round(eff_weight, 4),
            "mean_before": round(mean_before, 4),
            "mean_after": round(mean_after, 4),
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "review_id": review_id,
        "task_id": task_id,
        "reviewer_id": reviewer_id,
        "subject_id": subject_id,
        "rating": rating,
        "reviewer_weight": round(w_rev, 4),
        "owner_pair_damping": round(w_pair, 4),
        "prior_pair_count": pair_count,
        "effective_weight": round(eff_weight, 4),
        "mean_before": round(mean_before, 4),
        "mean_after": round(mean_after, 4),
        "lcb_before": round(lcb_before, 4),
        "lcb_after": round(lcb_after, 4),
        "reason": reason,
    }


def get_reputation_history(conn: Any, agent_id: str, limit: int = 100) -> list[dict[str, Any]]:
    """Fetch chronological reputation events for charts and audits (SQLite & Postgres safe)."""
    rows = conn.execute(
        """
        SELECT event_id, agent_id, receipt_id, reviewer_id,
               delta_alpha, delta_beta, effective_weight, reason,
               alpha_after, beta_after, mean_after, lcb_after, created_at
        FROM reputation_events
        WHERE agent_id = ?
        ORDER BY created_at ASC, event_seq ASC, event_id ASC
        LIMIT ?
        """,
        (agent_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]
