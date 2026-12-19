"""Phase 1b SAFE 离线适配器（Task D6b）纯离线测试。

全部用例命名 ``test_d6b_*``；模块顶层只导入标准库与 ``pytest``，业务模块在测试体内
延迟导入（``_mod``），确保缺失 ``safe_adapter.py`` 时零 collection error、逐条精准 failed。
所有归档样例均在 ``tmp_path`` 现场生成，零外网调用。
"""
from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType

import pytest

TZ8 = timezone(timedelta(hours=8))
SEP = date(2026, 9, 1)
OCT = date(2026, 10, 1)
SAFE_URL = "https://www.safe.gov.cn/safe/2026/1116/2026-10.html"
SAFE_BASIS = "1 亿元 = 100 百万 CNY"


def _mod(name: str):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _artifact(ab, content: bytes | str, *, uri: str = "archive://rmb-fx/safe/doc",
              media_type: str = "text/csv"):
    if isinstance(content, str):
        content = content.encode("utf-8")
    return ab.RawArtifact(
        raw_uri=uri,
        raw_sha256=_sha(content),
        byte_size=len(content),
        content_bytes=content,
        media_type=media_type,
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


CB_COLUMNS = "period_month,item,scope,currency,original_unit,income,expenditure,net\n"
CV_COLUMNS = "period_month,item,scope,currency,original_unit,settlement,sale\n"


def _cb_row(item, income, expenditure, *, month=OCT, scope="customer", currency="CNY",
            status="reported", release_id="r-cb", locator="unit:1"):
    contracts = _mod("contracts")
    return contracts.SafeCrossborderMonthly(
        period_month=month, item=item, currency=currency, scope=scope, release_id=release_id,
        income_mn=income, expenditure_mn=expenditure,
        status=contracts.ObservationStatus(status), source_locator=locator,
        original_unit="亿元", conversion_basis=SAFE_BASIS)


def _cv_row(item, settlement, sale, *, month=OCT, scope="all", currency="CNY",
            status="reported", release_id="r-cv", locator="unit:1"):
    contracts = _mod("contracts")
    return contracts.SafeFxConversionMonthly(
        period_month=month, item=item, scope=contracts.Scope(scope), currency=currency,
        release_id=release_id, settlement_mn=settlement, sale_mn=sale,
        status=contracts.ObservationStatus(status), source_locator=locator,
        original_unit="亿元", conversion_basis=SAFE_BASIS)


# --------------------------------------------------------------------------- #
# 1. 单位换算表与换算函数
# --------------------------------------------------------------------------- #
def test_d6b_unit_factors_readonly_and_conversion_all_aliases():
    fa = _mod("safe_adapter")
    assert isinstance(fa.SAFE_UNIT_FACTORS, MappingProxyType)
    with pytest.raises(TypeError):
        fa.SAFE_UNIT_FACTORS["万元"] = ("CNY", 0.01, "x")  # type: ignore[index]
    assert len(fa.SAFE_UNIT_FACTORS) == 14

    assert fa.safe_amount_to_mn(18162, original_unit="亿元", currency="CNY") == (
        1816200.0, "亿元", "1 亿元 = 100 百万 CNY")
    assert fa.safe_amount_to_mn(100, original_unit="亿美元", currency="USD") == (
        10000.0, "亿美元", "1 亿美元 = 100 百万 USD")
    assert fa.safe_amount_to_mn("18162", original_unit="  YI_CNY ", currency="cny") == (
        1816200.0, "YI_CNY", "1 亿元 = 100 百万 CNY")
    assert fa.safe_amount_to_mn(123.45, original_unit="cny_mn", currency="CNY")[0] == pytest.approx(123.45)
    assert fa.safe_amount_to_mn(1.5, original_unit="usd_mn", currency="USD")[0] == pytest.approx(1.5)

    cny100 = ("亿元", "人民币亿元", "yi_cny", "100_mn_cny")
    usd100 = ("亿美元", "yi_usd", "100_mn_usd")
    cny1 = ("百万元", "人民币百万元", "cny_mn", "million cny")
    usd1 = ("百万美元", "usd_mn", "million usd")
    for alias in cny100:
        assert fa.safe_amount_to_mn(18162, original_unit=alias, currency="CNY")[0] == 1816200.0
    for alias in usd100:
        assert fa.safe_amount_to_mn(100, original_unit=alias, currency="USD")[0] == 10000.0
    for alias in cny1:
        assert fa.safe_amount_to_mn(18162, original_unit=alias, currency="CNY")[0] == 18162.0
    for alias in usd1:
        assert fa.safe_amount_to_mn(100, original_unit=alias, currency="USD")[0] == 100.0
    assert fa.safe_amount_to_mn(5, original_unit="Million   CNY", currency="CNY")[0] == 5.0

    zero, unit_clean, basis = fa.safe_amount_to_mn(-0.0, original_unit="亿元", currency="CNY")
    assert zero == 0.0 and str(zero) == "0.0"
    assert unit_clean == "亿元" and basis == SAFE_BASIS
    assert fa.ALLOWED_CROSSBORDER_SCOPES == frozenset({"customer", "bank_self", "all"})


def test_d6b_unit_conversion_fail_closed_unknown_currency_and_invalid_values():
    fa = _mod("safe_adapter")
    for bad_unit in ("万元", "元", "eur_mn", "billion usd", "", "   ", None, 123):
        with _expect("ADAPTER_BASIS_MISMATCH"):
            fa.safe_amount_to_mn(10, original_unit=bad_unit, currency="CNY")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        fa.safe_amount_to_mn(10, original_unit="亿元", currency="USD")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        fa.safe_amount_to_mn(10, original_unit="亿美元", currency="CNY")
    for bad_ccy in ("", "  ", None, 123):
        with _expect("ADAPTER_VALUE_INVALID"):
            fa.safe_amount_to_mn(10, original_unit="亿元", currency=bad_ccy)
    for bad_amount in (-1, "-0.01", float("nan"), float("inf"), True, "abc", None, "", "  ", 1e308, "1e308"):
        with _expect("ADAPTER_VALUE_INVALID"):
            fa.safe_amount_to_mn(bad_amount, original_unit="亿元", currency="CNY")


# --------------------------------------------------------------------------- #
# 2. 涉外收付款解析
# --------------------------------------------------------------------------- #
def test_d6b_parse_crossborder_csv_and_json_roundtrip_and_no_net_stored():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    gates = _mod("gates")
    contracts = _mod("contracts")
    csv_text = ("period_month,item,scope,currency,income,expenditure,net\n"
                "2026-10,goods,customer,CNY,25000,20500,4500\n"
                "2026-10-01,total,customer,CNY,51330,46160,5170\n")
    rows = fa.parse_safe_crossborder_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-cb",
        default_original_unit="亿元")
    assert [r.source_locator for r in rows] == ["csv:row=2", "csv:row=3"]
    assert [r.item for r in rows] == ["goods", "total"]
    assert rows[0].income_mn == 2500000.0 and rows[0].expenditure_mn == 2050000.0
    assert rows[1].period_month == OCT and rows[1].income_mn == 5133000.0
    assert all(r.original_unit == "亿元" and r.conversion_basis == SAFE_BASIS for r in rows)
    assert all(r.status is contracts.ObservationStatus.REPORTED for r in rows)
    assert rows[0].net_mn() == pytest.approx(450000.0)
    assert "net" not in [f.name for f in __import__("dataclasses").fields(rows[0])]
    assert "net_mn" not in [f.name for f in __import__("dataclasses").fields(rows[0])]
    assert len(__import__("dataclasses").fields(rows[0])) == 11
    for row in rows:
        assert gates.check_safe_crossborder_row(row) is row

    json_payload = {"records": [
        {"period_month": "2026-10", "item": "total", "scope": "CUSTOMER", "currency": "CNY",
         "income": "51330", "expenditure": 46160, "original_unit": "亿元"},
        {"period_month": "2026-10", "item": "goods", "scope": "customer", "currency": "CNY",
         "income": 25000, "expenditure": 20500, "original_unit": "cny_mn"},
    ]}
    jrows = fa.parse_safe_crossborder_archive(
        _artifact(ab, json.dumps(json_payload), media_type="application/json"), release_id="rel-cb")
    assert [r.source_locator for r in jrows] == ["json:records[1]", "json:records[0]"]
    by_item = {r.item: r for r in jrows}
    assert by_item["total"].scope == "customer" and by_item["total"].income_mn == 5133000.0
    assert by_item["goods"].income_mn == 25000.0  # 行级 original_unit=cny_mn 覆盖
    assert all(r.original_unit for r in jrows)

    list_rows = fa.parse_safe_crossborder_archive(
        _artifact(ab, json.dumps([{"period_month": "2026-10", "item": "goods", "scope": "all",
                                   "currency": "CNY", "income": 1, "expenditure": 2}],
                                 ensure_ascii=False), media_type="application/json"),
        release_id="rel-cb", default_original_unit="亿元")
    assert list_rows[0].source_locator == "json:records[0]" and list_rows[0].scope == "all"


