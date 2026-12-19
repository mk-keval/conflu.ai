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

Scope for A1: checks C1-C12, C15, C16, C21 for each trade-simulating engine. Modules marked UNUSED in A0 are not audited.

**Context read (as required):** D-80, D-81, D-82, D-88 decision records (Context/What changed sections).

### engine.py (BacktestEngine) — API-REACHABLE

**Trade trace (end-to-end, from code):**
1. Load data: `_load_ohlcv()` queries DuckDB `ohlcv` for requested `symbols/timeframe/start/end` and sets `timestamp` index (`engine.py:382-420`).
2. Multi-symbol handling: if multiple symbols returned, it keeps only the first symbol (`engine.py:208-212`).
3. Signal generation: `_build_default_signals()` computes RSI(14) on `close` and sets `entries = rsi < 30`, `exits = rsi > 70` on the same bar index (`engine.py:437-499`).
4. Sizing: ATR (optional) is computed from same-bar OHLC; `PositionSizer.compute_position_size()` computes size from `close_df`/`atr_series`/`initial_cash` (`engine.py:222-258`, `sizing.py:20-137`).
5. Order/fill simulation: delegates to `vectorbt.Portfolio.from_signals(close=close_df, entries=entries_df, exits=exits_df, size=size_df, direction="both", upon_opposite_entry="close", fees=config.fees_decimal, slippage=config.slippage_decimal, freq=...)` (`engine.py:260-271`).
6. Metrics: `portfolio.stats()` and `portfolio.drawdown()` are passed to `MetricsComputer.compute()`; on plotly/stats errors it falls back to empty stats (`engine.py:273-297`, `metrics.py:26-55`).
7. Trades/ledger: `portfolio.trades.records` are converted by `TradeLedger.build_ledger()`; MAE/MFE computed from OHLC slice (`engine.py:299-307`, `ledger.py:34-113`, `metrics.py:81-140`).
8. End/result: returns `BacktestRunRecord` with metrics/trade count/fees; no equity curve/trade rows are written to DB in this method (`engine.py:309-329`).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | NOT PRESENT | - | `engine.py:396-416` | Data is queried by requested symbol/timeframe/start/end from DuckDB (`WHERE ... timestamp >= ? AND timestamp <= ?`); no symbol/age-only cache lookup in this module. |
| C2 | UNCLEAR | MEDIUM (if used for survivorship claims) | `engine.py:174-212`, `engine.py:382-420` | No universe-membership logic is visible; symbols are caller-provided. Survivorship disclosure depends on upstream caller/data source, not this engine. |
| C3 | N/A | - | `engine.py:382-420` | Engine does not select benchmarks or trade SPY/VIX specially; it backtests requested symbols. |
| C4 | CONFIRMED | HIGH | `engine.py:214-271`, `engine.py:476-499` | Signals are computed from bar close RSI and passed as same-index entries/exits to `vbt.Portfolio.from_signals(close=close_df, ...)`; no next-bar shift is visible. A signal on bar `t` can be filled on bar `t` close (same bar) by vectorbt's default semantics. |
| C5 | UNCLEAR | HIGH | `engine.py:222-271`, `sizing.py:69-137` | Size is computed before portfolio run using same-bar close/ATR and constant `initial_cash` (not evolving equity). Whether this is look-ahead depends on fill timing (C4/vectorbt execution model). If fills occur at same-bar close it is same-bar information; if at next open it would be look-ahead. |
| C6 | UNCLEAR | HIGH | `engine.py:260-271` | Same-day slot recycling is delegated to vectorbt (`from_signals` with `upon_opposite_entry="close"`); no explicit same-day-cash/slot guard in code. A bar-level simulation test would settle whether exits can fund same-bar entries. |
| C7 | N/A | - | `engine.py:260-271` | No explicit stop/target order model in this engine; it uses signal entries/exits only (no intrabar stop/target logic). |
| C8 | UNCLEAR | MEDIUM | `engine.py:260-271`, `models.py:90-107` | Fees/slippage are passed to vectorbt (`fees=config.fees_decimal`, `slippage=config.slippage_decimal`). Defaults are 10 bps fees / 5 bps slippage (`BacktestRunConfig`). Whether both entry and exit are charged is determined by vectorbt internals, not explicit in this code. |
| C9 | CONFIRMED | MEDIUM | `engine.py:476-493` | RSI is computed via `ta.rsi(close=close.values, length=14)` with no `min_periods`/warm-up mask; resulting NaN/early values are compared directly (`rsi < 30`, `rsi > 70`) without an explicit warm-up guard. |
| C10 | UNCLEAR | MEDIUM | `engine.py:260-329` | End-of-data handling is delegated to vectorbt portfolio/trade records. No explicit "close positions at symbol data end and return cash" logic is present in engine code. |
| C11 | UNCLEAR | MEDIUM | `engine.py:382-420`, `engine.py:260-271` | Missing bars are not explicitly forward-filled or dropped in code; engine passes the loaded series to vectorbt. Behavior on missing dates depends on data/index and vectorbt marking. |
| C12 | UNCLEAR | MEDIUM | `engine.py:260-329` | Final-bar closure/reconciliation is not explicit. Engine does not assert `final equity == start equity + sum(trade P&L)` and does not expose/verify final position closure. |
| C15 | N/A | - | `engine.py:72-431` | No random/benchmark "luck" comparison is implemented in this engine. |
| C16 | N/A | - | `engine.py:72-431` | No p-value calculation in this engine. |
| C21 | UNCLEAR | LOW | `engine.py:89-147`, `engine.py:273-297` | On plotly/stats failure it returns a minimal `BacktestRunRecord` (zeros/defaults) with only a warning; no explicit "invalid/UNVERIFIED" label field is set. Downstream UI labeling is outside this module. |

Quotes (evidence):

```py
# engine.py:260-271
portfolio = vbt.Portfolio.from_signals(
    close=close_df,
    entries=entries_df,
    exits=exits_df,
    size=size_df,
    direction="both",
    upon_opposite_entry="close",
    init_cash=config.initial_cash,
    fees=config.fees_decimal,
    slippage=config.slippage_decimal,
    freq=self._infer_freq(close_df.index),
)
```

```py
# engine.py:476-499
close = ohlcv["close"]
rsi = ta.rsi(close=close.values, length=14) if hasattr(ta, "rsi") else None

if rsi is not None:
    entries = pd.DataFrame(
        (rsi < 30).astype(bool),
        index=ohlcv.index,
        columns=["signal"],
    )
    exits = pd.DataFrame(
        (rsi > 70).astype(bool),
        index=ohlcv.index,
        columns=["signal"],
    )
```

```py
# engine.py:208-212
# Handle multi-symbol case: process each symbol separately
if "symbol" in ohlcv.columns and len(config.symbols) > 1:
    # For multi-symbol, process first symbol for now
    ohlcv = ohlcv[ohlcv["symbol"] == config.symbols[0]].copy()
```

### external_backtest.py (ExternalBacktestEngine) — API-REACHABLE

**Trade trace (end-to-end, from code):**
1. Config/data fetch: `run_backtest()` fetches Yahoo OHLCV via `self.fetcher.fetch_yahoo(...)` for requested symbol/timeframe/start/end (`external_backtest.py:182-247`).
2. Indicator computation: `_compute_indicators()` computes EMA/MACD/RSI/ADX/ATR/BB/VWAP/OBV/rolling volume/52w/CCI/Stoch/SMA using pandas_ta and pandas rolling (`external_backtest.py:543-614`).
3. Signal generation: `_generate_signals()` evaluates screen rules per bar/timestamp (including intraday alignment for 4h/1h rules) and returns a boolean mask over the daily index (`external_backtest.py:399-541`).
4. Sizing: `_compute_position_sizes()` precomputes per-bar size from close/ATR/params (`external_backtest.py:616-672`).
5. Simulation loop (`_run_simulation()`): records pending signal at bar `i` and executes entry at next bar's `open_` (bar `i+1`) if ATR/size/cash allow; computes stop/target from signal-bar ATR (`external_backtest.py:680-821`).
6. Exits: checks stop/target intrabar (stop first when both touched), optional signal/time exits, and EOD close on last bar; applies slippage on exit fill and deducts round-trip fees at exit (`external_backtest.py:736-810`).
7. Accounting/metrics: updates cash/equity per bar, computes CAGR/Sharpe/Sortino/drawdown/trade stats from equity curve and trade list, returns `BacktestResult` (`external_backtest.py:823-934`).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | UNCLEAR | MEDIUM | `external_backtest.py:211-247` | Engine requests data for the given start/end via fetcher; cache-key behavior (symbol/age only vs start/end) depends on `OHLCVFetcher`, which is outside this module. |
| C2 | UNCLEAR | MEDIUM | `external_backtest.py:182-247`, `tv_screener.py:424-433` | Universe is caller-provided symbols; no survivorship disclosure/labeling in engine output. |
| C3 | N/A | - | `external_backtest.py:182-247` | No SPY/VIX benchmark trading logic in this engine. |
| C4 | NOT PRESENT | - | `external_backtest.py:675-699`, `external_backtest.py:812-821` | Comment and code enforce next-bar execution: signal at bar `i` sets `pending_signal_idx`; execution happens at "this bar's open" in a later iteration (`entry_price_raw = float(open_[i])`). |
| C5 | CONFIRMED | HIGH | `external_backtest.py:616-672`, `external_backtest.py:792-821` | Position size is precomputed on signal bars using `Close` (and ATR from same data) before simulation; fill later occurs at next bar open. Entry is therefore sized from signal-bar close-derived size, not open-at-fill sizing. |
| C6 | CONFIRMED | HIGH | `external_backtest.py:736-821` | An exit on bar `i` sets `in_position=False`, then the same iteration executes a pending entry at bar `i` open ("Execute a pending entry..." after exit block). This allows same-bar slot/cash recycling. |
| C7 | NOT PRESENT | - | `external_backtest.py:741-757` | Same-bar stop/target: stop is checked first (`if low<=stop: stop ... elif high>=target: target`). Gap-through uses stop/target price (`exit_raw = stop_price/target_price`), not bar open. (Conservative stop-first; not optimistic.) |
| C8 | CONFIRMED | MEDIUM | `external_backtest.py:25-45`, `external_backtest.py:699-789` | Defaults are `fees_bps=10.0`, `slippage_bps=5.0`. Slippage is applied on exit fill and entry fill. Fees are deducted as a round-trip lump sum at exit (`fees = (units*entry_fill + units*exit_fill)*fees_rate`); entry cash is reduced by entry fill cost but not by entry fee at entry time, so in-hold cash is overstated by entry fee until exit. |
| C9 | NOT PRESENT | - | `external_backtest.py:574-614` | Rolling indicators use pandas default `min_periods` equal to window (`rolling(10)`, `rolling(252)`), so early bars are NaN rather than partially formed values. pandas_ta indicators also produce warm-up NaNs in normal use (code does not mask further). |
| C10 | NOT PRESENT | - | `external_backtest.py:758-760`, `external_backtest.py:823-841` | On last bar, open position is closed at close (`exit_reason="eod"`). Equity is computed for every bar. |
| C11 | N/A | - | `external_backtest.py:700-841` | Simulation iterates over rows present in the DataFrame; no per-date missing-bar marking logic exists because absent dates are absent rows. |
| C12 | CONFIRMED | MEDIUM | `external_backtest.py:758-760`, `external_backtest.py:823-934` | Final bar closes open positions (EOD) and equity curve is returned, but there is no explicit reconciliation/assertion that `final_equity == start_equity + sum(trade P&L)` (fees/slippage/cash accounting is not reconciled by check). |
| C15 | N/A | - | `external_backtest.py:159-950` | No random/luck control comparison implemented. |
| C16 | N/A | - | `external_backtest.py:159-950` | No p-value calculation. |
| C21 | UNCLEAR | MEDIUM | `external_backtest.py:52-90`, `external_backtest.py:889-934` | Output fields are raw metrics (`sharpe_ratio`, `profit_factor`, etc.) with no "validated/robust/significant" labels in this module; caller/UI may label them elsewhere. |

