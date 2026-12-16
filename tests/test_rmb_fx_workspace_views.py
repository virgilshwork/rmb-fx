"""只读 DuckDB 分析视图层测试（Task D7a）。

模块顶层仅导入标准库、duckdb 与 pytest；业务模块全部在测试体内经 _mod() 延迟导入，
保证 workspace_views.py 缺失时逐条 failed 而非 collection error。
所有合成批次都在 tmp_path 现场构建，零外网调用。
"""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

CST = timezone(timedelta(hours=8))
UTC = timezone.utc
JUN, JUL, AUG, SEP, OCT = (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
                           date(2026, 9, 1), date(2026, 10, 1))
MONTHS = (JUL, AUG, SEP, OCT)


def _mod(name: str):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _last_day(m: date) -> date:
    return (date(m.year + m.month // 12, m.month % 12 + 1, 1) - timedelta(days=1))


def _release(rid: str, available_at: datetime, *, vintage: str | None = None):
    contracts = _mod("contracts")
    return contracts.Release(
        release_id=rid, source_url=f"https://example.invalid/{rid}",
        source_vintage=vintage or rid, source_timezone="Asia/Shanghai",
        availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=available_at, fetched_at=available_at + timedelta(hours=1),
        raw_uri=f"archive://rmb-fx/fixture/{rid}.xlsx", raw_sha256=f"sha-{rid}",
        published_date=available_at.date(), published_at=available_at,
        first_seen_at=available_at - timedelta(minutes=10),
    )


def _publish_release(out: Path, rid: str, available_at: datetime, *, batch_id: str | None = None,
                     vintage: str | None = None):
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=batch_id or f"rel-{rid}", dataset="core.release",
                      object_name="core.release", schema_version="v1",
                      rows=[_release(rid, available_at, vintage=vintage)],
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)


def publish_macro_series(out: Path, rows, *, batch_id: str):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    payload = [
        contracts.MacroSeries(
            series_id=sid, label_zh=label, economy="CN", theme="price",
            frequency=contracts.Frequency.M, measure=contracts.Measure.YOY_PCT,
            unit=contracts.Unit.PCT, seasonal_adjustment=contracts.SeasonalAdjustment.NSA,
            provider="NBS", definition="fixture definition", tenor=tenor,
            source_series_code=f"code-{sid}",
        )
        for (sid, label, tenor) in rows
    ]
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=batch_id, dataset="macro.series", object_name="macro.series",
                      schema_version="v1", rows=payload,
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_macro_obs(out: Path, *, rid: str, available_at: datetime, rows,
                      batch_id: str | None = None, vintage: str | None = None):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    rel = _publish_release(out, rid, available_at, vintage=vintage)
    payload = [
        contracts.MacroObservation(
            series_id=sid, period_start=ps, period_end=pe, release_id=rid,
            status=contracts.ObservationStatus.REPORTED, source_locator=f"fixture:{sid}:{ps}",
            value=value, observation_date=obs_date,
        )
        for (sid, ps, pe, value, obs_date) in rows
    ]
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=batch_id or f"obs-{rid}", dataset="macro.observation",
                      object_name="macro.observation", schema_version="v1", rows=payload,
                      published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path


def publish_fx_calendar(out: Path, months=(JUN, JUL, AUG, SEP, OCT)):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    rows = []
    for m in months:
        for version, sid in (("cal-cny-2026", "fx.usd_cny"), ("cal-cnh-2026", "fx.usd_cnh"),
                             ("cal-cfets-2026", "cfets.rmb_index")):
            for d in (m, _last_day(m)):
                rows.append(contracts.TradingCalendarEntry(
                    calendar_version=version, series_id=sid, calendar_date=d,
                    expected_value=True, basis="official calendar",
                    coverage_start=date(2026, 1, 1), coverage_end=date(2026, 12, 31)))
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id="d7a-fx-cal", dataset="ref.trading_calendar",
                      object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_fx_month(out: Path, m: date, *, rid: str | None = None,
                     available_at: datetime | None = None, cny=None, cnh=None, cfets=None,
                     official_mom: float | None = 1.0, only_series: str | None = None):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    ym = m.strftime("%Y%m")
    rid = rid or f"fx-{ym}"
    at = available_at or datetime(_last_day(m).year, _last_day(m).month, _last_day(m).day,
                                  18, 0, tzinfo=CST)
    rel = _publish_release(out, rid, at)
    vals = {
        "fx.usd_cny": cny, "fx.usd_cnh": cnh, "cfets.rmb_index": cfets,
    }
    rows = []
    for sid, value in vals.items():
        if only_series is not None and sid != only_series:
            continue
        is_rate = sid != "cfets.rmb_index"
        rows.append(contracts.FxPriceMonthEnd(
            series_id=sid, report_month=m, release_id=rid,
            instrument_kind=(contracts.InstrumentKind.BILATERAL_RATE if is_rate
                             else contracts.InstrumentKind.INDEX_LEVEL),
            observed_date=_last_day(m), value=value,
            status=contracts.ObservationStatus.REPORTED, source_locator=f"fixture:{sid}",
            quote_direction=(contracts.QuoteDirection.CNY_PER_USD if is_rate else None),
            time_basis=(_mod("fx_monthly").RULES[sid].time_basis),
            official_mom_pct=None if is_rate else official_mom,
        ))
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=f"fxobs-{rid}", dataset="fx.price_month_end",
                      object_name="fx.price_month_end", schema_version="v1", rows=rows,
                      published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path


def publish_safe_conv_month(out: Path, m: date, *, customer_net=60.0, all_net=510.0,
                            rid: str | None = None, available_at: datetime | None = None,
                            only_scope: str | None = None):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    ym = m.strftime("%Y%m")
    rid = rid or f"conv-{ym}"
    at = available_at or datetime(_last_day(m).year, _last_day(m).month, _last_day(m).day,
                                  18, 0, tzinfo=CST)
    rel = _publish_release(out, rid, at)
    rows = []
    for scope, net in ((contracts.Scope.CUSTOMER, customer_net), (contracts.Scope.ALL, all_net)):
        if only_scope is not None and scope.value != only_scope:
            continue
        rows.append(contracts.SafeFxConversionMonthly(
            period_month=m, item="total", scope=scope, currency="CNY", release_id=rid,
            settlement_mn=2000.0 + net, sale_mn=2000.0,
            status=contracts.ObservationStatus.REPORTED,
            source_locator=f"fixture:conv:{scope.value}",
        ))
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=f"convobs-{rid}", dataset="safe.fx_conversion_monthly",
                      object_name="safe.fx_conversion_monthly", schema_version="v1",
                      rows=rows, published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path


def publish_safe_cb_month(out: Path, m: date, *, net=110.0, rid: str | None = None,
                          available_at: datetime | None = None, only_customer: bool = False):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    ym = m.strftime("%Y%m")
    rid = rid or f"cb-{ym}"
    at = available_at or datetime(_last_day(m).year, _last_day(m).month, _last_day(m).day,
                                  18, 0, tzinfo=CST)
    rel = _publish_release(out, rid, at)
    rows = [contracts.SafeCrossborderMonthly(
        period_month=m, item="total", currency="CNY", scope="customer", release_id=rid,
        income_mn=1000.0 + net, expenditure_mn=1000.0,
        status=contracts.ObservationStatus.REPORTED, source_locator="fixture:cb:customer",
    )]
    if not only_customer:
        rows.append(contracts.SafeCrossborderMonthly(
            period_month=m, item="total", currency="CNY", scope="all", release_id=rid,
            income_mn=3000.0 + net, expenditure_mn=3000.0,
            status=contracts.ObservationStatus.REPORTED, source_locator="fixture:cb:all",
        ))
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=f"cbobs-{rid}", dataset="safe.crossborder_monthly",
                      object_name="safe.crossborder_monthly", schema_version="v1",
                      rows=rows, published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path


def publish_yield_calendar(out: Path, months=(JUN, JUL, AUG, SEP, OCT)):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    rows = []
    for m in months:
        end = _last_day(m)
        d = m
        while d <= end:
            rows.append(contracts.TradingCalendarEntry(
                calendar_version="cal-cn-bond-2026", series_id="yield.cn_10y",
                calendar_date=d, expected_value=True, basis="official calendar",
                coverage_start=m, coverage_end=end))
            rows.append(contracts.TradingCalendarEntry(
                calendar_version="cal-us-tsy-2026", series_id="yield.us_10y",
                calendar_date=d, expected_value=True, basis="official calendar",
                coverage_start=m, coverage_end=end))
            d += timedelta(days=1)
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id="d7a-yield-cal", dataset="ref.trading_calendar",
                      object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out).path


