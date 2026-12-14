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


def publish_calendar(out: Path, entries, batch_id="cal-batch", basis="official calendar"):
    rows = [
        TradingCalendarEntry(calendar_version=cv, series_id=sid, calendar_date=d,
                             expected_value=exp, basis=basis,
                             coverage_start=COV_START, coverage_end=COV_END)
        for (cv, sid, d, exp) in entries
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="ref.trading_calendar",
                  object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_calendar_cov(out: Path, entries, batch_id="cal-cov-batch"):
    """带自定义 coverage 区间的日历批次：entries=(cv, sid, calendar_date, expected, cov_start, cov_end)。"""
    rows = [
        TradingCalendarEntry(calendar_version=cv, series_id=sid, calendar_date=d,
                             expected_value=exp, basis="official calendar",
                             coverage_start=cs, coverage_end=ce)
        for (cv, sid, d, exp, cs, ce) in entries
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


SEP = date(2026, 9, 1)


def calendar_two_months(out: Path, basis="official calendar"):
    """9 月与 10 月两个月的日历：CNY 月末 30/30、CNH 29/29（10-30 非观测日）、CFETS 30/30。"""
    return publish_calendar(out, [
        ("cal-cny-2026", USDCNY, date(2026, 9, 30), True),
        ("cal-cny-2026", USDCNY, date(2026, 10, 30), True),
        ("cal-cnh-2026", USDCNH, date(2026, 9, 29), True),
        ("cal-cnh-2026", USDCNH, date(2026, 10, 29), True),
        ("cal-cnh-2026", USDCNH, date(2026, 10, 30), False),
        ("cal-cfets-2026", CFETS, date(2026, 9, 30), True),
        ("cal-cfets-2026", CFETS, date(2026, 10, 30), True),
    ], batch_id="cal-two-months", basis=basis)


def publish_fx_meta(out, *, rid, available_at, rows, source_url, raw_uri, raw_sha256,
                    availability=AvailabilityBasis.VERIFIED_TIMESTAMP, batch_id=None):
    """带可核对来源元数据的 fx 批次（用于来源分级测试）。"""
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[Release(
                      release_id=rid, source_url=source_url, source_vintage=rid,
                      source_timezone="Asia/Shanghai", availability_basis=availability,
                      available_at=available_at, fetched_at=available_at + timedelta(hours=1),
                      raw_uri=raw_uri, raw_sha256=raw_sha256,
                      published_date=available_at.date(), published_at=available_at)],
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
    cfets_other_market = publish_fx(
        out, rid="rel_cfets_1030", available_at=datetime(2026, 10, 30, 16, 30, tzinfo=CST),
        rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
               103.77, "reported", None, None, 0.55)])
    store = FxStore()
    store.load([standard_calendar(out), cny_prior_day, cnh_expected_day, cfets_other_market])
    at = datetime(2026, 11, 10, tzinfo=CST)

    got = store.get(USDCNY, OCT, as_of=at)
    assert got["state"] == "missing"
    assert got["value"] is None
    assert got["observed_date"] is None
    assert got["expected_observed_date"] == "2026-10-30"
    assert got["error_code"] == "OBSERVATION_MISSING"
    assert "no backfill" in got["reason"]
    # 同时另一个序列在同月有值，证明不是整月无数据；另一市场 10-30 的报价也不被借用
    assert store.get(USDCNH, OCT, as_of=at)["state"] == "value"
    assert store.get(CFETS, OCT, as_of=at)["value"] == 103.77

    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, OCT, as_of=at, require_observation=True)
    assert exc.value.code == "OBSERVATION_MISSING"
    assert "2026-10-30" in exc.value.message


def test_calendar_uncovered_vs_observation_missing_separated(tmp_path):
    """缺覆盖（日历不覆盖该月）与缺报价（日历应有、无可见报价）必须是两个不同错误码。"""
    out = tmp_path / "s"
    prior = publish_fx(
        out, rid="rel_cny_1029_sep", available_at=datetime(2026, 10, 30, 9, 0, tzinfo=CST),
        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
               7.1000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), prior])
    at = datetime(2026, 11, 10, tzinfo=CST)

    missing = store.get(USDCNY, OCT, as_of=at)
    assert missing["state"] == "missing"
    assert missing["error_code"] == "OBSERVATION_MISSING"

    with pytest.raises(ViewError) as exc_missing:
        store.get(USDCNY, OCT, as_of=at, require_observation=True)
    assert exc_missing.value.code == "OBSERVATION_MISSING"

    with pytest.raises(ViewError) as exc_uncovered:
        store.get(USDCNY, date(2027, 3, 1))
    assert exc_uncovered.value.code == "CALENDAR_UNCOVERED"
    assert exc_uncovered.value.code != exc_missing.value.code


def test_calendar_coverage_gap_and_version_isolation_uncovered(tmp_path):
    """同月内两段覆盖之间留空洞 → CALENDAR_UNCOVERED；日历版本不匹配也 → CALENDAR_UNCOVERED。"""
    out = tmp_path / "gap"
    gap = publish_calendar_cov(out, [
        ("cal-cny-2026", USDCNY, date(2026, 9, 30), True, date(2026, 1, 1), date(2026, 10, 15)),
        ("cal-cny-2026", USDCNY, date(2026, 10, 10), True, date(2026, 1, 1), date(2026, 10, 15)),
        ("cal-cny-2026", USDCNY, date(2026, 10, 31), True, date(2026, 10, 20), date(2026, 12, 31)),
        ("cal-cny-2026", USDCNY, date(2026, 10, 20), True, date(2026, 10, 20), date(2026, 12, 31)),
    ], batch_id="cal-gap")
    store = FxStore()
    store.load([gap])

    # 10 月横跨两段之间 10-16..10-19 的空洞：min..max 看似覆盖，实际无单一连续区间覆盖整月
    with pytest.raises(ViewError) as exc:
        store.expected_observation(USDCNY, OCT)
    assert exc.value.code == "CALENDAR_UNCOVERED"
    assert "2026-10-15" in exc.value.message and "2026-10-20" in exc.value.message

    # 完整落在第一段内的月份仍然可用
    assert store.expected_observation(USDCNY, date(2026, 9, 1)) == date(2026, 9, 30)

    # 序列只带别的日历版本 → 同样 CALENDAR_UNCOVERED（不共享日历）
    out2 = tmp_path / "ver"
    wrong_ver = publish_calendar_cov(out2, [
        ("cal-cnh-2025", USDCNH, date(2026, 10, 29), True, date(2026, 1, 1), date(2026, 12, 31)),
    ], batch_id="cal-wrong-ver")
    store2 = FxStore()
    store2.load([wrong_ver])
    with pytest.raises(ViewError) as exc2:
        store2.expected_observation(USDCNH, OCT)
    assert exc2.value.code == "CALENDAR_UNCOVERED"
    assert "cal-cnh-2026" in exc2.value.message