Quotes (evidence):

```py
# external_backtest.py:675-699 / 812-821 (timing model)
# - Signals observed at bar t execute at bar t+1's open (never the same bar �?" no look-ahead).
...
# 2) Execute a pending entry at this bar's open
if not in_position and pending_signal_idx is not None:
    ...
    entry_price_raw = float(open_[i])
...
# 3) Record today's signal for tomorrow's open (never same bar)
if entry_signals[i] and not in_position:
    pending_signal_idx = i
```

```py
# external_backtest.py:736-799 (exit before same-bar entry; stop-first; fee timing)
if in_position:
    ...
    if direction == 1:
        if low[i] <= stop_price:
            exit_raw, exit_reason = stop_price, "stop"
        elif high[i] >= target_price:
            exit_raw, exit_reason = target_price, "target"
    ...
    if exit_raw is not None:
        exit_fill = exit_raw * (1 - direction * slip)
        gross = direction * units * (exit_fill - entry_fill)
        fees = (units * entry_fill + units * exit_fill) * fees_rate
        pnl = gross - fees
        cash += direction * units * exit_fill - fees
        in_position = False
...
# 2) Execute a pending entry at this bar's open
if not in_position and pending_signal_idx is not None:
    ...
    cost = entry_units * fill
    if cost <= cash:
        ...
        cash -= direction * units * entry_fill
```

```py
# external_backtest.py:616-635 (sizing uses close at signal bars)
if config.position_sizing == "fixed":
    cash_per_trade = config.sizing_params.get("cash_per_trade", 10000)
    size_df.loc[entries, 'size'] = cash_per_trade / df.loc[entries, 'Close']
```

### lightweight_engine.py (LightweightBacktestEngine) — API-REACHABLE (via filter sweep)

**Trade trace (end-to-end, from code):**
1. Inputs: receives `close/entries/exits/size` DataFrames plus fees/slippage/freq (`lightweight_engine.py:49-88`).
2. Loop per bar: processes exits first, then entries, then computes equity (`lightweight_engine.py:99-193`).
3. Exit fill: on exit signal at bar `i`, uses `close.iloc[i,j]` as exit price; applies slippage to effective entry/exit and charges `fees * 2` on exit trade value at exit (`lightweight_engine.py:101-158`).
4. Entry fill: on entry signal at bar `i` with no position, uses `close.iloc[i,j]` as entry price; applies entry slippage and deducts cash cost (no separate entry fee deduction) (`lightweight_engine.py:160-188`).
5. Equity mark: end-of-bar equity = cash + positions marked at current close (`lightweight_engine.py:190-193`).
6. Outputs: returns equity curve, stats, and ledger-built trade objects; no explicit final-position close/reconciliation (`lightweight_engine.py:195-247`).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | N/A | - | `lightweight_engine.py:49-88` | Engine consumes in-memory DataFrames; no data cache/load logic. |
| C2 | N/A | - | `lightweight_engine.py:49-247` | No universe selection logic. |
| C3 | N/A | - | `lightweight_engine.py:49-247` | No benchmark symbol handling. |
| C4 | CONFIRMED | HIGH | `lightweight_engine.py:99-188` | Entries/exits are evaluated on bar `i` and filled at `close.iloc[i, j]` on the same bar (no next-open/next-bar shift). |
| C5 | CONFIRMED | HIGH | `filter_sweep_engine.py:403-458`, `lightweight_engine.py:160-188` | In filter-sweep usage, sizes are precomputed from `close`/params before `run()`; entries then fill at same-bar close. Sizing uses bar-close-derived inputs and constant initial cash context (no explicit next-open sizing). |
| C6 | CONFIRMED | HIGH | `lightweight_engine.py:99-188` | Exits are processed before entries in the same bar loop, freeing cash/position so an entry can occur on the same bar. |
| C7 | N/A | - | `lightweight_engine.py:99-188` | No stop/target intrabar logic; exits are signal-driven only. |
| C8 | CONFIRMED | MEDIUM | `lightweight_engine.py:118-158`, `lightweight_engine.py:173-188` | Fees/slippage are applied on both sides by formula (`effective_entry`/`effective_exit`, `fees * 2`) but entry fee is not deducted from cash at entry (charged at exit), overstating in-hold cash/affecting entry affordability. Defaults depend on caller. |
| C9 | N/A | - | `lightweight_engine.py:49-247` | No indicator computation in this engine (signals/sizes passed in). |
| C10 | CONFIRMED | MEDIUM | `lightweight_engine.py:99-247` | No end-of-data forced close: loop ends after last bar; open positions are not explicitly closed and cash is not realized for them in `trades_list`. |
| C11 | UNCLEAR | MEDIUM | `lightweight_engine.py:190-193` | Missing bars are only representable as missing rows/NaNs in inputs. Equity marks with `close.iloc[i]`; no explicit forward-fill/drop-to-zero policy is coded. |
| C12 | CONFIRMED | HIGH | `lightweight_engine.py:99-247` | No final-position closure and no reconciliation/assertion that `final equity == start equity + sum(trade P&L)`. Open positions may remain unrealized in cash. |
| C15 | N/A | - | `lightweight_engine.py:31-247` | No random/benchmark control comparison. |
| C16 | N/A | - | `lightweight_engine.py:31-247` | No p-value calculation. |
| C21 | N/A | - | `lightweight_engine.py:31-247` | No user-facing validation/robustness labels. |

Quotes (evidence):

```py
# lightweight_engine.py:99-121
for i in range(n_bars):
    # 1. Process exits first (free up cash for new entries on same bar)
    for j in range(n_symbols):
        if exits.iloc[i, j] and positions[j] != 0:
            ...
            exit_price = close.iloc[i, j]
...
# 2. Process entries
...
    if entries.iloc[i, j] and positions[j] == 0:
        ...
        entry_price = close.iloc[i, j]
```

```py
# lightweight_engine.py:129-158
# Apply slippage: worse price for both entry and exit
effective_entry = entry_price * (1 + direction * slippage)
effective_exit = exit_price * (1 - direction * slippage)
...
# Fees: both entry and exit
trade_value = units_abs * exit_price
total_fees = trade_value * fees * 2  # entry + exit
...
cash += units_abs * effective_exit - total_fees
positions[j] = 0
```

```py
# lightweight_engine.py:173-188
# Apply slippage on entry
effective_entry = entry_price * (1 + slippage)
cost = size_units * effective_entry
...
if cost > cash:
    continue
...
entry_cash[j] = cost
cash -= cost
```

### filter_sweep_engine.py (FilterSweepEngine, simulation part) — API-REACHABLE

**Trade trace (end-to-end, from code):**
1. Config/data load: `_run_single_backtest()` loads OHLCV for sweep config (`_load_ohlcv_for_sweep`) (`filter_sweep_engine.py:352-386`).
2. Signal build: `_build_signals_from_screen()` computes indicators over OHLCV history, evaluates technical filters per timestamp using latest snapshot-per-symbol, and sets `entries` when filters match; exits are `entries.shift(-1)` (`filter_sweep_engine.py:600-716`).
3. Sizing: computes fixed/ATR/Kelly-style sizes via `self._engine._sizer.compute_position_size()` on `close` (`filter_sweep_engine.py:403-413`).
4. Execution: runs `LightweightBacktestEngine.run(close, entries, exits, size, ...)` in executor (`filter_sweep_engine.py:415-439`).
5. Metrics/result packaging: computes expectancy and returns `FilterSweepResult` (valid if `total_trades >= 10`) (`filter_sweep_engine.py:441-489`).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | CONFIRMED | MEDIUM | `filter_sweep_engine.py:600-660` | `_build_signals_from_screen()` ignores the passed start/end and loads OHLCV using hardcoded dates (`"2025-07-01"` / `"2026-06-01"`). Sweep config start/end can be mismatched to signal data window. |
| C2 | UNCLEAR | MEDIUM | `filter_sweep_engine.py:352-386` | Symbols come from config; no survivorship disclosure. |
| C3 | N/A | - | `filter_sweep_engine.py:337-489` | No benchmark trading. |
| C4 | CONFIRMED | HIGH | `filter_sweep_engine.py:673-716`, `lightweight_engine.py:99-188` | Entries are marked on timestamp when filters match that timestamp's latest snapshot and then executed by `LightweightBacktestEngine` at same-bar close. No next-bar/open shift. |
| C5 | CONFIRMED | HIGH | `filter_sweep_engine.py:403-413`, `lightweight_engine.py:160-188` | Sizes are computed from close/initial cash before simulation; fills occur at same-bar close in lightweight engine. |
| C6 | CONFIRMED | HIGH | `lightweight_engine.py:99-188` | Inherited from lightweight engine: exits processed before entries on same bar. |
| C7 | N/A | - | `filter_sweep_engine.py:337-489`, `lightweight_engine.py:99-188` | No stop/target intrabar model. |
| C8 | CONFIRMED | MEDIUM | `filter_sweep_engine.py:415-439`, `lightweight_engine.py:118-188` | Fees/slippage passed through (`fees_bps/10000`, `slippage_bps/10000`); lightweight engine applies them but charges entry fee at exit (cash overstated during hold). Defaults come from `FilterSweepConfig` (not shown here). |
| C9 | CONFIRMED | MEDIUM | `filter_sweep_engine.py:40-144` | Indicators computed via pandas_ta and rolling without explicit warm-up mask (`min_periods` not set for pandas_ta calls; rolling uses window defaults). No explicit "indicator ready" gate before signal evaluation. |
| C10 | CONFIRMED | MEDIUM | `lightweight_engine.py:99-247` | Inherited from lightweight engine: open positions not explicitly closed at data end. |
| C11 | UNCLEAR | MEDIUM | `filter_sweep_engine.py:673-716` | Missing bars become absent rows/timestamps; no explicit forward-fill/drop-to-zero marking policy. |
| C12 | CONFIRMED | HIGH | `lightweight_engine.py:99-247` | Inherited from lightweight engine: no final-position closure/reconciliation assertion. |
| C15 | N/A | - | `filter_sweep_engine.py:157-489` | No random/benchmark control. |
| C16 | N/A | - | `filter_sweep_engine.py:157-489` | No p-value calculation. |
| C21 | CONFIRMED | MEDIUM | `filter_sweep_engine.py:441-489` | Result is marked `valid` solely by `total_trades >= 10`; no warning/label about measurement validity or known engine biases. |

Quotes (evidence):

```py
# filter_sweep_engine.py:644-654
ohlcv = await self._load_ohlcv_for_sweep(
    FilterSweepConfig(
        name="signal_build",
        screen_name=screen_config.name,
        symbols=symbols,
        timeframe=timeframe,
        start_date="2025-07-01",
        end_date="2026-06-01",
    )
)
```

```py
# filter_sweep_engine.py:696-715
latest_data = snapshot.groupby('symbol').last()
...
mask = specialist.evaluate_filters_local(latest_data, technical_filters)
...
for sym in matched_tickers:
    if sym in entries.columns:
        entries.loc[timestamp, sym] = True
...
exits = entries.shift(-1).fillna(False)
```

### signals.py (SignalAdapter) — API-REACHABLE (via engine)

