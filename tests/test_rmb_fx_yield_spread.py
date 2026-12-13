"""中美 10Y 利差：双序列共同观测日门禁、防错配与两期变动。"""

import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis, MacroObservation, ObservationStatus, Release, SafeCrossborderMonthly,
    Scope, TradingCalendarEntry,
)
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.view import ViewError, register_batches

CST = timezone(timedelta(hours=8))
EDT = timezone(timedelta(hours=-4))
SEP = date(2026, 9, 1)
OCT = date(2026, 10, 1)
NOV = date(2026, 11, 1)
CNV = "cal-cn-bond-2026"
USV = "cal-us-tsy-2026"
CN = "yield.cn_10y"
US = "yield.us_10y"


def _mod():
    """延迟导入：未实现模块时 9 条用例全部可被收集并逐条失败。"""
    from src.domains.rmb_fx import yield_spread

    return yield_spread


def _release(rid, at):
    return Release(
        release_id=rid, source_url=f"https://example/{rid}", source_vintage=rid,
        source_timezone="Asia/Shanghai", availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=at, fetched_at=at + timedelta(hours=1),
        raw_uri=f"file://fixture/{rid}.xlsx", raw_sha256=f"sha-{rid}",
        published_date=at.date(), published_at=at,
    )


def _span(start, end, *, trading, coverage=None):
    cs, ce = coverage if coverage is not None else (start, end)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [(d, d in trading, cs, ce) for d in days]


def publish_calendar(out: Path, *, version: str, series: str, spans):
    rows = []
    for span in spans:
        for (calendar_date, expected, cs, ce) in span:
            rows.append(
                TradingCalendarEntry(
                    calendar_version=version, series_id=series,
                    calendar_date=calendar_date, expected_value=expected,
                    basis="exchange", coverage_start=cs, coverage_end=ce,
                )
            )
    return publish_parquet_batch(
        BatchSpec(batch_id=f"cal-{out.parent.name}-{out.name}", dataset="ref.trading_calendar",
                  object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_obs(out: Path, *, rid: str, available_at: datetime, series: str, rows):
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, available_at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)
    payload = [
        MacroObservation(
            series_id=series, period_start=ps, period_end=pe, release_id=rid, status=status,
            source_locator=f"fixture!{ps.isoformat()}", value=value, observation_date=obs_date,
        )
        for (ps, pe, value, obs_date, status) in rows
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=f"obs-{rid}", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1", rows=payload,
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel.path]).path


def _store(batches):
    store = _mod().YieldSpreadStore()
    store.load(batches)
    return store


def _cal_month(tmp: Path, name: str, *, month: date, version: str, series: str,
               trading, coverage=None):
    start = month
    end = (date(month.year + (month.month // 12), month.month % 12 + 1, 1) - timedelta(days=1))
    return publish_calendar(
        tmp / name, version=version, series=series,
        spans=[_span(start, end, trading=set(trading), coverage=coverage)])


def _std_calendars(tmp: Path, *, cn_trading, us_trading, months=(SEP, OCT)):
    out = []
    for idx, month in enumerate(months):
        out.append(_cal_month(tmp, f"cn{idx}", month=month, version=CNV, series=CN,
                              trading=cn_trading.get(month, set())))
        out.append(_cal_month(tmp, f"us{idx}", month=month, version=USV, series=US,
                              trading=us_trading.get(month, set())))
    return out


def _daily(d, value, status=ObservationStatus.REPORTED):
    return (d, d, value, d, status)


def _blocked(result, code):
    assert result["spread_status"] == "blocked", result
    assert result["blocker_code"] == code, result
    assert result["spread_pct"] is None and result["spread_bp"] is None
    assert result["spread_source"] is None
    return result


# --------------------------------------------------------------------------- #
def test_common_observation_date_picks_last_shared_trading_day(tmp_path):
    mod = _mod()
    batches = _std_calendars(
        tmp_path,
        cn_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 28), date(2026, 10, 29),
                                                   date(2026, 10, 30)}},
        us_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 28), date(2026, 10, 29)}},
    )
    # 11 月：两段首尾相接区间，共同末日 11-27
    for version, series, tag in ((CNV, CN, "cn2"), (USV, US, "us2")):
        batches += [
            publish_calendar(
                tmp_path / f"{tag}a", version=version, series=series,
                spans=[_span(date(2026, 11, 1), date(2026, 11, 15),
                             trading={date(2026, 11, 27)}, coverage=(date(2026, 11, 1),
                                                                     date(2026, 11, 15)))]),
            publish_calendar(
                tmp_path / f"{tag}b", version=version, series=series,
                spans=[_span(date(2026, 11, 16), date(2026, 11, 30),
                             trading={date(2026, 11, 27)}, coverage=(date(2026, 11, 16),
                                                                     date(2026, 11, 30)))]),
        ]
    store = _store(batches)
    assert store.common_observation_date(OCT) == date(2026, 10, 29)
    assert store.common_observation_date(date(2026, 10, 15)) == date(2026, 10, 29)
    assert store.common_observation_date(SEP) == date(2026, 9, 30)
    assert store.common_observation_date(NOV) == date(2026, 11, 27)


