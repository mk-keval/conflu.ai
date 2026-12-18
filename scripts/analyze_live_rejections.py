"""Read-only T+1 counterfactual for live rejection evidence.

The journal stores why a candidate was refused, but not what the next session
actually did. This script pairs each rejection with the first daily bar after
``date_seen`` and measures the entry gap and forward excursion from the *planned*
entry in the rejection note. It never writes to ``data/paper_trades.db`` and the
result is analysis only — a limit order that was never submitted cannot be
assumed to have filled.

Usage:
  python scripts/analyze_live_rejections.py --out docs/backtests/live_rejection_counterfactual_<date>.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import subprocess
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = REPO_ROOT / "data" / "paper_trades.db"
ENTRY_RE = re.compile(r"\bentry=([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")
STOP_RE = re.compile(r"\bstop=([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")
FORWARD_BARS = 20


def _bucket(reason: str, action: str) -> str:
    low = reason.lower()
    if "no structural objective" in low or ("plan rejected" in low and "no objective" in low):
        return "plan_no_objective"
    if "target too far" in low:
        return "target_too_far"
    if "target too close" in low:
        return "target_too_close"
    if "near-term catalyst" in low:
        return "catalyst"
    if "stop distance" in low:
        return "stop_ceiling"
    if "below entry" in low:
        return "inverted_stop"
    if "below the bar" in low:
        return "low_conviction"
    if "no gate attached" in low:
        return "no_gate"
    if "entry must be finite" in low and action not in ("BUY", "ACCUMULATE", "STRONG BUY"):
        return "non_actionable_sizing"
    return "other"


def _number(pattern: re.Pattern[str], text: str) -> float | None:
    match = pattern.search(text or "")
    if not match:
        return None
    value = float(match.group(1))
    return value if math.isfinite(value) and value > 0 else None


def load_rejections(db: Path) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute("SELECT * FROM rejections ORDER BY id")]
    finally:
        con.close()


def fetch_bars(symbols: list[str], start: str, end: str, cache: Path | None) -> dict[str, pd.DataFrame]:
    if cache and cache.exists():
        return pd.read_pickle(cache)
    frames: dict[str, pd.DataFrame] = {}
    symbols = sorted(set(symbols))
    for i in range(0, len(symbols), 40):
        chunk = symbols[i:i + 40]
        raw = yf.download(
            chunk, start=start, end=end, interval="1d",
            auto_adjust=False, progress=False, threads=True, group_by="ticker",
        )
        if raw.empty:
            continue
        multi = isinstance(raw.columns, pd.MultiIndex)
        for symbol in chunk:
            frame = raw.xs(symbol, axis=1, level=0) if multi else raw.copy()
            if frame.empty:
                continue
            frame = frame.rename(columns=lambda c: str(c).lower())
            frame.index = pd.to_datetime(frame.index).tz_localize(None).normalize()
            frame = frame[~frame.index.duplicated(keep="last")]
            frames[symbol] = frame[["open", "high", "low", "close"]].dropna(how="all")
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        pd.to_pickle(frames, cache)
    return frames


def _stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "positive_pct": None}
    series = pd.Series(values, dtype=float)
    return {
        "n": len(series),
        "mean": round(float(series.mean()), 4),
        "median": round(float(series.median()), 4),
        "positive_pct": round(float((series > 0).mean()) * 100.0, 2),
    }


def analyze(db: Path, cache: Path | None) -> dict[str, Any]:
    rows = load_rejections(db)
    first = min(str(r["date_seen"]) for r in rows)
    last = max(str(r["date_seen"]) for r in rows)
    start = (datetime.fromisoformat(first) - timedelta(days=7)).date().isoformat()
    end = (datetime.fromisoformat(last) + timedelta(days=45)).date().isoformat()
    symbols = [str(r["symbol"]).strip().upper() for r in rows if r["symbol"]]
    frames = fetch_bars(symbols, start, end, cache)

    details: list[dict[str, Any]] = []
    by_bucket: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        symbol = str(row["symbol"]).strip().upper()
        notes = row["notes"] or ""
        entry = _number(ENTRY_RE, notes)
        stop = _number(STOP_RE, notes)
        bucket = _bucket(str(row["reason"] or ""), str(row["action"] or ""))
        detail: dict[str, Any] = {
            "id": row["id"],
            "date_seen": row["date_seen"],
            "symbol": symbol,
            "action": row["action"],
            "bucket": bucket,
            "reason": row["reason"],
            "planned_entry": entry,
            "planned_stop": stop,
        }
        frame = frames.get(symbol)
        if frame is not None and entry is not None:
            signal = pd.Timestamp(row["date_seen"]).normalize()
            after = frame.index[frame.index > signal]
            if len(after):
                t1 = after[0]
                t1_bar = frame.loc[t1]
                detail["t1_date"] = t1.date().isoformat()
                detail["t1_open"] = round(float(t1_bar["open"]), 4)
                detail["gap_pct"] = round((float(t1_bar["open"]) / entry - 1.0) * 100.0, 4)
                window = frame.loc[after[:FORWARD_BARS]]
                detail["mfe_20_pct"] = round(
                    (float(window["high"].max()) / entry - 1.0) * 100.0, 4
                )
                detail["mae_20_pct"] = round(
                    (float(window["low"].min()) / entry - 1.0) * 100.0, 4
                )
                if stop is not None and entry > stop:
                    risk = entry - stop
                    detail["mfe_20_r"] = round(
                        (float(window["high"].max()) - entry) / risk, 4
                    )
                    detail["stopped_20_pct"] = bool(
                        (window["low"] <= stop).any()
                    )
                for key in ("gap_pct", "mfe_20_pct", "mfe_20_r"):
                    if key in detail and isinstance(detail[key], (float, int)):
                        by_bucket[bucket][key].append(float(detail[key]))
        details.append(detail)

    buckets = {
        name: {
            "gap_pct": _stats(values["gap_pct"]),
            "mfe_20_pct": _stats(values["mfe_20_pct"]),
            "mfe_20_r": _stats(values["mfe_20_r"]),
        }
        for name, values in sorted(by_bucket.items())
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "source_db": str(db),
        "code_version": subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip(),
        "method": (
            "Read-only rejections; T+1 = first daily bar strictly after date_seen; "
            "entry/stop parsed from rejection notes; unsubmitted limit orders are "
            "NOT assumed to fill. MFE/MAE are percentages from planned entry over "
            "the next 20 sessions; analysis only."
        ),
        "window": {"first_seen": first, "last_seen": last},
        "counts": {
            "rejections": len(rows),
            "with_t1_bar": sum(1 for d in details if "t1_date" in d),
            "symbols_with_data": len(frames),
        },
        "buckets": buckets,
        "rows": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--cache", type=Path,
        default=Path("C:/Users/keval/AppData/Local/Temp/opencode/rejection_ohlcv.pkl"),
        help="pickle cache for downloaded daily bars",
    )
    args = parser.parse_args()

    result = analyze(args.db, args.cache)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "counts": result["counts"],
        "buckets": result["buckets"],
        "out": str(args.out),
    }, indent=2))


if __name__ == "__main__":
    main()
