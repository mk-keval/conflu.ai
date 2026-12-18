"""Synthesis engine — combines all analysis modules into an actionable verdict."""

from __future__ import annotations

from math import isfinite
from typing import Any

from backend.app.domain.ticker_analysis.models import (
    AnalysisVerdict,
    ChartReadingAnalysis,
    EarningsAnalysis,
    FundamentalAnalysis,
    RiskAssessment,
    SentimentAnalysis,
    TechnicalAnalysis,
    TradePlan,
)
from backend.app.domain.workflow.gate import evaluate_stop_distance
from backend.app.domain.workflow import exit_policy as exit_policy_mod


# ── Regime weight tables ──
# Each regime maps to weights per module: [tech, fund, earn, sent, risk]
REGIME_WEIGHTS: dict[str, list[float]] = {
    "strong_trend": [0.35, 0.20, 0.10, 0.25, 0.10],
    "ranging":      [0.25, 0.30, 0.20, 0.15, 0.10],
    "high_vol":     [0.20, 0.25, 0.10, 0.10, 0.35],
    "low_vol":      [0.30, 0.20, 0.10, 0.25, 0.15],
}

DEFAULT_WEIGHTS = [0.30, 0.22, 0.12, 0.20, 0.16]





# ── Plan Geometry Invariants ──

def _get_structural_stop_long(
    technical: TechnicalAnalysis | None,
    tv_data: dict[str, Any] | None,
    close: float,
    prefer_ma_anchors: bool = False,
) -> float | None:
    """
    Compute a structural stop for a LONG position anchored to structure.

    Anchor priority:
      - Default (equity): the most recent swing low below price. Market-generated
        swing lows are THE structure invalidation point; trend MAs are not
        structure — an MA above the swing low is support, not invalidation.
      - Treasury assets (prefer_ma_anchors=True): rising SMA20/SMA50 only.
        Equity-price swing lows of a reserve-asset proxy reflect premium/noise
        swings around NAV rather than company structure; the MA stack is the
        NAV-trend proxy and the correct invalidation reference.

    Returns the anchor * (1 - 0.5% buffer), or None when no valid anchor exists.
    """
    # 1. Most recent swing low below price (primary equity anchor).
    #    Swing lists are produced chronologically (oldest-first), so the LAST
    #    matching element is the most recent structure — an old 52-week low is
    #    not the active invalidation level.
    if not prefer_ma_anchors:
        if technical and technical.swing_lows:
            for sl in reversed(technical.swing_lows):
                if sl < close:
                    return round(sl * 0.995, 2)  # 0.5% buffer below structure
        return None

    # Treasury mode: MA anchors only
    if tv_data:
        sma20 = tv_data.get("SMA20")
        sma50 = tv_data.get("SMA50")

        if sma20 and sma20 > 0 and sma20 < close:
            return round(sma20 * 0.995, 2)
        if sma50 and sma50 > 0 and sma50 < close:
            return round(sma50 * 0.995, 2)

    return None


def _get_structural_targets_long(
    technical: TechnicalAnalysis | None,
    tv_data: dict[str, Any] | None,
    close: float,
    current_targets: list[float],
    atr: float | None = None,
) -> list[float]:
    """
    Extend targets to next structural liquidity levels for LONG:
    1. Prior swing highs (key_resistance from technical)
    2. Range projections (e.g., measured move from consolidation)
    Returns extended targets list, keeping original targets if no structural levels found.
    Falls back to percentage-based targets when no structural data available.
    """
    if not technical:
        return current_targets
    
    structural_targets = list(current_targets)
    
    # Actionable-range bound: only consider structural liquidity within 1.5x of
    # price — targets beyond that are noise for multi-day→multi-week swings.
    max_level = close * 1.5
    
    # Add prior swing highs / key resistance levels above current price
    if technical.key_resistance:
        for res in technical.key_resistance:
            if close < res <= max_level and res not in structural_targets:
                structural_targets.append(round(res, 2))
    
    # Add swing highs above current price
    if technical.swing_highs:
        for sh in technical.swing_highs:
            if close < sh <= max_level and sh not in structural_targets:
                structural_targets.append(round(sh, 2))
    
    # Measured-move / range projection: when price trades above all known
    # structure (breakout), there is no existing liquidity left to extend to —
    # project the prior swing range upward from current price instead. This is
    # the classic measured move used as the first objective on breakouts
    # (BULL live case: range 4.50–8.35 projected from ~9.5 → ~13.35).
    if technical.swing_highs and technical.swing_lows:
        range_height = max(technical.swing_highs) - min(technical.swing_lows)
        if range_height > 0:
            projection = round(close + range_height, 2)
            if close < projection <= max_level and projection not in structural_targets:
                structural_targets.append(projection)
    
    # Fallback: if no structural targets found, generate percentage-based targets
    # based on ATR or fixed percentages. This ensures R/R can be calculated
    # even when no structural data is available.
    if not structural_targets:
        if atr and atr > 0:
            # ATR-based targets: 2R, 3R, 4R
            structural_targets = [
                round(close + atr * 2, 2),
                round(close + atr * 3, 2),
                round(close + atr * 4, 2),
            ]
        else:
            # Fixed percentage targets: 8%, 15%, 25% above close
            structural_targets = [
                round(close * 1.08, 2),
                round(close * 1.15, 2),
                round(close * 1.25, 2),
            ]
        # Filter by max_level
        structural_targets = [t for t in structural_targets if t <= close * 1.5]
    
    # Keep the HIGHEST structural levels: extension exists to reach R/R via the
    # far liquidity pool, so truncation must drop the nearest, not the farthest.
    structural_targets = sorted(set(structural_targets))[-3:]
    
    return structural_targets


def _geometric_rr_long(
    entry_low: float,
    entry_high: float,
    stop_loss: float,
    targets: list[float],
) -> float | None:
    """
    R/R measured on actual plan geometry: zone-midpoint entry to last target,
    over real per-share risk (mid − stop). Returns None when geometry is
    degenerate (no risk defined or no targets).
    """
    mid = (entry_low + entry_high) / 2
    risk_per_share = mid - stop_loss
    if risk_per_share <= 0 or not targets:
        return None
    return round((targets[-1] - mid) / risk_per_share, 2)


