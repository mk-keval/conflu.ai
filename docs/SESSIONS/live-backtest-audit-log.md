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

## Phase 1 - disable unverified tools + workflow sizing (2026-12-15)

- Task: Phase 1 remediation of D-89 findings (disable misleading analytics, align risk sizing, label remaining backtest page).
- Gate: A0-A3 complete; D-89 A3 hash placeholder filled.
- Commits (all pushed to `research/baseline-backtesting`):
  - `bb972f9` docs(decisions): fill D-89 A3 commit hash
  - `c09e6b3` api(backtest): disable unverified analysis endpoints
  - `8200d4c` fix(risk): use workflow stop-distance sizer
  - `fcb6c31` ui(backtest): hide unverified tools and label page
  - `2834e58` test(api): cover disabled backtest tools and workflow sizing
- Files read:
  - `backend/app/api/routers/backtest.py`, `backend/app/api/routers/filter_sweep.py`, `backend/app/api/exceptions.py`
  - `backend/app/api/routers/risk.py`, `backend/app/infrastructure/risk/position_sizing.py`
  - `frontend/src/components/backtest/BacktestPage.tsx`, `frontend/src/App.tsx`, `frontend/src/types/backtest.ts`
  - `docs/DECISIONS/D-89-live-backtest-audit.md`
- Files written:
  - API routes now raise `DisabledEndpointError` (410 `DISABLED_UNVERIFIED`) for walk-forward, Monte Carlo, optimizer, regimes, comparison and filter sweeps.
  - Risk position-size route now uses `compute_position_size_pct` from the workflow path.
  - Backtest UI hides disabled tools and showed the D-89 unverified banner.
  - `backend/tests/test_phase1_api_honesty.py` added.
  - This log entry.
- Verification:
  - `python -m pytest backend/tests/test_phase1_api_honesty.py -q` => 9 passed.
  - Phase 1 + sizing/walk-forward/Monte Carlo focused suite => 45 passed.
  - `cd frontend; npx tsc --noEmit --project tsconfig.json` passed.
- Notes:
  - `/api/v1/backtest/{run_id}/report` stayed enabled for stored metrics only.
  - Disabling was implemented with a dedicated exception, not code deletion, so it is easy to undo.

## Phase 2 - research engine behind the backtest API (2026-12-16)

- Task: replace the remaining unverified `/backtest` runtime path with a thin adapter around the trusted research engine; keep old engine code for validation callers.
- Gate: Phase 1 tests passed and pushed at `2834e58`.
- Files read:
  - `backend/app/research/engine.py`, `data.py`, `metrics.py`, `setups.py`, `indicators.py`
  - `scripts/run_research_baseline.py` (pipeline/validation rules, seed 42, span tolerance, evaluation window)
  - `backend/app/api/dependencies.py`, `api/routers/backtest.py`, `api/schemas.py`
  - `backend/app/core/database.py` (backtest table DDL and DuckDB row behaviour)
  - `frontend/src/components/backtest/*`, `frontend/src/api/backtest.ts`, `frontend/src/types/backtest.ts`
- Files written (included in this commit; commit hash is the hash of the commit containing this entry):
  - `backend/app/infrastructure/backtest/research_adapter.py` (new): span-keyed data load, setup signals, ATR exits, next-open entries, fixed ATR-risk sizing, seed 42, research metrics, caveats, persistence.
  - `backend/app/api/dependencies.py`: backtest dependency now returns `ResearchBacktestAdapter`.
  - `backend/app/api/routers/backtest.py`: `POST /api/v1/backtest` runs the adapter; `GET` result/trades/equity and report endpoints now handle DuckDB tuple rows; report reads domain `metrics_json`.
  - `backend/app/api/schemas.py`: result contract adds `engine`, `setup`, `caveats`, `start`, `end`.
  - `frontend/src/types/backtest.ts`: research setup list and nullable metric fields.
  - `frontend/src/components/backtest/BacktestForm.tsx`: setup/risk-per-trade inputs; old sizing picker removed.
  - `frontend/src/components/backtest/BacktestPage.tsx`, `BacktestResult.tsx`: research-engine label and caveat list; `RegimeTimeline` removed from result view.
  - `frontend/src/components/backtest/MetricsCards.tsx`: `—` for unsupported `sqn`/`ulcer`/`calmar`.
  - `backend/tests/test_phase2_research_adapter.py` (new): adapter/API/persistence/tuple-row/report tests.
  - This log entry.
- GitNexus impact:
  - `get_backtest_engine`, `run_backtest`, `get_backtest`, `get_backtest_trades`, `get_backtest_equity`, `generate_report`, `BacktestResult`, `MetricsCards`, `BacktestForm`, `BacktestPage`: all LOW upstream risk.
  - `gitnexus_detect_changes({scope:"all",repo:"conflu.ai"})` reported aggregate HIGH because the UI render chain plus backtest route were touched; per-symbol impacts were LOW, as expected.
