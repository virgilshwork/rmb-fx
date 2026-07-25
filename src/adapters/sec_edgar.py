from __future__ import annotations

import os
import time
from typing import Any

import httpx

from src.storage import archive_raw


SEC_BASE = "https://data.sec.gov"
SEC_UA = os.getenv("SEC_USER_AGENT", "finance-data/0.1 contact@example.com")
TIMEOUT = float(os.getenv("SEC_TIMEOUT_SECONDS", "30"))
MIN_INTERVAL = float(os.getenv("SEC_MIN_INTERVAL_SECONDS", "0.15"))


class SecEdgarError(RuntimeError):
    pass


def normalize_cik(cik: str | int) -> str:
    digits = "".join(char for char in str(cik) if char.isdigit())
    if not digits or len(digits) > 10:
        raise ValueError(f"Invalid CIK: {cik}")
    return digits.zfill(10)


def _get_json(path: str) -> tuple[dict[str, Any], str]:
    headers = {
        "User-Agent": SEC_UA,
        "Accept-Encoding": "gzip, deflate",
        "Host": "data.sec.gov",
    }
    with httpx.Client(timeout=TIMEOUT, headers=headers, follow_redirects=True) as client:
        response = client.get(f"{SEC_BASE}{path}")
        response.raise_for_status()
        time.sleep(MIN_INTERVAL)
        return response.json(), str(response.url)


def fetch_company_facts(cik: str | int, ticker: str) -> dict[str, Any]:
    normalized_cik = normalize_cik(cik)
    payload, source_url = _get_json(f"/api/xbrl/companyfacts/CIK{normalized_cik}.json")
    raw = archive_raw(
        source="sec_edgar",
        ticker=ticker,
        endpoint="companyfacts",
        payload=payload,
        metadata={"cik": normalized_cik, "source_url": source_url},
    )
    return {
        "ticker": ticker.upper(),
        "cik": normalized_cik,
        "source_url": source_url,
        "raw": raw,
        "payload": payload,
    }


def fetch_submissions(cik: str | int, ticker: str) -> dict[str, Any]:
    normalized_cik = normalize_cik(cik)
    payload, source_url = _get_json(f"/submissions/CIK{normalized_cik}.json")
    raw = archive_raw(
        source="sec_edgar",
        ticker=ticker,
        endpoint="submissions",
        payload=payload,
        metadata={"cik": normalized_cik, "source_url": source_url},
    )
    return {
        "ticker": ticker.upper(),
        "cik": normalized_cik,
        "source_url": source_url,
        "raw": raw,
        "payload": payload,
    }
