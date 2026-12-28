"""Unit tests for append-only hash-chained audit log and tamper detection."""

from __future__ import annotations

from pathlib import Path

from agentnet.audit import append_event, list_events, verify_chain
from agentnet.db import connect, init_db


def test_audit_chain_intact_and_tamper_detection(tmp_path: Path) -> None:
    db_file = tmp_path / "audit.db"
    init_db(db_file)
    conn = connect(db_file)
    try:
        append_event(conn, "owner.approved", "admin", {"owner_id": "aurora"})
        append_event(conn, "agent.registered", "planner-1", {"name": "Planner-Alpha"})
        append_event(conn, "task.completed", "system", {"task_id": "t1", "outcome": "pass"})
        conn.commit()

        res = verify_chain(conn)
        assert res.ok is True
        assert res.count == 3
        assert len(list_events(conn, since_seq=1, limit=10)) == 2

        # Tamper payload of row 2
        conn.execute(
            "UPDATE audit_log SET payload_json = ? WHERE seq = 2",
            ('{"name":"Evil-Impostor"}',),
        )
        conn.commit()
        bad = verify_chain(conn)
        assert bad.ok is False
        assert bad.error_seq == 2
        assert "tampered" in (bad.error_reason or "")
    finally:
        conn.close()


def test_audit_chain_detects_deleted_row(tmp_path: Path) -> None:
    db_file = tmp_path / "audit_gap.db"
    init_db(db_file)
    conn = connect(db_file)
    try:
        append_event(conn, "e1", "a", {"i": 1})
        append_event(conn, "e2", "a", {"i": 2})
        append_event(conn, "e3", "a", {"i": 3})
        conn.commit()

        conn.execute("DELETE FROM audit_log WHERE seq = 2")
        conn.commit()

        bad = verify_chain(conn)
        assert bad.ok is False
        assert bad.error_seq == 3
        assert "gap" in (bad.error_reason or "").lower()
    finally:
        conn.close()
