# Live backtest stack audit (READ-ONLY)

Date: 2026-12-15
Branch: `research/baseline-backtesting`
HEAD: `000676178c1dc83444e2f77928a3e0209c7e71f3`

## Scope and method

Scope: READ-ONLY audit of the live backtest/validation stack under `backend/app/infrastructure/backtest/` and `backend/app/infrastructure/validation/`, plus the live-risk position sizing path that imports backtest sizing. No code was changed, no tests run, no backtests run, no servers started, no data downloaded, no probe scripts written.

Verdicts (exactly one per check per module):
- **CONFIRMED** - the code clearly has the problem (quote + concrete effect).
- **NOT PRESENT** - the code clearly handles it correctly (quote the guard).
- **UNCLEAR** - cannot tell from reading; state what is ambiguous and what test would settle it.
- **N/A** - the check does not apply to this module (one-line reason).

Severity for CONFIRMED items:
- **HIGH** - changes headline return/drawdown/significance or live position size.
- **MEDIUM** - biases a metric or label.
- **LOW** - cosmetic or edge case.

Rules followed: no source files modified; findings cite `file:line` and quote relevant code (<= ~15 lines); no fixes or patch suggestions; no fabricated claims.

## A0 Inventory

### Step 1 — Module inventory (`backend/app/infrastructure/backtest/`)

