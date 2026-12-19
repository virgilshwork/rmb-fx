"""Phase 1b 宏观与 10Y 利差离线适配器（Task D6c）纯离线测试。

全部用例命名 ``test_d6c_*``；模块顶层仅导入标准库与 ``pytest``，业务模块在测试体内
延迟导入（``_mod``），确保缺失 ``macro_adapter.py`` 时零 collection error、逐条精准 failed。
所有归档样例均在 ``tmp_path`` 现场生成，零外网调用。
"""
from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

TZ8 = timezone(timedelta(hours=8))
SEP = date(2026, 9, 1)
OCT = date(2026, 10, 1)
CST = TZ8
SAFE_URL = "https://www.safe.gov.cn/safe/2026/1116/2026-10.html"
CFETS_URL = "https://www.chinamoney.com.cn/chinese/bmkidxrud/"
FX_URL = "https://www.chinamoney.com.cn/chinese/bkccpr/"
CN10Y_URL = "https://yield.chinabond.com.cn/cbweb-mn/yield_main"
US10Y_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
NBS_URL = "https://www.stats.gov.cn/sj/zxfb/"
BOND_BASIS = "中债估值中心 2026 年银行间债市交易日历"
UST_BASIS = "US Treasury and SIFMA 2026 bond market calendar"
CNY_BASIS = "16:30 CST closing"
CNH_BASIS = "17:00 HKT closing"
CAL_BASIS = "CFETS 官方交易日历 2026 银行间市场公告版"
SAFE_BASIS = "1 亿元 = 100 百万 CNY"
CB_ITEMS = ("goods", "services", "direct_investment", "portfolio_investment")