def publish_yield_month(out: Path, m: date, *, cn: float | None, us: float | None,
                        rid: str | None = None, available_at: datetime | None = None,
                        cn_date: date | None = None, us_date: date | None = None):
    contracts = _mod("contracts")
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    ym = m.strftime("%Y%m")
    rid = rid or f"yld-{ym}"
    at = available_at or datetime(_last_day(m).year, _last_day(m).month, _last_day(m).day,
                                  18, 0, tzinfo=CST)
    rel = _publish_release(out, rid, at)
    end = _last_day(m)
    rows = []
    for sid, value, obs_date in (("yield.cn_10y", cn, cn_date or end),
                                 ("yield.us_10y", us, us_date or end)):
        if value is None:
            continue
        rows.append(contracts.MacroObservation(
            series_id=sid, period_start=obs_date, period_end=obs_date, release_id=rid,
            status=contracts.ObservationStatus.REPORTED, source_locator=f"fixture:{sid}",
            value=value, observation_date=obs_date,
        ))
    return pb.publish_parquet_batch(
        pub.BatchSpec(batch_id=f"yldobs-{rid}", dataset="macro.observation",
                      object_name="macro.observation", schema_version="v1", rows=rows,
                      published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path


def build_world(root: Path, *, with_safe: bool = True, with_yield: bool = True,
                with_revision: bool = False):
    root.mkdir(parents=True, exist_ok=True)
    fx_fields = {JUN: (7.10, 7.11, 95.0), JUL: (7.08, 7.09, 96.0), AUG: (7.06, 7.07, 97.0),
                 SEP: (7.04, 7.05, 98.0), OCT: (7.02, 7.03, 99.0)}
    fx_batches = []
    for m in (JUN, JUL, AUG, SEP, OCT):
        cny, cnh, cfets = fx_fields[m]
        fx_batches.append(publish_fx_month(root / "fx", m, cny=cny, cnh=cnh, cfets=cfets,
                                           official_mom=1.0))
    fx_batches.append(publish_fx_calendar(root / "fx"))
    safe_batches = []
    if with_safe:
        for i, m in enumerate(MONTHS, start=1):
            safe_batches.append(publish_safe_conv_month(
                root / "safe", m, customer_net=50 + 10 * i, all_net=500 + 10 * i))
            safe_batches.append(publish_safe_cb_month(root / "safe", m, net=100 + 10 * i))
        if with_revision:
            at = datetime(2026, 11, 5, 9, 0, tzinfo=CST)
            safe_batches.append(publish_safe_cb_month(
                root / "safe", OCT, net=170.0, rid="cb-rev-oct", available_at=at,
                only_customer=True))
    yield_batches = []
    if with_yield:
        yield_batches.append(publish_yield_calendar(root / "yield"))
        yvals = {JUN: (2.0, 4.0), JUL: (2.1, 4.05), AUG: (2.2, 4.1),
                 SEP: (2.3, 4.15), OCT: (2.4, 4.2)}
        for m in (JUN, JUL, AUG, SEP, OCT):
            cn, us = yvals[m]
            yield_batches.append(publish_yield_month(root / "yield", m, cn=cn, us=us))
    return {"fx": fx_batches, "safe": safe_batches, "yield": yield_batches}


def _view_sql(ws, name: str):
    cur = ws.conn.execute(f"SELECT * FROM {name}")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]
    return cols, rows


def _table_types(ws, name: str):
    rows = ws.conn.execute(f"DESCRIBE SELECT * FROM {name}").fetchall()
    return [(r[0], str(r[1]).upper()) for r in rows]


# --------------------------------------------------------------------------- #
# 1. 长视图结构与联结
# --------------------------------------------------------------------------- #
def test_d7a_macro_observations_view_joins_series_and_release_audit_columns(tmp_path):
    wv = _mod("workspace_views")
    assert wv.VIEW_MACRO_OBSERVATIONS == "macro_observations"
    obs = publish_macro_obs(
        tmp_path / "m", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[
            ("cn_cpi_yoy", date(2026, 10, 1), date(2026, 10, 31), 0.40, date(2026, 10, 31)),
            ("cn_cpi_yoy", date(2027, 1, 1), date(2027, 2, 28), 0.55, None),
        ])
    series = publish_macro_series(tmp_path / "m", [
        ("cn_cpi_yoy", "居民消费价格同比", None),
        ("yield.cn_10y", "中债 10Y", "10Y"),
    ], batch_id="series-m1")
    ws = wv.WorkspaceViews(macro_batches=[obs], series_batches=[series])
    cols, rows = _view_sql(ws, "macro_observations")
    assert cols == [name for name, _ in wv.MACRO_OBSERVATIONS_COLUMNS]
    assert len(cols) == 26
    types = dict(_table_types(ws, "macro_observations"))
    assert types["value"] == "DOUBLE"
    assert types["period_start"].startswith("DATE")
    assert types["available_at"] == "VARCHAR" and types["published_at"] == "VARCHAR"
    assert types["tenor"] == "VARCHAR"
    assert len(rows) == 2
    by_start = {r["period_start"]: r for r in rows}
    oct_row = by_start[date(2026, 10, 1)]
    assert oct_row["series_id"] == "cn_cpi_yoy" and oct_row["label_zh"] == "居民消费价格同比"
    assert oct_row["economy"] == "CN" and oct_row["frequency"] == "MONTHLY" or oct_row["frequency"] == "M"
    assert oct_row["tenor"] is None and oct_row["value"] == 0.4
    assert oct_row["release_id"] == "rel-m1" and oct_row["available_at"] == \
        "2026-11-10T09:00:00+08:00"
    assert oct_row["availability_basis"] == "verified_timestamp"
    assert oct_row["published_date"] == date(2026, 11, 10)
    assert oct_row["first_seen_at"] == "2026-11-10T08:50:00+08:00"
    assert oct_row["source_vintage"] == "rel-m1"
    assert oct_row["source_url"] == "https://example.invalid/rel-m1"
    assert oct_row["raw_sha256"] == "sha-rel-m1"
    merged = by_start[date(2027, 1, 1)]
    assert merged["period_end"] == date(2027, 2, 28) and merged["value"] == 0.55
    assert merged["observation_date"] is None
    assert ws.views == ("macro_observations",) and len(ws.registry) == 2
    ws.close()


def test_d7a_macro_observations_without_series_batches_and_unregistered_series_preserved(tmp_path):
    wv = _mod("workspace_views")
    obs = publish_macro_obs(
        tmp_path / "m", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[
            ("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, date(2026, 10, 31)),
            ("cn_unknown", SEP, date(2026, 9, 30), 1.23, date(2026, 9, 30)),
        ])
    ws_no_meta = wv.WorkspaceViews(macro_batches=[obs])
    _, rows = _view_sql(ws_no_meta, "macro_observations")
    assert len(rows) == 2
    for r in rows:
        for col in ("label_zh", "economy", "theme", "frequency", "measure", "unit",
                    "seasonal_adjustment", "provider", "tenor"):
            assert r[col] is None
    assert {r["series_id"] for r in rows} == {"cn_cpi_yoy", "cn_unknown"}
    ws_no_meta.close()

    part = publish_macro_series(tmp_path / "m", [("cn_cpi_yoy", "CPI", None)], batch_id="series-part")
    ws_part = wv.WorkspaceViews(macro_batches=[obs], series_batches=[part])
    _, rows2 = _view_sql(ws_part, "macro_observations")
    assert len(rows2) == 2
    got = {r["series_id"]: r for r in rows2}
    assert got["cn_cpi_yoy"]["label_zh"] == "CPI" and got["cn_unknown"]["label_zh"] is None
    with pytest.raises(wv.ViewError) as exc:
        ws_part.build_macro_observations([obs], series_batches=[part], require_series_coverage=True)
    assert exc.value.code == wv.CODE_WORKSPACE_DATA_CONFLICT
    ws_part.close()


# --------------------------------------------------------------------------- #
# 2. as_of 选版 / 撤回 / ambiguous
# --------------------------------------------------------------------------- #
def test_d7a_query_macro_observations_as_of_versioning_withdrawn_and_combined_period(tmp_path):
    contracts = _mod("contracts")
    wv = _mod("workspace_views")
    # 手工构造多版本状态（withdrawn/suppressed 场景）
    out = tmp_path / "m"
    rel = _publish_release(out, "rel-v3", datetime(2026, 11, 20, 9, 0, tzinfo=CST))
    pb = _mod("parquet_batch")
    pub = _mod("publish")
    rows = [
        contracts.MacroObservation(
            series_id="cn_cpi_yoy", period_start=OCT, period_end=date(2026, 10, 31),
            release_id="rel-v3", status=contracts.ObservationStatus.REPORTED,
            source_locator="fixture", value=0.30, observation_date=date(2026, 10, 31)),
        contracts.MacroObservation(
            series_id="cn_cpi_yoy", period_start=JUL, period_end=date(2026, 7, 31),
            release_id="rel-v3", status=contracts.ObservationStatus.WITHDRAWN,
            source_locator="fixture", value=None, observation_date=date(2026, 7, 31)),
        contracts.MacroObservation(
            series_id="cn_ppi_yoy", period_start=JUL, period_end=date(2026, 7, 31),
            release_id="rel-v3", status=contracts.ObservationStatus.SUPPRESSED,
            source_locator="fixture", value=None, observation_date=date(2026, 7, 31)),
    ]
    v3_batch = pb.publish_parquet_batch(
        pub.BatchSpec(batch_id="obs-v3", dataset="macro.observation",
                      object_name="macro.observation", schema_version="v1", rows=rows,
                      published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)), out,
        release_batches=[rel.path]).path
    batches = [
        publish_macro_obs(out, rid="rel-v1", available_at=datetime(2026, 8, 5, 9, 0, tzinfo=CST),
                          rows=[("cn_cpi_yoy", JUL, date(2026, 7, 31), 0.10, date(2026, 7, 31))]),
        publish_macro_obs(out, rid="rel-v2", available_at=datetime(2026, 9, 5, 9, 0, tzinfo=CST),
                          rows=[("cn_cpi_yoy", JUL, date(2026, 7, 31), 0.20, date(2026, 7, 31))]),
        publish_macro_obs(out, rid="rel-comb", available_at=datetime(2026, 11, 1, 9, 0, tzinfo=CST),
                          rows=[("cn_cpi_yoy", date(2027, 1, 1), date(2027, 2, 28), 0.77, None)]),
        v3_batch,
    ]
    ws = wv.WorkspaceViews()
    assert ws.build_macro_observations(batches) == 6

    before = ws.query_macro_observations_as_of(datetime(2026, 7, 1, 0, 0, tzinfo=CST))
    assert before == []
    v1 = ws.query_macro_observations_as_of(datetime(2026, 8, 10, 0, 0, tzinfo=CST))
    assert [(r["release_id"], r["value"]) for r in v1] == [("rel-v1", 0.1)]
    v2 = ws.query_macro_observations_as_of(datetime(2026, 9, 10, 0, 0, tzinfo=CST))
    assert [(r["release_id"], r["value"]) for r in v2] == [("rel-v2", 0.2)]
    late = ws.query_macro_observations_as_of(datetime(2026, 11, 25, 0, 0, tzinfo=CST))
    by_key = {(r["series_id"], r["period_start"]): r for r in late}
    withdrawn = by_key[("cn_cpi_yoy", JUL)]
    assert withdrawn["status"] == "withdrawn" and withdrawn["value"] is None
    assert withdrawn["release_id"] == "rel-v3"
    suppress = by_key[("cn_ppi_yoy", JUL)]
    assert suppress["status"] == "suppressed" and suppress["value"] is None
    assert by_key[("cn_cpi_yoy", OCT)]["value"] == 0.3
    assert by_key[("cn_cpi_yoy", date(2027, 1, 1))]["period_end"] == date(2027, 2, 28)

    # series_ids 过滤 + 精确 26 键 + 排序
    only_cpi = ws.query_macro_observations_as_of(
        datetime(2026, 11, 25, 0, 0, tzinfo=CST), series_ids=["cn_cpi_yoy"])
    assert all(r["series_id"] == "cn_cpi_yoy" for r in only_cpi)
    assert list(only_cpi[0].keys()) == [name for name, _ in wv.MACRO_OBSERVATIONS_COLUMNS]
    assert len(only_cpi[0]) == 26
    assert [(r["period_start"], r["period_end"]) for r in only_cpi] == sorted(
        (r["period_start"], r["period_end"]) for r in only_cpi)
    with pytest.raises(wv.ViewError) as exc:
        ws.query_macro_observations_as_of(datetime(2026, 11, 25))
    assert exc.value.code == wv.CODE_WORKSPACE_AS_OF_NAIVE
    ws.close()


def test_d7a_query_macro_observations_as_of_same_instant_ambiguous_fail_closed(tmp_path):
    wv = _mod("workspace_views")
    versioning = _mod("versioning")
    out = tmp_path / "m"
    at = datetime(2026, 11, 10, 9, 0, tzinfo=CST)
    b1 = publish_macro_obs(out, rid="rel-a", available_at=at,
                           rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, date(2026, 10, 31))])
    b2 = publish_macro_obs(out, rid="rel-b", available_at=at,
                           rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.41, date(2026, 10, 31))])
    ws = wv.WorkspaceViews(macro_batches=[b1, b2])
    with pytest.raises(versioning.VersionOrderUnverified) as exc:
        ws.query_macro_observations_as_of(datetime(2026, 11, 15, 0, 0, tzinfo=CST))
    assert exc.value.code == "VERSION_ORDER_UNVERIFIED"
    ws.close()

    # 同时点、同内容签名不误报冲突
    b3 = publish_macro_obs(out, rid="rel-c", available_at=at,
                           rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, date(2026, 10, 31))])
    ws2 = wv.WorkspaceViews(macro_batches=[b1, b3])
    rows = ws2.query_macro_observations_as_of(datetime(2026, 11, 15, 0, 0, tzinfo=CST))
    assert len(rows) == 1 and rows[0]["value"] == 0.4
    ws2.close()


