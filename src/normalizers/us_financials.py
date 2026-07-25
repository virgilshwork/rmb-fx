from __future__ import annotations

from datetime import date
from typing import Any

from src.models import SourceRef
from src.storage import save_canonical


QUARTERLY_FLOW_METRICS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        "Revenues",
    ],
}

YTD_FLOW_METRICS: dict[str, list[str]] = {
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
    ],
    "capex": [
        "PaymentsToAcquireProductiveAssets",
        "PaymentsToAcquirePropertyPlantAndEquipment",
    ],
    "share_based_compensation": [
        "ShareBasedCompensation",
        (
            "ShareBasedCompensationArrangementByShareBasedPaymentAward"
            "EquityInstrumentsOtherThanOptionsGrantsInPeriodTotal"
        ),
    ],
}

INSTANT_METRICS: dict[str, list[str]] = {
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "inventory": [
        "InventoryNet",
    ],
    "total_debt": [
        "LongTermDebtAndFinanceLeaseObligations",
        "LongTermDebt",
        "LongTermDebtCurrent",
    ],
}

QUARTER_ORDER = {
    "Q1": 1,
    "Q2": 2,
    "Q3": 3,
    "FY": 4,
}


class UsFinancialsError(ValueError):
    pass


def _latest(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not items:
        return None

    return max(
        items,
        key=lambda item: (
            item.get("filed", ""),
            item.get("accn", ""),
        ),
    )


def _usd_facts(
    payload: dict[str, Any],
    tag: str,
) -> list[dict[str, Any]]:
    concept = payload.get("facts", {}).get("us-gaap", {}).get(tag, {})
    units = concept.get("units", {})
    return units.get("USD", [])


def _forms_match(fact: dict[str, Any], forms: set[str]) -> bool:
    return fact.get("form") in forms


def _duration_days(fact: dict[str, Any]) -> int | None:
    start = fact.get("start")
    end = fact.get("end")

    if not start or not end:
        return None

    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _filed_lag_days(fact: dict[str, Any]) -> int | None:
    end = fact.get("end")
    filed = fact.get("filed")

    if not end or not filed:
        return None

    return (date.fromisoformat(filed) - date.fromisoformat(end)).days


def _is_duration_fact(fact: dict[str, Any]) -> bool:
    days = _duration_days(fact)
    return days is not None and days >= 20


def _is_instant_fact(fact: dict[str, Any]) -> bool:
    return "start" not in fact and bool(fact.get("end"))


def _is_current_filing_period(fact: dict[str, Any]) -> bool:
    lag = _filed_lag_days(fact)
    return lag is not None and 0 <= lag <= 155


def _period_key(fact: dict[str, Any]) -> tuple[int, str, str]:
    fy = fact.get("fy")
    fp = fact.get("fp")
    end = fact.get("end")

    if not isinstance(fy, int) or fp not in QUARTER_ORDER or not end:
        raise UsFinancialsError(f"Invalid SEC period identity: {fact}")

    return fy, fp, end


def _find_flow_fact(
    facts: list[dict[str, Any]],
    fy: int,
    fp: str,
    end: str,
) -> dict[str, Any] | None:
    forms = {"10-Q"} if fp != "FY" else {"10-K"}

    candidates = [
        fact
        for fact in facts
        if _forms_match(fact, forms)
        and _is_duration_fact(fact)
        and _is_current_filing_period(fact)
        and fact.get("fy") == fy
        and fact.get("fp") == fp
        and fact.get("end") == end
    ]
    return _latest(candidates)


def _find_instant_fact(
    facts: list[dict[str, Any]],
    fy: int,
    fp: str,
    end: str,
) -> dict[str, Any] | None:
    candidates = [
        fact
        for fact in facts
        if _forms_match(fact, {"10-Q", "10-K"})
        and _is_instant_fact(fact)
        and _is_current_filing_period(fact)
        and fact.get("fy") == fy
        and fact.get("fp") == fp
        and fact.get("end") == end
    ]
    return _latest(candidates)


def _source_ref(
    ticker: str,
    cik: str,
    tag: str,
    fact: dict[str, Any],
) -> SourceRef:
    accession = fact.get("accn", "unknown-accession")

    return SourceRef(
        source_id=f"sec:{ticker}:{accession}:us-gaap:{tag}",
        source_url=(
            "https://data.sec.gov/api/xbrl/companyconcept/"
            f"CIK{cik}/us-gaap/{tag}.json"
        ),
        source_type="sec_companyfacts",
    )


def _quarter_periods(payload: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: dict[tuple[int, str, str], dict[str, Any]] = {}

    for tag in QUARTERLY_FLOW_METRICS["revenue"]:
        for fact in _usd_facts(payload, tag):
            if not _is_duration_fact(fact):
                continue

            if not _is_current_filing_period(fact):
                continue

            if fact.get("form") not in {"10-Q", "10-K"}:
                continue

            if fact.get("fp") not in QUARTER_ORDER:
                continue

            try:
                key = _period_key(fact)
            except UsFinancialsError:
                continue

            previous = candidates.get(key)
            if previous is None or (
                fact.get("filed", ""),
                fact.get("accn", ""),
            ) > (
                previous.get("filed", ""),
                previous.get("accn", ""),
            ):
                candidates[key] = fact

    return sorted(
        candidates.values(),
        key=lambda fact: (
            fact["fy"],
            fact["end"],
            QUARTER_ORDER[fact["fp"]],
        ),
    )


def _quarterly_flow_value(
    ticker: str,
    payload: dict[str, Any],
    tag: str,
    fy: int,
    fp: str,
    end: str,
) -> tuple[float | None, list[SourceRef]]:
    fact = _find_flow_fact(
        _usd_facts(payload, tag),
        fy,
        fp,
        end,
    )

    if fact is None:
        return None, []

    return (
        float(fact["val"]),
        [_source_ref(ticker, str(payload["cik"]).zfill(10), tag, fact)],
    )


def _standalone_flow_value(
    ticker: str,
    payload: dict[str, Any],
    tag: str,
    fy: int,
    fp: str,
    end: str,
    period_lookup: dict[tuple[int, str], dict[str, Any]],
) -> tuple[float | None, list[SourceRef]]:
    current = _find_flow_fact(
        _usd_facts(payload, tag),
        fy,
        fp,
        end,
    )

    if current is None:
        return None, []

    cik = str(payload["cik"]).zfill(10)
    current_value = float(current["val"])
    refs = [_source_ref(ticker, cik, tag, current)]

    if fp == "Q1":
        return current_value, refs

    previous_fp = {
        "Q2": "Q1",
        "Q3": "Q2",
        "FY": "Q3",
    }.get(fp)

    if previous_fp is None:
        return None, refs

    previous_period = period_lookup.get((fy, previous_fp))
    if previous_period is None:
        return None, refs

    previous = _find_flow_fact(
        _usd_facts(payload, tag),
        fy,
        previous_fp,
        previous_period["end"],
    )
    if previous is None:
        return None, refs

    refs.append(_source_ref(ticker, cik, tag, previous))
    return current_value - float(previous["val"]), refs


def normalize_us_quarterly_financials(
    ticker: str,
    payload: dict[str, Any],
    source_url: str,
) -> dict[str, Any]:
    ticker = ticker.strip().upper()
    cik = str(payload.get("cik", "")).zfill(10)

    if cik == "0000000000":
        raise UsFinancialsError("Companyfacts payload has no valid CIK")

    periods = _quarter_periods(payload)
    if not periods:
        raise UsFinancialsError(
            "No qualifying current reporting periods found in us-gaap revenue"
        )
    periods = periods[-12:]
    period_lookup = {
        (fact["fy"], fact["fp"]): fact
        for fact in periods
    }

    quarters: list[dict[str, Any]] = []

    for period in periods:
        fy = period["fy"]
        fp = period["fp"]
        end = period["end"]

        metrics: dict[str, float | None] = {}
        metric_sources: dict[str, list[dict[str, Any]]] = {}

        for metric, tags in QUARTERLY_FLOW_METRICS.items():
            selected_tag = None
            selected_value = None
            selected_refs: list[SourceRef] = []

            for tag in tags:
                value, refs = _quarterly_flow_value(
                    ticker=ticker,
                    payload=payload,
                    tag=tag,
                    fy=fy,
                    fp=fp,
                    end=end,
                )
                if value is not None:
                    selected_tag = tag
                    selected_value = value
                    selected_refs = refs
                    break

            metrics[metric] = selected_value
            metric_sources[metric] = [
                {
                    **ref.__dict__,
                    "selected_tag": selected_tag,
                    "reported_period_type": "reported_quarter",
                }
                for ref in selected_refs
            ]

        for metric, tags in YTD_FLOW_METRICS.items():
            selected_tag = None
            selected_value = None
            selected_refs: list[SourceRef] = []

            for tag in tags:
                value, refs = _standalone_flow_value(
                    ticker=ticker,
                    payload=payload,
                    tag=tag,
                    fy=fy,
                    fp=fp,
                    end=end,
                    period_lookup=period_lookup,
                )
                if value is not None:
                    selected_tag = tag
                    selected_value = value
                    selected_refs = refs
                    break

            metrics[metric] = selected_value
            metric_sources[metric] = [
                {
                    **ref.__dict__,
                    "selected_tag": selected_tag,
                    "reported_period_type": (
                        "reported_quarter"
                        if fp == "Q1"
                        else "derived_from_ytd"
                    ),
                }
                for ref in selected_refs
            ]

        for metric, tags in INSTANT_METRICS.items():
            tag = None
            fact = None

            for candidate_tag in tags:
                candidate = _find_instant_fact(
                    _usd_facts(payload, candidate_tag),
                    fy,
                    fp,
                    end,
                )
                if candidate is not None:
                    tag = candidate_tag
                    fact = candidate
                    break

            metrics[metric] = float(fact["val"]) if fact else None
            metric_sources[metric] = (
                [
                    {
                        **_source_ref(ticker, cik, tag, fact).__dict__,
                        "selected_tag": tag,
                        "reported_period_type": "instant",
                    }
                ]
                if tag and fact
                else []
            )

        period_source = _source_ref(
            ticker=ticker,
            cik=cik,
            tag="RevenueFromContractWithCustomerExcludingAssessedTax",
            fact=period,
        )

        quarters.append(
            {
                "period_end": end,
                "period_type": "quarter",
                "fiscal_year": fy,
                "fiscal_period": fp,
                "form": period["form"],
                "filed": period["filed"],
                "currency": "USD",
                "unit": "USD",
                "basis": "US_GAAP",
                "metrics": metrics,
                "metric_sources": metric_sources,
                "source_refs": [period_source.__dict__],
            }
        )

    canonical = {
        "ticker": ticker,
        "market": "US",
        "cik": cik,
        "entity_name": payload.get("entityName"),
        "basis": "US_GAAP",
        "source_url": source_url,
        "quarters": quarters,
    }

    canonical["storage_path"] = save_canonical(
        ticker=ticker,
        name="quarterly_financials",
        payload=canonical,
    )

    return canonical
