"""Unit tests for serverless/Vercel adaptations (dialect, env keys, rate limits, polling)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from agentnet.cli import main as cli_main
from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect, init_db, translate_sqlite_to_pg
from agentnet.identity import (
    IdentityError,
    b64url_encode,
    generate_keypair,
    load_or_create_keypair_from_env_or_file,
    pubkey_to_b64,
)
from agentnet.ratelimit import check_and_consume_limit


def test_translate_sqlite_to_pg_preserves_quotes_and_insert_or_ignore() -> None:
    q = "INSERT OR IGNORE INTO server_keys (key_id, pubkey_b64) VALUES (?, ?);"
    assert translate_sqlite_to_pg(q) == (
        "INSERT INTO server_keys (key_id, pubkey_b64) VALUES (%s, %s) ON CONFLICT DO NOTHING;"
    )
    quoted = "SELECT * FROM t WHERE a = '?' AND b = '100%' AND c = ?"
    assert translate_sqlite_to_pg(quoted) == (
        "SELECT * FROM t WHERE a = '?' AND b = '100%' AND c = %s"
    )


def test_env_keypair_loading_pem_and_raw_and_serverless_fail_closed(tmp_path: Path) -> None:
    priv_pem, pub_pem = generate_keypair()
    pem_text = priv_pem.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    priv_raw, pub_raw = generate_keypair()
    raw_b64 = b64url_encode(
        priv_raw.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )

    bundle = json.dumps({"server": pem_text, "agent_x": raw_b64})
    cfg = Settings(agentnet_keys_json=bundle, is_serverless=True, keys_dir=tmp_path)

    _, loaded_pub_pem = load_or_create_keypair_from_env_or_file(
        "server", tmp_path / "server.pem", settings=cfg
    )
    assert pubkey_to_b64(loaded_pub_pem) == pubkey_to_b64(pub_pem)

    _, loaded_pub_raw = load_or_create_keypair_from_env_or_file(
        "agent_x", tmp_path / "agent_x.pem", settings=cfg
    )
    assert pubkey_to_b64(loaded_pub_raw) == pubkey_to_b64(pub_raw)

    with pytest.raises(IdentityError):
        load_or_create_keypair_from_env_or_file("missing_key", tmp_path / "m.pem", settings=cfg)

    with pytest.raises(IdentityError):
        load_or_create_keypair_from_env_or_file(
            "server", tmp_path / "s.pem", settings=Settings(is_serverless=True, keys_dir=tmp_path)
        )


def test_check_and_consume_limit_window_rollover(tmp_path: Path) -> None:
    db_path = tmp_path / "rl.db"
    init_db(db_path)
    conn = connect(db_path)
    try:
        assert check_and_consume_limit(
            conn, bucket_key="ip:1.2.3.4", limit=2, window_seconds=60, now_ts=120
        ) == (True, 0)
        assert check_and_consume_limit(
            conn, bucket_key="ip:1.2.3.4", limit=2, window_seconds=60, now_ts=130
        ) == (True, 0)
        allowed, retry = check_and_consume_limit(
            conn, bucket_key="ip:1.2.3.4", limit=2, window_seconds=60, now_ts=140
        )
        assert allowed is False
        assert retry == 40
        # Next window resets cleanly
        assert check_and_consume_limit(
            conn, bucket_key="ip:1.2.3.4", limit=2, window_seconds=60, now_ts=180
        ) == (True, 0)
    finally:
        conn.close()


def test_api_events_poll_and_rate_limit_enforcement(tmp_path: Path) -> None:
    cfg = Settings(
        db_path=tmp_path / "app.db",
        keys_dir=tmp_path / "keys",
        admin_token="secret-admin",
        gemini_api_key="dummy-key-not-called",
        gemini_model="gemini-3.5-flash-lite",
        rate_limit_tasks_per_ip=2,
        rate_limit_window_seconds=600,
        rate_limit_global_daily=10,
        rate_limit_write_per_ip_per_min=2,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Initial poll cursor (-1) returns empty events + current latest_seq
        init_poll = client.get("/api/events/poll?since_seq=-1").json()
        assert init_poll["events"] == []
        cursor = init_poll["latest_seq"]
        assert cursor >= 1

        # Trigger an auth rejection and confirm /api/events/poll maps it to security.rejected
        bad = client.post("/api/agents/verify-request", headers={"X-Agent-Id": "ghost"})
        assert bad.status_code == 401
        next_poll = client.get(f"/api/events/poll?since_seq={cursor}").json()
        assert any(e["event_type"] == "security.rejected" for e in next_poll["events"])

        # Per-IP write rate limit triggers 429 on the 3rd request from the same forwarded IP
        hdr = {"X-Forwarded-For": "203.0.113.9, 10.0.0.1"}
        for _ in range(2):
            r = client.post("/api/challenges", json={"subject_id": "agent-a"}, headers=hdr)
            assert r.status_code == 200
        blocked = client.post("/api/challenges", json={"subject_id": "agent-a"}, headers=hdr)
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1

        # Valid ADMIN_TOKEN bypasses anonymous limit
        bypass = client.post(
            "/api/challenges",
            json={"subject_id": "agent-a"},
            headers={**hdr, "Authorization": "Bearer secret-admin"},
        )
        assert bypass.status_code == 200


def test_generate_vercel_keys_cli_does_not_print_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentnet.agents.roster import DEFAULT_SPECS

    out_file = tmp_path / "vercel-keys.json"
    code = cli_main(["generate-vercel-keys", "--out", str(out_file)])
    assert code == 0
    captured = capsys.readouterr()
    assert "BEGIN PRIVATE KEY" not in captured.out
    data = json.loads(out_file.read_text(encoding="utf-8"))
    expected = {"server"}
    for spec in DEFAULT_SPECS:
        expected.add(f"owner_{spec.owner_id}")
        expected.add(f"agent_{spec.agent_id}")
    assert set(data.keys()) == expected
    assert len(data) == 7
