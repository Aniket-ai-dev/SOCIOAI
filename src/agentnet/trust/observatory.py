"""Read-only Trust Observatory aggregations, score explanations, and live signature checks.

Strictly reuses authoritative AgentNet tables (`agents`, `reputation_state`,
`reputation_events`, `task_receipts`, `peer_reviews`, `decision_logs`, `audit_log`,
`missions`, `mission_task_links`, `mission_stages`, `mission_artifacts`) and existing
Beta/crypto functions. Never creates a second reputation engine and never invents data.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException

from agentnet.audit import is_public_audit_record, verify_chain
from agentnet.config import Settings
from agentnet.db import utc_now
from agentnet.identity import (
    IdentityError,
    pubkey_from_b64,
    sha256_hex,
    verify_receipt_signature,
)
from agentnet.registry import get_agent_profile
from agentnet.reputation import (
    _canonical_receipt_body,
    apply_decay,
    beta_lcb,
    beta_mean,
    beta_std,
    get_reputation_history,
)


def _confidence_tier(verified_total: int) -> str:
    if verified_total >= 10:
        return "established"
    if verified_total >= 3:
        return "developing"
    return "unproven"


def _ensure_agent_granted(conn: Any, workspace_id: str, agent_id: str) -> str:
    row = conn.execute(
        """
        SELECT access_level FROM workspace_agent_access
        WHERE workspace_id = ? AND agent_id = ?
        """,
        (workspace_id, agent_id),
    ).fetchone()
    if not row:
        raise HTTPException(
            status_code=404,
            detail=f"Agent {agent_id!r} is not granted to workspace {workspace_id!r}.",
        )
    return str(row["access_level"])


def _list_granted_agent_ids(conn: Any, workspace_id: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT agent_id FROM workspace_agent_access
        WHERE workspace_id = ?
        ORDER BY agent_id ASC
        """,
        (workspace_id,),
    ).fetchall()
    return [str(r["agent_id"]) for r in rows]


def _recent_streak(history: list[dict[str, Any]]) -> dict[str, Any]:
    if not history:
        return {"kind": "none", "count": 0}
    streak_kind = "pass" if float(history[-1].get("delta_beta") or 0) == 0.0 else "penalty"
    count = 0
    for ev in reversed(history):
        is_penalty = float(ev.get("delta_beta") or 0) > 0.0
        ev_kind = "penalty" if is_penalty else "pass"
        if ev_kind != streak_kind:
            break
        count += 1
    return {"kind": streak_kind, "count": count}


def build_nova_explanation(kind: str, payload: dict[str, Any]) -> str:
    """Strictly deterministic NOVA explanation grounded only in authoritative DB fields."""
    if kind == "overview":
        audit_ok = bool(payload.get("audit_ok"))
        agents_n = int(payload.get("agent_count", 0))
        rcpts_n = int(payload.get("receipt_count", 0))
        fail_n = int(payload.get("failed_count", 0))
        chain_txt = "intact" if audit_ok else "FLAGGED for review"
        return (
            f"Showing {agents_n} granted agent(s) and {rcpts_n} workspace-scoped "
            f"signed receipt(s). The SHA-256 audit chain is {chain_txt}. "
            f"{fail_n} failed verification or limited-capability item(s) recorded."
        )
    if kind == "agent":
        name = str(payload.get("name", "Agent"))
        mean = float(payload.get("mean", 0.5))
        lcb = float(payload.get("lcb", 0.0))
        passes = int(payload.get("verified_passes", 0))
        failures = int(payload.get("verified_failures", 0))
        tier = str(payload.get("confidence_tier", "unproven"))
        z = float(payload.get("lcb_z", 1.28))
        return (
            f"{name} holds Beta mean {mean:.3f} and lower confidence bound {lcb:.3f} (z={z:.2f}) "
            f"from {passes} verified pass(es) and {failures} verified failure(s). "
            f"Sample confidence is '{tier}' because LCB stays conservative until more signed "
            "receipts accumulate. Cosmetic XP never affects this score."
        )
    if kind == "receipt":
        valid = bool(payload.get("signature_valid"))
        outcome = str(payload.get("outcome", "unknown"))
        rid = str(payload.get("receipt_id", ""))
        if valid:
            return (
                f"Ed25519 signature check PASSED for receipt {rid} (outcome: '{outcome}'). "
                "The canonical JCS payload matches the server signing key."
            )
        return (
            f"Ed25519 signature check FAILED for receipt {rid}. "
            "Do not trust this record until the tampering or key mismatch is investigated."
        )
    return "All Trust Observatory metrics are derived strictly from authoritative database records."