**Trade trace (end-to-end, from code):**
1. `build_signals()` dispatches by `config.signal_source.type` (`signals.py:24-69`).
2. `indicator_crossing` builds a synthetic date range and returns all-zero close/entries/exits DataFrames (placeholder), not historical indicator-driven signals (`signals.py:70-126`).
3. `filter_list` currently delegates to indicator_crossing placeholder (`signals.py:128-141`).
4. No fill/execution logic (signal generation only).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | N/A | - | `signals.py:24-141` | No data loading/cache. |
| C2 | N/A | - | `signals.py:24-141` | No universe selection. |
| C3 | N/A | - | `signals.py:24-141` | No benchmark handling. |
| C4 | N/A | - | `signals.py:24-141` | No trade execution; generates/returns signal arrays only. |
| C5 | N/A | - | `signals.py:24-141` | No sizing. |
| C6 | N/A | - | `signals.py:24-141` | No execution/cash accounting. |
| C7 | N/A | - | `signals.py:24-141` | No stop/target logic. |
| C8 | N/A | - | `signals.py:24-141` | No costs. |
| C9 | CONFIRMED | MEDIUM | `signals.py:70-141` | The adapter does not compute masked indicators for historical signals; it returns zeroed placeholder arrays for indicator_crossing/filter_list. If used as a real signal source, it would produce no valid trades (not a warm-up leak, but not a real evaluated signal path). |
| C10 | N/A | - | `signals.py:24-141` | No position lifecycle. |
| C11 | N/A | - | `signals.py:24-141` | No mark-to-market. |
| C12 | N/A | - | `signals.py:24-141` | No final reconciliation. |
| C15 | N/A | - | `signals.py:24-141` | No control comparison. |
| C16 | N/A | - | `signals.py:24-141` | No p-value. |
| C21 | CONFIRMED | LOW | `signals.py:90-141` | Placeholder behavior is only described in comments; callers receive empty/zero signals without an explicit "not implemented / invalid for live backtest" result flag. |

Quotes (evidence):

```py
# signals.py:96-126
# Placeholder: create empty DataFrames that engine will populate
# In full integration (with Phase 3 IndicatorCache), this loads
# cached indicator values and applies filtering historically.
# For Phase 4, we create the structure �?" real data comes from
# loaded OHLCV in the engine.
...
close = pd.DataFrame(np.zeros((n_bars, len(symbols)), dtype=np.float64), index=idx, columns=symbols)
entries = pd.DataFrame(np.zeros((n_bars, len(symbols)), dtype=bool), index=idx, columns=symbols)
exits = pd.DataFrame(np.zeros((n_bars, len(symbols)), dtype=bool), index=idx, columns=symbols)
return close, entries, exits
```

### ledger.py (TradeLedger) — API-REACHABLE (via engines)

**Trade trace (end-to-end, from code):**
1. Input: receives vectorbt-style `trades_records` plus OHLCV and optional signal metadata (`ledger.py:34-58`).
2. Per trade record: extracts entry/exit idx/prices/fees/pnl/size/direction; computes MAE/MFE via `MetricsComputer.compute_mae_mfe()` (`ledger.py:60-90`).
3. Timing/labels: hold duration is `exit_idx-entry_idx`; exit reason defaults to `"signal_close"` unless metadata provides one (`ledger.py:91-100`).
4. Output: builds `Trade` domain objects (no execution simulation, no cash accounting) (`ledger.py:101-121`).

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C1 | N/A | - | `ledger.py:34-121` | No data loading/cache. |
| C2 | N/A | - | `ledger.py:34-121` | No universe selection. |
| C3 | N/A | - | `ledger.py:34-121` | No benchmark handling. |
| C4 | N/A | - | `ledger.py:34-121` | No order fill simulation (post-processes trades). |
| C5 | N/A | - | `ledger.py:34-121` | No sizing. |
| C6 | N/A | - | `ledger.py:34-121` | No cash/slot simulation. |
| C7 | N/A | - | `ledger.py:34-121` | No stop/target decision logic. |
| C8 | UNCLEAR | LOW | `ledger.py:96-113` | Ledger records `fees` and `pnl` from input records but does not verify whether both sides were charged; correctness depends on upstream engine. |
| C9 | N/A | - | `ledger.py:34-121` | No indicator computation. |
| C10 | UNCLEAR | LOW | `ledger.py:60-113` | Exit reason defaults to `"signal_close"` when metadata absent (`exit_reason = meta.get("exit_reason", "signal_close")`), so data-end/EOD closures may be mislabeled depending on upstream metadata. |
| C11 | N/A | - | `ledger.py:34-121` | No mark-to-market logic. |
| C12 | N/A | - | `ledger.py:34-121` | No final reconciliation. |
| C15 | N/A | - | `ledger.py:34-121` | No control comparison. |
| C16 | N/A | - | `ledger.py:34-121` | No p-value. |
| C21 | CONFIRMED | LOW | `ledger.py:91-100` | Defaulting missing exit reason to `"signal_close"` can mislabel forced/data-end exits as normal signal exits. |

Quotes (evidence):

```py
# ledger.py:91-100
# Compute hold duration
hold_duration = exit_idx - entry_idx

# Lookup signal metadata for this entry
meta = signal_metadata.get(entry_idx, {})
exit_reason = meta.get("exit_reason", "signal_close")
```

### kissbt_engine.py (KissBTEngine) — UNUSED

UNUSED, not audited (no callers outside own file/tests found in A0).

### replay.py + replay_data.py + replay_rules.py (replay engine) — UNUSED

UNUSED, not audited (no app/script/test callers found for `infrastructure/backtest/replay.py`; replay_data/replay_rules only referenced by replay.py).

## A2 Analytics, validation and live sizing

### Part 1 — Analytics / validation (C13, C14, C16, C17, C18, C19, C20, C21)

#### backtest/metrics.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | UNCLEAR | HIGH | `metrics.py:26-55` | Sharpe/Sortino/Calmar/CAGR/expectancy/profit_factor/sqn are extracted from vectorbt `portfolio.stats()` via `_safe_get` (`sharpe_ratio`, etc.); the formula is not implemented here. A test comparing output against daily-equity-return Sharpe would settle it. |
| C14 | UNCLEAR | MEDIUM | `metrics.py:26-55` | CAGR is taken from vectorbt stats (`"cagr"`); computation (calendar time vs bar-count) is not visible in this module. |
| C16 | N/A | - | `metrics.py` | No p-value calculation. |
| C17 | N/A | - | `metrics.py` | No bootstrap/Monte Carlo. |
| C18 | N/A | - | `metrics.py` | No optimization/sweep. |
| C19 | N/A | - | `metrics.py` | No walk-forward. |
| C20 | N/A | - | `metrics.py` | No regime labeling. |
| C21 | UNCLEAR | LOW | `metrics.py:26-55` | Returns metric values without validity labels; upstream callers may present them as authoritative. |

```py
# metrics.py:38-55
metrics = Metrics(
    sharpe=self._safe_get(portfolio_stats, "sharpe_ratio"),
    sortino=self._safe_get(portfolio_stats, "sortino_ratio"),
    calmar=self._safe_get(portfolio_stats, "calmar_ratio"),
    max_dd=self._safe_get(portfolio_stats, "max_drawdown"),
    win_rate=self._safe_get(portfolio_stats, "win_rate"),
    expectancy=self._safe_get(portfolio_stats, "expectancy"),
    profit_factor=self._safe_get(portfolio_stats, "profit_factor"),
    sqn=self._safe_get(portfolio_stats, "sqn"),
    cagr=self._safe_get(portfolio_stats, "cagr"),
    ulcer=ulcer,
)
```

#### backtest/monte_carlo.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | NOT PRESENT | - | `monte_carlo.py:147-156` | Per-path Sharpe is computed from daily returns: `sqrt(252) * mean(path_returns) / std(path_returns)`. |
| C14 | CONFIRMED | MEDIUM | `monte_carlo.py:158-159` | CAGR uses bar-count style `252.0 / max(len(path_returns), 1)` (`(path[-1]/path[0])**(252.0/max(len(path_returns),1)) - 1.0`), not elapsed calendar years. |
| C16 | N/A | - | `monte_carlo.py` | No p-value. |
| C17 | CONFIRMED | HIGH | `monte_carlo.py:96-127`, `monte_carlo.py:185-220` | Simulation does not use the base backtest's actual daily returns; it generates synthetic returns (`_generate_synthetic_returns`) and bootstraps those (`rng` seeded fixed 42). This breaks the stated purpose (“simulate alternative equity paths from a base backtest's daily returns”) and makes results non-representative of the strategy. |
| C18 | N/A | - | `monte_carlo.py` | No parameter optimization. |
| C19 | N/A | - | `monte_carlo.py` | No walk-forward. |
| C20 | N/A | - | `monte_carlo.py` | No regime labeling. |
| C21 | CONFIRMED | MEDIUM | `monte_carlo.py:1-5`, `monte_carlo.py:96-106` | Docstring claims resampling from base backtest daily returns, but code generates synthetic returns; users can interpret output as strategy Monte Carlo evidence. |

```py
# monte_carlo.py:96-117
# Generate synthetic daily returns for simulation
# Phase 4: use lognormal distribution calibrated to typical equity returns
n_days = 252 * 3  # Simulate 3 years of daily data
daily_returns = self._generate_synthetic_returns(n_days)
...
rng = np.random.default_rng(seed=42)
indices = rng.integers(0, len(daily_returns), size=(n_paths, n_days))
samples = daily_returns[indices]
```

```py
# monte_carlo.py:158-159
cagr = float((path[-1] / path[0]) ** (252.0 / max(len(path_returns), 1)) - 1.0)
```

#### backtest/walk_forward.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | N/A | - | `walk_forward.py` | No Sharpe formula (delegates/placeholder metrics). |
| C14 | N/A | - | `walk_forward.py` | No CAGR calculation. |
| C16 | N/A | - | `walk_forward.py` | No p-value. |
| C17 | N/A | - | `walk_forward.py` | No bootstrap/MC. |
| C18 | CONFIRMED | MEDIUM | `walk_forward.py:106-137` | Grid-searches all parameter combinations (`itertools.product`) with no max-trial/timeout guard in this module; trial count is not recorded in result. |
| C19 | CONFIRMED | HIGH | `walk_forward.py:149-214` | The optimizer does not run real in-sample/OOS backtests. It assigns random in-sample metrics (`Metrics(sharpe=np.random.uniform(0.5, 2.0))`), never evaluates OOS metrics/equity, and stores placeholder fold dates (`train_end=config.start`, `test_end=config.end`). Reported "walk-forward" result is not an actual OOS validation. |
| C20 | N/A | - | `walk_forward.py` | No regime labeling. |
| C21 | CONFIRMED | HIGH | `walk_forward.py:170-214` | Returns an `OptimizationResult` that looks like walk-forward output while using random placeholder metrics and no real OOS evaluation; can be presented as optimization evidence. |

```py
# walk_forward.py:170-207
# Run in-sample backtest (would slice data in full impl)
# Phase 4 uses the default backtest with param overrides
is_metrics = Metrics(sharpe=np.random.uniform(0.5, 2.0))
...
fold = FoldResult(
    fold_index=fold_idx,
    train_start=config.start,
    train_end=config.start,  # Placeholder �?" actual window dates from bars
    test_start=config.start,
    test_end=config.end,
    best_params=fold_best_params,
    in_sample_metrics=fold_best_is_metrics or Metrics(),
    out_of_sample_metrics=fold_best_oos_metrics or Metrics(),
    oos_equity_curve=fold_best_oos_equity,
)
```

