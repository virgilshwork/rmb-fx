"""fx.price_month_end 隔离取值：各序列自有日历与口径、缺覆盖/缺报价分开、原始报价不改写。"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis, FxPriceMonthEnd, InstrumentKind, ObservationStatus, QuoteDirection,
    Release, TradingCalendarEntry,
)
from src.domains.rmb_fx.fx_monthly import CFETS, RULES, USDCNH, USDCNY, FxStore
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.view import ViewError

CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)
COV_START, COV_END = date(2026, 1, 1), date(2026, 12, 31)


def _release(rid, at):
    return Release(
        release_id=rid, source_url=f"https://example/{rid}", source_vintage=rid,
        source_timezone="Asia/Shanghai", availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=at, fetched_at=at + timedelta(hours=1),
        raw_uri=f"file://fixture/{rid}.xlsx", raw_sha256=f"sha-{rid}",
        published_date=at.date(), published_at=at,
    )


def publish_calendar(out: Path, entries, batch_id="cal-batch"):
    rows = [
        TradingCalendarEntry(calendar_version=cv, series_id=sid, calendar_date=d,
                             expected_value=exp, basis="official calendar",
                             coverage_start=COV_START, coverage_end=COV_END)
        for (cv, sid, d, exp) in entries
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="ref.trading_calendar",
                  object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_fx(out, *, rid, available_at, rows, batch_id=None):
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, available_at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)
    payload = [
        FxPriceMonthEnd(
            series_id=sid, report_month=month, release_id=rid, instrument_kind=kind,
            observed_date=observed, value=value, status=ObservationStatus(status),
            source_locator=f"sheet!{sid}", quote_direction=direction, time_basis=tb,
            official_mom_pct=mom,
        )
        for (sid, month, kind, observed, value, status, direction, tb, mom) in rows
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id or f"fx-{rid}", dataset="fx.price_month_end",
                  object_name="fx.price_month_end", schema_version="v1", rows=payload,
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel.path]).path


def standard_calendar(out: Path):
    """三个序列各自版本的日历：CNY 末个 10-30、CNH 末个 10-29（10-30 非观测日）、CFETS 10-30。"""
    return publish_calendar(out, [
        ("cal-cny-2026", USDCNY, date(2026, 10, 28), True),
        ("cal-cny-2026", USDCNY, date(2026, 10, 29), True),
        ("cal-cny-2026", USDCNY, date(2026, 10, 30), True),
        ("cal-cnh-2026", USDCNH, date(2026, 10, 28), True),
        ("cal-cnh-2026", USDCNH, date(2026, 10, 29), True),
        ("cal-cnh-2026", USDCNH, date(2026, 10, 30), False),  # 离岸港休市
        ("cal-cfets-2026", CFETS, date(2026, 10, 29), True),
        ("cal-cfets-2026", CFETS, date(2026, 10, 30), True),
    ])


def make_store(tmp_path, fx_batches):
    out = tmp_path / "s"
    cal = standard_calendar(out)
    store = FxStore()
    store.load([cal, *fx_batches])
    return store


# --------------------------------------------------------------------------- #
# 1 · 各序列应有观测日不同（不共享一个月末日期）
# --------------------------------------------------------------------------- #
def test_expected_observation_dates_are_per_series(tmp_path):
    store = make_store(tmp_path, [])
    cny = store.expected_observation(USDCNY, OCT)
    cnh = store.expected_observation(USDCNH, OCT)
    cfets = store.expected_observation(CFETS, OCT)
    assert cny == date(2026, 10, 30)
    assert cnh == date(2026, 10, 29)
    assert cfets == date(2026, 10, 30)
    assert len({cny, cnh, cfets}) > 1, "至少两个序列的应有观测日不同"
    # 各自规则与日历版本
    assert RULES[USDCNY].calendar_version != RULES[USDCNH].calendar_version
    assert RULES[USDCNY].time_basis != RULES[USDCNH].time_basis
    assert RULES[CFETS].instrument_kind == "index_level"
    assert RULES[CFETS].time_basis is None


# --------------------------------------------------------------------------- #
# 2 · 公布前不可见 / 达到可用时点后可见
# --------------------------------------------------------------------------- #
def test_bilateral_invisible_before_publication_then_visible(tmp_path):
    out = tmp_path / "s"
    fx = publish_fx(out, rid="rel_cny_oct", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), fx])

    before = store.get(USDCNY, OCT)
    assert before["state"] == "missing"
    assert before["as_of"] == "2026-10-31T23:59:59.999999+08:00"

    after = store.get(USDCNY, OCT, as_of=datetime(2026, 11, 2, 9, 30, tzinfo=CST))
    assert after["state"] == "value"
    assert after["value"] == 7.1234
    assert after["observed_date"] == "2026-10-30"
    assert after["expected_observed_date"] == "2026-10-30"


def test_cnh_uses_its_own_expected_date(tmp_path):
    out = tmp_path / "s"
    fx = publish_fx(out, rid="rel_cnh_oct", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                           7.1500, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), fx])
    got = store.get(USDCNH, OCT, as_of=datetime(2026, 11, 2, 9, 30, tzinfo=CST))
    assert got["state"] == "value"
    assert got["expected_observed_date"] == "2026-10-29"
    assert got["observed_date"] == "2026-10-29"
    assert got["calendar_version"] == "cal-cnh-2026"


# --------------------------------------------------------------------------- #
# 3 · 缺覆盖 vs 缺报价
# --------------------------------------------------------------------------- #
def test_calendar_uncovered_month_is_reported_separately(tmp_path):
    store = make_store(tmp_path, [])
    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, date(2027, 3, 1))
    assert exc.value.code == "CALENDAR_UNCOVERED"
    assert "2026-12-31" in exc.value.message


def test_missing_quote_does_not_backfill_or_borrow(tmp_path):
    """日历要求 10-30 的报价；只有 10-29 的有效报价，另一市场 10-30 有报价 → 仍缺，不借。"""
    out = tmp_path / "s"
    cny_prior_day = publish_fx(
        out, rid="rel_cny_1029", available_at=datetime(2026, 10, 30, 9, 0, tzinfo=CST),
        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
               7.1000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    cnh_expected_day = publish_fx(
        out, rid="rel_cnh_1030", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
        rows=[(USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
               7.1500, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), cny_prior_day, cnh_expected_day])

    got = store.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert got["state"] == "missing"
    assert got["value"] is None
    assert "no backfill" in got["reason"]
    # 同时另一个序列在同月有值，证明不是整月无数据
    assert store.get(USDCNH, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))["state"] == "value"


def test_withdrawn_does_not_resurrect(tmp_path):
    out = tmp_path / "s"
    base = publish_fx(out, rid="rel_cny_base", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    wd = publish_fx(out, rid="rel_cny_wd", available_at=datetime(2026, 11, 5, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           None, "withdrawn", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), base, wd])

    got = store.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert got["state"] == "withdrawn"
    assert got["value"] is None
    assert got["release_id"] == "rel_cny_wd"


# --------------------------------------------------------------------------- #
# 4 · 原始报价语义（不改写、不倒数）+ 指数口径
# --------------------------------------------------------------------------- #
def test_quote_direction_and_time_basis_are_preserved(tmp_path):
    out = tmp_path / "s"
    fx = publish_fx(out, rid="rel_sem", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[
                        (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                         7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                        (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                         1.0 / 7.15, "reported", QuoteDirection.USD_PER_CNY, "17:00 HKT closing", None),
                    ])
    store = FxStore()
    store.load([standard_calendar(out), fx])
    at = datetime(2026, 11, 10, tzinfo=CST)

    cny = store.get(USDCNY, OCT, as_of=at)
    assert cny["value"] == 7.1234, "不得倒数或改写原值"
    assert cny["quote_direction"] == "cny_per_usd"
    assert cny["time_basis"] == "16:30 CST closing"

    cnh = store.get(USDCNH, OCT, as_of=at)
    assert cnh["quote_direction"] == "usd_per_cny", "原始报价方向原样保留"
    assert cnh["value"] == 1.0 / 7.15, "仍按原方向存值，不做换算"


def test_cfets_index_has_observed_date_and_official_mom_without_quote_direction(tmp_path):
    out = tmp_path / "s"
    fx = publish_fx(out, rid="rel_cfets", available_at=datetime(2026, 11, 2, 16, 30, tzinfo=CST),
                    rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                           103.77, "reported", None, None, 0.55)])
    store = FxStore()
    store.load([standard_calendar(out), fx])
    got = store.get(CFETS, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert got["state"] == "value"
    assert got["value"] == 103.77
    assert got["observed_date"] == "2026-10-30"
    assert got["instrument_kind"] == "index_level"
    assert got["quote_direction"] is None
    assert got["official_mom_pct"] == 0.55


# --------------------------------------------------------------------------- #
# 5 · 同刻候选比较（含 observed_date）
# --------------------------------------------------------------------------- #
def test_same_instant_same_value_but_different_observed_date_is_rejected(tmp_path):
    at = datetime(2026, 11, 2, 9, 30, tzinfo=CST)
    out = tmp_path / "s"
    cand_a = publish_fx(out, rid="rel_same_a", available_at=at,
                        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                                7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    cand_b = publish_fx(out, rid="rel_same_b", available_at=at,
                        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                                7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), cand_a, cand_b])
    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, OCT, as_of=at)
    assert exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"
    assert "rel_same_a" in exc.value.message and "rel_same_b" in exc.value.message


def test_same_instant_identical_payload_is_not_ambiguous(tmp_path):
    at = datetime(2026, 11, 2, 9, 30, tzinfo=CST)
    out = tmp_path / "s"
    mk = lambda rid: publish_fx(
        out, rid=rid, available_at=at,
        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
               7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), mk("rel_dup_x"), mk("rel_dup_y")])
    got = store.get(USDCNY, OCT, as_of=at)
    assert got["state"] == "value" and got["value"] == 7.1234
