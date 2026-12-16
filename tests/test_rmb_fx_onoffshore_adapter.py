"""Phase 1b 同刻在岸/离岸价差离线适配器（Task D6d）纯离线测试。

全部用例命名 ``test_d6d_*``；模块顶层仅导入标准库与 ``pytest``，业务模块在测试体内
延迟导入（``_mod``），确保缺失 ``onoffshore_adapter.py`` 时零 collection error、逐条精准 failed。
全部归档样例在 ``tmp_path`` 现场生成，零外网调用。
"""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

UTC = timezone.utc
TZ8 = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)
ONOFF_URL = "https://www.chinamoney.com.cn/chinese/bkccpr/"
REUTERS_URL = "https://www.reuters.com/markets/currencies/"


def _mod(name: str):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _artifact(ab, content: bytes | str, *, uri: str = "archive://rmb-fx/2026-10/onoffshore/quotes.csv",
              media_type: str = "text/csv"):
    if isinstance(content, str):
        content = content.encode("utf-8")
    return ab.RawArtifact(
        raw_uri=uri, raw_sha256=_sha(content), byte_size=len(content),
        content_bytes=content, media_type=media_type,
    )


def _expect(code: str):
    class _Ctx:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            assert exc_type is not None, f"期望抛出 AdapterError({code})，但未抛错"
            assert exc_type.__name__ == "AdapterError", f"期望 AdapterError，实际 {exc_type.__name__}: {exc}"
            assert exc.code == code, f"期望错码 {code}，实际 {exc.code}: {exc.message}"
            return True

    return _Ctx()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


QUOTE_COLS = "series_id,quote_timestamp,quote_timezone,quote_direction,value,unit,status,venue\n"


def _q(contracts, series_id, ts, tzname, value, *, direction="cny_per_usd", status="reported",
       venue=None, rid="rel-x", locator="unit:1"):
    return contracts.FxPriceIntraday(
        series_id=series_id, sampled_at_utc=ts.astimezone(UTC), release_id=rid,
        quote_timestamp=ts, quote_timezone=tzname,
        quote_direction=contracts.QuoteDirection(direction), value=value,
        status=contracts.ObservationStatus(status), source_locator=locator, venue=venue)


def _release_for(ab, contracts, tmp_path, name, *, available_at, url=ONOFF_URL):
    path = _write(tmp_path / f"rel_{name}.txt", f"meta-{name}")
    art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/rel/{name}.txt",
                               media_type="text/plain")
    return ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=name, source_url=url, source_vintage=f"归档样式 {name}",
        source_timezone="Asia/Shanghai", published_at=available_at, fetched_at=available_at)


def _anchor_rows(ab, contracts):
    """2026-10 五条锚点：三条真同刻 + 1 条 10-30 错位双侧（在岸/离岸各一）。"""
    return [
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8), "Asia/Shanghai",
           7.1200, rid="rel-1", venue="CFETS"),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8), "Asia/Hong_Kong",
           7.1265, rid="rel-1", venue="HK"),
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 22, 17, 30, tzinfo=TZ8), "Asia/Shanghai",
           7.1320, rid="rel-2", venue="CFETS"),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 22, 9, 30, tzinfo=UTC), "UTC",
           7.1240, rid="rel-2", venue="HK"),
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 29, 16, 30, tzinfo=TZ8), "Asia/Shanghai",
           7.1250, rid="rel-3", venue="CFETS"),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 29, 16, 30, tzinfo=TZ8), "Asia/Hong_Kong",
           7.1250, rid="rel-3", venue="HK"),
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 30, 16, 30, tzinfo=TZ8), "Asia/Shanghai",
           7.1210, rid="rel-4", venue="CFETS"),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 30, 17, 0, tzinfo=TZ8), "Asia/Hong_Kong",
           7.1290, rid="rel-4", venue="HK"),
    ]


# --------------------------------------------------------------------------- #
# 1. 契约、行门禁
# --------------------------------------------------------------------------- #
def test_d6d_intraday_contract_and_gate_validation():
    contracts = _mod("contracts")
    gates = _mod("gates")
    names = [f.name for f in dataclasses.fields(contracts.FxPriceIntraday)]
    assert names == ["series_id", "sampled_at_utc", "release_id", "quote_timestamp",
                     "quote_timezone", "quote_direction", "value", "status",
                     "source_locator", "venue"]
    assert len(contracts.OBJECT_LAYERS) == 8
    assert len(contracts.CANONICAL_OBJECTS) == 7
    assert contracts.PHASE1B_OBJECT_LAYERS == {"fx.price_intraday": contracts.Layer.CANONICAL}
    row = _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
             "Asia/Shanghai", 7.12)
    assert row.layer is contracts.Layer.CANONICAL and row.object_name == "fx.price_intraday"
    assert contracts.object_layer(row) is contracts.Layer.CANONICAL
    gates.check_object_layer(row, contracts.Layer.CANONICAL)
    with pytest.raises(gates.GateError) as exc:
        gates.check_object_layer(row, contracts.Layer.REPORT)
    assert exc.value.code == "LAYER_MISMATCH"
    assert row.business_key() == ("fx.usd_cny", datetime(2026, 10, 15, 8, 30, tzinfo=UTC), "rel-x")
    assert row.logical_key() == ("fx.usd_cny", datetime(2026, 10, 15, 8, 30, tzinfo=UTC))
    sig = row.content_signature()
    assert sig == (7.12, "reported", "cny_per_usd", "Asia/Shanghai", None)
    row2 = dataclasses.replace(row, source_locator="unit:999")
    assert row2.content_signature() == sig
    assert gates.check_fx_intraday_row(row) is row

    def gate_err(candidate):
        with pytest.raises(gates.GateError) as excinfo:
            gates.check_fx_intraday_row(candidate)
        return excinfo.value.code

    naive = datetime(2026, 10, 15, 8, 30)
    assert gate_err(dataclasses.replace(row, sampled_at_utc=naive)) == "NAIVE_DATETIME"
    assert gate_err(dataclasses.replace(row, quote_timestamp=naive)) == "NAIVE_DATETIME"
    assert gate_err(dataclasses.replace(row, sampled_at_utc=row.quote_timestamp)) == "FIELD_INVALID"
    assert gate_err(dataclasses.replace(row, quote_timezone="Mars/Olympus")) == "TZ_UNKNOWN"
    assert gate_err(dataclasses.replace(
        row, quote_timestamp=datetime(2026, 10, 15, 8, 31, tzinfo=UTC))) == "FIELD_INVALID"
    assert gate_err(dataclasses.replace(row, quote_timezone="UTC")) == "FIELD_INVALID"
    assert gate_err(dataclasses.replace(row, venue="  ")) == "FIELD_INVALID"
    assert gate_err(dataclasses.replace(row, series_id="")) == "FIELD_INVALID"
    assert gate_err(dataclasses.replace(row, quote_direction="cny_per_usd")) == "ENUM_INVALID"
    assert gate_err(dataclasses.replace(row, status="reported")) == "ENUM_INVALID"
    assert gate_err(dataclasses.replace(row, value=0.0)) == "AMOUNT_INVALID"
    assert gate_err(dataclasses.replace(row, value=-7.1)) == "AMOUNT_INVALID"
    assert gate_err(dataclasses.replace(row, value=float("nan"))) == "NOT_FINITE"
    assert gate_err(dataclasses.replace(row, value=float("inf"))) == "NOT_FINITE"
    assert gate_err(dataclasses.replace(row, value=None)) == "VALUE_MISSING"
    assert gate_err(dataclasses.replace(row, status=contracts.ObservationStatus.WITHDRAWN,
                                        value=7.1)) == "VALUE_UNEXPECTED"


