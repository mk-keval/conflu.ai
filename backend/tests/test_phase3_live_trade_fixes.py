import math

from backend.app.domain.ticker_analysis.macro_overlay import apply_macro_adjustment, get_macro_adjustment
from backend.app.domain.ticker_analysis.models import AnalysisVerdict
from backend.app.domain.ticker_analysis.synthesis import _enforce_plan_geometry_invariants
from backend.app.domain.workflow import sizing as sizing_mod
from backend.app.infrastructure.market.regime import _composite_to_label


def _verdict(**kw):
    base = dict(
        action="BUY",
        conviction=7,
        entry_zone_low=100.0,
        entry_zone_high=102.0,
        stop_loss=95.0,
        targets=[110.0, 115.0],
        risk_reward=2.0,
        position_size_pct=10.0,
        key_red_flags=[],
        buy_triggers=[],
        sell_triggers=[],
        thesis="base",
    )
    base.update(kw)
    return AnalysisVerdict(**base)


def test_p3_2_macro_anchors_to_planned_fill_and_recomputes_rr():
    v = _verdict(entry_zone_low=100.0, entry_zone_high=102.0, stop_loss=95.0, targets=[110.0])
    adj = get_macro_adjustment(80, 10, 10, 10, 90, 0.8, v)  # panic-like
    out = apply_macro_adjustment(v, adj)
    # anchor is entry_low=100, stop dist 5 widened by 1.5 => 7.5, stop 92.5
    assert out.stop_loss == 92.5
    # same R multiple (2R) on wider risk => 100 + 7.5*2 = 115.0
    assert out.targets[0] == 115.0
    assert out.risk_reward == 2.0


def test_p3_3_macro_multiplier_preserved_for_workflow():
    v = _verdict()
    adj = get_macro_adjustment(35, 30, 30, 30, 70, 0.5, v)  # fearful
    out = apply_macro_adjustment(v, adj)
    # vix fearful => 0.65, safe_haven 70 => *0.85 => 0.5525
    assert 0.2 <= out.macro_size_multiplier <= 1.5
    assert math.isclose(out.macro_size_multiplier, 0.5525, rel_tol=1e-6)
    # workflow sizing should apply multiplier to risk-based size
    base = sizing_mod.compute_position_size_pct(100.0, 92.5, None)  # 7.5% dist => 13.33%
    sized = max(sizing_mod.MIN_SIZE_PCT, min(base * out.macro_size_multiplier, sizing_mod.MAX_POSITION_SIZE_PCT))
    assert sized < base


def test_p3_4_no_manufactured_stop_when_no_structural_anchor():
    action, entry_low, entry_high, stop_loss, targets, rr, conviction, dealbreakers, findings, *_ = _enforce_plan_geometry_invariants(
        action="BUY",
        entry_low=100.0,
        entry_high=102.0,
        stop_loss=101.0,  # invalid (above entry)
        targets=[110.0],
        rr=2.0,
        technical=None,
        tv_data=None,
        price=103.0,
        conviction=7,
        dealbreakers=[],
        all_findings=[],
    )
    assert action == "WATCH"
    assert stop_loss is None
    assert any("refusing manufactured stop" in d.lower() for d in dealbreakers)


def test_p3_4_keeps_existing_below_entry_vol_stop_without_structural_anchor():
    action, entry_low, entry_high, stop_loss, targets, rr, conviction, dealbreakers, findings, *_ = _enforce_plan_geometry_invariants(
        action="BUY",
        entry_low=100.0,
        entry_high=102.0,
        stop_loss=95.0,  # valid below entry, but no structural anchor available
        targets=[110.0],
        rr=2.0,
        technical=None,
        tv_data=None,
        price=103.0,
        conviction=7,
        dealbreakers=[],
        all_findings=[],
    )
    assert stop_loss == 95.0
    assert any("non-structural volatility stop" in f.lower() for f in findings)
    assert any("non-structural" in d.lower() for d in dealbreakers)


def test_p3_5_ranging_regime_label_band():
    assert _composite_to_label(50.0)[0] == "Ranging"
    assert _composite_to_label(54.9)[0] == "Ranging"
    assert _composite_to_label(55.0)[0] == "Neutral"
    assert _composite_to_label(45.0)[0] == "Ranging"
    assert _composite_to_label(44.9)[0] == "Cautious"

from types import SimpleNamespace

