from __future__ import annotations

from typing import Any


def build_valuation(
    research_validation: dict[str, Any],
) -> dict[str, Any]:
    if research_validation.get("status") != "OK":
        raise ValueError(
            "Valuation requires validated research data"
        )

    ticker = research_validation["ticker"]
    research_data = research_validation.get("data") or {}
    ttm = research_data.get("ttm_cashflow")

    if not isinstance(ttm, dict):
        raise ValueError(
            "Validated research data lacks ttm_cashflow"
        )

    required_metrics = (
        "revenue",
        "operating_cash_flow",
        "capex",
        "free_cash_flow",
    )

    missing_metrics = [
        metric
        for metric in required_metrics
        if ttm.get(metric) is None
    ]

    if missing_metrics:
        raise ValueError(
            "Validated research data has missing TTM metrics: "
            + ", ".join(missing_metrics)
        )

    revenue = float(ttm["revenue"])
    operating_cash_flow = float(
        ttm["operating_cash_flow"]
    )
    capex = float(ttm["capex"])
    free_cash_flow = float(ttm["free_cash_flow"])

    fcf_margin = (
        free_cash_flow / revenue
        if revenue != 0
        else None
    )

    return {
        "status": "OK",
        "ticker": ticker,
        "method": "ttm_cashflow_inputs",
        "inputs": {
            "ttm_revenue": revenue,
            "ttm_operating_cash_flow": operating_cash_flow,
            "ttm_capex": capex,
            "ttm_free_cash_flow": free_cash_flow,
            "ttm_fcf_margin": fcf_margin,
            "ttm_periods": ttm["periods"],
        },
    }