def test_d6b_parse_crossborder_csv_blank_lines_and_json_missing_keys():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    csv_text = ("period_month,item,scope,currency,income,expenditure\n"
                "2026-10,goods,customer,CNY,1,2\n"
                "\n"
                "2026-10,services,customer,CNY,3,4\n")
    rows = fa.parse_safe_crossborder_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-cb",
        default_original_unit="亿元")
    assert [r.source_locator for r in rows] == ["csv:row=2", "csv:row=4"]

    good = {"period_month": "2026-10", "item": "goods", "scope": "customer",
            "currency": "CNY", "income": 1, "expenditure": 2}
    bad = {k: v for k, v in good.items() if k != "currency"}
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, json.dumps([good, bad]), media_type="application/json"),
            release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "period_month,item,item\n2026-10,goods,goods\n", media_type="text/csv"),
            release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "period_month,item,scope,currency,income,expenditure\n",
                      media_type="text/csv"), release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "{not json", media_type="application/json"),
            release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "<xml/>", media_type="application/xml"), release_id="rel-cb",
            default_original_unit="亿元")


def test_d6b_parse_crossborder_fail_closed_scope_date_status_and_duplicates():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")

    def parse(body, **kw):
        return fa.parse_safe_crossborder_archive(
            _artifact(ab, CB_COLUMNS + body, media_type="text/csv"), release_id="rel-cb",
            default_original_unit="亿元", **kw)

    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("2026-10,goods,corporate,CNY,亿元,1,2,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-10,goods,,CNY,亿元,1,2,\n")
    with _expect("ADAPTER_DATE_OUT_OF_MONTH"):
        parse("2026-10-15,goods,customer,CNY,亿元,1,2,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-02-30,goods,customer,CNY,亿元,1,2,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-13,goods,customer,CNY,亿元,1,2,\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("2026-10,goods,customer,CNY,万元,1,2,\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("2026-10,goods,customer,USD,亿元,1,2,\n")

    rows = fa.parse_safe_crossborder_archive(
        _artifact(ab, "period_month,item,scope,currency,income,expenditure,status\n"
                      "2026-10,goods,customer,CNY,,,suppressed\n"
                      "2026-10,services,customer,CNY,,,withdrawn\n", media_type="text/csv"),
        release_id="rel-cb", default_original_unit="亿元")
    assert [r.status.value for r in rows] == ["suppressed", "withdrawn"]
    assert all(r.income_mn is None and r.expenditure_mn is None for r in rows)
    assert all(r.original_unit == "亿元" and r.conversion_basis == SAFE_BASIS for r in rows)

    with _expect("ADAPTER_VALUE_INVALID"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "period_month,item,scope,currency,income,expenditure,status\n"
                          "2026-10,goods,customer,CNY,1,2,withdrawn\n", media_type="text/csv"),
            release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "period_month,item,scope,currency,income,expenditure\n"
                          "2026-10,goods,customer,CNY,,2\n", media_type="text/csv"),
            release_id="rel-cb", default_original_unit="亿元")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-10,goods,customer,CNY,亿元,-5,2,\n")
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse("2026-10,goods,customer,CNY,亿元,1,2,\n"
              "2026-10, goods ,CUSTOMER,CNY,亿元,3,4,\n")
    with _expect("ADAPTER_BASIS_MISMATCH"):
        fa.parse_safe_crossborder_archive(
            _artifact(ab, "period_month,item,scope,currency,income,expenditure\n"
                          "2026-10,goods,customer,CNY,1,2\n", media_type="text/csv"),
            release_id="rel-cb")


