"""Owner approval, agent registration, homoglyph/edit-distance lookalike defense, and revocation."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime, timedelta
from typing import Any

from agentnet.audit import append_event
from agentnet.config import Settings
from agentnet.db import DbIntegrityError, parse_iso, utc_now, utc_now_iso
from agentnet.identity import (
    IdentityError,
    card_from_dict,
    pubkey_from_b64,
    verify_agent_card,
    verify_challenge_signature,
    verify_delegation,
)
from agentnet.reputation import apply_decay, beta_lcb, beta_mean

# Common Cyrillic / Greek / ASCII confusables mapped to a Latin comparison skeleton.
_CONFUSABLE_MAP = str.maketrans(
    {
        "\u0430": "a",  # Cyrillic а
        "\u0435": "e",  # Cyrillic е
        "\u043e": "o",  # Cyrillic о
        "\u0440": "p",  # Cyrillic р
        "\u0441": "c",  # Cyrillic с
        "\u0445": "x",  # Cyrillic х
        "\u0443": "y",  # Cyrillic у
        "\u0456": "i",  # Cyrillic і
        "\u043a": "k",  # Cyrillic к
        "\u043c": "m",  # Cyrillic м
        "\u0442": "t",  # Cyrillic т
        "\u0432": "b",  # Cyrillic в
        "\u043d": "h",  # Cyrillic н
        "\u03b1": "a",  # Greek α
        "\u03b5": "e",  # Greek ε
        "\u03bf": "o",  # Greek ο
        "\u03c1": "p",  # Greek ρ
        "\u03b9": "i",  # Greek ι
        "\u03ba": "k",  # Greek κ
        "0": "o",
        "1": "l",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "8": "b",
        "|": "l",
        "!": "i",
    }
)


class RegistryError(ValueError):
    """Domain error carrying an HTTP-compatible status code."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def normalize_name_skeleton(name: str) -> str:
    """Fold Unicode compatibility chars, confusables, case, and punctuation into a skeleton."""
    folded = unicodedata.normalize("NFKC", name).casefold().translate(_CONFUSABLE_MAP)
    return re.sub(r"[^a-z0-9]", "", folded)


def damerau_levenshtein(a: str, b: str) -> int:
    """Compute optimal string alignment (Damerau-Levenshtein) distance between two strings."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i] + [0] * len(b)
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            best = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and ch_a == b[j - 2] and a[i - 2] == ch_b:
                best = min(best, prev2[j - 2] + 1)
            curr[j] = best
        prev2 = prev
        prev = curr
    return prev[-1]


def _check_lookalike(
    conn: sqlite3.Connection,
    name: str,
    skeleton: str,
    max_distance: int,
) -> None:
    """Reject exact collisions and visually similar agent names (homoglyphs/typosquats).

    Note: names whose shorter skeleton is < 5 chars only reject distance <= 1 so short
    distinct tags remain usable while homoglyphs and 1-char typos still fail closed.
    """
    rows = conn.execute("SELECT agent_id, name, name_skeleton FROM agents").fetchall()
    for row in rows:
        existing_name = str(row["name"])
        existing_skel = str(row["name_skeleton"])
        if existing_name.casefold() == name.casefold():
            raise RegistryError(409, f"Agent name {name!r} is already registered.")
        if existing_skel == skeleton:
            raise RegistryError(
                409,
                f"Agent name {name!r} collides with {existing_name!r} after homoglyph folding.",
            )
        dist = damerau_levenshtein(skeleton, existing_skel)
        threshold = max_distance if min(len(skeleton), len(existing_skel)) >= 5 else 1
        if dist <= threshold:
            raise RegistryError(
                409,
                f"Agent name {name!r} is too similar to existing agent {existing_name!r} "
                f"(edit distance {dist} <= {threshold}).",
            )


def approve_owner(
    conn: sqlite3.Connection,
    *,
    owner_id: str,
    display_name: str,
    pubkey_b64: str,
    approved_by: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create and approve an owner identity (caller enforces admin token auth)."""
    clean_id = owner_id.strip()
    if not clean_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,63}", clean_id):
        raise RegistryError(400, "Invalid owner_id format (use 2-64 alphanumeric/._- chars).")
    try:
        pubkey_from_b64(pubkey_b64)
    except IdentityError as exc:
        raise RegistryError(400, f"Invalid owner Ed25519 public key: {exc}") from exc

    existing = conn.execute(
        "SELECT owner_id FROM owners WHERE owner_id = ? OR pubkey_b64 = ?",
        (clean_id, pubkey_b64),
    ).fetchone()
    if existing:
        raise RegistryError(409, f"Owner ID or public key already registered ({clean_id}).")

    ts = utc_now_iso(now)
    conn.execute(
        """
        INSERT INTO owners
            (owner_id, display_name, pubkey_b64, status, created_at, approved_at, approved_by)
        VALUES (?, ?, ?, 'approved', ?, ?, ?)
        """,
        (clean_id, display_name.strip() or clean_id, pubkey_b64, ts, ts, approved_by),
    )
    append_event(
        conn,
        "owner.approved",
        approved_by,
        {"owner_id": clean_id, "display_name": display_name.strip() or clean_id},
        created_at=ts,
    )
    conn.commit()
    return {
        "owner_id": clean_id,
        "display_name": display_name.strip() or clean_id,
        "pubkey_b64": pubkey_b64,
        "status": "approved",
        "approved_at": ts,
        "approved_by": approved_by,
    }