def test_withdrawn_does_not_resurrect_or_backfill_prior_day(tmp_path):
    """前一交易日有报价、当月初版也有报价，最新可见版本撤回 → withdrawn，不复活也不回填。"""
    out = tmp_path / "s"
    prior = publish_fx(out, rid="rel_cny_1029_wd", available_at=datetime(2026, 10, 30, 9, 0, tzinfo=CST),
                       rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                              7.1000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    base = publish_fx(out, rid="rel_cny_base_wd", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    wd = publish_fx(out, rid="rel_cny_wd", available_at=datetime(2026, 11, 5, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           None, "withdrawn", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), prior, base, wd])
    at = datetime(2026, 11, 10, tzinfo=CST)

    got = store.get(USDCNY, OCT, as_of=at)
    assert got["state"] == "withdrawn"
    assert got["value"] is None
    assert got["release_id"] == "rel_cny_wd"
    assert got["observed_date"] == "2026-10-30"
    assert got["error_code"] is None, "撤回不得混报为 OBSERVATION_MISSING"

    strict = store.get(USDCNY, OCT, as_of=at, require_observation=True)
    assert strict["state"] == "withdrawn" and strict["value"] is None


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


# --------------------------------------------------------------------------- #
# T2 · 先定观测日再按时点选版 / 同刻业务字段比对
# --------------------------------------------------------------------------- #
def test_expected_date_selected_before_available_at_ordering(tmp_path):
    """应有观测日的同刻冲突不被更晚的非应有观测日记录掩盖；无关日噪音也不阻断清晰报价。"""
    out = tmp_path / "a"
    # 应有观测日 10-30：11-02 09:30 两条同刻异值候选
    a1 = publish_fx(out, rid="rel_e_1029", available_at=datetime(2026, 11, 3, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                           7.2000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    a2 = publish_fx(out, rid="rel_e_1030_a", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    a3 = publish_fx(out, rid="rel_e_1030_b", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.9999, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), a1, a2, a3])
    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"

    # 反向：应有观测日清晰唯一，非应有观测日在更晚时点冲突 → 正常返回，不被噪音阻断
    out2 = tmp_path / "b"
    b1 = publish_fx(out2, rid="rel_c_1030", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    b2 = publish_fx(out2, rid="rel_n_1029_x", available_at=datetime(2026, 11, 3, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                           7.2000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    b3 = publish_fx(out2, rid="rel_n_1029_y", available_at=datetime(2026, 11, 3, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                           7.3000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store2 = FxStore()
    store2.load([standard_calendar(out2), b1, b2, b3])
    got = store2.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert got["state"] == "value"
    assert got["value"] == 7.1234
    assert got["observed_date"] == "2026-10-30"


def test_same_instant_same_date_different_direction_or_time_basis_rejected(tmp_path):
    """同刻、同观测日、同值，但报价方向或取价口径不同 → FX_AVAILABLE_AT_AMBIGUOUS。"""
    at = datetime(2026, 11, 2, 9, 30, tzinfo=CST)
    out = tmp_path / "dir"
    d1 = publish_fx(out, rid="rel_dir_a", available_at=at,
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    d2 = publish_fx(out, rid="rel_dir_b", available_at=at,
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.USD_PER_CNY, "16:30 CST closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), d1, d2])
    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"

    out2 = tmp_path / "tb"
    t1 = publish_fx(out2, rid="rel_tb_a", available_at=at,
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    t2 = publish_fx(out2, rid="rel_tb_b", available_at=at,
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.1234, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None)])
    store2 = FxStore()
    store2.load([standard_calendar(out2), t1, t2])
    with pytest.raises(ViewError) as exc2:
        store2.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert exc2.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"


# --------------------------------------------------------------------------- #
# T2 · 序列口径校验与自算可比性
# --------------------------------------------------------------------------- #
def test_series_basis_mismatch_is_blocked(tmp_path):
    """序列登记口径与行不符即 FX_BASIS_MISMATCH；指数口径不得带方向/取价口径。"""
    out = tmp_path / "basis"
    wrong_tb = publish_fx(out, rid="rel_basis_cnh_on_cny",
                          available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                          rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                                 7.1234, "reported", QuoteDirection.CNY_PER_USD,
                                 "17:00 HKT closing", None)])
    store = FxStore()
    store.load([standard_calendar(out), wrong_tb])
    with pytest.raises(ViewError) as exc:
        store.get(USDCNY, OCT, as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert exc.value.code == "FX_BASIS_MISMATCH"
    assert "17:00 HKT closing" in exc.value.message

    # 指数口径的行若带方向/取价口径，行级门禁先拒（FX_KIND_CONFLICT）；
    # 视图层校验用同一函数直接验证，防止绕过门禁的数据进入。
    from src.domains.rmb_fx.fx_monthly import RULES as FX_RULES, _validate_series_basis
    with pytest.raises(ViewError) as exc2:
        _validate_series_basis(FX_RULES[CFETS], {"instrument_kind": "index_level",
                                                 "quote_direction": "cny_per_usd",
                                                 "time_basis": None})
    assert exc2.value.code == "FX_BASIS_MISMATCH"


def test_check_fx_comparable_blocks_cross_series_direction_or_time_basis(tmp_path):
    """同口径放行；跨序列/跨方向/跨取价口径/跨类型全部 FX_BASIS_MISMATCH，不自动倒数。"""
    from src.domains.rmb_fx.fx_monthly import check_fx_comparable
    out = tmp_path / "cmp"
    same = publish_fx(out, rid="rel_cmp", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.1234, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                            (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                             7.1500, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
                            (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                             103.77, "reported", None, None, 0.55)])
    store = FxStore()
    store.load([standard_calendar(out), same])
    at = datetime(2026, 11, 10, tzinfo=CST)
    cny = store.get(USDCNY, OCT, as_of=at)
    cnh = store.get(USDCNH, OCT, as_of=at)
    cfets = store.get(CFETS, OCT, as_of=at)

    check_fx_comparable(cny, cny)           # 同口径两期
    check_fx_comparable(cfets, cfets)       # 指数两期，方向均 None

    with pytest.raises(ViewError) as exc:
        check_fx_comparable(cny, cnh)       # 跨序列 + 跨取价口径
    assert exc.value.code == "FX_BASIS_MISMATCH"

    flipped = {**cny, "quote_direction": "usd_per_cny"}
    with pytest.raises(ViewError) as exc2:
        check_fx_comparable(cny, flipped)   # 跨报价方向，不自动倒数
    assert exc2.value.code == "FX_BASIS_MISMATCH"
    assert "usd_per_cny" in exc2.value.message

    other_basis = {**cny, "time_basis": "17:00 HKT closing"}
    with pytest.raises(ViewError) as exc3:
        check_fx_comparable(cny, other_basis)
    assert exc3.value.code == "FX_BASIS_MISMATCH"

    with pytest.raises(ViewError) as exc4:
        check_fx_comparable(cny, cfets)     # 跨类型
    assert exc4.value.code == "FX_BASIS_MISMATCH"


# --------------------------------------------------------------------------- #
# T3 · 9 月基期 / 10 月环比 / Flash / 来源分级
# --------------------------------------------------------------------------- #
def test_sep_base_oct_mom_computed_and_official_separated(tmp_path):
    """9 月基期 + 10 月环比：自算与官方分字段分来源；三条序列同口径时 Flash 可出结论。"""
    out = tmp_path / "s"
    cal = calendar_two_months(out)
    sep = publish_fx(out, rid="rel_sep", available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                     rows=[
                         (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                          7.0000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                         (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29),
                          7.0900, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
                         (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30),
                          103.20, "reported", None, None, None),
                     ])
    oct_ = publish_fx(out, rid="rel_oct", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[
                          (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                          (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29),
                           7.1500, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
                          (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                           103.77, "reported", None, None, 0.55),
                      ])
    store = FxStore()
    store.load([cal, sep, oct_])
    at = datetime(2026, 11, 10, tzinfo=CST)

    cny = store.compute_mom(USDCNY, OCT, as_of=at)
    assert cny["mom_status"] == "ok"
    assert cny["self_mom_pct"] == (7.0700 - 7.0000) / 7.0000 * 100.0
    assert cny["self_mom_source"] == "computed:fx.price_month_end"
    assert cny["official_mom_pct"] is None and cny["official_mom_source"] is None

    cfets = store.compute_mom(CFETS, OCT, as_of=at)
    assert cfets["mom_status"] == "ok"
    assert cfets["self_mom_pct"] == (103.77 - 103.20) / 103.20 * 100.0
    assert cfets["self_mom_source"] == "computed:fx.price_month_end"
    assert cfets["official_mom_pct"] == 0.55
    assert cfets["official_mom_source"] == "official:cfets.announcement"

    flash = store.flash_report([USDCNY, USDCNH, CFETS], OCT, as_of=at)
    assert flash["flash_status"] == "ready"
    assert flash["blockers"] == []
    assert flash["conclusion"][USDCNY]["self_mom_pct"] == (7.07 - 7.00) / 7.00 * 100.0
    assert flash["conclusion"][CFETS]["official_mom_pct"] == 0.55
    assert flash["conclusion"][CFETS]["self_mom_source"] == "computed:fx.price_month_end"
    assert set(flash["provenance"]) == {"synthetic_fixture", "verifiable_source"}


def test_official_mom_present_but_self_base_missing_blocks_flash(tmp_path):
    """官方环比存在（0.55）但 9 月基期缺失：官方值不冒充自算，Flash 仍阻断。"""
    out = tmp_path / "s"
    cal = calendar_two_months(out)
    oct_ = publish_fx(out, rid="rel_cfets_oct", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                             103.77, "reported", None, None, 0.55)])
    store = FxStore()
    store.load([cal, oct_])
    at = datetime(2026, 11, 10, tzinfo=CST)

    res = store.compute_mom(CFETS, OCT, as_of=at)
    assert res["official_mom_pct"] == 0.55
    assert res["official_mom_source"] == "official:cfets.announcement"
    assert res["self_mom_pct"] is None
    assert res["self_mom_source"] is None
    assert res["mom_status"] == "blocked"
    assert res["blocker_code"] == "BASE_OBSERVATION_MISSING"

    flash = store.flash_report([CFETS], OCT, as_of=at)
    assert flash["flash_status"] == "blocked"
    assert flash["conclusion"] is None
    assert flash["blockers"][0]["code"] == "BASE_OBSERVATION_MISSING"

    with pytest.raises(ViewError) as exc:
        store.flash_report([CFETS], OCT, as_of=at, raise_on_block=True)
    assert exc.value.code == "FLASH_BLOCKED"


def test_base_invisible_withdrawn_zero_or_basis_mismatch_blocks_mom_and_flash(tmp_path):
    """基期不可见 / 已撤回 / 零值 / 方向口径不匹配：均阻断环比与 Flash，不补零不倒数。"""
    at = datetime(2026, 11, 10, tzinfo=CST)

    # (a) 基期在 as_of 尚不可见，推后 as_of 后就绪
    out_a = tmp_path / "a"
    cal_a = calendar_two_months(out_a)
    sep_late = publish_fx(out_a, rid="rel_sep_late",
                          available_at=datetime(2026, 11, 20, 9, 30, tzinfo=CST),
                          rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                                 7.0000, "reported", QuoteDirection.CNY_PER_USD,
                                 "16:30 CST closing", None)])
    oct_a = publish_fx(out_a, rid="rel_oct_a", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                              7.0700, "reported", QuoteDirection.CNY_PER_USD,
                              "16:30 CST closing", None)])
    store_a = FxStore()
    store_a.load([cal_a, sep_late, oct_a])
    blocked = store_a.compute_mom(USDCNY, OCT, as_of=at)
    assert blocked["mom_status"] == "blocked"
    assert blocked["blocker_code"] == "BASE_OBSERVATION_MISSING"
    assert blocked["self_mom_pct"] is None
    assert store_a.flash_report([USDCNY], OCT, as_of=at)["flash_status"] == "blocked"
    ready = store_a.compute_mom(USDCNY, OCT, as_of=datetime(2026, 11, 25, tzinfo=CST))
    assert ready["mom_status"] == "ok"

    # (b) 基期已撤回
    out_b = tmp_path / "b"
    cal_b = calendar_two_months(out_b)
    sep_b = publish_fx(out_b, rid="rel_sep_b", available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                              7.0000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    wd_b = publish_fx(out_b, rid="rel_sep_wd", available_at=datetime(2026, 10, 20, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                             None, "withdrawn", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    oct_b = publish_fx(out_b, rid="rel_oct_b", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                              7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store_b = FxStore()
    store_b.load([cal_b, sep_b, wd_b, oct_b])
    res_b = store_b.compute_mom(USDCNY, OCT, as_of=at)
    assert res_b["blocker_code"] == "OBSERVATION_WITHDRAWN"
    assert res_b["self_mom_pct"] is None

    # (c) 基期零值：不补零、不除零
    out_c = tmp_path / "c"
    cal_c = calendar_two_months(out_c)
    sep_c = publish_fx(out_c, rid="rel_sep_zero", available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                              0.0, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    oct_c = publish_fx(out_c, rid="rel_oct_c", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                              7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store_c = FxStore()
    store_c.load([cal_c, sep_c, oct_c])
    res_c = store_c.compute_mom(USDCNY, OCT, as_of=at)
    assert res_c["blocker_code"] == "BASE_VALUE_ZERO"
    assert res_c["self_mom_pct"] is None

    # (d) 基期与当期报价方向不一致：不倒数，直接阻断
    out_d = tmp_path / "d"
    cal_d = calendar_two_months(out_d)
    sep_d = publish_fx(out_d, rid="rel_sep_dir", available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                              7.0000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    oct_d = publish_fx(out_d, rid="rel_oct_dir", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                       rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                              1.0 / 7.07, "reported", QuoteDirection.USD_PER_CNY, "16:30 CST closing", None)])
    store_d = FxStore()
    store_d.load([cal_d, sep_d, oct_d])
    res_d = store_d.compute_mom(USDCNY, OCT, as_of=at)
    assert res_d["blocker_code"] == "FX_BASIS_MISMATCH"
    assert res_d["self_mom_pct"] is None
    assert store_d.flash_report([USDCNY], OCT, as_of=at)["conclusion"] is None
    with pytest.raises(ViewError) as exc:
        store_d.compute_mom(USDCNY, OCT, as_of=at, strict=True)
    assert exc.value.code == "FX_BASIS_MISMATCH"


def test_provenance_table_splits_synthetic_and_verifiable_sources(tmp_path):
    """合成夹具与可核对来源严格分栏：example/file://fixture/official calendar → 合成栏。"""
    # 合成栏
    out_s = tmp_path / "syn"
    cal_s = calendar_two_months(out_s, basis="official calendar")
    fx_s = publish_fx(out_s, rid="rel_syn", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store_s = FxStore()
    store_s.load([cal_s, fx_s])
    prov_s = store_s.provenance_table([USDCNY], [SEP, OCT], as_of=datetime(2026, 11, 10, tzinfo=CST))
    assert len(prov_s["synthetic_fixture"]) == 2
    assert prov_s["verifiable_source"] == []
    for entry in prov_s["synthetic_fixture"]:
        assert entry["calendar_basis"] == "official calendar"

    # 可核对来源栏：官方域名 + verified_timestamp + 非 fixture raw_uri + 明确日历出处
    out_v = tmp_path / "ver"
    cal_v = calendar_two_months(out_v, basis="CFETS 银行间交易日历公告（2026 年版）")
    fx_v = publish_fx_meta(
        out_v, rid="rel_ver", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
        rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
               7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)],
        source_url="https://www.chinamoney.com.cn/rmb-fx/close-quote-20261030",
        raw_uri="https://www.chinamoney.com.cn/files/20261030-usdcny-close.xlsx",
        raw_sha256="9f2c" + "0" * 60,
    )
    store_v = FxStore()
    store_v.load([cal_v, fx_v])
    prov_v = store_v.provenance_table([USDCNY], [SEP, OCT], as_of=datetime(2026, 11, 10, tzinfo=CST))
    # 9 月没有发布时点 → 保守归入合成栏（无 release 元数据即不可核对）；10 月可核对
    assert len(prov_v["synthetic_fixture"]) == 1
    sep_entry = prov_v["synthetic_fixture"][0]
    assert sep_entry["month"] == "2026-09-01"
    assert sep_entry["release_id"] is None, "缺发布时点的月份按保守规则归合成栏"
    assert len(prov_v["verifiable_source"]) == 1
    oct_entry = [e for e in prov_v["verifiable_source"] if e["month"] == "2026-10-01"][0]
    assert oct_entry["release_id"] == "rel_ver"
    assert oct_entry["availability_basis"] == "verified_timestamp"
    assert oct_entry["source_url"].startswith("https://www.chinamoney.com.cn/")
    assert oct_entry["calendar_version"] == "cal-cny-2026"
    assert "交易日历公告" in oct_entry["calendar_basis"]


# --------------------------------------------------------------------------- #
# 复审补修 · Flash 在单行阻断时不得崩溃 + 导出/月初归一化
# --------------------------------------------------------------------------- #
def test_flash_report_blocks_cleanly_on_single_row_basis_mismatch_and_ambiguous(tmp_path):
    """单行口径不匹配或同刻歧义时，flash_report 必须正常返回 blocked，不在来源汇总处崩溃。"""
    at = datetime(2026, 11, 10, tzinfo=CST)

    # (a) 10 月行带离岸口径 → FX_BASIS_MISMATCH
    out_a = tmp_path / "a"
    cal_a = calendar_two_months(out_a)
    bad = publish_fx(out_a, rid="rel_bad_tb", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                     rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                            7.0700, "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None)])
    store_a = FxStore()
    store_a.load([cal_a, bad])
    flash_a = store_a.flash_report([USDCNY], OCT, as_of=at)   # 不得抛异常
    assert flash_a["flash_status"] == "blocked"
    assert flash_a["conclusion"] is None
    assert flash_a["blockers"][0]["code"] == "FX_BASIS_MISMATCH"
    assert len(flash_a["provenance"]["synthetic_fixture"]) == 2, "阻断行仍要在来源表里保守列出"
    with pytest.raises(ViewError) as exc:
        store_a.flash_report([USDCNY], OCT, as_of=at, raise_on_block=True)
    assert exc.value.code == "FLASH_BLOCKED"

    # (b) 10 月同刻冲突候选 → FX_AVAILABLE_AT_AMBIGUOUS
    out_b = tmp_path / "b"
    cal_b = calendar_two_months(out_b)
    c1 = publish_fx(out_b, rid="rel_amb_a", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    c2 = publish_fx(out_b, rid="rel_amb_b", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                    rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                           7.9999, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store_b = FxStore()
    store_b.load([cal_b, c1, c2])
    flash_b = store_b.flash_report([USDCNY], OCT, as_of=at)
    assert flash_b["flash_status"] == "blocked"
    assert flash_b["conclusion"] is None
    assert flash_b["blockers"][0]["code"] == "FX_AVAILABLE_AT_AMBIGUOUS"


def test_exports_and_non_first_day_base_month_normalized(tmp_path):
    """__all__ 导出齐全；base_month 传非月初日期须归一化为月初。"""
    from src.domains.rmb_fx import fx_monthly as mod

    for name in ("classify_provenance", "check_fx_comparable",
                 "CODE_CALENDAR_UNCOVERED", "CODE_OBSERVATION_MISSING", "CODE_FX_BASIS_MISMATCH",
                 "CODE_BASE_OBSERVATION_MISSING", "CODE_OBSERVATION_WITHDRAWN",
                 "CODE_OBSERVATION_SUPPRESSED", "CODE_BASE_VALUE_ZERO", "CODE_FLASH_BLOCKED"):
        assert name in mod.__all__, f"{name} 未导出"

    out = tmp_path / "s"
    cal = calendar_two_months(out)
    sep = publish_fx(out, rid="rel_sep_norm", available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                     rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                            7.0000, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    oct_ = publish_fx(out, rid="rel_oct_norm", available_at=datetime(2026, 11, 2, 9, 30, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.0700, "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)])
    store = FxStore()
    store.load([cal, sep, oct_])
    at = datetime(2026, 11, 10, tzinfo=CST)

    res = store.compute_mom(USDCNY, date(2026, 10, 15), base_month=date(2026, 9, 20), as_of=at)
    assert res["report_month"] == "2026-10-01"
    assert res["base_month"] == "2026-09-01"
    assert res["mom_status"] == "ok"

    flash = store.flash_report([USDCNY], date(2026, 10, 20), base_month=date(2026, 9, 20), as_of=at)
    assert flash["report_month"] == "2026-10-01"
    assert flash["base_month"] == "2026-09-01"
    assert flash["flash_status"] == "ready"


# --------------------------------------------------------------------------- #
# T4 · round-01：缺省 as_of 截面统一 / 非法基期 / 无时区 as_of
# --------------------------------------------------------------------------- #
def test_compute_mom_and_flash_default_as_of_uses_report_month_cutoff(tmp_path):
    """缺省 as_of=None：基期、当期与来源汇总统一收敛到报告月份的月末截止时刻。"""
    cutoff_iso = "2026-10-31T23:59:59.999999+08:00"

    out = tmp_path / "s"
    cal = calendar_two_months(out)
    sep = publish_fx(out, rid="rel_sep_default",
                     available_at=datetime(2026, 10, 2, 9, 30, tzinfo=CST),
                     rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                            7.0000, "reported", QuoteDirection.CNY_PER_USD,
                            "16:30 CST closing", None)])
    oct_ = publish_fx(out, rid="rel_oct_default",
                      available_at=datetime(2026, 10, 30, 17, 0, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.0700, "reported", QuoteDirection.CNY_PER_USD,
                             "16:30 CST closing", None)])
    store = FxStore()
    store.load([cal, sep, oct_])

    res = store.compute_mom(USDCNY, OCT)
    assert res["as_of"] == cutoff_iso, "缺省 as_of 必须收敛为报告月份月末截止时刻"
    assert res["mom_status"] == "ok"
    assert res["base_state"] == "value"
    assert res["base_value"] == 7.0000
    assert res["self_mom_pct"] == pytest.approx((7.0700 - 7.0000) / 7.0000 * 100.0)

    flash = store.flash_report([USDCNY], OCT)
    assert flash["as_of"] == cutoff_iso
    assert flash["flash_status"] == "ready"
    entries = [e for bucket in flash["provenance"].values() for e in bucket]
    sep_entries = [e for e in entries if e["month"] == "2026-09-01"]
    assert len(sep_entries) == 1
    assert sep_entries[0]["state"] == "value"
    assert sep_entries[0]["release_id"], "9 月来源条目应带 release_id（同一 cutoff 下可见）"

    # 边界反证：基期严格晚于 10 月末截止 → 缺省截面下必须阻断，不借值
    out2 = tmp_path / "late"
    cal2 = calendar_two_months(out2)
    sep_late = publish_fx(out2, rid="rel_sep_nov",
                          available_at=datetime(2026, 11, 1, 0, 0, tzinfo=CST),
                          rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30),
                                 7.0000, "reported", QuoteDirection.CNY_PER_USD,
                                 "16:30 CST closing", None)])
    oct2 = publish_fx(out2, rid="rel_oct_nov",
                      available_at=datetime(2026, 10, 30, 17, 0, tzinfo=CST),
                      rows=[(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30),
                             7.0700, "reported", QuoteDirection.CNY_PER_USD,
                             "16:30 CST closing", None)])
    store2 = FxStore()
    store2.load([cal2, sep_late, oct2])
    blocked = store2.compute_mom(USDCNY, OCT)
    assert blocked["as_of"] == cutoff_iso
    assert blocked["mom_status"] == "blocked"
    assert blocked["blocker_code"] == "BASE_OBSERVATION_MISSING"


def test_compute_mom_and_flash_reject_invalid_base_month(tmp_path):
    """base_month 归一化后不早于报告月份（同月或未来）→ BASE_MONTH_INVALID 快速失败。"""
    from src.domains.rmb_fx import fx_monthly as mod

    assert "CODE_BASE_MONTH_INVALID" in mod.__all__, "常量未导出"
    assert mod.CODE_BASE_MONTH_INVALID == "BASE_MONTH_INVALID"

    store = make_store(tmp_path, [])
    for base in (date(2026, 10, 1), date(2026, 11, 1)):
        with pytest.raises(ViewError) as exc:
            store.compute_mom(USDCNY, date(2026, 10, 15), base_month=base, strict=False)
        assert exc.value.code == "BASE_MONTH_INVALID"
        with pytest.raises(ViewError) as exc2:
            store.flash_report([USDCNY], OCT, base_month=base, raise_on_block=False)
        assert exc2.value.code == "BASE_MONTH_INVALID"


def test_compute_mom_and_flash_reject_naive_as_of(tmp_path):
    """无时区 as_of 一律 AS_OF_NAIVE，不进入取值分支。"""
    store = make_store(tmp_path, [])
    naive = datetime(2026, 11, 10, 9, 0)

    with pytest.raises(ViewError) as exc:
        store.compute_mom(USDCNY, OCT, as_of=naive)
    assert exc.value.code == "AS_OF_NAIVE"

    with pytest.raises(ViewError) as exc2:
        store.flash_report([USDCNY], OCT, as_of=naive)
    assert exc2.value.code == "AS_OF_NAIVE"


# --------------------------------------------------------------------------- #
# Task D1 · 双边汇率人民币升幅方向口径 + CFETS 勾稽差值留痕
# --------------------------------------------------------------------------- #
def _d1_store(tmp_path, fx_batches, *, with_calendar=True):
    out = tmp_path / "d1"
    batches = []
    if with_calendar:
        batches.append(calendar_two_months(out))
    batches.extend(fx_batches(out))
    store = FxStore()
    store.load(batches)
    return store


def test_d1_cny_per_usd_appreciation_and_depreciation_anchors(tmp_path):
    def batches(out, rows, tag):
        return lambda o: [
            publish_fx(o, rid=f"d1-{tag}-sep",
                       available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST),
                       rows=[rows[0]], batch_id=f"d1-{tag}-sep"),
            publish_fx(o, rid=f"d1-{tag}-oct",
                       available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[rows[1]], batch_id=f"d1-{tag}-oct"),
        ]

    up = _d1_store(
        tmp_path / "up",
        batches(tmp_path / "up", [
            (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 6.70,
             "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
            (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 6.65,
             "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
        ], "cny-up"),
    )
    res = up.compute_mom(USDCNY, OCT)
    assert res["mom_status"] == "ok"
    assert res["rmb_appreciation_pct"] == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)
    assert res["rmb_appreciation_pct"] > 0, "人民币升值必须为正"
    assert res["rmb_appreciation_formula"] == "base / current - 1"
    assert res["mom_reconciliation_diff_pp"] is None
    assert res["self_mom_pct"] == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)
    assert res["self_mom_pct"] < 0, "既有 self_mom_pct 保持原始报价变动率（美元贬）"

    cnh = _d1_store(
        tmp_path / "cnh",
        batches(tmp_path / "cnh", [
            (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 6.70,
             "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
            (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 6.65,
             "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
        ], "cnh-up"),
    )
    res_cnh = cnh.compute_mom(USDCNH, OCT)
    assert res_cnh["mom_status"] == "ok"
    assert res_cnh["rmb_appreciation_pct"] == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)

    down = _d1_store(
        tmp_path / "down",
        batches(tmp_path / "down", [
            (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.00,
             "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
            (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.07,
             "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
        ], "cny-down"),
    )
    res_down = down.compute_mom(USDCNY, OCT)
    assert res_down["rmb_appreciation_pct"] == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)
    assert res_down["rmb_appreciation_pct"] < 0, "人民币贬值必须为负"
    assert res_down["self_mom_pct"] == pytest.approx(1.0)


def test_d1_usd_per_cny_same_direction_formula_and_economic_equivalence(tmp_path):
    def batches(rows, tag):
        return lambda o: [
            publish_fx(o, rid=f"d1-{tag}-sep",
                       available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST),
                       rows=[rows[0]], batch_id=f"d1-{tag}-sep"),
            publish_fx(o, rid=f"d1-{tag}-oct",
                       available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[rows[1]], batch_id=f"d1-{tag}-oct"),
        ]

    up = _d1_store(tmp_path / "usd-up", batches([
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 1.0 / 6.70,
         "reported", QuoteDirection.USD_PER_CNY, "16:30 CST closing", None),
        (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 1.0 / 6.65,
         "reported", QuoteDirection.USD_PER_CNY, "16:30 CST closing", None),
    ], "usd-up"))
    res = up.compute_mom(USDCNY, OCT)
    assert res["mom_status"] == "ok"
    assert res["rmb_appreciation_formula"] == "current / base - 1"
    assert res["rmb_appreciation_pct"] == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)
    assert res["rmb_appreciation_pct"] == pytest.approx(res["self_mom_pct"])
    assert res["mom_reconciliation_diff_pp"] is None

    down = _d1_store(tmp_path / "usd-down", batches([
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 1.0 / 7.00,
         "reported", QuoteDirection.USD_PER_CNY, "17:00 HKT closing", None),
        (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 1.0 / 7.07,
         "reported", QuoteDirection.USD_PER_CNY, "17:00 HKT closing", None),
    ], "usd-down"))
    res_down = down.compute_mom(USDCNH, OCT)
    assert res_down["rmb_appreciation_formula"] == "current / base - 1"
    assert res_down["rmb_appreciation_pct"] == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)


def test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants(tmp_path):
    from src.domains.rmb_fx import fx_monthly as fx_mod

    def batches(rows, tag):
        return lambda o: [
            publish_fx(o, rid=f"d1z-{tag}-sep",
                       available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST),
                       rows=[rows[0]], batch_id=f"d1z-{tag}-sep"),
            publish_fx(o, rid=f"d1z-{tag}-oct",
                       available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[rows[1]], batch_id=f"d1z-{tag}-oct"),
        ]

    zero_now = _d1_store(tmp_path / "z-cur", batches([
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.00,
         "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
        (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 0.0,
         "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
    ], "cur"))
    res = zero_now.compute_mom(USDCNY, OCT, strict=False)
    assert res["mom_status"] == "blocked"
    assert res["blocker_code"] == "CURRENT_VALUE_ZERO"
    for key in ("self_mom_pct", "self_mom_source", "rmb_appreciation_pct",
                "rmb_appreciation_formula", "mom_reconciliation_diff_pp"):
        assert res[key] is None, key
    with pytest.raises(ViewError) as exc:
        zero_now.compute_mom(USDCNY, OCT, strict=True)
    assert exc.value.code == "CURRENT_VALUE_ZERO"
    flash = zero_now.flash_report([USDCNY], OCT)
    assert flash["flash_status"] == "blocked" and flash["conclusion"] is None
    assert flash["blockers"][0]["code"] == "CURRENT_VALUE_ZERO"

    both_zero = _d1_store(tmp_path / "z-base", batches([
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 0.0,
         "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
        (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 0.0,
         "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
    ], "base"))
    res_b = both_zero.compute_mom(USDCNY, OCT, strict=False)
    assert res_b["blocker_code"] == "BASE_VALUE_ZERO", "base 与 current 同为零时报基期零"
    assert res_b["rmb_appreciation_pct"] is None
    assert res_b["rmb_appreciation_formula"] is None
    assert res_b["mom_reconciliation_diff_pp"] is None

    # usd_per_cny 的分母是 base，current 为零不构成除零
    usd_zero = _d1_store(tmp_path / "z-usd", batches([
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 0.14,
         "reported", QuoteDirection.USD_PER_CNY, "17:00 HKT closing", None),
        (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 0.0,
         "reported", QuoteDirection.USD_PER_CNY, "17:00 HKT closing", None),
    ], "usd"))
    res_u = usd_zero.compute_mom(USDCNH, OCT, strict=False)
    assert res_u["mom_status"] == "ok"
    assert res_u["blocker_code"] is None
    assert res_u["rmb_appreciation_pct"] == pytest.approx(-100.0)
    assert res_u["rmb_appreciation_formula"] == "current / base - 1"

    assert fx_mod.CODE_CURRENT_VALUE_ZERO == "CURRENT_VALUE_ZERO"
    assert fx_mod.FORMULA_CNY_PER_USD == "base / current - 1"
    assert fx_mod.FORMULA_USD_PER_CNY == "current / base - 1"
    for name in ("CODE_CURRENT_VALUE_ZERO", "FORMULA_CNY_PER_USD", "FORMULA_USD_PER_CNY"):
        assert name in fx_mod.__all__, name


def test_d1_cfets_index_no_bilateral_appreciation_and_reconciliation_diff_no_block(tmp_path):
    def batches(sep_value, oct_value, official, tag):
        return lambda o: [
            publish_fx(o, rid=f"d1c-{tag}-sep",
                       available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST),
                       rows=[(CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30),
                              sep_value, "reported", None, None, None)],
                       batch_id=f"d1c-{tag}-sep"),
            publish_fx(o, rid=f"d1c-{tag}-oct",
                       available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                              oct_value, "reported", None, None, official)],
                       batch_id=f"d1c-{tag}-oct"),
        ]

    cases = [(103.20, 103.77, 0.55, "a"), (100.00, 105.00, 0.10, "b"),
             (100.00, 99.00, 0.50, "c")]
    for sep_v, oct_v, official, tag in cases:
        store = _d1_store(tmp_path / f"cf-{tag}", batches(sep_v, oct_v, official, tag))
        res = store.compute_mom(CFETS, OCT)
        assert res["mom_status"] == "ok", tag
        assert res["blocker_code"] is None, "勾稽差值不做硬阻断"
        assert res["rmb_appreciation_pct"] is None, "篮子指数不得标双边人民币升幅"
        assert res["rmb_appreciation_formula"] is None
        assert res["mom_reconciliation_diff_pp"] == pytest.approx(
            res["self_mom_pct"] - res["official_mom_pct"])

    no_official = _d1_store(tmp_path / "cf-d", batches(103.20, 103.77, None, "d"))
    res_d = no_official.compute_mom(CFETS, OCT)
    assert res_d["mom_status"] == "ok"
    assert res_d["rmb_appreciation_pct"] is None
    assert res_d["rmb_appreciation_formula"] is None
    assert res_d["mom_reconciliation_diff_pp"] is None


