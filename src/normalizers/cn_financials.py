from __future__ import annotations

from typing import Any

from src.models import Metric, SourceRef
from src.storage import save_canonical


REQUIRED_FIELDS = {
    "period_end",
    "revenue",
    "operating_profit",
    "net_income_parent",
    "operating_cash_flow",
    "capex",
    "cash_and_equivalents",
    "total_debt",
    "inventory",
    "accounts_receivable",
}


def _number(value: Any) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    return float(value)


def normalize_cn_quarterly_financials(
    ticker: str,
    quarters: list[dict[str, Any]],
    source_url: str,
    source_id: str,
    basis: str = "CN_GAAP",
) -> dict[str, Any]:
    normalized = []
    source = SourceRef(
        source_id=source_id,
        source_url=source_url,
        source_type="filing_or_structured_api",
    )

    for quarter in quarters:
        missing = REQUIRED_FIELDS - set(quarter)
        if missing:
            raise ValueError(f"Missing required CN financial fields: {sorted(missing)}")

        period_end = str(quarter["period_end"])
        metrics = {
            "revenue": _number(quarter["revenue"]),
            "operating_profit": _number(quarter["operating_profit"]),
            "net_income_parent": _number(quarter["net_income_parent"]),
            "operating_cash_flow": _number(quarter["operating_cash_flow"]),
            "capex": _number(quarter["capex"]),
            "cash_and_equivalents": _number(quarter["cash_and_equivalents"]),
            "total_debt": _number(quarter["total_debt"]),
            "inventory": _number(quarter["inventory"]),
            "accounts_receivable": _number(quarter["accounts_receivable"]),
        }
        normalized.append(
            {
                "period_end": period_end,
                "period_type": quarter.get("period_type", "quarter"),
                "is_ytd": bool(quarter.get("is_ytd", False)),
                "currency": quarter.get("currency", "CNY"),
                "unit": quarter.get("unit", "CNY"),
                "basis": basis,
                "metrics": metrics,
                "source_refs": [source.__dict__],
            }
        )

    canonical = {
        "ticker": ticker.upper(),
        "market": "CN",
        "basis": basis,
        "quarters": sorted(normalized, key=lambda item: item["period_end"]),
    }
    canonical["storage_path"] = save_canonical(ticker, "quarterly_financials", canonical)
    return canonical


def to_metrics(financials: dict[str, Any]) -> list[Metric]:
    output: list[Metric] = []
    for quarter in financials["quarters"]:
        for name, value in quarter["metrics"].items():
            output.append(
                Metric(
                    ticker=financials["ticker"],
                    metric=name,
                    value=value,
                    currency=quarter["currency"],
                    unit=quarter["unit"],
                    period=f"Q_{quarter['period_end']}",
                    period_end=quarter["period_end"],
                    basis=quarter["basis"],
                    formula="reported",
                    source_refs=[SourceRef(**ref) for ref in quarter["source_refs"]],
                )
            )
    return output