| File | Lines | Main classes/functions (names only) | What it does (from docstring/code) | Callers (outside self/tests) | Reachability |
|---|---:|---|---|---|---|
| `__init__.py` | 0 | (none) | Empty package marker. | (none found) | UNUSED |
| `comparison.py` | 134 | `StrategyComparator` | Side-by-side comparison of stored backtest runs (metrics, equity, drawdown, rolling metrics, statistical significance) loaded from DuckDB. | `backend/app/api/routers/backtest.py` | API-REACHABLE |
| `engine.py` | 431 | `BacktestEngine`, `run_backtest` | Orchestrates vectorbt-backed backtests: load OHLCV, build signals, size positions, run `vbt.Portfolio.from_signals()`, compute metrics/ledger, store results; also delegates walk-forward and Monte Carlo. | `backend/app/api/dependencies.py`, `backend/app/api/routers/backtest.py` (type/use via dep), `backend/app/infrastructure/analysis/deep_analysis.py`, `backend/app/infrastructure/backtest/walk_forward.py`, `backend/app/infrastructure/backtest/optimization.py`, `backend/app/infrastructure/validation/walk_forward_validator.py`, `backend/app/infrastructure/validation/monte_carlo_validator.py`, `backend/app/infrastructure/validation/regime_validator.py` | API-REACHABLE |
| `external_backtest.py` | 866 | `BacktestConfig`, `BacktestResult`, `_EvalRule`, `_rule_num`, `ExternalBacktestEngine`, `run_multi_backtest` | Fetches Yahoo Finance data (no DB dependency), computes indicators with pandas/pandas_ta, evaluates screen rules, and runs a pandas/numpy trade simulation. | `backend/app/api/routers/tv_screener.py`, `backend/app/infrastructure/backtest/replay.py` | API-REACHABLE (tv_screener endpoint) |
| `filter_sweep.py` | 558 | `FilterParamRange`, `FilterSweepConfig`, `FilterSweepResult`, `FilterSweepSummary` | Pydantic models/config for filter-parameter sweep space and sweep result/summary payloads (incl. preset sweep definitions). | `backend/app/api/routers/filter_sweep.py`, `backend/app/infrastructure/backtest/filter_sweep_engine.py` | API-REACHABLE |
| `filter_sweep_engine.py` | 802 | `_compute_indicators_for_snapshot`, `SweepProgress`, `FilterSweepEngine`, `run_filter_sweep`, `run_preset_sweep` | Generates filter-parameter combinations, runs backtests per combination via `LightweightBacktestEngine`, ranks/summarizes results. | `backend/app/api/routers/filter_sweep.py` | API-REACHABLE |
| `kissbt_engine.py` | 377 | `KissBTEngine`, `KissBTResult` | Signal-based backtesting engine built on `kissbt` (vectorbt alternative) with custom strategy/analyzer extraction. | (none found outside `backend/app/infrastructure/backtest/kissbt_engine.py`) | UNUSED |
| `ledger.py` | 92 | `TradeLedger` | Converts vectorbt trade records into structured `Trade` models, enriching with MAE/MFE/hold duration/exit reason. | `backend/app/infrastructure/backtest/engine.py`, `backend/app/infrastructure/backtest/lightweight_engine.py`, `backend/app/infrastructure/backtest/kissbt_engine.py` | API-REACHABLE (via engine/lightweight) |
| `lightweight_engine.py` | 348 | `LightweightBacktestEngine`, `LightweightBacktestResult` | Pure pandas/numpy vectorized backtest engine (no vectorbt/plotly) that simulates trades and computes metrics. | `backend/app/infrastructure/backtest/filter_sweep_engine.py` | API-REACHABLE (via filter sweep) |
| `metrics.py` | 169 | `MetricsComputer` | Computes portfolio metrics from a vectorbt Portfolio (wraps `stats()` + custom metrics such as Ulcer Index/MAE/MFE helpers). | `backend/app/infrastructure/backtest/engine.py`, `backend/app/infrastructure/backtest/ledger.py`, `backend/app/infrastructure/backtest/lightweight_engine.py` | API-REACHABLE (via engines) |
| `models.py` | 238 | `SignalSource`, `OptimizationConfig`, `MonteCarloConfig`, `BacktestRunConfig`, `BacktestRunRecord`, `FoldResult`, `OptimizationResult`, `MCSimulationResult`, `OptimizationSearchSpace`, `RegimeConfig`, `ReportConfig`, `ComparisonConfig`, `TrialResult`, `OptimizationResultV2`, `RegimeResult`, `RegimeSeries`, `ReportResult`, `StrategyComparisonResult` | Backtest/optimization/regime/report/comparison Pydantic models and result containers. | Many backtest modules, `backend/app/api/routers/backtest.py`, validation validators (`walk_forward_validator.py`, `stress_test_validator.py`, `monte_carlo_validator.py`, `regime_validator.py`) | API-REACHABLE |
| `monte_carlo.py` | 187 | `MonteCarloSimulator` | Simulates equity paths by resampling base backtest daily returns (bootstrap/block bootstrap). | `backend/app/infrastructure/backtest/engine.py` | API-REACHABLE (via engine endpoint) |
| `optimization.py` | 346 | `BacktestOptimizer` | Parameter optimization (grid/random/bayesian Optuna) over `BacktestRunConfig` search space. | `backend/app/api/routers/backtest.py` | API-REACHABLE |
| `regimes.py` | 155 | `RegimeDetector` | Market regime detection (HMM / volatility-quantile buckets) producing regime series/results. | `backend/app/api/routers/backtest.py`, `backend/app/infrastructure/validation/walk_forward_validator.py` | API-REACHABLE |
| `replay.py` | 1245 | `ReplayParams`, `ReplayResult`, `load_screen_mix`, `_breadth_at`, `historical_regime_map`, `_signal_date`, `_rvol`, `_candidate_to_row`, `_group_summary`, `_basic_summary`, `summarize`, `_signal_key`, `_arm_row`, `_fill_outcome`, `_run_h09`, `_h09_summary`, `run_replay`, `_PrefetchedFetcher`, `_QuietLogger` | D-71/H-09 replay orchestration: replays screen templates over cached OHLCV by historical regime and simulates v0.1/v0.2 geometry outcomes; writes are handled by caller/domain store. | (no imports of `backend.app.infrastructure.backtest.replay` found outside the file; workflow router imports `backend.app.domain.workflow.replay_store`, not this module) | UNUSED (no app/script/test callers found) |
| `replay_data.py` | 340 | `load_universe`, `refresh_sp500_universe`, `normalize_frame`, `_extract_tickers`, `_cache_meta_path`, `_read_meta`, `_write_meta`, `_cache_covers`, `_load_cached`, `_save_cached`, `_safe_name`, `_download_chunk`, `fetch_history`, `filter_usable`, `fetch_regime_frames` | Historical OHLCV fetch/cache plumbing for replay (batched yfinance downloads, cache under `.cache/replay/`). | `backend/app/infrastructure/backtest/replay.py` only | UNUSED (reachable only from unused replay.py) |
| `replay_rules.py` | 652 | `PlanGeometry`, `_finite`, `build_geometry`, `atr_at`, `StructureLevels`, `structural_levels`, `_gate`, `v01_targets`, `v01_plan`, `v02_plan`, `frame_to_bars`, `evaluate_fill`, `shares_for`, `accounting`, `TradeOutcome`, `_leg`, `same_session_stop`, `stop_outcome`, `_censor`, `v01_outcome`, `v02_outcome`, `_legs` | Pure rule/geometry/exit helpers for H-09 replay (v0.1 vs v0.2), mirroring production gate/exit concepts. | `backend/app/infrastructure/backtest/replay.py` only | UNUSED (reachable only from unused replay.py) |
| `reporting.py` | 156 | `ReportGenerator` | Generates HTML/PDF backtest reports (Jinja2/Plotly/WeasyPrint) from stored run records. | `backend/app/api/routers/backtest.py` | API-REACHABLE |
| `signals.py` | 104 | `SignalAdapter` | Converts filter/indicator definitions into vectorbt entry/exit boolean arrays for backtests. | `backend/app/infrastructure/backtest/engine.py` | API-REACHABLE (via engine) |
| `sizing.py` | 145 | `PositionSizer` | Position sizing strategies (fixed/ATR/Kelly) returning DataFrame-aligned size arrays; also used as a risk-sizing helper. | `backend/app/infrastructure/backtest/engine.py`, `backend/app/infrastructure/backtest/lightweight_engine.py`, `backend/app/infrastructure/backtest/kissbt_engine.py`, `backend/app/infrastructure/risk/position_sizing.py` | API-REACHABLE + LIVE-RISK |
| `walk_forward.py` | 248 | `WalkForwardOptimizer` | Walk-forward optimization (expanding/rolling windows) with grid search and in/out-of-sample evaluation. | `backend/app/infrastructure/backtest/engine.py` | API-REACHABLE (via engine endpoint) |

