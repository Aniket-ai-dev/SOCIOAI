"""CLI entry points for AgentNet (model discovery, SDK inspection, live demo)."""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx
from dotenv import load_dotenv


def _load_env() -> None:
    load_dotenv(".env", override=False)
    load_dotenv(".env.local", override=True)


def _cmd_list_models(_args: argparse.Namespace) -> int:
    """List Gemini models available to GEMINI_API_KEY without printing the key."""
    _load_env()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: GEMINI_API_KEY is missing or empty in environment / .env.", file=sys.stderr)
        print("Copy .env.example to .env and set GEMINI_API_KEY, then re-run.", file=sys.stderr)
        return 2

    from google import genai

    client = genai.Client(api_key=api_key)
    models = list(client.models.list())
    flash_candidates: list[str] = []
    all_gen: list[str] = []
    for model in models:
        name = getattr(model, "name", "") or ""
        actions = getattr(model, "supported_actions", None) or []
        supports_gen = (not actions) or ("generateContent" in actions)
        if supports_gen:
            all_gen.append(name)
            if "flash" in name.lower():
                flash_candidates.append(name)

    print(f"Total generateContent-capable models: {len(all_gen)}")
    print("\nFlash candidates:")
    for name in sorted(flash_candidates):
        print(f"  - {name}")
    if not flash_candidates:
        print("  (none matched 'flash'; showing first 20 models)")
        for name in sorted(all_gen)[:20]:
            print(f"  - {name}")
    return 0


def _cmd_inspect_sdk(_args: argparse.Namespace) -> int:
    """Print exact installed versions and key A2A/ADK symbols to avoid stale assumptions."""
    import importlib.metadata
    import inspect

    pkgs = (
        "google-adk",
        "a2a-sdk",
        "google-genai",
        "rfc8785",
        "cryptography",
        "sympy",
        "fastapi",
    )
    for pkg in pkgs:
        print(f"{pkg}=={importlib.metadata.version(pkg)}")

    from a2a.types import AgentCard, AgentCardSignature, AgentInterface, AgentProvider, AgentSkill

    print("\nAgentCard fields:")
    for label, cls in (
        ("AgentCard", AgentCard),
        ("AgentCardSignature", AgentCardSignature),
        ("AgentInterface", AgentInterface),
        ("AgentProvider", AgentProvider),
        ("AgentSkill", AgentSkill),
    ):
        if hasattr(cls, "DESCRIPTOR"):
            fields = [f.name for f in cls.DESCRIPTOR.fields]
            print(f"  {label} (protobuf): {fields}")
        elif hasattr(cls, "model_fields"):
            fields = list(cls.model_fields.keys())
            print(f"  {label} (pydantic): {fields}")
        else:
            print(f"  {label}: {type(cls)}")

    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    print(f"\nto_a2a signature: {inspect.signature(to_a2a)}")
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    """Run one real 3-agent collaborative lesson task against the running AgentNet server."""
    base = args.base_url.rstrip("/")
    print(f"Launching 3-agent collaborative task on {base}")
    print(f"Topic: {args.topic}\n")
    with httpx.Client(timeout=180.0) as client:
        before = {
            a["agent_id"]: a["reputation"]["mean"]
            for a in client.get(f"{base}/api/agents").raise_for_status().json()
        }
        resp = client.post(
            f"{base}/api/tasks",
            params={"wait": "true"},
            json={"topic": args.topic, "risk": "high"},
        )
        if resp.status_code != 200:
            print(f"ERROR HTTP {resp.status_code}: {resp.text}", file=sys.stderr)
            return 1
        task = resp.json()
        after = {
            a["agent_id"]: a["reputation"]["mean"]
            for a in client.get(f"{base}/api/agents").raise_for_status().json()
        }
        decisions = (
            client.get(f"{base}/api/decisions", params={"task_id": task["task_id"]})
            .raise_for_status()
            .json()
        )
        audit = client.get(f"{base}/api/audit/verify").raise_for_status().json()

    print(f"Task ID   : {task['task_id']}")
    print(f"Status    : {task['status']}")
    print(f"Steps     : {task['steps_used']} | Tokens used: {task['tokens_used']}")
    if task.get("error_text"):
        print(f"Error     : {task['error_text']}")
    print("\nDiscovery decisions:")
    for dec in reversed(decisions):
        print(f"  [{dec['stage']}] mode={dec['mode']} selected={dec['selected_agent_id']}")
        print(f"    reason: {dec['reason']}")
    print("\nReputation before -> after:")
    for aid in sorted(after):
        print(f"  {aid}: {before.get(aid, 0.5):.4f} -> {after[aid]:.4f}")
    ver = (task.get("result") or {}).get("verification")
    if ver:
        print("\nSymPy Verification:")
        print(json.dumps(ver, indent=2))
    print(f"\nSigned receipts: {[r['receipt_id'] for r in task.get('receipts', [])]}")
    print(f"Audit chain ok : {audit['ok']} ({audit['count']} entries)")
    return 0 if task["status"] == "completed" else 1


def _cmd_generate_vercel_keys(args: argparse.Namespace) -> int:
    """Write a JSON bundle of Ed25519 PKCS8 PEM keys for AGENTNET_KEYS_JSON (never printed)."""
    from pathlib import Path

    from cryptography.hazmat.primitives import serialization

    from agentnet.agents.roster import DEFAULT_SPECS
    from agentnet.identity import generate_keypair

    out_path = Path(args.out)
    names = ["server"]
    for spec in DEFAULT_SPECS:
        names.append(f"owner_{spec.owner_id}")
        names.append(f"agent_{spec.agent_id}")

    bundle: dict[str, str] = {}
    for name in names:
        priv, _ = generate_keypair()
        bundle[name] = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")

    out_path.write_text(json.dumps(bundle), encoding="utf-8")
    print(f"Wrote {len(bundle)} Ed25519 keys to {out_path} (key names only: {', '.join(names)})")
    print(
        "Upload securely via: "
        f"vercel env add AGENTNET_KEYS_JSON production --type secret < {out_path}"
    )
    print("Then delete the local file immediately. Never commit it to git.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentnet", description="AgentNet command-line interface")
    sub = parser.add_subparsers(dest="command", required=True)

    p_models = sub.add_parser("list-models", help="List Gemini models available to GEMINI_API_KEY")
    p_models.set_defaults(func=_cmd_list_models)

    p_sdk = sub.add_parser("inspect-sdk", help="Inspect installed ADK and A2A 1.x types")
    p_sdk.set_defaults(func=_cmd_inspect_sdk)

    p_demo = sub.add_parser("demo", help="Run the 3-agent collaborative lesson task")
    p_demo.add_argument("--base-url", default="http://127.0.0.1:8000")
    p_demo.add_argument(
        "--topic",
        default="Quadratic Equations for Class 10: solving by factoring and verifying roots",
    )
    p_demo.set_defaults(func=_cmd_demo)

    p_keys = sub.add_parser(
        "generate-vercel-keys",
        help="Generate gitignored AGENTNET_KEYS_JSON bundle for Vercel Secret env vars",
    )
    p_keys.add_argument("--out", default=".vercel-keys.json")
    p_keys.set_defaults(func=_cmd_generate_vercel_keys)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