def _mod(name: str):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _artifact(ab, content: bytes | str, *, uri: str = "archive://rmb-fx/macro/doc",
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


SERIES_COLUMNS = (
    "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,"
    "provider,definition,tenor,source_series_code\n"
)


def _series_row(series_id: str, *, frequency: str = "M", measure: str = "yoy_pct",
                unit: str = "pct", sa: str = "NSA", tenor: str = "", source: str = ""):
    contracts = _mod("contracts")
    return contracts.MacroSeries(
        series_id=series_id, label_zh="样式指标", economy="CN", theme="price",
        frequency=contracts.Frequency(frequency), measure=contracts.Measure(measure),
        unit=contracts.Unit(unit), seasonal_adjustment=contracts.SeasonalAdjustment(sa),
        provider="NBS 归档样式", definition="行内 2026-10 归档样式",
        tenor=tenor or None, source_series_code=source or None,
    )


def _series_csv(rows: list[tuple]) -> str:
    out = [SERIES_COLUMNS]
    for row in rows:
        out.append(",".join(row) + "\n")
    return "".join(out)


def _obs(series_id: str, start: date, end: date, value, *, rid: str, status: str = "reported",
         observation_date: date | None = None, locator: str = "unit:1"):
    contracts = _mod("contracts")
    return contracts.MacroObservation(
        series_id=series_id, period_start=start, period_end=end, release_id=rid,
        status=contracts.ObservationStatus(status), source_locator=locator,
        value=value, observation_date=observation_date,
    )


def _monthly_obs(series_id: str, month: date, value, *, rid: str, status: str = "reported"):
    if month.month == 12:
        end = date(month.year, 12, 31)
    else:
        import calendar as _c
        end = date(month.year, month.month, _c.monthrange(month.year, month.month)[1])
    return _obs(series_id, month, end, value, rid=rid, status=status)


# --------------------------------------------------------------------------- #
# 1. macro.series 解析
# --------------------------------------------------------------------------- #
def test_d6c_parse_macro_series_csv_and_json_roundtrip():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    gates = _mod("gates")
    contracts = _mod("contracts")
    csv_text = _series_csv([
        ("cn_cpi_yoy", "居民消费价格", "CN", "price", "M", "yoy_pct", "pct", "NSA", "NBS", "行内样式", "", ""),
        ("cn_pmi", "制造业 PMI", "CN", "activity", "M", "level", "index_pt", "SA", "NBS", "行内样式", "", "PMI"),
        ("cn_policy_rate", "政策利率", "CN", "policy", "E", "level", "pct", "NSA", "PBoC", "行内样式", "7d", ""),
        ("us_10y_daily", "美债 10Y", "US", "rate", "D", "level", "pct", "NSA", "UST", "行内样式", "10y", ""),
        ("cn_gdp_yoy", "GDP 同比", "CN", "growth", "Q", "yoy_pct", "pct", "NSA", "NBS", "行内样式", "", ""),
    ])
    rows = ma.parse_macro_series_archive(_artifact(ab, csv_text, media_type="text/csv"))
    assert [r.series_id for r in rows] == ["cn_cpi_yoy", "cn_gdp_yoy", "cn_pmi",
                                           "cn_policy_rate", "us_10y_daily"]
    by_id = {r.series_id: r for r in rows}
    assert by_id["cn_cpi_yoy"].tenor is None and by_id["cn_cpi_yoy"].source_series_code is None
    assert by_id["cn_pmi"].source_series_code == "PMI" and by_id["cn_pmi"].tenor is None
    assert by_id["cn_policy_rate"].frequency is contracts.Frequency.E
    assert by_id["us_10y_daily"].frequency is contracts.Frequency.D
    assert by_id["cn_gdp_yoy"].frequency is contracts.Frequency.Q
    for row in rows:
        assert gates.check_macro_series_row(row) is row

    json_rows = {"records": [
        {"series_id": "cn_cpi_yoy", "label_zh": "居民消费价格", "economy": "CN", "theme": "price",
         "frequency": "M", "measure": "yoy_pct", "unit": "pct", "seasonal_adjustment": "NSA",
         "provider": "NBS", "definition": "行内样式", "tenor": "  ", "source_series_code": None},
    ]}
    jrows = ma.parse_macro_series_archive(
        _artifact(ab, json.dumps(json_rows), media_type="application/json"))
    assert len(jrows) == 1 and jrows[0].tenor is None and jrows[0].source_series_code is None
    list_rows = ma.parse_macro_series_archive(
        _artifact(ab, json.dumps([{"series_id": "cn_pmi", "label_zh": "PMI", "economy": "CN",
                                   "theme": "activity", "frequency": "M", "measure": "level",
                                   "unit": "index_pt", "seasonal_adjustment": "SA",
                                   "provider": "NBS", "definition": "行内样式"}]),
                  media_type="application/json"))
    assert list_rows[0].series_id == "cn_pmi" and list_rows[0].tenor is None


def test_d6c_parse_macro_series_fail_closed_enums_keys_and_duplicates():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")

    def parse_body(body: str):
        return ma.parse_macro_series_archive(
            _artifact(ab, SERIES_COLUMNS + body, media_type="text/csv"))

    base_row = "cn_cpi_yoy,居民消费价格,CN,price,M,yoy_pct,pct,NSA,NBS,行内样式,,\n"
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse_body(base_row.replace(",M,yoy_pct,", ",Z,yoy_pct,"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse_body(base_row.replace(",yoy_pct,", ",unknown_measure,"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse_body(base_row.replace(",pct,", ",barrels,"))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse_body(base_row.replace(",NSA,", ",weird,"))
    with _expect("ADAPTER_VALUE_INVALID"):
        parse_body(base_row.replace("居民消费价格", "", 1))
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse_body(base_row + base_row)
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_macro_series_archive(
            _artifact(ab, "series_id,series_id\nx,x\n", media_type="text/csv"))
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_macro_series_archive(
            _artifact(ab, SERIES_COLUMNS, media_type="text/csv"))
    good = {"series_id": "cn_cpi_yoy", "label_zh": "CPI", "economy": "CN", "theme": "price",
            "frequency": "M", "measure": "yoy_pct", "unit": "pct", "seasonal_adjustment": "NSA",
            "provider": "NBS", "definition": "行内样式"}
    bad = {k: v for k, v in good.items() if k != "unit"}
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_macro_series_archive(
            _artifact(ab, json.dumps([good, bad]), media_type="application/json"))
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        ma.parse_macro_series_archive(
            _artifact(ab, "<xml/>", media_type="application/xml"))


# --------------------------------------------------------------------------- #
# 2. macro.observation 解析
# --------------------------------------------------------------------------- #
OBS_COLUMNS = (
    "series_id,period_start,period_end,observation_date,status,value,unit,"
    "pp_change,mom_pct,spread_bp,prior_value\n"
)


def test_d6c_parse_macro_observation_m_q_e_and_jan_feb_combined():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    gates = _mod("gates")
    contracts = _mod("contracts")
    catalog = {
        "m.series": _series_row("m.series", frequency="M", measure="yoy_pct", unit="pct"),
        "q.series": _series_row("q.series", frequency="Q", measure="yoy_pct", unit="pct"),
        "e.series": _series_row("e.series", frequency="E", measure="level", unit="pct"),
        "d.series": _series_row("d.series", frequency="D", measure="level", unit="pct"),
    }
    csv_text = (
        OBS_COLUMNS +
        "m.series,2026-10-01,2026-10-31,,reported,0.40,pct,0.2,0.1,-999,0.30\n"
        "\n"
        "m.series,2026-02-01,2026-02-28,,reported,0.80,pct,,,,\n"
        "m.series,2026-01-01,2026-02-28,,reported,0.90,pct,,,,\n"
        "m.series,2024-01-01,2024-02-29,,reported,0.70,pct,,,,\n"
        "m.series,2026-09-01,2026-09-30,,REPORTED,-0.0,pct,,,,\n"
        "q.series,2026-07-01,2026-09-30,,reported,4.80,pct,,,,\n"
        "e.series,2026-08-15,2026-08-15,2026-08-15,reported,1.40,pct,,,,\n"
        "d.series,2026-10-29,2026-10-29,2026-10-29,reported,2.15,pct,,,,\n"
        "m.series,2026-08-01,2026-08-31,,suppressed,,pct,,,,\n"
    )
    rows = ma.parse_macro_observation_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-m", series_catalog=catalog)
    by_key = {(r.series_id, r.period_start, r.period_end): r for r in rows}
    oct_row = by_key[("m.series", date(2026, 10, 1), date(2026, 10, 31))]
    assert oct_row.value == 0.40 and oct_row.observation_date is None
    assert by_key[("m.series", date(2026, 2, 1), date(2026, 2, 28))].value == 0.80
    assert by_key[("m.series", date(2026, 1, 1), date(2026, 2, 28))].value == 0.90
    assert by_key[("m.series", date(2024, 1, 1), date(2024, 2, 29))].value == 0.70
    sep_row = by_key[("m.series", date(2026, 9, 1), date(2026, 9, 30))]
    assert sep_row.value == 0.0 and str(sep_row.value) == "0.0"
    assert by_key[("q.series", date(2026, 7, 1), date(2026, 9, 30))].value == 4.80
    assert by_key[("e.series", date(2026, 8, 15), date(2026, 8, 15))].value == 1.40
    assert by_key[("d.series", date(2026, 10, 29), date(2026, 10, 29))].value == 2.15
    sup = by_key[("m.series", date(2026, 8, 1), date(2026, 8, 31))]
    assert sup.status is contracts.ObservationStatus.SUPPRESSED and sup.value is None
    assert oct_row.source_locator == "csv:row=2"
    assert sep_row.source_locator == "csv:row=7"
    field_names = [f.name for f in __import__("dataclasses").fields(oct_row)]
    assert field_names == ["series_id", "period_start", "period_end", "release_id",
                           "status", "source_locator", "value", "observation_date"]
    assert "pp_change" not in field_names and "spread_bp" not in field_names
    for row in rows:
        assert gates.check_macro_observation_row(row) is row

    json_rows = {"records": [
        {"series_id": "m.series", "period_start": "2026-10-01", "period_end": "2026-10-31",
         "value": "0.40", "unit": "pct", "status": "reported", "pp_change": 0.2},
    ]}
    jrows = ma.parse_macro_observation_archive(
        _artifact(ab, json.dumps(json_rows), media_type="application/json"),
        release_id="rel-m", series_catalog=[catalog["m.series"]])
    assert len(jrows) == 1 and jrows[0].value == 0.40
    assert jrows[0].source_locator == "json:records[0]"


def test_d6c_parse_macro_observation_fail_closed_frequency_unit_status_and_duplicates():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    catalog = {
        "m.series": _series_row("m.series", frequency="M", measure="yoy_pct", unit="pct"),
        "q.series": _series_row("q.series", frequency="Q", measure="yoy_pct", unit="pct"),
        "e.series": _series_row("e.series", frequency="E", measure="level", unit="pct"),
        "d.series": _series_row("d.series", frequency="D", measure="level", unit="pct"),
    }

    def parse(body: str, **kw):
        return ma.parse_macro_observation_archive(
            _artifact(ab, OBS_COLUMNS + body, media_type="text/csv"),
            release_id="rel-m", series_catalog=catalog, **kw)

    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("unknown.series,2026-10-01,2026-10-31,,reported,1,pct,,,,\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("m.series,2026-10-01,2026-10-15,,reported,1,pct,,,,\n")  # M 给半月
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("q.series,2026-10-01,2026-10-31,,reported,1,pct,,,,\n")  # Q 给单月
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("e.series,2026-10-01,2026-10-31,,reported,1,pct,,,,\n")  # E 给跨日
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("d.series,2026-10-29,2026-10-29,,reported,1,pct,,,,\n")  # D 缺 observation_date
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("m.series,2026-10-01,2026-10-31,,reported,1,bp,,,,\n")  # 单位不符
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("m.series,2026-10-01,2026-10-31,,reported,1,亿元,,,,\n")  # 不在白名单
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("m.series,2026-10-31,2026-10-01,,reported,1,pct,,,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("m.series,2026-10-01,2026-10-31,2026-11-05,reported,1,pct,,,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("m.series,2026-10-01,2026-10-31,,reported,,pct,,,,\n")
    for bad in ("NaN", "Inf", "true", "1e309"):
        with _expect("ADAPTER_VALUE_INVALID"):
            parse(f"m.series,2026-10-01,2026-10-31,,reported,{bad},pct,,,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("m.series,2026-10-01,2026-10-31,,suppressed,1.0,pct,,,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("m.series,2026-10-01,2026-10-31,,withdrawn,1.0,pct,,,,\n")
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse("m.series,2026-10-01,2026-10-31,,reported,1,pct,,,,\n"
              "m.series,2026-10-01,2026-10-31,,reported,2,pct,,,,\n")
    good = {"series_id": "m.series", "period_start": "2026-10-01", "period_end": "2026-10-31",
            "value": 0.4, "unit": "pct"}
    bad = {k: v for k, v in good.items() if k != "value"}
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_macro_observation_archive(
            _artifact(ab, json.dumps([good, bad]), media_type="application/json"),
            release_id="rel-m", series_catalog=catalog)


# --------------------------------------------------------------------------- #
# 3. 10Y 日频收益率与债市交易日历
# --------------------------------------------------------------------------- #
YIELD_COLUMNS = "series_id,observation_date,value,unit,status,spread_bp,change_bp\n"


def test_d6c_parse_yield_daily_csv_and_json_strict_triple_equality_and_unit_gate():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    gates = _mod("gates")
    csv_text = (
        YIELD_COLUMNS +
        "yield.cn_10y,2026-10-29,2.1500,pct,reported,-999,-1\n"
        "\n"
        "yield.us_10y,2026-10-29,4.2800,%,reported,-999,-1\n"
        "yield.cn_10y,2026-10-30,2.2000,  PERCENT  ,reported,,\n"
        "yield.us_10y,2026-10-30,,pct,withdrawn,,\n"
    )
    rows = ma.parse_yield_daily_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-y")
    by_key = {(r.series_id, r.observation_date): r for r in rows}
    cn = by_key[("yield.cn_10y", date(2026, 10, 29))]
    assert cn.period_start == cn.period_end == cn.observation_date == date(2026, 10, 29)
    assert cn.value == 2.15 and cn.source_locator == "csv:row=2"
    assert by_key[("yield.us_10y", date(2026, 10, 29))].source_locator == "csv:row=4"
    assert by_key[("yield.cn_10y", date(2026, 10, 30))].value == 2.20
    wd = by_key[("yield.us_10y", date(2026, 10, 30))]
    assert wd.status.value == "withdrawn" and wd.value is None
    field_names = [f.name for f in __import__("dataclasses").fields(cn)]
    assert "spread_bp" not in field_names and len(field_names) == 8
    for row in rows:
        assert gates.check_macro_observation_row(row) is row

    json_rows = {"records": [
        {"series_id": "yield.cn_10y", "observation_date": "2026-10-29", "value": 2.15,
         "status": "reported", "spread_bp": 123.0},
    ]}
    jrows = ma.parse_yield_daily_archive(
        _artifact(ab, json.dumps(json_rows), media_type="application/json"),
        release_id="rel-y", default_unit="Percentage")
    assert len(jrows) == 1 and jrows[0].value == 2.15
    assert jrows[0].source_locator == "json:records[0]"


def test_d6c_parse_yield_daily_fail_closed_bp_decimal_non_daily_and_duplicates():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")

    def parse(body: str, **kw):
        return ma.parse_yield_daily_archive(
            _artifact(ab, YIELD_COLUMNS + body, media_type="text/csv"),
            release_id="rel-y", **kw)

    for bad_unit in ("bp", "bps", "decimal", "ratio", "亿元", ""):
        with _expect("ADAPTER_BASIS_MISMATCH"):
            parse(f"yield.cn_10y,2026-10-29,2.15,{bad_unit},reported,,\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        ma.parse_yield_daily_archive(
            _artifact(ab, "series_id,observation_date,value\n"
                          "yield.cn_10y,2026-10-29,2.15\n", media_type="text/csv"),
            release_id="rel-y")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        ma.parse_yield_daily_archive(
            _artifact(ab, "series_id,observation_date,value,unit,period_start,period_end\n"
                          "yield.cn_10y,2026-10-29,2.15,pct,2026-10-01,2026-10-31\n",
                      media_type="text/csv"), release_id="rel-y")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        ma.parse_yield_daily_archive(
            _artifact(ab, "series_id,observation_date,value,unit,period_start\n"
                          "yield.cn_10y,2026-10-29,2.15,pct,2026-10-01\n",
                      media_type="text/csv"), release_id="rel-y")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("yield.xx_10y,2026-10-29,2.15,pct,reported,,\n")
    for bad in ("2.15%", "NaN", "Inf", "true", "1e309"):
        with _expect("ADAPTER_VALUE_INVALID"):
            parse(f"yield.cn_10y,2026-10-29,{bad},pct,reported,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("yield.cn_10y,2026-10-29,2.15,pct,withdrawn,,\n")
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse("yield.cn_10y,2026-10-29,2.15,pct,reported,,\n"
              "yield.cn_10y,2026-10-29,2.16,pct,reported,,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.parse_yield_daily_archive(
            _artifact(ab, json.dumps([{"series_id": "yield.cn_10y",
                                       "observation_date": "2026-10-29",
                                       "value": 10 ** 400, "unit": "pct"}]),
                      media_type="application/json"), release_id="rel-y")


def test_d6c_parse_yield_calendar_csv_json_and_require_verifiable():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    gates = _mod("gates")
    cal_header = "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
    csv_text = (
        cal_header +
        f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
        f"cal-us-tsy-2026,yield.us_10y,2026-10-30,false,{UST_BASIS},2026-10-01,2026-10-31\n"
    )
    rows = ma.parse_yield_calendar_archive(
        _artifact(ab, csv_text, media_type="text/csv"), require_verifiable=True)
    assert len(rows) == 2
    assert [r.expected_value for r in rows] == [True, False]
    for entry in rows:
        assert gates.check_calendar_row(entry) is entry
    for bad_basis in ("calendar", "synthetic test calendar", "Fixture calendar", "  "):
        bad_csv = cal_header + (
            f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{bad_basis},2026-10-01,2026-10-31\n")
        if bad_basis.strip() == "":
            with _expect("ADAPTER_VALUE_INVALID"):
                ma.parse_yield_calendar_archive(
                    _artifact(ab, bad_csv, media_type="text/csv"), require_verifiable=True)
        else:
            with _expect("ADAPTER_BASIS_MISMATCH"):
                ma.parse_yield_calendar_archive(
                    _artifact(ab, bad_csv, media_type="text/csv"), require_verifiable=True)
    with _expect("ADAPTER_BASIS_MISMATCH"):
        ma.parse_yield_calendar_archive(
            _artifact(ab, cal_header + f"cal-cn-bond-2026,fx.usd_cny,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n",
                      media_type="text/csv"), require_verifiable=True)
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.parse_yield_calendar_archive(
            _artifact(ab, cal_header + f"cal-cn-bond-2026,yield.cn_10y,2026-11-05,true,{BOND_BASIS},2026-10-01,2026-10-31\n",
                      media_type="text/csv"), require_verifiable=True)
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        ma.parse_yield_calendar_archive(
            _artifact(ab, cal_header + f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
                      f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,false,{BOND_BASIS},2026-10-01,2026-10-31\n",
                      media_type="text/csv"), require_verifiable=True)
    payload = {"records": [
        {"calendar_version": "cal-cn-bond-2026", "series_id": "yield.cn_10y",
         "calendar_date": "2026-10-29", "expected_value": True, "basis": BOND_BASIS,
         "coverage_start": "2026-10-01", "coverage_end": "2026-10-31"},
    ]}
    jrows = ma.parse_yield_calendar_archive(
        _artifact(ab, json.dumps(payload), media_type="application/json"), require_verifiable=True)
    assert jrows[0].expected_value is True
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.parse_yield_calendar_archive(
            _artifact(ab, json.dumps({"records": [{**payload["records"][0],
                                                   "expected_value": "true"}]}),
                      media_type="application/json"))
    bad = {k: v for k, v in payload["records"][0].items() if k != "basis"}
    good = payload["records"][0]
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_yield_calendar_archive(
            _artifact(ab, json.dumps([good, bad]), media_type="application/json"))


# --------------------------------------------------------------------------- #
# 4. 去重与发布
# --------------------------------------------------------------------------- #
def test_d6c_macro_and_yield_dedup_new_duplicate_and_same_hash_conflict():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    series_art = _artifact(ab, _series_csv([
        ("cn_cpi_yoy", "居民消费价格", "CN", "price", "M", "yoy_pct", "pct", "NSA", "NBS", "行内样式", "", "")
    ]), media_type="text/csv")
    series_rows = ma.parse_macro_series_archive(series_art)
    sig_series = ab.compute_content_signature(series_rows)
    assert ab.dedup_decision({}, series_art.raw_sha256, sig_series) == ab.DEDUP_NEW
    existing = {series_art.raw_sha256: sig_series}
    assert ab.dedup_decision(existing, series_art.raw_sha256, sig_series) == ab.DEDUP_DUPLICATE

    obs_art = _artifact(ab, "series_id,observation_date,value,unit,status\n"
                            "yield.cn_10y,2026-10-29,2.1500,pct,reported\n",
                        media_type="text/csv", uri="archive://rmb-fx/yield/doc1")
    obs_rows = ma.parse_yield_daily_archive(obs_art, release_id="rel-a")
    sig_obs = ab.compute_content_signature(obs_rows)
    assert ab.dedup_decision({}, obs_art.raw_sha256, sig_obs) == ab.DEDUP_NEW
    existing = {obs_art.raw_sha256: sig_obs}
    reparsed = ma.parse_yield_daily_archive(obs_art, release_id="rel-b")
    assert ab.compute_content_signature(reparsed) == sig_obs
    assert ab.dedup_decision(existing, obs_art.raw_sha256, sig_obs) == ab.DEDUP_DUPLICATE
    changed_art = _artifact(ab, "series_id,observation_date,value,unit,status\n"
                                "yield.cn_10y,2026-10-29,2.1600,pct,reported\n",
                            media_type="text/csv", uri="archive://rmb-fx/yield/doc2")
    changed = ma.parse_yield_daily_archive(changed_art, release_id="rel-a")
    snapshot = dict(existing)
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        ab.dedup_decision(existing, obs_art.raw_sha256, ab.compute_content_signature(changed))
    assert existing == snapshot

    cal_art = _artifact(ab, "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                            f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n",
                        media_type="text/csv", uri="archive://rmb-fx/yield/cal")
    cal_rows = ma.parse_yield_calendar_archive(cal_art, require_verifiable=True)
    sig_cal = ab.compute_content_signature(cal_rows)
    assert ab.dedup_decision({}, cal_art.raw_sha256, sig_cal) == ab.DEDUP_NEW
    assert ab.dedup_decision({cal_art.raw_sha256: sig_cal}, cal_art.raw_sha256, sig_cal) == ab.DEDUP_DUPLICATE


def _release_for(ab, contracts, tmp_path, name, *, url=NBS_URL, text=None):
    path = _write(tmp_path / f"rel_{name}.txt", text or f"payload-{name}")
    artifact = ab.read_raw_artifact(
        path, raw_uri=f"archive://rmb-fx/rel/{name}.txt", media_type="text/plain")
    return ab.build_release_from_artifact(
        artifact, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=f"rel-{name}", source_url=url,
        source_vintage=f"归档样式 {name}", source_timezone="Asia/Shanghai",
        published_at=datetime(2026, 11, 10, 10, 0, tzinfo=TZ8),
        fetched_at=datetime(2026, 11, 10, 11, 0, tzinfo=TZ8))


def test_d6c_publish_macro_archive_batches_full_partial_and_fail_closed(tmp_path):
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    contracts = _mod("contracts")
    publish_mod = _mod("publish")
    parquet = _mod("parquet_batch")
    view = _mod("view")
    yield_spread = _mod("yield_spread")
    release = _release_for(ab, contracts, tmp_path, "base")
    series_rows = [_series_row("cn_cpi_yoy")]
    obs_rows = [_monthly_obs("cn_cpi_yoy", OCT, 0.40, rid="rel-base")]
    cal_rows = ma.parse_yield_calendar_archive(
        _artifact(ab, "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                      f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
                      f"cal-us-tsy-2026,yield.us_10y,2026-10-30,false,{UST_BASIS},2026-10-01,2026-10-31\n",
                  media_type="text/csv"), require_verifiable=True)
    pub_at = datetime(2026, 11, 11, 9, 0, tzinfo=TZ8)

    full = ma.publish_macro_archive_batches(
        tmp_path / "full", batch_prefix="d6c-pub", releases=[release], series_rows=series_rows,
        calendar_entries=cal_rows, observations=obs_rows, published_at=pub_at)
    assert [p.name for p in full.batch_dirs] == [
        "d6c-pub-release", "d6c-pub-series", "d6c-pub-calendar", "d6c-pub-observation"]
    assert full.release_manifest.row_count == 1 and full.series_manifest.row_count == 1
    assert full.calendar_manifest.row_count == 2 and full.observation_manifest.row_count == 1
    assert full.observation_manifest.release_batches[0]["batch_id"] == "d6c-pub-release"
    assert parquet.read_macro_series(full.series_manifest.path)[0].series_id == "cn_cpi_yoy"
    assert view.ViewStore().load([full.observation_manifest.path]) >= 1
    assert yield_spread.YieldSpreadStore().load(
        [full.calendar_manifest.path, full.observation_manifest.path]) >= 1
    with pytest.raises(Exception) as exc:
        view.ViewStore().load([full.series_manifest.path])
    assert exc.value.code == "VIEW_SCOPE_UNSUPPORTED"

    only_series = ma.publish_macro_archive_batches(
        tmp_path / "series", batch_prefix="d6c-s", series_rows=series_rows, published_at=pub_at)
    assert len(only_series.batch_dirs) == 1 and only_series.release_manifest is None
    only_cal = ma.publish_macro_archive_batches(
        tmp_path / "cal", batch_prefix="d6c-c", calendar_entries=cal_rows, published_at=pub_at)
    assert [p.name for p in only_cal.batch_dirs] == ["d6c-c-calendar"]
    revision = ma.publish_macro_archive_batches(
        tmp_path / "rev", batch_prefix="d6c-r", releases=[release], observations=obs_rows,
        published_at=pub_at)
    assert [p.name for p in revision.batch_dirs] == ["d6c-r-release", "d6c-r-observation"]

    with _expect("ADAPTER_VALUE_INVALID"):
        ma.publish_macro_archive_batches(tmp_path / "e0", batch_prefix="d6c-x",
                                         releases=[release], published_at=pub_at)
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.publish_macro_archive_batches(tmp_path / "e1", batch_prefix="d6c-x",
                                         observations=obs_rows, published_at=pub_at)
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.publish_macro_archive_batches(tmp_path / "e2", batch_prefix="../evil",
                                         series_rows=series_rows, published_at=pub_at)
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.publish_macro_archive_batches(tmp_path / "e3", batch_prefix=".staging-x",
                                         series_rows=series_rows, published_at=pub_at)
    with _expect("ADAPTER_RELEASE_INVALID"):
        ma.publish_macro_archive_batches(tmp_path / "e4", batch_prefix="d6c-x",
                                         series_rows=series_rows,
                                         published_at=datetime(2026, 11, 11, 9, 0))
    with _expect("ADAPTER_BASIS_MISMATCH"):
        ma.publish_macro_archive_batches(
            tmp_path / "e5", batch_prefix="d6c-x", releases=[release],
            series_rows=[_series_row("other.series")], observations=obs_rows, published_at=pub_at)
    with pytest.raises(publish_mod.PublishError) as excinfo:
        ma.publish_macro_archive_batches(
            tmp_path / "full", batch_prefix="d6c-pub", releases=[release],
            series_rows=series_rows, calendar_entries=cal_rows, observations=obs_rows,
            published_at=pub_at)
    assert excinfo.value.code == "BATCH_EXISTS"


# --------------------------------------------------------------------------- #
# 5. MonthlyReport / YieldSpreadStore 直连
# --------------------------------------------------------------------------- #
def _publish_and_load_view(tmp_path, ma, ab, contracts, *, series_rows, obs_specs):
    """obs_specs: list of (release_id, available_at, [obs...]) -> builds releases/observations."""
    releases = []
    observations = []
    for name, available_at, rows in obs_specs:
        path = _write(tmp_path / f"rel_{name}.txt", f"meta-{name}")
        art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/rel/{name}.txt",
                                   media_type="text/plain")
        releases.append(ab.build_release_from_artifact(
            art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            release_id=f"rel-{name}", source_url=NBS_URL,
            source_vintage=f"归档样式 {name}", source_timezone="Asia/Shanghai",
            published_at=available_at, fetched_at=available_at))
        observations.extend(rows)
    pub = ma.publish_macro_archive_batches(
        tmp_path / "m_batches", batch_prefix="d6c-m", releases=releases,
        series_rows=series_rows, observations=observations,
        published_at=datetime(2026, 11, 15, 9, 0, tzinfo=TZ8))
    view = _mod("view")
    store = view.ViewStore()
    store.load([pub.observation_manifest.path])
    return store, pub


def test_d6c_monthly_report_step_rate_jan_feb_combined_and_pp_change_via_adapter(tmp_path):
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    contracts = _mod("contracts")
    monthly = _mod("monthly")
    policy = _series_row("policy.rate.7d", frequency="E", measure="level", unit="pct")
    cpi = _series_row("cn_cpi_yoy", frequency="M", measure="yoy_pct", unit="pct")

    store_a, _ = _publish_and_load_view(tmp_path / "a", ma, ab, contracts, series_rows=[policy, cpi], obs_specs=[
        ("sep", datetime(2026, 9, 15, 10, 0, tzinfo=TZ8), [
            _obs("policy.rate.7d", date(2026, 9, 15), date(2026, 9, 15), 1.80, rid="rel-sep"),
        ]),
        ("feb", datetime(2026, 2, 28, 10, 0, tzinfo=TZ8), [
            _obs("cn_cpi_yoy", date(2026, 1, 1), date(2026, 1, 31), 0.50, rid="rel-feb"),
            _obs("cn_cpi_yoy", date(2026, 2, 1), date(2026, 2, 28), 0.80, rid="rel-feb"),
            _obs("cn_cpi_yoy", date(2026, 1, 1), date(2026, 2, 28), 0.90, rid="rel-feb"),
        ]),
        ("oct", datetime(2026, 10, 10, 10, 0, tzinfo=TZ8), [
            _obs("policy.rate.7d", date(2026, 10, 10), date(2026, 10, 10), 1.70, rid="rel-oct"),
            _obs("cn_cpi_yoy", date(2026, 9, 1), date(2026, 9, 30), 0.60, rid="rel-oct"),
            _obs("cn_cpi_yoy", date(2026, 10, 1), date(2026, 10, 31), 0.40, rid="rel-oct"),
        ]),
        ("oct-wd", datetime(2026, 10, 25, 10, 0, tzinfo=TZ8), [
            _obs("policy.rate.7d", date(2026, 10, 10), date(2026, 10, 10), None,
                 rid="rel-oct-wd", status="withdrawn"),
        ]),
    ])
    report = monthly.MonthlyReport(store_a)
    res = report.get_step_rate("policy.rate.7d", OCT)
    assert res.value == pytest.approx(1.80) and res.effective_date == date(2026, 9, 15)
    combined = report.get_jan_feb_combined("cn_cpi_yoy", date(2026, 2, 1))
    assert combined.value == pytest.approx(0.90)
    feb = report.get("cn_cpi_yoy", date(2026, 2, 1))
    assert feb.value == pytest.approx(0.80)
    pp = report.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert pp.pp_change == pytest.approx(-0.20) and pp.unit == "pp"

    store_b, _ = _publish_and_load_view(tmp_path / "b", ma, ab, contracts, series_rows=[policy], obs_specs=[
        ("sep", datetime(2026, 9, 15, 10, 0, tzinfo=TZ8), [
            _obs("policy.rate.7d", date(2026, 9, 15), date(2026, 9, 15), 1.80, rid="rel-sep")]),
        ("oct", datetime(2026, 10, 12, 10, 0, tzinfo=TZ8), [
            _obs("policy.rate.7d", date(2026, 10, 10), date(2026, 10, 10), None,
                 rid="rel-oct", status="suppressed")]),
    ])
    res_sp = monthly.MonthlyReport(store_b).get_step_rate("policy.rate.7d", OCT)
    assert res_sp.state == "suppressed" and res_sp.value is None
    assert res_sp.effective_date == date(2026, 10, 10)


def _publish_yield(tmp_path, ma, ab, contracts, *, cal_entries, obs_by_release):
    """obs_by_release: list of (name, available_at, [obs...]) -> (YieldSpreadStore, pub)."""
    releases = []
    observations = []
    for name, available_at, rows in obs_by_release:
        path = _write(tmp_path / f"rel_{name}.txt", f"yield-meta-{name}")
        art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/rel/{name}.txt",
                                   media_type="text/plain")
        releases.append(ab.build_release_from_artifact(
            art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            release_id=f"rel-{name}", source_url=CN10Y_URL,
            source_vintage=f"收益率归档样式 {name}", source_timezone="Asia/Shanghai",
            published_at=available_at, fetched_at=available_at))
        observations.extend(rows)
    pub = ma.publish_macro_archive_batches(
        tmp_path / "y_batches", batch_prefix="d6c-y", releases=releases,
        calendar_entries=cal_entries, observations=observations,
        published_at=datetime(2026, 11, 15, 9, 0, tzinfo=TZ8))
    yield_spread = _mod("yield_spread")
    store = yield_spread.YieldSpreadStore()
    store.load([pub.calendar_manifest.path, pub.observation_manifest.path])
    return store, pub


def _yield_cal(ab, ma):
    csv_text = ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-08-31,true,{BOND_BASIS},2026-08-01,2026-08-31\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-08-31,true,{UST_BASIS},2026-08-01,2026-08-31\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-09-29,true,{BOND_BASIS},2026-09-01,2026-09-30\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-09-30,true,{BOND_BASIS},2026-09-01,2026-09-30\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-10-28,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
                f"cal-cn-bond-2026,yield.cn_10y,2026-10-30,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-09-29,true,{UST_BASIS},2026-09-01,2026-09-30\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-09-30,true,{UST_BASIS},2026-09-01,2026-09-30\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-10-28,true,{UST_BASIS},2026-10-01,2026-10-31\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-10-29,true,{UST_BASIS},2026-10-01,2026-10-31\n"
                f"cal-us-tsy-2026,yield.us_10y,2026-10-30,false,{UST_BASIS},2026-10-01,2026-10-31\n")
    return ma.parse_yield_calendar_archive(
        _artifact(ab, csv_text, media_type="text/csv"), require_verifiable=True)


def test_d6c_yield_spread_positive_inverted_and_cross_zero_diff_no_pct(tmp_path):
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    contracts = _mod("contracts")
    cal = _yield_cal(ab, ma)
    # 正利差：CN 2.50 / US 2.00 -> +50.00 bp
    store_pos, _ = _publish_yield(tmp_path / "pos", ma, ab, contracts, cal_entries=cal, obs_by_release=[
        ("sep", datetime(2026, 9, 30, 20, 0, tzinfo=TZ8), [
            _obs("yield.cn_10y", date(2026, 9, 30), date(2026, 9, 30), 2.50, rid="rel-sep",
                 observation_date=date(2026, 9, 30)),
            _obs("yield.us_10y", date(2026, 9, 30), date(2026, 9, 30), 2.00, rid="rel-sep",
                 observation_date=date(2026, 9, 30)),
        ]),
    ])
    pos = store_pos.monthly_spread(SEP)
    assert pos["spread_status"] == "ok" and pos["spread_bp"] == pytest.approx(50.0)

    # 倒挂负利差 + 跨零两期差值（-213 - 50 = -263 bp），10-30 CN 有报价但 US 休市不跨日拼接
    store_inv, _ = _publish_yield(tmp_path / "inv", ma, ab, contracts, cal_entries=cal, obs_by_release=[
        ("aug", datetime(2026, 8, 31, 20, 0, tzinfo=TZ8), [
            _obs("yield.cn_10y", date(2026, 8, 31), date(2026, 8, 31), 2.50, rid="rel-aug",
                 observation_date=date(2026, 8, 31)),
            _obs("yield.us_10y", date(2026, 8, 31), date(2026, 8, 31), 2.00, rid="rel-aug",
                 observation_date=date(2026, 8, 31)),
        ]),
        ("oct", datetime(2026, 10, 30, 20, 0, tzinfo=TZ8), [
            _obs("yield.cn_10y", date(2026, 10, 29), date(2026, 10, 29), 2.15, rid="rel-oct",
                 observation_date=date(2026, 10, 29)),
            _obs("yield.cn_10y", date(2026, 10, 30), date(2026, 10, 30), 2.20, rid="rel-oct",
                 observation_date=date(2026, 10, 30)),
            _obs("yield.us_10y", date(2026, 10, 29), date(2026, 10, 29), 4.28, rid="rel-oct",
                 observation_date=date(2026, 10, 29)),
        ]),
    ])
    inv = store_inv.monthly_spread(OCT)
    assert inv["spread_status"] == "ok"
    assert inv["common_observation_date"] == "2026-10-29"
    assert inv["spread_bp"] == pytest.approx(-213.0)
    assert inv["cn_yield_pct"] == pytest.approx(2.15)
    change = store_inv.compute_spread_change(OCT, base_month=date(2026, 8, 1))
    assert change["change_status"] == "ok"
    assert change["spread_change_bp"] == pytest.approx(-263.0)


# --------------------------------------------------------------------------- #
# 6. 2026-10 official v1 第四章端到端
# --------------------------------------------------------------------------- #
def _fx_safe_base(root, ab, fa, sa, contracts, arch):
    def fx_rel_kwargs(rid, url, vintage, published_at, fetched_at):
        return dict(
            release_id=rid, source_url=url, source_vintage=vintage,
            source_timezone="Asia/Shanghai",
            availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            published_at=published_at, fetched_at=fetched_at)

    def safe_rel_kwargs(rid, vintage, published_date, fetched_at):
        return dict(
            release_id=rid, source_url=SAFE_URL, source_vintage=vintage,
            source_timezone="Asia/Shanghai",
            availability_basis=contracts.AvailabilityBasis.VERIFIED_DATE_ONLY,
            published_date=published_date, fetched_at=fetched_at)

    files = {
        "cfets_sep.txt": ("截至2026年9月30日，CFETS人民币汇率指数为103.20，较上月末上涨0.40%。\n",
                          "text/plain", "archive://rmb-fx/2026-09/cfets/cfets_2026-09.txt"),
        "cfets_oct.txt": ("As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% "
                          "from the end of the previous month.\n",
                          "text/plain", "archive://rmb-fx/2026-10/cfets/cfets_2026-10.txt"),
        "fx_sep.csv": ("series_id,observed_date,value,quote_direction,time_basis\n"
                       f"fx.usd_cny,2026-09-30,7.0500,cny_per_usd,{CNY_BASIS}\n"
                       f"fx.usd_cnh,2026-09-29,7.0600,cny_per_usd,{CNH_BASIS}\n",
                       "text/csv", "archive://rmb-fx/2026-09/fx/fx_2026-09.csv"),
        "fx_oct.csv": ("series_id,observed_date,value,quote_direction,time_basis\n"
                       f"fx.usd_cny,2026-10-30,7.1200,cny_per_usd,{CNY_BASIS}\n"
                       f"fx.usd_cnh,2026-10-29,7.1350,cny_per_usd,{CNH_BASIS}\n",
                       "text/csv", "archive://rmb-fx/2026-10/fx/fx_2026-10.csv"),
        "cal.csv": ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                    f"cal-cny-2026,fx.usd_cny,2026-09-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cny-2026,fx.usd_cny,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cnh-2026,fx.usd_cnh,2026-09-29,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cnh-2026,fx.usd_cnh,2026-10-29,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cnh-2026,fx.usd_cnh,2026-10-30,false,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cfets-2026,cfets.rmb_index,2026-09-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
                    f"cal-cfets-2026,cfets.rmb_index,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n",
                    "text/csv", "archive://rmb-fx/2026/calendar/calendar_2026.csv"),
        "cb_sep.csv": ("period_month,item,scope,currency,original_unit,income,expenditure\n"
                       "2026-09,goods,customer,CNY,亿元,22500,19200\n"
                       "2026-09,services,customer,CNY,亿元,3000,3800\n"
                       "2026-09,direct_investment,customer,CNY,亿元,7660,7000\n"
                       "2026-09,portfolio_investment,customer,CNY,亿元,13000,13000\n"
                       "2026-09,total,customer,CNY,亿元,46160,43000\n",
                       "text/csv", "archive://rmb-fx/2026-09/safe/crossborder_2026-09.csv"),
        "cb_oct.csv": ("period_month,item,scope,currency,original_unit,income,expenditure\n"
                       "2026-10,goods,customer,CNY,亿元,25000,20500\n"
                       "2026-10,services,customer,CNY,亿元,3200,4100\n"
                       "2026-10,direct_investment,customer,CNY,亿元,8130,7560\n"
                       "2026-10,portfolio_investment,customer,CNY,亿元,15000,14000\n"
                       "2026-10,total,customer,CNY,亿元,51330,46160\n",
                       "text/csv", "archive://rmb-fx/2026-10/safe/crossborder_2026-10.csv"),
        "cv_sep.csv": ("period_month,item,scope,currency,original_unit,settlement,sale\n"
                       "2026-09,total,customer,CNY,亿元,12000,12500\n"
                       "2026-09,total,bank_self,CNY,亿元,3000,3500\n"
                       "2026-09,total,all,CNY,亿元,15000,16000\n",
                       "text/csv", "archive://rmb-fx/2026-09/safe/conversion_2026-09.csv"),
        "cv_oct.csv": ("period_month,item,scope,currency,original_unit,settlement,sale\n"
                       "2026-10,total,customer,CNY,亿元,14500,11500\n"
                       "2026-10,total,bank_self,CNY,亿元,3662,2965\n"
                       "2026-10,total,all,CNY,亿元,18162,14465\n",
                       "text/csv", "archive://rmb-fx/2026-10/safe/conversion_2026-10.csv"),
    }
    arts = {}
    for name, (text, media, uri) in files.items():
        path = _write(arch / name, text)
        arts[name] = ab.read_raw_artifact(path, raw_uri=uri, media_type=media)
    fx_releases = [
        ab.build_release_from_artifact(arts["cfets_sep.txt"], **fx_rel_kwargs(
            "fx-cfets-2026-09", CFETS_URL, "CFETS 月度指数公告 2026-09 归档样式",
            datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), datetime(2026, 9, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cfets_oct.txt"], **fx_rel_kwargs(
            "fx-cfets-2026-10", CFETS_URL, "CFETS 月度指数公告 2026-10 归档样式",
            datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), datetime(2026, 10, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["fx_sep.csv"], **fx_rel_kwargs(
            "fx-2026-09", FX_URL, "CFETS 双边汇率月末收盘 2026-09 归档样式",
            datetime(2026, 9, 30, 18, 30, tzinfo=TZ8), datetime(2026, 9, 30, 19, 30, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["fx_oct.csv"], **fx_rel_kwargs(
            "fx-2026-10", FX_URL, "CFETS 双边汇率月末收盘 2026-10 归档样式",
            datetime(2026, 10, 30, 18, 30, tzinfo=TZ8), datetime(2026, 10, 30, 19, 30, tzinfo=TZ8))),
    ]
    fx_rows = [
        fa.parse_cfets_index_announcement(arts["cfets_sep.txt"], release_id="fx-cfets-2026-09",
                                          report_month=SEP),
        fa.parse_cfets_index_announcement(arts["cfets_oct.txt"], release_id="fx-cfets-2026-10",
                                          report_month=OCT),
        *fa.parse_fx_bilateral_archive(arts["fx_sep.csv"], release_id="fx-2026-09", report_month=SEP),
        *fa.parse_fx_bilateral_archive(arts["fx_oct.csv"], release_id="fx-2026-10", report_month=OCT),
    ]
    calendars = fa.parse_trading_calendar_archive(arts["cal.csv"], require_verifiable=True)
    safe_releases = [
        ab.build_release_from_artifact(arts["cb_sep.csv"], **safe_rel_kwargs(
            "safe-cb-2026-09", "SAFE 涉外收付款 2026-09 归档样式", date(2026, 10, 16),
            datetime(2026, 10, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cb_oct.csv"], **safe_rel_kwargs(
            "safe-cb-2026-10", "SAFE 涉外收付款 2026-10 归档样式", date(2026, 11, 16),
            datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cv_sep.csv"], **safe_rel_kwargs(
            "safe-cv-2026-09", "SAFE 银行结售汇 2026-09 归档样式", date(2026, 10, 16),
            datetime(2026, 10, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cv_oct.csv"], **safe_rel_kwargs(
            "safe-cv-2026-10", "SAFE 银行结售汇 2026-10 归档样式", date(2026, 11, 16),
            datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))),
    ]
    cb_rows = (
        sa.parse_safe_crossborder_archive(arts["cb_sep.csv"], release_id="safe-cb-2026-09")
        + sa.parse_safe_crossborder_archive(arts["cb_oct.csv"], release_id="safe-cb-2026-10")
    )
    cv_rows = (
        sa.parse_safe_conversion_archive(arts["cv_sep.csv"], release_id="safe-cv-2026-09")
        + sa.parse_safe_conversion_archive(arts["cv_oct.csv"], release_id="safe-cv-2026-10")
    )
    sa.check_safe_subitem_reconciliation(cb_rows, child_items=CB_ITEMS, require_complete=True)
    sa.check_safe_scope_reconciliation(cv_rows, require_complete=True)
    fx_pub = fa.publish_fx_archive_batches(
        root / "fx_batches", batch_prefix="d6c-e2e-fx", releases=fx_releases,
        calendar_entries=calendars, fx_rows=fx_rows,
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    safe_pub = sa.publish_safe_archive_batches(
        root / "safe_batches", batch_prefix="d6c-e2e-safe", releases=safe_releases,
        crossborder_rows=cb_rows, conversion_rows=cv_rows,
        published_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    fx_monthly = _mod("fx_monthly")
    safe_view = _mod("safe_view")
    fx_store = fx_monthly.FxStore()
    fx_store.load([fx_pub.calendar_manifest.path, fx_pub.fx_manifest.path])
    safe_store = safe_view.SafeStore()
    safe_store.load([safe_pub.crossborder_manifest.path, safe_pub.conversion_manifest.path])
    return fx_store, safe_store, fx_pub, safe_pub


def _release_ts(ab, contracts, root, name, *, url, available_at, text=None):
    path = _write(root / f"rel_{name}.txt", text or f"meta-{name}")
    art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/rel/{name}.txt",
                               media_type="text/plain")
    return ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=name, source_url=url, source_vintage=f"归档样式 {name}",
        source_timezone="Asia/Shanghai", published_at=available_at, fetched_at=available_at)


def _parse_world_series(ab, ma, root):
    series_text = _series_csv([
        ("cn_cpi_yoy", "居民消费价格同比", "CN", "price", "M", "yoy_pct", "pct", "NSA", "NBS", "e2e 样式", "", ""),
        ("cn_pmi", "制造业 PMI", "CN", "activity", "M", "level", "index_pt", "SA", "NBS", "e2e 样式", "", ""),
        ("cn_ppi_yoy", "工业生产者出厂价格同比", "CN", "price", "M", "yoy_pct", "pct", "NSA", "NBS", "e2e 样式", "", ""),
        ("cn_m2_yoy", "M2 余额同比", "CN", "money", "M", "yoy_pct", "pct", "NSA", "PBoC", "e2e 样式", "", ""),
    ])
    path = _write(root / "archives" / "macro_series.csv", series_text)
    art = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/2026-10/e2e/macro_series.csv",
                               media_type="text/csv")
    return ma.parse_macro_series_archive(art)


def _parse_world_yield_obs(ab, ma, root, name, rows, release_id):
    lines = ["series_id,observation_date,value,unit,status\n"]
    for series_id, obs_date, value, status in rows:
        lines.append(f"{series_id},{obs_date.isoformat()},{value},pct,{status}\n")
    path = _write(root / "archives" / f"yield_obs_{name}.csv", "".join(lines))
    art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/2026-10/e2e/yield_obs_{name}.csv",
                               media_type="text/csv")
    return ma.parse_yield_daily_archive(art, release_id=release_id)


def _parse_world_macro_obs(ab, ma, root, name, rows, release_id, catalog):
    lines = ["series_id,period_start,period_end,value,status\n"]
    for series_id, ps, pe, value, status in rows:
        lines.append(f"{series_id},{ps.isoformat()},{pe.isoformat()},{value},{status}\n")
    path = _write(root / "archives" / f"macro_obs_{name}.csv", "".join(lines))
    art = ab.read_raw_artifact(path, raw_uri=f"archive://rmb-fx/2026-10/e2e/macro_obs_{name}.csv",
                               media_type="text/csv")
    return ma.parse_macro_observation_archive(art, release_id=release_id, series_catalog=catalog)


def _build_world(root: Path, *, yield_mode: str = "normal", macro_mode: str = "normal") -> dict:
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    sa = _mod("safe_adapter")
    ma = _mod("macro_adapter")
    contracts = _mod("contracts")
    arch = root / "archives"
    arch.mkdir(parents=True, exist_ok=True)
    fx_store, safe_store, fx_pub, safe_pub = _fx_safe_base(root, ab, fa, sa, contracts, arch)

    # ---- yield calendar / observations（全部经归档解析入口）----
    cal_csv = ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
               f"cal-cn-bond-2026,yield.cn_10y,2026-09-29,true,{BOND_BASIS},2026-09-01,2026-09-30\n"
               f"cal-cn-bond-2026,yield.cn_10y,2026-09-30,true,{BOND_BASIS},2026-09-01,2026-09-30\n"
               f"cal-us-tsy-2026,yield.us_10y,2026-09-29,true,{UST_BASIS},2026-09-01,2026-09-30\n"
               f"cal-us-tsy-2026,yield.us_10y,2026-09-30,true,{UST_BASIS},2026-09-01,2026-09-30\n")
    if yield_mode != "uncovered":
        cal_csv += (
            f"cal-cn-bond-2026,yield.cn_10y,2026-10-28,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
            f"cal-cn-bond-2026,yield.cn_10y,2026-10-29,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
            f"cal-cn-bond-2026,yield.cn_10y,2026-10-30,true,{BOND_BASIS},2026-10-01,2026-10-31\n"
            f"cal-us-tsy-2026,yield.us_10y,2026-10-28,true,{UST_BASIS},2026-10-01,2026-10-31\n"
            f"cal-us-tsy-2026,yield.us_10y,2026-10-29,true,{UST_BASIS},2026-10-01,2026-10-31\n"
            f"cal-us-tsy-2026,yield.us_10y,2026-10-30,false,{UST_BASIS},2026-10-01,2026-10-31\n")
    cal_entries = ma.parse_yield_calendar_archive(
        _artifact(ab, cal_csv, media_type="text/csv"), require_verifiable=True)
    y_rel_sep = _release_ts(ab, contracts, root, "yield-sep", url=CN10Y_URL,
                            available_at=datetime(2026, 9, 30, 20, 0, tzinfo=TZ8))
    y_rel_oct = _release_ts(ab, contracts, root, "yield-oct", url=US10Y_URL,
                            available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
    y_releases = [y_rel_sep, y_rel_oct]

    sep_spec = [
        ("yield.cn_10y", date(2026, 9, 30), "2.1000", "reported"),
        ("yield.us_10y", date(2026, 9, 30), "4.0500", "reported"),
    ]
    if yield_mode == "missing_sep":
        sep_spec = [r for r in sep_spec if r[0] != "yield.cn_10y"]
    y_obs = list(_parse_world_yield_obs(ab, ma, root, "sep", sep_spec, "yield-sep"))
    oct_spec = [
        ("yield.cn_10y", date(2026, 10, 29), "2.1500", "reported"),
        ("yield.cn_10y", date(2026, 10, 30), "2.2000", "reported"),
    ]
    us_oct_status, us_oct_value = "reported", "4.2800"
    if yield_mode == "suppressed":
        us_oct_status, us_oct_value = "suppressed", ""
    if yield_mode != "missing_oct":
        oct_spec.append(("yield.us_10y", date(2026, 10, 29), us_oct_value, us_oct_status))
    y_obs += list(_parse_world_yield_obs(ab, ma, root, "oct", oct_spec, "yield-oct"))
    if yield_mode == "withdrawn":
        y_rel_oct_wd = _release_ts(ab, contracts, root, "yield-oct-wd", url=US10Y_URL,
                                   available_at=datetime(2026, 10, 31, 10, 0, tzinfo=TZ8))
        y_releases.append(y_rel_oct_wd)
        y_obs += list(_parse_world_yield_obs(
            ab, ma, root, "oct_wd",
            [("yield.us_10y", date(2026, 10, 29), "", "withdrawn")], "yield-oct-wd"))
    if yield_mode == "ambiguous":
        y_rel_oct_b = _release_ts(ab, contracts, root, "yield-oct-b", url=US10Y_URL,
                                  available_at=datetime(2026, 10, 30, 20, 0, tzinfo=TZ8))
        y_releases.append(y_rel_oct_b)
        y_obs += list(_parse_world_yield_obs(
            ab, ma, root, "oct_b",
            [("yield.us_10y", date(2026, 10, 29), "4.2900", "reported")], "yield-oct-b"))
    y_pub = ma.publish_macro_archive_batches(
        root / "yield_batches", batch_prefix="d6c-e2e-yield", releases=y_releases,
        calendar_entries=cal_entries, observations=y_obs,
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    yield_spread = _mod("yield_spread")
    yield_store = yield_spread.YieldSpreadStore()
    yield_store.load([y_pub.calendar_manifest.path, y_pub.observation_manifest.path])

    # ---- macro（序列与观测均经归档解析入口）----
    series_rows = list(_parse_world_series(ab, ma, root))
    m_rel_sep = _release_ts(ab, contracts, root, "macro-sep", url=NBS_URL,
                            available_at=datetime(2026, 10, 10, 10, 0, tzinfo=TZ8))
    m_rel_oct = _release_ts(ab, contracts, root, "macro-oct", url=NBS_URL,
                            available_at=datetime(2026, 11, 9, 20, 0, tzinfo=TZ8))
    m_releases = [m_rel_sep, m_rel_oct]
    macro_series_ids = ("cn_cpi_yoy", "cn_pmi")
    if macro_mode == "normal":
        m_obs = list(_parse_world_macro_obs(ab, ma, root, "sep", [
            ("cn_cpi_yoy", SEP, date(2026, 9, 30), "0.60", "reported"),
            ("cn_pmi", SEP, date(2026, 9, 30), "49.50", "reported"),
        ], "macro-sep", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "oct", [
            ("cn_cpi_yoy", OCT, date(2026, 10, 31), "0.40", "reported"),
            ("cn_pmi", OCT, date(2026, 10, 31), "50.10", "reported"),
        ], "macro-oct", series_rows))
    elif macro_mode == "advisory":
        macro_series_ids = ("cn_cpi_yoy", "cn_pmi", "cn_ppi_yoy", "cn_m2_yoy")
        m_rel_ppi_wd = _release_ts(ab, contracts, root, "macro-ppi-wd", url=NBS_URL,
                                   available_at=datetime(2026, 11, 12, 10, 0, tzinfo=TZ8))
        m_rel_m2 = _release_ts(ab, contracts, root, "macro-m2", url=NBS_URL,
                               available_at=datetime(2026, 11, 11, 10, 0, tzinfo=TZ8))
        m_releases += [m_rel_ppi_wd, m_rel_m2]
        m_obs = list(_parse_world_macro_obs(ab, ma, root, "sep", [
            ("cn_cpi_yoy", SEP, date(2026, 9, 30), "0.60", "reported"),
            ("cn_pmi", SEP, date(2026, 9, 30), "49.50", "reported"),
        ], "macro-sep", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "oct", [
            ("cn_cpi_yoy", OCT, date(2026, 10, 31), "0.40", "reported"),
            ("cn_ppi_yoy", OCT, date(2026, 10, 31), "-2.50", "reported"),
        ], "macro-oct", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "ppi_wd", [
            ("cn_ppi_yoy", OCT, date(2026, 10, 31), "", "withdrawn"),
        ], "macro-ppi-wd", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "m2", [
            ("cn_m2_yoy", OCT, date(2026, 10, 31), "", "suppressed"),
        ], "macro-m2", series_rows))
    else:  # ambiguous
        m_rel_amb1 = _release_ts(ab, contracts, root, "macro-amb1", url=NBS_URL,
                                 available_at=datetime(2026, 11, 9, 20, 0, tzinfo=TZ8))
        m_rel_amb2 = _release_ts(ab, contracts, root, "macro-amb2", url=NBS_URL,
                                 available_at=datetime(2026, 11, 9, 20, 0, tzinfo=TZ8))
        m_releases = [m_rel_sep, m_rel_amb1, m_rel_amb2]
        m_obs = list(_parse_world_macro_obs(ab, ma, root, "sep", [
            ("cn_cpi_yoy", SEP, date(2026, 9, 30), "0.60", "reported"),
            ("cn_pmi", SEP, date(2026, 9, 30), "49.50", "reported"),
        ], "macro-sep", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "amb1", [
            ("cn_cpi_yoy", OCT, date(2026, 10, 31), "0.45", "reported"),
        ], "macro-amb1", series_rows))
        m_obs += list(_parse_world_macro_obs(ab, ma, root, "amb2", [
            ("cn_cpi_yoy", OCT, date(2026, 10, 31), "0.46", "reported"),
            ("cn_pmi", OCT, date(2026, 10, 31), "50.10", "reported"),
        ], "macro-amb2", series_rows))
    m_pub = ma.publish_macro_archive_batches(
        root / "macro_batches", batch_prefix="d6c-e2e-macro", releases=m_releases,
        series_rows=series_rows, observations=m_obs,
        published_at=datetime(2026, 11, 15, 9, 0, tzinfo=TZ8))
    view = _mod("view")
    macro_store = view.ViewStore()
    macro_store.load([m_pub.observation_manifest.path])
    return {
        "fx_store": fx_store, "safe_store": safe_store, "yield_store": yield_store,
        "macro_store": macro_store, "macro_series": macro_series_ids,
        "fx_pub": fx_pub, "safe_pub": safe_pub, "y_pub": y_pub, "m_pub": m_pub,
        "inputs": [
            fx_pub.calendar_manifest.path, fx_pub.fx_manifest.path,
            safe_pub.crossborder_manifest.path, safe_pub.conversion_manifest.path,
            y_pub.calendar_manifest.path, y_pub.observation_manifest.path,
            m_pub.observation_manifest.path,
        ],
    }


def _build_official(rs, world, *, as_of=datetime(2026, 11, 17, 0, 0, tzinfo=TZ8)):
    specs = (*rs.DEFAULT_SAFE_SPECS,
             rs.SafeMetricSpec(key="fx_conversion_bank_self_cny",
                               object_name="safe.fx_conversion_monthly",
                               item="total", scope="bank_self", currency="CNY"))
    return rs.build_report_snapshot(
        report_month=OCT, base_month=SEP, report_kind="official", report_version=1,
        rules_version="v1.1", fx_store=world["fx_store"], safe_store=world["safe_store"],
        yield_store=world["yield_store"], macro_store=world["macro_store"],
        macro_series=world["macro_series"], safe_specs=specs, as_of=as_of,
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))


def _official_loop(root: Path, *, yield_mode: str = "normal", macro_mode: str = "normal") -> dict:
    rs = _mod("report_snapshot")
    renderer = _mod("renderer")
    world = _build_world(root, yield_mode=yield_mode, macro_mode=macro_mode)
    built = _build_official(rs, world)
    written = rs.write_report_snapshot(built, root / "report_root")
    refs = rs.verify_snapshot_inputs(written.snapshot, world["inputs"])
    rendered = renderer.render_report(written.snapshot_dir)
    written_r = renderer.write_rendered_report(rendered, root / "render_root")
    verified = renderer.verify_rendered_report(
        written_r.render_dir, snapshot_dir=written.snapshot_dir)
    return {"world": world, "built": built, "written": written, "refs": refs,
            "rendered": rendered, "written_r": written_r, "verified": verified}


def test_d6c_e2e_official_v1_chapter4_full_normal_and_inverted_spread(tmp_path):
    result = _official_loop(tmp_path / "r")
    built = result["built"]
    assert built.snapshot_status == "ready" and built.ready_for_render is True
    assert built.blockers == () and built.advisories == ()
    sections = built.payload["sections"]
    assert sections["yield_spread"]["status"] == "ok" and sections["macro"]["status"] == "ok"
    refs = result["refs"]
    assert len(refs) == 7
    assert {ref.dataset for ref in refs} == {
        "fx.price_month_end", "ref.trading_calendar", "safe.crossborder_monthly",
        "safe.fx_conversion_monthly", "macro.observation"}
    prov = sections["fx"]["provenance"]
    assert len(prov["verifiable_source"]) == 6 and prov["synthetic_fixture"] == []
    monthly = sections["yield_spread"]["monthly_spread"]
    change = sections["yield_spread"]["spread_change"]
    assert monthly["spread_bp"] == pytest.approx(-213.0)
    assert monthly["common_observation_date"] == "2026-10-29"
    assert monthly["cn_yield_pct"] == pytest.approx(2.15)
    assert monthly["us_yield_pct"] == pytest.approx(4.28)
    assert change["base_spread_bp"] == pytest.approx(-195.0)
    assert change["spread_change_bp"] == pytest.approx(-18.0)

    markdown = result["rendered"].markdown
    for token in ("- 共同观测日：2026-10-29", "2.1500%", "4.2800%", "-213.00 bp",
                  "-195.00 bp", "-18.00 bp", "| cn_cpi_yoy | 已公布 | 0.40 |",
                  "| cn_pmi | 已公布 | 50.10 |"):
        assert token in markdown, token
    renderer = _mod("renderer")
    assert renderer.YIELD_NO_STITCH_DISCLAIMER in markdown
    assert "**利差状态与原因**" not in markdown
    assert "⚠ 本期含合成夹具来源数据" not in markdown
    assert "—（本期无可核验来源条目）" not in markdown
    checklist_text = result["rendered"].checklist_bytes.decode("utf-8")
    assert "-213.0" in checklist_text and "-18.0" in checklist_text
    assert result["verified"].render_dir == result["written_r"].render_dir


def test_d6c_e2e_official_v1_yield_advisories_missing_calendar_suppressed_withdrawn(tmp_path):
    cases = {
        "missing_oct": "OBSERVATION_MISSING",
        "missing_sep": "BASE_OBSERVATION_MISSING",
        "uncovered": "CALENDAR_UNCOVERED",
        "suppressed": "OBSERVATION_SUPPRESSED",
        "withdrawn": "OBSERVATION_WITHDRAWN",
    }
    for mode, code in cases.items():
        root = tmp_path / mode
        rs = _mod("report_snapshot")
        renderer = _mod("renderer")
        world = _build_world(root, yield_mode=mode)
        built = _build_official(rs, world)
        assert built.snapshot_status == "ready", mode
        assert built.blockers == (), mode
        section = built.payload["sections"]["yield_spread"]
        assert section["status"] == "advisory", mode
        codes = {item["code"] for item in built.advisories if item["section"] == "yield_spread"}
        assert code in codes, (mode, codes)
        if mode == "missing_sep":
            assert section["monthly_spread"]["spread_bp"] == pytest.approx(-213.0)
            assert section["spread_change"]["spread_change_bp"] is None
            assert section["spread_change"]["blocker_code"] == "BASE_OBSERVATION_MISSING"
        written = rs.write_report_snapshot(built, root / "report_root")
        markdown = renderer.render_report(written.snapshot_dir).markdown
        assert "**利差状态与原因**" in markdown, mode
        assert code in markdown, mode


def test_d6c_e2e_official_v1_macro_advisories_missing_withdrawn_suppressed(tmp_path):
    rs = _mod("report_snapshot")
    renderer = _mod("renderer")
    root = tmp_path / "m"
    world = _build_world(root, macro_mode="advisory")
    built = _build_official(rs, world)
    assert built.snapshot_status == "ready" and built.blockers == ()
    section = built.payload["sections"]["macro"]
    assert section["status"] == "advisory"
    items = section["items"]
    assert items["cn_cpi_yoy"]["display_status"] == "reported"
    assert items["cn_pmi"]["display_status"] == "pending_release"
    prior = items["cn_pmi"]["prior_reference"]
    assert len(prior) == 7
    assert prior["period_month"] == "2026-09-01"
    assert prior["value"] == pytest.approx(49.50)
    assert prior["label"] == "非本月值"
    assert prior["is_current_month"] is False and prior["excluded_from_attribution"] is True
    assert items["cn_ppi_yoy"]["display_status"] == "withdrawn"
    assert items["cn_ppi_yoy"]["prior_reference"] is None
    assert items["cn_m2_yoy"]["display_status"] == "suppressed"
    assert items["cn_m2_yoy"]["prior_reference"] is None
    codes = {item["code"] for item in built.advisories if item["section"] == "macro"}
    assert {"MACRO_OBSERVATION_MISSING", "MACRO_OBSERVATION_WITHDRAWN",
            "MACRO_OBSERVATION_SUPPRESSED"} <= codes
    written = rs.write_report_snapshot(built, root / "report_root")
    markdown = renderer.render_report(written.snapshot_dir).markdown
    assert "**待公布**" in markdown
    assert "**已撤回**（不复活旧值）" in markdown
    assert "**源端屏蔽**（不补零）" in markdown
    assert "2026-09-01 = 49.50（非本月值" in markdown


def test_d6c_e2e_official_v1_ambiguous_same_available_at_blocks_yield_and_macro(tmp_path):
    rs = _mod("report_snapshot")
    renderer = _mod("renderer")
    y_root = tmp_path / "y"
    y_world = _build_world(y_root, yield_mode="ambiguous")
    y_built = _build_official(rs, y_world)
    assert y_built.snapshot_status == "blocked" and y_built.ready_for_render is False
    assert y_built.payload["sections"]["yield_spread"]["status"] == "blocked"
    assert any(b["code"] == "YIELD_SPREAD_AMBIGUOUS" for b in y_built.blockers)
    y_written = rs.write_report_snapshot(y_built, y_root / "report_root", allow_blocked=True)
    with pytest.raises(renderer.RenderError) as exc:
        renderer.render_report(y_written.snapshot_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"

    m_root = tmp_path / "m"
    m_world = _build_world(m_root, macro_mode="ambiguous")
    m_built = _build_official(rs, m_world)
    assert m_built.snapshot_status == "blocked" and m_built.ready_for_render is False
    assert m_built.payload["sections"]["macro"]["status"] == "blocked"
    assert any(b["code"] == "AVAILABLE_AT_AMBIGUOUS" for b in m_built.blockers)
    m_written = rs.write_report_snapshot(m_built, m_root / "report_root", allow_blocked=True)
    with pytest.raises(renderer.RenderError) as exc:
        renderer.render_report(m_written.snapshot_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"


def test_d6c_e2e_official_v1_chapter4_byte_for_byte_determinism(tmp_path):
    first = _official_loop(tmp_path / "a")
    second = _official_loop(tmp_path / "b")

    def files_of(path: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(path.iterdir()) if p.is_file()}

    snap_a, snap_b = files_of(first["written"].snapshot_dir), files_of(second["written"].snapshot_dir)
    assert snap_a.keys() == snap_b.keys() and snap_a and snap_a == snap_b
    rend_a, rend_b = files_of(first["written_r"].render_dir), files_of(second["written_r"].render_dir)
    assert rend_a.keys() == rend_b.keys() and rend_a and rend_a == rend_b
    assert first["rendered"].markdown_bytes == second["rendered"].markdown_bytes
    assert first["rendered"].checklist_bytes == second["rendered"].checklist_bytes
    assert first["rendered"].render_sha256 == second["rendered"].render_sha256
    assert first["written"].manifest_sha256 == second["written"].manifest_sha256


# --------------------------------------------------------------------------- #
# 7. D6c 复审建议 2 回归（Task D6d）
# --------------------------------------------------------------------------- #
def test_d6d_s2_e2e_world_parses_all_macro_and_yield_archives_via_adapter(tmp_path):
    ab = _mod("adapter_base")
    pb = _mod("parquet_batch")
    world = _build_world(tmp_path / "w")
    arch = tmp_path / "w" / "archives"
    for name in ("macro_series.csv", "yield_obs_sep.csv", "yield_obs_oct.csv",
                 "macro_obs_sep.csv", "macro_obs_oct.csv"):
        assert (arch / name).is_file(), name
    ok = True
    for manifest in (world["y_pub"].observation_manifest, world["m_pub"].observation_manifest):
        for row in pb.load_batch(manifest.path).rows:
            ok = ok and isinstance(row.get("source_locator"), str) \
                and row["source_locator"].startswith("csv:row=")
    assert ok
    assert world["y_pub"].observation_manifest.row_count == 5
    assert world["m_pub"].observation_manifest.row_count == 4
    assert world["m_pub"].series_manifest.row_count == 4
    # 归档落盘内容经解析器复核：series 均以 csv:row 页码生成
    series_rows = pb.read_macro_series(world["m_pub"].series_manifest.path)
    assert {r.series_id for r in series_rows} == {
        "cn_cpi_yoy", "cn_pmi", "cn_ppi_yoy", "cn_m2_yoy"}


def test_d6d_s2_yield_withdrawn_supersedes_earlier_reported_without_resurrection(tmp_path):
    rs = _mod("report_snapshot")
    pb = _mod("parquet_batch")
    root = tmp_path / "w"
    world = _build_world(root, yield_mode="withdrawn")
    rows = [
        row for row in pb.load_batch(world["y_pub"].observation_manifest.path).rows
        if row["series_id"] == "yield.us_10y" and row["period_start"] == date(2026, 10, 29)
    ]
    assert {(row["release_id"], row["status"]) for row in rows} == {
        ("yield-oct", "reported"), ("yield-oct-wd", "withdrawn")}
    built = _build_official(rs, world)
    assert built.snapshot_status == "ready" and built.blockers == ()
    section = built.payload["sections"]["yield_spread"]
    assert section["status"] == "advisory"
    assert section["monthly_spread"]["blocker_code"] == "OBSERVATION_WITHDRAWN"
    assert section["monthly_spread"]["spread_bp"] is None
    assert any(item["code"] == "OBSERVATION_WITHDRAWN"
               for item in built.advisories if item["section"] == "yield_spread")


def test_d8b1_us_treasury_wide_csv_parses_10y_and_skips_na():
    ma = _mod("macro_adapter")
    ab = _mod("adapter_base")
    csv_text = ("Date,\"1 Mo\",\"2 Yr\",\"10 Yr\"\n"
                "12/17/2026,4.31,4.81,4.99\n"
                "12/16/2026,4.30,4.71,\n"
                "12/15/2026,4.29,4.70,N/A\n"
                "2026-12-14,4.28,4.69,4.88\n")
    rows = ma.parse_us_treasury_yield_curve_csv(_artifact(ab, csv_text), release_id="us-treasury-d8b1")
    assert len(rows) == 2
    assert rows[0].series_id == "yield.us_10y" and rows[0].value == 4.88
    assert rows[0].observation_date == date(2026, 12, 14)
    assert rows[0].period_start == rows[0].period_end == rows[0].observation_date
    assert rows[0].status.value == "reported"
    assert rows[0].source_locator == "csv:row=5"
    assert rows[1].observation_date == date(2026, 12, 17) and rows[1].value == 4.99
    assert rows[1].source_locator == "csv:row=2"


def test_d8b1_us_treasury_wide_csv_rejects_invalid_and_duplicate():
    ma = _mod("macro_adapter")
    ab = _mod("adapter_base")
    cases = [
        ("Date,10 Yr\n12/17/2026,4.99%\n", "ADAPTER_VALUE_INVALID"),
        ("Date,10 Yr\n12/17/2026,abc\n", "ADAPTER_VALUE_INVALID"),
        ("Date,10 Yr\n12/17/2026,4.99\n12/17/2026,4.98\n", "ADAPTER_DUPLICATE_RECORD"),
        ("Date,10 Yr\nnot-a-date,4.99\n", "ADAPTER_VALUE_INVALID"),
    ]
    for text, code in cases:
        with pytest.raises(Exception) as ei:
            ma.parse_us_treasury_yield_curve_csv(_artifact(ab, text), release_id="us-treasury-d8b1")
        assert getattr(ei.value, "code", "") == code
    with pytest.raises(Exception) as ei:
        ma.parse_us_treasury_yield_curve_csv(_artifact(ab, "Date,2 Yr\n12/17/2026,4.8\n"),
                                             release_id="us-treasury-d8b1")
    assert getattr(ei.value, "code", "") == "ADAPTER_PARSE_FAILED"


def test_d8b1_us_treasury_whitespace_headers_and_format_errors():
    ma = _mod("macro_adapter"); ab = _mod("adapter_base")
    good = " Date , 10 Yr \n12/17/2026,4.99\n"
    rows = ma.parse_us_treasury_yield_curve_csv(_artifact(ab, good), release_id="us-treasury-d8b1")
    assert len(rows) == 1 and rows[0].value == 4.99
    with pytest.raises(Exception) as ei:
        ma.parse_us_treasury_yield_curve_csv(_artifact(ab, "Date,10 Yr\n12/17/2026,4.99\n", media_type="application/json"), release_id="us-treasury-d8b1")
    assert getattr(ei.value, "code", "") == "ADAPTER_FORMAT_UNSUPPORTED"
    for text in ("Date,10 Yr\n12/17/2026,N/A\n", "Date,10 Yr,10 Yr\n12/17/2026,4.99,4.99\n"):
        with pytest.raises(Exception) as ei:
            ma.parse_us_treasury_yield_curve_csv(_artifact(ab, text), release_id="us-treasury-d8b1")
        assert getattr(ei.value, "code", "") == "ADAPTER_PARSE_FAILED"
def test_d8b3_parse_fred_macro_csv_monthly_and_step():
    ma = _mod("macro_adapter"); ab = _mod("adapter_base")
    m = _artifact(ab, "observation_date,CPIAUCSL\n2026-09-01,320.50\n2026-10-01,321.10\n")
    rows = ma.parse_fred_macro_csv(m, release_id="fred", series_id="us_cpi_index", frequency="M")
    assert len(rows) == 2 and rows[0].period_start == date(2026, 9, 1) and rows[0].period_end == date(2026, 9, 30)
    assert rows[0].observation_date is None
    e = _artifact(ab, "DATE,DFEDTARU\n2026-01-01,4.50\n2026-03-01,4.25\n")
    rows = ma.parse_fred_macro_csv(e, release_id="fred", series_id="us_fed_funds_upper", frequency="E")
    assert len(rows) == 2 and rows[0].observation_date == date(2026, 1, 1)
    for text, code in (("observation_date,CPIAUCSL\n2026-10-01,1%\n", "ADAPTER_VALUE_INVALID"),
                       ("observation_date,CPIAUCSL\n2026-10-01,1\n2026-10-01,2\n", "ADAPTER_DUPLICATE_RECORD"),
                       ("observation_date,CPIAUCSL\n2026-10-01,.\n", "ADAPTER_PARSE_FAILED")):
        with _expect(code):
            ma.parse_fred_macro_csv(_artifact(ab, text), release_id="fred", series_id="us_cpi_index", frequency="M")


def test_d8b3_parse_cfets_lpr_json_and_duplicate_guard():
    ma = _mod("macro_adapter"); ab = _mod("adapter_base")
    payload = json.dumps({"records": [{"showDateCN": "2026-10-20", "1Y": "3.00", "5Y": "3.50"},
                                      {"showDateCN": "2026-09-20", "1Y": "3.00", "5Y": "3.50"}]})
    rows = ma.parse_cfets_lpr_json(_artifact(ab, payload, media_type="application/json"), release_id="cfets")
    assert len(rows) == 4 and {r.series_id for r in rows} == {"cn_lpr_1y", "cn_lpr_5y"}
    assert all(r.period_start == r.period_end == r.observation_date for r in rows)
    dup = json.dumps({"records": [{"showDateCN": "2026-10-20", "1Y": "3.00"},
                                  {"showDateCN": "2026-10-20", "1Y": "3.00"}]})
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        ma.parse_cfets_lpr_json(_artifact(ab, dup, media_type="application/json"), release_id="cfets")
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_cfets_lpr_json(_artifact(ab, json.dumps({"records": []}), media_type="application/json"), release_id="cfets")
def test_d8b3_parse_fred_and_lpr_format_guards():
    ma = _mod("macro_adapter"); ab = _mod("adapter_base")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        ma.parse_fred_macro_csv(_artifact(ab, '{"observation_date":"2026-01-01","DFEDTARU":"1"}', media_type="application/json"),
                                release_id="fred", series_id="us_fed_funds_upper", frequency="E")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        ma.parse_cfets_lpr_json(_artifact(ab, "a,b\n1,2\n", media_type="text/csv"), release_id="cfets")
    with _expect("ADAPTER_PARSE_FAILED"):
        ma.parse_cfets_lpr_json(_artifact(ab, '{"records":[{"showDateCN":"2026-01-20","1Y":NaN}]}', media_type="application/json"), release_id="cfets")


def test_d11_chinabond_yield_html_parse_and_rejections():
    ab = _mod("adapter_base")
    ma = _mod("macro_adapter")
    html = ("<html><table><tr><td>曲线名称</td><td>日期</td><td>10年</td></tr>"
            "<tr><td>中债国债收益率曲线</td><td>2026-11-30</td><td>1.58</td></tr>"
            "<tr><td>中债国债收益率曲线</td><td>2026-11-29</td><td></td></tr>"
            "<tr><td>其他曲线</td><td>2026-11-28</td><td>9.9</td></tr></table></html>")
    art = _artifact(ab, html.encode(), media_type="text/html")
    rows = ma.parse_chinabond_yield_html(art, release_id="r-cb")
    assert len(rows) == 1 and rows[0].series_id == "yield.cn_10y" and rows[0].value == pytest.approx(1.58)
    for bad in ("<table></table>", html.replace("1.58", "1.58%")):
        with _expect("ADAPTER_PARSE_FAILED" if bad == "<table></table>" else "ADAPTER_VALUE_INVALID"):
            ma.parse_chinabond_yield_html(_artifact(ab, bad.encode(), media_type="text/html"), release_id="r")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        ma.parse_chinabond_yield_html(_artifact(ab, html.encode(), media_type="text/csv"), release_id="r")
    dup = "<table><tr><td>曲线名称</td><td>日期</td><td>10年</td></tr>" + "<tr><td>中债国债收益率曲线</td><td>2026-11-30</td><td>1.58</td></tr>" * 2 + "</table>"
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        ma.parse_chinabond_yield_html(_artifact(ab, dup.encode(), media_type="text/html"), release_id="r")
    invalid = html.replace("2026-11-30", "2026-02-30")
    with _expect("ADAPTER_VALUE_INVALID"):
        ma.parse_chinabond_yield_html(_artifact(ab, invalid.encode(), media_type="text/html"), release_id="r")


def test_d12_nyfed_effr_json_positive_and_negative():
    ab, ma = _mod("adapter_base"), _mod("macro_adapter")
    body = json.dumps({"refRates": [
        {"type": "EFFR", "effectiveDate": "2026-11-30", "targetRateTo": 4.00},
        {"type": "OBFR", "effectiveDate": "2026-11-29", "targetRateTo": 9.9},
        {"type": "EFFR", "effectiveDate": "2026-11-28", "targetRateTo": ""},
    ]}).encode()
    rows = ma.parse_nyfed_effr_json(_artifact(ab, body, media_type="application/json"), release_id="r-ny")
    assert len(rows) == 1 and rows[0].series_id == "us_fed_funds_upper" and rows[0].value == pytest.approx(4.0)
    assert rows[0].period_start == rows[0].period_end == rows[0].observation_date and rows[0].source_locator == "json:refRates[0]"
    cases = [
        (b"not json", "ADAPTER_PARSE_FAILED"), (b'{"refRates": [NaN]}', "ADAPTER_PARSE_FAILED"),
        (b'{}', "ADAPTER_PARSE_FAILED"), (b'{"refRates": []}', "ADAPTER_PARSE_FAILED"),
        (b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-02-30","targetRateTo":4}]}', "ADAPTER_VALUE_INVALID"),
        (b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-02-28","targetRateTo":"4%"}]}', "ADAPTER_VALUE_INVALID"),
        (b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-02-28","targetRateTo":true}]}', "ADAPTER_VALUE_INVALID"),
        (b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-02-28","targetRateTo":4},{"type":"EFFR","effectiveDate":"2026-02-28","targetRateTo":4}]}', "ADAPTER_DUPLICATE_RECORD"),
    ]
    for raw, code in cases:
        with _expect(code):
            ma.parse_nyfed_effr_json(_artifact(ab, raw, media_type="application/json"), release_id="r")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        ma.parse_nyfed_effr_json(_artifact(ab, body, media_type="text/csv"), release_id="r")
