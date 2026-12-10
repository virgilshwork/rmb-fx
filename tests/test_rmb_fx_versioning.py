"""as_of 选版：发布时点边界、修订、撤回、同时刻冲突。"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    MacroObservation,
    ObservationStatus,
    Release,
)
from src.domains.rmb_fx.versioning import (
    SelectionError,
    VersionOrderUnverified,
    select_as_of,
    select_one,
)

FIXTURES = Path(__file__).parent / "fixtures" / "rmb_fx"
KEY = ("cn_cpi_yoy", date(2026, 10, 1), date(2026, 10, 31))


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _release_from(payload: dict) -> Release:
    return Release(
        release_id=payload["release_id"],
        source_url=payload["source_url"],
        source_vintage=payload["source_vintage"],
        source_timezone=payload["source_timezone"],
        availability_basis=AvailabilityBasis(payload["availability_basis"]),
        available_at=_dt(payload["available_at"]),
        fetched_at=_dt(payload["fetched_at"]),
        raw_uri=payload["raw_uri"],
        raw_sha256=payload["raw_sha256"],
        published_date=date.fromisoformat(payload["published_date"])
        if payload.get("published_date")
        else None,
        published_at=_dt(payload.get("published_at")),
    )


def _releases() -> dict[str, Release]:
    data = json.loads((FIXTURES / "releases.json").read_text(encoding="utf-8"))
    return {p["release_id"]: _release_from(p) for p in data["releases"]}


def _obs(payload: dict) -> MacroObservation:
    return MacroObservation(
        series_id=payload["series_id"],
        period_start=date.fromisoformat(payload["period_start"]),
        period_end=date.fromisoformat(payload["period_end"]),
        release_id=payload["release_id"],
        status=ObservationStatus(payload["status"]),
        source_locator=payload["source_locator"],
        value=payload["value"],
    )


def _cpi() -> list[MacroObservation]:
    data = json.loads((FIXTURES / "cpi_vintages.json").read_text(encoding="utf-8"))
    return [_obs(r) for r in data["observations"]]


# --------------------------------------------------------------------------- #
# 发布时点边界：仅核实日期的发布，在当日 18:00 不可见，次日 00:00 起可见
# --------------------------------------------------------------------------- #
def test_publication_boundary_date_only_release():
    releases = _releases()
    safe_release = releases["rel_safe_202610"]
    assert safe_release.available_at.isoformat() == "2026-11-17T00:00:00+08:00"

    obs = MacroObservation(
        series_id="safe_crossborder_total",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id="rel_safe_202610",
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B3",
        value=5133000.0,
    )
    key = ("safe_crossborder_total", date(2026, 10, 1), date(2026, 10, 31))

    before = datetime.fromisoformat("2026-11-16T18:00:00+08:00")
    after = datetime.fromisoformat("2026-11-17T00:00:00+08:00")

    assert select_one([obs], releases, before, key) is None
    picked = select_one([obs], releases, after, key)
    assert picked is not None and picked.status is ObservationStatus.REPORTED
    assert picked.available_at.isoformat() == "2026-11-17T00:00:00+08:00"


# --------------------------------------------------------------------------- #
# 修订：不同 as_of 读到不同版本
# --------------------------------------------------------------------------- #
def test_revision_surfaces_by_as_of():
    releases, observations = _releases(), _cpi()

    early = select_one(observations, releases, datetime.fromisoformat("2026-11-16T18:00:00+08:00"), KEY)
    assert early is not None and (early.value, early.release_id) == (2.3, "rel_cpi_v1")

    mid = select_one(observations, releases, datetime.fromisoformat("2026-12-01T00:00:00+08:00"), KEY)
    assert mid is not None and (mid.value, mid.release_id) == (2.3, "rel_cpi_v1")

    late = select_one(observations, releases, datetime.fromisoformat("2026-12-15T00:00:00+08:00"), KEY)
    assert late is not None and (late.value, late.release_id) == (2.4, "rel_cpi_v2_revised")


# --------------------------------------------------------------------------- #
# 撤回：不复活旧值
# --------------------------------------------------------------------------- #
def test_withdrawn_does_not_resurrect_previous_value():
    releases, observations = _releases(), _cpi()

    before_withdraw = select_one(
        observations, releases, datetime.fromisoformat("2026-12-20T00:00:00+08:00"), KEY
    )
    assert before_withdraw is not None and before_withdraw.value == 2.4

    after_withdraw = select_one(
        observations, releases, datetime.fromisoformat("2027-01-20T00:00:00+08:00"), KEY
    )
    assert after_withdraw is not None
    assert after_withdraw.status is ObservationStatus.WITHDRAWN
    assert after_withdraw.value is None
    assert after_withdraw.release_id == "rel_cpi_v3_withdrawn"


# --------------------------------------------------------------------------- #
# 同一 available_at 上内容不一致 → 不得择真
# --------------------------------------------------------------------------- #
def test_same_available_at_conflicting_values_raise():
    releases = _releases()
    data = json.loads((FIXTURES / "cpi_vintages.json").read_text(encoding="utf-8"))
    conflicting = [_obs(r) for r in data["conflicting_same_time"]]
    as_of = datetime.fromisoformat("2026-12-25T00:00:00+08:00")

    with pytest.raises(VersionOrderUnverified) as exc:
        select_as_of(conflicting, releases, as_of)
    assert exc.value.code == "VERSION_ORDER_UNVERIFIED"
    assert exc.value.release_ids == ("rel_dup_a", "rel_dup_b")


def test_same_available_at_identical_content_is_not_a_conflict():
    """同文件重抓、内容未变：不触发冲突，按 release_id 稳定择一。"""
    releases = _releases()
    data = json.loads((FIXTURES / "cpi_vintages.json").read_text(encoding="utf-8"))
    identical = [_obs(r) for r in data["identical_same_time"]]
    as_of = datetime.fromisoformat("2026-12-25T00:00:00+08:00")

    picked = select_as_of(identical, releases, as_of)
    assert len(picked) == 1
    assert picked[0].value == 2.4
    assert picked[0].release_id == "rel_dup_a"  # 稳定且仅代表内容对等


# --------------------------------------------------------------------------- #
# 边界输入
# --------------------------------------------------------------------------- #
def test_as_of_requires_timezone():
    releases = _releases()
    with pytest.raises(SelectionError) as exc:
        select_as_of(_cpi(), releases, datetime(2026, 12, 15))
    assert exc.value.code == "AS_OF_NAIVE"


def test_missing_release_is_an_error_not_a_silent_skip():
    observations = _cpi()
    with pytest.raises(SelectionError) as exc:
        select_as_of(observations, {}, datetime.fromisoformat("2026-12-15T00:00:00+08:00"))
    assert exc.value.code == "RELEASE_MISSING"


def test_nothing_visible_yet_returns_empty():
    releases = _releases()
    as_of = datetime.fromisoformat("2026-01-01T00:00:00+08:00")
    assert select_as_of(_cpi(), releases, as_of) == []