def _enforce_plan_geometry_invariants(
    action: str,
    entry_low: float | None,
    entry_high: float | None,
    stop_loss: float | None,
    targets: list[float],
    rr: float | None,
    technical: TechnicalAnalysis | None,
    tv_data: dict[str, Any] | None,
    price: float | None,
    conviction: int,
    dealbreakers: list[str],
    all_findings: list[str],
    prefer_ma_anchors: bool = False,
    setup_family: str | None = None,
) -> tuple[
    str, float | None, float | None, float | None, list[float], float | None,
    int, list[str], list[str],
    float | None, float | None, list[float], str | None
]:
    """
    Enforce plan geometry invariants for any LONG-oriented plan that emitted
    full levels (BUY / ACCUMULATE / STRONG BUY, and WATCH-with-levels).
    
    INVARIANT 1: Stop must be strictly below entry_zone_low, anchored to structure.
    - If structural anchor >= entry_zone_low, widen entry_zone_low to structure*0.99
    - If resulting zone width > 15% of midpoint, downgrade to WATCH with reason
    
    PROMOTION: a WATCH that emitted a full plan and passes geometry earns
    ACCUMULATE — a structurally valid setup with room is actionable, not
    watchlist material (mirrors live parity gap where MELI sat at WATCH c:2
    with a complete valid plan).
    
    INVARIANT 2: R/R must be >= 2.0 via priority order:
    1. Anchor stop tighter to structure (improves RR)
    2. Targets are ALWAYS structural (unconditional — 1H source fix)
    3. Only downgrade to WATCH if structural stop cannot be anchored
    
    R/R is validated against actual plan geometry (zone midpoint → last target
    over real risk), not the heuristic estimate.

    v0.2 (``setup_family`` set) replaces INVARIANT 2 with Bundle A target
    selection: nearest structural level inside the family band, T1 R as the
    reported R/R, or an explicit ``plan_rejection`` when nothing fits.
    
    Returns: (action, entry_low, entry_high, stop_loss, targets, rr, conviction, 
              dealbreakers, all_findings, entry_basis, structural_stop_level,
              structural_target_levels, plan_rejection)
    """
    plan_rejection: str | None = None
    # Applies to LONG-oriented plans with a complete emitted level set.
    long_actions = ("BUY", "ACCUMULATE", "STRONG BUY")
    if (
        action not in (*long_actions, "WATCH")
        or entry_low is None
        or entry_high is None
        or stop_loss is None
        or price is None
        or price <= 0
    ):
        return (action, entry_low, entry_high, stop_loss, targets, rr, conviction,
                dealbreakers, all_findings, None, None, [], None)

    close = price
    
    # ── INVARIANT 1: Stop beyond entry zone ─────────────────────────────
    # Always try to get the best structural stop possible
    structural_stop = _get_structural_stop_long(
        technical, tv_data, close, prefer_ma_anchors=False
    )
    
    if structural_stop is not None and structural_stop < entry_low:
        # Structural stop is valid and below entry zone - use it
        stop_loss = structural_stop
        all_findings.append(f"🔧 Stop repaired to structural anchor: {stop_loss:.2f} (was inside entry zone)")
    elif structural_stop is not None and structural_stop >= entry_low:
        # Structural anchor is at/above entry zone - cannot place a real stop below entry.
        reason = (
            f"Geometry invariant failed: structural stop anchor {structural_stop:.2f} is not below "
            f"entry low {entry_low:.2f}; refusing manufactured stop"
        )
        dealbreakers.append(reason)
        all_findings.append(f"⚠️ {reason}")
        action = "WATCH"
        conviction = min(conviction, 4)
        entry_low = None
        entry_high = None
        stop_loss = None
        targets = []
        rr = None
    else:
        # No valid structural anchor available (common ATH/breakout). D-lite:
        # never manufacture fixed 2%; allow only an existing below-entry
        # volatility/risk stop (ATR/risk-derived), explicitly labeled.
        if stop_loss >= entry_low:
            reason = (
                f"Geometry invariant failed: no structural stop anchor below entry low {entry_low:.2f}; "
                "refusing manufactured stop"
            )
            dealbreakers.append(reason)
            all_findings.append(f"⚠️ {reason}")
            action = "WATCH"
            conviction = min(conviction, 4)
            entry_low = None
            entry_high = None
            stop_loss = None
            targets = []
            rr = None
        else:
            # Keep existing stop but mark it as non-structural/volatility-based.
            all_findings.append(
                f"⚠️ No structural anchor found; using existing non-structural volatility stop {stop_loss:.2f} (ATR/risk-derived)"
            )
            dealbreakers.append(
                "Non-structural stop: no swing-low anchor found; stop is volatility/risk-derived (conditional)"
            )

    # Levels may have been stripped by an invariant-1 downgrade.
    if entry_low is None or entry_high is None or stop_loss is None:
        return (action, entry_low, entry_high, stop_loss, targets, rr, conviction,
                dealbreakers, all_findings, None, None, [], None)

    # ── PROMOTION: structurally valid WATCH plans earn ACCUMULATE ────────
    # Only promote to ACCUMULATE if WATCH was due to structural issues (INVARIANT 1)
    # not due to RR invariant failure (INVARIANT 2)
    if action == "WATCH":
        # Check if this WATCH was due to RR invariant failure
        is_due_to_rr_failure = any("R/R invariant failed" in f for f in dealbreakers)
        if not is_due_to_rr_failure:
            action = "ACCUMULATE"
            conviction = max(conviction, 4)
            all_findings.append(
                "🔧 Structurally valid setup upgraded WATCH → ACCUMULATE "
                "(stop outside zone, structure-anchored)"
            )

    # ── v0.2 (Bundle A): nearest structural target inside the family band ──
    # INVARIANT 2's target extension/fallback is deliberately skipped: the
    # v0.1 path kept the highest levels and manufactured targets, which let the
    # gate pass a payout the exit would never reach (D-77). A trade with no
    # structural level in the band is rejected, not given a number.
    if setup_family is not None:
        candidates = exit_policy_mod.collect_candidates(
            price=close,
            key_resistance=technical.key_resistance if technical else None,
            swing_highs=technical.swing_highs if technical else None,
            swing_lows=technical.swing_lows if technical else None,
        )
        selection = exit_policy_mod.select_targets(
            entry_low=entry_low,
            stop_loss=stop_loss,
            family=setup_family,
            candidates=candidates,
        )
        if not selection.ok:
            reason = selection.rejection or exit_policy_mod.REJECT_NO_OBJECTIVE
            plan_rejection = reason
            all_findings.append(
                f"⚠️ Plan rejected ({selection.family}): {reason} — {selection.detail}"
            )
            dealbreakers = list(dealbreakers) + [
                f"Plan rejected: {reason} ({selection.detail})"
            ]
            action = "WATCH"
            conviction = min(conviction, 4)
            targets = []
            rr = None
            return (
                action, entry_low, entry_high, stop_loss, targets, rr,
                conviction, dealbreakers, all_findings, None, stop_loss, [],
                plan_rejection,
            )

        targets = list(selection.targets)
        rr = selection.t1_r
        entry_basis = entry_low
        structural_target_levels = list(targets)
        stretch = (
            f", stretch T3 {selection.targets[2]:.2f} ({selection.stretch_r:.2f}R)"
            if len(selection.targets) >= 3 and selection.stretch_r is not None
            else ""
        )
        all_findings.append(
            f"🎯 {selection.family} targets from structure (planned fill): "
            f"T1 {selection.targets[0]:.2f} ({selection.t1_r:.2f}R){stretch}"
        )
        return (
            action, entry_low, entry_high, stop_loss, targets, rr,
            conviction, dealbreakers, all_findings, entry_basis, stop_loss,
            structural_target_levels, None,
        )

    # ── INVARIANT 2: R/R >= 2.0 via priority order ──────────────────────
    if action in long_actions and (rr is None or rr < 2.0):
        old_rr = rr if rr is not None else 0.0

        # Priority 1: anchor the stop to structure (swing low / rising MA).
        # Doctrine: stops belong at the structure invalidation point, not at an
        # arbitrary percentage. Adoption must keep INVARIANT 1 intact: a
        # structural anchor at/above entry_zone_low is exactly the broken-BULL
        # geometry handled by INVARIANT 1, never a valid adoption target.
        structural_stop = _get_structural_stop_long(
            technical, tv_data, close, prefer_ma_anchors=prefer_ma_anchors
        )
        if (
            structural_stop is not None
            and structural_stop != stop_loss
            and structural_stop < entry_low
        ):
            old_stop = stop_loss
            stop_loss = structural_stop
            all_findings.append(
                f"🔧 Stop anchored to structure: {old_stop:.2f} → {stop_loss:.2f}"
            )

        geo_rr = _geometric_rr_long(entry_low, entry_high, stop_loss, targets)
        if geo_rr is not None and geo_rr >= 2.0:
            all_findings.append(
                f"🔧 RR validated from plan geometry: {old_rr:.1f} (est) → {geo_rr:.2f}"
            )
            entry_basis = (entry_low + entry_high) / 2
            structural_target_levels = targets.copy()
            return (action, entry_low, entry_high, stop_loss, targets, geo_rr, conviction,
                    dealbreakers, all_findings, entry_basis, stop_loss, structural_target_levels,
                    None)
        
        # Priority 2: Try to extend targets to structural levels if not already done
        # (only if we have technical data with swing data)
        if technical and (technical.swing_highs or technical.key_resistance):
            structural_targets = _get_structural_targets_long(technical, tv_data, close, targets, atr=technical.atr_pct * close / 100 if technical and technical.atr_pct else None)
            if structural_targets != targets:
                targets = structural_targets
                geo_rr = _geometric_rr_long(entry_low, entry_high, stop_loss, targets)
                if geo_rr is not None and geo_rr >= 2.0:
                    all_findings.append(
                        f"🔧 RR validated from structural targets: {old_rr:.1f} (est) → {geo_rr:.2f}"
                    )
                    entry_basis = (entry_low + entry_high) / 2
                    structural_target_levels = targets.copy()
                    return (action, entry_low, entry_high, stop_loss, targets, geo_rr, conviction,
                            dealbreakers, all_findings, entry_basis, stop_loss, structural_target_levels,
                            None)
        
        # Priority 3: Fall back to heuristic R/R if no structural data available
        # When no structural data (swing highs/lows, key_resistance) is available,
        # use the original heuristic R/R calculation based on ATR/percentage stops
        if rr is None or rr < 2.0:
            # Use the original heuristic R/R from synthesis (before invariant enforcement)
            # which was based on risk.suggested_stop_pct and price-based targets
            heuristic_rr = old_rr if old_rr > 0 else None
            if heuristic_rr is not None and heuristic_rr >= 2.0:
                # Heuristic R/R meets the threshold - accept the plan
                all_findings.append(
                    f"🔧 RR accepted from heuristic estimate: {heuristic_rr:.2f}"
                )
                entry_basis = (entry_low + entry_high) / 2
                structural_target_levels = targets.copy()
                return (action, entry_low, entry_high, stop_loss, targets, heuristic_rr, conviction,
                        dealbreakers, all_findings, entry_basis, stop_loss, structural_target_levels,
                        None)
        
        # Priority 4: All methods failed - downgrade to WATCH with explicit reason
        rr_display = f"{rr:.1f}" if rr is not None else "N/A (no structural targets)"
        reason = f"R/R invariant failed: cannot achieve R/R >= 2.0 (current {rr_display}) via structural stop or target extension"
        dealbreakers.append(reason)
        all_findings.append(f"⚠️ {reason}")
        action = "WATCH"
        conviction = min(conviction, 4)
        entry_low = None
        entry_high = None
        stop_loss = None
        targets = []
        rr = None
    
    entry_basis = (entry_low + entry_high) / 2 if entry_low is not None and entry_high is not None else None
    structural_target_levels = targets.copy() if targets else []
    return (action, entry_low, entry_high, stop_loss, targets, rr, conviction,
            dealbreakers, all_findings, entry_basis, stop_loss, structural_target_levels,
            plan_rejection)


def _recalibrate_conviction_for_breakout(
    conviction: int,
    technical: TechnicalAnalysis | None,
    tv_data: dict[str, Any] | None,
    action: str,
) -> int:
    """
    INVARIANT 3: Conviction recalibration for confirmed breakouts.
    
    If confirmed breakout AND rvol measured ON THE BREAKOUT CANDLE >= 1.5,
    set conviction floor to 6 (not current-candle rvol).
    
    Uses TV data fields: breakout_confirmed (bool), rvol_breakout (float)
    These would be set by the technical analysis module when a breakout is detected.
    """
    if action not in ("BUY", "ACCUMULATE", "STRONG BUY"):
        return conviction
    
    # Check for breakout confirmation and breakout-candle rvol
    breakout_confirmed = False
    rvol_breakout = 1.0
    
    if tv_data:
        breakout_confirmed = tv_data.get("breakout_confirmed", False)
        rvol_breakout = tv_data.get("rvol_breakout", 1.0)
    
    # Also check technical findings for breakout signals
    if technical and not breakout_confirmed:
        for f in technical.findings:
            if "breakout" in f.lower() and "confirmed" in f.lower():
                breakout_confirmed = True
                break
    
    if breakout_confirmed and rvol_breakout >= 1.5:
        if conviction < 6:
            return 6

    return conviction


# ── Momentum Regime Boost (D-45) ─────────────────────────────────────────
# Surgically detect momentum continuation / post-earnings drift setups that
# the base regime-weighting would otherwise cap at ACCUMULATE c:4 due to
# "elevated P/E" or "extreme volatility" flags. The base verdict engine is
# regime-blind; this is the first cut at a regime-aware overlay (full
# regime-native refactor is Phase 2).


def detect_momentum_regime(
    technical: TechnicalAnalysis | None,
    technical_weekly: TechnicalAnalysis | None,
    earnings: EarningsAnalysis | None,
    risk: RiskAssessment | None,
) -> tuple[str, float, list[str]]:
    """Detect if the ticker is in a confirmed momentum breakout phase.

    Returns: (regime_name, boost_score, findings)
      - regime_name: "momentum_breakout" if detected, "momentum_emerging"
        if 4/5 criteria pass, else "none".
      - boost_score: 0.0 to 0.25 to add to weighted_score.
      - findings: list of human-readable findings.

    Detection criteria (all 5 must be true for full breakout):
      1. technical.score >= 0.7 (strong daily technicals)
      2. technical.ma_alignment == "bullish"
      3. technical.rsi is not None and 50 <= technical.rsi <= 75
         (bullish but NOT overbought)
      4. trend strength proxy: technical.adx_verdict != "weak"
         (used as price/SMA50 strength proxy since raw close is unavailable
         here)
      5. weekly not bearish: technical_weekly is None OR
         technical_weekly.ma_alignment in ("bullish", "mixed")

    If 5/5 pass -> regime = "momentum_breakout", boost = +0.20
    If 4/5 pass -> regime = "momentum_emerging", boost = +0.10
    Else        -> regime = "none", boost = 0.0
    """
    if not technical:
        return "none", 0.0, []

    checks: dict[str, bool] = {
        "score_strong": technical.score >= 0.7,
        "ma_bullish": technical.ma_alignment == "bullish",
        "rsi_constructive": (
            technical.rsi is not None and 50.0 <= technical.rsi <= 75.0
        ),
        "trend_strength": technical.adx_verdict != "weak",
        "weekly_not_bearish": (
            technical_weekly is None
            or technical_weekly.ma_alignment in ("bullish", "mixed")
        ),
    }

    passed = sum(1 for v in checks.values() if v)

    if passed == 5:
        regime = "momentum_breakout"
        boost = 0.20
        findings = [
            "📈 Momentum breakout regime confirmed: strong technicals "
            f"({technical.score:.2f}), bullish MA stack, RSI {technical.rsi:.0f} "
            "(constructive), trend strength intact — multi-factor alignment "
            "supports momentum continuation"
        ]
    elif passed == 4:
        regime = "momentum_emerging"
        boost = 0.10
        # Identify which check failed for transparency
        failed = [k.replace("_", " ") for k, v in checks.items() if not v]
        findings = [
            "📈 Momentum emerging: 4/5 momentum criteria pass — "
            f"only {failed[0] if failed else 'one'} missing — early-stage "
            "continuation setup"
        ]
    else:
        regime = "none"
        boost = 0.0
        findings = []

    return regime, boost, findings


