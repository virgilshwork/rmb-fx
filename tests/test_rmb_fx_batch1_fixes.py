"""Batch 1 最小修订（第二轮评审 4 项）：先失败测试。

1 select_one 用「对象类型 + logical_key」定位，先过滤再选版
2 FX 非 reported 行不得携带 official_mom_pct
3 SAFE 行级门禁：非法 scope 在构造业务键前返回 ENUM_INVALID
4 SAFE 日期边界夹具：只填 published_date，先校验 release，再验可见性
"""

from datetime import date, datetime

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    InstrumentKind,
    MacroObservation,
    ObservationStatus,
    Release,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.gates import (
    GateError,
    check_fx_price_row,
    check_release,
    check_safe_conversion_row,
    check_safe_crossborder_row,
)
from src.domains.rmb_fx.versioning import SelectionError, select_as_of, select_one

SHANGHAI = "Asia/Shanghai"
OCT = date(2026, 10, 1)
KEYS = ("2026-11-17T00:00:00+08:00", "2026-11-20T00:00:00+08:00")


def _release(rid: str, available_at: str, published_at: str | None = None) -> Release:
    return Release(
        release_id=rid,
        source_url=f"https://example.invalid/{rid}",
        source_vintage=rid,
        source_timezone=SHANGHAI,
        availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=datetime.fromisoformat(available_at),
        fetched_at=datetime.fromisoformat(available_at),
        raw_uri=f"file://{rid}",
        raw_sha256=f"sha-{rid}",
        published_date=date.fromisoformat((published_at or available_at)[:10]),
        published_at=datetime.fromisoformat(published_at or available_at),
    )


def _datesafe_release() -> Release:
    """SAFE：只核实到源站日期 2026-11-16，published_at 必须为空。"""
    return Release(
        release_id="rel_safe_202610",
        source_url="https://www.safe.gov.cn/fixture/2026-11-16",
        source_vintage="v1",
        source_timezone=SHANGHAI,
        availability_basis=AvailabilityBasis.VERIFIED_DATE_ONLY,
        available_at=datetime.fromisoformat("2026-11-17T00:00:00+08:00"),
        fetched_at=datetime.fromisoformat("2026-11-18T09:12:00+08:00"),
        raw_uri="file://fixture/safe_202610.xlsx",
        raw_sha256="sha-safe-202610-v1",
        published_date=date(2026, 11, 16),
        published_at=None,
    )


# --------------------------------------------------------------------------- #
# 1 · select_one：对象类型 + logical_key，先过滤再选版
# --------------------------------------------------------------------------- #
def test_select_one_rejects_ambiguous_key_across_object_types():
    """两类 SAFE 行的 logical_key 可能完全同形，只按 key 定位会取错行。"""
    release = _release("r1", KEYS[0])
    crossborder = SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="customer",
        release_id="r1",
        income_mn=5133000.0,
        expenditure_mn=4616000.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    conversion = SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=Scope.ALL,
        currency="customer",
        release_id="r1",
        settlement_mn=1816200.0,
        sale_mn=1446500.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    assert crossborder.logical_key() == conversion.logical_key()  # 同形键

    as_of = datetime.fromisoformat(KEYS[1])
    with pytest.raises(SelectionError) as exc:
        select_one([crossborder, conversion], {"r1": release}, as_of, crossborder.logical_key())
    assert exc.value.code == "AMBIGUOUS_LOGICAL_KEY"

    picked = select_one(
        [crossborder, conversion],
        {"r1": release},
        as_of,
        crossborder.logical_key(),
        object_name="safe.fx_conversion_monthly",
    )
    assert picked is not None
    assert picked.payload is conversion


def test_select_one_filters_before_selection_so_unrelated_conflicts_dont_leak():
    """先过滤再选版：池中其它类型的冲突版本不应影响目标键的取值。"""
    rel_a = _release("dup_a", "2026-12-20T10:00:00+08:00")
    rel_b = _release("dup_b", "2026-12-20T10:00:00+08:00")
    rel_safe = _release("r_safe", KEYS[0])

    row = SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="non_bank_private",
        release_id="r_safe",
        income_mn=5133000.0,
        expenditure_mn=4616000.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )

    def macro(release_id: str, value: float) -> MacroObservation:
        return MacroObservation(
            series_id="cn_cpi_yoy",
            period_start=OCT,
            period_end=date(2026, 10, 31),
            release_id=release_id,
            status=ObservationStatus.REPORTED,
            source_locator="x",
            value=value,
        )

    pool = [row, macro("dup_a", 2.3), macro("dup_b", 2.4)]
    releases = {"r_safe": rel_safe, "dup_a": rel_a, "dup_b": rel_b}

    # 同一池整体选版会因宏观重复版本冲突报错
    with pytest.raises(Exception) as exc:
        select_as_of(pool, releases, datetime.fromisoformat("2026-12-25T00:00:00+08:00"))
    assert getattr(exc.value, "code", "") == "VERSION_ORDER_UNVERIFIED"

    # 但按类型+键定位时，冲突对象被先过滤掉
    picked = select_one(
        pool,
        releases,
        datetime.fromisoformat("2026-12-25T00:00:00+08:00"),
        row.logical_key(),
        object_name="safe.crossborder_monthly",
    )
    assert picked is not None and picked.payload is row


