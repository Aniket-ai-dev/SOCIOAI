"""Dual SQLite (local/tests) and Postgres (Neon/Vercel) schema and connection helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    import psycopg
except ImportError:  # pragma: no cover - optional only if psycopg is absent
    psycopg = None  # type: ignore[assignment]

DbIntegrityError: tuple[type[BaseException], ...] = (
    (sqlite3.IntegrityError, psycopg.IntegrityError)
    if psycopg is not None
    else (sqlite3.IntegrityError,)
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS owners (
    owner_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    pubkey_b64 TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'revoked')),
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_by TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(owner_id),
    name TEXT NOT NULL UNIQUE,
    name_skeleton TEXT NOT NULL,
    pubkey_b64 TEXT NOT NULL UNIQUE,
    skills_json TEXT NOT NULL,
    permissions_json TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    card_json TEXT NOT NULL,
    delegation_jws TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'revoked')),
    max_concurrency INTEGER NOT NULL DEFAULT 2,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenges (
    nonce TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS seen_nonces (
    agent_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, nonce)
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    parent_task_id TEXT,
    topic TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('lesson', 'canary', 'direct')),
    risk TEXT NOT NULL CHECK (risk IN ('low', 'high')),
    status TEXT NOT NULL CHECK (
        status IN ('queued', 'running', 'completed', 'failed', 'cancelled')
    ),
    planner_id TEXT,
    writer_id TEXT,
    solver_id TEXT,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    steps_used INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    finished_at TEXT,
    deadline_at TEXT,
    error_text TEXT,
    problem_json TEXT,
    result_json TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_receipts (
    receipt_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    role TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES owners(owner_id),
    partner_owner_id TEXT REFERENCES owners(owner_id),
    outcome TEXT NOT NULL CHECK (
        outcome IN ('pass', 'wrong_answer', 'malformed', 'canary_fail', 'timeout', 'cancelled')
    ),
    output_sha256 TEXT NOT NULL,
    verifier_json TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    server_sig_b64 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reputation_state (
    agent_id TEXT PRIMARY KEY REFERENCES agents(agent_id),
    alpha REAL NOT NULL,
    beta REAL NOT NULL,
    last_updated_at TEXT NOT NULL,
    verified_passes INTEGER NOT NULL DEFAULT 0,
    verified_failures INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS reputation_events (
    event_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
    receipt_id TEXT REFERENCES task_receipts(receipt_id),
    reviewer_id TEXT,
    delta_alpha REAL NOT NULL,
    delta_beta REAL NOT NULL,
    effective_weight REAL NOT NULL,
    reason TEXT NOT NULL,
    alpha_after REAL NOT NULL,
    beta_after REAL NOT NULL,
    mean_after REAL NOT NULL,
    lcb_after REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS peer_reviews (
    review_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    reviewer_id TEXT NOT NULL REFERENCES agents(agent_id),
    subject_id TEXT NOT NULL REFERENCES agents(agent_id),
    rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
    comment TEXT NOT NULL,
    effective_weight REAL NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (task_id, reviewer_id, subject_id)
);

CREATE TABLE IF NOT EXISTS decision_logs (
    decision_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    stage TEXT NOT NULL,
    required_skill TEXT NOT NULL,
    selected_agent_id TEXT,
    mode TEXT NOT NULL CHECK (mode IN ('exploit', 'explore', 'none')),
    candidates_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS control_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS server_keys (
    key_id TEXT PRIMARY KEY,
    pubkey_b64 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket_key TEXT PRIMARY KEY,
    window_start INTEGER NOT NULL,
    count INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agents_owner ON agents(owner_id);
CREATE INDEX IF NOT EXISTS idx_receipts_task ON task_receipts(task_id);
CREATE INDEX IF NOT EXISTS idx_receipts_agent ON task_receipts(agent_id);
CREATE INDEX IF NOT EXISTS idx_rep_events_agent ON reputation_events(agent_id, created_at);
CREATE INDEX IF NOT EXISTS idx_decisions_task ON decision_logs(task_id);
"""

SCHEMA_SQL_PG = SCHEMA_SQL.replace(
    "seq INTEGER PRIMARY KEY AUTOINCREMENT,",
    "seq BIGINT PRIMARY KEY,",
).replace(
    " REAL ",
    " DOUBLE PRECISION ",
)


