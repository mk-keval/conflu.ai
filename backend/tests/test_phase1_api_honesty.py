"""Phase 1: disabled/unverified analysis endpoints and workflow sizing API."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from backend.app.api.exceptions import DisabledEndpointError, ValidationError
from backend.app.api.routers.backtest import (
    compare_backtests,
    detect_regimes,
    monte_carlo_backtest,
    optimize_backtest,
    optimize_backtest_v2,
)
from backend.app.api.routers.filter_sweep import (
    run_custom_sweep,
    run_preset_sweep_endpoint,
)
from backend.app.api.routers.risk import post_position_size
from backend.app.api.routers.tv_screener import (
    ExternalBacktestRequest,
    deep_analyze,
    run_external_backtest,
)
from backend.app.api.schemas import RiskPositionSizeRequest
from backend.app.infrastructure.screener.tv_models import DeepAnalysisRequest


def _call(handler: Any, *args: Any, **kwargs: Any) -> Any:
    return asyncio.run(handler(*args, **kwargs))


@pytest.mark.parametrize(
    "handler,args",
    [
        (optimize_backtest, (None, None)),
        (monte_carlo_backtest, (None, None)),
        (optimize_backtest_v2, (None, None)),
        (detect_regimes, (None,)),
        (compare_backtests, (None,)),
    ],
    ids=["walk-forward", "monte-carlo", "optimizer-v2", "regimes", "comparison"],
)
def test_backtest_analysis_endpoints_disabled(handler: Any, args: tuple[Any, ...]) -> None:
    with pytest.raises(DisabledEndpointError) as exc:
        _call(handler, *args)
    assert exc.value.status_code == 410
    assert exc.value.code == "DISABLED_UNVERIFIED"
    assert "D-89" in exc.value.message


def test_filter_sweep_run_endpoints_disabled() -> None:
    for handler, args in ((run_custom_sweep, (None, None)), (run_preset_sweep_endpoint, ("preset", None))):
        with pytest.raises(DisabledEndpointError) as exc:
            _call(handler, *args)
        assert exc.value.status_code == 410
        assert exc.value.code == "DISABLED_UNVERIFIED"


def test_tv_screener_old_engine_endpoints_disabled() -> None:
    external_req = ExternalBacktestRequest(
        template="52week-breakout",
        symbols=["AAPL"],
        start="2026-01-01",
        end="2026-06-01",
    )
    for handler, args in (
        (run_external_backtest, (external_req,)),
        (deep_analyze, (DeepAnalysisRequest(symbol="AAPL", include_backtest=True),)),
    ):
        with pytest.raises(DisabledEndpointError) as exc:
            _call(handler, *args)
        assert exc.value.status_code == 410
        assert exc.value.code == "DISABLED_UNVERIFIED"
        assert "D-89" in exc.value.message


def test_tv_screener_analyze_without_backtest_allowed() -> None:
    class _StubEngine:
        async def deep_analyze(
            self,
            symbol: str,
            timeframe: str,
            *,
            tv_data: Any = None,
            include_backtest: bool = True,
            include_risk: bool = True,
        ) -> dict[str, Any]:
            assert include_backtest is False
            return {
                "symbol": symbol,
                "timeframe": timeframe,
                "confluence_score": 10,
                "entry": 100.0,
                "stop_loss": 95.0,
                "targets": [110.0],
                "backtest": None,
                "risk": None,
                "has_ohlcv": True,
            }

    response = _call(
        deep_analyze,
        DeepAnalysisRequest(symbol="AAPL"),
        engine=_StubEngine(),
    )
    assert response["symbol"] == "AAPL"
    assert response["backtest"] is None


def test_position_size_uses_workflow_sizer_pass() -> None:
    response = _call(
        post_position_size,
        RiskPositionSizeRequest(
            entry=100.0,
            stop=95.0,
            gate_verdict="PASS",
            account_value=100_000.0,
        ),
    )
    data = response.data
    assert data["sizer"] == "workflow_stop_distance"
    assert data["size_pct"] == 20.0
    assert data["stop_distance_pct"] == pytest.approx(5.0)
    assert data["risk_budget_pct"] == 1.0
    assert data["cap_pct"] == 25.0
    assert data["position_value"] == 20_000.0
    assert data["risk_dollars"] == 1_000.0


def test_position_size_conditional_halves_and_cap_applies() -> None:
    conditional = _call(
        post_position_size,
        RiskPositionSizeRequest(entry=100.0, stop=99.0, gate_verdict="CONDITIONAL"),
    )
    # workflow sizer applies the cap first (1 / 1% = 100 -> cap 25), then halves.
    assert conditional.data["size_pct"] == 12.5

    capped = _call(
        post_position_size,
        RiskPositionSizeRequest(entry=100.0, stop=99.5, gate_verdict=None),
    )
    assert capped.data["size_pct"] == 25.0  # 1/0.5*100 = 200, capped at 25


def test_position_size_rejects_degenerate_geometry() -> None:
    with pytest.raises(ValidationError) as exc:
        _call(post_position_size, RiskPositionSizeRequest(entry=100.0, stop=100.0))
    assert exc.value.status_code == 422
    assert "below entry" in exc.value.message
