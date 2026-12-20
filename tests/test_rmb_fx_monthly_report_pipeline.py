import ast
import hashlib
import importlib.util
import io
import json
import os
import zipfile
from datetime import date
from pathlib import Path
from src.domains.rmb_fx import policy_events as pe
from src.domains.rmb_fx.fx_monthly import RULES as FXRULES
from src.domains.rmb_fx.yield_spread import CN10Y_CALENDAR_VERSION, US10Y_CALENDAR_VERSION

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rmb_fx_build_monthly_report.py"
NOW = "2026-11-05T09:00:00+00:00"


def _mod():
    spec = importlib.util.spec_from_file_location("rmb_fx_build_monthly_report_t", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _xlsx(sheets):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _) in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i, _ in enumerate(sheets, 1)) + "</Relationships>")
        for i, (_name, rows) in enumerate(sheets, 1):
            chunks = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
            for rno, row in enumerate(rows, 1):
                chunks.append(f'<row r="{rno}">')
                for cno, val in enumerate(row, 1):
                    if val == "":
                        continue
                    col = chr(64 + cno)
                    if isinstance(val, (int, float)):
                        chunks.append(f'<c r="{col}{rno}"><v>{val}</v></c>')
                    else:
                        chunks.append(f'<c r="{col}{rno}" t="inlineStr"><is><t>{str(val)}</t></is></c>')
                chunks.append("</row>")
            chunks.append("</sheetData></worksheet>")
            z.writestr(f"xl/worksheets/sheet{i}.xml", "".join(chunks))
    return buf.getvalue()


def _safe_xlsx():
    s1 = (date(2026, 9, 1) - date(1899, 12, 30)).days
    s2 = (date(2026, 10, 1) - date(1899, 12, 30)).days
    rows = [["银行结售汇数据（以人民币计价）"], ["单位：亿元人民币"], ["项目", "", s1, s2],
            ["一、结汇", "", 100, 200], ["(一）银行自身", "", 20, 40], ["(二）银行代客", "", 80, 160],
            ["二、售汇", "", 90, 190], ["(一）银行自身", "", 10, 20], ["(二）银行代客", "", 80, 170]]
    return _xlsx([("以人民币计价（月度）", rows)])


