"""Phase 1b 离线适配器（Task D6a）纯离线测试。

全部用例命名 ``test_d6a_*``；模块顶层不 import ``adapter_base`` / ``fx_adapter``（延迟导入），
缺失新模块时各用例逐条精准失败而不是 collection error。
所有归档样例均在 ``tmp_path`` 内现场生成，零外网调用、零仓库静态外部归档。
"""
from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

TZ8 = timezone(timedelta(hours=8))
SEP = date(2026, 9, 1)
OCT = date(2026, 10, 1)
CNY_BASIS = "16:30 CST closing"
CNH_BASIS = "17:00 HKT closing"
CNY_CAL, CNH_CAL, CFETS_CAL = "cal-cny-2026", "cal-cnh-2026", "cal-cfets-2026"
CAL_BASIS = "CFETS 官方交易日历 2026 银行间市场公告版"
CFETS_URL = "https://www.chinamoney.com.cn/chinese/bmkidxrud/"
FX_URL = "https://www.chinamoney.com.cn/chinese/bkccpr/"


def _mod(name: str):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _artifact(ab, content: bytes | str, *, uri: str = "archive://rmb-fx/test/doc",
              media_type: str = "text/plain"):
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


def _release_kwargs(**overrides):
    base = dict(
        release_id="d6a-rel",
        source_url=CFETS_URL,
        source_vintage="2026-10 归档样式",
        source_timezone="Asia/Shanghai",
        fetched_at=datetime(2026, 10, 30, 19, 0, tzinfo=TZ8),
        published_at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
    )
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- #
# 1. RawArtifact 读取与 SHA-256 防篡改
# --------------------------------------------------------------------------- #
def test_d6a_read_raw_artifact_happy_path_and_hash_verify(tmp_path):
    ab = _mod("adapter_base")
    path = _write(tmp_path / "note.html", "<html><body>CFETS</body></html>")
    data = path.read_bytes()
    art = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/2026-10/note.html",
                               media_type="  TEXT/HTML ; charset=UTF-8 ")
    assert art.raw_sha256 == _sha(data) and len(art.raw_sha256) == 64
    assert art.byte_size == len(data) and art.content_bytes == data
    assert art.media_type == "text/html ; charset=utf-8"

    verified = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/2026-10/note.html",
                                    media_type="text/html", expected_raw_sha256=art.raw_sha256)
    assert verified.raw_sha256 == art.raw_sha256

    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.read_raw_artifact(path, raw_uri="archive://x/y", media_type="   ")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.read_raw_artifact(path, raw_uri="archive://x/y", media_type="text/plain",
                             expected_raw_sha256="not-a-sha")


def test_d6a_read_raw_artifact_fail_closed_boundaries(tmp_path):
    ab = _mod("adapter_base")
    root = tmp_path / "archive_root"
    root.mkdir()
    empty = _write(root / "empty.txt", "")
    good = _write(root / "good.txt", "payload")

    with _expect(ab.CODE_ADAPTER_RAW_MISSING):
        ab.read_raw_artifact(root / "nope.txt", raw_uri="archive://rmb-fx/x", media_type="text/plain")
    with _expect(ab.CODE_ADAPTER_RAW_MISSING):
        ab.read_raw_artifact(good, raw_uri="archive://rmb-fx/x", media_type="text/plain",
                             archive_root=tmp_path / "no_root")
    with _expect(ab.CODE_ADAPTER_RAW_EMPTY):
        ab.read_raw_artifact(empty, raw_uri="archive://rmb-fx/x", media_type="text/plain")
    with _expect(ab.CODE_ADAPTER_RAW_HASH_MISMATCH):
        ab.read_raw_artifact(good, raw_uri="archive://rmb-fx/x", media_type="text/plain",
                             expected_raw_sha256="0" * 64)

    outside = _write(tmp_path / "outside.txt", "outside")
    escape = root / "escape.txt"
    escape.symlink_to(outside)
    with _expect(ab.CODE_ADAPTER_SYMLINK_ESCAPE):
        ab.read_raw_artifact(escape, raw_uri="archive://rmb-fx/x", media_type="text/plain",
                             archive_root=root)
    dangling = root / "dangling.txt"
    dangling.symlink_to(tmp_path / "missing-target.txt")
    with _expect(ab.CODE_ADAPTER_SYMLINK_ESCAPE):
        ab.read_raw_artifact(dangling, raw_uri="archive://rmb-fx/x", media_type="text/plain",
                             archive_root=root)
    for bad_uri in (
        "/ho" + "me/alice/raw.html",
        "file:///" + "ho" + "me/alice/raw.html",
        "C:\\U" + "sers\\bob\\raw.html",
        "archive://rmb-fx/../secret",
        "not-a-uri",
        "archive://rmb-fx/has space",
    ):
        with _expect(ab.CODE_ADAPTER_RAW_URI_INVALID):
            ab.read_raw_artifact(good, raw_uri=bad_uri, media_type="text/plain")


