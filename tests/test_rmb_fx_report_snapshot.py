"""report.snapshot：四域总装、确定性冻结、原子落盘与离线回放。"""

import importlib
import json
import math
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis, FxPriceMonthEnd, InstrumentKind, Layer, MacroObservation,
    ObservationStatus, QuoteDirection, Release, SafeCrossborderMonthly, SafeFxConversionMonthly,
    Scope, TradingCalendarEntry,
)
from src.domains.rmb_fx.fx_monthly import CFETS, USDCNH, USDCNY, FxStore
from src.domains.rmb_fx.monthly import STATE_VALUE, month_window
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.safe_view import CROSSBORDER, CONVERSION, SafeStore
from src.domains.rmb_fx.view import ViewError, ViewStore
from src.domains.rmb_fx.yield_spread import (
    CN10Y, CN10Y_CALENDAR_VERSION, US10Y, US10Y_CALENDAR_VERSION, YieldSpreadStore,
)

TZ8 = timezone(timedelta(hours=8))
SEP = date(2026, 9, 1)
OCT = date(2026, 10, 1)
NOV = date(2026, 11, 1)
COV_START, COV_END = date(2026, 1, 1), date(2026, 12, 31)
CNY_CAL, CNH_CAL, CFETS_CAL = "cal-cny-2026", "cal-cnh-2026", "cal-cfets-2026"
CNY_BASIS = "16:30 CST closing"
CNH_BASIS = "17:00 HKT closing"


def _mod():
    """延迟导入：源码未创建时 12 条用例可被收集并逐条失败。"""
    return importlib.import_module("src.domains.rmb_fx.report_snapshot")


def _release(rid, at, *, url=None, raw_uri=None, sha=None):
    return Release(
        release_id=rid, source_url=url or f"https://example/{rid}", source_vintage=rid,
        source_timezone="Asia/Shanghai", availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=at, fetched_at=at + timedelta(hours=1),
        raw_uri=raw_uri or f"file://fixture/{rid}.xlsx", raw_sha256=sha or f"sha-{rid}",
        published_date=at.date(), published_at=at,
    )


def _publish(spec_rows, out, *, batch_id, dataset, object_name, releases=None, at=None):
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset=dataset, object_name=object_name,
                  schema_version="v1", rows=spec_rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=TZ8)),
        out, release_batches=releases).path


def publish_calendar(out, entries, *, batch_id):
    rows = [
        TradingCalendarEntry(calendar_version=cv, series_id=sid, calendar_date=d,
                             expected_value=exp, basis="official calendar",
                             coverage_start=cs, coverage_end=ce)
        for (cv, sid, d, exp, cs, ce) in entries
    ]
    return _publish(rows, out, batch_id=batch_id, dataset="ref.trading_calendar",
                    object_name="ref.trading_calendar")


def publish_fx(out, *, rid, at, rows, url=None, raw_uri=None, sha=None):
    rel = _publish([_release(rid, at, url=url, raw_uri=raw_uri, sha=sha)], out,
                   batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release")
    payload = [
        FxPriceMonthEnd(series_id=sid, report_month=month, release_id=rid,
                        instrument_kind=kind, observed_date=observed, value=value,
                        status=ObservationStatus(status), source_locator=f"sheet!{sid}",
                        quote_direction=direction, time_basis=tb, official_mom_pct=mom)
        for (sid, month, kind, observed, value, status, direction, tb, mom) in rows
    ]
    return _publish(payload, out, batch_id=f"fx-{rid}", dataset="fx.price_month_end",
                    object_name="fx.price_month_end", releases=[rel])


def fx_fixture(tmp_path, *, sep_cfets=True, cfets_official=0.55):
    """FX 三序列两月数据；sep_cfets=False 时缺 9 月 CFETS 报价（基期缺失场景）。"""
    out = tmp_path / "fx"
    cal = publish_calendar(out / "cal", [
        (CNY_CAL, USDCNY, date(2026, 9, 30), True, COV_START, COV_END),
        (CNY_CAL, USDCNY, date(2026, 10, 30), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 9, 29), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 10, 29), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 10, 30), False, COV_START, COV_END),
        (CFETS_CAL, CFETS, date(2026, 9, 30), True, COV_START, COV_END),
        (CFETS_CAL, CFETS, date(2026, 10, 30), True, COV_START, COV_END),
    ], batch_id="fx-cal")

    sep_rows = [
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0500, "reported",
         QuoteDirection.CNY_PER_USD, CNY_BASIS, None),
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 7.0600, "reported",
         QuoteDirection.CNY_PER_USD, CNH_BASIS, None),
    ]
    if sep_cfets:
        sep_rows.append(
            (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), 96.20, "reported",
             None, None, 0.50)
        )
    sep = publish_fx(out / "sep", rid="fx-sep", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
                     rows=sep_rows)
    oct_batch = publish_fx(
        out / "oct", rid="fx-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
        url="https://www.chinamoney.com.cn/fixture", raw_uri="https://example/raw/fx-oct.xlsx",
        sha="sha-verifiable",
        rows=[
            (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.1200, "reported",
             QuoteDirection.CNY_PER_USD, CNY_BASIS, None),
            (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 7.1350, "reported",
             QuoteDirection.CNY_PER_USD, CNH_BASIS, None),
            (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 97.35, "reported",
             None, None, cfets_official),
        ])
    store = FxStore()
    store.load([cal, sep, oct_batch])
    return store


