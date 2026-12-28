"""Unit tests for TaskEngine lifecycle, budget limits, kill switches, and SSE EventBus."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from a2a.types import AgentCard, AgentInterface, AgentProvider, AgentSkill

from agentnet.audit import verify_chain
from agentnet.config import Settings
from agentnet.db import connect, init_db
from agentnet.identity import (
    card_to_dict,
    generate_keypair,
    issue_delegation,
    pubkey_to_b64,
    sign_agent_card,
    sign_challenge,
)
from agentnet.registry import approve_owner, get_agent_profile, issue_challenge, register_agent
from agentnet.tasks import AgentCallResult, EventBus, TaskEngine


def _build_engine(tmp_path: Path, **setting_overrides: Any) -> tuple[TaskEngine, Any]:
    db_file = tmp_path / "tasks.db"
    init_db(db_file)
    conn = connect(db_file)
    settings = Settings(db_path=db_file, **setting_overrides)
    srv_priv, srv_pub = generate_keypair()
    bus = EventBus()

    roles = [
        ("aurora", "planner-1", "Planner-Alpha", "lesson_planning", "task:plan"),
        ("meridian", "writer-1", "Writer-Beta", "lesson_writing", "task:write"),
        ("vertex", "solver-1", "Solver-Gamma", "math_solving", "task:solve"),
    ]
    for oid, aid, name, skill, perm in roles:
        o_priv, o_pub = generate_keypair()
        approve_owner(
            conn,
            owner_id=oid,
            display_name=oid.title(),
            pubkey_b64=pubkey_to_b64(o_pub),
            approved_by="admin",
        )
        a_priv, a_pub = generate_keypair()
        pb = pubkey_to_b64(a_pub)
        url = f"http://127.0.0.1:8000/agents/{aid}/a2a"
        ch = issue_challenge(conn, subject_id=aid)
        sig = sign_challenge(a_priv, ch["nonce"], aid, "register", ch["expires_at"])
        deleg = issue_delegation(
            o_priv,
            owner_id=oid,
            agent_id=aid,
            agent_name=name,
            agent_pubkey_b64=pb,
            skills=[skill],
            permissions=[perm],
        )
        card = sign_agent_card(
            AgentCard(
                name=name,
                description=f"{role_desc(skill)}",
                supported_interfaces=[
                    AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
                ],
                provider=AgentProvider(organization=oid),
                version="1.0.0",
                skills=[AgentSkill(id=skill, name=skill, description=skill)],
            ),
            a_priv,
            kid=aid,
        )
        register_agent(
            conn,
            agent_id=aid,
            owner_id=oid,
            name=name,
            pubkey_b64=pb,
            skills=[skill],
            permissions=[perm],
            endpoint_url=url,
            card_dict=card_to_dict(card),
            delegation_jws=deleg,
            challenge_nonce=ch["nonce"],
            challenge_signature_b64=sig,
            settings=settings,
        )
    return TaskEngine(conn, settings, srv_priv, srv_pub, bus), conn


def role_desc(skill: str) -> str:
    return f"Handles {skill} tasks."


async def test_three_agent_lesson_pipeline_and_answer_isolation(tmp_path: Path) -> None:
    engine, conn = _build_engine(tmp_path)
    seen_solver_keys: list[str] = []
    q = engine.bus.subscribe()
    try:

        async def test_invoker(stage, agent, payload, task_id, deadline):
            if stage == "plan":
                return AgentCallResult(
                    payload={
                        "title": "Factoring Quadratics",
                        "grade_level": "Class 10",
                        "learning_objectives": ["Factor", "Verify roots"],
                        "outline": ["Intro", "Example", "Practice"],
                        "problems": [
                            {
                                "problem_id": "p1",
                                "prompt": "Solve x^2 - 5x + 6 = 0",
                                "equation": "x**2 - 5*x + 6 = 0",
                                "variable": "x",
                            }
                        ],
                    },
                    raw_text="{}",
                    tokens_used=100,
                )
            if stage == "write":
                return AgentCallResult(
                    payload={
                        "title": "Factoring Quadratics",
                        "explanation": (
                            "Rewrite the quadratic in standard form and find two numbers "
                            "whose product equals c and whose sum equals b."
                        ),
                        "worked_example": "For x^2 - 3x + 2 = 0, (x-1)(x-2)=0 gives x=1, 2.",
                        "practice_solutions": [
                            {
                                "problem_id": "p1",
                                "steps": ["(x-2)(x-3)=0"],
                                "answer_expr": "(x-2)*(x-3)",
                                "roots": ["2", "3"],
                            }
                        ],
                        "summary": "Check each root by plugging it back in.",
                    },
                    raw_text="{}",
                    tokens_used=150,
                )
            # Solver must NOT receive Writer's answers.
            seen_solver_keys.extend(payload.keys())
            return AgentCallResult(
                payload={
                    "solutions": [
                        {
                            "problem_id": "p1",
                            "steps": ["factor"],
                            "answer_expr": "(x-2)*(x-3)",
                            "roots": ["3", "2"],
                        }
                    ]
                },
                raw_text="{}",
                tokens_used=80,
            )

        task = await engine.run_lesson_task("Quadratics", test_invoker)
        assert task["status"] == "completed"
        assert task["tokens_used"] == 330
        assert seen_solver_keys == ["problems"]
        assert len(task["receipts"]) == 3
        assert get_agent_profile(conn, "solver-1", engine.settings)["reputation"]["mean"] > 0.5
        assert verify_chain(conn).ok is True

        # Check EventBus replay with Last-Event-ID
        replay_q = engine.bus.subscribe(last_event_id=1)
        assert not replay_q.empty()
        first = q.get_nowait()
        assert "id: 1\n" in first.format_sse()
    finally:
        engine.bus.unsubscribe(q)
        conn.close()


async def test_stop_task_emergency_stop_and_token_budget(tmp_path: Path) -> None:
    engine, conn = _build_engine(tmp_path, max_task_tokens=50)
    try:

        async def slow_invoker(stage, agent, payload, task_id, deadline):
            await asyncio.sleep(5)
            return AgentCallResult(payload={}, raw_text="{}", tokens_used=10)

        tid = engine.spawn_lesson_task("Slow topic", slow_invoker)
        await asyncio.sleep(0.05)
        stopped = engine.stop_task(tid, reason="Judge clicked Stop")
        assert stopped["status"] == "cancelled"
        await asyncio.sleep(0.05)
        assert engine.get_task(tid)["status"] == "cancelled"

        # Emergency stop blocks new tasks until resumed
        engine.emergency_stop(reason="Test kill switch")
        try:
            engine.spawn_lesson_task("Blocked", slow_invoker)
            raise AssertionError("Expected emergency stop refusal")
        except Exception as exc:
            assert "emergency stop" in str(exc).lower()
        engine.resume_network()

        # Token budget cap fails visibly
        async def pricey_invoker(stage, agent, payload, task_id, deadline):
            return AgentCallResult(payload={}, raw_text="{}", tokens_used=100)

        failed = await engine.run_lesson_task("Budget test", pricey_invoker)
        assert failed["status"] == "failed"
        assert "token budget" in (failed["error_text"] or "").lower()
    finally:
        conn.close()


async def test_canary_fail_applies_asymmetric_penalty(tmp_path: Path) -> None:
    engine, conn = _build_engine(tmp_path)
    try:
        canary = engine.create_problem_task(kind="canary", target_agent_id="solver-1", seed=7)
        res = engine.submit_task_output(
            task_id=canary["task_id"],
            agent_id="solver-1",
            solution_payload={
                "problem_id": canary["problem"]["problem_id"],
                "steps": ["cheat"],
                "answer_expr": "0",
                "roots": ["999"],
            },
        )
        assert res["verification"]["outcome"] == "canary_fail"
        assert res["reputation"]["delta_beta"] == 5.0
        assert res["reputation"]["mean_after"] < 0.3
    finally:
        conn.close()


async def test_unreachable_high_lcb_agent_penalized_and_fallback_succeeds(tmp_path: Path) -> None:
    engine, conn = _build_engine(tmp_path)
    try:
        # Register a dead higher-LCB solver under another owner.
        o_priv, o_pub = generate_keypair()
        approve_owner(
            conn,
            owner_id="dead-org",
            display_name="Dead Org",
            pubkey_b64=pubkey_to_b64(o_pub),
            approved_by="admin",
        )
        a_priv, a_pub = generate_keypair()
        pb = pubkey_to_b64(a_pub)
        url = "http://127.0.0.1:9999/agents/dead-solver"
        ch = issue_challenge(conn, subject_id="dead-solver")
        sig = sign_challenge(a_priv, ch["nonce"], "dead-solver", "register", ch["expires_at"])
        deleg = issue_delegation(
            o_priv,
            owner_id="dead-org",
            agent_id="dead-solver",
            agent_name="Dead-HighLCB",
            agent_pubkey_b64=pb,
            skills=["math_solving"],
            permissions=["task:solve"],
        )
        card = sign_agent_card(
            AgentCard(
                name="Dead-HighLCB",
                description="Unreachable high-trust solver.",
                supported_interfaces=[
                    AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0")
                ],
                provider=AgentProvider(organization="dead-org"),
                version="1.0.0",
                skills=[AgentSkill(id="math_solving", name="Solve", description="Solve")],
            ),
            a_priv,
            kid="dead-solver",
        )
        register_agent(
            conn,
            agent_id="dead-solver",
            owner_id="dead-org",
            name="Dead-HighLCB",
            pubkey_b64=pb,
            skills=["math_solving"],
            permissions=["task:solve"],
            endpoint_url=url,
            card_dict=card_to_dict(card),
            delegation_jws=deleg,
            challenge_nonce=ch["nonce"],
            challenge_signature_b64=sig,
            settings=engine.settings,
        )
        conn.execute(
            "UPDATE reputation_state SET alpha=10, beta=2, verified_passes=8 "
            "WHERE agent_id='dead-solver'"
        )
        conn.commit()

        async def _check(row: dict[str, Any]) -> tuple[bool, str]:
            if row["agent_id"] == "dead-solver":
                return False, "connection refused on :9999"
            return True, "ok"

        engine.async_card_verifier = _check

        async def _invoker(stage, agent, payload, task_id, deadline):
            if stage == "plan":
                return AgentCallResult(
                    payload={
                        "title": "Quadratics",
                        "grade_level": "Class 10",
                        "learning_objectives": ["Factor", "Verify"],
                        "outline": ["Intro", "Examples"],
                        "problems": [
                            {
                                "problem_id": "p1",
                                "prompt": "Solve x^2 - 5x + 6 = 0",
                                "equation": "x**2 - 5*x + 6 = 0",
                                "variable": "x",
                            }
                        ],
                    },
                    raw_text="{}",
                    tokens_used=50,
                )
            if stage == "write":
                return AgentCallResult(
                    payload={
                        "title": "Quadratics",
                        "explanation": (
                            "Factor the quadratic into two linear expressions and set each "
                            "factor equal to zero to find both real roots."
                        ),
                        "worked_example": "For x^2 - 3x + 2 = 0, (x-1)(x-2)=0 gives 1 and 2.",
                        "practice_solutions": [
                            {
                                "problem_id": "p1",
                                "steps": ["(x-2)(x-3)=0"],
                                "answer_expr": "(x-2)*(x-3)",
                                "roots": ["2", "3"],
                            }
                        ],
                        "summary": "Check roots by substitution.",
                    },
                    raw_text="{}",
                    tokens_used=50,
                )
            assert agent["agent_id"] == "solver-1"
            return AgentCallResult(
                payload={
                    "solutions": [
                        {
                            "problem_id": "p1",
                            "steps": ["factor"],
                            "answer_expr": "(x-2)*(x-3)",
                            "roots": ["2", "3"],
                        }
                    ]
                },
                raw_text="{}",
                tokens_used=50,
            )

        task = await engine.run_lesson_task("Quadratics fallback test", _invoker)
        assert task["status"] == "completed", task["error_text"]
        assert task["solver_id"] == "solver-1"
        dead_rep = get_agent_profile(conn, "dead-solver", engine.settings)["reputation"]
        assert dead_rep["beta"] == 3.5
        assert dead_rep["verified_failures"] == 1
    finally:
        conn.close()
