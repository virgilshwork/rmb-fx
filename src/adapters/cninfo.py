from __future__ import annotations

import os
from typing import Any

import httpx

from src.storage import archive_raw


CNINFO_ANNOUNCEMENT_URL = os.getenv(
    "CNINFO_ANNOUNCEMENT_URL",
    "https://www.cninfo.com.cn/new/hisAnnouncement/query",
)
CNINFO_REFERER = os.getenv("CNINFO_REFERER", "https://www.cninfo.com.cn/")
CNINFO_TIMEOUT = float(os.getenv("CNINFO_TIMEOUT_SECONDS", "30"))


class CninfoError(RuntimeError):
    pass


def normalize_cn_symbol(symbol: str) -> str:
    code = symbol.strip().upper().split(".")[0]
    if not code.isdigit() or len(code) != 6:
        raise ValueError(f"Expected 6-digit A-share code, got: {symbol}")
    return code


def infer_plate(symbol: str) -> str:
    code = normalize_cn_symbol(symbol)
    if code.startswith(("60", "68", "90")):
        return "sh"
    if code.startswith(("00", "30", "20")):
        return "sz"
    if code.startswith(("83", "87", "88")):
        return "bj"
    raise ValueError(f"Cannot infer exchange for: {symbol}")


def search_announcements(
    symbol: str,
    start_date: str,
    end_date: str,
    category: str = "category_ndbg_szsh;",
    page_num: int = 1,
    page_size: int = 30,
) -> dict[str, Any]:
    code = normalize_cn_symbol(symbol)
    plate = infer_plate(code)
    headers = {
        "User-Agent": os.getenv(
            "CNINFO_USER_AGENT",
            "Mozilla/5.0 (X11; Linux x86_64) finance-data/0.1",
        ),
        "Referer": CNINFO_REFERER,
        "Origin": "https://www.cninfo.com.cn",
        "X-Requested-With": "XMLHttpRequest",
    }
    form = {
        "pageNum": str(page_num),
        "pageSize": str(page_size),
        "column": plate,
        "tabName": "fulltext",
        "plate": plate,
        "stock": f"{code},",
        "searchkey": "",
        "secid": "",
        "category": category,
        "trade": "",
        "seDate": f"{start_date}~{end_date}",
        "sortName": "",
        "sortType": "",
        "isHLtitle": "true",
    }
    with httpx.Client(timeout=CNINFO_TIMEOUT, headers=headers) as client:
        response = client.post(CNINFO_ANNOUNCEMENT_URL, data=form)
        response.raise_for_status()
        payload: dict[str, Any] = response.json()

    raw = archive_raw(
        source="cninfo",
        ticker=code,
        endpoint="announcements",
        payload=payload,
        metadata={
            "source_url": CNINFO_ANNOUNCEMENT_URL,
            "start_date": start_date,
            "end_date": end_date,
            "category": category,
        },
    )
    return {
        "ticker": code,
        "source_url": CNINFO_ANNOUNCEMENT_URL,
        "raw": raw,
        "payload": payload,
    }
