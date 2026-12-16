"""Phase 2: the backtest API runs the trusted research engine."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pytest

from backend.app.api.exceptions import ValidationError
from backend.app.api.routers import backtest as backtest_router
from backend.app.api.schemas import BacktestRequest, ReportRequest
from backend.app.core.database import (
    BACKTEST_EQUITY_CURVES_DDL,
    BACKTEST_RESULTS_DDL,
    BACKTEST_TRADES_DDL,
)
from backend.app.infrastructure.backtest.models import BacktestRunConfig, BacktestRunRecord
from backend.app.domain.models import Metrics
from backend.app.infrastructure.backtest.research_adapter import (
    MIN_BARS_PER_SYMBOL,
    ResearchBacktestAdapter,
)

N_BARS = 300


def _panel() -> dict[str, pd.DataFrame]:
    """Deterministic daily panel with enough history for indicator warm-up."""
    rng = np.random.default_rng(7)
    index = pd.bdate_range("2024-01-01", periods=N_BARS)
    panel: dict[str, pd.DataFrame] = {}
    for symbol, base in (("AAPL", 150.0), ("MSFT", 400.0), ("SPY", 500.0), ("^VIX", 16.0)):
        close = base * np.cumprod(1.0 + rng.normal(0.0004, 0.014, N_BARS))
        spread = close * 0.01
        volume = 5_000_000.0 * (1.0 + 0.6 * np.abs(rng.normal(0.0, 1.0, N_BARS)))
        panel[symbol] = pd.DataFrame(
            {
                "open": close - spread * 0.5,
                "high": close + spread,
                "low": close - spread,
                "close": close,
                "volume": volume,
            },
            index=index,
        )
    return panel


PANEL = _panel()
START = PANEL["AAPL"].index[0].to_pydatetime().replace(tzinfo=UTC)
END = PANEL["AAPL"].index[-1].to_pydatetime().replace(tzinfo=UTC)


def _loader(symbols: list[str], start: str, end: str, cache_dir: str) -> tuple:
    return (
        {s: df.copy() for s, df in PANEL.items() if s in symbols},
        [],
        {"hits": 0, "misses": 0, "downloaded": 0, "failed": 0},
    )


def _config(**overrides: Any) -> BacktestRunConfig:
    values: dict[str, Any] = {
        "run_id": "run-research-1",
        "symbols": ["AAPL", "MSFT"],
        "start": START,
        "end": END,
        "initial_cash": 100_000.0,
        "fees_bps": 10.0,
        "slippage_bps": 5.0,
        "position_sizing": "fixed",
    }
    values.update(overrides)
    return BacktestRunConfig(**values)


def _adapter(store: Any = None) -> ResearchBacktestAdapter:
    return ResearchBacktestAdapter(
        data_loader=_loader,
        universe_loader=lambda path: ["AAPL"],
        store=store or (lambda run_id, payload: None),
    )


def test_adapter_uses_research_engine_contract() -> None:
    captured: dict[str, Any] = {}
    adapter = _adapter(store=lambda run_id, payload: captured.update(payload))

    result = asyncio.run(adapter.run(_config(), {"setup": "statistical_mean_reversion"}))

    assert result.engine == "research"
    assert result.setup == "statistical_mean_reversion"
    assert result.record.run_id == "run-research-1"
    assert result.record.position_sizing == "fixed"
    assert result.record.trades_count == len(result.trades)
    assert len(result.equity) == N_BARS
    assert result.metrics["sqn"] is None and result.metrics["ulcer_index"] is None
    stats = json.loads(captured["stats_json"])
    assert result.metrics["win_rate"] == pytest.approx(
        stats["research_metrics"]["win_rate"] * 100.0
    )
    assert stats["engine"] == "research"
    assert stats["seed"] == 42
    assert stats["trades_count"] == len(result.trades)
    assert stats["ui_metrics"]["sqn"] is None
    assert "D-89" in " ".join(stats["caveats"])
    domain_metrics = json.loads(captured["metrics_json"])
    assert domain_metrics["win_rate"] == pytest.approx(
        stats["research_metrics"]["win_rate"]
    )
    assert domain_metrics["max_dd"] == pytest.approx(
        stats["research_metrics"]["max_drawdown_pct"] / 100.0
    )
    assert domain_metrics["sqn"] is None
    assert domain_metrics["ulcer"] is None


def test_adapter_rejects_unsupported_setup_and_non_fixed_sizing() -> None:
    adapter = _adapter()
    with pytest.raises(ValueError, match="Unsupported setup"):
        asyncio.run(adapter.run(_config(), {"setup": "not_a_setup"}))
    with pytest.raises(ValueError, match="position_sizing"):
        asyncio.run(
            adapter.run(
                _config(run_id="run-atr", position_sizing="atr"),
                {"setup": "statistical_mean_reversion"},
            )
        )


def test_adapter_rejects_short_windows() -> None:
    short_panel = {s: df.iloc[:50].copy() for s, df in PANEL.items()}

    def short_loader(symbols: list[str], start: str, end: str, cache_dir: str) -> tuple:
        return (
            {s: df.copy() for s, df in short_panel.items() if s in symbols},
            [],
            {"hits": 0, "misses": 0, "downloaded": 0, "failed": 0},
        )

    adapter = ResearchBacktestAdapter(data_loader=short_loader, store=lambda *_: None)
    short = _config(
        run_id="run-short",
        start=short_panel["AAPL"].index[0].to_pydatetime().replace(tzinfo=UTC),
        end=short_panel["AAPL"].index[-1].to_pydatetime().replace(tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="220 daily bars"):
        asyncio.run(adapter.run(short, {}))


def test_adapter_persists_result_trades_and_equity() -> None:
    con = duckdb.connect(":memory:")
    for ddl in (BACKTEST_RESULTS_DDL, BACKTEST_TRADES_DDL, BACKTEST_EQUITY_CURVES_DDL):
        con.execute(ddl)

    @contextmanager
    def fake_db(*_args: Any, **_kwargs: Any):
        yield con

    import backend.app.infrastructure.backtest.research_adapter as adapter_module

    original = adapter_module.get_db
    adapter_module.get_db = fake_db
    try:
        adapter = ResearchBacktestAdapter(data_loader=_loader)
        result = adapter._run_sync(
            _config(run_id="run-persist"), {"setup": "statistical_mean_reversion"}
        )
    finally:
        adapter_module.get_db = original

    assert con.sql(
        "SELECT COUNT(*) FROM backtest_results WHERE run_id = 'run-persist'"
    ).fetchone()[0] == 1
    assert con.sql(
        "SELECT COUNT(*) FROM backtest_trades WHERE run_id = 'run-persist'"
    ).fetchone()[0] == result.record.trades_count
    assert con.sql(
        "SELECT COUNT(*) FROM backtest_equity_curves WHERE run_id = 'run-persist'"
    ).fetchone()[0] == N_BARS
    stats = con.sql(
        "SELECT stats_json FROM backtest_results WHERE run_id = 'run-persist'"
    ).fetchone()[0]
    assert json.loads(stats)["setup"] == "statistical_mean_reversion"
    con.close()


class _FakeOutcome:
    def __init__(self) -> None:
        self.record = BacktestRunRecord(
            run_id="run-api",
            config_hash="hash",
            symbol="AAPL,MSFT",
            timeframe="1D",
            start_date=START,
            end_date=END,
            initial_cash=100_000.0,
            position_sizing="fixed",
            trades_count=3,
            duration_ms=12.0,
        )
        self.metrics = {"win_rate": 55.0, "sqn": None}
        self.setup = "breakout_52week"
        self.caveats = ["caveat"]
        self.engine = "research"


class _FakeAdapter:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def run(self, config: BacktestRunConfig, signal_params: dict[str, Any]) -> Any:
        if self.fail:
            raise ValueError("bad setup")
        return _FakeOutcome()


def test_route_returns_research_contract() -> None:
    request = BacktestRequest(
        symbols=["AAPL"],
        start=START,
        end=END,
        signal_params={"setup": "breakout_52week"},
    )
    response = asyncio.run(backtest_router.run_backtest(request, _FakeAdapter()))
    data = response.data
    assert data.engine == "research"
    assert data.setup == "breakout_52week"
    assert data.caveats == ["caveat"]
    assert data.metrics["win_rate"] == 55.0
    assert data.trades_count == 3


def test_route_converts_value_error_to_validation_error() -> None:
    request = BacktestRequest(symbols=["AAPL"], start=START, end=END)
    with pytest.raises(ValidationError) as exc:
        asyncio.run(backtest_router.run_backtest(request, _FakeAdapter(fail=True)))
    assert exc.value.status_code == 422
    assert "bad setup" in exc.value.message


def test_get_result_shapes_stored_row(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = {
        "engine": "research",
        "setup": "low_vol_setup",
        "caveats": ["c1"],
        "trades_count": 7,
        "ui_metrics": {"win_rate": 42.0, "sqn": None},
    }
    row = {
        "run_id": "run-get",
        "symbol": "AAPL",
        "timeframe": "1D",
        "start_date": START,
        "end_date": END,
        "duration_ms": 5.0,
        "metrics_json": "{}",
        "stats_json": json.dumps(stats),
    }

    class _FakeResult:
        columns = list(row.keys())

        def fetchone(self) -> dict[str, Any]:
            return row

        def fetchall(self) -> list[dict[str, Any]]:
            return [row]

    class _FakeCon:
        def sql(self, *_args: Any, **_kwargs: Any) -> _FakeResult:
            return _FakeResult()

    @contextmanager
    def fake_db(*_args: Any, **_kwargs: Any):
        yield _FakeCon()

    monkeypatch.setattr(backtest_router, "get_db", fake_db)
    response = asyncio.run(backtest_router.get_backtest("run-get"))
    data = response.data
    assert data["engine"] == "research"
    assert data["setup"] == "low_vol_setup"
    assert data["trades_count"] == 7
    assert data["metrics"]["win_rate"] == 42.0
    assert data["caveats"] == ["c1"]


class _FakeRelation:
    """Mimic DuckDB's tuple rows plus the relation's column names."""

    def __init__(self, columns: list[str], rows: list[tuple[Any, ...]]) -> None:
        self.columns = columns
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


RESULT_COLUMNS = [
    "run_id",
    "config_hash",
    "symbol",
    "timeframe",
    "start_date",
    "end_date",
    "initial_cash",
    "position_sizing",
    "metrics_json",
    "stats_json",
    "created_at",
    "duration_ms",
]
TRADE_COLUMNS = [
    "run_id",
    "trade_index",
    "symbol",
    "entry_time",
    "exit_time",
    "entry_price",
    "exit_price",
    "size",
    "direction",
    "pnl",
    "fees",
    "mae",
    "mfe",
    "hold_duration_bars",
    "exit_reason",
    "signal_metadata_json",
]
EQUITY_COLUMNS = ["timestamp", "equity", "drawdown"]


def test_get_result_shapes_tuple_row(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = {
        "engine": "research",
        "setup": "low_vol_setup",
        "caveats": ["c1"],
        "trades_count": 7,
        "ui_metrics": {"win_rate": 42.0, "sqn": None},
    }
    row = (
        "run-tuple",
        "hash",
        "AAPL",
        "1D",
        START,
        END,
        100_000.0,
        "fixed",
        "{}",
        json.dumps(stats),
        None,
        5.0,
    )

    class _FakeCon:
        def sql(self, *_args: Any, **_kwargs: Any) -> _FakeRelation:
            return _FakeRelation(RESULT_COLUMNS, [row])

    @contextmanager
    def fake_db(*_args: Any, **_kwargs: Any):
        yield _FakeCon()

    monkeypatch.setattr(backtest_router, "get_db", fake_db)
    response = asyncio.run(backtest_router.get_backtest("run-tuple"))
    assert response.data["engine"] == "research"
    assert response.data["setup"] == "low_vol_setup"
    assert response.data["trades_count"] == 7
    assert response.data["metrics"]["win_rate"] == 42.0
    assert response.data["caveats"] == ["c1"]


def test_trades_and_equity_shape_tuple_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    trade_row = (
        "run-tuple",
        0,
        "AAPL",
        START,
        END,
        100.0,
        110.0,
        10.0,
        "Long",
        100.0,
        1.5,
        None,
        None,
        10,
        "target",
        None,
    )
    equity_rows = [
        (START, 100_000.0, 0.0),
        (END, 100_100.0, -0.5),
    ]

    class _FakeCon:
        def sql(self, query: str, *_args: Any, **_kwargs: Any) -> _FakeRelation:
            if "backtest_trades" in query:
                return _FakeRelation(TRADE_COLUMNS, [trade_row])
            if "backtest_equity_curves" in query:
                return _FakeRelation(EQUITY_COLUMNS, equity_rows)
            raise AssertionError(f"unexpected query: {query}")

    @contextmanager
    def fake_db(*_args: Any, **_kwargs: Any):
        yield _FakeCon()

    monkeypatch.setattr(backtest_router, "get_db", fake_db)
    trades = asyncio.run(backtest_router.get_backtest_trades("run-tuple")).data
    equity = asyncio.run(backtest_router.get_backtest_equity("run-tuple")).data
    assert trades[0]["symbol"] == "AAPL"
    assert trades[0]["exit_reason"] == "target"
    assert equity[0]["equity"] == 100_000.0
    assert equity[1]["drawdown"] == -0.5


def test_generate_report_uses_domain_metrics_from_tuple_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics = Metrics(
        sharpe=1.2,
        sortino=1.4,
        calmar=0.9,
        max_dd=0.12,
        win_rate=0.55,
        expectancy=12.5,
        profit_factor=1.8,
        sqn=None,
        ulcer=None,
        cagr=0.07,
    )
    result_row = (
        "run-report",
        "hash",
        "AAPL",
        "1D",
        START,
        END,
        100_000.0,
        "fixed",
        metrics.model_dump_json(),
        json.dumps({"trades_count": 7}),
        None,
        5.0,
    )
    trade_row = (
        "run-report",
        0,
        "AAPL",
        START,
        END,
        100.0,
        110.0,
        10.0,
        "Long",
        100.0,
        1.5,
        None,
        None,
        10,
        "target",
        None,
    )
    equity_row = (END, 100_100.0, -0.5)

    class _FakeCon:
        def sql(self, query: str, *_args: Any, **_kwargs: Any) -> _FakeRelation:
            if "FROM backtest_results" in query:
                return _FakeRelation(RESULT_COLUMNS, [result_row])
            if "backtest_trades" in query:
                return _FakeRelation(TRADE_COLUMNS, [trade_row])
            if "backtest_equity_curves" in query:
                return _FakeRelation(EQUITY_COLUMNS, [equity_row])
            raise AssertionError(f"unexpected query: {query}")

    @contextmanager
    def fake_db(*_args: Any, **_kwargs: Any):
        yield _FakeCon()

    captured: dict[str, Any] = {}

    class _FakeReportGenerator:
        def generate(self, run_record: Any, config: Any, extra: Any) -> list[Any]:
            captured["record"] = run_record
            captured["extra"] = extra
            return []

    monkeypatch.setattr(backtest_router, "get_db", fake_db)
    monkeypatch.setattr(backtest_router, "ReportGenerator", _FakeReportGenerator)
    response = asyncio.run(
        backtest_router.generate_report("run-report", ReportRequest(formats=["json"]))
    )

    assert captured["record"].metrics.win_rate == pytest.approx(0.55)
    assert captured["record"].metrics.max_dd == pytest.approx(0.12)
    assert captured["record"].trades_count == 7
    assert captured["extra"]["equity_curve"][0]["equity"] == 100_100.0
    assert captured["extra"]["trades"][0]["symbol"] == "AAPL"
    assert response.data.report_id == ""


def test_dependency_supplies_research_adapter() -> None:
    from backend.app.api.dependencies import get_backtest_engine

    engine = asyncio.run(get_backtest_engine())
    assert isinstance(engine, ResearchBacktestAdapter)


def test_research_engine_requires_full_indicator_warmup() -> None:
    assert MIN_BARS_PER_SYMBOL >= 200
    assert backtest_router.router.prefix == "/backtest"