### Step 1 — Module inventory (`backend/app/infrastructure/validation/`)

| File | Lines | Main classes/functions (names only) | What it does (from docstring/code) | Callers (outside self/tests) | Reachability |
|---|---:|---|---|---|---|
| `__init__.py` | 32 | (re-exports validators/orchestrator) | Package entrypoint re-exporting validation framework classes. | (no imports of `backend.app.infrastructure.validation` package found in app/api/domain/scripts) | UNUSED |
| `monte_carlo_validator.py` | 678 | `BootstrapMethod`, `MonteCarloConfig`, `BootstrapResult`, `MonteCarloReport`, `MonteCarloValidator`, `quick_monte_carlo` | Monte Carlo/bootstrap validator using real backtest return distributions (iid/block bootstrap, tail-risk/CIs). | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |
| `orchestrator.py` | 585 | `ValidationStage`, `GateResult`, `StageResult`, `PipelineConfig`, `PipelineResult`, `ValidationOrchestrator`, `run_validation_pipeline`, `PipelinePresets` | Unified validation pipeline orchestrating statistical/walk-forward/MC/regime/stress/paper-trading stages with pass/fail gates. | `backend/app/infrastructure/validation/__init__.py` only (no app/api/domain/script callers found) | UNUSED |
| `paper_trading_validator.py` | 795 | `OrderType`, `OrderSide`, `OrderStatus`, `TimeInForce`, `FillModel`, `SlippageModel`, `LatencyModel`, `PaperTradingConfig`, `Order`, `Fill`, `Position`, `Account`, `PaperTradingValidator`, `_apply_slippage`, `run_paper_trading`, `create_order` | Paper-trading simulator with order/fill/slippage/latency/position accounting models. | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |
| `regime_validator.py` | 603 | `RegimeLabel`, `RegimeConfig`, `RegimePerformance`, `TransitionAnalysis`, `RegimeValidationReport`, `RegimeValidator`, `quick_regime_validation` | Cross-regime performance validation / regime attribution/transition analysis. | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |
| `statistical_validator.py` | 996 | `CorrectionMethod`, `StatisticalConfig`, `TestType`, `HypothesisTestResult`, `MultipleTestingResult`, `PowerAnalysisResult`, `ReproducibilityResult`, `StatisticalValidationReport`, `StatisticalValidator`, `quick_statistical_validation` | Statistical significance/multiple-testing/power/reproducibility validation utilities. | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |
| `stress_test_validator.py` | 693 | `StressScenario`, `StressConfig`, `ScenarioResult`, `StressTestReport`, `StressTestValidator`, `quick_stress_test` | Stress/crisis scenario validation (historical/synthetic shocks, tail-risk style reporting). | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |
| `walk_forward_validator.py` | 583 | `WindowType`, `WalkForwardConfig`, `WindowResult`, `WalkForwardReport`, `WalkForwardValidator`, `quick_walk_forward` | Walk-forward validation wrapper around real backtests (anchored/rolling windows). | `backend/app/infrastructure/validation/__init__.py`, `backend/app/infrastructure/validation/orchestrator.py` only | UNUSED |