# --------------------------------------------------------------------------- #
# 3. 宽视图 rmb_fx_monthly
# --------------------------------------------------------------------------- #
def test_d7a_rmb_fx_monthly_4month_wide_view_and_sql_contract(tmp_path):
    wv = _mod("workspace_views")
    w = build_world(tmp_path / "w", with_revision=True)
    ws = wv.WorkspaceViews(months=MONTHS, fx_batches=w["fx"], safe_batches=w["safe"],
                           yield_batches=w["yield"])
    cols, rows = _view_sql(ws, "rmb_fx_monthly")
    assert cols == [name for name, _ in wv.RMB_FX_MONTHLY_COLUMNS]
    assert len(cols) == 31
    assert not any("net" in c and "netting" in c for c in cols)
    assert "safe_conv_customer_net_mn" in cols and "safe_cb_customer_net_mn" in cols
    assert "yield_blocker_code" in cols and "fx_status" in cols
    types = dict(_table_types(ws, "rmb_fx_monthly"))
    assert types["report_month"].startswith("DATE") and types["as_of"] == "VARCHAR"
    assert types["usd_cny_level"] == "DOUBLE" and types["cn_10y_pct"] == "DOUBLE"
    assert types["yield_common_date"].startswith("DATE")
    rows = {r["report_month"]: r for r in rows}
    assert sorted(rows) == list(MONTHS)
    first, second, third, fourth = (rows[m] for m in MONTHS)
    assert first["safe_conv_customer_rolling_3m_mn"] is None
    assert second["safe_conv_customer_rolling_3m_mn"] is None
    assert first["safe_status"] == "partial" and second["safe_status"] == "partial"
    assert third["safe_status"] == "ok" and fourth["safe_status"] == "ok"
    assert third["safe_conv_customer_rolling_3m_mn"] == 210.0
    assert fourth["safe_conv_customer_rolling_3m_mn"] == 240.0
    assert fourth["safe_conv_all_rolling_3m_mn"] == 1590.0
    assert fourth["safe_cb_customer_rolling_3m_mn"] == 390.0
    assert third["safe_conv_customer_net_mn"] == 80.0
    assert third["safe_conv_customer_net_change_mn"] == 10.0
    assert fourth["safe_cb_customer_net_mn"] == 140.0  # 默认 as_of=None：11-05 修订不可见
    assert third["usd_cny_level"] == 7.04 and third["usd_cnh_level"] == 7.05
    assert third["usd_cny_rmb_appreciation_pct"] == pytest.approx((7.06 / 7.04 - 1.0) * 100.0)
    assert third["usd_cnh_self_mom_pct"] == pytest.approx((7.05 - 7.07) / 7.07 * 100.0)
    assert fourth["cfets_level"] == 99.0
    assert fourth["cfets_official_mom_pct"] == pytest.approx(1.0)
    assert fourth["cfets_self_mom_pct"] == pytest.approx((99.0 - 98.0) / 98.0 * 100.0)
    assert fourth["cfets_reconciliation_diff_pp"] == pytest.approx(
        (99.0 - 98.0) / 98.0 * 100.0 - 1.0)
    assert first["fx_status"] == "ok" and fourth["fx_status"] == "ok"
    assert fourth["yield_common_date"] == _last_day(OCT)
    assert fourth["cn_us_10y_spread_bp"] == pytest.approx((2.4 - 4.2) * 100.0)
    assert fourth["cn_us_10y_spread_change_bp"] == pytest.approx(5.0)
    assert fourth["yield_status"] == "ok" and fourth["yield_blocker_code"] is None
    assert fourth["as_of"] == "2026-10-31T23:59:59.999999+08:00"

    # 显式统一 as_of 反转"无前视"：11-05 的修订可见（Oct 净额 170，变动 +40，滚动 420）
    ws2 = wv.WorkspaceViews()
    ws2.build_rmb_fx_monthly(
        months=MONTHS, fx_batches=w["fx"], safe_batches=w["safe"], yield_batches=w["yield"],
        as_of=datetime(2026, 11, 15, 9, 0, tzinfo=CST))
    _, rows2 = _view_sql(ws2, "rmb_fx_monthly")
    r2 = {r["report_month"]: r for r in rows2}
    assert r2[OCT]["safe_cb_customer_net_mn"] == 170.0
    assert r2[OCT]["safe_cb_customer_net_change_mn"] == 40.0
    assert r2[OCT]["safe_cb_customer_rolling_3m_mn"] == 420.0
    assert r2[JUL]["as_of"] == "2026-11-15T09:00:00+08:00"
    ws.close(); ws2.close()