def test_common_observation_date_blocks_calendar_gaps_uncovered_and_no_shared_day(tmp_path):
    # (a) US 日历版本缺失
    a = _store([_cal_month(tmp_path, "a-cn", month=OCT, version=CNV, series=CN,
                           trading={date(2026, 10, 30)})])
    # (b) CN 同月断档（缺 10-16）
    b = _store([
        publish_calendar(tmp_path / "b-cn1", version=CNV, series=CN,
                         spans=[_span(date(2026, 10, 1), date(2026, 10, 15),
                                      trading={date(2026, 10, 15)},
                                      coverage=(date(2026, 10, 1), date(2026, 10, 15)))]),
        publish_calendar(tmp_path / "b-cn2", version=CNV, series=CN,
                         spans=[_span(date(2026, 10, 17), date(2026, 10, 31),
                                      trading={date(2026, 10, 31)},
                                      coverage=(date(2026, 10, 17), date(2026, 10, 31)))]),
        _cal_month(tmp_path, "b-us", month=OCT, version=USV, series=US,
                   trading={date(2026, 10, 31)}),
    ])
    # (c) 跨月边界：覆盖 [09-15, 10-30] 漏 10-31；另一段 [10-02, 11-15] 漏 10-01
    c1 = _store([
        _cal_month(tmp_path, "c1-cn", month=OCT, version=CNV, series=CN,
                   trading={date(2026, 10, 30)}),
        publish_calendar(tmp_path / "c1-us", version=USV, series=US,
                         spans=[_span(date(2026, 9, 15), date(2026, 10, 30),
                                      trading={date(2026, 10, 30)},
                                      coverage=(date(2026, 9, 15), date(2026, 10, 30)))]),
    ])
    c2 = _store([
        _cal_month(tmp_path, "c2-cn", month=OCT, version=CNV, series=CN,
                   trading={date(2026, 10, 2)}),
        publish_calendar(tmp_path / "c2-us", version=USV, series=US,
                         spans=[_span(date(2026, 10, 2), date(2026, 11, 15),
                                      trading={date(2026, 10, 2)},
                                      coverage=(date(2026, 10, 2), date(2026, 11, 15)))]),
    ])
    # (d) 覆盖完整但两侧交易日完全错开
    d = _store(_std_calendars(
        tmp_path, cn_trading={OCT: {date(2026, 10, 28)}},
        us_trading={OCT: {date(2026, 10, 29)}}, months=(OCT,)))

    for store in (a, b, c1, c2, d):
        with pytest.raises(ViewError) as exc:
            store.common_observation_date(OCT)
        assert exc.value.code == "CALENDAR_UNCOVERED"

    res = a.monthly_spread(OCT, strict=False)
    _blocked(res, "CALENDAR_UNCOVERED")
    assert res["common_observation_date"] is None
    assert res["cn_state"] is None and res["us_state"] is None
    with pytest.raises(ViewError) as exc2:
        a.monthly_spread(OCT, strict=True)
    assert exc2.value.code == "CALENDAR_UNCOVERED"