def _archive(tmp_path, *, with_safe=True, with_macro=True, with_bilateral=False, with_yield=False,
             cn_yield=True, wrong_bilateral_base=False, verified=False):
    d = tmp_path / "archive"; d.mkdir()
    files = [("official-cfets-rmbidx-2026", "fx_cfets", "cfets/rmbidx_history_2026.json", "application/json",
              "cfets_history_json", json.dumps({"records": [{"showDate": "2026-10-30", "cfetsIndexRate": 104.1},
                                                             {"showDate": "2026-09-30", "cfetsIndexRate": 103.0}]}).encode(),
              "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-ccpr/CcprHis")]
    if with_safe:
        files.append(("official-safe-conversion-2026", "safe_conversion", "safe/bank_fx_settlement_conversion_2026.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "safe_conversion_xlsx",
                      _safe_xlsx(), "https://www.safe.gov.cn/safe/file/file/20261215/x.xlsx"))
    if with_macro:
        files.append(("official-fred-us-cpi-2026", "macro_observation", "macro/fred_cpiaucsl_2026.csv", "text/csv",
                      "fred_macro_csv", b"observation_date,CPIAUCSL\n2026-09-01,319.0\n2026-10-01,320.0\n",
                      "https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCSL"))
        files.append(("official-cfets-lpr-2026", "macro_observation", "macro/cfets_lpr_2026.json", "application/json",
                      "cfets_lpr_json", json.dumps({"records": [{"showDateCN": "2026-09-20", "1Y": "3.0", "5Y": "3.5"},
                                                                 {"showDateCN": "2026-10-20", "1Y": "3.0", "5Y": "3.5"}]}).encode(),
                      "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/LprHis"))
        files.append(("macro-series-d8b3-2026", "macro_series", "macro/series_d8b3.csv", "text/csv", None,
                      ("series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,provider,definition,tenor,source_series_code\n"
                       "us_cpi_index,美国CPI指数,US,price,M,level,index_pt,SA,FRED,CPI,,CPIAUCSL\n"
                       "cn_lpr_1y,中国1年期LPR,CN,policy_rate,E,level,pct,NSA,CFETS,LPR 1Y,1Y,LPR1Y\n"
                       "cn_lpr_5y,中国5年期LPR,CN,policy_rate,E,level,pct,NSA,CFETS,LPR 5Y,5Y,LPR5Y\n").encode(),
                      "https://fred.stlouisfed.org/"))
    arts = []
    for aid, fam, rel, media, fmt, body, url in files:
        p = d / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(body)
        meta = {"artifact_id": aid, "family": fam, "file_name": rel, "media_type": media,
                "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
                "source_url": url, "source_vintage": aid, "source_timezone": "UTC",
                "availability_basis": "first_seen", "first_seen_at": NOW, "fetched_at": NOW,
                "period_start": "2026-09-01", "period_end": "2026-10-31", "redistribution_allowed": False}
        if fmt:
            meta["parser_format"] = fmt
        if fam == "macro_observation" and fmt == "fred_macro_csv":
            meta.update({"series_id": "us_cpi_index", "frequency": "M"})
        arts.append(meta)
    if with_bilateral:
        bl = ["series_id,observed_date,value,quote_direction,time_basis"]
        if not wrong_bilateral_base:
            bl += ["fx.usd_cny,2026-09-30,7.12,cny_per_usd,16:30 CST closing", "fx.usd_cnh,2026-09-30,7.13,cny_per_usd,17:00 HKT closing"]
        bl += ["fx.usd_cny,2026-10-30,7.10,cny_per_usd,16:30 CST closing", "fx.usd_cnh,2026-10-30,7.11,cny_per_usd,17:00 HKT closing"]
        body = ("\n".join(bl) + "\n").encode(); rel = "fx/fx_bilateral_2026.csv"
        (d / rel).parent.mkdir(parents=True, exist_ok=True); (d / rel).write_bytes(body)
        arts.append({"artifact_id": "official-fx-bilateral-2026", "family": "fx_bilateral", "file_name": rel,
                     "media_type": "text/csv", "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
                     "source_url": "https://www.chinamoney.com.cn/", "source_vintage": "2026", "source_timezone": "Asia/Shanghai"})
    if with_yield:
        yl = ["series_id,observation_date,value,unit,status,spread_bp,change_bp"]
        if cn_yield:
            yl += ["yield.cn_10y,2026-09-30,2.10,pct,reported,,", "yield.cn_10y,2026-10-30,2.45,pct,reported,,"]
        yl += ["yield.us_10y,2026-09-30,4.10,pct,reported,,", "yield.us_10y,2026-10-30,4.30,pct,reported,,"]
        body = ("\n".join(yl) + "\n").encode(); rel = "yield/yield_daily_2026.csv"
        (d / rel).parent.mkdir(parents=True, exist_ok=True); (d / rel).write_bytes(body)
        arts.append({"artifact_id": "official-yield-daily-2026", "family": "yield_daily", "file_name": rel,
                     "media_type": "text/csv", "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
                     "source_url": "https://home.treasury.gov/", "source_vintage": "2026", "source_timezone": "UTC"})
    for meta in arts:
        meta.setdefault("availability_basis", "first_seen"); meta.setdefault("fetched_at", NOW); meta.setdefault("first_seen_at", NOW)
        if verified:
            meta.update({"availability_basis": "verified_timestamp", "published_at": NOW})
    (d / "manifest.json").write_text(json.dumps({"schema_version": "d8-manifest-v1", "artifacts": arts}), encoding="utf-8")
    return d