def publish_safe(out, *, rid, at, rows, object_name):
    rel = _publish([_release(rid, at)], out, batch_id=f"rel-{rid}",
                   dataset="core.release", object_name="core.release")
    if object_name == CONVERSION:
        payload = [
            SafeFxConversionMonthly(
                period_month=month, item=item, scope=scope, currency=currency,
                release_id=rid, settlement_mn=a, sale_mn=b,
                status=ObservationStatus(status), source_locator=f"sheet!{item}:{scope.value}",
            )
            for (month, item, scope, currency, a, b, status) in rows
        ]
    else:
        payload = [
            SafeCrossborderMonthly(
                period_month=month, item=item, scope=scope, currency=currency,
                release_id=rid, income_mn=a, expenditure_mn=b,
                status=ObservationStatus(status), source_locator=f"sheet!{item}:{scope.value}",
            )
            for (month, item, scope, currency, a, b, status) in rows
        ]
    return _publish(payload, out, batch_id=f"obs-{rid}", dataset=object_name,
                    object_name=object_name, releases=[rel])


def safe_fixture(tmp_path, *, conversion_sep=True, conversion_status="reported"):
    """SAFE 两大核心指标两月数据。"""
    out = tmp_path / "safe"
    sep = []
    if conversion_sep:
        sep.append(publish_safe(
            out / "conv-sep", rid="conv-sep", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
            object_name=CONVERSION,
            rows=[(SEP, "total", Scope.ALL, "CNY", 1500000.0, 1600000.0,
                   ObservationStatus.REPORTED)]))
    oct_conv = publish_safe(
        out / "conv-oct", rid="conv-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
        object_name=CONVERSION,
        rows=[(OCT, "total", Scope.ALL, "CNY",
               None if conversion_status == "withdrawn" else 1816200.0,
               None if conversion_status == "withdrawn" else 1446500.0,
               ObservationStatus(conversion_status))])
    cb_sep = publish_safe(
        out / "cb-sep", rid="cb-sep", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
        object_name=CROSSBORDER,
        rows=[(SEP, "total", Scope.CUSTOMER, "CNY", 4616000.0, 4300000.0,
               ObservationStatus.REPORTED)])
    cb_oct = publish_safe(
        out / "cb-oct", rid="cb-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
        object_name=CROSSBORDER,
        rows=[(OCT, "total", Scope.CUSTOMER, "CNY", 5133000.0, 4616000.0,
               ObservationStatus.REPORTED)])
    store = SafeStore()
    store.load([*sep, oct_conv, cb_sep, cb_oct])
    return store


def publish_yield_obs(out, *, rid, at, series, rows):
    rel = _publish([_release(rid, at)], out, batch_id=f"rel-{rid}",
                   dataset="core.release", object_name="core.release")
    payload = [
        MacroObservation(series_id=series, period_start=ps, period_end=pe, release_id=rid,
                         status=ObservationStatus(status), source_locator=f"fixture!{ps}",
                         value=value, observation_date=obs_date)
        for (ps, pe, value, obs_date, status) in rows
    ]
    return _publish(payload, out, batch_id=f"obs-{rid}", dataset="macro.observation",
                    object_name="macro.observation", releases=[rel])


def yield_fixture(tmp_path, *, us_oct=True, cn_oct=True):
    """中美 10Y：9 月 09-30 与 10 月 10-30 为共同观测日。"""
    out = tmp_path / "yld"
    cal = publish_calendar(out / "cal", [
        (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (US10Y_CALENDAR_VERSION, US10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 30), True,
         date(2026, 10, 1), date(2026, 10, 31)),
        (US10Y_CALENDAR_VERSION, US10Y, date(2026, 10, 30), True,
         date(2026, 10, 1), date(2026, 10, 31)),
    ], batch_id="yld-cal")
    batches = [cal]
    batches.append(publish_yield_obs(
        out / "cn-sep", rid="cn-sep", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
        series=CN10Y, rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.10,
                             date(2026, 9, 30), ObservationStatus.REPORTED)]))
    batches.append(publish_yield_obs(
        out / "us-sep", rid="us-sep", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
        series=US10Y, rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.30,
                             date(2026, 9, 30), ObservationStatus.REPORTED)]))
    if cn_oct:
        batches.append(publish_yield_obs(
            out / "cn-oct", rid="cn-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
            series=CN10Y, rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.45,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]))
    if us_oct:
        batches.append(publish_yield_obs(
            out / "us-oct", rid="us-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
            series=US10Y, rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.30,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]))
    store = YieldSpreadStore()
    store.load(batches)
    return store


def publish_macro(out, *, rid, at, rows):
    rel = _publish([_release(rid, at)], out, batch_id=f"rel-{rid}",
                   dataset="core.release", object_name="core.release")
    payload = [
        MacroObservation(series_id=sid, period_start=ps, period_end=pe, release_id=rid,
                         status=ObservationStatus(status), source_locator=f"fixture!{sid}",
                         value=value, observation_date=obs)
        for (sid, ps, pe, value, obs, status) in rows
    ]
    return _publish(payload, out, batch_id=f"obs-{rid}", dataset="macro.observation",
                    object_name="macro.observation", releases=[rel])


