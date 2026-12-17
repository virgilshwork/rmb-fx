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
    files = _all_five_files()
    inp = _write_input(tmp_path / "in", files)
    entries = [
        _entry(inp, "fx-cal", "fx_calendar", "fx/cal.csv"),
        _entry(inp, "safe-cv", "safe_conversion", "safe/cv.csv"),
        _entry(inp, "macro-ser", "macro_series", "macro/series.csv"),
        _entry(inp, "yield-cal", "yield_calendar", "yield/ycal.csv"),
        _entry(inp, "on-quote", "onoffshore_quote", "on/quote.csv"),
    ]
    _manifest(inp, entries)
    before = {p.name: p.read_bytes() for p in inp.rglob("*") if p.is_file()}
    out = tmp_path / "out"
    r = c.run_calibration(inp, output_dir=out)
    assert r["overall_status"] == "PASS", r
    assert all(f["status"] == "PASS" for f in r["families"])
    assert all(a["hash_unchanged"] is True for a in r["artifacts"] if "hash_unchanged" in a) or r["hash_unchanged_all"] is True
    assert r["hash_unchanged_all"] is True
    assert (out / "tmp_batches").is_dir()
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
    (inp / "empty.csv").write_bytes(b"")
    (inp / "good.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    entries = [
        _entry(inp, "link", "fx_calendar", "link.csv", byte_size=9),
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
    bad_cases = [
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


def test_d8_calib_safe_explained_rounding_vs_hard_fail_without_relaxing_adapter():
    c = _calib()
    assert c.classify_rounding_diff(0.005, "亿元") == "PASS"
    assert c.classify_rounding_diff(1.0, "亿元") == "PASS_WITH_EXPLAINED_ROUNDING"
    assert c.classify_rounding_diff(5.0, "亿元") == "FAIL"
    assert c.classify_rounding_diff(0.015, "百万元") == "PASS_WITH_EXPLAINED_ROUNDING"
    import inspect
    from src.domains.rmb_fx import safe_adapter as sa
    assert inspect.signature(sa.check_safe_scope_reconciliation).parameters["tolerance_mn"].default == 0.01
    assert inspect.signature(sa.check_safe_subitem_reconciliation).parameters["tolerance_mn"].default == 0.01


def test_d8_calib_redistribution_false_minimal_evidence_zero_content_leak(tmp_path):
    c = _calib()
    marker = "UNIQUE_SOURCE_BODY_MARKER_12345"
    inp = _write_input(tmp_path / "in", {"fx/cal.csv": _fx_calendar_csv() + f"# {marker}\n"})
    e = _entry(inp, "fx-cal", "fx_calendar", "fx/cal.csv", redistribution_allowed=False)
    _manifest(inp, [e], headlines={"expected_value": 103.77, "actual_value": 103.77})
    r = c.run_calibration(inp, output_dir=tmp_path / "out")
    raw = (tmp_path / "out" / "calibration_summary.json").read_text(encoding="utf-8")
    md = (tmp_path / "out" / "calibration_summary.md").read_text(encoding="utf-8")
    assert marker not in raw and marker not in md
    assert "103.77" not in raw and "103.77" not in md
    assert '"redistribution_allowed": false' in raw
    assert _ask_redaction(raw) == [] and _ask_redaction(md) == []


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
    out1, out2 = tmp_path / "o1", tmp_path / "o2"
    c.run_calibration(tmp_path / "missing", output_dir=out1)
    c.run_calibration(tmp_path / "missing", output_dir=out2)
    assert (out1 / "calibration_summary.json").read_bytes() == (out2 / "calibration_summary.json").read_bytes()
