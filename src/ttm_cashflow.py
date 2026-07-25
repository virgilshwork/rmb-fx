from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any


CANONICAL_ROOT = Path("/data/canonical")

REQUIRED_TTM_METRICS = (
    "revenue",
    "operating_cash_flow",
    "capex",
)

VALID_FISCAL_SEQUENCE = {
    ("Q1", "Q2"),
    ("Q2", "Q3"),
    ("Q3", "FY"),
    ("FY", "Q1"),
}


def _block(
    ticker: str,
    reason: str,
    **details: Any,
) -> dict[str, Any]:
    return {
        "status": "BLOCK",
        "ticker": ticker.upper(),
        "reason": reason,
        "details": details,
        "ttm": None,
    }


def _parse_period_end(value: str) -> date:
    return date.fromisoformat(value)


def _expected_successor(
    previous: dict[str, Any],
    current: dict[str, Any],
) -> bool:
    previous_fiscal_year = int(previous["fiscal_year"])
    current_fiscal_year = int(current["fiscal_year"])
    previous_fiscal_period = str(previous["fiscal_period"])
    current_fiscal_period = str(current["fiscal_period"])

    if (
        previous_fiscal_period,
        current_fiscal_period,
    ) not in VALID_FISCAL_SEQUENCE:
        return False

    if previous_fiscal_period == "FY":
        return current_fiscal_year == previous_fiscal_year + 1

    return current_fiscal_year == previous_fiscal_year


def _validate_latest_four(
    ticker: str,
    quarters: list[dict[str, Any]],
) -> dict[str, Any]:
    if len(quarters) < 4:
        return _block(
            ticker,
            "INSUFFICIENT_PERIODS",
            available_periods=len(quarters),
            required_periods=4,
        )

    try:
        ordered = sorted(
            quarters,
            key=lambda quarter: _parse_period_end(
                quarter["period_end"]
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return _block(
            ticker,
            "INVALID_PERIOD_END",
            error=str(exc),
        )

    latest_four = ordered[-4:]
    period_ends = [
        quarter["period_end"]
        for quarter in latest_four
    ]

    if len(set(period_ends)) != 4:
        return _block(
            ticker,
            "DUPLICATE_PERIOD_END",
            periods=period_ends,
        )

    try:
        parsed_period_ends = [
            _parse_period_end(period_end)
            for period_end in period_ends
        ]
    except (TypeError, ValueError) as exc:
        return _block(
            ticker,
            "INVALID_PERIOD_END",
            error=str(exc),
        )

    for previous, current in zip(
        latest_four,
        latest_four[1:],
    ):
        try:
            contiguous = _expected_successor(previous, current)
        except (KeyError, TypeError, ValueError) as exc:
            return _block(
                ticker,
                "INVALID_FISCAL_PERIOD",
                error=str(exc),
            )

        if not contiguous:
            return _block(
                ticker,
                "NONCONTIGUOUS_FISCAL_PERIODS",
                previous={
                    "period_end": previous.get("period_end"),
                    "fiscal_year": previous.get("fiscal_year"),
                    "fiscal_period": previous.get("fiscal_period"),
                },
                current={
                    "period_end": current.get("period_end"),
                    "fiscal_year": current.get("fiscal_year"),
                    "fiscal_period": current.get("fiscal_period"),
                },
            )

    for previous_end, current_end in zip(
        parsed_period_ends,
        parsed_period_ends[1:],
    ):
        gap_days = (current_end - previous_end).days

        if not 70 <= gap_days <= 115:
            return _block(
                ticker,
                "INVALID_QUARTER_GAP",
                previous_period_end=previous_end.isoformat(),
                current_period_end=current_end.isoformat(),
                gap_days=gap_days,
                allowed_min_days=70,
                allowed_max_days=115,
            )

    missing_metrics = []

    for quarter in latest_four:
        metrics = quarter.get("metrics") or {}

        for metric in REQUIRED_TTM_METRICS:
            if metrics.get(metric) is None:
                missing_metrics.append(
                    {
                        "period_end": quarter["period_end"],
                        "fiscal_year": quarter.get("fiscal_year"),
                        "fiscal_period": quarter.get(
                            "fiscal_period"
                        ),
                        "metric": metric,
                    }
                )

    if missing_metrics:
        return _block(
            ticker,
            "MISSING_REQUIRED_METRICS",
            required_metrics=list(REQUIRED_TTM_METRICS),
            missing=missing_metrics,
        )

    return {
        "status": "OK",
        "quarters": latest_four,
    }


def calculate_ttm_cashflow_for_ticker(
    ticker: str,
    canonical_root: Path = CANONICAL_ROOT,
) -> dict[str, Any]:
    ticker = ticker.upper()
    path = (
        canonical_root
        / ticker
        / "quarterly_financials.json"
    )

    if not path.exists():
        return _block(
            ticker,
            "CANONICAL_FILE_NOT_FOUND",
            path=str(path),
        )

    try:
        payload = json.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as exc:
        return _block(
            ticker,
            "CANONICAL_FILE_UNREADABLE",
            path=str(path),
            error=str(exc),
        )

    quarters = payload.get("quarters")

    if not isinstance(quarters, list):
        return _block(
            ticker,
            "INVALID_CANONICAL_QUARTERS",
            path=str(path),
        )

    validation = _validate_latest_four(
        ticker=ticker,
        quarters=quarters,
    )

    if validation["status"] == "BLOCK":
        return validation

    latest_four = validation["quarters"]

    totals = {
        metric: sum(
            float(quarter["metrics"][metric])
            for quarter in latest_four
        )
        for metric in REQUIRED_TTM_METRICS
    }

    return {
        "status": "OK",
        "ticker": ticker,
        "reason": None,
        "details": {
            "canonical_path": str(path),
            "required_metrics": list(REQUIRED_TTM_METRICS),
        },
        "ttm": {
            "periods": [
                {
                    "period_end": quarter["period_end"],
                    "fiscal_year": quarter["fiscal_year"],
                    "fiscal_period": quarter["fiscal_period"],
                    "form": quarter.get("form"),
                }
                for quarter in latest_four
            ],
            "revenue": totals["revenue"],
            "operating_cash_flow": totals[
                "operating_cash_flow"
            ],
            "capex": totals["capex"],
            "free_cash_flow": (
                totals["operating_cash_flow"]
                - totals["capex"]
            ),
        },
    }
