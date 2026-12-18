"""Ticker Analysis Orchestrator — fetches data, runs modules, returns verdict."""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timezone
from typing import Any

import pandas as pd

import yfinance as yf

from backend.app.core.logging import get_logger
from backend.app.domain.ticker_analysis import (
    earnings,
    fundamentals,
    risk as risk_module,
    sentiment,
    synthesis,
    technical,
    macro_overlay,
)
from backend.app.domain.ticker_analysis.models import (
    EarningsAnalysis,
    FundamentalAnalysis,
    MultiTimeframeTechnical,
    RiskAssessment,
    SentimentAnalysis,
    TechnicalAnalysis,
    TickerAnalysisRequest,
    TickerAnalysisResponse,
    AnalysisVerdict,
)
from backend.app.infrastructure.professional import macro_context as macro_context_module
from backend.app.infrastructure.professional.macro_context import get_macro_context, MacroContext
from backend.app.infrastructure import analyst_revisions as analyst_revisions_module
from backend.app.infrastructure import insider_cluster as insider_cluster_module
from backend.app.infrastructure import options_flow as options_flow_module

# Import OHLCV fetchers from technical module
from backend.app.domain.ticker_analysis.technical import (
    _fetch_daily_ohlcv,
    _fetch_weekly_ohlcv,
    _fetch_intraday_ohlcv,
)

log = get_logger("conflu.ticker_analysis")

# Simple in-memory TTL cache for yfinance results
_INFO_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL = 300  # 5 minutes

# Macro regime cache
_MACRO_REGIME_CACHE: Any | None = None
_MACRO_REGIME_CACHE_TIME: float = 0.0
_MACRO_REGIME_CACHE_TTL = 3600.0  # 1 hour cache for market regime


async def _fetch_market_regime() -> Any | None:
    """Fetch current market regime, using cache if available."""
    global _MACRO_REGIME_CACHE, _MACRO_REGIME_CACHE_TIME

    now = time.monotonic()
    if _MACRO_REGIME_CACHE is not None and (now - _MACRO_REGIME_CACHE_TIME) < _MACRO_REGIME_CACHE_TTL:
        return _MACRO_REGIME_CACHE

    try:
        # Call the regime computation internally (infrastructure layer)
        from backend.app.infrastructure.market.regime import get_market_regime_async
        data = await get_market_regime_async()
        _MACRO_REGIME_CACHE = data
        _MACRO_REGIME_CACHE_TIME = now
        return data
    except Exception:
        log.exception("macro_regime_fetch_failed")

    return None


def _fetch_info(symbol: str) -> dict[str, Any]:
    """Fetch yfinance info dict with simple in-memory TTL cache.

    Avoids hammering yfinance for the same ticker within the TTL window.
    """
    now = time.time()
    cached = _INFO_CACHE.get(symbol)
    if cached and (now - cached[0]) < _CACHE_TTL:
        log.info("yfinance_cache_hit", symbol=symbol)
        return cached[1]

    log.info("yfinance_fetch", symbol=symbol)
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info or {}
        _INFO_CACHE[symbol] = (now, info)
        return info
    except Exception:
        log.exception("yfinance_fetch_failed", symbol=symbol)
        return {}


def _compute_missing_technicals(symbol: str, tv_data: dict[str, Any]) -> dict[str, Any]:
    """Compute RSI(14), ADX(14), and MACD(12,26,9) from yfinance OHLCV history
    when TV screener data is not available for these fields.

    Uses pandas_ta for accurate, industry-standard computation.
    Also computes SMA20 from the same OHLCV history when TV data doesn't provide it.
    Returns a flat dict with keys RSI, ADX, MACD.macd, MACD.signal, SMA20.
    """
    import pandas as pd  # noqa: PLC0415 — late import, not a hot path
    import pandas_ta as ta  # noqa: PLC0415

    try:
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period="6mo")
        if hist is None or len(hist) < 50:
            return {}

        result: dict[str, Any] = {}

        # RSI(14)
        if not tv_data.get("RSI"):
            rsi_series = ta.rsi(hist["Close"], length=14)
            if rsi_series is not None and len(rsi_series) > 0:
                last = rsi_series.iloc[-1]
                if not pd.isna(last):
                    result["RSI"] = round(float(last), 1)

        # ADX(14)
        if not tv_data.get("ADX"):
            adx_df = ta.adx(hist["High"], hist["Low"], hist["Close"], length=14)
            if adx_df is not None and len(adx_df) > 0:
                last = adx_df.iloc[-1]
                adx_val = last.get("ADX_14")
                if adx_val is not None and not pd.isna(adx_val):
                    result["ADX"] = round(float(adx_val), 1)

        # MACD(12,26,9)
        if not tv_data.get("MACD.macd"):
            macd_df = ta.macd(hist["Close"], fast=12, slow=26, signal=9)
            if macd_df is not None and len(macd_df) > 0:
                last = macd_df.iloc[-1]
                macd_line = last.get("MACD_12_26_9")
                macd_sig = last.get("MACDs_12_26_9")
                if macd_line is not None and not pd.isna(macd_line):
                    result["MACD.macd"] = round(float(macd_line), 2)
                if macd_sig is not None and not pd.isna(macd_sig):
                    result["MACD.signal"] = round(float(macd_sig), 2)

        # SMA20 from 20-day average of close
        if not tv_data.get("SMA20") and len(hist) >= 20:
            sma20 = ta.sma(hist["Close"], length=20)
            if sma20 is not None and len(sma20) > 0:
                last = sma20.iloc[-1]
                if not pd.isna(last):
                    result["SMA20"] = round(float(last), 2)

        # Mentor liquidity metric — 10-day mean dollar volume (Close × Volume).
        # Mirrors technical.py:426-429 (avg_daily_volume_usd_calc), taught at
        # technical.py:945/1104 ("20-Day Avg Daily Value: how much capital is
        # genuinely committed"). The merge manifest below (orchestrator.py:546)
        # carries this key into tv_data so the synthesis calc gate
        # (synthesis.py:834) fires on the mentor's OWN mean — the raw-TV gate
        # keys on the screener's point-in-time dollar_volume, which can print a
        # fat spike today yet stay structurally illiquid on a 10-day mean.
        if not tv_data.get("avg_daily_volume_usd_calc") and len(hist) >= 10:
            mentor_dollar_series = hist["Close"] * hist["Volume"]
            if mentor_dollar_series is not None and len(mentor_dollar_series) >= 10:
                mentor_dollar_mean = mentor_dollar_series.tail(10).mean()
                if not pd.isna(mentor_dollar_mean):
                    result["avg_daily_volume_usd_calc"] = round(float(mentor_dollar_mean), 2)

        return result
    except Exception:
        log.warning("technical_data_fallback_failed", symbol=symbol)
        return {}


