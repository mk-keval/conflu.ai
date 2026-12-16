"""Adapter exposing the trusted research backtest engine to the backtest API.

This wraps (never modifies) ``backend.app.research.engine.run_portfolio`` and the
matching research data/signal/metric helpers. The goal is that a run started from
the API uses the same code path as ``scripts/run_research_baseline.py``: span-keyed
downloads, warm-up masked indicators, close-of-bar signals, ATR stops, next-open
entries, and daily-equity based metrics.

The unverified vectorbt engines stay in place for the validation modules; this
module is the only new entry point used by ``POST /api/v1/backtest``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable

import pandas as pd

from backend.app.core.database import get_db
from backend.app.core.logging import get_logger
from backend.app.domain.models import Metrics
from backend.app.infrastructure.backtest.models import BacktestRunConfig, BacktestRunRecord
from backend.app.research.data import (
    coverage_report,
    download_daily,
    load_universe,
    panel_span,
)
from backend.app.research.engine import (
    NON_TRADABLE,
    ExitRules,
    PortfolioRules,
    Trade,
    run_portfolio,
)
from backend.app.research.indicators import add_indicators
from backend.app.research.metrics import compute_metrics, metrics_to_dict, trades_in_window
from backend.app.research.setups import SETUPS, eligible

log = get_logger("conflu.backtest.research_adapter")

DEFAULT_SETUP = "statistical_mean_reversion"

# Warm-up: every setup needs at least 200 bars for ema200 to stop being NaN.
# Reject shorter panels instead of silently reporting warm-up-only statistics.
MIN_BARS_PER_SYMBOL = 220
SPAN_TOLERANCE_DAYS = 10
ENGINE_SEED = 42

DataLoader = Callable[
    [list[str], str, str, str],
    tuple[dict[str, pd.DataFrame], list[tuple[str, str]], dict],
]
UniverseLoader = Callable[[str], list[str]]
Store = Callable[[str, dict[str, Any]], None]


@dataclass
class ResearchRunResult:
    """Everything the API needs after one research-engine run."""

    record: BacktestRunRecord
    metrics: dict[str, Any]
    trades: list[Trade]
    equity: pd.Series
    setup: str
    caveats: list[str]
    engine: str = "research"


class ResearchBacktestAdapter:
    """Run the research engine and persist results in the backtest tables."""

    def __init__(
        self,
        data_loader: DataLoader | None = None,
        universe_loader: UniverseLoader | None = None,
        store: Store | None = None,
        cache_dir: str = ".cache/research",
    ) -> None:
        self._data_loader: DataLoader = data_loader or download_daily
        self._universe_loader: UniverseLoader = universe_loader or load_universe
        self._store: Store = store or self.persist
        self._cache_dir = cache_dir
        self._log = log

    async def run(
        self,
        config: BacktestRunConfig,
        signal_params: dict[str, Any] | None = None,
    ) -> ResearchRunResult:
        """Run a research backtest off the event loop."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, self._run_sync, config, dict(signal_params or {})
        )

    def _run_sync(
        self,
        config: BacktestRunConfig,
        signal_params: dict[str, Any],
    ) -> ResearchRunResult:
        started = time.monotonic()
        setup = str(signal_params.get("setup") or DEFAULT_SETUP)
        if setup not in SETUPS:
            raise ValueError(
                f"Unsupported setup '{setup}'. Choose one of: {', '.join(sorted(SETUPS))}"
            )
        if config.position_sizing != "fixed":
            raise ValueError(
                f"position_sizing='{config.position_sizing}' is not supported by the "
                "research engine; use 'fixed' (position size comes from ATR risk rules)."
            )

        start = config.start.strftime("%Y-%m-%d")
        end = config.end.strftime("%Y-%m-%d")
        if pd.Timestamp(end) < pd.Timestamp(start):
            raise ValueError("end date is before start date")

        symbols = [s for s in config.symbols if s not in NON_TRADABLE]
        universe_path = signal_params.get("universe_path")
        if universe_path:
            extra = self._universe_loader(str(universe_path))
            symbols = list(dict.fromkeys(symbols + [s for s in extra if s not in NON_TRADABLE]))
        if not symbols:
            raise ValueError("No tradable symbols supplied")

        data, dropped, cache_stats = self._data_loader(symbols, start, end, self._cache_dir)
        actual_start, actual_end = panel_span(data)
        if actual_start is None or actual_end is None:
            raise ValueError("No price data loaded for the requested symbols and window")

        coverage = coverage_report(data, start, end)
        if coverage["n_symbols"] == 0:
            raise ValueError("No tradable symbols with usable data")
        if len(coverage["early_end"]) > 0.05 * max(1, coverage["n_symbols"]):
            raise ValueError(
                "Data coverage check failed: too many symbols end early: "
                f"{coverage['early_end'][:10]}"
            )
        if actual_start > pd.Timestamp(start) + pd.Timedelta(days=SPAN_TOLERANCE_DAYS):
            raise ValueError(
                f"Panel starts {actual_start.date()} but {start} was requested; "
                "only span-keyed research cache data is used."
            )
        if actual_end < pd.Timestamp(end) - pd.Timedelta(days=SPAN_TOLERANCE_DAYS):
            raise ValueError(
                f"Panel ends {actual_end.date()} but {end} was requested; "
                "use a window covered by the data."
            )

        tradable_frames = [df for s, df in data.items() if s not in NON_TRADABLE and len(df)]
        if tradable_frames and min(len(df) for df in tradable_frames) < MIN_BARS_PER_SYMBOL:
            raise ValueError(
                f"Need at least {MIN_BARS_PER_SYMBOL} daily bars per symbol for indicator "
                "warm-up (ema200); the requested window is too short."
            )

        for symbol in list(data):
            data[symbol] = add_indicators(data[symbol])

        setup_fn = SETUPS[setup]
        signals: dict[str, pd.Series] = {}
        total_signals = 0
        for symbol, df in data.items():
            if symbol in NON_TRADABLE or not eligible(df).any():
                signals[symbol] = pd.Series(False, index=df.index)
                continue
            sig = setup_fn(df).fillna(False).astype(bool)
            signals[symbol] = sig
            total_signals += int(sig.sum())

        exit_rules = ExitRules(
            stop_atr=float(signal_params.get("stop_atr", 2.0)),
            target_atr=float(signal_params.get("target_atr", 3.0)),
            max_hold_bars=int(signal_params.get("max_hold_bars", 15)),
        )
        portfolio_rules = PortfolioRules(
            start_equity=float(config.initial_cash),
            risk_pct=float(signal_params.get("risk_pct", 0.5)),
            max_positions=int(signal_params.get("max_positions", 8)),
            max_position_pct=float(signal_params.get("max_position_pct", 20.0)),
            cost_bps_per_side=float(config.fees_bps + config.slippage_bps),
            allow_same_day_recycling=False,
        )
        if (
            exit_rules.stop_atr <= 0
            or exit_rules.target_atr <= 0
            or exit_rules.max_hold_bars < 1
            or portfolio_rules.risk_pct <= 0
            or portfolio_rules.max_positions < 1
            or portfolio_rules.max_position_pct <= 0
        ):
            raise ValueError("Research exit and portfolio parameters must be positive")

        trades, equity = run_portfolio(
            data, signals, exit_rules, portfolio_rules, seed=ENGINE_SEED
        )

        benchmark_returns = (
            data["SPY"]["close"].pct_change() if "SPY" in data else None
        )
        eval_start = str(signal_params.get("eval_start") or start)
        metrics = compute_metrics(
            trades_in_window(trades, eval_start),
            equity,
            benchmark_returns=benchmark_returns,
            start_equity=portfolio_rules.start_equity,
        )

        max_dd_pct = abs(metrics.max_drawdown_pct)
        ui_metrics: dict[str, Any] = {
            "sharpe_ratio": metrics.sharpe,
            "sortino_ratio": metrics.sortino,
            "calmar_ratio": (
                metrics.cagr / max_dd_pct if max_dd_pct > 0 else None
            ),
            "max_drawdown_pct": max_dd_pct,
            "win_rate": metrics.win_rate * 100.0,
            "total_return_pct": metrics.total_return_pct,
            "profit_factor": metrics.profit_factor,
            "expectancy": metrics.pnl_usd_mean,
            # The research engine does not produce these; never fabricate them.
            "sqn": None,
            "ulcer_index": None,
        }

        caveats = [
            f"Research engine, seed {ENGINE_SEED}: same-date candidate ties are "
            "resolved deterministically; fills are not a live-order simulation.",
            "Metrics use closed trades only; censored trades are excluded from "
            f"win rate and R statistics ({metrics.n_censored} censored).",
            "Walk-forward, Monte Carlo, optimizer, comparison, regime detection "
            "and filter sweep remain disabled as unverified (D-89).",
            "Run with at least "
            f"{MIN_BARS_PER_SYMBOL} daily bars per symbol; shorter windows are rejected.",
        ]
        if total_signals == 0:
            caveats.append(
                f"No {setup} signals fired on this window; the metrics are zero by "
                "construction, not evidence of an edge."
            )

        duration_ms = (time.monotonic() - started) * 1000
        record = BacktestRunRecord(
            run_id=config.run_id,
            config_hash=self._config_hash(config, setup, signal_params),
            symbol=",".join(symbols),
            timeframe=config.timeframe,
            start_date=config.start,
            end_date=config.end,
            initial_cash=config.initial_cash,
            position_sizing="fixed",
            metrics=Metrics(
                sharpe=metrics.sharpe,
                sortino=metrics.sortino,
                calmar=ui_metrics["calmar_ratio"],
                # Domain Metrics keeps the signed research drawdown; the UI
                # contract above uses its positive magnitude.
                max_dd=metrics.max_drawdown_pct / 100.0,
                win_rate=metrics.win_rate,
                expectancy=metrics.pnl_usd_mean,
                profit_factor=metrics.profit_factor,
                sqn=None,
                ulcer=None,
                cagr=metrics.cagr / 100.0,
            ),
            trades_count=len(trades),
            duration_ms=duration_ms,
        )

        research_metrics = metrics_to_dict(metrics)
        stats = {
            "engine": "research",
            "setup": setup,
            "caveats": caveats,
            "trades_count": len(trades),
            "ui_metrics": ui_metrics,
            "research_metrics": research_metrics,
            "seed": ENGINE_SEED,
            "eval_start": eval_start,
            "symbols": symbols,
            "total_signals": total_signals,
            "dropped": dropped,
            "cache_stats": cache_stats,
        }
        self._store(
            config.run_id,
            {
                "record": record,
                # metrics_json keeps the domain Metrics contract consumed by
                # the report endpoint; the full research payload lives in
                # stats_json under research_metrics.
                "metrics_json": record.metrics.model_dump_json(),
                "stats_json": json.dumps(stats, default=str),
                "trades": trades,
                "equity": equity,
                "cost_bps_per_side": portfolio_rules.cost_bps_per_side,
            },
        )

        self._log.info(
            "research_backtest_completed",
            run_id=config.run_id,
            setup=setup,
            trades=len(trades),
            duration_ms=round(duration_ms, 2),
        )
        return ResearchRunResult(
            record=record,
            metrics=ui_metrics,
            trades=trades,
            equity=equity,
            setup=setup,
            caveats=caveats,
        )

    @staticmethod
    def _config_hash(
        config: BacktestRunConfig,
        setup: str,
        signal_params: dict[str, Any],
    ) -> str:
        """Stable hash of the inputs that determine a run (not the run_id)."""
        payload = {
            "symbols": config.symbols,
            "start": config.start.isoformat(),
            "end": config.end.isoformat(),
            "initial_cash": config.initial_cash,
            "fees_bps": config.fees_bps,
            "slippage_bps": config.slippage_bps,
            "timeframe": config.timeframe,
            "setup": setup,
            "signal_params": signal_params,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def persist(run_id: str, payload: dict[str, Any]) -> None:
        """Write the run to the existing backtest result/trade/equity tables."""
        record: BacktestRunRecord = payload["record"]
        cost = float(payload["cost_bps_per_side"]) / 10_000.0

        def as_utc(value: Any) -> datetime:
            ts = pd.Timestamp(value)
            return ts.replace(tzinfo=UTC).to_pydatetime() if ts.tzinfo is None else ts.to_pydatetime()

        with get_db() as con:
            con.execute(
                """
                INSERT INTO backtest_results (
                    run_id, config_hash, symbol, timeframe, start_date, end_date,
                    initial_cash, position_sizing, metrics_json, stats_json, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    record.run_id,
                    record.config_hash,
                    record.symbol,
                    record.timeframe,
                    as_utc(record.start_date),
                    as_utc(record.end_date),
                    record.initial_cash,
                    record.position_sizing,
                    payload["metrics_json"],
                    payload["stats_json"],
                    record.duration_ms,
                ],
            )

            for index, trade in enumerate(payload["trades"]):
                fees = trade.shares * (trade.entry_price + trade.exit_price) * cost
                con.execute(
                    """
                    INSERT INTO backtest_trades (
                        run_id, trade_index, symbol, entry_time, exit_time,
                        entry_price, exit_price, size, direction, pnl, fees,
                        hold_duration_bars, exit_reason, signal_metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        run_id,
                        index,
                        trade.symbol,
                        as_utc(trade.entry_date),
                        as_utc(trade.exit_date),
                        trade.entry_price,
                        trade.exit_price,
                        float(trade.shares),
                        "Long",
                        trade.pnl_usd,
                        fees,
                        trade.bars_held,
                        trade.exit_reason,
                        json.dumps(
                            {
                                "signal_date": str(trade.signal_date),
                                "r_net": trade.r_net,
                                "r_gross": trade.r_gross,
                                "censored": trade.censored,
                            }
                        ),
                    ],
                )

            equity: pd.Series = payload["equity"]
            running_max = equity.cummax()
            for timestamp, value in equity.items():
                drawdown = (float(value) / float(running_max[timestamp]) - 1.0) * 100.0
                con.execute(
                    """
                    INSERT INTO backtest_equity_curves (
                        run_id, timestamp, equity, drawdown
                    ) VALUES (?, ?, ?, ?)
                    """,
                    [run_id, as_utc(timestamp), float(value), drawdown],
                )