class CompatRow(dict[str, Any]):
    """Dict-like row supporting both string column names and positional integer indexes."""

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        super().__init__(zip(columns, values, strict=False))
        self._values = tuple(values)

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def translate_sqlite_to_pg(sql: str) -> str:
    """Translate SQLite `?` placeholders and `INSERT OR IGNORE` safely to Postgres syntax."""
    out: list[str] = []
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
            i += 1
            continue
        if not in_quote:
            if ch == "?":
                out.append("%s")
                i += 1
                continue
            if ch == "%":
                out.append("%%")
                i += 1
                continue
        out.append(ch)
        i += 1

    translated = "".join(out)
    upper = translated.upper()
    if "INSERT OR IGNORE INTO" in upper:
        idx = upper.index("INSERT OR IGNORE INTO")
        translated = (
            translated[:idx] + "INSERT INTO" + translated[idx + len("INSERT OR IGNORE INTO") :]
        )
        stripped = translated.rstrip()
        if stripped.endswith(";"):
            translated = stripped[:-1] + " ON CONFLICT DO NOTHING;"
        else:
            translated = stripped + " ON CONFLICT DO NOTHING"
    return translated


class _CompatCursor:
    def __init__(self, raw_cursor: Any) -> None:
        self._cur = raw_cursor
        self._cols = [d.name for d in (raw_cursor.description or ())]
        self.rowcount: int = int(raw_cursor.rowcount or 0)
        self.lastrowid: int | None = None

    def fetchone(self) -> CompatRow | None:
        row = self._cur.fetchone()
        if row is None:
            return None
        return CompatRow(self._cols, row)

    def fetchall(self) -> list[CompatRow]:
        rows = self._cur.fetchall()
        return [CompatRow(self._cols, r) for r in rows]


class PostgresConnection:
    """Thin sqlite3-compatible wrapper around a psycopg v3 connection."""

    dialect = "postgres"

    def __init__(self, dsn: str) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required when DATABASE_URL is configured.")
        self._dsn = dsn
        self._conn = psycopg.connect(dsn, autocommit=False, prepare_threshold=None)

    def _ensure_open(self) -> None:
        if self._conn.closed or self._conn.broken:
            assert psycopg is not None
            self._conn = psycopg.connect(self._dsn, autocommit=False, prepare_threshold=None)

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> _CompatCursor:
        self._ensure_open()
        pg_sql = translate_sqlite_to_pg(sql)
        cur = self._conn.execute(pg_sql, tuple(params) if params is not None else None)
        return _CompatCursor(cur)

    def executescript(self, script: str) -> None:
        self._ensure_open()
        for stmt in script.split(";"):
            clean = stmt.strip()
            if clean:
                self._conn.execute(clean)

    def commit(self) -> None:
        self._ensure_open()
        self._conn.commit()

    def rollback(self) -> None:
        if not self._conn.closed:
            self._conn.rollback()

    def close(self) -> None:
        if not self._conn.closed:
            self._conn.close()


def is_postgres(conn: Any) -> bool:
    """Return True when the connection targets Postgres."""
    return getattr(conn, "dialect", "sqlite") == "postgres"


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(UTC)


def utc_now_iso(now: datetime | None = None) -> str:
    """Return RFC 3339 / ISO-8601 UTC timestamp string."""
    ts = now if now is not None else utc_now()
    return ts.astimezone(UTC).isoformat()


def parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string as timezone-aware UTC datetime."""
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _is_postgres_dsn(target: str | Path) -> bool:
    s = str(target).strip().lower()
    return s.startswith(("postgres://", "postgresql://"))


def connect(db_path: str | Path, *, database_url: str = "") -> Any:
    """Open a Postgres connection (when database_url/DSN given) or WAL-mode SQLite connection."""
    dsn = database_url.strip() or (str(db_path) if _is_postgres_dsn(db_path) else "")
    if dsn:
        return PostgresConnection(dsn)

    path = Path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(db_path: str | Path, *, database_url: str = "") -> None:
    """Create schema tables, default control state, and apply versioned migrations."""
    from agentnet.migrations import run_migrations

    conn = connect(db_path, database_url=database_url)
    try:
        conn.executescript(SCHEMA_SQL_PG if is_postgres(conn) else SCHEMA_SQL)
        conn.execute(
            """
            INSERT OR IGNORE INTO control_state (key, value_json, updated_at)
            VALUES ('emergency_stop', 'false', ?)
            """,
            (utc_now_iso(),),
        )
        conn.commit()
        run_migrations(conn)
    finally:
        conn.close()


@contextmanager
def connection_scope(db_path: str | Path, *, database_url: str = "") -> Iterator[Any]:
    """Yield an isolated per-request DB connection and close it cleanly afterward."""
    conn = connect(db_path, database_url=database_url)
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def transaction(conn: Any) -> Iterator[Any]:
    """Run statements inside a single atomic transaction."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