def test_monthly_spread_positive_and_inverted_negative_bp(tmp_path):
    mod = _mod()
    batches = _std_calendars(
        tmp_path,
        cn_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
        us_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
    )
    batches += [
        publish_obs(tmp_path / "cn-sep", rid="r-cn-sep",
                    available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 3.25)]),
        publish_obs(tmp_path / "us-sep", rid="r-us-sep",
                    available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.75)]),
        publish_obs(tmp_path / "cn-oct", rid="r-cn-oct",
                    available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "us-oct", rid="r-us-oct",
                    available_at=datetime(2026, 10, 30, 6, 0, tzinfo=EDT), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.28)]),
    ]
    store = _store(batches)

    sep = store.monthly_spread(SEP)
    assert sep["spread_status"] == "ok"
    assert sep["common_observation_date"] == "2026-09-30"
    assert sep["spread_pct"] == pytest.approx(0.50, abs=1e-9)
    assert sep["spread_bp"] == pytest.approx(50.0, abs=1e-9)

    oct_res = store.monthly_spread(OCT)
    assert oct_res["spread_status"] == "ok"
    assert oct_res["cn_yield_pct"] == pytest.approx(2.15)
    assert oct_res["us_yield_pct"] == pytest.approx(4.28)
    assert oct_res["spread_pct"] == pytest.approx(-2.13, abs=1e-9)
    assert oct_res["spread_bp"] == pytest.approx(-213.0, abs=1e-9)
    assert oct_res["unit"] == "bp" and oct_res["input_unit"] == "pct"
    assert oct_res["spread_formula"] == "cn_10y - us_10y"
    assert oct_res["spread_source"] == "computed:macro.observation"
    assert oct_res["blocker_code"] is None
    expected_keys = {
        "report_month", "as_of", "cutoff_source", "cn_series", "us_series",
        "cn_calendar_version", "us_calendar_version", "common_observation_date",
        "cn_state", "us_state", "cn_release_id", "us_release_id", "cn_available_at",
        "us_available_at", "cn_yield_pct", "us_yield_pct", "input_unit", "unit",
        "spread_formula", "spread_pct", "spread_bp", "spread_source", "spread_status",
        "blocker_code", "blocker_detail",
    }
    assert set(oct_res) == expected_keys
    for name in (
        "CN10Y", "US10Y", "CN10Y_CALENDAR_VERSION", "US10Y_CALENDAR_VERSION",
        "SPREAD_FORMULA", "SPREAD_SOURCE", "SPREAD_UNIT", "INPUT_UNIT",
        "CODE_CALENDAR_UNCOVERED", "CODE_OBSERVATION_MISSING",
        "CODE_BASE_OBSERVATION_MISSING", "CODE_OBSERVATION_WITHDRAWN",
        "CODE_OBSERVATION_SUPPRESSED", "CODE_OBSERVATION_INVALID",
        "CODE_AS_OF_NAIVE", "CODE_BASE_MONTH_INVALID",
        "CODE_YIELD_SPREAD_AMBIGUOUS", "CODE_YIELD_SCOPE_UNSUPPORTED",
        "YieldSpreadStore",
    ):
        assert name in mod.__all__, name


