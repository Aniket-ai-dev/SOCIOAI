"""Ed25519 identity, delegation certs, challenge-response, request signing, and A2A JWS cards."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import rfc8785
from a2a.types import AgentCard, AgentCardSignature
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from google.protobuf.json_format import MessageToDict, ParseDict

from agentnet.config import Settings

REQUIRED_JWS_ALG = "EdDSA"


class IdentityError(ValueError):
    """Raised when a cryptographic check, delegation, signature, or card fails validation."""


def b64url_encode(data: bytes) -> str:
    """Encode raw bytes using unpadded URL-safe base64 (RFC 7515)."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(encoded: str) -> bytes:
    """Decode unpadded URL-safe base64 strictly."""
    if not isinstance(encoded, str) or not encoded:
        raise IdentityError("Invalid base64url value.")
    pad = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode((encoded + pad).encode("ascii"))
    except Exception as exc:
        raise IdentityError(f"Malformed base64url encoding: {exc}") from exc


def sha256_hex(data: bytes) -> str:
    """Return lowercase SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize a JSON-compatible value via RFC 8785 JCS."""
    try:
        return rfc8785.dumps(obj)
    except Exception as exc:
        raise IdentityError(f"RFC 8785 canonicalization failed: {exc}") from exc


def generate_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Generate a fresh Ed25519 key pair."""
    priv = Ed25519PrivateKey.generate()
    return priv, priv.public_key()


def pubkey_to_b64(pubkey: Ed25519PublicKey) -> str:
    """Serialize raw 32-byte Ed25519 public key as base64url."""
    raw = pubkey.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return b64url_encode(raw)


def pubkey_from_b64(b64_key: str) -> Ed25519PublicKey:
    """Deserialize raw 32-byte Ed25519 public key from base64url."""
    raw = b64url_decode(b64_key)
    if len(raw) != 32:
        raise IdentityError(f"Expected 32-byte Ed25519 public key, got {len(raw)} bytes.")
    return Ed25519PublicKey.from_public_bytes(raw)


def save_private_key_pem(priv: Ed25519PrivateKey, path: str | Path) -> None:
    """Write an Ed25519 private key in PKCS8 PEM format (caller ensures dir is gitignored)."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    out.write_bytes(pem)


def load_private_key_pem(path: str | Path) -> Ed25519PrivateKey:
    """Load an Ed25519 private key from PKCS8 PEM file."""
    data = Path(path).read_bytes()
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise IdentityError("Loaded PEM key is not an Ed25519 private key.")
    return key


def load_or_create_keypair(path: str | Path) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Load existing PEM private key or generate and persist a new one."""
    key_path = Path(path)
    if key_path.exists():
        priv = load_private_key_pem(key_path)
        return priv, priv.public_key()
    priv, pub = generate_keypair()
    save_private_key_pem(priv, key_path)
    return priv, pub


def _parse_private_key_value(raw_value: str) -> Ed25519PrivateKey:
    text = raw_value.strip()
    if "BEGIN PRIVATE KEY" in text:
        loaded = serialization.load_pem_private_key(text.encode("utf-8"), password=None)
        if not isinstance(loaded, Ed25519PrivateKey):
            raise IdentityError("Provided PEM value is not an Ed25519 private key.")
        return loaded
    raw_bytes = b64url_decode(text)
    if len(raw_bytes) != 32:
        raise IdentityError(f"Expected 32-byte Ed25519 private key seed, got {len(raw_bytes)}.")
    return Ed25519PrivateKey.from_private_bytes(raw_bytes)


def load_or_create_keypair_from_env_or_file(
    key_name: str,
    path: str | Path,
    *,
    settings: Settings,
) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Load Ed25519 keypair from AGENTNET_KEYS_JSON (serverless-safe) or local PEM file.

    In serverless mode (VERCEL=1), missing keys fail loudly rather than generating
    ephemeral per-instance keys that would break signature verification across instances.
    """
    if settings.agentnet_keys_json:
        try:
            bundle = json.loads(settings.agentnet_keys_json)
        except json.JSONDecodeError as exc:
            raise IdentityError(f"AGENTNET_KEYS_JSON is not valid JSON: {exc}") from exc
        if not isinstance(bundle, dict):
            raise IdentityError("AGENTNET_KEYS_JSON must be a JSON object mapping key names.")
        if key_name in bundle and isinstance(bundle[key_name], str) and bundle[key_name].strip():
            priv = _parse_private_key_value(bundle[key_name])
            return priv, priv.public_key()
        if settings.is_serverless:
            raise IdentityError(
                f"Missing Ed25519 key {key_name!r} in AGENTNET_KEYS_JSON (required on Vercel)."
            )
    elif settings.is_serverless:
        raise IdentityError(
            "AGENTNET_KEYS_JSON must be configured in Vercel Secret env vars (VERCEL=1)."
        )
    return load_or_create_keypair(path)


