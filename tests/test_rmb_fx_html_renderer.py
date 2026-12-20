import hashlib, json, re
from dataclasses import replace
from pathlib import Path
import pytest
from scripts import rmb_fx_render_html as hr
from tests.test_rmb_fx_monthly_report_pipeline import _mod, _archive, _run, _fx3_calendar, _yield2_calendar
from tests.test_rmb_fx_spec_traceability import check_redaction


def _official(tmp_path):
    pipeline = _mod(); archive = _archive(tmp_path, with_bilateral=True, with_yield=True, verified=True)
    out = tmp_path / "out"
    extra = ["--fx-calendar", str(_fx3_calendar(tmp_path / "fx.csv")), "--yield-calendar", str(_yield2_calendar(tmp_path / "y.csv"))]
    assert _run(pipeline, archive, out, "official", extra) == 0
    return out / json.loads((out / "build_summary.json").read_text(encoding="utf-8"))["snapshot_dir"]


def _flash(tmp_path):
    pipeline = _mod(); out = tmp_path / "out_flash"; archive = _archive(tmp_path, with_safe=False, with_macro=False, with_yield=False)
    assert _run(pipeline, archive, out, "flash", ["--fx-calendar", str(_fx3_calendar(tmp_path / "fx.csv"))]) == 0
    return out / json.loads((out / "build_summary.json").read_text(encoding="utf-8"))["snapshot_dir"]


def test_d13_official_self_contained(tmp_path):
    out = tmp_path / "r.html"; res = hr.render_html_from_snapshot(_official(tmp_path), out); text = out.read_text(encoding="utf-8")
    assert res["status"] == "PASS" and "#B91C1C" in text and "#15803D" in text and "#F7F5F0" in text
    assert "CFETS 人民币汇率指数" in text and re.search(r"\d+\.\d+%", text) and "主体" in text and re.search(r"\d{1,3}(?:,\d{3})+\.\d{2}", text)
    assert "美国 CPI 指数" in text and "已公布" in text and "中债 10Y 国债" in text and "美债 10Y 国债" in text and "-" in text and "bp" in text
    assert "fx.price_month_end/d9-fx-fx@" in text and "<svg" in text and "<details" in text and "@media print" in text
    assert res["snapshot_manifest_sha256"] in text and not any(x in text for x in ("<script src=\"http", "<link href=\"http"))


def test_d13_flash_renders(tmp_path):
    out = tmp_path / "flash.html"; res = hr.render_html_from_snapshot(_flash(tmp_path), out)
    assert res["status"] == "PASS" and out.is_file() and "FLASH" in out.read_text(encoding="utf-8")


def test_d13_negative_svg_zero_axis():
    svg = hr.svg_safe({"x": {"net_mn": -5000000.0, "base_net_mn": 2000000.0}})
    assert "<svg" in svg and "NaN" not in svg and "height='-" not in svg and "-50,000" in svg


def test_d13_xss_escaped(tmp_path, monkeypatch):
    orig = hr.load_report_snapshot
    class Ev:
        def to_dict(self): return {"summary": "<script>alert(1)</script>", "economy": "CN", "event_type": "rate", "announced_date": "2026-11-01", "effective_date": "2026-11-01", "raw_source": "manual"}
    class Man:
        manifest_sha256 = "a" * 64; events = [Ev()]
    snap = _official(tmp_path)
    def fake_load(d):
        l = orig(d); sec = dict(l.payload["sections"]); sec["policy_events"] = {"x": 1}; return replace(l, payload={**l.payload, "sections": sec})
    monkeypatch.setattr(hr, "load_report_snapshot", fake_load); monkeypatch.setattr(hr, "parse_policy_events_dict", lambda raw: Man())
    out = tmp_path / "x.html"; hr.render_html_from_snapshot(snap, out); text = out.read_text(encoding="utf-8")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text and "<script>alert(1)</script>" not in text

def test_d13_reject_not_ready(tmp_path, capsys, monkeypatch):
    with pytest.raises(Exception):
        hr.render_html_from_snapshot(tmp_path / "missing", tmp_path / "o.html")
    assert hr.main(["--snapshot-dir", str(tmp_path / "missing"), "--out-html", str(tmp_path / "o.html")]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
    snap = _official(tmp_path); orig = hr.load_report_snapshot
    def fake(d):
        return replace(orig(d), advisories=({"code": "correction_notice"},))
    monkeypatch.setattr(hr, "load_report_snapshot", fake)
    with pytest.raises(ValueError, match="HTML_REPORT_KIND_INVALID"):
        hr.render_html_from_snapshot(snap, tmp_path / "o2.html")


def test_d13_path_safety(tmp_path):
    snap = _official(tmp_path)
    for bad in (hr.REPO / "x.html", snap / "x.html", Path("/data/canonical/x.html"), Path("/data/raw/x.html")):
        with pytest.raises(ValueError, match="HTML_OUTPUT_PATH_UNSAFE"):
            hr.render_html_from_snapshot(snap, bad)


def test_d13_deterministic(tmp_path):
    snap = _official(tmp_path); a, b = tmp_path / "a.html", tmp_path / "b.html"
    ra, rb = hr.render_html_from_snapshot(snap, a), hr.render_html_from_snapshot(snap, b)
    assert ra["html_sha256"] == rb["html_sha256"] and a.read_bytes() == b.read_bytes()


def test_d13_redaction(tmp_path):
    out = tmp_path / "redact.html"; hr.render_html_from_snapshot(_official(tmp_path), out)
    assert check_redaction(out.read_text(encoding="utf-8")) == []


def test_d13_scan_sensitive_boundaries(tmp_path):
    assert hr._scan_unsafe("ghp_" + "A" * 36) and hr._scan_unsafe("github_pat_" + "A" * 25)
    assert hr._scan_unsafe("Authorization: Bearer abc") and hr._scan_unsafe(".".join(["10","1","2","3"]))
    assert not hr._scan_unsafe("https://www.chinamoney.com.cn/home/index.html")
    assert not hr._scan_unsafe("<td class=''>https://www.chinamoney.com.cn/home/index.html</td>")
    assert not hr._scan_unsafe(".".join(["10","1","2"]))
    hp = "/" + "ho" + "me/alice/secret.csv"
    winp = "C:" + chr(92) + "Users" + chr(92) + "alice" + chr(92) + "x.csv"
    assert hr._scan_unsafe(f"<td>{hp}</td>") and hr._scan_unsafe(f"<code>{hp}</code>")
    assert hr._scan_unsafe(f"<td>fi{ 'le:' }///{ hp.lstrip('/') }</td>") and hr._scan_unsafe(f"<td>{winp}</td>")


def test_d13_symlink_snapshot_rejected(tmp_path):
    snap = _official(tmp_path); link = tmp_path / "sym_snap"; link.symlink_to(snap, target_is_directory=True)
    with pytest.raises(Exception, match="SYMLINK_ESCAPE"):
        hr.render_html_from_snapshot(link, tmp_path / "link.html")
