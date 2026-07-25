from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.ttm_cashflow import (
    calculate_ttm_cashflow_for_ticker,
)


TtmCalculator = Callable[[str], dict[str, Any]]


def _block(
    ticker: str,
    stage: str,
    reason: str,
    **details: Any,
) -> dict[str, Any]:
    return {
        "status": "BLOCK",
        "ticker": ticker.upper(),
        "stage": stage,
        "reason": reason,
        "details": details,
        "data": None,
    }


def validate_research_data(
    ticker: str,
    ttm_calculator: TtmCalculator = (
        calculate_ttm_cashflow_for_ticker
    ),
) -> dict[str, Any]:
    ticker = ticker.upper()
    ttm_result = ttm_calculator(ticker)

    if ttm_result["status"] == "BLOCK":
        return _block(
            ticker=ticker,
            stage="ttm_cashflow",
            reason=ttm_result["reason"],
            upstream_details=ttm_result["details"],
        )

    ttm = ttm_result.get("ttm")

    if not isinstance(ttm, dict):
        return _block(
            ticker=ticker,
            stage="research_validation",
            reason="INVALID_TTM_RESULT",
        )

    if ttm.get("free_cash_flow") is None:
        return _block(
            ticker=ticker,
            stage="research_validation",
            reason="MISSING_TTM_FREE_CASH_FLOW",
        )

    periods = ttm.get("periods")

    if not isinstance(periods, list) or len(periods) != 4:
        return _block(
            ticker=ticker,
            stage="research_validation",
            reason="INVALID_TTM_PERIOD_COUNT",
            actual_period_count=(
                len(periods)
                if isinstance(periods, list)
                else None
            ),
            required_period_count=4,
        )

    return {
        "status": "OK",
        "ticker": ticker,
        "stage": "research_validation",
        "reason": None,
        "details": {
            "ttm_period_count": len(periods),
            "ttm_periods": periods,
        },
        "data": {
            "ttm_cashflow": ttm,
        },
    }