def _detect_acquisition(info: dict[str, Any], tv_data: dict[str, Any]) -> dict[str, Any] | None:
    """Detect if a stock is in a pending acquisition using heuristic signals.

    Checks for the classic "deal-locked" signature:
    - Price pinned within 3% of analyst mean target
    - Ultra-low volatility (ATR < 1%)
    - Near-zero beta (decoupled from market)

    Returns dict with deal data, or None if no acquisition detected.
    """
    price = info.get("currentPrice") or info.get("regularMarketPrice") or tv_data.get("close")
    mean_target = info.get("targetMeanPrice")
    atr = tv_data.get("ATR")
    beta = info.get("beta")
    hi52 = info.get("fiftyTwoWeekHigh")

    if not price or price <= 0:
        return None
    if not mean_target or mean_target <= 0:
        return None

    # Cost of sales / purchase field from yfinance — check for acquisition hint
    # Some tickers have corporate action data indicating M&A
    corp_actions = info.get("corporateActions")
    has_merger_flag = False
    if corp_actions and isinstance(corp_actions, dict):
        for action_type in corp_actions:
            if action_type and "merger" in str(action_type).lower():
                has_merger_flag = True

    # Heuristic 1: Price pinned within 3% of analyst target
    upside_remaining = (mean_target / price - 1) * 100  # positive = still room to target
    price_near_target = abs(upside_remaining) < 3.0 and upside_remaining > 0

    # Heuristic 2: Very low volatility (typical of deal-locked stocks)
    low_vol = False
    atr_pct: float | None = None
    if atr and price:
        atr_pct = atr / price * 100
        low_vol = atr_pct < 1.0

    # Heuristic 3: Near-zero beta (decoupled from market moves)
    low_beta = beta is not None and beta < 0.5

    # Heuristic 4: Price pinned at 52-week high (deal price = high watermark)
    near_52w_high = hi52 and price >= hi52 * 0.97

    # Score the detection signals
    signal_strength = int(price_near_target) + int(low_vol) + int(low_beta) + int(near_52w_high) + int(has_merger_flag)

    if signal_strength >= 3:
        spread_pct = round((mean_target / price - 1) * 100, 2)

        # Determine confidence level:
        #   "confirmed" — all 5 signals OR very tight spread (< 1%) + 3+ signals
        #   "potential" — 3-4 signals without tight spread confirmation
        is_confirmed = (
            signal_strength >= 5
            or (signal_strength >= 3 and spread_pct < 1.0)
        )
        # Additional confirmation: if beta is near-zero AND ATR is very low,
        # the stock is likely under a signed definitive agreement
        has_tight_spread = spread_pct < 1.0
        is_deal_locked = has_tight_spread and (beta is not None and beta < 0.3) and (atr_pct is not None and atr_pct < 0.5)

        confidence = "confirmed" if (is_confirmed or is_deal_locked) else "potential"

        return {
            "offer_price": round(mean_target, 2),
            "spread_pct": spread_pct,
            "upside_remaining": round(upside_remaining, 2),
            "ma_confidence": confidence,
        }

    return None


