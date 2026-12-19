# TV Screener Models — Pydantic models for TV Screener API
"""
Request/Response models for TV Screener endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


@dataclass
class TVDiscoveryResult:
    """Result from TradingView Screener discovery phase."""
    screen_name: str
    total_matches: int
    tickers: list[str]
    execution_ms: int
    raw_data: Any  # pd.DataFrame with all TV columns
    timeframe: str
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class ScoredTicker:
    """Ticker with confluence score from TV data."""
    symbol: str
    tv_data: dict[str, Any]
    confluence: 'ConfluenceScore'


@dataclass
class ConfluenceScore:
    total: int
    breakdown: dict[str, int]
    entry: float
    stop_loss: float
    targets: list[float]
    risk_reward: float
    rating: str
    rationale: list[str] | None = None


# =========================================================================
# Pydantic Models for API
# =========================================================================

class TVScreenRequest(BaseModel):
    """Request for TV Screener discovery.

    `config` can be a dict (inline ScreenConfig) or a string (template name).
    `enrich_with_catalysts` (D-47 PR 1) runs the 5 D-46 catalyst signals
    (sector RS, post-earnings drift, analyst revision, insider cluster,
    options flow) on each result. Off by default because it adds 5-10s
    per result; turn on for the morning-ritual screen.
    """
    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] | str
    limit: int = Field(default=500, ge=1, le=2000)
    multi_timeframe: bool = False
    enrich_with_catalysts: bool = False
    # When enrich_with_catalysts=True, also filter to symbols that have
    # at least this many catalyst signals firing (1-5). Default 0 = no filter.
    min_confluence: int = Field(default=0, ge=0, le=5)


class EliteEnrichment(BaseModel):
    """Elite signal enrichment data from post-TV processing."""
    model_config = ConfigDict(extra="forbid")

    rs_rating: int = 50
    inst_quality: int = 50
    signal_conviction: str = "low"
    wyckoff_phase: str | None = None
    factor_conflicts: list[str] = Field(default_factory=list)


class VerdictResponse(BaseModel):
    """Plain-English second opinion for one screened ticker.

    Helps a beginner understand *why* a candidate is (or isn't) a clean swing
    entry without reading the cryptic proxy columns. `action` uses the same
    vocabulary as the ticker page / Morning Brief so it never contradicts them.
    """
    model_config = ConfigDict(extra="forbid")

    action: str   # STRONG_BUY / BUY / ACCUMULATE / WATCH / AVOID
    tone: str     # positive / caution / negative (drives UI color)
    summary: str  # one plain-English sentence
    reasons: list[str] = Field(default_factory=list)  # 1-3 plain-English bullets


class ScoredTickerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    score: int
    breakdown: dict[str, int]
    entry: float
    stop_loss: float
    targets: list[float]
    risk_reward: float
    rating: str
    rationale: list[str] | None = None
    tv_data: dict[str, Any]
    elite: EliteEnrichment | None = None
    probable_fund: bool = False  # Heuristic flag: TV data suggests this is an ETF/CEF/fund
    probable_fund_reason: str | None = None  # Why we think it's a fund
    verdict: VerdictResponse | None = None  # Plain-English second opinion
    # D-44: G14 (Gap 1) — earnings binary risk flag (screener path only).
    # True if this ticker reports earnings within the next 5 trading days,
    # based on the hand-curated earnings_calendar.json. Populated by
    # _build_scored_response in tv_screener.py via the earnings_filter helper.
    binary_risk: bool = False
    # D-44: ISO date of the imminent earnings event (when binary_risk=True).
    earnings_date: str | None = None
    # D-47 PR 1: catalyst signal enrichment — the 5 D-46 signals
    # (sector RS, post-earnings drift, analyst revision, insider cluster,
    # options flow) computed per-ticker. confluence_count tells the
    # user how many signals are firing — 3+ is "high confluence."
    catalyst_signals: dict[str, Any] | None = None
    catalyst_confluence_count: int = 0
    catalyst_summary: str | None = None


class TVScreenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screen_name: str
    total_matches: int
    execution_ms: int
    timeframe: str
    fetched_at: str  # ISO datetime for freshness badge
    results: list[ScoredTickerResponse]


class DeepAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    timeframe: str = "1D"
    # D-89 follow-up: deep-analysis backtest is disabled. Explicit True is
    # rejected (410) by the API router so the legacy engine cannot run.
    include_backtest: bool = False
    include_risk: bool = True
    tv_data: dict[str, Any] | None = None  # Fallback data from TV screener row


class DeepAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str
    timeframe: str
    tv_discovery: dict[str, Any]
    confluence: Optional[dict[str, Any]] = None
    backtest: Optional[dict[str, Any]] = None
    risk: Optional[dict[str, Any]] = None
    execution_ms: int


# =========================================================================
# Helpers
# =========================================================================

def dict_to_screen_config(data: dict[str, Any]) -> Any:
    """Convert API request dict to ScreenConfig.

    Lazy-imports configs to avoid pulling in FastAPI dependencies at import time.
    """
    from backend.app.infrastructure.screener.configs import FilterRule, ScreenConfig, UniverseConfig

    filters = []
    for flt in data.get("filters", []):
        filters.append(FilterRule(
            category=flt.get("category", ""),
            indicator=flt.get("indicator", ""),
            params=flt.get("params", {}),
            operator=flt.get("operator", "gt"),
            timeframe=flt.get("timeframe", "1D"),
            negate=flt.get("negate", False),
            compare_timeframe=flt.get("compare_timeframe"),
        ))

    universe_data = data.get("universe")
    if universe_data:
        universe = UniverseConfig(**universe_data)
    else:
        universe = UniverseConfig()

    return ScreenConfig(
        name=data.get("name", "Custom Screen"),
        description=data.get("description", ""),
        asset_classes=data.get("asset_classes", ["equities"]),
        timeframes=data.get("timeframes", ["1D"]),
        filters=filters,
        universe=universe,
        limit=data.get("limit", 500),
    )