def issue_challenge(
    conn: sqlite3.Connection,
    *,
    subject_id: str,
    purpose: str = "register",
    ttl_seconds: int = Settings.challenge_ttl_seconds,
    now: datetime | None = None,
) -> dict[str, str]:
    """Issue a single-use cryptographic challenge nonce."""
    current = now or utc_now()
    expires = current + timedelta(seconds=ttl_seconds)
    nonce = secrets.token_urlsafe(32)
    expires_iso = utc_now_iso(expires)
    conn.execute(
        """
        INSERT INTO challenges (nonce, subject_id, purpose, expires_at, used_at)
        VALUES (?, ?, ?, ?, NULL)
        """,
        (nonce, subject_id, purpose, expires_iso),
    )
    conn.commit()
    return {
        "nonce": nonce,
        "subject_id": subject_id,
        "purpose": purpose,
        "expires_at": expires_iso,
    }


def consume_challenge(
    conn: sqlite3.Connection,
    *,
    nonce: str,
    subject_id: str,
    purpose: str = "register",
    now: datetime | None = None,
) -> str:
    """Validate and mark a challenge nonce used atomically; return its expires_at string."""
    row = conn.execute(
        "SELECT subject_id, purpose, expires_at, used_at FROM challenges WHERE nonce = ?",
        (nonce,),
    ).fetchone()
    if not row:
        raise RegistryError(401, "Unknown challenge nonce.")
    if row["used_at"] is not None:
        raise RegistryError(401, "Challenge nonce has already been used (replay rejected).")
    if str(row["subject_id"]) != subject_id or str(row["purpose"]) != purpose:
        raise RegistryError(401, "Challenge nonce does not match subject or purpose.")
    expires_at = str(row["expires_at"])
    if (now or utc_now()) >= parse_iso(expires_at):
        raise RegistryError(401, "Challenge nonce has expired.")
    conn.execute("UPDATE challenges SET used_at = ? WHERE nonce = ?", (utc_now_iso(now), nonce))
    return expires_at


def check_and_record_nonce(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    nonce: str,
    now: datetime | None = None,
) -> None:
    """Reject replayed (agent_id, nonce) pairs and record fresh ones."""
    try:
        conn.execute(
            "INSERT INTO seen_nonces (agent_id, nonce, seen_at) VALUES (?, ?, ?)",
            (agent_id, nonce, utc_now_iso(now)),
        )
    except DbIntegrityError as exc:
        raise RegistryError(401, f"Replay detected: nonce already used for {agent_id}.") from exc