# --------------------------------------------------------------------------- #
# 3. 银行结售汇解析
# --------------------------------------------------------------------------- #
def test_d6b_parse_conversion_csv_and_json_roundtrip_and_scope_enum():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    gates = _mod("gates")
    contracts = _mod("contracts")
    csv_text = (CV_COLUMNS +
                "2026-10,total,Customer,CNY,亿元,14500,11500\n"
                "2026-10,total, BANK_SELF ,CNY,亿元,3662,2965\n"
                "2026-10,total,all,CNY,亿元,18162,14465\n")
    rows = fa.parse_safe_conversion_archive(
        _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-cv")
    assert [r.scope for r in rows] == [contracts.Scope.ALL, contracts.Scope.BANK_SELF,
                                       contracts.Scope.CUSTOMER]
    by_scope = {r.scope: r for r in rows}
    assert by_scope[contracts.Scope.ALL].settlement_mn == 1816200.0
    assert by_scope[contracts.Scope.ALL].sale_mn == 1446500.0
    assert by_scope[contracts.Scope.ALL].net_mn() == pytest.approx(369700.0)
    assert by_scope[contracts.Scope.CUSTOMER].settlement_mn == 1450000.0
    assert all(r.original_unit == "亿元" and r.conversion_basis == SAFE_BASIS for r in rows)
    assert [r.source_locator for r in rows] == ["csv:row=4", "csv:row=3", "csv:row=2"]
    for row in rows:
        assert gates.check_safe_conversion_row(row) is row

    json_rows = {"records": [
        {"period_month": "2026-10", "item": "total", "scope": "bank_self",
         "currency": "CNY", "settlement": 3662, "sale": 2965, "original_unit": "亿元"},
    ]}
    jrows = fa.parse_safe_conversion_archive(
        _artifact(ab, json.dumps(json_rows), media_type="application/json"), release_id="rel-cv")
    assert len(jrows) == 1 and jrows[0].scope is contracts.Scope.BANK_SELF
    assert jrows[0].settlement_mn == 366200.0 and jrows[0].source_locator == "json:records[0]"


def test_d6b_parse_conversion_fail_closed_scope_date_status_and_duplicates():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    header = "period_month,item,scope,currency,settlement,sale\n"

    def parse(body):
        return fa.parse_safe_conversion_archive(
            _artifact(ab, header + body, media_type="text/csv"), release_id="rel-cv",
            default_original_unit="亿元")

    with _expect("ADAPTER_BASIS_MISMATCH"):
        parse("2026-10,total,corporate,CNY,1,2\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-10,total,,CNY,1,2\n")
    with _expect("ADAPTER_DATE_OUT_OF_MONTH"):
        parse("2026-10-15,total,all,CNY,1,2\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-10,total,all,CNY,1,\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        parse("2026-10,total,all,CNY,-1,2\n")
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.parse_safe_conversion_archive(
            _artifact(ab, "period_month,item,scope,currency,settlement,sale,status\n"
                          "2026-10,total,all,CNY,1,2,withdrawn\n", media_type="text/csv"),
            release_id="rel-cv", default_original_unit="亿元")
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        parse("2026-10,total,all,CNY,1,2\n2026-10,total,ALL,CNY,3,4\n")
    good_conv = {"period_month": "2026-10", "item": "total", "scope": "all",
                 "currency": "CNY", "settlement": 1, "sale": 2}
    bad_conv = {k: v for k, v in good_conv.items() if k != "sale"}
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_conversion_archive(
            _artifact(ab, json.dumps([good_conv, bad_conv]), media_type="application/json"),
            release_id="rel-cv", default_original_unit="亿元")


# --------------------------------------------------------------------------- #
# 4. 分项总分硬勾稽
# --------------------------------------------------------------------------- #
def test_d6b_subitem_reconciliation_pass_and_mismatch_both_tables():
    fa = _mod("safe_adapter")
    children = ("goods", "services", "direct_investment", "portfolio_investment")
    cb_rows = [
        _cb_row("goods", 2500000.0, 2050000.0),
        _cb_row("services", 320000.0, 410000.0),
        _cb_row("direct_investment", 813000.0, 756000.0),
        _cb_row("portfolio_investment", 1500000.0, 1400000.0),
        _cb_row("total", 5133000.0, 4616000.0),
    ]
    assert fa.check_safe_subitem_reconciliation(cb_rows, child_items=children, require_complete=True) is None
    edge = list(cb_rows[:-1]) + [_cb_row("total", 5133000.01, 4616000.0)]
    assert fa.check_safe_subitem_reconciliation(edge, child_items=children, require_complete=True) is None

    bad = list(cb_rows[:-1]) + [_cb_row("total", 5133000.02, 4616000.0)]
    with _expect("ADAPTER_RECONCILIATION_MISMATCH"):
        fa.check_safe_subitem_reconciliation(bad, child_items=children)
    bad_b = list(cb_rows[:-1]) + [_cb_row("total", 5133000.0, 4616000.5)]
    with _expect("ADAPTER_RECONCILIATION_MISMATCH"):
        fa.check_safe_subitem_reconciliation(bad_b, child_items=children)

    cv_rows = [
        _cv_row("goods", 1500000.0, 1300000.0),
        _cv_row("services", 300000.0, 250000.0),
        _cv_row("total", 1800000.0, 1550000.0),
    ]
    assert fa.check_safe_subitem_reconciliation(
        cv_rows, child_items=("goods", "services"), require_complete=True) is None
    with _expect("ADAPTER_RECONCILIATION_MISMATCH"):
        fa.check_safe_subitem_reconciliation(
            cv_rows[:-1] + [_cv_row("total", 1800000.1, 1550000.0)], child_items=("goods", "services"))

    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation([*cb_rows, cv_rows[0]], child_items=children)
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=children, tolerance_mn=-0.01)
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=children, tolerance_mn=float("nan"))
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=children, tolerance_mn=True)
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=())
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=("goods", "goods"))
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(cb_rows, child_items=("goods", "total"))
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation([], child_items=children)
    dup_rows = cb_rows + [_cb_row("goods", 1.0, 2.0)]
    with _expect("ADAPTER_DUPLICATE_RECORD"):
        fa.check_safe_subitem_reconciliation(dup_rows, child_items=children)


