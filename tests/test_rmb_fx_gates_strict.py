"""门禁严格性（评审 P1-1 / P1-2）：引用登记、枚举、数值合法性。

本文件先于实现落地（失败测试优先）。
"""

from datetime import date, datetime

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    InstrumentKind,
    MacroObservation,
    ObservationStatus,
    QuoteDirection,
    Release,
    Scope,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    TradingCalendarEntry,
    FxPriceMonthEnd,
)
from src.domains.rmb_fx.gates import (
    GateError,
    check_amount,
    check_enum,
    check_fx_price_row,
    check_references,
    check_safe_double_column,
    check_status_value_consistency,
)


def _release(rid: str = "r1") -> Release:
    ts = datetime.fromisoformat("2026-11-09T09:30:00+08:00")
    return Release(
        release_id=rid,
        source_url="https://example.invalid/x",
        source_vintage="v1",
        source_timezone="Asia/Shanghai",
        availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=ts,
        fetched_at=ts,
        raw_uri="file://x",
        raw_sha256="sha-x",
        published_date=date(2026, 11, 9),
        published_at=ts,
    )


def _obs(sid: str = "cn_cpi_yoy") -> MacroObservation:
    return MacroObservation(
        series_id=sid,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id="r1",
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B2",
        value=2.3,
    )


# --------------------------------------------------------------------------- #
# P1-1：空登记表不得放过孤儿引用
# --------------------------------------------------------------------------- #
def test_empty_series_registry_rejects_orphan_reference():
    with pytest.raises(GateError) as exc:
        check_references([_obs()], release_ids=["r1"], series_ids=[])
    assert exc.value.code == "REFERENCE_INVALID"


def test_empty_release_registry_rejects_any_reference():
    with pytest.raises(GateError) as exc:
        check_references([_obs()], release_ids=[], series_ids=["cn_cpi_yoy"])
    assert exc.value.code == "REFERENCE_INVALID"


def test_valid_registry_passes():
    check_references([_obs()], release_ids=["r1"], series_ids=["cn_cpi_yoy"])


def test_skip_requires_explicit_optout_not_empty_set():
    """显式 series_ids=None 才跳过序列登记检查；空集不是“跳过”。"""
    check_references([_obs()], release_ids=["r1"], series_ids=None)
    with pytest.raises(GateError):
        check_references([_obs()], release_ids=["r1"], series_ids=[])


def test_calendar_object_needs_series_registration_too():
    cal = TradingCalendarEntry(
        calendar_version="cal-2026",
        series_id="cn_ust10y",
        calendar_date=date(2026, 10, 30),
        expected_value=True,
        basis="market_calendar",
        coverage_start=date(2026, 1, 1),
        coverage_end=date(2026, 12, 31),
    )
    with pytest.raises(GateError) as exc:
        check_references([cal], release_ids=[], series_ids=[])
    assert exc.value.code == "REFERENCE_INVALID"


# --------------------------------------------------------------------------- #
# P1-2：枚举与数值必须真正被拒绝
# --------------------------------------------------------------------------- #
def test_unknown_status_is_rejected_with_stable_code():
    with pytest.raises(GateError) as exc:
        check_status_value_consistency("bogus", None)
    assert exc.value.code == "ENUM_INVALID"

    with pytest.raises(GateError) as exc:
        check_status_value_consistency(None, None)
    assert exc.value.code == "ENUM_INVALID"


def test_safe_pair_rejects_unknown_status():
    with pytest.raises(GateError) as exc:
        check_safe_double_column(None, None, "bogus", labels="涉外收付款")
    assert exc.value.code == "ENUM_INVALID"


def test_illegal_scope_is_rejected():
    with pytest.raises(GateError) as exc:
        check_enum("nonsense", Scope, "scope")
    assert exc.value.code == "ENUM_INVALID"


def test_string_amount_is_rejected():
    with pytest.raises(GateError) as exc:
        check_amount("5133000", "income_mn")
    assert exc.value.code == "AMOUNT_INVALID"

    with pytest.raises(GateError) as exc:
        check_amount(True, "income_mn")  # bool 不算金额
    assert exc.value.code == "AMOUNT_INVALID"


def test_nan_and_infinity_are_rejected():
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(GateError) as exc:
            check_amount(bad, "income_mn")
        assert exc.value.code == "NOT_FINITE"


def test_zero_amount_is_legitimate():
    check_amount(0, "income_mn")
    check_amount(0.0, "expenditure_mn")
    check_safe_double_column(0.0, 0.0, ObservationStatus.REPORTED, labels="涉外收付款")


def test_reported_string_value_is_rejected_not_crash():
    with pytest.raises(GateError) as exc:
        check_status_value_consistency(ObservationStatus.REPORTED, "2.3")
    assert exc.value.code == "AMOUNT_INVALID"


# --------------------------------------------------------------------------- #
# 指数点位 vs 双边汇率（写 Parquet 前必须锁定）
# --------------------------------------------------------------------------- #
def test_index_level_row_rules():
    row = FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=date(2026, 10, 1),
        release_id="r1",
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=103.77,
        status=ObservationStatus.REPORTED,
        source_locator="announcement",
        official_mom_pct=0.55,
    )
    check_fx_price_row(row)

    bad = FxPriceMonthEnd(**{**row.__dict__, "quote_direction": QuoteDirection.CNY_PER_USD})
    with pytest.raises(GateError) as exc:
        check_fx_price_row(bad)
    assert exc.value.code == "FX_KIND_CONFLICT"


def test_bilateral_rate_row_requires_quote_direction():
    row = FxPriceMonthEnd(
        series_id="usd_cny_onshore",
        report_month=date(2026, 10, 1),
        release_id="r1",
        instrument_kind=InstrumentKind.BILATERAL_RATE,
        observed_date=date(2026, 10, 30),
        quote_direction=QuoteDirection.CNY_PER_USD,
        time_basis="interbank_close_1630",
        value=7.1023,
        status=ObservationStatus.REPORTED,
        source_locator="quote",
    )
    check_fx_price_row(row)

    with pytest.raises(GateError) as exc:
        check_fx_price_row(FxPriceMonthEnd(**{**row.__dict__, "quote_direction": None}))
    assert exc.value.code == "FX_KIND_CONFLICT"


def test_official_mom_only_for_index_level():
    row = FxPriceMonthEnd(
        series_id="usd_cny_onshore",
        report_month=date(2026, 10, 1),
        release_id="r1",
        instrument_kind=InstrumentKind.BILATERAL_RATE,
        observed_date=date(2026, 10, 30),
        quote_direction=QuoteDirection.CNY_PER_USD,
        time_basis="interbank_close_1630",
        value=7.1023,
        status=ObservationStatus.REPORTED,
        source_locator="quote",
        official_mom_pct=0.55,
    )
    with pytest.raises(GateError) as exc:
        check_fx_price_row(row)
    assert exc.value.code == "FX_KIND_CONFLICT"


def test_index_level_rejects_time_basis():
    """指数口径不得携带双边收盘口径（T2 行级门禁收紧）。"""
    row = FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=date(2026, 10, 1),
        release_id="r1",
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=103.77,
        status=ObservationStatus.REPORTED,
        source_locator="announcement",
        time_basis="16:30 CST closing",
        official_mom_pct=0.55,
    )
    with pytest.raises(GateError) as exc:
        check_fx_price_row(row)
    assert exc.value.code == "FX_KIND_CONFLICT"