def test_d1_blocked_states_keep_new_fields_none(tmp_path):
    def one(rows, tag, *, calendar=True, after=None):
        store = _d1_store(tmp_path / tag, lambda o: [
            publish_fx(o, rid=f"d1b-{tag}", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=rows, batch_id=f"d1b-{tag}")
        ], with_calendar=calendar)
        if after:
            after(store)
        return store.compute_mom(USDCNY if tag != "cf" else CFETS, OCT, strict=False)

    # (a) 日历未覆盖 → self.get 抛异常提前返回
    a = one([(USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.0,
              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)],
            "nocal", calendar=False)
    # (b) CFETS 基期缺失（当期带 official_mom_pct）
    b_store = _d1_store(tmp_path / "cf", lambda o: [
        publish_fx(o, rid="d1b-cf", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                   rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 103.77,
                          "reported", None, None, 0.55)], batch_id="d1b-cf")
    ])
    b = b_store.compute_mom(CFETS, OCT, strict=False)
    # (c) 当期缺失
    c = one([(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0,
              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)], "cur-missing")
    # (d) 撤回
    d = one([(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0,
              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
             (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), None,
              "withdrawn", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)], "wd")
    # (e) 屏蔽
    e = one([(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0,
              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
             (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), None,
              "suppressed", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)], "sp")
    # (g) 跨报价方向 → FX_BASIS_MISMATCH
    g = one([(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0,
              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
             (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 0.14,
              "reported", QuoteDirection.USD_PER_CNY, "16:30 CST closing", None)], "basis")

    for res, code in ((a, "CALENDAR_UNCOVERED"), (b, "BASE_OBSERVATION_MISSING"),
                      (c, "OBSERVATION_MISSING"), (d, "OBSERVATION_WITHDRAWN"),
                      (e, "OBSERVATION_SUPPRESSED"), (g, "FX_BASIS_MISMATCH")):
        assert res["mom_status"] == "blocked", code
        assert res["blocker_code"] == code, (code, res["blocker_code"])
        assert res["rmb_appreciation_pct"] is None, code
        assert res["rmb_appreciation_formula"] is None, code
        assert res["mom_reconciliation_diff_pp"] is None, code
    assert b["official_mom_pct"] == pytest.approx(0.55), "官方环比可保留，但勾稽差值不生成"
    assert b["mom_reconciliation_diff_pp"] is None


def test_d1_flash_report_conclusion_exposes_appreciation_and_reconciliation_fields(tmp_path):
    out = tmp_path / "flash"
    store = FxStore()
    store.load([
        calendar_two_months(out),
        publish_fx(out, rid="d1f-cny", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                   rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 6.70,
                          "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                         (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 6.65,
                          "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)],
                   batch_id="d1f-cny"),
        publish_fx(out, rid="d1f-cnh", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                   rows=[(USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 7.00,
                          "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None),
                         (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 7.07,
                          "reported", QuoteDirection.CNY_PER_USD, "17:00 HKT closing", None)],
                   batch_id="d1f-cnh"),
        publish_fx(out, rid="d1f-cfets", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                   rows=[(CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), 103.20,
                          "reported", None, None, None),
                         (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 103.77,
                          "reported", None, None, 0.55)],
                   batch_id="d1f-cfets"),
    ])
    flash = store.flash_report([USDCNY, USDCNH, CFETS], OCT)
    assert flash["flash_status"] == "ready"
    conv = flash["conclusion"]
    items = flash["items"]

    assert conv[USDCNY]["rmb_appreciation_pct"] == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)
    assert conv[USDCNY]["rmb_appreciation_formula"] == "base / current - 1"
    assert conv[USDCNY]["mom_reconciliation_diff_pp"] is None
    assert conv[USDCNY]["self_mom_pct"] == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)

    assert conv[USDCNH]["rmb_appreciation_pct"] == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)
    assert conv[USDCNH]["rmb_appreciation_formula"] == "base / current - 1"

    assert conv[CFETS]["official_mom_pct"] == pytest.approx(0.55)
    assert conv[CFETS]["rmb_appreciation_pct"] is None
    assert conv[CFETS]["rmb_appreciation_formula"] is None
    assert conv[CFETS]["mom_reconciliation_diff_pp"] == pytest.approx(
        (103.77 - 103.20) / 103.20 * 100.0 - 0.55)

    for sid in (USDCNY, USDCNH, CFETS):
        for key in ("rmb_appreciation_pct", "rmb_appreciation_formula",
                    "mom_reconciliation_diff_pp"):
            assert conv[sid][key] == items[sid][key], (sid, key)