def macro_fixture(tmp_path, *, rows=None, extra=None):
    out = tmp_path / "macro"
    if rows is None:
        rows = [("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None, ObservationStatus.REPORTED)]
    batches = [publish_macro(out, rid="macro-a", at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                             rows=rows)]
    if extra:
        batches.extend(extra)
    store = ViewStore()
    store.load(batches)
    return store


def world(tmp_path, *, fx=None, safe=None, yld=None, macro=None):
    return {
        "fx_store": fx or fx_fixture(tmp_path),
        "safe_store": safe or safe_fixture(tmp_path),
        "yield_store": yld or yield_fixture(tmp_path),
        "macro_store": macro,
    }


def build(mod, stores, *, macro_series=(), **kwargs):
    params = dict(
        report_month=OCT, report_kind="rmb_fx_monthly", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"],
        safe_store=stores["safe_store"], yield_store=stores["yield_store"],
        macro_store=stores["macro_store"], generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8),
        macro_series=macro_series,
    )
    params.update(kwargs)
    return mod.build_report_snapshot(**params)


# --------------------------------------------------------------------------- #
# RS-01
# --------------------------------------------------------------------------- #
def test_build_ready_snapshot_all_four_domains_and_complete_summary(tmp_path):
    mod = _mod()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    built = build(mod, stores, macro_series=("cn_cpi_yoy",))

    assert built.snapshot_status == "ready"
    assert built.ready_for_render is True
    assert built.blockers == ()
    assert built.snapshot.layer is Layer.REPORT
    assert built.snapshot.object_name == "report.snapshot"
    assert built.snapshot.manifest_uri == "snapshot.json"
    assert len(built.snapshot.manifest_sha256) == 64

    summary = built.summary
    assert summary["fx"][USDCNY]["level"] == pytest.approx(7.1200)
    assert summary["fx"][USDCNY]["self_mom_pct"] == pytest.approx(0.9929078014184397, rel=1e-6)
    assert summary["fx"][USDCNY]["instrument_kind"] == "bilateral_rate"
    assert summary["fx"][CFETS]["official_mom_pct"] == pytest.approx(0.55)
    assert summary["safe"]["fx_conversion_all_cny"]["net_mn"] == pytest.approx(369700.0)
    assert summary["safe"]["fx_conversion_all_cny"]["metric_name"] == "net_conversion_mn"
    assert summary["safe"]["fx_conversion_all_cny"]["net_change_mn"] == pytest.approx(
        369700.0 - (-100000.0))
    assert summary["safe"]["crossborder_customer_cny"]["net_mn"] == pytest.approx(517000.0)
    assert summary["yield_spread"]["spread_bp"] == pytest.approx(15.0)
    assert summary["yield_spread"]["spread_change_bp"] == pytest.approx(35.0)
    assert summary["yield_spread"]["unit"] == "bp"
    assert summary["macro"]["cn_cpi_yoy"]["value"] == pytest.approx(0.40)

    inputs = list(built.snapshot.inputs)
    assert inputs == sorted(inputs)
    for code in inputs:
        dataset, rest = code.split("/", 1)
        batch_id, sha = rest.split("@", 1)
        assert dataset and batch_id and len(sha) == 64
    payload_inputs = [
        f"{e['dataset']}/{e['batch_id']}@{e['manifest_sha256']}"
        for e in built.payload["input_batches"]
    ]
    assert payload_inputs == inputs

    for name in (
        "SNAPSHOT_OBJECT", "SNAPSHOT_SCHEMA_VERSION", "POINTER_NAME", "SNAPSHOT_NAME",
        "STAGING_PREFIX", "STATUS_READY", "STATUS_BLOCKED", "DEFAULT_FX_SERIES",
        "CODE_REPORT_MONTH_INVALID", "CODE_BASE_MONTH_INVALID", "CODE_AS_OF_NAIVE",
        "CODE_GENERATED_AT_NAIVE", "CODE_AS_OF_AFTER_GENERATED", "CODE_REPORT_KIND_INVALID",
        "CODE_RULES_VERSION_INVALID", "CODE_REPORT_VERSION_INVALID", "CODE_SPEC_INVALID",
        "CODE_INPUT_BATCH_CONFLICT", "CODE_SNAPSHOT_NON_FINITE", "CODE_SNAPSHOT_BLOCKED",
        "CODE_LAYER_MISMATCH", "CODE_SNAPSHOT_ALREADY_EXISTS",
        "CODE_SNAPSHOT_NOT_COMMITTED", "CODE_SYMLINK_ESCAPE", "CODE_POINTER_MISSING",
        "CODE_POINTER_INVALID", "CODE_SNAPSHOT_FILE_MISSING", "CODE_SNAPSHOT_INVALID",
        "CODE_SNAPSHOT_HASH_MISMATCH", "CODE_MACRO_OBSERVATION_MISSING",
        "CODE_MACRO_OBSERVATION_WITHDRAWN", "CODE_MACRO_OBSERVATION_SUPPRESSED",
        "CODE_MACRO_OBSERVATION_INVALID", "SafeMetricSpec", "DEFAULT_SAFE_SPECS",
        "YieldSpreadSpec", "DEFAULT_YIELD_SPEC", "BuiltSnapshot", "WrittenSnapshot",
        "LoadedSnapshot", "build_report_snapshot", "write_report_snapshot",
        "load_report_snapshot", "verify_report_layer", "canonical_json_bytes",
    ):
        assert name in mod.__all__, name


# --------------------------------------------------------------------------- #
# RS-02
# --------------------------------------------------------------------------- #
def test_build_deterministic_manifest_sha256_across_rebuilds_registry_order_and_generated_at(tmp_path):
    mod = _mod()
    first = world(tmp_path)
    built_a = build(mod, first, generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    built_b = build(mod, first, generated_at=datetime(2026, 11, 1, 23, 30, tzinfo=TZ8))
    assert built_a.snapshot.manifest_sha256 == built_b.snapshot.manifest_sha256
    assert built_a.payload_bytes == built_b.payload_bytes
    assert b"generated_at" not in built_a.payload_bytes

    # 反转加载顺序的独立 store 复现同一哈希
    reversed_stores = {
        "fx_store": fx_fixture(tmp_path / "rev"),
        "safe_store": safe_fixture(tmp_path / "rev"),
        "yield_store": yield_fixture(tmp_path / "rev"),
        "macro_store": None,
    }
    built_c = build(mod, reversed_stores, generated_at=None)
    assert built_c.snapshot.manifest_sha256 == built_a.snapshot.manifest_sha256

    assert built_a.summary["macro"] == {}
    assert mod.canonical_json_bytes({"x": -0.0}) == b'{"x":0.0}'


# --------------------------------------------------------------------------- #
# RS-03
# --------------------------------------------------------------------------- #
def test_fx_domain_blocker_blocks_snapshot_and_clears_summary(tmp_path):
    mod = _mod()
    stores = world(tmp_path, fx=fx_fixture(tmp_path, sep_cfets=False))
    built = build(mod, stores, strict=False)

    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False
    assert built.summary is None
    assert built.payload["sections"]["fx"]["conclusion"] is None
    hit = [b for b in built.blockers if b["section"] == "fx" and b["key"] == CFETS]
    assert hit and hit[0]["code"] == "BASE_OBSERVATION_MISSING"

    with pytest.raises(ViewError) as exc:
        build(mod, stores, strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"


# --------------------------------------------------------------------------- #
# RS-04
# --------------------------------------------------------------------------- #
def test_safe_domain_blocker_blocks_snapshot_and_clears_summary(tmp_path):
    mod = _mod()

    withdrawn = world(tmp_path / "w", safe=safe_fixture(
        tmp_path / "w", conversion_status="withdrawn"))
    res_w = build(mod, withdrawn, strict=False)
    assert res_w.snapshot_status == "blocked" and res_w.summary is None
    codes_w = {(b["section"], b["key"], b["code"]) for b in res_w.blockers}
    assert ("safe", "fx_conversion_all_cny", "SAFE_OBSERVATION_WITHDRAWN") in codes_w

    base_missing = world(tmp_path / "b", safe=safe_fixture(
        tmp_path / "b", conversion_sep=False))
    res_b = build(mod, base_missing, strict=False)
    assert res_b.snapshot_status == "blocked" and res_b.summary is None
    codes_b = {(b["key"], b["code"]) for b in res_b.blockers}
    assert ("fx_conversion_all_cny", "SAFE_BASE_OBSERVATION_MISSING") in codes_b

    # 同刻不同载荷 → SAFE_AVAILABLE_AT_AMBIGUOUS 被采集阶段拦下
    amb = tmp_path / "a"
    safe = SafeStore()
    conv_sep = publish_safe(amb / "csep", rid="amb-sep",
                            at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
                            object_name=CONVERSION,
                            rows=[(SEP, "total", Scope.ALL, "CNY", 1500000.0, 1600000.0,
                                   ObservationStatus.REPORTED)])
    conv_a = publish_safe(amb / "cocta", rid="amb-oct-a",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                          object_name=CONVERSION,
                          rows=[(OCT, "total", Scope.ALL, "CNY", 1816200.0, 1446500.0,
                                 ObservationStatus.REPORTED)])
    conv_b = publish_safe(amb / "coctb", rid="amb-oct-b",
                          at=datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc),
                          object_name=CONVERSION,
                          rows=[(OCT, "total", Scope.ALL, "CNY", 1900000.0, 1446500.0,
                                 ObservationStatus.REPORTED)])
    cb_sep = publish_safe(amb / "cbsep", rid="amb-cb-sep",
                          at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), object_name=CROSSBORDER,
                          rows=[(SEP, "total", Scope.CUSTOMER, "CNY", 4616000.0, 4300000.0,
                                 ObservationStatus.REPORTED)])
    cb_oct = publish_safe(amb / "cboct", rid="amb-cb-oct",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), object_name=CROSSBORDER,
                          rows=[(OCT, "total", Scope.CUSTOMER, "CNY", 5133000.0, 4616000.0,
                                 ObservationStatus.REPORTED)])
    safe.load([conv_sep, conv_a, conv_b, cb_sep, cb_oct])
    res_a = build(mod, world(amb, safe=safe), strict=False)
    assert res_a.snapshot_status == "blocked" and res_a.summary is None
    codes_a = {(b["key"], b["code"]) for b in res_a.blockers}
    assert ("fx_conversion_all_cny", "SAFE_AVAILABLE_AT_AMBIGUOUS") in codes_a

    with pytest.raises(ViewError) as exc:
        build(mod, withdrawn, strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"


# --------------------------------------------------------------------------- #
# RS-05
# --------------------------------------------------------------------------- #
def test_yield_spread_and_macro_blockers_block_snapshot_and_clear_summary(tmp_path):
    mod = _mod()

    no_us = world(tmp_path / "y", yld=yield_fixture(tmp_path / "y", us_oct=False),
                  macro=macro_fixture(tmp_path / "y"))
    res_y = build(mod, no_us, macro_series=("cn_cpi_yoy",), strict=False)
    assert res_y.snapshot_status == "blocked" and res_y.summary is None
    codes_y = {(b["section"], b["key"], b["code"]) for b in res_y.blockers}
    assert ("yield_spread", "cn_us_10y", "OBSERVATION_MISSING") in codes_y

    # 日历断档
    gap_dir = tmp_path / "g"
    gap_yield = YieldSpreadStore()
    gap_yield.load([publish_calendar(gap_dir / "gcal", [
        (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (US10Y_CALENDAR_VERSION, US10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 15), True,
         date(2026, 10, 1), date(2026, 10, 15)),
        (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 31), True,
         date(2026, 10, 17), date(2026, 10, 31)),
        (US10Y_CALENDAR_VERSION, US10Y, date(2026, 10, 30), True,
         date(2026, 10, 1), date(2026, 10, 31)),
    ], batch_id="gap-cal")])
    res_g = build(mod, world(gap_dir, yld=gap_yield), strict=False)
    codes_g = {(b["section"], b["code"]) for b in res_g.blockers}
    assert ("yield_spread", "CALENDAR_UNCOVERED") in codes_g

    # 宏观四类阻断
    cases = {
        "withdrawn": ([("cn_cpi_yoy", OCT, date(2026, 10, 31), None, None,
                        ObservationStatus.WITHDRAWN)], "MACRO_OBSERVATION_WITHDRAWN"),
        "suppressed": ([("cn_cpi_yoy", OCT, date(2026, 10, 31), None, None,
                         ObservationStatus.SUPPRESSED)], "MACRO_OBSERVATION_SUPPRESSED"),
        "missing": ([("cn_pmi", OCT, date(2026, 10, 31), 49.2, None,
                      ObservationStatus.REPORTED)], "MACRO_OBSERVATION_MISSING"),
    }
    for tag, (rows, code) in cases.items():
        d = tmp_path / f"m-{tag}"
        stores = world(d, macro=macro_fixture(d, rows=rows))
        res_m = build(mod, stores, macro_series=("cn_cpi_yoy",), strict=False)
        assert res_m.snapshot_status == "blocked" and res_m.summary is None
        assert ("macro", "cn_cpi_yoy", code) in {
            (b["section"], b["key"], b["code"]) for b in res_m.blockers
        }

    amb_dir = tmp_path / "m-amb"
    amb_extra = [
        publish_macro(amb_dir / "big", rid="big-a",
                      at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                      rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None,
                             ObservationStatus.REPORTED)]),
        publish_macro(amb_dir / "big2", rid="big-b",
                      at=datetime(2026, 10, 31, 10, 0, tzinfo=timezone.utc),
                      rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.55, None,
                             ObservationStatus.REPORTED)]),
    ]
    amb_macro = ViewStore()
    amb_macro.load(amb_extra)
    res_amb = build(mod, world(amb_dir, macro=amb_macro),
                    macro_series=("cn_cpi_yoy",), strict=False)
    assert res_amb.snapshot_status == "blocked" and res_amb.summary is None
    assert any(b["key"] == "cn_cpi_yoy" and b["code"] == "AVAILABLE_AT_AMBIGUOUS"
               for b in res_amb.blockers)

    with pytest.raises(ViewError) as exc:
        build(mod, no_us, macro_series=("cn_cpi_yoy",), strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"


# --------------------------------------------------------------------------- #
# RS-06
# --------------------------------------------------------------------------- #
def test_parameter_fast_fail_validation_unaffected_by_strict(tmp_path):
    mod = _mod()
    stores = world(tmp_path)

    def expect(code, **kwargs):
        with pytest.raises(ViewError) as exc:
            build(mod, stores, strict=False, **kwargs)
        assert exc.value.code == code, (code, exc.value.code)

    expect("REPORT_MONTH_INVALID", report_month=datetime(2026, 10, 15, tzinfo=TZ8))
    expect("BASE_MONTH_INVALID", base_month=date(2026, 10, 15))
    expect("BASE_MONTH_INVALID", base_month=NOV)
    expect("AS_OF_NAIVE", as_of=datetime(2026, 10, 31, 23, 59, 59))
    expect("GENERATED_AT_NAIVE", generated_at=datetime(2026, 11, 1, 9, 0))
    expect("AS_OF_AFTER_GENERATED",
           as_of=datetime(2026, 11, 5, 9, 0, tzinfo=TZ8),
           generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    for bad_kind in ("", "   ", "../x", ".staging-a"):
        expect("REPORT_KIND_INVALID", report_kind=bad_kind)
    expect("RULES_VERSION_INVALID", rules_version="")
    for bad_version in (0, -1, True, False, "1"):
        expect("REPORT_VERSION_INVALID", report_version=bad_version)
    expect("SPEC_INVALID", fx_series=[])
    expect("SPEC_INVALID", fx_series=["fx.unknown"])
    expect("SPEC_INVALID", safe_specs=[])
    expect("SPEC_INVALID", macro_series=("cn_cpi_yoy",), macro_store=None)


# --------------------------------------------------------------------------- #
# RS-07
# --------------------------------------------------------------------------- #
def test_atomic_write_layout_immutability_and_staging_cleanup_on_failure(tmp_path):
    mod = _mod()
    stores = world(tmp_path)
    out = tmp_path / "reports"
    built = build(mod, stores)

    written = mod.write_report_snapshot(built, out)
    assert written.snapshot_dir == out / "report.snapshot" / "rmb_fx_monthly" / "2026-10" / "v1"
    assert written.pointer_path.is_file() and written.snapshot_path.is_file()
    assert not list(written.snapshot_dir.parent.glob(".staging-*"))

    before = written.snapshot_path.read_bytes()
    with pytest.raises(ViewError) as exc:
        mod.write_report_snapshot(built, out)
    assert exc.value.code == "SNAPSHOT_ALREADY_EXISTS"
    assert written.snapshot_path.read_bytes() == before

    built_v2 = build(mod, stores, report_version=2)
    written_v2 = mod.write_report_snapshot(built_v2, out)
    assert written_v2.snapshot_dir.name == "v2"

    built_v3 = build(mod, stores, report_version=3)

    def boom(_staging):
        raise RuntimeError("injected write failure")

    with pytest.raises(RuntimeError):
        mod.write_report_snapshot(built_v3, out, after_write=boom)
    v3_dir = out / "report.snapshot" / "rmb_fx_monthly" / "2026-10" / "v3"
    assert not v3_dir.exists()
    assert not list(v3_dir.parent.glob(".staging-*"))
    assert written.snapshot_path.is_file() and written_v2.snapshot_path.is_file()


# --------------------------------------------------------------------------- #
# RS-08
# --------------------------------------------------------------------------- #
def test_write_blocked_snapshot_default_rejected_and_allow_blocked_audit_path(tmp_path):
    mod = _mod()
    stores = world(tmp_path, fx=fx_fixture(tmp_path, sep_cfets=False))
    blocked = build(mod, stores)
    assert blocked.snapshot_status == "blocked"
    out = tmp_path / "reports"

    with pytest.raises(ViewError) as exc:
        mod.write_report_snapshot(blocked, out)
    assert exc.value.code == "SNAPSHOT_BLOCKED"
    assert not (out / "report.snapshot").exists()

    written = mod.write_report_snapshot(blocked, out, allow_blocked=True)
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.snapshot_status == "blocked"
    assert loaded.ready_for_render is False
    assert loaded.summary is None
    assert loaded.blockers
    assert loaded.payload["summary"] is None


# --------------------------------------------------------------------------- #
# RS-09
# --------------------------------------------------------------------------- #
def test_load_report_snapshot_offline_replay_and_pointer_equality(tmp_path):
    mod = _mod()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    built = build(mod, stores, macro_series=("cn_cpi_yoy",))
    written = mod.write_report_snapshot(built, tmp_path / "reports")
    shutil.rmtree(tmp_path / "fx")
    shutil.rmtree(tmp_path / "safe")
    shutil.rmtree(tmp_path / "yld")
    shutil.rmtree(tmp_path / "macro")

    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.snapshot == built.snapshot
    assert loaded.payload == built.payload
    assert loaded.summary == built.summary
    assert loaded.ready_for_render is True
    assert loaded.blockers == ()
    assert loaded.snapshot.layer is Layer.REPORT
    assert loaded.snapshot.inputs == built.snapshot.inputs


# --------------------------------------------------------------------------- #
# RS-10
# --------------------------------------------------------------------------- #
def test_load_rejects_staging_dir_and_symlink_escape(tmp_path):
    mod = _mod()
    stores = world(tmp_path)
    written = mod.write_report_snapshot(build(mod, stores), tmp_path / "reports")
    parent = written.snapshot_dir.parent

    staging = parent / ".staging-abc123"
    shutil.copytree(written.snapshot_dir, staging)
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(staging)
    assert exc.value.code == "SNAPSHOT_NOT_COMMITTED"

    link_dir = parent / "v99_link"
    link_dir.symlink_to(written.snapshot_dir, target_is_directory=True)
    with pytest.raises(ViewError) as exc2:
        mod.load_report_snapshot(link_dir)
    assert exc2.value.code == "SYMLINK_ESCAPE"

    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    snap_link = parent / "v98"
    shutil.copytree(written.snapshot_dir, snap_link)
    (snap_link / "snapshot.json").unlink()
    (snap_link / "snapshot.json").symlink_to(outside)
    with pytest.raises(ViewError) as exc3:
        mod.load_report_snapshot(snap_link)
    assert exc3.value.code == "SYMLINK_ESCAPE"

    ptr_link = parent / "v97"
    shutil.copytree(written.snapshot_dir, ptr_link)
    (ptr_link / "pointer.json").unlink()
    (ptr_link / "pointer.json").symlink_to(outside)
    with pytest.raises(ViewError) as exc4:
        mod.load_report_snapshot(ptr_link)
    assert exc4.value.code == "SYMLINK_ESCAPE"

    traversal = parent / "v96"
    shutil.copytree(written.snapshot_dir, traversal)
    pointer = json.loads((traversal / "pointer.json").read_text(encoding="utf-8"))
    pointer["manifest_uri"] = "../outside.json"
    (traversal / "pointer.json").write_text(
        json.dumps(pointer, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8")
    with pytest.raises(ViewError) as exc5:
        mod.load_report_snapshot(traversal)
    assert exc5.value.code == "SYMLINK_ESCAPE"


# --------------------------------------------------------------------------- #
# RS-11
# --------------------------------------------------------------------------- #
def test_load_rejects_tampered_snapshot_json_hash_mismatch(tmp_path):
    mod = _mod()
    stores = world(tmp_path)
    written = mod.write_report_snapshot(build(mod, stores), tmp_path / "reports")
    parent = written.snapshot_dir.parent

    tampered = parent / "v10"
    shutil.copytree(written.snapshot_dir, tampered)
    raw = bytearray((tampered / "snapshot.json").read_bytes())
    raw[-1:] = b" " if raw[-1:] != b" " else b"\n"
    (tampered / "snapshot.json").write_bytes(bytes(raw))
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(tampered)
    assert exc.value.code == "SNAPSHOT_HASH_MISMATCH"

    no_snapshot = parent / "v11"
    shutil.copytree(written.snapshot_dir, no_snapshot)
    (no_snapshot / "snapshot.json").unlink()
    with pytest.raises(ViewError) as exc2:
        mod.load_report_snapshot(no_snapshot)
    assert exc2.value.code == "SNAPSHOT_FILE_MISSING"

    no_pointer = parent / "v12"
    shutil.copytree(written.snapshot_dir, no_pointer)
    (no_pointer / "pointer.json").unlink()
    with pytest.raises(ViewError) as exc3:
        mod.load_report_snapshot(no_pointer)
    assert exc3.value.code == "POINTER_MISSING"


# --------------------------------------------------------------------------- #
# RS-12
# --------------------------------------------------------------------------- #
def test_load_rejects_invalid_pointer_as_of_order_and_layer_mismatch(tmp_path):
    mod = _mod()
    stores = world(tmp_path)
    written = mod.write_report_snapshot(build(mod, stores), tmp_path / "reports")
    parent = written.snapshot_dir.parent

    def clone(name):
        path = parent / name
        shutil.copytree(written.snapshot_dir, path)
        return path

    def rewrite(path, mutate):
        pointer = json.loads((path / "pointer.json").read_text(encoding="utf-8"))
        mutate(pointer)
        (path / "pointer.json").write_text(
            json.dumps(pointer, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            encoding="utf-8")

    broken = clone("p1")
    (broken / "pointer.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(broken)
    assert exc.value.code == "POINTER_INVALID"

    missing_key = clone("p2")
    rewrite(missing_key, lambda p: p.pop("rules_version"))
    with pytest.raises(ViewError) as exc2:
        mod.load_report_snapshot(missing_key)
    assert exc2.value.code == "POINTER_INVALID"

    bool_version = clone("p3")
    rewrite(bool_version, lambda p: p.__setitem__("report_version", True))
    with pytest.raises(ViewError) as exc3:
        mod.load_report_snapshot(bool_version)
    assert exc3.value.code == "POINTER_INVALID"

    bad_sha = clone("p4")
    rewrite(bad_sha, lambda p: p.__setitem__("manifest_sha256", "deadbeef"))
    with pytest.raises(ViewError) as exc4:
        mod.load_report_snapshot(bad_sha)
    assert exc4.value.code == "POINTER_INVALID"

    naive = clone("p5")
    rewrite(naive, lambda p: p.__setitem__("as_of", "2026-10-31T23:59:59.999999"))
    with pytest.raises(ViewError) as exc5:
        mod.load_report_snapshot(naive)
    assert exc5.value.code == "POINTER_INVALID"

    after = clone("p6")
    rewrite(after, lambda p: p.__setitem__("as_of", "2026-12-31T00:00:00+08:00"))
    with pytest.raises(ViewError) as exc6:
        mod.load_report_snapshot(after)
    assert exc6.value.code == "AS_OF_AFTER_GENERATED"

    canonical = clone("p7")
    rewrite(canonical, lambda p: p.__setitem__("layer", "canonical"))
    with pytest.raises(ViewError) as exc7:
        mod.load_report_snapshot(canonical)
    assert exc7.value.code == "LAYER_MISMATCH"

    fx_obj = FxPriceMonthEnd(
        series_id=USDCNY, report_month=OCT, release_id="r-1",
        instrument_kind=InstrumentKind.BILATERAL_RATE, observed_date=date(2026, 10, 30),
        value=7.12, status=ObservationStatus.REPORTED, source_locator="sheet!x",
        quote_direction=QuoteDirection.CNY_PER_USD, time_basis=CNY_BASIS,
    )
    with pytest.raises(ViewError) as exc8:
        mod.verify_report_layer(fx_obj)
    assert exc8.value.code == "LAYER_MISMATCH"

    version_drift = clone("p9")
    rewrite(version_drift, lambda p: p.__setitem__("report_version", 9))
    with pytest.raises(ViewError) as exc9:
        mod.load_report_snapshot(version_drift)
    assert exc9.value.code == "SNAPSHOT_INVALID"


# --------------------------------------------------------------------------- #
# Task D1 · report.snapshot 摘要透出与阻断/确定性
# --------------------------------------------------------------------------- #
def _d1_fx_store(tmp_path, *, cny=(6.70, 6.65), cnh=(7.00, 7.07), cfets=(96.20, 97.35),
                 cfets_official=0.55, tag="d1"):
    out = tmp_path / f"fx-{tag}"
    cal = publish_calendar(out / "cal", [
        (CNY_CAL, USDCNY, date(2026, 9, 30), True, COV_START, COV_END),
        (CNY_CAL, USDCNY, date(2026, 10, 30), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 9, 29), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 10, 29), True, COV_START, COV_END),
        (CNH_CAL, USDCNH, date(2026, 10, 30), False, COV_START, COV_END),
        (CFETS_CAL, CFETS, date(2026, 9, 30), True, COV_START, COV_END),
        (CFETS_CAL, CFETS, date(2026, 10, 30), True, COV_START, COV_END),
    ], batch_id=f"d1-cal-{tag}")
    batches = [
        publish_fx(out / "cny", rid=f"d1-cny-{tag}", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                   rows=[
                       (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), cny[0],
                        "reported", QuoteDirection.CNY_PER_USD, CNY_BASIS, None),
                       (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), cny[1],
                        "reported", QuoteDirection.CNY_PER_USD, CNY_BASIS, None)]),
        publish_fx(out / "cnh", rid=f"d1-cnh-{tag}", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                   rows=[
                       (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), cnh[0],
                        "reported", QuoteDirection.CNY_PER_USD, CNH_BASIS, None),
                       (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), cnh[1],
                        "reported", QuoteDirection.CNY_PER_USD, CNH_BASIS, None)]),
        publish_fx(out / "cfets", rid=f"d1-cf-{tag}", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                   rows=[
                       (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), cfets[0],
                        "reported", None, None, None),
                       (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), cfets[1],
                        "reported", None, None, cfets_official)]),
    ]
    store = FxStore()
    store.load([cal, *batches])
    return store