def test_monthly_spread_missing_on_common_date_no_backfill_no_mismatch(tmp_path):
    cal = _std_calendars(
        tmp_path, cn_trading={OCT: {date(2026, 10, 29), date(2026, 10, 30)}},
        us_trading={OCT: {date(2026, 10, 29), date(2026, 10, 30)}}, months=(OCT,))
    # (a) US 在共同日 10-30 无任何报价（仅 10-29 有值）
    a = _store(cal + [
        publish_obs(tmp_path / "a-cn", rid="a-cn", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 29), 2.10),
                                     _daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "a-us", rid="a-us", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 29), 4.20)]),
    ])
    # (b) 额外存在一条 observation_date=10-30 的月频汇总行
    b = _store(cal + [
        publish_obs(tmp_path / "b-cn", rid="b-cn", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "b-us", rid="b-us", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 29), 4.20),
                                     (date(2026, 10, 1), date(2026, 10, 31), 4.18,
                                      date(2026, 10, 30), ObservationStatus.REPORTED)]),
    ])
    # (c) US 在 10-30 有日频报价但发布晚于 as_of
    c = _store(cal + [
        publish_obs(tmp_path / "c-cn", rid="c-cn", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "c-us", rid="c-us", available_at=datetime(2026, 10, 29, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 29), 4.20)]),
        publish_obs(tmp_path / "c-us-late", rid="c-us-late",
                    available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.28)]),
    ])

    for store in (a, b, c):
        res = store.monthly_spread(OCT, strict=False)
        _blocked(res, "OBSERVATION_MISSING")
        assert res["common_observation_date"] == "2026-10-30"
        assert res["cn_state"] == "value"
        assert res["us_state"] == "missing"
        assert res["cn_yield_pct"] == pytest.approx(2.15)
        assert res["us_yield_pct"] is None
        with pytest.raises(ViewError) as exc:
            store.monthly_spread(OCT, strict=True)
        assert exc.value.code == "OBSERVATION_MISSING"


def test_monthly_spread_blocks_withdrawn_suppressed_and_non_finite_values(tmp_path):
    cal = _std_calendars(
        tmp_path, cn_trading={OCT: {date(2026, 10, 30)}},
        us_trading={OCT: {date(2026, 10, 30)}}, months=(OCT,))

    withdrawn = _store(cal + [
        publish_obs(tmp_path / "w-cn", rid="w-cn", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "w-us", rid="w-us", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 30), 4.20)]),
        publish_obs(tmp_path / "w-us-out", rid="w-us-out",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), None, ObservationStatus.WITHDRAWN)]),
    ])
    res = withdrawn.monthly_spread(OCT, strict=False)
    _blocked(res, "OBSERVATION_WITHDRAWN")
    assert res["us_state"] == "withdrawn"
    assert res["us_yield_pct"] is None, "撤回后不得复活 4.20"
    assert res["cn_yield_pct"] == pytest.approx(2.15)
    with pytest.raises(ViewError) as exc:
        withdrawn.monthly_spread(OCT, strict=True)
    assert exc.value.code == "OBSERVATION_WITHDRAWN"

    suppressed = _store(cal + [
        publish_obs(tmp_path / "s-cn", rid="s-cn", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), None, ObservationStatus.SUPPRESSED)]),
        publish_obs(tmp_path / "s-us", rid="s-us", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 30), 4.20)]),
    ])
    res2 = suppressed.monthly_spread(OCT, strict=False)
    _blocked(res2, "OBSERVATION_SUPPRESSED")
    assert res2["cn_state"] == "suppressed"
    assert res2["cn_yield_pct"] is None

    for idx, bad in enumerate((float("nan"), float("inf"), None)):
        base_dir = tmp_path / f"bad{idx}"
        store = _store(cal + [
            publish_obs(base_dir / "cn", rid=f"bad{idx}-cn",
                        available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST), series=CN,
                        rows=[_daily(date(2026, 10, 30), 2.15)]),
            publish_obs(base_dir / "us", rid=f"bad{idx}-us",
                        available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST), series=US,
                        rows=[_daily(date(2026, 10, 29), 4.10)]),
            publish_obs(base_dir / "carrier", rid=f"bad{idx}-carrier",
                        available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                        rows=[_daily(date(2026, 10, 29), 4.10)]),
        ])
        store.conn.execute(
            "INSERT INTO obs VALUES (?,?,?,?,?,?,?,?,?,?)",
            [CN, date(2026, 10, 30), date(2026, 10, 30), f"bad{idx}-carrier", "reported",
             "fixture!bad", bad, date(2026, 10, 30), "macro.observation", "manual-bad"],
        )
        bad_res = store.monthly_spread(OCT, strict=False)
        _blocked(bad_res, "OBSERVATION_INVALID")
        assert bad_res["cn_yield_pct"] is None, f"坏值 {bad!r} 不得补零"
        with pytest.raises(ViewError) as exc2:
            store.monthly_spread(OCT, strict=True)
        assert exc2.value.code == "OBSERVATION_INVALID"