def register_agent(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    owner_id: str,
    name: str,
    pubkey_b64: str,
    skills: list[str],
    permissions: list[str],
    endpoint_url: str,
    card_dict: dict[str, Any],
    delegation_jws: str,
    challenge_nonce: str,
    challenge_signature_b64: str,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Register an agent after owner, lookalike, delegation, challenge, and card verification."""
    clean_id = agent_id.strip()
    clean_name = name.strip()
    if not clean_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,63}", clean_id):
        raise RegistryError(400, "Invalid agent_id format.")
    if not clean_name:
        raise RegistryError(400, "Agent name cannot be empty.")

    owner = conn.execute(
        "SELECT owner_id, pubkey_b64, status FROM owners WHERE owner_id = ?",
        (owner_id,),
    ).fetchone()
    if not owner:
        raise RegistryError(403, f"Unknown owner {owner_id!r}.")
    if str(owner["status"]) != "approved":
        raise RegistryError(403, f"Owner {owner_id!r} is not approved (status={owner['status']}).")

    if conn.execute("SELECT 1 FROM agents WHERE agent_id = ?", (clean_id,)).fetchone():
        raise RegistryError(409, f"Agent ID {clean_id!r} is already registered.")
    if conn.execute("SELECT 1 FROM agents WHERE pubkey_b64 = ?", (pubkey_b64,)).fetchone():
        raise RegistryError(409, "Agent public key is already registered to another agent.")

    try:
        agent_pub = pubkey_from_b64(pubkey_b64)
        owner_pub = pubkey_from_b64(str(owner["pubkey_b64"]))
    except IdentityError as exc:
        raise RegistryError(400, f"Invalid public key: {exc}") from exc

    skeleton = normalize_name_skeleton(clean_name)
    if not skeleton:
        raise RegistryError(400, "Agent name must contain alphanumeric characters.")
    _check_lookalike(conn, clean_name, skeleton, settings.max_lookalike_edit_distance)

    expires_at = consume_challenge(
        conn,
        nonce=challenge_nonce,
        subject_id=clean_id,
        purpose="register",
        now=now,
    )
    try:
        verify_challenge_signature(
            agent_pub, challenge_signature_b64, challenge_nonce, clean_id, "register", expires_at
        )
    except IdentityError as exc:
        conn.commit()  # persist consumed challenge even on failed proof
        raise RegistryError(401, f"Key-possession proof failed: {exc}") from exc

    try:
        verify_delegation(
            delegation_jws,
            owner_pub,
            expected_owner_id=owner_id,
            expected_agent_id=clean_id,
            expected_agent_name=clean_name,
            expected_pubkey_b64=pubkey_b64,
            required_skills=skills,
            required_permissions=permissions,
            max_ttl_hours=settings.delegation_max_ttl_hours,
            now=now,
        )
    except IdentityError as exc:
        conn.commit()
        raise RegistryError(401, f"Delegation certificate rejected: {exc}") from exc

    try:
        card = card_from_dict(card_dict)
        verify_agent_card(
            card,
            agent_pub,
            expected_kid=clean_id,
            expected_name=clean_name,
            expected_interface_url=endpoint_url,
        )
    except IdentityError as exc:
        conn.commit()
        raise RegistryError(400, f"Signed A2A AgentCard verification failed: {exc}") from exc

    ts = utc_now_iso(now)
    sorted_skills = sorted(set(skills))
    sorted_perms = sorted(set(permissions))
    conn.execute(
        """
        INSERT INTO agents (
            agent_id, owner_id, name, name_skeleton, pubkey_b64,
            skills_json, permissions_json, endpoint_url, card_json,
            delegation_jws, status, max_concurrency, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 2, ?, ?)
        """,
        (
            clean_id,
            owner_id,
            clean_name,
            skeleton,
            pubkey_b64,
            json.dumps(sorted_skills),
            json.dumps(sorted_perms),
            endpoint_url.rstrip("/"),
            json.dumps(card_dict),
            delegation_jws,
            ts,
            ts,
        ),
    )
    conn.execute(
        """
        INSERT INTO reputation_state
            (agent_id, alpha, beta, last_updated_at, verified_passes, verified_failures)
        VALUES (?, ?, ?, ?, 0, 0)
        """,
        (clean_id, settings.prior_alpha, settings.prior_beta, ts),
    )
    append_event(
        conn,
        "agent.registered",
        clean_id,
        {
            "agent_id": clean_id,
            "owner_id": owner_id,
            "name": clean_name,
            "skills": sorted_skills,
            "endpoint_url": endpoint_url.rstrip("/"),
        },
        created_at=ts,
    )
    conn.commit()
    return get_agent_profile(conn, clean_id, settings, now=now)


def set_agent_status(
    conn: sqlite3.Connection,
    *,
    agent_id: str,
    status: str,
    actor_id: str,
    reason: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Pause, resume, or permanently revoke an agent."""
    if status not in ("active", "paused", "revoked"):
        raise RegistryError(400, f"Invalid status: {status}")
    row = conn.execute("SELECT status FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
    if not row:
        raise RegistryError(404, f"Unknown agent {agent_id!r}.")
    if str(row["status"]) == "revoked" and status != "revoked":
        raise RegistryError(409, f"Agent {agent_id!r} is permanently revoked.")
    ts = utc_now_iso(now)
    conn.execute(
        "UPDATE agents SET status = ?, updated_at = ? WHERE agent_id = ?",
        (status, ts, agent_id),
    )
    event = f"agent.{'resumed' if status == 'active' else status}"
    append_event(conn, event, actor_id, {"agent_id": agent_id, "reason": reason}, created_at=ts)
    conn.commit()
    return {"agent_id": agent_id, "status": status, "updated_at": ts}


def revoke_owner(
    conn: sqlite3.Connection,
    *,
    owner_id: str,
    actor_id: str,
    reason: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Revoke an owner and cascade revocation to every agent delegated by that owner."""
    row = conn.execute("SELECT owner_id FROM owners WHERE owner_id = ?", (owner_id,)).fetchone()
    if not row:
        raise RegistryError(404, f"Unknown owner {owner_id!r}.")
    ts = utc_now_iso(now)
    conn.execute("UPDATE owners SET status = 'revoked' WHERE owner_id = ?", (owner_id,))
    agents = conn.execute(
        "SELECT agent_id FROM agents WHERE owner_id = ? AND status != 'revoked'",
        (owner_id,),
    ).fetchall()
    revoked_ids = [str(r["agent_id"]) for r in agents]
    for aid in revoked_ids:
        conn.execute(
            "UPDATE agents SET status = 'revoked', updated_at = ? WHERE agent_id = ?",
            (ts, aid),
        )
        append_event(
            conn,
            "agent.revoked",
            actor_id,
            {"agent_id": aid, "owner_id": owner_id, "reason": f"Owner revoked: {reason}"},
            created_at=ts,
        )
    append_event(
        conn,
        "owner.revoked",
        actor_id,
        {"owner_id": owner_id, "revoked_agents": revoked_ids, "reason": reason},
        created_at=ts,
    )
    conn.commit()
    return {"owner_id": owner_id, "status": "revoked", "revoked_agents": revoked_ids}


def get_agent_profile(
    conn: sqlite3.Connection,
    agent_id: str,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return full public profile including identity verification status and decayed reputation."""
    row = conn.execute(
        """
        SELECT a.*, o.status AS owner_status, o.display_name AS owner_display_name,
               o.pubkey_b64 AS owner_pubkey_b64,
               r.alpha, r.beta, r.last_updated_at, r.verified_passes, r.verified_failures
        FROM agents a
        JOIN owners o ON o.owner_id = a.owner_id
        JOIN reputation_state r ON r.agent_id = a.agent_id
        WHERE a.agent_id = ?
        """,
        (agent_id,),
    ).fetchone()
    if not row:
        raise RegistryError(404, f"Unknown agent {agent_id!r}.")

    alpha, beta = apply_decay(
        float(row["alpha"]), float(row["beta"]), str(row["last_updated_at"]), settings, now=now
    )
    delegation_valid = False
    delegation_exp: int | None = None
    try:
        claims = verify_delegation(
            str(row["delegation_jws"]),
            pubkey_from_b64(str(row["owner_pubkey_b64"])),
            expected_owner_id=str(row["owner_id"]),
            expected_agent_id=agent_id,
            expected_pubkey_b64=str(row["pubkey_b64"]),
            max_ttl_hours=settings.delegation_max_ttl_hours,
            now=now,
        )
        delegation_valid = str(row["owner_status"]) == "approved"
        delegation_exp = int(claims["exp"])
    except IdentityError:
        delegation_valid = False

    card_valid = False
    try:
        card = card_from_dict(json.loads(row["card_json"]))
        verify_agent_card(card, pubkey_from_b64(str(row["pubkey_b64"])), expected_kid=agent_id)
        card_valid = True
    except (IdentityError, json.JSONDecodeError):
        card_valid = False

    return {
        "agent_id": agent_id,
        "name": str(row["name"]),
        "owner_id": str(row["owner_id"]),
        "owner_display_name": str(row["owner_display_name"]),
        "owner_status": str(row["owner_status"]),
        "pubkey_b64": str(row["pubkey_b64"]),
        "skills": json.loads(row["skills_json"]),
        "permissions": json.loads(row["permissions_json"]),
        "endpoint_url": str(row["endpoint_url"]),
        "status": str(row["status"]),
        "verified_identity": delegation_valid and card_valid and str(row["status"]) != "revoked",
        "delegation_valid": delegation_valid,
        "delegation_exp": delegation_exp,
        "card_signature_valid": card_valid,
        "reputation": {
            "alpha": round(alpha, 4),
            "beta": round(beta, 4),
            "mean": round(beta_mean(alpha, beta), 4),
            "lcb": round(beta_lcb(alpha, beta, settings.lcb_z), 4),
            "verified_passes": int(row["verified_passes"]),
            "verified_failures": int(row["verified_failures"]),
            "last_updated_at": str(row["last_updated_at"]),
        },
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def list_agent_profiles(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return all registered agent profiles sorted by agent_id."""
    rows = conn.execute("SELECT agent_id FROM agents ORDER BY agent_id ASC").fetchall()
    return [get_agent_profile(conn, str(r["agent_id"]), settings, now=now) for r in rows]