- Verification:
  - `python -m pytest backend/tests/test_phase2_research_adapter.py -q` => 12 passed.
  - Phase 1 + Phase 2 + sizing/walk-forward/Monte Carlo focused suite => 57 passed.
  - `cd frontend; npx tsc --noEmit --project tsconfig.json` passed.
  - Full backend suite => 4 failed, 1255 passed, 42 warnings; the 4 failures are the pre-existing date-dependent `test_insider_cluster.py` `W-SUN` week-boundary tests (today is Wednesday 2026-12-16), unrelated to Phase 2 and untouched by this change.
- Notes:
  - `run_portfolio` itself was not modified; the adapter wraps it.
  - Old `BacktestEngine` remains for validation modules, `deep_analysis.py`, `walk_forward.py` and `optimization.py`; deletion deferred until those callers are retired.
  - Unsupported setups, non-`fixed` sizing, short panels and span mismatches fail loudly with 422 instead of producing numbers.

## Phase 3 - live trade path read-only audit (2026-12-16)

- Task: audit screens -> gate -> exit rules -> workflow sizing -> journal for wrong prices, wrong stops, missed exits and rounding.
- Gate: Phase 2 committed/pushed at `2ec5898`; Phase 3 is read-only and no source fix was requested.
- Branch/HEAD: `research/baseline-backtesting` @ `2ec5898`.
- GitNexus:
  - Resource `gitnexus://repo/conflu.ai/context` first reported the index 6 commits behind HEAD.
  - `npx gitnexus analyze` completed in 99.5s (22,855 nodes / 36,703 edges / 638 clusters / 300 flows); no stale-index warning remained.
  - Used process-grouped `gitnexus.query` for the trade path, then direct source reads for evidence. No symbol was modified, so per-symbol impact analysis was not required.
- Files read (code/config):
  - `backend/app/api/routers/workflow.py` (`_attached_gate`, `_reevaluate_portfolio_fit`, enforce candidate collection, `_build_row`, sync-exits)
  - `backend/app/domain/workflow/gate.py`, `sizing.py`, `exits.py`, `exit_policy.py`, `pending.py`, `pending_service.py`, `journal.py`, `journal_store.py`, `pnl.py`, `verification.py`
  - `backend/app/domain/ticker_analysis/orchestrator.py`, `synthesis.py`, `macro_overlay.py`, `technical.py`
  - `backend/app/infrastructure/professional/morning_brief.py`, `backend/app/infrastructure/professional/regime_selector.py` (targeted grep only)
  - `config/regime_screens.yaml`
  - `docs/PAPER_TRADING/PIPELINE_AUDIT.md` (prior context only; not modified)
  - `docs/audits/LIVE_BACKTEST_AUDIT.md`, `docs/SESSIONS/live-backtest-audit-log.md` (gates)
- Files written:
  - `docs/audits/LIVE_BACKTEST_AUDIT.md` (appended Phase 3 section with 11 verdicts, counts, quotes and scope exclusions)
  - `docs/SESSIONS/live-backtest-audit-log.md` (appended this entry)
- Git status/diff (before commit):
  - `git status --short` => ` M docs/SESSIONS/live-backtest-audit-log.md`, ` M docs/audits/LIVE_BACKTEST_AUDIT.md`
  - `git diff --stat` => `docs/SESSIONS/live-backtest-audit-log.md | 43 ++++++++++++++++++++++++++++++++++++-`, `docs/audits/LIVE_BACKTEST_AUDIT.md | 83 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++`, `2 files changed, 125 insertions(+), 1 deletion(-)`.
- Verdict counts:
  - CONFIRMED: 7 (HIGH 4, MEDIUM 2, LOW 1)
  - UNCLEAR: 1
  - NOT PRESENT: 2
  - N/A: 1
- Findings summary:
  - HIGH: gate evaluated pre-macro and never recomputed; macro geometry anchored to `entry_zone_high` while plan uses `entry_low`; macro size multiplier ignored by live sizing; no structural anchor falls back to a manufactured 2% stop.
  - MEDIUM: `ranging` config unreachable from the regime label map; choppy menu trend-heavy with no cross-screen rank/daily cap.
  - LOW: rounding/precision differs between gate/journal/fill/exit paths.
  - UNCLEAR: family rows with no targets would never exit; live synthesis rejects them, so a read-only DB query would settle reachability.
  - NOT PRESENT: T+1 look-ahead fills; time-stop off-by-one.
  - N/A: 2y daily window is longer than the longest explicit 60-day hold limit in the read code.
- Skipped / notes:
  - No tests, backtests, servers, data downloads, DB queries, or probe scripts were run.
  - No source/config/UI/test change was made; fixes require a separate approved task.
  - `gitnexus_detect_changes({scope:"all",repo:"conflu.ai"})` ran before commit: `changed_count=5`, `changed_files=2`, `affected_count=0`, `risk_level=low`; only documentation sections were touched and no execution flows were affected.

  - `sqn`/`ulcer_index` are `null` and rendered as `—`; `win_rate` is converted to percent for the UI; domain `metrics_json` keeps signed drawdown for reports.