def test_d7a_rmb_fx_monthly_optional_yield_omitted_and_optional_safe_omitted(tmp_path):
    wv = _mod("workspace_views")
    w = build_world(tmp_path / "w", with_safe=True, with_yield=False)
    with wv.WorkspaceViews(months=[OCT], fx_batches=w["fx"], safe_batches=w["safe"],
                           yield_batches=None) as ws:
        _, rows = _view_sql(ws, "rmb_fx_monthly")
        row = rows[0]
        assert row["yield_status"] == "omitted"
        assert row["safe_status"] == "ok"
        for c in ("yield_common_date", "cn_10y_pct", "us_10y_pct", "cn_us_10y_spread_bp",
                  "cn_us_10y_spread_change_bp", "yield_blocker_code"):
            assert row[c] is None
    w2 = build_world(tmp_path / "w2", with_safe=False, with_yield=False)
    with wv.WorkspaceViews(months=[OCT], fx_batches=w2["fx"]) as ws2:
        _, rows = _view_sql(ws2, "rmb_fx_monthly")
        row = rows[0]
        assert row["safe_status"] == "omitted" and row["yield_status"] == "omitted"
        for c in ("safe_conv_customer_net_mn", "safe_conv_customer_net_change_mn",
                  "safe_conv_customer_rolling_3m_mn", "safe_conv_all_net_mn",
                  "safe_conv_all_net_change_mn", "safe_conv_all_rolling_3m_mn",
                  "safe_cb_customer_net_mn", "safe_cb_customer_net_change_mn",
                  "safe_cb_customer_rolling_3m_mn"):
            assert row[c] is None


