#!/usr/bin/env python3
"""D8b-1 白名单官网只读下载器（GET only；不写仓库/生产目录）。"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_HOSTS = frozenset({"home.treasury.gov", "www.chinamoney.com.cn"})
MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT = 30.0
REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_DIRS = (Path("/data/canonical"), Path("/data/raw"), REPO_ROOT)
CHALLENGE_MARKERS = ("captcha", "cloudflare", "challenge", "人机验证", "验证码", "访问过于频繁")
_UA = "rmb-fx-official-fetch/1.0 (read-only public data)"


class FetchError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _check_dir(archive_dir: Path) -> Path:
    out = Path(archive_dir).resolve()
    for bad in FORBIDDEN_DIRS:
        try:
            if out == bad or out.is_relative_to(bad):
                raise FetchError("FETCH_OUTPUT_DIR_FORBIDDEN")
        except OSError:
            continue
    out.mkdir(parents=True, exist_ok=True)
    return out


def _check_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise FetchError("FETCH_DOMAIN_NOT_WHITELISTED")


def _get(client: httpx.Client, url: str) -> tuple[bytes, dict[str, str], str]:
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
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if ctype.startswith("text/html"):
                    sample = body[:200000].decode("utf-8", "ignore").lower()
                    if any(marker in sample for marker in CHALLENGE_MARKERS):
                        raise FetchError("FETCH_BLOCKED_OR_CHALLENGE", "challenge_page")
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
    }


def fetch_official(archive_dir: Path, targets: list[str], year: int, *,
                   transport: httpx.BaseTransport | None = None,
                   now: datetime | None = None) -> tuple[int, dict]:
    """下载白名单公开官网原件到仓外目录，并生成 d8-manifest-v1。"""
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
            try:
                body, headers, final_url = _get(client, spec["url"])
                fetched_at = now.isoformat()
                rel = spec["file"]
                dest = (out / rel).resolve()
                if not dest.is_relative_to(out):
                    raise FetchError("FETCH_OUTPUT_PATH_ESCAPE")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body)
                entries.append({
                    "artifact_id": f"{spec['artifact_prefix']}-{year}",
                    "family": spec["family"], "file_name": rel,
                    "media_type": spec["media_type"], "parser_format": spec["parser_format"],
                    "byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest(),
                    "source_authority": spec["source_authority"], "source_url": final_url,
                    "source_vintage": spec["source_vintage"], "source_timezone": spec["source_timezone"],
                    "availability_basis": "first_seen", "first_seen_at": fetched_at,
                    "fetched_at": fetched_at,
                    "period_start": spec["period_start"], "period_end": spec["period_end"],
                    "redistribution_allowed": spec["redistribution_allowed"],
                })
            except FetchError as exc:
                failed.append({"target": name, "code": exc.code, "message": str(exc)[:120]})
    manifest = {
        "schema_version": "d8-manifest-v1", "generated_at": now.isoformat(),
        "operator": "d8b1-official-fetch", "artifacts": entries,
    }
    if entries:
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        try:
            from tests.test_rmb_fx_spec_traceability import check_redaction
            hits = check_redaction(manifest_text)
        except Exception:
            hits = []
            lowered = manifest_text.lower()
            if any(token in lowered for token in ("password=", "secret=", "bearer ")):
                hits = ["sensitive"]
        if hits:
            raise FetchError("FETCH_MANIFEST_SENSITIVE")
        (out / "manifest.json").write_text(manifest_text, encoding="utf-8")
    result = {"status": "PASS" if not failed else "PARTIAL_OR_BLOCKED", "archive_dir": str(out),
              "fetched": [e["artifact_id"] for e in entries], "failed": failed}
    return (0 if not failed else 2), result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D8b-1 official read-only fetcher")
    parser.add_argument("--archive-dir", required=True)
    parser.add_argument("--targets", default="us10y,cfets")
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
