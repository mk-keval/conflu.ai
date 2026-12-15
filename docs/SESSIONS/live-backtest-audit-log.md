# Live backtest audit work log

Append-only. Do not alter prior rows.

## A0 — Inventory (2026-12-15)

- Task: A0 inventory (read-only map of live backtest/validation stack and reachability)
- Branch/HEAD: `research/baseline-backtesting` @ `000676178c1dc83444e2f77928a3e0209c7e71f3`
- Files read (code/docs):
  - `backend/app/infrastructure/backtest/*.py` (file list, line counts, defs, top docstrings)
  - `backend/app/infrastructure/validation/*.py` (file list, line counts, defs, top docstrings)
  - `backend/app/api/dependencies.py`
  - `backend/app/api/routers/backtest.py`
  - `backend/app/api/routers/filter_sweep.py`
  - `backend/app/api/routers/tv_screener.py` (lines 1-505)
  - `backend/app/api/routers/workflow.py` (replay-related lines only, via grep context)
  - `backend/app/domain/workflow/replay_store.py` (name/grep confirmation only)
  - `backend/app/infrastructure/risk/position_sizing.py` (caller grep confirmation only)
  - `frontend/src/api/backtest.ts` (route caller mapping via grep)
  - `frontend/src/api/*` listing
  - `frontend/src/App.tsx` (filter-sweep route via grep)
  - `frontend/src/types/__generated__/openapi.json` / `api.ts` (route presence via grep)
  - `docs/DECISIONS/index.md` (D-88 style reference)
- Files written:
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (created, A0 sections filled; A1/A2/A3 pending)
  - `docs/SESSIONS/live-backtest-audit-log.md` (created, this entry)
- Git status (before commit):
  - `git status --porcelain` => `?? docs/audits/` (then also this log once created)
  - `git diff --stat` => (empty; new untracked files only)
- Skipped / notes:
  - No code modified. No tests/backtests/servers/data downloads/probe scripts run.
  - Reachability classified by import/caller grep; "UNUSED" means no callers outside own file and tests found by targeted grep (not proof of impossibility).
  - `backend/app/api/routers/workflow.py` references `domain.workflow.replay_store` (different module) — not counted as a caller of `infrastructure/backtest/replay.py`.
  - Frontend mapping anomaly noted factually: `frontend/src/api/backtest.ts` calls `POST /api/v1/backtest/external` while tv_screener exposes `POST /api/v1/screen/tv/backtest/external` (generated types include the tv_screener path).
