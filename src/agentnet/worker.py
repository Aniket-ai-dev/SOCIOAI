"""Standalone durable worker interface for executing queued SocioAI missions.

Uses atomic compare-and-set claiming (`FOR UPDATE SKIP LOCKED` on Postgres;
conditional `UPDATE ... WHERE status='queued'` on SQLite) so concurrent workers
never execute the same mission twice.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from typing import Any

from agentnet.config import get_settings
from agentnet.db import connection_scope, is_postgres, utc_now_iso
from agentnet.missions.orchestrator import claim_queued_mission, execute_mission

logger = logging.getLogger("agentnet.worker")


def claim_next_queued_missions(conn: Any, limit: int = 5) -> list[dict[str, str]]:
    """Atomically claim up to `limit` queued missions across active workspaces."""
    if is_postgres(conn):
        rows = conn.execute(
            """
            SELECT m.mission_id, m.workspace_id, m.created_by
            FROM missions m
            JOIN workspaces w ON w.workspace_id = m.workspace_id
            WHERE m.status = 'queued' AND w.status = 'active' AND w.emergency_stop = 0
            ORDER BY m.created_at ASC
            LIMIT ?
            FOR UPDATE OF m SKIP LOCKED
            """,
            (limit,),
        ).fetchall()
        claimed: list[dict[str, str]] = []
        ts = utc_now_iso()
        for r in rows:
            mid = str(r["mission_id"])
            wid = str(r["workspace_id"])
            conn.execute(
                "UPDATE missions SET status = 'running', started_at = ?, updated_at = ? "
                "WHERE mission_id = ?",
                (ts, ts, mid),
            )
            claimed.append(
                {"mission_id": mid, "workspace_id": wid, "created_by": str(r["created_by"])}
            )
        conn.commit()
        return claimed

    rows = conn.execute(
        """
        SELECT m.mission_id, m.workspace_id, m.created_by
        FROM missions m
        JOIN workspaces w ON w.workspace_id = m.workspace_id
        WHERE m.status = 'queued' AND w.status = 'active' AND w.emergency_stop = 0
        ORDER BY m.created_at ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    claimed_sqlite: list[dict[str, str]] = []
    for r in rows:
        mid = str(r["mission_id"])
        wid = str(r["workspace_id"])
        if claim_queued_mission(conn, mid, wid):
            claimed_sqlite.append(
                {"mission_id": mid, "workspace_id": wid, "created_by": str(r["created_by"])}
            )
    return claimed_sqlite


async def run_worker_once() -> int:
    from agentnet.dashboard.app import app as fastapi_app
    from agentnet.missions.workforce import recover_expired_leases

    cfg = get_settings()
    with connection_scope(cfg.db_path, database_url=cfg.database_url) as conn:
        recover_expired_leases(conn)
        claimed = claim_next_queued_missions(conn, limit=5)
    processed = 0
    for item in claimed:
        with connection_scope(cfg.db_path, database_url=cfg.database_url) as conn:
            await execute_mission(
                conn,
                engine=fastapi_app.state.engine,
                invoker=fastapi_app.state.a2a_invoker,
                mission_id=item["mission_id"],
                workspace_id=item["workspace_id"],
                actor_id="worker",
                bus=fastapi_app.state.bus,
                already_claimed=True,
            )
            processed += 1
    return processed


async def run_worker_loop(poll_seconds: float = 2.0) -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:  # pragma: no cover - Windows fallback
            signal.signal(sig, lambda *_: stop_event.set())

    logger.info("SocioAI mission worker started (poll=%.1fs)", poll_seconds)
    while not stop_event.is_set():
        try:
            count = await run_worker_once()
            if count == 0:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except TimeoutError:
            continue
        except Exception:
            logger.exception("Worker loop iteration failed; continuing")
            await asyncio.sleep(poll_seconds)
    logger.info("SocioAI mission worker shut down cleanly")


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker_loop())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