# --------------------------------------------------------------------------- #
# 2. 解析往返 / 时区等价
# --------------------------------------------------------------------------- #
def test_d6d_parse_onoffshore_archive_csv_and_json_roundtrip_and_tz_equivalence():
    ab = _mod("adapter_base")
    oa = _mod("onoffshore_adapter")
    contracts = _mod("contracts")
    csv_text = (
        QUOTE_COLS.replace("\n", ",spread_pips,spread_bp,spread_rate\n") +
        "fx.usd_cny,2026-10-15T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,CNy_Per_USD,,CFETS,999,1,2\n"
        "\n"
        "fx.usd_cny,2026-10-29T17:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,rate,reported,,99,9,9\n"
        "fx.usd_cnh,2026-10-29T09:30:00Z,UTC,cny_per_usd,7.1265,spot_rate,reported,HK,99,9,9\n"
        "fx.usd_cnh,2026-10-30T10:00:00Z,UTC,cny_per_usd,,spot_rate,suppressed,,99,9,9\n"
        "fx.usd_cnh,2026-10-30T11:00:00+00:00,UTC,cny_per_usd,,rate,withdrawn,,99,9,9\n"
    )
    rows = oa.parse_onoffshore_quote_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-1",
        expected_month=OCT)
    by_key = {(r.series_id, r.sampled_at_utc): r for r in rows}
    assert len(rows) == 5
    expected_instant = datetime(2026, 10, 29, 9, 30, tzinfo=UTC)
    cn = by_key[("fx.usd_cny", expected_instant)]
    hk = by_key[("fx.usd_cnh", expected_instant)]
    assert cn.sampled_at_utc == hk.sampled_at_utc == expected_instant
    assert cn.quote_timestamp == datetime(2026, 10, 29, 17, 30, tzinfo=TZ8)
    assert hk.quote_timestamp == datetime(2026, 10, 29, 9, 30, tzinfo=UTC)
    assert cn.quote_timezone == "Asia/Shanghai" and hk.quote_timezone == "UTC"
    first = by_key[("fx.usd_cny", datetime(2026, 10, 15, 8, 30, tzinfo=UTC))]
    assert first.source_locator == "csv:row=2" and first.venue == "CFETS"
    assert first.value == 7.12
    assert cn.source_locator == "csv:row=4" and hk.source_locator == "csv:row=5"
    sup = [r for r in rows if r.status is contracts.ObservationStatus.SUPPRESSED][0]
    wd = [r for r in rows if r.status is contracts.ObservationStatus.WITHDRAWN][0]
    assert sup.value is None and wd.value is None
    names = [f.name for f in dataclasses.fields(rows[0])]
    assert len(names) == 10
    assert not ({"spread", "spread_pips", "spread_bp", "spread_rate"} & set(names))

    payload = {"records": [
        {"series_id": "fx.usd_cny", "quote_timestamp": "2026-10-29T17:30:00+08:00",
         "quote_timezone": "Asia/Shanghai", "quote_direction": "cny_per_usd",
         "value": 7.1200, "unit": "cny_per_usd", "venue": "CFETS",
         "sampled_at_utc": "2026-10-29T09:30:00Z", "spread_pips": -80.0},
        {"series_id": "fx.usd_cnh", "quote_timestamp": "2026-10-29T09:30:00Z",
         "quote_timezone": "UTC", "quote_direction": "cny_per_usd", "value": "7.1265"},
    ]}
    jrows = oa.parse_onoffshore_quote_archive(
        _artifact(ab, json.dumps(payload), media_type="application/json"),
        release_id="rel-1", expected_month=OCT)
    assert [r.source_locator for r in jrows] == ["json:records[1]", "json:records[0]"]
    assert jrows[0].sampled_at_utc == jrows[1].sampled_at_utc == expected_instant
    assert jrows[1].venue == "CFETS" and jrows[0].venue is None
    list_rows = oa.parse_onoffshore_quote_archive(
        _artifact(ab, json.dumps([{"series_id": "fx.usd_cny",
                                   "quote_timestamp": "2026-10-15T16:30:00+08:00",
                                   "quote_timezone": "Asia/Shanghai",
                                   "quote_direction": "cny_per_usd", "value": 7.12}]),
                  media_type="application/json"), release_id="rel-1")
    assert list_rows[0].source_locator == "json:records[0]"
    with _expect("ADAPTER_DATE_OUT_OF_MONTH"):
        oa.parse_onoffshore_quote_archive(
            _artifact(ab, json.dumps(payload), media_type="application/json"),
            release_id="rel-1", expected_month=date(2026, 11, 1))


