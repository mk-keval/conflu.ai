"""Regressions for the four high-priority live rejection/fill findings.

1. Non-actionable verdicts are analysis outcomes, not sizing failures.
2. A hard long-geometry invariant rejects malformed plans before gate/sizing.
3. An actual T+1 fill is revalidated against the planned entry before booking.
4. A verdict with no gate always gets one (macro applied first when available).
"""

from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace

import pytest

from backend.app.api import dependencies as deps
from backend.app.api.routers import workflow as wf
from backend.app.domain.ticker_analysis.models import (
    AnalysisVerdict,
    GateResult,
    GateStepResult,
)
from backend.app.domain.ticker_analysis import macro_overlay
from backend.app.domain.ticker_analysis.orchestrator import _attach_fallback_gate
from backend.app.domain.workflow import gate as gate_mod
from backend.app.domain.workflow import pending


def _row_verdict(**over: object) -> dict:
    base: dict[str, object] = {
        "action": "BUY",
        "conviction": 8,
        "entry_zone_low": 100.0,
        "entry_zone_high": 102.0,
        "stop_loss": 95.0,
        "targets": [110.0, 115.0],
        "risk_reward": 2.0,
        "trade_plan": {"max_hold_days": 20},
    }
    base.update(over)
    return {"verdict": base}


def _gate_steps() -> list:
    return [
        SimpleNamespace(
            name=name, passed=True, conditional=False, note="ok",
        )
        for name in (
            "Liquidity", "Structure", "Positioning", "Catalyst",
            "Risk/Reward", "Portfolio Fit", "Conviction",
        )
    ]


def _wire_gate_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    steps = _gate_steps()
    monkeypatch.setattr(wf, "_attached_gate", lambda _v: SimpleNamespace(overall="PASS", steps=steps))
    monkeypatch.setattr(wf, "_reevaluate_portfolio_fit", lambda *a, **k: (steps, "PASS"))
    monkeypatch.setattr(wf.journal_mod, "available_capital", lambda: 100_000.0)


# ── Fix 1: non-actionable verdicts never reach sizing/rejections ──


@pytest.mark.parametrize("action", ["HOLD", "WATCH", "REDUCE", "AVOID", "SKIP", "SELL"])
def test_non_actionable_verdict_never_reaches_sizing(action: str) -> None:
    # Deliberately malformed levels: if the guard were after sizing, this would
    # be logged as "Entry must be finite and positive, got 0".
    verdict = _row_verdict(
        action=action, entry_zone_low=0, entry_zone_high=0, stop_loss=0, targets=[]
    )
    row, rejection = asyncio.run(wf._build_row("AAA", {}, verdict, "neutral"))
    assert row is None
    assert rejection is None


def test_enforce_skips_non_actionable_before_build_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Brief:
        def model_dump(self, mode: str = "json") -> dict:
            return {"screen_sections": [
                {"screen_name": "S", "tickers": [{"symbol": "AAA", "conviction": 9}]},
            ]}

    class _Service:
        async def generate_morning_brief(self) -> _Brief:
            return _Brief()

    class _Engine:
        async def analyze_async(self, _req: object) -> SimpleNamespace:
            return SimpleNamespace(
                model_dump=lambda mode="json": {"verdict": {"action": "HOLD"}}
            )

    async def _get_engine() -> _Engine:
        return _Engine()

    called: list[str] = []

    async def _spy_build_row(sym: str, *args: object, **kwargs: object):
        called.append(sym)
        return None, None

    monkeypatch.setattr(wf, "_get_morning_brief_service", lambda: _Service())
    monkeypatch.setattr(deps, "get_ticker_analysis_engine", _get_engine)
    monkeypatch.setattr(wf, "_build_row", _spy_build_row)
    monkeypatch.setattr(wf.pending_service, "process_pending_orders", lambda **k: [])
    monkeypatch.setattr(wf.journal_mod, "list_pending_orders", lambda *a, **k: [])

    response = asyncio.run(
        wf._execute_enforce(wf.EnforceRequest(only="AAA"), log_run=False)
    )
    assert called == []
    assert response.accepted == []
    assert response.rejected == []
    assert "non-actionable verdict(s) skipped" in response.message


# ── Fix 2: hard long-geometry invariant ──


@pytest.mark.parametrize(
    ("over", "fragment"),
    [
        ({"stop_loss": 105.0}, "must be below entry"),
        ({"targets": [99.0]}, "must be above entry"),
        ({"stop_loss": math.nan}, "stop must be finite"),
        ({"targets": [math.nan]}, "target must be finite"),
        ({"entry_zone_low": 0}, "entry_zone_low must be finite"),
        # Macro anchors to entry_basis; a stop above the zone low must still
        # fail even though it is below the (higher) basis.
        ({"entry_basis": 101.0, "stop_loss": 100.5}, "must be below entry"),
    ],
)
def test_hard_long_geometry_invariant_rejects(
    over: dict, fragment: str
) -> None:
    row, rejection = asyncio.run(
        wf._build_row("AAA", {}, _row_verdict(**over), "neutral")
    )
    assert row is None
    assert rejection is not None
    assert rejection["failed_step"] == "plan"
    assert fragment in rejection["reason"]


