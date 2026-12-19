"""D8 真实原件校准执行器离线单测（纯合成输入，零真实数据）。"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rmb_fx_real_origin_calibrate.py"


def _calib():
    if not SCRIPT.exists():
        raise ModuleNotFoundError("scripts/rmb_fx_real_origin_calibrate.py")
    spec = importlib.util.spec_from_file_location("rmb_fx_real_origin_calibrate", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _ask_redaction(text):
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tests.test_rmb_fx_spec_traceability import check_redaction
    return check_redaction(text)


TZ8 = timezone.utc.utc.tzinfo if False else timezone.utc
FETCH = "2026-10-30T18:00:00+08:00"
GEN = "2026-10-30T19:00:00+08:00"


def _write_input(input_dir, files):
    input_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        p = input_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return input_dir


def _entry(input_dir, aid, family, rel, media="text/csv", **over):
    p = input_dir / rel
    data = p.read_bytes() if p.is_file() else b""
    e = {
        "artifact_id": aid, "family": family, "file_name": rel, "media_type": media,
        "byte_size": len(data), "raw_sha256": hashlib.sha256(data).hexdigest(),
        "source_authority": "CFETS", "source_url": "https://example.org/public",
        "source_vintage": "D8 synthetic fixture", "source_timezone": "Asia/Shanghai",
        "availability_basis": "verified_timestamp",
        "published_at": FETCH, "fetched_at": FETCH,
        "period_start": "2026-10-01", "period_end": "2026-10-31",
        "redistribution_allowed": True,
    }
    e.update(over)
    return e


def _manifest(input_dir, entries, **top):
    m = {"schema_version": "d8-manifest-v1", "generated_at": GEN,
         "operator": "d8-synthetic-fixture", "artifacts": entries}
    m.update(top)
    p = input_dir / "manifest.json"
    p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    return p


def _fx_calendar_csv():
    return ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
            "cal-cny-2026,fx.usd_cny,2026-10-30,true,CFETS 官方交易日历 2026 银行间市场公告版,2026-01-01,2026-12-31\n")


def _safe_conversion_csv():
    return ("period_month,item,scope,currency,original_unit,settlement,sale\n"
            "2026-10, total,customer,CNY,亿元,11300.00,10000.00\n".replace("2026-10, total", "2026-10,total"))


def _macro_series_csv():
    return ("series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,"
            "provider,definition,tenor,source_series_code\n"
            "cn_cpi_yoy,居民消费价格同比,CN,price,M,yoy_pct,pct,NSA,NBS,D8合成周知口径,,CPI\n")


def _yield_calendar_csv():
    return ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
            "cal-cn-bond-2026,yield.cn_10y,2026-10-30,true,中债估值中心 2026 年银行间债市交易日历,2026-01-01,2026-12-31\n")


def _onoffshore_csv():
    return ("series_id,quote_timestamp,quote_timezone,quote_direction,value,unit,status,venue\n"
            "fx.usd_cny,2026-10-30T17:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n")


def _all_five_files():
    return {
        "fx/cal.csv": _fx_calendar_csv(),
        "safe/cv.csv": _safe_conversion_csv(),
        "macro/series.csv": _macro_series_csv(),
        "yield/ycal.csv": _yield_calendar_csv(),
        "on/quote.csv": _onoffshore_csv(),
    }


def test_d8_calib_all_five_families_synthetic_end_to_end_and_hash_unchanged(tmp_path):
    c = _calib()
    files = {
        "fx/cfets.html": "<html><body><p>截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末上涨0.55%。</p></body></html>",
        "fx/bilateral.csv": "series_id,observed_date,value,quote_direction,time_basis\n"
            "fx.usd_cny,2026-10-30,7.1200,cny_per_usd,16:30 CST closing\n"
            "fx.usd_cnh,2026-10-30,7.1265,cny_per_usd,17:00 HKT closing\n",
        "fx/cal.csv": "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
            "cal-cny-2026,fx.usd_cny,2026-10-30,true,CFETS 官方交易日历 2026 银行间市场公告版,2026-01-01,2026-12-31\n"
            "cal-cnh-2026,fx.usd_cnh,2026-10-30,true,香港离岸市场 2026 交易日历公告版,2026-01-01,2026-12-31\n"
            "cal-cfets-2026,cfets.rmb_index,2026-10-30,true,CFETS 2026 年月末人民币汇率指数发布日历,2026-01-01,2026-12-31\n",
        "safe/cb.csv": "period_month,item,currency,scope,original_unit,income,expenditure\n"
            "2026-10,total,CNY,customer,亿元,51330.00,46160.00\n"
            "2026-10,goods,CNY,customer,亿元,40000.00,36000.00\n"
            "2026-10,services,CNY,customer,亿元,11330.00,10160.00\n",
        "safe/cv.csv": "period_month,item,scope,currency,original_unit,settlement,sale\n"
            "2026-10,total,customer,CNY,亿元,16800.00,13500.00\n"
            "2026-10,total,bank_self,CNY,亿元,1362.00,965.00\n"
            "2026-10,total,all,CNY,亿元,18162.00,14465.00\n",
        "macro/series.csv": "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
            "cn_cpi_yoy,居民消费价格同比,CN,price,M,yoy_pct,pct,NSA,NBS,国家统计局月度CPI同比,,CPI\n"
            "us_fed_upper,美国联邦基金利率上限,US,external,E,level,pct,NA,FED,美联储政策利率阶梯上限,,DFEDTARU\n"
            "cn_ind_ytd_yoy,工业增加值累计同比,CN,demand,M,ytd_yoy_pct,pct,NSA,NBS,国家统计局1-2月合并累计,,IND_YTD\n",
        "macro/obs.csv": "series_id,period_start,period_end,observation_date,value,unit,status\n"
            "cn_cpi_yoy,2026-10-01,2026-10-31,,0.4,pct,reported\n"
            "us_fed_upper,2026-10-15,2026-10-15,2026-10-15,4.25,pct,reported\n"
            "cn_ind_ytd_yoy,2026-01-01,2026-02-28,,5.8,pct,reported\n",
        "yield/ydaily.csv": "series_id,observation_date,value,unit,status\n"
            "yield.cn_10y,2026-10-30,2.15,pct,reported\n"
            "yield.us_10y,2026-10-30,4.28,pct,reported\n",
        "yield/ycal.csv": "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
            "cal-cn-bond-2026,yield.cn_10y,2026-10-30,true,中债估值中心 2026 年银行间债市交易日历,2026-01-01,2026-12-31\n"
            "cal-us-tsy-2026,yield.us_10y,2026-10-30,true,美国财政部 2026 年国债市场交易日历,2026-01-01,2026-12-31\n",
        "on/quote.csv": "series_id,quote_timestamp,quote_timezone,quote_direction,value,unit,status,venue\n"
            "fx.usd_cny,2026-10-30T17:30:00+08:00,Asia/Shanghai,cny_per_usd,7.1200,cny_per_usd,reported,CFETS\n"
            "fx.usd_cnh,2026-10-30T17:30:00+08:00,Asia/Hong_Kong,cny_per_usd,7.1265,cny_per_usd,reported,Reuters\n",
    }
    inp = _write_input(tmp_path / "in", files)
    fx_url = "https://www.chinamoney.com.cn/english/bmkidxrud/20261102/sample.html"
    entries = [
        _entry(inp, "cfets", "fx_cfets", "fx/cfets.html", media="text/html", source_url=fx_url,
               headlines=[{"metric": "cfets.value", "expected": 103.77, "tolerance": 1e-6}]),
        _entry(inp, "bilateral", "fx_bilateral", "fx/bilateral.csv", source_url=fx_url),
        _entry(inp, "fxcal", "fx_calendar", "fx/cal.csv", source_url=fx_url),
        _entry(inp, "safe-cb", "safe_crossborder", "safe/cb.csv",
               subitem_rules=[{"parent_item": "total", "child_items": ["goods", "services"]}],
               headlines=[{"metric": "safe.net_mn", "expected": 517000.0, "tolerance": 1e-6}]),
        _entry(inp, "safe-cv", "safe_conversion", "safe/cv.csv"),
        _entry(inp, "macro-ser", "macro_series", "macro/series.csv"),
        _entry(inp, "macro-obs", "macro_observation", "macro/obs.csv",
               period_start="2026-01-01", period_end="2026-10-31"),
        _entry(inp, "yield-d", "yield_daily", "yield/ydaily.csv"),
        _entry(inp, "yield-c", "yield_calendar", "yield/ycal.csv"),
        _entry(inp, "on-quote", "onoffshore_quote", "on/quote.csv"),
    ]
    _manifest(inp, entries)
    before = {p.name: p.read_bytes() for p in inp.rglob("*") if p.is_file()}
    out = tmp_path / "out"
    r = c.run_calibration(inp, output_dir=out)
    assert r["overall_status"] == "PASS", " ".join(f"{a['artifact_id']}:{a['status']}:{a['blocked_or_error_code']}" for a in r["artifacts"] if a["status"] != "PASS")
    assert r["exit_code"] == 0
    assert len(r["artifacts"]) == 10
    assert all(a["status"] == "PASS" for a in r["artifacts"]), r
    assert all(a["hash_unchanged"] is True for a in r["artifacts"])
    assert r["hash_unchanged_all"] is True
    for g in ("fx", "safe", "macro", "yield", "onoffshore"):
        assert list((out / "tmp_batches" / g).rglob("manifest.json")), (g, list((out / "tmp_batches").rglob("*")))
        assert list((out / "tmp_batches" / g).rglob("rows.parquet"))
    assert all(a["provenance_tier"] == "verifiable_source" for a in r["artifacts"] if a["family"].startswith("fx_"))
    assert all(r["replay"][g]["status"] == "PASS" for g in ("fx", "safe", "macro", "yield", "onoffshore")), r.get("replay")
    assert set(r["replay"]["fx"]["series_checked"]) == {"cfets.rmb_index", "fx.usd_cny", "fx.usd_cnh"}
    assert r["replay"]["fx"]["visible_count"] >= 3
    assert r["replay"]["macro"]["queries_executed"] >= 3
    assert "workspace_rows" in r["replay"]["macro"]
    assert all("error" not in v for v in r["replay"].values() if isinstance(v, dict))
    byid = {a["artifact_id"]: a for a in r["artifacts"]}
    assert byid["cfets"]["unique_logical_key_count"] == 1
    assert byid["cfets"]["status_distribution"]["reported"] == 1
    assert byid["safe-cb"]["reconciliation_summary"]["checked_groups"] == 1
    assert byid["safe-cb"]["reconciliation_summary"]["hard_pass_groups"] == 1
    from src.domains.rmb_fx import parquet_batch as pb
    fx_series = set()
    for mp in (out / "tmp_batches" / "fx").rglob("manifest.json"):
        man = pb.read_manifest(mp.parent)
        if man.object_name == "fx.price_month_end":
            fx_series |= {row["series_id"] for row in pb.read_rows(man.path)}
    assert "cfets.rmb_index" in fx_series
    assert all(p.read_bytes() == before[p.name] for p in inp.rglob("*") if p.is_file())
    assert _ask_redaction((out / "calibration_summary.json").read_text(encoding="utf-8")) == []
    assert _ask_redaction((out / "calibration_summary.md").read_text(encoding="utf-8")) == []


def test_d8_calib_partial_families_marks_missing_groups_unverified(tmp_path):
    c = _calib()
    inp = _write_input(tmp_path / "in", {"fx/cal.csv": _fx_calendar_csv(), "safe/cv.csv": _safe_conversion_csv()})
    _manifest(inp, [
        _entry(inp, "fx-cal", "fx_calendar", "fx/cal.csv"),
        _entry(inp, "safe-cv", "safe_conversion", "safe/cv.csv"),
    ])
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    by = {f["group"]: f for f in r["families"]}
    assert by["macro"]["status"] == "UNVERIFIED"
    assert by["yield"]["status"] == "UNVERIFIED"
    assert by["onoffshore"]["status"] == "UNVERIFIED"
    md = (tmp_path / "out" / "calibration_summary.md").read_text(encoding="utf-8")
    assert "未验证" in md

    # 多份 macro_series 合并 + 通用 M/E 回放
    inp2 = _write_input(tmp_path / "in2", {
        "macro/s1.csv": "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
                        "custom_m_idx,自定义月频,CN,price,M,level,pct,NSA,TEST,自定义月频序列,,CM\n",
        "macro/s2.csv": "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
                        "custom_e_rate,自定义事件频,US,external,E,level,pct,NA,TEST,自定义事件序列,,CE\n",
        "macro/o.csv": "series_id,period_start,period_end,observation_date,value,unit,status\n"
                       "custom_m_idx,2026-10-01,2026-10-31,,0.4,pct,reported\n"
                       "custom_e_rate,2026-10-15,2026-10-15,2026-10-15,4.25,pct,reported\n",
    })
    _manifest(inp2, [
        _entry(inp2, "ms1", "macro_series", "macro/s1.csv"),
        _entry(inp2, "ms2", "macro_series", "macro/s2.csv"),
        _entry(inp2, "mo", "macro_observation", "macro/o.csv",
               period_start="2026-10-01", period_end="2026-10-31"),
    ])
    r2 = c.run_calibration(inp2, output_dir=tmp_path / "out2")
    assert r2["overall_status"] == "PASS" and r2["exit_code"] == 0, r2
    assert r2["replay"]["macro"]["status"] == "PASS"
    assert r2["replay"]["macro"]["queries_executed"] >= 2
    assert r2["replay"]["macro"]["workspace_rows"] == 2
    bad_parser = _write_input(tmp_path / "in_bad_fmt", {"macro/s.csv": _macro_series_csv()})
    _manifest(bad_parser, [_entry(bad_parser, "bad-fmt", "macro_series", "macro/s.csv", parser_format="evil")])
    r_bad = c.run_calibration(bad_parser, output_dir=tmp_path / "out_bad_fmt")
    assert any(b["blocked_code"] == "CALIB_MANIFEST_INVALID" for b in r_bad["blocked_records"])
    for tag, extra in (("missing-series", {}), ("bad-freq", {"series_id": "x_idx", "frequency": "D"})):
        bad_fred = _write_input(tmp_path / ("in_" + tag), {"macro/o.csv": "observation_date,DFEDTARU\n2026-01-01,1\n"})
        _manifest(bad_fred, [_entry(bad_fred, tag, "macro_observation", "macro/o.csv",
                                    parser_format="fred_macro_csv", **extra)])
        r_bad_fred = c.run_calibration(bad_fred, output_dir=tmp_path / ("out_" + tag))
        assert any(b["blocked_code"] == "CALIB_MANIFEST_INVALID" for b in r_bad_fred["blocked_records"])
    by2 = {f["group"]: f for f in r2["families"]}
    assert all(by2[g]["status"] == "UNVERIFIED" for g in ("fx", "safe", "yield", "onoffshore"))


def test_d8_calib_missing_dir_missing_manifest_empty_artifacts_blocked(tmp_path):
    c = _calib()
    # missing input dir
    r1 = c.run_calibration(tmp_path / "nope", output_dir=tmp_path / "o1")
    assert r1["overall_status"] == "BLOCKED"
    assert r1["blocked_records"][0]["blocked_code"] == "CALIB_INPUT_DIR_MISSING"
    assert c.main(["--input-dir", str(tmp_path / "nope"), "--output-dir", str(tmp_path / "o1x")]) == 2
    # missing manifest
    inp2 = _write_input(tmp_path / "in2", {"fx/cal.csv": _fx_calendar_csv()})
    r2 = c.run_calibration(inp2, output_dir=tmp_path / "o2")
    assert r2["overall_status"] == "BLOCKED"
    assert r2["blocked_records"][0]["blocked_code"] == "CALIB_MANIFEST_MISSING"
    # invalid JSON / NaN
    (inp2 / "manifest.json").write_text("{bad", encoding="utf-8")
    assert c.run_calibration(inp2, output_dir=tmp_path / "o2b")["blocked_records"][0]["blocked_code"] == "CALIB_MANIFEST_INVALID"
    (inp2 / "manifest.json").write_text('{"schema_version":"d8-manifest-v1","generated_at":"2026-10-30T19:00:00+08:00","operator":"x","artifacts":NaN}', encoding="utf-8")
    assert c.run_calibration(inp2, output_dir=tmp_path / "o2c")["blocked_records"][0]["blocked_code"] == "CALIB_MANIFEST_INVALID"
    # empty artifacts
    _manifest(inp2, [])
    r3 = c.run_calibration(inp2, output_dir=tmp_path / "o3")
    assert r3["overall_status"] == "BLOCKED"
    assert r3["blocked_records"][0]["blocked_code"] == "CALIB_MANIFEST_EMPTY"


def test_d8_calib_symlink_escape_zero_byte_size_and_hash_mismatch_blocked(tmp_path):
    c = _calib()
    inp = tmp_path / "in"
    outside = _write_input(tmp_path / "outside", {"secret.txt": "synthetic"})
    inp.mkdir()
    (inp / "link.csv").symlink_to(outside / "secret.txt")
    (inp / "mlink.csv").symlink_to(outside / "secret.txt")
    (inp / "empty.csv").write_bytes(b"")
    (inp / "good.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    entries = [
        _entry(inp, "link", "fx_calendar", "link.csv", byte_size=9),
        _entry(inp, "mlink", "macro_series", "mlink.csv", byte_size=8),
        _entry(inp, "empty", "fx_calendar", "empty.csv", byte_size=1, raw_sha256="0" * 64),
        _entry(inp, "size", "fx_calendar", "good.csv", byte_size=99),
        _entry(inp, "sha", "fx_calendar", "good.csv", raw_sha256="f" * 64),
        _entry(inp, "missing", "fx_calendar", "missing.csv", byte_size=1, raw_sha256="a" * 64),
    ]
    _manifest(inp, entries)
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    codes = {b["blocked_code"] for b in r["blocked_records"]}
    assert {"CALIB_SYMLINK_ESCAPE", "CALIB_RAW_EMPTY", "CALIB_BYTE_SIZE_MISMATCH",
            "CALIB_RAW_HASH_MISMATCH", "CALIB_RAW_MISSING"} <= codes
    assert r["exit_code"] == 2
    assert "CALIB_SYMLINK_ESCAPE" in {b["blocked_code"] for b in r["blocked_records"]}
    for a in r["artifacts"]:
        if a["status"] == "BLOCKED":
            assert a.get("blocked_or_error_code")
            assert isinstance(a["period_coverage"], str) and ".." in a["period_coverage"]

    # manifest.json 本身为逃出 input_dir 的符号链接
    real = _write_input(tmp_path / "manifest_outside", {"m.json": "{}"})
    inp2 = _write_input(tmp_path / "in_symlink", {"ok.csv": "a,b\n1,2\n"})
    m = _manifest(inp2, [_entry(inp2, "ok", "fx_calendar", "ok.csv")])
    m.unlink()
    m.symlink_to(real / "m.json")
    r2 = c.run_calibration(inp2, output_dir=tmp_path / "out2")
    assert "CALIB_SYMLINK_ESCAPE" in {b["blocked_code"] for b in r2["blocked_records"]}
    assert r2["exit_code"] == 2

    # 解析中途篡改原件：pre != post，必须 FAIL/EXIT=1，且不进入 blocked_records
    inp3 = _write_input(tmp_path / "in_mutate", {"a.csv": "a,b\n1,2\n"})
    _manifest(inp3, [_entry(inp3, "aa", "fx_calendar", "a.csv")])
    orig = c._calibrate_with_adapter
    def tamper(entry, path, *args, **kw):
        path.write_text("a,b\n9,9\n", encoding="utf-8")
        return 1, None, [], None
    c._calibrate_with_adapter = tamper
    try:
        r3 = c.run_calibration(inp3, output_dir=tmp_path / "out3")
    finally:
        c._calibrate_with_adapter = orig
    assert r3["overall_status"] == "FAIL" and r3["exit_code"] == 1, r3
    assert r3["blocked_records"] == []
    assert r3["hash_unchanged_all"] is False
    assert any(f["code"] == "CALIB_ORIGIN_MUTATED" for f in r3["failed_records"])


def test_d8_calib_unsupported_binary_pdf_xlsx_and_nul_bytes_blocked(tmp_path):
    c = _calib()
    inp = _write_input(tmp_path / "in", {
        "a.pdf": b"%PDF-1.7\n", "b.xlsx": b"PK\x03\x04xx", "c.csv": b"a,b\n1\x002\n",
    })
    entries = [
        _entry(inp, "pdf", "fx_calendar", "a.pdf", media="application/pdf"),
        _entry(inp, "xlsx", "fx_calendar", "b.xlsx", media="text/csv"),
        _entry(inp, "nul", "fx_calendar", "c.csv", media="text/csv"),
    ]
    _manifest(inp, entries)
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    codes = {b["blocked_code"] for b in r["blocked_records"]}
    assert "CALIB_UNSUPPORTED_BINARY_FORMAT" in codes
    assert r["exit_code"] == 2
    inp2 = _write_input(tmp_path / "in_safe_xlsx", {"s.xlsx": _d8b2_safe_xlsx()})
    _manifest(inp2, [_entry(inp2, "safe-xlsx", "safe_conversion", "s.xlsx",
                            media="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            parser_format="safe_conversion_xlsx", redistribution_allowed=False)])
    r2 = c.run_calibration(inp2, output_dir=tmp_path / "out_safe_xlsx")
    assert r2["hash_unchanged_all"] is True
    assert r2["artifacts"][0]["status"] in ("PASS", "PASS_WITH_EXPLAINED_ROUNDING")
    assert r2["artifacts"][0]["row_count"] == 3
    js = (tmp_path / "out_safe_xlsx" / "calibration_summary.json").read_text(encoding="utf-8")
    md = (tmp_path / "out_safe_xlsx" / "calibration_summary.md").read_text(encoding="utf-8")
    assert "18162" not in js and "18162" not in md and "14500" not in js and "14500" not in md
    assert _ask_redaction(js) == [] and _ask_redaction(md) == []
    html = "<table><tr><td>曲线名称</td><td>日期</td><td>10年</td></tr><tr><td>中债国债收益率曲线</td><td>2026-10-30</td><td>2.45</td></tr></table>".encode()
    inp3 = _write_input(tmp_path / "in_cn", {"c.html": html})
    _manifest(inp3, [_entry(inp3, "cn-html", "yield_daily", "c.html", media="text/html", parser_format="chinabond_yield_html", redistribution_allowed=False)])
    r3 = c.run_calibration(inp3, output_dir=tmp_path / "out_cn")
    assert r3["artifacts"][0]["status"] in ("PASS", "PASS_WITH_EXPLAINED_ROUNDING") and r3["hash_unchanged_all"] is True
    inp4 = _write_input(tmp_path / "in_fake_xls", {"x.xls": b"PK\x03\x04notole"})
    _manifest(inp4, [_entry(inp4, "safe-xls-bad", "safe_crossborder", "x.xls", media="application/vnd.ms-excel", parser_format="safe_crossborder_xls", redistribution_allowed=False)])
    r4 = c.run_calibration(inp4, output_dir=tmp_path / "out_fake_xls")
    assert r4["exit_code"] != 0 and r4["artifacts"][0]["status"] != "PASS"
    ny = b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-10-30","targetRateTo":4.0}]}'
    inp5 = _write_input(tmp_path / "in_nyfed", {"n.json": ny})
    _manifest(inp5, [_entry(inp5, "nyfed", "macro_observation", "n.json", media="application/json", parser_format="nyfed_effr_json", series_id="us_fed_funds_upper", frequency="E", redistribution_allowed=True)])
    r5 = c.run_calibration(inp5, output_dir=tmp_path / "out_nyfed")
    assert r5["artifacts"][0]["status"] in ("PASS", "PASS_WITH_EXPLAINED_ROUNDING")



def test_d8_calib_secret_and_private_path_in_manifest_blocked_without_echo(tmp_path):
    c = _calib()
    inp = _write_input(tmp_path / "in", {"a.csv": "a,b\n1,2\n"})
    secret = "u" + "ser@" + "example.com"
    _manifest(inp, [_entry(inp, "a", "fx_calendar", "a.csv")], operator=secret)
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    assert r["overall_status"] == "BLOCKED"
    assert r["blocked_records"][0]["blocked_code"] == "CALIB_SECRET_OR_PII_DETECTED"
    raw = (tmp_path / "out" / "calibration_summary.json").read_text(encoding="utf-8")
    md = (tmp_path / "out" / "calibration_summary.md").read_text(encoding="utf-8")
    assert secret not in raw and secret not in md
    assert _ask_redaction(raw) == [] and _ask_redaction(md) == []


def test_d8_calib_availability_basis_mutual_exclusion_and_sanitized_raw_uri(tmp_path):
    c = _calib()
    inp = _write_input(tmp_path / "in", {"a.csv": "a,b\n1,2\n"})
    assert c.build_sanitized_raw_uri("fx_calendar", "a.csv") == "file://real-origin/fx_calendar/a.csv"
    base = _entry(inp, "a", "fx_calendar", "a.csv")
    first_seen_late = {k: v for k, v in base.items() if k != "published_at"}
    first_seen_late.update({"availability_basis": "first_seen",
                            "first_seen_at": "2026-10-31T18:00:00+08:00", "fetched_at": FETCH})
    bad_cases = [
        first_seen_late,
        {**base, "availability_basis": "verified_date_only", "published_at": FETCH, "published_date": "2026-10-30"},
        {**base, "availability_basis": "first_seen", "published_at": FETCH, "first_seen_at": FETCH},
        {**base, "source_timezone": "Not/AZone"},
        {**base, "redistribution_allowed": "false"},
    ]
    for bad in bad_cases:
        _manifest(inp, [bad])
        r = c.run_calibration(inp, output_dir=tmp_path / "out")
        assert r["overall_status"] == "BLOCKED"
        assert r["blocked_records"][0]["blocked_code"] in ("CALIB_MANIFEST_INVALID", "CALIB_RELEASE_METADATA_INVALID")
    # 三类合法组合
    for over in ({"availability_basis": "verified_timestamp", "published_at": FETCH},
                 {"availability_basis": "verified_date_only", "published_at": None, "published_date": "2026-10-30"},
                 {"availability_basis": "first_seen", "published_at": None, "first_seen_at": FETCH}):
        ov = {k: v for k, v in over.items() if v is not None}
        body = {**base, "artifact_id": "ok-" + ov["availability_basis"]}
        if over.get("published_at") is None:
            body.pop("published_at", None)
        body.update(ov)
        _manifest(inp, [body])
        r = c.run_calibration(inp, output_dir=tmp_path / ("out-" + ov["availability_basis"]))
        assert r["blocked_records"] == [] or all(b["blocked_code"] != "CALIB_MANIFEST_INVALID" for b in r["blocked_records"])

    # verified_date_only 默认取 available_at，显式更早 as_of 必须显式为空
    mf = {"macro/s.csv": "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
                       "cn_cpi_yoy,居民消费价格同比,CN,price,M,yoy_pct,pct,NSA,NBS,国家统计局月度CPI同比,,CPI\n",
          "macro/o.csv": "series_id,period_start,period_end,observation_date,value,unit,status\n"
                       "cn_cpi_yoy,2026-10-01,2026-10-31,,0.4,pct,reported\n"}
    im = _write_input(tmp_path / "in_asof", mf)
    srel = _entry(im, "ms", "macro_series", "macro/s.csv",
                  availability_basis="verified_date_only", published_date="2026-10-30")
    srel.pop("published_at", None)
    orel = _entry(im, "mo", "macro_observation", "macro/o.csv",
                  availability_basis="verified_date_only", published_date="2026-10-30",
                  period_start="2026-10-01", period_end="2026-10-31")
    orel.pop("published_at", None)
    _manifest(im, [srel, orel])
    rdef = c.run_calibration(im, output_dir=tmp_path / "out_asof_def")
    assert rdef["replay_as_of"] == "2026-10-31T00:00:00+08:00", rdef.get("replay_as_of")
    assert rdef["replay"]["macro"]["workspace_rows"] == 1
    rearly = c.run_calibration(im, output_dir=tmp_path / "out_asof_early",
                               as_of=datetime.fromisoformat("2026-10-30T19:00:00+08:00"))
    assert rearly["replay_as_of"] == "2026-10-30T19:00:00+08:00"
    assert rearly["replay"]["macro"]["workspace_rows"] == 0


def test_d8_calib_safe_explained_rounding_vs_hard_fail_without_relaxing_adapter(tmp_path):
    c = _calib()
    import inspect
    from src.domains.rmb_fx import safe_adapter as sa
    assert inspect.signature(sa.check_safe_scope_reconciliation).parameters["tolerance_mn"].default == 0.01
    assert inspect.signature(sa.check_safe_subitem_reconciliation).parameters["tolerance_mn"].default == 0.01

    def csv_for(diff_mn):
        all_s = 8000.0 + diff_mn / 100.0
        return ("period_month,item,scope,currency,original_unit,settlement,sale\n"
                "2026-10,total,customer,CNY,亿元,5000,5000\n"
                "2026-10,total,bank_self,CNY,亿元,3000,3000\n"
                f"2026-10,total,all,CNY,亿元,{all_s:.2f},8000.00\n")
    # 组 A：硬勾稽超 0.01，但 1.0 <= 1.5 mn 可解释舍入 → 整体 PASS/EXIT=0
    ia = _write_input(tmp_path / "in_a", {"safe/cv.csv": csv_for(1.0)})
    _manifest(ia, [_entry(ia, "cv-a", "safe_conversion", "safe/cv.csv")])
    ra = c.run_calibration(ia, output_dir=tmp_path / "out_a")
    assert ra["overall_status"] == "PASS" and ra["exit_code"] == 0, ra
    assert ra["artifacts"][0]["status"] == "PASS_WITH_EXPLAINED_ROUNDING"
    assert ra["counts"]["pass"] == 1
    assert ra["artifacts"][0]["reconciliation_summary"]["diff_classification"] == "PASS_WITH_EXPLAINED_ROUNDING"
    assert ra["failed_records"] == []
    # 组 B：5.0 > 1.5 mn → FAIL/EXIT=1，blocked_records 为空
    ib = _write_input(tmp_path / "in_b", {"safe/cv.csv": csv_for(5.0)})
    _manifest(ib, [_entry(ib, "cv-b", "safe_conversion", "safe/cv.csv")])
    rb = c.run_calibration(ib, output_dir=tmp_path / "out_b")
    assert rb["overall_status"] == "FAIL" and rb["exit_code"] == 1
    assert rb["artifacts"][0]["status"] == "FAIL"
    assert rb["artifacts"][0]["blocked_or_error_code"] == "ADAPTER_RECONCILIATION_MISMATCH"
    assert rb["blocked_records"] == []
    assert c.main(["--input-dir", str(ib), "--output-dir", str(tmp_path / "out_b_cli")]) == 1
    # B3 变体：负金额业务载荷损坏 → FAIL/EXIT=1 且无 blocked_records
    neg = csv_for(0.0).replace("5000,5000", "-5000,-5000")
    ineg = _write_input(tmp_path / "in_neg", {"safe/cv.csv": neg})
    _manifest(ineg, [_entry(ineg, "cv-neg", "safe_conversion", "safe/cv.csv")])
    rn = c.run_calibration(ineg, output_dir=tmp_path / "out_neg")
    assert rn["overall_status"] == "FAIL" and rn["exit_code"] == 1
    assert rn["blocked_records"] == []

    cb_bad = ("period_month,item,currency,scope,original_unit,income,expenditure\n"
              "2026-10,total,CNY,customer,亿元,51335.00,46160.00\n"
              "2026-10,goods,CNY,customer,亿元,40000.00,36000.00\n"
              "2026-10,services,CNY,customer,亿元,11330.00,10160.00\n")
    icb = _write_input(tmp_path / "in_cb_bad", {"safe/cb.csv": cb_bad})
    _manifest(icb, [_entry(icb, "cb-bad", "safe_crossborder", "safe/cb.csv",
                           subitem_rules=[{"parent_item": "total", "child_items": ["goods", "services"]}])])
    rcb = c.run_calibration(icb, output_dir=tmp_path / "out_cb_bad")
    assert rcb["overall_status"] == "FAIL" and rcb["exit_code"] == 1
    assert rcb["artifacts"][0]["blocked_or_error_code"] == "ADAPTER_RECONCILIATION_MISMATCH"
    assert rcb["blocked_records"] == []

    cb_withdrawn = ("period_month,item,currency,scope,original_unit,income,expenditure,status\n"
                    "2026-10,total,CNY,customer,亿元,51330.00,46160.00,reported\n"
                    "2026-10,goods,CNY,customer,亿元,40000.00,36000.00,reported\n"
                    "2026-10,services,CNY,customer,亿元,11330.00,10160.00,reported\n"
                    "2026-09,total,CNY,customer,亿元,,,withdrawn\n"
                    "2026-09,goods,CNY,customer,亿元,,,withdrawn\n"
                    "2026-09,services,CNY,customer,亿元,,,withdrawn\n")
    icw = _write_input(tmp_path / "in_cb_wd", {"safe/cb.csv": cb_withdrawn})
    _manifest(icw, [_entry(icw, "cb-wd", "safe_crossborder", "safe/cb.csv",
                           subitem_rules=[{"parent_item": "total", "child_items": ["goods", "services"]}])])
    rcw = c.run_calibration(icw, output_dir=tmp_path / "out_cb_wd")
    assert rcw["overall_status"] == "PASS" and rcw["exit_code"] == 0, rcw
    assert rcw["artifacts"][0]["reconciliation_summary"]["checked_groups"] == 1


def test_d8_calib_redistribution_false_minimal_evidence_zero_content_leak(tmp_path):
    c = _calib()
    marker = "UNIQUE_SOURCE_BODY_MARKER_12345"
    html = f"<html><body><!-- {marker} --><p>截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末上涨0.55%。</p></body></html>"
    inp = _write_input(tmp_path / "in", {"fx/cfets.html": html})
    e = _entry(inp, "fx-cal", "fx_cfets", "fx/cfets.html", media="text/html",
               redistribution_allowed=False,
               source_url="https://www.chinamoney.com.cn/english/bmkidxrud/20261102/sample.html",
               headlines=[{"metric": "cfets.value", "expected": 103.77, "tolerance": 1e-6}])
    _manifest(inp, [e])
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    assert r["overall_status"] == "PASS" and r["exit_code"] == 0
    art = r["artifacts"][0]
    required14 = {"artifact_id", "family", "redistribution_allowed", "byte_size", "raw_sha256",
                  "hash_unchanged", "period_coverage", "availability_basis", "provenance_tier",
                  "status", "blocked_or_error_code", "row_count", "unique_logical_key_count",
                  "status_distribution", "reconciliation_summary", "headline_check_summary"}
    assert required14 <= set(art)
    assert "file_name" not in art
    assert art["headline_check_summary"]["all_matched"] is True
    raw = (tmp_path / "out" / "calibration_summary.json").read_text(encoding="utf-8")
    md = (tmp_path / "out" / "calibration_summary.md").read_text(encoding="utf-8")
    assert marker not in raw and marker not in md
    assert "103.77" not in raw and "103.77" not in md
    assert "summary_status" not in raw
    assert '"redistribution_allowed": false' in raw
    assert _ask_redaction(raw) == [] and _ask_redaction(md) == []

    # FX 日历未覆盖
    cal_old = ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
               "cal-cny-2025,fx.usd_cny,2025-10-30,true,CFETS 官方交易日历 2025,2025-01-01,2025-12-31\n"
               "cal-cnh-2025,fx.usd_cnh,2025-10-30,true,香港离岸交易日历 2025,2025-01-01,2025-12-31\n"
               "cal-cfets-2025,cfets.rmb_index,2025-10-30,true,CFETS 2025 指数日历,2025-01-01,2025-12-31\n")
    det = {"fx/b.csv": "series_id,observed_date,value,quote_direction,time_basis\n"
                       "fx.usd_cny,2026-10-30,7.1200,cny_per_usd,16:30 CST closing\n"
                       "fx.usd_cnh,2026-10-30,7.1265,cny_per_usd,17:00 HKT closing\n",
           "fx/c.csv": cal_old}
    iu = _write_input(tmp_path / "in_uncovered", det)
    _manifest(iu, [_entry(iu, "bil-uncovered", "fx_bilateral", "fx/b.csv"),
                   _entry(iu, "cal-uncovered", "fx_calendar", "fx/c.csv",
                          period_start="2025-01-01", period_end="2025-12-31")])
    ru = c.run_calibration(iu, output_dir=tmp_path / "out_uncovered")
    assert "fx" in ru["replay"], ru["blocked_records"]
    assert ru["replay"]["fx"]["status"] == "FAIL"
    assert ru["replay"]["fx"]["error_code"] == "CALENDAR_UNCOVERED"
    assert {f["group"]: f["status"] for f in ru["families"]}["fx"] == "FAIL"
    assert ru["overall_status"] == "FAIL" and ru["exit_code"] == 1
    assert _ask_redaction((tmp_path / "out_uncovered" / "calibration_summary.json").read_text(encoding="utf-8")) == []
    # FX 同 available_at 载荷冲突
    det2 = {"fx/b1.csv": "series_id,observed_date,value,quote_direction,time_basis\n"
                         "fx.usd_cny,2026-10-30,7.1200,cny_per_usd,16:30 CST closing\n"
                         "fx.usd_cnh,2026-10-30,7.1265,cny_per_usd,17:00 HKT closing\n",
            "fx/b2.csv": "series_id,observed_date,value,quote_direction,time_basis\n"
                         "fx.usd_cny,2026-10-30,7.1300,cny_per_usd,16:30 CST closing\n"
                         "fx.usd_cnh,2026-10-30,7.1265,cny_per_usd,17:00 HKT closing\n",
            "fx/c.csv": "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                        "cal-cny-2026,fx.usd_cny,2026-10-30,true,CFETS 官方交易日历 2026 银行间市场公告版,2026-01-01,2026-12-31\n"
                        "cal-cnh-2026,fx.usd_cnh,2026-10-30,true,香港离岸市场 2026 交易日历公告版,2026-01-01,2026-12-31\n"}
    ia = _write_input(tmp_path / "in_ambig", det2)
    _manifest(ia, [_entry(ia, "bil-ambig-1", "fx_bilateral", "fx/b1.csv", published_at=FETCH),
                   _entry(ia, "bil-ambig-2", "fx_bilateral", "fx/b2.csv", published_at=FETCH),
                   _entry(ia, "cal-ambig", "fx_calendar", "fx/c.csv")])
    ram = c.run_calibration(ia, output_dir=tmp_path / "out_ambig")
    assert ram["replay"]["fx"]["status"] == "FAIL"
    assert ram["replay"]["fx"]["error_code"] == "FX_AVAILABLE_AT_AMBIGUOUS", ram.get("replay")
    assert {f["group"]: f["status"] for f in ram["families"]}["fx"] == "FAIL"
    assert ram["overall_status"] == "FAIL" and ram["exit_code"] == 1
    # 回放异常零泄露
    from src.domains.rmb_fx.workspace_views import WorkspaceViews
    im = _write_input(tmp_path / "in_leak", {
        "macro/s.csv": "series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
                       "cn_cpi_yoy,居民消费价格同比,CN,price,M,yoy_pct,pct,NSA,NBS,国家统计局月度CPI同比,,CPI\n",
        "macro/o.csv": "series_id,period_start,period_end,observation_date,value,unit,status\n"
                       "cn_cpi_yoy,2026-10-01,2026-10-31,,0.4,pct,reported\n"})
    _manifest(im, [_entry(im, "macro-series-leak", "macro_series", "macro/s.csv"),
                   _entry(im, "macro-obs-leak", "macro_observation", "macro/o.csv",
                          period_start="2026-10-01", period_end="2026-10-31")])
    orig = WorkspaceViews.query_macro_observations_as_of
    token = "SECRET_LEAK_TOKEN_999"
    def leak(self, *a, **k):
        raise RuntimeError(token + " relative/private/secret/path")
    WorkspaceViews.query_macro_observations_as_of = leak
    try:
        rl = c.run_calibration(im, output_dir=tmp_path / "out_leak")
    finally:
        WorkspaceViews.query_macro_observations_as_of = orig
    assert rl["exit_code"] == 1
    assert {f["group"]: f["status"] for f in rl["families"]}["macro"] == "FAIL"
    js = (tmp_path / "out_leak" / "calibration_summary.json").read_text(encoding="utf-8")
    md2 = (tmp_path / "out_leak" / "calibration_summary.md").read_text(encoding="utf-8")
    assert token not in js and token not in md2
    assert _ask_redaction(js) == [] and _ask_redaction(md2) == []


def test_d8_calib_static_isolation_guards_and_output_dir_safety(tmp_path):
    c = _calib()
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    banned = ("report_snapshot", "renderer", "policy_events", "httpx", "urllib.request",
              "http.client", "socket", "requests", "aiohttp")
    for name in banned:
        assert not any(name == mod or mod.endswith("." + name) for mod in imported), (name, imported)
    assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "select_as_of" for n in ast.walk(tree))
    inp = _write_input(tmp_path / "in", {"a.csv": "a,b\n1,2\n"})
    _manifest(inp, [_entry(inp, "a", "fx_calendar", "a.csv")])
    with pytest.raises(ValueError):
        c.run_calibration(inp, output_dir=inp / "sub")
    assert c.main(["--input-dir", str(inp), "--output-dir", str(tmp_path / "cli_out"),
                   "--json-out", str(inp / "x.json")]) == 2
    assert not (inp / "x.json").exists()
    assert c.main(["--input-dir", str(inp), "--output-dir", str(tmp_path / "cli_out2"),
                   "--md-out", str(ROOT / "x.md")]) == 2
    assert not (ROOT / "x.md").exists()
    assert c.main(["--input-dir", str(inp), "--output-dir", str(tmp_path / "cli_bad_asof"),
                   "--as-of", "2026-10-30T12:00:00"]) == 2
    out1, out2 = tmp_path / "o1", tmp_path / "o2"
    c.run_calibration(tmp_path / "missing", output_dir=out1)
    c.run_calibration(tmp_path / "missing", output_dir=out2)
    assert (out1 / "calibration_summary.json").read_bytes() == (out2 / "calibration_summary.json").read_bytes()
    det = _write_input(tmp_path / "in_det", {"fx/cal.csv": _fx_calendar_csv(), "safe/cv.csv": _safe_conversion_csv()})
    _manifest(det, [_entry(det, "fxcal", "fx_calendar", "fx/cal.csv"),
                    _entry(det, "safecv", "safe_conversion", "safe/cv.csv")])
    p1, p2 = tmp_path / "out_p1", tmp_path / "out_p2"
    c.run_calibration(det, output_dir=p1)
    c.run_calibration(det, output_dir=p2)
    assert (p1 / "calibration_summary.json").read_bytes() == (p2 / "calibration_summary.json").read_bytes()
    assert (p1 / "calibration_summary.md").read_bytes() == (p2 / "calibration_summary.md").read_bytes()


def _d8b2_safe_xlsx():
    import io, zipfile
    serial = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [["银行结售汇数据（以人民币计价）"], ["单位：亿元人民币"], ["项目", "", serial],
            ["一、结汇", "", 18162], ["(一）银行自身", "", 3662], ["(二）银行代客", "", 14500],
            ["二、售汇", "", 14465], ["(一）银行自身", "", 2965], ["(二）银行代客", "", 11500]]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="以人民币计价（月度）" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        xml = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
        for rno, row in enumerate(rows, 1):
            xml.append(f'<row r="{rno}">')
            for cno, val in enumerate(row, 1):
                if val == "":
                    continue
                col = chr(64 + cno)
                if isinstance(val, (int, float)):
                    xml.append(f'<c r="{col}{rno}"><v>{val}</v></c>')
                else:
                    xml.append(f'<c r="{col}{rno}" t="inlineStr"><is><t>{val}</t></is></c>')
            xml.append("</row>")
        xml.append("</sheetData></worksheet>")
        z.writestr("xl/worksheets/sheet1.xml", "".join(xml))
    return buf.getvalue()