def test_d6b_subitem_reconciliation_incomplete_default_skip_vs_require_complete():
    fa = _mod("safe_adapter")
    children = ("goods", "services", "portfolio_investment")
    incomplete = [
        _cb_row("goods", 2500000.0, 2050000.0),
        _cb_row("services", 320000.0, 410000.0),
        _cb_row("total", 2820000.0, 2460000.0),  # 与已给两项一致，但缺 portfolio_investment
    ]
    assert fa.check_safe_subitem_reconciliation(incomplete, child_items=children) is None
    with pytest.raises(Exception) as exc:
        fa.check_safe_subitem_reconciliation(incomplete, child_items=children, require_complete=True)
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    assert "missing=" in exc.value.message and "portfolio_investment" in exc.value.message

    missing_parent = incomplete[:-1]
    assert fa.check_safe_subitem_reconciliation(missing_parent, child_items=children) is None
    with pytest.raises(Exception) as exc:
        fa.check_safe_subitem_reconciliation(missing_parent, child_items=children, require_complete=True)
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    assert "missing=" in exc.value.message and "total" in exc.value.message

    suppressed = [
        _cb_row("goods", 2500000.0, 2050000.0),
        _cb_row("services", 320000.0, 410000.0),
        _cb_row("portfolio_investment", None, None, status="suppressed"),
        _cb_row("total", 2820000.0, 2460000.0),
    ]
    assert fa.check_safe_subitem_reconciliation(suppressed, child_items=children) is None
    with pytest.raises(Exception) as exc:
        fa.check_safe_subitem_reconciliation(suppressed, child_items=children, require_complete=True)
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    assert "non_reported=" in exc.value.message and "portfolio_investment" in exc.value.message


# --------------------------------------------------------------------------- #
# 5. 三口径加总硬勾稽
# --------------------------------------------------------------------------- #
def test_d6b_scope_reconciliation_pass_mismatch_and_require_complete():
    fa = _mod("safe_adapter")
    rows = [
        _cv_row("total", 1450000.0, 1150000.0, scope="customer"),
        _cv_row("total", 366200.0, 296500.0, scope="bank_self"),
        _cv_row("total", 1816200.0, 1446500.0, scope="all"),
    ]
    assert fa.check_safe_scope_reconciliation(rows, require_complete=True) is None

    with _expect("ADAPTER_RECONCILIATION_MISMATCH"):
        fa.check_safe_scope_reconciliation([
            rows[0], rows[1], _cv_row("total", 1816200.02, 1446500.0, scope="all")])
    with _expect("ADAPTER_RECONCILIATION_MISMATCH"):
        fa.check_safe_scope_reconciliation([
            rows[0], rows[1], _cv_row("total", 1816200.0, 1446500.3, scope="all")])

    no_bank = [rows[0], rows[2]]
    assert fa.check_safe_scope_reconciliation(no_bank) is None
    with pytest.raises(Exception) as exc:
        fa.check_safe_scope_reconciliation(no_bank, require_complete=True)
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    assert "missing=" in exc.value.message and "bank_self" in exc.value.message

    withdrawn = [rows[0],
                 _cv_row("total", None, None, scope="bank_self", status="withdrawn"),
                 rows[2]]
    assert fa.check_safe_scope_reconciliation(withdrawn) is None
    with pytest.raises(Exception) as exc:
        fa.check_safe_scope_reconciliation(withdrawn, require_complete=True)
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    assert "non_reported=" in exc.value.message and "bank_self" in exc.value.message

    with _expect("ADAPTER_DUPLICATE_RECORD"):
        fa.check_safe_scope_reconciliation(rows + [_cv_row("total", 1.0, 1.0, scope="all")])
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_scope_reconciliation([_cb_row("total", 1.0, 1.0)])
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_scope_reconciliation(rows, tolerance_mn=-1.0)


# --------------------------------------------------------------------------- #
# 6. 去重与发布
# --------------------------------------------------------------------------- #
def test_d6b_safe_dedup_new_duplicate_and_same_hash_conflict():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    csv_text = (CB_COLUMNS + "2026-10,goods,customer,CNY,亿元,25000,20500,4500\n")
    art = _artifact(ab, csv_text, media_type="text/csv")
    rows = fa.parse_safe_crossborder_archive(art, release_id="rel-a", default_original_unit="亿元")
    sig = ab.compute_content_signature(rows)
    assert ab.dedup_decision({}, art.raw_sha256, sig) == ab.DEDUP_NEW
    existing = {art.raw_sha256: sig}
    reparsed = fa.parse_safe_crossborder_archive(art, release_id="rel-b", default_original_unit="亿元")
    assert ab.compute_content_signature(reparsed) == sig
    assert ab.dedup_decision(existing, art.raw_sha256, sig) == ab.DEDUP_DUPLICATE

    changed_text = (CB_COLUMNS + "2026-10,goods,customer,CNY,亿元,26000,20500,5500\n")
    changed = fa.parse_safe_crossborder_archive(
        _artifact(ab, changed_text, media_type="text/csv"), release_id="rel-a",
        default_original_unit="亿元")
    snapshot = dict(existing)
    with _expect("ADAPTER_AMBIGUOUS_RECORD"):
        ab.dedup_decision(existing, art.raw_sha256, ab.compute_content_signature(changed))
    assert existing == snapshot


def _release_for(ab, contracts, tmp_path, name, *, raw_text="payload"):
    path = _write(tmp_path / f"rel_{name}.txt", raw_text)
    artifact = ab.read_raw_artifact(
        path, raw_uri=f"archive://rmb-fx/rel/{name}.txt", media_type="text/plain")
    return ab.build_release_from_artifact(
        artifact,
        availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=f"rel-{name}", source_url=SAFE_URL, source_vintage="SAFE 归档样式",
        source_timezone="Asia/Shanghai",
        published_at=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        fetched_at=datetime(2026, 11, 16, 19, 0, tzinfo=TZ8))


