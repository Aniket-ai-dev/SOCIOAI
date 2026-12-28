"""Shared Google ADK 2.x + A2A 1.0 helpers, signed Agent Cards, token tracking, and backoff."""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    Message,
    Part,
    Role,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.protobuf.json_format import MessageToDict, ParseDict
from starlette.applications import Starlette

from agentnet.config import Settings
from agentnet.identity import (
    IdentityError,
    card_from_dict,
    pubkey_from_b64,
    sign_agent_card,
    verify_agent_card,
)
from agentnet.tasks import AgentCallResult

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_TRANSIENT_HINTS = (
    "429",
    "503",
    "504",
    "resource_exhausted",
    "rate limit",
    "quota",
    "unavailable",
    "deadline_exceeded",
    "temporarily",
    "overloaded",
)


@dataclass(frozen=True)
class AgentSpec:
    agent_id: str
    owner_id: str
    owner_display_name: str
    name: str
    description: str
    skill_id: str
    skill_name: str
    skill_description: str
    tags: tuple[str, ...]
    permissions: tuple[str, ...]
    instruction: str


class TokenLedger:
    """Thread-safe accumulator of real Gemini token counts captured via ADK callbacks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._totals: dict[str, int] = {}

    def add(self, agent_id: str, tokens: int) -> None:
        if tokens <= 0:
            return
        with self._lock:
            self._totals[agent_id] = self._totals.get(agent_id, 0) + tokens

    def total(self, agent_id: str) -> int:
        with self._lock:
            return self._totals.get(agent_id, 0)


def ensure_gemini_env(settings: Settings) -> str:
    """Validate GEMINI_API_KEY and GEMINI_MODEL are set (never fall back to a hardcoded model)."""
    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is missing. Set it in .env or .env.local (see .env.example)."
        )
    if not settings.gemini_model:
        raise RuntimeError(
            "GEMINI_MODEL is missing. Run `uv run python -m agentnet.cli list-models` "
            "and set GEMINI_MODEL (e.g. gemini-3.5-flash-lite) in .env or .env.local."
        )
    os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
    return settings.gemini_model


def extract_json_object(raw_text: str) -> dict[str, Any] | str:
    """Parse JSON from an LLM response (stripping optional markdown fences); else return raw."""
    text = (raw_text or "").strip()
    if not text:
        return ""
    match = _FENCE_RE.match(text)
    if match:
        text = match.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Fallback: locate first '{' ... last '}' substring cleanly.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return raw_text


def build_signed_agent_card(
    spec: AgentSpec,
    *,
    rpc_url: str,
    agent_private_key: Ed25519PrivateKey,
    provider_url: str,
) -> AgentCard:
    """Construct and EdDSA-JWS-sign an A2A 1.0 AgentCard."""
    unsigned = AgentCard(
        name=spec.name,
        description=spec.description,
        supported_interfaces=[
            AgentInterface(
                url=rpc_url.rstrip("/"),
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
        provider=AgentProvider(organization=spec.owner_display_name, url=provider_url),
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["application/json", "text/plain"],
        skills=[
            AgentSkill(
                id=spec.skill_id,
                name=spec.skill_name,
                description=spec.skill_description,
                tags=list(spec.tags),
            )
        ],
    )
    return sign_agent_card(unsigned, agent_private_key, kid=spec.agent_id)


def _make_token_callback(agent_id: str, ledger: TokenLedger) -> Callable[..., Any]:
    def _after_model_callback(callback_context: Any, llm_response: Any) -> Any:
        del callback_context
        usage = getattr(llm_response, "usage_metadata", None)
        if usage is not None:
            total = getattr(usage, "total_token_count", None) or 0
            ledger.add(agent_id, int(total))
        return None

    return _after_model_callback


def build_adk_a2a_app(
    spec: AgentSpec,
    *,
    model_name: str,
    agent_card: AgentCard,
    token_ledger: TokenLedger,
) -> tuple[Starlette, LlmAgent, Runner]:
    """Create a real Google ADK LlmAgent, Runner, and A2A 1.0 Starlette ASGI sub-app."""
    # ADK agent names must be valid Python identifiers.
    adk_name = spec.agent_id.replace("-", "_").replace(".", "_")
    agent = LlmAgent(
        name=adk_name,
        model=model_name,
        description=spec.description,
        instruction=spec.instruction,
        after_model_callback=_make_token_callback(spec.agent_id, token_ledger),
    )
    runner = Runner(
        app_name=adk_name,
        agent=agent,
        session_service=InMemorySessionService(),
        auto_create_session=True,
    )
    app = to_a2a(
        agent,
        agent_card=agent_card,
        runner=runner,
        rpc_path="",
    )
    return app, agent, runner


def _well_known_url(endpoint_url: str) -> str:
    return f"{endpoint_url.rstrip('/')}/.well-known/agent-card.json"


def _is_transient_error(status_code: int | None, message: str) -> bool:
    if status_code in (429, 502, 503, 504):
        return True
    low = message.lower()
    return any(hint in low for hint in _TRANSIENT_HINTS)


def _extract_text_from_a2a_result(result: dict[str, Any]) -> str:
    """Pull text parts from an A2A 1.0 Task or Message JSON-RPC result object."""
    texts: list[str] = []
    # Case 1: Task with artifacts
    for artifact in result.get("artifacts") or []:
        for part in artifact.get("parts") or []:
            if isinstance(part, dict) and part.get("text"):
                texts.append(str(part["text"]))
    # Case 2: Task status message or direct Message
    status_msg = (result.get("status") or {}).get("message") or {}
    for msg in (status_msg, result):
        for part in msg.get("parts") or []:
            if isinstance(part, dict) and part.get("text"):
                texts.append(str(part["text"]))
    # Case 3: Check history's last agent message if artifacts were empty
    if not texts:
        for hist_msg in reversed(result.get("history") or []):
            if str(hist_msg.get("role", "")).upper().endswith("AGENT"):
                for part in hist_msg.get("parts") or []:
                    if isinstance(part, dict) and part.get("text"):
                        texts.append(str(part["text"]))
                if texts:
                    break
    return "\n".join(t for t in texts if t).strip()


def _parse_jsonrpc_message_body(prompt_text: str) -> dict[str, Any]:
    """Build an A2A 1.0 JSON-RPC SendMessage request body using protobuf types."""
    msg = Message(
        message_id=f"msg_{uuid.uuid4().hex}",
        role=Role.ROLE_USER,
        parts=[Part(text=prompt_text)],
    )
    msg_dict = MessageToDict(msg)
    return {
        "jsonrpc": "2.0",
        "id": uuid.uuid4().hex,
        "method": "SendMessage",
        "params": {"message": msg_dict},
    }


def _check_a2a_error_payload(data: dict[str, Any]) -> tuple[str | None, bool]:
    """Inspect JSON-RPC error or failed Task state; return (error_msg, is_transient)."""
    if "error" in data and data["error"]:
        err_text = json.dumps(data["error"])
        return err_text, _is_transient_error(None, err_text)
    result = data.get("result") or {}
    # A2A 1.0 wraps task or message under result.{task|message} or directly.
    inner = result.get("task") if isinstance(result.get("task"), dict) else result
    state = str((inner.get("status") or {}).get("state", "")).upper()
    if state.endswith("FAILED"):
        msg_obj = (inner.get("status") or {}).get("message") or {}
        err_text = _extract_text_from_a2a_result(msg_obj) or f"A2A task failed (state={state})."
        return err_text, _is_transient_error(None, err_text)
    return None, False


async def verify_live_agent_card(
    agent_row: dict[str, Any],
    http_client: httpx.AsyncClient,
) -> tuple[bool, str]:
    """Fetch /.well-known/agent-card.json live over HTTP and verify its EdDSA JWS signature."""
    endpoint = str(agent_row["endpoint_url"]).rstrip("/")
    card_url = _well_known_url(endpoint)
    try:
        resp = await http_client.get(card_url, timeout=5.0)
    except httpx.HTTPError as exc:
        return False, f"Could not fetch live AgentCard at {card_url}: {exc}"
    if resp.status_code != 200:
        return False, f"AgentCard endpoint returned HTTP {resp.status_code}."
    try:
        card = card_from_dict(resp.json())
        verify_agent_card(
            card,
            pubkey_from_b64(str(agent_row["pubkey_b64"])),
            expected_kid=str(agent_row["agent_id"]),
            expected_name=str(agent_row["name"]),
            expected_interface_url=endpoint,
        )
    except (IdentityError, ValueError) as exc:
        return False, str(exc)
    return True, "ok"


def _build_stage_prompt(stage: str, payload: dict[str, Any]) -> str:
    if stage == "plan":
        return (
            f"Create a Class 10 math lesson plan JSON for the topic:\n"
            f"{payload['topic']}\n"
            "Return ONLY valid JSON matching the exact requested schema."
        )
    if stage == "write":
        return (
            "Write a clear lesson and worked practice solutions JSON for this approved plan.\n"
            f"Topic: {payload['topic']}\n"
            f"Plan JSON:\n{json.dumps(payload['plan'], indent=2)}\n"
            "Return ONLY valid JSON matching the exact requested schema."
        )
    # solve: strictly problems only (no Writer answers!)
    return (
        "Independently solve each problem below and return ONLY valid JSON matching the schema.\n"
        f"Problems JSON:\n{json.dumps(payload['problems'], indent=2)}"
    )


async def invoke_a2a_agent_with_backoff(
    *,
    stage: str,
    agent_row: dict[str, Any],
    payload: dict[str, Any],
    task_id: str,
    deadline_mono: float,
    settings: Settings,
    token_ledger: TokenLedger,
    http_client: httpx.AsyncClient,
    on_retry: Callable[[dict[str, Any]], None] | None = None,
) -> AgentCallResult:
    """Verify peer's live JWS card, then call its A2A 1.0 JSON-RPC endpoint with 429 backoff."""
    ok, reason = await verify_live_agent_card(agent_row, http_client)
    if not ok:
        raise IdentityError(f"Refusing A2A call to {agent_row['agent_id']}: {reason}")

    agent_id = str(agent_row["agent_id"])
    rpc_url = f"{str(agent_row['endpoint_url']).rstrip('/')}/"
    prompt = _build_stage_prompt(stage, payload)
    tokens_before = token_ledger.total(agent_id)
    last_error = "Unknown A2A error"

    for attempt in range(settings.gemini_max_retries + 1):
        remaining = deadline_mono - time.monotonic()
        if remaining <= 2.0:
            raise RuntimeError(f"Task deadline too close to retry stage {stage!r}: {last_error}")
        req_timeout = min(settings.gemini_call_timeout_s, remaining - 0.5)
        body = _parse_jsonrpc_message_body(prompt)
        try:
            resp = await http_client.post(
                rpc_url,
                json=body,
                headers={"A2A-Version": "1.0"},
                timeout=req_timeout,
            )
        except httpx.HTTPError as exc:
            last_error = f"HTTP error calling {agent_id}: {exc}"
            if attempt >= settings.gemini_max_retries:
                raise RuntimeError(last_error) from exc
            wait_s = min(
                settings.gemini_max_backoff_s,
                settings.gemini_base_backoff_s * (2**attempt) + random.uniform(0.0, 0.5),
                max(0.2, remaining - 3.0),
            )
            if on_retry:
                on_retry(
                    {
                        "task_id": task_id,
                        "stage": stage,
                        "agent_id": agent_id,
                        "attempt": attempt + 1,
                        "wait_s": round(wait_s, 2),
                        "reason": last_error,
                    }
                )
            await asyncio.sleep(wait_s)
            continue

        if _is_transient_error(resp.status_code, resp.text):
            last_error = f"HTTP {resp.status_code} from {agent_id}: {resp.text[:240]}"
            if attempt >= settings.gemini_max_retries:
                raise RuntimeError(
                    f"Transient Gemini/A2A failure exhausted retries on {agent_id}: {last_error}"
                )
            retry_after_hdr = resp.headers.get("Retry-After")
            if retry_after_hdr and retry_after_hdr.isdigit():
                base_wait = float(retry_after_hdr)
            else:
                base_wait = settings.gemini_base_backoff_s * (2**attempt) + random.uniform(0.0, 0.5)
            wait_s = min(settings.gemini_max_backoff_s, base_wait, max(0.2, remaining - 3.0))
            if on_retry:
                on_retry(
                    {
                        "task_id": task_id,
                        "stage": stage,
                        "agent_id": agent_id,
                        "attempt": attempt + 1,
                        "wait_s": round(wait_s, 2),
                        "reason": last_error,
                    }
                )
            await asyncio.sleep(wait_s)
            continue

        if resp.status_code != 200:
            raise RuntimeError(f"A2A call failed HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        err_msg, is_transient = _check_a2a_error_payload(data)
        if err_msg:
            last_error = f"A2A error from {agent_id}: {err_msg[:300]}"
            if is_transient and attempt < settings.gemini_max_retries:
                wait_s = min(
                    settings.gemini_max_backoff_s,
                    settings.gemini_base_backoff_s * (2**attempt) + random.uniform(0.0, 0.5),
                    max(0.2, remaining - 3.0),
                )
                if on_retry:
                    on_retry(
                        {
                            "task_id": task_id,
                            "stage": stage,
                            "agent_id": agent_id,
                            "attempt": attempt + 1,
                            "wait_s": round(wait_s, 2),
                            "reason": last_error,
                        }
                    )
                await asyncio.sleep(wait_s)
                continue
            raise RuntimeError(last_error)

        result = data.get("result") or {}
        inner = result.get("task") if isinstance(result.get("task"), dict) else result
        if isinstance(result.get("message"), dict) and not inner.get("artifacts"):
            inner = result["message"]
        raw_text = _extract_text_from_a2a_result(inner)
        parsed = extract_json_object(raw_text)
        tokens_used = max(0, token_ledger.total(agent_id) - tokens_before)
        return AgentCallResult(payload=parsed, raw_text=raw_text, tokens_used=tokens_used)

    raise RuntimeError(last_error)


def parse_agent_card_json(data: dict[str, Any]) -> AgentCard:
    card = AgentCard()
    ParseDict(data, card, ignore_unknown_fields=False)
    return card