def test_select_one_surfaces_objects_without_logical_key():
    class NoKey:
        object_name = "macro.observation"

    release = _release("r1", KEYS[0])
    with pytest.raises(SelectionError) as exc:
        select_one([NoKey()], {"r1": release}, datetime.fromisoformat(KEYS[1]), ("x",))
    assert exc.value.code == "NOT_SELECTABLE"


# --------------------------------------------------------------------------- #
# 2 · FX 非 reported 行不得携带 official_mom_pct
# --------------------------------------------------------------------------- #
def _fx_row(status: ObservationStatus, *, official_mom_pct: float | None, value: float | None) -> object:
    from src.domains.rmb_fx.contracts import FxPriceMonthEnd

    return FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=OCT,
        release_id="r1",
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=value,
        status=status,
        source_locator="announcement",
        official_mom_pct=official_mom_pct,
    )


def test_withdrawn_fx_row_must_not_carry_official_mom():
    row = _fx_row(ObservationStatus.WITHDRAWN, official_mom_pct=0.55, value=None)
    with pytest.raises(GateError) as exc:
        check_fx_price_row(row)
    assert exc.value.code == "FX_MOM_UNEXPECTED"


def test_suppressed_fx_row_must_not_carry_official_mom():
    row = _fx_row(ObservationStatus.SUPPRESSED, official_mom_pct=-0.12, value=None)
    with pytest.raises(GateError) as exc:
        check_fx_price_row(row)
    assert exc.value.code == "FX_MOM_UNEXPECTED"


def test_withdrawn_fx_row_without_mom_passes():
    check_fx_price_row(_fx_row(ObservationStatus.WITHDRAWN, official_mom_pct=None, value=None))


# --------------------------------------------------------------------------- #
# 3 · SAFE 行级门禁：非法 scope 必须在构造业务键前被拦
# --------------------------------------------------------------------------- #
def test_conversion_row_with_illegal_scope_returns_enum_invalid():
    row = SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope="bogus",  # type: ignore[arg-type]
        currency="all",
        release_id="r1",
        settlement_mn=1816200.0,
        sale_mn=1446500.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    with pytest.raises(GateError) as exc:
        check_safe_conversion_row(row)
    assert exc.value.code == "ENUM_INVALID"

    # 直接取键也不能是 AttributeError
    with pytest.raises(ValueError) as key_exc:
        row.business_key()
    assert not isinstance(key_exc.value, AttributeError)
    assert "scope" in str(key_exc.value)


def test_conversion_row_single_side_missing_is_still_rejected():
    row = SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=Scope.CUSTOMER,
        currency="all",
        release_id="r1",
        settlement_mn=1680000.0,
        sale_mn=None,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    with pytest.raises(GateError) as exc:
        check_safe_conversion_row(row)
    assert exc.value.code == "INCONSISTENT_PAIR"


def test_legal_conversion_row_passes_and_key_is_built():
    row = SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=Scope.ALL,
        currency="all",
        release_id="r1",
        settlement_mn=1816200.0,
        sale_mn=1446500.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    assert check_safe_conversion_row(row) is row
    assert row.business_key()[2] == "all"
    assert row.net_mn() == 369700.0


def test_crossborder_row_requires_non_empty_scope_and_item():
    row = SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="",
        release_id="r1",
        income_mn=5133000.0,
        expenditure_mn=4616000.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    with pytest.raises(GateError) as exc:
        check_safe_crossborder_row(row)
    assert exc.value.code == "FIELD_INVALID"


# --------------------------------------------------------------------------- #
# 4 · SAFE 日期边界：只填 published_date，先校验 release 再验可见性
# --------------------------------------------------------------------------- #
def test_safe_boundary_fixture_has_no_published_at():
    rel = _datesafe_release()
    assert rel.published_at is None
    assert rel.published_date == date(2026, 11, 16)
    assert check_release(rel) is rel  # 先过发布门禁

    row = SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="non_bank_private",
        release_id="rel_safe_202610",
        income_mn=5133000.0,
        expenditure_mn=4616000.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    before = datetime.fromisoformat("2026-11-16T18:00:00+08:00")
    after = datetime.fromisoformat("2026-11-17T00:00:00+08:00")

    assert select_as_of([row], {"rel_safe_202610": rel}, before) == []
    assert len(select_as_of([row], {"rel_safe_202610": rel}, after)) == 1