# --------------------------------------------------------------------------- #
# 2. build_release_from_artifact
# --------------------------------------------------------------------------- #
def test_d6a_build_release_three_availability_bases_and_dst(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    path = _write(tmp_path / "raw.txt", "payload")
    art = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/raw.txt", media_type="text/plain")

    ts = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        **_release_kwargs(),
    )
    assert ts.available_at == datetime(2026, 10, 30, 18, 0, tzinfo=TZ8)
    assert ts.published_at == ts.available_at and ts.first_seen_at is None

    date_only = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_DATE_ONLY,
        **_release_kwargs(release_id="d6a-date", published_at=None,
                          published_date=date(2026, 10, 30)),
    )
    expected_sh = datetime(2026, 10, 31, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert date_only.available_at == expected_sh
    assert date_only.available_at.utcoffset() == timedelta(hours=8)

    summer = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_DATE_ONLY,
        **_release_kwargs(release_id="d6a-ny-summer", source_timezone="America/New_York",
                          published_at=None, published_date=date(2026, 6, 30)),
    )
    winter = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.VERIFIED_DATE_ONLY,
        **_release_kwargs(release_id="d6a-ny-winter", source_timezone="America/New_York",
                          published_at=None, published_date=date(2026, 11, 1)),
    )
    assert summer.available_at == datetime(2026, 7, 1, 0, 0, tzinfo=ZoneInfo("America/New_York"))
    assert winter.available_at == datetime(2026, 11, 2, 0, 0, tzinfo=ZoneInfo("America/New_York"))
    assert summer.available_at.utcoffset() == timedelta(hours=-4)
    assert winter.available_at.utcoffset() == timedelta(hours=-5)

    first_seen_at = datetime(2026, 10, 31, 9, 0, tzinfo=TZ8)
    seen = ab.build_release_from_artifact(
        art, availability_basis=contracts.AvailabilityBasis.FIRST_SEEN,
        **_release_kwargs(release_id="d6a-first-seen", published_at=None,
                          fetched_at=first_seen_at + timedelta(hours=2), first_seen_at=first_seen_at),
    )
    assert seen.available_at == first_seen_at and seen.first_seen_at == first_seen_at


def test_d6a_build_release_invalid_inputs_mapped_to_adapter_error(tmp_path):
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    Av = contracts.AvailabilityBasis
    path = _write(tmp_path / "raw.txt", "payload")
    art = ab.read_raw_artifact(path, raw_uri="archive://rmb-fx/raw.txt", media_type="text/plain")

    cases = [
        # naive published_at
        dict(availability_basis=Av.VERIFIED_TIMESTAMP,
             **{**_release_kwargs(), "published_at": datetime(2026, 10, 30, 18, 0)}),
        # naive fetched_at
        dict(availability_basis=Av.VERIFIED_TIMESTAMP,
             **{**_release_kwargs(), "fetched_at": datetime(2026, 10, 30, 19, 0)}),
        # unknown IANA timezone
        dict(availability_basis=Av.VERIFIED_TIMESTAMP,
             **{**_release_kwargs(source_timezone="Mars/Olympus")}),
        # date_only given datetime
        dict(availability_basis=Av.VERIFIED_DATE_ONLY,
             **{**_release_kwargs(published_at=None,
                                  published_date=datetime(2026, 10, 30, 0, 0, tzinfo=TZ8))}),
        # date_only given published_at
        dict(availability_basis=Av.VERIFIED_DATE_ONLY,
             **{**_release_kwargs(published_date=date(2026, 10, 30))}),
        # first_seen fetched before first_seen
        dict(availability_basis=Av.FIRST_SEEN,
             **{**_release_kwargs(published_at=None, first_seen_at=datetime(2026, 11, 2, 9, 0, tzinfo=TZ8))}),
        # empty release_id
        dict(availability_basis=Av.VERIFIED_TIMESTAMP, **{**_release_kwargs(release_id=" ")}),
        # naive first_seen
        dict(availability_basis=Av.FIRST_SEEN,
             **{**_release_kwargs(published_at=None, first_seen_at=datetime(2026, 10, 31, 9, 0))}),
    ]
    for kwargs in cases:
        with _expect(ab.CODE_ADAPTER_RELEASE_INVALID):
            ab.build_release_from_artifact(art, **kwargs)

    bad_art = ab.RawArtifact(raw_uri="archive://x/y", raw_sha256="abc", byte_size=1,
                             content_bytes=b"x", media_type="text/plain")
    with _expect(ab.CODE_ADAPTER_RELEASE_INVALID):
        ab.build_release_from_artifact(bad_art, availability_basis=Av.VERIFIED_TIMESTAMP,
                                       **_release_kwargs())


# --------------------------------------------------------------------------- #
# 3. 去重判定
# --------------------------------------------------------------------------- #
def test_d6a_dedup_decision_idempotent_and_conflict_blocked():
    ab = _mod("adapter_base")
    contracts = _mod("contracts")
    FX = contracts.FxPriceMonthEnd
    K = contracts.InstrumentKind

    def row(release_id="r1", value=7.12):
        return FX(series_id="fx.usd_cny", report_month=OCT, release_id=release_id,
                  instrument_kind=K.BILATERAL_RATE, observed_date=date(2026, 10, 30),
                  value=value, status=contracts.ObservationStatus.REPORTED,
                  source_locator="csv:row=2", quote_direction=contracts.QuoteDirection.CNY_PER_USD,
                  time_basis=CNY_BASIS, official_mom_pct=None)

    sig_a = ab.compute_content_signature([row()])
    sig_b = ab.compute_content_signature([row(release_id="other-release")])
    assert sig_a == sig_b and len(sig_a) == 64
    assert ab.compute_content_signature([row(value=7.13)]) != sig_a

    raw_sha = _sha(b"archive-bytes")
    existing: dict[str, str] = {}
    assert ab.dedup_decision(existing, raw_sha, sig_a) == ab.DEDUP_NEW
    existing[raw_sha] = sig_a
    snapshot = dict(existing)
    assert ab.dedup_decision(existing, raw_sha, sig_a) == ab.DEDUP_DUPLICATE
    assert existing == snapshot  # 不修改入参映射
    with _expect(ab.CODE_ADAPTER_AMBIGUOUS_RECORD):
        ab.dedup_decision(existing, raw_sha, sig_b + "x")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.dedup_decision(existing, "zz", sig_a)
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.dedup_decision(existing, raw_sha, "")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.compute_content_signature([])
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.compute_content_signature([object()])
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        ab.compute_content_signature([row(value=float("nan"))])
    assert ab.DEDUP_NEW == "new" and ab.DEDUP_DUPLICATE == "deduplicated"
    assert ab.ALLOWED_DEDUP_DECISIONS == ("new", "deduplicated")


