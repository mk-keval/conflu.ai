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

## A1 — Engines checklist (2026-12-15)

- Task: A1 engine audit (checks C1-C12, C15, C16, C21)
- Gate: A0 present in work log and not marked failed.
- Files read (code/docs):
  - `docs/DECISIONS/D-80-research-baseline-remediation.md` (Context/What changed)
  - `docs/DECISIONS/D-81-research-baseline-v2-honesty-and-controls.md` (Context/What changed)
  - `docs/DECISIONS/D-82-research-baseline-v3-engine-realism.md` (Context/Decision/What changed)
  - `docs/DECISIONS/D-88-research-h17-correction.md` (Context/correction rules)
  - `backend/app/infrastructure/backtest/engine.py` (full key sections: 1-260, 240-360, 382-499)
  - `backend/app/infrastructure/backtest/external_backtest.py` (1-260, 260-380, 390-560, 560-680, 680-880)
  - `backend/app/infrastructure/backtest/lightweight_engine.py` (1-220)
  - `backend/app/infrastructure/backtest/filter_sweep_engine.py` (1-260, 330-450, 590-716)
  - `backend/app/infrastructure/backtest/signals.py` (1-160)
  - `backend/app/infrastructure/backtest/ledger.py` (1-120)
  - `backend/app/infrastructure/backtest/metrics.py` (1-200)
  - `backend/app/infrastructure/backtest/sizing.py` (1-160, tail)
  - `backend/app/infrastructure/backtest/models.py` (1-140)
- Files written:
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (replaced A1 pending with traces + verdict tables + quotes)
  - `docs/SESSIONS/live-backtest-audit-log.md` (appended this entry)
- Git status/diff (before commit):
  - `git status --porcelain` => ` M docs/audits/LIVE_BACKTEST_AUDIT.md` (plus this log after append)
  - `git diff --stat` => `docs/audits/LIVE_BACKTEST_AUDIT.md | 374 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++-` / `1 file changed, 373 insertions(+), 1 deletion(-)`
- Verdict counts (A1 modules audited):
  - `engine.py`: CONFIRMED=2, NOT PRESENT=1, UNCLEAR=8, N/A=5
  - `external_backtest.py`: CONFIRMED=4, NOT PRESENT=3, UNCLEAR=4, N/A=5
  - `lightweight_engine.py`: CONFIRMED=7, NOT PRESENT=0, UNCLEAR=1, N/A=8
  - `filter_sweep_engine.py`: CONFIRMED=9, NOT PRESENT=0, UNCLEAR=2, N/A=5
  - `signals.py`: CONFIRMED=2, NOT PRESENT=0, UNCLEAR=0, N/A=14
  - `ledger.py`: CONFIRMED=1, NOT PRESENT=0, UNCLEAR=2, N/A=13
  - `kissbt_engine.py`: UNUSED, not audited
  - `replay.py+replay_data.py+replay_rules.py`: UNUSED, not audited
- Skipped / notes:
  - No code modified; no tests/backtests/servers/data downloads/probe scripts run.
  - Some checks are UNCLEAR where behavior depends on vectorbt internals (engine.py) or external fetcher cache semantics (external_backtest.py C1); noted in tables with settling tests.
  - Did not audit `kissbt_engine.py` and replay modules per A0 UNUSED classification (one-line noted in report).
