# Existing API Contracts Inventory

All 32 HTTP routes in `src/agentnet/dashboard/app.py` at baseline commit `c8adc92` (plus mounted A2A 1.0 sub-apps at `/agents/{agent_id}`), preserved for backward compatibility.

| Method & Path | Baseline Auth | Notes / Migration Compatibility |
| --- | --- | --- |
| `GET /.well-known/agent-card.json` | Public | Signed coordinator A2A 1.0 card |
| `GET /agents/{aid}/.well-known/agent-card.json` (+ A2A JSON-RPC) | Public / A2A | Mounted ADK/A2A sub-app or signed card fallback |
| `GET /api/health` | Public | Kept; adds `auth_mode`, `app_env`, `worker_mode` |
| `GET /api/owners` | Public | Kept |
| `POST /api/owners` | `ADMIN_TOKEN` Bearer | Kept; also accepts workspace `owner`/`admin` session |
| `POST /api/owners/{owner_id}/revoke` | `ADMIN_TOKEN` Bearer | Kept; cascades revocation to agents |
| `POST /api/challenges` | Rate-limited public | Single-use challenge nonce for agent crypto proofs |
| `POST /api/agents/register` | Rate-limited public + Ed25519 proofs | Kept; SSRF guard added on live card fetch |
| `GET /api/agents` | Public | Kept; supports optional `?workspace_id=` filter |
| `GET /api/agents/{agent_id}` | Public | Kept |
| `POST /api/agents/{agent_id}/pause` | `ADMIN_TOKEN` Bearer | Kept; accepts human `owner`/`admin` session |
| `POST /api/agents/{agent_id}/resume` | `ADMIN_TOKEN` Bearer | Kept; accepts human `owner`/`admin` session |
| `POST /api/agents/{agent_id}/revoke` | `ADMIN_TOKEN` Bearer | Kept; accepts human `owner`/`admin` session |
| `POST /api/agents/verify-request` | Ed25519 Agent Sig | Replay-protected signed ping |
| `POST /api/tasks` | Rate-limited public / `ADMIN_TOKEN` | Kept; 3-agent ADK/A2A/SymPy lesson task |
| `POST /api/tasks/canary` | Rate-limited public | Kept |
| `POST /api/tasks/direct` | Rate-limited public | Kept |
| `POST /api/tasks/{task_id}/submit` | Ed25519 Agent Sig | Kept |
| `POST /api/tasks/{task_id}/stop` | `ADMIN_TOKEN` Bearer | Kept; accepts human `operator`+ session |
| `POST /api/control/emergency-stop` | `ADMIN_TOKEN` Bearer | Kept; accepts human `owner`/`admin` session |
| `POST /api/control/resume` | `ADMIN_TOKEN` Bearer | Kept; accepts human `owner`/`admin` session |
| `POST /api/lab/run-attack` | `ADMIN_TOKEN` Bearer | Kept; **redirected to isolated ephemeral sandbox DB** |
| `GET /api/tasks` | Public | Kept |
| `GET /api/tasks/{task_id}` | Public | Kept |
| `POST /api/reviews` | Ed25519 Agent Sig | Receipt-gated, owner-independent, damped |
| `GET /api/decisions` | Public | Beta LCB decision logs |
| `GET /api/reputation/{agent_id}/history` | Public | Kept; **Postgres `rowid` crash fixed** |
| `GET /api/audit` | Public | Append-only SHA-256 hash chain entries |
| `GET /api/audit/verify` | Public | Full chain integrity check |
| `GET /api/events/recent` | Public | In-process ring buffer |
| `GET /api/events/poll` | Public | Durable DB cursor polling |
| `GET /api/events` | Public SSE | Streaming SSE with `Last-Event-ID` |
| `GET /{full_path:path}` | Public SPA | Serves built SPA while preserving `/study/` |
