"""Auditable append-only double-entry resource ledger (SQLite + PostgreSQL safe).

Invariants enforced on every transaction:
1. Zero initial balances unless backed by an explicitly authorized allocation.
2. Every transaction creates paired entries sharing one `tx_id` whose `SUM(delta_units) == 0`.
3. Non-source accounts (`treasury`, `building`, `mission_escrow`, `sink`) can NEVER go negative.
4. `Idempotency-Key` records canonical SHA-256 `request_hash`; reuse with changed payload -> 409.
5. `resource_ledger_entries` is append-only (protected by DB triggers in Migration 006).
6. Economic activity NEVER touches `reputation_state` / `reputation_events`.
"""

from __future__ import annotations

import json
import secrets
import threading
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.db import is_postgres, utc_now_iso
from agentnet.discovery import is_emergency_stopped
from agentnet.identity import canonical_json_bytes, sha256_hex

_PG_RESOURCE_LOCK_ID = 741940
_SQLITE_LEDGER_LOCK = threading.RLock()

RESOURCE_TYPES: tuple[str, ...] = (
    "compute_units",
    "materials",
    "research_credits",
    "energy_units",
)


@dataclass(frozen=True)
class LedgerLeg:
    workspace_id: str
    account_id: str
    resource_type: str
    delta_units: int
    entry_kind: str
    reason: str
    source_ref: str


def assert_workspace_not_stopped(conn: Any, workspace_id: str) -> None:
    """Block sensitive state mutations whenever global or workspace emergency stop is active."""
    if is_emergency_stopped(conn):
        raise HTTPException(
            status_code=423,
            detail="Global emergency stop is active. Resume network before proceeding.",
        )
    row = conn.execute(
        "SELECT status, emergency_stop FROM workspaces WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Workspace {workspace_id!r} not found.")
    if str(row["status"]) == "paused" or bool(row["emergency_stop"]):
        raise HTTPException(
            status_code=423,
            detail="Workspace is paused or under emergency stop. Resume workspace first.",
        )


def acquire_ledger_lock(conn: Any) -> None:
    """Acquire transaction-scoped advisory lock on Postgres (safe under PgBouncer pooling)."""
    if is_postgres(conn):
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_RESOURCE_LOCK_ID,))


def ensure_account(
    conn: Any,
    *,
    workspace_id: str,
    account_kind: str,
    owner_ref: str,
    resource_type: str,
) -> dict[str, Any]:
    """Ensure a zero-balance account exists for `(workspace_id, kind, owner_ref, resource)`."""
    if resource_type not in RESOURCE_TYPES:
        raise HTTPException(status_code=422, detail=f"Unsupported resource_type {resource_type!r}.")
    row = conn.execute(
        """
        SELECT * FROM resource_accounts
        WHERE workspace_id = ? AND account_kind = ? AND owner_ref = ? AND resource_type = ?
        """,
        (workspace_id, account_kind, owner_ref, resource_type),
    ).fetchone()
    if row:
        return dict(row)
    account_id = f"acc_{secrets.token_hex(8)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO resource_accounts (
            account_id, workspace_id, account_kind, owner_ref, resource_type,
            balance_units, updated_at
        ) VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (account_id, workspace_id, account_kind, owner_ref, resource_type, ts),
    )
    row = conn.execute(
        """
        SELECT * FROM resource_accounts
        WHERE workspace_id = ? AND account_kind = ? AND owner_ref = ? AND resource_type = ?
        """,
        (workspace_id, account_kind, owner_ref, resource_type),
    ).fetchone()
    assert row is not None
    return dict(row)


def ensure_default_workspace_accounts(conn: Any, workspace_id: str) -> None:
    """Provision zero-balance treasury, external_source, sink, and escrow accounts."""
    for res_type in RESOURCE_TYPES:
        for kind in ("treasury", "external_source", "sink"):
            ensure_account(
                conn,
                workspace_id=workspace_id,
                account_kind=kind,
                owner_ref=workspace_id if kind != "external_source" else "authorized_issuance",
                resource_type=res_type,
            )


