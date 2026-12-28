"""Append-only SHA-256 hash-chained audit log and CLI integrity verifier."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass
from typing import Any

from agentnet.db import connect, is_postgres, utc_now_iso
from agentnet.identity import canonical_json_bytes, sha256_hex

GENESIS_HASH = "0" * 64
_PG_AUDIT_LOCK_ID = 741901
PRIVATE_AUDIT_PREFIXES = (
    "auth.human_login",
    "auth.dev_login",
    "auth.logout",
    "auth.logout_all",
    "auth.firebase_rejected",
    "auth.account_linked",
    "auth.link_rejected",
    "workspace.",
    "mission.",
    "control.workspace_",
    "civilization.",
    "building.",
    "resource.",
    "contribution.",
    "marketplace.",
    "workforce.",
    "governance.",
    "collab.",
    "network.",
)


def is_public_audit_event(event_type: str) -> bool:
    """Return False for tenant-private events that must never leak on public endpoints."""
    return not event_type.startswith(PRIVATE_AUDIT_PREFIXES)


def is_public_audit_record(event_type: str, payload: dict[str, Any] | None) -> bool:
    """Return False for tenant-private event prefixes OR any payload tagged with workspace_id."""
    if not is_public_audit_event(event_type):
        return False
    return not (isinstance(payload, dict) and payload.get("workspace_id") is not None)


@dataclass(frozen=True)
class AuditVerifyResult:
    ok: bool
    count: int
    head_hash: str
    error_seq: int | None = None
    error_reason: str | None = None


def _compute_entry_hash(
    prev_hash: str,
    event_type: str,
    actor_id: str,
    payload: dict[str, Any],
    created_at: str,
) -> str:
    body = canonical_json_bytes(
        {
            "event_type": event_type,
            "actor_id": actor_id,
            "payload": payload,
            "created_at": created_at,
        }
    )
    return sha256_hex(prev_hash.encode("ascii") + b"\n" + body)


def append_event(
    conn: Any,
    event_type: str,
    actor_id: str,
    payload: dict[str, Any],
    *,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Append one hash-chained audit record (caller commits transaction).

    On Postgres, acquires a transaction-scoped advisory lock and computes explicit
    seq = MAX(seq) + 1 so concurrent serverless invocations never fork prev_hash
    or create sequence gaps on rollback.
    """
    ts = created_at or utc_now_iso()
    pg = is_postgres(conn)
    if pg:
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_AUDIT_LOCK_ID,))
        row = conn.execute(
            "SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(row["entry_hash"]) if row else GENESIS_HASH
        next_seq = (int(row["seq"]) + 1) if row else 1
    else:
        row = conn.execute("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = str(row["entry_hash"]) if row else GENESIS_HASH
        next_seq = 0

    payload_json = canonical_json_bytes(payload).decode("utf-8")
    entry_hash = _compute_entry_hash(prev_hash, event_type, actor_id, payload, ts)
    if pg:
        conn.execute(
            """
            INSERT INTO audit_log
                (seq, event_type, actor_id, payload_json, prev_hash, entry_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (next_seq, event_type, actor_id, payload_json, prev_hash, entry_hash, ts),
        )
        seq = next_seq
    else:
        cur = conn.execute(
            """
            INSERT INTO audit_log
                (event_type, actor_id, payload_json, prev_hash, entry_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (event_type, actor_id, payload_json, prev_hash, entry_hash, ts),
        )
        seq = int(cur.lastrowid)
    return {
        "seq": seq,
        "event_type": event_type,
        "actor_id": actor_id,
        "payload": payload,
        "prev_hash": prev_hash,
        "entry_hash": entry_hash,
        "created_at": ts,
    }


def list_events(
    conn: sqlite3.Connection,
    *,
    since_seq: int = 0,
    limit: int = 100,
    public_only: bool = False,
) -> list[dict[str, Any]]:
    """Fetch audit records in ascending seq order (optionally excluding tenant-private events)."""
    fetch_limit = limit * 5 if public_only else limit
    rows = conn.execute(
        """
        SELECT seq, event_type, actor_id, payload_json, prev_hash, entry_hash, created_at
        FROM audit_log
        WHERE seq > ?
        ORDER BY seq ASC
        LIMIT ?
        """,
        (since_seq, fetch_limit),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        evt_type = str(r["event_type"])
        payload = json.loads(r["payload_json"])
        if public_only and not is_public_audit_record(evt_type, payload):
            continue
        out.append(
            {
                "seq": int(r["seq"]),
                "event_type": evt_type,
                "actor_id": str(r["actor_id"]),
                "payload": payload,
                "prev_hash": str(r["prev_hash"]),
                "entry_hash": str(r["entry_hash"]),
                "created_at": str(r["created_at"]),
            }
        )
        if len(out) >= limit:
            break
    return out


def verify_chain(conn: sqlite3.Connection) -> AuditVerifyResult:
    """Walk the full audit log and verify seq continuity, prev_hash links, and SHA-256 hashes."""
    rows = conn.execute(
        """
        SELECT seq, event_type, actor_id, payload_json, prev_hash, entry_hash, created_at
        FROM audit_log
        ORDER BY seq ASC
        """
    ).fetchall()
    expected_prev = GENESIS_HASH
    expected_seq = 1
    count = 0
    for row in rows:
        seq = int(row["seq"])
        count += 1
        if seq != expected_seq:
            return AuditVerifyResult(
                ok=False,
                count=count,
                head_hash=expected_prev,
                error_seq=seq,
                error_reason=f"Sequence gap detected: expected seq {expected_seq}, got {seq}.",
            )
        if str(row["prev_hash"]) != expected_prev:
            return AuditVerifyResult(
                ok=False,
                count=count,
                head_hash=expected_prev,
                error_seq=seq,
                error_reason=f"prev_hash mismatch at seq {seq}.",
            )
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError as exc:
            return AuditVerifyResult(
                ok=False,
                count=count,
                head_hash=expected_prev,
                error_seq=seq,
                error_reason=f"Corrupt payload JSON at seq {seq}: {exc}",
            )
        recomputed = _compute_entry_hash(
            str(row["prev_hash"]),
            str(row["event_type"]),
            str(row["actor_id"]),
            payload,
            str(row["created_at"]),
        )
        if recomputed != str(row["entry_hash"]):
            return AuditVerifyResult(
                ok=False,
                count=count,
                head_hash=expected_prev,
                error_seq=seq,
                error_reason=f"entry_hash mismatch at seq {seq} (record tampered).",
            )
        expected_prev = recomputed
        expected_seq += 1
    return AuditVerifyResult(ok=True, count=count, head_hash=expected_prev)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentnet.audit", description="Audit log verifier")
    sub = parser.add_subparsers(dest="command", required=True)
    p_verify = sub.add_parser("verify", help="Verify hash-chain integrity of audit_log table")
    p_verify.add_argument("--db", default="data/agentnet.db")
    args = parser.parse_args(argv)

    conn = connect(args.db)
    try:
        res = verify_chain(conn)
    finally:
        conn.close()

    if res.ok:
        print(f"AUDIT OK: {res.count} entries verified, head_hash={res.head_hash}")
        return 0
    print(
        f"AUDIT FAILED at seq={res.error_seq}: {res.error_reason} (verified {res.count - 1} prior)",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