def test_hard_geometry_accepts_post_macro_anchored_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _wire_gate_stubs(monkeypatch)
    verdict = _row_verdict(
        entry_basis=101.0, stop_loss=93.8, targets=[112.0], risk_reward=None
    )
    row, rejection = asyncio.run(
        wf._build_row("AAA", {}, verdict, "neutral")
    )
    assert rejection is None
    assert row is not None
    assert float(row["stop_loss"]) < float(row["entry_price"])


# ── Fix 3: actual fill is revalidated against the planned entry ──


def _order(**over: object) -> dict:
    base: dict[str, object] = {
        "symbol": "AAA",
        "signal_date": "2026-10-20",
        "order_type": "limit",
        "limit_price": 100.0,
        "entry_low": 100.0,
        "entry_high": 102.0,
        "stop_loss": 95.0,
        "target_1": 110.0,
        "target_2": 115.0,
        "position_size_pct": 20.0,
        "account_value": 100_000.0,
        "setup_family": "breakout",
        "notes": "",
    }
    base.update(over)
    return base


def _bar(open_: float, high: float, low: float, close: float) -> dict:
    return {
        "date": "2026-10-21", "open": open_, "high": high,
        "low": low, "close": close,
    }


def test_moo_stale_zone_fill_at_or_above_t1_is_cancelled() -> None:
    # The CERT-style stale zone: T+1 open is inside a wide old zone but already
    # above T1. Booking it would manufacture a loss at inception.
    order = _order(
        order_type="moo", limit_price=None,
        entry_low=8.45, entry_high=9.80, stop_loss=8.00, target_1=9.00,
    )
    decision = pending.evaluate_order(order, [_bar(9.67, 9.90, 9.50, 9.60)])
    assert decision.status == pending.CANCELLED
    assert "fill revalidation failed" in decision.reason
    assert "stale entry zone" in decision.reason


def test_limit_fill_above_t1_is_cancelled() -> None:
    order = _order(limit_price=10.0, entry_low=10.0, target_1=9.0, stop_loss=8.0)
    decision = pending.evaluate_order(order, [_bar(9.5, 9.8, 9.4, 9.6)])
    assert decision.status == pending.CANCELLED
    assert "stale entry zone" in decision.reason


def test_revalidate_fill_reports_gap_and_degraded_rr() -> None:
    decision = pending.FillDecision(
        pending.FILLED, fill_date="2026-10-21", fill_price=105.0
    )
    audit = pending.revalidate_fill(_order(), decision)
    assert audit["planned_entry"] == 100.0
    assert audit["fill_gap_pct"] == 5.0
    # (110-105)/(105-95) = 0.5R instead of the planned 2.0R.
    assert audit["actual_target_1_r"] == 0.5


def test_filled_row_note_records_planned_and_actual_t1_r() -> None:
    decision = pending.FillDecision(
        pending.FILLED, fill_date="2026-10-21", fill_price=105.0,
        bar=_bar(105.0, 106.0, 104.0, 105.5),
    )
    row = pending.build_filled_row(_order(), decision)
    assert "Entry revalidated: planned 100.00 -> fill 105.00 (+5.00%)" in row["notes"]
    assert "actual T1 R=0.5, plan T1 R=2.0" in row["notes"]


# ── Fix 4: no-gate fallback ──


def _analysis_verdict(**over: object) -> AnalysisVerdict:
    base: dict[str, object] = {
        "action": "BUY",
        "conviction": 8,
        "entry_zone_low": 100.0,
        "entry_zone_high": 102.0,
        "stop_loss": 95.0,
        "targets": [110.0],
        "risk_reward": 3.0,
        "position_size_pct": 10.0,
    }
    base.update(over)
    return AnalysisVerdict(**base)


def _fallback_kwargs(**over: object) -> dict:
    base: dict[str, object] = {
        "symbol": "AAA",
        "macro_regime_dict": None,
        "tv_data": None,
        "tech_daily": None,
        "tech_weekly": None,
        "price": 100.0,
        "sent": None,
        "options_flow": None,
        "setup_family": None,
    }
    base.update(over)
    return base


def test_no_gate_fallback_attaches_gate_without_macro() -> None:
    verdict = _analysis_verdict()
    assert verdict.gate is None
    out = _attach_fallback_gate(verdict, **_fallback_kwargs())
    assert out.gate is not None


