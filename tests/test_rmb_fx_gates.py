"""门禁：业务键与引用、SAFE 双金额列、发布时点边界、状态-数值一致性。"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    Layer,
    MacroObservation,
    ObservationStatus,
    Release,
    ReportSnapshot,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.gates import (
    GateError,
    check_as_of_order,
    check_business_key_unique,
    check_object_layer,
    check_period,
    check_references,
    check_release,
    check_safe_double_column,
    check_status_value_consistency,
)

FIXTURES = Path(__file__).parent / "fixtures" / "rmb_fx"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _release_from(payload: dict) -> Release:
    def _dt(key: str):
        value = payload.get(key)
        return datetime.fromisoformat(value) if value else None

    def _d(key: str):
        value = payload.get(key)
        return date.fromisoformat(value) if value else None

    return Release(
        release_id=payload["release_id"],
        source_url=payload["source_url"],
        source_vintage=payload["source_vintage"],
        source_timezone=payload["source_timezone"],
        availability_basis=AvailabilityBasis(payload["availability_basis"]),
        available_at=_dt("available_at"),
        fetched_at=_dt("fetched_at"),
        raw_uri=payload["raw_uri"],
        raw_sha256=payload["raw_sha256"],
        published_date=_d("published_date"),
        published_at=_dt("published_at"),
    )


def _releases() -> dict[str, Release]:
    return {p["release_id"]: _release_from(p) for p in _load("releases.json")["releases"]}


# --------------------------------------------------------------------------- #
# 发布时点边界（verified_date_only → 源站时区次日零点）
# --------------------------------------------------------------------------- #
def test_date_only_release_available_at_next_midnight_in_source_tz():
    rel = _releases()["rel_safe_202610"]
    assert rel.available_at.isoformat() == "2026-11-17T00:00:00+08:00"
    assert check_release(rel) is rel


def test_date_only_release_rejects_same_day_midnight():
    rel = _releases()["rel_safe_202610"]
    bad = Release(
        **{
            **rel.__dict__,
            "available_at": datetime.fromisoformat("2026-11-16T00:00:00+08:00"),
        }
    )
    with pytest.raises(GateError) as exc:
        check_release(bad)
    assert exc.value.code == "AVAILABLE_AT_MISMATCH"


def test_verified_timestamp_requires_equal_available_at():
    rel = _releases()["rel_cpi_v1"]
    assert check_release(rel) is rel

    bad = Release(
        **{**rel.__dict__, "available_at": datetime.fromisoformat("2026-11-10T00:00:00+08:00")}
    )
    with pytest.raises(GateError) as exc:
        check_release(bad)
    assert exc.value.code == "AVAILABLE_AT_MISMATCH"


def test_first_seen_requires_explicit_first_seen_at():
    """首次发现与本次抓取分离：重抓不得推迟历史可见时间。"""
    rel = _releases()["rel_cpi_v1"]
    ts = datetime.fromisoformat("2026-11-12T08:00:00+08:00")
    seen = Release(
        **{
            **rel.__dict__,
            "availability_basis": AvailabilityBasis.FIRST_SEEN,
            "published_at": None,
            "published_date": None,
            "available_at": ts,
            "first_seen_at": ts,
            "fetched_at": datetime.fromisoformat("2026-12-01T08:00:00+08:00"),
        }
    )
    assert check_release(seen) is seen

    missing = Release(**{**seen.__dict__, "first_seen_at": None})
    with pytest.raises(GateError) as exc:
        check_release(missing)
    assert exc.value.code == "FIRST_SEEN_MISSING"


def test_release_requires_aware_timestamps():
    rel = _releases()["rel_cpi_v1"]
    naive = Release(**{**rel.__dict__, "available_at": datetime(2026, 11, 9, 9, 30)})
    with pytest.raises(GateError) as exc:
        check_release(naive)
    assert exc.value.code == "NAIVE_DATETIME"


def test_release_rejects_unknown_timezone():
    rel = _releases()["rel_cpi_v1"]
    bad = Release(**{**rel.__dict__, "source_timezone": "Mars/Olympus"})
    with pytest.raises(GateError) as exc:
        check_release(bad)
    assert exc.value.code == "TZ_UNKNOWN"


# --------------------------------------------------------------------------- #
# 状态 ↔ 数值
# --------------------------------------------------------------------------- #
def test_reported_requires_value_and_non_reported_forbids_it():
    check_status_value_consistency(ObservationStatus.REPORTED, 2.3)
    check_status_value_consistency(ObservationStatus.WITHDRAWN, None)

    with pytest.raises(GateError) as exc:
        check_status_value_consistency(ObservationStatus.REPORTED, None)
    assert exc.value.code == "VALUE_MISSING"

    with pytest.raises(GateError) as exc:
        check_status_value_consistency(ObservationStatus.SUPPRESSED, 1.0)
    assert exc.value.code == "VALUE_UNEXPECTED"


# --------------------------------------------------------------------------- #
# SAFE 双金额列
# --------------------------------------------------------------------------- #
def test_safe_double_column_both_sides_present_when_reported():
    check_safe_double_column(5133000.0, 4616000.0, ObservationStatus.REPORTED, labels="涉外收付款")


def test_safe_double_column_single_side_missing_is_rejected():
    with pytest.raises(GateError) as exc:
        check_safe_double_column(3200000.0, None, ObservationStatus.REPORTED, labels="涉外收付款")
    assert exc.value.code == "INCONSISTENT_PAIR"


def test_safe_double_column_suppressed_must_be_empty():
    check_safe_double_column(None, None, ObservationStatus.SUPPRESSED, labels="涉外收付款")

    with pytest.raises(GateError) as exc:
        check_safe_double_column(None, 100.0, ObservationStatus.SUPPRESSED, labels="涉外收付款")
    assert exc.value.code == "INCONSISTENT_PAIR"


def test_safe_fixture_single_side_rows_are_flagged():
    """夹具里的单边缺失行必须被门禁识别（同一批数据的正/负样例）。"""
    data = _load("safe_202610.json")
    bad_rows = [
        SafeCrossborderMonthly(
            period_month=date.fromisoformat(r["period_month"]),
            item=r["item"],
            currency=r["currency"],
            scope=r["scope"],
            release_id=r["release_id"],
            income_mn=r["income_mn"],
            expenditure_mn=r["expenditure_mn"],
            status=ObservationStatus(r["status"]),
            source_locator=r["source_locator"],
        )
        for r in data["crossborder"]
    ]
    failures = []
    for row in bad_rows:
        try:
            check_safe_double_column(
                row.income_mn, row.expenditure_mn, row.status, labels=f"crossborder:{row.item}"
            )
        except GateError as exc:
            failures.append((row.item, exc.code))

    assert failures == [("goods", "INCONSISTENT_PAIR")]
    assert [r.item for r in bad_rows] == ["total", "goods", "services"]


def test_safe_conversion_fixture_pairs():
    data = _load("safe_202610.json")
    rows = [
        SafeFxConversionMonthly(
            period_month=date.fromisoformat(r["period_month"]),
            item=r["item"],
            scope=Scope(r["scope"]),
            currency=r["currency"],
            release_id=r["release_id"],
            settlement_mn=r["settlement_mn"],
            sale_mn=r["sale_mn"],
            status=ObservationStatus(r["status"]),
            source_locator=r["source_locator"],
        )
        for r in data["conversion"]
    ]
    ok = rows[0]
    check_safe_double_column(ok.settlement_mn, ok.sale_mn, ok.status, labels="结售汇")
    assert ok.net_mn() == 369700.0  # 百万 = 3,697 亿元

    with pytest.raises(GateError) as exc:
        check_safe_double_column(
            rows[1].settlement_mn, rows[1].sale_mn, rows[1].status, labels="代客结售汇"
        )
    assert exc.value.code == "INCONSISTENT_PAIR"


# --------------------------------------------------------------------------- #
# 业务键与引用
# --------------------------------------------------------------------------- #
def test_duplicate_business_key_is_rejected():
    obs = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id="rel_cpi_v1",
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B2",
        value=2.3,
    )
    check_business_key_unique([obs])

    with pytest.raises(GateError) as exc:
        check_business_key_unique([obs, obs])
    assert exc.value.code == "DUPLICATE_BUSINESS_KEY"


def test_same_period_different_release_is_not_duplicate():
    base = dict(
        series_id="cn_cpi_yoy",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B2",
        value=2.3,
    )
    check_business_key_unique(
        [MacroObservation(release_id="rel_cpi_v1", **base),
         MacroObservation(release_id="rel_cpi_v2_revised", **base)]
    )


def test_reference_must_exist():
    rels = _releases()
    obs = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id="rel_cpi_v1",
        status=ObservationStatus.REPORTED,
        source_locator="x",
        value=2.3,
    )
    check_references([obs], release_ids=list(rels), series_ids=["cn_cpi_yoy"])

    with pytest.raises(GateError) as exc:
        check_references([obs], release_ids=["other"], series_ids=["cn_cpi_yoy"])
    assert exc.value.code == "REFERENCE_INVALID"

    with pytest.raises(GateError) as exc:
        check_references([obs], release_ids=list(rels), series_ids=["other_series"])
    assert exc.value.code == "REFERENCE_INVALID"


# --------------------------------------------------------------------------- #
# 其它基础门禁
# --------------------------------------------------------------------------- #
def test_period_order():
    check_period(date(2026, 10, 1), date(2026, 10, 31))
    with pytest.raises(GateError) as exc:
        check_period(date(2026, 10, 31), date(2026, 10, 1))
    assert exc.value.code == "PERIOD_INVERTED"


def test_as_of_must_not_exceed_generated_at():
    as_of = datetime.fromisoformat("2026-11-17T00:00:00+08:00")
    check_as_of_order(as_of, datetime.fromisoformat("2026-11-18T09:00:00+08:00"))
    with pytest.raises(GateError) as exc:
        check_as_of_order(as_of, datetime.fromisoformat("2026-11-16T00:00:00+08:00"))
    assert exc.value.code == "AS_OF_AFTER_GENERATED"


def test_report_snapshot_must_not_be_published_as_canonical():
    snap = ReportSnapshot(
        report_month=date(2026, 11, 1),
        report_kind="official",
        report_version=1,
        as_of=datetime.fromisoformat("2026-11-17T00:00:00+08:00"),
        generated_at=datetime.fromisoformat("2026-11-18T09:00:00+08:00"),
        rules_version="v1",
        manifest_uri="file://m.json",
        manifest_sha256="sha-m",
    )
    check_object_layer(snap, Layer.REPORT)
    with pytest.raises(GateError) as exc:
        check_object_layer(snap, Layer.CANONICAL)
    assert exc.value.code == "LAYER_MISMATCH"