def test_monthly_spread_same_available_at_ambiguity_vs_identical_payload(tmp_path):
    cal = _std_calendars(
        tmp_path, cn_trading={OCT: {date(2026, 10, 30)}},
        us_trading={OCT: {date(2026, 10, 30)}}, months=(OCT,))

    same = _store(cal + [
        publish_obs(tmp_path / "sm-cn", rid="sm-cn", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "sm-us1", rid="sm-us1",
                    available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.25)]),
        publish_obs(tmp_path / "sm-us2", rid="sm-us2",
                    available_at=datetime(2026, 10, 30, 6, 0, tzinfo=EDT), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.25)]),
    ])
    ok = same.monthly_spread(OCT)
    assert ok["spread_status"] == "ok"
    assert ok["us_yield_pct"] == pytest.approx(4.25)

    differ = _store(cal + [
        publish_obs(tmp_path / "df-cn", rid="df-cn", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "df-us1", rid="df-us1",
                    available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.25)]),
        publish_obs(tmp_path / "df-us2", rid="df-us2",
                    available_at=datetime(2026, 10, 30, 6, 0, tzinfo=EDT), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.30)]),
    ])
    blocked = differ.monthly_spread(OCT, strict=False)
    _blocked(blocked, "YIELD_SPREAD_AMBIGUOUS")
    assert blocked["us_state"] == "ambiguous"
    assert "df-us1" in blocked["blocker_detail"] and "df-us2" in blocked["blocker_detail"]
    assert blocked["us_yield_pct"] is None
    with pytest.raises(ViewError) as exc:
        differ.monthly_spread(OCT, strict=True)
    assert exc.value.code == "YIELD_SPREAD_AMBIGUOUS"


def test_compute_spread_change_sign_flip_zero_base_and_default_cutoff_convergence(tmp_path):
    cal = _std_calendars(
        tmp_path,
        cn_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
        us_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
    )

    flip = _store(cal + [
        publish_obs(tmp_path / "fl-cn-sep", rid="fl-cn-sep",
                    available_at=datetime(2026, 10, 15, 9, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 2.10)]),
        publish_obs(tmp_path / "fl-us-sep", rid="fl-us-sep",
                    available_at=datetime(2026, 10, 15, 9, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.30)]),
        publish_obs(tmp_path / "fl-cn-oct", rid="fl-cn-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.45)]),
        publish_obs(tmp_path / "fl-us-oct", rid="fl-us-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 2.30)]),
    ])
    res = flip.compute_spread_change(OCT)
    assert res["change_status"] == "ok"
    assert res["base_spread_bp"] == pytest.approx(-20.0, abs=1e-9)
    assert res["current_spread_bp"] == pytest.approx(15.0, abs=1e-9)
    assert res["spread_change_bp"] == pytest.approx(35.0, abs=1e-9)
    assert res["as_of"] == "2026-10-31T23:59:59.999999+08:00"
    assert res["cutoff_source"] == "month_window default"
    assert res["change_source"] == "computed:macro.observation"
    assert res["unit"] == "bp" and res["spread_formula"] == "cn_10y - us_10y"
    assert res["base_month"] == "2026-09-01" and res["report_month"] == "2026-10-01"

    zero = _store(cal + [
        publish_obs(tmp_path / "z-cn-sep", rid="z-cn-sep",
                    available_at=datetime(2026, 10, 15, 9, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 2.50)]),
        publish_obs(tmp_path / "z-us-sep", rid="z-us-sep",
                    available_at=datetime(2026, 10, 15, 9, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.50)]),
        publish_obs(tmp_path / "z-cn-oct", rid="z-cn-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.38)]),
        publish_obs(tmp_path / "z-us-oct", rid="z-us-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 2.50)]),
    ])
    zres = zero.compute_spread_change(OCT)
    assert zres["base_spread_bp"] == pytest.approx(0.0, abs=1e-9)
    assert zres["spread_change_bp"] == pytest.approx(-12.0, abs=1e-9)

    late = _store(cal + [
        publish_obs(tmp_path / "l-cn-sep", rid="l-cn-sep",
                    available_at=datetime(2026, 11, 1, 0, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 2.10)]),
        publish_obs(tmp_path / "l-us-sep", rid="l-us-sep",
                    available_at=datetime(2026, 11, 1, 0, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.30)]),
        publish_obs(tmp_path / "l-cn-oct", rid="l-cn-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.45)]),
        publish_obs(tmp_path / "l-us-oct", rid="l-us-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 2.30)]),
    ])
    lres = late.compute_spread_change(OCT, strict=False)
    assert lres["change_status"] == "blocked"
    assert lres["blocker_code"] == "BASE_OBSERVATION_MISSING"
    assert lres["spread_change_bp"] is None
    with pytest.raises(ViewError) as exc:
        late.compute_spread_change(OCT, strict=True)
    assert exc.value.code == "BASE_OBSERVATION_MISSING"


