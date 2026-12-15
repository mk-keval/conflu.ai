# D-89: Live backtest stack audit (READ-ONLY)

**Date:** 2026-12-15
**Status:** Recorded findings only, no code changed, no decision on fixes yet.
**Branch:** `research/baseline-backtesting`
**Commits:**

| Task | Commit | Message |
|---|---|---|
| A0 | `d792d83` | `docs(audit): live backtest stack inventory (A0)` |
| A1 | `bab64d6` | `docs(audit): live backtest engines checklist (A1)` |
| A2 | `abe479d` | `docs(audit): live analytics, validation and sizing checklist (A2)` |
| A3 | `<this commit>` | `docs (audit): live backtest audit summary and D-89 (A3)` |

**Related:** [D-88](D-88-research-h17-correction.md), [D-80](D-80-research-baseline-remediation.md), [D-81](D-81-research-baseline-v2-honesty-and-controls.md), [D-82](D-82-research-baseline-v3-engine-realism.md), [LIVE_BACKTEST_AUDIT.md](../audits/LIVE_BACKTEST_AUDIT.md), [live-backtest-audit-log.md](../SESSIONS/live-backtest-audit-log.md)

---

## 1. Why this audit was made

A READ-ONLY audit was requested to map the live backtesting/validation stack and check it against known bug classes from D-79..D-83/D-88 (timing/look-ahead, sizing/cash realism, fee/slippage semantics, end-of-data closure/reconciliation, survivorship/data alignment, metric/validation honesty, and live position-sizing wiring). No code was changed and no fix/retirement decision was made.

## 2. Scope and method (recorded)

- Scope: `backend/app/infrastructure/backtest/` and `backend/app/infrastructure/validation/`, plus the live-risk position-sizing path (`backend/app/infrastructure/risk/position_sizing.py`, `backend/app/infrastructure/backtest/sizing.py`, `backend/app/infrastructure/risk/engine.py` context).
- Method: static code reading + targeted `grep`/`git` evidence only. No tests, no backtests, no servers, no app runs, no data downloads, no probe scripts.
- Verdicts used: `CONFIRMED` / `NOT PRESENT` / `UNCLEAR` / `N/A` (definitions in `docs/audits/LIVE_BACKTEST_AUDIT.md`).

## 3. Reachability (A0)

- `backend.app.research` imports: none found in audited backtest/validation stack.
- API-reachable engines: `external_backtest.py` (`/screen/tv/backtest/external`), `filter_sweep_engine.py` + `lightweight_engine.py` (`/filter-sweep/*`).
- Internal/non-API callers found: `engine.py` (TV screener service, scripts), `metrics.py` (walk_forward/replay), `position_sizing.py`/`sizing.py` (risk/portfolio/services).
- UNUSED (no app/script/test callers found by targeted grep, not audited): `kissbt_engine.py`; `replay.py`/`replay_data.py`/`replay_rules.py` (workflow uses `domain.workflow.replay_store`, different module); all `validation/*` modules.

## 4. Findings summary (A1-A3)

- CONFIRMED: 43 (HIGH 18, MEDIUM 23, LOW 2)
- UNCLEAR: 21
- NOT PRESENT: 6 (recorded across audited modules/checks)
- N/A: 124 (check/module not applicable)

High-severity CONFIRMED themes (evidence in `docs/audits/LIVE_BACKTEST_AUDIT.md`):
- Same-bar signal/fill or pre-sized next-open fills in `engine.py`, `external_backtest.py`, `lightweight_engine.py`, `filter_sweep_engine.py` (C4/C5/C6 where confirmed).
- Same-bar slot/cash recycling and no final-position closure/reconciliation in `external_backtest.py`, `lightweight_engine.py`, `filter_sweep_engine.py` (C6/C12 where confirmed).
- Filter sweep signal window hardcoded (`2025-07-01`/`2026-06-01`) independent of sweep config (C1).
- Monte Carlo uses synthetic/fixed-seed returns instead of base backtest daily returns (C17) and bar-count CAGR (C14).
- Walk-forward optimizer uses random placeholder metrics and no real OOS evaluation (C19/C21).
- Optimization selects best in-sample result with no OOS/overfitting guard (C18/C21).
- Regime detection fits/predicts and computes volatility quantiles on full sample (C20).
- Comparison "significance" is arbitrary two-sided approximation, not bootstrap/one-sided control test (C16/C17/C21).
- Live sizing uses ATR*multiplier model with no integer rounding/costs and silent defaults/fallbacks (S2-S6; S1 not present as stop>entry bug because model is not stop-price-based).

## 5. What was not done

- No code/config/tests/data changed.
- No tests/backtests/servers/data downloads/probe scripts run.
- No UNUSED modules audited beyond reachability.
- No UNCLEAR items settled (vectorbt internals, fetcher cache semantics, runtime traces).
- No fix/retirement recommendation or decision.

## 6. Artifacts

- Audit report: `docs/audits/LIVE_BACKTEST_AUDIT.md`
- Work log (append-only): `docs/SESSIONS/live-backtest-audit-log.md`
- This decision record: `docs/DECISIONS/D-89-live-backtest-audit.md`