def detect_post_earnings_drift(
    earnings: EarningsAnalysis | None,
    risk: RiskAssessment | None,
) -> tuple[bool, float, list[str]]:
    """Detect if we're in a post-earnings drift window.

    Returns: (is_drift, boost_score, findings)
      - is_drift: True if a positive-surprise post-earnings drift is
        detected in the actionable window.
      - boost_score: 0.0 to 0.20 to add to weighted_score.
      - findings: list of human-readable findings.

    Detection criteria (must hold true):
      1. earnings is not None
      2. earnings.days_until_earnings is not None and
         -20 <= earnings.days_until_earnings <= 5
         (negative value = days since last earnings; 0–20 days
         post-print is the drift window)
      3. EITHER (preferred):
           earnings.last_surprise_pct is not None and
           earnings.last_surprise_pct > 0 (positive surprise / beat)
         OR (fallback when yfinance doesn't carry surprise_pct — common for
         very recent prints):
           earnings.score >= 0.25 AND earnings.findings contain a
           positive earnings marker ("beat", "BEAT", "growth", "expansion")
      4. earnings.score >= 0.2 (positive earnings module — looser than
         the original 0.3 to handle fresh-print fallback)

    Scoring:
      - All criteria pass + fresh window (days_since in 1..7) AND surprise > 5%
        -> boost = +0.20 (fresh post-print drift window)
      - All criteria pass + surprise known -> boost = +0.15
      - Fallback path (no surprise, but in window + positive score) -> boost = +0.10

    If days_until_earnings is None (no data), treat as no drift.
    """
    if earnings is None:
        return False, 0.0, []
    if earnings.days_until_earnings is None:
        return False, 0.0, []
    if not (-20 <= earnings.days_until_earnings <= 5):
        return False, 0.0, []

    surprise = earnings.last_surprise_pct
    has_surprise = surprise is not None and surprise > 0
    # Fallback: look for a positive earnings marker in the findings
    has_positive_marker = False
    if not has_surprise and earnings.findings:
        markers = ("beat", "growth", "expansion", "raised", "guide", "outperform")
        for f in earnings.findings:
            lower = f.lower()
            if any(m in lower for m in markers):
                has_positive_marker = True
                break

    if not (has_surprise or has_positive_marker):
        return False, 0.0, []

    # Score floor: stricter (0.3) when we have a real surprise, looser (0.2)
    # when relying on the marker fallback. This prevents false positives
    # from marker text on a fundamentally negative earnings module.
    min_score = 0.2 if has_positive_marker else 0.3
    if earnings.score < min_score:
        return False, 0.0, []

    # All criteria passed — we're in a post-earnings drift window.
    days_since_print = -earnings.days_until_earnings  # positive when in past

    # Fresh post-print window: 1–7 days since earnings, big surprise (>5%)
    is_fresh = 1 <= days_since_print <= 7 and (surprise or 0) > 5.0
    if is_fresh:
        boost = 0.20
        window_label = "fresh post-print window (1–7 days)"
    elif has_surprise:
        boost = 0.15
        window_label = f"{days_since_print}d post-print continuation window"
    else:
        # Fallback: no surprise_pct but positive markers + in window
        boost = 0.10
        window_label = f"{days_since_print}d post-print (no surprise data — using marker fallback)"

    finding = (
        f"📈 Post-earnings drift: "
        f"{f'{surprise:+.1f}% beat, ' if has_surprise else ''}"
        f"{days_since_print}d post-print — {window_label} — "
        "momentum continuation zone"
    )
    return True, boost, [finding]


def sector_rs_boost(
    technical: TechnicalAnalysis | None,
) -> tuple[float, list[str]]:
    """Compute sector relative-strength boost from technical findings.

    Returns: (boost_score, findings)
      - boost_score: 0.0 to 0.10 to add to weighted_score.
      - findings: list of human-readable findings.

    Strategy:
      - If any technical finding contains "sector", "relative",
        or "leading" -> boost = +0.05.
      - If technical.findings contains explicit "Sector leading",
        "fresh highs", or "52w high" -> boost = +0.10.

    This is intentionally simple — sector RS data isn't passed into
    synthesise() yet. It is a placeholder for the Phase 2 regime-native
    rebuild where sector strength will be a first-class input.
    """
    if not technical or not technical.findings:
        return 0.0, []

    lower_findings = [f.lower() for f in technical.findings]
    keywords = ("sector", "relative", "leading")
    fresh_high_markers = ("fresh highs", "52w high", "52-week high", "sector leading")

    has_sector_signal = any(
        any(kw in f for kw in keywords) for f in lower_findings
    )
    has_fresh_high = any(
        any(marker in f for marker in fresh_high_markers) for f in lower_findings
    )

    if has_fresh_high:
        return 0.10, [
            "📈 Sector RS: ticker making fresh highs with sector leadership — "
            "relative-strength confirmation"
        ]
    if has_sector_signal:
        return 0.05, [
            "📊 Sector RS: sector-level strength visible in technicals — "
            "supportive backdrop"
        ]
    return 0.0, []


