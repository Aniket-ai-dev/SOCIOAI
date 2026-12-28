"""Isolated ephemeral attack simulation sandbox.

Never targets the live/production database, PUBLIC_BASE_URL, or external systems.
Spins up a fresh temporary SQLite DB, temporary Ed25519 keys, and an ephemeral
random ADMIN_TOKEN on a loopback OS-assigned port, runs the real unmodified attack
script logic against that sandbox, persists only the structured report if requested,
and deletes all temporary state in finally.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import socket
import tempfile
import threading
import time
from io import StringIO
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from agentnet.attacks import bad_work, fake_reviews, impersonation
from agentnet.attacks.common import UNCOVERED_THREATS, AttackResult
from agentnet.config import Settings

SCENARIO_RUNNERS = {
    "impersonation": ("A. IMPERSONATION", impersonation.run_attack),
    "fake_reviews": ("B. FAKE REVIEWS & SYBIL COLLUSION", fake_reviews.run_attack),
    "bad_work": ("C. BAD WORK, SLEEPER AGENT & SUBTLE EDGE CASES", bad_work.run_attack),
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _format_text_report(title: str, results: list[AttackResult]) -> str:
    buf = StringIO()
    buf.write("=" * 78 + "\n")
    buf.write(f"ISOLATED SANDBOX ATTACK REPORT: {title}\n")
    buf.write("Environment: EPHEMERAL TEMP SQLITE DB (production data untouched)\n")
    buf.write("=" * 78 + "\n")
    for r in results:
        buf.write(f"\n[{r.attack_id}] {r.name}\n")
        buf.write(f"  Attempt          : {r.attempt}\n")
        buf.write(f"  Network response : {r.network_response}\n")
        buf.write(f"  Reason           : {r.reason}\n")
        buf.write(f"  Rep before/after : {r.rep_before} -> {r.rep_after}\n")
        buf.write(f"  Computed result  : {r.verdict}\n")
    buf.write("\n" + "-" * 78 + "\n")
    buf.write("Explicitly Uncovered Threats:\n")
    for item in UNCOVERED_THREATS:
        buf.write(f"  - {item}\n")
    buf.write("=" * 78 + "\n")
    return buf.getvalue()


def _overall_verdict(results: list[AttackResult]) -> str:
    if not results:
        return "ERROR"
    verdicts = {r.verdict for r in results}
    if verdicts == {"BLOCKED"}:
        return "BLOCKED"
    if "GOT THROUGH" in verdicts:
        return "SUCCESS"
    if "PARTLY BLOCKED" in verdicts:
        return "PARTIAL"
    return "ERROR"


def _run_sandbox_sync(scenario: str) -> dict[str, Any]:
    if scenario not in SCENARIO_RUNNERS:
        raise ValueError(f"Unsupported attack scenario: {scenario!r}")
    title, runner = SCENARIO_RUNNERS[scenario]

    # Import lazily to avoid circular imports with dashboard/app factory.
    from agentnet.dashboard.app import create_app

    with tempfile.TemporaryDirectory(
        prefix="socioai_sandbox_", ignore_cleanup_errors=True
    ) as tmp_dir:
        tmp_path = Path(tmp_dir)
        port = _find_free_port()
        sandbox_url = f"http://127.0.0.1:{port}"
        sandbox_token = f"sandbox-{secrets.token_urlsafe(24)}"
        sandbox_settings = Settings(
            app_env="development",
            db_path=tmp_path / "sandbox.db",
            database_url="",  # Strictly ephemeral local SQLite — never Neon/production DB!
            keys_dir=tmp_path / "keys",
            agentnet_keys_json="",  # Fresh ephemeral Ed25519 keys per simulation
            admin_token=sandbox_token,
            gemini_api_key="",  # Zero external Gemini quota calls
            gemini_model="",
            public_base_url=sandbox_url,
            public_app_url=sandbox_url,
            is_serverless=False,
            dev_auth_enabled=False,
            allow_loopback_agent_cards=True,  # Needed for A4 local tampered card server
            rate_limit_write_per_ip_per_min=500,
            rate_limit_tasks_per_ip=500,
            rate_limit_global_daily=500,
        )
        sandbox_app = create_app(sandbox_settings)
        uv_config = uvicorn.Config(
            sandbox_app,
            host="127.0.0.1",
            port=port,
            log_level="error",
            access_log=False,
        )
        server = uvicorn.Server(uv_config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10.0
            ready = False
            while time.monotonic() < deadline:
                try:
                    with httpx.Client(timeout=1.0) as probe:
                        if probe.get(f"{sandbox_url}/api/health").status_code == 200:
                            ready = True
                            break
                except httpx.HTTPError:
                    time.sleep(0.05)
            if not ready:
                raise RuntimeError("Isolated simulation server failed to become ready in 10s.")

            raw_results: list[AttackResult] = runner(sandbox_url, sandbox_token, cleanup=True)
            results_dicts = [
                {
                    "attack_id": r.attack_id,
                    "name": r.name,
                    "attempt": r.attempt,
                    "network_response": r.network_response,
                    "reason": r.reason,
                    "rep_before": r.rep_before,
                    "rep_after": r.rep_after,
                    "verdict": r.verdict,
                }
                for r in raw_results
            ]
            overall = _overall_verdict(raw_results)
            return {
                "attack": scenario,
                "environment_label": "ISOLATED_SANDBOX",
                "overall_verdict": overall,
                "exit_code": 0,
                "results": results_dicts,
                "output": _format_text_report(title, raw_results),
                "results_json": json.dumps(results_dicts),
            }
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)


async def run_isolated_simulation(scenario: str) -> dict[str, Any]:
    """Run an attack scenario inside a throwaway ephemeral sandbox without blocking the loop."""
    return await asyncio.to_thread(_run_sandbox_sync, scenario)