def _next_ledger_seq(conn: Any) -> int:
    row = conn.execute("SELECT MAX(seq) AS max_seq FROM resource_ledger_entries").fetchone()
    return (int(row["max_seq"]) + 1) if (row and row["max_seq"] is not None) else 1


def _request_hash(payload: dict[str, Any]) -> str:
    return sha256_hex(canonical_json_bytes(payload))


def _check_idempotency(
    conn: Any,
    *,
    workspace_id: str,
    operation: str,
    idempotency_key: str | None,
    req_hash: str,
) -> dict[str, Any] | None:
    if not idempotency_key:
        return None
    row = conn.execute(
        """
        SELECT request_hash, response_json
        FROM ledger_idempotency
        WHERE workspace_id = ? AND idempotency_key = ? AND operation = ?
        """,
        (workspace_id, idempotency_key, operation),
    ).fetchone()
    if not row:
        return None
    if str(row["request_hash"]) != req_hash:
        raise HTTPException(
            status_code=409,
            detail="Idempotency-Key was already used with a different request payload.",
        )
    cached = json.loads(str(row["response_json"]))
    if isinstance(cached, dict):
        return {**cached, "idempotent_replay": True}
    return cached


def _save_idempotency(
    conn: Any,
    *,
    workspace_id: str,
    operation: str,
    idempotency_key: str | None,
    req_hash: str,
    tx_id: str | None,
    response_body: dict[str, Any],
    status_code: int = 200,
) -> None:
    if not idempotency_key:
        return
    conn.execute(
        """
        INSERT INTO ledger_idempotency (
            workspace_id, idempotency_key, operation, request_hash,
            tx_id, response_json, status_code, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            idempotency_key,
            operation,
            req_hash,
            tx_id,
            json.dumps(response_body, separators=(",", ":"), default=str),
            status_code,
            utc_now_iso(),
        ),
    )


def post_balanced_transaction(
    conn: Any,
    *,
    auth_workspace_id: str,
    operation: str,
    actor_id: str,
    legs: list[LedgerLeg],
    idempotency_key: str | None = None,
    request_payload: dict[str, Any] | None = None,
    audit_event_type: str = "resource.ledger_posted",
    commit: bool = True,
) -> dict[str, Any]:
    """Post an atomic balanced double-entry transaction (`SUM(delta_units) == 0`)."""
    if len(legs) < 2:
        raise HTTPException(status_code=422, detail="Ledger transaction requires at least 2 legs.")

    # Verify conservation invariant per resource_type BEFORE writing any row.
    by_resource: dict[str, int] = {}
    for leg in legs:
        if leg.resource_type not in RESOURCE_TYPES:
            raise HTTPException(
                status_code=422, detail=f"Unsupported resource_type {leg.resource_type!r}."
            )
        if leg.delta_units == 0:
            raise HTTPException(status_code=422, detail="Ledger delta_units must be non-zero.")
        by_resource[leg.resource_type] = by_resource.get(leg.resource_type, 0) + int(
            leg.delta_units
        )
    for res_type, net in by_resource.items():
        if net != 0:
            raise HTTPException(
                status_code=500,
                detail=f"Unbalanced ledger transaction for {res_type}: net={net} (must equal 0).",
            )

    req_hash = _request_hash(
        request_payload
        if request_payload is not None
        else {
            "operation": operation,
            "legs": [
                {
                    "ws": leg.workspace_id,
                    "acc": leg.account_id,
                    "res": leg.resource_type,
                    "delta": leg.delta_units,
                    "kind": leg.entry_kind,
                    "ref": leg.source_ref,
                }
                for leg in legs
            ],
        }
    )

    clean_idem = idempotency_key.strip()[:120] if idempotency_key else None
    lock_ctx = _SQLITE_LEDGER_LOCK if not is_postgres(conn) else _NullContext()
    with lock_ctx:
        try:
            acquire_ledger_lock(conn)
            replay = _check_idempotency(
                conn,
                workspace_id=auth_workspace_id,
                operation=operation,
                idempotency_key=clean_idem,
                req_hash=req_hash,
            )
            if replay is not None:
                return replay

            # Lock & validate every referenced account row in deterministic sorted order.
            tx_id = f"tx_{secrets.token_hex(8)}"
            ts = utc_now_iso()
            unique_accounts = sorted({(leg.workspace_id, leg.account_id) for leg in legs})
            locked_rows: dict[tuple[str, str], dict[str, Any]] = {}
            for ws_id, acc_id in unique_accounts:
                sql = (
                    "SELECT * FROM resource_accounts WHERE workspace_id = ? AND account_id = ?"
                    + (" FOR UPDATE" if is_postgres(conn) else "")
                )
                row = conn.execute(sql, (ws_id, acc_id)).fetchone()
                if not row:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Resource account {acc_id!r} not found in workspace {ws_id!r}.",
                    )
                locked_rows[(ws_id, acc_id)] = dict(row)

            # Check resource type match and simulate final balances to reject negative non-source.
            simulated_balances = {k: int(v["balance_units"]) for k, v in locked_rows.items()}
            for leg in legs:
                key = (leg.workspace_id, leg.account_id)
                acc = locked_rows[key]
                if str(acc["resource_type"]) != leg.resource_type:
                    raise HTTPException(
                        status_code=422,
                        detail="Ledger entry resource_type does not match target account.",
                    )
                simulated_balances[key] += int(leg.delta_units)
                if str(acc["account_kind"]) != "external_source" and simulated_balances[key] < 0:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Insufficient {leg.resource_type} balance in "
                            f"{acc['account_kind']} account."
                        ),
                    )

            next_seq = _next_ledger_seq(conn)
            entries_out: list[dict[str, Any]] = []
            for leg in legs:
                entry_id = f"led_{secrets.token_hex(8)}"
                conn.execute(
                    """
                    INSERT INTO resource_ledger_entries (
                        entry_id, seq, tx_id, workspace_id, account_id, resource_type,
                        delta_units, entry_kind, reason, source_ref, actor_id,
                        idempotency_key, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry_id,
                        next_seq,
                        tx_id,
                        leg.workspace_id,
                        leg.account_id,
                        leg.resource_type,
                        int(leg.delta_units),
                        leg.entry_kind,
                        leg.reason[:240],
                        leg.source_ref[:140],
                        actor_id,
                        clean_idem,
                        ts,
                    ),
                )
                entries_out.append(
                    {
                        "entry_id": entry_id,
                        "seq": next_seq,
                        "tx_id": tx_id,
                        "workspace_id": leg.workspace_id,
                        "account_id": leg.account_id,
                        "resource_type": leg.resource_type,
                        "delta_units": int(leg.delta_units),
                        "entry_kind": leg.entry_kind,
                        "reason": leg.reason[:240],
                        "source_ref": leg.source_ref[:140],
                        "actor_id": actor_id,
                        "created_at": ts,
                    }
                )
                next_seq += 1

            for (ws_id, acc_id), new_bal in simulated_balances.items():
                conn.execute(
                    """
                    UPDATE resource_accounts
                    SET balance_units = ?, updated_at = ?
                    WHERE workspace_id = ? AND account_id = ?
                    """,
                    (new_bal, ts, ws_id, acc_id),
                )

            result = {
                "tx_id": tx_id,
                "workspace_id": auth_workspace_id,
                "operation": operation,
                "entries": entries_out,
                "balances_after": {acc_id: bal for (_, acc_id), bal in simulated_balances.items()},
                "created_at": ts,
                "idempotent_replay": False,
            }
            _save_idempotency(
                conn,
                workspace_id=auth_workspace_id,
                operation=operation,
                idempotency_key=clean_idem,
                req_hash=req_hash,
                tx_id=tx_id,
                response_body=result,
            )
            append_event(
                conn,
                audit_event_type,
                actor_id,
                {
                    "workspace_id": auth_workspace_id,
                    "tx_id": tx_id,
                    "operation": operation,
                    "entry_count": len(entries_out),
                },
                created_at=ts,
            )
            if commit:
                conn.commit()
            return result
        except Exception:
            if commit:
                conn.rollback()
            raise


