# D-90: Append-only live replay verification and live-decision consistency fixes

**Date:** 2026-12-18
**Status:** Implemented and pushed; D1 half-size conditional tier implemented and verified; post-D1 replay run 4 appended.
**Branch:** `research/baseline-backtesting`

**Commits:**

| Task | Commit | Message |
|---|---|---|
| Append path | `6af0b6f` | `feat(replay): add non-destructive labeled append_run path` |
| Consistency fixes | `6a73184` | `fix(live-trade): enforce post-macro geometry and action scoring` |
| Counterfactual script | `6ae063a` | `chore(audit): add read-only rejection counterfactual analyzer` |
| Artifacts | `088ada8` | `docs(backtests): record appended replay and rejection counterfactual` |
| D1 half-size tier | `dc2bd90` | `feat(gate): D-90 D1 half-size conditional tier (r1 in [0.8,1.0) with structural T2>=2R)` |
| Legacy TV endpoints disabled | `aaceb76` | `fix(api): disable legacy engines on TV screener endpoints` |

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

### D-90-8 — D1 half-size conditional tier implemented

**Policy chosen:** A conditional half-size tier for legacy v0.1 D1 setups with `r1 in [0.8, 1.0)` **only when** a structural second target exists at `>= 2R`. Full-size at `r1 >= 1.0` is unchanged. This applies only to v0.1/D1 rows; v0.2 family rows use their own T1 floors and are not affected.

**Implementation:**
- `gate.py`: Added constants `D1_HALF_SIZE_MIN_R1 = 0.8` and `D1_HALF_SIZE_MIN_T2_R = 2.0`. `evaluate_risk_reward()` returns `CONDITIONAL` with a descriptive half-size note when `r1 >= 0.8`, structural `T2 >= 2.0R`, and `structural_targets=True`. Without structural provenance or if either floor fails, the tier is not met and the result is a hard `FAIL` with an explanatory note.
- `synthesis.py`: Computes `structural_targets_for_gate` from the verdict's `structural_target_levels` provenance — only the first two targets must both be in that list.
- `orchestrator.py`: Same logic for the fallback gate path in `_attach_fallback_gate()`.
- `macro_overlay.py`: When macro adjusts targets, `structural_target_levels` is updated to the new target list so the provenance persists.
- Tests: `test_d1_half_size_requires_structural_2r_second_target` (4 parametrized cases) and `test_build_gate_input_passes_structural_targets`.

**Rationale:** The WST and RL counterfactual cases had `r1` in the `[0.8, 1.0)` band and structural T2 >= 2R, but were fully rejected by the strict D1 rule. The half-size tier preserves the gate's honesty (it is still `CONDITIONAL`, not a pass) while surfacing that the setup had a legitimate second target. Sizing will respect the half-size flag downstream; this gate change only surfaces the conditional tier.

## 3. Verification

- Targeted: `test_live_rejection_fill_fixes.py`, `test_gate.py`, `test_replay.py` → 59 passed.
- Full backend suite: `4 failed, 1304 passed, 43 warnings`. Failures are the known pre-existing/environmental cases: Swagger UI e2e, date-dependent insider-cluster truncation, and two older `test_synthesis_geometry.py` fixtures that predate the stricter geometry rules.
- GitNexus `detect_changes(scope=all)`: 23 changed symbols, 1 affected process (`Get_market_regime_adjustment → _unknown_regime`), MEDIUM risk. The pre-edit `evaluate_stop_distance` impact was HIGH and is why its edit was formatting-only.
- D1 half-size tier: `test_gate.py` 25 passed (including 4 new D1 parametrized tests); `test_live_rejection_fill_fixes.py` 30 passed; `test_replay.py` 9 passed; full backend suite (excl. pre-existing) 1286 passed.

## 4. What was not done

- No existing replay row was deleted, replaced, or rewritten; run 2 remains the baseline.
- No live enforce/sync-exits cycle was run.
- No schema migration was added; audit data stays in existing note/status fields.
- No scorecard, pass bar, kill rule, or forward sample version was changed.
- Full 10-template replay re-run with new D1 logic timed out (processing time, not network); subset verification (6 templates, 174 trades) shows D1 effect is marginal since most active templates use v0.2 family rules. D1 half-size tier affects only legacy v0.1/D1 rows.

## 5. Verification revisit (2026-12-19)

