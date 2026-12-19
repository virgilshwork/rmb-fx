"""D8b-1 官网只读下载器纯离线测试（httpx.MockTransport，零真实联网）。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _fetchmod():
    path = ROOT / "scripts" / "rmb_fx_official_fetch.py"
    spec = importlib.util.spec_from_file_location("rmb_fx_official_fetch", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _calib():
    path = ROOT / "scripts" / "rmb_fx_real_origin_calibrate.py"
    spec = importlib.util.spec_from_file_location("rmb_fx_real_origin_calibrate_d8b1", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


US_CSV = ("Date,\"1 Mo\",\"1 Yr\",\"10 Yr\"\n"
          "12/17/2026,4.31,4.73,4.99\n"
          "12/16/2026,4.30,4.69,4.90\n")
CFETS_JSON = json.dumps({
    "head": {"rep_code": "200"},
    "records": [
        {"showDate": "2026-11-30", "cfetsIndexRate": 105.30},
        {"showDate": "2026-11-06", "cfetsIndexRate": 103.65},
    ],
}, ensure_ascii=False, indent=2)
NOW = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)


def _handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "home.treasury.gov":
        return httpx.Response(200, headers={"Content-Type": "text/csv"}, content=US_CSV.encode())
    if request.url.host == "www.chinamoney.com.cn":
        return httpx.Response(200, headers={"Content-Type": "application/json"}, content=CFETS_JSON.encode())
    return httpx.Response(404)


def test_d8b1_fetch_whitelist_and_output_dir_guard(tmp_path):
    mod = _fetchmod()
    for bad in ("http://home.treasury.gov/x", "https://evil.example/x",
                "https://home.treasury.gov.evil.example/x"):
        with pytest.raises(mod.FetchError) as ei:
            mod._check_url(bad)
        assert ei.value.code == "FETCH_DOMAIN_NOT_WHITELISTED"
    with pytest.raises(mod.FetchError) as ei:
        mod.fetch_official(ROOT / "tmp", ["us10y"], 2026, transport=httpx.MockTransport(_handler), now=NOW)
    assert ei.value.code == "FETCH_OUTPUT_DIR_FORBIDDEN"


def test_d8b1_fetch_redirect_outside_whitelist(tmp_path):
    mod = _fetchmod()
    def redirect(request):
        return httpx.Response(302, headers={"Location": "https://evil.example/a.csv"})
    code, result = mod.fetch_official(tmp_path / "out", ["us10y"], 2026,
                                      transport=httpx.MockTransport(redirect), now=NOW)
    assert code == 2
    assert result["failed"][0]["code"] == "FETCH_REDIRECT_OUTSIDE_WHITELIST"
    assert not (tmp_path / "out" / "manifest.json").exists()


def test_d8b1_fetch_403_and_challenge_fail_closed(tmp_path):
    mod = _fetchmod()
    code, result = mod.fetch_official(
        tmp_path / "out403", ["us10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(403)), now=NOW)
    assert code == 2 and result["failed"][0]["code"] == "FETCH_BLOCKED_OR_CHALLENGE"

    html = b"<html><body>Please complete captcha challenge</body></html>"
    code2, result2 = mod.fetch_official(
        tmp_path / "outhtml", ["us10y"], 2026,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=html)), now=NOW)
    assert code2 == 2 and result2["failed"][0]["code"] == "FETCH_BLOCKED_OR_CHALLENGE"


def test_d8b1_fetch_success_manifest_and_real_origin_calibration_in_process(tmp_path):
    mod = _fetchmod()
    archive = tmp_path / "archive"
    code, result = mod.fetch_official(archive, ["us10y", "cfets"], 2026,
                                      transport=httpx.MockTransport(_handler), now=NOW)
    assert code == 0 and result["failed"] == []
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "d8-manifest-v1"
    assert len(manifest["artifacts"]) == 2
    by_fam = {a["family"]: a for a in manifest["artifacts"]}
    assert by_fam["yield_daily"]["parser_format"] == "us_treasury_wide_csv"
    assert by_fam["yield_daily"]["redistribution_allowed"] is True
    assert by_fam["fx_cfets"]["redistribution_allowed"] is False
    for art in manifest["artifacts"]:
        raw = (archive / art["file_name"]).read_bytes()
        assert art["byte_size"] == len(raw)
        assert art["raw_sha256"] == hashlib.sha256(raw).hexdigest()
        assert art["availability_basis"] == "first_seen"
        assert art["first_seen_at"].endswith("+00:00")

    c = _calib()
    out = tmp_path / "calib_out"
    report = c.run_calibration(archive, output_dir=out)
    assert report["overall_status"] == "PASS", report
    assert report["exit_code"] == 0
    assert report["hash_unchanged_all"] is True
    assert {a["family"]: a["status"] for a in report["artifacts"]} == {
        "yield_daily": "PASS", "fx_cfets": "PASS"}
    js = (out / "calibration_summary.json").read_text(encoding="utf-8")
    md = (out / "calibration_summary.md").read_text(encoding="utf-8")
    assert "105.30" not in js and "105.30" not in md
    from tests.test_rmb_fx_spec_traceability import check_redaction
    assert check_redaction(js) == [] and check_redaction(md) == []


def test_d8b1_fetch_empty_large_and_cli_guard(tmp_path, monkeypatch):
    mod = _fetchmod()
    code, res = mod.fetch_official(tmp_path / "empty", ["us10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"")), now=NOW)
    assert code == 2 and res["failed"][0]["code"] == "FETCH_EMPTY_BODY"
    monkeypatch.setattr(mod, "MAX_BYTES", 4)
    code2, res2 = mod.fetch_official(tmp_path / "large", ["us10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"123456789")), now=NOW)
    assert code2 == 2 and res2["failed"][0]["code"] == "FETCH_RESPONSE_TOO_LARGE"
    assert mod.main(["--archive-dir", str(ROOT / "tmp"), "--targets", "us10y"]) == 2
    specs = mod._target_specs(2026, datetime(2026, 1, 15, tzinfo=timezone.utc))
    assert specs["cfets"]["period_start"] == "2026-01-01" and specs["cfets"]["period_end"] == "2026-01-31"


def test_d8b2_fetch_self_contained_redaction_and_html_type_guard(tmp_path):
    mod = _fetchmod()
    assert "private_ip" in mod.scan_sensitive_text("192." + "168.1.1")
    assert "email" in mod.scan_sensitive_text("u" + "ser@" + "example.com")
    assert mod.scan_sensitive_text("ok") == []
    code, res = mod.fetch_official(tmp_path / "html", ["us10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=b"<html>maintenance page</html>")), now=NOW)
    assert code == 2 and res["failed"][0]["code"] == "FETCH_UNEXPECTED_CONTENT_TYPE"


def test_d8b2_fetch_safe_discovery_xlsx_and_legacy_xls_fail_closed(tmp_path):
    mod = _fetchmod()
    def handler(request):
        path = request.url.path
        if request.url.host == "www.safe.gov.cn" and path.endswith("22329.html"):
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=b'<a href="/safe/file/x.xlsx" title="\xe9\x93\xb6\xe8\xa1\x8c\xe7\xbb\x93\xe5\x94\xae\xe6\xb1\x87\xe6\x95\xb0\xe6\x8d\xae\xe6\x97\xb6\xe9\x97\xb4\xe5\xba\x8f\xe5\x88\x97">x</a>')
        if request.url.host == "www.safe.gov.cn" and path.endswith("8806.html"):
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=b'<a href="/safe/file/x.xls" title="\xe9\x93\xb6\xe8\xa1\x8c\xe4\xbb\xa3\xe5\xae\xa2\xe6\xb6\x89\xe5\xa4\x96\xe6\x94\xb6\xe4\xbb\x98\xe6\xac\xbe\xe6\x95\xb0\xe6\x8d\xae\xe6\x97\xb6\xe9\x97\xb4\xe5\xba\x8f\xe5\x88\x97">x</a>')
        if request.url.host == "www.safe.gov.cn":
            if path.endswith(".xls"):
                return httpx.Response(200, headers={"Content-Type": "application/vnd.ms-excel"}, content=b"\xd0\xcf\x11\xe0fake")
            return httpx.Response(200, headers={"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}, content=b"PK\x03\x04fake")
        return httpx.Response(404)
    code, res = mod.fetch_official(tmp_path / "safe", ["safe_conversion", "safe_crossborder"], 2026,
                                   transport=httpx.MockTransport(handler), now=NOW)
    assert code == 0 and res["failed"] == []
    assert set(res["fetched"]) == {"official-safe-conversion-2026", "official-safe-crossborder-2026"}
    assert (tmp_path / "safe" / "safe" / "bank_crossborder_receipts_payments_2026.xls").is_file()
    code2, res2 = mod.fetch_official(tmp_path / "bad", ["safe_conversion"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=b'<a href="/x.xls" title="\xe9\x93\xb6\xe8\xa1\x8c\xe7\xbb\x93\xe5\x94\xae\xe6\xb1\x87\xe6\x95\xb0\xe6\x8d\xae\xe6\x97\xb6\xe9\x97\xb4\xe5\xba\x8f\xe5\x88\x97">x</a>')), now=NOW)
    assert code2 == 2 and res2["failed"][0]["code"] == "FETCH_UNSUPPORTED_LEGACY_XLS"
    assert (tmp_path / "safe" / "manifest.json").is_file()
    assert "www.safe.gov.cn" in mod.ALLOWED_HOSTS


def test_d8b2_fetch_year_range_and_security_helpers(tmp_path):
    mod = _fetchmod()
    assert mod.main(["--archive-dir", str(tmp_path / "bad"), "--targets", "us10y", "--year", "1999"]) == 2
    with pytest.raises(mod.FetchError) as ei:
        mod.fetch_official(tmp_path / "bad2", ["us10y"], 2200, now=NOW)
    assert ei.value.code == "FETCH_YEAR_INVALID"


def test_d8b2_fetch_plain_text_html_body_rejected(tmp_path):
    mod = _fetchmod()
    code, res = mod.fetch_official(tmp_path / "plainhtml", ["us10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={"Content-Type": "text/plain"}, content=b"<html>error</html>")), now=NOW)
    assert code == 2 and res["failed"][0]["code"] == "FETCH_UNEXPECTED_CONTENT_TYPE"

def test_d8b3_fetch_target_specs_d8b3_whitelist_and_macro_catalog(tmp_path):
    mod = _fetchmod()
    assert "fred.stlouisfed.org" in mod.ALLOWED_HOSTS and "yield.chinabond.com.cn" in mod.ALLOWED_HOSTS
    specs = mod._target_specs(2026, NOW)
    for name in ("fred_fed_upper", "fred_us_cpi", "cfets_lpr", "cfets_usd_cny", "cn10y"):
        assert name in specs
    assert specs["fred_fed_upper"]["series_id"] == "us_fed_funds_upper"
    assert specs["cfets_lpr"]["series_rows"][0]["series_id"] == "cn_lpr_1y"
    assert specs["cn10y"]["parser_format"] == "chinabond_yield_html"
    code, res = mod.fetch_official(tmp_path / "unv", ["cfets_usd_cny"], 2026, now=NOW)
    assert code == 2 and {f["code"] for f in res["failed"]} == {"FETCH_UNVERIFIED_SOURCE"}
    html = "<table><tr><td>曲线名称</td><td>日期</td><td>10年</td></tr><tr><td>中债国债收益率曲线</td><td>2026-01-05</td><td>1.65</td></tr></table>".encode()
    code2, res2 = mod.fetch_official(tmp_path / "cb", ["cn10y"], 2026,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={"Content-Type": "text/html"}, content=html)), now=NOW)
    assert code2 == 0 and res2["fetched"] == ["official-cn10y-2026"]
    assert (tmp_path / "cb" / "yield" / "chinabond_10y_2026.html").read_bytes() == html
def test_d8b3_macro_fetch_end_to_end_mock_and_replay(tmp_path):
    mod = _fetchmod(); c = _calib()
    def handler(request):
        if request.url.host == "fred.stlouisfed.org":
            q = request.url.params.get("id")
            if q == "DFEDTARU":
                return httpx.Response(200, headers={"Content-Type": "text/csv"}, content=b"observation_date,DFEDTARU\n2026-01-01,4.50\n2026-03-01,4.25\n")
            if q == "CPIAUCSL":
                return httpx.Response(200, headers={"Content-Type": "text/csv"}, content=b"observation_date,CPIAUCSL\n2026-01-01,320.0\n2026-02-01,321.0\n")
        if request.url.host == "www.chinamoney.com.cn":
            payload = {"records": [{"showDateCN": "2026-01-20", "1Y": "3.71", "5Y": "4.21"},
                                   {"showDateCN": "2026-02-20", "1Y": "3.71", "5Y": "4.21"}]}
            return httpx.Response(200, headers={"Content-Type": "application/json"}, content=json.dumps(payload).encode())
        return httpx.Response(404)
    archive = tmp_path / "archive"
    code, res = mod.fetch_official(archive, ["fred_fed_upper", "fred_us_cpi", "cfets_lpr"], 2026,
                                   transport=httpx.MockTransport(handler), now=NOW)
    assert code == 0 and (archive / "macro" / "series_d8b3.csv").is_file()
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    assert len([a for a in manifest["artifacts"] if a["family"] == "macro_series"]) == 1
    report = c.run_calibration(archive, output_dir=tmp_path / "out")
    assert report["overall_status"] == "PASS", report
    assert report["exit_code"] == 0 and report["hash_unchanged_all"] is True
    assert report["replay"]["macro"]["status"] == "PASS"
    assert report["replay"]["macro"]["queries_executed"] >= 2
    assert report["replay"]["macro"]["workspace_rows"] >= 2
    js = (tmp_path / "out" / "calibration_summary.json").read_text(encoding="utf-8")
    md = (tmp_path / "out" / "calibration_summary.md").read_text(encoding="utf-8")
    assert "3.71" not in js and "3.71" not in md and "4.21" not in js and "4.21" not in md
    from tests.test_rmb_fx_spec_traceability import check_redaction
    assert check_redaction(js) == [] and check_redaction(md) == []


def test_d12_nyfed_effr_fetch_and_manifest(tmp_path):
    mod = _fetchmod()
    payload = b'{"refRates":[{"type":"EFFR","effectiveDate":"2026-11-30","targetRateTo":4.0}]}'
    def handler(request):
        assert request.url.host == "markets.newyorkfed.org"
        return httpx.Response(200, headers={"Content-Type": "application/json"}, content=payload)
    code, res = mod.fetch_official(tmp_path / "ny", ["nyfed_fed_upper"], 2026, transport=httpx.MockTransport(handler), now=NOW)
    assert code == 0 and "official-nyfed-fed-upper-2026" in res["fetched"] and "macro-series-d8b3-2026" in res["fetched"]
    assert (tmp_path / "ny" / "macro" / "nyfed_effr_2026.json").read_bytes() == payload
    man = json.loads((tmp_path / "ny" / "manifest.json").read_text(encoding="utf-8"))
    a = [x for x in man["artifacts"] if x["artifact_id"] == "official-nyfed-fed-upper-2026"][0]
    assert a["parser_format"] == "nyfed_effr_json" and a["series_id"] == "us_fed_funds_upper"
    series = (tmp_path / "ny" / "macro" / "series_d8b3.csv").read_text(encoding="utf-8")
    assert "us_fed_funds_upper" in series