class _NullContext:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: Any) -> None:
        return None


def allocate_resources(
    conn: Any,
    *,
    workspace_id: str,
    resource_type: str,
    amount_units: int,
    reason: str,
    source_ref: str,
    actor_id: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Explicit owner-authorized credit into treasury paired against external_source."""
    assert_workspace_not_stopped(conn, workspace_id)
    if amount_units <= 0:
        raise HTTPException(status_code=422, detail="amount_units must be strictly positive.")
    if not source_ref.strip():
        raise HTTPException(
            status_code=422, detail="source_ref provenance is required for allocations."
        )
    ensure_default_workspace_accounts(conn, workspace_id)
    src = ensure_account(
        conn,
        workspace_id=workspace_id,
        account_kind="external_source",
        owner_ref="authorized_issuance",
        resource_type=resource_type,
    )
    dst = ensure_account(
        conn,
        workspace_id=workspace_id,
        account_kind="treasury",
        owner_ref=workspace_id,
        resource_type=resource_type,
    )
    return post_balanced_transaction(
        conn,
        auth_workspace_id=workspace_id,
        operation="allocate",
        actor_id=actor_id,
        idempotency_key=idempotency_key,
        request_payload={
            "operation": "allocate",
            "workspace_id": workspace_id,
            "resource_type": resource_type,
            "amount_units": int(amount_units),
            "source_ref": source_ref.strip(),
            "reason": reason.strip(),
        },
        legs=[
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=str(src["account_id"]),
                resource_type=resource_type,
                delta_units=-int(amount_units),
                entry_kind="allocation",
                reason=reason.strip(),
                source_ref=source_ref.strip(),
            ),
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=str(dst["account_id"]),
                resource_type=resource_type,
                delta_units=int(amount_units),
                entry_kind="allocation",
                reason=reason.strip(),
                source_ref=source_ref.strip(),
            ),
        ],
        audit_event_type="resource.allocated",
    )


def transfer_internal_resources(
    conn: Any,
    *,
    workspace_id: str,
    from_account_id: str,
    to_account_id: str,
    resource_type: str,
    amount_units: int,
    reason: str,
    source_ref: str,
    actor_id: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Authorized atomic transfer between two accounts STRICTLY inside `workspace_id`."""
    assert_workspace_not_stopped(conn, workspace_id)
    if amount_units <= 0:
        raise HTTPException(status_code=422, detail="amount_units must be strictly positive.")
    if from_account_id == to_account_id:
        raise HTTPException(status_code=422, detail="Source and target accounts must differ.")
    # Block transferring from external_source via regular transfer endpoint.
    src_row = conn.execute(
        "SELECT account_kind FROM resource_accounts WHERE workspace_id = ? AND account_id = ?",
        (workspace_id, from_account_id),
    ).fetchone()
    if not src_row:
        raise HTTPException(status_code=404, detail="Source account not found in workspace.")
    if str(src_row["account_kind"]) == "external_source":
        raise HTTPException(
            status_code=403,
            detail="Cannot transfer directly from external_source; use authorized allocation.",
        )
    dst_row = conn.execute(
        "SELECT account_id FROM resource_accounts WHERE workspace_id = ? AND account_id = ?",
        (workspace_id, to_account_id),
    ).fetchone()
    if not dst_row:
        raise HTTPException(status_code=404, detail="Destination account not found in workspace.")

    return post_balanced_transaction(
        conn,
        auth_workspace_id=workspace_id,
        operation="transfer",
        actor_id=actor_id,
        idempotency_key=idempotency_key,
        request_payload={
            "operation": "transfer",
            "workspace_id": workspace_id,
            "from_account_id": from_account_id,
            "to_account_id": to_account_id,
            "resource_type": resource_type,
            "amount_units": int(amount_units),
            "source_ref": source_ref.strip() or "internal_transfer",
            "reason": reason.strip(),
        },
        legs=[
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=from_account_id,
                resource_type=resource_type,
                delta_units=-int(amount_units),
                entry_kind="transfer",
                reason=reason.strip(),
                source_ref=source_ref.strip() or "internal_transfer",
            ),
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=to_account_id,
                resource_type=resource_type,
                delta_units=int(amount_units),
                entry_kind="transfer",
                reason=reason.strip(),
                source_ref=source_ref.strip() or "internal_transfer",
            ),
        ],
        audit_event_type="resource.transferred",
    )