def _analyze_catalyst_bias(info: dict[str, Any], tv_data: dict[str, Any]) -> dict[str, Any]:
    """
    Analyze catalyst bias from news, earnings, and corporate events.
    Returns bias direction and key catalysts for the synthesis engine.
    """
    catalysts = {
        "bias": "neutral",  # bullish / bearish / neutral
        "upcoming_events": [],
        "recent_catalysts": [],
        "earnings_proximity": None,
        "earnings_bias": "neutral",
        "key_findings": [],
    }
    
    # 1. Earnings proximity and bias
    next_earnings = info.get("earningsTimestampStart") or info.get("earningsTimestamp")
    if next_earnings:
        try:
            from datetime import datetime, timezone
            if isinstance(next_earnings, (int, float)):
                earnings_dt = datetime.fromtimestamp(next_earnings, tz=timezone.utc)
            else:
                earnings_dt = datetime.fromisoformat(str(next_earnings).replace("Z", "+00:00"))
            
            days_until = (earnings_dt - datetime.now(timezone.utc)).days
            catalysts["earnings_proximity"] = days_until
            
            if days_until <= 5:
                catalysts["upcoming_events"].append(f"Earnings in {days_until} days")
                # Check recent earnings surprise for bias
                last_surprise = info.get("earningsSurprisePct")
                if last_surprise is not None:
                    if last_surprise > 5:
                        catalysts["earnings_bias"] = "bullish"
                        catalysts["key_findings"].append(f"Last earnings beat by {last_surprise:.1f}% — positive momentum")
                    elif last_surprise < -5:
                        catalysts["earnings_bias"] = "bearish"
                        catalysts["key_findings"].append(f"Last earnings missed by {abs(last_surprise):.1f}% — caution")
                    else:
                        catalysts["earnings_bias"] = "neutral"
            elif days_until <= 14:
                catalysts["upcoming_events"].append(f"Earnings in {days_until} days")
        except Exception:
            pass
    
    # 2. Analyst revisions (proxy via target price vs current)
    target_price = info.get("targetMeanPrice")
    current_price = info.get("currentPrice") or info.get("regularMarketPrice")
    if target_price and current_price and current_price > 0:
        upside = (target_price / current_price - 1) * 100
        if upside > 20:
            catalysts["bias"] = "bullish"
            catalysts["key_findings"].append(f"Analyst target implies {upside:.0f}% upside")
        elif upside < -10:
            catalysts["bias"] = "bearish"
            catalysts["key_findings"].append(f"Analyst target {abs(upside):.0f}% below current price")
    
    # 3. Insider activity
    insider_pct = info.get("heldPercentInsiders")
    if insider_pct is not None:
        insider = insider_pct * 100
        if insider > 20:
            catalysts["key_findings"].append(f"High insider ownership ({insider:.1f}%) — alignment")
        elif insider < 1:
            catalysts["key_findings"].append("Very low insider ownership — minimal alignment")
    
    # 4. Short interest
    short_pct = info.get("shortPercentOfFloat")
    if short_pct is not None:
        si = short_pct * 100
        if si > 30:
            catalysts["bias"] = "bearish"
            catalysts["key_findings"].append(f"Extreme short interest ({si:.1f}%) — squeeze risk")
        elif si > 15:
            catalysts["key_findings"].append(f"Elevated short interest ({si:.1f}%)")
    
    # 5. Check for recent news catalysts from tv_data (if available)
    # This is a placeholder for when news data is passed in
    
    # 6. Dividend events
    div_date = info.get("dividendDate") or info.get("exDividendDate")
    if div_date:
        try:
            if isinstance(div_date, (int, float)):
                div_dt = datetime.fromtimestamp(div_date, tz=timezone.utc)
            else:
                div_dt = datetime.fromisoformat(str(div_date).replace("Z", "+00:00"))
            days_until = (div_dt - datetime.now(timezone.utc)).days
            if 0 <= days_until <= 10:
                catalysts["upcoming_events"].append(f"Ex-dividend in {days_until} days")
        except Exception:
            pass
    
    # Set overall bias based on findings
    bullish_signals = sum(1 for k in catalysts["key_findings"] if any(w in k.lower() for w in ["bullish", "upside", "beat", "positive", "alignment"]))
    bearish_signals = sum(1 for k in catalysts["key_findings"] if any(w in k.lower() for w in ["bearish", "downside", "miss", "caution", "risk", "short interest"]))
    
    if bullish_signals > bearish_signals:
        catalysts["bias"] = "bullish"
    elif bearish_signals > bullish_signals:
        catalysts["bias"] = "bearish"

    return catalysts


# ── D-44: Stale-warning + data-quality helpers ──
def _compute_stale_warning(
    data_quality_warnings: list[str],
    data_age_hours: float | None,
    now: datetime | None = None,
) -> str | None:
    """Compute the human-readable staleness message.

    Thresholds: 24h on weekends (Sat/Sun), 36h on weekdays. If the data
    is fresh, returns None. Appends the first data_quality_warning (if
    any) so the user sees context for the staleness (e.g. "Only 125 daily
    bars" when a chart-reading computation is degraded).
    """
    if data_age_hours is None:
        return None
    if now is None:
        now = datetime.now(UTC)
    is_weekend = now.weekday() >= 5  # Sat=5, Sun=6
    threshold = 24 if is_weekend else 36
    if data_age_hours <= threshold:
        return None
    msg = (
        f"Data is {data_age_hours:.0f}h old (threshold: {threshold}h). "
        f"Consider POST /api/v1/admin/refresh-data."
    )
    if data_quality_warnings:
        msg += f" Note: {data_quality_warnings[0]}"
    return msg


def _collect_data_quality_warnings(
    daily_ohlcv: "pd.DataFrame | None",
    weekly_ohlcv: "pd.DataFrame | None",
) -> list[str]:
    """Return human-readable warnings when OHLCV is insufficient for SMA200."""
    warnings: list[str] = []
    if daily_ohlcv is not None and len(daily_ohlcv) < 200:
        warnings.append(
            f"Daily OHLCV has {len(daily_ohlcv)} bars (need 200+ for SMA200)"
        )
    if weekly_ohlcv is not None and len(weekly_ohlcv) < 200:
        warnings.append(
            f"Weekly OHLCV has {len(weekly_ohlcv)} bars (need 200+ for SMA200)"
        )
    return warnings


