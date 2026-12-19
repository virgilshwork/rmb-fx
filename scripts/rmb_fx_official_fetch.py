#!/usr/bin/env python3
"""D8b-1/D8b-2 白名单官网只读下载器（GET only；不写仓库/生产目录）。"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_HOSTS = frozenset({"home.treasury.gov", "www.chinamoney.com.cn", "www.safe.gov.cn", "fred.stlouisfed.org", "yield.chinabond.com.cn", "markets.newyorkfed.org"})
MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT = 30.0
REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_DIRS = (Path("/data/canonical").resolve(strict=False), Path("/data/raw").resolve(strict=False), REPO_ROOT.resolve())
CHALLENGE_MARKERS = ("captcha", "cloudflare", "challenge", "人机验证", "验证码", "访问过于频繁")
_UA = "rmb-fx-official-fetch/1.0 (read-only public data)"
_XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_SAFE_CONVERSION_PAGE = "https://www.safe.gov.cn/safe/2023/0215/22329.html"
_SAFE_CROSSBORDER_PAGE = "https://www.safe.gov.cn/safe/2018/0419/8806.html"
_MANIFEST_SENSITIVE_PATTERNS = (
    ("private_ip", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
    ("private_path", re.compile("(?:^|(?<=[\\s`'\"(\\[,=]))/" + "(?:ho" + "me|Users|ro" + "ot|sr" + "v)/")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
    ("token", re.compile("ghp" + "_[A-Za-z0-9]{20,}|github_pat" + "_[A-Za-z0-9_]{20,}|sk" + "-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}")),
    ("legacy_path", re.compile("finance-" + "data/domains/rmb_fx/")),
)


class FetchError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str, str]] = []
        self._href: str | None = None
        self._title = ""
        self._text = ""

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            d = {k.lower(): (v or "") for k, v in attrs}
            self._href = d.get("href")
            self._title = d.get("title", "")
            self._text = ""

    def handle_data(self, data):
        if self._href is not None:
            self._text += data

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.links.append((self._href, self._title, self._text))
            self._href = None
            self._title = ""
            self._text = ""


def scan_sensitive_text(text: str) -> list[str]:
    """自包含脱敏扫描（返回命中类别，不回显内容）。"""
    if not isinstance(text, str):
        return []
    hits: list[str] = []
    for kind, rx in _MANIFEST_SENSITIVE_PATTERNS:
        for match in rx.finditer(text):
            if kind == "email" and match.group(0).endswith("@local"):
                continue
            hits.append(kind)
            break
    if re.search(r"(?i)authorization\s*:\s*bearer\b", text):
        hits.append("bearer")
    if "PRIVATE KEY" in text:
        hits.append("private_key")
    return sorted(set(hits))


def _check_dir(archive_dir: Path) -> Path:
    out = Path(archive_dir).resolve()
    for bad in FORBIDDEN_DIRS:
        if out == bad or out.is_relative_to(bad):
            raise FetchError("FETCH_OUTPUT_DIR_FORBIDDEN")
    out.mkdir(parents=True, exist_ok=True)
    return out


def _check_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise FetchError("FETCH_DOMAIN_NOT_WHITELISTED")


def _get(client: httpx.Client, url: str, *, expected_media: str | None = None) -> tuple[bytes, dict[str, str], str]:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        _check_url(current)
        try:
            with client.stream("GET", current, headers={"User-Agent": _UA}, follow_redirects=False) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location")
                    if not location:
                        raise FetchError("FETCH_HTTP_ERROR", str(resp.status_code))
                    nxt = urljoin(current, location)
                    parsed = urlparse(nxt)
                    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
                        raise FetchError("FETCH_REDIRECT_OUTSIDE_WHITELIST")
                    current = nxt
                    continue
                if resp.status_code in (403, 429):
                    raise FetchError("FETCH_BLOCKED_OR_CHALLENGE", str(resp.status_code))
                if resp.status_code < 200 or resp.status_code >= 300:
                    raise FetchError("FETCH_HTTP_ERROR", str(resp.status_code))
                ctype = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if expected_media == _XLSX_MEDIA and ctype.startswith("application/vnd.ms-excel"):
                    raise FetchError("FETCH_UNSUPPORTED_LEGACY_XLS")
                cl = resp.headers.get("Content-Length")
                if cl is not None:
                    try:
                        if int(cl) > MAX_BYTES:
                            raise FetchError("FETCH_RESPONSE_TOO_LARGE")
                    except ValueError:
                        pass
                chunks = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise FetchError("FETCH_RESPONSE_TOO_LARGE")
                    chunks.append(chunk)
                body = b"".join(chunks)
                if len(body) == 0:
                    raise FetchError("FETCH_EMPTY_BODY")
                if ctype.startswith("text/html"):
                    sample = body[:200000].decode("utf-8", "ignore").lower()
                    if any(marker in sample for marker in CHALLENGE_MARKERS):
                        raise FetchError("FETCH_BLOCKED_OR_CHALLENGE", "challenge_page")
                    if expected_media and expected_media != "text/html":
                        raise FetchError("FETCH_UNEXPECTED_CONTENT_TYPE")
                if expected_media and expected_media != "text/html":
                    sniff = body[:200000].lstrip().lower()
                    if sniff.startswith(b"<!doctype html") or sniff.startswith(b"<html"):
                        sample = sniff.decode("utf-8", "ignore")
                        if any(marker in sample for marker in CHALLENGE_MARKERS):
                            raise FetchError("FETCH_BLOCKED_OR_CHALLENGE", "challenge_page")
                        raise FetchError("FETCH_UNEXPECTED_CONTENT_TYPE")
                if expected_media == _XLSX_MEDIA:
                    if body.startswith(b"\xd0\xcf\x11\xe0"):
                        raise FetchError("FETCH_UNSUPPORTED_LEGACY_XLS")
                    if not body.startswith(b"PK\x03\x04"):
                        raise FetchError("FETCH_UNEXPECTED_CONTENT_TYPE")
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return body, headers, current
        except httpx.HTTPError as exc:
            raise FetchError("FETCH_NETWORK_ERROR", type(exc).__name__) from exc
    raise FetchError("FETCH_HTTP_ERROR", "too_many_redirects")


def _previous_month(now: datetime) -> tuple[date, date]:
    first = now.date().replace(day=1)
    last_prev = first - timedelta(days=1)
    return last_prev.replace(day=1), last_prev.replace(day=calendar.monthrange(last_prev.year, last_prev.month)[1])


def _target_specs(year: int, now: datetime) -> dict[str, dict]:
    us_url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
              f"daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
              f"&field_tdr_date_value={year}&page&_format=csv")
    cf_url = ("https://www.chinamoney.com.cn/ags/ms/cm-u-bk-fx/RmbIdxHis"
              f"?lang=cn&startDate={year}-01-01&endDate={year}-12-31")
    if year == now.year and now.month > 1:
        ps, pe = _previous_month(now)
    elif year == now.year:
        ps, pe = date(year, 1, 1), date(year, 1, 31)
    elif year < now.year:
        ps, pe = date(year, 12, 1), date(year, 12, 31)
    else:
        ps, pe = date(year, 1, 1), date(year, 1, 31)
    return {
        "us10y": {
            "url": us_url, "file": f"us10y/us_treasury_yield_curve_{year}.csv",
            "family": "yield_daily", "media_type": "text/csv", "parser_format": "us_treasury_wide_csv",
            "period_start": f"{year}-01-01", "period_end": f"{year}-12-31",
            "source_authority": "US Treasury", "source_vintage": "Daily Treasury Par Yield Curve Rates",
            "source_timezone": "America/New_York", "redistribution_allowed": True,
            "artifact_prefix": "official-us10y",
        },
        "cfets": {
            "url": cf_url, "file": f"cfets/rmbidx_history_{year}.json",
            "family": "fx_cfets", "media_type": "application/json", "parser_format": "cfets_history_json",
            "period_start": ps.isoformat(), "period_end": pe.isoformat(),
            "source_authority": "CFETS", "source_vintage": "CFETS RMB Exchange Rate Index official history",
            "source_timezone": "Asia/Shanghai", "redistribution_allowed": False,
            "artifact_prefix": "official-cfets-rmbidx",
        },
        "safe_conversion": {
            "discover_url": _SAFE_CONVERSION_PAGE, "link_title": "银行结售汇数据时间序列",
            "file": f"safe/bank_fx_settlement_conversion_{year}.xlsx",
            "family": "safe_conversion", "media_type": _XLSX_MEDIA, "parser_format": "safe_conversion_xlsx",
            "period_start": "2010-01-01", "period_end": f"{year}-12-31",
            "source_authority": "SAFE", "source_vintage": "SAFE bank FX settlement/sale time series",
            "source_timezone": "Asia/Shanghai", "redistribution_allowed": False,
            "artifact_prefix": "official-safe-conversion",
        },
        "safe_crossborder": {
            "discover_url": _SAFE_CROSSBORDER_PAGE, "link_title": "银行代客涉外收付款数据时间序列",
            "allow_legacy_xls": True,
            "file": f"safe/bank_crossborder_receipts_payments_{year}.xlsx",
            "family": "safe_crossborder", "media_type": _XLSX_MEDIA, "parser_format": "safe_crossborder_xlsx",
            "period_start": "2010-01-01", "period_end": f"{year}-12-31",
            "source_authority": "SAFE", "source_vintage": "SAFE cross-border receipts/payments time series",
            "source_timezone": "Asia/Shanghai", "redistribution_allowed": False,
            "artifact_prefix": "official-safe-crossborder",
        },
        "fred_fed_upper": {
            "url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU",
            "file": f"macro/fred_dfedtaru_{year}.csv",
            "family": "macro_observation", "media_type": "text/csv", "parser_format": "fred_macro_csv",
            "period_start": "2000-01-01", "period_end": f"{year}-12-31",
            "source_authority": "FRED", "source_vintage": "Federal Funds Target Range Upper Limit",
            "source_timezone": "America/New_York", "redistribution_allowed": True,
            "artifact_prefix": "official-fred-fed-upper", "series_id": "us_fed_funds_upper", "frequency": "E",
            "series_rows": [{"series_id": "us_fed_funds_upper", "label_zh": "美联储联邦基金利率上限",
                             "economy": "US", "theme": "policy_rate", "frequency": "E", "measure": "level",
                             "unit": "pct", "seasonal_adjustment": "NSA", "provider": "FRED",
                             "definition": "Federal Funds Target Range Upper Limit", "tenor": "", "source_series_code": "DFEDTARU"}],
        },
        "nyfed_fed_upper": {
            "url": f"https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={year - 1}-01-01&endDate={year}-12-31",
            "file": f"macro/nyfed_effr_{year}.json",
            "family": "macro_observation", "media_type": "application/json", "parser_format": "nyfed_effr_json",
            "period_start": f"{year - 1}-01-01", "period_end": f"{year}-12-31",
            "source_authority": "NYFed", "source_vintage": "NY Fed Effective Federal Funds Rate (EFFR) Target Range Upper Limit",
            "source_timezone": "America/New_York", "redistribution_allowed": True,
            "artifact_prefix": "official-nyfed-fed-upper", "series_id": "us_fed_funds_upper", "frequency": "E",
            "series_rows": [{"series_id": "us_fed_funds_upper", "label_zh": "美联储联邦基金利率上限",
                             "economy": "US", "theme": "policy_rate", "frequency": "E", "measure": "level",
                             "unit": "pct", "seasonal_adjustment": "NSA", "provider": "NYFed",
                             "definition": "Federal Funds Target Range Upper Limit", "tenor": "",
                             "source_series_code": "EFFR_TARGET_TO"}],
        },
        "fred_us_cpi": {
            "url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCSL",
            "file": f"macro/fred_cpiaucsl_{year}.csv",
            "family": "macro_observation", "media_type": "text/csv", "parser_format": "fred_macro_csv",
            "period_start": "2000-01-01", "period_end": f"{year}-12-31",
            "source_authority": "FRED", "source_vintage": "Consumer Price Index for All Urban Consumers: All Items",
            "source_timezone": "America/New_York", "redistribution_allowed": True,
            "artifact_prefix": "official-fred-us-cpi", "series_id": "us_cpi_index", "frequency": "M",
            "series_rows": [{"series_id": "us_cpi_index", "label_zh": "美国CPI指数",
                             "economy": "US", "theme": "price", "frequency": "M", "measure": "level",
                             "unit": "index_pt", "seasonal_adjustment": "SA", "provider": "FRED",
                             "definition": "Consumer Price Index for All Urban Consumers: All Items",
                             "tenor": "", "source_series_code": "CPIAUCSL"}],
        },
        "cfets_lpr": {
            "url": ("https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/LprHis"
                    f"?lang=CN&strStartDate={year}-01-01&strEndDate={year}-12-31"),
            "file": f"macro/cfets_lpr_{year}.json",
            "family": "macro_observation", "media_type": "application/json", "parser_format": "cfets_lpr_json",
            "period_start": f"{year}-01-01", "period_end": f"{year}-12-31",
            "source_authority": "CFETS", "source_vintage": "CFETS LPR official history JSON",
            "source_timezone": "Asia/Shanghai", "redistribution_allowed": False,
            "artifact_prefix": "official-cfets-lpr",
            "series_rows": [
                {"series_id": "cn_lpr_1y", "label_zh": "中国1年期LPR", "economy": "CN", "theme": "policy_rate",
                 "frequency": "E", "measure": "level", "unit": "pct", "seasonal_adjustment": "NSA", "provider": "CFETS",
                 "definition": "Loan Prime Rate 1Y", "tenor": "1Y", "source_series_code": "LPR1Y"},
                {"series_id": "cn_lpr_5y", "label_zh": "中国5年期LPR", "economy": "CN", "theme": "policy_rate",
                 "frequency": "E", "measure": "level", "unit": "pct", "seasonal_adjustment": "NSA", "provider": "CFETS",
                 "definition": "Loan Prime Rate 5Y", "tenor": "5Y", "source_series_code": "LPR5Y"},
            ],
        },
        "cfets_usd_cny": {"unverified_reason": "no confirmed official 16:30 CST closing JSON/table; 9:15 parity not used"},
        "cn10y": {"url": f"https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery?startDate={year}-01-01&endDate={year}-12-31&gjqx=10&qxId=hzsylqx&locale=cn_ZH",
                  "file": f"yield/chinabond_10y_{year}.html", "family": "yield_daily", "media_type": "text/html",
                  "parser_format": "chinabond_yield_html", "period_start": f"{year}-01-01", "period_end": f"{year}-12-31",
                  "source_authority": "ChinaBond", "source_vintage": "中债国债收益率曲线 10Y",
                  "source_timezone": "Asia/Shanghai", "redistribution_allowed": False, "artifact_prefix": "official-cn10y"},
    }


def _discover_official_link(client: httpx.Client, page_url: str, title: str, *, allow_legacy_xls: bool = False) -> str:
    body, _headers, final_url = _get(client, page_url, expected_media="text/html")
    parser = _LinkParser()
    try:
        parser.feed(body.decode("utf-8", "ignore"))
    except Exception as exc:
        raise FetchError("FETCH_HTTP_ERROR", "html_parse_failed") from exc
    for href, link_title, link_text in parser.links:
        if link_title.strip() != title and link_text.strip() != title:
            continue
        url = urljoin(final_url, href)
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "www.safe.gov.cn":
            raise FetchError("FETCH_REDIRECT_OUTSIDE_WHITELIST")
        suffix = Path(parsed.path).suffix.lower()
        if suffix == ".xls":
            if allow_legacy_xls:
                return url
            raise FetchError("FETCH_UNSUPPORTED_LEGACY_XLS")
        if suffix != ".xlsx":
            raise FetchError("FETCH_UNEXPECTED_CONTENT_TYPE")
        return url
    raise FetchError("FETCH_LINK_NOT_FOUND")


def fetch_official(archive_dir: Path, targets: list[str], year: int, *,
                   transport: httpx.BaseTransport | None = None,
                   now: datetime | None = None) -> tuple[int, dict]:
    """下载白名单公开官网原件到仓外目录，并生成 d8-manifest-v1。"""
    if not isinstance(year, int) or year < 2000 or year > 2100:
        raise FetchError("FETCH_YEAR_INVALID")
    now = now or datetime.now(timezone.utc)
    out = _check_dir(Path(archive_dir))
    specs = _target_specs(year, now)
    entries: list[dict] = []
    failed: list[dict] = []
    with httpx.Client(transport=transport, timeout=TIMEOUT) as client:
        for name in targets:
            spec = specs.get(name)
            if spec is None:
                failed.append({"target": name, "code": "FETCH_TARGET_UNKNOWN"})
                continue
            if spec.get("unverified_reason"):
                failed.append({"target": name, "code": "FETCH_UNVERIFIED_SOURCE", "message": spec["unverified_reason"][:120]})
                continue
            try:
                if spec.get("discover_url"):
                    url = _discover_official_link(client, spec["discover_url"], spec["link_title"],
                                                  allow_legacy_xls=bool(spec.get("allow_legacy_xls")))
                else:
                    url = spec["url"]
                media_type = spec["media_type"]; parser_format = spec.get("parser_format"); rel = spec["file"]
                if spec.get("allow_legacy_xls") and Path(urlparse(url).path).suffix.lower() == ".xls":
                    media_type = "application/vnd.ms-excel"; parser_format = "safe_crossborder_xls"
                    rel = f"safe/bank_crossborder_receipts_payments_{year}.xls"
                body, headers, final_url = _get(client, url, expected_media=media_type)
                fetched_at = now.isoformat()
                dest = (out / rel).resolve()
                if not dest.is_relative_to(out):
                    raise FetchError("FETCH_OUTPUT_PATH_ESCAPE")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if media_type == "application/vnd.ms-excel" and not body.startswith(b"\xd0\xcf\x11\xe0"):
                    raise FetchError("FETCH_UNEXPECTED_CONTENT_TYPE")
                dest.write_bytes(body)
                entries.append({
                    "artifact_id": f"{spec['artifact_prefix']}-{year}",
                    "family": spec["family"], "file_name": rel,
                    "media_type": media_type, **({"parser_format": parser_format} if parser_format else {}),
                    "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
                    "source_authority": spec["source_authority"], "source_url": final_url,
                    "source_vintage": spec["source_vintage"], "source_timezone": spec["source_timezone"],
                    "availability_basis": "first_seen", "first_seen_at": fetched_at,
                    "fetched_at": fetched_at,
                    "period_start": spec["period_start"], "period_end": spec["period_end"],
                    "redistribution_allowed": spec["redistribution_allowed"],
                    **({"series_id": spec["series_id"]} if spec.get("series_id") else {}),
                    **({"frequency": spec["frequency"]} if spec.get("frequency") else {}),
                })
            except FetchError as exc:
                failed.append({"target": name, "code": exc.code, "message": str(exc)[:120]})
    fetched_ids = {e["artifact_id"] for e in entries}
    macro_rows = []
    for name in targets:
        spec = specs.get(name)
        if spec and spec.get("series_rows") and f"{spec['artifact_prefix']}-{year}" in fetched_ids:
            macro_rows.extend(spec["series_rows"])
    if macro_rows:
        rel = "macro/series_d8b3.csv"
        dest = (out / rel).resolve()
        if not dest.is_relative_to(out):
            raise FetchError("FETCH_OUTPUT_PATH_ESCAPE")
        dest.parent.mkdir(parents=True, exist_ok=True)
        header = ["series_id", "label_zh", "economy", "theme", "frequency", "measure", "unit",
                  "seasonal_adjustment", "provider", "definition", "tenor", "source_series_code"]
        unique_rows = []
        seen_ids = set()
        for row in macro_rows:
            sid = str(row.get("series_id", ""))
            if sid and sid not in seen_ids:
                seen_ids.add(sid)
                unique_rows.append(row)
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf, fieldnames=header, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in unique_rows:
            writer.writerow({k: row.get(k, "") for k in header})
        body = buf.getvalue().encode("utf-8")
        dest.write_bytes(body)
        entries.append({
            "artifact_id": f"macro-series-d8b3-{year}", "family": "macro_series", "file_name": rel,
            "media_type": "text/csv", "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
            "source_authority": "FRED/CFETS", "source_url": "https://fred.stlouisfed.org/",
            "source_vintage": "D8b-3 derived macro series catalog", "source_timezone": "Asia/Shanghai",
            "availability_basis": "first_seen", "first_seen_at": now.isoformat(), "fetched_at": now.isoformat(),
            "period_start": f"{year}-01-01", "period_end": f"{year}-12-31", "redistribution_allowed": False,
        })
    manifest = {
        "schema_version": "d8-manifest-v1", "generated_at": now.isoformat(),
        "operator": "d8b1-official-fetch", "artifacts": entries,
    }
    if entries:
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        if scan_sensitive_text(manifest_text):
            raise FetchError("FETCH_MANIFEST_SENSITIVE")
        manifest_path = (out / "manifest.json").resolve(strict=False)
        if not manifest_path.is_relative_to(out):
            raise FetchError("FETCH_OUTPUT_PATH_ESCAPE")
        manifest_path.write_text(manifest_text, encoding="utf-8")
    result = {"status": "PASS" if not failed else "PARTIAL_OR_BLOCKED", "archive_dir": str(out),
              "fetched": [e["artifact_id"] for e in entries], "failed": failed}
    return (0 if not failed else 2), result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D8b-1/D8b-2 official read-only fetcher")
    parser.add_argument("--archive-dir", required=True)
    parser.add_argument("--targets", default="us10y,cfets,safe_conversion,safe_crossborder,fred_fed_upper,fred_us_cpi,cfets_lpr,cfets_usd_cny,cn10y")
    parser.add_argument("--year", type=int, default=datetime.now(timezone.utc).year)
    args = parser.parse_args(argv)
    targets = [t.strip().lower() for t in args.targets.split(",") if t.strip()]
    try:
        code, result = fetch_official(Path(args.archive_dir), targets, args.year)
    except FetchError as exc:
        print(json.dumps({"status": "BLOCKED", "code": exc.code}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