def _run(mod, archive, out, kind="official", extra=()):
    return mod.main(["--archive-dir", str(archive), "--out-dir", str(out), "--report-month", "2026-10", "--report-kind", kind, *extra])


def test_d9_pipeline_static_ast_no_network_no_select_as_of():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    forbidden = {"httpx", "urllib", "urllib.request", "http.client", "socket", "requests", "aiohttp"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name not in forbidden and alias.name.split(".")[0] not in forbidden for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module not in forbidden and node.module.split(".")[0] not in forbidden
        if isinstance(node, ast.Attribute):
            assert node.attr != "select_as_of"


def test_d9_output_dir_guard_refuses_unsafe_paths(tmp_path):
    mod = _mod(); archive = _archive(tmp_path)
    for bad in (ROOT, archive, archive / "out", Path("/data/canonical"), Path("/data/raw")):
        assert _run(mod, archive, bad, "flash", ["--allow-derived-calendar-for-trial"]) == 2


def test_d9_calendar_missing_fail_closed(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_safe=False, with_macro=False); out = tmp_path / "out"
    assert _run(mod, archive, out, "flash") == 2
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["blockers"] == [{"code": "BUILD_FX_CALENDAR_MISSING"}]
    assert not (out / "rendered").exists()


def test_d9_flash_end_to_end_ready_and_verified(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_safe=False, with_macro=False); out = tmp_path / "out"
    assert _run(mod, archive, out, "flash", ["--allow-derived-calendar-for-trial"]) == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["snapshot_status"] == "ready" and summary["status"] == "PASS"
    assert summary["verified_inputs_ok"] is True and summary["verified_render_ok"] is True
    assert summary["exit_code"] == 0 and (out / "rendered" / "report.render" / "flash" / "2026-10" / "v1" / "report.md").is_file()


def test_d9_official_end_to_end_macro_safe_and_synthetic_disclosure(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); out = tmp_path / "out"
    assert _run(mod, archive, out, "official", ["--allow-derived-calendar-for-trial"]) == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["snapshot_status"] == "ready" and summary["verified_inputs_ok"] is True and summary["verified_render_ok"] is True
    assert summary["html_path"] == "report.html" and len(summary["html_sha256"]) == 64
    assert (out / "report.html").is_file() and "CFETS 人民币汇率指数" in (out / "report.html").read_text(encoding="utf-8")
    assert "YIELD_STORE_OMITTED" in summary["advisories"]
    report = (out / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").read_text(encoding="utf-8")
    assert "银行代客结售汇" in report and "政策利率阶梯" in report and "us_cpi_index" in report
    assert "YIELD_STORE_OMITTED" in report or "利差" in report
    assert "synthetic_fixture" in report and "本期无可核验来源条目" in report


def test_d9_official_missing_safe_blocked_no_render(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_safe=False); out = tmp_path / "out"
    assert _run(mod, archive, out, "official", ["--allow-derived-calendar-for-trial"]) == 2
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["exit_code"] == 2 and summary["blockers"][0]["code"] == "BUILD_SAFE_MISSING"
    assert not (out / "rendered").exists()


def test_d9_summary_redaction_and_no_raw_exception_leak(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_safe=True)
    report = archive / "manifest.json"; data = json.loads(report.read_text(encoding="utf-8"))
    data["artifacts"][0]["raw_sha256"] = "0" * 64; report.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(mod, archive, out, "flash", ["--allow-derived-calendar-for-trial"]) == 2
    from tests.test_rmb_fx_spec_traceability import check_redaction
    text = (out / "build_summary.json").read_text(encoding="utf-8")
    assert check_redaction(text) == [] and "Traceback" not in text and str(archive) not in text


def test_d9_provided_calendar_verifiable_source_and_hashes(tmp_path):
    import hashlib as _h
    mod = _mod(); archive = _archive(tmp_path, with_safe=False, with_macro=False)
    mp = archive / "manifest.json"; data = json.loads(mp.read_text(encoding="utf-8"))
    data["artifacts"][0].update({"availability_basis": "verified_timestamp", "published_at": NOW})
    mp.write_text(json.dumps(data), encoding="utf-8")
    cal = tmp_path / "cal.csv"
    cal.write_text("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
                   "cal-cfets-2026,cfets.rmb_index,2026-09-30,true,CFETS official trading calendar 2026,2026-09-01,2026-10-31\n"
                   "cal-cfets-2026,cfets.rmb_index,2026-10-30,true,CFETS official trading calendar 2026,2026-09-01,2026-10-31\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    assert _run(mod, archive, out, "flash", ["--fx-calendar", str(cal)]) == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["fx_calendar_mode"] == "provided" and summary["exit_code"] == 0
    assert len(summary["markdown_sha256"]) == 64 and len(summary["checklist_sha256"]) == 64
    raw = (out / "rendered" / "report.render" / "flash" / "2026-10" / "v1" / "report.md").read_text(encoding="utf-8")
    assert "verifiable_source" in raw and "本期无可核验来源条目" not in raw
    assert _h.sha256(raw.encode()).hexdigest() == summary["markdown_sha256"]


def test_d9_manifest_symlink_escape_rejected(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_safe=False, with_macro=False)
    outside = tmp_path / "outside.json"; outside.write_text((archive / "manifest.json").read_text(encoding="utf-8"), encoding="utf-8")
    os.unlink(archive / "manifest.json"); os.symlink(outside, archive / "manifest.json")
    out = tmp_path / "out"
    assert _run(mod, archive, out, "flash", ["--allow-derived-calendar-for-trial"]) == 2
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["blockers"] == [{"code": "ARCHIVE_PATH_UNSAFE"}]


def _fx3_calendar(path):
    lines = ["calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end"]
    for sid in ("cfets.rmb_index", "fx.usd_cny", "fx.usd_cnh"):
        ver = FXRULES[sid].calendar_version
        for day in ("2026-09-30", "2026-10-30"):
            lines.append(f"{ver},{sid},{day},true,CFETS official trading calendar 2026,2026-09-01,2026-10-31")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8"); return path


def _yield2_calendar(path):
    lines = ["calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end"]
    for ver, sid, basis in ((CN10Y_CALENDAR_VERSION, "yield.cn_10y", "中债估值中心 2026 年银行间债市交易日历"),
                             (US10Y_CALENDAR_VERSION, "yield.us_10y", "US Treasury and SIFMA 2026 bond market calendar")):
        for day in ("2026-09-30", "2026-10-30"):
            lines.append(f"{ver},{sid},{day},true,{basis},2026-09-01,2026-10-31")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8"); return path


def _policy_file(path, month=date(2026, 10, 1)):
    event = pe.PolicyEvent(event_id="cn-rate-1", economy="CN", event_type="policy_rate",
                            announced_date=date(2026, 10, 15), effective_date=date(2026, 10, 20),
                            summary="公开市场操作利率下调", raw_source="PBOC 公告 2026-10-15")
    manifest = pe.build_policy_events_manifest(month, [event])
    path.write_text(json.dumps(manifest.to_dict(), ensure_ascii=False), encoding="utf-8"); return path


def test_d9b_full_slots_official_ready_verifiable(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_bilateral=True, with_yield=True, verified=True); out = tmp_path / "out"
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv"); ycal = _yield2_calendar(tmp_path / "ycal.csv"); pol = _policy_file(tmp_path / "policy.json")
    extra = ["--fx-calendar", str(fxcal), "--yield-calendar", str(ycal), "--policy-events", str(pol)]
    assert _run(mod, archive, out, "official", extra) == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["snapshot_status"] == "ready" and summary["verified_inputs_ok"] is True and summary["verified_render_ok"] is True
    assert summary["fx_calendar_mode"] == "provided" and summary["yield_mode"] == "enabled"
    assert len(summary["policy_events_sha256"]) == 64 and summary["policy_events_count"] >= 1 and summary["advisories"] == []
    raw = (out / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").read_text(encoding="utf-8")
    for token in ("fx.usd_cny", "fx.usd_cnh", "cfets.rmb_index", "银行代客结售汇", "### 4.1 中美 10Y 利差",
                  "利差：", "bp", "政策利率阶梯", "### 4.3 已冻结人工政策事件清单", "公开市场操作利率下调", "verifiable_source"):
        assert token in raw, token
    assert "本期含合成夹具来源数据" not in raw and "本期无可核验来源条目" not in raw


def test_d9b_single_side_yield_omitted_without_block(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_bilateral=True, with_yield=True, cn_yield=False, verified=True); out = tmp_path / "out"
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv"); ycal = _yield2_calendar(tmp_path / "ycal.csv")
    assert _run(mod, archive, out, "official", ["--fx-calendar", str(fxcal), "--yield-calendar", str(ycal)]) == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["yield_mode"] == "omitted" and "YIELD_STORE_OMITTED" in summary["advisories"]
    assert summary["html_path"] == "report.html" and len(summary["html_sha256"]) == 64
    assert (out / "report.html").is_file()


def test_d9b_policy_events_gate_negative_and_flash_blocked(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_bilateral=True, with_yield=True, verified=True)
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv"); ycal = _yield2_calendar(tmp_path / "ycal.csv")
    bad_month = _policy_file(tmp_path / "bad_month.json", month=date(2026, 9, 1)); out = tmp_path / "out_bad"
    assert _run(mod, archive, out, "official", ["--fx-calendar", str(fxcal), "--yield-calendar", str(ycal), "--policy-events", str(bad_month)]) == 2
    assert json.loads((out / "build_summary.json").read_text(encoding="utf-8"))["blockers"][0]["code"] == "POLICY_EVENTS_MONTH_MISMATCH"
    assert not (out / "rendered").exists()
    tampered = _policy_file(tmp_path / "tampered.json"); data = json.loads(tampered.read_text(encoding="utf-8")); data["manifest_sha256"] = "0" * 64
    tampered.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8"); out2 = tmp_path / "out_tampered"
    assert _run(mod, archive, out2, "official", ["--fx-calendar", str(fxcal), "--yield-calendar", str(ycal), "--policy-events", str(tampered)]) == 2
    assert json.loads((out2 / "build_summary.json").read_text(encoding="utf-8"))["blockers"][0]["code"] == "POLICY_EVENTS_HASH_MISMATCH"
    assert not (out2 / "rendered").exists()
    good = _policy_file(tmp_path / "good.json"); out3 = tmp_path / "out_flash"
    assert _run(mod, archive, out3, "flash", ["--fx-calendar", str(fxcal), "--policy-events", str(good)]) == 2
    assert json.loads((out3 / "build_summary.json").read_text(encoding="utf-8"))["blockers"][0]["code"] == "POLICY_EVENTS_NOT_ALLOWED_FOR_FLASH"
    assert not (out3 / "rendered").exists()


def test_d9b_bilateral_missing_base_blocked(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_bilateral=True, wrong_bilateral_base=True, verified=True); out = tmp_path / "out"
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv")
    assert _run(mod, archive, out, "official", ["--fx-calendar", str(fxcal)]) == 2
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["exit_code"] == 2 and summary["blockers"] and not (out / "rendered").exists()


def test_d11_derived_yield_calendar_chinabond_and_us_end_to_end(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, with_yield=False, verified=True)
    d = archive; us = ("Date,\"10 Yr\"\n09/30/2026,4.10\n10/30/2026,4.30\n").encode()
    rel = "us10y/us.csv"; (d / rel).parent.mkdir(parents=True, exist_ok=True); (d / rel).write_bytes(us)
    html = ("<table><tr><td>曲线名称</td><td>日期</td><td>10年</td></tr>"
            "<tr><td>中债国债收益率曲线</td><td>2026-09-30</td><td>2.10</td></tr>"
            "<tr><td>中债国债收益率曲线</td><td>2026-10-30</td><td>2.45</td></tr></table>").encode()
    rel2 = "yield/cn.html"; (d / rel2).parent.mkdir(parents=True, exist_ok=True); (d / rel2).write_bytes(html)
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    for aid, relp, media, fmt, body in (("official-us10y-2026", rel, "text/csv", "us_treasury_wide_csv", us),
                                        ("official-cn10y-2026", rel2, "text/html", "chinabond_yield_html", html)):
        m["artifacts"].append({"artifact_id": aid, "family": "yield_daily", "file_name": relp, "media_type": media,
            "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(), "source_url": "https://example.invalid/",
            "source_vintage": aid, "source_timezone": "UTC", "availability_basis": "verified_timestamp", "published_at": NOW,
            "fetched_at": NOW, "first_seen_at": NOW, "period_start": "2026-08-01", "period_end": "2026-10-31",
            "redistribution_allowed": False, "parser_format": fmt})
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8"); out = tmp_path / "out_d11"
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv")
    rc = _run(mod, archive, out, "official", ["--fx-calendar", str(fxcal), "--allow-derived-calendar-for-trial"])
    if rc != 0:
        raise AssertionError((out / "build_summary.json").read_text(encoding="utf-8") if (out / "build_summary.json").exists() else "no summary")
    assert rc == 0
    summary = json.loads((out / "build_summary.json").read_text(encoding="utf-8"))
    assert summary["yield_mode"] == "enabled" and summary["yield_calendar_mode"] == "derived_trial"
    raw = (out / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").read_text(encoding="utf-8")
    assert "bp" in raw and "YIELD_STORE_OMITTED" not in raw


def test_d12_nyfed_effr_json_renders_policy_ladder(tmp_path):
    mod = _mod(); archive = _archive(tmp_path, verified=True)
    body = json.dumps({"refRates": [{"type": "EFFR", "effectiveDate": "2026-10-30", "targetRateTo": 4.0}]}).encode()
    rel = "macro/nyfed_effr_2026.json"; (archive / rel).parent.mkdir(parents=True, exist_ok=True); (archive / rel).write_bytes(body)
    m = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    m["artifacts"].append({"artifact_id": "official-nyfed-fed-upper-2026", "family": "macro_observation", "file_name": rel,
        "media_type": "application/json", "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
        "source_url": "https://markets.newyorkfed.org/", "source_vintage": "NYFed", "source_timezone": "America/New_York",
        "availability_basis": "verified_timestamp", "published_at": NOW, "fetched_at": NOW, "first_seen_at": NOW,
        "period_start": "2025-01-01", "period_end": "2026-12-31", "redistribution_allowed": True,
        "parser_format": "nyfed_effr_json", "series_id": "us_fed_funds_upper", "frequency": "E"})
    sp = archive / "macro/series_d8b3.csv"
    sp.write_text(sp.read_text(encoding="utf-8") + "us_fed_funds_upper,美联储联邦基金利率上限,US,policy_rate,E,level,pct,NSA,NYFed,Federal Funds Target Range Upper Limit,,EFFR_TARGET_TO\n", encoding="utf-8")
    sa = [x for x in m["artifacts"] if x["artifact_id"] == "macro-series-d8b3-2026"][0]
    sb = sp.read_bytes(); sa["byte_size"] = len(sb); sa["raw_sha256"] = hashlib.sha256(sb).hexdigest()
    (archive / "manifest.json").write_text(json.dumps(m), encoding="utf-8"); out = tmp_path / "out_d12"
    fxcal = _fx3_calendar(tmp_path / "fxcal.csv")
    assert _run(mod, archive, out, "official", ["--fx-calendar", str(fxcal), "--allow-derived-calendar-for-trial"]) == 0
    raw = (out / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").read_text(encoding="utf-8")
    assert "us_fed_funds_upper" in raw and "政策利率阶梯" in raw
