"""report.snapshot：四域总装、确定性冻结、原子落盘与离线回放。"""

import hashlib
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
    cust_sep = publish_safe(
        out / "conv-cust-sep", rid="conv-cust-sep",
        at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
        rows=[(SEP, "total", Scope.CUSTOMER, "CNY", 1200000.0, 1250000.0,
               ObservationStatus.REPORTED)])
    cust_oct = publish_safe(
        out / "conv-cust-oct", rid="conv-cust-oct",
        at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
        rows=[(OCT, "total", Scope.CUSTOMER, "CNY", 1450000.0, 1150000.0,
               ObservationStatus.REPORTED)])
    store = SafeStore()
    store.load([*sep, oct_conv, cb_sep, cb_oct, cust_sep, cust_oct])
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
        report_month=OCT, report_kind="official", report_version=1,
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
    cust_sep = publish_safe(amb / "csep-cust", rid="amb-cust-sep",
                            at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
                            rows=[(SEP, "total", Scope.CUSTOMER, "CNY", 1200000.0, 1250000.0,
                                   ObservationStatus.REPORTED)])
    cust_oct = publish_safe(amb / "coct-cust", rid="amb-cust-oct",
                            at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
                            rows=[(OCT, "total", Scope.CUSTOMER, "CNY", 1450000.0, 1150000.0,
                                   ObservationStatus.REPORTED)])
    safe.load([conv_sep, conv_a, conv_b, cb_sep, cb_oct, cust_sep, cust_oct])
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
    """D2：optional 域缺数/断档/未公布/撤回/屏蔽 → ready + advisories；版本冲突与损坏仍 blocked。"""
    mod = _mod()

    no_us = world(tmp_path / "y", yld=yield_fixture(tmp_path / "y", us_oct=False),
                  macro=macro_fixture(tmp_path / "y"))
    res_y = build(mod, no_us, macro_series=("cn_cpi_yoy",), strict=False)
    assert res_y.snapshot_status == "ready" and res_y.blockers == ()
    assert any(a["section"] == "yield_spread" and a["code"] == "OBSERVATION_MISSING"
               for a in res_y.advisories)
    assert res_y.summary["yield_spread"]["spread_bp"] is None
    assert res_y.payload["sections"]["yield_spread"]["status"] == "advisory"

    # 日历断档 → advisory，不阻断 official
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
    assert res_g.snapshot_status == "ready" and res_g.blockers == ()
    assert any(a["section"] == "yield_spread" and a["code"] == "CALENDAR_UNCOVERED"
               for a in res_g.advisories)
    assert res_g.summary["yield_spread"]["spread_pct"] is None

    # 宏观 withdrawn / suppressed / missing → advisory，不阻断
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
        assert res_m.snapshot_status == "ready", tag
        assert res_m.blockers == (), tag
        assert ("macro", "cn_cpi_yoy", code) in {
            (a["section"], a["key"], a["code"]) for a in res_m.advisories
        }, tag
        assert res_m.summary["macro"]["cn_cpi_yoy"]["value"] is None, tag
        assert res_m.payload["sections"]["macro"]["status"] == "advisory", tag

    # 未解决版本冲突 → 仍 Fail-Closed 阻断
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
    amb_world = world(amb_dir, macro=amb_macro)
    res_amb = build(mod, amb_world, macro_series=("cn_cpi_yoy",), strict=False)
    assert res_amb.snapshot_status == "blocked" and res_amb.summary is None
    assert any(b["key"] == "cn_cpi_yoy" and b["code"] == "AVAILABLE_AT_AMBIGUOUS"
               for b in res_amb.blockers)
    assert all(a["code"] != "AVAILABLE_AT_AMBIGUOUS" for a in res_amb.advisories)

    with pytest.raises(ViewError) as exc:
        build(mod, amb_world, macro_series=("cn_cpi_yoy",), strict=True)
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
    assert written.snapshot_dir == out / "report.snapshot" / "official" / "2026-10" / "v1"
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
    v3_dir = out / "report.snapshot" / "official" / "2026-10" / "v3"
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

    flat_world = world(
        tmp_path / "flat",
        fx=_d1_fx_store(tmp_path / "flat", cny=(7.00, 7.00), cnh=(7.00, 7.00),
                        tag="flat"),
    )
    flat_built = build(mod, flat_world, generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert flat_built.snapshot_status == "ready"
    assert b"-0.0" not in flat_built.payload_bytes
    assert flat_built.summary["fx"][USDCNY]["rmb_appreciation_pct"] == 0.0
    assert math.copysign(1.0, flat_built.summary["fx"][USDCNY]["rmb_appreciation_pct"]) == 1.0
    assert flat_built.summary["fx"][USDCNY]["self_mom_pct"] == 0.0
    flat_written = mod.write_report_snapshot(flat_built, tmp_path / "flat-reports")
    assert b"-0.0" not in flat_written.snapshot_path.read_bytes()
    flat_loaded = mod.load_report_snapshot(flat_written.snapshot_dir)
    assert flat_loaded.summary["fx"][USDCNY]["rmb_appreciation_pct"] == 0.0


# --------------------------------------------------------------------------- #
# Task D2 · 分级发布门禁（flash / official / correction_notice）
# --------------------------------------------------------------------------- #
def _manifest_dirs(root):
    return sorted(p for p in Path(root).rglob("*") if (p / "manifest.json").is_file())


def _inputs_datasets(built):
    return {entry["dataset"] for entry in built.payload["input_batches"]}


def test_d2_report_kind_whitelist_and_fixed_v1_gate_table(tmp_path):
    mod = _mod()
    assert mod.ALLOWED_REPORT_KINDS == ("flash", "official", "correction_notice")
    assert tuple(mod.RELEASE_GATE_TABLE_V1) == ("flash", "official", "correction_notice")
    assert mod.RELEASE_GATE_TABLE_V1["flash"].required_domains == ("fx",)
    assert mod.RELEASE_GATE_TABLE_V1["official"].required_domains == ("fx", "safe")
    assert mod.RELEASE_GATE_TABLE_V1["official"].optional_domains == ("yield_spread", "macro")
    assert mod.RELEASE_GATE_TABLE_V1["official"].require_customer_conversion is True
    with pytest.raises(TypeError):
        mod.RELEASE_GATE_TABLE_V1["draft"] = mod.RELEASE_GATE_TABLE_V1["flash"]

    fx = fx_fixture(tmp_path / "f")
    for bad in ("rmb_fx_monthly", "draft", "", "   ", "../x", ".staging-a"):
        with pytest.raises(ViewError) as exc:
            mod.build_report_snapshot(
                report_month=OCT, report_kind=bad, report_version=1,
                rules_version="rules-v1", fx_store=fx,
                generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
        assert exc.value.code == "REPORT_KIND_INVALID", bad

    with pytest.raises(ViewError) as exc:
        mod.build_report_snapshot(
            report_month=OCT, report_kind="correction_notice", report_version=1,
            rules_version="rules-v1", fx_store=fx,
            generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert exc.value.code == "REPORT_KIND_INVALID"

    official = build(mod, world(tmp_path / "o"))
    written = mod.write_report_snapshot(official, tmp_path / "out")
    tampered = json.loads(written.pointer_path.read_text(encoding="utf-8"))
    tampered["report_kind"] = "rmb_fx_monthly"
    written.pointer_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(written.snapshot_dir)
    assert exc.value.code == "POINTER_INVALID"

    with pytest.raises(ViewError) as exc:
        mod.get_release_gate("draft")
    assert exc.value.code == "REPORT_KIND_INVALID"


def test_d2_flash_ready_without_safe_yield_macro_and_offline_replay(tmp_path):
    mod = _mod()
    fx = fx_fixture(tmp_path / "f")
    built = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=fx,
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready"
    assert built.ready_for_render is True
    assert built.blockers == () and built.advisories == ()
    assert built.summary["safe"] is None
    assert built.summary["yield_spread"] is None
    assert built.summary["macro"] is None
    assert built.payload["sections"]["safe"]["status"] == "skipped"
    assert built.payload["sections"]["yield_spread"]["status"] == "skipped"
    assert built.payload["sections"]["macro"]["status"] == "skipped"
    assert "safe" not in _inputs_datasets(built)

    written = mod.write_report_snapshot(built, tmp_path / "out")
    assert written.snapshot_dir == (
        tmp_path / "out" / "report.snapshot" / "flash" / "2026-10" / "v1")
    official = build(mod, world(tmp_path / "o"))
    official_written = mod.write_report_snapshot(official, tmp_path / "out")
    assert official_written.snapshot_dir == (
        tmp_path / "out" / "report.snapshot" / "official" / "2026-10" / "v1")

    shutil.rmtree(tmp_path / "f" / "fx")
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.payload == built.payload
    assert loaded.summary == built.summary
    assert loaded.snapshot_status == "ready"
    assert loaded.advisories == ()


def test_d2_flash_blocks_on_fx_failure_and_ignores_broken_optional_stores(tmp_path):
    mod = _mod()
    bad_fx = fx_fixture(tmp_path / "a", sep_cfets=False)
    built = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=bad_fx,
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False and built.summary is None
    assert ("fx", CFETS, "BASE_OBSERVATION_MISSING") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers}
    with pytest.raises(ViewError) as exc:
        mod.build_report_snapshot(
            report_month=OCT, report_kind="flash", report_version=1,
            rules_version="rules-v1", fx_store=bad_fx, strict=True,
            generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert exc.value.code == "SNAPSHOT_BLOCKED"

    ok = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=fx_fixture(tmp_path / "b"),
        safe_store=safe_fixture(tmp_path / "b", conversion_status="withdrawn"),
        yield_store=yield_fixture(tmp_path / "b", us_oct=False),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert ok.snapshot_status == "ready"
    assert ok.blockers == () and ok.advisories == ()
    datasets = _inputs_datasets(ok)
    assert datasets == {"fx.price_month_end", "ref.trading_calendar"}, datasets


def test_d2_default_safe_specs_three_tuple_and_official_rejects_missing_customer_conversion(
        tmp_path):
    mod = _mod()
    specs = mod.DEFAULT_SAFE_SPECS
    assert len(specs) == 3
    assert [s.key for s in specs] == [
        "fx_conversion_customer_cny", "fx_conversion_all_cny", "crossborder_customer_cny"]
    cust = specs[0]
    assert (cust.object_name, cust.item, cust.scope, cust.currency) == (
        CONVERSION, "total", "customer", "CNY")

    stores = world(tmp_path)
    with pytest.raises(ViewError) as exc:
        build(mod, stores, safe_store=None)
    assert exc.value.code == "SPEC_INVALID"

    two_specs = tuple(s for s in specs if s.key != "fx_conversion_customer_cny")
    for flag in (False, True):
        with pytest.raises(ViewError) as exc:
            build(mod, stores, safe_specs=two_specs, strict=flag)
        assert exc.value.code == "SAFE_CUSTOMER_CONVERSION_REQUIRED", flag


def test_d2_official_blocks_when_safe_store_lacks_customer_conversion_data(tmp_path):
    mod = _mod()
    out = tmp_path / "s6"
    store = SafeStore()
    store.load([
        publish_safe(out / "conv-sep", rid="s6-conv-sep",
                     at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
                     rows=[(SEP, "total", Scope.ALL, "CNY", 1500000.0, 1600000.0,
                            ObservationStatus.REPORTED)]),
        publish_safe(out / "conv-oct", rid="s6-conv-oct",
                     at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), object_name=CONVERSION,
                     rows=[(OCT, "total", Scope.ALL, "CNY", 1816200.0, 1446500.0,
                            ObservationStatus.REPORTED)]),
        publish_safe(out / "cb-sep", rid="s6-cb-sep",
                     at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), object_name=CROSSBORDER,
                     rows=[(SEP, "total", Scope.CUSTOMER, "CNY", 4616000.0, 4300000.0,
                            ObservationStatus.REPORTED)]),
        publish_safe(out / "cb-oct", rid="s6-cb-oct",
                     at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), object_name=CROSSBORDER,
                     rows=[(OCT, "total", Scope.CUSTOMER, "CNY", 5133000.0, 4616000.0,
                            ObservationStatus.REPORTED)]),
    ])
    stores = world(out, safe=store)
    built = build(mod, stores, strict=False)
    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False and built.summary is None
    assert ("safe", "fx_conversion_customer_cny", "SAFE_OBSERVATION_MISSING") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers}
    with pytest.raises(ViewError) as exc:
        build(mod, stores, strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"
    with pytest.raises(ViewError) as exc:
        mod.write_report_snapshot(built, tmp_path / "out")
    assert exc.value.code == "SNAPSHOT_BLOCKED"


def test_d2_official_ready_when_yield_observation_missing_or_calendar_uncovered_or_omitted(
        tmp_path):
    mod = _mod()

    no_us = world(tmp_path / "a", yld=yield_fixture(tmp_path / "a", us_oct=False))
    built_a = build(mod, no_us, strict=True)
    assert built_a.snapshot_status == "ready" and built_a.blockers == ()
    assert built_a.summary["yield_spread"]["spread_bp"] is None
    assert built_a.summary["yield_spread"]["spread_pct"] is None
    assert ("yield_spread", "cn_us_10y", "OBSERVATION_MISSING") in {
        (a["section"], a["key"], a["code"]) for a in built_a.advisories}
    assert built_a.payload["sections"]["yield_spread"]["status"] == "advisory"
    written = mod.write_report_snapshot(built_a, tmp_path / "out")
    assert mod.load_report_snapshot(written.snapshot_dir).payload == built_a.payload

    gap_dir = tmp_path / "b"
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
    built_b = build(mod, world(gap_dir, yld=gap_yield), strict=True)
    assert built_b.snapshot_status == "ready" and built_b.blockers == ()
    assert built_b.summary["yield_spread"]["spread_bp"] is None
    assert ("yield_spread", "cn_us_10y", "CALENDAR_UNCOVERED") in {
        (a["section"], a["key"], a["code"]) for a in built_b.advisories}
    assert built_b.payload["sections"]["yield_spread"]["status"] == "advisory"

    omitted = world(tmp_path / "c", yld=None)
    omitted["yield_store"] = None
    built_c = build(mod, omitted, yield_store=None, strict=True)
    assert built_c.snapshot_status == "ready" and built_c.blockers == ()
    assert built_c.summary["yield_spread"]["spread_bp"] is None
    assert built_c.payload["sections"]["yield_spread"]["status"] == "omitted"
    codes_c = {a["code"] for a in built_c.advisories}
    assert codes_c == {"YIELD_STORE_OMITTED"}
    assert "macro.observation" not in _inputs_datasets(built_c)
    for built in (built_a, built_b, built_c):
        for adv in built.advisories:
            assert not any(marker in adv["detail"]
                           for marker in ("/tmp", "/workspace", "/home/", "/srv/")), \
                adv["detail"]


def test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none(
        tmp_path):
    mod = _mod()
    rows = [
        ("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None, ObservationStatus.REPORTED),
        ("cn_pmi", SEP, date(2026, 9, 30), 49.5, None, ObservationStatus.REPORTED),
        ("cn_m2_yoy", OCT, date(2026, 10, 31), None, None, ObservationStatus.WITHDRAWN),
        ("cn_ppi_yoy", OCT, date(2026, 10, 31), None, None, ObservationStatus.SUPPRESSED),
    ]
    out = tmp_path / "m"
    stores = world(out, macro=macro_fixture(out, rows=rows))
    series = ("cn_cpi_yoy", "cn_pmi", "cn_m2_yoy", "cn_ppi_yoy")
    built = build(mod, stores, macro_series=series, strict=True)
    assert built.snapshot_status == "ready"
    assert built.blockers == ()
    assert built.payload["sections"]["macro"]["status"] == "advisory"
    macro = built.summary["macro"]
    assert macro["cn_cpi_yoy"]["value"] == pytest.approx(0.40)
    for sid in ("cn_pmi", "cn_m2_yoy", "cn_ppi_yoy"):
        assert macro[sid]["value"] is None, sid
    assert macro["cn_cpi_yoy"]["display_status"] == "reported"
    assert macro["cn_cpi_yoy"]["prior_reference"] is None
    assert macro["cn_pmi"]["display_status"] == "pending_release"
    pmi_ref = macro["cn_pmi"]["prior_reference"]
    assert pmi_ref["period_month"] == "2026-09-01"
    assert pmi_ref["value"] == pytest.approx(49.5)
    assert pmi_ref["is_current_month"] is False
    assert pmi_ref["excluded_from_attribution"] is True
    assert pmi_ref["label"] == "非本月值"
    assert macro["cn_m2_yoy"]["display_status"] == "withdrawn"
    assert macro["cn_m2_yoy"]["prior_reference"] is None
    assert macro["cn_ppi_yoy"]["display_status"] == "suppressed"
    assert macro["cn_ppi_yoy"]["prior_reference"] is None
    assert macro["cn_pmi"]["state"] != STATE_VALUE
    codes = [(a["section"], a["key"], a["code"]) for a in built.advisories]
    assert ("macro", "cn_pmi", "MACRO_OBSERVATION_MISSING") in codes
    assert ("macro", "cn_m2_yoy", "MACRO_OBSERVATION_WITHDRAWN") in codes
    assert ("macro", "cn_ppi_yoy", "MACRO_OBSERVATION_SUPPRESSED") in codes
    assert codes == sorted(codes)
    pending = [a["detail"] for a in built.advisories if a["key"] == "cn_pmi"][0]
    assert "pending_release" in pending and "/" not in pending
    assert 49.5 not in [macro[sid]["value"] for sid in series]


def test_d2_official_blocks_on_yield_and_macro_ambiguous_and_advisories_deterministic(
        tmp_path):
    mod = _mod()

    amb = tmp_path / "y"
    amb_store = YieldSpreadStore()
    amb_store.load([
        publish_calendar(amb / "cal", [
            (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 9, 30), True,
             date(2026, 9, 1), date(2026, 9, 30)),
            (US10Y_CALENDAR_VERSION, US10Y, date(2026, 9, 30), True,
             date(2026, 9, 1), date(2026, 9, 30)),
            (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 30), True,
             date(2026, 10, 1), date(2026, 10, 31)),
            (US10Y_CALENDAR_VERSION, US10Y, date(2026, 10, 30), True,
             date(2026, 10, 1), date(2026, 10, 31)),
        ], batch_id="amb-cal"),
        publish_yield_obs(amb / "cn-sep", rid="amb-cn-sep",
                          at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                          rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.10,
                                 date(2026, 9, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(amb / "us-sep", rid="amb-us-sep",
                          at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), series=US10Y,
                          rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.30,
                                 date(2026, 9, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(amb / "cn-oct-a", rid="amb-cn-oct-a",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                          rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.45,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(amb / "cn-oct-b", rid="amb-cn-oct-b",
                          at=datetime(2026, 10, 30, 10, 0, tzinfo=timezone.utc), series=CN10Y,
                          rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.60,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(amb / "us-oct", rid="amb-us-oct",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=US10Y,
                          rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.30,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]),
    ])
    amb_world = world(amb, yld=amb_store)
    built = build(mod, amb_world, strict=False)
    assert built.snapshot_status == "blocked" and built.summary is None
    assert ("yield_spread", "cn_us_10y", "YIELD_SPREAD_AMBIGUOUS") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers}
    assert all(a["code"] != "YIELD_SPREAD_AMBIGUOUS" for a in built.advisories)
    with pytest.raises(ViewError) as exc:
        build(mod, amb_world, strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"

    amb_m = tmp_path / "m"
    extra = [
        publish_macro(amb_m / "a", rid="amb-macro-a",
                      at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                      rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None,
                             ObservationStatus.REPORTED)]),
        publish_macro(amb_m / "b", rid="amb-macro-b",
                      at=datetime(2026, 10, 31, 10, 0, tzinfo=timezone.utc),
                      rows=[("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.55, None,
                             ObservationStatus.REPORTED)]),
    ]
    amb_macro = ViewStore()
    amb_macro.load(extra)
    amb_m_world = world(amb_m, macro=amb_macro)
    built_m = build(mod, amb_m_world, macro_series=("cn_cpi_yoy",), strict=False)
    assert built_m.snapshot_status == "blocked" and built_m.summary is None
    assert ("macro", "cn_cpi_yoy", "AVAILABLE_AT_AMBIGUOUS") in {
        (b["section"], b["key"], b["code"]) for b in built_m.blockers}
    assert all(a["code"] != "AVAILABLE_AT_AMBIGUOUS" for a in built_m.advisories)

    det = tmp_path / "d"
    stores = world(det, yld=yield_fixture(det, us_oct=False),
                   macro=macro_fixture(det, rows=[
                       ("cn_pmi", SEP, date(2026, 9, 30), 49.5, None,
                        ObservationStatus.REPORTED)]))
    first = build(mod, stores, macro_series=("cn_pmi",),
                  generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    second = build(mod, stores, macro_series=("cn_pmi",),
                   generated_at=datetime(2026, 11, 1, 23, 0, tzinfo=TZ8))
    assert first.snapshot_status == "ready" and first.blockers == ()
    assert len(first.advisories) >= 2
    assert first.payload_bytes == second.payload_bytes
    assert first.snapshot.manifest_sha256 == second.snapshot.manifest_sha256
    tuples = [(a["section"], a["key"], a["code"], a["detail"]) for a in first.advisories]
    assert tuples == sorted(tuples)
    written = mod.write_report_snapshot(first, tmp_path / "out")
    pointer = json.loads(written.pointer_path.read_text(encoding="utf-8"))
    assert len(pointer) == 14 and "advisories" not in pointer


def test_d2_correction_notice_build_write_replay_and_original_immutability(tmp_path):
    mod = _mod()
    official = build(mod, world(tmp_path))
    assert official.snapshot_status == "ready"
    target = mod.write_report_snapshot(official, tmp_path / "out")
    original_snapshot = target.snapshot_path.read_bytes()
    original_pointer = target.pointer_path.read_bytes()

    notice = mod.build_correction_notice(
        target_snapshot_dir=target.snapshot_dir,
        target_manifest_sha256=target.manifest_sha256,
        report_version=1, rules_version="rules-v1",
        reason_code="DATA_REVISED",
        reason_detail="  10 月代客结售汇来源口径更正  ",
        affected_sections=["summary", "safe", "safe"],
        as_of=datetime(2026, 11, 2, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 2, 9, 30, tzinfo=TZ8),
    )
    assert notice.snapshot.report_kind == "correction_notice"
    assert notice.snapshot.report_month == OCT
    assert notice.snapshot.inputs == ()
    assert notice.snapshot_status == "ready" and notice.ready_for_render is True
    assert notice.blockers == () and notice.advisories == ()
    assert notice.payload["correction"]["affected_sections"] == ["safe", "summary"]
    assert notice.payload["correction"]["reason_detail"] == "10 月代客结售汇来源口径更正"
    assert notice.payload["summary"] == notice.payload["correction"]
    assert "base_month" not in notice.payload and "sections" not in notice.payload

    written1 = mod.write_report_snapshot(notice, tmp_path / "out")
    assert written1.snapshot_dir == (
        tmp_path / "out" / "report.snapshot" / "correction_notice" / "2026-10" / "v1")
    notice2 = mod.build_correction_notice(
        target_snapshot_dir=target.snapshot_dir,
        target_manifest_sha256=target.manifest_sha256,
        report_version=2, rules_version="rules-v1",
        reason_code="ERRATA", reason_detail="追加说明",
        affected_sections=["macro"],
        as_of=datetime(2026, 11, 3, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 3, 9, 30, tzinfo=TZ8),
    )
    written2 = mod.write_report_snapshot(notice2, tmp_path / "out")
    assert written2.snapshot_dir.name == "v2"

    assert target.snapshot_path.read_bytes() == original_snapshot
    assert target.pointer_path.read_bytes() == original_pointer
    assert mod._sha256(target.snapshot_path.read_bytes()) == target.manifest_sha256

    loaded = mod.load_report_snapshot(written1.snapshot_dir)
    assert loaded.payload == notice.payload
    assert loaded.summary == notice.payload["correction"]
    assert loaded.advisories == ()
    explicit = mod.load_report_snapshot(
        written1.snapshot_dir, target_snapshot_dir=target.snapshot_dir)
    assert explicit.snapshot.manifest_sha256 == loaded.snapshot.manifest_sha256
    with pytest.raises(ViewError) as exc:
        mod.write_report_snapshot(notice, tmp_path / "out")
    assert exc.value.code == "SNAPSHOT_ALREADY_EXISTS"


def test_d2_correction_notice_rejects_invalid_args_and_detects_tampered_original(tmp_path):
    mod = _mod()
    official = build(mod, world(tmp_path))
    target = mod.write_report_snapshot(official, tmp_path / "out")
    good_sha = target.manifest_sha256
    good = dict(
        target_snapshot_dir=target.snapshot_dir,
        target_manifest_sha256=good_sha,
        report_version=1, rules_version="rules-v1",
        reason_code="DATA_REVISED", reason_detail="更正",
        affected_sections=["fx"],
        as_of=datetime(2026, 11, 2, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 2, 9, 30, tzinfo=TZ8),
    )

    bad = dict(good, target_snapshot_dir=tmp_path / "nowhere")
    with pytest.raises(ViewError) as exc:
        mod.build_correction_notice(**bad)
    assert exc.value.code == "POINTER_MISSING"

    bad = dict(good, target_manifest_sha256="f" * 64)
    with pytest.raises(ViewError) as exc:
        mod.build_correction_notice(**bad)
    assert exc.value.code == "CORRECTION_TARGET_MISMATCH"

    blocked = build(mod, world(tmp_path / "blk", fx=fx_fixture(
        tmp_path / "blk", sep_cfets=False)))
    blocked_written = mod.write_report_snapshot(
        blocked, tmp_path / "out-blk", allow_blocked=True)
    bad = dict(good, target_snapshot_dir=blocked_written.snapshot_dir,
               target_manifest_sha256=blocked_written.manifest_sha256)
    with pytest.raises(ViewError) as exc:
        mod.build_correction_notice(**bad)
    assert exc.value.code == "CORRECTION_TARGET_INVALID"

    first_notice = mod.build_correction_notice(**good)
    first_written = mod.write_report_snapshot(first_notice, tmp_path / "out")
    bad = dict(good, target_snapshot_dir=first_written.snapshot_dir,
               target_manifest_sha256=first_written.manifest_sha256)
    with pytest.raises(ViewError) as exc:
        mod.build_correction_notice(**bad)
    assert exc.value.code == "CORRECTION_TARGET_INVALID"

    for field, value in (("reason_code", "WHATEVER"), ("reason_detail", "   "),
                         ("affected_sections", []), ("affected_sections", ["nope"]),
                         ("affected_sections", "fx"),
                         ("report_version", 0), ("rules_version", "")):
        bad = dict(good)
        bad[field] = value
        with pytest.raises(ViewError) as exc:
            mod.build_correction_notice(**bad)
        expected = {"report_version": "REPORT_VERSION_INVALID",
                    "rules_version": "RULES_VERSION_INVALID"}.get(field, "CORRECTION_INVALID")
        assert exc.value.code == expected, (field, value, exc.value.code)

    bad = dict(good, as_of=datetime(2026, 10, 15, 9, 0, tzinfo=TZ8),
               generated_at=datetime(2026, 10, 15, 9, 30, tzinfo=TZ8))
    with pytest.raises(ViewError) as exc:
        mod.build_correction_notice(**bad)
    assert exc.value.code == "CORRECTION_INVALID"

    tampered_snapshot = target.snapshot_path.read_bytes()
    target.snapshot_path.write_bytes(tampered_snapshot[:-1] + b" ")
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(first_written.snapshot_dir)
    assert exc.value.code in ("SNAPSHOT_HASH_MISMATCH", "CORRECTION_TARGET_MISMATCH")


def test_d2_verify_snapshot_inputs_passes_and_rejects_missing_or_tampered_batches(tmp_path):
    mod = _mod()
    root = tmp_path / "w"
    built = build(mod, world(root))
    written = mod.write_report_snapshot(built, tmp_path / "out")
    loaded = mod.load_report_snapshot(written.snapshot_dir)

    dirs = []
    for sub in ("fx", "safe", "yld"):
        dirs.extend(_manifest_dirs(root / sub))
    mapping = {}
    for path in dirs:
        header = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        mapping[(header["dataset"], header["batch_id"])] = path

    assert dirs, "夹具未产出任何批次目录"
    expected = tuple(built.snapshot.inputs)
    for obj in (loaded, built, built.snapshot):
        refs = mod.verify_snapshot_inputs(obj, dirs)
        assert tuple(f"{r.dataset}/{r.batch_id}@{r.manifest_sha256}" for r in refs) == expected
        refs_map = mod.verify_snapshot_inputs(obj, mapping)
        assert refs_map == refs

    fewer = list(dirs)
    fewer.remove(next(p for p in dirs if "oct" in p.name and "fx.price_month_end" in str(p)))
    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs(loaded, fewer)
    assert exc.value.code == "INPUT_BATCH_MISSING"

    tamper = next(p for p in dirs if "oct" in p.name and "fx.price_month_end" in str(p))
    raw = (tamper / "manifest.json").read_bytes()
    (tamper / "manifest.json").write_bytes(raw + b" ")
    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs(loaded, dirs)
    assert exc.value.code == "INPUT_BATCH_HASH_MISMATCH"
    (tamper / "manifest.json").write_bytes(raw)

    data_file = json.loads((tamper / "manifest.json").read_text(encoding="utf-8"))["data_file"]
    (tamper / data_file).write_bytes(b"corrupted")
    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs(loaded, dirs)
    assert exc.value.code == "INPUT_BATCH_INVALID"

    staging = tmp_path / ".staging-fake"
    staging.mkdir()
    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs(loaded, [*dirs, staging])
    assert exc.value.code == "INPUT_BATCH_INVALID"

    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs({"inputs": []}, dirs)
    assert exc.value.code == "SNAPSHOT_INVALID"

    with pytest.raises(ViewError) as exc:
        mod.verify_snapshot_inputs(loaded, dirs[0])
    assert exc.value.code == "INPUT_BATCH_INVALID"


def test_d2_snapshot_top_level_keys_and_all_new_exports(tmp_path):
    mod = _mod()
    flash = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=fx_fixture(tmp_path / "f"),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    official = build(mod, world(tmp_path / "o"))
    target = mod.write_report_snapshot(official, tmp_path / "out")
    notice = mod.build_correction_notice(
        target_snapshot_dir=target.snapshot_dir,
        target_manifest_sha256=target.manifest_sha256,
        report_version=1, rules_version="rules-v1", reason_code="ERRATA",
        reason_detail="勘误", affected_sections=["fx"],
        as_of=datetime(2026, 11, 2, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 2, 9, 30, tzinfo=TZ8))

    common = {
        "schema_version", "object_name", "report_month", "base_month", "report_kind",
        "report_version", "as_of", "cutoff_source", "rules_version", "snapshot_status",
        "ready_for_render", "input_batches", "blockers", "advisories", "sections", "summary",
    }
    assert set(flash.payload) == common
    assert set(official.payload) == common
    assert len(common) == 16
    correction_keys = (common - {"base_month", "sections"}) | {"correction"}
    assert set(notice.payload) == correction_keys
    assert len(correction_keys) == 15

    exports = (
        "KIND_FLASH", "KIND_OFFICIAL", "KIND_CORRECTION_NOTICE", "ALLOWED_REPORT_KINDS",
        "STATUS_ADVISORY", "STATUS_SKIPPED", "STATUS_OMITTED", "ReleaseGatePolicy",
        "RELEASE_GATE_TABLE_V1", "get_release_gate", "classify_domain_issue",
        "CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED", "CODE_YIELD_STORE_OMITTED",
        "CODE_CORRECTION_INVALID", "CODE_CORRECTION_TARGET_INVALID",
        "CODE_CORRECTION_TARGET_MISMATCH", "CODE_INPUT_BATCH_MISSING",
        "CODE_INPUT_BATCH_HASH_MISMATCH", "CODE_INPUT_BATCH_IDENTITY_MISMATCH",
        "CODE_INPUT_BATCH_INVALID", "CORRECTION_REASON_CODES",
        "CORRECTION_AFFECTED_SECTIONS", "build_correction_notice", "verify_snapshot_inputs",
    )
    assert len(exports) == 24
    for name in exports:
        assert name in mod.__all__, name
        assert hasattr(mod, name), name


def test_d2_official_yield_withdrawn_suppressed_base_missing_advisory_and_invalid_blocks(
        tmp_path):
    mod = _mod()

    base_missing_dir = tmp_path / "bm"
    bm = YieldSpreadStore()
    bm.load([
        publish_calendar(base_missing_dir / "cal", [
            (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 9, 30), True,
             date(2026, 9, 1), date(2026, 9, 30)),
            (US10Y_CALENDAR_VERSION, US10Y, date(2026, 9, 30), True,
             date(2026, 9, 1), date(2026, 9, 30)),
            (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 30), True,
             date(2026, 10, 1), date(2026, 10, 31)),
            (US10Y_CALENDAR_VERSION, US10Y, date(2026, 10, 30), True,
             date(2026, 10, 1), date(2026, 10, 31)),
        ], batch_id="bm-cal"),
        publish_yield_obs(base_missing_dir / "cn-sep", rid="bm-cn-sep",
                          at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                          rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.10,
                                 date(2026, 9, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(base_missing_dir / "cn-oct", rid="bm-cn-oct",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                          rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.45,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]),
        publish_yield_obs(base_missing_dir / "us-oct", rid="bm-us-oct",
                          at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=US10Y,
                          rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.30,
                                 date(2026, 10, 30), ObservationStatus.REPORTED)]),
    ])
    bm_world = world(tmp_path / "a", yld=bm)
    built_a = build(mod, bm_world, strict=True)
    assert built_a.snapshot_status == "ready" and built_a.blockers == ()
    assert built_a.summary["yield_spread"]["spread_bp"] == pytest.approx(15.0)
    assert built_a.summary["yield_spread"]["spread_change_bp"] is None
    assert ("yield_spread", "cn_us_10y", "BASE_OBSERVATION_MISSING") in {
        (a["section"], a["key"], a["code"]) for a in built_a.advisories}

    for status, code in ((ObservationStatus.WITHDRAWN, "OBSERVATION_WITHDRAWN"),
                         (ObservationStatus.SUPPRESSED, "OBSERVATION_SUPPRESSED")):
        tag = status.value
        d = tmp_path / f"y-{tag}"
        store = YieldSpreadStore()
        store.load([
            publish_calendar(d / "cal", [
                (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 9, 30), True,
                 date(2026, 9, 1), date(2026, 9, 30)),
                (US10Y_CALENDAR_VERSION, US10Y, date(2026, 9, 30), True,
                 date(2026, 9, 1), date(2026, 9, 30)),
                (CN10Y_CALENDAR_VERSION, CN10Y, date(2026, 10, 30), True,
                 date(2026, 10, 1), date(2026, 10, 31)),
                (US10Y_CALENDAR_VERSION, US10Y, date(2026, 10, 30), True,
                 date(2026, 10, 1), date(2026, 10, 31)),
            ], batch_id=f"cal-{tag}"),
            publish_yield_obs(d / "cn-sep", rid=f"cn-sep-{tag}",
                              at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                              rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.10,
                                     date(2026, 9, 30), ObservationStatus.REPORTED)]),
            publish_yield_obs(d / "us-sep", rid=f"us-sep-{tag}",
                              at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), series=US10Y,
                              rows=[(date(2026, 9, 30), date(2026, 9, 30), 2.30,
                                     date(2026, 9, 30), ObservationStatus.REPORTED)]),
            publish_yield_obs(d / "cn-oct", rid=f"cn-oct-{tag}",
                              at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=CN10Y,
                              rows=[(date(2026, 10, 30), date(2026, 10, 30), 2.45,
                                     date(2026, 10, 30), ObservationStatus.REPORTED)]),
            publish_yield_obs(d / "us-oct", rid=f"us-oct-{tag}",
                              at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), series=US10Y,
                              rows=[(date(2026, 10, 30), date(2026, 10, 30), None,
                                     date(2026, 10, 30), status)]),
        ])
        built = build(mod, world(d, yld=store), strict=True)
        assert built.snapshot_status == "ready", tag
        assert built.blockers == (), tag
        assert built.summary["yield_spread"]["spread_bp"] is None, tag
        assert ("yield_spread", "cn_us_10y", code) in {
            (a["section"], a["key"], a["code"]) for a in built.advisories}, tag

    nan_dir = tmp_path / "nan"
    nan_store = yield_fixture(nan_dir)
    nan_store.conn.execute(
        "UPDATE obs SET value = ? WHERE series_id = ? AND observation_date = ?",
        [float("nan"), CN10Y, date(2026, 10, 30)])
    built_nan = build(mod, world(nan_dir, yld=nan_store), strict=False)
    assert built_nan.snapshot_status == "blocked" and built_nan.summary is None
    assert ("yield_spread", "cn_us_10y", "OBSERVATION_INVALID") in {
        (b["section"], b["key"], b["code"]) for b in built_nan.blockers}
    assert all(a["code"] != "OBSERVATION_INVALID" for a in built_nan.advisories)

    for tag, bad in (("nan", float("nan")), ("inf", float("inf")),
                     ("ninf", float("-inf"))):
        m_dir = tmp_path / f"m-{tag}"
        m_store = macro_fixture(m_dir)
        m_store.conn.execute(
            "UPDATE obs SET value = ? WHERE series_id = ?", [bad, "cn_cpi_yoy"])
        built_m = build(mod, world(m_dir, macro=m_store),
                        macro_series=("cn_cpi_yoy",), strict=False)
        assert built_m.snapshot_status == "blocked", tag
        assert built_m.summary is None, tag
        assert ("macro", "cn_cpi_yoy", "MACRO_OBSERVATION_INVALID") in {
            (b["section"], b["key"], b["code"]) for b in built_m.blockers}, tag
        assert all(a["code"] != "MACRO_OBSERVATION_INVALID"
                   for a in built_m.advisories), tag
        assert built_m.payload["sections"]["macro"]["items"]["cn_cpi_yoy"]["value"] is None