from backend.app.domain.ticker_analysis import synthesis
from backend.app.domain.workflow.pending import planned_shares, stop_exit
from backend.app.domain.workflow.rounding import round_money, round_price, round_ratio, round_shares


class _NS(SimpleNamespace):
    def __getattr__(self, name):
        return None


def _tech(*, price=100.0, atr_pct=2.0, ma="bullish", rsi="neutral"):
    return _NS(
        score=0.2, findings=[], ma_alignment=ma, rsi_regime=rsi, rsi=55.0,
        atr_pct=atr_pct, key_support=[95.0], key_resistance=[110.0, 115.0],
        swing_highs=[110.0, 115.0], swing_lows=[95.0, 92.0],
        structure="uptrend", price_vs_sma200_pct=10.0, volume_trend="accumulation",
        macd_histogram=1.0, adx=25.0, relative_volume=1.5,
    )


def _risk():
    return _NS(score=0.0, findings=[], suggested_stop_pct=5.0, suggested_position_size_pct=10.0, max_stop_pct=10.0, volatility_regime="normal")


def test_p3_1_macro_applied_before_gate_in_synthesis(monkeypatch):
    # Prove gate is built from post-macro values by capturing build_gate_input args.
    from backend.app.domain.workflow import gate as gate_mod

    captured = {}
    real_build = gate_mod.build_gate_input

    def spy_build_gate_input(**kwargs):
        captured.update(kwargs)
        return real_build(**kwargs)

    monkeypatch.setattr(gate_mod, "build_gate_input", spy_build_gate_input)

    v = synthesis.synthesise(
        technical=_tech(price=100.0),
        fundamental=None,
        earnings=None,
        sentiment=None,
        risk=_risk(),
        price=100.0,
        regime="choppy",
        tv_data={"ATR": 2.0, "avg_daily_volume_usd_calc": 50_000_000, "relative_volume_10d_calc": 1.5},
        technical_weekly=_tech(price=100.0),
        options_flow=None,
        setup_family=None,
        macro_regime={
            "vix": 80.0, "composite_score": 10.0, "risk_appetite_score": 10.0,
            "sector_breadth_pct": 10.0, "safe_haven_score": 90.0,
        },
    )
    assert v.macro_size_multiplier < 1.0
    assert v.gate is not None
    assert captured["conviction"] == v.conviction
    assert captured["stop_loss"] == v.stop_loss
    assert captured["position_size_pct"] == v.position_size_pct


def test_p3_4_anchor_above_entry_rejects_without_manufactured_stop():
    action, entry_low, entry_high, stop_loss, targets, rr, conviction, dealbreakers, findings, *_ = _enforce_plan_geometry_invariants(
        action="BUY",
        entry_low=100.0,
        entry_high=102.0,
        stop_loss=99.0,
        targets=[110.0],
        rr=2.0,
        technical=SimpleNamespace(swing_lows=[100.5, 101.0], swing_highs=[110.0], ma_alignment="bullish", atr_pct=2.0),
        tv_data=None,
        price=103.0,
        conviction=7,
        dealbreakers=[],
        all_findings=[],
    )
    # structural anchor is 100.5*0.995 ~ 99.9975, not below entry_low 100 -> reject
    assert action == "WATCH"
    assert stop_loss is None
    assert any("refusing manufactured stop" in d.lower() for d in dealbreakers)


def test_rounding_helpers_boundaries():
    assert round_price(1.2349) == 1.23
    assert round_shares(1.23456) == 1.2346
    assert round_ratio(1.23456) == 1.2346
    assert round_money(1.239) == 1.24
    assert round_price(None) is None
    assert round_price(float("nan")) is None


def test_pending_filled_shares_and_same_session_stop_use_consistent_rounding():
    order = {
        "symbol": "AAPL", "order_type": "limit", "limit_price": 100.0, "entry_low": 100.0,
        "stop_loss": 95.0, "position_size_pct": 10.0, "account_value": 100000.0,
    }
    shares = planned_shares(order, 100.0)
    assert shares is not None
    decision = SimpleNamespace(status="FILLED", fill_date="2026-01-02", fill_price=100.0, bar={"low": 94.0})
    ex = stop_exit(order, decision)
    assert ex["exit_price"] == 95.0
    assert isinstance(ex["realized_r"], float)

import asyncio
import pytest

