from __future__ import annotations

import json
from pathlib import Path

from src.ttm_cashflow import (
    calculate_ttm_cashflow_for_ticker,
)


def make_quarter(
    fiscal_year: int,
    fiscal_period: str,
    period_end: str,
    *,
    revenue: float = 100.0,
    operating_cash_flow: float = 80.0,
    capex: float = 20.0,
) -> dict:
    return {
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period,
        "period_end": period_end,
        "form": (
            "10-K"
            if fiscal_period == "FY"
            else "10-Q"
        ),
        "metrics": {
            "revenue": revenue,
            "operating_cash_flow": operating_cash_flow,
            "capex": capex,
        },
    }


def valid_nvda_quarters() -> list[dict]:
    return [
        make_quarter(
            2026,
            "Q2",
            "2025-07-27",
            revenue=46_743_000_000.0,
            operating_cash_flow=29_000_000_000.0,
            capex=1_895_000_000.0,
        ),
        make_quarter(
            2026,
            "Q3",
            "2025-10-26",
            revenue=57_006_000_000.0,
            operating_cash_flow=31_000_000_000.0,
            capex=1_636_000_000.0,
        ),
        make_quarter(
            2026,
            "FY",
            "2026-01-25",
            revenue=68_130_000_000.0,
            operating_cash_flow=33_000_000_000.0,
            capex=1_284_000_000.0,
        ),
        make_quarter(
            2027,
            "Q1",
            "2026-04-26",
            revenue=164_290_000_000.0,
            operating_cash_flow=32_648_000_000.0,
            capex=1_757_000_000.0,
        ),
    ]


def write_canonical(
    canonical_root: Path,
    ticker: str,
    quarters: list[dict],
) -> Path:
    ticker_directory = canonical_root / ticker.upper()
    ticker_directory.mkdir(parents=True, exist_ok=True)

    path = ticker_directory / "quarterly_financials.json"
    path.write_text(
        json.dumps({"quarters": quarters}),
        encoding="utf-8",
    )

    return path


def test_calculates_ttm_for_nvda_latest_four(
    tmp_path: Path,
) -> None:
    write_canonical(
        canonical_root=tmp_path,
        ticker="NVDA",
        quarters=valid_nvda_quarters(),
    )

    result = calculate_ttm_cashflow_for_ticker(
        "NVDA",
        canonical_root=tmp_path,
    )

    assert result["status"] == "OK"
    assert result["ticker"] == "NVDA"

    assert [
        (
            period["fiscal_year"],
            period["fiscal_period"],
        )
        for period in result["ttm"]["periods"]
    ] == [
        (2026, "Q2"),
        (2026, "Q3"),
        (2026, "FY"),
        (2027, "Q1"),
    ]

    assert result["ttm"]["revenue"] == 336_169_000_000.0
    assert (
        result["ttm"]["operating_cash_flow"]
        == 125_648_000_000.0
    )
    assert result["ttm"]["capex"] == 6_572_000_000.0
    assert (
        result["ttm"]["free_cash_flow"]
        == 119_076_000_000.0
    )


def test_blocks_missing_required_metric(
    tmp_path: Path,
) -> None:
    quarters = valid_nvda_quarters()
    quarters[2]["metrics"]["capex"] = None

    write_canonical(
        canonical_root=tmp_path,
        ticker="NVDA",
        quarters=quarters,
    )

    result = calculate_ttm_cashflow_for_ticker(
        "NVDA",
        canonical_root=tmp_path,
    )

    assert result["status"] == "BLOCK"
    assert result["reason"] == "MISSING_REQUIRED_METRICS"
    assert result["ttm"] is None

    assert result["details"]["missing"] == [
        {
            "period_end": "2026-01-25",
            "fiscal_year": 2026,
            "fiscal_period": "FY",
            "metric": "capex",
        }
    ]


def test_blocks_noncontiguous_fiscal_periods(
    tmp_path: Path,
) -> None:
    quarters = [
        make_quarter(
            2026,
            "Q1",
            "2025-04-27",
        ),
        make_quarter(
            2026,
            "Q3",
            "2025-10-26",
        ),
        make_quarter(
            2026,
            "FY",
            "2026-01-25",
        ),
        make_quarter(
            2027,
            "Q1",
            "2026-04-26",
        ),
    ]

    write_canonical(
        canonical_root=tmp_path,
        ticker="NVDA",
        quarters=quarters,
    )

    result = calculate_ttm_cashflow_for_ticker(
        "NVDA",
        canonical_root=tmp_path,
    )

    assert result["status"] == "BLOCK"
    assert result["reason"] == "NONCONTIGUOUS_FISCAL_PERIODS"
    assert result["ttm"] is None

    assert result["details"]["previous"] == {
        "period_end": "2025-04-27",
        "fiscal_year": 2026,
        "fiscal_period": "Q1",
    }

    assert result["details"]["current"] == {
        "period_end": "2025-10-26",
        "fiscal_year": 2026,
        "fiscal_period": "Q3",
    }


def test_blocks_when_canonical_file_is_missing(
    tmp_path: Path,
) -> None:
    result = calculate_ttm_cashflow_for_ticker(
        "NVDA",
        canonical_root=tmp_path,
    )

    assert result["status"] == "BLOCK"
    assert result["reason"] == "CANONICAL_FILE_NOT_FOUND"
    assert result["ttm"] is None

    assert result["details"]["path"] == str(
        tmp_path
        / "NVDA"
        / "quarterly_financials.json"
    )


def test_blocks_duplicate_period_end(
    tmp_path: Path,
) -> None:
    quarters = valid_nvda_quarters()
    quarters[3]["period_end"] = "2026-01-25"

    write_canonical(
        canonical_root=tmp_path,
        ticker="NVDA",
        quarters=quarters,
    )

    result = calculate_ttm_cashflow_for_ticker(
        "NVDA",
        canonical_root=tmp_path,
    )

    assert result["status"] == "BLOCK"
    assert result["reason"] == "DUPLICATE_PERIOD_END"
    assert result["ttm"] is None
