#!/usr/bin/env python3
"""D9 离线月报出刊编排器：校验仓外归档 -> 发布批次 -> 冻结快照 -> 渲染验真。"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from src.domains.rmb_fx import fx_adapter as fa
from src.domains.rmb_fx import macro_adapter as ma
from src.domains.rmb_fx import renderer as rr
from src.domains.rmb_fx import report_snapshot as rs
from src.domains.rmb_fx import policy_events as pe
from src.domains.rmb_fx import safe_adapter as sa
from src.domains.rmb_fx.adapter_base import AdapterError, RawArtifact, build_release_from_artifact
from src.domains.rmb_fx.contracts import AvailabilityBasis, MacroSeries, Release, TradingCalendarEntry
from src.domains.rmb_fx.fx_monthly import RULES
from src.domains.rmb_fx.gates import GateError
from scripts.rmb_fx_render_html import render_html_from_snapshot
from src.domains.rmb_fx.yield_spread import YieldSpreadStore, CN10Y_CALENDAR_VERSION, US10Y_CALENDAR_VERSION
REPO = Path(__file__).resolve().parents[1]
CODE_CAL_MISSING = "BUILD_FX_CALENDAR_MISSING"
CODE_SAFE_MISSING = "BUILD_SAFE_MISSING"
_BASIS_TRIAL = "derived-trial-placeholder-fixture (non-official)"
_SENSITIVE_PATTERNS = (
    ("private_ip", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
    ("private_path", re.compile("(?:^|(?<=[\\s`'\"(\\[,=]))/" + "(?:ho" + "me|Users|ro" + "ot|sr" + "v)/")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
    ("token", re.compile("ghp" + "_[A-Za-z0-9]{20,}|github_pat" + "_[A-Za-z0-9_]{20,}|sk" + "-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}")),
    ("legacy_path", re.compile("finance-" + "data/domains/rmb_fx/")),
)

def scan_sensitive_text(text: str) -> list[str]:
    if not isinstance(text, str): return []
    hits: list[str] = []
    for kind, rx in _SENSITIVE_PATTERNS:
        if any(not (kind == "email" and m.group(0).endswith("@local")) for m in rx.finditer(text)):
            hits.append(kind)
    if re.search(r"(?i)authorization\s*:\s*bearer\b", text): hits.append("bearer")
    if "PRIVATE KEY" in text: hits.append("private_key")
    return sorted(set(hits))
class BuildError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

def _sha(data: bytes) -> str: return hashlib.sha256(data).hexdigest()
def _parse_dt(raw: str, label: str) -> datetime:
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError as exc:
        raise BuildError(f"{label}_INVALID") from exc
    if not isinstance(raw, str) or not raw.strip() or value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise BuildError(f"{label}_INVALID")
    return value
def _month_date(raw: str) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}", raw):
        raise BuildError("REPORT_MONTH_INVALID")
    try: return date(int(raw[:4]), int(raw[5:]), 1)
    except ValueError as exc: raise BuildError("REPORT_MONTH_INVALID") from exc
def _check_out_dir(out: Path, archive: Path) -> None:
    out, archive = out.resolve(), archive.resolve()
    for root in (REPO.resolve(), archive, Path("/data/canonical"), Path("/data/raw")):
        if out == root or out.is_relative_to(root) or root.is_relative_to(out): raise BuildError("BUILD_OUT_DIR_FORBIDDEN")

def _load_archive(archive: Path) -> tuple[list[RawArtifact], list[Release], dict[str, dict]]:
    if not archive.is_dir():
        raise BuildError("ARCHIVE_DIR_MISSING")
    mp = archive / "manifest.json"
    if mp.is_symlink() and not mp.resolve().is_relative_to(archive.resolve()):
        raise BuildError("ARCHIVE_PATH_UNSAFE")
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError("ARCHIVE_MANIFEST_INVALID") from exc
    if manifest.get("schema_version") != "d8-manifest-v1" or not isinstance(manifest.get("artifacts"), list):
        raise BuildError("ARCHIVE_MANIFEST_INVALID")
    art_by_id: dict[str, dict] = {}
    artifacts: list[RawArtifact] = []
    releases: list[Release] = []
    for raw in manifest["artifacts"]:
        if not isinstance(raw, dict) or not isinstance(raw.get("artifact_id"), str):
            raise BuildError("ARCHIVE_ARTIFACT_INVALID")
        aid = raw["artifact_id"]; rel = raw.get("file_name")
        if aid in art_by_id or not isinstance(rel, str) or not rel:
            raise BuildError("ARCHIVE_ARTIFACT_INVALID")
        pp = PurePosixPath(rel)
        if pp.is_absolute() or ".." in pp.parts or "\\" in rel:
            raise BuildError("ARCHIVE_PATH_UNSAFE")
        target = archive / pp
        try:
            resolved = target.resolve()
        except OSError as exc: raise BuildError("ARCHIVE_ARTIFACT_MISSING") from exc
        if not resolved.is_relative_to(archive.resolve()) or target.is_symlink() or not resolved.is_file():
            raise BuildError("ARCHIVE_PATH_UNSAFE")
        body = resolved.read_bytes()
        if len(body) != raw.get("byte_size") or _sha(body) != raw.get("raw_sha256"):
            raise BuildError("ARCHIVE_HASH_MISMATCH")
        media = raw.get("media_type")
        uri = f"file://official-fetch/{rel}"
        if not isinstance(media, str) or not media.strip():
            raise BuildError("ARCHIVE_ARTIFACT_INVALID")
        artifacts.append(RawArtifact(raw_uri=uri, raw_sha256=_sha(body), byte_size=len(body),
                                     content_bytes=body, media_type=media))
        basis_raw = raw.get("availability_basis", "first_seen")
        try:
            basis = AvailabilityBasis(basis_raw)
        except ValueError as exc: raise BuildError("ARCHIVE_RELEASE_INVALID") from exc
        fetched = _parse_dt(raw.get("fetched_at") or raw.get("first_seen_at"), "FETCHED_AT")
        first = _parse_dt(raw["first_seen_at"], "FIRST_SEEN_AT") if raw.get("first_seen_at") else None
        pub_at = _parse_dt(raw["published_at"], "PUBLISHED_AT") if raw.get("published_at") else None
        pub_date = None
        if raw.get("published_date"):
            try:
                pub_date = date.fromisoformat(str(raw["published_date"]))
            except ValueError as exc: raise BuildError("ARCHIVE_RELEASE_INVALID") from exc
        try:
            rel_obj = build_release_from_artifact(
                artifacts[-1], release_id=f"rel-{aid}", source_url=str(raw.get("source_url") or "https://public.invalid/official/"),
                source_vintage=str(raw.get("source_vintage") or "official archive"), source_timezone=str(raw.get("source_timezone") or "UTC"),
                availability_basis=basis, fetched_at=fetched, published_at=pub_at, published_date=pub_date, first_seen_at=first)
        except (AdapterError, GateError) as exc: raise BuildError("ARCHIVE_RELEASE_INVALID") from exc
        raw["_artifact"] = artifacts[-1]; raw["_release"] = rel_obj
        art_by_id[aid] = raw; releases.append(rel_obj)
    if not artifacts:
        raise BuildError("ARCHIVE_EMPTY")
    return artifacts, releases, art_by_id

def _calendar_from_file(path: Path) -> tuple[TradingCalendarEntry, ...]:
    if not path.is_file() or path.is_symlink():
        raise BuildError("FX_CALENDAR_INVALID")
    body = path.read_bytes(); media = "application/json" if path.suffix.lower() == ".json" else "text/csv"
    art = RawArtifact(raw_uri=f"file://local-calendar/{path.name}", raw_sha256=_sha(body),
                      byte_size=len(body), content_bytes=body, media_type=media)
    try:
        return fa.parse_trading_calendar_archive(art, require_verifiable=True, allowed_series=tuple(RULES.keys()))
    except AdapterError as exc: raise BuildError(exc.code) from exc

def _yield_calendar_from_file(path: Path) -> tuple[TradingCalendarEntry, ...]:
    if not path.is_file() or path.is_symlink():
        raise BuildError("YIELD_CALENDAR_INVALID")
    body = path.read_bytes(); media = "application/json" if path.suffix.lower() == ".json" else "text/csv"
    art = RawArtifact(raw_uri=f"file://local-calendar/{path.name}", raw_sha256=_sha(body),
                      byte_size=len(body), content_bytes=body, media_type=media)
    try: return ma.parse_yield_calendar_archive(art, require_verifiable=True)
    except AdapterError as exc: raise BuildError(exc.code) from exc

def _derive_calendar(rows: tuple, report_month: date, base_month: date) -> tuple[TradingCalendarEntry, ...]:
    start = base_month.replace(day=1)
    end = (report_month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    entries = []
    for sid in sorted({r.series_id for r in rows}):
        days = sorted({r.observed_date for r in rows if r.series_id == sid and r.observed_date})
        cal_ver = RULES[sid].calendar_version
        entries.extend(TradingCalendarEntry(calendar_version=cal_ver, series_id=sid, calendar_date=d,
                       expected_value=True, basis=_BASIS_TRIAL, coverage_start=start, coverage_end=end) for d in days)
    if not entries:
        raise BuildError("FX_CALENDAR_INVALID")
    return tuple(entries)

def _safe_specs(has_crossborder: bool):
    specs = [rs.SafeMetricSpec("fx_conversion_customer_cny", "safe.fx_conversion_monthly", "total", "customer", "CNY"),
             rs.SafeMetricSpec("fx_conversion_all_cny", "safe.fx_conversion_monthly", "total", "all", "CNY")]
    if has_crossborder:
        specs.append(rs.SafeMetricSpec("crossborder_customer_cny", "safe.crossborder_monthly", "total", "customer", "CNY"))
    return tuple(specs)

def _write_summary(out: Path, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    if scan_sensitive_text(text):
        text = json.dumps({"schema_version": data.get("schema_version"), "status": "ERROR",
                           "exit_code": 2, "code": "BUILD_SUMMARY_UNSAFE"}, ensure_ascii=False, sort_keys=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "build_summary.json").write_text(text + "\n", encoding="utf-8")

def _build(args) -> int:
    archive = Path(args.archive_dir); out = Path(args.out_dir)
    _check_out_dir(out, archive)
    report_month = _month_date(args.report_month)
    base_month = (report_month - timedelta(days=1)).replace(day=1)
    try:
        artifacts, releases, by_id = _load_archive(archive)
    except BuildError as exc:
        out.mkdir(parents=True, exist_ok=True)
        _write_summary(out, {"schema_version": "d9-build-v1", "status": "ERROR", "exit_code": 2,
                             "blockers": [{"code": exc.code}]})
        return 2
    as_of = _parse_dt(args.as_of, "AS_OF") if args.as_of else max(r.available_at for r in releases)
    generated_at = max(datetime.now(timezone.utc), as_of)
    out.mkdir(parents=True, exist_ok=True)
    summary = {"schema_version": "d9-build-v1", "report_month": report_month.isoformat(), "base_month": base_month.isoformat(),
               "report_kind": args.report_kind, "report_version": args.report_version, "rules_version": args.rules_version,
               "as_of": as_of.isoformat(), "snapshot_status": "blocked", "exit_code": 2, "verified_inputs_ok": False,
               "verified_render_ok": False, "fx_calendar_mode": "provided" if (args.fx_calendar or any(a.get("family") == "fx_calendar" for a in by_id.values())) else "derived_trial",
               "yield_mode": "omitted", "yield_calendar_mode": None, "policy_events_sha256": None, "policy_events_count": 0,
               "advisories": [], "blockers": []}
    batch_dirs: list[Path] = []
    fx_store = safe_store = macro_store = yield_store = None
    policy_manifest = None
    try:
        if args.policy_events:
            if args.report_kind == "flash":
                raise BuildError("POLICY_EVENTS_NOT_ALLOWED_FOR_FLASH")
            try: policy_manifest = pe.load_policy_events_manifest(Path(args.policy_events))
            except pe.PolicyEventsError as exc: raise BuildError(exc.code) from exc
            if policy_manifest.report_month != report_month:
                raise BuildError("POLICY_EVENTS_MONTH_MISMATCH")
            summary["policy_events_sha256"] = policy_manifest.manifest_sha256
            summary["policy_events_count"] = len(policy_manifest.events)
        # 1) FX
        cfets_meta = next((a for a in by_id.values() if a.get("family") == "fx_cfets"), None)
        if cfets_meta is None:
            raise BuildError("FX_CFETS_MISSING")
        cfets_art = cfets_meta["_artifact"]; cfets_rel = cfets_meta["_release"]
        try:
            base_row = fa.parse_cfets_index_announcement(cfets_art, release_id=cfets_rel.release_id, report_month=base_month)
            curr_row = fa.parse_cfets_index_announcement(cfets_art, release_id=cfets_rel.release_id, report_month=report_month)
        except AdapterError as exc: raise BuildError(exc.code) from exc
        fx_rows = [base_row, curr_row]; fx_releases = [cfets_rel]
        for meta in [a for a in by_id.values() if a.get("family") == "fx_bilateral"]:
            try: brows = fa.parse_fx_bilateral_archive(meta["_artifact"], release_id=meta["_release"].release_id, report_month=None)
            except AdapterError as exc: raise BuildError(exc.code) from exc
            fx_rows.extend(brows); fx_releases.append(meta["_release"])
        fx_cal_meta = next((a for a in by_id.values() if a.get("family") == "fx_calendar"), None)
        if args.fx_calendar:
            calendar_entries = _calendar_from_file(Path(args.fx_calendar))
        elif fx_cal_meta is not None:
            try: calendar_entries = fa.parse_trading_calendar_archive(fx_cal_meta["_artifact"], require_verifiable=True, allowed_series=tuple(RULES.keys()))
            except AdapterError as exc: raise BuildError(exc.code) from exc
        elif args.allow_derived_calendar_for_trial:
            calendar_entries = _derive_calendar(tuple(fx_rows), report_month, base_month)
        else:
            raise BuildError(CODE_CAL_MISSING)
        fx_pub = fa.publish_fx_archive_batches(
            out / "batches" / "fx", batch_prefix="d9-fx", releases=fx_releases,
            calendar_entries=calendar_entries, fx_rows=fx_rows, published_at=generated_at)
        batch_dirs.extend(fx_pub.batch_dirs)
        # 2) SAFE
        safe_conv = [a for a in by_id.values() if a.get("family") == "safe_conversion"]
        safe_cross = [a for a in by_id.values() if a.get("family") == "safe_crossborder"]
        safe_releases: list[Release] = []
        if safe_conv:
            conv_rows = []
            for meta in safe_conv:
                art, rel = meta["_artifact"], meta["_release"]; safe_releases.append(rel)
                try:
                    rows = (sa.parse_safe_conversion_xlsx(art, release_id=rel.release_id)
                            if meta.get("parser_format") == "safe_conversion_xlsx"
                            else sa.parse_safe_conversion_archive(art, release_id=rel.release_id))
                except AdapterError as exc: raise BuildError(exc.code) from exc
                conv_rows.extend(rows)
            cross_rows = []
            for meta in safe_cross:
                art, rel = meta["_artifact"], meta["_release"]; safe_releases.append(rel)
                try:
                    rows = (sa.parse_safe_crossborder_xlsx(art, release_id=rel.release_id)
                            if meta.get("parser_format") == "safe_crossborder_xlsx"
                            else sa.parse_safe_crossborder_xls(art, release_id=rel.release_id)
                            if meta.get("parser_format") == "safe_crossborder_xls"
                            else sa.parse_safe_crossborder_archive(art, release_id=rel.release_id))
                except AdapterError as exc: raise BuildError(exc.code) from exc
                cross_rows.extend(rows)
            if conv_rows:
                safe_pub = sa.publish_safe_archive_batches(
                    out / "batches" / "safe", batch_prefix="d9-safe", releases=safe_releases,
                    conversion_rows=conv_rows, crossborder_rows=cross_rows, published_at=generated_at)
                batch_dirs.extend(safe_pub.batch_dirs)
        elif args.report_kind == "official":
            summary["blockers"] = [{"code": CODE_SAFE_MISSING}]
            _write_summary(out, summary); return 2
        # 3) Macro
        macro_series_metas = [a for a in by_id.values() if a.get("family") == "macro_series"]
        macro_obs_metas = [a for a in by_id.values() if a.get("family") == "macro_observation"]
        macro_releases: list[Release] = []
        series_rows: list[MacroSeries] = []
        catalog: dict[str, MacroSeries] = {}
        if macro_series_metas:
            for meta in macro_series_metas:
                try:
                    rows = ma.parse_macro_series_archive(meta["_artifact"])
                except AdapterError as exc: raise BuildError(exc.code) from exc
                macro_releases.append(meta["_release"])
                for row in rows:
                    if row.series_id in catalog:
                        raise BuildError("MACRO_DUPLICATE_SERIES")
                    catalog[row.series_id] = row; series_rows.append(row)
            if not series_rows:
                raise BuildError("MACRO_SERIES_EMPTY")
        obs_rows = []
        if macro_obs_metas and series_rows:
            for meta in macro_obs_metas:
                art, rel = meta["_artifact"], meta["_release"]; macro_releases.append(rel)
                fmt = meta.get("parser_format")
                try:
                    if fmt == "fred_macro_csv":
                        rows = ma.parse_fred_macro_csv(art, release_id=rel.release_id,
                                                       series_id=str(meta.get("series_id")),
                                                       frequency=str(meta.get("frequency")))
                    elif fmt == "cfets_lpr_json":
                        rows = ma.parse_cfets_lpr_json(art, release_id=rel.release_id)
                    elif fmt == "nyfed_effr_json":
                        rows = ma.parse_nyfed_effr_json(art, release_id=rel.release_id, series_id=meta.get("series_id") or "us_fed_funds_upper")
                    else:
                        rows = ma.parse_macro_observation_archive(art, release_id=rel.release_id, series_catalog=catalog)
                except AdapterError as exc: raise BuildError(exc.code) from exc
                obs_rows.extend(rows)
        if series_rows and obs_rows:
            macro_pub = ma.publish_macro_archive_batches(
                out / "batches" / "macro", batch_prefix="d9-macro", releases=macro_releases,
                series_rows=series_rows, observations=obs_rows, published_at=generated_at)
            batch_dirs.extend(macro_pub.batch_dirs)
        # 4) Yield 10Y
        yield_metas = [a for a in by_id.values() if a.get("family") == "yield_daily"]
        y_rows = []; y_releases = []
        for meta in yield_metas:
            art, rel = meta["_artifact"], meta["_release"]; y_releases.append(rel)
            try:
                rows = (ma.parse_us_treasury_yield_curve_csv(art, release_id=rel.release_id)
                        if meta.get("parser_format") == "us_treasury_wide_csv"
                        else ma.parse_chinabond_yield_html(art, release_id=rel.release_id)
                        if meta.get("parser_format") == "chinabond_yield_html"
                        else ma.parse_yield_daily_archive(art, release_id=rel.release_id))
            except AdapterError as exc: raise BuildError(exc.code) from exc
            y_rows.extend(rows)
        y_ids = {r.series_id for r in y_rows}; y_cal = None
        if args.yield_calendar:
            y_cal = _yield_calendar_from_file(Path(args.yield_calendar))
        else:
            y_cal_meta = next((a for a in by_id.values() if a.get("family") == "yield_calendar"), None)
            if y_cal_meta is not None and {"yield.cn_10y", "yield.us_10y"} <= y_ids:
                try: y_cal = ma.parse_yield_calendar_archive(y_cal_meta["_artifact"], require_verifiable=True)
                except AdapterError as exc: raise BuildError(exc.code) from exc
        if y_cal is not None:
            summary["yield_calendar_mode"] = "provided"
        elif {"yield.cn_10y", "yield.us_10y"} <= y_ids and args.allow_derived_calendar_for_trial:
            start = base_month.replace(day=1)
            end = (report_month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            entries = []
            for sid, ver in (("yield.cn_10y", CN10Y_CALENDAR_VERSION), ("yield.us_10y", US10Y_CALENDAR_VERSION)):
                days = sorted({r.observation_date for r in y_rows if r.series_id == sid and r.observation_date and start <= r.observation_date <= end})
                entries.extend(TradingCalendarEntry(calendar_version=ver, series_id=sid, calendar_date=d,
                               expected_value=True, basis=_BASIS_TRIAL, coverage_start=start, coverage_end=end) for d in days)
            if entries:
                y_cal = tuple(entries); summary["yield_calendar_mode"] = "derived_trial"
        if {"yield.cn_10y", "yield.us_10y"} <= y_ids and y_cal:
            yield_pub = ma.publish_macro_archive_batches(
                out / "batches" / "yield", batch_prefix="d9-yield", releases=y_releases,
                calendar_entries=y_cal, observations=y_rows, published_at=generated_at)
            batch_dirs.extend(yield_pub.batch_dirs)
            yield_store = YieldSpreadStore()
            yield_store.load([m.path for m in (yield_pub.observation_manifest, yield_pub.calendar_manifest) if m is not None])
            summary["yield_mode"] = "enabled"
        # 5) Stores (read-only load)
        fx_store = rs.FxStore(); fx_store.load([fx_pub.calendar_manifest.path, fx_pub.fx_manifest.path])
        if safe_conv:
            safe_store = rs.SafeStore(); safe_store.load([m.path for m in (safe_pub.crossborder_manifest, safe_pub.conversion_manifest) if m is not None])
        if series_rows and obs_rows:
            macro_store = rs.ViewStore(); macro_store.load([macro_pub.observation_manifest.path])
        fx_present = {r.series_id for r in fx_rows}
        fx_series = tuple(s for s in ("fx.usd_cny", "fx.usd_cnh", "cfets.rmb_index") if s in fx_present)
        specs = _safe_specs(bool(safe_cross)) if safe_store else ()
        m_freq = [s.series_id for s in series_rows if s.frequency.value == "M"]
        e_freq = [s.series_id for s in series_rows if s.frequency.value == "E"]
        built = rs.build_report_snapshot(
            report_month=report_month, base_month=base_month, report_kind=args.report_kind,
            report_version=args.report_version, rules_version=args.rules_version,
            fx_store=fx_store, safe_store=safe_store, yield_store=yield_store, macro_store=macro_store,
            as_of=as_of, generated_at=generated_at, fx_series=fx_series, safe_specs=specs,
            macro_series=tuple(m_freq), macro_step_rate_series=tuple(e_freq), policy_events=policy_manifest)
        summary["snapshot_status"] = built.snapshot_status
        summary["advisories"] = sorted({a.get("code", "") for a in built.advisories if a.get("code")})
        if built.snapshot_status != "ready":
            summary["blockers"] = [{"code": b.get("code", ""), "section": b.get("section", ""),
                                    "key": b.get("key", "")} for b in built.blockers]
            _write_summary(out, summary); return 2
        frozen = rs.write_report_snapshot(built, out / "snapshots")
        refs = rs.verify_snapshot_inputs(frozen.snapshot, tuple(batch_dirs))
        summary["snapshot_manifest_sha256"] = frozen.manifest_sha256
        summary["snapshot_dir"] = str(frozen.snapshot_dir.relative_to(out.resolve()))
        if len(refs) != len(frozen.snapshot.inputs or ()):
            raise BuildError("BUILD_INPUTS_VERIFY_FAILED")
        summary["verified_inputs_ok"] = True
        rendered = rr.render_report(frozen.snapshot_dir)
        written = rr.write_rendered_report(rendered, out / "rendered")
        verified = rr.verify_rendered_report(written.render_dir, snapshot_dir=frozen.snapshot_dir)
        summary["rendered_dir"] = str(written.render_dir.relative_to(out.resolve()))
        summary["render_sha256"] = verified.render_sha256
        summary["markdown_sha256"] = verified.markdown_sha256
        summary["checklist_sha256"] = verified.checklist_sha256
        summary["verified_render_ok"] = True
        html_res = render_html_from_snapshot(frozen.snapshot_dir, out / "report.html")
        summary["html_path"] = "report.html"
        summary["html_sha256"] = html_res["html_sha256"]
        summary["status"] = "PASS"; summary["exit_code"] = 0
        _write_summary(out, summary)
        return 0
    except BuildError as exc:
        summary["status"] = "ERROR"; summary["exit_code"] = 2
        summary["blockers"] = [{"code": exc.code}]
        _write_summary(out, summary)
        return 2
    except Exception as exc:
        summary["status"] = "ERROR"; summary["exit_code"] = 2
        summary["blockers"] = [{"code": getattr(exc, "code", type(exc).__name__)}]
        _write_summary(out, summary)
        return 2
    finally:
        for store in (fx_store, safe_store, macro_store, yield_store):
            if store is not None:
                try: store.conn.close()
                except Exception: pass

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Offline monthly report builder")
    parser.add_argument("--archive-dir", required=True); parser.add_argument("--out-dir", required=True)
    parser.add_argument("--report-month", required=True); parser.add_argument("--report-kind", choices=("flash", "official"), default="official")
    parser.add_argument("--report-version", type=int, default=1); parser.add_argument("--rules-version", default="v1.1")
    parser.add_argument("--as-of", default=None); parser.add_argument("--fx-calendar", default=None)
    parser.add_argument("--yield-calendar", default=None); parser.add_argument("--policy-events", default=None)
    parser.add_argument("--allow-derived-calendar-for-trial", action="store_true")
    args = parser.parse_args(argv)
    try:
        return _build(args)
    except BuildError as exc:
        print(json.dumps({"status": "ERROR", "exit_code": 2, "blockers": [{"code": exc.code}]}))
        return 2
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "exit_code": 2, "blockers": [{"code": type(exc).__name__}]}))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