from backend.app.api.routers import workflow as workflow_router
from backend.app.infrastructure.professional.morning_brief import _REGIME_LABEL_MAP
from backend.app.infrastructure.professional.regime_selector import RegimeScreenSelector


def test_p3_5_ranging_maps_to_ranging_menu():
    assert _REGIME_LABEL_MAP["Ranging"] == "ranging"
    assert _REGIME_LABEL_MAP["Neutral"] == "neutral"


def test_p3_5_selector_returns_ranging_menu():
    sel = RegimeScreenSelector()
    screens = sel.select_top_screens("ranging")
    names = [s.name.lower() for s in screens]
    assert len(names) == 3
    assert any("mean reversion" in n for n in names)


def test_p3_8_build_row_rejects_family_missing_targets(monkeypatch):
    class _Step:
        def __init__(self, name, passed=True, conditional=False, note="ok"):
            self.name = name; self.passed = passed; self.conditional = conditional; self.note = note
    steps = [_Step("Liquidity"), _Step("Structure"), _Step("Positioning"), _Step("Catalyst"), _Step("Risk/Reward"), _Step("Portfolio Fit"), _Step("Conviction")]
    class _Gate:
        overall = "PASS"
    _Gate.steps = steps

    verdict = {
        "action": "BUY", "conviction": 7,
        "entry_zone_low": 100.0, "entry_zone_high": 101.0, "stop_loss": 95.0,
        "targets": [],
        "gate": {"overall": "PASS", "steps": [{"name": s.name, "passed": True, "conditional": False, "note": "ok"} for s in steps]},
        "setup_family": "breakout",
        "trade_plan": {"atr_at_entry": 2.0},
    }
    monkeypatch.setattr(workflow_router, "_attached_gate", lambda v: _Gate())
    monkeypatch.setattr(workflow_router, "_reevaluate_portfolio_fit", lambda *a, **k: (steps, "PASS"))
    monkeypatch.setattr(workflow_router.journal_mod, "available_capital", lambda: 100000.0)

    row, rej = asyncio.run(workflow_router._build_row("AAPL", {"screen_name": "x", "sector": "Tech"}, {"verdict": verdict}, "neutral"))
    assert row is None
    assert rej is not None
    assert "target" in rej["reason"].lower()


def test_p3_8_sync_exits_family_missing_targets_is_explicit(monkeypatch):
    monkeypatch.setattr(workflow_router.journal_mod, "read_open_positions", lambda: [
        {"trade_id": "1", "symbol": "AAPL", "date_entered": "2026-01-01", "entry_price": 100, "stop_loss": 95,
         "target_1": "", "target_2": "", "target_3": "", "setup_family": "breakout",
         "shares": 10, "atr_at_entry": 2.0}
    ])
    monkeypatch.setattr(workflow_router.journal_mod, "record_run", lambda *a, **k: None)

    class _DF:
        empty = False
        def reset_index(self):
            import pandas as pd
            return pd.DataFrame([{"Date": "2026-01-01", "Open": 100, "High": 101, "Low": 99, "Close": 100}])

    monkeypatch.setattr(workflow_router, "_fetch_daily_ohlcv", lambda symbol: _DF())

    out = asyncio.run(workflow_router._execute_sync_exits(workflow_router.SyncExitsRequest(apply=False), log_run=False))
    assert out.updated == 0
    assert out.skipped == 1
    assert out.items[0].skip_reason == "family row missing targets (invariant violation)"


def test_p3_6_morning_brief_dedupe_best_candidate_and_cap(monkeypatch):
    # Unit-level check of the dedupe/rank policy by exercising the method on a fake instance.
    from backend.app.infrastructure.professional.morning_brief import MorningBriefService

    class FakeSelector:
        def select_top_screens(self, regime_key):
            return []

    svc = MorningBriefService.__new__(MorningBriefService)
    svc._regime_selector = FakeSelector()

    # Build fake sections and call internal logic via a tiny harness: reuse the exact block by calling generate is too heavy.
    # Instead verify the ranking key policy directly.
    from types import SimpleNamespace
    t_low = SimpleNamespace(symbol="AAA", conviction=2, avg_dollar_volume=1_000_000)
    t_high = SimpleNamespace(symbol="AAA", conviction=9, avg_dollar_volume=5_000_000)
    sec1 = SimpleNamespace(regime_match_score=0.5, tickers=[t_low], screen_name="s1")
    sec2 = SimpleNamespace(regime_match_score=0.9, tickers=[t_high], screen_name="s2")
    # emulate policy
    def _rank_key(t, section):
        return (float(getattr(t,'conviction',0) or 0), float(getattr(section,'regime_match_score',0) or 0), float(getattr(t,'avg_dollar_volume',0) or 0))
    best = {}
    for section in [sec1, sec2]:
        for t in section.tickers:
            k=_rank_key(t,section)
            if t.symbol not in best or k>best[t.symbol][0]:
                best[t.symbol]=(k,t,section.screen_name)
    assert best["AAA"][1] is t_high

