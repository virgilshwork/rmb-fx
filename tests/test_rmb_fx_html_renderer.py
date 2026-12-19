import hashlib, json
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
    assert "CFETS 人民币汇率指数" in text and "<svg" in text and "<details" in text and "@media print" in text
    assert res["snapshot_manifest_sha256"] in text and not any(x in text for x in ("<script src=\"http", "<link href=\"http"))


def test_d13_flash_renders(tmp_path):
    out = tmp_path / "flash.html"; res = hr.render_html_from_snapshot(_flash(tmp_path), out)
    assert res["status"] == "PASS" and out.is_file() and "FLASH" in out.read_text(encoding="utf-8")


def test_d13_negative_svg_zero_axis():
    svg = hr.svg_safe({"x": {"monthly_net": {"net_mn": -50000.0}, "net_change": {"base_net_mn": 20000.0}}})
    assert "<svg" in svg and "NaN" not in svg and "height='-" not in svg


def test_d13_xss_escaped(tmp_path):
    assert hr.esc("<script>alert(1)</script>") == "&lt;script&gt;alert(1)&lt;/script&gt;"
    text = (tmp_path / "x.html"); hr.render_html_from_snapshot(_official(tmp_path), text)
    assert "<script>alert(1)</script>" not in text.read_text(encoding="utf-8")


def test_d13_reject_not_ready(tmp_path):
    with pytest.raises(Exception):
        hr.render_html_from_snapshot(tmp_path / "missing", tmp_path / "o.html")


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
