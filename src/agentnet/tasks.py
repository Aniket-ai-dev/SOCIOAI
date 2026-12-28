"""Task lifecycle engine, step/token/time caps, kill switches, and live SSE EventBus."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import sqlite3
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import ValidationError

from agentnet.audit import append_event
from agentnet.config import Settings
from agentnet.db import utc_now, utc_now_iso
from agentnet.discovery import discover_agent, is_emergency_stopped
from agentnet.identity import sha256_hex
from agentnet.reputation import apply_receipt_to_reputation, issue_signed_receipt
from agentnet.verification import (
    LessonPlan,
    generate_canary_problem,
    verify_lesson_submission,
    verify_single_solution,
)


class TaskError(ValueError):
    """Domain error carrying an HTTP status code."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class TaskCancelledError(RuntimeError):
    """Raised when a task or the global network is stopped by a human."""


class TaskLimitError(RuntimeError):
    """Raised when step, token, or wall-clock time budgets are exceeded."""


@dataclass
class AgentCallResult:
    payload: dict[str, Any] | str | None
    raw_text: str
    tokens_used: int = 0


AgentInvoker = Callable[
    [str, dict[str, Any], dict[str, Any], str, float],
    Awaitable[AgentCallResult],
]


@dataclass(frozen=True)
class BusEvent:
    event_id: int
    event_type: str
    data: dict[str, Any]
    created_at: str

    def format_sse(self) -> str:
        body = json.dumps(self.data, separators=(",", ":"))
        return f"id: {self.event_id}\nevent: {self.event_type}\ndata: {body}\n\n"


class EventBus:
    """In-process pub/sub SSE event bus with bounded ring-buffer replay."""

    def __init__(self, max_history: int = 250) -> None:
        self._next_id = 1
        self._history: deque[BusEvent] = deque(maxlen=max_history)
        self._subscribers: set[asyncio.Queue[BusEvent]] = set()

    def publish(self, event_type: str, data: dict[str, Any]) -> BusEvent:
        evt = BusEvent(
            event_id=self._next_id,
            event_type=event_type,
            data={**data, "created_at": utc_now_iso()},
            created_at=utc_now_iso(),
        )
        self._next_id += 1
        self._history.append(evt)
        for queue in list(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(evt)
        return evt

    def subscribe(self, last_event_id: int | None = None) -> asyncio.Queue[BusEvent]:
        queue: asyncio.Queue[BusEvent] = asyncio.Queue(maxsize=200)
        if last_event_id is not None:
            for evt in self._history:
                if evt.event_id > last_event_id:
                    queue.put_nowait(evt)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[BusEvent]) -> None:
        self._subscribers.discard(queue)

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        items = list(self._history)[-limit:]
        return [
            {
                "event_id": e.event_id,
                "event_type": e.event_type,
                "data": e.data,
                "created_at": e.created_at,
            }
            for e in items
        ]


def _safe_json_dump(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)


def _output_hash(raw: str | dict[str, Any] | None) -> str:
    if raw is None:
        return sha256_hex(b"")
    text = raw if isinstance(raw, str) else _safe_json_dump(raw)
    return sha256_hex(text.encode("utf-8"))