# --------------------------------------------------------------------------- #
# 3. 解析 Fail-Closed
# --------------------------------------------------------------------------- #
def test_d6d_parse_onoffshore_archive_fail_closed_tz_value_direction_unit_and_duplicates():
    ab = _mod("adapter_base")
    oa = _mod("onoffshore_adapter")
    good = "fx.usd_cny,2026-10-29T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"

    def parse(body, **kw):
        return oa.parse_onoffshore_quote_archive(
            _artifact(ab, QUOTE_COLS + body, media_type="text/csv"), release_id="rel-1", **kw)

    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        oa.parse_onoffshore_quote_archive(_artifact(ab, "<xml/>", media_type="application/xml"),
                                          release_id="rel-1")
    with _expect("ADAPTER_PARSE_FAILED"):
        oa.parse_onoffshore_quote_archive(
            _artifact(ab, "series_id,series_id\nx,x\n", media_type="text/csv"), release_id="rel-1")
    with _expect("ADAPTER_PARSE_FAILED"):
        parse("")
    with _expect("ADAPTER_PARSE_FAILED"):
        oa.parse_onoffshore_quote_archive(
            _artifact(ab, json.dumps([{"series_id": "fx.usd_cny"}]), media_type="application/json"),
            release_id="rel-1")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse(good.replace("fx.usd_cny", "fx.usd_eur"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse(good.replace("cny_per_usd", "usd_per_rmb", 1))
    for bad_unit in ("bp", "pips", "pct", "万元"):
        with _expect("ADAPTER_BASIS_MISMATCH"):
            parse(good.replace(",cny_per_usd,reported", f",{bad_unit},reported"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse(good.replace("Asia/Shanghai", "UTC"))
    body_with_sampled = (
        "series_id,quote_timestamp,quote_timezone,quote_direction,value,status,sampled_at_utc\n"
        "fx.usd_cny,2026-10-29T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,reported,"
        "2026-10-29T08:30:01Z\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.parse_onoffshore_quote_archive(_artifact(ab, body_with_sampled, media_type="text/csv"),
                                          release_id="rel-1")
    body_with_sampled2 = body_with_sampled.replace("2026-10-29T08:30:01Z", "2026-10-29T16:30:00+08:00")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.parse_onoffshore_quote_archive(_artifact(ab, body_with_sampled2, media_type="text/csv"),
                                          release_id="rel-1")
    good_sampled = body_with_sampled.replace("2026-10-29T08:30:01Z", "2026-10-29T08:30:00Z")
    assert len(oa.parse_onoffshore_quote_archive(
        _artifact(ab, good_sampled, media_type="text/csv"), release_id="rel-1")) == 1
    for bad_tz in ("Mars/Olympus", "CST"):
        with _expect("ADAPTER_VALUE_INVALID"):
            parse(good.replace("Asia/Shanghai", bad_tz))
    with _expect("ADAPTER_VALUE_INVALID"):
        parse(good.replace("2026-10-29T16:30:00+08:00", "2026-10-29T16:30:00"))
    for bad_value in ("0", "-7.12", "NaN", "Inf", "true", "1e309", "7.12%", ""):
        with _expect("ADAPTER_VALUE_INVALID"):
            body = good.replace(",7.1200,", f",{bad_value},") if bad_value else good.replace(",7.1200,", ",,")
            parse(body)
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("fx.usd_cny,2026-10-29T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,withdrawn,CFETS\n")
    with _expect("ADAPTER_DATE_OUT_OF_MONTH"):
        parse(good, expected_month=date(2026, 11, 1))
    # 同归档异时区同瞬时重复逻辑键
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse(good + "fx.usd_cny,2026-10-29T08:30:00Z,UTC,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n")


# --------------------------------------------------------------------------- #
# 4. 纯函数价差派生
# --------------------------------------------------------------------------- #
def test_d6d_compute_onoffshore_spread_positive_negative_zero_and_tz_equivalent():
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    # +65.0 pips
    on = _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
            "Asia/Shanghai", 7.1200, rid="rel-1", venue="CFETS")
    off = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
             "Asia/Hong_Kong", 7.1265, rid="rel-1", venue="HK")
    pos = oa.compute_onoffshore_spread(on, off)
    assert pos.spread_rate == pytest.approx(0.0065) and pos.spread_pips == pytest.approx(65.0)
    assert pos.unit == "pips" and pos.formula == "usd_cnh - usd_cny"
    assert pos.quote_direction == "cny_per_usd"
    assert pos.sampled_at_utc == datetime(2026, 10, 15, 8, 30, tzinfo=UTC)
    assert pos.onshore_quote_timezone == "Asia/Shanghai"
    assert pos.offshore_quote_timezone == "Asia/Hong_Kong"
    assert pos.onshore_value == 7.12 and pos.offshore_value == 7.1265
    # -80.0 pips + 跨时区同瞬时
    on2 = _q(contracts, "fx.usd_cny", datetime(2026, 10, 22, 17, 30, tzinfo=TZ8),
             "Asia/Shanghai", 7.1320, rid="rel-2")
    off2 = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 22, 9, 30, tzinfo=UTC),
              "UTC", 7.1240, rid="rel-2")
    neg = oa.compute_onoffshore_spread(on2, off2)
    assert neg.spread_rate == pytest.approx(-0.0080) and neg.spread_pips == pytest.approx(-80.0)
    assert neg.sampled_at_utc == datetime(2026, 10, 22, 9, 30, tzinfo=UTC)
    assert neg.onshore_quote_timestamp == datetime(2026, 10, 22, 17, 30, tzinfo=TZ8)
    assert neg.offshore_quote_timestamp == datetime(2026, 10, 22, 9, 30, tzinfo=UTC)
    # 0.0 pips（非 -0.0）
    on3 = _q(contracts, "fx.usd_cny", datetime(2026, 10, 29, 16, 30, tzinfo=TZ8),
             "Asia/Shanghai", 7.1250, rid="rel-3")
    off3 = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 29, 16, 30, tzinfo=TZ8),
              "Asia/Hong_Kong", 7.1250, rid="rel-3")
    zero = oa.compute_onoffshore_spread(on3, off3)
    assert zero.spread_rate == 0.0 and zero.spread_pips == 0.0
    assert math.copysign(1.0, zero.spread_pips) > 0


def test_d6d_compute_onoffshore_spread_fail_closed_mismatched_instant_direction_and_status():
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    base_on = _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
                 "Asia/Shanghai", 7.1200)
    base_off = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
                  "Asia/Hong_Kong", 7.1265)
    # 1 秒错位
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, 1, tzinfo=TZ8),
                        "Asia/Hong_Kong", 7.1265))
    # 16:30 CST vs 17:00 HKT 30 分钟错位
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 17, 0, tzinfo=TZ8),
                        "Asia/Hong_Kong", 7.1265))
    # 跨日、跨月
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 16, 16, 30, tzinfo=TZ8),
                        "Asia/Hong_Kong", 7.1265))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 11, 15, 16, 30, tzinfo=TZ8),
                        "Asia/Hong_Kong", 7.1265))
    # 反向/方向不一致/传错序列
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
               "Asia/Shanghai", 7.1200, direction="usd_per_cny"), base_off)
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(
            base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
                        "Asia/Hong_Kong", 7.1265, direction="usd_per_cny"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(base_off, base_on)
    # withdrawn / suppressed / 非有限 / 负 / 零
    for status in ("withdrawn", "suppressed"):
        with _expect("ADAPTER_VALUE_INVALID"):
            oa.compute_onoffshore_spread(
                base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
                            "Asia/Hong_Kong", None, status=status))
    for bad in (float("nan"), float("inf"), -7.12, 0.0):
        with _expect("ADAPTER_VALUE_INVALID"):
            oa.compute_onoffshore_spread(
                base_on, _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
                            "Asia/Hong_Kong", bad))
    # naive sampled_at_utc 绕过门禁 -> VALUE_INVALID
    naive = dataclasses.replace(base_on, sampled_at_utc=datetime(2026, 10, 15, 8, 30))
    with _expect("ADAPTER_VALUE_INVALID"):
        oa.compute_onoffshore_spread(naive, base_off)
    # quote_timestamp 与 sampled_at_utc 不同瞬时 -> BASIS_MISMATCH
    shifted = dataclasses.replace(
        base_off, quote_timestamp=datetime(2026, 10, 15, 16, 31, tzinfo=TZ8))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        oa.compute_onoffshore_spread(base_on, shifted)