def test_d2_flash_ignores_macro_series_and_macro_store(tmp_path):
    """MF-1 回归：flash 传入非空 macro_series 且 macro_store=None 不得阻断。"""
    mod = _mod()
    for idx, extra in enumerate(({"macro_series": ("cn_cpi_yoy",)},
                                {"macro_series": ("",)},
                                {"macro_series": ("cn_pmi", "cn_cpi_yoy"),
                                 "macro_store": None})):
        built = mod.build_report_snapshot(
            report_month=OCT, report_kind="flash", report_version=1,
            rules_version="rules-v1", fx_store=fx_fixture(tmp_path / f"f{idx}"),
            generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8), **extra)
        assert built.snapshot_status == "ready", extra
        assert built.blockers == () and built.advisories == (), extra
        assert built.payload["sections"]["macro"]["status"] == "skipped"
        assert _inputs_datasets(built) == {"fx.price_month_end", "ref.trading_calendar"}, extra
        assert built.summary["macro"] is None


def test_d2_official_blocks_when_yield_ok_payload_contains_non_finite(tmp_path, monkeypatch):
    """纵深防御：ok 状态却含非有限浮点时必须显式阻断，不得静默置 None 变成 ready。"""
    mod = _mod()
    d = tmp_path / "y"
    store = yield_fixture(d)

    def bad_spread(*args, **kwargs):
        return {"spread_status": "ok", "cn_yield_pct": 2.45, "us_yield_pct": 2.30,
                "spread_pct": float("nan"), "spread_bp": float("nan"),
                "unit": "bp", "input_unit": "pct", "spread_formula": "cn_10y - us_10y",
                "spread_source": "computed:macro.observation",
                "common_observation_date": "2026-10-30"}

    def bad_change(*args, **kwargs):
        return {"change_status": "ok", "base_spread_bp": -20.0,
                "spread_change_bp": float("inf"),
                "base_common_observation_date": "2026-09-30",
                "change_source": "computed:macro.observation"}

    monkeypatch.setattr(store, "monthly_spread", bad_spread)
    monkeypatch.setattr(store, "compute_spread_change", bad_change)
    built = build(mod, world(d, yld=store), strict=False)
    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False and built.summary is None
    assert ("yield_spread", "cn_us_10y", "OBSERVATION_INVALID") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers}
    assert all(a["code"] != "OBSERVATION_INVALID" for a in built.advisories)
    section = built.payload["sections"]["yield_spread"]
    assert section["monthly_spread"]["spread_pct"] is None
    assert section["monthly_spread"]["spread_bp"] is None
    assert section["spread_change"]["spread_change_bp"] is None
    assert built.payload_bytes  # 载荷仍可确定性序列化


