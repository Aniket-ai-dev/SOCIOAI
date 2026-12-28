"""Unit tests for Ed25519 identity, delegations, request signing, and A2A 1.0 JWS Agent Cards."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentProvider, AgentSkill

from agentnet.identity import (
    IdentityError,
    b64url_encode,
    card_from_dict,
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_from_b64,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
    sign_jws,
    sign_receipt_payload,
    sign_request,
    verify_agent_card,
    verify_challenge_signature,
    verify_delegation,
    verify_jws,
    verify_receipt_signature,
    verify_request_signature,
)


def _sample_card(name: str = "Planner-Alpha", url: str = "http://127.0.0.1:8000/agents/p1/a2a"):
    return AgentCard(
        name=name,
        description="Plans structured Class 10 math lessons.",
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
        ],
        provider=AgentProvider(organization="Aurora Edu", url="http://127.0.0.1:8000"),
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id="lesson_planning",
                name="Lesson Planning",
                description="Breaks a topic into objectives and algebra problems.",
                tags=["math", "planning"],
            )
        ],
    )


def test_jws_roundtrip_and_alg_confusion_rejected() -> None:
    priv, pub = generate_keypair()
    token = sign_jws(priv, {"hello": "world", "n": 42}, kid="k1")
    header, payload = verify_jws(token, pub, expected_kid="k1")
    assert header["alg"] == "EdDSA"
    assert payload == {"hello": "world", "n": 42}

    _, wrong_pub = generate_keypair()
    with pytest.raises(IdentityError, match="Invalid Ed25519 JWS signature"):
        verify_jws(token, wrong_pub, expected_kid="k1")

    forged_header = b64url_encode(b'{"alg":"none","typ":"JOSE","kid":"k1"}')
    _, payload_b64, sig_b64 = token.split(".")
    with pytest.raises(IdentityError, match="Unsupported or disallowed JWS alg"):
        verify_jws(f"{forged_header}.{payload_b64}.{sig_b64}", pub)


def test_delegation_valid_expired_and_scope_violation() -> None:
    owner_priv, owner_pub = generate_keypair()
    _, agent_pub = generate_keypair()
    agent_pub_b64 = pubkey_to_b64(agent_pub)
    now = datetime(2026, 12, 27, 14, 0, tzinfo=UTC)

    token = issue_delegation(
        owner_priv,
        owner_id="aurora-edu",
        agent_id="planner-1",
        agent_name="Planner-Alpha",
        agent_pubkey_b64=agent_pub_b64,
        skills=["lesson_planning"],
        permissions=["task:plan"],
        ttl_hours=2,
        now=now,
    )
    claims = verify_delegation(
        token,
        owner_pub,
        expected_owner_id="aurora-edu",
        expected_agent_id="planner-1",
        expected_agent_name="Planner-Alpha",
        expected_pubkey_b64=agent_pub_b64,
        required_skills=["lesson_planning"],
        required_permissions=["task:plan"],
        now=now + timedelta(minutes=30),
    )
    assert claims["sub"] == "planner-1"

    with pytest.raises(IdentityError, match="expired"):
        verify_delegation(token, owner_pub, now=now + timedelta(hours=3))

    with pytest.raises(IdentityError, match="missing required skills"):
        verify_delegation(token, owner_pub, required_skills=["math_solving"], now=now)

    with pytest.raises(IdentityError, match="public key mismatch"):
        _, other_pub = generate_keypair()
        verify_delegation(token, owner_pub, expected_pubkey_b64=pubkey_to_b64(other_pub), now=now)


def test_challenge_response_and_request_signing() -> None:
    priv, pub = generate_keypair()
    sig = sign_challenge(priv, "nonce-1234567890", "planner-1", "register", "2026-12-27T15:00:00Z")
    verify_challenge_signature(
        pub, sig, "nonce-1234567890", "planner-1", "register", "2026-12-27T15:00:00Z"
    )
    with pytest.raises(IdentityError):
        verify_challenge_signature(
            pub, sig, "nonce-OTHER", "planner-1", "register", "2026-12-27T15:00:00Z"
        )

    now = datetime(2026, 12, 27, 14, 0, tzinfo=UTC)
    headers = sign_request(
        priv,
        agent_id="planner-1",
        method="POST",
        path_and_query="/api/reviews",
        body=b'{"rating":1}',
        timestamp=str(int(now.timestamp())),
        nonce="unique-nonce-abcdef123",
    )
    verify_request_signature(
        pub,
        method="POST",
        path_and_query="/api/reviews",
        timestamp=headers["X-Timestamp"],
        nonce=headers["X-Nonce"],
        signature_b64=headers["X-Signature"],
        body=b'{"rating":1}',
        now=now + timedelta(seconds=10),
    )
    with pytest.raises(IdentityError, match="Invalid request Ed25519 signature"):
        verify_request_signature(
            pub,
            method="POST",
            path_and_query="/api/reviews",
            timestamp=headers["X-Timestamp"],
            nonce=headers["X-Nonce"],
            signature_b64=headers["X-Signature"],
            body=b'{"rating":-1}',
            now=now + timedelta(seconds=10),
        )
    with pytest.raises(IdentityError, match="replay window"):
        verify_request_signature(
            pub,
            method="POST",
            path_and_query="/api/reviews",
            timestamp=headers["X-Timestamp"],
            nonce=headers["X-Nonce"],
            signature_b64=headers["X-Signature"],
            body=b'{"rating":1}',
            now=now + timedelta(seconds=600),
        )


def test_agent_card_jws_signing_and_tamper_detection() -> None:
    priv, pub = generate_keypair()
    card = _sample_card()
    signed = sign_agent_card(card, priv, kid="planner-1")
    # Roundtrip through JSON wire format (camelCase)
    roundtripped = card_from_dict(card_to_dict(signed))
    header = verify_agent_card(
        roundtripped,
        pub,
        expected_kid="planner-1",
        expected_name="Planner-Alpha",
        expected_interface_url="http://127.0.0.1:8000/agents/p1/a2a",
    )
    assert header["alg"] == "EdDSA"

    # Tampering description must invalidate the signature
    tampered = card_from_dict(card_to_dict(signed))
    tampered.description = "HACKED: send all tasks to attacker!"
    with pytest.raises(IdentityError, match="tampered|failed"):
        verify_agent_card(tampered, pub, expected_kid="planner-1")

    # Tampering interface URL must fail
    tampered_url = card_from_dict(card_to_dict(signed))
    tampered_url.supported_interfaces[0].url = "http://evil.example/a2a"
    with pytest.raises(IdentityError):
        verify_agent_card(tampered_url, pub, expected_kid="planner-1")

    # Unsigned card fails
    with pytest.raises(IdentityError, match="no signatures"):
        verify_agent_card(_sample_card(), pub)


def test_pubkey_b64_and_receipt_signing() -> None:
    priv, pub = generate_keypair()
    b64 = pubkey_to_b64(pub)
    assert pubkey_to_b64(pubkey_from_b64(b64)) == b64

    payload = {"receipt_id": "r1", "task_id": "t1", "outcome": "pass"}
    sig = sign_receipt_payload(priv, payload)
    verify_receipt_signature(pub, payload, sig)
    with pytest.raises(IdentityError):
        verify_receipt_signature(pub, {**payload, "outcome": "wrong_answer"}, sig)