def test_d6b_publish_safe_archive_batches_dual_and_single_table(tmp_path):
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    contracts = _mod("contracts")
    publish_mod = _mod("publish")
    safe_view = _mod("safe_view")
    release = _release_for(ab, contracts, tmp_path, "x")
    cb_rows = [_cb_row("total", 1450000.0, 1150000.0, release_id="rel-x")]
    cv_rows = [_cv_row("total", 1450000.0, 1150000.0, scope="customer", release_id="rel-x")]
    pub_at = datetime(2026, 11, 17, 9, 0, tzinfo=TZ8)

    dual = fa.publish_safe_archive_batches(
        tmp_path / "dual", batch_prefix="d6b-pub", releases=[release],
        crossborder_rows=cb_rows, conversion_rows=cv_rows, published_at=pub_at)
    assert len(dual.batch_dirs) == 3
    assert [d.name for d in dual.batch_dirs] == [
        "d6b-pub-release", "d6b-pub-crossborder", "d6b-pub-conversion"]
    assert dual.release_manifest.row_count == 1
    assert dual.crossborder_manifest is not None and dual.crossborder_manifest.row_count == 1
    assert dual.conversion_manifest is not None and dual.conversion_manifest.row_count == 1
    for manifest in (dual.crossborder_manifest, dual.conversion_manifest):
        assert manifest.release_batches and manifest.release_batches[0]["batch_id"] == "d6b-pub-release"

    store = safe_view.SafeStore()
    assert store.load([dual.crossborder_manifest.path, dual.conversion_manifest.path]) == 2

    only_cb = fa.publish_safe_archive_batches(
        tmp_path / "cb", batch_prefix="d6b-cb", releases=[release],
        crossborder_rows=cb_rows, published_at=pub_at)
    assert len(only_cb.batch_dirs) == 2 and only_cb.conversion_manifest is None
    safe_view.SafeStore().load([only_cb.crossborder_manifest.path])
    only_cv = fa.publish_safe_archive_batches(
        tmp_path / "cv", batch_prefix="d6b-cv", releases=[release],
        conversion_rows=cv_rows, published_at=pub_at)
    assert len(only_cv.batch_dirs) == 2 and only_cv.crossborder_manifest is None
    safe_view.SafeStore().load([only_cv.conversion_manifest.path])

    with _expect("ADAPTER_VALUE_INVALID"):
        fa.publish_safe_archive_batches(tmp_path / "bad0", batch_prefix="d6b-bad",
                                        releases=[release], published_at=pub_at)
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.publish_safe_archive_batches(tmp_path / "bad1", batch_prefix="../evil",
                                        releases=[release], crossborder_rows=cb_rows,
                                        published_at=pub_at)
    with _expect("ADAPTER_RELEASE_INVALID"):
        fa.publish_safe_archive_batches(tmp_path / "bad2", batch_prefix="d6b-bad",
                                        releases=[release], crossborder_rows=cb_rows,
                                        published_at=datetime(2026, 11, 17, 9, 0))
    with pytest.raises(publish_mod.PublishError) as excinfo:
        fa.publish_safe_archive_batches(tmp_path / "dual", batch_prefix="d6b-pub",
                                        releases=[release], crossborder_rows=cb_rows,
                                        conversion_rows=cv_rows, published_at=pub_at)
    assert excinfo.value.code == "BATCH_EXISTS"


# --------------------------------------------------------------------------- #
# 7. official v1 端到端闭环
# --------------------------------------------------------------------------- #
CFETS_URL = "https://www.chinamoney.com.cn/chinese/bmkidxrud/"
FX_URL = "https://www.chinamoney.com.cn/chinese/bkccpr/"
CAL_BASIS = "CFETS 官方交易日历 2026 银行间市场公告版"
CNY_BASIS = "16:30 CST closing"
CNH_BASIS = "17:00 HKT closing"
CB_ITEMS = ("goods", "services", "direct_investment", "portfolio_investment")