# --------------------------------------------------------------------------- #
# 4. CFETS 公告解析
# --------------------------------------------------------------------------- #
def test_d6a_cfets_parse_english_html_and_text_anchor_2026_10():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    contracts = _mod("contracts")
    sentence = ("As of October 30, 2026, the CFETS RMB Index stood at 103.77, "
                "up 0.55% from the end of the previous month.")
    distraction = "The BIS currency basket level was 98.40, up 0.90%."
    html = f"<html><body><p>{sentence}</p><p>{distraction}</p></body></html>"
    art_html = _artifact(ab, html, uri="archive://rmb-fx/2026-10/cfets.html", media_type="text/html")
    row_html = fa.parse_cfets_index_announcement(art_html, release_id="rel-cfets-oct", report_month=OCT)
    assert row_html.series_id == "cfets.rmb_index"
    assert row_html.instrument_kind is contracts.InstrumentKind.INDEX_LEVEL
    assert row_html.quote_direction is None and row_html.time_basis is None
    assert row_html.observed_date == date(2026, 10, 30)
    assert row_html.report_month == OCT
    assert row_html.value == 103.77
    assert row_html.official_mom_pct == pytest.approx(0.55)
    assert row_html.status is contracts.ObservationStatus.REPORTED
    assert row_html.source_locator.startswith("html:text:line=")

    text = sentence + "\n" + distraction + "\n"
    art_text = _artifact(ab, text, media_type="text/plain")
    row_text = fa.parse_cfets_index_announcement(art_text, release_id="rel-cfets-oct", report_month=OCT)
    assert row_text.value == 103.77 and row_text.official_mom_pct == pytest.approx(0.55)
    assert row_text.source_locator == "text:line=1"

    art_json = _artifact(ab, json.dumps({"observed_date": "2026-10-30", "value": 103.77,
                                         "official_mom_pct": 0.55}), media_type="application/json")
    row_json = fa.parse_cfets_index_announcement(art_json, release_id="rel-cfets-oct")
    assert row_json.report_month == OCT and row_json.source_locator == "json:root"
    assert row_json.official_mom_pct == pytest.approx(0.55)


def test_d6a_cfets_parse_chinese_directions_up_down_flat():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    cases = {
        "截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末上涨0.55%。": 0.55,
        "截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末升值0.31%。": 0.31,
        "截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末下跌0.42%。": -0.42,
        "截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末贬值0.20%。": -0.20,
        "截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末持平。": 0.0,
        "As of October 30, 2026, the CFETS RMB Index stood at 103.77, down 0.42% from the previous month.": -0.42,
        "As of October 30, 2026, the CFETS RMB Index stood at 103.77, unchanged from the previous month.": 0.0,
    }
    for text, expected in cases.items():
        art = _artifact(ab, text, media_type="text/plain")
        row = fa.parse_cfets_index_announcement(art, release_id="rel", report_month=OCT)
        assert row.official_mom_pct == pytest.approx(expected), text
        assert row.value == 103.77
        if expected == 0.0:
            assert str(row.official_mom_pct) == "0.0"


def test_d6a_cfets_parse_structured_json_reported_and_non_reported():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    contracts = _mod("contracts")
    payload = {"records": [
        {"series_id": "cfets.rmb_index", "observed_date": "2026-10-30", "value": 103.77,
         "official_mom_pct": 0.55},
    ]}
    row = fa.parse_cfets_index_announcement(
        _artifact(ab, json.dumps(payload), media_type="application/json"),
        release_id="rel", report_month=OCT)
    assert row.source_locator == "json:records[0]" and row.value == 103.77

    for status in ("suppressed", "withdrawn"):
        payload = {"records": [
            {"series_id": "cfets.rmb_index", "observed_date": "2026-10-30", "status": status},
        ]}
        row = fa.parse_cfets_index_announcement(
            _artifact(ab, json.dumps(payload), media_type="text/json"), release_id="rel")
        assert row.status is contracts.ObservationStatus(status)
        assert row.value is None and row.official_mom_pct is None
        assert row.report_month == OCT

    with _expect(ab.CODE_ADAPTER_FORMAT_UNSUPPORTED):
        fa.parse_cfets_index_announcement(
            _artifact(ab, "<xml/>", media_type="application/xml"), release_id="rel")


def test_d6a_cfets_parse_fail_closed_date_direction_conflict_and_value():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")

    def parse_text(text, **kw):
        return fa.parse_cfets_index_announcement(_artifact(ab, text), release_id="rel", **kw)

    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        parse_text("As of October 30, 2026, no index here.")
    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        parse_text("The CFETS RMB Index stood at 103.77, up 0.55%.")
    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        parse_text("As of October 30, 2026, the CFETS RMB Index stood at 103.77, 0.55% from the previous month.")
    with _expect(ab.CODE_ADAPTER_AMBIGUOUS_RECORD):
        parse_text("As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% from the previous "
                   "month. The CFETS RMB Index was 104.10, up 0.60%.")
    with _expect(ab.CODE_ADAPTER_AMBIGUOUS_RECORD):
        parse_text("截至2026年10月30日，CFETS人民币汇率指数为103.77，上涨0.55%。另一份2026年11月30日公告为104.00。")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse_text("As of October 30, 2026, the CFETS RMB Index stood at 0, up 0.10%.")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse_text("As of October 30, 2026, the CFETS RMB Index stood at -1.5, up 0.10%.")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse_text("As of February 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55%.")

    def parse_json(payload):
        return fa.parse_cfets_index_announcement(
            _artifact(ab, json.dumps(payload), media_type="application/json"), release_id="rel")

    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_cfets_index_announcement(
            _artifact(ab, '{"observed_date":"2026-10-30","value":NaN}', media_type="application/json"),
            release_id="rel")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_cfets_index_announcement(
            _artifact(ab, '{"observed_date":"2026-10-30","value":1e999}', media_type="application/json"),
            release_id="rel")
    with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
        parse_json({"observed_date": "2026-10-30", "value": 103.77, "quote_direction": "cny_per_usd"})
    with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
        parse_json({"observed_date": "2026-10-30", "value": 103.77, "time_basis": CNY_BASIS})
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse_json({"observed_date": "2026-10-30", "value": True})