def test_d7a_rmb_fx_monthly_yield_missing_quote_and_calendar_uncovered_no_cross_date_stitch(tmp_path):
    wv = _mod("workspace_views")
    w = build_world(tmp_path / "w", with_safe=False, with_yield=False)
    cal = publish_yield_calendar(tmp_path / "ycal", months=(SEP, OCT))
    # 错日：CN 报价在 10-30，US 在 10-31；共同观测日 10-31 缺 CN -> OBSERVATION_MISSING
    obs_missing = publish_yield_month(
        tmp_path / "ym", OCT, cn=2.3, us=4.2, rid="y-miss",
        cn_date=date(2026, 10, 30), us_date=date(2026, 10, 31))
    ws = wv.WorkspaceViews()
    ws.build_rmb_fx_monthly(months=[OCT], fx_batches=w["fx"],
                            yield_batches=[cal, obs_missing])
    _, rows = _view_sql(ws, "rmb_fx_monthly")
    r = rows[0]
    assert r["yield_status"] == "blocked"
    assert r["yield_blocker_code"] == "OBSERVATION_MISSING"
    assert r["yield_common_date"] == date(2026, 10, 31)
    for c in ("cn_10y_pct", "us_10y_pct", "cn_us_10y_spread_bp", "cn_us_10y_spread_change_bp"):
        assert r[c] is None
    ws.close()
    # 日历未覆盖：无 10 月日历，报价在 10-31 -> CALENDAR_UNCOVERED，不跨日拼值
    obs_ok = publish_yield_month(tmp_path / "ym2", OCT, cn=2.3, us=4.2, rid="y-ok")
    ws2 = wv.WorkspaceViews()
    ws2.build_rmb_fx_monthly(months=[OCT], fx_batches=w["fx"], yield_batches=[obs_ok])
    _, rows2 = _view_sql(ws2, "rmb_fx_monthly")
    r2 = rows2[0]
    assert r2["yield_status"] == "blocked"
    assert r2["yield_blocker_code"] == "CALENDAR_UNCOVERED"
    assert r2["yield_common_date"] is None
    for c in ("cn_10y_pct", "us_10y_pct", "cn_us_10y_spread_bp", "cn_us_10y_spread_change_bp"):
        assert r2[c] is None
    ws2.close()