def _build_world(root: Path) -> dict:
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    sa = _mod("safe_adapter")
    contracts = _mod("contracts")
    arch = root / "archives"
    arch.mkdir(parents=True, exist_ok=True)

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
        ab.build_release_from_artifact(arts["cfets_sep.txt"],
                                       **fx_rel_kwargs("d6b-cfets-2026-09", CFETS_URL,
                                                       "CFETS 月度指数公告 2026-09 归档样式",
                                                       datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
                                                       datetime(2026, 9, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cfets_oct.txt"],
                                       **fx_rel_kwargs("d6b-cfets-2026-10", CFETS_URL,
                                                       "CFETS 月度指数公告 2026-10 归档样式",
                                                       datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                                                       datetime(2026, 10, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["fx_sep.csv"],
                                       **fx_rel_kwargs("d6b-fx-2026-09", FX_URL,
                                                       "CFETS 双边汇率月末收盘 2026-09 归档样式",
                                                       datetime(2026, 9, 30, 18, 30, tzinfo=TZ8),
                                                       datetime(2026, 9, 30, 19, 30, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["fx_oct.csv"],
                                       **fx_rel_kwargs("d6b-fx-2026-10", FX_URL,
                                                       "CFETS 双边汇率月末收盘 2026-10 归档样式",
                                                       datetime(2026, 10, 30, 18, 30, tzinfo=TZ8),
                                                       datetime(2026, 10, 30, 19, 30, tzinfo=TZ8))),
    ]
    fx_rows = [
        fa.parse_cfets_index_announcement(arts["cfets_sep.txt"], release_id="d6b-cfets-2026-09",
                                          report_month=SEP),
        fa.parse_cfets_index_announcement(arts["cfets_oct.txt"], release_id="d6b-cfets-2026-10",
                                          report_month=OCT),
        *fa.parse_fx_bilateral_archive(arts["fx_sep.csv"], release_id="d6b-fx-2026-09",
                                       report_month=SEP),
        *fa.parse_fx_bilateral_archive(arts["fx_oct.csv"], release_id="d6b-fx-2026-10",
                                       report_month=OCT),
    ]
    calendars = fa.parse_trading_calendar_archive(arts["cal.csv"], require_verifiable=True)

    safe_releases = [
        ab.build_release_from_artifact(arts["cb_sep.csv"],
                                       **safe_rel_kwargs("d6b-safe-cb-2026-09",
                                                         "SAFE 涉外收付款 2026-09 归档样式",
                                                         date(2026, 10, 16),
                                                         datetime(2026, 10, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cb_oct.csv"],
                                       **safe_rel_kwargs("d6b-safe-cb-2026-10",
                                                         "SAFE 涉外收付款 2026-10 归档样式",
                                                         date(2026, 11, 16),
                                                         datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cv_sep.csv"],
                                       **safe_rel_kwargs("d6b-safe-cv-2026-09",
                                                         "SAFE 银行结售汇 2026-09 归档样式",
                                                         date(2026, 10, 16),
                                                         datetime(2026, 10, 17, 9, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(arts["cv_oct.csv"],
                                       **safe_rel_kwargs("d6b-safe-cv-2026-10",
                                                         "SAFE 银行结售汇 2026-10 归档样式",
                                                         date(2026, 11, 16),
                                                         datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))),
    ]
    cb_rows = (
        sa.parse_safe_crossborder_archive(arts["cb_sep.csv"], release_id="d6b-safe-cb-2026-09")
        + sa.parse_safe_crossborder_archive(arts["cb_oct.csv"], release_id="d6b-safe-cb-2026-10")
    )
    cv_rows = (
        sa.parse_safe_conversion_archive(arts["cv_sep.csv"], release_id="d6b-safe-cv-2026-09")
        + sa.parse_safe_conversion_archive(arts["cv_oct.csv"], release_id="d6b-safe-cv-2026-10")
    )
    sa.check_safe_subitem_reconciliation(cb_rows, child_items=CB_ITEMS, require_complete=True)
    sa.check_safe_scope_reconciliation(cv_rows, require_complete=True)

    fx_pub = fa.publish_fx_archive_batches(
        root / "fx_batches", batch_prefix="d6b-e2e-fx", releases=fx_releases,
        calendar_entries=calendars, fx_rows=fx_rows,
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8))
    safe_pub = sa.publish_safe_archive_batches(
        root / "safe_batches", batch_prefix="d6b-e2e-safe", releases=safe_releases,
        crossborder_rows=cb_rows, conversion_rows=cv_rows,
        published_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))

    fx_monthly = _mod("fx_monthly")
    safe_view = _mod("safe_view")
    fx_store = fx_monthly.FxStore()
    fx_store.load([fx_pub.calendar_manifest.path, fx_pub.fx_manifest.path])
    safe_store = safe_view.SafeStore()
    safe_store.load([safe_pub.crossborder_manifest.path, safe_pub.conversion_manifest.path])
    return {
        "fx_store": fx_store, "safe_store": safe_store, "fx_pub": fx_pub, "safe_pub": safe_pub,
    }


def _build_official(rs, world, *, as_of):
    specs = (*rs.DEFAULT_SAFE_SPECS,
             rs.SafeMetricSpec(key="fx_conversion_bank_self_cny",
                               object_name="safe.fx_conversion_monthly",
                               item="total", scope="bank_self", currency="CNY"))
    return rs.build_report_snapshot(
        report_month=OCT, base_month=SEP, report_kind="official", report_version=1,
        rules_version="v1.1", fx_store=world["fx_store"], safe_store=world["safe_store"],
        safe_specs=specs, as_of=as_of,
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))


def _official_loop(root: Path, as_of: datetime) -> dict:
    rs = _mod("report_snapshot")
    renderer = _mod("renderer")
    world = _build_world(root)
    built = _build_official(rs, world, as_of=as_of)
    written = rs.write_report_snapshot(built, root / "report_root")
    all_dirs = [*world["fx_pub"].batch_dirs[1:], *world["safe_pub"].batch_dirs[1:]]
    refs = rs.verify_snapshot_inputs(written.snapshot, all_dirs)
    rendered = renderer.render_report(written.snapshot_dir)
    written_r = renderer.write_rendered_report(rendered, root / "render_root")
    verified = renderer.verify_rendered_report(written_r.render_dir, snapshot_dir=written.snapshot_dir)
    return {"world": world, "built": built, "written": written, "refs": refs,
            "rendered": rendered, "written_r": written_r, "verified": verified}


def test_d6b_e2e_verified_date_only_boundary_2026_11_16_vs_11_17(tmp_path):
    rs = _mod("report_snapshot")
    renderer = _mod("renderer")
    world = _build_world(tmp_path / "w")
    flash_as_of = datetime(2026, 11, 16, 18, 0, tzinfo=TZ8)

    flash = rs.build_report_snapshot(
        report_month=OCT, base_month=SEP, report_kind="flash", report_version=1,
        rules_version="v1.1", fx_store=world["fx_store"], safe_store=world["safe_store"],
        as_of=flash_as_of, generated_at=datetime(2026, 11, 16, 19, 0, tzinfo=TZ8))
    assert flash.snapshot_status == "ready" and flash.ready_for_render is True
    prov = flash.payload["sections"]["fx"]["provenance"]
    assert len(prov["verifiable_source"]) == 6 and prov["synthetic_fixture"] == []

    blocked = _build_official(rs, world, as_of=flash_as_of)
    assert blocked.snapshot_status == "blocked" and blocked.ready_for_render is False
    codes = [b.get("code") for b in blocked.blockers]
    assert "SAFE_OBSERVATION_MISSING" in codes, codes
    written_blocked = rs.write_report_snapshot(
        blocked, tmp_path / "blocked_root", allow_blocked=True)
    with pytest.raises(renderer.RenderError) as exc:
        renderer.render_report(written_blocked.snapshot_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"

    released = _build_official(rs, world, as_of=datetime(2026, 11, 17, 0, 0, tzinfo=TZ8))
    assert released.snapshot_status == "ready" and released.ready_for_render is True
    assert released.blockers == ()


def test_d6b_e2e_verifiable_source_official_v1_closed_loop(tmp_path):
    result = _official_loop(tmp_path / "r", datetime(2026, 11, 17, 0, 0, tzinfo=TZ8))
    built = result["built"]
    assert built.snapshot_status == "ready" and built.ready_for_render is True
    assert built.blockers == ()
    prov = built.payload["sections"]["fx"]["provenance"]
    assert len(prov["verifiable_source"]) == 6 and prov["synthetic_fixture"] == []
    refs = result["refs"]
    assert len(refs) == 4
    assert {ref.dataset for ref in refs} == {
        "fx.price_month_end", "ref.trading_calendar",
        "safe.crossborder_monthly", "safe.fx_conversion_monthly"}

    markdown = result["rendered"].markdown
    for token in ("103.77", "+0.55%", "-0.98%", "+3,697.00 亿元", "+5,170.00 亿元",
                  "涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。"):
        assert token in markdown, token
    head_31 = "## 三、实际换汇（SAFE 结售汇）· 3.1 银行代客结售汇（主体）"
    head_32 = "### 3.2 全口径与银行自身结售汇（对照，不得替代代客口径）"
    head_4 = "## 四、宏观基本面与中美 10Y 利差"
    assert head_31 in markdown and head_32 in markdown and head_4 in markdown
    assert markdown.index(head_31) < markdown.index(head_32) < markdown.index(head_4)
    block_31 = markdown[markdown.index(head_31):markdown.index(head_32)]
    block_32 = markdown[markdown.index(head_32):markdown.index(head_4)]
    assert "fx_conversion_customer_cny" in block_31
    assert "fx_conversion_all_cny" not in block_31 and "fx_conversion_bank_self_cny" not in block_31
    assert "fx_conversion_all_cny" in block_32 and "fx_conversion_bank_self_cny" in block_32

    assert "⚠ 本期含合成夹具来源数据" not in markdown
    assert "—（本期无合成夹具条目）" in markdown
    assert "—（本期无可核验来源条目）" not in markdown
    assert result["verified"].render_dir == result["written_r"].render_dir


def test_d6b_e2e_verifiable_source_official_v1_byte_for_byte_determinism(tmp_path):
    as_of = datetime(2026, 11, 17, 0, 0, tzinfo=TZ8)
    first = _official_loop(tmp_path / "a", as_of)
    second = _official_loop(tmp_path / "b", as_of)

    def files_of(path: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(path.iterdir()) if p.is_file()}

    snap_a, snap_b = files_of(first["written"].snapshot_dir), files_of(second["written"].snapshot_dir)
    assert snap_a.keys() == snap_b.keys() and snap_a
    assert snap_a == snap_b
    rend_a, rend_b = files_of(first["written_r"].render_dir), files_of(second["written_r"].render_dir)
    assert rend_a.keys() == rend_b.keys() and rend_a
    assert rend_a == rend_b
    assert first["rendered"].markdown_bytes == second["rendered"].markdown_bytes
    assert first["rendered"].render_sha256 == second["rendered"].render_sha256
    assert first["written"].manifest_sha256 == second["written"].manifest_sha256


# --------------------------------------------------------------------------- #
# 9. D6b 复审建议 1 防御回归（Task D6c）
# --------------------------------------------------------------------------- #
def test_d6c_s1_safe_amount_to_mn_huge_int_overflow_maps_to_value_invalid():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    for huge in (10 ** 400, -(10 ** 400)):
        with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
            fa.safe_amount_to_mn(huge, original_unit="亿元", currency="CNY")


def test_d6c_s1_subitem_reconciliation_strips_parent_item():
    fa = _mod("safe_adapter")
    rows = [
        _cb_row("goods", 2500000.0, 2050000.0),
        _cb_row("services", 320000.0, 410000.0),
        _cb_row("total", 2820000.0, 2460000.0),
    ]
    assert fa.check_safe_subitem_reconciliation(
        rows, parent_item="  total  ", child_items=("goods", "services"), require_complete=True) is None
    bad = list(rows[:-1]) + [_cb_row("total", 2820000.5, 2460000.0)]
    with pytest.raises(Exception) as exc:
        fa.check_safe_subitem_reconciliation(
            bad, parent_item="  total  ", child_items=("goods", "services"))
    assert exc.value.code == "ADAPTER_RECONCILIATION_MISMATCH"
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.check_safe_subitem_reconciliation(rows, parent_item="total", child_items=(" total ",))


def test_d6c_s1_reconciliation_rejects_non_finite_amounts():
    fa = _mod("safe_adapter")
    for bad_value in (float("nan"), float("inf")):
        cb_rows = [
            _cb_row("goods", 2500000.0, 2050000.0),
            _cb_row("services", bad_value, 410000.0),
            _cb_row("total", 2820000.0, 2460000.0),
        ]
        with _expect("ADAPTER_VALUE_INVALID"):
            fa.check_safe_subitem_reconciliation(
                cb_rows, child_items=("goods", "services"), require_complete=True)
        cv_rows = [
            _cv_row("total", 1450000.0, 1150000.0, scope="customer"),
            _cv_row("total", bad_value, 296500.0, scope="bank_self"),
            _cv_row("total", 1816200.0, 1446500.0, scope="all"),
        ]
        with _expect("ADAPTER_VALUE_INVALID"):
            fa.check_safe_scope_reconciliation(cv_rows, require_complete=True)


# --------------------------------------------------------------------------- #
# 10. D6c 复审建议 1 回归（Task D6d）
# --------------------------------------------------------------------------- #
def test_d6d_s1_safe_section_has_top_level_status_and_fx_uses_flash_status(tmp_path):
    rs = _mod("report_snapshot")
    world = _build_world(tmp_path / "w")
    built = _build_official(rs, world, as_of=datetime(2026, 11, 17, 0, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready" and built.blockers == ()
    sections = built.payload["sections"]
    assert "status" not in sections["fx"] and "flash_status" in sections["fx"]
    assert sections["safe"]["status"] == "ok"
    assert isinstance(sections["safe"]["metrics"], dict) and sections["safe"]["metrics"]


def _make_xlsx(sheets):
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _rows) in enumerate(sheets, 1)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i, _ in enumerate(sheets, 1)) + '</Relationships>')
        for i, (_name, rows) in enumerate(sheets, 1):
            xml = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
            for rno, row in enumerate(rows, 1):
                xml.append(f'<row r="{rno}">')
                for cno, val in enumerate(row, 1):
                    col = chr(64 + cno)
                    if val == "":
                        continue
                    if isinstance(val, (int, float)):
                        xml.append(f'<c r="{col}{rno}"><v>{val}</v></c>')
                    else:
                        text = str(val).replace("&", "&amp;").replace("<", "&lt;")
                        xml.append(f'<c r="{col}{rno}" t="inlineStr"><is><t>{text}</t></is></c>')
                xml.append('</row>')
            xml.append('</sheetData></worksheet>')
            z.writestr(f"xl/worksheets/sheet{i}.xml", "".join(xml))
    return buf.getvalue()


def _safe_conversion_xlsx_bytes():
    serial = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [
        ["银行结售汇数据（以人民币计价）"],
        ["单位：亿元人民币"],
        ["项目", "", serial],
        ["一、结汇", "", 18162],
        ["(一）银行自身", "", 3662],
        ["(二）银行代客", "", 14500],
        ["二、售汇", "", 14465],
        ["(一）银行自身", "", 2965],
        ["(二）银行代客", "", 11500],
    ]
    return _make_xlsx([("以人民币计价（月度）", rows)])


def test_d8b2_parse_safe_conversion_xlsx_in_memory_and_scope_reconciliation():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    art = _artifact(ab, _safe_conversion_xlsx_bytes(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    rows = fa.parse_safe_conversion_xlsx(art, release_id="d8b2-safe-cv")
    assert len(rows) == 3
    by_scope = {r.scope.value: r for r in rows}
    assert by_scope["all"].settlement_mn == 1816200.0 and by_scope["all"].sale_mn == 1446500.0
    assert by_scope["customer"].settlement_mn == 1450000.0
    assert rows[0].source_locator.startswith("xlsx:以人民币计价（月度）:row=")
    assert rows[0].original_unit == "亿元" and rows[0].conversion_basis == "1 亿元 = 100 百万 CNY"
    fa.check_safe_scope_reconciliation(rows, require_complete=True)


def test_d8b2_xlsx_zip_guard_media_and_corrupt_rejected(monkeypatch):
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        fa.parse_safe_conversion_xlsx(_artifact(ab, "a,b\n"), release_id="r")
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_conversion_xlsx(_artifact(ab, b"PK\x03\x04broken", media_type=media), release_id="r")
    import io, zipfile
    buf = io.BytesIO(_safe_conversion_xlsx_bytes())
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("../evil.xml", b"x")
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_conversion_xlsx(_artifact(ab, buf.getvalue(), media_type=media), release_id="r")
    monkeypatch.setattr(fa, "_XLSX_MAX_ENTRIES", 2)
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_conversion_xlsx(_artifact(ab, _safe_conversion_xlsx_bytes(), media_type=media), release_id="r")
    monkeypatch.setattr(fa, "_XLSX_MAX_ENTRIES", 200)
    monkeypatch.setattr(fa, "_XLSX_MAX_BYTES", 64)
    with _expect("ADAPTER_PARSE_FAILED"):
        fa.parse_safe_conversion_xlsx(_artifact(ab, _safe_conversion_xlsx_bytes(), media_type=media), release_id="r")


def test_d8b2_parse_safe_crossborder_xlsx_in_memory():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    serial = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [
        ["银行代客涉外收付款数据（以人民币计价）"],
        ["单位：亿元人民币"],
        ["项目", "", serial],
        ["银行代客涉外收入", "", 25000],
        ["银行代客涉外支出", "", 20500],
    ]
    art = _artifact(ab, _make_xlsx([("以人民币计价（月度）", rows)]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    parsed = fa.parse_safe_crossborder_xlsx(art, release_id="d8b2-safe-cb")
    assert len(parsed) == 1 and parsed[0].income_mn == 2500000.0 and parsed[0].expenditure_mn == 2050000.0
    assert parsed[0].scope == "customer" and parsed[0].item == "total"


def test_d8b2_xlsx_negative_amount_rejected():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    serial = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [["银行结售汇数据（以人民币计价）"], ["单位：亿元人民币"], ["项目", "", serial],
            ["一、结汇", "", -1], ["(一）银行自身", "", 1], ["(二）银行代客", "", 2],
            ["二、售汇", "", 3], ["(一）银行自身", "", 1], ["(二）银行代客", "", 2]]
    art = _artifact(ab, _make_xlsx([("以人民币计价（月度）", rows)]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    with _expect("ADAPTER_VALUE_INVALID"):
        fa.parse_safe_conversion_xlsx(art, release_id="r")


def test_d8b2_crossborder_xlsx_chinese_ordinal_pairing():
    ab = _mod("adapter_base")
    fa = _mod("safe_adapter")
    serial = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [["银行代客涉外收付款数据（以人民币计价）"], ["单位：亿元人民币"], ["项目", "", serial],
            ["一、收入", "", 25000], ["二、支出", "", 20500]]
    art = _artifact(ab, _make_xlsx([("以人民币计价（月度）", rows)]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    parsed = fa.parse_safe_crossborder_xlsx(art, release_id="r")
    assert len(parsed) == 1 and parsed[0].income_mn == 2500000.0 and parsed[0].expenditure_mn == 2050000.0


def test_d11_safe_crossborder_xls_media_magic_gates():
    ab = _mod("adapter_base")
    sa = _mod("safe_adapter")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        sa.parse_safe_crossborder_xls(_artifact(ab, b"PK\x03\x04", media_type="application/vnd.ms-excel"), release_id="r")
    with _expect("ADAPTER_FORMAT_UNSUPPORTED"):
        sa.parse_safe_crossborder_xls(_artifact(ab, b"\xd0\xcf\x11\xe0", media_type="text/csv"), release_id="r")
    with _expect("ADAPTER_PARSE_FAILED"):
        sa.parse_safe_crossborder_xls(_artifact(ab, b"\xd0\xcf\x11\xe0" + b"\x00" * 100, media_type="application/vnd.ms-excel"), release_id="r")


def test_d11_safe_crossborder_xls_positive_and_negative(monkeypatch):
    import sys, types, datetime
    class Sheet:
        name = "以人民币计值（月度）"; nrows = 6; ncols = 2
        def cell_value(self, r, c): return [[ "银行代客涉外收付款", "" ],["单位：亿元人民币", ""],["项目", 46000.0],["一、收入", 100.0],["二、支出", 80.0],["1.货物贸易收入", 60.0]][r][c]
        def cell_type(self, r, c): return 3 if (r == 2 and c == 1) else 2
    class Book:
        datemode = 0
        def sheets(self): return [Sheet()]
    mod = types.SimpleNamespace(XL_CELL_DATE=3, XL_CELL_NUMBER=2,
        xldate_as_datetime=lambda v, d: datetime.datetime(2026, 11, 1),
        open_workbook=lambda **kw: Book())
    monkeypatch.setitem(sys.modules, "xlrd", mod)
    ab, sa = _mod("adapter_base"), _mod("safe_adapter")
    rows = sa.parse_safe_crossborder_xls(_artifact(ab, b"\xd0\xcf\x11\xe0" + b"x" * 20, media_type="application/vnd.ms-excel"), release_id="r")
    assert len(rows) == 1 and rows[0].period_month == datetime.date(2026, 11, 1)
    assert rows[0].scope == "customer" and rows[0].item == "total" and rows[0].currency == "CNY"
    assert rows[0].income_mn == pytest.approx(10000.0) and rows[0].source_locator == "xls:以人民币计值（月度）:row=4"
    Sheet.cell_value = lambda self, r, c: -1.0 if (r == 3 and c == 1) else ([[ "银行代客涉外收付款", "" ],["单位：亿元人民币", ""],["项目", 46000.0],["一、收入", 100.0],["二、支出", 80.0],["1.货物贸易收入", 60.0]][r][c])
    with _expect("ADAPTER_VALUE_INVALID"):
        sa.parse_safe_crossborder_xls(_artifact(ab, b"\xd0\xcf\x11\xe0" + b"x" * 20, media_type="application/vnd.ms-excel"), release_id="r")