def synthesise(
    technical: TechnicalAnalysis | None,
    fundamental: FundamentalAnalysis | None,
    earnings: EarningsAnalysis | None,
    sentiment: SentimentAnalysis | None,
    risk: RiskAssessment | None,
    price: float | None,
    regime: str | None = None,
    tv_data: dict[str, Any] | None = None,
    technical_weekly: TechnicalAnalysis | None = None,
    options_flow: dict[str, Any] | None = None,
    setup_family: str | None = None,
    macro_regime: dict[str, Any] | None = None,
) -> AnalysisVerdict:
    """Combine all module outputs into a final actionable verdict.

    Args:
        technical: Technical analysis result (daily, or None if unavailable).
        fundamental: Fundamental analysis result.
        earnings: Earnings analysis result.
        sentiment: Sentiment analysis result.
        risk: Risk assessment result.
        price: Current price for entry/stop/target calculations.
        regime: Market regime for adaptive weighting (None = default).
        tv_data: Raw TV data fields for computing levels.
        technical_weekly: Weekly technical analysis for multi-timeframe alignment.
        setup_family: Bundle A family (D-77). ``None`` keeps the legacy v0.1
            geometry; any family value selects v0.2 structural targets and the
            family exit plan.

    Returns:
        AnalysisVerdict with final action, conviction, and trade details.
    """
    # ── 1. Collect scores ──
    modules = [
        ("technical", technical.score if technical else 0, technical.findings if technical else []),
        ("fundamental", fundamental.score if fundamental else 0, fundamental.findings if fundamental else []),
        ("earnings", earnings.score if earnings else 0, earnings.findings if earnings else []),
        ("sentiment", sentiment.score if sentiment else 0, sentiment.findings if sentiment else []),
        ("risk", risk.score if risk else 0, risk.findings if risk else []),
    ]

    scores = [m[1] for m in modules]
    all_findings: list[str] = []
    all_red_flags: list[str] = []
    buy_triggers: list[str] = []
    sell_triggers: list[str] = []

    for name, score, module_findings in modules:
        for f in module_findings:
            if f.startswith("🚨") or f.startswith("⚠️"):
                all_red_flags.append(f)

    for f in all_findings:
        if f.startswith("⚠️") or f.startswith("🚨"):
            all_red_flags.append(f)

    # ── 2. Apply regime-based weights ──
    weights = REGIME_WEIGHTS.get(regime if regime else "", DEFAULT_WEIGHTS)

    # Only weight modules that actually ran (non-None). A module with
    # score=0.0 may be a legitimate neutral analysis (all indicators
    # balanced) rather than "no data" — we still want its neutral opinion
    # counted. Modules that never ran (None from exception) are excluded
    # so their zero doesn't drag the average down.
    analysis_objs = [technical, fundamental, earnings, sentiment, risk]
    available = [(s, w) for s, w, obj in zip(scores, weights, analysis_objs) if obj is not None]
    avail_scores: tuple[float, ...] = ()
    if available:
        avail_scores, avail_weights = zip(*available)
        total_w = sum(avail_weights)
        if total_w > 0:
            normalized_weights = [w / total_w for w in avail_weights]
            weighted_score = sum(s * nw for s, nw in zip(avail_scores, normalized_weights))
        else:
            weighted_score = 0.0
    else:
        weighted_score = 0.0

    # ── 2a. Module coherence adjustment ──
    # When modules disagree (high variance in scores), reduce conviction.
    # When they agree (low variance), boost conviction.
    # This prevents muddled setups (e.g., perfect technical + weak fundamental)
    # from scoring the same as clean setups where all modules align.
    if len(avail_scores) >= 3:
        score_range = max(avail_scores) - min(avail_scores)
        if score_range > 1.5:
            # Major disagreement: penalize
            coherence_penalty = 0.08 * (score_range / 2.0)
            weighted_score -= min(coherence_penalty, 0.2)
            all_findings.append(f"⚠️ Module disagreement: scores range {min(avail_scores):.2f}–{max(avail_scores):.2f} "
                                f"({score_range:.2f}) — conviction reduced")
        elif score_range < 0.3 and weighted_score > 0.3:
            # Strong agreement on a positive setup: small bonus
            weighted_score += 0.05
            all_findings.append(f"✅ Module agreement: all scores within {score_range:.2f} — conviction confirmed")

    # ── 2b. Multi-timeframe alignment ──
    # Weekly trend is the primary filter for swing trading. A daily signal against
    # the weekly trend (e.g., daily bounce on weekly downtrend) gets penalized —
    # those bounces are traps. A daily pullback in a weekly uptrend is a healthy
    # entry opportunity and receives a small bonus.
    if technical_weekly and technical:
        weekly_alignment = technical_weekly.ma_alignment
        daily_structure = technical.structure or "neutral"
        daily_alignment = technical.ma_alignment

        if weekly_alignment == "bullish":
            if daily_alignment == "bullish":
                # Bullish alignment on both timeframes — strongest signal
                weighted_score += 0.08
                all_findings.append("📈 Multi-timeframe: bullish weekly + bullish daily — strong trend alignment")
            elif daily_structure in ("bearish", "transition"):
                # Daily pullback in weekly uptrend — healthy entry opportunity
                weighted_score += 0.03
                all_findings.append("📊 Multi-timeframe: bullish weekly, daily pullback — swing entry opportunity")
        elif weekly_alignment == "bearish":
            if daily_alignment == "bearish":
                # Bearish on both — confirm downside
                weighted_score -= 0.10
                all_findings.append("📉 Multi-timeframe: bearish weekly + bearish daily — strong downside alignment")
            elif daily_alignment == "bullish" or daily_structure == "bullish":
                # Daily bounce in weekly downtrend — trap, penalize
                weighted_score -= 0.15
                all_findings.append("⚠️ Multi-timeframe: bearish weekly, daily bounce — likely counter-trend trap, avoid longs")
        # If weekly is mixed/ranging → no adjustment (weekly provides no clear signal)

    # ── 3. Check dealbreakers ──
    dealbreakers: list[str] = []

    # ── 3a. Volume-Price Divergence ──
    # Rising volume + falling price = distribution (bearish)
    # Rising volume + rising price = accumulation (bullish)
    # This catches distribution risk even when MA alignment looks bullish
    if tv_data:
        tv_close = tv_data.get("close") or tv_data.get("Close")
        tv_volume = tv_data.get("volume") or tv_data.get("Volume")
        prev_close = tv_data.get("prev_close") or tv_data.get("prevClose")
        avg_volume = tv_data.get("volume_avg_50") or tv_data.get("VolumeAvg50")
        change_pct = tv_data.get("change")
        if change_pct is None and tv_close and prev_close:
            change_pct = ((tv_close / prev_close) - 1) * 100
        
        # Detect distribution: price down on elevated volume
        if (tv_close is not None and tv_volume is not None
                and avg_volume is not None and avg_volume > 0):
            vol_ratio = tv_volume / avg_volume
            if vol_ratio > 1.5 and change_pct is not None and change_pct < -2:
                dist_severity = "heavy" if vol_ratio > 2.5 else "moderate"
                dealbreakers.append(
                    f"⚠️ {dist_severity.title()} distribution risk: {change_pct:+.1f}% drop on "
                    f"{vol_ratio:.1f}× avg volume ({tv_volume:,.0f} vs {avg_volume:,.0f} avg) — "
                    "institutional selling pressure"
                )
                weighted_score -= 0.3 if vol_ratio > 2.5 else 0.15
            # Detect accumulation: price up on elevated volume
            elif vol_ratio > 1.5 and change_pct is not None and change_pct > 2:
                all_findings.append(
                    f"📊 Accumulation signal: {change_pct:+.1f}% gain on "
                    f"{vol_ratio:.1f}× avg volume — institutional buying"
                )
                weighted_score += 0.1

    # Earnings miss > 30%
    if earnings and earnings.last_surprise_pct is not None and earnings.last_surprise_pct < -30:
        dealbreakers.append(f"Earnings miss of {abs(earnings.last_surprise_pct):.0f}% — significant earnings failure")
        weighted_score -= 0.3

    # Micro-cap with no profitability
    if fundamental:
        mc = fundamental.market_cap or 0
        if mc < 50_000_000 and (fundamental.profit_margin is None or fundamental.profit_margin < 5):
            dealbreakers.append("Micro-cap with thin/no profitability — high risk of total loss")
            weighted_score -= 0.3

    # Micro-cap with critical illiquidity — dollar volume < $100K makes it
    # impossible to execute meaningful positions without moving the market
    if tv_data:
        dollar_vol = (tv_data.get("dollar_volume") or tv_data.get("DollarVolume")
                      or tv_data.get("avg_daily_volume_usd_calc"))
        if dollar_vol is not None and dollar_vol < 100_000:
            dealbreakers.append(
                f"Mentor liquidity: Dollar volume ${dollar_vol:,.0f} — critically illiquid. "
                "Cannot execute meaningful positions without moving price 10%+."
            )
            weighted_score -= 0.5

    # Cash burn rate — FCF loss exceeds 30% of market cap annually (LCID/RIVN risk)
    if fundamental and fundamental.fcf_yield is not None and fundamental.fcf_yield < -30:
        burn_pct = abs(fundamental.fcf_yield)
        dealbreakers.append(f"Free cash flow burn of {burn_pct:.0f}% of market cap — cash runway critical")
        weighted_score -= 0.5

    # Triple-negative combo: negative margins + negative FCF + extreme P/E
    # Catches deep value traps (INTC-style) where each individual signal alone
    # might not be enough but together they paint a clear picture.
    if fundamental:
        margin_bad = fundamental.profit_margin is not None and fundamental.profit_margin < 0
        fcf_bad = fundamental.fcf_yield is not None and fundamental.fcf_yield < 0
        pe_bad = fundamental.pe_ratio is not None and (
            fundamental.pe_ratio > 50 or fundamental.pe_ratio < 0
        )
        if margin_bad and fcf_bad and pe_bad:
            # ── Trajectory weighting: is this a high-growth turnaround? ──
            # Pre-profit growth companies (e.g., oncology, biotech, SaaS) have
            # negative margins + negative FCF + extreme P/E BY DEFINITION during
            # their growth phase. Don't apply the full dealbreaker penalty.
            rev_growth = fundamental.revenue_growth_yoy
            is_high_growth_turnaround = (
                rev_growth is not None
                and rev_growth > 15  # strong revenue growth
                and fundamental.market_cap is not None
                and fundamental.market_cap > 50_000_000  # not a micro-cap
            )
            if is_high_growth_turnaround:
                # Reduced penalty: trajectory matters, not just point-in-time
                dealbreakers.append(
                    f"Negative margins and cash flow, but high revenue growth "
                    f"({rev_growth:.0f}% YoY) suggests pre-profit growth stage "
                    f"rather than terminal decline — monitor trajectory"
                )
                weighted_score -= 0.25  # Reduced from 0.5
                # Don't floor at -0.5 — allow recovery if other modules are bullish
            else:
                dealbreakers.append(
                    "Negative margins, negative cash flow, and extreme valuation — "
                    "multiple distress signals, avoid until turnaround visible"
                )
                weighted_score -= 0.5
                # Floor weighted_score so it cannot escape AVOID territory
                weighted_score = min(weighted_score, -0.5)

    # Extreme RSI overbought + no strong fundamental backing
    if technical and technical.rsi is not None and technical.rsi > 85:
        fund_score = fundamental.score if fundamental else 0
        if fund_score < 0.3:
            dealbreakers.append(f"RSI {technical.rsi:.0f} (extreme) without strong fundamental support")
            weighted_score -= 0.2

    # Extreme micro-cap / pump-and-dump / penny stock (detected in risk module)
    if risk:
        for f in risk.findings:
            if any(kw in f.lower() for kw in ["pump-and-dump", "size near zero", "penny stock", "manipulation"]):
                dealbreakers.append("Extreme micro-cap or penny stock with dangerous characteristics — avoid")
                weighted_score -= 0.5
                break

    # Extreme RSI anomaly — statistical outlier requiring investigation
    if technical and technical.rsi is not None:
        if technical.rsi < 10:
            dealbreakers.append(f"RSI {technical.rsi:.0f} — statistical outlier, investigate catalyst before acting")
            weighted_score -= 0.2
        elif technical.rsi > 95:
            dealbreakers.append(f"RSI {technical.rsi:.0f} — statistical outlier, likely unsustainable move")
            weighted_score -= 0.2

    # Extreme P/E — valuation dislocation regardless of other factors
    # D-45: soften penalty in confirmed momentum / post-earnings drift regimes.
    # In a momentum breakout, the trade is the trend — valuation is a watchlist
    # concern, not a deal-breaker. Still flag it as a red flag so the trader
    # knows multiple compression is a risk, but don't penalize as heavily.
    if fundamental and fundamental.pe_ratio is not None and fundamental.pe_ratio > 100:
        # Inline momentum check (D-45 function detection runs later — we need
        # the verdict here to soften the P/E penalty consistently).
        # Loosened to also accept the post-print fallback path (no surprise
        # data but in drift window + positive earnings module).
        in_post_print_window = False
        if earnings is not None and earnings.days_until_earnings is not None:
            in_window = -20 <= earnings.days_until_earnings <= 5
            has_surprise = (
                earnings.last_surprise_pct is not None
                and earnings.last_surprise_pct > 0
            )
            has_marker = (
                earnings.score >= 0.25 and any(
                    kw in f.lower()
                    for f in (earnings.findings or [])
                    for kw in ("beat", "growth", "expansion", "raised", "guide")
                )
            )
            in_post_print_window = in_window and (has_surprise or has_marker)
        momentum_strong = (
            technical is not None
            and technical.score >= 0.7
            and technical.ma_alignment == "bullish"
            and technical.rsi is not None
            and 50.0 <= technical.rsi <= 75.0
            and technical.adx_verdict != "weak"
        )
        momentum_exempt = (momentum_strong and in_post_print_window)
        if momentum_exempt:
            all_findings.append(
                f"⚠️ P/E {fundamental.pe_ratio:.0f} flagged but in confirmed momentum regime — "
                "watching for multiple compression, not a deal-breaker"
            )
            weighted_score -= 0.15  # Reduced from -0.4
        else:
            dealbreakers.append(f"P/E {fundamental.pe_ratio:.0f} — extreme valuation dislocation, multiple compression risk")
            weighted_score -= 0.4

    # Extreme volatility (with post-print exemption)
    if risk and risk.volatility_regime == "extreme":
        # Post-earnings vol expansion is NORMAL and HEALTHY — don't penalize
        # in the 0–20 day drift window. This catches the OKTA/CRWD post-print
        # case where extreme vol coexists with a confirmed beat + drift.
        in_post_print = False
        if earnings is not None and earnings.days_until_earnings is not None:
            in_window = -20 <= earnings.days_until_earnings <= 5
            has_surprise = (
                earnings.last_surprise_pct is not None
                and earnings.last_surprise_pct > 0
            )
            has_marker = (
                earnings.score >= 0.25 and any(
                    kw in f.lower()
                    for f in (earnings.findings or [])
                    for kw in ("beat", "growth", "expansion", "raised", "guide")
                )
            )
            in_post_print = in_window and (has_surprise or has_marker)
        if in_post_print:
            all_findings.append(
                "✅ Volatility exemption: post-earnings expansion (within 20d of beat) "
                "is healthy — momentum drift regime"
            )
        else:
            dealbreakers.append("Extreme volatility regime — widen stops significantly or skip")
            weighted_score -= 0.2

    # ── Catalyst Bias Adjustment ──
    # Integrate catalyst bias from orchestrator (earnings proximity, analyst revisions, etc.)
    if tv_data and "catalyst_bias" in tv_data:
        catalyst_bias = tv_data["catalyst_bias"]
        if isinstance(catalyst_bias, dict):
            bias = catalyst_bias.get("bias", "neutral")
            score = catalyst_bias.get("score", 0)
            notes = catalyst_bias.get("notes", [])
            
            # Apply catalyst score to weighted_score
            weighted_score += score * 0.05  # Scale factor
            
            # Add notes to dealbreakers if negative
            if score <= -3:
                dealbreakers.append(f"Catalyst bias negative: {', '.join(notes[:2])}")
            elif score >= 3:
                # Positive catalyst - reduce penalty or add to thesis
                pass
            
            # Add catalyst notes to all_findings for transparency
            for note in notes:
                all_findings.append(f"📰 Catalyst: {note}")

    # ── 3-pre. Momentum Regime Boost (D-45) ──
    # Surgically detect momentum continuation / post-earnings drift setups
    # that the base regime-weighting would otherwise cap at ACCUMULATE c:4
    # due to "elevated P/E" or "extreme volatility" flags. The base verdict
    # engine is regime-blind; this is the first cut at a regime-aware overlay
    # (full regime-native refactor is Phase 2).
    momentum_regime, momentum_boost, momentum_findings = detect_momentum_regime(
        technical, technical_weekly, earnings, risk
    )
    is_drift, drift_boost, drift_findings = detect_post_earnings_drift(earnings, risk)
    sector_boost, sector_findings = sector_rs_boost(technical)
    total_momentum_boost = momentum_boost + drift_boost + sector_boost
    if total_momentum_boost > 0:
        weighted_score = min(weighted_score + total_momentum_boost, 1.0)  # cap at 1.0
        for f in momentum_findings + drift_findings + sector_findings:
            all_findings.append(f)
        # Surface a momentum confirmation in buy_triggers so the user sees WHY
        # the verdict is upgraded (and so downstream tests can assert it).
        if momentum_regime == "momentum_breakout":
            buy_triggers.append(
                "Momentum breakout confirmed — multi-factor alignment supports "
                "continuation entry on pullbacks"
            )
        elif momentum_regime == "momentum_emerging":
            buy_triggers.append(
                "Momentum emerging (4/5 criteria) — early-stage continuation setup"
            )
        if is_drift:
            buy_triggers.append(
                "Post-earnings drift detected — favorable window for momentum entry"
            )

    # ── 3a. Development-Stage Company Override ──
    # Companies with no revenue, negative earnings, or pre-profit clinical
    # stage should not be evaluated using standard equity metrics.
    # Their value is driven by binary outcomes (pipeline, trials, resource discovery).
    if fundamental and fundamental.lifecycle_stage != "operating" and fundamental.instrument_type not in ("spac", "etf", "cef", "etn", "mutual_fund", "preferred"):
        stage_labels = {
            "clinical_stage": "Clinical-stage biotechnology",
            "pre_revenue": "Pre-revenue technology",
            "development": "Development-stage company",
            "distressed": "Distressed company",
            "cash_shell": "Cash shell",
        }
        stage_label = stage_labels.get(fundamental.lifecycle_stage, "Development-stage company")

        # Different conviction/action based on stage severity
        if fundamental.lifecycle_stage in ("clinical_stage", "pre_revenue"):
            # Development-stage with potential upside but binary risk
            return AnalysisVerdict(
                action="WATCH",
                conviction=3,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=None,
                targets=[],
                risk_reward=None,
                position_size_pct=0,
                key_red_flags=[
                    f"{stage_label} — no operating revenue, no meaningful P/E or margins. "
                    "Value driven by binary pipeline/milestone outcomes. Standard equity "
                    "analysis (P/E, margins, FCF) does not apply. Evaluate cash runway, "
                    "milestone catalysts, and probability-adjusted potential instead."
                ],
                buy_triggers=[
                    "Only position after positive catalyst (trial data, product launch, "
                    "partnership) — do not buy purely on valuation."
                ],
                sell_triggers=[
                    "Sell on trial failure, funding gap, or missed milestone timeline.",
                    "Monitor cash runway quarterly — if < 12 months, de-risk position.",
                ],
                thesis=f"{stage_label} — no operating revenue. Standard fundamental "
                       "metrics (P/E, margins, FCF yield) are not applicable. Value "
                       "derived from pipeline, milestones, and cash runway. This is "
                       f"a {fundamental.lifecycle_stage.replace('_', ' ')} investment "
                       "with binary outcome risk. Position with strict size limits.",
            )
        else:
            # Generic development / distressed — lower conviction
            return AnalysisVerdict(
                action="WATCH",
                conviction=2,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=None,
                targets=[],
                risk_reward=None,
                position_size_pct=0,
                key_red_flags=[
                    f"{stage_label} — no operating revenue or earnings. "
                    "Standard equity analysis does not apply. Binary outcome risk. "
                    "Evaluate based on cash runway and development milestones."
                ],
                buy_triggers=[],
                sell_triggers=[
                    "Sell on missed milestones or funding gaps.",
                    "Monitor cash runway — less than 12 months requires capital raise risk.",
                ],
                thesis=f"{stage_label} with no operating revenue. Standard valuation "
                       "metrics are not meaningful. Position based on milestone thesis "
                       "with strict size limits and catalyst-based exit plan.",
            )

    # ── 3b. Extreme Short Interest / Squeeze Override ──
    # When short interest exceeds 30% of float, normal fundamental and technical
    # analysis breaks down. Squeeze dynamics (gamma, covering, FOMO) dominate
    # price action. The stock's behavior becomes detached from its fundamentals.
    # Skip for fund instruments — short interest in CEFs/ETFs reflects arbitrage
    # or hedging activity, not directional bearish sentiment.
    fund_types = {"etf", "cef", "etn", "mutual_fund", "preferred"}
    is_fund_inst = fundamental and fundamental.instrument_type in fund_types
    if sentiment and sentiment.short_interest_pct is not None and sentiment.short_interest_pct > 30 and not is_fund_inst:
        squeeze_thesis = (
            f"⚠️ Short interest is {sentiment.short_interest_pct:.1f}% of float — "
            "extremely elevated. Normal fundamental and technical analysis is "
            "unreliable under squeeze dynamics. Price action may be driven by "
            "short covering, gamma pressure, and retail/social sentiment rather "
            "than company fundamentals. Treat as a speculative squeeze event, "
            "not an investment thesis."
        )
        return AnalysisVerdict(
            action="WATCH",
            conviction=3,
            entry_zone_low=None,
            entry_zone_high=None,
            stop_loss=None,
            targets=[],
            risk_reward=None,
            position_size_pct=0,
            key_red_flags=[squeeze_thesis],
            buy_triggers=[
                "Only enter if short interest is still climbing AND price is breaking "
                "above key resistance with volume confirmation.",
                "Use tight stops — squeeze can reverse violently when covering completes.",
            ],
            sell_triggers=[
                "Exit immediately if short interest drops sharply (covering complete).",
                "Sell if daily volume drops below 50% of average — momentum fading.",
                f"Set stop-loss at recent swing low — if SI drops below 20%, reassess.",
            ],
            thesis=squeeze_thesis,
        )

    # ── 3c. M&A / Acquisition Override ──
    # If the stock is in a pending acquisition, switch to merger arb analysis.
    # Detected by orchestrator via price-pinning, low-vol, and near-zero-beta heuristic.
    td = tv_data or {}
    ma_offer = td.get("ma_offer_price")
    if ma_offer is not None:
        ma_confidence = td.get("ma_confidence", "potential")
        ma_spread = td.get("ma_spread_pct", 0)
        ma_spread_str = f"{ma_spread:+.2f}%" if ma_spread else "N/A"

        if ma_confidence == "confirmed":
            # Confirmed deal via signed definitive agreement — merger arb mode
            deal_thesis = (
                f"Signed definitive acquisition agreement at ${ma_offer:.2f}/share. "
                f"Upside remaining: {ma_spread_str}. "
                "This is a merger arbitrage position, not a directional equity trade. "
                "Entry/stop/target levels from standard analysis do not apply — "
                "the stock is capped at the offer price. Evaluate deal risk "
                "(regulatory approval, shareholder vote, financing) to size position."
            )
            return AnalysisVerdict(
                action="BUY",
                conviction=8,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=None,
                targets=[round(float(ma_offer), 2)],
                risk_reward=None,
                position_size_pct=0,
                key_red_flags=[deal_thesis],
                buy_triggers=[
                    "Deal spread provides near-risk-free return to offer price.",
                    "Hold through close for deal consideration.",
                ],
                sell_triggers=[
                    "Sell immediately if deal faces regulatory/approval issues.",
                    f"If stock exceeds ${ma_offer:.2f}, the deal spread may widen — reassess.",
                ],
                thesis=deal_thesis,
            )
        else:
            # Potential M&A detected via heuristics (price-pinning + low-vol + low-beta)
            deal_thesis = (
                f"⚠️ Potential acquisition target at ${ma_offer:.2f}/share. "
                f"Upside remaining: {ma_spread_str}. "
                "This is NOT a confirmed deal — detected via heuristic signals "
                "(price pinned near analyst target, unusually low volatility, "
                "near-zero beta). Treat as speculation. Standard analysis may "
                "not apply if a deal is imminent."
            )
            return AnalysisVerdict(
                action="WATCH",
                conviction=5,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=None,
                targets=[round(float(ma_offer), 2)],
                risk_reward=None,
                position_size_pct=0,
                key_red_flags=[deal_thesis],
                buy_triggers=[
                    "Monitor for news of definitive agreement. Only position after signed deal.",
                ],
                sell_triggers=[
                    "Sell if volatility returns (false signal — no deal).",
                    f"Take profits if stock approaches ${ma_offer:.2f} before deal confirmation.",
                ],
                thesis=deal_thesis,
            )

    # ── 3d. Treasury Asset Company Override ──
    # Bitcoin treasury companies (e.g., MPLT, MSTR) derive value from their
    # primary reserve asset, not from operating earnings. Standard fundamental
    # analysis (P/E, margins, growth rates) is misleading for these instruments.
    is_treasury_asset = fundamental is not None and fundamental.asset_category == "treasury_asset"
    if is_treasury_asset:
        # TREASURY PATH: Allow plan emission when guards pass
        # Guards: ma_alignment == "bullish" AND volatility_regime != "extreme"
        treasury_guards_pass = (
            technical is not None
            and technical.ma_alignment == "bullish"
            and risk is not None
            and risk.volatility_regime != "extreme"
        )
        
        if not treasury_guards_pass:
            # Guards fail - current refusal behavior stays
            return AnalysisVerdict(
                action="WATCH",
                conviction=3,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=None,
                targets=[],
                risk_reward=None,
                position_size_pct=0,
                key_red_flags=[
                    "Bitcoin/treasury asset company — value derived from primary reserve "
                    "asset (BTC), not operating earnings. Standard P/E/margin analysis "
                    "does not apply. Evaluate based on BTC holdings per share and "
                    "premium/discount to NAV."
                ],
                buy_triggers=[],
                sell_triggers=[
                    "Monitor BTC holdings per share dilution (equity issuance for BTC buys).",
                    "Track premium/discount to NAV — wide premium increases downside risk.",
                ],
                thesis="Bitcoin treasury company — value tracks primary reserve asset (BTC) "
                       "rather than operating earnings. Standard equity metrics (P/E, margins, "
                       "growth) are not applicable. Position based on BTC thesis, not company "
                       "fundamentals. Use position sizing limits from risk module.",
            )
        
        # Guards pass - proceed to normal verdict/plan construction
        # We set a flag to apply caps and caveat later in the flow
        # by continuing past this override instead of returning early
        all_findings.append("📌 Treasury asset (BTC proxy) — NAV framework applies; conviction capped at 6, position ≤ 3%")
        # Fall through to normal synthesis logic

    # ── 3e. ETF / CEF / ETN / Preferred Override ──
    # Exchange-traded funds, closed-end funds, exchange-traded notes, and
    # preferred stocks are not individual equities. Standard fundamental analysis
    # (P/E, margins, growth rates) doesn't apply.
    fund_inst_type: str | None = fundamental.instrument_type if fundamental else None
    is_fund_instrument = fund_inst_type in ("etf", "cef", "etn", "mutual_fund", "preferred")
    if is_fund_instrument:
        fund_type_label = {
            "etf": "ETF", "cef": "Closed-End Fund",
            "etn": "ETN", "mutual_fund": "Mutual Fund",
        }.get(fund_inst_type or "", "Fund")
        thesis_parts = [
            f"{fund_type_label} — not an individual equity.",
        ]
        if fund_inst_type == "etn":
            thesis_parts.append(
                "ETNs carry issuer credit risk in addition to underlying index exposure. "
                "Standard equity metrics (P/E, margins, growth) do not apply."
            )
        elif fund_inst_type == "cef":
            thesis_parts.append(
                "CEFs can trade at premiums/discounts to NAV. Distribution yield and "
                "discount/premium history are the relevant metrics, not P/E or earnings growth."
            )
        else:
            thesis_parts.append(
                "Fund performance tracks its underlying holdings. Evaluate the fund's "
                "sector exposure, expense ratio, and tracking error — not individual "
                "equity metrics."
            )
        thesis_parts.append(
            "This instrument is not suitable for the equity-focused ticker analysis and "
            "should be evaluated using fund-specific tools instead."
        )
        return AnalysisVerdict(
            action="WATCH",
            conviction=2,
            entry_zone_low=None,
            entry_zone_high=None,
            stop_loss=None,
            targets=[],
            risk_reward=None,
            position_size_pct=0,
            key_red_flags=[
                f"{fund_type_label} detected — this is not a single equity. "
                "Standard stock analysis metrics (P/E, margins, growth) do not apply. "
                "Remove from equity screeners for accurate results."
            ],
            buy_triggers=[],
            sell_triggers=[],
            thesis=" ".join(thesis_parts),
        )

    # ── 3f. SPAC override ──
    # Pre-deal SPACs have no operating business — standard fundamental analysis
    # doesn't apply. Override with SPAC-specific framework.
    is_spac = fundamental is not None and fundamental.instrument_type == "spac"
    if is_spac:
        return AnalysisVerdict(
            action="WATCH",
            conviction=3,
            entry_zone_low=None,
            entry_zone_high=None,
            stop_loss=None,
            targets=[],
            risk_reward=None,
            position_size_pct=0,
            key_red_flags=[
                "Pre-deal SPAC — no operating business. Tracks trust value (~$10). "
                "Binary outcome: either acquires target (volatile post-deal) or liquidates."
            ],
            buy_triggers=[],
            sell_triggers=[],
            thesis="Pre-deal SPAC (blank-check company). No operating business, no revenue, "
                   "no earnings to analyze. Value derived from trust account (~$10/share). "
                   "WATCH as speculative event-driven instrument: evaluate any announced "
                   "target independently. Position size strictly limited — see risk module.",
        )

    # ── 4. Map score to action ──
    base_action: str
    conviction: int
    dealbreaker_active = len(dealbreakers) > 0

    # Major dealbreakers block positive actions entirely
    major_dealbreakers = [
        d for d in dealbreakers
        if any(kw in d.lower() for kw in ["earnings miss", "micro-cap", "illiquid", "cash burn", "triple-negative", "pump-and-dump", "size near zero", "penny stock", "manipulation"])
    ]
    has_major_dealbreaker = len(major_dealbreakers) > 0
    # Minor dealbreakers (extreme RSI, extreme P/E, extreme vol) only penalize score
    # but don't block BUY/ACCUMULATE

    if weighted_score >= 0.75 and not has_major_dealbreaker:
        base_action = "STRONG BUY"
        conviction = min(10, 8 + int((weighted_score - 0.75) * 20))
    elif weighted_score >= 0.55 and not has_major_dealbreaker:
        base_action = "BUY"
        conviction = min(10, 6 + int((weighted_score - 0.55) * 15))
    elif weighted_score >= 0.40 and not has_major_dealbreaker:
        base_action = "ACCUMULATE"
        # D-44: slope bumped from * 10 to * 12 so a strong ACCUMULATE
        # (weighted_score=0.7) can reach conviction=7-8, not be capped at 4-5.
        conviction = 4 + int((weighted_score - 0.40) * 12)
    elif weighted_score >= 0.20 and not has_major_dealbreaker:
        base_action = "ACCUMULATE"
        conviction = 2 + int((weighted_score - 0.20) * 12)
    elif weighted_score >= 0.10:
        base_action = "WATCH"
        conviction = 2 + int((weighted_score - 0.10) * 10) if weighted_score > 0 else 2
        conviction = min(conviction, 4)
    elif weighted_score >= 0.0:
        # Scores 0-10%: very weak positive — still WATCH but minimum conviction
        # (was previously lumped with > -0.10 giving c:2)
        base_action = "WATCH"
        conviction = 1
    elif weighted_score > -0.15:
        # Scores -15% to 0%: mildly negative → HOLD
        base_action = "HOLD"
        conviction = 2
    elif weighted_score > -0.4:
        # Scores -40% to -15%: moderately negative → REDUCE
        base_action = "REDUCE"
        conviction = 5 + int(abs(weighted_score) * 10)
        conviction = min(conviction, 8)
    else:
        # Scores below -40%: clearly bearish → AVOID
        base_action = "AVOID"
        conviction = min(10, 7 + int(abs(weighted_score) * 6))

    conviction = max(1, min(10, conviction))
    action = base_action

    # ── 5. Generate triggers ──
    # Technical triggers
    if technical:
        if technical.rsi_regime == "overbought":
            sell_triggers.append(f"Sell if RSI drops below 50 (momentum failure). Buy on pullback to RSI 40-50 zone.")
        elif technical.rsi_regime in ("oversold", "neutral_bearish"):
            buy_triggers.append(f"Watch for RSI crossing above 50 (momentum reversal confirmation).")
        if technical.ma_alignment == "bullish":
            buy_triggers.append("Trend is up — buy on pullbacks to rising MA support (SMA20 or SMA50).")
        elif technical.ma_alignment == "bearish":
            sell_triggers.append("Trend is down — avoid longs until MA stack realigns bullishly.")

    # Fundamental triggers
    if fundamental:
        if fundamental.revenue_growth_yoy is not None and fundamental.revenue_growth_yoy < 3:
            buy_triggers.append("Need next quarter revenue growth to accelerate above 3% YoY to confirm thesis.")
        if fundamental.pe_ratio and fundamental.pe_ratio > 30:
            sell_triggers.append("Premium P/E requires consistent earnings beats to sustain. Miss → re-rate lower.")

    # Earnings triggers
    if earnings:
        if earnings.last_surprise_pct is not None and earnings.last_surprise_pct < 0:
            buy_triggers.append(f"Become constructive after next earnings beat > 3%.")
        elif earnings.last_surprise_pct is not None and earnings.last_surprise_pct > 10:
            sell_triggers.append("Watch for deceleration in earnings surprise — tough comps ahead.")

    # Sentiment triggers
    if sentiment:
        if sentiment.insider_status == "selling":
            sell_triggers.append("Insider selling is a caution signal. Wait for insider buying or at least neutral before initiating.")
        if sentiment.short_interest_pct is not None and sentiment.short_interest_pct > 15:
            buy_triggers.append("High short interest + improving fundamentals = potential squeeze catalyst.")

    # ── 6. Calculate entry zone, stop, targets ──
    entry_low = None
    entry_high = None
    stop_loss = None
    targets: list[float] = []
    rr = None

    if price and price > 0:
        close = price
        atr = None
        if tv_data:
            atr = tv_data.get("ATR") or tv_data.get("atr")

        if risk and risk.suggested_stop_pct > 0:
            stop_pct = risk.suggested_stop_pct / 100
        elif atr:
            # Fallback: 2x ATR from price
            stop_pct = (atr * 2) / close if close and atr else 0.05
        else:
            stop_pct = 0.05

        stop_loss = round(close * (1 - max(stop_pct, 0.02)), 2)

        # Entry zone: dynamic adjustment based on MA proximity and price position.
        # If price is near MA support, the zone includes current price.
        # If price is extended above MAs, suggest pullback entry only.
        # This prevents stale "buy at current" entries when the stock has already run.
        if action in ("STRONG BUY", "BUY", "ACCUMULATE", "WATCH"):
            sma20 = tv_data.get("SMA20") if tv_data else None
            sma50 = tv_data.get("SMA50") if tv_data else None
            nearest_ma = None
            for ma in [sma20, sma50]:
                if ma and ma > 0:
                    if nearest_ma is None or abs(close - ma) < abs(close - nearest_ma):
                        nearest_ma = ma
            
            price_vs_ma_pct = ((close / nearest_ma) - 1) * 100 if nearest_ma else 0
            
            # Check for RSI overbought
            is_overbought = technical and technical.rsi_regime in ("overbought", "overbought_warning")
            
            if is_overbought:
                # Overbought — always suggest a pullback
                drawdown_target = stop_pct * 1.5
                entry_low = round(close * (1 - drawdown_target), 2)
                entry_high = round(close, 2)
            elif nearest_ma and price_vs_ma_pct > 5:
                # Extended above nearest MA — wait for pullback to MA
                pullback_target = max(stop_pct * 1.5, price_vs_ma_pct * 0.5 / 100)
                entry_low = round(close * (1 - pullback_target), 2)
                entry_high = round(close * (1 - price_vs_ma_pct * 0.3 / 100), 2)
                if entry_low > round(nearest_ma * 0.98, 2):
                    entry_low = round(nearest_ma * 0.98, 2)
            elif nearest_ma and abs(price_vs_ma_pct) < 3:
                # Near MA support — current price is valid entry
                # Zone width: 0.5x ATR (min 1.5% price range for tight-range stocks)
                entry_width = max(technical.atr_pct / 100 * 0.5 if technical and technical.atr_pct else 0.015, 0.015)
                entry_low = round(close * (1 - entry_width), 2)
                entry_high = round(close * (1 + entry_width * 0.5), 2)
            else:
                # Default zone — ATR-adaptive width (min 1.5% for low-vol stocks)
                entry_width = max(technical.atr_pct / 100 * 0.5 if technical and technical.atr_pct else 0.015, 0.015)
                entry_low = round(close * (1 - entry_width), 2)
                entry_high = round(close * (1 + entry_width * 0.5), 2)

        # Targets: FROM STRUCTURE (1H source fix)
        if stop_loss > 0:
            # Generate structural targets from swing highs and key resistance levels
            atr_value = technical.atr_pct * close / 100 if technical and technical.atr_pct else None
            structural_targets = _get_structural_targets_long(technical, tv_data, close, [], atr=atr_value)
            targets = structural_targets
            # Measure R:R from actual plan geometry (zone midpoint -> last target over real risk)
            rr = _geometric_rr_long(entry_low if entry_low is not None else entry_high if entry_high is not None else close, entry_high if entry_high is not None else entry_low if entry_low is not None else close, stop_loss, targets)

    # ── 7. Verdict Consistency Cross-check ──
    # AVOID/REDUCE/HOLD should never have trading levels — contradictory signals.
    # (HOLD previously leaked stop/targets computed below with no entry zone,
    # emitting sub-2R plans that bypassed geometry invariants.)
    if action in ("AVOID", "REDUCE", "HOLD"):
        entry_low = None
        entry_high = None
        stop_loss = None
        targets = []
        rr = None
        position_size = 0.0
        buy_triggers = []
    else:
        position_size = risk.suggested_position_size_pct if risk else 0

    # Conviction-based position size caps: lower conviction = smaller max position
    # This prevents taking large positions on low-conviction setups
    # Caps are generous at reasonable conviction levels; only very low conviction gets restrictive
    conviction_caps = {
        1: 10.0, 2: 10.0, 3: 10.0, 4: 12.0, 5: 15.0,
        6: 18.0, 7: 20.0, 8: 22.0, 9: 25.0, 10: 25.0
    }
    if conviction in conviction_caps:
        cap = conviction_caps[conviction]
        if position_size > cap:
            all_findings.append(f"⚠️ Position size {position_size:.1f}% capped to {cap}% (conviction {conviction}/10)")
            position_size = cap

    # Meme/retail stock position cap: elevated short interest + high beta
    # + bearish technicals = dangerous combination for retail-driven volatility.
    # Detected stocks get capped at 5% regardless of what the risk model suggests.
    if position_size > 5.0 and action not in ("AVOID", "REDUCE"):
        is_meme_candidate = (
            sentiment is not None
            and sentiment.short_interest_pct is not None and sentiment.short_interest_pct > 10
            and sentiment.beta is not None and sentiment.beta > 1.5
        )
        has_bearish_technicals = (
            technical is not None
            and technical.ma_alignment == "bearish"
        )
        has_negative_margins = (
            fundamental is not None
            and fundamental.profit_margin is not None and fundamental.profit_margin < -5
        )
        if is_meme_candidate and (has_bearish_technicals or has_negative_margins):
            position_size = min(position_size, 5.0)

    # BUY/ACCUMULATE should have minimum conviction of 3
    if action in ("BUY", "ACCUMULATE") and conviction < 3:
        conviction = 3

    # ── Conviction Calibration ──
    # AVOID/REDUCE: cap at 8 — no automated system should express c:9 or c:10
    # conviction on a bearish call. Reserve 9-10 for near-certain BUY setups.
    if action in ("AVOID", "REDUCE"):
        conviction = min(conviction, 8)

    # BUY/ACCUMULATE: cap at 9 for BUY (allow high-conviction), 8 for
    # ACCUMULATE on speculative/pre-profit small caps. D-44: split the cap
    # so a top-quality BUY can reach conviction=9 while a speculative
    # ACCUMULATE is still capped at 8.
    _is_speculative_smallcap = False
    if action in ("BUY", "ACCUMULATE") and fundamental:
        mcap = fundamental.market_cap or 0
        is_pre_profit = fundamental.pe_ratio is None or fundamental.pe_ratio < 0
        _is_speculative_smallcap = mcap < 1_000_000_000 and is_pre_profit
        if _is_speculative_smallcap:
            conviction = min(conviction, 8)
    if action == "BUY" and not _is_speculative_smallcap:
        # Allow up to 9 for non-speculative BUY setups
        conviction = min(conviction, 9)

    # ── 9. Generate thesis (early, for treasury caveat) ──
    thesis = _generate_thesis(action, weighted_score, modules, dealbreakers, regime)

    # ── INVARIANT 1 & 2: Plan geometry enforcement ───────────────────────
    # Runs BEFORE breakout recalibration so WATCH→ACCUMULATE promotions
    # still receive the conviction floor.
    action, entry_low, entry_high, stop_loss, targets, rr, conviction, dealbreakers, all_findings, entry_basis, structural_stop_level, structural_target_levels, plan_rejection = _enforce_plan_geometry_invariants(
        action=action,
        entry_low=entry_low,
        entry_high=entry_high,
        stop_loss=stop_loss,
        targets=targets,
        rr=rr,
        technical=technical,
        tv_data=tv_data,
        price=price,
        conviction=conviction,
        dealbreakers=dealbreakers,
        all_findings=all_findings,
        prefer_ma_anchors=is_treasury_asset,
        setup_family=setup_family,
    )

    # ── INVARIANT 3: Conviction recalibration for breakout rvol ──────────
    conviction = _recalibrate_conviction_for_breakout(conviction, technical, tv_data, action)

    # ── TREASURY PATH: Apply caps and caveat for treasury_asset ──────────
    is_treasury_asset = fundamental is not None and fundamental.asset_category == "treasury_asset"
    if is_treasury_asset and action in ("BUY", "ACCUMULATE", "STRONG BUY"):
        # Conviction capped at 6
        if conviction > 6:
            conviction = 6
            all_findings.append("🔧 Treasury asset: conviction capped at 6")
        # Position size capped at 3%
        if position_size > 3.0:
            position_size = 3.0
            all_findings.append("🔧 Treasury asset: position size capped at 3%")
        # Append NAV-framework caveat to thesis/findings
        nav_caveat = "value tracks reserve asset NAV; GAAP EPS/margins not applicable"
        if nav_caveat not in thesis:
            thesis = thesis + " " + nav_caveat if thesis else nav_caveat
        dealbreakers.append(f"📌 NAV framework: {nav_caveat}")
        all_findings.append(f"📌 NAV framework: {nav_caveat}")

    # ── 8. Generate trade plan ──
    trade_plan = _generate_trade_plan(
        action=action,
        conviction=conviction,
        technical=technical,
        fundamental=fundamental,
        risk=risk,
        price=price,
        entry_low=entry_low,
        entry_high=entry_high,
        stop_loss=stop_loss,
        targets=targets,
        rr=rr,
        position_size=position_size,
        technical_weekly=technical_weekly,
        chart_reading=technical.chart_reading if technical else None,
        entry_basis=entry_basis,
        structural_stop_level=structural_stop_level,
        structural_target_levels=structural_target_levels,
    )

    # ── Bundle A (D-77): ATR provenance + family management plan ─────────
    # ATR is the trail distance at entry; when it is missing the simulator
    # falls back to 2 x initial risk. The scale-out plan is re-anchored to the
    # selected target prices and family fractions — the legacy R-multiple plan
    # was computed and then discarded (P1-8).
    atr_at_entry: float | None = None
    if tv_data:
        try:
            raw_atr = float(tv_data.get("ATR") or tv_data.get("atr") or 0)
        except (TypeError, ValueError):
            raw_atr = 0.0
        if raw_atr > 0 and isfinite(raw_atr):
            atr_at_entry = round(raw_atr, 4)
    if atr_at_entry is None and technical and technical.atr_pct and price and price > 0:
        atr_at_entry = round(technical.atr_pct / 100.0 * price, 4)

    if setup_family is not None and trade_plan is not None:
        policy = exit_policy_mod.policy_for(setup_family)
        trade_plan.setup_family = policy.family
        trade_plan.atr_at_entry = atr_at_entry
        trade_plan.max_hold_days = policy.time_stop_days
        trade_plan.move_to_breakeven_at_r = policy.breakeven_at_r or 0.0
        if policy.trail_atr_multiple is not None:
            trade_plan.trail_type = "atr"
            trade_plan.trail_value = policy.trail_atr_multiple
            trade_plan.trail_activation_r = rr if rr is not None else 1.0
        else:
            trade_plan.trail_type = "none"
            trade_plan.trail_value = 0.0
            trade_plan.trail_activation_r = 0.0

        if targets and entry_low is not None and stop_loss is not None:
            risk = entry_low - stop_loss
            if risk > 0:
                legs: list[dict[str, Any]] = []
                for index, fraction, label in (
                    (0, policy.t1_fraction, "T1"),
                    (1, policy.t2_fraction, "T2"),
                ):
                    if fraction <= 0 or index >= len(targets):
                        continue
                    level = targets[index]
                    legs.append({
                        "target": label,
                        "target_price": level,
                        "r_multiple": round((level - entry_low) / risk, 2),
                        "position_fraction": round(fraction, 4),
                        "size_pct": round(position_size * fraction, 2),
                        "reason": f"Take {fraction:.0%} at {label} {level:.2f}",
                    })
                runner_fraction = 1.0 - sum(
                    leg["position_fraction"] for leg in legs
                )
                if runner_fraction > 1e-9:
                    trail_note = (
                        f"trail {policy.trail_atr_multiple:g}xATR after T1"
                        if policy.trail_atr_multiple is not None
                        else "time stop only"
                    )
                    legs.append({
                        "target": "runner",
                        "target_price": None,
                        "r_multiple": None,
                        "position_fraction": round(runner_fraction, 4),
                        "size_pct": round(position_size * runner_fraction, 2),
                        "reason": f"Keep {runner_fraction:.0%} as runner — {trail_note}",
                    })
                trade_plan.scale_out = legs
                trade_plan.notes.append(
                    f"Bundle A {policy.family} exits: "
                    + ", ".join(
                        f"{leg['position_fraction']:.0%} {leg['target']}"
                        for leg in legs
                    )
                    + f"; breakeven +{policy.breakeven_at_r or 0:g}R; "
                    + f"time stop {policy.time_stop_days}d"
                )

    # ── D-44: binary risk detection (G14) ─────────────────────────────
    # If the ticker reports earnings within the next 5 trading days, cap
    # conviction at 5 and emit a dealbreaker. Uses the existing earnings
    # analysis from the orchestrator (days_until_earnings is already
    # populated by earnings.py line 107).
    binary_risk = False
    earnings_date_str = None
    if earnings and earnings.days_until_earnings is not None:
        if 0 <= earnings.days_until_earnings <= 5:
            binary_risk = True
            earnings_date_str = earnings.next_earnings_date
            conviction = min(conviction, 5)
            dealbreakers = list(dealbreakers) + [
                f"Earnings in {earnings.days_until_earnings}d ({earnings.next_earnings_date or 'soon'}) — binary event risk"
            ]
            all_findings = list(all_findings) + [
                f"⚠️ Binary risk: earnings in {earnings.days_until_earnings}d — size down through the print"
            ]

    # P3-1 B: apply macro before gate so gate evaluates final post-macro geometry.
    macro_notes: list[str] = []
    macro_size_multiplier = 1.0
    if macro_regime:
        try:
            from backend.app.domain.ticker_analysis.macro_overlay import (
                action_to_score, apply_macro_adjustment, get_macro_adjustment,
            )
            macro_weighted = action_to_score(action)
            provisional = AnalysisVerdict(
                action=action,
                conviction=conviction,
                entry_zone_low=entry_low,
                entry_zone_high=entry_high,
                stop_loss=stop_loss,
                targets=targets,
                risk_reward=rr,
                position_size_pct=position_size,
                trade_plan=trade_plan,
                dealbreakers=list(dealbreakers),
                key_red_flags=dealbreakers + [f for f in all_red_flags if f not in dealbreakers][:5],
                buy_triggers=buy_triggers[:3],
                sell_triggers=sell_triggers[:3],
                thesis=thesis,
                gate=None,
                binary_risk=binary_risk,
                earnings_date=earnings_date_str,
                entry_basis=entry_basis,
                structural_stop_level=structural_stop_level,
                structural_target_levels=structural_target_levels,
                plan_rejection=plan_rejection,
                macro_size_multiplier=1.0,
            )
            adjustment = get_macro_adjustment(
                vix=float(macro_regime.get("vix", 20.0)),
                composite_score=float(macro_regime.get("composite_score", 50.0)),
                risk_appetite_score=float(macro_regime.get("risk_appetite_score", 50.0)),
                sector_breadth_pct=float(macro_regime.get("sector_breadth_pct", 50.0)),
                safe_haven_score=float(macro_regime.get("safe_haven_score", 50.0)),
                weighted_score=macro_weighted,
                verdict=provisional,
            )
            provisional = apply_macro_adjustment(provisional, adjustment)
            action = provisional.action
            conviction = provisional.conviction
            entry_low = provisional.entry_zone_low
            entry_high = provisional.entry_zone_high
            stop_loss = provisional.stop_loss
            targets = list(provisional.targets or [])
            rr = provisional.risk_reward
            position_size = provisional.position_size_pct
            trade_plan = provisional.trade_plan
            thesis = provisional.thesis
            dealbreakers = list(provisional.dealbreakers or [])
            macro_notes = list(adjustment.notes or [])
            macro_size_multiplier = float(getattr(provisional, "macro_size_multiplier", 1.0) or 1.0)
            # keep key flags and plan provenance in sync with macro changes
            all_red_flags = list(provisional.key_red_flags or all_red_flags)
            entry_basis = provisional.entry_basis
            structural_stop_level = provisional.structural_stop_level
            structural_target_levels = list(provisional.structural_target_levels or [])
            plan_rejection = provisional.plan_rejection
        except Exception:
            macro_notes = []

    # Compute gate
    from backend.app.domain.workflow.gate import evaluate_gate, build_gate_input

    # Extract positioning data from sentiment and options_flow
    short_interest_pct = sentiment.short_interest_pct if sentiment else None
    institutional_ownership = sentiment.institutional_ownership if sentiment else None
    options_flow_bias = options_flow.get("bias") if options_flow else None

    # D-90: the half-size D1 tier requires the ladder to come from the verdict's
    # structural target provenance, not a manufactured or heuristic T2.
    structural_targets_for_gate = bool(
        structural_target_levels
        and len(targets) >= 2
        and all(t in structural_target_levels for t in targets[:2])
    )

    gate_input = build_gate_input(
        symbol="",
        avg_daily_volume_usd=tv_data.get("avg_daily_volume_usd_calc") if tv_data else None,
        volume_ratio=tv_data.get("relative_volume_10d_calc") if tv_data else None,
        daily_trend=technical.ma_alignment if technical else None,
        weekly_trend=technical_weekly.ma_alignment if technical_weekly else None,
        price=price,
        entry_low=entry_low,
        entry_high=entry_high,
        stop_loss=stop_loss,
        targets=targets,
        risk_reward=rr,
        conviction=conviction,
        catalyst_bias=tv_data.get("catalyst_bias_direction") if tv_data else None,
        sector="",
        entry_type="initial",
        position_size_pct=position_size,
        open_positions=[],
        max_stop_distance_pct=10.0,  # 5b ceiling on entry-to-stop distance (D-8)
        short_interest_pct=short_interest_pct,
        institutional_ownership=institutional_ownership,
        options_flow=options_flow_bias,
        setup_family=setup_family,
        structural_targets=structural_targets_for_gate,
    )
    gate_result = evaluate_gate(gate_input)

    verdict = AnalysisVerdict(
        action=action,
        conviction=conviction,
        entry_zone_low=entry_low,
        entry_zone_high=entry_high,
        stop_loss=stop_loss,
        targets=targets,
        risk_reward=rr,
        position_size_pct=position_size,
        trade_plan=trade_plan,
        dealbreakers=list(dealbreakers),
        key_red_flags=dealbreakers + [f for f in all_red_flags if f not in dealbreakers][:5],
        buy_triggers=buy_triggers[:3],
        sell_triggers=sell_triggers[:3],
        thesis=thesis,
        gate=gate_result,
        binary_risk=binary_risk,
        earnings_date=earnings_date_str,
        entry_basis=entry_basis,
        structural_stop_level=structural_stop_level,
        structural_target_levels=structural_target_levels,
        plan_rejection=plan_rejection,
        macro_size_multiplier=macro_size_multiplier,
    )
    return verdict