def test_d7a_rmb_fx_monthly_unresolved_version_conflict_fail_closed(tmp_path):
    wv = _mod("workspace_views")
    w = build_world(tmp_path / "w", with_safe=True, with_yield=True)
    at = datetime(_last_day(OCT).year, _last_day(OCT).month, _last_day(OCT).day,
                  18, 0, tzinfo=CST)
    # FX 同 available_at 异载荷
    fx_amb = publish_fx_month(tmp_path / "ambfx", OCT, rid="fx-amb",
                              available_at=at, cny=7.99, cnh=7.03, cfets=99.0)
    ws = wv.WorkspaceViews()
    with pytest.raises(wv.ViewError) as exc:
        ws.build_rmb_fx_monthly(months=[OCT], fx_batches=[*w["fx"], fx_amb])
    assert exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"
    # SAFE 同 available_at 异载荷
    cb_amb = publish_safe_cb_month(tmp_path / "ambsafe", OCT, net=999.0, rid="cb-amb",
                                   available_at=at, only_customer=True)
    with pytest.raises(wv.ViewError) as exc2:
        ws.build_rmb_fx_monthly(months=[OCT], fx_batches=w["fx"],
                                safe_batches=[*w["safe"], cb_amb])
    assert exc2.value.code == "SAFE_AVAILABLE_AT_AMBIGUOUS"
    # YIELD 同 available_at 异载荷
    yld_amb = publish_yield_month(tmp_path / "ambyld", OCT, cn=2.99, us=4.2, rid="y-amb",
                                   available_at=at)
    with pytest.raises(wv.ViewError) as exc3:
        ws.build_rmb_fx_monthly(months=[OCT], fx_batches=w["fx"],
                                yield_batches=[*w["yield"], yld_amb])
    assert exc3.value.code == "YIELD_SPREAD_AMBIGUOUS"
    ws.close()


