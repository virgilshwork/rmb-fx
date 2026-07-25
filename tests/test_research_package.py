from __future__ import annotations

from src.research_package import (
    build_research_package_for_ticker,
)


def test_research_package_stops_before_valuation_on_block(
    monkeypatch,
) -> None:
    blocked = {
        "status": "BLOCK",
        "ticker": "NVDA",
        "stage": "ttm_cashflow",
        "reason": "MISSING_REQUIRED_METRICS",
        "details": {},
        "data": None,
    }

    valuation_was_called = False

    def fake_validation(ticker: str) -> dict:
        return blocked

    def fake_valuation(validation: dict) -> dict:
        nonlocal valuation_was_called
        valuation_was_called = True
        raise AssertionError(
            "build_valuation must not run after BLOCK"
        )

    monkeypatch.setattr(
        "src.research_package.validate_research_data",
        fake_validation,
    )
    monkeypatch.setattr(
        "src.research_package.build_valuation",
        fake_valuation,
    )

    result = build_research_package_for_ticker("NVDA")

    assert result == blocked
    assert valuation_was_called is False
