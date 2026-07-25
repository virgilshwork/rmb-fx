from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.research_validation import validate_research_data
from src.valuation import build_valuation


def build_research_package_for_ticker(
    ticker: str,
) -> dict[str, Any]:
    ticker = ticker.upper()

    validation = validate_research_data(ticker)

    if validation["status"] == "BLOCK":
        return validation

    valuation = build_valuation(validation)

    return {
        "status": "OK",
        "ticker": ticker,
        "research_data": validation["data"],
        "valuation": valuation,
    }


def build_and_save_research_package(
    ticker: str,
    output_root: Path = Path("/data/research_packages"),
) -> dict[str, Any]:
    ticker = ticker.upper()
    package = build_research_package_for_ticker(ticker)

    if package["status"] == "BLOCK":
        return package

    output_root.mkdir(parents=True, exist_ok=True)
    output_path = output_root / f"{ticker}_research.json"

    output_path.write_text(
        json.dumps(
            package,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        **package,
        "output_path": str(output_path),
    }