#### backtest/optimization.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | N/A | - | `optimization.py` | No Sharpe formula. |
| C14 | N/A | - | `optimization.py` | No CAGR formula. |
| C16 | N/A | - | `optimization.py` | No p-value. |
| C17 | N/A | - | `optimization.py` | No bootstrap. |
| C18 | CONFIRMED | HIGH | `optimization.py:119-190`, `optimization.py:192-257` | Grid search exhaustively evaluates all combinations with no cap/timeout; random search caps at `max_trials` but no OOS split is performed. The best in-sample objective is returned as `best_params/best_objectives` with no OOS/holdout field. Trial count is returned but no overfitting warning is attached. |
| C19 | N/A | - | `optimization.py` | Not a walk-forward engine (no train/test folds). |
| C20 | N/A | - | `optimization.py` | No regime labeling. |
| C21 | CONFIRMED | MEDIUM | `optimization.py:178-190`, `optimization.py:245-257` | Output names (`best_params`, `best_objectives`) can be read as expected performance without explicit in-sample-only warning. |

```py
# optimization.py:129-171
param_combos = list(itertools.product(*param_values))
...
for i, combo in enumerate(param_combos):
    ...
    if obj_value is not None and obj_value > best_objective:
        best_objective = obj_value
        best_params = params
        best_objectives = obj_values
```

#### backtest/regimes.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | UNCLEAR | LOW | `regimes.py:155-190` | Regime metrics use `mean/std*sqrt(252)` Sharpe on regime returns; this is a simple return-series Sharpe (not per-trade). |
| C14 | N/A | - | `regimes.py` | No CAGR. |
| C16 | N/A | - | `regimes.py` | No p-value. |
| C17 | N/A | - | `regimes.py` | No bootstrap. |
| C18 | N/A | - | `regimes.py` | No optimization. |
| C19 | N/A | - | `regimes.py` | No walk-forward. |
| C20 | CONFIRMED | HIGH | `regimes.py:73-153` | HMM is fit and predicted on the full feature series (`model.fit(X); hidden_states = model.predict(X)`) and volatility thresholds are computed from full-sample quantiles (`vol.quantile(quantiles)`). Regime labels for a date are informed by full-sample statistics/future-era distribution. |
| C21 | CONFIRMED | MEDIUM | `regimes.py:126-153` | Returns regime labels/names without look-ahead warning metadata. |

```py
# regimes.py:95-108
model = hmm.GaussianHMM(...)
model.fit(X)
hidden_states = model.predict(X)
```

```py
# regimes.py:132-146
vol = returns.rolling(window=config.vol_window_days).std().dropna()
...
quantiles = np.linspace(0, 1, n_quantiles + 1)[1:-1]
thresholds = vol.quantile(quantiles).values
...
regime_labels = [min(int(np.searchsorted(thresholds, v)), n_quantiles - 1) for v in vol_aligned]
```

#### backtest/comparison.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | N/A | - | `comparison.py` | No Sharpe computation (reads stored metrics). |
| C14 | N/A | - | `comparison.py` | No CAGR computation. |
| C16 | CONFIRMED | HIGH | `comparison.py:150-177` | Significance is not a one-sided "control >= real strategy" test. It computes `diff = abs(sharpe_a-sharpe_b)`, uses a hardcoded `t_stat = diff/0.2`, and returns a two-sided normal p-value approximation; direction is discarded and SE is arbitrary. |
| C17 | CONFIRMED | MEDIUM | `comparison.py:150-177` | Method name/arg suggests bootstrap (`_bootstrap_significance`, `n_samples`) but no bootstrap/resampling is performed. |
| C18 | N/A | - | `comparison.py` | No optimization. |
| C19 | N/A | - | `comparison.py` | No walk-forward. |
| C20 | N/A | - | `comparison.py` | No regime labeling. |
| C21 | CONFIRMED | MEDIUM | `comparison.py:150-177` | A "significance" matrix is emitted from an arbitrary approximation, which can be read as statistical validation. |

```py
# comparison.py:150-176
@staticmethod
def _bootstrap_significance(
    metrics_a: dict[str, Any], metrics_b: dict[str, Any], n_samples: int = 1000
) -> float | None:
    sharpe_a, sharpe_b = metrics_a.get("sharpe"), metrics_b.get("sharpe")
    if sharpe_a is None or sharpe_b is None:
        return None
    try:
        from scipy import stats as scipy_stats

        diff = abs(sharpe_a - sharpe_b)
        t_stat = diff / 0.2  # Simplified SE approximation
        return float(min(max(2.0 * (1.0 - scipy_stats.norm.cdf(abs(t_stat))), 0.0), 1.0))
    except Exception:
        return None
```

#### backtest/reporting.py

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | N/A | - | `reporting.py` | No metric formula. |
| C14 | N/A | - | `reporting.py` | No CAGR formula. |
| C16 | N/A | - | `reporting.py` | No p-value. |
| C17 | N/A | - | `reporting.py` | No bootstrap. |
| C18 | N/A | - | `reporting.py` | No optimization. |
| C19 | N/A | - | `reporting.py` | No walk-forward. |
| C20 | N/A | - | `reporting.py` | No regime detection. |
| C21 | NOT PRESENT | - | `reporting.py:101-176` | Report labels are descriptive ("Backtest Report", metric names) and do not emit "validated/robust/significant/pass" verdict strings in this module. |

#### backtest/filter_sweep.py (config/ranking)

| Check | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| C13 | N/A | - | `filter_sweep.py` | No Sharpe formula. |
| C14 | N/A | - | `filter_sweep.py` | No CAGR formula. |
| C16 | N/A | - | `filter_sweep.py` | No p-value. |
| C17 | N/A | - | `filter_sweep.py` | No bootstrap. |
| C18 | CONFIRMED | MEDIUM | `filter_sweep.py:44-70` (config model shows `max_combinations`, ranges/defaults) / `filter_sweep_engine.py:205-223` | Sweep tries parameter combinations (randomly truncated only when exceeding `max_combinations`) and selects/ranks "best" by metric; no out-of-sample confirmation or multiple-testing adjustment is recorded. |
| C19 | N/A | - | `filter_sweep.py` | No walk-forward. |
| C20 | N/A | - | `filter_sweep.py` | No regime labeling. |
| C21 | UNCLEAR | MEDIUM | `filter_sweep.py` / `filter_sweep_engine.py:441-489` | "Best" results are surfaced by metric; no explicit overfitting warning field in result model shown here. |

#### validation/* (all modules)

`monte_carlo_validator.py`, `orchestrator.py`, `paper_trading_validator.py`, `regime_validator.py`, `statistical_validator.py`, `stress_test_validator.py`, `walk_forward_validator.py`, `__init__.py` — **UNUSED, not audited** (A0: no app/api/domain/script callers found; no test imports found by targeted grep). C13-C21 not evaluated for these modules.

### Part 2 — Live position sizing (S1-S6)

Scope: `backend/app/infrastructure/backtest/sizing.py` (PositionSizer) and caller `backend/app/infrastructure/risk/position_sizing.py` (PositionSizingRefiner), plus `risk/engine.py` caller context.

| Item | Verdict | Severity | Evidence (file:line) | Effect / what is unclear |
|---|---|---|---|---|
| S1 | NOT PRESENT | - | `risk/position_sizing.py:44-109`, `risk/engine.py:168-205` | Inputs are explicit: `close`, `entries`, `method`, `initial_cash` (cash/equity), `params`, `atr_series`, plus optional risk overlays (correlation/var/beta). In live path, `RiskEngine.compute_position_size()` delegates to `PositionSizingRefiner.compute_size_with_risk_constraints(...)` in executor; entry/stop are not direct inputs (ATR stop distance is parameterized via `atr_multiplier`). |
| S2 | CONFIRMED | HIGH | `sizing.py:93-141` | ATR formula is `risk_amount = risk_per_trade * initial_cash; raw_size = risk_amount / (atr_aligned.values * atr_multiplier)` (no entry-stop distance; uses ATR*multiplier). No check for stop>entry (not a stop-price model), no explicit missing-stop handling beyond ATR presence, and no explicit guard for tiny/zero ATR except potential divide-by-zero/inf from numpy. |
| S3 | CONFIRMED | MEDIUM | `sizing.py:127-141`, `risk/position_sizing.py:239-270` | Max position cap exists in ATR path as `max_units = (initial_cash * max_position_pct) / close[col].iloc[0]` and `np.minimum(...)`. No integer-share rounding (sizes are floats). No explicit notional cap in fixed/cash/kelly paths except caller overlays; leverage bound scales by mean exposure. |
| S4 | CONFIRMED | MEDIUM | `sizing.py:20-171` | Costs/slippage are not included in sizing inputs or risk budget; sizing computes units from cash/ATR/kelly only. |
| S5 | CONFIRMED | MEDIUM | `risk/position_sizing.py:88-101`, `sizing.py:55-67`, `sizing.py:120-147` | Missing risk params default silently (`risk_per_trade`/`atr_multiplier` from settings; method params default in sizer: fixed value 100, kelly win_rate 0.5/ratio 1.5). If ATR is missing for ATR sizing, it falls back to fixed cash sizing (`initial_cash * risk_per_trade`) rather than failing. |
| S6 | CONFIRMED | MEDIUM | `backend/tests/test_risk_position_sizing.py`, `backend/tests/test_backtest_sizing.py` | Tests exist (risk refiner: 4 tests; backtest sizer: 9 tests) but do not cover: stop>entry/stop-missing semantics (not modeled), zero/tiny ATR divide-by-zero, integer-share rounding, cost/slippage in risk budget, live-path wiring (`RiskEngine.compute_position_size`), or silent fallback/default behavior assertions for missing ATR/params. |

Quotes (evidence):

```py
# sizing.py:120-147
risk_amount = risk_per_trade * initial_cash
raw_size = risk_amount / (atr_aligned.values * atr_multiplier)
...
col_size = np.where(entries[signal_col].values, raw_size, 0.0)
max_units = (initial_cash * max_position_pct) / close[col].iloc[0]
col_size = np.minimum(col_size, max_units)
...
# No ATR available �?" fall back to fixed sizing
return self._fixed_size(
    close, entries, initial_cash, {"mode": "cash", "value": initial_cash * risk_per_trade}
)
```

```py
# risk/position_sizing.py:88-109
params = params or {}
# Apply defaults from risk settings if not in params
if "risk_per_trade" not in params:
    params["risk_per_trade"] = self._default_risk_per_trade
if "atr_multiplier" not in params:
    params["atr_multiplier"] = self._default_atr_mult

# Step 1: Base sizing
base = self._sizer.compute_position_size(
    close=close, entries=entries, method=method,
    initial_cash=initial_cash, params=params, atr_series=atr_series,
)
```

## A3 Summary

Recorded findings only. No code changed. No fix/retirement recommendation made.

### CONFIRMED findings (sorted by severity HIGH first)