def test_d6a_cfets_parse_report_month_inference_vs_explicit_check():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    text = "As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% from the previous month."
    art = _artifact(ab, text)

    inferred = fa.parse_cfets_index_announcement(art, release_id="rel")
    assert inferred.report_month == OCT
    explicit_ok = fa.parse_cfets_index_announcement(art, release_id="rel", report_month=OCT)
    assert explicit_ok.report_month == OCT
    with _expect(ab.CODE_ADAPTER_DATE_OUT_OF_MONTH):
        fa.parse_cfets_index_announcement(art, release_id="rel", report_month=SEP)
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_cfets_index_announcement(art, release_id="rel", report_month=date(2026, 10, 2))
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_cfets_index_announcement(art, release_id="rel",
                                          report_month=datetime(2026, 10, 1, 0, 0, tzinfo=TZ8))

    json_art = _artifact(ab, json.dumps({
        "series_id": "cfets.rmb_index", "observed_date": "2026-10-30", "value": 103.77,
        "report_month": "2026-09-01",
    }), media_type="application/json")
    with _expect(ab.CODE_ADAPTER_DATE_OUT_OF_MONTH):
        fa.parse_cfets_index_announcement(json_art, release_id="rel")
    ok_art = _artifact(ab, json.dumps({
        "series_id": "cfets.rmb_index", "observed_date": "2026-10-30", "value": 103.77,
        "report_month": "2026-10-01",
    }), media_type="application/json")
    assert fa.parse_cfets_index_announcement(ok_art, release_id="rel", report_month=OCT).report_month == OCT


# --------------------------------------------------------------------------- #
# 5. 双边汇率归档解析
# --------------------------------------------------------------------------- #
def test_d6a_bilateral_archive_csv_and_json_roundtrip():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    contracts = _mod("contracts")
    csv_text = ("series_id,observed_date,value,quote_direction,time_basis\n"
                f"fx.usd_cny,2026-10-30,7.1200,cny_per_usd,{CNY_BASIS}\n"
                f"fx.usd_cnh,2026-10-29,7.1350,cny_per_usd,{CNH_BASIS}\n")
    art_csv = _artifact(ab, csv_text, media_type="text/csv")
    rows = fa.parse_fx_bilateral_archive(art_csv, release_id="rel-fx", report_month=OCT)
    assert [r.series_id for r in rows] == ["fx.usd_cnh", "fx.usd_cny"]
    assert [r.source_locator for r in rows] == ["csv:row=3", "csv:row=2"]
    by_series = {r.series_id: r for r in rows}
    assert by_series["fx.usd_cny"].value == pytest.approx(7.12)
    assert by_series["fx.usd_cnh"].value == pytest.approx(7.135)
    assert by_series["fx.usd_cny"].time_basis == CNY_BASIS
    assert by_series["fx.usd_cnh"].time_basis == CNH_BASIS
    assert all(r.quote_direction is contracts.QuoteDirection.CNY_PER_USD for r in rows)
    assert all(r.official_mom_pct is None for r in rows)
    assert all(r.instrument_kind is contracts.InstrumentKind.BILATERAL_RATE for r in rows)
    assert all(r.report_month == OCT for r in rows)

    json_rows = [
        {"series_id": "fx.usd_cnh", "observed_date": "2026-10-29", "value": 7.1350,
         "quote_direction": "cny_per_usd", "time_basis": CNH_BASIS},
        {"series_id": "fx.usd_cny", "observed_date": "2026-10-30", "value": 7.1200,
         "quote_direction": "cny_per_usd", "time_basis": CNY_BASIS},
    ]
    art_json = _artifact(ab, json.dumps({"records": json_rows}), media_type="application/json")
    rows_j = fa.parse_fx_bilateral_archive(art_json, release_id="rel-fx", report_month=OCT)
    assert [r.series_id for r in rows_j] == ["fx.usd_cnh", "fx.usd_cny"]
    assert [r.source_locator for r in rows_j] == ["json:records[0]", "json:records[1]"]
    assert all(r.report_month == OCT for r in rows_j)
    assert {r.series_id: r.value for r in rows_j} == {"fx.usd_cnh": pytest.approx(7.135),
                                                     "fx.usd_cny": pytest.approx(7.12)}


