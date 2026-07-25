from __future__ import annotations

from pathlib import Path
from typing import Any

from src.storage import RAW_ROOT, read_json


class RawArchiveError(ValueError):
    pass


def load_sec_companyfacts_archive(
    ticker: str,
    source_raw_path: str,
) -> tuple[dict[str, Any], Path]:
    """
    Read only immutable SEC companyfacts archives located under:
    /data/raw/sec_edgar/<TICKER>/companyfacts/*.json
    """
    normalized_ticker = ticker.strip().upper()
    requested = Path(source_raw_path)

    try:
        resolved_raw_root = RAW_ROOT.resolve(strict=True)
        resolved_path = requested.resolve(strict=True)
    except FileNotFoundError as exc:
        raise RawArchiveError(f"Raw archive not found: {source_raw_path}") from exc

    expected_parent = (
        resolved_raw_root
        / "sec_edgar"
        / normalized_ticker
        / "companyfacts"
    )

    try:
        resolved_path.relative_to(expected_parent)
    except ValueError as exc:
        raise RawArchiveError(
            "source_raw_path must be inside "
            f"{expected_parent} for ticker {normalized_ticker}"
        ) from exc

    if resolved_path.suffix != ".json":
        raise RawArchiveError("source_raw_path must reference a .json archive")

    record = read_json(resolved_path)
    metadata = record.get("metadata")
    payload = record.get("payload")

    if not isinstance(metadata, dict) or not isinstance(payload, dict):
        raise RawArchiveError("Raw archive must contain metadata and payload objects")

    if metadata.get("source") != "sec_edgar":
        raise RawArchiveError(
            f"Expected SEC EDGAR archive, got: {metadata.get('source')!r}"
        )

    if str(metadata.get("ticker", "")).upper() != normalized_ticker:
        raise RawArchiveError(
            "Archive ticker does not match requested ticker: "
            f"{metadata.get('ticker')!r} != {normalized_ticker!r}"
        )

    if metadata.get("endpoint") != "companyfacts":
        raise RawArchiveError(
            f"Expected companyfacts endpoint, got: {metadata.get('endpoint')!r}"
        )

    if not payload.get("cik") or not payload.get("entityName"):
        raise RawArchiveError("Companyfacts payload is missing CIK or entity name")

    return record, resolved_path
