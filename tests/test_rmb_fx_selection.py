"""共享选版内核（评审 P1-3）：FX / SAFE / 宏观都用真实契约对象验证。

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
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.versioning import (
    SelectionError,
    VersionOrderUnverified,
    select_as_of,
)
from src.domains.rmb_fx.gates import check_release

SHANGHAI = "Asia/Shanghai"
OCT = date(2026, 10, 1)


def _release(
    rid: str,
    *,
    basis: AvailabilityBasis = AvailabilityBasis.VERIFIED_TIMESTAMP,
    available_at: str,
    published_at: str | None = None,
    first_seen_at: str | None = None,
    fetched_at: str | None = None,
) -> Release:
    return Release(
        release_id=rid,
        source_url=f"https://example.invalid/{rid}",
        source_vintage=rid,
        source_timezone=SHANGHAI,
        availability_basis=basis,
        available_at=datetime.fromisoformat(available_at),
        fetched_at=datetime.fromisoformat(fetched_at or available_at),
        raw_uri=f"file://{rid}",
        raw_sha256=f"sha-{rid}",
        published_date=date.fromisoformat(published_at[:10]) if published_at else None,
        published_at=datetime.fromisoformat(published_at) if published_at else None,
        first_seen_at=datetime.fromisoformat(first_seen_at) if first_seen_at else None,
    )


def _crossborder(release_id: str, *, income: float, expenditure: float) -> SafeCrossborderMonthly:
    return SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="non_bank_private",
        release_id=release_id,
        income_mn=income,
        expenditure_mn=expenditure,
        status=ObservationStatus.REPORTED,
        source_locator="sheet:代客涉外收付款!B3:C3",
    )


def _conversion(release_id: str, scope: Scope, *, settlement: float, sale: float) -> SafeFxConversionMonthly:
    return SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=scope,
        currency="all",
        release_id=release_id,
        settlement_mn=settlement,
        sale_mn=sale,
        status=ObservationStatus.REPORTED,
        source_locator=f"sheet:结售汇!{scope.value}",
    )


# --------------------------------------------------------------------------- #
# 真实 SAFE 行通过发布边界测试（仅核实日期的发布 → 次日零点可见）
# --------------------------------------------------------------------------- #
def test_real_safe_crossborder_row_respects_publication_boundary():
    # 只核实到源站日期：published_date 填，published_at 必须为空
    rel = Release(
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
    assert rel.published_at is None
    assert check_release(rel) is rel  # 先过发布门禁
    row = _crossborder("rel_safe_202610", income=5133000.0, expenditure=4616000.0)

    before = datetime.fromisoformat("2026-11-16T18:00:00+08:00")
    after = datetime.fromisoformat("2026-11-17T00:00:00+08:00")

    assert select_as_of([row], {"rel_safe_202610": rel}, before) == []

    picked = select_as_of([row], {"rel_safe_202610": rel}, after)
    assert len(picked) == 1
    sel = picked[0]
    assert sel.value is None  # SAFE 行不折算成单值
    assert sel.payload is row
    assert sel.payload.scope == "non_bank_private"
    assert sel.payload.currency == "all"
    assert sel.payload.net_mn() == 517000.0  # 百万 → 5,170 亿元
    assert sel.available_at.isoformat() == "2026-11-17T00:00:00+08:00"


def test_safe_conversion_scopes_do_not_overwrite_each_other():
    rel = _release("r1", available_at="2026-11-17T00:00:00+08:00", published_at="2026-11-17T00:00:00+08:00")
    rows = [
        _conversion("r1", Scope.ALL, settlement=1816200.0, sale=1446500.0),
        _conversion("r1", Scope.CUSTOMER, settlement=1680000.0, sale=1500000.0),
    ]
    as_of = datetime.fromisoformat("2026-11-20T00:00:00+08:00")
    picked = select_as_of(rows, {"r1": rel}, as_of)

    assert len(picked) == 2
    by_scope = {sel.payload.scope: sel.payload for sel in picked}
    assert set(by_scope) == {Scope.ALL, Scope.CUSTOMER}
    assert by_scope[Scope.ALL].net_mn() == 369700.0
    assert by_scope[Scope.CUSTOMER].net_mn() == 180000.0


# --------------------------------------------------------------------------- #
# 真实 FX 行：修订与撤回
# --------------------------------------------------------------------------- #
def test_real_fx_row_revision_and_withdrawal():
    releases = {
        "fx_v1": _release("fx_v1", available_at="2026-11-02T10:00:00+08:00", published_at="2026-11-02T10:00:00+08:00"),
        "fx_v2": _release("fx_v2", available_at="2026-12-02T10:00:00+08:00", published_at="2026-12-02T10:00:00+08:00"),
        "fx_v3": _release("fx_v3", available_at="2027-01-05T10:00:00+08:00", published_at="2027-01-05T10:00:00+08:00"),
    }

    def row(release_id: str, value: float, status: ObservationStatus):
        return fx_row(release_id, value=value, status=status)

    observations = [
        row("fx_v1", 103.77, ObservationStatus.REPORTED),
        row("fx_v2", 103.81, ObservationStatus.REPORTED),
        row("fx_v3", 0.0, ObservationStatus.WITHDRAWN),
    ]

    early = select_as_of(observations, releases, datetime.fromisoformat("2026-11-10T00:00:00+08:00"))
    assert early[0].payload.value == 103.77

    revised = select_as_of(observations, releases, datetime.fromisoformat("2026-12-10T00:00:00+08:00"))
    assert revised[0].payload.value == 103.81

    withdrawn = select_as_of(observations, releases, datetime.fromisoformat("2027-01-10T00:00:00+08:00"))
    assert withdrawn[0].status is ObservationStatus.WITHDRAWN
    assert withdrawn[0].payload.value is None


def fx_row(release_id: str, *, value: float, status: ObservationStatus):
    from src.domains.rmb_fx.contracts import FxPriceMonthEnd

    return FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=OCT,
        release_id=release_id,
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=value if status is ObservationStatus.REPORTED else None,
        status=status,
        source_locator="announcement",
        official_mom_pct=0.55 if status is ObservationStatus.REPORTED else None,
    )


# --------------------------------------------------------------------------- #
# 内容签名：同值同状态但观测日不同 → 冲突（不得按 release_id 择一）
# --------------------------------------------------------------------------- #
def test_same_value_same_status_different_observation_date_is_a_conflict():
    rel_a = _release("dup_a", available_at="2026-12-20T10:00:00+08:00", published_at="2026-12-20T10:00:00+08:00")
    rel_b = _release("dup_b", available_at="2026-12-20T10:00:00+08:00", published_at="2026-12-20T10:00:00+08:00")

    def obs(release_id: str, observation_date: date):
        return MacroObservation(
            series_id="cn_cpi_yoy",
            period_start=OCT,
            period_end=date(2026, 10, 31),
            release_id=release_id,
            status=ObservationStatus.REPORTED,
            source_locator="sheet1!B2",
            value=2.3,
            observation_date=observation_date,
        )

    with pytest.raises(VersionOrderUnverified):
        select_as_of(
            [obs("dup_a", date(2026, 11, 9)), obs("dup_b", date(2026, 11, 10))],
            {"dup_a": rel_a, "dup_b": rel_b},
            datetime.fromisoformat("2026-12-25T00:00:00+08:00"),
        )


# --------------------------------------------------------------------------- #
# 首次发现与重抓分离
# --------------------------------------------------------------------------- #
def test_refetch_does_not_move_first_seen_availability():
    rel = _release(
        "seen",
        basis=AvailabilityBasis.FIRST_SEEN,
        available_at="2026-12-01T08:00:00+08:00",
        first_seen_at="2026-12-01T08:00:00+08:00",
        fetched_at="2026-12-05T08:00:00+08:00",  # 重抓时间更晚
    )
    row = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=OCT,
        period_end=date(2026, 10, 31),
        release_id="seen",
        status=ObservationStatus.REPORTED,
        source_locator="x",
        value=2.3,
    )
    as_of = datetime.fromisoformat("2026-12-02T00:00:00+08:00")
    picked = select_as_of([row], {"seen": rel}, as_of)
    assert len(picked) == 1, "重抓不应把首次可见时间推到 12-05"


def test_unselectable_object_reports_stable_error():
    class NotAContract:
        object_name = "unknown"

    rel = _release("r1", available_at="2026-11-09T09:30:00+08:00", published_at="2026-11-09T09:30:00+08:00")
    with pytest.raises(SelectionError) as exc:
        select_as_of([NotAContract()], {"r1": rel}, datetime.fromisoformat("2026-11-10T00:00:00+08:00"))
    assert exc.value.code == "NOT_SELECTABLE"