# --------------------------------------------------------------------------- #
# Task D3 · 宏观展示槽位激活 + D2 S-1/S-2 收口
# --------------------------------------------------------------------------- #
def test_d3_official_activates_macro_display_status_and_prior_reference_without_blocking(
        tmp_path):
    mod = _mod()
    rows = [
        ("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None, ObservationStatus.REPORTED),
        ("cn_pmi", SEP, date(2026, 9, 30), 49.5, None, ObservationStatus.REPORTED),
        ("cn_ppi_yoy", SEP, date(2026, 9, 30), 1.1, None, ObservationStatus.REPORTED),
        ("cn_ppi_yoy", OCT, date(2026, 10, 31), None, None, ObservationStatus.WITHDRAWN),
        ("cn_gdp_yoy", SEP, date(2026, 9, 30), 5.0, None, ObservationStatus.REPORTED),
        ("cn_gdp_yoy", OCT, date(2026, 10, 31), None, None, ObservationStatus.SUPPRESSED),
    ]
    out = tmp_path / "m"
    stores = world(out, macro=macro_fixture(out, rows=rows))
    series = ("cn_cpi_yoy", "cn_pmi", "cn_m2_yoy", "cn_ppi_yoy", "cn_gdp_yoy")
    built = build(mod, stores, macro_series=series, strict=True)
    assert built.snapshot_status == "ready"
    assert built.blockers == ()
    assert len(built.advisories) == 4
    macro = built.summary["macro"]

    assert macro["cn_cpi_yoy"]["display_status"] == "reported"
    assert macro["cn_cpi_yoy"]["prior_reference"] is None

    assert macro["cn_pmi"]["display_status"] == "pending_release"
    ref = macro["cn_pmi"]["prior_reference"]
    assert ref["period_month"] == "2026-09-01"
    assert ref["value"] == pytest.approx(49.5)
    assert ref["is_current_month"] is False
    assert ref["excluded_from_attribution"] is True
    assert ref["label"] == "非本月值"
    assert macro["cn_pmi"]["value"] is None

    assert macro["cn_m2_yoy"]["display_status"] == "pending_release"
    assert macro["cn_m2_yoy"]["prior_reference"] is None

    assert macro["cn_ppi_yoy"]["display_status"] == "withdrawn"
    assert macro["cn_ppi_yoy"]["prior_reference"] is None
    assert macro["cn_gdp_yoy"]["display_status"] == "suppressed"
    assert macro["cn_gdp_yoy"]["prior_reference"] is None

    second = build(mod, stores, macro_series=series,
                   generated_at=datetime(2026, 11, 1, 23, 0, tzinfo=TZ8))
    assert built.payload_bytes == second.payload_bytes

    written = mod.write_report_snapshot(built, tmp_path / "out")
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.summary == built.summary

    flash = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1, rules_version="rules-v1",
        fx_store=stores["fx_store"], macro_series=series,
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert flash.snapshot_status == "ready"
    assert flash.payload["sections"]["macro"]["status"] == "skipped"
    assert flash.summary["macro"] is None


def test_d3_official_blocks_when_macro_prior_reference_is_ambiguous(tmp_path):
    mod = _mod()
    out = tmp_path / "amb"
    extra = [
        publish_macro(out / "a", rid="d3-amb-a", at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
                      rows=[("cn_pmi", SEP, date(2026, 9, 30), 49.5, None,
                             ObservationStatus.REPORTED)]),
        publish_macro(out / "b", rid="d3-amb-b", at=datetime(2026, 9, 30, 10, 0,
                                                             tzinfo=timezone.utc),
                      rows=[("cn_pmi", SEP, date(2026, 9, 30), 49.9, None,
                             ObservationStatus.REPORTED)]),
    ]
    macro = ViewStore()
    macro.load(extra)
    stores = world(out, macro=macro)
    built = build(mod, stores, macro_series=("cn_pmi",), strict=False)
    assert built.snapshot_status == "blocked"
    assert built.ready_for_render is False and built.summary is None
    assert ("macro", "cn_pmi", "AVAILABLE_AT_AMBIGUOUS") in {
        (b["section"], b["key"], b["code"]) for b in built.blockers}
    assert all(a["code"] != "AVAILABLE_AT_AMBIGUOUS" for a in built.advisories)
    with pytest.raises(ViewError) as exc:
        build(mod, stores, macro_series=("cn_pmi",), strict=True)
    assert exc.value.code == "SNAPSHOT_BLOCKED"


def test_d3_s1_yield_spread_ok_non_finite_with_base_missing_advisory_must_block(tmp_path):
    mod = _mod()

    spread_ok_nan = {
        "spread_status": "ok", "cn_yield_pct": 2.45, "us_yield_pct": 2.30,
        "spread_pct": float("nan"), "spread_bp": float("nan"), "unit": "bp",
        "input_unit": "pct", "spread_formula": "cn_10y - us_10y",
        "spread_source": "computed:macro.observation",
        "common_observation_date": "2026-10-30",
    }
    change_blocked = {
        "change_status": "blocked", "blocker_code": "BASE_OBSERVATION_MISSING",
        "blocker_detail": "yield_spread 基期缺报价", "base_spread_bp": None,
        "spread_change_bp": None, "change_source": None,
    }
    d1 = tmp_path / "s1a"
    store_a = yield_fixture(d1)
    monkey_a = {"spread": spread_ok_nan, "change": change_blocked}
    mod_a = monkey_a

    def _apply(store, payload):
        store.monthly_spread = lambda *a, **k: dict(payload["spread"])
        store.compute_spread_change = lambda *a, **k: dict(payload["change"])

    _apply(store_a, mod_a)
    built_a = build(mod, world(d1, yld=store_a), strict=False)
    assert built_a.snapshot_status == "blocked"
    assert built_a.ready_for_render is False and built_a.summary is None
    codes_a = [b["code"] for b in built_a.blockers if b["section"] == "yield_spread"]
    assert codes_a.count("OBSERVATION_INVALID") == 1
    assert all(a["code"] != "OBSERVATION_INVALID" for a in built_a.advisories)
    assert built_a.payload["sections"]["yield_spread"]["monthly_spread"]["spread_bp"] is None
    json.loads(built_a.payload_bytes.decode("utf-8"))

    d2 = tmp_path / "s1b"
    store_b = yield_fixture(d2)
    _apply(store_b, {
        "spread": {"spread_status": "blocked", "blocker_code": "OBSERVATION_MISSING",
                   "blocker_detail": "当期缺报价", "spread_pct": None, "spread_bp": None},
        "change": {"change_status": "ok", "base_spread_bp": -20.0,
                   "spread_change_bp": float("inf"),
                   "base_common_observation_date": "2026-09-30",
                   "change_source": "computed:macro.observation"},
    })
    built_b = build(mod, world(d2, yld=store_b), strict=False)
    assert built_b.snapshot_status == "blocked"
    codes_b = [b["code"] for b in built_b.blockers if b["section"] == "yield_spread"]
    assert codes_b.count("OBSERVATION_INVALID") == 1
    assert built_b.payload["sections"]["yield_spread"]["spread_change"]["spread_change_bp"] is None
    json.loads(built_b.payload_bytes.decode("utf-8"))


def test_d3_s2_redundant_need_macro_dead_code_removed(tmp_path):
    import inspect

    mod = _mod()
    source = inspect.getsource(mod.build_report_snapshot)
    assert "if not need_macro:" not in source
    assert "macro_list = ()" not in source

    built = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1, rules_version="rules-v1",
        fx_store=fx_fixture(tmp_path / "f"), macro_series=("cn_cpi_yoy",),
        macro_store=None, generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready"
    assert built.payload["sections"]["macro"]["status"] == "skipped"
    assert built.summary["macro"] is None


# --------------------------------------------------------------------------- #
# Task D4 · 人工政策事件清单绑定（默认 None 时与 D3 逐字节一致）
# --------------------------------------------------------------------------- #
def _policy_manifest(report_month=OCT):
    pe = importlib.import_module("src.domains.rmb_fx.policy_events")
    return pe.build_policy_events_manifest(report_month, [
        pe.PolicyEvent(
            event_id="cn-rate-1", economy="CN", event_type="policy_rate",
            announced_date=date(2026, 10, 15), effective_date=date(2026, 10, 20),
            summary="公开市场操作利率下调 10bp", raw_source="PBOC 公告 fixture-001"),
        pe.PolicyEvent(
            event_id="us-fed-1", economy="US", event_type="forward_guidance",
            announced_date=date(2026, 10, 25), effective_date=None,
            summary="美联储官员释放鸽派信号", raw_source="FED fixture-002"),
    ])


def test_d4_snapshot_binding_default_none_is_byte_identical_to_d3(tmp_path):
    mod = _mod()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    explicit_none = build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events=None)
    baseline = build(mod, stores, macro_series=("cn_cpi_yoy",))

    assert explicit_none.payload_bytes == baseline.payload_bytes
    assert explicit_none.snapshot.manifest_sha256 == baseline.snapshot.manifest_sha256
    assert set(explicit_none.payload) == set(baseline.payload)
    assert len(explicit_none.payload) == 16
    assert set(explicit_none.payload["sections"]) == {
        "fx", "safe", "yield_spread", "macro"}
    assert set(explicit_none.summary) == {"fx", "safe", "yield_spread", "macro"}
    written = mod.write_report_snapshot(baseline, tmp_path / "snap")
    pointer = json.loads((written.snapshot_dir / "pointer.json").read_text(encoding="utf-8"))
    assert len(pointer) == 14
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert "policy_events" not in loaded.payload["sections"]


