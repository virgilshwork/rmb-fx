from __future__ import annotations

import json
import os
from typing import Any

from fastmcp import FastMCP

from src.adapters.a_stock_data import fetch_daily_bars
from src.adapters.sec_edgar import fetch_company_facts, fetch_submissions
from src.normalizers.market_bars import normalize_tencent_daily_bars
from src.storage import load_canonical, save_run_artifact
from src.validators.financials import calculate_ttm_cashflow, validate_financials
from src.validators.source_consistency import validate_bar_series

mcp = FastMCP(
    name="finance-data",
    instructions=(
        "Provides auditable market and filing data. "
        "It does not provide investment ratings, price targets, or trading execution."
    ),
)

@mcp.tool()
def ingest_cn_daily_bars(
    symbol: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 320,
) -> dict[str, Any]:
    """Fetch and archive A-share forward-adjusted daily OHLCV data."""
    raw = fetch_daily_bars(symbol=symbol, start=start, end=end, limit=limit)
    canonical = normalize_tencent_daily_bars(raw["ticker"], raw)
    issues = [issue.to_dict() for issue in validate_bar_series(canonical["bars"])]
    return {
        "ticker": canonical["ticker"],
        "bars": len(canonical["bars"]),
        "storage_path": canonical["storage_path"],
        "validation_issues": issues,
        "status": "BLOCK" if any(item["status"] == "BLOCK" for item in issues) else "PASS",
    }


@mcp.tool()
def ingest_sec_company_facts(cik: str, ticker: str) -> dict[str, Any]:
    """Fetch SEC companyfacts JSON and archive the raw response."""
    result = fetch_company_facts(cik=cik, ticker=ticker)
    return {
        "ticker": result["ticker"],
        "cik": result["cik"],
        "source_url": result["source_url"],
        "raw": result["raw"],
        "entity_name": result["payload"].get("entityName"),
        "facts_taxonomies": sorted(result["payload"].get("facts", {}).keys()),
    }


@mcp.tool()
def ingest_sec_submissions(cik: str, ticker: str) -> dict[str, Any]:
    """Fetch SEC submission history JSON and archive the raw response."""
    result = fetch_submissions(cik=cik, ticker=ticker)
    recent = result["payload"].get("filings", {}).get("recent", {})
    return {
        "ticker": result["ticker"],
        "cik": result["cik"],
        "source_url": result["source_url"],
        "raw": result["raw"],
        "recent_forms": recent.get("form", [])[:20],
    }


@mcp.tool()
def calculate_ttm_cashflow_for_ticker(ticker: str) -> dict[str, Any]:
    """Calculate TTM CFO, capex, and FCF from canonical quarterly financials."""
    financials = load_canonical(ticker, "quarterly_financials")
    return calculate_ttm_cashflow(financials)


@mcp.tool()
def validate_research_data(
    ticker: str,
    reported_ttm_fcf: float | None = None,
    forward_pe: float | None = None,
    consensus_eps_source: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Run hard research-data gates; BLOCK means no rating may be issued."""
    financials = load_canonical(ticker, "quarterly_financials")
    result = validate_financials(
        ticker=ticker,
        financials=financials,
        reported_ttm_fcf=reported_ttm_fcf,
        forward_pe=forward_pe,
        consensus_eps_source=consensus_eps_source,
    )
    payload = result.to_dict()
    if run_id:
        payload["artifact_path"] = save_run_artifact(
            ticker=ticker,
            run_id=run_id,
            name="validation",
            payload=payload,
        )
    return payload


@mcp.tool()
def get_facts_package(ticker: str, run_id: str) -> dict[str, Any]:
    """Create a read-only facts package from canonical datasets."""
    financials = load_canonical(ticker, "quarterly_financials")
    bars = load_canonical(ticker, "daily_bars")
    ttm = calculate_ttm_cashflow(financials)
    package = {
        "ticker": ticker.upper(),
        "financials": financials,
        "technicals_input": {
            "frequency": bars["frequency"],
            "adjustment": bars["adjustment"],
            "bars": bars["bars"][-260:],
        },
        "ttm_cashflow": ttm,
        "notice": (
            "Facts package contains data only. "
            "Investment rating requires validate_research_data status PASS."
        ),
    }
    package["artifact_path"] = save_run_artifact(
        ticker=ticker,
        run_id=run_id,
        name="facts",
        payload=package,
    )
    return package


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host=os.getenv("FASTMCP_HOST", "0.0.0.0"),
        port=int(os.getenv("FASTMCP_PORT", "8793")),
        streamable_http_path=os.getenv(
            "FASTMCP_STREAMABLE_HTTP_PATH",
            "/mcp",
        ),
        stateless_http=os.getenv(
            "FASTMCP_STATELESS_HTTP",
            "true",
        ).strip().lower() in {"1", "true", "yes", "on"},
    )