def test_d7a_rmb_fx_monthly_months_and_as_of_validation(tmp_path):
    wv = _mod("workspace_views")
    ws = wv.WorkspaceViews()
    dummy = [tmp_path / "not-a-batch"]
    for bad_months in ([], [date(2026, 10, 1), date(2026, 10, 15)],
                       [date(2026, 11, 1), date(2026, 10, 1)],
                       [datetime(2026, 10, 1, 9, 0)]):
        with pytest.raises(wv.ViewError) as exc:
            ws.build_rmb_fx_monthly(months=bad_months, fx_batches=dummy)
        assert exc.value.code == wv.CODE_WORKSPACE_MONTHS_INVALID
    with pytest.raises(wv.ViewError) as exc2:
        ws.build_rmb_fx_monthly(months=MONTHS, fx_batches=dummy,
                                as_of=datetime(2026, 11, 1, 9, 0))
    assert exc2.value.code == wv.CODE_WORKSPACE_AS_OF_NAIVE
    ws.close()

    # 合法非月初升序日期归一月初，正确落到报告月
    w = build_world(tmp_path / "w", with_safe=False, with_yield=False)
    ws2 = wv.WorkspaceViews()
    ws2.build_rmb_fx_monthly(
        months=[date(2026, 7, 15), date(2026, 8, 20)],
        fx_batches=w["fx"], as_of=datetime(2026, 11, 15, 9, 0, tzinfo=CST))
    _, rows = _view_sql(ws2, "rmb_fx_monthly")
    assert [r["report_month"] for r in rows] == [JUL, AUG]
    ws2.close()


# --------------------------------------------------------------------------- #
# 4. 输入安全边界 / BatchRef / 零写入
# --------------------------------------------------------------------------- #
def test_d7a_workspace_rejects_staging_report_layer_parent_scan_and_wrong_scope(tmp_path):
    wv = _mod("workspace_views")
    pb = _mod("parquet_batch")
    w = build_world(tmp_path / "w", with_safe=False, with_yield=False)
    obs = publish_macro_obs(
        tmp_path / "m", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.4, date(2026, 10, 31))])
    ws = wv.WorkspaceViews()
    with pytest.raises(wv.ViewError) as exc:
        ws.build_macro_observations([tmp_path / ".staging-abc"])
    assert exc.value.code == wv.CODE_WORKSPACE_BATCH_NOT_COMMITTED

    report_dir = tmp_path / "report.snapshot"
    report_dir.mkdir()
    (report_dir / "snapshot.json").write_text("{}", encoding="utf-8")
    with pytest.raises(wv.ViewError) as exc2:
        ws.build_macro_observations([report_dir])
    assert exc2.value.code == wv.CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN
    fake_batch = tmp_path / "fake-report"
    fake_batch.mkdir()
    (fake_batch / "manifest.json").write_text(json.dumps({"object_name": "report.snapshot"}),
                                              encoding="utf-8")
    with pytest.raises(wv.ViewError) as exc3:
        ws.build_macro_observations([fake_batch])
    assert exc3.value.code == wv.CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN
    report_file = tmp_path / "checklist.json"
    report_file.write_text("{}", encoding="utf-8")
    with pytest.raises(wv.ViewError) as exc4:
        ws.build_macro_observations([report_file])
    assert exc4.value.code == wv.CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN

    # 父目录不自动发现
    parent = tmp_path / "root"
    parent.mkdir()
    with pytest.raises(Exception) as exc5:
        ws.build_macro_observations([parent])
    assert exc5.value.__class__.__name__ == "BatchReadError"
    assert exc5.value.code == "MANIFEST_MISSING"

    # 槽位作用域越界
    with pytest.raises(wv.ViewError) as exc6:
        ws.build_macro_observations([w["fx"][0]])
    assert exc6.value.code == wv.CODE_WORKSPACE_SCOPE_UNSUPPORTED
    with pytest.raises(wv.ViewError) as exc7:
        ws.build_rmb_fx_monthly(months=[OCT], fx_batches=[obs])
    assert exc7.value.code == wv.CODE_WORKSPACE_SCOPE_UNSUPPORTED
    ws.close()


