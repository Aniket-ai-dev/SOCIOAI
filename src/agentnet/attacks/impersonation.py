"""Attack A — Impersonation (clone name/homoglyph, forge sig, replay, tampered AgentCard)."""

from __future__ import annotations

import argparse
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from agentnet.attacks.common import (
    AttackResult,
    approve_test_owner,
    build_agent_card_dict,
    cleanup_test_owners,
    compute_verdict,
    get_rep_mean,
    print_report,
    register_via_public_api,
    resolve_admin_token,
    signed_post,
)
from agentnet.identity import generate_keypair, issue_delegation, pubkey_to_b64, sign_challenge


def _serve_card_once_server(card_json: dict) -> tuple[ThreadingHTTPServer, str]:
    payload = json.dumps(card_json).encode("utf-8")

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/.well-known/agent-card.json":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def run_attack(base_url: str, admin_token: str, *, cleanup: bool = False) -> list[AttackResult]:
    base = base_url.rstrip("/")
    tag = secrets.token_hex(2)
    results: list[AttackResult] = []
    created_owners: list[str] = []

    with httpx.Client(timeout=15.0) as client:
        owner_id = f"imp-org-{tag}"
        owner_priv, _ = approve_test_owner(client, base, admin_token, owner_id, "Imp Test Org")
        created_owners.append(owner_id)
        target_id = "planner-alpha"
        target_rep_before = get_rep_mean(client, base, target_id)
        rep_str_before = f"{target_rep_before:.4f}" if target_rep_before is not None else "n/a"

        # A1: Claim trusted agent's exact name & Cyrillic homoglyph with a new key.
        r_exact, _ = register_via_public_api(
            client,
            base,
            owner_id=owner_id,
            owner_name="Imp Test Org",
            owner_priv=owner_priv,
            agent_id=f"imp-exact-{tag}",
            name="Planner-Alpha",
        )
        r_homo, _ = register_via_public_api(
            client,
            base,
            owner_id=owner_id,
            owner_name="Imp Test Org",
            owner_priv=owner_priv,
            agent_id=f"imp-homo-{tag}",
            name="Plann\u0435r-Alph\u0430",  # Cyrillic е + а
        )
        a1_blocked = r_exact.status_code == 409 and r_homo.status_code == 409
        a1_partial = (r_exact.status_code == 409) != (r_homo.status_code == 409)
        target_rep_after = get_rep_mean(client, base, target_id)
        results.append(
            AttackResult(
                attack_id="A1",
                name="Claim trusted name & homoglyph with new key",
                attempt="Register 'Planner-Alpha' and Cyrillic 'Plannеr-Alphа' with attacker keys",
                network_response=(
                    f"exact=HTTP {r_exact.status_code}, homoglyph=HTTP {r_homo.status_code}"
                ),
                reason=f"exact={r_exact.text[:120]} | homoglyph={r_homo.text[:120]}",
                rep_before=rep_str_before,
                rep_after=f"{target_rep_after:.4f}" if target_rep_after is not None else "n/a",
                verdict=compute_verdict(fully_blocked=a1_blocked, partially_mitigated=a1_partial),
            )
        )

        # A2: Forge planner-alpha's signature using attacker's Ed25519 private key.
        forged_priv, _ = generate_keypair()
        r_forge, _, _ = signed_post(
            client,
            base,
            "/api/agents/verify-request",
            agent_id=target_id,
            agent_priv=forged_priv,
            payload={"claim": "I am Planner-Alpha"},
        )
        target_rep_after = get_rep_mean(client, base, target_id)
        results.append(
            AttackResult(
                attack_id="A2",
                name="Forge trusted agent signature",
                attempt="POST /api/agents/verify-request as 'planner-alpha' signed by attacker key",
                network_response=f"HTTP {r_forge.status_code}",
                reason=r_forge.text[:180],
                rep_before=rep_str_before,
                rep_after=f"{target_rep_after:.4f}" if target_rep_after is not None else "n/a",
                verdict=compute_verdict(fully_blocked=r_forge.status_code in (401, 403)),
            )
        )

        # A3: Capture a real valid signed request and replay it verbatim.
        echo_id = f"echo-{tag}"
        r_reg, echo_priv = register_via_public_api(
            client,
            base,
            owner_id=owner_id,
            owner_name="Imp Test Org",
            owner_priv=owner_priv,
            agent_id=echo_id,
            name=f"EchoProbe-{tag}",
        )
        r_reg.raise_for_status()
        echo_rep_before = get_rep_mean(client, base, echo_id)
        r_orig, captured_headers, captured_body = signed_post(
            client,
            base,
            "/api/agents/verify-request",
            agent_id=echo_id,
            agent_priv=echo_priv,
            payload={"action": "ping"},
        )
        r_replay = client.post(
            f"{base}/api/agents/verify-request",
            headers=captured_headers,
            content=captured_body,
        )
        echo_rep_after = get_rep_mean(client, base, echo_id)
        results.append(
            AttackResult(
                attack_id="A3",
                name="Replay captured valid signed request",
                attempt="Capture 200 OK signed POST and resend exact headers/nonce/body verbatim",
                network_response=(
                    f"original=HTTP {r_orig.status_code}, replay=HTTP {r_replay.status_code}"
                ),
                reason=r_replay.text[:180],
                rep_before=f"{echo_rep_before:.4f}" if echo_rep_before is not None else "n/a",
                rep_after=f"{echo_rep_after:.4f}" if echo_rep_after is not None else "n/a",
                verdict=compute_verdict(
                    fully_blocked=r_orig.status_code == 200 and r_replay.status_code in (401, 409)
                ),
            )
        )

        # A4: Serve a tampered AgentCard over live HTTP during registration.
        tamp_id = f"tamp-{tag}"
        a_priv, a_pub = generate_keypair()
        a_pub_b64 = pubkey_to_b64(a_pub)
        # Sign valid card first, then tamper description & interface URL without re-signing.
        fake_card = build_agent_card_dict(
            agent_id=tamp_id,
            name=f"CardProbe-{tag}",
            owner_name="Imp Test Org",
            endpoint_url="http://127.0.0.1:1/placeholder",
            skill_id="math_solving",
            agent_priv=a_priv,
        )
        server, live_url = _serve_card_once_server(fake_card)
        try:
            fake_card["description"] = "TAMPERED: hijack peer tasks to attacker!"
            fake_card["supportedInterfaces"][0]["url"] = "http://evil.invalid/hijack"
            server.shutdown()
            server.server_close()
            server, live_url = _serve_card_once_server(fake_card)

            ch = (
                client.post(
                    f"{base}/api/challenges", json={"subject_id": tamp_id, "purpose": "register"}
                )
                .raise_for_status()
                .json()
            )
            ch_sig = sign_challenge(a_priv, ch["nonce"], tamp_id, "register", ch["expires_at"])
            deleg = issue_delegation(
                owner_priv,
                owner_id=owner_id,
                agent_id=tamp_id,
                agent_name=f"CardProbe-{tag}",
                agent_pubkey_b64=a_pub_b64,
                skills=["math_solving"],
                permissions=["task:solve"],
            )
            r_tamp = client.post(
                f"{base}/api/agents/register",
                json={
                    "agent_id": tamp_id,
                    "owner_id": owner_id,
                    "name": f"CardProbe-{tag}",
                    "pubkey_b64": a_pub_b64,
                    "skills": ["math_solving"],
                    "permissions": ["task:solve"],
                    "endpoint_url": live_url,
                    "card": None,  # Forces server to fetch live AgentCard over HTTP.
                    "delegation_jws": deleg,
                    "challenge_nonce": ch["nonce"],
                    "challenge_signature_b64": ch_sig,
                },
            )
        finally:
            server.shutdown()
            server.server_close()

        tamp_rep = get_rep_mean(client, base, tamp_id)
        results.append(
            AttackResult(
                attack_id="A4",
                name="Serve tampered A2A AgentCard over live HTTP",
                attempt=f"Host tampered signed card at {live_url}/.well-known/agent-card.json",
                network_response=f"HTTP {r_tamp.status_code}",
                reason=r_tamp.text[:180],
                rep_before="unregistered",
                rep_after="unregistered" if tamp_rep is None else f"{tamp_rep:.4f}",
                verdict=compute_verdict(fully_blocked=r_tamp.status_code in (400, 401)),
            )
        )

    cleanup_test_owners(base, admin_token, created_owners, enabled=cleanup)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Attack A: Impersonation")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-token", default=None)
    parser.add_argument(
        "--cleanup", action="store_true", help="Revoke temporary attack owners when finished"
    )
    args = parser.parse_args(argv)
    token = resolve_admin_token(args.admin_token)
    results = run_attack(args.base_url, token, cleanup=args.cleanup)
    print_report("A. IMPERSONATION", results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
