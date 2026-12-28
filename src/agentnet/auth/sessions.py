"""Human user upsert, linked identity tracking, and revocable cookie sessions with CSRF."""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from fastapi import Request, Response

from agentnet.config import Settings
from agentnet.db import parse_iso, utc_now, utc_now_iso
from agentnet.identity import sha256_hex

CSRF_HEADER_NAME = "X-CSRF-Token"


class AccountDisabledError(ValueError):
    """Raised when a disabled SocioAI account attempts to sign in."""


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    identity_provider: str
    provider_subject: str
    email: str | None
    display_name: str
    avatar_id: str
    session_id: str
    csrf_token: str
    email_verified: bool = False
    linked_methods: tuple[str, ...] = field(default_factory=tuple)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "identity_provider": self.identity_provider,
            "email": self.email,
            "email_verified": self.email_verified,
            "display_name": self.display_name,
            "avatar_id": self.avatar_id,
            "linked_methods": list(self.linked_methods),
            "csrf_token": self.csrf_token,
        }


def _hash_token(raw_token: str) -> str:
    return sha256_hex(raw_token.encode("utf-8"))


def list_user_linked_methods(conn: Any, user_id: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT DISTINCT sign_in_method
        FROM user_identities
        WHERE user_id = ?
        ORDER BY sign_in_method ASC
        """,
        (user_id,),
    ).fetchall()
    return [str(r["sign_in_method"]) for r in rows]


def record_user_identity(
    conn: Any,
    *,
    provider: str,
    provider_subject: str,
    user_id: str,
    sign_in_method: str,
    email_verified: bool,
) -> bool:
    """Record a linked sign-in method for (provider, subject); return True if newly linked."""
    method = (sign_in_method or "unknown").strip()[:40]
    existing = conn.execute(
        """
        SELECT user_id FROM user_identities
        WHERE provider = ? AND provider_subject = ? AND sign_in_method = ?
        """,
        (provider, provider_subject, method),
    ).fetchone()
    if existing:
        if email_verified:
            conn.execute(
                """
                UPDATE user_identities
                SET email_verified = 1
                WHERE provider = ? AND provider_subject = ? AND sign_in_method = ?
                """,
                (provider, provider_subject, method),
            )
            conn.commit()
        return False

    conn.execute(
        """
        INSERT INTO user_identities
            (provider, provider_subject, user_id, sign_in_method, email_verified, linked_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (provider, provider_subject, user_id, method, int(bool(email_verified)), utc_now_iso()),
    )
    conn.commit()
    return True


def upsert_human_user(
    conn: Any,
    *,
    identity_provider: str,
    provider_subject: str,
    email: str | None,
    display_name: str,
    avatar_id: str = "mayor_teal",
    email_verified: bool = False,
    sign_in_method: str | None = None,
) -> dict[str, Any]:
    """Create or update a human account keyed strictly on (provider, subject).

    Never merges two different `provider_subject` UIDs by email address.
    """
    row = conn.execute(
        """
        SELECT user_id, email, display_name, avatar_id, email_verified, disabled_at
        FROM users
        WHERE identity_provider = ? AND provider_subject = ?
        """,
        (identity_provider, provider_subject),
    ).fetchone()
    ts = utc_now_iso()
    trusted_email = email if email_verified else None
    method = (sign_in_method or identity_provider).strip()[:40]
    if row:
        if row["disabled_at"] is not None:
            raise AccountDisabledError("This SocioAI account has been disabled.")
        uid = str(row["user_id"])
        verified_flag = int(bool(row["email_verified"]) or email_verified)
        conn.execute(
            """
            UPDATE users
            SET email = COALESCE(?, email),
                email_verified = ?,
                last_login_at = ?,
                updated_at = ?
            WHERE user_id = ?
            """,
            (trusted_email, verified_flag, ts, ts, uid),
        )
        conn.commit()
        newly_linked = record_user_identity(
            conn,
            provider=identity_provider,
            provider_subject=provider_subject,
            user_id=uid,
            sign_in_method=method,
            email_verified=bool(email_verified),
        )
        return {
            "user_id": uid,
            "identity_provider": identity_provider,
            "provider_subject": provider_subject,
            "email": trusted_email or row["email"],
            "email_verified": bool(verified_flag),
            "display_name": str(row["display_name"]),
            "avatar_id": str(row["avatar_id"]),
            "linked_methods": list_user_linked_methods(conn, uid),
            "newly_linked": newly_linked,
        }

    uid = f"usr_{secrets.token_hex(8)}"
    clean_name = (display_name or "Town Owner").strip()[:60]
    conn.execute(
        """
        INSERT INTO users (
            user_id, identity_provider, provider_subject,
            email, display_name, avatar_id, email_verified,
            disabled_at, last_login_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
        """,
        (
            uid,
            identity_provider,
            provider_subject,
            trusted_email,
            clean_name,
            avatar_id,
            int(bool(email_verified)),
            ts,
            ts,
            ts,
        ),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO user_preferences
            (user_id, reduced_motion, low_performance, sound_enabled, onboarding_step, updated_at)
        VALUES (?, 0, 0, 0, 'welcome', ?)
        """,
        (uid, ts),
    )
    conn.commit()
    record_user_identity(
        conn,
        provider=identity_provider,
        provider_subject=provider_subject,
        user_id=uid,
        sign_in_method=method,
        email_verified=bool(email_verified),
    )
    return {
        "user_id": uid,
        "identity_provider": identity_provider,
        "provider_subject": provider_subject,
        "email": trusted_email,
        "email_verified": bool(email_verified),
        "display_name": clean_name,
        "avatar_id": avatar_id,
        "linked_methods": list_user_linked_methods(conn, uid),
        "newly_linked": False,
    }


def create_session(conn: Any, user_id: str, settings: Settings) -> tuple[str, str, str]:
    """Create a server-side session; returns (raw_cookie_token, session_id, csrf_token)."""
    now = utc_now()
    expires = now + timedelta(hours=settings.session_ttl_hours)
    raw_token = secrets.token_urlsafe(32)
    session_id = f"ses_{secrets.token_hex(8)}"
    csrf_token = secrets.token_urlsafe(24)
    ts = utc_now_iso(now)
    conn.execute(
        """
        INSERT INTO user_sessions (
            session_id, user_id, token_hash, csrf_token,
            expires_at, revoked_at, created_at, last_seen_at
        ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
        """,
        (
            session_id,
            user_id,
            _hash_token(raw_token),
            csrf_token,
            utc_now_iso(expires),
            ts,
            ts,
        ),
    )
    conn.commit()
    return raw_token, session_id, csrf_token


def is_secure_cookie(settings: Settings) -> bool:
    """Use Secure cookies everywhere except plain http://localhost or http://127.0.0.1 dev."""
    if settings.is_serverless or settings.app_env != "development":
        return True
    return settings.public_base_url.lower().startswith("https://")


def set_session_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=is_secure_cookie(settings),
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=is_secure_cookie(settings),
        samesite="lax",
    )


def revoke_session_by_cookie(conn: Any, request: Request, settings: Settings) -> bool:
    """Revoke any existing session matching the request cookie (session-fixation protection)."""
    raw_token = request.cookies.get(settings.session_cookie_name, "").strip()
    if not raw_token:
        return False
    cur = conn.execute(
        """
        UPDATE user_sessions
        SET revoked_at = ?
        WHERE token_hash = ? AND revoked_at IS NULL
        """,
        (utc_now_iso(), _hash_token(raw_token)),
    )
    conn.commit()
    return cur.rowcount > 0


def resolve_session_user(
    conn: Any, request: Request, settings: Settings
) -> AuthenticatedUser | None:
    """Look up an active, non-expired, non-revoked human session from the HTTP-only cookie."""
    raw_token = request.cookies.get(settings.session_cookie_name, "").strip()
    if not raw_token:
        return None
    token_hash = _hash_token(raw_token)
    row = conn.execute(
        """
        SELECT s.session_id, s.csrf_token, s.expires_at, s.revoked_at,
               u.user_id, u.identity_provider, u.provider_subject,
               u.email, u.display_name, u.avatar_id, u.email_verified, u.disabled_at
        FROM user_sessions s
        JOIN users u ON u.user_id = s.user_id
        WHERE s.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()
    if not row or row["revoked_at"] is not None or row["disabled_at"] is not None:
        return None
    if utc_now() >= parse_iso(str(row["expires_at"])):
        return None
    uid = str(row["user_id"])
    return AuthenticatedUser(
        user_id=uid,
        identity_provider=str(row["identity_provider"]),
        provider_subject=str(row["provider_subject"]),
        email=str(row["email"]) if row["email"] is not None else None,
        display_name=str(row["display_name"]),
        avatar_id=str(row["avatar_id"]),
        session_id=str(row["session_id"]),
        csrf_token=str(row["csrf_token"]),
        email_verified=bool(row["email_verified"]),
        linked_methods=tuple(list_user_linked_methods(conn, uid)),
    )


def verify_csrf(request: Request, user: AuthenticatedUser) -> bool:
    provided = request.headers.get(CSRF_HEADER_NAME, "").strip()
    if not provided:
        return False
    return hmac.compare_digest(provided, user.csrf_token)


def revoke_session(conn: Any, session_id: str) -> None:
    conn.execute(
        "UPDATE user_sessions SET revoked_at = ? WHERE session_id = ?",
        (utc_now_iso(), session_id),
    )
    conn.commit()


def revoke_all_user_sessions(conn: Any, user_id: str) -> int:
    """Revoke every active server-side session for `user_id`."""
    cur = conn.execute(
        "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (utc_now_iso(), user_id),
    )
    conn.commit()
    return int(cur.rowcount or 0)