def sign_jws(
    private_key: Ed25519PrivateKey,
    payload: dict[str, Any],
    kid: str,
    jku: str | None = None,
) -> str:
    """Produce compact RFC 7515 JWS (EdDSA) over RFC 8785 JCS canonical payload."""
    header: dict[str, str] = {"alg": REQUIRED_JWS_ALG, "typ": "JOSE", "kid": kid}
    if jku:
        header["jku"] = jku
    protected_b64 = b64url_encode(canonical_json_bytes(header))
    payload_b64 = b64url_encode(canonical_json_bytes(payload))
    signing_input = f"{protected_b64}.{payload_b64}".encode("ascii")
    sig_b64 = b64url_encode(private_key.sign(signing_input))
    return f"{protected_b64}.{payload_b64}.{sig_b64}"


def verify_jws(
    token: str,
    public_key: Ed25519PublicKey,
    expected_kid: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify compact EdDSA JWS and return (protected_header, payload_dict)."""
    parts = token.split(".")
    if len(parts) != 3:
        raise IdentityError("JWS must have exactly 3 dot-separated parts.")
    protected_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(b64url_decode(protected_b64).decode("utf-8"))
        payload = json.loads(b64url_decode(payload_b64).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IdentityError(f"Malformed JWS JSON: {exc}") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise IdentityError("JWS header and payload must be JSON objects.")
    if header.get("alg") != REQUIRED_JWS_ALG:
        raise IdentityError(f"Unsupported or disallowed JWS alg: {header.get('alg')!r}")
    if expected_kid is not None and header.get("kid") != expected_kid:
        raise IdentityError(
            f"JWS kid mismatch: expected {expected_kid!r}, got {header.get('kid')!r}"
        )

    signing_input = f"{protected_b64}.{payload_b64}".encode("ascii")
    signature = b64url_decode(sig_b64)
    try:
        public_key.verify(signature, signing_input)
    except InvalidSignature as exc:
        raise IdentityError("Invalid Ed25519 JWS signature.") from exc
    return header, payload


def issue_delegation(
    owner_private_key: Ed25519PrivateKey,
    *,
    owner_id: str,
    agent_id: str,
    agent_name: str,
    agent_pubkey_b64: str,
    skills: list[str],
    permissions: list[str],
    ttl_hours: int = 24,
    now: datetime | None = None,
) -> str:
    """Issue an owner-signed EdDSA delegation certificate binding owner -> agent key/scope."""
    issued = (now or datetime.now(UTC)).astimezone(UTC)
    expires = issued + timedelta(hours=ttl_hours)
    payload = {
        "iss": owner_id,
        "sub": agent_id,
        "name": agent_name,
        "pubkey_b64": agent_pubkey_b64,
        "skills": sorted(set(skills)),
        "permissions": sorted(set(permissions)),
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_urlsafe(16),
    }
    return sign_jws(owner_private_key, payload, kid=owner_id)


def verify_delegation(
    delegation_jws: str,
    owner_pubkey: Ed25519PublicKey,
    *,
    expected_owner_id: str | None = None,
    expected_agent_id: str | None = None,
    expected_agent_name: str | None = None,
    expected_pubkey_b64: str | None = None,
    required_skills: list[str] | None = None,
    required_permissions: list[str] | None = None,
    max_ttl_hours: int = Settings.delegation_max_ttl_hours,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify owner delegation certificate signature, expiry, identity binding, and scopes."""
    _, payload = verify_jws(delegation_jws, owner_pubkey, expected_kid=expected_owner_id)
    now_ts = int((now or datetime.now(UTC)).astimezone(UTC).timestamp())
    iat = payload.get("iat")
    exp = payload.get("exp")
    if not isinstance(iat, int) or not isinstance(exp, int):
        raise IdentityError("Delegation missing integer iat/exp claims.")
    if exp <= iat or (exp - iat) > max_ttl_hours * 3600:
        raise IdentityError("Delegation TTL is invalid or exceeds policy limit.")
    if now_ts < iat - 60:
        raise IdentityError("Delegation is not valid yet.")
    if now_ts >= exp:
        raise IdentityError("Delegation certificate has expired.")

    if expected_owner_id is not None and payload.get("iss") != expected_owner_id:
        raise IdentityError("Delegation issuer mismatch.")
    if expected_agent_id is not None and payload.get("sub") != expected_agent_id:
        raise IdentityError("Delegation subject agent_id mismatch.")
    if expected_agent_name is not None and payload.get("name") != expected_agent_name:
        raise IdentityError("Delegation agent name mismatch.")
    if expected_pubkey_b64 is not None and payload.get("pubkey_b64") != expected_pubkey_b64:
        raise IdentityError("Delegation agent public key mismatch.")

    granted_skills = set(payload.get("skills") or [])
    granted_perms = set(payload.get("permissions") or [])
    if required_skills and not set(required_skills).issubset(granted_skills):
        missing = sorted(set(required_skills) - granted_skills)
        raise IdentityError(f"Delegation missing required skills: {missing}")
    if required_permissions and not set(required_permissions).issubset(granted_perms):
        missing = sorted(set(required_permissions) - granted_perms)
        raise IdentityError(f"Delegation missing required permissions: {missing}")
    return payload


def build_challenge_message(nonce: str, subject_id: str, purpose: str, expires_at: str) -> bytes:
    """Canonical bytes signed during challenge-response key-possession proof."""
    return f"AGENTNET_CHALLENGE\n{nonce}\n{subject_id}\n{purpose}\n{expires_at}".encode()


def sign_challenge(
    private_key: Ed25519PrivateKey,
    nonce: str,
    subject_id: str,
    purpose: str,
    expires_at: str,
) -> str:
    """Sign a server-issued challenge nonce."""
    msg = build_challenge_message(nonce, subject_id, purpose, expires_at)
    return b64url_encode(private_key.sign(msg))


def verify_challenge_signature(
    public_key: Ed25519PublicKey,
    signature_b64: str,
    nonce: str,
    subject_id: str,
    purpose: str,
    expires_at: str,
) -> None:
    """Verify Ed25519 signature over a server-issued challenge nonce."""
    msg = build_challenge_message(nonce, subject_id, purpose, expires_at)
    sig = b64url_decode(signature_b64)
    try:
        public_key.verify(sig, msg)
    except InvalidSignature as exc:
        raise IdentityError("Invalid challenge-response signature.") from exc


def canonical_request_bytes(
    method: str,
    path_and_query: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> bytes:
    """Build canonical request string to sign for replay-resistant HTTP auth."""
    body_hash = sha256_hex(body)
    text = f"{method.upper()}\n{path_and_query}\n{timestamp}\n{nonce}\n{body_hash}"
    return text.encode("utf-8")


def sign_request(
    private_key: Ed25519PrivateKey,
    *,
    agent_id: str,
    method: str,
    path_and_query: str,
    body: bytes = b"",
    timestamp: str | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Return Ed25519 authentication headers for an HTTP request."""
    ts = timestamp if timestamp is not None else str(int(datetime.now(UTC).timestamp()))
    req_nonce = nonce if nonce is not None else secrets.token_urlsafe(24)
    msg = canonical_request_bytes(method, path_and_query, ts, req_nonce, body)
    sig_b64 = b64url_encode(private_key.sign(msg))
    return {
        "X-Agent-Id": agent_id,
        "X-Timestamp": ts,
        "X-Nonce": req_nonce,
        "X-Signature": sig_b64,
    }


def verify_request_signature(
    public_key: Ed25519PublicKey,
    *,
    method: str,
    path_and_query: str,
    timestamp: str,
    nonce: str,
    signature_b64: str,
    body: bytes,
    replay_window_seconds: int = Settings.replay_window_seconds,
    now: datetime | None = None,
) -> None:
    """Verify request timestamp freshness and Ed25519 signature (caller checks nonce table)."""
    if not timestamp or not nonce or not signature_b64:
        raise IdentityError("Missing authentication headers.")
    if len(nonce) < 12 or len(nonce) > 128:
        raise IdentityError("Invalid nonce length.")
    try:
        ts_int = int(timestamp)
    except ValueError as exc:
        raise IdentityError("X-Timestamp must be an integer Unix timestamp.") from exc
    now_ts = int((now or datetime.now(UTC)).astimezone(UTC).timestamp())
    if abs(now_ts - ts_int) > replay_window_seconds:
        raise IdentityError(f"Request timestamp outside replay window ({replay_window_seconds}s).")
    msg = canonical_request_bytes(method, path_and_query, timestamp, nonce, body)
    sig = b64url_decode(signature_b64)
    try:
        public_key.verify(sig, msg)
    except InvalidSignature as exc:
        raise IdentityError("Invalid request Ed25519 signature.") from exc


def _clean_empty(
    value: Any, depth: int = 1, max_depth: int = Settings.max_card_nesting_depth
) -> Any:
    """Match a2a.utils.signing._clean_empty: drop empty strings, lists, and dicts recursively."""
    if isinstance(value, (dict, list)) and depth > max_depth:
        raise IdentityError(f"AgentCard nesting exceeds maximum depth {max_depth}.")
    if isinstance(value, dict):
        cleaned = {
            k: v_clean
            for k, v in value.items()
            if (v_clean := _clean_empty(v, depth + 1, max_depth)) is not None
        }
        return cleaned or None
    if isinstance(value, list):
        cleaned_list = [
            v_clean for v in value if (v_clean := _clean_empty(v, depth + 1, max_depth)) is not None
        ]
        return cleaned_list or None
    if isinstance(value, str) and value == "":
        return None
    return value


def card_to_dict(card: AgentCard) -> dict[str, Any]:
    """Serialize protobuf A2A 1.0 AgentCard to camelCase wire dict."""
    return MessageToDict(card)


def card_from_dict(data: dict[str, Any]) -> AgentCard:
    """Parse camelCase wire dict into protobuf A2A 1.0 AgentCard."""
    if not isinstance(data, dict):
        raise IdentityError("AgentCard JSON must be an object.")
    card = AgentCard()
    try:
        ParseDict(data, card, ignore_unknown_fields=False)
    except Exception as exc:
        raise IdentityError(f"Invalid A2A 1.0 AgentCard schema: {exc}") from exc
    return card


def canonicalize_agent_card(card: AgentCard) -> bytes:
    """Canonicalize AgentCard per A2A 1.0 spec (strip signatures & empties, then RFC 8785 JCS)."""
    card_dict = card_to_dict(card)
    card_dict.pop("signatures", None)
    cleaned = _clean_empty(card_dict) or {}
    return canonical_json_bytes(cleaned)


def sign_agent_card(
    card: AgentCard,
    private_key: Ed25519PrivateKey,
    *,
    kid: str,
    jku: str | None = None,
) -> AgentCard:
    """Attach an RFC 7515 EdDSA JWS signature over the JCS-canonicalized A2A 1.0 AgentCard."""
    copy = AgentCard()
    copy.CopyFrom(card)
    canonical_payload = canonicalize_agent_card(copy)
    header: dict[str, str] = {"alg": REQUIRED_JWS_ALG, "typ": "JOSE", "kid": kid}
    if jku:
        header["jku"] = jku
    protected_b64 = b64url_encode(canonical_json_bytes(header))
    payload_b64 = b64url_encode(canonical_payload)
    signing_input = f"{protected_b64}.{payload_b64}".encode("ascii")
    sig_b64 = b64url_encode(private_key.sign(signing_input))
    copy.signatures.append(AgentCardSignature(protected=protected_b64, signature=sig_b64))
    return copy


def verify_agent_card(
    card: AgentCard,
    expected_pubkey: Ed25519PublicKey,
    *,
    expected_kid: str | None = None,
    expected_name: str | None = None,
    expected_interface_url: str | None = None,
) -> dict[str, Any]:
    """Verify A2A 1.0 AgentCard signature against a pinned registry pubkey (never untrusted jku)."""
    if not card.signatures:
        raise IdentityError("AgentCard has no signatures.")
    if expected_name is not None and card.name != expected_name:
        raise IdentityError(f"AgentCard name mismatch: {card.name!r} != {expected_name!r}")
    if expected_interface_url is not None:
        urls = [iface.url.rstrip("/") for iface in card.supported_interfaces]
        if expected_interface_url.rstrip("/") not in urls:
            raise IdentityError(
                f"AgentCard supported_interfaces {urls} missing expected {expected_interface_url!r}"
            )

    canonical_payload = canonicalize_agent_card(card)
    payload_b64 = b64url_encode(canonical_payload)

    last_err = "No valid EdDSA signature found."
    for sig_entry in card.signatures:
        try:
            header = json.loads(b64url_decode(sig_entry.protected).decode("utf-8"))
        except (IdentityError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            last_err = f"Malformed protected header: {exc}"
            continue
        if not isinstance(header, dict):
            last_err = "Protected header is not an object."
            continue
        if header.get("alg") != REQUIRED_JWS_ALG:
            last_err = f"Disallowed signature alg: {header.get('alg')!r}"
            continue
        if expected_kid is not None and header.get("kid") != expected_kid:
            last_err = f"kid mismatch: expected {expected_kid!r}, got {header.get('kid')!r}"
            continue
        signing_input = f"{sig_entry.protected}.{payload_b64}".encode("ascii")
        try:
            expected_pubkey.verify(b64url_decode(sig_entry.signature), signing_input)
            return header
        except (IdentityError, InvalidSignature):
            last_err = (
                "AgentCard Ed25519 signature verification failed (card tampered or wrong key)."
            )
            continue
    raise IdentityError(last_err)


def sign_receipt_payload(server_private_key: Ed25519PrivateKey, payload: dict[str, Any]) -> str:
    """Sign a canonical server-issued task receipt payload."""
    return b64url_encode(server_private_key.sign(canonical_json_bytes(payload)))


def verify_receipt_signature(
    server_pubkey: Ed25519PublicKey,
    payload: dict[str, Any],
    signature_b64: str,
) -> None:
    """Verify a server-issued task receipt signature."""
    try:
        server_pubkey.verify(b64url_decode(signature_b64), canonical_json_bytes(payload))
    except InvalidSignature as exc:
        raise IdentityError("Invalid server receipt signature.") from exc