def _generate_trade_plan(
    action: str,
    conviction: int,
    technical: TechnicalAnalysis | None,
    fundamental: FundamentalAnalysis | None,
    risk: RiskAssessment | None,
    price: float | None,
    entry_low: float | None,
    entry_high: float | None,
    stop_loss: float | None,
    targets: list[float],
    rr: float | None,
    position_size: float,
    technical_weekly: TechnicalAnalysis | None = None,
    chart_reading: ChartReadingAnalysis | None = None,
    entry_basis: float | None = None,
    structural_stop_level: float | None = None,
    structural_target_levels: list[float] | None = None,
) -> TradePlan | None:
    """Generate a dynamic trade management plan based on setup quality and market structure.
    
    Enhanced with MTF confluence data from chart_reading for:
    - Entry zones from 4H OB/FVG
    - Invalidation levels
    - Conflict warnings
    """
    if action in ("AVOID", "REDUCE", "HOLD") or not price:
        return None
    
    plan = TradePlan()
    
    # Set provenance fields (1H source fix)
    plan.entry_basis = entry_basis
    plan.structural_stop_level = structural_stop_level
    plan.structural_target_levels = structural_target_levels or []
    
    # Extract MTF confluence data if available
    mtf = chart_reading.mtf_confluence if chart_reading else None
    mtf_bias = mtf.get("overall_bias") if mtf else None
    mtf_conflicts = mtf.get("conflicts", []) if mtf else []
    mtf_entry_zones = mtf.get("entry_zones", []) if mtf else []
    mtf_invalidation = mtf.get("invalidation_level") if mtf else None
    
    # Determine ATR for trailing
    atr_mult = 2.0
    if risk and risk.suggested_stop_pct > 0:
        atr_mult = 2.0  # Default 2x ATR
    
    # Scale-in plan: Use MTF entry zones if available, otherwise fallback
    if entry_low and entry_high:
        plan.scale_in = [
            {"price": entry_high, "size_pct": round(position_size * 0.5, 1), "reason": "Initial entry at upper zone"},
            {"price": round(entry_low + (entry_high - entry_low) * 0.3, 2), "size_pct": round(position_size * 0.3, 1), "reason": "Add on pullback to lower zone"},
            {"price": entry_low, "size_pct": round(position_size * 0.2, 1), "reason": "Final add at lower zone"},
        ]
    elif mtf_entry_zones:
        # Use MTF entry zones for scale-in
        for i, zone in enumerate(mtf_entry_zones[:3]):
            plan.scale_in.append({
                "price": zone.get("price", price),
                "size_pct": round(position_size * (0.5 - i * 0.15), 1),
                "reason": f"MTF {zone.get('timeframe', '4h')} {zone.get('type', 'OB')} entry"
            })
    
    # Scale-out plan based on R:R
    if rr and rr > 0:
        mid_r = max(round(1.0 + (rr - 1.0) * 0.5, 1), 1.1)
        plan.scale_out = [
            {"r_multiple": 1.0, "size_pct": round(position_size * 0.3, 1), "reason": "Take 30% at 1R — secure base and move stop to breakeven"},
            {"r_multiple": mid_r, "size_pct": round(position_size * 0.3, 1), "reason": f"Take 30% at {mid_r}R — intermediate target"},
            {"r_multiple": rr, "size_pct": round(position_size * 0.4, 1), "reason": f"Final 40% at full target ({rr}R)"},
        ]
    
    # MTF Confluence conflict warnings
    if mtf_conflicts:
        for conflict in mtf_conflicts:
            plan.notes.append(f"⚠️ MTF Conflict: {conflict}")
    
    # Trailing stop configuration - enhanced with MTF invalidation
    if technical and technical.ma_alignment == "bullish":
        plan.trail_type = "structure"
        plan.trail_value = 1.0
        plan.trail_activation_r = 1.0
        plan.notes.append("Trail below rising SMA20/SMA50 structure")
    elif risk and risk.volatility_regime == "high":
        plan.trail_type = "atr"
        plan.trail_value = 2.5
        plan.trail_activation_r = 1.5
        plan.notes.append("Wide ATR trail for high volatility")
    else:
        plan.trail_type = "atr"
        plan.trail_value = 2.0
        plan.trail_activation_r = 1.0
    
    # Use MTF invalidation level for stop management if available
    if mtf_invalidation and stop_loss:
        plan.notes.append(f"MTF invalidation level: {mtf_invalidation:.2f} (thesis invalid if breached)")
    
    # Breakeven rule
    plan.move_to_breakeven_at_r = 1.0
    plan.notes.append("Move stop to breakeven at 1R")
    
    # Time-based exit
    if technical and technical.ma_alignment == "bearish":
        plan.max_hold_days = 20
        plan.notes.append("Counter-trend: max 20-day hold")
    elif fundamental and fundamental.lifecycle_stage in ("development", "clinical_stage"):
        plan.max_hold_days = 60
        plan.notes.append("Development stage: catalyst-driven, max 60-day hold")
    elif action in ("BUY", "ACCUMULATE", "STRONG BUY"):
        plan.max_hold_days = 30
        plan.notes.append("Swing trade: max 30-day hold — re-evaluate thesis at expiry")
    
    # Risk caps
    plan.max_position_pct = min(10.0, position_size * 1.5)
    plan.daily_loss_limit_pct = 2.0
    
    # Conviction-based notes
    if conviction >= 8:
        plan.notes.append("High conviction — full position justified")
    elif conviction >= 5:
        plan.notes.append("Moderate conviction — standard position")
    else:
        plan.notes.append("Low conviction — reduced position")
    
    # Structure-based trailing (enhanced with chart reading data)
    if technical and technical.key_support:
        plan.trail_type = "structure"
        plan.trail_value = 0.0
        plan.notes.append(f"Trail below key support at {technical.key_support[0]:.2f}")
    
    # Add MTF entry zones to notes
    if mtf_entry_zones:
        for zone in mtf_entry_zones:
            plan.notes.append(f"MTF Entry Zone ({zone.get('timeframe','4h')} {zone.get('type','OB')}): {zone.get('zone_low',0):.2f}-{zone.get('zone_high',0):.2f}")
    
    return plan