# --------------------------------------------------------------------------- #
# 5. 去重
# --------------------------------------------------------------------------- #
def test_d6d_onoffshore_dedup_new_duplicate_and_same_hash_conflict():
    ab = _mod("adapter_base")
    oa = _mod("onoffshore_adapter")
    csv_text = (QUOTE_COLS +
                "fx.usd_cny,2026-10-15T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"
                "fx.usd_cnh,2026-10-15T16:30:00+08:00,Asia/Hong_Kong,cny_per_usd,7.1265,cny_per_usd,reported,HK\n")
    art = _artifact(ab, csv_text, media_type="text/csv")
    rows = oa.parse_onoffshore_quote_archive(art, release_id="rel-a")
    sig = ab.compute_content_signature(rows)
    assert ab.dedup_decision({}, art.raw_sha256, sig) == ab.DEDUP_NEW
    existing = {art.raw_sha256: sig}
    reparsed = oa.parse_onoffshore_quote_archive(art, release_id="rel-b")
    assert ab.compute_content_signature(reparsed) == sig
    assert ab.dedup_decision(existing, art.raw_sha256, sig) == ab.DEDUP_DUPLICATE
    changed = oa.parse_onoffshore_quote_archive(
        _artifact(ab, csv_text.replace("7.1265", "7.1290"), media_type="text/csv"),
        release_id="rel-a")
    snapshot = dict(existing)
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        ab.dedup_decision(existing, art.raw_sha256, ab.compute_content_signature(changed))
    assert existing == snapshot


