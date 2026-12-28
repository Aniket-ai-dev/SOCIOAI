"""Firebase Admin SDK token verification and revocation helpers.

Exchanges verified Firebase ID tokens (Google Sign-In and Email/Password) for
SocioAI's existing revocable server-side `socioai_session` cookies. Never
accepts unverified tokens, never stores passwords, and fails closed whenever
credentials or Firebase Admin configuration are missing.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass
from typing import Any

from agentnet.config import Settings

logger = logging.getLogger("agentnet.auth.firebase")

try:
    import firebase_admin
    from firebase_admin import auth as fb_auth
    from firebase_admin import credentials as fb_credentials
except ImportError:  # pragma: no cover - installed via pyproject.toml
    firebase_admin = None  # type: ignore[assignment]
    fb_auth = None  # type: ignore[assignment]
    fb_credentials = None  # type: ignore[assignment]

_FIREBASE_APPS: dict[str, Any] = {}
_SKEW_SECONDS = 60


class FirebaseAuthError(ValueError):
    """Domain error carrying an HTTP status code and machine-readable code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class VerifiedFirebaseIdentity:
    provider: str
    subject: str
    sign_in_method: str
    email: str | None
    email_verified: bool
    display_name: str
    auth_time: int


def is_firebase_configured(settings: Settings) -> bool:
    """Return True when Firebase project ID and Admin credentials are configured."""
    return bool(
        settings.firebase_project_id
        and (
            settings.firebase_service_account_json
            or (
                settings.app_env == "development"
                and not settings.is_serverless
                and settings.firebase_use_adc
            )
        )
    )


def _app_cache_key(settings: Settings) -> str:
    cred_digest = (
        hashlib.sha256(settings.firebase_service_account_json.encode("utf-8")).hexdigest()[:16]
        if settings.firebase_service_account_json
        else "adc"
    )
    return f"socioai-fb-{settings.firebase_project_id}-{cred_digest}"


def _parse_service_account(raw_json: str) -> dict[str, Any]:
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise FirebaseAuthError(
            503,
            "firebase_misconfigured",
            "Firebase Admin service-account configuration is not valid JSON.",
        ) from exc
    if not isinstance(data, dict) or data.get("type") != "service_account":
        raise FirebaseAuthError(
            503,
            "firebase_misconfigured",
            "Firebase Admin credential must be a service_account JSON object.",
        )
    required = ("project_id", "private_key", "client_email")
    if any(not str(data.get(k) or "").strip() for k in required):
        raise FirebaseAuthError(
            503,
            "firebase_misconfigured",
            "Firebase Admin service-account JSON is missing required fields.",
        )
    return data


def get_firebase_app(settings: Settings) -> Any:
    """Return a cached Firebase Admin App instance keyed on project + credential digest."""
    if firebase_admin is None or fb_auth is None or fb_credentials is None:
        raise FirebaseAuthError(
            503,
            "firebase_unavailable",
            "Firebase Admin SDK is not installed on this server.",
        )
    if not is_firebase_configured(settings):
        raise FirebaseAuthError(
            503,
            "firebase_not_configured",
            "Firebase Authentication is not configured on this server.",
        )
    name = _app_cache_key(settings)
    if name in _FIREBASE_APPS:
        return _FIREBASE_APPS[name]
    try:
        existing = firebase_admin.get_app(name)
        _FIREBASE_APPS[name] = existing
        return existing
    except ValueError:
        pass

    options = {"projectId": settings.firebase_project_id}
    if settings.firebase_service_account_json:
        info = _parse_service_account(settings.firebase_service_account_json)
        if str(info.get("project_id", "")).strip() != settings.firebase_project_id:
            raise FirebaseAuthError(
                503,
                "firebase_project_mismatch",
                "Firebase service-account project_id does not match FIREBASE_PROJECT_ID.",
            )
        cred = fb_credentials.Certificate(info)
        app = firebase_admin.initialize_app(cred, options=options, name=name)
    else:
        cred = fb_credentials.ApplicationDefault()
        app = firebase_admin.initialize_app(cred, options=options, name=name)
    _FIREBASE_APPS[name] = app
    return app