def test_d6a_bilateral_archive_fail_closed_basis_status_and_duplicates():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    contracts = _mod("contracts")
    header = "series_id,observed_date,value,quote_direction,time_basis,status,report_month,official_mom_pct\n"

    def parse(body):
        return fa.parse_fx_bilateral_archive(
            _artifact(ab, header + body, media_type="text/csv"), release_id="rel-fx")

    with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
        parse(f"fx.usd_cny,2026-10-30,7.12,cny_per_usd,{CNH_BASIS},reported,2026-10-01,\n")
    with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
        parse(f"fx.usd_cny,2026-10-30,7.12,cny_per_usd,{CNY_BASIS},reported,2026-10-01,0.5\n")
    with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
        parse(f"fx.eur_cny,2026-10-30,7.12,cny_per_usd,{CNY_BASIS},reported,2026-10-01,\n")

    suppressed = parse(f"fx.usd_cny,2026-10-30,,cny_per_usd,{CNY_BASIS},suppressed,2026-10-01,\n"
                       f"fx.usd_cnh,2026-10-29,,cny_per_usd,{CNH_BASIS},withdrawn,2026-10-01,\n")
    status_by_series = {r.series_id: r.status for r in suppressed}
    assert status_by_series == {"fx.usd_cny": contracts.ObservationStatus.SUPPRESSED,
                                "fx.usd_cnh": contracts.ObservationStatus.WITHDRAWN}
    assert all(r.value is None for r in suppressed)

    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse(f"fx.usd_cny,2026-10-30,7.12,cny_per_usd,{CNY_BASIS},suppressed,2026-10-01,\n")
    with _expect(ab.CODE_ADAPTER_DUPLICATE_RECORD):
        parse(f"fx.usd_cny,2026-10-30,7.12,cny_per_usd,{CNY_BASIS},reported,2026-10-01,\n"
              f"fx.usd_cny,2026-10-31,7.13,cny_per_usd,{CNY_BASIS},reported,2026-10-01,\n")
    with _expect(ab.CODE_ADAPTER_DATE_OUT_OF_MONTH):
        fa.parse_fx_bilateral_archive(
            _artifact(ab, header + f"fx.usd_cny,2026-09-30,7.12,cny_per_usd,{CNY_BASIS},reported,2026-09-01,\n",
                      media_type="text/csv"), release_id="rel-fx", report_month=OCT)
    with _expect(ab.CODE_ADAPTER_DATE_OUT_OF_MONTH):
        parse(f"fx.usd_cny,2026-10-30,7.12,cny_per_usd,{CNY_BASIS},reported,2026-10-01,\n"
              f"fx.usd_cnh,2026-10-29,7.13,cny_per_usd,{CNH_BASIS},reported,2026-09-01,\n")
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        parse(f"fx.usd_cny,2026-10-30,nan,cny_per_usd,{CNY_BASIS},reported,2026-10-01,\n")


# --------------------------------------------------------------------------- #
# 6. 交易日历归档解析
# --------------------------------------------------------------------------- #
def test_d6a_trading_calendar_archive_csv_json_and_verifiable_guard():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    header = "calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
    body = (
        f"{CNY_CAL},fx.usd_cny,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
        f"{CNH_CAL},fx.usd_cnh,2026-10-29,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
        f"{CNH_CAL},fx.usd_cnh,2026-10-30,false,{CAL_BASIS},2026-01-01,2026-12-31\n"
        f"{CFETS_CAL},cfets.rmb_index,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
    )
    art = _artifact(ab, header + body, media_type="text/csv")
    rows = fa.parse_trading_calendar_archive(art, require_verifiable=True)
    assert len(rows) == 4
    assert [r.calendar_date for r in rows if r.series_id == "fx.usd_cnh"] == [date(2026, 10, 29), date(2026, 10, 30)]
    assert all(r.basis == CAL_BASIS for r in rows)

    json_records = [
        {"calendar_version": CNY_CAL, "series_id": "fx.usd_cny", "calendar_date": "2026-10-30",
         "expected_value": True, "basis": CAL_BASIS, "coverage_start": "2026-01-01",
         "coverage_end": "2026-12-31"},
    ]
    art_json = _artifact(ab, json.dumps(json_records), media_type="application/json")
    rows_json = fa.parse_trading_calendar_archive(art_json, require_verifiable=True)
    assert len(rows_json) == 1 and rows_json[0].expected_value is True

    for placeholder in ("official calendar", "synthetic", "fixture", "fixture calendar"):
        art_bad = _artifact(ab, header +
                            f"{CNY_CAL},fx.usd_cny,2026-10-30,true,{placeholder},2026-01-01,2026-12-31\n",
                            media_type="text/csv")
        with _expect(ab.CODE_ADAPTER_BASIS_MISMATCH):
            fa.parse_trading_calendar_archive(art_bad, require_verifiable=True)
        ok_lenient = fa.parse_trading_calendar_archive(art_bad)  # require_verifiable=False 放行
        assert len(ok_lenient) == 1
    with _expect(ab.CODE_ADAPTER_DUPLICATE_RECORD):
        fa.parse_trading_calendar_archive(
            _artifact(ab, header + body + f"{CFETS_CAL},cfets.rmb_index,2026-10-30,true,{CAL_BASIS},"
                      "2026-01-01,2026-12-31\n", media_type="text/csv"),
            require_verifiable=True)
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_trading_calendar_archive(
            _artifact(ab, header + f"{CNY_CAL},fx.usd_cny,2027-01-05,true,{CAL_BASIS},"
                      "2026-01-01,2026-12-31\n", media_type="text/csv"))
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_trading_calendar_archive(
            _artifact(ab, header + f"{CNY_CAL},fx.usd_cny,2026-10-30,1,{CAL_BASIS},"
                      "2026-01-01,2026-12-31\n", media_type="text/csv"))
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.parse_trading_calendar_archive(
            _artifact(ab, json.dumps([{**json_records[0], "expected_value": 1}]), media_type="application/json"))
    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        fa.parse_trading_calendar_archive(
            _artifact(ab, "calendar_version,series_id\ncal,fx.usd_cny\n", media_type="text/csv"))