def _attach_fallback_gate(
    verdict: AnalysisVerdict,
    *,
    symbol: str,
    macro_regime_dict: dict[str, Any] | None,
    tv_data: dict[str, Any] | None,
    tech_daily: TechnicalAnalysis | None,
    tech_weekly: TechnicalAnalysis | None,
    price: Any,
    sent: SentimentAnalysis | None,
    options_flow: Any,
    setup_family: Any,
) -> AnalysisVerdict:
    """Gate verdicts that synthesis returned early without a gate.

    Macro is applied first when a regime is available so the gate sees final
    post-macro geometry (P3-1 B). A missing regime must never leave a verdict
    gate-less: the workflow rejects those as "No gate attached to verdict".
    """
    if verdict.gate is not None:
        return verdict

    if macro_regime_dict:
        try:
            from backend.app.domain.ticker_analysis.macro_overlay import (
                action_to_score, apply_macro_adjustment, get_macro_adjustment,
            )
            adj = get_macro_adjustment(
                vix=float(macro_regime_dict.get("vix", 20.0)),
                composite_score=float(macro_regime_dict.get("composite_score", 50.0)),
                risk_appetite_score=float(macro_regime_dict.get("risk_appetite_score", 50.0)),
                sector_breadth_pct=float(macro_regime_dict.get("sector_breadth_pct", 50.0)),
                safe_haven_score=float(macro_regime_dict.get("safe_haven_score", 50.0)),
                weighted_score=action_to_score(verdict.action),
                verdict=verdict,
            )
            verdict = apply_macro_adjustment(verdict, adj)
        except Exception:
            log.exception("early_return_macro_failed", symbol=symbol)

    try:
        from backend.app.domain.workflow.gate import build_gate_input, evaluate_gate
        structural_targets_for_gate = bool(
            verdict.structural_target_levels
            and len(verdict.targets) >= 2
            and all(t in verdict.structural_target_levels for t in verdict.targets[:2])
        )
        gate_input = build_gate_input(
            symbol=symbol,
            avg_daily_volume_usd=tv_data.get("avg_daily_volume_usd_calc") if tv_data else None,
            volume_ratio=tv_data.get("relative_volume_10d_calc") if tv_data else None,
            daily_trend=tech_daily.ma_alignment if tech_daily else None,
            weekly_trend=tech_weekly.ma_alignment if tech_weekly else None,
            price=price,
            entry_low=verdict.entry_zone_low,
            entry_high=verdict.entry_zone_high,
            stop_loss=verdict.stop_loss,
            targets=verdict.targets,
            risk_reward=verdict.risk_reward,
            conviction=verdict.conviction,
            catalyst_bias=tv_data.get("catalyst_bias_direction") if tv_data else None,
            sector=tv_data.get("sector", "") if tv_data else "",
            entry_type="initial",
            position_size_pct=verdict.position_size_pct,
            open_positions=[],
            max_stop_distance_pct=10.0,
            short_interest_pct=sent.short_interest_pct if sent else None,
            institutional_ownership=sent.institutional_ownership if sent else None,
            options_flow=options_flow.get("bias") if options_flow else None,
            setup_family=setup_family,
            structural_targets=structural_targets_for_gate,
        )
        return verdict.model_copy(update={"gate": evaluate_gate(gate_input)})
    except Exception:
        log.exception("early_return_gate_failed", symbol=symbol)
        # A gate-less verdict is a hard rejection downstream. Even when gate
        # construction fails (missing/degraded ticker data), attach an explicit
        # CONDITIONAL gate so the verdict stays reviewable instead of vanishing.
        from backend.app.domain.ticker_analysis.models import GateResult, GateStepResult

        return verdict.model_copy(
            update={
                "gate": GateResult(
                    overall="CONDITIONAL",
                    steps=[
                        GateStepResult(
                            name="Risk/Reward",
                            passed=False,
                            conditional=True,
                            note=(
                                "Gate could not be evaluated from available ticker data; "
                                "manual verification required before any order."
                            ),
                        )
                    ],
                    conviction_score=verdict.conviction,
                    symbol=symbol,
                    data_gaps=["gate_evaluation_failed"],
                )
            }
        )


