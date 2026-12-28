"""Controlled internal marketplace: listings, offers, immutable agreements, escrow, disputes.

Security guarantees:
- Strict workspace + participant RBAC on every operation.
- Blocks self-dealing (`requester_workspace_id == provider_workspace_id`).
- Immutable agreement terms after acceptance (protected by DB trigger + canonical `terms_hash`);
  changes go exclusively through `marketplace_agreement_amendments`.
- Settlement strictly verifies Ed25519 receipt signature AND binds receipt to exact
  `agreement_id`, `linked_mission_id`, `agent_id`, and `provider_workspace_id`.
- Cross-workspace disputes CANNOT be unilaterally resolved by one party's workspace owner.
- Marketplace activity NEVER modifies `reputation_state` / `reputation_events`.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.auth.permissions import ROLE_RANK, get_workspace_role, require_agent_access
from agentnet.db import is_postgres, utc_now_iso
from agentnet.economy.ledger import (
    RESOURCE_TYPES,
    LedgerLeg,
    assert_workspace_not_stopped,
    ensure_account,
    post_balanced_transaction,
)
from agentnet.identity import (
    IdentityError,
    canonical_json_bytes,
    pubkey_from_b64,
    sha256_hex,
    verify_receipt_signature,
)
from agentnet.reputation import _canonical_receipt_body

_PG_MARKETPLACE_LOCK_ID = 741950


def _lock_marketplace(conn: Any) -> None:
    if is_postgres(conn):
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_MARKETPLACE_LOCK_ID,))


def create_listing(
    conn: Any,
    *,
    workspace_id: str,
    user_id: str,
    agent_id: str,
    title: str,
    description: str,
    capability_tags: list[str],
    resource_type: str,
    price_units: int,
    visibility: str = "workspace",
) -> dict[str, Any]:
    assert_workspace_not_stopped(conn, workspace_id)
    if resource_type not in RESOURCE_TYPES:
        raise HTTPException(status_code=422, detail=f"Unsupported resource_type {resource_type!r}.")
    if price_units < 0:
        raise HTTPException(status_code=422, detail="price_units cannot be negative.")
    if visibility not in ("workspace", "network_public"):
        raise HTTPException(status_code=422, detail="Invalid visibility.")
    require_agent_access(conn, workspace_id, agent_id, "usable")

    listing_id = f"lst_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    clean_tags = [str(t).strip()[:32] for t in capability_tags[:12] if str(t).strip()]
    conn.execute(
        """
        INSERT INTO marketplace_listings (
            listing_id, workspace_id, agent_id, title, description, capability_tags_json,
            resource_type, price_units, visibility, status, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
        """,
        (
            listing_id,
            workspace_id,
            agent_id,
            title.strip()[:120],
            description.strip()[:600],
            json.dumps(clean_tags),
            resource_type,
            int(price_units),
            visibility,
            user_id,
            ts,
            ts,
        ),
    )
    append_event(
        conn,
        "marketplace.listing_created",
        f"user:{user_id}",
        {
            "workspace_id": workspace_id,
            "listing_id": listing_id,
            "agent_id": agent_id,
            "visibility": visibility,
            "price_units": int(price_units),
            "resource_type": resource_type,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_listing(conn, listing_id)


def _get_listing(conn: Any, listing_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM marketplace_listings WHERE listing_id = ?", (listing_id,)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Listing not found.")
    return {
        **dict(row),
        "capability_tags": json.loads(row["capability_tags_json"] or "[]"),
    }


def list_listings_for_workspace(
    conn: Any, workspace_id: str, *, include_public: bool = True
) -> list[dict[str, Any]]:
    if include_public:
        rows = conn.execute(
            """
            SELECT l.*, a.name AS agent_name
            FROM marketplace_listings l
            JOIN agents a ON a.agent_id = l.agent_id
            WHERE l.workspace_id = ?
               OR (l.visibility = 'network_public' AND l.status = 'active')
            ORDER BY l.created_at DESC
            """,
            (workspace_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT l.*, a.name AS agent_name
            FROM marketplace_listings l
            JOIN agents a ON a.agent_id = l.agent_id
            WHERE l.workspace_id = ?
            ORDER BY l.created_at DESC
            """,
            (workspace_id,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = {**dict(r), "capability_tags": json.loads(r["capability_tags_json"] or "[]")}
        # Never expose another workspace's internal creator user_id on public listings.
        if str(item.get("workspace_id")) != workspace_id:
            item.pop("created_by", None)
        out.append(item)
    return out


def submit_offer(
    conn: Any,
    *,
    requester_workspace_id: str,
    requester_user_id: str,
    listing_id: str,
    scope_summary: str,
    offered_resource_type: str,
    offered_units: int,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    assert_workspace_not_stopped(conn, requester_workspace_id)
    if offered_resource_type not in RESOURCE_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported offered_resource_type.")
    if offered_units < 0:
        raise HTTPException(status_code=422, detail="offered_units cannot be negative.")
    listing = conn.execute(
        "SELECT * FROM marketplace_listings WHERE listing_id = ?", (listing_id,)
    ).fetchone()
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found.")
    provider_ws = str(listing["workspace_id"])
    # Strict privacy: workspace-private listings are invisible to other workspaces.
    if provider_ws != requester_workspace_id and str(listing["visibility"]) != "network_public":
        raise HTTPException(status_code=404, detail="Listing not found.")
    if str(listing["status"]) != "active":
        raise HTTPException(status_code=409, detail="Listing is not active.")
    # Prevent self-dealing inside the same workspace.
    if provider_ws == requester_workspace_id:
        raise HTTPException(
            status_code=403,
            detail="Self-dealing blocked: requester and provider workspace must differ.",
        )

    req_hash = sha256_hex(
        canonical_json_bytes(
            {
                "listing_id": listing_id,
                "requester_workspace_id": requester_workspace_id,
                "scope_summary": scope_summary.strip(),
                "offered_resource_type": offered_resource_type,
                "offered_units": int(offered_units),
            }
        )
    )
    clean_idem = idempotency_key.strip()[:120] if idempotency_key else None
    if clean_idem:
        dup = conn.execute(
            """
            SELECT * FROM marketplace_offers
            WHERE requester_workspace_id = ? AND idempotency_key = ?
            """,
            (requester_workspace_id, clean_idem),
        ).fetchone()
        if dup:
            if str(dup["request_hash"] or "") != req_hash:
                raise HTTPException(
                    status_code=409,
                    detail="Idempotency-Key reused with a different offer payload.",
                )
            return {**dict(dup), "idempotent_replay": True}

    offer_id = f"ofr_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO marketplace_offers (
            offer_id, listing_id, provider_workspace_id, requester_workspace_id,
            requester_user_id, scope_summary, offered_resource_type, offered_units,
            status, idempotency_key, request_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (
            offer_id,
            listing_id,
            provider_ws,
            requester_workspace_id,
            requester_user_id,
            scope_summary.strip()[:500],
            offered_resource_type,
            int(offered_units),
            clean_idem,
            req_hash,
            ts,
        ),
    )
    append_event(
        conn,
        "marketplace.offer_created",
        f"user:{requester_user_id}",
        {
            "workspace_id": requester_workspace_id,
            "provider_workspace_id": provider_ws,
            "offer_id": offer_id,
            "listing_id": listing_id,
            "offered_units": int(offered_units),
        },
        created_at=ts,
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM marketplace_offers WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    return dict(row)


def decide_offer(
    conn: Any,
    *,
    provider_workspace_id: str,
    offer_id: str,
    user_id: str,
    decision: str,
) -> dict[str, Any]:
    """Provider accepts (locks escrow + forms immutable agreement) or rejects an offer."""
    assert_workspace_not_stopped(conn, provider_workspace_id)
    if decision not in ("accept", "reject"):
        raise HTTPException(status_code=422, detail="decision must be 'accept' or 'reject'.")
    _lock_marketplace(conn)
    offer = conn.execute(
        "SELECT * FROM marketplace_offers WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    if not offer or str(offer["provider_workspace_id"]) != provider_workspace_id:
        raise HTTPException(status_code=404, detail="Offer not found for this workspace.")
    if str(offer["status"]) != "pending":
        raise HTTPException(status_code=409, detail=f"Offer is already {offer['status']!r}.")

    requester_ws = str(offer["requester_workspace_id"])
    assert_workspace_not_stopped(conn, requester_ws)
    ts = utc_now_iso()
    if decision == "reject":
        conn.execute(
            "UPDATE marketplace_offers SET status = 'rejected' WHERE offer_id = ?", (offer_id,)
        )
        append_event(
            conn,
            "marketplace.offer_rejected",
            f"user:{user_id}",
            {"workspace_id": provider_workspace_id, "offer_id": offer_id},
            created_at=ts,
        )
        conn.commit()
        return {"offer_id": offer_id, "status": "rejected", "agreement": None}

    listing = conn.execute(
        "SELECT * FROM marketplace_listings WHERE listing_id = ?", (str(offer["listing_id"]),)
    ).fetchone()
    if not listing:
        raise HTTPException(status_code=404, detail="Underlying listing missing.")

    agreement_id = f"agr_{secrets.token_hex(6)}"
    res_type = str(offer["offered_resource_type"])
    amount = int(offer["offered_units"])
    escrow_tx_id: str | None = None
    if amount > 0:
        req_treasury = ensure_account(
            conn,
            workspace_id=requester_ws,
            account_kind="treasury",
            owner_ref=requester_ws,
            resource_type=res_type,
        )
        req_escrow = ensure_account(
            conn,
            workspace_id=requester_ws,
            account_kind="mission_escrow",
            owner_ref=agreement_id,
            resource_type=res_type,
        )
        tx = post_balanced_transaction(
            conn,
            auth_workspace_id=requester_ws,
            operation=f"marketplace_escrow:{agreement_id}",
            actor_id=f"user:{user_id}",
            legs=[
                LedgerLeg(
                    workspace_id=requester_ws,
                    account_id=str(req_treasury["account_id"]),
                    resource_type=res_type,
                    delta_units=-amount,
                    entry_kind="escrow_lock",
                    reason=f"Escrow lock for agreement {agreement_id}",
                    source_ref=agreement_id,
                ),
                LedgerLeg(
                    workspace_id=requester_ws,
                    account_id=str(req_escrow["account_id"]),
                    resource_type=res_type,
                    delta_units=amount,
                    entry_kind="escrow_lock",
                    reason=f"Escrow lock for agreement {agreement_id}",
                    source_ref=agreement_id,
                ),
            ],
            audit_event_type="resource.escrow_locked",
            commit=False,
        )
        escrow_tx_id = tx["tx_id"]

    terms = {
        "agreement_id": agreement_id,
        "offer_id": offer_id,
        "listing_id": str(offer["listing_id"]),
        "provider_workspace_id": provider_workspace_id,
        "requester_workspace_id": requester_ws,
        "agent_id": str(listing["agent_id"]),
        "scope_summary": str(offer["scope_summary"]),
        "resource_type": res_type,
        "amount_units": amount,
        "accepted_at": ts,
    }
    terms_json = canonical_json_bytes(terms).decode("utf-8")
    terms_hash = sha256_hex(terms_json.encode("utf-8"))

    conn.execute(
        "UPDATE marketplace_offers SET status = 'accepted' WHERE offer_id = ?", (offer_id,)
    )
    conn.execute(
        """
        INSERT INTO marketplace_agreements (
            agreement_id, offer_id, listing_id, provider_workspace_id,
            requester_workspace_id, agent_id, resource_type, amount_units,
            terms_json, terms_hash, escrow_tx_id, linked_mission_id,
            completion_receipt_id, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'active', ?, ?)
        """,
        (
            agreement_id,
            offer_id,
            str(offer["listing_id"]),
            provider_workspace_id,
            requester_ws,
            str(listing["agent_id"]),
            res_type,
            amount,
            terms_json,
            terms_hash,
            escrow_tx_id,
            ts,
            ts,
        ),
    )
    append_event(
        conn,
        "marketplace.agreement_created",
        f"user:{user_id}",
        {
            "workspace_id": provider_workspace_id,
            "requester_workspace_id": requester_ws,
            "agreement_id": agreement_id,
            "terms_hash": terms_hash,
            "escrow_tx_id": escrow_tx_id,
        },
        created_at=ts,
    )
    conn.commit()
    return {
        "offer_id": offer_id,
        "status": "accepted",
        "agreement": _get_agreement_for_workspace(conn, agreement_id, provider_workspace_id),
    }


def _get_agreement_for_workspace(conn: Any, agreement_id: str, workspace_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT * FROM marketplace_agreements
        WHERE agreement_id = ?
          AND (provider_workspace_id = ? OR requester_workspace_id = ?)
        """,
        (agreement_id, workspace_id, workspace_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Agreement not found for this workspace.")
    amendments = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM marketplace_agreement_amendments "
            "WHERE agreement_id = ? ORDER BY created_at ASC",
            (agreement_id,),
        ).fetchall()
    ]
    disputes = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM marketplace_disputes WHERE agreement_id = ? ORDER BY created_at ASC",
            (agreement_id,),
        ).fetchall()
    ]
    receipts = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM marketplace_receipts WHERE agreement_id = ? ORDER BY created_at ASC",
            (agreement_id,),
        ).fetchall()
    ]
    return {
        **dict(row),
        "terms": json.loads(row["terms_json"]),
        "amendments": amendments,
        "disputes": disputes,
        "receipts": receipts,
    }


def propose_amendment(
    conn: Any,
    *,
    workspace_id: str,
    agreement_id: str,
    user_id: str,
    summary: str,
    changes: dict[str, Any],
) -> dict[str, Any]:
    agr = _get_agreement_for_workspace(conn, agreement_id, workspace_id)
    if agr["status"] in ("settled", "refunded", "cancelled"):
        raise HTTPException(status_code=409, detail="Cannot amend a finalized agreement.")
    amendment_id = f"amd_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO marketplace_agreement_amendments (
            amendment_id, agreement_id, proposed_by_workspace_id, proposed_by_user_id,
            summary, changes_json, status, decided_by_user_id, decided_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'proposed', NULL, NULL, ?)
        """,
        (
            amendment_id,
            agreement_id,
            workspace_id,
            user_id,
            summary.strip()[:300],
            json.dumps(changes, separators=(",", ":")),
            ts,
        ),
    )
    append_event(
        conn,
        "marketplace.amendment_proposed",
        f"user:{user_id}",
        {"workspace_id": workspace_id, "agreement_id": agreement_id, "amendment_id": amendment_id},
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, agreement_id, workspace_id)


def decide_amendment(
    conn: Any,
    *,
    workspace_id: str,
    amendment_id: str,
    user_id: str,
    decision: str,
) -> dict[str, Any]:
    if decision not in ("accepted", "rejected"):
        raise HTTPException(status_code=422, detail="decision must be 'accepted' or 'rejected'.")
    amd = conn.execute(
        "SELECT * FROM marketplace_agreement_amendments WHERE amendment_id = ?", (amendment_id,)
    ).fetchone()
    if not amd:
        raise HTTPException(status_code=404, detail="Amendment not found.")
    agr = _get_agreement_for_workspace(conn, str(amd["agreement_id"]), workspace_id)
    if str(amd["proposed_by_workspace_id"]) == workspace_id:
        raise HTTPException(
            status_code=403, detail="Only the counterparty workspace may approve an amendment."
        )
    if str(amd["status"]) != "proposed":
        raise HTTPException(status_code=409, detail="Amendment already decided.")
    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE marketplace_agreement_amendments
        SET status = ?, decided_by_user_id = ?, decided_at = ?
        WHERE amendment_id = ?
        """,
        (decision, user_id, ts, amendment_id),
    )
    append_event(
        conn,
        f"marketplace.amendment_{decision}",
        f"user:{user_id}",
        {
            "workspace_id": workspace_id,
            "agreement_id": agr["agreement_id"],
            "amendment_id": amendment_id,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, str(agr["agreement_id"]), workspace_id)


def submit_completion_proof(
    conn: Any,
    *,
    provider_workspace_id: str,
    agreement_id: str,
    user_id: str,
    mission_id: str,
    receipt_id: str,
    server_pubkey_b64: str,
) -> dict[str, Any]:
    """Verify receipt signature AND exact binding to agreement, mission, agent, and workspace."""
    assert_workspace_not_stopped(conn, provider_workspace_id)
    agr = conn.execute(
        "SELECT * FROM marketplace_agreements WHERE agreement_id = ?", (agreement_id,)
    ).fetchone()
    if not agr or str(agr["provider_workspace_id"]) != provider_workspace_id:
        raise HTTPException(status_code=404, detail="Agreement not found for provider workspace.")
    if str(agr["status"]) not in ("active", "delivered"):
        raise HTTPException(
            status_code=409, detail=f"Cannot attach completion proof in status {agr['status']!r}."
        )

    # Confirm mission belongs to provider workspace and is completed.
    mission = conn.execute(
        "SELECT * FROM missions WHERE mission_id = ? AND workspace_id = ?",
        (mission_id, provider_workspace_id),
    ).fetchone()
    if not mission:
        raise HTTPException(status_code=404, detail="Mission not found in provider workspace.")
    if str(mission["status"]) != "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Mission must be 'completed' (current={mission['status']!r}).",
        )

    # Confirm receipt belongs to THIS mission and THIS contracted agent.
    rcpt = conn.execute(
        """
        SELECT r.*
        FROM task_receipts r
        JOIN mission_task_links mtl ON mtl.task_id = r.task_id
        WHERE r.receipt_id = ? AND mtl.mission_id = ?
        """,
        (receipt_id, mission_id),
    ).fetchone()
    if not rcpt:
        raise HTTPException(
            status_code=403,
            detail="Receipt does not belong to the specified mission.",
        )
    if str(rcpt["agent_id"]) != str(agr["agent_id"]):
        raise HTTPException(
            status_code=403,
            detail="Receipt agent_id does not match the contracted agreement agent.",
        )
    if str(rcpt["outcome"]) != "pass":
        raise HTTPException(
            status_code=403,
            detail=f"Receipt outcome is {rcpt['outcome']!r}; only 'pass' receipts verify delivery.",
        )
    try:
        verify_receipt_signature(
            pubkey_from_b64(server_pubkey_b64),
            _canonical_receipt_body(dict(rcpt)),
            str(rcpt["server_sig_b64"]),
        )
    except IdentityError as exc:
        raise HTTPException(status_code=403, detail=f"Invalid receipt signature: {exc}") from exc

    # Prevent replaying one verified receipt across multiple separate agreements!
    reused = conn.execute(
        """
        SELECT agreement_id FROM marketplace_agreements
        WHERE completion_receipt_id = ? AND agreement_id != ?
        """,
        (receipt_id, agreement_id),
    ).fetchone()
    if reused:
        raise HTTPException(
            status_code=409,
            detail="Receipt has already been used to verify another marketplace agreement.",
        )

    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE marketplace_agreements
        SET linked_mission_id = ?, completion_receipt_id = ?, status = 'verified', updated_at = ?
        WHERE agreement_id = ?
        """,
        (mission_id, receipt_id, ts, agreement_id),
    )
    append_event(
        conn,
        "marketplace.agreement_verified",
        f"user:{user_id}",
        {
            "workspace_id": provider_workspace_id,
            "agreement_id": agreement_id,
            "mission_id": mission_id,
            "receipt_id": receipt_id,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, agreement_id, provider_workspace_id)


def _issue_marketplace_receipt(
    conn: Any,
    *,
    agreement: dict[str, Any],
    amount_units: int,
    ledger_tx_id: str | None,
    settlement_kind: str,
) -> dict[str, Any]:
    mkt_receipt_id = f"mrcpt_{secrets.token_hex(8)}"
    ts = utc_now_iso()
    body = {
        "mkt_receipt_id": mkt_receipt_id,
        "agreement_id": str(agreement["agreement_id"]),
        "mission_id": agreement["linked_mission_id"],
        "task_receipt_id": agreement["completion_receipt_id"],
        "agent_id": str(agreement["agent_id"]),
        "provider_workspace_id": str(agreement["provider_workspace_id"]),
        "requester_workspace_id": str(agreement["requester_workspace_id"]),
        "amount_units": int(amount_units),
        "resource_type": str(agreement["resource_type"]),
        "ledger_tx_id": ledger_tx_id,
        "settlement_kind": settlement_kind,
        "created_at": ts,
    }
    receipt_hash = sha256_hex(canonical_json_bytes(body))
    conn.execute(
        """
        INSERT INTO marketplace_receipts (
            mkt_receipt_id, agreement_id, mission_id, task_receipt_id, agent_id,
            provider_workspace_id, requester_workspace_id, amount_units, resource_type,
            ledger_tx_id, receipt_hash, settlement_kind, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            mkt_receipt_id,
            body["agreement_id"],
            body["mission_id"],
            body["task_receipt_id"],
            body["agent_id"],
            body["provider_workspace_id"],
            body["requester_workspace_id"],
            body["amount_units"],
            body["resource_type"],
            ledger_tx_id,
            receipt_hash,
            settlement_kind,
            ts,
        ),
    )
    return {**body, "receipt_hash": receipt_hash}


def settle_agreement(
    conn: Any,
    *,
    requester_workspace_id: str,
    agreement_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Release verified escrow from requester escrow to provider treasury."""
    assert_workspace_not_stopped(conn, requester_workspace_id)
    _lock_marketplace(conn)
    agr = conn.execute(
        "SELECT * FROM marketplace_agreements WHERE agreement_id = ?", (agreement_id,)
    ).fetchone()
    if not agr or str(agr["requester_workspace_id"]) != requester_workspace_id:
        raise HTTPException(status_code=404, detail="Agreement not found for requester workspace.")
    if str(agr["status"]) == "disputed":
        raise HTTPException(
            status_code=409, detail="Escrow is frozen while agreement is under dispute."
        )
    if str(agr["status"]) != "verified" or not agr["completion_receipt_id"]:
        raise HTTPException(
            status_code=409,
            detail="Agreement must have a verified Ed25519 completion receipt before settlement.",
        )

    provider_ws = str(agr["provider_workspace_id"])
    assert_workspace_not_stopped(conn, provider_ws)
    res_type = str(agr["resource_type"])
    amount = int(agr["amount_units"])
    tx_id: str | None = None
    if amount > 0:
        req_escrow = ensure_account(
            conn,
            workspace_id=requester_workspace_id,
            account_kind="mission_escrow",
            owner_ref=agreement_id,
            resource_type=res_type,
        )
        prov_treasury = ensure_account(
            conn,
            workspace_id=provider_ws,
            account_kind="treasury",
            owner_ref=provider_ws,
            resource_type=res_type,
        )
        tx = post_balanced_transaction(
            conn,
            auth_workspace_id=requester_workspace_id,
            operation=f"marketplace_settle:{agreement_id}",
            actor_id=f"user:{user_id}",
            legs=[
                LedgerLeg(
                    workspace_id=requester_workspace_id,
                    account_id=str(req_escrow["account_id"]),
                    resource_type=res_type,
                    delta_units=-amount,
                    entry_kind="escrow_release",
                    reason=f"Settlement release for agreement {agreement_id}",
                    source_ref=agreement_id,
                ),
                LedgerLeg(
                    workspace_id=provider_ws,
                    account_id=str(prov_treasury["account_id"]),
                    resource_type=res_type,
                    delta_units=amount,
                    entry_kind="escrow_release",
                    reason=f"Settlement payout for agreement {agreement_id}",
                    source_ref=agreement_id,
                ),
            ],
            audit_event_type="resource.escrow_settled",
            commit=False,
        )
        tx_id = tx["tx_id"]

    ts = utc_now_iso()
    conn.execute(
        "UPDATE marketplace_agreements SET status = 'settled', updated_at = ? "
        "WHERE agreement_id = ?",
        (ts, agreement_id),
    )
    _issue_marketplace_receipt(
        conn,
        agreement=dict(agr),
        amount_units=amount,
        ledger_tx_id=tx_id,
        settlement_kind="settled",
    )
    append_event(
        conn,
        "marketplace.agreement_settled",
        f"user:{user_id}",
        {
            "workspace_id": requester_workspace_id,
            "provider_workspace_id": provider_ws,
            "agreement_id": agreement_id,
            "tx_id": tx_id,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, agreement_id, requester_workspace_id)


def cancel_agreement(
    conn: Any,
    *,
    workspace_id: str,
    agreement_id: str,
    user_id: str,
    reason: str,
) -> dict[str, Any]:
    """Refund escrow and cancel an active un-verified agreement."""
    assert_workspace_not_stopped(conn, workspace_id)
    _lock_marketplace(conn)
    agr = conn.execute(
        """
        SELECT * FROM marketplace_agreements
        WHERE agreement_id = ?
          AND (provider_workspace_id = ? OR requester_workspace_id = ?)
        """,
        (agreement_id, workspace_id, workspace_id),
    ).fetchone()
    if not agr:
        raise HTTPException(status_code=404, detail="Agreement not found.")
    if str(agr["status"]) not in ("active",):
        raise HTTPException(
            status_code=409,
            detail=f"Only active agreements can be cancelled (got {agr['status']!r}).",
        )
    req_ws = str(agr["requester_workspace_id"])
    res_type = str(agr["resource_type"])
    amount = int(agr["amount_units"])
    tx_id: str | None = None
    if amount > 0:
        req_escrow = ensure_account(
            conn,
            workspace_id=req_ws,
            account_kind="mission_escrow",
            owner_ref=agreement_id,
            resource_type=res_type,
        )
        req_treasury = ensure_account(
            conn,
            workspace_id=req_ws,
            account_kind="treasury",
            owner_ref=req_ws,
            resource_type=res_type,
        )
        tx = post_balanced_transaction(
            conn,
            auth_workspace_id=req_ws,
            operation=f"marketplace_refund:{agreement_id}",
            actor_id=f"user:{user_id}",
            legs=[
                LedgerLeg(
                    workspace_id=req_ws,
                    account_id=str(req_escrow["account_id"]),
                    resource_type=res_type,
                    delta_units=-amount,
                    entry_kind="refund",
                    reason=f"Refund cancelled agreement {agreement_id}: {reason[:80]}",
                    source_ref=agreement_id,
                ),
                LedgerLeg(
                    workspace_id=req_ws,
                    account_id=str(req_treasury["account_id"]),
                    resource_type=res_type,
                    delta_units=amount,
                    entry_kind="refund",
                    reason=f"Refund cancelled agreement {agreement_id}: {reason[:80]}",
                    source_ref=agreement_id,
                ),
            ],
            audit_event_type="resource.escrow_refunded",
            commit=False,
        )
        tx_id = tx["tx_id"]

    ts = utc_now_iso()
    conn.execute(
        "UPDATE marketplace_agreements SET status = 'cancelled', updated_at = ? "
        "WHERE agreement_id = ?",
        (ts, agreement_id),
    )
    _issue_marketplace_receipt(
        conn,
        agreement=dict(agr),
        amount_units=amount,
        ledger_tx_id=tx_id,
        settlement_kind="refunded",
    )
    append_event(
        conn,
        "marketplace.agreement_cancelled",
        f"user:{user_id}",
        {"workspace_id": workspace_id, "agreement_id": agreement_id, "reason": reason[:160]},
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, agreement_id, workspace_id)


def open_dispute(
    conn: Any,
    *,
    workspace_id: str,
    agreement_id: str,
    user_id: str,
    reason: str,
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    agr = _get_agreement_for_workspace(conn, agreement_id, workspace_id)
    if agr["status"] in ("settled", "refunded", "cancelled"):
        raise HTTPException(status_code=409, detail="Cannot dispute a finalized agreement.")
    cross_ws = str(agr["provider_workspace_id"]) != str(agr["requester_workspace_id"])
    authority_scope = "platform_moderation" if cross_ws else "workspace"
    dispute_id = f"dsp_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO marketplace_disputes (
            dispute_id, agreement_id, opened_by_workspace_id, opened_by_user_id,
            authority_scope, reason, evidence_json, resolution, resolved_by,
            resolution_note, status, created_at, resolved_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, '', 'open', ?, NULL)
        """,
        (
            dispute_id,
            agreement_id,
            workspace_id,
            user_id,
            authority_scope,
            reason.strip()[:500],
            json.dumps(evidence or {}, separators=(",", ":")),
            ts,
        ),
    )
    conn.execute(
        "UPDATE marketplace_agreements SET status = 'disputed', updated_at = ? "
        "WHERE agreement_id = ?",
        (ts, agreement_id),
    )
    append_event(
        conn,
        "marketplace.dispute_opened",
        f"user:{user_id}",
        {
            "workspace_id": workspace_id,
            "agreement_id": agreement_id,
            "dispute_id": dispute_id,
            "authority_scope": authority_scope,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, agreement_id, workspace_id)


def resolve_dispute(
    conn: Any,
    *,
    workspace_id: str,
    dispute_id: str,
    actor_user_id: str,
    resolution: str,
    resolution_note: str,
    is_platform_moderator: bool = False,
) -> dict[str, Any]:
    """Enforce distinct workspace vs platform-moderation dispute authority."""
    if resolution not in ("upheld_provider", "refund_requester", "dismissed"):
        raise HTTPException(status_code=422, detail="Unsupported dispute resolution.")
    if not resolution_note.strip():
        raise HTTPException(status_code=422, detail="resolution_note is required.")
    _lock_marketplace(conn)
    disp = conn.execute(
        "SELECT * FROM marketplace_disputes WHERE dispute_id = ?", (dispute_id,)
    ).fetchone()
    if not disp:
        raise HTTPException(status_code=404, detail="Dispute not found.")
    if str(disp["status"]) == "resolved":
        raise HTTPException(status_code=409, detail="Dispute is already resolved.")

    agr = conn.execute(
        "SELECT * FROM marketplace_agreements WHERE agreement_id = ?",
        (str(disp["agreement_id"]),),
    ).fetchone()
    if not agr:
        raise HTTPException(status_code=404, detail="Agreement missing.")
    prov_ws = str(agr["provider_workspace_id"])
    req_ws = str(agr["requester_workspace_id"])
    if workspace_id not in (prov_ws, req_ws):
        raise HTTPException(status_code=404, detail="Dispute not found for this workspace.")

    scope = str(disp["authority_scope"])
    if scope == "platform_moderation" and not is_platform_moderator:
        raise HTTPException(
            status_code=403,
            detail=(
                "Cross-workspace disputes require neutral platform_moderation authority; "
                "a single workspace owner cannot unilaterally resolve them."
            ),
        )
    if scope == "workspace":
        role = get_workspace_role(conn, workspace_id, actor_user_id)
        if ROLE_RANK.get(role or "", 0) < ROLE_RANK["owner"]:
            raise HTTPException(
                status_code=403, detail="Workspace dispute resolution requires owner role."
            )

    res_type = str(agr["resource_type"])
    amount = int(agr["amount_units"])
    tx_id: str | None = None
    final_status = "active"
    settlement_kind = "refunded"
    if resolution == "upheld_provider":
        final_status = "settled"
        settlement_kind = "settled"
        if amount > 0:
            esc = ensure_account(
                conn,
                workspace_id=req_ws,
                account_kind="mission_escrow",
                owner_ref=str(agr["agreement_id"]),
                resource_type=res_type,
            )
            dst = ensure_account(
                conn,
                workspace_id=prov_ws,
                account_kind="treasury",
                owner_ref=prov_ws,
                resource_type=res_type,
            )
            tx = post_balanced_transaction(
                conn,
                auth_workspace_id=req_ws,
                operation=f"dispute_settle:{dispute_id}",
                actor_id=f"user:{actor_user_id}",
                legs=[
                    LedgerLeg(
                        workspace_id=req_ws,
                        account_id=str(esc["account_id"]),
                        resource_type=res_type,
                        delta_units=-amount,
                        entry_kind="escrow_release",
                        reason=f"Dispute {dispute_id} upheld provider",
                        source_ref=dispute_id,
                    ),
                    LedgerLeg(
                        workspace_id=prov_ws,
                        account_id=str(dst["account_id"]),
                        resource_type=res_type,
                        delta_units=amount,
                        entry_kind="escrow_release",
                        reason=f"Dispute {dispute_id} upheld provider",
                        source_ref=dispute_id,
                    ),
                ],
                audit_event_type="resource.dispute_settled",
                commit=False,
            )
            tx_id = tx["tx_id"]
    elif resolution == "refund_requester":
        final_status = "refunded"
        settlement_kind = "refunded"
        if amount > 0:
            esc = ensure_account(
                conn,
                workspace_id=req_ws,
                account_kind="mission_escrow",
                owner_ref=str(agr["agreement_id"]),
                resource_type=res_type,
            )
            dst = ensure_account(
                conn,
                workspace_id=req_ws,
                account_kind="treasury",
                owner_ref=req_ws,
                resource_type=res_type,
            )
            tx = post_balanced_transaction(
                conn,
                auth_workspace_id=req_ws,
                operation=f"dispute_refund:{dispute_id}",
                actor_id=f"user:{actor_user_id}",
                legs=[
                    LedgerLeg(
                        workspace_id=req_ws,
                        account_id=str(esc["account_id"]),
                        resource_type=res_type,
                        delta_units=-amount,
                        entry_kind="refund",
                        reason=f"Dispute {dispute_id} refunded requester",
                        source_ref=dispute_id,
                    ),
                    LedgerLeg(
                        workspace_id=req_ws,
                        account_id=str(dst["account_id"]),
                        resource_type=res_type,
                        delta_units=amount,
                        entry_kind="refund",
                        reason=f"Dispute {dispute_id} refunded requester",
                        source_ref=dispute_id,
                    ),
                ],
                audit_event_type="resource.dispute_refunded",
                commit=False,
            )
            tx_id = tx["tx_id"]
    else:
        final_status = "verified" if agr["completion_receipt_id"] else "active"

    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE marketplace_disputes
        SET status = 'resolved', resolution = ?, resolved_by = ?,
            resolution_note = ?, resolved_at = ?
        WHERE dispute_id = ?
        """,
        (resolution, actor_user_id, resolution_note.strip()[:500], ts, dispute_id),
    )
    conn.execute(
        "UPDATE marketplace_agreements SET status = ?, updated_at = ? WHERE agreement_id = ?",
        (final_status, ts, str(agr["agreement_id"])),
    )
    if resolution in ("upheld_provider", "refund_requester"):
        _issue_marketplace_receipt(
            conn,
            agreement=dict(agr),
            amount_units=amount,
            ledger_tx_id=tx_id,
            settlement_kind=settlement_kind,
        )
    append_event(
        conn,
        "marketplace.dispute_resolved",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "dispute_id": dispute_id,
            "authority_scope": scope,
            "resolution": resolution,
            "tx_id": tx_id,
        },
        created_at=ts,
    )
    conn.commit()
    return _get_agreement_for_workspace(conn, str(agr["agreement_id"]), workspace_id)


def list_workspace_marketplace_overview(conn: Any, workspace_id: str) -> dict[str, Any]:
    listings = list_listings_for_workspace(conn, workspace_id, include_public=True)
    offers = []
    for r in conn.execute(
        """
        SELECT * FROM marketplace_offers
        WHERE provider_workspace_id = ? OR requester_workspace_id = ?
        ORDER BY created_at DESC
        """,
        (workspace_id, workspace_id),
    ).fetchall():
        item = dict(r)
        if str(item.get("requester_workspace_id")) != workspace_id:
            item.pop("requester_user_id", None)
        offers.append(item)
    agr_rows = conn.execute(
        """
        SELECT agreement_id FROM marketplace_agreements
        WHERE provider_workspace_id = ? OR requester_workspace_id = ?
        ORDER BY created_at DESC
        """,
        (workspace_id, workspace_id),
    ).fetchall()
    agreements = [
        _get_agreement_for_workspace(conn, str(r["agreement_id"]), workspace_id) for r in agr_rows
    ]
    return {
        "workspace_id": workspace_id,
        "listings": listings,
        "offers": offers,
        "agreements": agreements,
        "reputation_independence_note": (
            "Marketplace listings, escrow, and settlements NEVER alter agent Beta LCB reputation."
        ),
    }
