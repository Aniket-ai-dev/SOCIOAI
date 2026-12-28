"""Real end-to-end test invoking live Gemini ADK/A2A 1.0 agents over loopback HTTP."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from agentnet.config import load_env_files


@pytest.mark.e2e
def test_real_three_agent_gemini_a2a_collaboration(tmp_path: Path) -> None:
    load_env_files()
    if not os.getenv("GEMINI_API_KEY") or not os.getenv("GEMINI_MODEL"):
        pytest.skip("GEMINI_API_KEY and GEMINI_MODEL must be set to run live E2E test.")

    port = 8777
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["DB_PATH"] = str(tmp_path / "e2e.db")
    env["KEYS_DIR"] = str(tmp_path / "keys")
    env["ADMIN_TOKEN"] = "e2e-ephemeral-token"
    env["PUBLIC_BASE_URL"] = base_url

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "agentnet.dashboard.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready = False
        with httpx.Client(timeout=5.0) as probe:
            for _ in range(40):
                time.sleep(0.3)
                try:
                    if probe.get(f"{base_url}/api/health").status_code == 200:
                        ready = True
                        break
                except httpx.HTTPError:
                    pass
        assert ready, "E2E uvicorn server did not become ready."

        with httpx.Client(timeout=180.0) as client:
            before = {
                a["agent_id"]: a["reputation"]["mean"]
                for a in client.get(f"{base_url}/api/agents").raise_for_status().json()
            }
            assert all(val == 0.5 for val in before.values())

            resp = client.post(
                f"{base_url}/api/tasks",
                params={"wait": "true"},
                json={
                    "topic": "Quadratic Equations for Class 10: solving by factoring and verifying",
                    "risk": "high",
                },
            )
            assert resp.status_code == 200, resp.text
            task = resp.json()
            print("\nE2E task summary:", task["task_id"], task["status"], task["tokens_used"])
            if task.get("error_text"):
                print("E2E error_text:", task["error_text"])
            assert task["status"] == "completed", f"Task failed: {task.get('error_text')}"
            assert task["tokens_used"] > 0
            assert len(task["receipts"]) == 3

            after = {
                a["agent_id"]: a["reputation"]["mean"]
                for a in client.get(f"{base_url}/api/agents").raise_for_status().json()
            }
            for aid in ("planner-alpha", "writer-beta", "solver-gamma"):
                assert after[aid] > before[aid], (
                    f"{aid} rep did not rise: {before[aid]} -> {after[aid]}"
                )

            decisions = (
                client.get(f"{base_url}/api/decisions", params={"task_id": task["task_id"]})
                .raise_for_status()
                .json()
            )
            assert len(decisions) == 3

            audit = client.get(f"{base_url}/api/audit/verify").raise_for_status().json()
            assert audit["ok"] is True
            assert audit["count"] >= 10
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
