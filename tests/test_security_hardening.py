"""Tests for SSRF validation and isolated attack simulation sandbox (live DB untouched)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.security.isolation import run_isolated_simulation
from agentnet.security.ssrf import SSRFError, validate_outbound_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/card.json",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.1/card.json",
        "http://192.168.1.1/card.json",
        "http://127.0.0.1:8000/.well-known/agent-card.json",
        "http://user:pass@example.com/card.json",
    ],
)
def test_ssrf_blocks_dangerous_urls(bad_url: str) -> None:
    with pytest.raises(SSRFError):
        validate_outbound_url(bad_url, allow_loopback=False)


def test_ssrf_allows_loopback_only_when_explicitly_opted_in() -> None:
    assert (
        validate_outbound_url("http://127.0.0.1:8000/test", allow_loopback=True)
        == "http://127.0.0.1:8000/test"
    )


@pytest.mark.asyncio
async def test_isolated_attack_simulation_never_mutates_live_db(tmp_path: Path) -> None:
    admin_tok = "adm-iso-test"
    app = create_app(
        Settings(
            app_env="development",
            db_path=tmp_path / "live.db",
            keys_dir=tmp_path / "live_keys",
            admin_token=admin_tok,
        )
    )
    with TestClient(app) as client:
        before_agents = len(client.get("/api/agents").json())
        before_audit = client.get("/api/audit/verify").json()["count"]
        assert before_agents == 3

        # Run full real impersonation attack in isolated ephemeral sandbox.
        sim = await run_isolated_simulation("impersonation")
        assert sim["environment_label"] == "ISOLATED_SANDBOX"
        assert sim["overall_verdict"] == "BLOCKED"
        assert "ISOLATED SANDBOX" in sim["output"]

        # Confirm live DB was NOT mutated at all (zero attack owners/agents/audit rows!).
        assert len(client.get("/api/agents").json()) == before_agents
        assert client.get("/api/audit/verify").json()["count"] == before_audit

        # Legacy POST /api/lab/run-attack also runs isolated & requires auth.
        unauth = client.post("/api/lab/run-attack", json={"attack": "bad_work"})
        assert unauth.status_code == 401
        ok = client.post(
            "/api/lab/run-attack",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"attack": "bad_work"},
        )
        assert ok.status_code == 200
        assert ok.json()["environment_label"] == "ISOLATED_SANDBOX"
        assert ok.json()["overall_verdict"] == "BLOCKED"
        assert len(client.get("/api/agents").json()) == before_agents
