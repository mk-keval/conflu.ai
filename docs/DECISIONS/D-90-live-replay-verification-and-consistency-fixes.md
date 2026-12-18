# D-90: Append-only live replay verification and live-decision consistency fixes

**Date:** 2026-12-18
**Status:** Implemented and pushed; D1 `r1 >= 1.0` policy remains open.
**Branch:** `research/baseline-backtesting`

**Commits:**

| Task | Commit | Message |
|---|---|---|
| Append path | `6af0b6f` | `feat(replay): add non-destructive labeled append_run path` |
| Consistency fixes | `6a73184` | `fix(live-trade): enforce post-macro geometry and action scoring` |
| Counterfactual script | `6ae063a` | `chore(audit): add read-only rejection counterfactual analyzer` |
| Artifacts | `088ada8` | `docs(backtests): record appended replay and rejection counterfactual` |

**Related:** [D-89](D-89-live-backtest-audit.md), [LIVE_BACKTEST_AUDIT.md](../audits/LIVE_BACKTEST_AUDIT.md), [live-backtest-audit-log.md](../SESSIONS/live-backtest-audit-log.md), [appended replay](../backtests/replay_20261218_141528.json), [rejection counterfactual](../backtests/live_rejection_counterfactual_20261218.json)

---

## 1. Why this decision was made

D-89 Phase 3 and the rejection/fill fix pass identified live-decision faults that could turn an analysis outcome into a sizing rejection, book a stale fill, or emit an inverted long plan. Those fixes were applied and verified in `7d69577`. This record closes the verification loop:

1. re-run the four-month replay without deleting the baseline row;
2. pair every live rejection with the next session's actual bar, without pretending an unsubmitted limit order filled; and
3. close the remaining internal inconsistencies found while investigating the rejection evidence.

## 2. Decisions

### D-90-1 — Replay is append-only; run 2 stays the baseline

`replay_store.append_run()` inserts a new labeled run and its trades; `replace_run()` and delete paths were left unchanged and were not invoked. A pre-append backup was written to `data/backups/paper_trades_pre_append_20261218.db`.

`run_paper_replay.py --append` records purpose, window, rules version, code version, costs, risk, account value, and baseline run id. The new run is **run 3**, labelled `code_version=6af0b6f`, `baseline_run_id=2`, window `2026-08-20..2026-10-19`, costs `10 bps` fees + `5 bps` slippage, `risk_pct=1.0`, `account_value=100000.0`.

| Run | Trades | Win rate | Expectancy R | Profit factor R | P&L USD | Avg hold bars |
|---|---:|---:|---:|---:|---:|---:|
| 2 (baseline) | 371 | 0.3073 | -0.2029 | 0.6338 | -99,788.03 | 8.43 |
| 3 (appended) | 616 | 0.4140 | +0.0104 | 1.0208 | -31,434.49 | 9.62 |

Post-run read-only counts: `paper_trades=14`, `pending_orders=20`, `rejections=181`, `workflow_runs=29` (unchanged); `replay_runs=(2,3)`, `replay_trades=(371,616)` by run. The shell exit code 1 was PowerShell treating the pre-existing `CONFLU_SHARE__SECRET_KEY is not set` stderr warning as an error; the replay log's `replay.stored mode=append rows=616 run_id=3` confirms success.

The appended replay verifies the earlier fixes as of `6af0b6f`; it does **not** include the later `6a73184` consistency fixes. A rerun after that commit is optional and would need a new label.

### D-90-2 — Rejection counterfactual is analysis only

`scripts/analyze_live_rejections.py` reads `data/paper_trades.db` in read-only mode, pairs each rejection with the first daily bar strictly after `date_seen`, and parses planned entry/stop from rejection notes. MFE/MAE are measured from the planned entry over 20 sessions. An unsubmitted limit order is **not** assumed to have filled.

Result (`docs/backtests/live_rejection_counterfactual_20261218.json`): 181 rejections, 145 with a T+1 bar, 126 symbols with data. Window `2026-10-19..2026-12-17`, `code_version=6af0b6f`.

This evidence explains the investigation but does not change the forward sample or scorecard.

### D-90-3 — One central action-score map

`macro_overlay.ACTION_TO_SCORE` is now the only action→score map; `action_to_score()` is used by `synthesise`, `_attach_fallback_gate`, and `get_market_regime_adjustment`. `STRONG BUY` scores `1.0` instead of falling through to neutral, and unknown actions score `0.0`. This removes the TMO-style inconsistency where a top-conviction long was treated as neutral by macro skip logic.

### D-90-4 — Enforce long geometry after macro, at the source

`macro_overlay.long_geometry_error()` checks stop < every available entry anchor (`entry_basis`, `entry_zone_low`, `entry_zone_high`) and target > every anchor. `apply_macro_adjustment()` now applies that check after macro changes: an invalid long is downgraded to `WATCH`, conviction capped at 4, levels/targets/trade plan cleared, `plan_rejection="geometry_inverted"`, and the reason is written to dealbreakers, red flags, and thesis. This matches the workflow's pre-sizing invariant instead of letting the error surface as a rejection note.

Historical TMO (`STRONG BUY`, stops `752.92`/`766.32` above entries `677.06`/`683.61`) is the motivating case.

### D-90-5 — A gate failure must still produce a reviewable verdict

`_attach_fallback_gate()` now catches gate-construction failure and attaches an explicit `CONDITIONAL` gate with `data_gaps=["gate_evaluation_failed"]` and a manual-verification note. A verdict is never left gate-less because missing/degraded ticker data broke gate evaluation. NWE/BUY and HAS-style no-gate patterns are covered by tests.

### D-90-6 — Stop-ceiling messages show significant precision

`gate._format_pct()` renders `10.0157%` as `10.02%` instead of `10.0%`. Pass/fail behavior is unchanged; only the rejection note is honest about the boundary. The XOM-style `10.0157%` case motivated this fix. `evaluate_stop_distance` was HIGH risk in GitNexus, so the change was deliberately limited to message formatting with a focused regression test.

### D-90-7 — D1 first-target rule deferred

The counterfactual found WST (`R/R 2.27`, `r1=0.90`, T+1 MFE +14.45% / 2.19R, not stopped) and RL (`r1=0.84`, MFE +10.96% / 0.92R, not stopped) rejected by the strict `r1 >= 1.0` D1 tier. No policy change was made: deciding whether to relax D1, add a half-size conditional tier, remove the gate, or defer requires an explicit user decision. Changing D1 also affects sizing and the frozen forward rules, so it is not bundled into this consistency pass.

## 3. Verification

- Targeted: `test_live_rejection_fill_fixes.py`, `test_gate.py`, `test_replay.py` → 59 passed.
- Full backend suite: `4 failed, 1304 passed, 43 warnings`. Failures are the known pre-existing/environmental cases: Swagger UI e2e, date-dependent insider-cluster truncation, and two older `test_synthesis_geometry.py` fixtures that predate the stricter geometry rules.
- GitNexus `detect_changes(scope=all)`: 23 changed symbols, 1 affected process (`Get_market_regime_adjustment → _unknown_regime`), MEDIUM risk. The pre-edit `evaluate_stop_distance` impact was HIGH and is why its edit was formatting-only.

## 4. What was not done

- No existing replay row was deleted, replaced, or rewritten; run 2 remains the baseline.
- No live enforce/sync-exits cycle was run.
- No schema migration was added; audit data stays in existing note/status fields.
- No scorecard, pass bar, kill rule, or forward sample version was changed.
- No D1 policy was changed.