def test_d4_official_embeds_policy_events_without_changing_top_level_keys(tmp_path):
    mod = _mod()
    pe = importlib.import_module("src.domains.rmb_fx.policy_events")
    manifest = _policy_manifest()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    baseline = build(mod, stores, macro_series=("cn_cpi_yoy",))
    bound = build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events=manifest)

    assert bound.snapshot_status == "ready"
    assert len(bound.payload) == 16
    assert set(bound.payload["sections"]) == {
        "fx", "safe", "yield_spread", "macro", "policy_events"}
    assert set(bound.summary) == {"fx", "safe", "yield_spread", "macro"}
    embedded = bound.payload["sections"]["policy_events"]
    assert embedded["manifest_sha256"] == manifest.manifest_sha256
    assert embedded["report_month"] == "2026-10-01"
    assert [e["event_id"] for e in embedded["events"]] == ["cn-rate-1", "us-fed-1"]
    assert bound.snapshot.manifest_sha256 != baseline.snapshot.manifest_sha256
    assert bound.summary["fx"] == baseline.summary["fx"]

    written = mod.write_report_snapshot(bound, tmp_path / "snap")
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.payload["sections"]["policy_events"] == embedded
    assert loaded.snapshot.manifest_sha256 == bound.snapshot.manifest_sha256

    written_pe = pe.write_policy_events_manifest(manifest, tmp_path / "pe")
    assert pe.load_policy_events_manifest(written_pe.manifest_dir) == manifest

    tampered_dir = tmp_path / "tampered"
    import shutil
    shutil.copytree(written.snapshot_dir, tampered_dir)
    snapshot_path = tampered_dir / "snapshot.json"
    payload = json.loads(snapshot_path.read_bytes().decode("utf-8"))
    payload["sections"]["policy_events"]["events"][0]["summary"] = "被篡改的摘要"
    new_bytes = mod.canonical_json_bytes(payload)
    snapshot_path.write_bytes(new_bytes)
    pointer_path = tampered_dir / "pointer.json"
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    pointer["manifest_sha256"] = hashlib.sha256(new_bytes).hexdigest()
    pointer_path.write_text(json.dumps(pointer, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(tampered_dir)
    assert exc.value.code == "POLICY_EVENTS_HASH_MISMATCH"


def test_d4_policy_events_type_month_and_hash_guards(tmp_path):
    mod = _mod()
    pe = importlib.import_module("src.domains.rmb_fx.policy_events")
    stores = world(tmp_path, macro=macro_fixture(tmp_path))

    with pytest.raises(ViewError) as exc:
        build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events={"events": []})
    assert exc.value.code == "POLICY_EVENTS_INVALID"

    sep_manifest = _policy_manifest(SEP)
    with pytest.raises(ViewError) as exc:
        build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events=sep_manifest)
    assert exc.value.code == "POLICY_EVENTS_MONTH_MISMATCH"

    good = _policy_manifest()
    import dataclasses
    forged = dataclasses.replace(good, manifest_sha256="0" * 64)
    with pytest.raises(ViewError) as exc:
        build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events=forged)
    assert exc.value.code == "POLICY_EVENTS_HASH_MISMATCH"

    assert pe.POLICY_EVENTS_OBJECT == "report.policy_events"
    assert mod.CODE_POLICY_EVENTS_INVALID == "POLICY_EVENTS_INVALID"
    assert mod.CODE_POLICY_EVENTS_MONTH_MISMATCH == "POLICY_EVENTS_MONTH_MISMATCH"
    assert mod.CODE_POLICY_EVENTS_HASH_MISMATCH == "POLICY_EVENTS_HASH_MISMATCH"
    assert "CODE_POLICY_EVENTS_INVALID" in mod.__all__