def _generate_thesis(
    action: str,
    score: float,
    modules: list[tuple[str, float, list[str]]],
    dealbreakers: list[str],
    regime: str | None,
) -> str:
    """Generate a concise one-paragraph thesis from all evidence."""
    parts: list[str] = []

    # Beginner-friendly score phrasing: -1..+1 → plain-language strength word
    # plus the raw number for transparency.
    def _score_phrase(s: float) -> str:
        if s >= 0.55: return "strongly bullish"
        if s >= 0.20: return "moderately bullish"
        if s > -0.10: return "neutral"
        if s > -0.40: return "moderately bearish"
        return "strongly bearish"

    if action == "BUY":
        parts.append(f"Bullish setup — signals lean {_score_phrase(score)} (score {score:+.2f} on our −1 to +1 scale).")
    elif action == "ACCUMULATE":
        parts.append(f"Moderately bullish (score {score:+.2f}). Build position gradually on pullbacks — dips toward support, not drops below it.")
    elif action == "AVOID":
        parts.append(f"Bearish outlook (score {score:+.2f}). Avoid until conditions improve.")
    elif action == "REDUCE":
        parts.append(f"Moderately bearish (score {score:+.2f}). Reduce position size or tighten stops.")
    elif action == "WATCH":
        parts.append(f"Mixed signals (score {score:+.2f}). Waiting for the setup to develop before acting.")
    else:
        parts.append(f"Neutral outlook (score {score:+.2f}). No strong directional edge either way.")

    # Top positive signal
    pos_findings = [f for _, _, flist in modules for f in flist if f.startswith("✅") or f.startswith("💰")]
    neg_findings = [f for _, _, flist in modules for f in flist if f.startswith("🚨") or f.startswith("⚠️")]

    if pos_findings:
        parts.append(f"Bull case: {pos_findings[0][2:] if pos_findings[0].startswith(('✅ ', '💰 ')) else pos_findings[0]}.")
    if neg_findings and action in ("WATCH", "AVOID", "HOLD"):
        parts.append(f"Bear case: {neg_findings[0][2:] if neg_findings[0].startswith(('🚨 ', '⚠️ ')) else neg_findings[0]}.")

    # Promote dividend yield to bull case when it's the strongest signal
    if action in ("WATCH", "HOLD") and pos_findings:
        div_findings = [f for f in pos_findings if "dividend" in f.lower()]
        non_div_pos = [f for f in pos_findings if "dividend" not in f.lower()]
        if div_findings and not any("margin" in f.lower() or "growth" in f.lower() for f in non_div_pos):
            # If the only positives are dividend-related, lead with that
            pass  # Will naturally use dividend finding since it's the first/only positive

    if regime:
        parts.append(f"Market regime: {regime.replace('_', ' ').title()}.")

    if dealbreakers:
        parts.append(f"⚠️ Dealbreaker: {dealbreakers[0]}")

    return " ".join(parts)
