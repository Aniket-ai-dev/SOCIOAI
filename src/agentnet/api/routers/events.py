"""Normalized outbox event polling & replayable workspace-scoped SSE stream."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from agentnet.api.dependencies import get_db, get_optional_user
from agentnet.auth.permissions import require_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.events.outbox import latest_outbox_seq, list_outbox_events

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("/outbox")
async def poll_outbox(
    since_seq: int = Query(default=-1, ge=-1),
    workspace_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> dict[str, Any]:
    allowed_ws: set[str] | None = None
    if workspace_id:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        require_workspace_role(conn, workspace_id, user.user_id, "viewer")
        allowed_ws = {workspace_id}
    elif user is not None:
        rows = conn.execute(
            "SELECT workspace_id FROM workspace_members WHERE user_id = ?", (user.user_id,)
        ).fetchall()
        allowed_ws = {str(r["workspace_id"]) for r in rows}

    latest = latest_outbox_seq(conn)
    if since_seq < 0:
        return {"events": [], "latest_seq": latest}
    events = list_outbox_events(
        conn, since_seq=since_seq, allowed_workspace_ids=allowed_ws, limit=limit
    )
    next_seq = events[-1]["seq"] if events else latest
    return {"events": events, "latest_seq": next_seq}


@router.get("/stream")
async def stream_outbox(
    request: Request,
    workspace_id: str | None = Query(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    conn: Any = Depends(get_db),
    user: AuthenticatedUser | None = Depends(get_optional_user),
) -> StreamingResponse:
    allowed_ws: set[str] | None = None
    if workspace_id:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        require_workspace_role(conn, workspace_id, user.user_id, "viewer")
        allowed_ws = {workspace_id}
    elif user is not None:
        rows = conn.execute(
            "SELECT workspace_id FROM workspace_members WHERE user_id = ?", (user.user_id,)
        ).fetchall()
        allowed_ws = {str(r["workspace_id"]) for r in rows}

    parsed_last = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else None
    replay_items = (
        list_outbox_events(conn, since_seq=parsed_last, allowed_workspace_ids=allowed_ws, limit=100)
        if parsed_last is not None
        else []
    )
    bus = request.app.state.bus
    queue = bus.subscribe()

    async def _gen():
        try:
            yield "retry: 2000\n\n"
            for env in replay_items:
                yield f"id: {env['seq']}\nevent: {env['type']}\ndata: {json.dumps(env)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    evt_ws = evt.data.get("workspace_id")
                    if evt_ws is not None and (allowed_ws is None or evt_ws not in allowed_ws):
                        continue
                    # Use monotonic outbox seq when present so SSE id: never mixes namespaces.
                    wire_id = evt.data.get("outbox_seq")
                    envelope = {
                        "seq": wire_id,
                        "event_id": evt.data.get("event_id", f"bus_{evt.event_id}"),
                        "type": evt.event_type,
                        "timestamp": evt.created_at,
                        "workspace_id": evt_ws,
                        "mission_id": evt.data.get("mission_id"),
                        "actor_id": evt.data.get("actor_id", "server"),
                        "data": evt.data,
                    }
                    id_line = f"id: {wire_id}\n" if wire_id is not None else ""
                    yield f"{id_line}event: {evt.event_type}\ndata: {json.dumps(envelope)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
