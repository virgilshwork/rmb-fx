from __future__ import annotations

import pytest

from src.research_validation import validate_research_data


def successful_ttm(ticker: str) -> dict:
    return {
        "status": "OK",
        "ticker": ticker.upper(),
        "reason": None,
        "details": {
            "canonical_path": "/tmp/NVDA/quarterly_financials.json",
        },
        "ttm": {
            "periods": [
                {
                    "period_end": "2025-07-27",
                    "fiscal_year": 2026,
                    "fiscal_period": "Q2",
                    "form": "10-Q",
                },
                {
                    "period_end": "2025-10-26",
                    "fiscal_year": 2026,
                    "fiscal_period": "Q3",
                    "form": "10-Q",
                },
                {
                    "period_end": "2026-01-25",
                    "fiscal_year": 2026,
                    "fiscal_period": "FY",
                    "form": "10-K",
                },
                {
                    "period_end": "2026-04-26",
                    "fiscal_year": 2027,
                    "fiscal_period": "Q1",
                    "form": "10-Q",
                },
            ],
            "revenue": 536_169_000_000.0,
            "operating_cash_flow": 125_648_000_000.0,
            "capex": 6_572_000_000.0,
            "free_cash_flow": 119_076_000_000.0,
        },
    }


def blocked_ttm(reason: str) -> dict:
    return {
        "status": "BLOCK",
        "ticker": "NVDA",
        "reason": reason,
        "details": {
            "source": "test",
        },
        "ttm": None,
    }


@pytest.mark.parametrize(
    "reason",
    [
        "MISSING_REQUIRED_METRICS",
        "NONCONTIGUOUS_FISCAL_PERIODS",
        "CANONICAL_FILE_NOT_FOUND",
    ],
)
def test_research_validation_propagates_ttm_block(
    reason: str,
) -> None:
    result = validate_research_data(
        "nvda",
        ttm_calculator=lambda ticker: blocked_ttm(reason),
    )

    assert result == {
        "status": "BLOCK",
        "ticker": "NVDA",
        "stage": "ttm_cashflow",
        "reason": reason,
        "details": {
            "upstream_details": {
                "source": "test",
            }
        },
        "data": None,
    }


def test_research_validation_returns_ttm_when_valid() -> None:
    result = validate_research_data(
        "nvda",
        ttm_calculator=successful_ttm,
    )

    assert result["status"] == "OK"
    assert result["ticker"] == "NVDA"
    assert result["stage"] == "research_validation"
    assert result["reason"] is None

    assert result["details"]["ttm_period_count"] == 4

    assert [
        (
            period["fiscal_year"],
            period["fiscal_period"],
        )
        for period in result["details"]["ttm_periods"]
    ] == [
        (2026, "Q2"),
        (2026, "Q3"),
        (2026, "FY"),
        (2027, "Q1"),
    ]

    ttm = result["data"]["ttm_cashflow"]

    assert ttm["capex"] == 6_572_000_000.0
    assert ttm["free_cash_flow"] == 119_076_000_000.0


def test_research_validation_blocks_invalid_ttm_payload() -> None:
    result = validate_research_data(
        "NVDA",
        ttm_calculator=lambda ticker: {
            "status": "OK",
            "ticker": ticker,
            "reason": None,
            "details": {},
            "ttm": None,
        },
    )

    assert result["status"] == "BLOCK"
    assert result["stage"] == "research_validation"
    assert result["reason"] == "INVALID_TTM_RESULT"
    assert result["data"] is None


def test_research_validation_blocks_missing_ttm_fcf() -> None:
    invalid_result = successful_ttm("NVDA")
    invalid_result["ttm"]["free_cash_flow"] = None

    result = validate_research_data(
        "NVDA",
        ttm_calculator=lambda ticker: invalid_result,
    )

    assert result["status"] == "BLOCK"
    assert result["stage"] == "research_validation"
    assert result["reason"] == "MISSING_TTM_FREE_CASH_FLOW"
    assert result["data"] is None


def test_research_validation_blocks_non_four_period_ttm() -> None:
    invalid_result = successful_ttm("NVDA")
    invalid_result["ttm"]["periods"] = (
        invalid_result["ttm"]["periods"][:3]
    )

    result = validate_research_data(
        "NVDA",
        ttm_calculator=lambda ticker: invalid_result,
    )

    assert result["status"] == "BLOCK"
    assert result["stage"] == "research_validation"
    assert result["reason"] == "INVALID_TTM_PERIOD_COUNT"
    assert result["details"]["actual_period_count"] == 3
    assert result["details"]["required_period_count"] == 4
    assert result["data"] is None