def list_workspace_accounts(conn: Any, workspace_id: str) -> list[dict[str, Any]]:
    ensure_default_workspace_accounts(conn, workspace_id)
    conn.commit()
    rows = conn.execute(
        """
        SELECT account_id, workspace_id, account_kind, owner_ref,
               resource_type, balance_units, updated_at
        FROM resource_accounts
        WHERE workspace_id = ?
        ORDER BY account_kind ASC, resource_type ASC, owner_ref ASC
        """,
        (workspace_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_workspace_ledger(
    conn: Any, workspace_id: str, *, limit: int = 100, resource_type: str | None = None
) -> list[dict[str, Any]]:
    if resource_type:
        rows = conn.execute(
            """
            SELECT * FROM resource_ledger_entries
            WHERE workspace_id = ? AND resource_type = ?
            ORDER BY seq DESC LIMIT ?
            """,
            (workspace_id, resource_type, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM resource_ledger_entries
            WHERE workspace_id = ?
            ORDER BY seq DESC LIMIT ?
            """,
            (workspace_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def reconcile_workspace_ledger(conn: Any, workspace_id: str) -> dict[str, Any]:
    """Verify full double-entry conservation, account balance parity, and non-negativity."""
    ensure_default_workspace_accounts(conn, workspace_id)
    conn.commit()
    accounts = conn.execute(
        "SELECT * FROM resource_accounts WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    account_mismatches: list[dict[str, Any]] = []
    negative_violations: list[dict[str, Any]] = []
    for acc in accounts:
        acc_id = str(acc["account_id"])
        cached = int(acc["balance_units"])
        sum_row = conn.execute(
            """
            SELECT COALESCE(SUM(delta_units), 0) AS total
            FROM resource_ledger_entries
            WHERE workspace_id = ? AND account_id = ?
            """,
            (workspace_id, acc_id),
        ).fetchone()
        computed = int(sum_row["total"]) if sum_row else 0
        if cached != computed:
            account_mismatches.append(
                {
                    "account_id": acc_id,
                    "account_kind": str(acc["account_kind"]),
                    "resource_type": str(acc["resource_type"]),
                    "cached_balance": cached,
                    "computed_balance": computed,
                }
            )
        if str(acc["account_kind"]) != "external_source" and cached < 0:
            negative_violations.append(
                {
                    "account_id": acc_id,
                    "account_kind": str(acc["account_kind"]),
                    "resource_type": str(acc["resource_type"]),
                    "balance_units": cached,
                }
            )

    # Check every transaction touching this workspace sums to 0 across all accounts/resources.
    tx_rows = conn.execute(
        """
        SELECT tx_id, resource_type, SUM(delta_units) AS net
        FROM resource_ledger_entries
        WHERE tx_id IN (SELECT DISTINCT tx_id FROM resource_ledger_entries WHERE workspace_id = ?)
        GROUP BY tx_id, resource_type
        HAVING SUM(delta_units) != 0
        """,
        (workspace_id,),
    ).fetchall()
    unbalanced_txs = [
        {"tx_id": str(r["tx_id"]), "resource_type": str(r["resource_type"]), "net": int(r["net"])}
        for r in tx_rows
    ]

    entry_count = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM resource_ledger_entries WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()["c"]
    )
    ok = not account_mismatches and not unbalanced_txs and not negative_violations
    return {
        "ok": ok,
        "workspace_id": workspace_id,
        "account_count": len(accounts),
        "entry_count": entry_count,
        "account_mismatches": account_mismatches,
        "unbalanced_transactions": unbalanced_txs,
        "negative_balance_violations": negative_violations,
        "checked_at": utc_now_iso(),
    }