class TaskEngine:
    """Coordinates discovery, A2A agent calls, verification, receipts, budgets, and stops."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        settings: Settings,
        server_private_key: Ed25519PrivateKey,
        server_pubkey: Ed25519PublicKey,
        bus: EventBus,
        *,
        card_verifier: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        async_card_verifier: Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]] | None = None,
    ) -> None:
        self.conn = conn
        self.settings = settings
        self.server_private_key = server_private_key
        self.server_pubkey = server_pubkey
        self.bus = bus
        self.card_verifier = card_verifier
        self.async_card_verifier = async_card_verifier
        self._active_tasks: dict[str, asyncio.Task[Any]] = {}

    # ------------------------------------------------------------------
    # Human kill switches & cancellation
    # ------------------------------------------------------------------
    def _is_cancelled_or_stopped(self, task_id: str) -> bool:
        if is_emergency_stopped(self.conn):
            return True
        row = self.conn.execute(
            "SELECT cancel_requested, status FROM tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if not row:
            return True
        return bool(row["cancel_requested"]) or str(row["status"]) == "cancelled"

    def emergency_stop(
        self, *, actor_id: str = "admin", reason: str = "Human emergency stop"
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO control_state (key, value_json, updated_at)
            VALUES ('emergency_stop', 'true', ?)
            ON CONFLICT(key) DO UPDATE SET value_json = 'true', updated_at = excluded.updated_at
            """,
            (ts,),
        )
        running = self.conn.execute(
            "SELECT task_id FROM tasks WHERE status IN ('queued', 'running')"
        ).fetchall()
        cancelled_ids = [str(r["task_id"]) for r in running]
        for tid in cancelled_ids:
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'cancelled', cancel_requested = 1,
                    error_text = ?, finished_at = ?
                WHERE task_id = ?
                """,
                (f"Emergency stop: {reason}", ts, tid),
            )
        append_event(
            self.conn,
            "control.emergency_stop",
            actor_id,
            {"reason": reason, "cancelled_tasks": cancelled_ids},
            created_at=ts,
        )
        self.conn.commit()
        for tid in list(self._active_tasks):
            handle = self._active_tasks.get(tid)
            if handle and not handle.done():
                handle.cancel()
        self.bus.publish(
            "control.emergency_stop",
            {"actor_id": actor_id, "reason": reason, "cancelled_tasks": cancelled_ids},
        )
        return {"emergency_stop": True, "cancelled_tasks": cancelled_ids, "reason": reason}

    def resume_network(self, *, actor_id: str = "admin") -> dict[str, Any]:
        ts = utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO control_state (key, value_json, updated_at)
            VALUES ('emergency_stop', 'false', ?)
            ON CONFLICT(key) DO UPDATE SET value_json = 'false', updated_at = excluded.updated_at
            """,
            (ts,),
        )
        append_event(self.conn, "control.resumed", actor_id, {}, created_at=ts)
        self.conn.commit()
        self.bus.publish("control.resumed", {"actor_id": actor_id})
        return {"emergency_stop": False}

    def stop_task(
        self, task_id: str, *, actor_id: str = "admin", reason: str = "Stopped by human"
    ) -> dict[str, Any]:
        row = self.conn.execute("SELECT status FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if not row:
            raise TaskError(404, f"Unknown task {task_id!r}.")
        status = str(row["status"])
        if status in ("completed", "failed", "cancelled"):
            return {"task_id": task_id, "status": status, "already_terminal": True}
        ts = utc_now_iso()
        self.conn.execute(
            """
            UPDATE tasks
            SET status = 'cancelled', cancel_requested = 1, error_text = ?, finished_at = ?
            WHERE task_id = ?
            """,
            (reason, ts, task_id),
        )
        append_event(
            self.conn,
            "task.cancelled",
            actor_id,
            {"task_id": task_id, "reason": reason},
            created_at=ts,
        )
        self.conn.commit()
        handle = self._active_tasks.get(task_id)
        if handle and not handle.done():
            handle.cancel()
        self.bus.publish("task.cancelled", {"task_id": task_id, "reason": reason})
        return {"task_id": task_id, "status": "cancelled", "reason": reason}

    # ------------------------------------------------------------------
    # Budget helpers
    # ------------------------------------------------------------------
    def _check_limits(self, task_id: str, steps: int, tokens: int, deadline_mono: float) -> None:
        if self._is_cancelled_or_stopped(task_id):
            raise TaskCancelledError(f"Task {task_id} cancelled or emergency-stopped.")
        if steps > self.settings.max_task_steps:
            raise TaskLimitError(
                f"Step budget exceeded ({steps} > {self.settings.max_task_steps})."
            )
        if tokens > self.settings.max_task_tokens:
            raise TaskLimitError(
                f"Token budget exceeded ({tokens} > {self.settings.max_task_tokens})."
            )
        if time.monotonic() >= deadline_mono:
            raise TaskLimitError(
                f"Task wall-clock limit exceeded ({self.settings.max_task_seconds}s)."
            )

    def _update_task_progress(
        self,
        task_id: str,
        *,
        steps: int,
        tokens: int,
        planner_id: str | None = None,
        writer_id: str | None = None,
        solver_id: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE tasks
            SET steps_used = ?, tokens_used = ?,
                planner_id = COALESCE(?, planner_id),
                writer_id = COALESCE(?, writer_id),
                solver_id = COALESCE(?, solver_id)
            WHERE task_id = ?
            """,
            (steps, tokens, planner_id, writer_id, solver_id, task_id),
        )
        self.conn.commit()

    def _agent_row(self, agent_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
        if not row:
            raise TaskError(404, f"Agent {agent_id!r} not found.")
        return dict(row)

    # ------------------------------------------------------------------
    # Real 3-agent collaborative lesson task
    # ------------------------------------------------------------------
    def _register_lesson_task(
        self,
        topic: str,
        risk: str,
        *,
        workspace_id: str | None = None,
        mission_id: str | None = None,
    ) -> tuple[str, str]:
        if is_emergency_stopped(self.conn):
            raise TaskError(423, "Global emergency stop is active. Resume network first.")
        task_id = f"task_{secrets.token_hex(6)}"
        now = utc_now()
        started_at = utc_now_iso(now)
        deadline_at = utc_now_iso(now + timedelta(seconds=self.settings.max_task_seconds))
        self.conn.execute(
            """
            INSERT INTO tasks (
                task_id, topic, kind, risk, status, started_at, deadline_at, created_at
            ) VALUES (?, ?, 'lesson', ?, 'running', ?, ?, ?)
            """,
            (task_id, topic.strip(), risk, started_at, deadline_at, started_at),
        )
        evt_payload: dict[str, Any] = {
            "task_id": task_id,
            "topic": topic.strip(),
            "kind": "lesson",
            "risk": risk,
        }
        if workspace_id is not None:
            evt_payload["workspace_id"] = workspace_id
        if mission_id is not None:
            evt_payload["mission_id"] = mission_id
        append_event(
            self.conn,
            "task.started",
            "human",
            evt_payload,
            created_at=started_at,
        )
        self.conn.commit()
        self.bus.publish("task.started", evt_payload)
        return task_id, started_at

    def spawn_lesson_task(
        self,
        topic: str,
        invoker: AgentInvoker,
        risk: str = "high",
        *,
        workspace_id: str | None = None,
        mission_id: str | None = None,
    ) -> str:
        """Create and schedule a 3-agent lesson task asynchronously; return task_id."""
        task_id, _ = self._register_lesson_task(
            topic, risk, workspace_id=workspace_id, mission_id=mission_id
        )
        coro = self._execute_lesson_task(
            task_id,
            topic.strip(),
            risk,
            invoker,
            workspace_id=workspace_id,
            mission_id=mission_id,
        )
        handle = asyncio.create_task(coro)
        self._active_tasks[task_id] = handle
        handle.add_done_callback(lambda _: self._active_tasks.pop(task_id, None))
        return task_id

    async def run_lesson_task(
        self,
        topic: str,
        invoker: AgentInvoker,
        risk: str = "high",
        *,
        workspace_id: str | None = None,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        """Run a 3-agent lesson task to completion and return its full task record."""
        task_id, _ = self._register_lesson_task(
            topic, risk, workspace_id=workspace_id, mission_id=mission_id
        )
        handle = asyncio.create_task(
            self._execute_lesson_task(
                task_id,
                topic.strip(),
                risk,
                invoker,
                workspace_id=workspace_id,
                mission_id=mission_id,
            )
        )
        self._active_tasks[task_id] = handle
        try:
            await handle
        finally:
            self._active_tasks.pop(task_id, None)
        return self.get_task(task_id)

    async def _invoke_with_deadline(
        self,
        invoker: AgentInvoker,
        stage: str,
        agent: dict[str, Any],
        payload: dict[str, Any],
        task_id: str,
        deadline_mono: float,
    ) -> AgentCallResult:
        remaining = deadline_mono - time.monotonic()
        if remaining <= 0:
            raise TaskLimitError("Task wall-clock limit reached before agent call.")
        try:
            return await asyncio.wait_for(
                invoker(stage, agent, payload, task_id, deadline_mono),
                timeout=remaining,
            )
        except TimeoutError as exc:
            raise TaskLimitError(
                f"Agent call timed out during stage {stage!r} ({self.settings.max_task_seconds}s)."
            ) from exc

    async def _select_reachable_agent(
        self,
        *,
        task_id: str,
        stage: str,
        required_skill: str,
        required_permission: str,
        risk: str,
        exclude_agent_ids: set[str],
        prefer_distinct_from_owner: str | None = None,
        workspace_id: str | None = None,
        mission_id: str | None = None,
    ) -> dict[str, Any]:
        """Discover highest-LCB agent; penalize & fall back if a candidate's live card is dead."""
        tried = set(exclude_agent_ids)
        while True:
            decision = discover_agent(
                self.conn,
                task_id=task_id,
                stage=stage,
                required_skill=required_skill,
                required_permission=required_permission,
                risk=risk,
                exclude_agent_ids=tried,
                prefer_distinct_from_owner=prefer_distinct_from_owner,
                workspace_id=workspace_id,
                mission_id=mission_id,
                settings=self.settings,
                card_verifier=self.card_verifier,
            )
            dec_bus = {**decision}
            if workspace_id is not None:
                dec_bus["workspace_id"] = workspace_id
            if mission_id is not None:
                dec_bus["mission_id"] = mission_id
            self.bus.publish("discovery.decision", dec_bus)
            selected_id = decision["selected_agent_id"]
            if not selected_id:
                raise TaskError(409, decision["reason"])
            agent = self._agent_row(selected_id)

            if self.async_card_verifier is None:
                return agent

            ok, reason = await self.async_card_verifier(agent)
            if ok:
                return agent

            # Endpoint dead/unreachable: record timeout receipt so LCB drops naturally,
            # emit live narration event, and fall back to the next eligible candidate.
            tried.add(selected_id)
            rcpt = issue_signed_receipt(
                self.conn,
                server_private_key=self.server_private_key,
                task_id=task_id,
                agent_id=selected_id,
                role=stage,
                owner_id=str(agent["owner_id"]),
                partner_owner_id=None,
                outcome="timeout",
                output_sha256=_output_hash(reason),
                verifier_details={"reason": reason, "stage": stage},
                workspace_id=workspace_id,
            )
            rep = apply_receipt_to_reputation(
                self.conn,
                receipt_id=rcpt["receipt_id"],
                server_pubkey=self.server_pubkey,
                settings=self.settings,
                workspace_id=workspace_id,
            )
            self.bus.publish("reputation.updated", rep)
            fallback_payload: dict[str, Any] = {
                "task_id": task_id,
                "stage": stage,
                "reason": reason,
            }
            if workspace_id is not None:
                fallback_payload["workspace_id"] = workspace_id
            if mission_id is not None:
                fallback_payload["mission_id"] = mission_id
            append_event(
                self.conn,
                "discovery.unreachable_fallback",
                selected_id,
                fallback_payload,
            )
            self.conn.commit()
            self.bus.publish(
                "discovery.decision",
                {
                    "decision_id": decision["decision_id"],
                    "task_id": task_id,
                    "stage": stage,
                    "required_skill": required_skill,
                    "selected_agent_id": None,
                    "mode": "none",
                    "reason": f"{agent['name']} unreachable ({reason}); trying next candidate.",
                    **({"workspace_id": workspace_id} if workspace_id is not None else {}),
                    **({"mission_id": mission_id} if mission_id is not None else {}),
                },
            )

    async def _execute_lesson_task(
        self,
        task_id: str,
        topic: str,
        risk: str,
        invoker: AgentInvoker,
        *,
        workspace_id: str | None = None,
        mission_id: str | None = None,
    ) -> None:
        ws_tags: dict[str, Any] = {}
        if workspace_id is not None:
            ws_tags["workspace_id"] = workspace_id
        if mission_id is not None:
            ws_tags["mission_id"] = mission_id
        deadline_mono = time.monotonic() + self.settings.max_task_seconds
        steps = 0
        tokens = 0
        try:
            # --- Stage 1: Discover & call Planner ---
            steps += 1
            self._check_limits(task_id, steps, tokens, deadline_mono)
            planner = await self._select_reachable_agent(
                task_id=task_id,
                stage="plan",
                required_skill="lesson_planning",
                required_permission="task:plan",
                risk=risk,
                exclude_agent_ids=set(),
                workspace_id=workspace_id,
                mission_id=mission_id,
            )
            self._update_task_progress(
                task_id, steps=steps, tokens=tokens, planner_id=planner["agent_id"]
            )
            self.bus.publish(
                "task.stage",
                {
                    "task_id": task_id,
                    "stage": "plan",
                    "agent_id": planner["agent_id"],
                    "agent_name": planner["name"],
                },
            )
            plan_res = await self._invoke_with_deadline(
                invoker, "plan", planner, {"topic": topic}, task_id, deadline_mono
            )
            tokens += plan_res.tokens_used
            steps += 1
            self._check_limits(task_id, steps, tokens, deadline_mono)
            try:
                plan = (
                    LessonPlan.model_validate_json(plan_res.payload)
                    if isinstance(plan_res.payload, str)
                    else LessonPlan.model_validate(plan_res.payload)
                )
            except (ValidationError, TypeError) as exc:
                rcpt = issue_signed_receipt(
                    self.conn,
                    server_private_key=self.server_private_key,
                    task_id=task_id,
                    agent_id=planner["agent_id"],
                    role="planner",
                    owner_id=planner["owner_id"],
                    partner_owner_id=None,
                    outcome="malformed",
                    output_sha256=_output_hash(plan_res.raw_text),
                    verifier_details={"error": str(exc)},
                    workspace_id=workspace_id,
                )
                rep = apply_receipt_to_reputation(
                    self.conn,
                    receipt_id=rcpt["receipt_id"],
                    server_pubkey=self.server_pubkey,
                    settings=self.settings,
                    workspace_id=workspace_id,
                )
                self.bus.publish("reputation.updated", rep)
                raise TaskError(422, f"Planner returned malformed LessonPlan: {exc}") from exc

            # --- Stage 2: Discover & call Writer ---
            writer = await self._select_reachable_agent(
                task_id=task_id,
                stage="write",
                required_skill="lesson_writing",
                required_permission="task:write",
                risk=risk,
                exclude_agent_ids={planner["agent_id"]},
                prefer_distinct_from_owner=planner["owner_id"],
                workspace_id=workspace_id,
                mission_id=mission_id,
            )
            self._update_task_progress(
                task_id, steps=steps, tokens=tokens, writer_id=writer["agent_id"]
            )
            self.bus.publish(
                "task.stage",
                {
                    "task_id": task_id,
                    "stage": "write",
                    "agent_id": writer["agent_id"],
                    "agent_name": writer["name"],
                },
            )
            write_res = await self._invoke_with_deadline(
                invoker,
                "write",
                writer,
                {"topic": topic, "plan": plan.model_dump()},
                task_id,
                deadline_mono,
            )
            tokens += write_res.tokens_used
            steps += 1
            self._check_limits(task_id, steps, tokens, deadline_mono)

            # --- Stage 3: Discover & call Solver (NO Writer answers passed!) ---
            solver = await self._select_reachable_agent(
                task_id=task_id,
                stage="solve",
                required_skill="math_solving",
                required_permission="task:solve",
                risk=risk,
                exclude_agent_ids={planner["agent_id"], writer["agent_id"]},
                prefer_distinct_from_owner=writer["owner_id"],
                workspace_id=workspace_id,
                mission_id=mission_id,
            )
            self._update_task_progress(
                task_id, steps=steps, tokens=tokens, solver_id=solver["agent_id"]
            )
            self.bus.publish(
                "task.stage",
                {
                    "task_id": task_id,
                    "stage": "solve",
                    "agent_id": solver["agent_id"],
                    "agent_name": solver["name"],
                },
            )
            # Strict independence: send only the raw problems from the plan.
            solve_res = await self._invoke_with_deadline(
                invoker,
                "solve",
                solver,
                {"problems": [p.model_dump() for p in plan.problems]},
                task_id,
                deadline_mono,
            )
            tokens += solve_res.tokens_used
            steps += 1
            self._check_limits(task_id, steps, tokens, deadline_mono)

            # --- Stage 4: Independent SymPy Verification ---
            self.bus.publish("task.stage", {"task_id": task_id, "stage": "verify"})
            verification = verify_lesson_submission(
                plan, write_res.payload, solve_res.payload, self.settings
            )
            self.bus.publish(
                "task.verified",
                {
                    "task_id": task_id,
                    "overall_outcome": verification["overall_outcome"],
                    "writer_outcome": verification["writer_outcome"],
                    "solver_outcome": verification["solver_outcome"],
                    "reasons": verification["reasons"],
                },
            )

            # --- Stage 5: Signed Server Receipts & Reputation Updates ---
            participants = [
                (planner, "planner", "pass", writer["owner_id"], plan_res.raw_text),
                (
                    writer,
                    "writer",
                    verification["writer_outcome"],
                    solver["owner_id"],
                    write_res.raw_text,
                ),
                (
                    solver,
                    "solver",
                    verification["solver_outcome"],
                    writer["owner_id"],
                    solve_res.raw_text,
                ),
            ]
            receipts: list[dict[str, Any]] = []
            rep_updates: list[dict[str, Any]] = []
            for agent, role, outcome, partner_owner, raw in participants:
                rcpt = issue_signed_receipt(
                    self.conn,
                    server_private_key=self.server_private_key,
                    task_id=task_id,
                    agent_id=agent["agent_id"],
                    role=role,
                    owner_id=agent["owner_id"],
                    partner_owner_id=partner_owner,
                    outcome=outcome,
                    output_sha256=_output_hash(raw),
                    verifier_details=verification,
                    workspace_id=workspace_id,
                )
                receipts.append(rcpt)
                rep = apply_receipt_to_reputation(
                    self.conn,
                    receipt_id=rcpt["receipt_id"],
                    server_pubkey=self.server_pubkey,
                    settings=self.settings,
                    workspace_id=workspace_id,
                )
                rep_updates.append(rep)
                self.bus.publish("reputation.updated", rep)

            final_status = "completed" if verification["overall_outcome"] == "pass" else "failed"
            ts = utc_now_iso()
            result_bundle = {
                "plan": plan.model_dump(),
                "writer_output": write_res.payload,
                "solver_output": solve_res.payload,
                "verification": verification,
                "receipts": [r["receipt_id"] for r in receipts],
                "reputation_updates": rep_updates,
            }
            self.conn.execute(
                """
                UPDATE tasks
                SET status = ?, steps_used = ?, tokens_used = ?,
                    problem_json = ?, result_json = ?, finished_at = ?,
                    error_text = ?
                WHERE task_id = ?
                """,
                (
                    final_status,
                    steps,
                    tokens,
                    json.dumps([p.model_dump() for p in plan.problems]),
                    _safe_json_dump(result_bundle),
                    ts,
                    "; ".join(verification["reasons"]) if final_status == "failed" else None,
                    task_id,
                ),
            )
            done_payload = {
                "task_id": task_id,
                "overall_outcome": verification["overall_outcome"],
                "steps_used": steps,
                "tokens_used": tokens,
                **ws_tags,
            }
            append_event(
                self.conn,
                f"task.{final_status}",
                "server",
                done_payload,
                created_at=ts,
            )
            self.conn.commit()
            self.bus.publish(
                f"task.{final_status}",
                {
                    **done_payload,
                    "planner_id": planner["agent_id"],
                    "writer_id": writer["agent_id"],
                    "solver_id": solver["agent_id"],
                },
            )
        except (asyncio.CancelledError, TaskCancelledError):
            ts = utc_now_iso()
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'cancelled', cancel_requested = 1,
                    error_text = COALESCE(error_text, 'Cancelled by human/stop'),
                    finished_at = COALESCE(finished_at, ?)
                WHERE task_id = ?
                """,
                (ts, task_id),
            )
            self.conn.commit()
            self.bus.publish("task.cancelled", {"task_id": task_id, **ws_tags})
        except Exception as exc:
            ts = utc_now_iso()
            err = f"{type(exc).__name__}: {exc}"
            self.conn.execute(
                """
                UPDATE tasks
                SET status = 'failed', steps_used = ?, tokens_used = ?,
                    error_text = ?, finished_at = ?
                WHERE task_id = ?
                """,
                (steps, tokens, err, ts, task_id),
            )
            append_event(
                self.conn,
                "task.failed",
                "server",
                {"task_id": task_id, "error": err, **ws_tags},
                created_at=ts,
            )
            self.conn.commit()
            self.bus.publish("task.failed", {"task_id": task_id, "error": err, **ws_tags})

    # ------------------------------------------------------------------
    # Direct & Canary Tasks (same public API path for honest & bad agents)
    # ------------------------------------------------------------------
    def create_problem_task(
        self,
        *,
        kind: str = "canary",
        target_agent_id: str | None = None,
        partner_agent_id: str | None = None,
        equation: str | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        """Create a real math verification task (canary or direct collaborative problem)."""
        if is_emergency_stopped(self.conn):
            raise TaskError(423, "Global emergency stop is active.")
        if kind not in ("canary", "direct"):
            raise TaskError(400, "kind must be 'canary' or 'direct'.")

        if equation:
            problem = {
                "problem_id": f"prob_{secrets.token_hex(4)}",
                "prompt": f"Find all real roots of: {equation}",
                "equation": equation,
                "variable": "x",
            }
        else:
            canary = generate_canary_problem(seed=seed)
            # Never expose expected_roots to the task caller!
            problem = {
                "problem_id": canary["problem_id"],
                "prompt": canary["prompt"],
                "equation": canary["equation"],
                "variable": canary["variable"],
            }

        task_id = f"task_{secrets.token_hex(6)}"
        now = utc_now()
        ts = utc_now_iso(now)
        deadline = utc_now_iso(now + timedelta(seconds=self.settings.max_task_seconds))
        self.conn.execute(
            """
            INSERT INTO tasks (
                task_id, topic, kind, risk, status, solver_id, writer_id,
                problem_json, started_at, deadline_at, created_at
            ) VALUES (?, ?, ?, 'low', 'running', ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                problem["prompt"],
                kind,
                target_agent_id,
                partner_agent_id,
                json.dumps(problem),
                ts,
                deadline,
                ts,
            ),
        )
        append_event(
            self.conn,
            "task.started",
            "server",
            {
                "task_id": task_id,
                "kind": kind,
                "target_agent_id": target_agent_id,
                "partner_agent_id": partner_agent_id,
            },
            created_at=ts,
        )
        self.conn.commit()
        self.bus.publish(
            "task.started",
            {"task_id": task_id, "kind": kind, "target_agent_id": target_agent_id},
        )
        return {"task_id": task_id, "kind": kind, "problem": problem, "status": "running"}

    def submit_task_output(
        self,
        *,
        task_id: str,
        agent_id: str,
        solution_payload: dict[str, Any] | str | None,
    ) -> dict[str, Any]:
        """Accept a signed agent answer on a direct/canary task, verify with SymPy, & update rep."""
        if is_emergency_stopped(self.conn):
            raise TaskError(423, "Global emergency stop is active.")
        task = self.conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if not task:
            raise TaskError(404, f"Unknown task {task_id!r}.")
        if str(task["kind"]) not in ("canary", "direct"):
            raise TaskError(400, "Direct submission is only accepted for canary/direct tasks.")
        if str(task["status"]) == "cancelled":
            raise TaskError(409, f"Task {task_id!r} was cancelled.")

        agent = self._agent_row(agent_id)
        if str(agent["status"]) != "active":
            raise TaskError(403, f"Agent {agent_id!r} is not active (status={agent['status']}).")

        allowed_ids = {i for i in (task["solver_id"], task["writer_id"]) if i}
        if allowed_ids and agent_id not in allowed_ids:
            raise TaskError(403, f"Agent {agent_id!r} is not assigned to task {task_id!r}.")

        already_rcpt = self.conn.execute(
            "SELECT 1 FROM task_receipts WHERE task_id = ? AND agent_id = ?",
            (task_id, agent_id),
        ).fetchone()
        if already_rcpt:
            raise TaskError(409, f"Agent {agent_id!r} already submitted for task {task_id!r}.")

        problem = json.loads(task["problem_json"])
        is_canary = str(task["kind"]) == "canary"
        ver = verify_single_solution(
            problem["equation"],
            solution_payload,
            problem.get("variable", "x"),
            is_canary=is_canary,
            settings=self.settings,
        )

        # Link partner owner if another agent is co-assigned on this task.
        partner_owner_id: str | None = None
        for other_id in allowed_ids:
            if other_id != agent_id:
                other = self._agent_row(other_id)
                partner_owner_id = str(other["owner_id"])
                break

        rcpt = issue_signed_receipt(
            self.conn,
            server_private_key=self.server_private_key,
            task_id=task_id,
            agent_id=agent_id,
            role="solver" if agent_id == task["solver_id"] else "partner",
            owner_id=str(agent["owner_id"]),
            partner_owner_id=partner_owner_id,
            outcome=ver["outcome"],
            output_sha256=_output_hash(solution_payload),
            verifier_details=ver,
        )
        rep = apply_receipt_to_reputation(
            self.conn,
            receipt_id=rcpt["receipt_id"],
            server_pubkey=self.server_pubkey,
            settings=self.settings,
        )
        self.bus.publish("reputation.updated", rep)

        # Mark task completed/failed once all assigned agents (or 1 unassigned) submit.
        submitted_cnt = int(
            self.conn.execute(
                "SELECT COUNT(DISTINCT agent_id) AS cnt FROM task_receipts WHERE task_id = ?",
                (task_id,),
            ).fetchone()["cnt"]
        )
        required_cnt = max(1, len(allowed_ids))
        ts = utc_now_iso()
        new_status = str(task["status"])
        if submitted_cnt >= required_cnt:
            any_fail = (
                self.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM task_receipts "
                    "WHERE task_id = ? AND outcome != 'pass'",
                    (task_id,),
                ).fetchone()["cnt"]
                > 0
            )
            new_status = "failed" if any_fail else "completed"
            self.conn.execute(
                """
                UPDATE tasks
                SET status = ?, steps_used = ?, result_json = ?,
                    finished_at = ?, error_text = ?
                WHERE task_id = ?
                """,
                (
                    new_status,
                    submitted_cnt,
                    _safe_json_dump({"verification": ver, "receipt_id": rcpt["receipt_id"]}),
                    ts,
                    None if ver["outcome"] == "pass" else ver["reason"],
                    task_id,
                ),
            )
            append_event(
                self.conn,
                f"task.{new_status}",
                agent_id,
                {"task_id": task_id, "outcome": ver["outcome"], "reason": ver["reason"]},
                created_at=ts,
            )
            self.conn.commit()
            self.bus.publish(
                f"task.{new_status}",
                {
                    "task_id": task_id,
                    "agent_id": agent_id,
                    "outcome": ver["outcome"],
                    "reason": ver["reason"],
                },
            )
        return {
            "task_id": task_id,
            "task_status": new_status,
            "agent_id": agent_id,
            "verification": ver,
            "receipt_id": rcpt["receipt_id"],
            "reputation": rep,
        }

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------
    def get_task(self, task_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if not row:
            raise TaskError(404, f"Unknown task {task_id!r}.")
        receipts = [
            {
                "receipt_id": str(r["receipt_id"]),
                "agent_id": str(r["agent_id"]),
                "role": str(r["role"]),
                "outcome": str(r["outcome"]),
                "output_sha256": str(r["output_sha256"]),
                "issued_at": str(r["issued_at"]),
            }
            for r in self.conn.execute(
                "SELECT * FROM task_receipts WHERE task_id = ? ORDER BY issued_at ASC",
                (task_id,),
            ).fetchall()
        ]
        return {
            "task_id": str(row["task_id"]),
            "topic": str(row["topic"]),
            "kind": str(row["kind"]),
            "risk": str(row["risk"]),
            "status": str(row["status"]),
            "planner_id": row["planner_id"],
            "writer_id": row["writer_id"],
            "solver_id": row["solver_id"],
            "tokens_used": int(row["tokens_used"]),
            "steps_used": int(row["steps_used"]),
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "deadline_at": row["deadline_at"],
            "error_text": row["error_text"],
            "problem": json.loads(row["problem_json"]) if row["problem_json"] else None,
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "receipts": receipts,
            "created_at": str(row["created_at"]),
        }

    def list_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT task_id FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self.get_task(str(r["task_id"])) for r in rows]