def test_compute_spread_change_blocks_base_current_and_fast_fails_invalid_params(tmp_path):
    cal = _std_calendars(
        tmp_path,
        cn_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
        us_trading={SEP: {date(2026, 9, 30)}, OCT: {date(2026, 10, 30)}},
    )
    # 基期缺报价：只有 10 月数据
    base_missing = _store(cal + [
        publish_obs(tmp_path / "bm-cn", rid="bm-cn", available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "bm-us", rid="bm-us", available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 30), 4.28)]),
    ])
    assert base_missing.compute_spread_change(OCT)["blocker_code"] == "BASE_OBSERVATION_MISSING"

    # 当期缺报价：9 月与 10 月都有数据，报告 11 月（11 月无报价）
    nov_cal = _std_calendars(
        tmp_path / "cm-nov", cn_trading={NOV: {date(2026, 11, 30)}},
        us_trading={NOV: {date(2026, 11, 30)}}, months=(NOV,))
    current_missing = _mod().YieldSpreadStore()
    current_missing.load(cal + nov_cal + [
        publish_obs(tmp_path / "cm-cn-sep", rid="cm-cn-sep",
                    available_at=datetime(2026, 9, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 2.10)]),
        publish_obs(tmp_path / "cm-us-sep", rid="cm-us-sep",
                    available_at=datetime(2026, 9, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.30)]),
        publish_obs(tmp_path / "cm-cn-oct", rid="cm-cn-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "cm-us-oct", rid="cm-us-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 4.28)]),
    ])
    assert current_missing.compute_spread_change(NOV)["blocker_code"] == "OBSERVATION_MISSING"

    # 基期日历未覆盖：日历只有 10 月
    oct_only = _store(_std_calendars(
        tmp_path / "oo", cn_trading={OCT: {date(2026, 10, 30)}},
        us_trading={OCT: {date(2026, 10, 30)}}, months=(OCT,)) + [
        publish_obs(tmp_path / "oo" / "co-cn", rid="co-cn", available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "oo" / "co-us", rid="co-us", available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 30), 4.28)]),
    ])
    assert oct_only.compute_spread_change(OCT)["blocker_code"] == "CALENDAR_UNCOVERED"

    # 基期撤回
    base_withdrawn = _store(cal + [
        publish_obs(tmp_path / "bw-cn-sep", rid="bw-cn-sep",
                    available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 9, 30), 2.10)]),
        publish_obs(tmp_path / "bw-us-sep", rid="bw-us-sep",
                    available_at=datetime(2026, 9, 30, 18, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), 2.30)]),
        publish_obs(tmp_path / "bw-us-sep-out", rid="bw-us-sep-out",
                    available_at=datetime(2026, 9, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 9, 30), None, ObservationStatus.WITHDRAWN)]),
        publish_obs(tmp_path / "bw-cn-oct", rid="bw-cn-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=CN,
                    rows=[_daily(date(2026, 10, 30), 2.45)]),
        publish_obs(tmp_path / "bw-us-oct", rid="bw-us-oct",
                    available_at=datetime(2026, 10, 30, 20, 0, tzinfo=CST), series=US,
                    rows=[_daily(date(2026, 10, 30), 2.30)]),
    ])
    bw = base_withdrawn.compute_spread_change(OCT)
    assert bw["blocker_code"] == "OBSERVATION_WITHDRAWN"
    assert bw["base_spread_status"] == "blocked" and bw["current_spread_status"] == "ok"
    with pytest.raises(ViewError) as exc_bw:
        base_withdrawn.compute_spread_change(OCT, strict=True)
    assert exc_bw.value.code == "OBSERVATION_WITHDRAWN"
    for store, code in (
        (base_missing, "BASE_OBSERVATION_MISSING"),
        (current_missing, "OBSERVATION_MISSING"),
        (oct_only, "CALENDAR_UNCOVERED"),
    ):
        with pytest.raises(ViewError) as exc_s:
            store.compute_spread_change(NOV if store is current_missing else OCT, strict=True)
        assert exc_s.value.code == code

    # 参数快速失败：不受 strict 影响
    with pytest.raises(ViewError) as exc:
        base_missing.compute_spread_change(date(2026, 10, 15), base_month=OCT, strict=False)
    assert exc.value.code == "BASE_MONTH_INVALID"
    with pytest.raises(ViewError) as exc2:
        base_missing.compute_spread_change(OCT, base_month=NOV, strict=False)
    assert exc2.value.code == "BASE_MONTH_INVALID"
    with pytest.raises(ViewError) as exc3:
        base_missing.compute_spread_change(OCT, as_of=datetime(2026, 10, 31, 23, 59, 59))
    assert exc3.value.code == "AS_OF_NAIVE"
    with pytest.raises(ViewError) as exc4:
        base_missing.monthly_spread(OCT, as_of=datetime(2026, 10, 31, 23, 59, 59))
    assert exc4.value.code == "AS_OF_NAIVE"


