# D-91: Disable legacy-engine TV screener backtest endpoints

**Date:** 2026-12-19
**Status:** Implemented and pushed; both legacy paths return HTTP 410 (`DISABLED_UNVERIFIED`).
**Branch:** `research/baseline-backtesting`

**Commits:**

| Task | Commit | Message |
|---|---|---|
| Disable endpoints | `aaceb76` | `fix(api): disable legacy engines on TV screener endpoints` |

**Related:** [D-89](D-89-live-backtest-audit.md), [D-90](D-90-live-replay-verification-and-consistency-fixes.md), [LIVE_BACKTEST_AUDIT.md](../audits/LIVE_BACKTEST_AUDIT.md), [live-backtest-audit-log.md](../SESSIONS/live-backtest-audit-log.md)

---

## 1. Why this decision was made

The D-90 verification revisit found two remaining old-engine paths that were still API-reachable and outside the Phase 1 disable pass:

- `POST /api/v1/screen/tv/backtest/external` ran `ExternalBacktestEngine` (D-89 HIGH C5 pre-sized entry from signal close; HIGH C6 same-bar slot/cash recycling).
- `POST /api/v1/screen/tv/analyze` defaulted `include_backtest=True` and called `DeepAnalysisOrchestrator._run_backtest` using the old `BacktestEngine` (D-89 HIGH C4 same-bar look-ahead).

Generated API types kept both endpoints callable. Current frontend callers were confined to unused components (`DetailPanel.tsx`, `FilterSweepPage` / `SimpleBacktestForm`; `runSimpleBacktest` posts to the nonexistent `/api/v1/backtest/external`).

## 2. Decision

**User choice: disable both endpoints** (consistent with Phase 1), rather than migrating them to the Phase 2 research adapter.

- `POST /api/v1/screen/tv/backtest/external` now raises `DisabledEndpointError("External template backtest")` (HTTP 410, code `DISABLED_UNVERIFIED`). Legacy handler body and imports (`ExternalBacktestEngine`, `BacktestConfig`, `OHLCVFetcher`, `uuid`) were removed from the router.
- `POST /api/v1/screen/tv/analyze` rejects an explicit `include_backtest=True` with `DisabledEndpointError("Deep analysis backtest")` (HTTP 410, `DISABLED_UNVERIFIED`). `DeepAnalysisRequest.include_backtest` now defaults to `False`; the handler calls the engine with `include_backtest=False` and always returns `"backtest": null`.
- `include_risk` is unchanged. The underlying `DeepAnalysisOrchestrator` code remains in the repository but cannot run its legacy backtest through this API.

## 3. Verification

- Added `test_tv_screener_old_engine_endpoints_disabled` (both endpoints raise 410 with `DISABLED_UNVERIFIED` and a D-89 message) and `test_tv_screener_analyze_without_backtest_allowed` (default request calls the engine with `include_backtest=False` and returns `backtest=None`) to `backend/tests/test_phase1_api_honesty.py`; updated `backend/tests/test_tv_screener.py::TestDeepAnalysisRequest::test_valid_request` for the new default.
- Focused tests (`test_phase1_api_honesty.py`, `test_tv_screener.py`, `test_tv_engine.py`): `63 passed`.
- GitNexus impact before edits was LOW (0 upstream) for each symbol. `detect_changes(scope=all)` after edits reported 16 changed symbols, 7 affected processes (the old `Run_external_backtest → ...` flows, intentionally severed), and HIGH risk because those flows were removed.
- Full backend suite after the change: `1 failed, 1314 passed, 43 warnings`; the sole failure is the date-dependent/environmental `backend/tests/test_insider_cluster.py::TestDetectInsiderCluster::test_finding_truncates_many_buyers`. The Swagger UI e2e passed in this run.
- Ruff check on the four touched files reported only pre-existing warnings unrelated to the new lines.

## 4. What was not done

- No migration of either endpoint to the Phase 2 research adapter.
- No deletion of the legacy engine modules; they are simply unreachable through these routes.
- No schema migration, and no change to the forward scorecard, D-75 pass bar, kill rule, or sample versions.