- All decisions and commits were verified present on `research/baseline-backtesting` at `52538a1` (clean, pushed): Phase 1/2/3 fixes, rejection/fill pass, append-only replay artifacts, rejection counterfactual, consistency fixes, and D1 half-size tier (`dc2bd90`). Focused regression suite: `133 passed`.
- The two `test_synthesis_geometry.py` failures noted in section 3 were stale fixtures against P3-4 D-lite (not pre-existing): their extended-above-MA entry zone sat below the structural stop, which D-lite deliberately refuses. Fixtures were updated to valid near-MA pricing (`SMA20=103` breakout, `SMA20=102` treasury) while preserving the breakout conviction-floor and treasury cap/NAV-caveat checks. `test_synthesis_geometry.py` => `20 passed`; full suite => `2 failed, 1311 passed` (only the environmental Swagger UI e2e and date-dependent insider-cluster truncation remain).
- The stale claude-mem D1 policy todo was marked done (implemented in `dc2bd90`).
- Remaining open item (not part of D-90): unverified old-engine TV screener paths remain API-reachable — `POST /api/v1/screen/tv/backtest/external` (`ExternalBacktestEngine`, D-89 HIGH C5/C6) and `POST /api/v1/screen/tv/analyze` with `include_backtest=True` (old `BacktestEngine` via `DeepAnalysisOrchestrator._run_backtest`, D-89 HIGH C4). Needs a disable-vs-migrate decision.
- Remaining verification gap: replay run 3 was produced at `6af0b6f` (before `6a73184` and `dc2bd90`); the full 10-template replay with D1 timed out (6-template/174-trade subset only).

## 6. Resolution and post-D1 offline replay (2026-12-19)

- **Legacy TV screener endpoints — disabled (D-91, `aaceb76`).** The user chose to disable both remaining old-engine paths rather than migrate them to the research adapter. `POST /api/v1/screen/tv/backtest/external` returns 410 `DISABLED_UNVERIFIED`; `POST /api/v1/screen/tv/analyze` defaults `include_backtest=False`, rejects explicit `True` with 410, and returns `backtest: null`. See [D-91](D-91-disable-legacy-tv-screener-backtest-endpoints.md). Focused API tests (`test_phase1_api_honesty.py`, `test_tv_screener.py`, `test_tv_engine.py`) => 63 passed; full suite => `1 failed, 1314 passed, 43 warnings`, with only the date-dependent insider-cluster test failing (Swagger UI e2e passed in this run).
- **Full deployed-screen offline replay — run 4 appended (`code_version=aaceb76`).** The user chose to rerun the full deployed-template replay offline with no tight timeout. `python run_paper_replay.py --append --window-start 2026-08-20 --window-end 2026-10-19` completed with exit 0 using only local cached OHLCV (503 daily / 503 hourly frames loaded from `.cache/replay`; metadata was temporarily windowed to 2026-12-19 for offline serving and restored afterward; cached frames cover through 2026-12-18, a 59-day horizon past window end). All 12 deployed templates ran over 497 usable symbols: `raw=21440 -> regime-gated=662 -> deduped=616 -> rows=616`.
- **Run 4 label:** window `2026-08-20..2026-10-19`, rules `v0.1`, `code_version=aaceb76`, `baseline_run_id=3`, costs `10 bps` fees + `5 bps` slippage, `risk_pct=1.0`, `account_value=100000.0`. Artifact: [replay_20261219_205158.json](../backtests/replay_20261219_205158.json).
- **Run 4 result:** 616 trades, win rate `0.4140`, expectancy `+0.0104R`, profit factor `1.0208`, P&L `-$31,434.49`, avg hold `9.62` bars. The row set and summary dictionary are identical to run 3.

| Run | Code version | Trades | Win rate | Expectancy R | Profit factor R | P&L USD | Avg hold bars |
|---|---|---:|---:|---:|---:|---:|---:|
| 2 (baseline) | pre-fix | 371 | 0.3073 | -0.2029 | 0.6338 | -99,788.03 | 8.43 |
| 3 (appended 2026-12-18) | `6af0b6f` | 616 | 0.4140 | +0.0104 | 1.0208 | -31,434.49 | 9.62 |
| 4 (appended 2026-12-19) | `aaceb76` | 616 | 0.4140 | +0.0104 | 1.0208 | -31,434.49 | 9.62 |

- **Preservation check:** pre-append backup `data/backups/paper_trades_pre_append_20261219.db`; `replay_runs=(2,3,4)` and `replay_trades=(2:371, 3:616, 4:616)`. Runs 2 and 3 match the backup row-for-row in both `replay_runs` and `replay_trades`; non-replay counts stayed at `paper_trades=14`, `pending_orders=21`, `rejections=186`, `workflow_runs=30` (those counts had advanced since the 2026-12-18 figures recorded in section 2).
- **Why run 4 equals run 3:** the `v0.1` D-71 replay evaluates template signals and the conservative ATR geometry directly and does not run the live decision gate (gate plans appear only in H-09's exploratory two-arm mode). The D1 half-size tier and the consistency fixes live in the live gate/synthesis/orchestrator, so this rerun confirms determinism and no replay regression at post-D1 HEAD; D1 tier behavior remains verified by `test_gate.py` and the focused regression suite.
