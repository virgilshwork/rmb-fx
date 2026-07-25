from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.models import SourceRef
from src.storage import save_canonical


def _to_float(value: Any) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    return float(value)


def normalize_tencent_daily_bars(
    ticker: str,
    raw_result: dict[str, Any],
) -> dict[str, Any]:
    payload = raw_result["payload"]
    data = payload.get("data", {})
    symbol_key = next(iter(data), None)

    if not symbol_key:
        raise ValueError("Tencent response has no data symbol")

    node = data[symbol_key]
    rows = node.get("qfqday") or node.get("day") or []

    if not rows:
        raise ValueError("Tencent response has no daily bars")

    bars: list[dict[str, Any]] = []
    for row in rows:
        if len(row) < 6:
            continue

        bars.append(
            {
                "date": row[0],
                "open": _to_float(row[1]),
                "close": _to_float(row[2]),
                "high": _to_float(row[3]),
                "low": _to_float(row[4]),
                "volume": _to_float(row[5]),
                "amount": _to_float(row[37]) if len(row) > 37 else None,
            }
        )

    source = SourceRef(
        source_id=f"tencent:{ticker}:daily_bars_qfq",
        source_url=raw_result["source_url"],
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        source_type="market_api",
    )

    canonical = {
        "ticker": ticker.upper(),
        "frequency": "1d",
        "adjustment": raw_result["adjustment"],
        "currency": "CNY",
        "source_refs": [source.__dict__],
        "bars": bars,
    }

    canonical["storage_path"] = save_canonical(
        ticker=ticker,
        name="daily_bars",
        payload=canonical,
    )
    return canonical