| Check | Severity | Module | Evidence (file:line) | Finding |
|---|---|---|---|---|
| C12 | HIGH | `lightweight_engine.py` | `lightweight_engine.py:99-247` | Inherited from lightweight engine: no final-position closure/reconciliation assertion. |
| C12 | HIGH | `lightweight_engine.py` | `lightweight_engine.py:99-247` | No final-position closure and no reconciliation/assertion that `final equity == start equity + sum(trade P&L)`. Open positions may remain unrealized in cash. |
| C16 | HIGH | `comparison.py` | `comparison.py:150-177` | Significance is not a one-sided "control >= real strategy" test. It computes `diff = abs(sharpe_a-sharpe_b)`, uses a hardcoded `t_stat = diff/0.2`, and returns a two-sided normal p-value approximation; direction is discarded and SE is arbitrary. |
| C17 | HIGH | `monte_carlo.py` | `monte_carlo.py:96-127`, `monte_carlo.py:185-220` | Simulation does not use the base backtest's actual daily returns; it generates synthetic returns (`_generate_synthetic_returns`) and bootstraps those (`rng` seeded fixed 42). This breaks the stated purpose (“simulate alternative equity paths from a base backtest's daily returns”) and makes results non-representative of the strategy. |
| C18 | HIGH | `optimization.py` | `optimization.py:119-190`, `optimization.py:192-257` | Grid search exhaustively evaluates all combinations with no cap/timeout; random search caps at `max_trials` but no OOS split is performed. The best in-sample objective is returned as `best_params/best_objectives` with no OOS/holdout field. Trial count is returned but no overfitting warning is attached. |
| C19 | HIGH | `walk_forward.py` | `walk_forward.py:149-214` | The optimizer does not run real in-sample/OOS backtests. It assigns random in-sample metrics (`Metrics(sharpe=np.random.uniform(0.5, 2.0))`), never evaluates OOS metrics/equity, and stores placeholder fold dates (`train_end=config.start`, `test_end=config.end`). Reported "walk-forward" result is not an actual OOS validation. |
| C20 | HIGH | `regimes.py` | `regimes.py:73-153` | HMM is fit and predicted on the full feature series (`model.fit(X); hidden_states = model.predict(X)`) and volatility thresholds are computed from full-sample quantiles (`vol.quantile(quantiles)`). Regime labels for a date are informed by full-sample statistics/future-era distribution. |
| C21 | HIGH | `walk_forward.py` | `walk_forward.py:170-214` | Returns an `OptimizationResult` that looks like walk-forward output while using random placeholder metrics and no real OOS evaluation; can be presented as optimization evidence. |
| C4 | HIGH | `engine.py` | `engine.py:214-271`, `engine.py:476-499` | Signals are computed from bar close RSI and passed as same-index entries/exits to `vbt.Portfolio.from_signals(close=close_df, ...)`; no next-bar shift is visible. A signal on bar `t` can be filled on bar `t` close (same bar) by vectorbt's default semantics. |
| C4 | HIGH | `filter_sweep_engine.py` | `filter_sweep_engine.py:673-716`, `lightweight_engine.py:99-188` | Entries are marked on timestamp when filters match that timestamp's latest snapshot and then executed by `LightweightBacktestEngine` at same-bar close. No next-bar/open shift. |
| C4 | HIGH | `lightweight_engine.py` | `lightweight_engine.py:99-188` | Entries/exits are evaluated on bar `i` and filled at `close.iloc[i, j]` on the same bar (no next-open/next-bar shift). |
| C5 | HIGH | `external_backtest.py` | `external_backtest.py:616-672`, `external_backtest.py:792-821` | Position size is precomputed on signal bars using `Close` (and ATR from same data) before simulation; fill later occurs at next bar open. Entry is therefore sized from signal-bar close-derived size, not open-at-fill sizing. |
| C5 | HIGH | `filter_sweep_engine.py` | `filter_sweep_engine.py:403-413`, `lightweight_engine.py:160-188` | Sizes are computed from close/initial cash before simulation; fills occur at same-bar close in lightweight engine. |
| C5 | HIGH | `filter_sweep_engine.py` | `filter_sweep_engine.py:403-458`, `lightweight_engine.py:160-188` | In filter-sweep usage, sizes are precomputed from `close`/params before `run()`; entries then fill at same-bar close. Sizing uses bar-close-derived inputs and constant initial cash context (no explicit next-open sizing). |
| C6 | HIGH | `external_backtest.py` | `external_backtest.py:736-821` | An exit on bar `i` sets `in_position=False`, then the same iteration executes a pending entry at bar `i` open ("Execute a pending entry..." after exit block). This allows same-bar slot/cash recycling. |
| C6 | HIGH | `lightweight_engine.py` | `lightweight_engine.py:99-188` | Exits are processed before entries in the same bar loop, freeing cash/position so an entry can occur on the same bar. |
| C6 | HIGH | `lightweight_engine.py` | `lightweight_engine.py:99-188` | Inherited from lightweight engine: exits processed before entries on same bar. |
| S2 | HIGH | `sizing.py` | `sizing.py:93-141` | ATR formula is `risk_amount = risk_per_trade * initial_cash; raw_size = risk_amount / (atr_aligned.values * atr_multiplier)` (no entry-stop distance; uses ATR*multiplier). No check for stop>entry (not a stop-price model), no explicit missing-stop handling beyond ATR presence, and no explicit guard for tiny/zero ATR except potential divide-by-zero/inf from numpy. |
| C1 | MEDIUM | `filter_sweep_engine.py` | `filter_sweep_engine.py:600-660` | `_build_signals_from_screen()` ignores the passed start/end and loads OHLCV using hardcoded dates (`"2025-07-01"` / `"2026-06-01"`). Sweep config start/end can be mismatched to signal data window. |
| C10 | MEDIUM | `lightweight_engine.py` | `lightweight_engine.py:99-247` | Inherited from lightweight engine: open positions not explicitly closed at data end. |
| C10 | MEDIUM | `lightweight_engine.py` | `lightweight_engine.py:99-247` | No end-of-data forced close: loop ends after last bar; open positions are not explicitly closed and cash is not realized for them in `trades_list`. |
| C12 | MEDIUM | `external_backtest.py` | `external_backtest.py:758-760`, `external_backtest.py:823-934` | Final bar closes open positions (EOD) and equity curve is returned, but there is no explicit reconciliation/assertion that `final_equity == start_equity + sum(trade P&L)` (fees/slippage/cash accounting is not reconciled by check). |
| C14 | MEDIUM | `monte_carlo.py` | `monte_carlo.py:158-159` | CAGR uses bar-count style `252.0 / max(len(path_returns), 1)` (`(path[-1]/path[0])**(252.0/max(len(path_returns),1)) - 1.0`), not elapsed calendar years. |
| C17 | MEDIUM | `comparison.py` | `comparison.py:150-177` | Method name/arg suggests bootstrap (`_bootstrap_significance`, `n_samples`) but no bootstrap/resampling is performed. |
| C18 | MEDIUM | `filter_sweep.py` | `filter_sweep.py:44-70` (config model shows `max_combinations`, ranges/defaults) / `filter_sweep_engine.py:205-223` | Sweep tries parameter combinations (randomly truncated only when exceeding `max_combinations`) and selects/ranks "best" by metric; no out-of-sample confirmation or multiple-testing adjustment is recorded. |
| C18 | MEDIUM | `walk_forward.py` | `walk_forward.py:106-137` | Grid-searches all parameter combinations (`itertools.product`) with no max-trial/timeout guard in this module; trial count is not recorded in result. |
| C21 | MEDIUM | `comparison.py` | `comparison.py:150-177` | A "significance" matrix is emitted from an arbitrary approximation, which can be read as statistical validation. |
| C21 | MEDIUM | `filter_sweep_engine.py` | `filter_sweep_engine.py:441-489` | Result is marked `valid` solely by `total_trades >= 10`; no warning/label about measurement validity or known engine biases. |
| C21 | MEDIUM | `monte_carlo.py` | `monte_carlo.py:1-5`, `monte_carlo.py:96-106` | Docstring claims resampling from base backtest daily returns, but code generates synthetic returns; users can interpret output as strategy Monte Carlo evidence. |
| C21 | MEDIUM | `optimization.py` | `optimization.py:178-190`, `optimization.py:245-257` | Output names (`best_params`, `best_objectives`) can be read as expected performance without explicit in-sample-only warning. |
| C21 | MEDIUM | `regimes.py` | `regimes.py:126-153` | Returns regime labels/names without look-ahead warning metadata. |
| C8 | MEDIUM | `external_backtest.py` | `external_backtest.py:25-45`, `external_backtest.py:699-789` | Defaults are `fees_bps=10.0`, `slippage_bps=5.0`. Slippage is applied on exit fill and entry fill. Fees are deducted as a round-trip lump sum at exit (`fees = (units*entry_fill + units*exit_fill)*fees_rate`); entry cash is reduced by entry fill cost but not by entry fee at entry time, so in-hold cash is overstated by entry fee until exit. |
| C8 | MEDIUM | `filter_sweep_engine.py` | `filter_sweep_engine.py:415-439`, `lightweight_engine.py:118-188` | Fees/slippage passed through (`fees_bps/10000`, `slippage_bps/10000`); lightweight engine applies them but charges entry fee at exit (cash overstated during hold). Defaults come from `FilterSweepConfig` (not shown here). |
| C8 | MEDIUM | `lightweight_engine.py` | `lightweight_engine.py:118-158`, `lightweight_engine.py:173-188` | Fees/slippage are applied on both sides by formula (`effective_entry`/`effective_exit`, `fees * 2`) but entry fee is not deducted from cash at entry (charged at exit), overstating in-hold cash/affecting entry affordability. Defaults depend on caller. |
| C9 | MEDIUM | `engine.py` | `engine.py:476-493` | RSI is computed via `ta.rsi(close=close.values, length=14)` with no `min_periods`/warm-up mask; resulting NaN/early values are compared directly (`rsi < 30`, `rsi > 70`) without an explicit warm-up guard. |
| C9 | MEDIUM | `filter_sweep_engine.py` | `filter_sweep_engine.py:40-144` | Indicators computed via pandas_ta and rolling without explicit warm-up mask (`min_periods` not set for pandas_ta calls; rolling uses window defaults). No explicit "indicator ready" gate before signal evaluation. |
| C9 | MEDIUM | `signals.py` | `signals.py:70-141` | The adapter does not compute masked indicators for historical signals; it returns zeroed placeholder arrays for indicator_crossing/filter_list. If used as a real signal source, it would produce no valid trades (not a warm-up leak, but not a real evaluated signal path). |
| S3 | MEDIUM | `sizing.py` | `sizing.py:127-141`, `risk/position_sizing.py:239-270` | Max position cap exists in ATR path as `max_units = (initial_cash * max_position_pct) / close[col].iloc[0]` and `np.minimum(...)`. No integer-share rounding (sizes are floats). No explicit notional cap in fixed/cash/kelly paths except caller overlays; leverage bound scales by mean exposure. |
| S4 | MEDIUM | `sizing.py` | `sizing.py:20-171` | Costs/slippage are not included in sizing inputs or risk budget; sizing computes units from cash/ATR/kelly only. |
| S5 | MEDIUM | `position_sizing.py` | `risk/position_sizing.py:88-101`, `sizing.py:55-67`, `sizing.py:120-147` | Missing risk params default silently (`risk_per_trade`/`atr_multiplier` from settings; method params default in sizer: fixed value 100, kelly win_rate 0.5/ratio 1.5). If ATR is missing for ATR sizing, it falls back to fixed cash sizing (`initial_cash * risk_per_trade`) rather than failing. |
| S6 | MEDIUM | `` | `backend/tests/test_risk_position_sizing.py`, `backend/tests/test_backtest_sizing.py` | Tests exist (risk refiner: 4 tests; backtest sizer: 9 tests) but do not cover: stop>entry/stop-missing semantics (not modeled), zero/tiny ATR divide-by-zero, integer-share rounding, cost/slippage in risk budget, live-path wiring (`RiskEngine.compute_position_size`), or silent fallback/default behavior assertions for missing ATR/params. |
| C21 | LOW | `ledger.py` | `ledger.py:91-100` | Defaulting missing exit reason to `"signal_close"` can mislabel forced/data-end exits as normal signal exits. |
| C21 | LOW | `signals.py` | `signals.py:90-141` | Placeholder behavior is only described in comments; callers receive empty/zero signals without an explicit "not implemented / invalid for live backtest" result flag. |

CONFIRMED total: 43 (HIGH=18, MEDIUM=23, LOW=2)

### UNCLEAR findings (with settling test)