def test_d1_non_finite_value_blocked_before_zero_check(tmp_path):
    def build(tag):
        return _d1_store(tmp_path / tag, lambda o: [
            publish_fx(o, rid=f"d1n-{tag}", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[(USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0,
                              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None),
                             (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 6.9,
                              "reported", QuoteDirection.CNY_PER_USD, "16:30 CST closing", None)],
                       batch_id=f"d1n-{tag}")
        ])

    for tag, sep_v, oct_v in (("inf", 0.0, float("inf")), ("nan", float("nan"), 0.0)):
        store = build(tag)
        store.conn.execute(
            "UPDATE fx_obs SET value = ? WHERE series_id = ? AND report_month = ?",
            [sep_v, USDCNY, SEP])
        store.conn.execute(
            "UPDATE fx_obs SET value = ? WHERE series_id = ? AND report_month = ?",
            [oct_v, USDCNY, OCT])
        res = store.compute_mom(USDCNY, OCT, strict=False)
        assert res["mom_status"] == "blocked", tag
        assert res["blocker_code"] == "FX_BASIS_MISMATCH", (tag, res["blocker_code"])
        assert res["self_mom_pct"] is None and res["rmb_appreciation_pct"] is None
        assert res["rmb_appreciation_formula"] is None
        assert res["mom_reconciliation_diff_pp"] is None


