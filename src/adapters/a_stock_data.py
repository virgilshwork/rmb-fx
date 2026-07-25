from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import httpx

from src.adapters.cninfo import search_announcements
from src.storage import archive_raw


TENCENT_KLINE_URL = os.getenv(
    "TENCENT_KLINE_URL",
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
)
TENCENT_TIMEOUT = float(os.getenv("TENCENT_TIMEOUT_SECONDS", "20"))


class AStockDataError(RuntimeError):
    pass


def normalize_market_symbol(symbol: str) -> str:
    raw = symbol.strip().lower()
    if raw.startswith(("sh", "sz", "bj")) and len(raw) == 8:
        return raw
    code = raw.split(".")[0]
    if not code.isdigit() or len(code) != 6:
        raise ValueError(f"Expected e.g. 600519.SH or 000001.SZ, got: {symbol}")
    if code.startswith(("60", "68", "90")):
        return f"sh{code}"
    if code.startswith(("00", "30", "20")):
        return f"sz{code}"
    if code.startswith(("83", "87", "88")):
        return f"bj{code}"
    raise ValueError(f"Cannot infer market for {symbol}")


def fetch_daily_bars(
    symbol: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 320,
) -> dict[str, Any]:
    market_symbol = normalize_market_symbol(symbol)
    params = {
        "param": f"{market_symbol},day,{start or ''},{end or ''},{limit},qfq",
    }
    headers = {
        "User-Agent": os.getenv(
            "MARKET_USER_AGENT",
            "Mozilla/5.0 (X11; Linux x86_64) finance-data/0.1",
        )
    }
    with httpx.Client(timeout=TENCENT_TIMEOUT, headers=headers) as client:
        response = client.get(TENCENT_KLINE_URL, params=params)
        response.raise_for_status()
        payload: dict[str, Any] = response.json()

    raw = archive_raw(
        source="tencent",
        ticker=market_symbol.upper(),
        endpoint="daily_bars_qfq",
        payload=payload,
        metadata={
            "source_url": str(response.url),
            "adjustment": "qfq",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {
        "ticker": market_symbol.upper(),
        "source_url": str(response.url),
        "adjustment": "qfq",
        "raw": raw,
        "payload": payload,
    }


def fetch_announcements(
    symbol: str,
    start_date: str,
    end_date: str,
    category: str = "category_ndbg_szsh;",
) -> dict[str, Any]:
    return search_announcements(
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
        category=category,
    )
