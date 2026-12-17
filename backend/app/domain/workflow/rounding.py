"""Central rounding helpers.

Policy (P3-7): preserve full precision in calculations; round only at
persistence/API boundaries using consistent units.
"""
from __future__ import annotations

import math


def _is_bad(x: float | int | None) -> bool:
    return x is None or not isinstance(x, (int, float)) or not math.isfinite(float(x))


def round_price(value: float | None, decimals: int = 2) -> float | None:
    if _is_bad(value):
        return None
    return round(float(value), decimals)


def round_shares(value: float | None, decimals: int = 4) -> float | None:
    if _is_bad(value):
        return None
    return round(float(value), decimals)


def round_ratio(value: float | None, decimals: int = 4) -> float | None:
    if _is_bad(value):
        return None
    return round(float(value), decimals)


def round_money(value: float | None, decimals: int = 2) -> float | None:
    if _is_bad(value):
        return None
    return round(float(value), decimals)