def test_d4_flash_skips_policy_events_and_rejects_injected_section(tmp_path):
    mod = _mod()
    manifest = _policy_manifest()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    flash = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1, rules_version="rules-v1",
        fx_store=stores["fx_store"], policy_events=manifest,
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert flash.snapshot_status == "ready"
    assert len(flash.payload) == 16
    assert set(flash.payload["sections"]) == {"fx", "safe", "yield_spread", "macro"}
    assert flash.payload["sections"]["macro"]["status"] == "skipped"

    flash_none = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1, rules_version="rules-v1",
        fx_store=stores["fx_store"], generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert flash.payload_bytes == flash_none.payload_bytes

    written = mod.write_report_snapshot(flash, tmp_path / "snap")
    snapshot_path = written.snapshot_dir / "snapshot.json"
    payload = json.loads(snapshot_path.read_bytes().decode("utf-8"))
    payload["sections"]["policy_events"] = manifest.to_dict()
    new_bytes = mod.canonical_json_bytes(payload)
    snapshot_path.write_bytes(new_bytes)
    pointer_path = written.snapshot_dir / "pointer.json"
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    pointer["manifest_sha256"] = hashlib.sha256(new_bytes).hexdigest()
    pointer_path.write_text(json.dumps(pointer, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ViewError) as exc:
        mod.load_report_snapshot(written.snapshot_dir)
    assert exc.value.code == "SNAPSHOT_INVALID"
    assert "policy_events" in exc.value.message


def test_d5_s4_correction_notice_on_policy_bound_official_preserves_original_and_renders(
        tmp_path):
    mod = _mod()
    renderer = importlib.import_module("src.domains.rmb_fx.renderer")
    manifest = _policy_manifest()
    stores = world(tmp_path, macro=macro_fixture(tmp_path))
    bound = build(mod, stores, macro_series=("cn_cpi_yoy",), policy_events=manifest)
    assert "policy_events" in bound.payload["sections"]

    official_dir = mod.write_report_snapshot(bound, tmp_path / "snap").snapshot_dir
    snapshot_bytes = (official_dir / "snapshot.json").read_bytes()
    pointer_bytes = (official_dir / "pointer.json").read_bytes()
    assert manifest.manifest_sha256.encode() in snapshot_bytes

    notice = mod.build_correction_notice(
        target_snapshot_dir=official_dir,
        target_manifest_sha256=bound.snapshot.manifest_sha256,
        report_version=1, rules_version="rules-v1",
        reason_code="DATA_REVISED", reason_detail="代客结售汇原始表修订",
        affected_sections=("safe",), as_of=datetime(2026, 11, 20, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 21, 9, 0, tzinfo=TZ8))
    assert set(notice.payload) == {
        "schema_version", "object_name", "report_month", "report_kind",
        "report_version", "as_of", "cutoff_source", "rules_version",
        "snapshot_status", "ready_for_render", "input_batches", "blockers",
        "advisories", "correction", "summary"}
    assert "base_month" not in notice.payload and "sections" not in notice.payload
    assert notice.payload["summary"] == notice.payload["correction"]

    notice_dir = mod.write_report_snapshot(notice, tmp_path / "snap").snapshot_dir
    loaded = mod.load_report_snapshot(notice_dir)
    assert loaded.snapshot.report_kind == "correction_notice"

    assert (official_dir / "snapshot.json").read_bytes() == snapshot_bytes
    assert (official_dir / "pointer.json").read_bytes() == pointer_bytes
    reloaded = mod.load_report_snapshot(official_dir)
    assert reloaded.payload["sections"]["policy_events"]["manifest_sha256"] == \
        manifest.manifest_sha256

    rendered = renderer.render_report(notice_dir)
    md = rendered.markdown
    assert "## 一、汇率结果" not in md
    assert "## 二、跨境资金流" not in md
    assert f"| {USDCNY} |" not in md
    assert rendered.policy_events_sha256 is None
    assert "DATA_REVISED" in md and "代客结售汇原始表修订" in md