# --------------------------------------------------------------------------- #
# 6. Parquet 契约与发布
# --------------------------------------------------------------------------- #
def test_d6d_parquet_contract_roundtrip_and_requires_release(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    pb = _mod("parquet_batch")
    publish_mod = _mod("publish")
    gates = _mod("gates")
    expected_cols = {
        "series_id": "VARCHAR", "sampled_at_utc": "VARCHAR", "release_id": "VARCHAR",
        "quote_timestamp": "VARCHAR", "quote_timezone": "VARCHAR", "quote_direction": "VARCHAR",
        "value": "DOUBLE", "status": "VARCHAR", "source_locator": "VARCHAR", "venue": "VARCHAR",
    }
    assert dict(pb.SCHEMAS["fx.price_intraday"]["v1"]) == expected_cols
    assert list(pb.SCHEMAS["fx.price_intraday"]["v1"]) == [
        f.name for f in dataclasses.fields(contracts.FxPriceIntraday)]
    assert "fx.price_intraday" in pb.REQUIRES_RELEASE
    assert publish_mod.ROW_GATES["fx.price_intraday"] is gates.check_fx_intraday_row
    rows = _anchor_rows(ab, contracts)
    release = _release_for(ab, contracts, tmp_path, "rel-1",
                           available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    rows = [r if r.release_id == "rel-1" else dataclasses.replace(r, release_id="rel-1")
            for r in rows if r.release_id == "rel-1"]
    pub_at = datetime(2026, 11, 1, 8, 0, tzinfo=TZ8)
    spec = publish_mod.BatchSpec(
        batch_id="d6d-x", dataset="fx.price_intraday", object_name="fx.price_intraday",
        schema_version="v1", rows=rows, published_at=pub_at)
    with pytest.raises(pb.PublishError) as exc:
        pb.publish_parquet_batch(spec, tmp_path / "noref")
    assert exc.value.code == "RELEASE_REF_MISSING"
    other = _release_for(ab, contracts, tmp_path, "rel-other",
                         available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    other_batch = pb.publish_parquet_batch(
        publish_mod.BatchSpec(batch_id="d6d-other-rel", dataset="core.release",
                              object_name="core.release", schema_version="v1",
                              rows=[other], published_at=pub_at), tmp_path / "nocover")
    with pytest.raises(pb.PublishError) as exc:
        pb.publish_parquet_batch(spec, tmp_path / "nocover", release_batches=[other_batch.path])
    assert exc.value.code == "RELEASE_COVERAGE_MISSING"

    pub = oa.publish_onoffshore_archive_batches(
        tmp_path / "ok", batch_prefix="d6d-pub", releases=[release], quote_rows=rows,
        published_at=pub_at)
    assert [p.name for p in pub.batch_dirs] == ["d6d-pub-release", "d6d-pub-intraday"]
    assert pub.release_manifest.row_count == 1 and pub.intraday_manifest.row_count == 2
    manifest = pb.read_manifest(pub.intraday_manifest.path)
    assert manifest.object_name == "fx.price_intraday" and manifest.schema_version == "v1"
    raw_rows = pb.read_rows(pub.intraday_manifest.path)
    assert len(raw_rows) == 2
    assert set(raw_rows[0]) == set(expected_cols)
    assert "spread_pips" not in raw_rows[0] and "spread_rate" not in raw_rows[0]
    first = raw_rows[0]
    loaded = pb.load_batch(pub.intraday_manifest.path)
    assert set(loaded.releases) == {"rel-1"}
    assert first["quote_direction"] == "cny_per_usd" and first["status"] == "reported"


def test_d6d_publish_onoffshore_archive_batches_fail_closed(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    publish_mod = _mod("publish")
    release = _release_for(ab, contracts, tmp_path, "rel-1",
                           available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    rows = [r for r in _anchor_rows(ab, contracts) if r.release_id == "rel-1"]
    pub_at = datetime(2026, 11, 1, 8, 0, tzinfo=TZ8)
    for bad_prefix in (".staging-x", "", "a/b", "  "):
        with _expect("ADAPTER_VALUE_INVALID"):
            oa.publish_onoffshore_archive_batches(
                tmp_path / "bad", batch_prefix=bad_prefix, releases=[release],
                quote_rows=rows, published_at=pub_at)
    with _expect("ADAPTER_RELEASE_INVALID"):
        oa.publish_onoffshore_archive_batches(
            tmp_path / "bad2", batch_prefix="d6d-bad", releases=[release],
            quote_rows=rows, published_at=datetime(2026, 11, 1, 8, 0))
    with _expect("ADAPTER_VALUE_INVALID"):
        oa.publish_onoffshore_archive_batches(
            tmp_path / "bad3", batch_prefix="d6d-bad", releases=[], quote_rows=rows,
            published_at=pub_at)
    with _expect("ADAPTER_VALUE_INVALID"):
        oa.publish_onoffshore_archive_batches(
            tmp_path / "bad4", batch_prefix="d6d-bad", releases=[release], quote_rows=[],
            published_at=pub_at)
    oa.publish_onoffshore_archive_batches(
        tmp_path / "ok", batch_prefix="d6d-pub", releases=[release], quote_rows=rows,
        published_at=pub_at)
    with pytest.raises(publish_mod.PublishError) as exc:
        oa.publish_onoffshore_archive_batches(
            tmp_path / "ok", batch_prefix="d6d-pub", releases=[release], quote_rows=rows,
            published_at=pub_at)
    assert exc.value.code == "BATCH_EXISTS"


# --------------------------------------------------------------------------- #
# 7. 只读视图：加载、选版与严格同刻
# --------------------------------------------------------------------------- #
def _publish_store(tmp_path, ab, contracts, oa, releases_rows, *, prefix="d6d-s",
                   out_name="batches", published_at=None):
    """releases_rows: list of (release_name, available_at, [rows]) -> (pub, store)."""
    pub_at = published_at or datetime(2026, 11, 1, 8, 0, tzinfo=TZ8)
    releases = []
    all_rows = []
    for name, available_at, rows in releases_rows:
        releases.append(_release_for(ab, contracts, tmp_path, name, available_at=available_at))
        all_rows.extend(dataclasses.replace(row, release_id=name) for row in rows)
    pub = oa.publish_onoffshore_archive_batches(
        tmp_path / out_name, batch_prefix=prefix, releases=releases, quote_rows=all_rows,
        published_at=pub_at)
    store = oa.OnOffshoreSpreadStore()
    store.load([pub.intraday_manifest.path])
    return pub, store


def test_d6d_store_load_batch_ref_isolation_and_conflict_fail_closed(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    view = _mod("view")
    on = _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
            "Asia/Shanghai", 7.1200, venue="CFETS")
    off = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
             "Asia/Hong_Kong", 7.1265, venue="HK")
    pub, store = _publish_store(
        tmp_path / "a", ab, contracts, oa,
        [("rel-a", datetime(2026, 10, 30, 20, 0, tzinfo=TZ8), [on, off])], out_name="b1")
    as_of = datetime(2026, 11, 1, 0, 0, tzinfo=TZ8)
    assert store.count() == {"quotes": 2, "releases": 1}
    assert store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC), as_of=as_of).spread_pips == pytest.approx(65.0)
    refs = view.register_batches([pub.intraday_manifest.path])
    ref_store = oa.OnOffshoreSpreadStore()
    assert ref_store.load(list(refs), batch_dirs=[pub.intraday_manifest.path]) == 2
    assert ref_store.registry == refs
    assert ref_store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC), as_of=as_of).spread_pips == pytest.approx(65.0)

    with _expect("ADAPTER_VALUE_INVALID"):
        oa.OnOffshoreSpreadStore().load([])
    with _expect("ADAPTER_VALUE_INVALID"):
        oa.OnOffshoreSpreadStore().load([pub.intraday_manifest.path], batch_dirs=[pub.intraday_manifest.path])
    with pytest.raises(Exception) as exc:
        oa.OnOffshoreSpreadStore().load([pub.release_manifest.path])
    assert exc.value.code == "ADAPTER_BASIS_MISMATCH"
    bad_hash = [dataclasses.replace(refs[0], manifest_sha256="0" * 64)]
    with _expect("ADAPTER_RAW_HASH_MISMATCH"):
        oa.OnOffshoreSpreadStore().load(bad_hash, batch_dirs=[pub.intraday_manifest.path])
    bad_id = [dataclasses.replace(refs[0], batch_id="other")]
    with _expect("ADAPTER_VALUE_INVALID"):
        oa.OnOffshoreSpreadStore().load(bad_id, batch_dirs=[pub.intraday_manifest.path])
    bad_dataset = [dataclasses.replace(refs[0], dataset="fx.price_month_end")]
    with pytest.raises(Exception) as exc:
        oa.OnOffshoreSpreadStore().load(bad_dataset, batch_dirs=[pub.intraday_manifest.path])
    assert exc.value.code == "ADAPTER_BASIS_MISMATCH"

    # 跨批 release_id 冲突（同 release_id 不同 vintage）
    release_a = _release_for(ab, contracts, tmp_path / "c1", "rel-a",
                             available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    release_b = dataclasses.replace(release_a, source_vintage="另一版本文案")
    pub1 = oa.publish_onoffshore_archive_batches(
        tmp_path / "c1b", batch_prefix="d6d-c1", releases=[release_a],
        quote_rows=[dataclasses.replace(on, release_id="rel-a"), dataclasses.replace(off, release_id="rel-a")],
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    pub2 = oa.publish_onoffshore_archive_batches(
        tmp_path / "c2b", batch_prefix="d6d-c2", releases=[release_b],
        quote_rows=[dataclasses.replace(on, release_id="rel-a"), dataclasses.replace(off, release_id="rel-a")],
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        oa.OnOffshoreSpreadStore().load([pub1.intraday_manifest.path, pub2.intraday_manifest.path])

    # 跨批业务键载荷冲突（同 (series, instant, release_id) 不同报价）
    pub_ok, good_store = _publish_store(
        tmp_path / "d1", ab, contracts, oa,
        [("rel-a", datetime(2026, 10, 30, 20, 0, tzinfo=TZ8), [on, off])], out_name="b1")
    different = dataclasses.replace(off, value=7.1300, quote_timezone="Asia/Hong_Kong")
    pub_conflict, _ = _publish_store(
        tmp_path / "d2", ab, contracts, oa,
        [("rel-a", datetime(2026, 10, 30, 20, 0, tzinfo=TZ8), [on, different])], prefix="d6d-s2", out_name="b2")
    before = good_store.count()
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        good_store.load([pub_ok.intraday_manifest.path, pub_conflict.intraday_manifest.path])
    assert good_store.count() == before
    assert len(good_store.registry) == 1
    assert good_store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC), as_of=as_of).spread_pips == pytest.approx(65.0)


def test_d6d_store_strict_simultaneous_pairing_no_cross_time_day_or_month_stitching(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    rows = [
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1200),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8), "Asia/Hong_Kong", 7.1265),
        # 10-29 仅 16:30 在岸单侧
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 29, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1250),
        # 10-30 16:30 CST 在岸 / 17:00 HKT 离岸错位双侧（相差 30 分钟）
        _q(contracts, "fx.usd_cny", datetime(2026, 10, 30, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1210),
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 30, 17, 0, tzinfo=TZ8), "Asia/Hong_Kong", 7.1290),
        # 10-31 仅离岸单侧；跨月 11-02 仅在岸单侧
        _q(contracts, "fx.usd_cnh", datetime(2026, 10, 31, 16, 30, tzinfo=TZ8), "Asia/Hong_Kong", 7.1400),
        _q(contracts, "fx.usd_cny", datetime(2026, 11, 2, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1000),
    ]
    _, store = _publish_store(
        tmp_path / "w", ab, contracts, oa,
        [("rel-s", datetime(2026, 10, 31, 20, 0, tzinfo=TZ8), rows)], out_name="b")
    as_of = datetime(2026, 11, 5, 0, 0, tzinfo=TZ8)
    instant = datetime(2026, 10, 15, 8, 30, tzinfo=UTC)
    assert store.list_common_instants(as_of=as_of) == (instant,)
    assert store.spreads_in_window(as_of=as_of)[0].spread_pips == pytest.approx(65.0)
    for wrong in (datetime(2026, 10, 29, 8, 30, tzinfo=UTC),
                  datetime(2026, 10, 30, 8, 30, tzinfo=UTC),
                  datetime(2026, 10, 30, 9, 0, tzinfo=UTC),
                  datetime(2026, 10, 31, 8, 30, tzinfo=UTC),
                  datetime(2026, 11, 2, 8, 30, tzinfo=UTC)):
        with _expect("ADAPTER_BASIS_MISMATCH"):
            store.spread_at(wrong, as_of=as_of)
    assert store.spread_at(datetime(2026, 10, 15, 16, 30, tzinfo=TZ8), as_of=as_of).spread_pips == pytest.approx(65.0)
    assert store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC), as_of=as_of).spread_pips == pytest.approx(65.0)
    assert store.list_common_instants(
        as_of=as_of, start_utc=datetime(2026, 10, 16, tzinfo=UTC)) == ()
    assert store.spreads_in_window(
        as_of=as_of, start_utc=datetime(2026, 10, 15, tzinfo=UTC),
        end_utc=datetime(2026, 10, 16, tzinfo=UTC))[0].spread_pips == pytest.approx(65.0)
    with _expect("ADAPTER_VALUE_INVALID"):
        store.list_common_instants(as_of=as_of, start_utc=datetime(2026, 10, 16, tzinfo=UTC),
                                   end_utc=datetime(2026, 10, 15, tzinfo=UTC))
    with _expect("ADAPTER_VALUE_INVALID"):
        store.list_common_instants(as_of=as_of, start_utc=datetime(2026, 10, 15))
    with _expect("ADAPTER_VALUE_INVALID"):
        store.spread_at(datetime(2026, 10, 15, 8, 30), as_of=as_of)
    with _expect("ADAPTER_RELEASE_INVALID"):
        store.spread_at(instant, as_of=datetime(2026, 11, 5, 0, 0))


