"""Durable normalized event outbox supporting workspace filtering and replay cursors."""

from __future__ import annotations

import json
import secrets
from typing import Any

from agentnet.db import is_postgres, utc_now_iso

_PG_OUTBOX_LOCK_ID = 741920


def emit_outbox_event(
    conn: Any,
    *,
    event_type: str,
    actor_id: str,
    data: dict[str, Any],
    workspace_id: str | None = None,
    mission_id: str | None = None,
    event_id: str | None = None,
    bus: Any | None = None,
) -> dict[str, Any]:
    """Persist one normalized event envelope to `outbox_events` and optionally fan out to SSE."""
    if is_postgres(conn):
        conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_OUTBOX_LOCK_ID,))
    row = conn.execute("SELECT MAX(seq) AS max_seq FROM outbox_events").fetchone()
    next_seq = (int(row["max_seq"]) + 1) if (row and row["max_seq"] is not None) else 1
    eid = event_id or f"evt_{secrets.token_hex(8)}"
    ts = utc_now_iso()
    payload_json = json.dumps(data, separators=(",", ":"), default=str)
    conn.execute(
        """
        INSERT INTO outbox_events
            (seq, event_id, type, timestamp, workspace_id, mission_id, actor_id, data_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (next_seq, eid, event_type, ts, workspace_id, mission_id, actor_id, payload_json),
    )
    conn.commit()
    envelope = {
        "seq": next_seq,
        "event_id": eid,
        "type": event_type,
        "timestamp": ts,
        "workspace_id": workspace_id,
        "mission_id": mission_id,
        "actor_id": actor_id,
        "data": data,
    }
    if bus is not None:
        # Include outbox_seq so SSE id: stays in one monotonic cursor space.
        bus.publish(
            event_type,
            {
                **data,
                "outbox_seq": next_seq,
                "event_id": eid,
                "workspace_id": workspace_id,
                "mission_id": mission_id,
                "actor_id": actor_id,
            },
        )
    return envelope


def latest_outbox_seq(conn: Any) -> int:
    row = conn.execute("SELECT MAX(seq) AS max_seq FROM outbox_events").fetchone()
    return int(row["max_seq"]) if (row and row["max_seq"] is not None) else 0


def list_outbox_events(
    conn: Any,
    *,
    since_seq: int = 0,
    allowed_workspace_ids: set[str] | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Fetch normalized events after `since_seq`, strictly scoped to authorized workspaces."""
    if allowed_workspace_ids is None or not allowed_workspace_ids:
        rows = conn.execute(
            """
            SELECT seq, event_id, type, timestamp, workspace_id, mission_id, actor_id, data_json
            FROM outbox_events
            WHERE seq > ? AND workspace_id IS NULL
            ORDER BY seq ASC
            LIMIT ?
            """,
            (since_seq, limit),
        ).fetchall()
    else:
        placeholders = ",".join("?" for _ in allowed_workspace_ids)
        params: list[Any] = [since_seq, *sorted(allowed_workspace_ids), limit]
        rows = conn.execute(
            f"""
            SELECT seq, event_id, type, timestamp, workspace_id, mission_id, actor_id, data_json
            FROM outbox_events
            WHERE seq > ? AND (workspace_id IS NULL OR workspace_id IN ({placeholders}))
            ORDER BY seq ASC
            LIMIT ?
            """,
            params,
        ).fetchall()

    return [
        {
            "seq": int(r["seq"]),
            "event_id": str(r["event_id"]),
            "type": str(r["type"]),
            "timestamp": str(r["timestamp"]),
            "workspace_id": r["workspace_id"],
            "mission_id": r["mission_id"],
            "actor_id": str(r["actor_id"]),
            "data": json.loads(r["data_json"]),
        }
        for r in rows
    ]


def enqueue_outbox_deliveries(
    conn: Any, *, consumer_name: str, workspace_id: str | None = None, limit: int = 50
) -> int:
    """Create durable delivery tracking records for unprocessed outbox events."""
    from agentnet.db import utc_now_iso

    if workspace_id:
        rows = conn.execute(
            """
            SELECT seq, workspace_id FROM outbox_events
            WHERE workspace_id = ?
              AND seq NOT IN (
                  SELECT outbox_seq FROM outbox_deliveries WHERE consumer_name = ?
              )
            ORDER BY seq ASC LIMIT ?
            """,
            (workspace_id, consumer_name, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT seq, workspace_id FROM outbox_events
            WHERE seq NOT IN (
                SELECT outbox_seq FROM outbox_deliveries WHERE consumer_name = ?
            )
            ORDER BY seq ASC LIMIT ?
            """,
            (consumer_name, limit),
        ).fetchall()
    ts = utc_now_iso()
    count = 0
    for r in rows:
        did = f"dlv_{secrets.token_hex(8)}"
        conn.execute(
            """
            INSERT OR IGNORE INTO outbox_deliveries (
                delivery_id, outbox_seq, consumer_name, workspace_id,
                status, attempts, next_retry_at, last_error, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', 0, NULL, NULL, ?)
            """,
            (did, int(r["seq"]), consumer_name, r["workspace_id"], ts),
        )
        count += 1
    conn.commit()
    return count


def process_outbox_deliveries(
    conn: Any,
    *,
    consumer_name: str,
    handler: Any,
    workspace_id: str | None = None,
    max_attempts: int = 3,
    limit: int = 50,
) -> dict[str, int]:
    """Process pending/retry outbox deliveries with bounded retries and dead-lettering."""
    from datetime import timedelta

    from agentnet.db import utc_now, utc_now_iso

    enqueue_outbox_deliveries(
        conn, consumer_name=consumer_name, workspace_id=workspace_id, limit=limit
    )
    now = utc_now()
    now_iso = utc_now_iso(now)
    if workspace_id:
        rows = conn.execute(
            """
            SELECT d.*, o.event_id, o.type, o.timestamp, o.mission_id, o.actor_id, o.data_json
            FROM outbox_deliveries d
            JOIN outbox_events o ON o.seq = d.outbox_seq
            WHERE d.consumer_name = ? AND d.workspace_id = ?
              AND d.status IN ('pending', 'retry')
              AND (d.next_retry_at IS NULL OR d.next_retry_at <= ?)
            ORDER BY d.outbox_seq ASC LIMIT ?
            """,
            (consumer_name, workspace_id, now_iso, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT d.*, o.event_id, o.type, o.timestamp, o.mission_id, o.actor_id, o.data_json
            FROM outbox_deliveries d
            JOIN outbox_events o ON o.seq = d.outbox_seq
            WHERE d.consumer_name = ?
              AND d.status IN ('pending', 'retry')
              AND (d.next_retry_at IS NULL OR d.next_retry_at <= ?)
            ORDER BY d.outbox_seq ASC LIMIT ?
            """,
            (consumer_name, now_iso, limit),
        ).fetchall()

    stats = {"delivered": 0, "retried": 0, "dead_letter": 0}
    for r in rows:
        did = str(r["delivery_id"])
        attempts = int(r["attempts"] or 0) + 1
        envelope = {
            "seq": int(r["outbox_seq"]),
            "event_id": str(r["event_id"]),
            "type": str(r["type"]),
            "timestamp": str(r["timestamp"]),
            "workspace_id": r["workspace_id"],
            "mission_id": r["mission_id"],
            "actor_id": str(r["actor_id"]),
            "data": json.loads(r["data_json"]),
        }
        try:
            handler(envelope)
            conn.execute(
                """
                UPDATE outbox_deliveries
                SET status = 'delivered', attempts = ?, next_retry_at = NULL,
                    last_error = NULL, updated_at = ?
                WHERE delivery_id = ?
                """,
                (attempts, utc_now_iso(), did),
            )
            stats["delivered"] += 1
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"[:300]
            if attempts >= max_attempts:
                conn.execute(
                    """
                    UPDATE outbox_deliveries
                    SET status = 'dead_letter', attempts = ?, next_retry_at = NULL,
                        last_error = ?, updated_at = ?
                    WHERE delivery_id = ?
                    """,
                    (attempts, err, utc_now_iso(), did),
                )
                stats["dead_letter"] += 1
            else:
                backoff = utc_now_iso(now + timedelta(seconds=min(60, 2**attempts)))
                conn.execute(
                    """
                    UPDATE outbox_deliveries
                    SET status = 'retry', attempts = ?, next_retry_at = ?,
                        last_error = ?, updated_at = ?
                    WHERE delivery_id = ?
                    """,
                    (attempts, backoff, err, utc_now_iso(), did),
                )
                stats["retried"] += 1
    conn.commit()
    return stats


def list_outbox_deliveries(
    conn: Any, *, workspace_id: str, limit: int = 100
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM outbox_deliveries
        WHERE workspace_id = ?
        ORDER BY outbox_seq DESC LIMIT ?
        """,
        (workspace_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]
