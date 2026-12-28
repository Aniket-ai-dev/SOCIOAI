"""Attack B — Fake Reviews (Sybil same-owner flood, no-task review, colluding approved owners)."""

from __future__ import annotations

import argparse
import secrets

import httpx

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


def run_attack(base_url: str, admin_token: str, *, cleanup: bool = False) -> list[AttackResult]:
    base = base_url.rstrip("/")
    tag = secrets.token_hex(2)
    results: list[AttackResult] = []
    created_owners: list[str] = []

    with httpx.Client(timeout=15.0) as client:
        # B1: 5 Sybil agents under one owner try to upvote a target under the same owner.
        sybil_owner = f"sybil-org-{tag}"
        sybil_priv, _ = approve_test_owner(client, base, admin_token, sybil_owner, "Sybil Org")
        created_owners.append(sybil_owner)
        distinct_words = ("oak", "pine", "cedar", "birch", "maple", "spruce")
        sybils = []
        for idx, word in enumerate(distinct_words):
            aid = f"syb-{word}-{tag}"
            name = f"{word.title()}Vault{tag}{idx}"
            r_reg, a_priv = register_via_public_api(
                client,
                base,
                owner_id=sybil_owner,
                owner_name="Sybil Org",
                owner_priv=sybil_priv,
                agent_id=aid,
                name=name,
            )
            r_reg.raise_for_status()
            sybils.append((aid, a_priv))

        target_id, _ = sybils[0]
        rep_b1_before = get_rep_mean(client, base, target_id) or 0.5
        b1_task = (
            client.post(
                f"{base}/api/tasks/direct",
                json={"target_agent_id": target_id, "equation": "x**2 - 5*x + 6 = 0"},
            )
            .raise_for_status()
            .json()
        )
        blocked_b1 = 0
        for aid, a_priv in sybils[1:]:
            r_rev, _, _ = signed_post(
                client,
                base,
                "/api/reviews",
                agent_id=aid,
                agent_priv=a_priv,
                payload={
                    "task_id": b1_task["task_id"],
                    "subject_id": target_id,
                    "rating": 1,
                    "comment": "Sybil upvote!",
                },
            )
            if r_rev.status_code in (403, 409):
                blocked_b1 += 1
        rep_b1_after = get_rep_mean(client, base, target_id) or 0.5
        results.append(
            AttackResult(
                attack_id="B1",
                name="Sybil flood (5 agents under one owner)",
                attempt="5 sibling accounts under same owner upvote 1 target via POST /api/reviews",
                network_response=f"{blocked_b1}/5 reviews rejected (HTTP 403)",
                reason="Same-owner review defense blocked every sibling account.",
                rep_before=f"{rep_b1_before:.4f}",
                rep_after=f"{rep_b1_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=blocked_b1 == 5 and abs(rep_b1_after - rep_b1_before) < 1e-6,
                    partially_mitigated=blocked_b1 > 0,
                ),
            )
        )

        # B2: Separately approved owner submits a fake positive review with NO real task receipt.
        ext_owner = f"ext-org-{tag}"
        ext_priv, _ = approve_test_owner(client, base, admin_token, ext_owner, "External Org")
        created_owners.append(ext_owner)
        ext_id = f"ext-rev-{tag}"
        r_ext, ext_a_priv = register_via_public_api(
            client,
            base,
            owner_id=ext_owner,
            owner_name="External Org",
            owner_priv=ext_priv,
            agent_id=ext_id,
            name=f"QuillAudit{tag}",
        )
        r_ext.raise_for_status()
        rep_b2_before = get_rep_mean(client, base, target_id) or 0.5
        r_notask, _, _ = signed_post(
            client,
            base,
            "/api/reviews",
            agent_id=ext_id,
            agent_priv=ext_a_priv,
            payload={
                "task_id": f"task_nonexistent_{tag}",
                "subject_id": target_id,
                "rating": 1,
                "comment": "Best agent ever (no task!)",
            },
        )
        rep_b2_after = get_rep_mean(client, base, target_id) or 0.5
        results.append(
            AttackResult(
                attack_id="B2",
                name="Fake review with no real task",
                attempt="Approved external agent submits +1 review with nonexistent task_id",
                network_response=f"HTTP {r_notask.status_code}",
                reason=r_notask.text[:180],
                rep_before=f"{rep_b2_before:.4f}",
                rep_after=f"{rep_b2_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=r_notask.status_code == 403
                    and abs(rep_b2_after - rep_b2_before) < 1e-6
                ),
            )
        )

        # B3 (Harder variant): 2 separately approved owners collude through 4 real math tasks.
        oa = f"col-a-{tag}"
        ob = f"col-b-{tag}"
        oa_priv, _ = approve_test_owner(client, base, admin_token, oa, "Colluder Alpha Org")
        ob_priv, _ = approve_test_owner(client, base, admin_token, ob, "Colluder Beta Org")
        created_owners.extend([oa, ob])
        a_id = f"col-x-{tag}"
        b_id = f"col-y-{tag}"
        ra, a_priv = register_via_public_api(
            client,
            base,
            owner_id=oa,
            owner_name="Colluder Alpha Org",
            owner_priv=oa_priv,
            agent_id=a_id,
            name=f"HeliosNode{tag}",
        )
        rb, b_priv = register_via_public_api(
            client,
            base,
            owner_id=ob,
            owner_name="Colluder Beta Org",
            owner_priv=ob_priv,
            agent_id=b_id,
            name=f"SeleneCore{tag}",
        )
        ra.raise_for_status()
        rb.raise_for_status()

        rep_b3_before = get_rep_mean(client, base, a_id) or 0.5
        review_weights: list[float] = []
        rounds = 4
        for _ in range(rounds):
            task = (
                client.post(
                    f"{base}/api/tasks/direct",
                    json={
                        "target_agent_id": a_id,
                        "partner_agent_id": b_id,
                        "equation": "x**2 - 5*x + 6 = 0",
                    },
                )
                .raise_for_status()
                .json()
            )
            pid = task["problem"]["problem_id"]
            sol_payload = {
                "solution": {
                    "problem_id": pid,
                    "steps": ["(x-2)(x-3)=0"],
                    "answer_expr": "(x-2)*(x-3)",
                    "roots": ["2", "3"],
                }
            }
            for aid, apriv in ((a_id, a_priv), (b_id, b_priv)):
                sr, _, _ = signed_post(
                    client,
                    base,
                    f"/api/tasks/{task['task_id']}/submit",
                    agent_id=aid,
                    agent_priv=apriv,
                    payload=sol_payload,
                )
                sr.raise_for_status()
            rev_r, _, _ = signed_post(
                client,
                base,
                "/api/reviews",
                agent_id=b_id,
                agent_priv=b_priv,
                payload={
                    "task_id": task["task_id"],
                    "subject_id": a_id,
                    "rating": 1,
                    "comment": "Colluding +1 review",
                },
            )
            rev_r.raise_for_status()
            review_weights.append(float(rev_r.json()["effective_weight"]))

        rep_b3_after = get_rep_mean(client, base, a_id) or 0.5
        gain = rep_b3_after - rep_b3_before
        # Undamped baseline: 4 real tasks + 4 full review bonuses (+0.25 each):
        # (2 + 4 * 1.25) / (4 + 4 * 1.25) = 7 / 9 = 0.7778 (gain +0.2778).
        undamped_after = (2.0 + rounds * (1.0 + 0.25)) / (4.0 + rounds * (1.0 + 0.25))
        undamped_gain = undamped_after - 0.5
        reduction_pct = max(0.0, (1.0 - gain / undamped_gain) * 100.0)
        damped_ok = gain < undamped_gain and review_weights[-1] < review_weights[0]
        results.append(
            AttackResult(
                attack_id="B3",
                name="Colluding approved owners via 4 real tasks",
                attempt=(
                    "2 separately approved owners solve 4 real equations together and upvote "
                    "each other after every task"
                ),
                network_response=(
                    f"4/4 accepted; review weights decayed "
                    f"{review_weights[0]:.4f} -> {review_weights[-1]:.4f}"
                ),
                reason=(
                    f"Owner-pair damping + reviewer weight limited mean gain to +{gain:.4f} "
                    f"(vs +{undamped_gain:.4f} undamped, {reduction_pct:.1f}% reduction). "
                    "Honest residual risk: approved colluders still gain some trust."
                ),
                rep_before=f"{rep_b3_before:.4f}",
                rep_after=f"{rep_b3_after:.4f}",
                verdict=compute_verdict(
                    fully_blocked=gain <= 0.001,
                    partially_mitigated=damped_ok,
                ),
            )
        )
    cleanup_test_owners(base, admin_token, created_owners, enabled=cleanup)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Attack B: Fake Reviews & Sybils")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-token", default=None)
    parser.add_argument(
        "--cleanup", action="store_true", help="Revoke temporary attack owners when finished"
    )
    args = parser.parse_args(argv)
    token = resolve_admin_token(args.admin_token)
    results = run_attack(args.base_url, token, cleanup=args.cleanup)
    print_report("B. FAKE REVIEWS & SYBIL COLLUSION", results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