class TickerAnalysisService:
    """Elite-trader-grade ticker analysis service.

    Combines TV screener data with yfinance fundamentals to produce
    a complete analysis across technical, fundamental, earnings,
    sentiment, and risk dimensions with a final actionable verdict.
    """

    def __init__(self) -> None:
        self.log = get_logger("conflu.ticker_analysis.service")

    async def analyze_async(self, request: TickerAnalysisRequest) -> TickerAnalysisResponse:
        """Async entry point (P3): off-blocks the event loop via to_thread.

        Routers must prefer this over the sync :meth:`analyze` — the pipeline
        makes several blocking yfinance/TV calls, and running them on the
        loop stalls every other request (D-31 lesson).
        """
        import asyncio

        return await asyncio.to_thread(self.analyze, request)

    def analyze(self, request: TickerAnalysisRequest) -> TickerAnalysisResponse:
        """Run full analysis on a ticker."""
        start = time.monotonic()
        symbol = request.symbol.upper()

        # ── 1. Gather data ──
        tv_data: dict[str, Any] = request.tv_data or {}

        # P3: yfinance .info and the OHLCV-based technical computation are
        # independent blocking calls — run them concurrently instead of
        # paying both latencies serially (~18s cold → ~half).
        _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ta-fetch")
        try:
            f_info = _pool.submit(_fetch_info, symbol)
            f_computed = _pool.submit(_compute_missing_technicals, symbol, tv_data)
            info: dict[str, Any] = f_info.result()
            computed: dict[str, Any] = {}
            try:
                computed = f_computed.result()
            except Exception:
                self.log.warning("compute_technicals_failed", symbol=symbol, exc_info=True)
        finally:
            _pool.shutdown(wait=False)

        # Guard: if yfinance returned an empty/404 response (WBA-style delisted
        # ticker), short-circuit with a synthetic empty-data verdict rather than
        # running all modules on zero data and getting a misleading result.
        has_core_data = bool(
            info.get("currentPrice")
            or info.get("regularMarketPrice")
            or info.get("shortName")
            or info.get("longName")
            or info.get("sector")
        )
        if not has_core_data:
            # D-46: still try to attach macro context (VIX/risk regime) so the
            # no-data response explains the market context, not just the symbol.
            macro_context_dict_no_data: dict[str, Any] | None = None
            try:
                macro_context_dict_no_data = get_macro_context().to_dict()
            except Exception:
                pass
            return TickerAnalysisResponse(
                symbol=symbol,
                price=0,
                sector=None,
                technical=TechnicalAnalysis(score=0.0, ma_alignment="N/A", rsi_regime="N/A", adx_verdict="N/A", volatility_regime="N/A", findings=[]),
                fundamental=FundamentalAnalysis(score=0.0, findings=[]),
                earnings=EarningsAnalysis(score=0.0, findings=[]),
                sentiment=SentimentAnalysis(score=0.0, findings=[]),
                risk=RiskAssessment(score=0.0, volatility_regime="N/A", suggested_stop_pct=5.0, suggested_position_size_pct=0.0, findings=[]),
                verdict=AnalysisVerdict(
                    action="N/A",
                    conviction=1,
                    key_red_flags=["No data available for symbol — ticker may be delisted or invalid"],
                    thesis=f"No data returned from yfinance for {symbol}. The symbol may be delisted, invalid, or temporarily unavailable.",
                ),
                execution_ms=0,
                macro_context=macro_context_dict_no_data,
            )

        # Merge TV data fields into info context
        if tv_data and not info.get("currentPrice"):
            info["currentPrice"] = tv_data.get("close") or tv_data.get("Close")
        if tv_data and not info.get("sector"):
            info["sector"] = tv_data.get("sector")

        # Fallback: populate tv_data with yfinance-derived SMA values when
        # TV screener data doesn't provide them. The technical module needs
        # SMA20/SMA50/SMA200 for MA alignment and price-vs-MA analysis.
        #
        # SMA50 = fiftyDayAverage (yfinance's 50d SMA)
        # SMA200 = twoHundredDayAverage (yfinance's 200d SMA)
        # SMA20 is computed from yfinance 6mo OHLCV history below.
        close_yf = info.get("currentPrice") or info.get("regularMarketPrice") or tv_data.get("close")
        if close_yf:
            if not tv_data.get("close"):
                tv_data["close"] = close_yf
            if not tv_data.get("SMA50"):
                fda = info.get("fiftyDayAverage")
                if fda:
                    tv_data["SMA50"] = fda
            if not tv_data.get("SMA200"):
                tda = info.get("twoHundredDayAverage")
                if tda:
                    tv_data["SMA200"] = tda
            # Price vs 52w range as an approximate BB position (only when tv_data has no close)
            hi52 = info.get("fiftyTwoWeekHigh")
            lo52 = info.get("fiftyTwoWeekLow")
            if hi52 and lo52 and hi52 > lo52 and not tv_data.get("bb_position"):
                if close_yf >= hi52 * 0.97:
                    tv_data["bb_position"] = "above_upper"
                elif close_yf <= lo52 * 1.03 + (hi52 - lo52) * 0.1:
                    tv_data["bb_position"] = "below_lower"
                else:
                    tv_data["bb_position"] = "inside"

        # Fallback ATR: compute from yfinance daily history when no TV ATR is
        # available. This gives the risk module a data-driven stop loss instead
        # of a generic 5% default. Uses pure Python (no numpy dependency).
        if not tv_data.get("ATR") and (info.get("currentPrice") or info.get("regularMarketPrice")):
            try:
                ticker_yf = yf.Ticker(symbol)
                hist = ticker_yf.history(period="1mo")
                if hist is not None and len(hist) >= 7:
                    high = hist["High"].tolist()
                    low = hist["Low"].tolist()
                    close_hist = hist["Close"].tolist()
                    tr_vals = []
                    for i in range(len(hist)):
                        hl = high[i] - low[i]
                        hc = abs(high[i] - (close_hist[i - 1] if i > 0 else close_hist[i]))
                        lc = abs(low[i] - (close_hist[i - 1] if i > 0 else close_hist[i]))
                        tr_vals.append(max(hl, hc, lc))
                    atr_val = sum(tr_vals) / len(tr_vals)
                    if atr_val > 0:
                        tv_data["ATR"] = round(atr_val, 2)
            except Exception:
                self.log.warning("atr_fallback_failed", symbol=symbol)

        # ── Technical indicator fallback + cross-reference ──
        # Always compute RSI/ADX/MACD/SMA20 from yfinance OHLCV history via
        # pandas_ta. When TV data provides these fields, we keep TV values
        # (more current from the screener), but cross-reference for
        # discrepancies. When TV data is missing, the yfinance computed
        # values fill in the gap.
        # P3: already computed CONCURRENTLY with _fetch_info above.

        # Populate missing fields from yfinance-computed data
        for key in ("RSI", "ADX", "MACD.macd", "MACD.signal", "SMA20"):
            if not tv_data.get(key) and computed.get(key):
                tv_data[key] = computed[key]
        # Zero dollar volume is evidence of illiquidity, not missing data.
        if tv_data.get("avg_daily_volume_usd_calc") is None and computed.get("avg_daily_volume_usd_calc") is not None:
            tv_data["avg_daily_volume_usd_calc"] = computed["avg_daily_volume_usd_calc"]

        # Cross-reference RSI/ADX: log + reconcile when discrepancy > 5 points
        for key in ("RSI", "ADX"):
            tv_val = tv_data.get(key)
            yf_val = computed.get(key)
            if tv_val and yf_val and abs(tv_val - yf_val) > 5:
                self.log.warning(
                    "technical_indicator_discrepancy",
                    symbol=symbol,
                    indicator=key,
                    tv_value=round(tv_val, 1),
                    yf_value=round(yf_val, 1),
                    diff=round(abs(tv_val - yf_val), 1),
                    msg=f"{key} mismatch: TV={tv_val:.1f}, YF={yf_val:.1f} (diff={abs(tv_val - yf_val):.1f})",
                )
                # For RSI, use the more conservative (higher when >50, lower when <50)
                # to avoid false neutrality when the true reading is extreme
                if key == "RSI":
                    if tv_val > 50 and yf_val > tv_val:
                        tv_data[key] = yf_val  # Uptick to the higher reading
                    elif tv_val < 50 and yf_val < tv_val:
                        tv_data[key] = yf_val  # Downtick to the lower reading

        price = info.get("currentPrice") or info.get("regularMarketPrice") or tv_data.get("close") or tv_data.get("Close") or 0
        change = tv_data.get("change")
        sector = info.get("sector") or tv_data.get("sector")

        # ── 2. Run analysis modules ──
        # P3: the five modules are independent — fan them out on threads.
        # technical.analyze(include_weekly=True) hides a blocking 2y weekly
        # yfinance fetch, so overlapping it with the rest is the big win;
        # per-module exception semantics are preserved exactly.
        tech: TechnicalAnalysis | dict[str, TechnicalAnalysis] | None = None
        fund: FundamentalAnalysis | None = None
        earn: EarningsAnalysis | None = None
        sent: SentimentAnalysis | None = None
        risk: RiskAssessment | None = None

        def _run_module(
            name: str,
            fn: Any,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            try:
                return fn(*args, **kwargs)
            except Exception:
                self.log.exception(f"{name}_analysis_failed", symbol=symbol)
                return None

        module_pool = ThreadPoolExecutor(max_workers=5, thread_name_prefix="ta-mod")
        try:
            # Pre-fetch OHLCV data for advanced chart reading (daily + weekly + intraday)
            daily_ohlcv = _fetch_daily_ohlcv(symbol) if symbol else None
            weekly_ohlcv = _fetch_weekly_ohlcv(symbol) if symbol else None
            intraday_4h_ohlcv = _fetch_intraday_ohlcv(symbol, "4h", "3mo") if symbol else None
            intraday_1h_ohlcv = _fetch_intraday_ohlcv(symbol, "1h", "1mo") if symbol else None

            # D-46 PR 2: compute sector-relative RS BEFORE the modules run so
            # the technical module can incorporate the finding. The sector ETF
            # fetch is cheap (5min cache) and runs in parallel with the others.
            sector_rs: macro_context_module.SectorRelativeRS | None = None
            try:
                sector_rs = macro_context_module.compute_sector_relative_rs(
                    symbol=symbol,
                    sector=sector,
                    stock_history=daily_ohlcv,
                )
                # Inject as a finding into tv_data so the technical module can pick it up
                # via the standard findings pipeline. Synthesis also sees it via the
                # passed-in technical object (we re-apply after technical returns below).
                tv_data["sector_relative_rs"] = sector_rs.to_dict()
            except Exception:
                self.log.exception("sector_rs_compute_failed", symbol=symbol)

            f_tech = module_pool.submit(
                _run_module, "technical", technical.analyze,
                tv_data, symbol=symbol, include_weekly=True,
                daily_ohlcv=daily_ohlcv, weekly_ohlcv=weekly_ohlcv,
                intraday_4h_ohlcv=intraday_4h_ohlcv, intraday_1h_ohlcv=intraday_1h_ohlcv
            )
            f_fund = module_pool.submit(_run_module, "fundamental", fundamentals.analyze, info, symbol)
            f_earn = module_pool.submit(_run_module, "earnings", earnings.analyze, info, symbol)
            f_sent = module_pool.submit(_run_module, "sentiment", sentiment.analyze, info)
            f_risk = module_pool.submit(_run_module, "risk", risk_module.analyze, tv_data, info)

            tech = f_tech.result()
            fund = f_fund.result()
            earn = f_earn.result()
            sent = f_sent.result()
            risk = f_risk.result()
        finally:
            module_pool.shutdown(wait=False)

        if fund is not None:
            # Pass instrument type to risk module via info dict (post-fan-out,
            # risk already consumed tv_data; instrument_type informs sizing).
            info["instrument_type"] = fund.instrument_type

        # Extract daily + weekly technical for synthesis
        tech_daily = tech["daily"] if isinstance(tech, dict) else tech
        tech_weekly = tech.get("weekly") if isinstance(tech, dict) else None

        # D-46 PR 2: inject the sector-relative RS findings into the technical
        # module's findings so synthesis sees them and the user sees them in
        # the verdict. Append to daily.findings (the primary display field).
        if sector_rs and sector_rs.findings and tech_daily is not None:
            tech_daily.findings = list(tech_daily.findings or []) + sector_rs.findings

        # ── 2b. M&A Detection ──
        # Heuristic: if price is pinned near analyst target with ultra-low volatility
        # and near-zero beta, the stock is likely in a pending acquisition.
        # When detected, switch to merger arb analysis mode.
        ma_data = _detect_acquisition(info, tv_data)
        if ma_data:
            tv_data["ma_offer_price"] = ma_data["offer_price"]
            tv_data["ma_spread_pct"] = ma_data["spread_pct"]
            tv_data["ma_upside_remaining"] = ma_data["upside_remaining"]
            tv_data["ma_confidence"] = ma_data.get("ma_confidence", "potential")

        # ── 2c. Catalyst Bias Analysis ──
        # Analyze earnings, analyst revisions, insider activity, short interest, etc.
        catalyst_bias = _analyze_catalyst_bias(info, tv_data)
        tv_data["catalyst_bias"] = catalyst_bias
        tv_data["catalyst_findings"] = catalyst_bias.get("key_findings", [])
        tv_data["catalyst_bias_direction"] = catalyst_bias.get("bias", "neutral")

        # ── 2d. D-46 PR 3: analyst revision tracker ──
        # Look up the 5d revision BEFORE synthesise so the finding can be
        # included in the sentiment module's findings. Then record today's
        # target AFTER synthesise (so the next request sees it).
        analyst_revision_5d: analyst_revisions_module.AnalystRevision | None = None
        try:
            analyst_revision_5d = analyst_revisions_module.get_revision(symbol, window_days=5)
            if analyst_revision_5d and analyst_revision_5d.findings:
                # Inject into the sentiment module's findings so the user sees it
                # in the verdict. Sentiment is the natural home for analyst data.
                if sent is not None:
                    sent.findings = list(sent.findings or []) + analyst_revision_5d.findings
        except Exception:
            self.log.exception("analyst_revision_lookup_failed", symbol=symbol)

        # ── 2e. D-46 PR 4: insider cluster detector ──
        # Pull last 30 days of Form 4 transactions. If 3+ insiders bought
        # in the same week, surface a cluster finding. CEO buying 4x in a
        # month (like KURA's CEO Troy Wilson) is the elite trader's #1
        # insider signal. Failures here are non-fatal — sentiment still
        # works without cluster data.
        try:
            cluster = insider_cluster_module.detect_insider_cluster(symbol)
            if cluster and cluster.findings:
                if sent is not None:
                    sent.findings = list(sent.findings or []) + cluster.findings
        except Exception:
            self.log.exception("insider_cluster_check_failed", symbol=symbol)

        # ── 2f. D-46 PR 5: unusual options activity ──
        # Call/put volume ratio > 2x with elevated call volume vs OI
        # = bullish unusual activity. Same logic in reverse for bearish.
        # Smart money leaves a footprint in the options market.
        options_flow: options_flow_module.OptionsFlow | None = None
        try:
            options_flow = options_flow_module.detect_unusual_options_activity(symbol)
            if options_flow and options_flow.findings:
                if sent is not None:
                    sent.findings = list(sent.findings or []) + options_flow.findings
        except Exception:
            self.log.exception("options_flow_check_failed", symbol=symbol)

        # Fetch macro regime once for P3-1 B (macro applied before gate inside synthesis)
        macro_regime_dict: dict[str, Any] | None = None
        try:
            from backend.app.infrastructure.market.regime import get_market_regime_sync
            _regime = get_market_regime_sync()
            if _regime:
                macro_regime_dict = {
                    "vix": _regime.vix.value,
                    "composite_score": _regime.composite_score,
                    "risk_appetite_score": _regime.risk_appetite.score,
                    "sector_breadth_pct": _regime.sector_breadth.value,
                    "safe_haven_score": _regime.safe_haven.score,
                }
        except Exception:
            self.log.exception("macro_regime_fetch_failed", symbol=symbol)

        # ── 3. Synthesise verdict (daily technical + weekly for MTF alignment) ──
        verdict: AnalysisVerdict = synthesis.synthesise(
            technical=tech_daily,
            fundamental=fund,
            earnings=earn,
            sentiment=sent,
            risk=risk,
            price=price,
            regime=request.regime,
            tv_data=tv_data,
            technical_weekly=tech_weekly,
            options_flow=options_flow.to_dict() if options_flow else None,
            setup_family=request.setup_family,
            macro_regime=macro_regime_dict,
        )
        # P3-1 B fallback: early-return verdicts from synthesis skip the normal
        # macro-before-gate path. Macro is applied first when available, then a
        # gate is always attached — a gate-less verdict is a rejection, not a
        # valid analysis outcome.
        verdict = _attach_fallback_gate(
            verdict,
            symbol=symbol,
            macro_regime_dict=macro_regime_dict,
            tv_data=tv_data,
            tech_daily=tech_daily,
            tech_weekly=tech_weekly,
            price=price,
            sent=sent,
            options_flow=options_flow,
            setup_family=request.setup_family,
        )

        # ── 3b. Apply macro regime overlay + D-46 surface context ──
        # The existing macro overlay adjusts the verdict based on VIX/risk-appetite.
        # D-46 ALSO surfaces the macro context to the user so they can see WHY
        # the verdict was adjusted. Without this, the elite trader's #1 question
        # ("what's the market doing right now?") goes unanswered in the API.
        macro_context_dict: dict[str, Any] | None = None
        try:
            macro_ctx = get_macro_context()
            macro_context_dict = macro_ctx.to_dict()

            # D-46: emit a buy_trigger (or sell_trigger in fear regime) so the
            # user sees the macro context in the verdict text. The macro_overlay
            # already adjusts the score; this makes the WHY visible.
            if macro_ctx.risk_regime == "calm" and macro_ctx.vix is not None:
                verdict.buy_triggers = list(verdict.buy_triggers or []) + [
                    f"🌤️ Macro: VIX {macro_ctx.vix:.1f} (calm) — supportive of momentum entries, "
                    f"leading sector {macro_ctx.leading_sector or 'N/A'} "
                    f"({macro_ctx.leading_sector_1d_pct:+.1f}% today) confirms risk-on"
                ]
            elif macro_ctx.risk_regime == "fear" and macro_ctx.vix is not None:
                verdict.sell_triggers = list(verdict.sell_triggers or []) + [
                    f"⛈️ Macro: VIX {macro_ctx.vix:.1f} (fear) — defensive sizing, "
                    f"widen stops and reduce position count until VIX < 25"
                ]
            elif macro_ctx.risk_regime == "elevated" and macro_ctx.vix is not None:
                verdict.buy_triggers = list(verdict.buy_triggers or []) + [
                    f"⚠️ Macro: VIX {macro_ctx.vix:.1f} (elevated) — caution on new entries, "
                    f"stick to highest-conviction setups only"
                ]
        except Exception:
            self.log.exception("macro_context_fetch_failed", symbol=symbol)

        # P3-1 B: macro adjustment is applied inside synthesis before gate.

        # ── 3c. Mentor narration (P2.1) — deterministic reasoning chain on
        # the FINAL verdict (post-macro), so what-kills-it matches the
        # levels actually emitted.
        try:
            from backend.app.domain.ticker_analysis.narration import build_narration

            verdict = verdict.model_copy(
                update={
                    "narration": build_narration(
                        symbol=symbol,
                        price=price,
                        verdict=verdict,
                        technical=tech_daily,
                        fundamental=fund,
                        earnings=earn,
                        sentiment=sent,
                    )
                }
            )
        except Exception:
            self.log.exception("narration_failed", symbol=symbol)

        # ── 4. Build response ──
        duration_ms = round((time.monotonic() - start) * 1000)

        # Ship the full multi-timeframe technical when the module produced it
        # (weekly was already computed + used for MTF verdict alignment above;
        # dropping it here wasted that fetch and starved the frontend's
        # Daily/Weekly columns).
        technical_payload: TechnicalAnalysis | MultiTimeframeTechnical | None
        if isinstance(tech, dict) and tech_daily is not None:
            technical_payload = (
                MultiTimeframeTechnical(daily=tech_daily, weekly=tech_weekly)
            )
        else:
            technical_payload = tech_daily

        # Data freshness: yfinance provides market time; fall back to analysis time
        now_utc = datetime.now(UTC)
        analysis_ts = now_utc.isoformat()
        data_age_hours: float | None = None
        mkt_time = info.get("regularMarketTime") or info.get("marketTime")
        if mkt_time:
            try:
                if isinstance(mkt_time, (int, float)):
                    market_dt = datetime.fromtimestamp(mkt_time, tz=UTC)
                    data_age_hours = round((now_utc - market_dt).total_seconds() / 3600, 1)
            except (ValueError, OSError):
                pass

        # D-46 PR 3: record today's analyst target so future requests can
        # detect revisions. Failures here are non-fatal (the verdict still
        # works without historical snapshots).
        try:
            target_mean = info.get("targetMeanPrice")
            target_low = info.get("targetLowPrice")
            target_high = info.get("targetHighPrice")
            num_analysts = info.get("numberOfAnalystOpinions") or info.get("averageAnalystRating")  # fallback
            # yfinance uses 'numberOfAnalystOpinions' but sometimes a rating string
            if not isinstance(num_analysts, int):
                num_analysts = None
            analyst_revisions_module.record_today_target(
                symbol=symbol,
                target_mean_price=target_mean,
                target_low_price=target_low,
                target_high_price=target_high,
                num_analysts=num_analysts,
                consensus_rating=info.get("recommendationKey"),
            )
        except Exception:
            self.log.exception("record_today_target_outer_failed", symbol=symbol)

        # D-44: compute data_quality_warnings + stale_warning for this response
        data_quality_warnings = _collect_data_quality_warnings(daily_ohlcv, weekly_ohlcv)
        stale_warning = _compute_stale_warning(data_quality_warnings, data_age_hours)

        return TickerAnalysisResponse(
            symbol=symbol,
            price=price,
            change_pct=change,
            sector=sector,
            fundamental=fund,
            earnings=earn,
            sentiment=sent,
            risk=risk,
            verdict=verdict,
            execution_ms=duration_ms,
            analysis_timestamp=analysis_ts,
            data_age_hours=data_age_hours,
            technical=technical_payload,
            data_sources={
                # D-44: periods bumped to 2y daily / 5y weekly
                "technical_daily": "TV Screener + yfinance (2y daily)",
                "technical_weekly": "yfinance (5y weekly)",
                "fundamental": "yfinance info",
                "sentiment": "yfinance info",
                "earnings": "yfinance info",
            },
            stale_warning=stale_warning,
            data_quality_warnings=data_quality_warnings,
            # D-46: macro context (VIX, SPY/QQQ close, leading/lagging sectors,
            # risk regime classification) — what the elite trader holds in
            # their head when sizing any trade.
            macro_context=macro_context_dict,
            # D-46 PR 5: unusual options activity (call/put volume ratio, vol/OI).
            # Smart money footprint confirmation.
            options_flow=options_flow.to_dict() if options_flow else None,
        )