def test_d1_snapshot_summary_fx_exposes_appreciation_and_cfets_reconciliation(tmp_path):
    mod = _mod()
    stores = world(tmp_path, fx=_d1_fx_store(tmp_path))
    built = build(mod, stores)
    assert built.snapshot_status == "ready", built.blockers
    summary = built.summary["fx"]

    assert summary[USDCNY]["rmb_appreciation_pct"] == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)
    assert summary[USDCNY]["rmb_appreciation_formula"] == "base / current - 1"
    assert summary[USDCNY]["mom_reconciliation_diff_pp"] is None
    assert summary[USDCNY]["self_mom_pct"] == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)

    assert summary[USDCNH]["rmb_appreciation_pct"] == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)
    assert summary[USDCNH]["rmb_appreciation_formula"] == "base / current - 1"

    assert summary[CFETS]["official_mom_pct"] == pytest.approx(0.55)
    assert summary[CFETS]["rmb_appreciation_pct"] is None
    assert summary[CFETS]["rmb_appreciation_formula"] is None
    assert summary[CFETS]["mom_reconciliation_diff_pp"] == pytest.approx(
        (97.35 - 96.20) / 96.20 * 100.0 - 0.55)

    payload_conv = built.payload["sections"]["fx"]["conclusion"]
    for sid in (USDCNY, USDCNH, CFETS):
        for key in ("rmb_appreciation_pct", "rmb_appreciation_formula",
                    "mom_reconciliation_diff_pp"):
            assert summary[sid][key] == payload_conv[sid][key], (sid, key)