# --------------------------------------------------------------------------- #
# 7. 归档世界（供发布与端到端闭环使用）
# --------------------------------------------------------------------------- #
def _archive_world(root: Path) -> dict:
    """在 root 下生成 2026-09 基期与 2026-10 当期离线归档并解析（纯离线）。"""
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    contracts = _mod("contracts")
    arch = root / "archives"
    arch.mkdir(parents=True, exist_ok=True)

    cfets_sep_text = "截至2026年9月30日，CFETS人民币汇率指数为96.20，较上月末上涨0.50%。\n"
    cfets_oct_html = (
        "<html><body>"
        "<p>As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% "
        "from the end of the previous month.</p>"
        "<p>The BIS currency basket level was 98.40, up 0.90%.</p>"
        "</body></html>"
    )
    fx_sep_csv = ("series_id,observed_date,value,quote_direction,time_basis\n"
                  f"fx.usd_cny,2026-09-30,7.0500,cny_per_usd,{CNY_BASIS}\n"
                  f"fx.usd_cnh,2026-09-29,7.0600,cny_per_usd,{CNH_BASIS}\n")
    fx_oct_csv = ("series_id,observed_date,value,quote_direction,time_basis\n"
                  f"fx.usd_cny,2026-10-30,7.1200,cny_per_usd,{CNY_BASIS}\n"
                  f"fx.usd_cnh,2026-10-29,7.1350,cny_per_usd,{CNH_BASIS}\n")
    cal_csv = ("calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"
               f"{CNY_CAL},fx.usd_cny,2026-09-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CNY_CAL},fx.usd_cny,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CNH_CAL},fx.usd_cnh,2026-09-29,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CNH_CAL},fx.usd_cnh,2026-10-29,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CNH_CAL},fx.usd_cnh,2026-10-30,false,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CFETS_CAL},cfets.rmb_index,2026-09-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n"
               f"{CFETS_CAL},cfets.rmb_index,2026-10-30,true,{CAL_BASIS},2026-01-01,2026-12-31\n")

    files = {
        "cfets_sep.txt": (cfets_sep_text, "text/plain", "archive://rmb-fx/2026-09/cfets/cfets_2026-09.txt"),
        "cfets_oct.html": (cfets_oct_html, "text/html", "archive://rmb-fx/2026-10/cfets/cfets_2026-10.html"),
        "fx_sep.csv": (fx_sep_csv, "text/csv", "archive://rmb-fx/2026-09/fx/fx_2026-09.csv"),
        "fx_oct.csv": (fx_oct_csv, "text/csv", "archive://rmb-fx/2026-10/fx/fx_2026-10.csv"),
        "cal.csv": (cal_csv, "text/csv", "archive://rmb-fx/2026/calendar/calendar_2026.csv"),
    }
    artifacts = {}
    for name, (text, media, uri) in files.items():
        path = _write(arch / name, text)
        artifacts[name] = ab.read_raw_artifact(path, raw_uri=uri, media_type=media)

    releases = [
        ab.build_release_from_artifact(
            artifacts["cfets_sep.txt"], availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            **_release_kwargs(release_id="d6a-cfets-2026-09", source_url=CFETS_URL,
                              source_vintage="CFETS 月度指数公告 2026-09 归档样式",
                              published_at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8),
                              fetched_at=datetime(2026, 9, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(
            artifacts["cfets_oct.html"], availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            **_release_kwargs(release_id="d6a-cfets-2026-10", source_url=CFETS_URL,
                              source_vintage="CFETS 月度指数公告 2026-10 归档样式",
                              published_at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                              fetched_at=datetime(2026, 10, 30, 19, 0, tzinfo=TZ8))),
        ab.build_release_from_artifact(
            artifacts["fx_sep.csv"], availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            **_release_kwargs(release_id="d6a-fx-2026-09", source_url=FX_URL,
                              source_vintage="CFETS 双边汇率月末收盘 2026-09 归档样式",
                              published_at=datetime(2026, 9, 30, 18, 30, tzinfo=TZ8),
                              fetched_at=datetime(2026, 9, 30, 19, 30, tzinfo=TZ8))),
        ab.build_release_from_artifact(
            artifacts["fx_oct.csv"], availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
            **_release_kwargs(release_id="d6a-fx-2026-10", source_url=FX_URL,
                              source_vintage="CFETS 双边汇率月末收盘 2026-10 归档样式",
                              published_at=datetime(2026, 10, 30, 18, 30, tzinfo=TZ8),
                              fetched_at=datetime(2026, 10, 30, 19, 30, tzinfo=TZ8))),
    ]

    cfets_sep = fa.parse_cfets_index_announcement(
        artifacts["cfets_sep.txt"], release_id="d6a-cfets-2026-09", report_month=SEP)
    cfets_oct = fa.parse_cfets_index_announcement(
        artifacts["cfets_oct.html"], release_id="d6a-cfets-2026-10", report_month=OCT)
    fx_sep = fa.parse_fx_bilateral_archive(
        artifacts["fx_sep.csv"], release_id="d6a-fx-2026-09", report_month=SEP)
    fx_oct = fa.parse_fx_bilateral_archive(
        artifacts["fx_oct.csv"], release_id="d6a-fx-2026-10", report_month=OCT)
    calendars = fa.parse_trading_calendar_archive(artifacts["cal.csv"], require_verifiable=True)
    fx_rows = [cfets_sep, cfets_oct, *fx_sep, *fx_oct]
    return {
        "artifacts": artifacts,
        "releases": releases,
        "calendars": calendars,
        "fx_rows": fx_rows,
        "fx_sep": fx_sep,
        "fx_oct": fx_oct,
        "cfets_sep": cfets_sep,
        "cfets_oct": cfets_oct,
    }


def _run_closed_loop(root: Path) -> dict:
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    world = _archive_world(root)

    # 去重判定：按各归档真实解析产物计算签名；异 release_id 重解析应幂等去重
    parsed_by_file = {
        "cfets_sep.txt": [world["cfets_sep"]],
        "cfets_oct.html": [world["cfets_oct"]],
        "fx_sep.csv": list(world["fx_sep"]),
        "fx_oct.csv": list(world["fx_oct"]),
        "cal.csv": list(world["calendars"]),
    }
    signatures = {}
    existing: dict[str, str] = {}
    for name, art in world["artifacts"].items():
        sig = ab.compute_content_signature(parsed_by_file[name])
        assert sig not in signatures.values(), f"不同归档不应共享载荷签名: {name}"
        assert ab.dedup_decision(existing, art.raw_sha256, sig) == ab.DEDUP_NEW
        existing[art.raw_sha256] = sig
        signatures[name] = sig
    reparsed_oct = fa.parse_cfets_index_announcement(
        world["artifacts"]["cfets_oct.html"],
        release_id="d6a-cfets-2026-10-refetch",
        report_month=OCT,
    )
    sig_again = ab.compute_content_signature([reparsed_oct])
    assert sig_again == signatures["cfets_oct.html"]
    assert ab.dedup_decision(existing, world["artifacts"]["cfets_oct.html"].raw_sha256,
                             sig_again) == ab.DEDUP_DUPLICATE

    published = fa.publish_fx_archive_batches(
        root / "batches",
        batch_prefix="d6a-e2e",
        releases=world["releases"],
        calendar_entries=world["calendars"],
        fx_rows=world["fx_rows"],
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8),
    )
    assert len(published.batch_dirs) == 3
    for batch_dir in published.batch_dirs:
        assert (batch_dir / "manifest.json").is_file() and (batch_dir / "rows.parquet").is_file()

    fx_monthly = _mod("fx_monthly")
    store = fx_monthly.FxStore()
    store.load(list(published.batch_dirs[1:]))  # FxStore 只接受 ref.trading_calendar 与 fx.price_month_end

    rs = _mod("report_snapshot")
    built = rs.build_report_snapshot(
        report_month=OCT, base_month=SEP, report_kind="flash", report_version=1,
        rules_version="v1.1", fx_store=store,
        as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8),
    )
    written = rs.write_report_snapshot(built, root / "report_root")
    refs = rs.verify_snapshot_inputs(written.snapshot, list(published.batch_dirs))

    renderer = _mod("renderer")
    rendered = renderer.render_report(written.snapshot_dir)
    written_r = renderer.write_rendered_report(rendered, root / "render_root")
    verified = renderer.verify_rendered_report(written_r.render_dir, snapshot_dir=written.snapshot_dir)
    return {
        "world": world, "published": published, "store": store, "built": built,
        "written": written, "refs": refs, "rendered": rendered,
        "written_r": written_r, "verified": verified,
    }