def test_d6d_store_as_of_versioning_same_available_at_ambiguous_and_withdrawn_no_resurrection(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    instant = datetime(2026, 10, 29, 9, 30, tzinfo=UTC)

    def on_row(ts, value, tzname="Asia/Shanghai"):
        return _q(contracts, "fx.usd_cny", ts, tzname, value)

    on_ts = datetime(2026, 10, 29, 17, 30, tzinfo=TZ8)
    sup_instant = datetime(2026, 10, 28, 8, 30, tzinfo=UTC)
    sup_ts_cn = datetime(2026, 10, 28, 16, 30, tzinfo=TZ8)
    releases_rows = [
        ("rel-on", datetime(2026, 10, 29, 18, 0, tzinfo=TZ8), [
            on_row(on_ts, 7.1200),
            on_row(sup_ts_cn, 7.1200),
        ]),
        ("rel-sup", datetime(2026, 10, 29, 19, 0, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", sup_ts_cn, "Asia/Hong_Kong", None, status="suppressed"),
        ]),
        ("rel-v1", datetime(2026, 10, 30, 8, 0, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 29, 9, 30, tzinfo=UTC), "UTC", 7.1265),
        ]),
        ("rel-v2", datetime(2026, 10, 30, 12, 0, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 29, 9, 30, tzinfo=UTC), "UTC", 7.1240),
        ]),
        ("rel-v3", datetime(2026, 10, 31, 8, 0, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 29, 9, 30, tzinfo=UTC), "UTC", None,
               status="withdrawn"),
        ]),
        ("rel-amb-a", datetime(2026, 10, 30, 13, 30, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 27, 8, 30, tzinfo=UTC), "UTC", 7.1250),
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 26, 8, 30, tzinfo=UTC), "UTC", 7.1210),
        ]),
        ("rel-amb-b", datetime(2026, 10, 30, 13, 30, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 27, 8, 30, tzinfo=UTC), "UTC", 7.1260),
            _q(contracts, "fx.usd_cnh", datetime(2026, 10, 26, 8, 30, tzinfo=UTC), "UTC", 7.1210),
        ]),
        ("rel-on-amb", datetime(2026, 10, 29, 18, 0, tzinfo=TZ8), [
            _q(contracts, "fx.usd_cny", datetime(2026, 10, 27, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1200),
            _q(contracts, "fx.usd_cny", datetime(2026, 10, 26, 16, 30, tzinfo=TZ8), "Asia/Shanghai", 7.1200),
        ]),
    ]
    _, store = _publish_store(tmp_path / "w", ab, contracts, oa, releases_rows, out_name="b")

    with _expect("ADAPTER_BASIS_MISMATCH"):
        store.spread_at(instant, as_of=datetime(2026, 10, 29, 19, 0, tzinfo=TZ8))
    first = store.spread_at(instant, as_of=datetime(2026, 10, 30, 9, 0, tzinfo=TZ8))
    assert first.spread_pips == pytest.approx(65.0) and first.offshore_release_id == "rel-v1"
    second = store.spread_at(instant, as_of=datetime(2026, 10, 30, 13, 0, tzinfo=TZ8))
    assert second.spread_pips == pytest.approx(40.0) and second.offshore_release_id == "rel-v2"
    with _expect("ADAPTER_VALUE_INVALID"):
        store.spread_at(instant, as_of=datetime(2026, 10, 31, 9, 0, tzinfo=TZ8))
    with _expect("ADAPTER_VALUE_INVALID"):
        store.spread_at(sup_instant, as_of=datetime(2026, 10, 30, 9, 0, tzinfo=TZ8))
    # 同 available_at 异载荷 -> AMBIGUOUS_RECORD；同载荷不冲突
    amb_instant = datetime(2026, 10, 27, 8, 30, tzinfo=UTC)
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        store.spread_at(amb_instant, as_of=datetime(2026, 10, 30, 14, 0, tzinfo=TZ8))
    same_instant = datetime(2026, 10, 26, 8, 30, tzinfo=UTC)
    same = store.spread_at(same_instant, as_of=datetime(2026, 10, 30, 14, 0, tzinfo=TZ8))
    assert same.spread_pips == pytest.approx(10.0)


