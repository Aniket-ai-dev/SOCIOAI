"""Single source of truth for all AgentNet configuration, math, crypto, and safety constants."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


def load_env_files() -> None:
    """Load .env and .env.local (.env.local overrides .env; process env always wins)."""
    merged: dict[str, str] = {}
    for filename in (".env", ".env.local"):
        path = Path(filename)
        if path.is_file():
            for key, value in dotenv_values(path).items():
                if value is not None:
                    merged[key] = value
    for key, value in merged.items():
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    # Runtime / external configuration (secrets excluded from repr)
    app_env: str = "development"
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = ""
    admin_token: str = field(default="", repr=False)
    db_path: Path = Path("data/agentnet.db")
    database_url: str = field(default="", repr=False)
    agentnet_keys_json: str = field(default="", repr=False)
    keys_dir: Path = Path("keys")
    public_base_url: str = "http://127.0.0.1:8000"
    public_app_url: str = ""
    log_level: str = "INFO"
    is_serverless: bool = False

    # Human identity / Firebase Authentication (Admin SDK verifies ID tokens server-side)
    firebase_project_id: str = ""
    firebase_service_account_json: str = field(default="", repr=False)
    firebase_use_adc: bool = False
    firebase_require_email_verified: bool = True
    firebase_max_auth_age_seconds: int = 300
    session_cookie_name: str = "socioai_session"
    session_ttl_hours: int = 24
    # Dev-only sign-in is strictly disabled whenever app_env != 'development' or is_serverless.
    dev_auth_enabled: bool = False

    # Security hardening
    allow_loopback_agent_cards: bool = False

    # Worker / storage hooks (serverless default runs in-process)
    worker_enabled: bool = False
    mission_queue_backend: str = "inline"
    object_storage_bucket: str = ""
    object_storage_endpoint: str = ""

    # Public rate limiting (protects GEMINI_API_KEY on shared deployments)
    rate_limit_tasks_per_ip: int = 3
    rate_limit_window_seconds: int = 600
    rate_limit_global_daily: int = 20
    rate_limit_write_per_ip_per_min: int = 20

    # Crypto & identity
    jws_alg: str = "EdDSA"
    replay_window_seconds: int = 300
    challenge_ttl_seconds: int = 60
    delegation_max_ttl_hours: int = 24
    max_lookalike_edit_distance: int = 2
    max_card_nesting_depth: int = 16

    # Reputation (Beta posterior + anti-gaming defenses)
    prior_alpha: float = 2.0
    prior_beta: float = 2.0
    reward_alpha: float = 1.0
    penalty_beta_wrong_answer: float = 4.0
    penalty_beta_malformed: float = 2.5
    penalty_beta_canary_fail: float = 5.0
    penalty_beta_unreachable: float = 1.5
    decay_half_life_hours: float = 168.0
    owner_pair_damping_k: float = 1.0
    owner_pair_window_hours: float = 24.0
    reviewer_weight_floor: float = 0.1
    reviewer_weight_cap: float = 1.0
    review_bonus_scale: float = 0.25

    # Discovery (Beta LCB + bounded exploration)
    lcb_z: float = 1.28
    exploration_epsilon: float = 0.15
    exploration_max_risk: str = "low"
    exploration_probation_max_tasks: int = 3

    # Execution limits & retry policy (tuned for free-tier 429s within 120s budget)
    max_task_steps: int = 8
    max_task_tokens: int = 16000
    max_task_seconds: int = 120
    gemini_max_retries: int = 3
    gemini_base_backoff_s: float = 1.5
    gemini_max_backoff_s: float = 8.0
    gemini_call_timeout_s: float = 30.0

    # Verification
    max_expr_length: int = 200
    max_expr_ast_nodes: int = 60
    max_exponent: int = 12
    sympy_timeout_seconds: float = 1.0
    min_explanation_chars: int = 40
    canary_probability: float = 0.25


def _resolve_public_base_url() -> str:
    explicit = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    vercel_env = os.getenv("VERCEL_ENV", "").strip().lower()
    vercel_host = os.getenv("VERCEL_URL", "").strip().rstrip("/")
    if vercel_env == "preview" and vercel_host:
        return vercel_host if vercel_host.startswith("http") else f"https://{vercel_host}"
    prod_host = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip().rstrip("/")
    if prod_host:
        return prod_host if prod_host.startswith("http") else f"https://{prod_host}"
    if vercel_host:
        return vercel_host if vercel_host.startswith("http") else f"https://{vercel_host}"
    return "http://127.0.0.1:8000"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def get_settings() -> Settings:
    """Build Settings from environment (.env + .env.local)."""
    load_env_files()
    db_url = os.getenv("DATABASE_URL", "").strip() or os.getenv("POSTGRES_URL", "").strip()
    is_serverless = bool(os.getenv("VERCEL", "").strip())
    default_env = "production" if is_serverless else "development"
    app_env = os.getenv("APP_ENV", default_env).strip().lower() or default_env
    if app_env not in ("development", "staging", "production"):
        app_env = default_env

    public_base = _resolve_public_base_url()
    public_app = os.getenv("PUBLIC_APP_URL", "").strip().rstrip("/") or public_base

    firebase_project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    firebase_sa_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    firebase_use_adc = _bool_env("FIREBASE_USE_ADC", False) and not is_serverless
    firebase_req_verified = _bool_env("FIREBASE_REQUIRE_EMAIL_VERIFIED", True)
    firebase_max_auth_age = _int_env("FIREBASE_MAX_AUTH_AGE_SECONDS", 300)
    # Dev login can NEVER be enabled in staging/production or on Vercel serverless.
    dev_auth = (
        _bool_env("DEV_AUTH_ENABLED", False) and app_env == "development" and not is_serverless
    )
    allow_loopback = _bool_env("ALLOW_LOOPBACK_AGENT_CARDS", app_env == "development")

    return Settings(
        app_env=app_env,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip(),
        admin_token=os.getenv("ADMIN_TOKEN", "").strip(),
        db_path=Path(os.getenv("DB_PATH", "data/agentnet.db").strip() or "data/agentnet.db"),
        database_url=db_url,
        agentnet_keys_json=os.getenv("AGENTNET_KEYS_JSON", "").strip(),
        keys_dir=Path(os.getenv("KEYS_DIR", "keys").strip() or "keys"),
        public_base_url=public_base,
        public_app_url=public_app,
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        is_serverless=is_serverless,
        firebase_project_id=firebase_project_id,
        firebase_service_account_json=firebase_sa_json,
        firebase_use_adc=firebase_use_adc,
        firebase_require_email_verified=firebase_req_verified,
        firebase_max_auth_age_seconds=firebase_max_auth_age,
        session_cookie_name=os.getenv("SESSION_COOKIE_NAME", "socioai_session").strip()
        or "socioai_session",
        session_ttl_hours=_int_env("SESSION_TTL_HOURS", 24),
        dev_auth_enabled=dev_auth,
        allow_loopback_agent_cards=allow_loopback,
        worker_enabled=_bool_env("WORKER_ENABLED", False),
        mission_queue_backend=os.getenv("MISSION_QUEUE_BACKEND", "inline").strip() or "inline",
        object_storage_bucket=os.getenv("OBJECT_STORAGE_BUCKET", "").strip(),
        object_storage_endpoint=os.getenv("OBJECT_STORAGE_ENDPOINT", "").strip(),
        rate_limit_tasks_per_ip=_int_env("RATE_LIMIT_TASKS_PER_IP", 3),
        rate_limit_window_seconds=_int_env("RATE_LIMIT_WINDOW_SECONDS", 600),
        rate_limit_global_daily=_int_env("RATE_LIMIT_GLOBAL_DAILY", 20),
        rate_limit_write_per_ip_per_min=_int_env("RATE_LIMIT_WRITE_PER_IP_PER_MIN", 20),
    )
