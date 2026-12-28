"""DB-backed per-IP and global rate limiter (works identically on SQLite and Postgres)."""

from __future__ import annotations

import hmac
import time
from typing import Any

from fastapi import HTTPException, Request

from agentnet.config import Settings
from agentnet.db import is_postgres, transaction

_PG_RATELIMIT_LOCK_ID = 741902


def client_ip_from_request(request: Request) -> str:
    """Read client IP from the first hop of x-forwarded-for, falling back to socket host."""
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def is_valid_admin_bearer(settings: Settings, authorization: str | None) -> bool:
    """Return True if Authorization carries the configured ADMIN_TOKEN."""
    if not settings.admin_token or not authorization:
        return False
    if not authorization.startswith("Bearer "):
        return False
    provided = authorization.removeprefix("Bearer ").strip()
    return bool(provided) and hmac.compare_digest(provided, settings.admin_token)


def check_and_consume_limit(
    conn: Any,
    *,
    bucket_key: str,
    limit: int,
    window_seconds: int,
    now_ts: int | None = None,
) -> tuple[bool, int]:
    """Atomically check and increment a fixed-window bucket in `rate_limits`.

    Returns `(allowed, retry_after_seconds)`.
    """
    now = int(time.time()) if now_ts is None else int(now_ts)
    window_start = (now // window_seconds) * window_seconds
    retry_after = max(1, (window_start + window_seconds) - now)

    with transaction(conn):
        if is_postgres(conn):
            conn.execute("SELECT pg_advisory_xact_lock(?)", (_PG_RATELIMIT_LOCK_ID,))
        row = conn.execute(
            "SELECT window_start, count FROM rate_limits WHERE bucket_key = ?",
            (bucket_key,),
        ).fetchone()
        if row is None or int(row["window_start"]) != window_start:
            conn.execute(
                """
                INSERT INTO rate_limits (bucket_key, window_start, count)
                VALUES (?, ?, 1)
                ON CONFLICT(bucket_key) DO UPDATE SET
                    window_start = excluded.window_start,
                    count = 1
                """,
                (bucket_key, window_start),
            )
            return True, 0
        current = int(row["count"])
        if current >= limit:
            return False, retry_after
        conn.execute(
            "UPDATE rate_limits SET count = ? WHERE bucket_key = ?",
            (current + 1, bucket_key),
        )
        return True, 0


def enforce_task_rate_limits(
    conn: Any,
    settings: Settings,
    request: Request,
    authorization: str | None,
) -> None:
    """Protect Gemini quota on POST /api/tasks (per-IP window + global 24h cap)."""
    if is_valid_admin_bearer(settings, authorization):
        return
    ip = client_ip_from_request(request)
    ok_ip, retry_ip = check_and_consume_limit(
        conn,
        bucket_key=f"tasks:ip:{ip}",
        limit=settings.rate_limit_tasks_per_ip,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not ok_ip:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_ip)},
            detail=(
                f"Rate limit reached: max {settings.rate_limit_tasks_per_ip} live AI tasks "
                f"per {max(1, settings.rate_limit_window_seconds // 60)} min per IP. "
                f"Try again in {retry_ip}s."
            ),
        )
    ok_global, retry_global = check_and_consume_limit(
        conn,
        bucket_key="tasks:global:24h",
        limit=settings.rate_limit_global_daily,
        window_seconds=86400,
    )
    if not ok_global:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_global)},
            detail=(
                f"Daily demo quota reached ({settings.rate_limit_global_daily} tasks / 24h). "
                f"Try again later or use ADMIN_TOKEN."
            ),
        )


def enforce_write_rate_limit(
    conn: Any,
    settings: Settings,
    request: Request,
    scope: str,
    authorization: str | None = None,
) -> None:
    """Apply modest per-IP abuse limit on unauthenticated demo write routes."""
    if is_valid_admin_bearer(settings, authorization):
        return
    ip = client_ip_from_request(request)
    ok, retry_after = check_and_consume_limit(
        conn,
        bucket_key=f"write:{scope}:{ip}",
        limit=settings.rate_limit_write_per_ip_per_min,
        window_seconds=60,
    )
    if not ok:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=f"Too many requests for {scope}. Retry in {retry_after}s.",
        )
