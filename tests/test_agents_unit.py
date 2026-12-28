"""Unit tests for ADK/A2A agent card signing, JSON parsing, token ledger, and bootstrap."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentnet.agents.common import (
    TokenLedger,
    build_signed_agent_card,
    ensure_gemini_env,
    extract_json_object,
)
from agentnet.agents.planner import PLANNER_SPEC
from agentnet.agents.roster import bootstrap_default_agents
from agentnet.config import Settings
from agentnet.db import connect, init_db
from agentnet.identity import generate_keypair, verify_agent_card
from agentnet.registry import list_agent_profiles


def test_extract_json_object_handles_fences_and_malformed() -> None:
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Here is it: {"ok": true} done') == {"ok": True}
    assert extract_json_object("not json at all") == "not json at all"
    assert extract_json_object("") == ""


def test_ensure_gemini_env_refuses_missing_model() -> None:
    with pytest.raises(RuntimeError, match="GEMINI_MODEL is missing"):
        ensure_gemini_env(Settings(gemini_api_key="dummy-non-empty", gemini_model=""))


def test_signed_card_and_bootstrap_default_agents_neutral_prior(tmp_path: Path) -> None:
    priv, pub = generate_keypair()
    card = build_signed_agent_card(
        PLANNER_SPEC,
        rpc_url="http://127.0.0.1:8000/agents/planner-alpha",
        agent_private_key=priv,
        provider_url="http://127.0.0.1:8000",
    )
    verify_agent_card(
        card,
        pub,
        expected_kid="planner-alpha",
        expected_name="Planner-Alpha",
        expected_interface_url="http://127.0.0.1:8000/agents/planner-alpha",
    )
    assert card.supported_interfaces[0].protocol_binding == "JSONRPC"

    db_file = tmp_path / "boot.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file, keys_dir=tmp_path / "keys")
    try:
        items = bootstrap_default_agents(conn, settings)
        assert len(items) == 3
        profiles = list_agent_profiles(conn, settings)
        assert {p["agent_id"] for p in profiles} == {
            "planner-alpha",
            "writer-beta",
            "solver-gamma",
        }
        for p in profiles:
            assert p["verified_identity"] is True
            assert p["reputation"]["mean"] == 0.5
            assert p["reputation"]["verified_passes"] == 0

        # Idempotent on second boot
        items2 = bootstrap_default_agents(conn, settings)
        assert len(items2) == 3

        ledger = TokenLedger()
        ledger.add("planner-alpha", 123)
        assert ledger.total("planner-alpha") == 123
    finally:
        conn.close()
