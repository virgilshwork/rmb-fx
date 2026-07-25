import json
from pathlib import Path

from src.normalizers.us_financials import normalize_us_quarterly_financials


FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "sec_companyfacts_nvda.json"
)


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

def test_capex_uses_productive_assets_tag(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        "src.normalizers.us_financials.save_canonical",
        lambda ticker, name, payload: str(
            tmp_path / ticker / f"{name}.json"
        ),
    )

    payload = load_fixture()
    us_gaap = payload["facts"]["us-gaap"]

    source = us_gaap.pop(
        "PaymentsToAcquirePropertyPlantAndEquipment"
    )
    us_gaap["PaymentsToAcquireProductiveAssets"] = source

    normalized = normalize_us_quarterly_financials(
        ticker="NVDA",
        payload=payload,
        source_url="https://example.invalid/companyfacts.json",
    )

    q2 = normalized["quarters"][1]

    assert q2["metrics"]["capex"] == 100.0
    assert (
        q2["metric_sources"]["capex"][0]["selected_tag"]
        == "PaymentsToAcquireProductiveAssets"
    )

def test_converts_ytd_cashflow_to_standalone_quarters(
    monkeypatch,
    tmp_path,
):
    def save_to_tmp(ticker: str, name: str, payload: dict) -> str:
        path = tmp_path / ticker / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    monkeypatch.setattr(
        "src.normalizers.us_financials.save_canonical",
        save_to_tmp,
    )

    normalized = normalize_us_quarterly_financials(
        ticker="NVDA",
        payload=load_fixture(),
        source_url=(
            "https://data.sec.gov/api/xbrl/companyfacts/"
            "CIK0001045810.json"
        ),
    )

    quarters = normalized["quarters"]

    assert normalized["ticker"] == "NVDA"
    assert normalized["market"] == "US"
    assert normalized["basis"] == "US_GAAP"
    assert len(quarters) == 4

    assert quarters[0]["fiscal_period"] == "Q1"
    assert quarters[0]["metrics"]["revenue"] == 1000.0
    assert quarters[0]["metrics"]["operating_cash_flow"] == 400.0
    assert quarters[0]["metrics"]["capex"] == 80.0

    assert quarters[1]["fiscal_period"] == "Q2"
    assert quarters[1]["metrics"]["revenue"] == 1200.0
    assert quarters[1]["metrics"]["operating_cash_flow"] == 500.0
    assert quarters[1]["metrics"]["capex"] == 100.0

    assert quarters[2]["fiscal_period"] == "Q3"
    assert quarters[2]["metrics"]["revenue"] == 1400.0
    assert quarters[2]["metrics"]["operating_cash_flow"] == 600.0
    assert quarters[2]["metrics"]["capex"] == 120.0

    assert quarters[3]["fiscal_period"] == "FY"
    assert quarters[3]["metrics"]["revenue"] == 1600.0
    assert quarters[3]["metrics"]["operating_cash_flow"] == 700.0
    assert quarters[3]["metrics"]["capex"] == 140.0


def test_selects_instant_balance_sheet_values(
    monkeypatch,
    tmp_path,
):
    def save_to_tmp(ticker: str, name: str, payload: dict) -> str:
        path = tmp_path / ticker / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    monkeypatch.setattr(
        "src.normalizers.us_financials.save_canonical",
        save_to_tmp,
    )

    normalized = normalize_us_quarterly_financials(
        ticker="NVDA",
        payload=load_fixture(),
        source_url="https://example.invalid/companyfacts.json",
    )

    q3 = normalized["quarters"][2]
    fy = normalized["quarters"][3]

    assert q3["metrics"]["cash_and_equivalents"] == 5900.0
    assert q3["metrics"]["inventory"] == 700.0
    assert fy["metrics"]["cash_and_equivalents"] == 6200.0
    assert fy["metrics"]["inventory"] == 720.0


def test_missing_debt_tag_remains_null(
    monkeypatch,
    tmp_path,
):
    def save_to_tmp(ticker: str, name: str, payload: dict) -> str:
        path = tmp_path / ticker / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    monkeypatch.setattr(
        "src.normalizers.us_financials.save_canonical",
        save_to_tmp,
    )

    normalized = normalize_us_quarterly_financials(
        ticker="NVDA",
        payload=load_fixture(),
        source_url="https://example.invalid/companyfacts.json",
    )

    assert all(
        quarter["metrics"]["total_debt"] is None
        for quarter in normalized["quarters"]
    )

def test_revenue_is_not_subtracted_between_quarters(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        "src.normalizers.us_financials.save_canonical",
        lambda ticker, name, payload: str(
            tmp_path / ticker / f"{name}.json"
        ),
    )

    normalized = normalize_us_quarterly_financials(
        ticker="NVDA",
        payload=load_fixture(),
        source_url="https://example.invalid/companyfacts.json",
    )

    quarters = normalized["quarters"]

    assert quarters[0]["metrics"]["revenue"] == 1000.0
    assert quarters[1]["metrics"]["revenue"] == 1200.0
    assert quarters[2]["metrics"]["revenue"] == 1400.0
    assert quarters[3]["metrics"]["revenue"] == 1600.0

def test_rejects_comparative_fact_from_later_filing():
    from src.normalizers.us_financials import _is_current_filing_period

    assert _is_current_filing_period(
        {
            "end": "2026-04-26",
            "filed": "2026-05-20",
        }
    )

    assert not _is_current_filing_period(
        {
            "end": "2024-01-28",
            "filed": "2026-02-25",
        }
    )
