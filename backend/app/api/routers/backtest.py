"""Backtest API router.

- POST /api/v1/backtest             — Run a backtest
- POST /api/v1/backtest/optimize    — Walk-forward optimization
- POST /api/v1/backtest/monte-carlo — Monte Carlo simulation
- GET  /api/v1/backtest/{run_id}    — Retrieve stored backtest result
- GET  /api/v1/backtest/{run_id}/trades  — Retrieve trades for a run
- GET  /api/v1/backtest/{run_id}/equity  — Retrieve equity curve
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter

from backend.app.api.dependencies import BacktestEngineDep
from backend.app.api.exceptions import DisabledEndpointError, NotFoundError, ValidationError
from backend.app.api.schemas import (
    ApiResponse,
    BacktestRequest,
    BacktestResultData,
    CompareRequest,
    MetaInfo,
    OptimizeRequest,
    OptimizeResponse,
    RegimeRequest,
    ReportRequest,
    ReportResponse,
)
from backend.app.core.database import get_db
from backend.app.core.logging import get_logger
from backend.app.infrastructure.backtest.comparison import StrategyComparator
from backend.app.infrastructure.backtest.models import (
    BacktestRunConfig,
    BacktestRunRecord,
    ComparisonConfig,
    OptimizationSearchSpace,
)
from backend.app.infrastructure.backtest.models import ReportConfig as ReportCfgModel
from backend.app.infrastructure.backtest.optimization import BacktestOptimizer
from backend.app.infrastructure.backtest.regimes import RegimeDetector
from backend.app.infrastructure.backtest.reporting import ReportGenerator

router = APIRouter(prefix="/backtest", tags=["backtest"])
log = get_logger("conflu.api.backtest")


def _request_to_config(request: BacktestRequest, run_id: str) -> BacktestRunConfig:
    """Convert API request to BacktestRunConfig."""
    return BacktestRunConfig(
        run_id=run_id,
        symbols=request.symbols,
        start=request.start,
        end=request.end,
        initial_cash=request.initial_cash,
        fees_bps=request.fees_bps,
        slippage_bps=request.slippage_bps,
        position_sizing=request.position_sizing,
        sizing_params=request.sizing_params,
    )


def _row_dict(row: Any, columns: list[str] | None = None) -> dict[str, Any]:
    """Convert a DuckDB row to a dict (dict-like drivers and tuples both work)."""
    if row is None:
        return {}
    if hasattr(row, "keys"):
        return dict(row)
    if columns is None:
        raise ValueError("DuckDB tuple row without column names")
    return dict(zip(columns, row))


def _relation_rows(relation: Any) -> list[dict[str, Any]]:
    """Fetch all rows from a DuckDB relation as dicts keyed by column name."""
    columns = list(relation.columns)
    return [_row_dict(row, columns) for row in relation.fetchall()]


def _stats_from_row(row: dict[str, Any]) -> dict[str, Any]:
    """Parse the research payload stored in stats_json."""
    raw = row.get("stats_json")
    if isinstance(raw, str) and raw:
        return json.loads(raw)
    if isinstance(raw, dict):
        return raw
    return {}


def _row_to_result(row: Any) -> dict[str, Any]:
    """Shape a stored backtest row for the research-engine result contract."""
    row = _row_dict(row)
    stats = _stats_from_row(row)
    return {
        "run_id": row["run_id"],
        "symbol": row["symbol"],
        "timeframe": row["timeframe"],
        "metrics": stats.get("ui_metrics"),
        "trades_count": stats.get("trades_count", 0),
        "duration_ms": row.get("duration_ms") or 0.0,
        "engine": stats.get("engine", "unknown"),
        "setup": stats.get("setup"),
        "caveats": stats.get("caveats", []),
        "start": row.get("start_date"),
        "end": row.get("end_date"),
    }


@router.post(
    "",
    summary="Run a research backtest",
    description="Replay close-of-bar setups from config/screens with ATR exits and "
    "research-engine portfolio rules. Position sizing is fixed (ATR risk based); "
    "signals are selected with signal_params.setup.",
    response_description="Research backtest results with metrics and caveats",
    status_code=200,
)
async def run_backtest(
    request: BacktestRequest,
    engine: BacktestEngineDep,
) -> Any:
    """Run a backtest through the trusted research engine."""
    run_id = str(uuid4())
    config = _request_to_config(request, run_id)

    try:
        outcome = await engine.run(config, request.signal_params)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    # Support a plain BacktestRunRecord from simple test doubles as well as the
    # richer ResearchRunResult returned by the real adapter.
    record = getattr(outcome, "record", outcome)
    ui_metrics = getattr(outcome, "metrics", None)
    setup = getattr(outcome, "setup", None)
    caveats = getattr(outcome, "caveats", [])
    engine_name = getattr(outcome, "engine", "research")

    return ApiResponse(
        data=BacktestResultData(
            run_id=record.run_id,
            symbol=record.symbol,
            timeframe=record.timeframe,
            metrics=ui_metrics if ui_metrics is not None else record.metrics,
            trades_count=record.trades_count,
            duration_ms=record.duration_ms,
            engine=engine_name,
            setup=setup,
            caveats=caveats,
            start=record.start_date,
            end=record.end_date,
        ),
        meta=MetaInfo(
            timestamp=datetime.now(UTC).isoformat(),
            duration_ms=record.duration_ms,
        ),
    )


@router.post(
    "/optimize",
    summary="Run walk-forward optimization (disabled)",
    description="Disabled: walk-forward output was unverified (D-89 audit).",
    status_code=410,
)
async def optimize_backtest(
    request: BacktestRequest,
    engine: BacktestEngineDep,
) -> Any:
    """Disabled: walk-forward optimizer used placeholder/random metrics (D-89 C19)."""
    raise DisabledEndpointError("Walk-forward optimization")


@router.post(
    "/monte-carlo",
    summary="Run Monte Carlo simulation (disabled)",
    description="Disabled: Monte Carlo output was unverified (D-89 audit).",
    status_code=410,
)
async def monte_carlo_backtest(
    request: BacktestRequest,
    engine: BacktestEngineDep,
) -> Any:
    """Disabled: Monte Carlo used synthetic/fixed-seed returns (D-89 C17/C14)."""
    raise DisabledEndpointError("Monte Carlo simulation")


@router.get(
    "/{run_id}",
    summary="Get backtest result",
    description="Retrieve a stored backtest result by run ID.",
    status_code=200,
)
async def get_backtest(run_id: str) -> Any:
    """Retrieve a stored backtest result."""
    with get_db(read_only=True) as con:
        relation = con.sql(
            "SELECT * FROM backtest_results WHERE run_id = ?",
            params=[run_id],
        )
        row = _row_dict(relation.fetchone(), relation.columns)

    if not row:
        raise NotFoundError("BacktestRun", run_id)

    return ApiResponse(
        data=_row_to_result(row),
        meta=MetaInfo(timestamp=datetime.now(UTC).isoformat()),
    )


@router.get(
    "/{run_id}/trades",
    summary="Get backtest trades",
    description="Retrieve the trade ledger for a completed backtest run.",
    status_code=200,
)
async def get_backtest_trades(run_id: str) -> Any:
    """Retrieve trades for a backtest run."""
    with get_db(read_only=True) as con:
        rows = _relation_rows(
            con.sql(
                "SELECT * FROM backtest_trades WHERE run_id = ? ORDER BY entry_time",
                params=[run_id],
            )
        )

    if not rows:
        raise NotFoundError("BacktestRun", run_id)

    return ApiResponse(
        data=rows,
        meta=MetaInfo(timestamp=datetime.now(UTC).isoformat()),
    )


@router.get(
    "/{run_id}/equity",
    summary="Get backtest equity curve",
    description="Retrieve the equity curve for a completed backtest run.",
    status_code=200,
)
async def get_backtest_equity(run_id: str) -> Any:
    """Retrieve equity curve for a backtest run."""
    with get_db(read_only=True) as con:
        rows = _relation_rows(
            con.sql(
                "SELECT timestamp, equity FROM backtest_equity_curves WHERE run_id = ? ORDER BY timestamp",
                params=[run_id],
            )
        )

    if not rows:
        raise NotFoundError("BacktestRun", run_id)

    return ApiResponse(
        data=rows,
        meta=MetaInfo(timestamp=datetime.now(UTC).isoformat()),
    )


# ── Phase 9: Advanced Backtest Endpoints ──


@router.post("/optimize-v2", summary="Run parameter optimization (disabled)", status_code=410)
async def optimize_backtest_v2(request: OptimizeRequest, engine: BacktestEngineDep) -> Any:
    """Disabled: in-sample optimization with no OOS/overfitting guard (D-89 C18)."""
    raise DisabledEndpointError("Parameter optimization")


@router.post("/regimes", summary="Detect market regimes (disabled)", status_code=410)
async def detect_regimes(request: RegimeRequest) -> Any:
    """Disabled: regime detection uses full-sample HMM/quantiles (D-89 C20 look-ahead)."""
    raise DisabledEndpointError("Market regime detection")


@router.post("/{run_id}/report", summary="Generate backtest report", status_code=200)
async def generate_report(run_id: str, request: ReportRequest) -> Any:
    """Generate a report for a backtest run."""
    with get_db(read_only=True) as con:
        relation = con.sql(
            "SELECT * FROM backtest_results WHERE run_id = ?", params=[run_id]
        )
        row = _row_dict(relation.fetchone(), relation.columns)
    if not row:
        raise NotFoundError("BacktestRun", run_id)

    from backend.app.domain.models import Metrics

    metrics_json = row.get("metrics_json") or "{}"
    metrics_data = (
        json.loads(metrics_json) if isinstance(metrics_json, str) else metrics_json
    )
    stats = _stats_from_row(row)

    run_record = BacktestRunRecord(
        run_id=row["run_id"],
        config_hash=row["config_hash"],
        symbol=row["symbol"],
        timeframe=row["timeframe"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        initial_cash=row["initial_cash"],
        position_sizing=row["position_sizing"],
        metrics=Metrics(**{k: v for k, v in metrics_data.items() if k in Metrics.model_fields}),
        duration_ms=row.get("duration_ms") or 0.0,
        trades_count=int(stats.get("trades_count", 0)),
    )

    extra_data: dict[str, Any] = {}
    with get_db(read_only=True) as con:
        equity_rows = _relation_rows(
            con.sql(
                "SELECT timestamp, equity, drawdown FROM backtest_equity_curves WHERE run_id = ? ORDER BY timestamp",
                params=[run_id],
            )
        )
        if equity_rows:
            extra_data["equity_curve"] = [
                {
                    "timestamp": str(r["timestamp"]),
                    "equity": r["equity"],
                    "drawdown": r.get("drawdown") or 0.0,
                }
                for r in equity_rows
            ]
        trade_rows = _relation_rows(
            con.sql(
                "SELECT * FROM backtest_trades WHERE run_id = ? ORDER BY entry_time",
                params=[run_id],
            )
        )
        if trade_rows:
            extra_data["trades"] = trade_rows

    generator = ReportGenerator()
    results = generator.generate(
        run_record,
        ReportCfgModel(
            formats=request.formats,
            template_name=request.template,
            include_equity_curve=request.include_equity_curve,
            include_drawdown=request.include_drawdown,
            include_trade_analysis=request.include_trade_analysis,
            include_regime_analysis=request.include_regime_analysis,
            include_parameter_sensitivity=request.include_parameter_sensitivity,
        ),
        extra_data,
    )

    formats_list = [
        {"format": r.format, "download_url": f"/api/v1/backtest/reports/{r.report_id}.{r.format}"}
        for r in results
        if r.report_path
    ]
    return ApiResponse(
        data=ReportResponse(
            report_id=results[0].report_id if results else "",
            formats=formats_list,
            size_bytes=sum(r.size_bytes for r in results),
            created_at=datetime.now(UTC).isoformat(),
        ),
        meta=MetaInfo(timestamp=datetime.now(UTC).isoformat()),
    )


@router.post("/compare", summary="Compare backtest runs (disabled)", status_code=410)
async def compare_backtests(request: CompareRequest) -> Any:
    """Disabled: comparison significance is an arbitrary two-sided approximation (D-89 C16/C17/C21)."""
    raise DisabledEndpointError("Backtest comparison / significance")