def test_store_scope_isolation_conflict_rejection_and_atomic_rollback(tmp_path):
    mod = _mod()
    cal = _std_calendars(
        tmp_path, cn_trading={OCT: {date(2026, 10, 30)}},
        us_trading={OCT: {date(2026, 10, 30)}}, months=(OCT,))
    store = _mod().YieldSpreadStore()

    with pytest.raises(ViewError) as exc:
        store.load([])
    assert exc.value.code == "BATCH_SET_EMPTY"

    safe_batch = publish_parquet_batch(
        BatchSpec(batch_id="safe-x", dataset="safe.crossborder_monthly",
                  object_name="safe.crossborder_monthly", schema_version="v1",
                  rows=[SafeCrossborderMonthly(
                      period_month=OCT, item="total", currency="CNY", scope=Scope.ALL,
                      release_id="r-x", income_mn=1.0, expenditure_mn=0.5,
                      status=ObservationStatus.REPORTED, source_locator="sheet!x")],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), tmp_path / "safe",
        release_batches=[publish_parquet_batch(
            BatchSpec(batch_id="rel-r-x", dataset="core.release", object_name="core.release",
                      schema_version="v1", rows=[_release("r-x", datetime(2026, 10, 30, 18, 0, tzinfo=CST))],
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
            tmp_path / "safe").path]).path
    with pytest.raises(ViewError) as exc2:
        store.load([safe_batch])
    assert exc2.value.code == "YIELD_SCOPE_UNSUPPORTED"

    # 冲突：同一业务键不同载荷
    rel_a = publish_parquet_batch(
        BatchSpec(batch_id="rel-cf", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release("cf", datetime(2026, 10, 30, 18, 0, tzinfo=CST))],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), tmp_path / "cf-obs-a").path
    rel_b = publish_parquet_batch(
        BatchSpec(batch_id="rel-cf", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release("cf", datetime(2026, 10, 30, 18, 0, tzinfo=CST))],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), tmp_path / "cf-obs-b").path
    obs_a = publish_parquet_batch(
        BatchSpec(batch_id="obs-cf-a", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1",
                  rows=[MacroObservation(series_id=CN, period_start=date(2026, 10, 30),
                                         period_end=date(2026, 10, 30), release_id="cf",
                                         status=ObservationStatus.REPORTED,
                                         source_locator="fixture!a", value=2.15,
                                         observation_date=date(2026, 10, 30))],
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        tmp_path / "cf-obs-a", release_batches=[rel_a]).path
    obs_b = publish_parquet_batch(
        BatchSpec(batch_id="obs-cf-b", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1",
                  rows=[MacroObservation(series_id=CN, period_start=date(2026, 10, 30),
                                         period_end=date(2026, 10, 30), release_id="cf",
                                         status=ObservationStatus.REPORTED,
                                         source_locator="fixture!b", value=2.99,
                                         observation_date=date(2026, 10, 30))],
                  published_at=datetime(2026, 12, 10, 9, 6, tzinfo=CST)),
        tmp_path / "cf-obs-b", release_batches=[rel_b]).path
    with pytest.raises(ViewError) as exc3:
        store.load([obs_a, obs_b])
    assert exc3.value.code == "OBSERVATION_CONFLICT"

    # 同观测键、同载荷：跨批次与重复传入都必须幂等去重，不得误抛 OBSERVATION_CONFLICT
    dedupe = _mod().YieldSpreadStore()
    assert dedupe.load([obs_a, obs_a]) == 1
    assert dedupe.count()["obs"] == 1
    rel_a_copy = publish_parquet_batch(
        BatchSpec(batch_id="rel-cf", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release("cf", datetime(2026, 10, 30, 18, 0, tzinfo=CST))],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        tmp_path / "cf-obs-a-copy").path
    obs_a_copy = publish_parquet_batch(
        BatchSpec(batch_id="obs-cf-a-copy", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1",
                  rows=[MacroObservation(series_id=CN, period_start=date(2026, 10, 30),
                                         period_end=date(2026, 10, 30), release_id="cf",
                                         status=ObservationStatus.REPORTED,
                                         source_locator="fixture!a", value=2.15,
                                         observation_date=date(2026, 10, 30))],
                  published_at=datetime(2026, 12, 10, 9, 7, tzinfo=CST)),
        tmp_path / "cf-obs-a-copy", release_batches=[rel_a_copy]).path
    dedupe2 = _mod().YieldSpreadStore()
    assert dedupe2.load([obs_a, obs_a_copy]) == 1
    assert dedupe2.count()["obs"] == 1

    cal_conflict_a = publish_calendar(
        tmp_path / "cc-a", version=CNV, series=CN,
        spans=[_span(date(2026, 10, 1), date(2026, 10, 31),
                     trading={date(2026, 10, 30)})])
    cal_conflict_b = publish_calendar(
        tmp_path / "cc-b", version=CNV, series=CN,
        spans=[_span(date(2026, 10, 1), date(2026, 10, 31),
                     trading={date(2026, 10, 29)})])
    with pytest.raises(ViewError) as exc4:
        store.load([cal_conflict_a, cal_conflict_b])
    assert exc4.value.code == "CALENDAR_CONFLICT"

    # 事务回滚：after_insert 抛错后状态与查询结果不变
    good = cal + [
        publish_obs(tmp_path / "ok-cn", rid="ok-cn", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=CN, rows=[_daily(date(2026, 10, 30), 2.15)]),
        publish_obs(tmp_path / "ok-us", rid="ok-us", available_at=datetime(2026, 10, 30, 18, 0, tzinfo=CST),
                    series=US, rows=[_daily(date(2026, 10, 30), 4.28)]),
    ]
    store.load(good)
    before = store.count()
    reg_before = store.registry
    spread_before = store.monthly_spread(OCT)["spread_bp"]

    def boom():
        raise RuntimeError("injected")

    with pytest.raises(RuntimeError):
        store.load(good, after_insert=boom)
    assert store.count() == before
    assert store.registry == reg_before
    assert store.monthly_spread(OCT)["spread_bp"] == spread_before

    # 登记哈希被篡改 → REGISTRY_MISMATCH
    refs = register_batches([good[0]])
    manifest = json.loads(Path(good[0]).joinpath("manifest.json").read_text(encoding="utf-8"))
    manifest["note"] = "tampered"
    Path(good[0]).joinpath("manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    with pytest.raises(ViewError) as exc5:
        _mod().YieldSpreadStore().load(refs, batch_dirs=[good[0]])
    assert exc5.value.code == "REGISTRY_MISMATCH"
