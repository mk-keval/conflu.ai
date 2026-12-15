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

## A2  Analytics, validation and live sizing (2026-12-15)

- Task: A2 analytics/validation/live sizing audit (C13,C14,C16,C17,C18,C19,C20,C21 + S1-S6)
- Gate: A0 and A1 present in work log and not marked failed.
- Files read (code/docs):
  - `docs/SESSIONS/live-backtest-audit-log.md` (gate)
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (existing A0/A1 context; A2 section already present)
  - `backend/app/infrastructure/backtest/metrics.py`
  - `backend/app/infrastructure/backtest/monte_carlo.py`
  - `backend/app/infrastructure/backtest/walk_forward.py`
  - `backend/app/infrastructure/backtest/optimization.py`
  - `backend/app/infrastructure/backtest/regimes.py`
  - `backend/app/infrastructure/backtest/comparison.py`
  - `backend/app/infrastructure/backtest/reporting.py`
  - `backend/app/infrastructure/backtest/filter_sweep.py` (C14/C21 context)
  - `backend/app/infrastructure/backtest/sizing.py`
  - `backend/app/infrastructure/risk/position_sizing.py`
  - `backend/app/infrastructure/risk/engine.py` (caller/context for live sizing path)
  - `backend/tests/` sizing-related test names (targeted grep/listing only; no tests run)
- Files written:
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (A2 section filled: Part 1 analytics/validation verdicts + Part 2 S1-S6)
  - `docs/SESSIONS/live-backtest-audit-log.md` (appended this entry)
- Git status/diff (before commit):
  - `git status --porcelain` => ` M docs/audits/LIVE_BACKTEST_AUDIT.md`
  - `git diff --stat` => `docs/audits/LIVE_BACKTEST_AUDIT.md | 256 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++-` / `1 file changed, 255 insertions(+), 1 deletion(-)` (log append will also appear in commit)
- Verdict counts (A2 modules audited):
  - `metrics.py`: CONFIRMED=0, NOT PRESENT=0, UNCLEAR=3, N/A=5
  - `monte_carlo.py`: CONFIRMED=3, NOT PRESENT=1, UNCLEAR=0, N/A=4
  - `walk_forward.py`: CONFIRMED=3, NOT PRESENT=0, UNCLEAR=0, N/A=5
  - `optimization.py`: CONFIRMED=2, NOT PRESENT=0, UNCLEAR=0, N/A=6
  - `regimes.py`: CONFIRMED=2, NOT PRESENT=0, UNCLEAR=1, N/A=5
  - `comparison.py`: CONFIRMED=3, NOT PRESENT=0, UNCLEAR=0, N/A=5
  - `reporting.py`: CONFIRMED=0, NOT PRESENT=1, UNCLEAR=0, N/A=7
  - `filter_sweep.py`: CONFIRMED=1, NOT PRESENT=0, UNCLEAR=1, N/A=6
  - `validation/*`: UNUSED, not audited (A0 no app/api/domain/script/test callers found)
  - S1-S6 (live sizing): S1 NOT PRESENT, S2 CONFIRMED HIGH, S3 CONFIRMED MEDIUM, S4 CONFIRMED MEDIUM, S5 CONFIRMED MEDIUM, S6 CONFIRMED MEDIUM
- Skipped / notes:
  - No code modified; no tests/backtests/servers/data downloads/probe scripts run.
  - Did not audit `validation/*` modules per A0 UNUSED classification (noted in report).
  - `position_sizing.py` and `sizing.py` audited as live-sizing path (S1-S6) per instructions; C13-C21 mostly N/A/targeted only where applicable.

## A3 - Summary and D-89 (2026-12-15)

- Task: A3 summary (CONFIRMED/UNCLEAR tables, counts, UNUSED list, "What this audit did NOT do") + D-89 decision record + index update
- Gate: A0/A1/A2 present in work log and not marked failed.
- Files read (docs/evidence):
  - `docs/SESSIONS/live-backtest-audit-log.md` (gate)
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (A1/A2 verdict rows and A3 placeholder; scanned CONFIRMED/UNCLEAR rows)
  - `docs/DECISIONS/D-88-research-h17-correction.md` (style/reference)
  - `docs/DECISIONS/index.md` (style/top-line placement)
- Files written:
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (replaced A3 pending with summary tables/counts/UNUSED/not-done)
  - `docs/DECISIONS/D-89-live-backtest-audit.md` (created; status "Recorded findings only, no code changed, no decision on fixes yet"; includes A0/A1/A2 hashes and A3 commit placeholder)
  - `docs/DECISIONS/index.md` (added D-89 top line with counts/HIGH count)
  - `docs/SESSIONS/live-backtest-audit-log.md` (appended this entry)
- Git status/diff (before commit, before log append shown as modified in this entry):
  - `git status --porcelain` => ` M docs/DECISIONS/index.md`, ` M docs/audits/LIVE_BACKTEST_AUDIT.md`, `?? docs/DECISIONS/D-89-live-backtest-audit.md`
  - `git diff --stat` => `docs/DECISIONS/index.md | 1 +`, `docs/audits/LIVE_BACKTEST_AUDIT.md | 117 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++-`, `2 files changed, 117 insertions(+), 1 deletion(-)` (plus new D-89 file and this log append in commit)
- Verdict totals (from A3 summary):
  - CONFIRMED: 43 (HIGH 18, MEDIUM 23, LOW 2)
  - UNCLEAR: 21
  - NOT PRESENT: 6 (recorded across audited modules/checks)
  - N/A: 124
- Skipped / notes:
  - No code modified; no tests/backtests/servers/data downloads/probe scripts run.
  - Did not audit UNUSED modules beyond reachability classification.
  - Did not add fix/retirement recommendations.
  - Fixed an accidental whole-file line-ending rewrite during A3 drafting by restoring from HEAD and reapplying only the A3 section (final diff scoped to A3 section).