def test_d1_snapshot_current_value_zero_blocks_snapshot_fail_closed(tmp_path):
    mod = _mod()
    stores = world(tmp_path, fx=_d1_fx_store(tmp_path, cny=(7.05, 0.0), tag="zero"))
    built = build(mod, stores, strict=False)
    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False
    assert built.summary is None
    assert built.payload["sections"]["fx"]["conclusion"] is None
    assert ("fx", USDCNY, "CURRENT_VALUE_ZERO") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers
    }
    item = built.payload["sections"]["fx"]["items"][USDCNY]
    assert item["rmb_appreciation_pct"] is None
    assert item["rmb_appreciation_formula"] is None
    assert item["mom_reconciliation_diff_pp"] is None

    with pytest.raises(ViewError) as exc:
        build(mod, stores, strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"


def test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields(tmp_path):
    mod = _mod()
    first = world(tmp_path, fx=_d1_fx_store(tmp_path, tag="det"))
    built_a = build(mod, first, generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    built_b = build(mod, first, generated_at=datetime(2026, 11, 1, 23, 0, tzinfo=TZ8))
    rebuilt = world(tmp_path / "again", fx=_d1_fx_store(tmp_path / "again", tag="det"))
    built_c = build(mod, rebuilt, generated_at=None)

    assert built_a.snapshot.manifest_sha256 == built_b.snapshot.manifest_sha256
    assert built_a.payload_bytes == built_c.payload_bytes
    assert built_a.snapshot.manifest_sha256 == built_c.snapshot.manifest_sha256
    for token in (b"rmb_appreciation_pct", b"rmb_appreciation_formula",
                  b"mom_reconciliation_diff_pp"):
        assert token in built_a.payload_bytes, token
    assert b"generated_at" not in built_a.payload_bytes
    assert b"-0.0" not in built_a.payload_bytes

    written = mod.write_report_snapshot(built_a, tmp_path / "reports")
    shutil.rmtree(tmp_path / "fx-det")
    shutil.rmtree(tmp_path / "safe")
    shutil.rmtree(tmp_path / "yld")
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.summary == built_a.summary
    assert loaded.payload == built_a.payload
    assert loaded.summary["fx"][USDCNY]["rmb_appreciation_pct"] == pytest.approx(
        (6.70 / 6.65 - 1.0) * 100.0)
    assert loaded.summary["fx"][CFETS]["mom_reconciliation_diff_pp"] == pytest.approx(
        (97.35 - 96.20) / 96.20 * 100.0 - 0.55)
