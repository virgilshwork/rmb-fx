from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DATA_ROOT = Path(os.getenv("FINANCE_DATA_ROOT", "/data"))
RAW_ROOT = DATA_ROOT / "raw"
CANONICAL_ROOT = DATA_ROOT / "canonical"
RUN_ROOT = DATA_ROOT / "research-runs"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_part(value: str) -> str:
    return "".join(char if char.isalnum() or char in "._-" else "_" for char in value)


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    temp.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def archive_raw(
    source: str,
    ticker: str,
    endpoint: str,
    payload: Any,
    metadata: dict[str, Any] | None = None,
) -> dict[str, str]:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()
    sha256 = hashlib.sha256(body).hexdigest()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = (
        RAW_ROOT
        / _safe_part(source)
        / _safe_part(ticker)
        / _safe_part(endpoint)
        / f"{stamp}_{sha256[:12]}.json"
    )
    write_json_atomic(
        path,
        {
            "metadata": {
                "source": source,
                "ticker": ticker,
                "endpoint": endpoint,
                "retrieved_at": _now(),
                "sha256": sha256,
                **(metadata or {}),
            },
            "payload": payload,
        },
    )
    return {"path": str(path), "sha256": sha256}


def save_canonical(ticker: str, name: str, payload: Any) -> str:
    path = CANONICAL_ROOT / _safe_part(ticker) / f"{_safe_part(name)}.json"
    write_json_atomic(path, payload)
    return str(path)


def load_canonical(ticker: str, name: str) -> Any:
    path = CANONICAL_ROOT / _safe_part(ticker) / f"{_safe_part(name)}.json"
    if not path.exists():
        raise FileNotFoundError(f"Canonical dataset not found: {path}")
    return read_json(path)


def save_run_artifact(ticker: str, run_id: str, name: str, payload: Any) -> str:
    path = RUN_ROOT / _safe_part(ticker) / _safe_part(run_id) / f"{_safe_part(name)}.json"
    write_json_atomic(path, payload)
    return str(path)