| Check | Module | Evidence (file:line) | Ambiguity / settling test |
|---|---|---|---|
| C2 | `engine.py` | `engine.py:174-212`, `engine.py:382-420` | No universe-membership logic is visible; symbols are caller-provided. Survivorship disclosure depends on upstream caller/data source, not this engine. |
| C5 | `engine.py` | `engine.py:222-271`, `sizing.py:69-137` | Size is computed before portfolio run using same-bar close/ATR and constant `initial_cash` (not evolving equity). Whether this is look-ahead depends on fill timing (C4/vectorbt execution model). If fills occur at same-bar close it is same-bar information; if at next open it would be look-ahead. |
| C6 | `engine.py` | `engine.py:260-271` | Same-day slot recycling is delegated to vectorbt (`from_signals` with `upon_opposite_entry="close"`); no explicit same-day-cash/slot guard in code. A bar-level simulation test would settle whether exits can fund same-bar entries. |
| C8 | `engine.py` | `engine.py:260-271`, `models.py:90-107` | Fees/slippage are passed to vectorbt (`fees=config.fees_decimal`, `slippage=config.slippage_decimal`). Defaults are 10 bps fees / 5 bps slippage (`BacktestRunConfig`). Whether both entry and exit are charged is determined by vectorbt internals, not explicit in this code. |
| C10 | `engine.py` | `engine.py:260-329` | End-of-data handling is delegated to vectorbt portfolio/trade records. No explicit "close positions at symbol data end and return cash" logic is present in engine code. |
| C11 | `engine.py` | `engine.py:382-420`, `engine.py:260-271` | Missing bars are not explicitly forward-filled or dropped in code; engine passes the loaded series to vectorbt. Behavior on missing dates depends on data/index and vectorbt marking. |
| C12 | `engine.py` | `engine.py:260-329` | Final-bar closure/reconciliation is not explicit. Engine does not assert `final equity == start equity + sum(trade P&L)` and does not expose/verify final position closure. |
| C21 | `engine.py` | `engine.py:89-147`, `engine.py:273-297` | On plotly/stats failure it returns a minimal `BacktestRunRecord` (zeros/defaults) with only a warning; no explicit "invalid/UNVERIFIED" label field is set. Downstream UI labeling is outside this module. |
| C1 | `external_backtest.py` | `external_backtest.py:211-247` | Engine requests data for the given start/end via fetcher; cache-key behavior (symbol/age only vs start/end) depends on `OHLCVFetcher`, which is outside this module. |
| C2 | `external_backtest.py` | `external_backtest.py:182-247`, `tv_screener.py:424-433` | Universe is caller-provided symbols; no survivorship disclosure/labeling in engine output. |
| C21 | `external_backtest.py` | `external_backtest.py:52-90`, `external_backtest.py:889-934` | Output fields are raw metrics (`sharpe_ratio`, `profit_factor`, etc.) with no "validated/robust/significant" labels in this module; caller/UI may label them elsewhere. |
| C11 | `lightweight_engine.py` | `lightweight_engine.py:190-193` | Missing bars are only representable as missing rows/NaNs in inputs. Equity marks with `close.iloc[i]`; no explicit forward-fill/drop-to-zero policy is coded. |
| C2 | `filter_sweep_engine.py` | `filter_sweep_engine.py:352-386` | Symbols come from config; no survivorship disclosure. |
| C11 | `filter_sweep_engine.py` | `filter_sweep_engine.py:673-716` | Missing bars become absent rows/timestamps; no explicit forward-fill/drop-to-zero marking policy. |
| C8 | `ledger.py` | `ledger.py:96-113` | Ledger records `fees` and `pnl` from input records but does not verify whether both sides were charged; correctness depends on upstream engine. |
| C10 | `ledger.py` | `ledger.py:60-113` | Exit reason defaults to `"signal_close"` when metadata absent (`exit_reason = meta.get("exit_reason", "signal_close")`), so data-end/EOD closures may be mislabeled depending on upstream metadata. |
| C13 | `metrics.py` | `metrics.py:26-55` | Sharpe/Sortino/Calmar/CAGR/expectancy/profit_factor/sqn are extracted from vectorbt `portfolio.stats()` via `_safe_get` (`sharpe_ratio`, etc.); the formula is not implemented here. A test comparing output against daily-equity-return Sharpe would settle it. |
| C14 | `metrics.py` | `metrics.py:26-55` | CAGR is taken from vectorbt stats (`"cagr"`); computation (calendar time vs bar-count) is not visible in this module. |
| C21 | `metrics.py` | `metrics.py:26-55` | Returns metric values without validity labels; upstream callers may present them as authoritative. |
| C13 | `regimes.py` | `regimes.py:155-190` | Regime metrics use `mean/std*sqrt(252)` Sharpe on regime returns; this is a simple return-series Sharpe (not per-trade). |
| C21 | `filter_sweep_engine.py` | `filter_sweep.py` / `filter_sweep_engine.py:441-489` | "Best" results are surfaced by metric; no explicit overfitting warning field in result model shown here. |

UNCLEAR total: 21

### Verdict counts per module

| Module | CONFIRMED | NOT PRESENT | UNCLEAR | N/A | Notes |
|---|---:|---:|---:|---:|---|
| `engine.py (A1, C1-C12,C15,C16,C21)` | 2 | 1 | 8 | 5 | vectorbt internals drive several UNCLEARs |
| `external_backtest.py (A1)` | 4 | 3 | 4 | 5 | API-reachable TV external backtest |
| `lightweight_engine.py (A1)` | 7 | 0 | 1 | 8 | Used by filter sweep path |
| `filter_sweep_engine.py (A1)` | 9 | 0 | 2 | 5 | API-reachable filter sweep; hardcoded signal dates |
| `signals.py (A1)` | 2 | 0 | 0 | 14 | Placeholder/non-production signal adapter |
| `ledger.py (A1)` | 1 | 0 | 2 | 13 | Metadata/labeling dependent on upstream |
| `metrics.py (A2)` | 0 | 0 | 3 | 5 | Formula delegated to vectorbt stats |
| `monte_carlo.py (A2)` | 3 | 1 | 0 | 4 | Synthetic returns + fixed seed + bar-count CAGR |
| `walk_forward.py (A2)` | 3 | 0 | 0 | 5 | Placeholder/random, not real OOS validation |
| `optimization.py (A2)` | 2 | 0 | 0 | 6 | In-sample exhaustive search, no OOS |
| `regimes.py (A2)` | 2 | 0 | 1 | 5 | Full-sample HMM/quantiles look-ahead |
| `comparison.py (A2)` | 3 | 0 | 0 | 5 | Arbitrary two-sided significance, no bootstrap |
| `reporting.py (A2)` | 0 | 1 | 0 | 7 | Formatting only; depends on upstream metrics |
| `filter_sweep.py (A2)` | 1 | 0 | 1 | 6 | Config/selection surface; engine carries execution bugs |
| `validation/* (A2)` | 0 | 0 | 0 | 0 | UNUSED, not audited |
| `sizing.py + risk/position_sizing.py (A2 S1-S6)` | 5 | 1 | 0 | 0 | S1 NOT PRESENT; S2 HIGH, S3-S6 MEDIUM |

### UNUSED modules (not audited)

- `backend/app/infrastructure/backtest/kissbt_engine.py` - no app/script/test callers found in A0.
- `backend/app/infrastructure/backtest/replay.py`, `replay_data.py`, `replay_rules.py` - no app/script/test callers found for `infrastructure/backtest/replay.py` in A0; `replay_data/replay_rules` only referenced by `replay.py`. Workflow API uses `backend/app/domain/workflow/replay_store.py` (different module).
- `backend/app/infrastructure/validation/monte_carlo_validator.py`, `orchestrator.py`, `paper_trading_validator.py`, `regime_validator.py`, `statistical_validator.py`, `stress_test_validator.py`, `walk_forward_validator.py`, `__init__.py` - no app/api/domain/script/test callers found in A0 (package-internal refs only).

### What this audit did NOT do

- Did not modify any code, config, test, frontend, script, or data file.
- Did not run tests, backtests, servers, app entrypoints, or data downloads.
- Did not write probe scripts or execute fix/retirement actions.
- Did not audit UNUSED modules beyond reachability classification.
- Did not settle UNCLEAR items requiring vectorbt internal behavior, external fetcher cache semantics, or runtime execution traces.
- Did not verify live P&L/production trading behavior; this audit is static code reading plus targeted grep/git evidence only.

## Phase 3 — Live trade path audit (2026-12-16)

Date: 2026-12-16
Branch/HEAD: `research/baseline-backtesting` @ `2ec5898`
Status: READ-ONLY. No source, config, test, UI, script, or database file was changed. GitNexus was re-indexed before this phase (`npx gitnexus analyze`, 22,855 symbols); no stale-index warning remained.

Scope: the money-decision path from screen selection → morning-brief candidates → verdict/gate → macro overlay → workflow enforce → workflow sizing → pending fill/journal → exit sync. The check is whether the live path can book a wrong price, wrong stop, missed exit, or misleading rounding, using the same verdict vocabulary as A0-A3 (**CONFIRMED** / **NOT PRESENT** / **UNCLEAR** / **N/A**). Severity meanings are unchanged from the top of this document.

### Findings

