import json
from pathlib import Path

import pytest

from src.raw_archives import RawArchiveError, load_sec_companyfacts_archive


def write_archive(path: Path, ticker: str = "NVDA") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "metadata": {
                    "source": "sec_edgar",
                    "ticker": ticker,
                    "endpoint": "companyfacts",
                    "source_url": (
                        "https://data.sec.gov/api/xbrl/companyfacts/"
                        "CIK0001045810.json"
                    ),
                    "sha256": "fixture-sha",
                },
                "payload": {
                    "cik": 1045810,
                    "entityName": "NVIDIA CORP - FIXTURE",
                    "facts": {"us-gaap": {}},
                },
            }
        ),
        encoding="utf-8",
    )


def test_loads_valid_ticker_scoped_sec_archive(monkeypatch, tmp_path):
    raw_root = tmp_path / "raw"
    archive = raw_root / "sec_edgar" / "NVDA" / "companyfacts" / "fixture.json"
    write_archive(archive)

    monkeypatch.setattr("src.raw_archives.RAW_ROOT", raw_root)

    record, resolved = load_sec_companyfacts_archive("NVDA", str(archive))

    assert resolved == archive.resolve()
    assert record["metadata"]["ticker"] == "NVDA"
    assert record["payload"]["entityName"] == "NVIDIA CORP - FIXTURE"


def test_rejects_other_ticker_archive(monkeypatch, tmp_path):
    raw_root = tmp_path / "raw"
    archive = raw_root / "sec_edgar" / "TSLA" / "companyfacts" / "fixture.json"
    write_archive(archive, ticker="TSLA")

    monkeypatch.setattr("src.raw_archives.RAW_ROOT", raw_root)

    with pytest.raises(RawArchiveError, match="must be inside"):
        load_sec_companyfacts_archive("NVDA", str(archive))


def test_rejects_path_outside_raw_root(monkeypatch, tmp_path):
    raw_root = tmp_path / "raw"
    outside = tmp_path / "outside.json"
    write_archive(outside)

    raw_root.mkdir()
    monkeypatch.setattr("src.raw_archives.RAW_ROOT", raw_root)

    with pytest.raises(RawArchiveError, match="must be inside"):
        load_sec_companyfacts_archive("NVDA", str(outside))
