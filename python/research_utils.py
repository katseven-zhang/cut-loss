"""Shared validation and data-quality helpers for live research reports."""

import html
from datetime import datetime


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def require_live_date(value: str | None) -> str:
    """Live endpoints cannot truthfully generate a report for another date."""
    today = today_str()
    if value and value != today:
        raise ValueError(
            f"实时行情只能生成今天({today})的报告；{value} 需要历史行情回放，当前未实现。"
        )
    return today


def quality_status(valid: int, total: int, threshold: float = 0.8) -> dict:
    ratio = (valid / total) if total else 0.0
    if total and ratio >= threshold:
        status = "READY"
        label = "数据完整，可用于条件筛选"
    elif valid:
        status = "CAUTION"
        label = "数据不完整，仅供核对，不形成买卖判断"
    else:
        status = "NO_DATA"
        label = "行情不可用，不形成方向判断"
    return {
        "status": status,
        "label": label,
        "valid": valid,
        "total": total,
        "coverage_pct": round(ratio * 100, 1),
        "can_rank": status == "READY",
    }


def esc(value) -> str:
    return "" if value is None else html.escape(str(value), quote=True)


def number(value, digits: int = 2, fallback: str = "-") -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return fallback