def _validate_decoded_claims(
    decoded: dict[str, Any],
    *,
    settings: Settings,
    require_email_verified: bool,
    now_ts: int | None = None,
) -> VerifiedFirebaseIdentity:
    if not isinstance(decoded, dict):
        raise FirebaseAuthError(401, "invalid_token", "Invalid Firebase ID token payload.")

    expected_iss = f"https://securetoken.google.com/{settings.firebase_project_id}"
    iss = str(decoded.get("iss") or "").rstrip("/")
    if iss != expected_iss:
        raise FirebaseAuthError(401, "issuer_mismatch", "Firebase token issuer mismatch.")

    aud = decoded.get("aud")
    if aud != settings.firebase_project_id:
        raise FirebaseAuthError(401, "audience_mismatch", "Firebase token audience mismatch.")

    uid = str(decoded.get("uid") or decoded.get("sub") or "").strip()
    if not uid or len(uid) > 128:
        raise FirebaseAuthError(401, "invalid_subject", "Firebase token missing valid UID.")

    now = int(time.time()) if now_ts is None else int(now_ts)
    exp = decoded.get("exp")
    if (
        not isinstance(exp, (int, float))
        or isinstance(exp, bool)
        or not math.isfinite(float(exp))
        or now >= int(exp) + _SKEW_SECONDS
    ):
        raise FirebaseAuthError(401, "token_expired", "Firebase ID token has expired.")

    iat = decoded.get("iat")
    if (
        not isinstance(iat, (int, float))
        or isinstance(iat, bool)
        or not math.isfinite(float(iat))
        or now + _SKEW_SECONDS < int(iat)
    ):
        raise FirebaseAuthError(401, "invalid_iat", "Firebase ID token issued-at is invalid.")

    auth_time = decoded.get("auth_time")
    if (
        not isinstance(auth_time, (int, float))
        or isinstance(auth_time, bool)
        or not math.isfinite(float(auth_time))
    ):
        raise FirebaseAuthError(401, "invalid_auth_time", "Firebase token missing auth_time.")
    auth_time_int = int(auth_time)
    if auth_time_int > now + _SKEW_SECONDS:
        raise FirebaseAuthError(401, "invalid_auth_time", "Firebase auth_time is in the future.")
    if (
        settings.firebase_max_auth_age_seconds > 0
        and now - auth_time_int > settings.firebase_max_auth_age_seconds
    ):
        raise FirebaseAuthError(
            401,
            "stale_auth_time",
            "Sign-in session is too old. Please authenticate again.",
        )

    fb_meta = decoded.get("firebase")
    sign_in_method = (
        str(fb_meta.get("sign_in_provider") or "unknown").strip()[:40]
        if isinstance(fb_meta, dict)
        else "unknown"
    )

    email_verified = bool(decoded.get("email_verified", False))
    raw_email_val = decoded.get("email")
    raw_email = (
        str(raw_email_val).strip().lower()
        if isinstance(raw_email_val, str) and raw_email_val.strip()
        else None
    )

    if require_email_verified and not email_verified:
        raise FirebaseAuthError(
            403,
            "email_not_verified",
            "Please verify your email address before entering SocioAI.",
        )

    # Never trust or store unverified email as the account's verified email address.
    trusted_email = raw_email if email_verified else None
    name = (
        str(decoded.get("name") or "").strip()
        or (trusted_email.split("@", 1)[0] if trusted_email else f"Owner-{uid[:6]}")
    )[:80]

    return VerifiedFirebaseIdentity(
        provider="firebase",
        subject=uid,
        sign_in_method=sign_in_method,
        email=trusted_email,
        email_verified=email_verified,
        display_name=name,
        auth_time=auth_time_int,
    )


def verify_firebase_token(
    id_token: str,
    *,
    settings: Settings,
    check_revoked: bool = True,
    require_email_verified: bool | None = None,
    now_ts: int | None = None,
) -> VerifiedFirebaseIdentity:
    """Verify a Firebase ID token using Firebase Admin SDK and enforce policy checks."""
    cleaned = (id_token or "").strip()
    if not cleaned or len(cleaned) > 16384 or cleaned.count(".") != 2:
        raise FirebaseAuthError(401, "invalid_token", "Malformed Firebase ID token.")

    app = get_firebase_app(settings)
    must_verify_email = (
        settings.firebase_require_email_verified
        if require_email_verified is None
        else require_email_verified
    )

    try:
        decoded = fb_auth.verify_id_token(
            cleaned,
            app=app,
            check_revoked=check_revoked,
            clock_skew_seconds=_SKEW_SECONDS,
        )
    except fb_auth.ExpiredIdTokenError as exc:
        raise FirebaseAuthError(401, "token_expired", "Firebase ID token has expired.") from exc
    except fb_auth.RevokedIdTokenError as exc:
        raise FirebaseAuthError(
            401, "token_revoked", "Firebase ID token has been revoked."
        ) from exc
    except fb_auth.UserDisabledError as exc:
        raise FirebaseAuthError(403, "user_disabled", "This account has been disabled.") from exc
    except fb_auth.CertificateFetchError as exc:
        raise FirebaseAuthError(
            503,
            "verifier_unavailable",
            "Unable to verify authentication keys right now. Please try again.",
        ) from exc
    except (fb_auth.InvalidIdTokenError, ValueError) as exc:
        raise FirebaseAuthError(401, "invalid_token", "Invalid Firebase ID token.") from exc
    except Exception as exc:
        logger.warning("Unexpected Firebase token verification error: %s", type(exc).__name__)
        raise FirebaseAuthError(
            503,
            "verifier_error",
            "Authentication service temporarily unavailable.",
        ) from exc

    return _validate_decoded_claims(
        decoded,
        settings=settings,
        require_email_verified=must_verify_email,
        now_ts=now_ts,
    )


def revoke_firebase_user_tokens(firebase_uid: str, *, settings: Settings) -> bool:
    """Revoke all Firebase refresh tokens for `firebase_uid` (best-effort on logout-all)."""
    if not firebase_uid or not is_firebase_configured(settings):
        return False
    try:
        app = get_firebase_app(settings)
        fb_auth.revoke_refresh_tokens(firebase_uid, app=app)
        return True
    except Exception as exc:
        logger.warning("Failed to revoke Firebase refresh tokens: %s", type(exc).__name__)
        return False