def test_no_gate_fallback_applies_macro_before_gate() -> None:
    verdict = _analysis_verdict(entry_basis=101.0)
    regime = {
        "vix": 30.0, "composite_score": 50.0, "risk_appetite_score": 50.0,
        "sector_breadth_pct": 50.0, "safe_haven_score": 50.0,
    }
    out = _attach_fallback_gate(
        verdict, **_fallback_kwargs(macro_regime_dict=regime)
    )
    assert out.gate is not None
    assert out.stop_loss == pytest.approx(93.8)
    assert "Macro:" in out.thesis


def test_no_gate_fallback_preserves_an_existing_gate() -> None:
    gate = GateResult(
        overall="PASS", steps=[GateStepResult(name="Liquidity", passed=True)]
    )
    verdict = _analysis_verdict(gate=gate)
    out = _attach_fallback_gate(
        verdict, **_fallback_kwargs(macro_regime_dict={"vix": 30.0})
    )
    assert out.gate is gate
    assert out.stop_loss == 95.0


def test_action_score_includes_strong_buy() -> None:
    assert macro_overlay.action_to_score("STRONG BUY") == 1.0
    assert macro_overlay.action_to_score("strong buy") == 1.0
    assert macro_overlay.action_to_score("unknown") == 0.0


def test_market_regime_adjustment_uses_central_action_score(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def _fake_adjustment(**kwargs: object) -> macro_overlay.MacroAdjustment:
        captured.update(kwargs)
        return macro_overlay.MacroAdjustment()

    async def _fake_regime() -> object:
        return SimpleNamespace(
            vix=SimpleNamespace(value=20.0),
            composite_score=50.0,
            risk_appetite=SimpleNamespace(score=50.0),
            sector_breadth=SimpleNamespace(value=50.0),
            safe_haven=SimpleNamespace(score=50.0),
        )

    monkeypatch.setattr(macro_overlay, "get_macro_adjustment", _fake_adjustment)
    monkeypatch.setattr(
        "backend.app.infrastructure.market.regime.get_market_regime_async",
        _fake_regime,
    )

    macro_overlay.get_market_regime_adjustment(_analysis_verdict(action="STRONG BUY"))
    assert captured["weighted_score"] == 1.0


def test_macro_geometry_invariant_downgrades_inverted_strong_buy() -> None:
    verdict = _analysis_verdict(
        action="STRONG BUY",
        entry_basis=101.0,
        entry_zone_low=100.0,
        entry_zone_high=102.0,
        stop_loss=100.5,
        targets=[110.0],
        risk_reward=3.0,
    )
    out = macro_overlay.apply_macro_adjustment(verdict, macro_overlay.MacroAdjustment())
    assert out.action == "WATCH"
    assert out.entry_zone_low is None
    assert out.stop_loss is None
    assert out.targets == []
    assert out.plan_rejection == "geometry_inverted"
    assert "Long plan invariant failed" in out.thesis


def test_macro_geometry_invariant_rejects_target_at_entry() -> None:
    verdict = _analysis_verdict(
        action="BUY",
        entry_basis=101.0,
        entry_zone_low=100.0,
        entry_zone_high=102.0,
        stop_loss=95.0,
        targets=[100.5],
    )
    out = macro_overlay.apply_macro_adjustment(verdict, macro_overlay.MacroAdjustment())
    assert out.action == "WATCH"
    assert "target 100.5000 must be above entry 101.0000" in out.thesis


@pytest.mark.parametrize(
    ("symbol", "action"),
    [("NWE", "BUY"), ("HAS", "WATCH"), ("HAS", "ACCUMULATE")],
)
def test_historical_no_gate_patterns_attach_gate(symbol: str, action: str) -> None:
    verdict = _analysis_verdict(
        action=action,
        entry_zone_low=None,
        entry_zone_high=None,
        stop_loss=None,
        targets=[],
        risk_reward=None,
        position_size_pct=0,
    )
    out = _attach_fallback_gate(verdict, **_fallback_kwargs(symbol=symbol))
    assert out.gate is not None


def test_no_gate_fallback_attaches_gate_when_gate_build_fails() -> None:
    verdict = _analysis_verdict()
    out = _attach_fallback_gate(verdict, **_fallback_kwargs(tv_data=object()))
    assert out.gate is not None
    assert out.gate.overall == "CONDITIONAL"
    assert "manual verification required" in out.gate.steps[0].note
    assert out.gate.data_gaps == ["gate_evaluation_failed"]


def test_stop_ceiling_rejection_shows_actual_precision() -> None:
    step = gate_mod.evaluate_stop_distance(100.0, 89.9843, 10.0)
    assert step.passed is False
    assert "Stop distance 10.02%" in step.note