def test_d6a_publish_fx_archive_batches_order_and_determinism(tmp_path):
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    publish_mod = _mod("publish")
    world = _archive_world(tmp_path / "w")

    out_a = tmp_path / "out_a"
    out_b = tmp_path / "out_b"
    kwargs = dict(
        batch_prefix="d6a-order", releases=world["releases"],
        calendar_entries=world["calendars"], fx_rows=world["fx_rows"],
        published_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ8),
    )
    a = fa.publish_fx_archive_batches(out_a, **kwargs)
    b = fa.publish_fx_archive_batches(out_b, **kwargs)
    assert [d.name for d in a.batch_dirs] == ["d6a-order-release", "d6a-order-calendar", "d6a-order-fx"]
    assert a.batch_dirs[0] == out_a / "core.release" / "d6a-order-release"
    assert a.batch_dirs[1] == out_a / "ref.trading_calendar" / "d6a-order-calendar"
    assert a.batch_dirs[2] == out_a / "fx.price_month_end" / "d6a-order-fx"
    assert a.release_manifest.row_count == 4
    assert a.calendar_manifest.row_count == 7
    assert a.fx_manifest.row_count == 6
    assert len(a.fx_manifest.release_batches) == 1
    ref = a.fx_manifest.release_batches[0]
    assert ref["dataset"] == "core.release" and ref["batch_id"] == "d6a-order-release"

    # 同输入两次发布：清单数据哈希与清单元数据一致（published_at 固定）
    for da, db in zip(a.batch_dirs, b.batch_dirs):
        ma = json.loads((da / "manifest.json").read_text(encoding="utf-8"))
        mb = json.loads((db / "manifest.json").read_text(encoding="utf-8"))
        assert ma["data_sha256"] == mb["data_sha256"]
        assert ma["business_keys"] == mb["business_keys"]
        assert ma["published_at"] == mb["published_at"]

    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.publish_fx_archive_batches(tmp_path / "bad1", **{**kwargs, "batch_prefix": "../evil"})
    with _expect(ab.CODE_ADAPTER_VALUE_INVALID):
        fa.publish_fx_archive_batches(tmp_path / "bad2", **{**kwargs, "releases": []})
    with _expect(ab.CODE_ADAPTER_RELEASE_INVALID):
        fa.publish_fx_archive_batches(tmp_path / "bad3",
                                      **{**kwargs, "published_at": datetime(2026, 11, 1, 8, 0)})
    with pytest.raises(publish_mod.PublishError) as excinfo:
        fa.publish_fx_archive_batches(out_a, **kwargs)
    assert excinfo.value.code == "BATCH_EXISTS"


def test_d6a_e2e_verifiable_source_flash_v1_closed_loop(tmp_path):
    result = _run_closed_loop(tmp_path)
    built = result["built"]
    assert built.snapshot_status == "ready"
    assert built.ready_for_render is True
    assert built.blockers == ()
    prov = built.payload["sections"]["fx"]["provenance"]
    assert len(prov["verifiable_source"]) == 6
    assert prov["synthetic_fixture"] == []
    assert len(result["refs"]) == 2  # 快照 inputs 仅登记 ref.trading_calendar 与 fx.price_month_end 两个批次

    markdown = result["rendered"].markdown
    assert "103.77" in markdown
    assert "+0.55%" in markdown
    assert "-0.98%" in markdown
    assert CNY_BASIS in markdown and CNH_BASIS in markdown
    assert "pp" in markdown
    assert "⚠ 本期含合成夹具来源数据" not in markdown
    assert "—（本期无合成夹具条目）" in markdown
    assert "（本期无可核验来源条目）" not in markdown
    assert "verifiable_source" in markdown
    assert result["written"].ready_for_render is True
    assert result["verified"].render_dir == result["written_r"].render_dir


