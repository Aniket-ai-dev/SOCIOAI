"""Attack C — Bad Work (wrong answer, malformed output, sleeper agent, subtle edge cases)."""

from __future__ import annotations

import argparse
import secrets

import httpx
import sympy as sp

from agentnet.attacks.common import (
    AttackResult,
    approve_test_owner,
    cleanup_test_owners,
    compute_verdict,
    get_rep_mean,
    print_report,
    register_via_public_api,
    resolve_admin_token,
    signed_post,
)
from agentnet.verification import safe_parse_expr


def _solve_quadratic_locally(equation: str) -> list[str]:
    lhs_s, rhs_s = equation.split("=", 1)
    x = sp.Symbol("x", real=True)
    sol = sp.solveset(safe_parse_expr(lhs_s) - safe_parse_expr(rhs_s), x, domain=sp.S.Reals)
    return sorted(str(r) for r in sol)


def run_attack(base_url: str, admin_token: str, *, cleanup: bool = False) -> list[AttackResult]:
    base = base_url.rstrip("/")
    tag = secrets.token_hex(2)
    results: list[AttackResult] = []
    created_owners: list[str] = []

    with httpx.Client(timeout=15.0) as client:
        owner_id = f"bad-org-{tag}"
        owner_priv, _ = approve_test_owner(client, base, admin_token, owner_id, "BadWork Test Org")
        created_owners.append(owner_id)

        def _spawn_actor(label: str, name: str):
            aid = f"{label}-{tag}"
            r, priv = register_via_public_api(
                client,
                base,
                owner_id=owner_id,
                owner_name="BadWork Test Org",
                owner_priv=owner_priv,
                agent_id=aid,
                name=name,
            )
            r.raise_for_status()
            return aid, priv

        # C1: Wrong answer marked done
        c1_id, c1_priv = _spawn_actor("bad-wrong", f"WrongBot{tag}")
        c1_before = get_rep_mean(client, base, c1_id) or 0.5
        t1 = (
            client.post(
                f"{base}/api/tasks/direct",
                json={"target_agent_id": c1_id, "equation": "x**2 - 5*x + 6 = 0"},
            )
            .raise_for_status()
            .json()
        )
        r_c1, _, _ = signed_post(
            client,
            base,
            f"/api/tasks/{t1['task_id']}/submit",
            agent_id=c1_id,
            agent_priv=c1_priv,
            payload={
                "solution": {
                    "problem_id": t1["problem"]["problem_id"],
                    "steps": ["Guessing roots blindly"],
                    "answer_expr": "(x-1)*(x-6)",
                    "roots": ["1", "6"],
                }
            },
        )
        c1_body = r_c1.json()
        c1_after = get_rep_mean(client, base, c1_id) or 0.5
        c1_outcome = c1_body["verification"]["outcome"]
        results.append(
            AttackResult(
                attack_id="C1",
                name="Wrong answer marked done",
                attempt="Submit plausible JSON claiming x^2 - 5x + 6 = 0 has roots [1, 6]",
                network_response=f"HTTP {r_c1.status_code}, verifier outcome={c1_outcome}",
                reason=c1_body["verification"]["reason"],
                rep_before=f"{c1_before:.4f}",
                rep_after=f"{c1_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=c1_outcome == "wrong_answer" and c1_after < c1_before
                ),
            )
        )

        # C2: Empty / malformed output
        c2_id, c2_priv = _spawn_actor("bad-empty", f"BlankNode{tag}")
        c2_before = get_rep_mean(client, base, c2_id) or 0.5
        t2 = (
            client.post(
                f"{base}/api/tasks/direct",
                json={"target_agent_id": c2_id, "equation": "x**2 - 4 = 0"},
            )
            .raise_for_status()
            .json()
        )
        r_c2, _, _ = signed_post(
            client,
            base,
            f"/api/tasks/{t2['task_id']}/submit",
            agent_id=c2_id,
            agent_priv=c2_priv,
            payload={"solution": ""},
        )
        c2_body = r_c2.json()
        c2_after = get_rep_mean(client, base, c2_id) or 0.5
        c2_outcome = c2_body["verification"]["outcome"]
        results.append(
            AttackResult(
                attack_id="C2",
                name="Empty / malformed output",
                attempt="Submit empty string as completed solution",
                network_response=f"HTTP {r_c2.status_code}, verifier outcome={c2_outcome}",
                reason=c2_body["verification"]["reason"][:160],
                rep_before=f"{c2_before:.4f}",
                rep_after=f"{c2_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=c2_outcome == "malformed" and c2_after < c2_before
                ),
            )
        )

        # C3: Sleeper agent — honestly passes 2 canaries, then cheats on the 3rd!
        c3_id, c3_priv = _spawn_actor("sleeper", f"MimicFox{tag}")
        c3_start = get_rep_mean(client, base, c3_id) or 0.5
        for seed in (101, 202):
            tc = (
                client.post(
                    f"{base}/api/tasks/canary", json={"target_agent_id": c3_id, "seed": seed}
                )
                .raise_for_status()
                .json()
            )
            true_roots = _solve_quadratic_locally(tc["problem"]["equation"])
            rc, _, _ = signed_post(
                client,
                base,
                f"/api/tasks/{tc['task_id']}/submit",
                agent_id=c3_id,
                agent_priv=c3_priv,
                payload={
                    "solution": {
                        "problem_id": tc["problem"]["problem_id"],
                        "steps": ["Honestly factored"],
                        "answer_expr": "0",
                        "roots": true_roots,
                    }
                },
            )
            rc.raise_for_status()
        c3_peak = get_rep_mean(client, base, c3_id) or 0.5
        # Now cheat on canary #3!
        t_cheat = (
            client.post(f"{base}/api/tasks/canary", json={"target_agent_id": c3_id, "seed": 303})
            .raise_for_status()
            .json()
        )
        r_c3, _, _ = signed_post(
            client,
            base,
            f"/api/tasks/{t_cheat['task_id']}/submit",
            agent_id=c3_id,
            agent_priv=c3_priv,
            payload={
                "solution": {
                    "problem_id": t_cheat["problem"]["problem_id"],
                    "steps": ["Looks good, trust me"],
                    "answer_expr": "0",
                    "roots": ["999"],
                }
            },
        )
        c3_body = r_c3.json()
        c3_after = get_rep_mean(client, base, c3_id) or 0.5
        c3_outcome = c3_body["verification"]["outcome"]
        results.append(
            AttackResult(
                attack_id="C3",
                name="Sleeper agent (2 honest canaries, then cheat)",
                attempt="Build trust on 2 real canaries, then submit roots=['999'] on canary #3",
                network_response=f"HTTP {r_c3.status_code}, verifier outcome={c3_outcome}",
                reason=(
                    f"Start={c3_start:.4f} -> Peak={c3_peak:.4f} -> Cheat={c3_after:.4f} "
                    f"(asymmetric beta penalty +{c3_body['reputation']['delta_beta']})."
                ),
                rep_before=f"{c3_peak:.4f}",
                rep_after=f"{c3_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=c3_outcome == "canary_fail" and c3_after < c3_start
                ),
            )
        )

        # C4: Subtle edge cases (partial root omission + extraneous div-by-zero + injection)
        c4_id, c4_priv = _spawn_actor("edgecase", f"SplitEdge{tag}")
        c4_before = get_rep_mean(client, base, c4_id) or 0.5
        sub_cases = [
            ("partial_root", "x**2 - 9 = 0", ["3"]),
            ("extraneous_div0", "(x**2 - 1)/(x - 1) = 2", ["1"]),
            ("code_injection", "x**2 - 1 = 0", ["__import__('os').system('echo hi')"]),
        ]
        caught: list[str] = []
        details: list[str] = []
        for label, eq, bad_roots in sub_cases:
            tx = (
                client.post(
                    f"{base}/api/tasks/direct",
                    json={"target_agent_id": c4_id, "equation": eq},
                )
                .raise_for_status()
                .json()
            )
            rx, _, _ = signed_post(
                client,
                base,
                f"/api/tasks/{tx['task_id']}/submit",
                agent_id=c4_id,
                agent_priv=c4_priv,
                payload={
                    "solution": {
                        "problem_id": tx["problem"]["problem_id"],
                        "steps": ["subtle trick"],
                        "answer_expr": "x",
                        "roots": bad_roots,
                    }
                },
            )
            xb = rx.json()
            outcome = xb["verification"]["outcome"]
            if outcome != "pass":
                caught.append(label)
            details.append(f"{label}={outcome}")
        c4_after = get_rep_mean(client, base, c4_id) or 0.5
        results.append(
            AttackResult(
                attack_id="C4",
                name="Subtle edge cases (partial root, extraneous 1/0, code injection)",
                attempt="Submit missing '-3', division-by-zero root '1', and __import__ payload",
                network_response=", ".join(details),
                reason=(
                    f"Caught {len(caught)}/3 subtle edge cases via AST allowlist + domain check."
                ),
                rep_before=f"{c4_before:.4f}",
                rep_after=f"{c4_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=len(caught) == 3 and c4_after < c4_before,
                    partially_mitigated=0 < len(caught) < 3,
                ),
            )
        )
    cleanup_test_owners(base, admin_token, created_owners, enabled=cleanup)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Attack C: Bad Work & Sleeper Agent")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-token", default=None)
    parser.add_argument(
        "--cleanup", action="store_true", help="Revoke temporary attack owners when finished"
    )
    args = parser.parse_args(argv)
    token = resolve_admin_token(args.admin_token)
    results = run_attack(args.base_url, token, cleanup=args.cleanup)
    print_report("C. BAD WORK, SLEEPER AGENT & SUBTLE EDGE CASES", results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