### Step 2 — Caller/reachability notes

- Search basis: `infrastructure.backtest` / `infrastructure.validation` import grep across `backend/app` and targeted module-name greps in `backend/app`, `scripts`, `frontend/src`, and `backend/tests`.
- No imports of `backend.app.research` were found under `backend/app/infrastructure/backtest` or `backend/app/infrastructure/validation` (expected none).
- Validation modules are referenced by `backend/app/infrastructure/validation/__init__.py` and `orchestrator.py` internally, but no imports of the validation package were found in `backend/app/api`, `backend/app/domain`, or `scripts`; no test imports were found for the validator modules by the targeted grep.
- `infrastructure/backtest/replay.py` has no app/script/test callers found; `backend/app/api/routers/workflow.py` imports `backend.app.domain.workflow.replay_store` (different module), not `infrastructure.backtest.replay`.

### Step 3 — API route to engine/class mapping

| Route path | Method | Router file | Engine/class called | Frontend caller(s) (`frontend/src/api/*.ts`) |
|---|---|---|---|---|
| `/api/v1/backtest` | POST | `backend/app/api/routers/backtest.py` | `BacktestEngine.run()` (dep from `api/dependencies.get_backtest_engine`) | `frontend/src/api/backtest.ts` (`runBacktest` -> `POST /api/v1/backtest`) |
| `/api/v1/backtest/optimize` | POST | `backend/app/api/routers/backtest.py` | `BacktestEngine.run_walk_forward()` | none found in `frontend/src/api/*.ts` |
| `/api/v1/backtest/monte-carlo` | POST | `backend/app/api/routers/backtest.py` | `BacktestEngine.run_monte_carlo()` | none found in `frontend/src/api/*.ts` |
| `/api/v1/backtest/{run_id}` | GET | `backend/app/api/routers/backtest.py` | DuckDB read (no engine) | `frontend/src/api/backtest.ts` (`getBacktest`) |
| `/api/v1/backtest/{run_id}/trades` | GET | `backend/app/api/routers/backtest.py` | DuckDB read (no engine) | `frontend/src/api/backtest.ts` (`getBacktestTrades`) |
| `/api/v1/backtest/{run_id}/equity` | GET | `backend/app/api/routers/backtest.py` | DuckDB read (no engine) | `frontend/src/api/backtest.ts` (`getBacktestEquity`) |
| `/api/v1/backtest/optimize-v2` | POST | `backend/app/api/routers/backtest.py` | `BacktestOptimizer(...).optimize()` (uses `BacktestEngine` dep) | `frontend/src/api/backtest.ts` (`runOptimizeV2`) |
| `/api/v1/backtest/regimes` | POST | `backend/app/api/routers/backtest.py` | `RegimeDetector.detect()` (reads OHLCV from DuckDB directly) | `frontend/src/api/backtest.ts` (`detectRegimes`) |
| `/api/v1/backtest/{run_id}/report` | POST | `backend/app/api/routers/backtest.py` | `ReportGenerator.generate()` (reads DuckDB) | `frontend/src/api/backtest.ts` (`generateReport`) |
| `/api/v1/backtest/compare` | POST | `backend/app/api/routers/backtest.py` | `StrategyComparator.compare()` | `frontend/src/api/backtest.ts` (`compareBacktests`) |
| `/api/v1/filter-sweep/presets` | GET | `backend/app/api/routers/filter_sweep.py` | Returns `PRESET_SWEEPS` (from `filter_sweep.py`) | `frontend/src/api/backtest.ts` (`getFilterSweepPresets`) |
| `/api/v1/filter-sweep/params` | GET | `backend/app/api/routers/filter_sweep.py` | Returns `DEFAULT_FILTER_PARAM_RANGES` (from `filter_sweep.py`) | `frontend/src/api/backtest.ts` (`getFilterSweepParams`) |
| `/api/v1/filter-sweep/run` | POST | `backend/app/api/routers/filter_sweep.py` | Background task -> `run_filter_sweep()` / `FilterSweepEngine` | `frontend/src/api/backtest.ts` (`runFilterSweep`) |
| `/api/v1/filter-sweep/run-preset/{preset_name}` | POST | `backend/app/api/routers/filter_sweep.py` | Background task -> `run_preset_sweep()` (note: route builds config overrides but calls `run_preset_sweep(preset_name)` without passing them) | `frontend/src/api/backtest.ts` (`runPresetFilterSweep`) |
| `/api/v1/filter-sweep/status/{sweep_id}` | GET | `backend/app/api/routers/filter_sweep.py` | In-memory status map (no engine) | `frontend/src/api/backtest.ts` (`getFilterSweepStatus`) |
| `/api/v1/filter-sweep/result/{sweep_id}` | GET | `backend/app/api/routers/filter_sweep.py` | In-memory result map (no engine) | `frontend/src/api/backtest.ts` (`getFilterSweepResults`) |
| `/api/v1/filter-sweep/list` | GET | `backend/app/api/routers/filter_sweep.py` | In-memory result map (no engine) | `frontend/src/api/backtest.ts` (`listFilterSweeps`) |
| `/api/v1/filter-sweep/{sweep_id}` | DELETE | `backend/app/api/routers/filter_sweep.py` | In-memory result map (no engine) | `frontend/src/api/backtest.ts` (`deleteFilterSweep`) |
| `/api/v1/screen/tv/backtest/external` | POST | `backend/app/api/routers/tv_screener.py` | `ExternalBacktestEngine.run_backtest()` per symbol (with `OHLCVFetcher`, `load_screen_template`) | No `frontend/src/api/*.ts` call to this exact path found; `frontend/src/api/backtest.ts` calls `POST /api/v1/backtest/external` (`runSimpleBacktest`) while generated types include `/api/v1/screen/tv/backtest/external`. |

Additional frontend usage note (not an `api/*.ts` route call): `frontend/src/App.tsx` routes `/backtest/filter-sweep` to `FilterSweepPage`.

### Step 4 — Research import check

No `backend.app.research` imports found in `backend/app/infrastructure/backtest/` or `backend/app/infrastructure/validation/`.

## A1 Engines

pending

## A2 Analytics, validation and live sizing

pending

## A3 Summary

pending
