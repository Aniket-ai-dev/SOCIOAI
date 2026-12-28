# Baseline Test Results

**Recorded:** 2026-12-28 on `main` @ `c8adc92` (before any SocioAI edits).

## Commands Executed (Read-Only)

1. `uv run ruff check src tests api`
   - Exit code: `0`
   - Output: `All checks passed!`
2. `cd frontend && npx tsc --noEmit`
   - Exit code: `0`
   - Output: clean (no TypeScript errors).
3. `uv run pytest -m "not e2e" -v`
   - Exit code: `0`
   - Result: `36 passed, 1 deselected, 1 warning in 5.41s`
   - Warning: `a2a/utils/telemetry.py:119` (`DeprecationWarning: Legacy A2A tracing is deprecated...`).
   - Deselected: `tests/test_e2e_real.py` (opt-in live Gemini API quota test — not executed).
4. `frontend` build / unit tests:
   - `vitest` / `@playwright/test` were not yet installed at baseline.
   - `vite build` was not run during read-only audit to avoid mutating `frontend/dist/`.
