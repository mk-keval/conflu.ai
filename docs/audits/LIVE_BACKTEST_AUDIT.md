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

pending

## A3 Summary

pending