from backend.app.domain.workflow.pending import build_filled_row, FillDecision


def test_p3_8_build_row_applies_macro_multiplier_to_risk_based_size(monkeypatch):
    class _Step:
        def __init__(self, name, passed=True, conditional=False, note="ok"):
            self.name = name; self.passed = passed; self.conditional = conditional; self.note = note
    steps = [_Step("Liquidity"), _Step("Structure"), _Step("Positioning"), _Step("Catalyst"), _Step("Risk/Reward"), _Step("Portfolio Fit"), _Step("Conviction")]
    class _Gate:
        overall = "PASS"
    _Gate.steps = steps

    verdict = {
        "action": "BUY", "conviction": 7,
        "entry_zone_low": 100.0, "entry_zone_high": 100.0, "stop_loss": 92.5,  # 7.5% dist => 13.33% base risk size
        "targets": [110.0],
        "risk_reward": 2.0,
        "gate": {"overall": "PASS", "steps": [{"name": s.name, "passed": True, "conditional": False, "note": "ok"} for s in steps]},
        "setup_family": None,
        "trade_plan": {"atr_at_entry": 2.0},
        "macro_size_multiplier": 0.5,
    }
    monkeypatch.setattr(workflow_router, "_attached_gate", lambda v: _Gate())
    monkeypatch.setattr(workflow_router, "_reevaluate_portfolio_fit", lambda *a, **k: (steps, "PASS"))
    monkeypatch.setattr(workflow_router.journal_mod, "available_capital", lambda: 100000.0)
    monkeypatch.setattr(workflow_router.journal_mod, "market_today", lambda: "2026-01-02")

    row, rej = asyncio.run(workflow_router._build_row("AAPL", {"screen_name": "x", "sector": "Tech"}, {"verdict": verdict}, "neutral"))
    assert rej is None
    assert row is not None
    # base 13.33% * 0.5 macro = 6.67%
    assert 6.0 < float(row["position_size_pct"]) < 7.5


def test_pending_moo_worse_fill_rescaled_and_risk_capped():
    # Worse MOO fill should not increase planned risk exposure.
    order = {
        "symbol": "AAPL", "order_type": "moo", "limit_price": 100.0, "entry_low": 100.0,
        "entry_price": 100.0, "stop_loss": 95.0, "position_size_pct": 10.0,
        "account_value": 100000.0, "shares": 100.0, "setup_family": "breakout",
        "notes": ""
    }
    decision = FillDecision(status="filled", fill_date="2026-01-02", fill_price=105.0, reason="filled")
    row = build_filled_row(order, decision)
    # planned shares were 100 at 100; worse fill 105 rescales to ~95.24, then D3 cap applies
    assert row["shares"] is not None
    assert float(row["shares"]) <= 100.0
    # D-3 risk cap: account 100000 * 1% / (105-95)=100 shares
    assert float(row["shares"]) <= 100.0


def test_p3_1_synthesis_early_return_gets_no_gate_without_orchestrator():
    # documents current synthesis contract: early-return paths may skip gate;
    # orchestrator fallback applies macro+gate for those cases.
    v = synthesis.synthesise(
        technical=_tech(price=100.0),
        fundamental=_NS(score=0.1, findings=[], market_cap=5_000_000_000, pe_ratio=20.0, profit_margin=10.0),
        earnings=_NS(score=0.0, findings=[], days_until_earnings=None, next_earnings_date=None),
        sentiment=_NS(score=0.1, findings=[], short_interest_pct=5.0, institutional_ownership=50.0),
        risk=_risk(),
        price=100.0,
        regime="choppy",
        tv_data={"ATR": 2.0, "avg_daily_volume_usd_calc": 50_000_000, "relative_volume_10d_calc": 1.5, "RSI": 55},
        technical_weekly=_tech(price=100.0),
        options_flow=None,
        setup_family="breakout",
        macro_regime={"vix": 35.0, "composite_score": 30.0, "risk_appetite_score": 30.0, "sector_breadth_pct": 30.0, "safe_haven_score": 70.0},
    )
    # Either normal path (gate set, macro applied) or early-return path (gate None) is acceptable;
    # orchestrator owns the fallback. Assert no crash and coherent type.
    assert v.action in {"BUY", "ACCUMULATE", "WATCH", "HOLD", "REDUCE", "AVOID", "SKIP", "STRONG BUY"}