# --------------------------------------------------------------------------- #
# Task D2 · D1 遗留加固：CFETS 非有限官方环比不污染勾稽差值
# --------------------------------------------------------------------------- #
def test_d2_cfets_non_finite_official_mom_pct_keeps_reconciliation_diff_none(tmp_path):
    def build(tag):
        return _d1_store(tmp_path / tag, lambda o: [
            publish_fx(o, rid=f"d2cf-{tag}-sep",
                       available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST),
                       rows=[(CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30),
                              103.20, "reported", None, None, None)],
                       batch_id=f"d2cf-{tag}-sep"),
            publish_fx(o, rid=f"d2cf-{tag}-oct",
                       available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                       rows=[(CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30),
                              103.77, "reported", None, None, 0.55)],
                       batch_id=f"d2cf-{tag}-oct"),
        ])

    for tag, bad in (("nan", float("nan")), ("inf", float("inf")),
                     ("ninf", float("-inf"))):
        store = build(tag)
        store.conn.execute(
            "UPDATE fx_obs SET official_mom_pct = ? WHERE series_id = ? AND report_month = ?",
            [bad, CFETS, OCT])
        res = store.compute_mom(CFETS, OCT, strict=False)
        assert res["mom_status"] == "ok", tag
        assert res["self_mom_pct"] == pytest.approx((103.77 - 103.20) / 103.20 * 100.0)
        assert res["official_mom_pct"] is not None
        assert res["rmb_appreciation_pct"] is None, tag
        assert res["rmb_appreciation_formula"] is None, tag
        assert res["mom_reconciliation_diff_pp"] is None, tag