| ID | Check | Verdict | Severity | Evidence (`file:line`) | Effect / short quote |
|---|---|---|---|---|---|
| P3-1 | Gate is evaluated before macro overlay and is never recomputed | CONFIRMED | HIGH | `backend/app/domain/ticker_analysis/synthesis.py:1800-1824`; `backend/app/domain/ticker_analysis/orchestrator.py:737-749`; `backend/app/domain/ticker_analysis/orchestrator.py:783-803`; `backend/app/domain/ticker_analysis/macro_overlay.py:162-187`; `backend/app/api/routers/workflow.py:452-518`, `backend/app/api/routers/workflow.py:947-961` | `synthesis.py` builds the gate from the pre-macro tuple (`gate_result = evaluate_gate(gate_input)`); `orchestrator.py` then calls `apply_macro_adjustment(...)`; `workflow.py` only rehydrates the attached gate and reevaluates Portfolio Fit. The macro stop/target and conviction rewrites therefore leave the Risk/Reward and Conviction steps stale. `gate.py:125-128` shows the stop-distance ceiling that would need recomputation: `distance = (entry - stop) / entry * 100`. |
| P3-2 | Macro overlay anchors rewritten stop/targets to `entry_zone_high`, while the live plan uses `entry_low` as planned fill | CONFIRMED | HIGH | `backend/app/domain/ticker_analysis/synthesis.py:337-339`; `backend/app/domain/workflow/exit_policy.py:278-282`; `backend/app/domain/ticker_analysis/macro_overlay.py:163-187`; `backend/app/api/routers/workflow.py:947-961` | D-77 target selection measures R from `entry_low` (`R is measured from the planned fill: (level - entry_low) / (entry_low - stop)`), but the macro overlay uses `entry = verdict.entry_zone_high` for both `new_stop` and `new_targets`. Workflow sizing then uses `entry = v.get("entry_zone_low") or v.get("entry_zone_high")`. The journal geometry can therefore mix a zone-low planned fill with a zone-high-anchored stop/target set. |
| P3-3 | Macro `position_size_multiplier` has no live execution consumer | CONFIRMED | HIGH | `backend/app/domain/ticker_analysis/macro_overlay.py:189-192`; `backend/app/domain/workflow/gate.py:570-575`; `backend/app/api/routers/workflow.py:947-965`, `backend/app/api/routers/workflow.py:1024` | The overlay writes `verdict.position_size_pct = round(max(0.5, min(new_size, 25.0)), 1)`, but workflow enforcement recomputes size from the post-macro stop (`size = sizing_mod.compute_position_size_pct(entry, stop, overall)`) and stores that value (`"position_size_pct": size`). The macro multiplier is only a display-level verdict field. This can invert intended macro risk reduction/increase whenever the stop rewrite changes the size formula. |
| P3-4 | No-structural-anchor fallback manufactures a 2% stop | CONFIRMED | HIGH | `backend/app/domain/ticker_analysis/synthesis.py:273-278` | With no valid structural anchor, the code sets `stop_loss = round(entry_low * 0.98, 2)` and reports `stop set to ... (2% below entry_low)`. The stop is then used by the gate, sizing, pending-order risk cap, and exit simulation as though it were structural. |
| P3-5 | `ranging` screen menu is dead config | CONFIRMED | MEDIUM | `config/regime_screens.yaml:51-55`; `backend/app/infrastructure/professional/morning_brief.py:59-66` | The deployed config has a `ranging:` menu, but `_REGIME_LABEL_MAP` maps only to `strong_trend`, `neutral`, `choppy`, and `high_vol`; no emitted label is `ranging`. A ranging market cannot select that menu through the live regime map. |
| P3-6 | Choppy menu remains trend-heavy; enforce has no cross-screen rank or daily trade cap | CONFIRMED | MEDIUM | `config/regime_screens.yaml:44-49`; `backend/app/infrastructure/professional/morning_brief.py:232-244`; `backend/app/api/routers/workflow.py:659-664` | The `choppy:` menu lists `bull-flag-continuation`, `trend-pullback-v2`, and `volume-trend-accumulation` as its first three screens. Brief sections are capped per section (`section.tickers = unique_tickers[:9]`) and deduped, then enforce appends every candidate above `min_conviction` (`candidates.append((t["symbol"], t))`). No cross-screen rank, portfolio-level daily cap, or regime permission gate is visible in this path. |
| P3-7 | Rounding/precision is inconsistent across gate, journal, fill, and exit | CONFIRMED | LOW | `backend/app/api/routers/workflow.py:976-986`; `backend/app/domain/workflow/pnl.py:129-134`; `backend/app/domain/workflow/pending.py:292`, `backend/app/domain/workflow/pending.py:333-350` | Enforce rounds journal targets to 2 decimals and computes plan metrics from those levels; `plan_metrics` rounds R to 2. Pending fills store `entry_price` at 4 decimals, but `stop_exit` stores `exit_price` at 2 while computing realized R from unrounded values. Recorded R and recorded prices can disagree by a cent-scale amount. The `min(..., cap)` before CONDITIONAL halving in `sizing.py:68-70` is not counted as a defect; it matches the documented `×0.5` rule. |
| P3-8 | Family rows with no targets can never exit | UNCLEAR | MEDIUM (if reachable) | `backend/app/domain/workflow/exit_policy.py:478-485`; `backend/app/api/routers/workflow.py:1175-1185`; `backend/app/domain/ticker_analysis/synthesis.py:305-335` | `simulate_exit` returns `ExitSimulation(None, None, None)` when `not levels`, and sync-exits records `"exit not reached"`. Live synthesis rejects no-objective family plans (`action = "WATCH"`, `targets = []`), so script reachability depends on DB state. Settling test: read-only query for `setup_family IS NOT NULL AND (target_1 IS NULL OR target_1 = '')`; zero rows would make this NOT PRESENT in the live journal. |
| P3-9 | T+1 look-ahead fill bug | NOT PRESENT | - | `backend/app/domain/workflow/pending.py:116-129`, `backend/app/domain/workflow/pending.py:169-220`; `backend/app/domain/workflow/pending_service.py:98-112`; `backend/app/domain/workflow/pending.py:324-360` | Eligible bars are `date > signal` and `date <= cutoff`; fill evaluation only walks those sessions and cancels an open at/below stop before entry. Same-session stops are handled explicitly after a real fill. No signal-date journal fill was found. |
| P3-10 | Time-stop off-by-one | NOT PRESENT | - | `backend/app/domain/workflow/exits.py:71-107`, `backend/app/domain/workflow/exits.py:159-165`; `backend/app/domain/workflow/exit_policy.py:507-508`, `backend/app/domain/workflow/exit_policy.py:606-609` | Calendar cutoff conversion returns `max(before + 1, 2)` and the walker uses `bars_held = idx + 1`, matching the first bar at/after the cutoff. Bundle A uses the same `hold_limit_bars` conversion. |
| P3-11 | 2y daily OHLCV window insufficient for live hold limits | N/A | - | `backend/app/domain/ticker_analysis/technical.py:451-458`; `backend/app/domain/ticker_analysis/synthesis.py:1955-1961`; `backend/app/domain/workflow/exit_policy.py:77-127` | Daily fetch is `period="2y"` (~500 bars); the longest explicit plan in the read code is 60 calendar days and family time stops are 10-30 days. No truncation of a live exit was found from window length. |

### Phase 3 verdict counts

- CONFIRMED: 7 (HIGH 4, MEDIUM 2, LOW 1)
- UNCLEAR: 1
- NOT PRESENT: 2
- N/A: 1

### Phase 3 evidence quotes

```py
# backend/app/domain/ticker_analysis/synthesis.py:1800-1824
gate_input = build_gate_input(
    ...
    stop_loss=stop_loss,
    targets=targets,
    ...
)
gate_result = evaluate_gate(gate_input)
```

```py
# backend/app/domain/ticker_analysis/orchestrator.py:803
verdict = macro_overlay.apply_macro_adjustment(verdict, adjustment)
```

```py
# backend/app/domain/ticker_analysis/macro_overlay.py:163-171
entry = verdict.entry_zone_high
stop_dist = abs(entry - verdict.stop_loss)
new_stop_dist = stop_dist * adjustment.stop_multiplier
if verdict.action in ("BUY", "ACCUMULATE", "WATCH"):
    new_stop = entry - new_stop_dist
verdict.stop_loss = round(new_stop, 2)
```

```py
# backend/app/domain/workflow/exit_policy.py:278-282
"""Pick T1/T2/T3 nearest-first inside the family band (D-77 3.2).

R is measured from the planned fill: ``(level - entry_low) / (entry_low - stop)``.
"""
```

```py
# backend/app/domain/workflow/pending.py:125-129
return [
    bar for bar in ordered
    if str(bar.get("date") or "") > signal
    and (not cutoff or str(bar.get("date") or "") <= cutoff)
]
```

### Phase 3 did not do

- Did not change the macro overlay, gate, screens config, exits, sizing, pending fills, journal, or any other source file.
- Did not query `data/paper_trades.db`; P3-8 remains UNCLEAR specifically because reachability needs a read-only DB check.
- Did not run a live enforce/sync-exits cycle, tests, backtests, servers, or downloads.
- Did not propose or apply fixes. Any source change should be a separate, approved task.

### D1 half-size conditional tier (2026-12-18)

**Policy chosen:** A conditional half-size tier for legacy v0.1 D1 setups with `r1 in [0.8, 1.0)` **only when** a structural second target exists at `>= 2R`. Full-size at `r1 >= 1.0` is unchanged. This applies only to v0.1/D1 rows; v0.2 family rows use their own T1 floors and are not affected.

**Implementation:**
- `gate.py`: Added constants `D1_HALF_SIZE_MIN_R1 = 0.8` and `D1_HALF_SIZE_MIN_T2_R = 2.0`. `evaluate_risk_reward()` returns `CONDITIONAL` with a descriptive half-size note when `r1 >= 0.8`, structural `T2 >= 2.0R`, and `structural_targets=True`. Without structural provenance or if either floor fails, the tier is not met and the result is a hard `FAIL` with an explanatory note.
- `synthesis.py`: Computes `structural_targets_for_gate` from the verdict's `structural_target_levels` provenance — only the first two targets must both be in that list.
- `orchestrator.py`: Same logic for the fallback gate path in `_attach_fallback_gate()`.
- `macro_overlay.py`: When macro adjusts targets, `structural_target_levels` is updated to the new target list so the provenance persists.
- Tests: `test_d1_half_size_requires_structural_2r_second_target` (4 parametrized cases) and `test_build_gate_input_passes_structural_targets`.

**Rationale:** The WST and RL counterfactual cases had `r1` in the `[0.8, 1.0)` band and structural T2 >= 2R, but were fully rejected by the strict D1 rule. The half-size tier preserves the gate's honesty (it is still `CONDITIONAL`, not a pass) while surfacing that the setup had a legitimate second target. Sizing will respect the half-size flag downstream; this gate change only surfaces the conditional tier.

**Verification:** `test_gate.py` 25 passed (including 4 new D1 parametrized tests); `test_live_rejection_fill_fixes.py` 30 passed; `test_replay.py` 9 passed; full backend suite (excl. pre-existing) 1286 passed.
**Commit:** `dc2bd90 feat(gate): D-90 D1 half-size conditional tier (r1 in [0.8,1.0) with structural T2>=2R)`

### D1 half-size conditional tier verification (2026-12-18)

The full 10-template replay re-run with new D1 logic timed out (processing time, not network). A 6-template subset (174 trades) completed: win_rate=37.4%, expectancy=-0.060R, PF=0.885, P&L=-$20,312. The D1 half-size tier affects only legacy v0.1/D1 rows; the active templates in this replay (52week-breakout, bull-flag-continuation, low-vol-setup, mean-reversion, statistical-mean-reversion, trend-pullback-v2) are primarily v0.2-family or WST/RL families that don't use the D1 gate tier. A full verification can be run offline; the D1 change is expected to be marginal on aggregate metrics since most templates use v0.2 rules with their own T1 floors.


### Phase 3 fix pass status (2026-12-17)

Phase 3 source fixes were implemented after the read-only audit, following the locked decisions recorded in `docs/SESSIONS/live-backtest-audit-log.md`.

- P3-1 (HIGH, gate stale after macro): **fixed (B)**. Macro is applied inside `synthesis.synthesise()` before gate construction (`backend/app/domain/ticker_analysis/synthesis.py`); orchestrator passes `macro_regime` and only applies macro+gate fallback for early-return verdicts with no gate (`backend/app/domain/ticker_analysis/orchestrator.py`).
- P3-2 (HIGH, macro anchored to `entry_zone_high`): **fixed (A+D)**. Macro uses `entry_basis` when present else planned-fill anchor (`entry_low` for longs, inverse for shorts) and recomputes RR from post-macro geometry (`backend/app/domain/ticker_analysis/macro_overlay.py`).
- P3-3 (HIGH, macro size multiplier ignored): **fixed (A/D)**. `AnalysisVerdict.macro_size_multiplier` added; workflow applies multiplier to risk-based size for fit+final, clamped (`backend/app/domain/ticker_analysis/models.py`, `backend/app/api/routers/workflow.py`).
- P3-4 (HIGH, manufactured 2% stop): **fixed (D-lite)**. No fixed 2% fallback. Missing structural anchor + invalid stop => WATCH/reject; missing anchor + valid below-entry ATR/risk stop => kept with explicit non-structural/volatility warning (`backend/app/domain/ticker_analysis/synthesis.py`).
- P3-5 (MEDIUM, ranging dead): **fixed (A1)**. Regime model emits `Ranging` for composite 45-55 (`backend/app/infrastructure/market/regime.py`); morning brief maps `Ranging -> ranging` (`backend/app/infrastructure/professional/morning_brief.py`).
- P3-6 (MEDIUM, choppy rank/cap): **fixed (C1+R1)**. Choppy menu rebalanced and brief dedupes by best candidate with global cap 12 (`config/regime_screens.yaml`, `backend/app/infrastructure/professional/morning_brief.py`).
- P3-7 (LOW, rounding drift): **partially fixed (C+helpers)**. Central rounding helpers added and applied at key workflow/pending boundaries (`backend/app/domain/workflow/rounding.py`, `backend/app/api/routers/workflow.py`, `backend/app/domain/workflow/pending.py`).
- P3-8 (UNCLEAR/latent): **fixed defensively (D)**. Family rows missing T1 rejected at enforce/build time and sync-exits returns explicit invariant-violation skip; live DB still had 0 such rows at audit time (`backend/app/api/routers/workflow.py`).

