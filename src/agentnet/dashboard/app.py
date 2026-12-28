"""Single FastAPI app serving AgentNet REST API, A2A 1.0 sub-apps, SSE, and built frontend."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
)
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agentnet.agents.common import (
    TokenLedger,
    build_adk_a2a_app,
    ensure_gemini_env,
    invoke_a2a_agent_with_backoff,
    verify_live_agent_card,
)
from agentnet.agents.roster import BootstrappedAgent, bootstrap_default_agents
from agentnet.api.dependencies import (
    get_db,
    get_optional_user,
    is_valid_admin_token,
    require_admin_or_workspace_operator,
)
from agentnet.api.errors import RequestIDMiddleware
from agentnet.api.routers import auth as auth_router
from agentnet.api.routers import civilization as civilization_router
from agentnet.api.routers import economy as economy_router
from agentnet.api.routers import events as events_router
from agentnet.api.routers import governance as governance_router
from agentnet.api.routers import marketplace as marketplace_router
from agentnet.api.routers import missions as missions_router
from agentnet.api.routers import security as security_router
from agentnet.api.routers import trust as trust_router
from agentnet.api.routers import users as users_router
from agentnet.api.routers import workforce as workforce_router
from agentnet.api.routers import workspaces as workspaces_router
from agentnet.api.routers import world as world_router
from agentnet.audit import (
    append_event,
    is_public_audit_record,
    list_events,
    verify_chain,
)
from agentnet.auth.firebase import is_firebase_configured
from agentnet.auth.permissions import get_workspace_role
from agentnet.auth.sessions import AuthenticatedUser
from agentnet.config import Settings, get_settings
from agentnet.db import connect, connection_scope, init_db, utc_now_iso
from agentnet.discovery import is_emergency_stopped, list_decisions
from agentnet.identity import (
    IdentityError,
    card_to_dict,
    load_or_create_keypair_from_env_or_file,
    pubkey_from_b64,
    pubkey_to_b64,
    sign_agent_card,
    verify_request_signature,
)
from agentnet.ratelimit import enforce_task_rate_limits, enforce_write_rate_limit
from agentnet.registry import (
    RegistryError,
    approve_owner,
    check_and_record_nonce,
    get_agent_profile,
    issue_challenge,
    list_agent_profiles,
    register_agent,
    revoke_owner,
    set_agent_status,
)
from agentnet.reputation import ReputationError, get_reputation_history, submit_peer_review
from agentnet.security.isolation import run_isolated_simulation
from agentnet.security.ssrf import SSRFError, safe_fetch_json
from agentnet.tasks import AgentCallResult, EventBus, TaskEngine, TaskError

logger = logging.getLogger("agentnet.app")
FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"


# ------------------------------------------------------------------
# Request schemas
# ------------------------------------------------------------------
class ApproveOwnerRequest(BaseModel):
    owner_id: str = Field(min_length=2, max_length=64)
    display_name: str = Field(default="", max_length=100)
    pubkey_b64: str = Field(min_length=20, max_length=120)


class ChallengeRequest(BaseModel):
    subject_id: str = Field(min_length=2, max_length=64)
    purpose: str = Field(default="register", max_length=32)


class RegisterAgentRequest(BaseModel):
    agent_id: str = Field(min_length=2, max_length=64)
    owner_id: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=100)
    pubkey_b64: str = Field(min_length=20, max_length=120)
    skills: list[str] = Field(min_length=1, max_length=12)
    permissions: list[str] = Field(min_length=1, max_length=12)
    endpoint_url: str = Field(min_length=8, max_length=300)
    card: dict[str, Any] | None = None
    delegation_jws: str = Field(min_length=20)
    challenge_nonce: str = Field(min_length=12)
    challenge_signature_b64: str = Field(min_length=20)


class ReasonRequest(BaseModel):
    reason: str = Field(default="", max_length=300)


class LaunchTaskRequest(BaseModel):
    topic: str = Field(
        default="Quadratic Equations for Class 10: solving by factoring and verifying roots",
        min_length=5,
        max_length=300,
    )
    risk: str = Field(default="high", pattern=r"^(low|high)$")


class CreateProblemTaskRequest(BaseModel):
    target_agent_id: str | None = None
    partner_agent_id: str | None = None
    equation: str | None = None
    seed: int | None = None


class SubmitSolutionRequest(BaseModel):
    solution: dict[str, Any] | str | None = None


class PeerReviewRequest(BaseModel):
    task_id: str = Field(min_length=2, max_length=64)
    subject_id: str = Field(min_length=2, max_length=64)
    rating: int = Field(ge=-1, le=1)
    comment: str = Field(default="", max_length=500)


class RunAttackRequest(BaseModel):
    attack: str = Field(pattern=r"^(impersonation|fake_reviews|bad_work)$")


def _build_coordinator_card(settings: Settings, server_priv: Any) -> dict[str, Any]:
    card = AgentCard(
        name="AgentNet Coordinator",
        description=(
            "Cryptographic trust, Beta LCB discovery, and verified A2A 1.0 collaboration hub."
        ),
        supported_interfaces=[
            AgentInterface(
                url=settings.public_base_url,
                protocol_binding="HTTP+JSON",
                protocol_version="1.0",
            )
        ],
        provider=AgentProvider(
            organization="AgentNet Hackathon Demo", url=settings.public_base_url
        ),
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id="discover_and_verify",
                name="Discover and Verify",
                description="Selects verified agents via Beta LCB and checks outputs with SymPy.",
                tags=["discovery", "trust", "sympy"],
            )
        ],
    )
    return card_to_dict(sign_agent_card(card, server_priv, kid="agentnet-coordinator"))


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and wire the complete single-app AgentNet / SocioAI FastAPI server."""
    cfg = settings or get_settings()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO))

    init_db(cfg.db_path, database_url=cfg.database_url)
    # Dedicated connection reserved solely for TaskEngine; HTTP routes use per-request get_db.
    engine_conn = connect(cfg.db_path, database_url=cfg.database_url)
    server_priv, server_pub = load_or_create_keypair_from_env_or_file(
        "server", cfg.keys_dir / "server.pem", settings=cfg
    )
    server_pub_b64 = pubkey_to_b64(server_pub)
    engine_conn.execute(
        """
        INSERT OR IGNORE INTO server_keys (key_id, pubkey_b64, created_at)
        VALUES ('server-primary', ?, ?)
        """,
        (server_pub_b64, utc_now_iso()),
    )
    engine_conn.commit()

    bootstrapped: list[BootstrappedAgent] = bootstrap_default_agents(engine_conn, cfg)
    bus = EventBus()
    token_ledger = TokenLedger()
    coordinator_card_dict = _build_coordinator_card(cfg, server_priv)

    model_configured = bool(cfg.gemini_api_key and cfg.gemini_model)
    a2a_sub_apps: dict[str, Any] = {}
    if model_configured:
        model_name = ensure_gemini_env(cfg)
        for item in bootstrapped:
            sub_app, _, _ = build_adk_a2a_app(
                item.spec,
                model_name=model_name,
                agent_card=item.signed_card,
                token_ledger=token_ledger,
            )
            a2a_sub_apps[item.spec.agent_id] = sub_app
    else:
        logger.warning(
            "GEMINI_API_KEY or GEMINI_MODEL is unset; A2A cards remain served, "
            "but live Gemini lesson tasks will fail visibly until configured."
        )

    http_client_holder: dict[str, httpx.AsyncClient] = {}
    self_agent_prefix = f"{cfg.public_base_url.rstrip('/')}/agents/"

    def _client_for_endpoint(endpoint_url: str) -> httpx.AsyncClient | None:
        if endpoint_url.rstrip("/").startswith(self_agent_prefix.rstrip("/")):
            local = http_client_holder.get("local_client")
            if local is not None:
                return local
        return http_client_holder.get("client")

    async def _card_verifier_sync_shim(row: dict[str, Any]) -> tuple[bool, str]:
        client = _client_for_endpoint(str(row.get("endpoint_url", "")))
        if client is None:
            return True, "local"
        return await verify_live_agent_card(row, client)

    engine_lock = threading.RLock()
    engine = TaskEngine(
        engine_conn,
        cfg,
        server_priv,
        server_pub,
        bus,
        async_card_verifier=_card_verifier_sync_shim,
    )

    def _audit_security_rejection(event_type: str, actor_id: str, reason: str, path: str) -> None:
        with connection_scope(cfg.db_path, database_url=cfg.database_url) as db:
            append_event(
                db,
                event_type,
                actor_id,
                {"reason": reason, "path": path},
            )
            db.commit()
        bus.publish(
            "security.rejected",
            {"event_type": event_type, "actor_id": actor_id, "reason": reason, "path": path},
        )

    async def _verify_signed_request(request: Request, raw_body: bytes) -> dict[str, Any]:
        agent_id = request.headers.get("X-Agent-Id", "").strip()
        timestamp = request.headers.get("X-Timestamp", "").strip()
        nonce = request.headers.get("X-Nonce", "").strip()
        signature = request.headers.get("X-Signature", "").strip()
        path_q = request.url.path + (f"?{request.url.query}" if request.url.query else "")

        if not agent_id:
            _audit_security_rejection("auth.missing_id", "unknown", "Missing X-Agent-Id", path_q)
            raise HTTPException(status_code=401, detail="Missing X-Agent-Id header.")

        with connection_scope(cfg.db_path, database_url=cfg.database_url) as db:
            row = db.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
            if not row:
                _audit_security_rejection(
                    "auth.unknown_agent", agent_id, "Unknown agent_id", path_q
                )
                raise HTTPException(status_code=401, detail=f"Unknown agent {agent_id!r}.")
            if str(row["status"]) != "active":
                reason = f"Agent status is {row['status']}"
                _audit_security_rejection("auth.inactive_agent", agent_id, reason, path_q)
                raise HTTPException(status_code=403, detail=reason)

            try:
                verify_request_signature(
                    pubkey_from_b64(str(row["pubkey_b64"])),
                    method=request.method,
                    path_and_query=path_q,
                    timestamp=timestamp,
                    nonce=nonce,
                    signature_b64=signature,
                    body=raw_body,
                    replay_window_seconds=cfg.replay_window_seconds,
                )
            except IdentityError as exc:
                _audit_security_rejection("auth.invalid_signature", agent_id, str(exc), path_q)
                raise HTTPException(status_code=401, detail=str(exc)) from exc

            try:
                check_and_record_nonce(db, agent_id=agent_id, nonce=nonce)
                db.commit()
            except RegistryError as exc:
                db.commit()
                _audit_security_rejection("auth.replay_detected", agent_id, exc.message, path_q)
                raise HTTPException(status_code=401, detail=exc.message) from exc

            return dict(row)

    async def _a2a_invoker(
        stage: str,
        agent_row: dict[str, Any],
        payload: dict[str, Any],
        task_id: str,
        deadline_mono: float,
    ) -> AgentCallResult:
        if not model_configured:
            raise RuntimeError(
                "GEMINI_API_KEY or GEMINI_MODEL is not configured. "
                "Set both in .env.local and restart the server."
            )
        client = _client_for_endpoint(str(agent_row.get("endpoint_url", "")))
        if client is None:
            raise RuntimeError("HTTP client is not initialized.")
        return await invoke_a2a_agent_with_backoff(
            stage=stage,
            agent_row=agent_row,
            payload=payload,
            task_id=task_id,
            deadline_mono=deadline_mono,
            settings=cfg,
            token_ledger=token_ledger,
            http_client=client,
            on_retry=lambda info: bus.publish("task.retry", info),
        )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with AsyncExitStack() as stack:
            for aid, sub_app in a2a_sub_apps.items():
                await stack.enter_async_context(sub_app.router.lifespan_context(sub_app))
                logger.info("Mounted ADK/A2A 1.0 sub-app for %s", aid)
            client = await stack.enter_async_context(httpx.AsyncClient(timeout=35.0))
            local_transport = httpx.ASGITransport(app=_app)
            local_client = await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=local_transport,
                    base_url=cfg.public_base_url,
                    timeout=35.0,
                )
            )
            http_client_holder["client"] = client
            http_client_holder["local_client"] = local_client
            yield
        engine_conn.close()

    app = FastAPI(
        title="SocioAI — The Living Network (AgentNet)",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.conn = engine_conn
    app.state.bus = bus
    app.state.engine = engine
    app.state.server_pubkey_b64 = server_pub_b64
    app.state.a2a_invoker = _a2a_invoker
    app.state.verify_live_card = _card_verifier_sync_shim

    cors_origins = ["http://127.0.0.1:5173", "http://localhost:5173"]
    for origin in (cfg.public_base_url, cfg.public_app_url):
        if origin and origin not in cors_origins:
            cors_origins.append(origin)

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Modular SocioAI routers
    app.include_router(auth_router.router)
    app.include_router(users_router.router)
    app.include_router(workspaces_router.router)
    app.include_router(missions_router.router)
    app.include_router(events_router.router)
    app.include_router(security_router.router)
    app.include_router(trust_router.router)
    app.include_router(world_router.router)
    app.include_router(civilization_router.router)
    app.include_router(economy_router.router)
    app.include_router(marketplace_router.router)
    app.include_router(workforce_router.router)
    app.include_router(governance_router.router)

    # Mount live A2A 1.0 sub-apps (or signed card fallback when GEMINI_MODEL is unset).
    for item in bootstrapped:
        aid = item.spec.agent_id
        if aid in a2a_sub_apps:
            app.mount(f"/agents/{aid}", a2a_sub_apps[aid])
        else:
            card_json = card_to_dict(item.signed_card)

            def _make_card_handler(payload_dict: dict[str, Any]):
                async def _serve_card() -> JSONResponse:
                    return JSONResponse(payload_dict)

                return _serve_card

            app.add_api_route(
                f"/agents/{aid}/.well-known/agent-card.json",
                _make_card_handler(card_json),
                methods=["GET"],
            )

    # ------------------------------------------------------------------
    # Discovery card & health
    # ------------------------------------------------------------------
    @app.get("/.well-known/agent-card.json")
    async def coordinator_card() -> JSONResponse:
        return JSONResponse(coordinator_card_dict)

    @app.get("/api/health")
    async def health(conn: Any = Depends(get_db)) -> dict[str, Any]:
        agent_count = int(conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0])
        task_count = int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
        dev_ok = bool(
            cfg.dev_auth_enabled and cfg.app_env == "development" and not cfg.is_serverless
        )
        return {
            "status": "ok",
            "app_env": cfg.app_env,
            "auth_mode": "firebase"
            if is_firebase_configured(cfg)
            else ("dev_local" if dev_ok else "token_only"),
            "worker_mode": cfg.mission_queue_backend,
            "gemini_configured": model_configured,
            "gemini_model": cfg.gemini_model or None,
            "emergency_stop": is_emergency_stopped(conn),
            "agent_count": agent_count,
            "task_count": task_count,
            "server_pubkey_b64": server_pub_b64,
            "serverless": cfg.is_serverless,
        }

    # ------------------------------------------------------------------
    # Owners & Registry
    # ------------------------------------------------------------------
    @app.get("/api/owners")
    async def get_owners(conn: Any = Depends(get_db)) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT owner_id, display_name, pubkey_b64, status, created_at, approved_at "
            "FROM owners ORDER BY owner_id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    @app.post("/api/owners")
    async def create_owner(
        body: ApproveOwnerRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        try:
            res = approve_owner(
                conn,
                owner_id=body.owner_id,
                display_name=body.display_name,
                pubkey_b64=body.pubkey_b64,
                approved_by=actor,
            )
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("owner.approved", res)
        return res

    @app.post("/api/owners/{owner_id}/revoke")
    async def api_revoke_owner(
        owner_id: str,
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        try:
            res = revoke_owner(conn, owner_id=owner_id, actor_id=actor, reason=body.reason)
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("owner.revoked", res)
        return res

    @app.post("/api/challenges")
    async def create_challenge(
        body: ChallengeRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, str]:
        enforce_write_rate_limit(conn, cfg, request, "challenges", authorization)
        return issue_challenge(
            conn,
            subject_id=body.subject_id,
            purpose=body.purpose,
            ttl_seconds=cfg.challenge_ttl_seconds,
        )

    @app.post("/api/agents/register")
    async def api_register_agent(
        body: RegisterAgentRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        enforce_write_rate_limit(conn, cfg, request, "register", authorization)
        card_dict = body.card
        if card_dict is None:
            # Fetch live signed A2A AgentCard with strict SSRF checks on host, IP & redirects.
            card_url = f"{body.endpoint_url.rstrip('/')}/.well-known/agent-card.json"
            try:
                status_code, fetched = await safe_fetch_json(
                    card_url,
                    allow_loopback=cfg.allow_loopback_agent_cards,
                    timeout=5.0,
                )
                if status_code != 200:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Live AgentCard fetch returned HTTP {status_code}: {card_url}",
                    )
                card_dict = fetched
            except SSRFError as exc:
                _audit_security_rejection(
                    "register.ssrf_blocked", body.agent_id, str(exc), "/api/agents/register"
                )
                raise HTTPException(
                    status_code=400, detail=f"Endpoint URL blocked by SSRF policy: {exc}"
                ) from exc
            except HTTPException:
                raise
            except Exception as exc:
                _audit_security_rejection(
                    "register.card_fetch_failed", body.agent_id, str(exc), "/api/agents/register"
                )
                raise HTTPException(
                    status_code=400,
                    detail=f"Failed to fetch live AgentCard at {card_url}: {exc}",
                ) from exc

        try:
            profile = register_agent(
                conn,
                agent_id=body.agent_id,
                owner_id=body.owner_id,
                name=body.name,
                pubkey_b64=body.pubkey_b64,
                skills=body.skills,
                permissions=body.permissions,
                endpoint_url=body.endpoint_url,
                card_dict=card_dict,
                delegation_jws=body.delegation_jws,
                challenge_nonce=body.challenge_nonce,
                challenge_signature_b64=body.challenge_signature_b64,
                settings=cfg,
            )
        except RegistryError as exc:
            _audit_security_rejection(
                "register.rejected", body.agent_id, exc.message, "/api/agents/register"
            )
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish(
            "agent.registered",
            {
                "agent_id": profile["agent_id"],
                "name": profile["name"],
                "owner_id": profile["owner_id"],
                "skills": profile["skills"],
            },
        )
        return profile

    @app.get("/api/agents")
    async def api_list_agents(conn: Any = Depends(get_db)) -> list[dict[str, Any]]:
        return list_agent_profiles(conn, cfg)

    @app.get("/api/agents/{agent_id}")
    async def api_get_agent(agent_id: str, conn: Any = Depends(get_db)) -> dict[str, Any]:
        try:
            return get_agent_profile(conn, agent_id, cfg)
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/agents/{agent_id}/pause")
    async def api_pause_agent(
        agent_id: str,
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        try:
            res = set_agent_status(
                conn, agent_id=agent_id, status="paused", actor_id=actor, reason=body.reason
            )
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("agent.paused", res)
        return res

    @app.post("/api/agents/{agent_id}/resume")
    async def api_resume_agent(
        agent_id: str,
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        try:
            res = set_agent_status(
                conn, agent_id=agent_id, status="active", actor_id=actor, reason=body.reason
            )
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("agent.resumed", res)
        return res

    @app.post("/api/agents/{agent_id}/revoke")
    async def api_revoke_agent(
        agent_id: str,
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        try:
            res = set_agent_status(
                conn, agent_id=agent_id, status="revoked", actor_id=actor, reason=body.reason
            )
        except RegistryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("agent.revoked", res)
        return res

    @app.post("/api/agents/verify-request")
    async def api_verify_signed_ping(request: Request) -> dict[str, Any]:
        """Standard Ed25519-authenticated endpoint verifying signature + replay nonce."""
        raw = await request.body()
        agent = await _verify_signed_request(request, raw)
        return {"ok": True, "agent_id": agent["agent_id"], "name": agent["name"]}

    # ------------------------------------------------------------------
    # Tasks, Kill Switches & Direct/Canary submissions
    # ------------------------------------------------------------------
    @app.post("/api/tasks")
    async def api_launch_task(
        body: LaunchTaskRequest,
        request: Request,
        wait: bool | None = Query(default=None),
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        if not model_configured:
            raise HTTPException(
                status_code=503,
                detail="GEMINI_API_KEY and GEMINI_MODEL must be set in .env.local.",
            )
        enforce_task_rate_limits(conn, cfg, request, authorization)
        should_wait = cfg.is_serverless if wait is None else wait
        try:
            if should_wait:
                return await engine.run_lesson_task(body.topic, _a2a_invoker, risk=body.risk)
            task_id = engine.spawn_lesson_task(body.topic, _a2a_invoker, risk=body.risk)
            return {"task_id": task_id, "status": "running", "topic": body.topic}
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/tasks/canary")
    async def api_create_canary(
        body: CreateProblemTaskRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        enforce_write_rate_limit(conn, cfg, request, "tasks_canary", authorization)
        try:
            with engine_lock:
                return engine.create_problem_task(
                    kind="canary",
                    target_agent_id=body.target_agent_id,
                    partner_agent_id=body.partner_agent_id,
                    equation=body.equation,
                    seed=body.seed,
                )
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/tasks/direct")
    async def api_create_direct(
        body: CreateProblemTaskRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        enforce_write_rate_limit(conn, cfg, request, "tasks_direct", authorization)
        try:
            with engine_lock:
                return engine.create_problem_task(
                    kind="direct",
                    target_agent_id=body.target_agent_id,
                    partner_agent_id=body.partner_agent_id,
                    equation=body.equation,
                    seed=body.seed,
                )
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/tasks/{task_id}/submit")
    async def api_submit_task(task_id: str, request: Request) -> dict[str, Any]:
        raw = await request.body()
        agent = await _verify_signed_request(request, raw)
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
            req = SubmitSolutionRequest.model_validate(parsed)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        try:
            with engine_lock:
                return engine.submit_task_output(
                    task_id=task_id,
                    agent_id=str(agent["agent_id"]),
                    solution_payload=req.solution,
                )
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/tasks/{task_id}/stop")
    async def api_stop_task(
        task_id: str,
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        link = conn.execute(
            """
            SELECT m.workspace_id
            FROM mission_task_links mtl
            JOIN missions m ON m.mission_id = mtl.mission_id
            WHERE mtl.task_id = ?
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()
        linked_ws = str(link["workspace_id"]) if link else None
        actor = require_admin_or_workspace_operator(
            request,
            conn,
            cfg,
            authorization=authorization,
            workspace_id=linked_ws,
            min_role="operator",
        )
        try:
            with engine_lock:
                return engine.stop_task(task_id, actor_id=actor, reason=body.reason or "Stopped")
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/control/emergency-stop")
    async def api_emergency_stop(
        body: ReasonRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        with engine_lock:
            return engine.emergency_stop(
                actor_id=actor, reason=body.reason or "Human emergency stop"
            )

    @app.post("/api/control/resume")
    async def api_resume_network(
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        actor = require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        with engine_lock:
            return engine.resume_network(actor_id=actor)

    attack_lock = asyncio.Lock()

    @app.post("/api/lab/run-attack")
    async def api_run_attack(
        body: RunAttackRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        """Legacy endpoint redirected to the isolated ephemeral attack sandbox."""
        require_admin_or_workspace_operator(
            request, conn, cfg, authorization=authorization, min_role="admin"
        )
        if attack_lock.locked():
            raise HTTPException(
                status_code=409,
                detail="Another attack simulation is already running. Wait a moment.",
            )
        async with attack_lock:
            report = await run_isolated_simulation(body.attack)
        return {
            "attack": body.attack,
            "exit_code": int(report["exit_code"]),
            "environment_label": report["environment_label"],
            "overall_verdict": report["overall_verdict"],
            "output": report["output"],
        }

    @app.get("/api/tasks")
    async def api_list_tasks(
        limit: int = Query(default=40, ge=1, le=200),
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
        user: AuthenticatedUser | None = Depends(get_optional_user),
    ) -> list[dict[str, Any]]:
        """List standalone legacy tasks (for /study/) plus caller's own workspace tasks.

        Private workspace mission tasks are NEVER returned to anonymous callers or
        unrelated workspaces. Valid ADMIN_TOKEN retains full ops visibility.
        """
        if is_valid_admin_token(cfg, authorization):
            rows = conn.execute(
                "SELECT task_id FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        elif user is not None:
            ws_rows = conn.execute(
                "SELECT workspace_id FROM workspace_members WHERE user_id = ?", (user.user_id,)
            ).fetchall()
            allowed_ws = sorted({str(r["workspace_id"]) for r in ws_rows})
            if allowed_ws:
                placeholders = ",".join("?" for _ in allowed_ws)
                rows = conn.execute(
                    f"""
                    SELECT t.task_id
                    FROM tasks t
                    WHERE NOT EXISTS (
                        SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = t.task_id
                    )
                    OR EXISTS (
                        SELECT 1 FROM mission_task_links mtl
                        JOIN missions m ON m.mission_id = mtl.mission_id
                        WHERE mtl.task_id = t.task_id AND m.workspace_id IN ({placeholders})
                    )
                    ORDER BY t.created_at DESC LIMIT ?
                    """,
                    [*allowed_ws, limit],
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT t.task_id
                    FROM tasks t
                    WHERE NOT EXISTS (
                        SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = t.task_id
                    )
                    ORDER BY t.created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT t.task_id
                FROM tasks t
                WHERE NOT EXISTS (
                    SELECT 1 FROM mission_task_links mtl WHERE mtl.task_id = t.task_id
                )
                ORDER BY t.created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        temp_engine = TaskEngine(conn, cfg, server_priv, server_pub, bus)
        return [temp_engine.get_task(str(r["task_id"])) for r in rows]

    @app.get("/api/tasks/{task_id}")
    async def api_get_task(
        task_id: str,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
        user: AuthenticatedUser | None = Depends(get_optional_user),
    ) -> dict[str, Any]:
        # Enforce workspace scoping if task is linked to a private workspace mission.
        link = conn.execute(
            """
            SELECT m.workspace_id
            FROM mission_task_links mtl
            JOIN missions m ON m.mission_id = mtl.mission_id
            WHERE mtl.task_id = ?
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()
        if link and not is_valid_admin_token(cfg, authorization):
            ws_id = str(link["workspace_id"])
            if user is None or get_workspace_role(conn, ws_id, user.user_id) is None:
                # Return 404 (not 403) so guessed task IDs never confirm mission existence.
                raise HTTPException(status_code=404, detail=f"Unknown task {task_id!r}.")
        temp_engine = TaskEngine(conn, cfg, server_priv, server_pub, bus)
        try:
            return temp_engine.get_task(task_id)
        except TaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # ------------------------------------------------------------------
    # Reviews, Decisions, Reputation & Audit
    # ------------------------------------------------------------------
    @app.post("/api/reviews")
    async def api_submit_review(
        request: Request,
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        enforce_write_rate_limit(conn, cfg, request, "reviews", authorization)
        raw = await request.body()
        reviewer = await _verify_signed_request(request, raw)
        try:
            body = PeerReviewRequest.model_validate_json(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid review body: {exc}") from exc
        try:
            res = submit_peer_review(
                conn,
                task_id=body.task_id,
                reviewer_id=str(reviewer["agent_id"]),
                subject_id=body.subject_id,
                rating=body.rating,
                comment=body.comment,
                server_pubkey=server_pub,
                settings=cfg,
            )
        except ReputationError as exc:
            _audit_security_rejection(
                "review.rejected", str(reviewer["agent_id"]), exc.message, "/api/reviews"
            )
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        bus.publish("review.accepted", res)
        return res

    @app.get("/api/decisions")
    async def api_decisions(
        task_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        authorization: str | None = Header(default=None),
        conn: Any = Depends(get_db),
        user: AuthenticatedUser | None = Depends(get_optional_user),
    ) -> list[dict[str, Any]]:
        if is_valid_admin_token(cfg, authorization):
            return list_decisions(conn, task_id=task_id, limit=limit, include_all=True)
        allowed_ws: set[str] | None = None
        if user is not None:
            rows = conn.execute(
                "SELECT workspace_id FROM workspace_members WHERE user_id = ?", (user.user_id,)
            ).fetchall()
            allowed_ws = {str(r["workspace_id"]) for r in rows}
        return list_decisions(
            conn,
            task_id=task_id,
            limit=limit,
            allowed_workspace_ids=allowed_ws,
            include_all=False,
        )

    @app.get("/api/reputation/{agent_id}/history")
    async def api_rep_history(
        agent_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        conn: Any = Depends(get_db),
    ) -> list[dict[str, Any]]:
        return get_reputation_history(conn, agent_id, limit=limit)

    @app.get("/api/audit")
    async def api_audit(
        since_seq: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
        conn: Any = Depends(get_db),
    ) -> list[dict[str, Any]]:
        # Strictly exclude tenant-private events (auth/workspace/mission) from public endpoint.
        return list_events(conn, since_seq=since_seq, limit=limit, public_only=True)

    @app.get("/api/audit/verify")
    async def api_audit_verify(conn: Any = Depends(get_db)) -> dict[str, Any]:
        res = verify_chain(conn)
        return {
            "ok": res.ok,
            "count": res.count,
            "head_hash": res.head_hash,
            "error_seq": res.error_seq,
            "error_reason": res.error_reason,
        }

    # ------------------------------------------------------------------
    # Live SSE Stream (legacy compatibility — public events only)
    # ------------------------------------------------------------------
    @app.get("/api/events/recent")
    async def api_events_recent(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
        return [
            e
            for e in bus.recent(limit=limit * 3)
            if is_public_audit_record(e["event_type"], e["data"])
        ][-limit:]

    @app.get("/api/events/poll")
    async def api_events_poll(
        since_seq: int = Query(default=-1, ge=-1),
        limit: int = Query(default=50, ge=1, le=200),
        conn: Any = Depends(get_db),
    ) -> dict[str, Any]:
        """Durable serverless-safe event polling backed by public audit_log entries only."""
        latest_row = conn.execute("SELECT MAX(seq) FROM audit_log").fetchone()
        latest_seq = int(latest_row[0]) if (latest_row and latest_row[0] is not None) else 0
        if since_seq < 0:
            return {"events": [], "latest_seq": latest_seq}
        rows = list_events(conn, since_seq=since_seq, limit=limit, public_only=True)
        events = []
        for r in rows:
            raw_type = str(r["event_type"])
            payload = dict(r["payload"])
            payload["actor_id"] = r["actor_id"]
            if raw_type.startswith(("auth.", "register.")) or raw_type == "review.rejected":
                payload["event_type"] = raw_type
                evt_type = "security.rejected"
            else:
                evt_type = raw_type
            events.append(
                {
                    "event_id": r["seq"],
                    "event_type": evt_type,
                    "data": payload,
                    "created_at": r["created_at"],
                }
            )
        next_seq = events[-1]["event_id"] if events else latest_seq
        return {"events": events, "latest_seq": next_seq}

    @app.get("/api/events")
    async def api_events(
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ) -> StreamingResponse:
        parsed_last: int | None = None
        if last_event_id and last_event_id.isdigit():
            parsed_last = int(last_event_id)
        queue = bus.subscribe(last_event_id=parsed_last)

        async def _stream():
            try:
                yield "retry: 2000\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                        if not is_public_audit_record(evt.event_type, evt.data):
                            continue
                        yield evt.format_sse()
                    except TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                bus.unsubscribe(queue)

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ------------------------------------------------------------------
    # Built React + Phaser frontend static files (SPA fallback)
    # ------------------------------------------------------------------
    if FRONTEND_DIST.exists():
        assets_dir = FRONTEND_DIST / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            if full_path.startswith(("api/", "agents/", ".well-known/")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (FRONTEND_DIST / full_path).resolve()
            if full_path and str(candidate).startswith(str(FRONTEND_DIST.resolve())):
                if candidate.is_file():
                    return FileResponse(str(candidate))
                dir_index = candidate / "index.html"
                if dir_index.is_file():
                    return FileResponse(str(dir_index))
            index = FRONTEND_DIST / "index.html"
            if index.is_file():
                return FileResponse(str(index))
            raise HTTPException(status_code=404, detail="Frontend build missing index.html")

    return app


app = create_app()