def explain_reputation_score(
    profile: dict[str, Any],
    settings: Settings,
    history: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute transparent Beta posterior formula breakdown from authoritative reputation_state."""
    rep = profile["reputation"]
    alpha_raw = float(rep["alpha"])
    beta_raw = float(rep["beta"])
    last_updated = str(rep["last_updated_at"])
    alpha_eff, beta_eff = apply_decay(alpha_raw, beta_raw, last_updated, settings, now=utc_now())
    mean_now = beta_mean(alpha_raw, beta_raw)
    std_now = beta_std(alpha_raw, beta_raw)
    lcb_now = beta_lcb(alpha_raw, beta_raw, settings.lcb_z)
    mean_decayed = beta_mean(alpha_eff, beta_eff)
    lcb_decayed = beta_lcb(alpha_eff, beta_eff, settings.lcb_z)

    passes = int(rep["verified_passes"])
    failures = int(rep["verified_failures"])
    total = passes + failures
    review_events = [e for e in history if e.get("reviewer_id")]
    damped_blocks = [e for e in history if "same-owner" in str(e.get("reason", "")).lower()]
    return {
        "formula": "mean = alpha / (alpha + beta); lcb = clamp(mean - z * std, 0, 1)",
        "prior_alpha": settings.prior_alpha,
        "prior_beta": settings.prior_beta,
        "alpha": round(alpha_raw, 4),
        "beta": round(beta_raw, 4),
        "mean": round(mean_now, 4),
        "std": round(std_now, 4),
        "lcb_z": settings.lcb_z,
        "lcb": round(lcb_now, 4),
        "alpha_decayed": round(alpha_eff, 4),
        "beta_decayed": round(beta_eff, 4),
        "mean_decayed": round(mean_decayed, 4),
        "lcb_decayed": round(lcb_decayed, 4),
        "verified_passes": passes,
        "verified_failures": failures,
        "pass_rate": round(passes / total, 4) if total > 0 else None,
        "confidence_tier": _confidence_tier(total),
        "recent_streak": _recent_streak(history),
        "peer_review_count": len(review_events),
        "same_owner_blocked_count": len(damped_blocks),
        "policy_weights": {
            "reward_alpha": settings.reward_alpha,
            "penalty_beta_wrong_answer": settings.penalty_beta_wrong_answer,
            "penalty_beta_malformed": settings.penalty_beta_malformed,
            "penalty_beta_canary_fail": settings.penalty_beta_canary_fail,
            "penalty_beta_unreachable": settings.penalty_beta_unreachable,
            "decay_half_life_hours": settings.decay_half_life_hours,
            "owner_pair_damping_k": settings.owner_pair_damping_k,
        },
        "factors": [
            f"Started at neutral prior Beta({settings.prior_alpha}, "
            f"{settings.prior_beta}) -> μ=0.500",
            f"Recorded {passes} verified pass receipt(s) and "
            f"{failures} verified failure receipt(s)",
            f"Applied {len(review_events)} damped peer review event(s)",
            f"Blocked {len(damped_blocks)} same-owner pass(es) from farming reputation",
        ],
    }


def _receipt_row_to_summary(row: Any) -> dict[str, Any]:
    return {
        "receipt_id": str(row["receipt_id"]),
        "task_id": str(row["task_id"]),
        "mission_id": str(row["mission_id"]),
        "mission_title": str(row["mission_title"]),
        "agent_id": str(row["agent_id"]),
        "role": str(row["role"]),
        "owner_id": str(row["owner_id"]),
        "partner_owner_id": row["partner_owner_id"],
        "outcome": str(row["outcome"]),
        "output_sha256": str(row["output_sha256"]),
        "issued_at": str(row["issued_at"]),
    }


def list_workspace_receipts(
    conn: Any,
    workspace_id: str,
    *,
    agent_id: str | None = None,
    outcome: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List receipts strictly linked to missions owned by `workspace_id`."""
    clauses = ["m.workspace_id = ?"]
    params: list[Any] = [workspace_id]
    if agent_id:
        clauses.append("r.agent_id = ?")
        params.append(agent_id)
    if outcome:
        clauses.append("r.outcome = ?")
        params.append(outcome)
    params.append(limit)
    where = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT r.receipt_id, r.task_id, r.agent_id, r.role, r.owner_id,
               r.partner_owner_id, r.outcome, r.output_sha256, r.issued_at,
               m.mission_id, m.title AS mission_title
        FROM task_receipts r
        JOIN mission_task_links mtl ON mtl.task_id = r.task_id
        JOIN missions m ON m.mission_id = mtl.mission_id
        WHERE {where}
        ORDER BY r.issued_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [_receipt_row_to_summary(r) for r in rows]


def _fetch_scoped_receipt_row(conn: Any, workspace_id: str, receipt_id: str) -> Any:
    row = conn.execute(
        """
        SELECT r.*, m.mission_id, m.title AS mission_title, m.workspace_id
        FROM task_receipts r
        JOIN mission_task_links mtl ON mtl.task_id = r.task_id
        JOIN missions m ON m.mission_id = mtl.mission_id
        WHERE r.receipt_id = ? AND m.workspace_id = ?
        LIMIT 1
        """,
        (receipt_id, workspace_id),
    ).fetchone()
    if not row:
        raise HTTPException(
            status_code=404,
            detail=f"Receipt {receipt_id!r} not found in this workspace.",
        )
    return row


def get_receipt_detail(conn: Any, workspace_id: str, receipt_id: str) -> dict[str, Any]:
    row = _fetch_scoped_receipt_row(conn, workspace_id, receipt_id)
    return {
        **_receipt_row_to_summary(row),
        "verifier_details": json.loads(row["verifier_json"] or "{}"),
        "server_sig_b64": str(row["server_sig_b64"]),
        "canonical_body": _canonical_receipt_body(dict(row)),
    }


def verify_receipt_record(
    conn: Any,
    workspace_id: str,
    receipt_id: str,
    server_pubkey_b64: str,
) -> dict[str, Any]:
    """Recompute canonical receipt payload and verify its Ed25519 signature live."""
    row = _fetch_scoped_receipt_row(conn, workspace_id, receipt_id)
    body = _canonical_receipt_body(dict(row))
    sig_valid = False
    error_reason: str | None = None
    try:
        pub = pubkey_from_b64(server_pubkey_b64)
        verify_receipt_signature(pub, body, str(row["server_sig_b64"]))
        sig_valid = True
    except IdentityError as exc:
        error_reason = str(exc)

    payload = {
        "receipt_id": str(row["receipt_id"]),
        "task_id": str(row["task_id"]),
        "mission_id": str(row["mission_id"]),
        "agent_id": str(row["agent_id"]),
        "outcome": str(row["outcome"]),
        "output_sha256": str(row["output_sha256"]),
        "signature_valid": sig_valid,
        "server_pubkey_b64": server_pubkey_b64,
        "canonical_body": body,
        "verifier_details": json.loads(row["verifier_json"] or "{}"),
        "error": error_reason,
    }
    payload["nova_explanation"] = build_nova_explanation("receipt", payload)
    return payload


def list_workspace_missions_trust(
    conn: Any, workspace_id: str, *, limit: int = 40
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.mission_id, m.title, m.task_type, m.risk_level, m.status,
               m.verification_profile, m.created_at, m.started_at, m.finished_at,
               m.error_text, m.result_json
        FROM missions m
        WHERE m.workspace_id = ?
        ORDER BY m.created_at DESC
        LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        mid = str(r["mission_id"])
        rcpt_cnt = int(
            conn.execute(
                """
                SELECT COUNT(*) AS c
                FROM task_receipts tr
                JOIN mission_task_links mtl ON mtl.task_id = tr.task_id
                WHERE mtl.mission_id = ?
                """,
                (mid,),
            ).fetchone()["c"]
        )
        art_cnt = int(
            conn.execute(
                "SELECT COUNT(*) AS c FROM mission_artifacts "
                "WHERE mission_id = ? AND workspace_id = ?",
                (mid, workspace_id),
            ).fetchone()["c"]
        )
        result_obj = json.loads(r["result_json"]) if r["result_json"] else {}
        ver = result_obj.get("verification") if isinstance(result_obj, dict) else None
        out.append(
            {
                "mission_id": mid,
                "title": str(r["title"]),
                "task_type": str(r["task_type"]),
                "risk_level": str(r["risk_level"]),
                "status": str(r["status"]),
                "verification_profile": str(r["verification_profile"]),
                "verification_status": ver.get("status") if isinstance(ver, dict) else None,
                "receipt_count": rcpt_cnt,
                "artifact_count": art_cnt,
                "error_text": r["error_text"],
                "created_at": str(r["created_at"]),
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
            }
        )
    return out


def get_workspace_mission_evidence(
    conn: Any,
    workspace_id: str,
    mission_id: str,
    server_pubkey_b64: str,
) -> dict[str, Any]:
    """Return full mission stages, hash-checked artifacts, signed receipts, and LCB decisions."""
    m_row = conn.execute(
        "SELECT * FROM missions WHERE mission_id = ? AND workspace_id = ?",
        (mission_id, workspace_id),
    ).fetchone()
    if not m_row:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id!r} not found.")

    stages = [
        {
            "stage_id": str(r["stage_id"]),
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
        for r in conn.execute(
            "SELECT * FROM mission_stages WHERE mission_id = ? ORDER BY stage_order ASC",
            (mission_id,),
        ).fetchall()
    ]

    artifacts: list[dict[str, Any]] = []
    for ar in conn.execute(
        """
        SELECT * FROM mission_artifacts
        WHERE mission_id = ? AND workspace_id = ?
        ORDER BY created_at ASC
        """,
        (mission_id, workspace_id),
    ).fetchall():
        inline = ar["inline_content"]
        stored_hash = str(ar["content_hash"] or "").strip()
        storage_backend = str(ar["storage_backend"] or "inline_db")
        try:
            metadata = json.loads(ar["metadata_json"] or "{}")
            metadata_ok = True
        except json.JSONDecodeError:
            metadata = {}
            metadata_ok = False

        if not stored_hash or len(stored_hash) != 64:
            computed_hash = ""
            integrity_ok: bool | None = None
            integrity_status = "unverifiable"
            integrity_reason = "Stored SHA-256 digest is missing or malformed."
        elif inline is not None:
            computed_hash = sha256_hex(str(inline).encode("utf-8"))
            if computed_hash == stored_hash:
                integrity_ok = True
                integrity_status = "verified" if metadata_ok else "unverifiable"
                integrity_reason = (
                    "Computed SHA-256 matches stored artifact digest."
                    if metadata_ok
                    else "Digest matches bytes, but artifact metadata JSON is corrupt."
                )
                if not metadata_ok:
                    integrity_ok = None
            else:
                integrity_ok = False
                integrity_status = "tampered"
                integrity_reason = (
                    "Computed SHA-256 does NOT match stored digest (artifact content altered)."
                )
        else:
            computed_hash = ""
            integrity_ok = None
            integrity_status = "unverifiable"
            integrity_reason = (
                f"Backend '{storage_backend}' stores bytes externally; "
                "inline digest check cannot be performed here."
            )
        artifacts.append(
            {
                "artifact_id": str(ar["artifact_id"]),
                "artifact_type": str(ar["artifact_type"]),
                "title": str(ar["title"]),
                "storage_backend": storage_backend,
                "storage_key": str(ar["storage_key"]),
                "content_hash": stored_hash,
                "computed_hash": computed_hash or None,
                "integrity_ok": integrity_ok,
                "integrity_status": integrity_status,
                "integrity_reason": integrity_reason,
                "content": inline,
                "metadata": metadata,
                "created_at": str(ar["created_at"]),
            }
        )

    link_rows = conn.execute(
        "SELECT task_id FROM mission_task_links WHERE mission_id = ?", (mission_id,)
    ).fetchall()
    task_ids = [str(r["task_id"]) for r in link_rows]

    receipts: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    if task_ids:
        placeholders = ",".join("?" for _ in task_ids)
        pub = pubkey_from_b64(server_pubkey_b64)
        for rr in conn.execute(
            f"SELECT * FROM task_receipts WHERE task_id IN ({placeholders}) ORDER BY issued_at ASC",
            task_ids,
        ).fetchall():
            try:
                verify_receipt_signature(
                    pub, _canonical_receipt_body(dict(rr)), str(rr["server_sig_b64"])
                )
                sig_ok = True
            except IdentityError:
                sig_ok = False
            receipts.append(
                {
                    "receipt_id": str(rr["receipt_id"]),
                    "task_id": str(rr["task_id"]),
                    "agent_id": str(rr["agent_id"]),
                    "role": str(rr["role"]),
                    "outcome": str(rr["outcome"]),
                    "output_sha256": str(rr["output_sha256"]),
                    "issued_at": str(rr["issued_at"]),
                    "signature_valid": sig_ok,
                    "verifier_details": json.loads(rr["verifier_json"] or "{}"),
                }
            )
        for dr in conn.execute(
            f"SELECT * FROM decision_logs WHERE task_id IN ({placeholders}) "
            "ORDER BY created_at ASC",
            task_ids,
        ).fetchall():
            decisions.append(
                {
                    "decision_id": str(dr["decision_id"]),
                    "task_id": str(dr["task_id"]),
                    "stage": str(dr["stage"]),
                    "required_skill": str(dr["required_skill"]),
                    "selected_agent_id": dr["selected_agent_id"],
                    "mode": str(dr["mode"]),
                    "reason": str(dr["reason"]),
                    "candidates": json.loads(dr["candidates_json"] or "[]"),
                    "created_at": str(dr["created_at"]),
                }
            )

    result_obj = json.loads(m_row["result_json"]) if m_row["result_json"] else None
    return {
        "mission": {
            "mission_id": str(m_row["mission_id"]),
            "title": str(m_row["title"]),
            "task_type": str(m_row["task_type"]),
            "risk_level": str(m_row["risk_level"]),
            "status": str(m_row["status"]),
            "verification_profile": str(m_row["verification_profile"]),
            "result": result_obj,
            "error_text": m_row["error_text"],
            "created_at": str(m_row["created_at"]),
            "finished_at": m_row["finished_at"],
        },
        "stages": stages,
        "artifacts": artifacts,
        "receipts": receipts,
        "decisions": decisions,
    }


_FAILURE_REMEDIATION: dict[str, str] = {
    "wrong_answer": "Inspect SymPy verifier reasons and compare solver vs writer steps.",
    "malformed": "Enforce strict JSON schema output from the assigned agent before retry.",
    "canary_fail": "Quarantine or review agent reliability; canary probe failed.",
    "timeout": "Check agent endpoint reachability and retry once healthy.",
    "signature_invalid": "Do NOT trust record; investigate Ed25519 key mismatch or tampering.",
    "hash_mismatch": "Artifact bytes diverged from stored SHA-256; treat as tampered.",
    "policy_blocked": "Review workspace safety policy or sandbox requirements.",
    "capability_limited": "Provide human review or attach a verified execution sandbox.",
    "execution_error": "Inspect mission error text and stage logs before retrying.",
}


def _classify_mission_failure(status: str, ver_profile: str, err_text: str | None) -> str:
    low = (err_text or "").lower()
    if "signature" in low:
        return "signature_invalid"
    if "hash mismatch" in low or "tamper" in low:
        return "hash_mismatch"
    if ver_profile in ("sandbox_unavailable", "citation_unverified", "structural_only"):
        return "capability_limited"
    if status == "human_review_required":
        return "capability_limited"
    if status == "unable_to_verify":
        return "policy_blocked" if "blocked" in low else "capability_limited"
    if "timeout" in low or "unreachable" in low:
        return "timeout"
    return "execution_error"


def list_failed_verifications(conn: Any, workspace_id: str, *, limit: int = 40) -> dict[str, Any]:
    rcpt_rows = conn.execute(
        """
        SELECT r.receipt_id, r.task_id, r.agent_id, r.role, r.owner_id,
               r.partner_owner_id, r.outcome, r.output_sha256, r.issued_at,
               r.verifier_json, m.mission_id, m.title AS mission_title
        FROM task_receipts r
        JOIN mission_task_links mtl ON mtl.task_id = r.task_id
        JOIN missions m ON m.mission_id = mtl.mission_id
        WHERE m.workspace_id = ? AND r.outcome != 'pass'
        ORDER BY r.issued_at DESC
        LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    failed_receipts = []
    for r in rcpt_rows:
        outcome = str(r["outcome"])
        category = outcome if outcome in _FAILURE_REMEDIATION else "execution_error"
        failed_receipts.append(
            {
                **_receipt_row_to_summary(r),
                "verifier_details": json.loads(r["verifier_json"] or "{}"),
                "failure_category": category,
                "remediation_hint": _FAILURE_REMEDIATION[category],
            }
        )
    mission_rows = conn.execute(
        """
        SELECT mission_id, title, task_type, status, verification_profile,
               error_text, result_json, updated_at
        FROM missions
        WHERE workspace_id = ?
          AND status IN (
              'failed', 'unable_to_verify', 'human_review_required', 'partially_verified'
          )
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    flagged_missions = []
    for r in mission_rows:
        res_obj = json.loads(r["result_json"]) if r["result_json"] else {}
        ver = res_obj.get("verification") if isinstance(res_obj, dict) else {}
        status = str(r["status"])
        ver_profile = str(r["verification_profile"])
        err_text = r["error_text"]
        category = _classify_mission_failure(status, ver_profile, err_text)
        flagged_missions.append(
            {
                "mission_id": str(r["mission_id"]),
                "title": str(r["title"]),
                "task_type": str(r["task_type"]),
                "status": status,
                "verification_profile": ver_profile,
                "error_text": err_text,
                "reasons": ver.get("reasons", []) if isinstance(ver, dict) else [],
                "failure_category": category,
                "remediation_hint": _FAILURE_REMEDIATION[category],
                "updated_at": str(r["updated_at"]),
            }
        )
    return {
        "failed_receipts": failed_receipts,
        "flagged_missions": flagged_missions,
        "total_issues": len(failed_receipts) + len(flagged_missions),
    }


def get_workspace_audit_report(conn: Any, workspace_id: str, *, limit: int = 50) -> dict[str, Any]:
    """Verify full chain integrity and return only public or this-workspace audit events."""
    chain = verify_chain(conn)
    rows = conn.execute(
        """
        SELECT seq, event_type, actor_id, payload_json, entry_hash, created_at
        FROM audit_log
        ORDER BY seq DESC
        LIMIT ?
        """,
        (limit * 6,),
    ).fetchall()
    events: list[dict[str, Any]] = []
    for r in rows:
        ev_type = str(r["event_type"])
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except json.JSONDecodeError:
            # Never expose corrupt foreign payload contents.
            continue
        ws_match = isinstance(payload, dict) and payload.get("workspace_id") == workspace_id
        if not ws_match and not is_public_audit_record(ev_type, payload):
            continue
        events.append(
            {
                "seq": int(r["seq"]),
                "event_type": ev_type,
                "actor_id": str(r["actor_id"]),
                "scope": "workspace" if ws_match else "network_public",
                "payload": payload,
                "entry_hash": str(r["entry_hash"]),
                "created_at": str(r["created_at"]),
            }
        )
        if len(events) >= limit:
            break
    safe_reason = (
        "Audit hash-chain integrity check failed."
        if (not chain.ok and chain.error_reason)
        else None
    )
    return {
        "ok": chain.ok,
        "count": chain.count,
        "head_hash": chain.head_hash,
        "error_seq": chain.error_seq,
        "error_reason": safe_reason,
        "events": events,
    }


def get_trust_overview(conn: Any, workspace_id: str, settings: Settings) -> dict[str, Any]:
    agent_ids = _list_granted_agent_ids(conn, workspace_id)
    agents: list[dict[str, Any]] = []
    for aid in agent_ids:
        prof = get_agent_profile(conn, aid, settings)
        hist = get_reputation_history(conn, aid, limit=200)
        expl = explain_reputation_score(prof, settings, hist)
        agents.append(
            {
                "agent_id": aid,
                "name": prof["name"],
                "owner_id": prof["owner_id"],
                "owner_display_name": prof["owner_display_name"],
                "owner_status": prof["owner_status"],
                "skills": prof["skills"],
                "status": prof["status"],
                "verified_identity": prof["verified_identity"],
                "delegation_valid": prof["delegation_valid"],
                "card_signature_valid": prof["card_signature_valid"],
                "mean": expl["mean"],
                "lcb": expl["lcb"],
                "std": expl["std"],
                "verified_passes": expl["verified_passes"],
                "verified_failures": expl["verified_failures"],
                "pass_rate": expl["pass_rate"],
                "confidence_tier": expl["confidence_tier"],
                "recent_streak": expl["recent_streak"],
                "last_updated_at": prof["reputation"]["last_updated_at"],
            }
        )
    receipts = list_workspace_receipts(conn, workspace_id, limit=200)
    failures = list_failed_verifications(conn, workspace_id, limit=50)
    audit = verify_chain(conn)
    summary = {
        "agent_count": len(agents),
        "receipt_count": len(receipts),
        "failed_count": failures["total_issues"],
        "audit_ok": audit.ok,
        "audit_count": audit.count,
        "audit_head_hash": audit.head_hash,
    }
    return {
        "workspace_id": workspace_id,
        "summary": summary,
        "agents": agents,
        "nova_explanation": build_nova_explanation("overview", summary),
        "reputation_independence_note": (
            "Derived strictly from signed verification evidence; "
            "cosmetic XP and marketplace activity never affect Beta LCB."
        ),
    }


def get_agent_trust_detail(
    conn: Any, workspace_id: str, agent_id: str, settings: Settings
) -> dict[str, Any]:
    access_level = _ensure_agent_granted(conn, workspace_id, agent_id)
    prof = get_agent_profile(conn, agent_id, settings)
    history = get_reputation_history(conn, agent_id, limit=200)
    explanation = explain_reputation_score(prof, settings, history)
    receipts = list_workspace_receipts(conn, workspace_id, agent_id=agent_id, limit=40)
    nova = build_nova_explanation(
        "agent",
        {
            "name": prof["name"],
            "mean": explanation["mean"],
            "lcb": explanation["lcb"],
            "verified_passes": explanation["verified_passes"],
            "verified_failures": explanation["verified_failures"],
            "confidence_tier": explanation["confidence_tier"],
            "lcb_z": settings.lcb_z,
        },
    )
    return {
        "agent": {**prof, "workspace_access_level": access_level},
        "explanation": explanation,
        "history": history,
        "recent_receipts": receipts,
        "nova_explanation": nova,
    }


def compare_workspace_agents(
    conn: Any, workspace_id: str, agent_ids: list[str] | None, settings: Settings
) -> list[dict[str, Any]]:
    granted = _list_granted_agent_ids(conn, workspace_id)
    targets = [aid for aid in (agent_ids or granted) if aid in granted]
    rows: list[dict[str, Any]] = []
    for aid in targets:
        prof = get_agent_profile(conn, aid, settings)
        hist = get_reputation_history(conn, aid, limit=200)
        expl = explain_reputation_score(prof, settings, hist)
        rows.append(
            {
                "agent_id": aid,
                "name": prof["name"],
                "owner_id": prof["owner_id"],
                "skills": prof["skills"],
                "status": prof["status"],
                "verified_identity": prof["verified_identity"],
                "mean": expl["mean"],
                "lcb": expl["lcb"],
                "std": expl["std"],
                "verified_passes": expl["verified_passes"],
                "verified_failures": expl["verified_failures"],
                "pass_rate": expl["pass_rate"],
                "confidence_tier": expl["confidence_tier"],
            }
        )
    return rows