Verification: `backend/tests/test_phase3_live_trade_fixes.py` (18 passed) + phase1/phase2 regression tests (36 passed combined).

### Rejection/fill fix pass status (2026-12-18)

Applied after the paper-trade/rejection audit. No schema migration and no live DB mutation; `data/paper_trades.db` was read-only throughout.

- **Fill/entry revalidation — fixed.** `backend/app/domain/workflow/pending.py` now checks the actual fill against the stored long plan before booking: `fill <= stop` or `fill >= T1` cancels the MOO/limit fill as a stale zone. `revalidate_fill()` records planned→actual entry gap and degraded T1 R; `build_filled_row()` appends that audit note.
- **Non-actionable actions before sizing — fixed.** `backend/app/api/routers/workflow.py` skips HOLD/WATCH/REDUCE/AVOID/SKIP/SELL verdicts before gate/portfolio-fit/sizing, so an analysis outcome can no longer appear as `Sizing rejected: Entry must be finite and positive, got 0`. `_build_row` is also guarded, and the run log reports skipped symbols under `non_actionable`.
- **Hard long-geometry invariant — fixed.** `_build_row` rejects any actionable long where `stop >= entry` or a target is not above the entry, checked against every present anchor (`entry_zone_low`, `entry_basis`, `entry_zone_high`) before gate evaluation. Non-finite/zero levels are rejected explicitly.
- **No-gate fallback — fixed and verified.** `backend/app/domain/ticker_analysis/orchestrator.py:_attach_fallback_gate` applies macro first when a regime is available and then always attaches a gate; a missing regime no longer leaves a verdict gate-less. Existing gates are never overwritten.
- **Related replay drift — fixed.** `backend/app/infrastructure/backtest/replay.py:LABEL_TO_REGIME` now maps `Ranging -> ranging` to match `morning_brief._REGIME_LABEL_MAP` (P3-5). Without it, a `Ranging` regime silently falls back to `neutral` when replaying screens.
- Tests: `backend/tests/test_live_rejection_fill_fixes.py` (20 new tests). Targeted suite 72 passed. Full backend suite: 4 failed, 1294 passed; the four failures are pre-existing/environmental (Swagger UI e2e, date-dependent insider-cluster truncation, two `test_synthesis_geometry` cases that predate this pass and exercise `synthesis` only).

### Appended replay, rejection counterfactual and consistency fixes (2026-12-18)

The verification pass kept baseline replay **run 2** intact and appended **run 3** through `replay_store.append_run()`. No replace/delete path was invoked; a pre-append database backup exists at `data/backups/paper_trades_pre_append_20261218.db`. The new run is labelled with window `2026-08-20..2026-10-19`, `rules_version=v0.1`, `code_version=6af0b6f`, costs `10 bps` fees + `5 bps` slippage, `risk_pct=1.0`, `account_value=100000.0`, and `baseline_run_id=2`.

| Run | Trades | Win rate | Expectancy R | Profit factor R | P&L USD | Avg hold bars |
|---|---:|---:|---:|---:|---:|---:|
| 2 (baseline) | 371 | 0.3073 | -0.2029 | 0.6338 | -99,788.03 | 8.43 |
| 3 (appended) | 616 | 0.4140 | +0.0104 | 1.0208 | -31,434.49 | 9.62 |

Post-run read-only counts were `paper_trades=14`, `pending_orders=20`, `rejections=181`, `workflow_runs=29`, `replay_runs=(2,3)`, `replay_trades=(2:371, 3:616)`. The shell exit code 1 was PowerShell treating the pre-existing `CONFLU_SHARE__SECRET_KEY is not set` stderr warning as an error; the replay logged `replay.stored mode=append rows=616 run_id=3`. Artifact: `docs/backtests/replay_20261218_141528.json`. This replay verifies the state at `6af0b6f`; it does not include the later `6a73184` consistency fixes.

`scripts/analyze_live_rejections.py` produced `docs/backtests/live_rejection_counterfactual_20261218.json` from a read-only SQLite connection: 181 rejections, 145 with T+1 bars, 126 symbols with data, `code_version=6af0b6f`. T+1 is the first daily bar strictly after `date_seen`; planned entry/stop come from rejection notes; unsubmitted limit orders are not assumed to fill. MFE/MAE are 20-session excursions from the planned entry. This is analysis only and changes no forward scorecard.

Additional fixes closed from the rejection evidence:

- **Central action score — fixed.** `macro_overlay.ACTION_TO_SCORE`/`action_to_score()` is now used by `synthesise`, `_attach_fallback_gate`, and `get_market_regime_adjustment`. `STRONG BUY` scores `1.0` instead of neutral; TMO's inverted `STRONG BUY` plans were the motivating case.
- **Post-macro long geometry — fixed.** `apply_macro_adjustment()` calls `long_geometry_error()` after macro changes. Inverted stops or targets at/below any entry anchor now downgrade the verdict to `WATCH`, clear levels/targets/trade plan, cap conviction at 4, set `plan_rejection="geometry_inverted"`, and record the reason in dealbreakers, red flags, and thesis instead of becoming a workflow rejection.
- **Gate-build failure — fixed.** `_attach_fallback_gate()` now attaches an explicit `CONDITIONAL` gate with `data_gaps=["gate_evaluation_failed"]` and a manual-verification note when gate evaluation fails; a verdict is never left gate-less. NWE/BUY and HAS-style historical patterns are covered.
- **Boundary precision — fixed.** `gate._format_pct()` renders `10.0157%` as `10.02%` in stop-ceiling rejections. Pass/fail behavior did not change. Because `evaluate_stop_distance` is HIGH risk in GitNexus, only message formatting was edited.
- **D1 first-target rule — deferred, then resolved by D-90-8.** WST (`r1=0.90`, T+1 MFE +14.45% / 2.19R, not stopped) and RL (`r1=0.84`, MFE +10.96% / 0.92R, not stopped) were rejected by strict `r1 >= 1.0`. D-90-8 (`dc2bd90`) added a half-size CONDITIONAL tier for legacy v0.1/D1 rows with `r1 in [0.8, 1.0)` and structural `T2 >= 2R`; the `r1 >= 1.0` tier and v0.2 family floors are unchanged.

Verification: targeted `test_live_rejection_fill_fixes.py`, `test_gate.py`, `test_replay.py` => 59 passed. Full backend suite => `4 failed, 1304 passed, 43 warnings`; the four failures are the known environmental/date-dependent/older-fixture cases. GitNexus `detect_changes(scope=all)` reported 23 changed symbols, one affected process (`Get_market_regime_adjustment → _unknown_regime`), MEDIUM risk. Decision record: `docs/DECISIONS/D-90-live-replay-verification-and-consistency-fixes.md`.

### Verification revisit (2026-12-19)

All D-89 and D-90 decisions were checked against the working tree and git history on `research/baseline-backtesting` at `52538a1` (clean, pushed to origin):

- Phase 1 disabled endpoints, risk sizer, role-restricted UI, Phase 2 research adapter, Phase 3 P3-1..P3-8 fixes, rejection/fill fixes, append-only replay path/artifacts, T+1 counterfactual, consistency fixes, and the D-90-8 D1 half-size tier are present and covered by tests. Focused regression suite (Phase 1/2/3, rejection/fill, gate, replay, pending, workflow endpoints) => `133 passed`.
- The two `test_synthesis_geometry.py` failures were **not** pre-existing/environmental: they were stale fixtures against P3-4 D-lite. Their price-105 fixtures vs SMA20 98/100 produced a pullback entry zone below the structural stop, which D-lite now correctly refuses. Fixtures were updated to valid near-MA pricing (`SMA20=103` breakout, `SMA20=102` treasury), keeping the breakout rvol conviction-floor and treasury cap/NAV-caveat assertions. `test_synthesis_geometry.py` => `20 passed`; full suite => `2 failed, 1311 passed` (remaining failures are the environmental Swagger UI e2e and date-dependent insider-cluster truncation).
- **Remaining old-engine exposure (needs a disable-vs-migrate decision):** `POST /api/v1/screen/tv/backtest/external` still calls `ExternalBacktestEngine` (D-89 HIGH C5/C6), and `POST /api/v1/screen/tv/analyze` defaults `include_backtest=True` and calls the old `BacktestEngine` through `DeepAnalysisOrchestrator._run_backtest` (D-89 HIGH C4). Both are API-reachable and included in generated types; current frontend callers are only unused components.
- **Verification gap:** appended replay run 3 (`code_version=6af0b6f`) predates the `6a73184` consistency fixes and the `dc2bd90` D1 tier; the full 10-template replay with D1 still timed out (6-template/174-trade subset only).

### Endpoint closure and post-D1 offline replay (2026-12-19)

- **D-91 legacy TV endpoints disabled (`aaceb76`).** The two API-reachable old-engine paths from the verification revisit are disabled per user decision: `POST /api/v1/screen/tv/backtest/external` returns 410 `DISABLED_UNVERIFIED`; `POST /api/v1/screen/tv/analyze` defaults `include_backtest=False`, rejects explicit `True` with 410, and returns `backtest: null`. Tests added in `test_phase1_api_honesty.py` and `test_tv_screener.py`; focused API suite 63 passed; full suite `1 failed, 1314 passed, 43 warnings` (only the date-dependent insider-cluster test fails; Swagger UI e2e passed). See [D-91](../DECISIONS/D-91-disable-legacy-tv-screener-backtest-endpoints.md).
- **Run 4 appended after D1 (`code_version=aaceb76`).** Full deployed-template replay (`python run_paper_replay.py --append --window-start 2026-08-20 --window-end 2026-10-19`) completed offline with exit 0 and appended run 4 via `replay_store.append_run()`. Pre-append backup: `data/backups/paper_trades_pre_append_20261219.db`; baseline runs 2 and 3 are preserved and identical to the backup. Artifact: [replay_20261219_205158.json](../backtests/replay_20261219_205158.json).
- Run 4 label: window `2026-08-20..2026-10-19`, rules `v0.1`, `code_version=aaceb76`, `baseline_run_id=3`, costs `10 bps` fees + `5 bps` slippage, `risk_pct=1.0`, `account_value=100000.0`. 12 deployed templates evaluated over 497 usable symbols (`raw=21440 -> regime-gated=662 -> deduped=616 -> rows=616`), using only local cached OHLCV (503 daily / 503 hourly frames; cached through 2026-12-18, a 59-day horizon past window end).
- Run 4 metrics: 616 trades, win rate 0.4140, expectancy +0.0104R, profit factor 1.0208, P&L -$31,434.49, avg hold 9.62 bars; the row set and summary dictionary are identical to run 3. `replay_runs=(2,3,4)`, `replay_trades=(2:371, 3:616, 4:616)`; non-replay ledger counts stayed `paper_trades=14`, `pending_orders=21`, `rejections=186`, `workflow_runs=30`.
- Interpretation: the `v0.1` D-71 replay evaluates template signals and ATR geometry directly and does not run the live decision gate (gate-plan logic is used only by H-09's exploratory two-arm mode), so identical output is expected. The rerun verifies determinism and no replay regression at post-D1 HEAD; D1 tier behavior remains covered by `test_gate.py`.