def test_d6d_e2e_2026_10_reuters_cfets_simultaneous_spread_archive_to_store(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    lines = ["series_id,quote_timestamp,quote_timezone,quote_direction,value,venue\n"]
    for row in [
        ("fx.usd_cny", "2026-10-15T16:30:00+08:00", "Asia/Shanghai", "cny_per_usd", "7.1200", "CFETS"),
        ("fx.usd_cnh", "2026-10-15T16:30:00+08:00", "Asia/Hong_Kong", "cny_per_usd", "7.1265", "HK"),
        ("fx.usd_cny", "2026-10-22T17:30:00+08:00", "Asia/Shanghai", "cny_per_usd", "7.1320", "CFETS"),
        ("fx.usd_cnh", "2026-10-22T09:30:00Z", "UTC", "cny_per_usd", "7.1240", "HK"),
        ("fx.usd_cny", "2026-10-29T16:30:00+08:00", "Asia/Shanghai", "cny_per_usd", "7.1250", "CFETS"),
        ("fx.usd_cnh", "2026-10-29T16:30:00+08:00", "Asia/Hong_Kong", "cny_per_usd", "7.1250", "HK"),
        ("fx.usd_cny", "2026-10-30T16:30:00+08:00", "Asia/Shanghai", "cny_per_usd", "7.1210", "CFETS"),
        ("fx.usd_cnh", "2026-10-30T17:00:00+08:00", "Asia/Hong_Kong", "cny_per_usd", "7.1290", "HK"),
    ]:
        lines.append(",".join(row) + "\n")
    text = "".join(lines)
    archive = tmp_path / "archives"
    path = _write(archive / "onoffshore_2026-10.csv", text)
    expected_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    art = ab.read_raw_artifact(
        path, raw_uri="archive://rmb-fx/2026-10/onoffshore/quotes.csv", media_type="text/csv",
        expected_raw_sha256=expected_sha, archive_root=archive)
    release = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id="rel-e2e", source_url=ONOFF_URL, source_vintage="路透/CFETS 同刻报价归档样式",
        source_timezone="Asia/Shanghai",
        published_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8),
        fetched_at=datetime(2026, 10, 30, 20, 30, tzinfo=TZ8))
    rows = oa.parse_onoffshore_quote_archive(
        art, release_id="rel-e2e", allowed_series=("fx.usd_cny", "fx.usd_cnh"), expected_month=OCT)
    assert len(rows) == 8
    sig = ab.compute_content_signature(rows)
    assert ab.dedup_decision({}, art.raw_sha256, sig) == ab.DEDUP_NEW
    pub = oa.publish_onoffshore_archive_batches(
        tmp_path / "batches", batch_prefix="d6d-e2e", releases=[release], quote_rows=rows,
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    store = oa.OnOffshoreSpreadStore()
    assert store.load([pub.intraday_manifest.path]) == 8
    as_of = datetime(2026, 11, 1, 0, 0, tzinfo=TZ8)
    assert store.list_common_instants(as_of=as_of) == (
        datetime(2026, 10, 15, 8, 30, tzinfo=UTC),
        datetime(2026, 10, 22, 9, 30, tzinfo=UTC),
        datetime(2026, 10, 29, 8, 30, tzinfo=UTC),
    )
    spreads = store.spreads_in_window(as_of=as_of)
    assert [round(s.spread_pips, 6) for s in spreads] == [65.0, -80.0, 0.0]
    assert spreads[0].spread_rate == pytest.approx(0.0065)
    assert spreads[1].spread_rate == pytest.approx(-0.0080)
    assert spreads[2].spread_rate == 0.0 and math.copysign(1.0, spreads[2].spread_pips) > 0
    assert all(s.formula == "usd_cnh - usd_cny" and s.unit == "pips" for s in spreads)
    # 10-30 错位收盘对被排除
    with _expect("ADAPTER_BASIS_MISMATCH"):
        store.spread_at(datetime(2026, 10, 30, 8, 30, tzinfo=UTC), as_of=as_of)
    with _expect("ADAPTER_BASIS_MISMATCH"):
        store.spread_at(datetime(2026, 10, 30, 9, 0, tzinfo=UTC), as_of=as_of)


def test_d6d_e2e_determinism_and_report_layer_zero_interference(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    rs = _mod("report_snapshot")

    def run(root: Path):
        path = _write(root / "archives" / "quotes.csv",
                      QUOTE_COLS +
                      "fx.usd_cny,2026-10-15T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"
                      "fx.usd_cnh,2026-10-15T16:30:00+08:00,Asia/Hong_Kong,cny_per_usd,7.1265,cny_per_usd,reported,HK\n"
                      "fx.usd_cny,2026-10-22T17:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1320,cny_per_usd,reported,CFETS\n"
                      "fx.usd_cnh,2026-10-22T09:30:00Z,UTC,cny_per_usd,7.1240,cny_per_usd,reported,HK\n")
        art = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/2026-10/onoffshore/quotes.csv",
                                   media_type="text/csv")
        release = ab.build_release_from_artifact(
            art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            release_id="rel-det", source_url=ONOFF_URL, source_vintage="同刻报价归档样式",
            source_timezone="Asia/Shanghai",
            published_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8),
            fetched_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
        rows = oa.parse_onoffshore_quote_archive(art, release_id="rel-det")
        pub = oa.publish_onoffshore_archive_batches(
            root / "batches", batch_prefix="d6d-det", releases=[release], quote_rows=rows,
            published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
        store = oa.OnOffshoreSpreadStore()
        store.load([pub.intraday_manifest.path])
        spreads = store.spreads_in_window(as_of=datetime(2026, 11, 1, 0, 0, tzinfo=TZ8))
        bdir = pub.intraday_manifest.path
        return {
            "parquet": (bdir / pub.intraday_manifest.data_file).read_bytes(),
            "manifest": (bdir / "manifest.json").read_bytes(),
            "spreads": spreads,
        }

    first = run(tmp_path / "a")
    second = run(tmp_path / "b")
    assert first["parquet"] == second["parquet"]
    assert first["manifest"] == second["manifest"]
    assert first["spreads"] == second["spreads"]
    src = Path(oa.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    imported += [alias.name for n in ast.walk(tree) if isinstance(n, ast.Import) for alias in n.names]
    assert not any("report_snapshot" in name or "renderer" in name for name in imported)
    table = rs.RELEASE_GATE_TABLE_V1
    assert isinstance(table, type(__import__("types").MappingProxyType({})))
    assert set(table) == {"flash", "official", "correction_notice"}
    assert table["official"].required_domains == ("fx", "safe")
    assert table["official"].optional_domains == ("yield_spread", "macro")


def test_d6d_raw_artifact_security_symlink_escape_and_private_uri_rejected(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    root = tmp_path / "archives"
    root.mkdir(parents=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside = _write(outside_dir / "quotes.csv",
                     QUOTE_COLS + "fx.usd_cny,2026-10-15T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.12,cny_per_usd,reported,CFETS\n")
    link = root / "escape.csv"
    os.symlink(outside, link)
    with _expect("ADAPTER_SYMLINK_ESCAPE"):
        ab.read_raw_artifact(link, raw_uri="archive://rmb-fx/2026-10/onoffshore/escape.csv",
                             media_type="text/csv", archive_root=root)
    good = _write(root / "quotes.csv",
                  QUOTE_COLS + "fx.usd_cny,2026-10-15T16:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"
                               "fx.usd_cnh,2026-10-15T16:30:00+08:00,Asia/Hong_Kong,cny_per_usd,7.1265,cny_per_usd,reported,HK\n")
    with _expect("ADAPTER_RAW_HASH_MISMATCH"):
        ab.read_raw_artifact(good, raw_uri="archive://rmb-fx/2026-10/onoffshore/quotes.csv",
                             media_type="text/csv", expected_raw_sha256="0" * 64)
    private_uri = "/" + "ho" + "me/" + "rmb-fx/quotes.csv"
    with _expect("ADAPTER_RAW_URI_INVALID"):
        ab.read_raw_artifact(good, raw_uri=private_uri, media_type="text/csv")
    bad_out = tmp_path / "no_batches"
    assert not bad_out.exists()
    art = ab.read_raw_artifact(good, raw_uri="archive://rmb-fx/2026-10/onoffshore/quotes.csv",
                               media_type="text/csv")
    release = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id="rel-sec", source_url=ONOFF_URL, source_vintage="同刻报价归档样式",
        source_timezone="Asia/Shanghai", published_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8),
        fetched_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    rows = oa.parse_onoffshore_quote_archive(art, release_id="rel-sec")
    pub = oa.publish_onoffshore_archive_batches(
        bad_out, batch_prefix="d6d-sec", releases=[release], quote_rows=rows,
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    store = oa.OnOffshoreSpreadStore()
    store.load([pub.intraday_manifest.path])
    result = store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC),
                             as_of=datetime(2026, 11, 1, 0, 0, tzinfo=TZ8))
    assert result.spread_pips == pytest.approx(65.0)


# --------------------------------------------------------------------------- #
# D7a · D6d 复审收口（DST 回拨 + 单次 load_batch）
# --------------------------------------------------------------------------- #
def test_d7a_check_fx_intraday_row_accepts_dst_fallback_both_offsets_and_rejects_invalid_offset(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    gates = _mod("gates")
    oa = _mod("onoffshore_adapter")
    instant = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    rows = []
    for offset_hours, series_id, value in (( -5, "fx.usd_cny", 7.1200), (-4, "fx.usd_cnh", 7.1265)):
        ts = datetime(2026, 11, 1, 1, 30, tzinfo=timezone(timedelta(hours=offset_hours)))
        row = contracts.FxPriceIntraday(
            series_id=series_id, sampled_at_utc=ts.astimezone(UTC), release_id="rel-dst",
            quote_timestamp=ts, quote_timezone="America/New_York",
            quote_direction=contracts.QuoteDirection.CNY_PER_USD, value=value,
            status=contracts.ObservationStatus.REPORTED, source_locator="unit:1")
        if offset_hours == -4:
            row = dataclasses.replace(
                row, sampled_at_utc=datetime(2026, 11, 1, 5, 30, tzinfo=UTC))
        assert gates.check_fx_intraday_row(row) is row
        rows.append(row)
    bad_ts = datetime(2026, 11, 1, 1, 30, tzinfo=timezone(timedelta(hours=-3)))
    bad = dataclasses.replace(
        rows[0], quote_timestamp=bad_ts, sampled_at_utc=bad_ts.astimezone(UTC))
    with pytest.raises(gates.GateError) as exc:
        gates.check_fx_intraday_row(bad)
    assert exc.value.code == "FIELD_INVALID"

    # 走通归档解析与发布路径（两个偏移作为同一序列两个不同瞬时）
    csv_text = (QUOTE_COLS +
                "fx.usd_cny,2026-11-01T01:30:00-05:00,America/New_York,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"
                "fx.usd_cny,2026-11-01T01:30:00-04:00,America/New_York,cny_per_usd,7.1300,cny_per_usd,reported,CFETS\n")
    art = _artifact(ab, csv_text, media_type="text/csv")
    parsed = oa.parse_onoffshore_quote_archive(art, release_id="rel-dst")
    assert len(parsed) == 2
    rel = _release_for(ab, contracts, tmp_path, "rel-dst",
                       available_at=datetime(2026, 11, 2, 9, 0, tzinfo=TZ8))
    pub = oa.publish_onoffshore_archive_batches(
        tmp_path / "b", batch_prefix="d7a-dst", releases=[rel],
        quote_rows=[dataclasses.replace(r, release_id="rel-dst") for r in parsed],
        published_at=datetime(2026, 11, 3, 9, 0, tzinfo=TZ8))
    store = oa.OnOffshoreSpreadStore()
    assert store.load([pub.intraday_manifest.path]) == 2
    assert store.count() == {"quotes": 2, "releases": 1}


def test_d7a_onoffshore_store_load_reads_each_batch_once_and_swaps_atomically(tmp_path, monkeypatch):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    oa = _mod("onoffshore_adapter")
    pub_at = datetime(2026, 11, 1, 8, 0, tzinfo=TZ8)
    on = _q(contracts, "fx.usd_cny", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
            "Asia/Shanghai", 7.1200, venue="CFETS")
    off = _q(contracts, "fx.usd_cnh", datetime(2026, 10, 15, 16, 30, tzinfo=TZ8),
             "Asia/Hong_Kong", 7.1265, venue="HK")
    rel_a = _release_for(ab, contracts, tmp_path / "r1", "rel-a",
                         available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    rel_b = _release_for(ab, contracts, tmp_path / "r2", "rel-b",
                         available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    pub_a = oa.publish_onoffshore_archive_batches(
        tmp_path / "a", batch_prefix="d7a-a1", releases=[rel_a],
        quote_rows=[dataclasses.replace(on, release_id="rel-a")],
        published_at=pub_at)
    # 第二批提供 offshore 报价
    pub_b = oa.publish_onoffshore_archive_batches(
        tmp_path / "b", batch_prefix="d7a-b1", releases=[rel_b],
        quote_rows=[dataclasses.replace(off, release_id="rel-b")],
        published_at=pub_at)
    real_load = oa.load_batch
    calls = {"n": 0}

    def counting(path):
        calls["n"] += 1
        return real_load(path)

    monkeypatch.setattr(oa, "load_batch", counting)
    store = oa.OnOffshoreSpreadStore()
    assert store.load([pub_a.intraday_manifest.path, pub_b.intraday_manifest.path]) == 2
    assert calls["n"] == 2
    before_registry = store.registry
    before_count = store.count()
    assert before_count == {"quotes": 2, "releases": 2}
    # 失败加载不污染旧状态与 registry
    calls["n"] = 0
    with _expect("ADAPTER_BASIS_MISMATCH"):
        store.load([pub_a.intraday_manifest.path, pub_a.release_manifest.path])
    assert calls["n"] == 2
    assert store.registry == before_registry
    assert store.count() == before_count
    assert store.spread_at(datetime(2026, 10, 15, 8, 30, tzinfo=UTC),
                           as_of=datetime(2026, 11, 1, 0, 0, tzinfo=TZ8)).spread_pips == pytest.approx(65.0)