def test_d7a_workspace_batch_ref_registry_cross_batch_conflict_and_atomic_rollback(tmp_path):
    wv = _mod("workspace_views")
    view = _mod("view")
    ob = publish_macro_obs(
        tmp_path / "m1", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.4, date(2026, 10, 31))])
    refs = view.register_batches([ob])
    ws = wv.WorkspaceViews(macro_batches=list(refs), macro_batch_dirs=[ob])
    assert isinstance(ws.registry, tuple) and len(ws.registry) == 1
    assert ws.registry == refs
    rows_before = ws.query_macro_observations_as_of(datetime(2026, 11, 15, 9, 0, tzinfo=CST))
    assert len(rows_before) == 1
    bad_id = dataclasses.replace(refs[0], batch_id="other")
    with pytest.raises(wv.ViewError) as exc:
        ws.build_macro_observations([bad_id], batch_dirs=[ob])
    assert exc.value.code == wv.CODE_WORKSPACE_REGISTRY_MISMATCH
    bad_hash = dataclasses.replace(refs[0], manifest_sha256="0" * 64)
    with pytest.raises(wv.ViewError) as exc2:
        ws.build_macro_observations([bad_hash], batch_dirs=[ob])
    assert exc2.value.code == wv.CODE_WORKSPACE_REGISTRY_MISMATCH
    with pytest.raises(wv.ViewError) as exc3:
        ws.build_macro_observations([bad_hash], batch_dirs=None)
    assert exc3.value.code == wv.CODE_WORKSPACE_BATCH_SET_INVALID

    # 跨批同 release_id 不同签名 -> DATA_CONFLICT，旧视图与 registry 原子保持
    ob2 = publish_macro_obs(
        tmp_path / "m2", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.4, date(2026, 10, 31))],
        vintage="other-vintage")
    with pytest.raises(wv.ViewError) as exc4:
        ws.build_macro_observations([ob, ob2])
    assert exc4.value.code == wv.CODE_WORKSPACE_DATA_CONFLICT
    assert ws.registry == refs
    assert ws.query_macro_observations_as_of(datetime(2026, 11, 15, 9, 0, tzinfo=CST)) == rows_before
    assert _view_sql(ws, "macro_observations")[1][0]["value"] == 0.4
    ws.close()


def test_d7a_workspace_zero_write_context_manager_close_and_dependency_boundary(tmp_path):
    wv = _mod("workspace_views")
    w = build_world(tmp_path / "w", with_safe=False, with_yield=False)
    obs = publish_macro_obs(
        tmp_path / "m", rid="rel-m1", available_at=datetime(2026, 11, 10, 9, 0, tzinfo=CST),
        rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.4, date(2026, 10, 31))])

    def snapshot(dirs):
        out = []
        for d in dirs:
            for p in sorted(Path(d).rglob("*")):
                if p.is_file():
                    out.append((str(p), hashlib.sha256(p.read_bytes()).hexdigest()))
        return out

    dirs = [obs, *w["fx"]]
    before = snapshot(dirs)
    with wv.WorkspaceViews(macro_batches=[obs], months=[OCT], fx_batches=w["fx"]) as ws:
        assert ws.views == ("macro_observations", "rmb_fx_monthly")
        assert len(ws.registry) == len(dirs)
        assert ws.conn is not None
    after = snapshot(dirs)
    assert before == after
    with pytest.raises(wv.ViewError) as exc:
        _ = ws.conn
    assert exc.value.code == wv.CODE_WORKSPACE_CLOSED
    with pytest.raises(wv.ViewError) as exc2:
        ws.build_macro_observations([obs])
    assert exc2.value.code == wv.CODE_WORKSPACE_CLOSED
    assert isinstance(ws.registry, tuple)
    ws.close()  # 幂等

    # 外部连接不随 close 关闭
    ext_conn = duckdb.connect()
    ws_ext = wv.WorkspaceViews(conn=ext_conn, macro_batches=[obs])
    ws_ext.close()
    assert ext_conn.execute("SELECT 1").fetchone()[0] == 1
    ext_conn.close()

    src = Path(wv.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    imported += [alias.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                 for alias in n.names]
    forbidden = ("report_snapshot", "renderer", "policy_events", "socket", "urllib",
                 "requests", "http.client", "httpx", "aiohttp")
    assert not any(any(f in name for f in forbidden) for name in imported)
    assert "ViewStore" not in src
    assert "ROW_NUMBER" not in src.upper()
    assert "select_as_of" not in src or "versioning" in src  # 允许共享内核 select_as_of
    assert "WHERE 1=1" not in src and "iterdir(" not in src and "glob(" not in src