def test_d6a_e2e_verifiable_source_flash_v1_byte_for_byte_determinism(tmp_path):
    first = _run_closed_loop(tmp_path / "run_a")
    second = _run_closed_loop(tmp_path / "run_b")

    def snapshot_bytes(path: Path) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted(path.iterdir()) if p.is_file()}

    snap_a = snapshot_bytes(first["written"].snapshot_dir)
    snap_b = snapshot_bytes(second["written"].snapshot_dir)
    assert snap_a.keys() == snap_b.keys() and snap_a
    assert snap_a == snap_b

    render_a = snapshot_bytes(first["written_r"].render_dir)
    render_b = snapshot_bytes(second["written_r"].render_dir)
    assert render_a.keys() == render_b.keys() and render_a
    assert render_a == render_b
    assert first["rendered"].markdown_bytes == second["rendered"].markdown_bytes
    assert first["rendered"].render_sha256 == second["rendered"].render_sha256
    assert first["written"].manifest_sha256 == second["written"].manifest_sha256


# --------------------------------------------------------------------------- #
# 8. D6a 复审建议 2 回归（Task D6b）
# --------------------------------------------------------------------------- #
def test_d6b_s2_csv_blank_line_preserves_physical_row_locator():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    for blank_line in ("\n", ",,,,\n"):
        csv_text = ("series_id,observed_date,value,quote_direction,time_basis\n"
                    f"fx.usd_cny,2026-10-30,7.1200,cny_per_usd,{CNY_BASIS}\n"
                    + blank_line +
                    f"fx.usd_cnh,2026-10-29,7.1350,cny_per_usd,{CNH_BASIS}\n")
        rows = fa.parse_fx_bilateral_archive(
            _artifact(ab, csv_text, media_type="text/csv"), release_id="rel-fx", report_month=OCT)
        locs = {r.series_id: r.source_locator for r in rows}
        assert locs == {"fx.usd_cny": "csv:row=2", "fx.usd_cnh": "csv:row=4"}, blank_line


def test_d6b_s2_json_subsequent_record_missing_required_key_parse_failed():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")
    good_fx = {"series_id": "fx.usd_cny", "observed_date": "2026-10-30", "value": 7.12,
               "quote_direction": "cny_per_usd", "time_basis": CNY_BASIS}
    bad_fx = {"series_id": "fx.usd_cnh", "observed_date": "2026-10-29", "value": 7.135,
              "quote_direction": "cny_per_usd"}
    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        fa.parse_fx_bilateral_archive(
            _artifact(ab, json.dumps([good_fx, bad_fx]), media_type="application/json"),
            release_id="rel-fx", report_month=OCT)
    good_cal = {"calendar_version": CNY_CAL, "series_id": "fx.usd_cny",
                "calendar_date": "2026-10-30", "expected_value": True, "basis": CAL_BASIS,
                "coverage_start": "2026-01-01", "coverage_end": "2026-12-31"}
    bad_cal = {k: v for k, v in good_cal.items() if k != "basis"}
    with _expect(ab.CODE_ADAPTER_PARSE_FAILED):
        fa.parse_trading_calendar_archive(
            _artifact(ab, json.dumps([good_cal, bad_cal]), media_type="application/json"))


def test_d6b_s2_cfets_multi_clause_same_level_mom_reconciliation():
    ab = _mod("adapter_base")
    fa = _mod("fx_adapter")

    def parse(text):
        return fa.parse_cfets_index_announcement(
            _artifact(ab, text, media_type="text/plain"), release_id="rel", report_month=OCT)

    conflict = ("As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% from the previous "
                "month. The CFETS RMB Index was 103.77, down 0.55%.")
    with _expect(ab.CODE_ADAPTER_AMBIGUOUS_RECORD):
        parse(conflict)
    first_quiet = ("As of October 30, 2026, the CFETS RMB Index stood at 103.77. "
                   "The CFETS RMB Index was 103.77, up 0.55% from the previous month.")
    assert parse(first_quiet).official_mom_pct == pytest.approx(0.55)
    both_same = ("As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% from the previous "
                 "month. The CFETS RMB Index was 103.77, up 0.55%.")
    assert parse(both_same).official_mom_pct == pytest.approx(0.55)


def test_d8b1_fx_cfets_official_history_json_selects_latest_in_month():
    fx = _mod("fx_adapter")
    ab = _mod("adapter_base")
    payload = json.dumps({"records": [
        {"showDate": "2026-11-06", "cfetsIndexRate": 103.65},
        {"showDate": "2026-11-30", "cfetsIndexRate": 105.30},
        {"showDate": "2026-10-30", "cfetsIndexRate": 104.10},
    ]})
    art = _artifact(ab, payload, media_type="application/json")
    row = fx.parse_cfets_index_announcement(art, release_id="cfets-d8b1", report_month=date(2026, 11, 1))
    assert row.series_id == "cfets.rmb_index"
    assert row.value == 105.30 and row.observed_date == date(2026, 11, 30)
    assert row.report_month == date(2026, 11, 1)
    assert row.status.value == "reported" and row.source_locator.startswith("json:records[")


def test_d8b1_fx_cfets_history_json_duplicate_and_month_guards():
    fx = _mod("fx_adapter"); ab = _mod("adapter_base")
    def parse(payload, month=None):
        return fx.parse_cfets_index_announcement(_artifact(ab, json.dumps({"records": payload}), media_type="application/json"),
                                                 release_id="cfets-d8b1", report_month=month)
    with pytest.raises(Exception) as ei:
        parse([{"showDate":"2026-11-30","cfetsIndexRate":105.3},{"showDate":"2026-11-30","cfetsIndexRate":105.4}], date(2026,11,1))
    assert getattr(ei.value,"code","") == "ADAPTER_AMBIGUOUS_RECORD"
    with pytest.raises(Exception) as ei:
        parse([{"showDate":"2026-11-30","cfetsIndexRate":105.3},{"showDate":"2026-10-30","cfetsIndexRate":104.1}])
    assert getattr(ei.value,"code","") == "ADAPTER_AMBIGUOUS_RECORD"
    with pytest.raises(Exception) as ei:
        parse([{"showDate":"2026-10-30","cfetsIndexRate":104.1}], date(2026,11,1))
    assert getattr(ei.value,"code","") == "ADAPTER_PARSE_FAILED"