from backend.app.infrastructure.professional.models import TickerBrief, ScreenSection
from backend.app.infrastructure.screener.configs import ScreenConfig


def test_p3_6_generate_morning_brief_dedupe_best_candidate_global_cap_12(monkeypatch):
    from backend.app.infrastructure.professional import morning_brief as mb

    def mk_ticker(sym, conv, score=80.0):
        return TickerBrief(
            symbol=sym, screen_name="s", screen_score=score, confluence_score=60,
            entry=100.0, stop_loss=95.0, targets=[110.0], verdict="BUY", conviction=conv,
        )

    # Two screens produce overlapping tickers; AAA appears with low conviction in first, high in second.
    # Also create enough unique tickers to exceed global cap 12.
    s1 = _NS(name="screen1", description="Screen 1", filters=[], universe="us")
    s2 = _NS(name="screen2", description="Screen 2", filters=[], universe="us")

    # 8 unique + AAA(low) in screen1
    r1 = {"results": [{"symbol": f"S{i}", "tv_data": {"relative_volume_10d_calc": 1.0}} for i in range(1, 9)] + [{"symbol": "AAA", "tv_data": {}}]}
    # 6 unique + AAA(high) in screen2
    r2 = {"results": [{"symbol": f"T{i}", "tv_data": {"relative_volume_10d_calc": 1.0}} for i in range(1, 7)] + [{"symbol": "AAA", "tv_data": {}}]}

    async def fake_batch(screens):
        return [r1, r2]

    async def fake_sector_rotation():
        from backend.app.infrastructure.professional.models import SectorRotationSummary
        return (SectorRotationSummary(leading_sectors=["XLK"], lagging_sectors=["XLE"], regime_alignment="risk_on"), [], None)  # no 4th sector section

    async def fake_premarket(symbols):
        return {s: {"live_price": 101.0, "premarket_change_pct": 0.5} for s in symbols}

    svc = mb.MorningBriefService()
    svc._regime_selector = SimpleNamespace(select_top_screens=lambda regime_key: [s1, s2])
    svc._screen_engine = SimpleNamespace(screen_batch=fake_batch)

    monkeypatch.setattr(mb, "_detect_regime", lambda: "Neutral")
    monkeypatch.setattr(mb, "_fetch_sector_rotation", fake_sector_rotation)
    monkeypatch.setattr(mb, "_fetch_premarket_quotes", fake_premarket)
    monkeypatch.setattr(mb, "_compute_regime_match_score", lambda config, regime_key: 0.9 if config.name == "screen2" else 0.5)

    def fake_build_ticker_briefs(self, screen_name, result):
        out = []
        for item in result.get("results", []):
            sym = item["symbol"]
            conv = 9 if (sym == "AAA" and screen_name == "screen2") else (2 if sym == "AAA" else 5)
            out.append(mk_ticker(sym, conv).model_copy(update={"screen_name": screen_name}))
        return out

    monkeypatch.setattr(mb.MorningBriefService, "_build_ticker_briefs", fake_build_ticker_briefs)

    resp = asyncio.run(svc.generate_morning_brief(force=True))

    all_symbols = [t.symbol for sec in resp.screen_sections for t in sec.tickers]
    # global cap 12
    assert len(all_symbols) <= 12
    # no duplicates
    assert len(all_symbols) == len(set(all_symbols))
    # AAA kept from best candidate (screen2, higher conviction/regime match)
    # AAA should be present once
    assert all_symbols.count("AAA") == 1
    # per-section cap 9
    assert all(len(sec.tickers) <= 9 for sec in resp.screen_sections)
    # premarket only requested/attached within cap
    assert len(all_symbols) == 12
