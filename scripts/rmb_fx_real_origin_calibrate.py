"""D8 离线真实原件校准执行器（只读、无网络、零新增依赖）。

真原件仅允许位于仓库之外的受控只读目录；本工具不导入报告层、不写生产目录、
不写 Canonical、不修改原件。缺输入/清单异常时 Fail-Closed 输出 BLOCKED 摘要。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

CALIB_SCHEMA_VERSION = "d8-manifest-v1"
SUMMARY_SCHEMA_VERSION = "d8-calibration-v1"
ALLOWED_FAMILIES: tuple[str, ...] = (
    "fx_cfets", "fx_bilateral", "fx_calendar",
    "safe_crossborder", "safe_conversion",
    "macro_series", "macro_observation",
    "yield_daily", "yield_calendar",
    "onoffshore_quote",
)
FIVE_FAMILY_GROUPS: dict[str, tuple[str, ...]] = {
    "fx": ("fx_cfets", "fx_bilateral", "fx_calendar"),
    "safe": ("safe_crossborder", "safe_conversion"),
    "macro": ("macro_series", "macro_observation"),
    "yield": ("yield_daily", "yield_calendar"),
    "onoffshore": ("onoffshore_quote",),
}
SUPPORTED_MEDIA = (
    "text/html", "application/xhtml+xml", "text/plain", "text/csv",
    "application/csv", "application/json", "text/json",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
)
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XLS_MEDIA = "application/vnd.ms-excel"
BINARY_SUFFIXES = (".pdf", ".xlsx", ".xls", ".docx", ".zip")
BLOCKED_CODES = (
    "CALIB_INPUT_DIR_MISSING", "CALIB_MANIFEST_MISSING", "CALIB_MANIFEST_INVALID",
    "CALIB_MANIFEST_EMPTY", "CALIB_SECRET_OR_PII_DETECTED", "CALIB_SYMLINK_ESCAPE",
    "CALIB_RAW_MISSING", "CALIB_RAW_EMPTY", "CALIB_BYTE_SIZE_MISMATCH",
    "CALIB_RAW_HASH_MISMATCH", "CALIB_RAW_URI_INVALID",
    "CALIB_UNSUPPORTED_BINARY_FORMAT", "CALIB_RELEASE_METADATA_INVALID",
    "CALIB_ORIGIN_MUTATED",
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ARTIFACT_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ROUNDING = {
    "亿元": 1.0, "yi_cny": 1.0, "亿美元": 1.0, "yi_usd": 1.0,
    "百万元": 0.01, "cny_mn": 0.01, "百万美元": 0.01, "usd_mn": 0.01,
}


class OutputDirError(ValueError):
    """输出目录越过安全边界。"""


class CalibrationError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def scan_sensitive_text(text: str) -> list[str]:
    """返回命中类别列表（不回显命中内容）。"""
    if not isinstance(text, str):
        return []
    hits: list[str] = []
    patterns = [
        ("private_ip", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
        ("private_path", re.compile("(?:^|(?<=[\\s`'\"(\\[,=]))/" + "(?:ho" + "me|Users|ro" + "ot|sr" + "v)/")),
        ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
        ("token", re.compile("ghp" + "_[A-Za-z0-9]{20,}|github_pat" + "_[A-Za-z0-9_]{20,}|sk" + "-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}")),
        ("legacy_path", re.compile("finance-" + "data/domains/rmb_fx/")),
    ]
    for kind, rx in patterns:
        for match in rx.finditer(text):
            if kind == "email" and match.group(0).endswith("@local"):
                continue
            hits.append(kind)
            break
    if re.search(r"Authorization:\s*Bearer\s+\S+", text):
        hits.append("bearer")
    if "PRIVATE KEY" in text:
        hits.append("private_key")
    return sorted(set(hits))


def detect_unsupported_binary(path: Path, media_type: str, sample_bytes: bytes, *,
                              allow_controlled_xlsx: bool = False,
                              allow_controlled_xls: bool = False) -> str | None:
    base_media = media_type.split(";", 1)[0].strip().lower()
    if base_media not in SUPPORTED_MEDIA:
        return "unsupported_media_type"
    if base_media == XLS_MEDIA:
        if not (allow_controlled_xls and path.suffix.lower() == ".xls" and sample_bytes.startswith(b"\xd0\xcf\x11\xe0")):
            return "binary_magic"
        return None
    if path.suffix.lower() in BINARY_SUFFIXES:
        if not (allow_controlled_xlsx and path.suffix.lower() == ".xlsx" and base_media == XLSX_MEDIA):
            return "unsupported_extension"
        if sample_bytes.startswith(b"\xd0\xcf\x11\xe0") or not sample_bytes.startswith(b"PK\x03\x04"):
            return "binary_magic"
        return None
    if sample_bytes.startswith(b"%PDF-") or sample_bytes.startswith(b"PK\x03\x04") or sample_bytes.startswith(b"\xd0\xcf\x11\xe0"):
        return "binary_magic"
    if b"\x00" in sample_bytes:
        return "nul_byte"
    return None


def build_sanitized_raw_uri(family: str, rel_file_name: str) -> str:
    from src.domains.rmb_fx.adapter_base import _validate_raw_uri
    if not isinstance(rel_file_name, str) or not rel_file_name.strip():
        raise CalibrationError("CALIB_RAW_URI_INVALID")
    p = Path(rel_file_name)
    if p.is_absolute() or ".." in p.parts or any(part != part.strip() or not part for part in p.parts):
        raise CalibrationError("CALIB_RAW_URI_INVALID")
    uri = f"file://real-origin/{family}/{p.as_posix()}"
    try:
        _validate_raw_uri(uri)
    except Exception as exc:
        raise CalibrationError("CALIB_RAW_URI_INVALID") from exc
    return uri


def _block(code: str, *, scope: str, artifact_id: str | None = None,
           family: str | None = None, reason: str = "") -> dict[str, Any]:
    return {
        "status": "BLOCKED", "blocked_code": code, "scope": scope,
        "artifact_id": artifact_id, "family": family,
        "reason_summary": reason or code, "pre_sha256": None,
        "post_sha256": None, "hash_unchanged": None,
    }


def _empty_report() -> dict[str, Any]:
    families = []
    for group, subs in FIVE_FAMILY_GROUPS.items():
        families.append({
            "group": group, "subfamilies": list(subs), "status": "UNVERIFIED",
            "rows": 0, "mode": "offline_real_origin",
        })
    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "overall_status": "BLOCKED", "exit_code": 2,
        "input_provided": False, "artifacts": [], "blocked_records": [], "failed_records": [],
        "families": families,
        "counts": {"provided": 0, "pass": 0, "fail": 0, "blocked": 0, "unverified": 5},
        "hash_unchanged_all": None,
    }


def _write_outputs(report: dict[str, Any], output_dir: Path, json_out: Path | None,
                   md_out: Path | None) -> None:
    js = json_out or (output_dir / "calibration_summary.json")
    md = md_out or (output_dir / "calibration_summary.md")
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    text = render_summary_markdown(report)
    if scan_sensitive_text(payload) or scan_sensitive_text(text):
        raise OutputDirError("calibration output failed sensitive scan")
    js.parent.mkdir(parents=True, exist_ok=True)
    md.parent.mkdir(parents=True, exist_ok=True)
    js.write_text(payload, encoding="utf-8")
    md.write_text(text, encoding="utf-8")


def _check_output_path(target: Path, input_dir: Path | None) -> Path:
    out = target.resolve(strict=False)
    repo_root = Path(__file__).resolve().parents[1].resolve()
    forbidden = [Path("/data/canonical"), Path("/data/raw"), repo_root]
    if input_dir is not None:
        try:
            inp = Path(input_dir).resolve()
            if out == inp or out.is_relative_to(inp):
                raise OutputDirError("输出路径不得位于 input_dir 内")
        except OSError:
            pass
    for bad in forbidden:
        if out == bad or out.is_relative_to(bad):
            raise OutputDirError("输出路径指向受保护目录")
    return out


def _check_output_dir(output_dir: Path, input_dir: Path | None) -> Path:
    out = _check_output_path(output_dir, input_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tmp_batches").mkdir(parents=True, exist_ok=True)
    return out


def _parse_iso_dt(text: Any, *, require_tz: bool = True) -> datetime:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("datetime invalid")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("datetime invalid") from exc
    if require_tz and dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt


def _parse_iso_date(text: Any) -> date:
    if not isinstance(text, str) or not _DATE_RE.match(text):
        raise ValueError("date invalid")
    return date.fromisoformat(text)


def _validate_entry(entry: Mapping[str, Any], seen_ids: set[str]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        if not isinstance(entry, Mapping):
            raise ValueError("entry")
        aid = entry.get("artifact_id")
        if not isinstance(aid, str) or not _ARTIFACT_ID.match(aid) or aid in seen_ids:
            raise ValueError("artifact_id")
        family = entry.get("family")
        if family not in ALLOWED_FAMILIES:
            raise ValueError("family")
        file_name = entry.get("file_name")
        if not isinstance(file_name, str) or not file_name or file_name.strip() != file_name:
            raise ValueError("file_name")
        p = Path(file_name)
        if p.is_absolute() or ".." in p.parts or any(part != part.strip() or not part for part in p.parts):
            return None, "CALIB_SYMLINK_ESCAPE"
        build_sanitized_raw_uri(family, file_name)
        media = entry.get("media_type")
        if not isinstance(media, str) or not media or media.split(";", 1)[0].lower() not in SUPPORTED_MEDIA:
            return None, "CALIB_UNSUPPORTED_BINARY_FORMAT"
        size = entry.get("byte_size")
        if type(size) is not int or size <= 0:
            raise ValueError("byte_size")
        sha = entry.get("raw_sha256")
        if not isinstance(sha, str) or not _HEX64.match(sha):
            raise ValueError("raw_sha256")
        for key in ("source_authority", "source_url", "source_vintage"):
            if not isinstance(entry.get(key), str) or not entry.get(key, "").strip():
                raise ValueError(key)
        tz = entry.get("source_timezone")
        if not isinstance(tz, str):
            raise ValueError("source_timezone")
        ZoneInfo(tz)
        basis = entry.get("availability_basis")
        if basis not in ("verified_timestamp", "verified_date_only", "first_seen"):
            raise ValueError("availability_basis")
        has_pub_at = "published_at" in entry
        has_pub_date = "published_date" in entry
        has_first = "first_seen_at" in entry
        if has_pub_at:
            _parse_iso_dt(entry["published_at"])
        if has_pub_date:
            _parse_iso_date(entry["published_date"])
        if has_first:
            _parse_iso_dt(entry["first_seen_at"])
        fetched = _parse_iso_dt(entry.get("fetched_at"))
        if basis == "verified_timestamp":
            if not has_pub_at or has_first:
                raise ValueError("availability_basis")
        elif basis == "verified_date_only":
            if not has_pub_date or has_pub_at or has_first:
                raise ValueError("availability_basis")
        else:
            if not has_first or has_pub_at or fetched < _parse_iso_dt(entry["first_seen_at"]):
                raise ValueError("availability_basis")
        ps = _parse_iso_date(entry.get("period_start"))
        pe = _parse_iso_date(entry.get("period_end"))
        if ps > pe:
            raise ValueError("period")
        if type(entry.get("redistribution_allowed")) is not bool:
            raise ValueError("redistribution_allowed")
        if "parser_format" in entry:
            allowed = {"yield_daily": {"us_treasury_wide_csv", "chinabond_yield_html"}, "fx_cfets": {"cfets_history_json"},
                       "safe_conversion": {"safe_conversion_xlsx"}, "safe_crossborder": {"safe_crossborder_xlsx", "safe_crossborder_xls"},
                       "macro_observation": {"fred_macro_csv", "cfets_lpr_json", "nyfed_effr_json"}}
            fmt = entry.get("parser_format")
            if not isinstance(fmt, str) or fmt not in allowed.get(family, set()):
                raise ValueError("parser_format")
            if fmt == "fred_macro_csv":
                if not isinstance(entry.get("series_id"), str) or not entry.get("series_id").strip():
                    raise ValueError("series_id")
                if entry.get("frequency") not in ("M", "E"):
                    raise ValueError("frequency")
        return dict(entry), None
    except CalibrationError as exc:
        return None, exc.code
    except Exception:
        return None, "CALIB_MANIFEST_INVALID"


def load_and_validate_manifest(input_dir: Path, manifest_path: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    blocked: list[dict[str, Any]] = []
    if input_dir is None or not input_dir.is_dir():
        return None, [_block("CALIB_INPUT_DIR_MISSING", scope="run", reason="输入目录缺失或不可读")]
    if manifest_path is None or not manifest_path.is_file():
        return None, [_block("CALIB_MANIFEST_MISSING", scope="run", reason="清单文件缺失")]
    root = input_dir.resolve()
    default_mp = (input_dir / "manifest.json").resolve(strict=False)
    try:
        resolve_mp = manifest_path.resolve(strict=False)
    except (OSError, RuntimeError):
        return None, [_block("CALIB_SYMLINK_ESCAPE", scope="run", reason="清单符号链接逃逸或悬空")]
    lexical_under_input = False
    try:
        lexical_under_input = manifest_path.absolute().is_relative_to(input_dir.absolute())
    except OSError:
        pass
    if (manifest_path.is_symlink() or default_mp == resolve_mp or lexical_under_input):
        try:
            if not resolve_mp.is_relative_to(root):
                return None, [_block("CALIB_SYMLINK_ESCAPE", scope="run", reason="清单符号链接逃逸")]
        except OSError:
            return None, [_block("CALIB_SYMLINK_ESCAPE", scope="run", reason="清单符号链接逃逸")]
    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="清单不可读")]
    if not raw.strip():
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="清单为空")]
    if scan_sensitive_text(raw):
        return None, [_block("CALIB_SECRET_OR_PII_DETECTED", scope="run", reason="清单疑似含秘密或私有信息")]
    try:
        def reject_constant(value: str) -> Any:
            raise ValueError(value)
        manifest = json.loads(raw, parse_constant=reject_constant)
    except Exception:
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="清单不是合法 JSON")]
    if not isinstance(manifest, dict):
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="清单顶层必须为对象")]
    if manifest.get("schema_version") != CALIB_SCHEMA_VERSION:
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="schema_version 不符")]
    if not isinstance(manifest.get("operator"), str) or not manifest.get("operator", "").strip():
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="operator 非法")]
    try:
        _parse_iso_dt(manifest.get("generated_at"))
    except Exception:
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="generated_at 非法")]
    arts = manifest.get("artifacts")
    if not isinstance(arts, list):
        return None, [_block("CALIB_MANIFEST_INVALID", scope="run", reason="artifacts 必须为列表")]
    if not arts:
        return None, [_block("CALIB_MANIFEST_EMPTY", scope="run", reason="artifacts 为空")]
    seen: set[str] = set()
    clean: list[dict[str, Any]] = []
    for entry in arts:
        aid = entry.get("artifact_id") if isinstance(entry, Mapping) else None
        fam = entry.get("family") if isinstance(entry, Mapping) else None
        ok, code = _validate_entry(entry, seen)
        if ok is None:
            blocked.append(_block(code or "CALIB_MANIFEST_INVALID", scope="artifact",
                                  artifact_id=aid, family=fam, reason="清单条目校验失败"))
        else:
            seen.add(ok["artifact_id"])
            clean.append(ok)
    return {"manifest": manifest, "entries": clean}, blocked


def snapshot_file_digests(input_dir: Path, entries: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, str]]:
    out: dict[str, tuple[int, str]] = {}
    root = input_dir.resolve()
    for entry in entries:
        path = (input_dir / entry["file_name"]).resolve(strict=False)
        if not path.is_relative_to(root) or not path.is_file():
            continue
        data = path.read_bytes()
        out[entry["artifact_id"]] = (len(data), hashlib.sha256(data).hexdigest())
    return out


def assert_origins_unchanged(pre: Mapping[str, tuple[int, str]], post: Mapping[str, tuple[int, str]]) -> dict[str, bool]:
    keys = sorted(set(pre) | set(post))
    return {k: pre.get(k) == post.get(k) for k in keys}


def classify_rounding_diff(max_abs_diff_mn: float, original_unit: str, addends: int = 2) -> str:
    """D8-3 双层判定：硬阈值 0.01 mn；可解释舍入上界 (k+1)*0.5*delta。"""
    delta = _ROUNDING.get(original_unit)
    if delta is None or not isinstance(max_abs_diff_mn, (int, float)) or not math.isfinite(max_abs_diff_mn):
        return "FAIL"
    if max_abs_diff_mn <= 0.01:
        return "PASS"
    bound = (addends + 1) * 0.5 * delta
    if max_abs_diff_mn <= bound + 1e-12:
        return "PASS_WITH_EXPLAINED_ROUNDING"
    return "FAIL"


def _count_rows(parsed: Any) -> int:
    if isinstance(parsed, (list, tuple)):
        total = 0
        for item in parsed:
            if isinstance(item, (list, tuple, set)):
                total += len(item)
            else:
                total += 1
        return total
    return 0 if parsed is None else 1


def _calibrate_with_adapter(entry: Mapping[str, Any], path: Path, input_dir: Path,
                            catalog: dict[str, Any], tmp_batches: Path) -> tuple[int, str | None, Any]:
    from src.domains.rmb_fx import adapter_base as ab
    from src.domains.rmb_fx import fx_adapter as fa
    from src.domains.rmb_fx import macro_adapter as ma
    from src.domains.rmb_fx import onoffshore_adapter as oa
    from src.domains.rmb_fx import safe_adapter as sa

    fam = entry["family"]
    rel = entry["file_name"]
    uri = build_sanitized_raw_uri(fam, rel)
    art = ab.read_raw_artifact(path, raw_uri=uri, media_type=entry["media_type"],
                               expected_raw_sha256=entry["raw_sha256"],
                               archive_root=input_dir)
    rid = "calib-" + entry["artifact_id"]
    start = date.fromisoformat(entry["period_start"])
    report_month = None
    if date.fromisoformat(entry["period_end"]).month == start.month and date.fromisoformat(entry["period_end"]).year == start.year:
        report_month = start
    if entry.get("report_month"):
        report_month = date.fromisoformat(entry["report_month"])
    try:
        if fam == "fx_calendar":
            parsed = fa.parse_trading_calendar_archive(art, require_verifiable=True)
        elif fam == "fx_cfets":
            parsed = fa.parse_cfets_index_announcement(art, release_id=rid, report_month=report_month)
        elif fam == "fx_bilateral":
            parsed = fa.parse_fx_bilateral_archive(art, release_id=rid, report_month=report_month)
        elif fam == "safe_crossborder":
            if entry.get("parser_format") == "safe_crossborder_xlsx":
                parsed = sa.parse_safe_crossborder_xlsx(art, release_id=rid)
            elif entry.get("parser_format") == "safe_crossborder_xls":
                parsed = sa.parse_safe_crossborder_xls(art, release_id=rid)
            else:
                kw = {"default_original_unit": entry["default_original_unit"]} if entry.get("default_original_unit") else {}
                parsed = sa.parse_safe_crossborder_archive(art, release_id=rid, **kw)
        elif fam == "safe_conversion":
            if entry.get("parser_format") == "safe_conversion_xlsx":
                parsed = sa.parse_safe_conversion_xlsx(art, release_id=rid)
            else:
                kw = {"default_original_unit": entry["default_original_unit"]} if entry.get("default_original_unit") else {}
                parsed = sa.parse_safe_conversion_archive(art, release_id=rid, **kw)
        elif fam == "macro_series":
            parsed = ma.parse_macro_series_archive(art)
        elif fam == "macro_observation":
            if entry.get("parser_format") == "fred_macro_csv":
                parsed = ma.parse_fred_macro_csv(art, release_id=rid, series_id=entry["series_id"], frequency=entry["frequency"])
            elif entry.get("parser_format") == "cfets_lpr_json":
                parsed = ma.parse_cfets_lpr_json(art, release_id=rid)
            elif entry.get("parser_format") == "nyfed_effr_json":
                parsed = ma.parse_nyfed_effr_json(art, release_id=rid, series_id=entry.get("series_id") or "us_fed_funds_upper")
            else:
                parsed = ma.parse_macro_observation_archive(art, release_id=rid, series_catalog=catalog)
        elif fam == "yield_daily":
            if entry.get("parser_format") == "us_treasury_wide_csv":
                parsed = ma.parse_us_treasury_yield_curve_csv(art, release_id=rid)
            elif entry.get("parser_format") == "chinabond_yield_html":
                parsed = ma.parse_chinabond_yield_html(art, release_id=rid)
            else:
                kw = {"default_unit": entry["default_unit"]} if entry.get("default_unit") else {}
                parsed = ma.parse_yield_daily_archive(art, release_id=rid, **kw)
        elif fam == "yield_calendar":
            parsed = ma.parse_yield_calendar_archive(art, require_verifiable=True)
        elif fam == "onoffshore_quote":
            parsed = oa.parse_onoffshore_quote_archive(art, release_id=rid)
        else:
            raise CalibrationError("CALIB_MANIFEST_INVALID")
        # 真实 Release 构造与同哈希/同载荷去重自检
        try:
            from src.domains.rmb_fx.contracts import AvailabilityBasis
            kw = dict(release_id=rid, source_url=entry["source_url"],
                      source_vintage=entry["source_vintage"], source_timezone=entry["source_timezone"],
                      availability_basis=AvailabilityBasis(entry["availability_basis"]),
                      fetched_at=_parse_iso_dt(entry["fetched_at"]))
            if entry.get("published_at"):
                kw["published_at"] = _parse_iso_dt(entry["published_at"])
            if entry.get("published_date"):
                kw["published_date"] = _parse_iso_date(entry["published_date"])
            if entry.get("first_seen_at"):
                kw["first_seen_at"] = _parse_iso_dt(entry["first_seen_at"])
            release = ab.build_release_from_artifact(art, **kw)
            recs = _rows_of(parsed)
            if recs:
                sig = ab.compute_content_signature(recs)
                if ab.dedup_decision({}, art.raw_sha256, sig) != ab.DEDUP_NEW:
                    raise CalibrationError("CALIB_DEDUP_SELFCHECK_FAILED")
                if ab.dedup_decision({art.raw_sha256: sig}, art.raw_sha256, sig) != ab.DEDUP_DUPLICATE:
                    raise CalibrationError("CALIB_DEDUP_SELFCHECK_FAILED")
        except CalibrationError:
            raise
        except Exception as exc:
            raise CalibrationError("CALIB_RELEASE_METADATA_INVALID") from exc
        return _count_rows(parsed), None, parsed, release
    except CalibrationError as exc:
        return 0, exc.code, None, None
    except Exception as exc:
        raw_code = getattr(exc, "code", None) or getattr(exc, "blocked_code", None)
        code = str(raw_code) if raw_code is not None and re.fullmatch(r"[A-Z0-9_]{2,64}", str(raw_code)) else None
        return 0, code or "CALIB_RELEASE_METADATA_INVALID", None, None


def _safe_reconcile(rows: Any, entry: Mapping[str, Any]) -> tuple[dict[str, Any], str, str | None]:
    from src.domains.rmb_fx import safe_adapter as sa
    from src.domains.rmb_fx.contracts import Scope
    summary = {"checked_groups": 0, "hard_pass_groups": 0,
               "max_abs_diff_mn": None, "diff_classification": None}
    if not isinstance(rows, (list, tuple)) or not rows:
        return summary, "FAIL", "ADAPTER_VALUE_INVALID"
    is_cv = hasattr(rows[0], "settlement_mn")
    attrs = ("settlement_mn", "sale_mn") if is_cv else ("income_mn", "expenditure_mn")
    delta = entry.get("published_unit_step_mn")
    if delta is None:
        unit = str(getattr(rows[0], "original_unit", "") or "")
        delta = _ROUNDING.get(unit)
    try:
        delta = float(delta) if delta is not None else None
    except (TypeError, ValueError):
        delta = None
    if delta is None:
        return summary, "FAIL", "ADAPTER_RECONCILIATION_MISMATCH"
    checks: list[tuple[float, float]] = []
    if is_cv:
        try:
            sa.check_safe_scope_reconciliation(rows, tolerance_mn=0.01)
        except Exception:
            pass
        groups: dict[tuple[Any, ...], dict[Any, Any]] = {}
        for r in rows:
            groups.setdefault((getattr(r, "period_month", None), getattr(r, "item", None),
                               getattr(r, "currency", None)), {})[getattr(r, "scope", None)] = r
        for bucket in groups.values():
            if not {Scope.CUSTOMER, Scope.BANK_SELF, Scope.ALL} <= set(bucket):
                continue
            if any(getattr(bucket[x], "status", None) is not None and getattr(bucket[x].status, "value", None) != "reported"
                   for x in (Scope.CUSTOMER, Scope.BANK_SELF, Scope.ALL)):
                continue
            diffs = []
            for attr in attrs:
                try:
                    vals = [float(getattr(bucket[x], attr)) for x in (Scope.CUSTOMER, Scope.BANK_SELF, Scope.ALL)]
                    diffs.append(abs(vals[0] + vals[1] - vals[2]))
                except (TypeError, ValueError):
                    return summary, "FAIL", "ADAPTER_VALUE_INVALID"
            checks.append((max(diffs), 1.5 * delta))
    for rule in entry.get("subitem_rules", []) or []:
        if not isinstance(rule, Mapping):
            return summary, "FAIL", "ADAPTER_VALUE_INVALID"
        parent = rule.get("parent_item", "total")
        children = list(rule.get("child_items", []))
        try:
            sa.check_safe_subitem_reconciliation(rows, parent_item=parent, child_items=children, tolerance_mn=0.01)
        except Exception:
            pass
        groups = {}
        for r in rows:
            if getattr(r, "item", None) in [parent, *children]:
                groups.setdefault((getattr(r, "period_month", None), getattr(r, "scope", None),
                                   getattr(r, "currency", None)), {})[getattr(r, "item", None)] = r
        for bucket in groups.values():
            if parent not in bucket or not all(c in bucket for c in children):
                continue
            if any(getattr(getattr(bucket[x], "status", None), "value", getattr(bucket[x], "status", None)) != "reported"
                   for x in [parent, *children]):
                continue
            diffs = []
            for attr in attrs:
                try:
                    diffs.append(abs(sum(float(getattr(bucket[c], attr)) for c in children)
                                     - float(getattr(bucket[parent], attr))))
                except (TypeError, ValueError):
                    return summary, "FAIL", "ADAPTER_VALUE_INVALID"
            checks.append((max(diffs), (len(children) + 1) * 0.5 * delta))
    if not checks:
        summary["max_abs_diff_mn"] = None
        summary["diff_classification"] = "n/a"
        return summary, "PASS", None
    summary["checked_groups"] = len(checks)
    summary["hard_pass_groups"] = sum(1 for d, _ in checks if d <= 0.01)
    summary["max_abs_diff_mn"] = max(d for d, _ in checks)
    if any(d > bound + 1e-12 for d, bound in checks):
        summary["diff_classification"] = "FAIL"
        return summary, "FAIL", "ADAPTER_RECONCILIATION_MISMATCH"
    if any(d > 0.01 for d, _ in checks):
        summary["diff_classification"] = "PASS_WITH_EXPLAINED_ROUNDING"
        return summary, "PASS_WITH_EXPLAINED_ROUNDING", None
    summary["diff_classification"] = "PASS"
    return summary, "PASS", None


def _extract_metrics(rows: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    if rows is not None and not isinstance(rows, (list, tuple, Mapping)):
        for name, attrs in (("cfets.value", ("value", "index_value")),
                            ("cfets.official_mom_pct", ("official_mom_pct", "mom_pct"))):
            for a in attrs:
                v = getattr(rows, a, None)
                if isinstance(v, (int, float)) and math.isfinite(float(v)):
                    out[name] = float(v)
                    break
        return out
    if isinstance(rows, Mapping):
        for name, keys in (("cfets.value", ("value", "index_value")),
                           ("cfets.official_mom_pct", ("official_mom_pct", "mom_pct"))):
            for k in keys:
                v = rows.get(k)
                if isinstance(v, (int, float)) and math.isfinite(float(v)):
                    out[name] = float(v)
                    break
        return out
    if not isinstance(rows, (list, tuple)) or not rows:
        return out
    attr_map = {
        "cfets.value": ("value",), "cfets.official_mom_pct": ("official_mom_pct",),
        "safe.net_mn": ("net_mn",), "yield.spread_bp": ("spread_bp",),
        "onoffshore.spread_pips": ("spread_pips",),
    }
    for name, attrs in attr_map.items():
        for row in rows:
            for a in attrs:
                v = getattr(row, a, None)
                if isinstance(v, (int, float)) and math.isfinite(float(v)):
                    out[name] = float(v)
                    break
            if name == "safe.net_mn" and name not in out:
                target = next((x for x in rows if getattr(x, "item", None) == "total"), row)
                inc = getattr(target, "income_mn", None)
                exp = getattr(target, "expenditure_mn", None)
                if isinstance(inc, (int, float)) and isinstance(exp, (int, float)):
                    out[name] = float(inc) - float(exp)
                    break
            if name in out:
                break
    return out


def _headline_check(entry: Mapping[str, Any], rows: int, metrics: Mapping[str, float] | None = None) -> tuple[dict[str, Any], str | None]:
    out = {"checked_count": 0, "matched_count": 0, "max_abs_diff": None, "all_matched": None}
    hs = entry.get("headlines")
    if hs is None:
        return out, None
    if not isinstance(hs, list):
        return out, "CALIB_MANIFEST_INVALID"
    maxdiff = 0.0
    for item in hs:
        if not isinstance(item, Mapping) or not isinstance(item.get("metric"), str) or not isinstance(item.get("expected"), (int, float)):
            return out, "CALIB_MANIFEST_INVALID"
        tol = item.get("tolerance", 0.0)
        if not isinstance(tol, (int, float)) or tol < 0:
            return out, "CALIB_MANIFEST_INVALID"
        if item["metric"] in ("row_count", "available_rows"):
            actual = float(rows)
        elif metrics is not None and item["metric"] in metrics:
            actual = float(metrics[item["metric"]])
        else:
            actual = None
        if actual is None:
            out["checked_count"] += 1
            out["all_matched"] = False
            return out, "CALIB_HEADLINE_MISMATCH"
        diff = abs(actual - float(item["expected"]))
        maxdiff = max(maxdiff, diff)
        out["checked_count"] += 1
        if diff <= float(tol):
            out["matched_count"] += 1
    out["max_abs_diff"] = maxdiff if out["checked_count"] else None
    out["all_matched"] = out["matched_count"] == out["checked_count"] if out["checked_count"] else None
    if out["all_matched"] is False:
        return out, "CALIB_HEADLINE_MISMATCH"
    return out, None


def _rows_of(parsed: Any) -> list[Any]:
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, tuple):
        return [x for x in parsed if not isinstance(x, (str, int, float, type(None)))]
    if isinstance(parsed, Mapping):
        for key in ("rows", "items", "entries", "quotes"):
            if isinstance(parsed.get(key), (list, tuple)):
                return list(parsed[key])
        return []
    if parsed is not None and (hasattr(parsed, "business_key") or hasattr(parsed, "logical_key")):
        return [parsed]
    return []


def _publish_and_replay_families(collected: Mapping[str, list[tuple[Any, Any]]], out_dir: Path,
                                  published_at: datetime, report: dict[str, Any],
                                  replay_as_of: datetime | None = None) -> None:
    from src.domains.rmb_fx import fx_adapter as fa, macro_adapter as ma, onoffshore_adapter as oa, safe_adapter as sa
    from src.domains.rmb_fx.fx_monthly import FxStore, classify_provenance
    from src.domains.rmb_fx.safe_view import SafeStore
    from src.domains.rmb_fx.view import ViewStore
    from src.domains.rmb_fx.monthly import MonthlyReport
    from src.domains.rmb_fx.workspace_views import WorkspaceViews
    from src.domains.rmb_fx.yield_spread import YieldSpreadStore
    from src.domains.rmb_fx.onoffshore_adapter import OnOffshoreSpreadStore
    replay_as_of = replay_as_of or published_at
    report["replay_as_of"] = replay_as_of.isoformat()
    replay: dict[str, Any] = report.setdefault("replay", {})
    base = out_dir / "tmp_batches"
    def grant(group: str, func):
        try:
            meta = func()
            info = {"status": "PASS"}
            if isinstance(meta, dict):
                info.update(meta)
            replay[group] = info
            return info
        except Exception as exc:
            raw_code = getattr(exc, "code", None) or getattr(exc, "blocked_code", None) or "CALIB_REPLAY_FAILED"
            err_code = str(raw_code) if re.fullmatch(r"[A-Z0-9_]{2,64}", str(raw_code)) else "CALIB_REPLAY_FAILED"
            err_type = type(exc).__name__
            replay[group] = {"status": "FAIL", "error_type": err_type, "error_code": err_code}
            report.setdefault("failed_records", []).append({
                "status": "FAIL", "code": err_code, "scope": "replay",
                "artifact_id": None, "family": group,
                "reason_summary": f"replay failed ({err_type}:{err_code})",
            })
            return None
    # fx
    fxc = collected.get("fx_calendar", [])
    fxr = collected.get("fx_cfets", []) + collected.get("fx_bilateral", [])
    if fxc and fxr:
        def fxpub():
            cals = [r for _, p in fxc for r in _rows_of(p)]
            rows = [r for _, p in fxr for r in _rows_of(p)]
            rels = [rel for rel, _ in fxr if rel is not None]
            res = fa.publish_fx_archive_batches(base / "fx", batch_prefix="calib-fx",
                                                releases=rels, calendar_entries=cals,
                                                fx_rows=rows, published_at=published_at)
            st = FxStore()
            try:
                st.load([res.calendar_manifest.path, res.fx_manifest.path])
                months_by_sid: dict[str, set[date]] = {}
                for r in rows:
                    if hasattr(r, "series_id") and hasattr(r, "report_month"):
                        months_by_sid.setdefault(r.series_id, set()).add(r.report_month)
                sids = sorted(months_by_sid)
                visible_count = 0
                for sid in sids:
                    ms = sorted(months_by_sid[sid])
                    prov = st.provenance_table([sid], ms, as_of=replay_as_of)
                    flat = []
                    for bucket in (prov.values() if isinstance(prov, Mapping) else []):
                        if isinstance(bucket, (list, tuple)):
                            flat.extend(bucket)
                        elif isinstance(bucket, Mapping):
                            flat.append(bucket)
                    for item in flat:
                        if not isinstance(item, Mapping):
                            continue
                        state = item.get("state")
                        if state == "uncovered":
                            raise CalibrationError("CALENDAR_UNCOVERED")
                        if isinstance(state, str) and state.startswith("blocked:"):
                            raise CalibrationError(state.split(":", 1)[1])
                        if state == "value":
                            visible_count += 1
                    if len(ms) >= 2:
                        mom = st.compute_mom(sid, ms[-1], as_of=replay_as_of)
                        if isinstance(mom, Mapping) and mom.get("mom_status") != "ok":
                            blocker = mom.get("blocker_code")
                            if blocker not in (None, "BASE_OBSERVATION_MISSING", "OBSERVATION_MISSING"):
                                raise CalibrationError(str(blocker))
            finally:
                st.conn.close()
            return {"series_checked": sids, "visible_count": visible_count}
        grant("fx", fxpub)
    # safe
    if collected.get("safe_crossborder") or collected.get("safe_conversion"):
        def safepub():
            rels = [rel for fam in ("safe_crossborder", "safe_conversion")
                    for rel, _ in collected.get(fam, []) if rel is not None]
            cb = [r for _, p in collected.get("safe_crossborder", []) for r in _rows_of(p)]
            cv = [r for _, p in collected.get("safe_conversion", []) for r in _rows_of(p)]
            res = sa.publish_safe_archive_batches(base / "safe", batch_prefix="calib-safe",
                                                  releases=rels, crossborder_rows=cb,
                                                  conversion_rows=cv, published_at=published_at)
            st = SafeStore()
            try:
                st.load([m.path for m in (res.crossborder_manifest, res.conversion_manifest) if m])
                if cb:
                    r = cb[0]
                    st.monthly_net("safe.crossborder_monthly", r.period_month, item=r.item,
                                   scope=getattr(r.scope, "value", str(r.scope)), currency=r.currency,
                                   as_of=replay_as_of, strict=False)
                if cv:
                    r = cv[0]
                    st.monthly_net("safe.fx_conversion_monthly", r.period_month, item=r.item,
                                   scope=getattr(r.scope, "value", str(r.scope)), currency=r.currency,
                                   as_of=replay_as_of, strict=False)
            finally:
                st.conn.close()
            return {"tables_checked": int(bool(cb)) + int(bool(cv))}
        grant("safe", safepub)
    # macro
    if collected.get("macro_series") or collected.get("macro_observation"):
        def macpub():
            rels = [rel for fam in ("macro_series", "macro_observation")
                    for rel, _ in collected.get(fam, []) if rel is not None]
            series = [r for _, p in collected.get("macro_series", []) for r in _rows_of(p)]
            obs = [r for _, p in collected.get("macro_observation", []) for r in _rows_of(p)]
            res = ma.publish_macro_archive_batches(base / "macro", batch_prefix="calib-macro",
                                                   releases=rels, series_rows=series,
                                                   observations=obs, published_at=published_at)
            if obs:
                vs = ViewStore()
                try:
                    vs.load([res.observation_manifest.path])
                    mr = MonthlyReport(vs)
                    series_by_id = {s.series_id: s for s in series}
                    queries = 0
                    for r in obs:
                        sid = r.series_id
                        meta = series_by_id.get(sid)
                        freq = getattr(getattr(meta, "frequency", None), "value", getattr(meta, "frequency", None))
                        if freq == "E":
                            mr.get_step_rate(sid, r.period_end.replace(day=1), as_of=replay_as_of); queries += 1
                        elif r.period_start.month == 1 and r.period_start.day == 1 and r.period_end.month == 2:
                            mr.get_jan_feb_combined(sid, date(r.period_start.year, 2, 1), as_of=replay_as_of); queries += 1
                            mr.get(sid, date(r.period_start.year, 2, 1), as_of=replay_as_of); queries += 1
                        elif r.period_start.day == 1 and (r.period_start.year, r.period_start.month) == (r.period_end.year, r.period_end.month):
                            mr.get(sid, r.period_start, as_of=replay_as_of); queries += 1
                finally:
                    vs.conn.close()
                with WorkspaceViews(macro_batches=[res.observation_manifest.path],
                                    series_batches=[res.series_manifest.path] if res.series_manifest else None) as wv:
                    ws_rows = wv.query_macro_observations_as_of(replay_as_of)
                return {"queries_executed": queries, "workspace_rows": len(ws_rows)}
            return {"queries_executed": 0, "workspace_rows": 0}
        grant("macro", macpub)
    # yield
    if collected.get("yield_daily") and collected.get("yield_calendar"):
        def ypub():
            rels = [rel for fam in ("yield_daily", "yield_calendar") for rel, _ in collected[fam] if rel]
            cals = [r for _, p in collected["yield_calendar"] for r in _rows_of(p)]
            obs = [r for _, p in collected["yield_daily"] for r in _rows_of(p)]
            res = ma.publish_macro_archive_batches(base / "yield", batch_prefix="calib-yield",
                                                   releases=rels, calendar_entries=cals,
                                                   observations=obs, published_at=published_at)
            ys = YieldSpreadStore()
            try:
                ys.load([res.calendar_manifest.path, res.observation_manifest.path])
                months = sorted({getattr(r, "observation_date", None) for r in obs if getattr(r, "observation_date", None)})
                if months:
                    sp = ys.monthly_spread(months[0].replace(day=1), as_of=replay_as_of, strict=False)
                    if isinstance(sp, Mapping) and sp.get("blocker_code") == "CALENDAR_UNCOVERED":
                        raise CalibrationError("CALENDAR_UNCOVERED")
            finally:
                ys.conn.close()
            return {"months_checked": len(months)}
        grant("yield", ypub)
    # onoffshore
    if collected.get("onoffshore_quote"):
        def opub():
            items = collected["onoffshore_quote"]
            res = oa.publish_onoffshore_archive_batches(
                base / "onoffshore", batch_prefix="calib-onoff",
                releases=[rel for rel, _ in items if rel], quote_rows=[r for _, p in items for r in _rows_of(p)],
                published_at=published_at)
            st = OnOffshoreSpreadStore()
            st.load([res.intraday_manifest.path])
            instants = st.list_common_instants(as_of=replay_as_of)
            if instants:
                st.spread_at(instants[0], as_of=replay_as_of)
            return {"common_instants": len(instants)}
        grant("onoffshore", opub)


def run_calibration(input_dir: Path | None, *, manifest_path: Path | None = None,
                    output_dir: Path, as_of: datetime | None = None,
                    json_out: Path | None = None, md_out: Path | None = None) -> dict[str, Any]:
    out_dir = _check_output_dir(Path(output_dir), input_dir)
    js_out = _check_output_path(Path(json_out), input_dir) if json_out is not None else None
    md_out_p = _check_output_path(Path(md_out), input_dir) if md_out is not None else None
    report = _empty_report()
    if input_dir is None or not Path(input_dir).is_dir():
        report["blocked_records"] = [_block("CALIB_INPUT_DIR_MISSING", scope="run", reason="输入目录缺失或不可读")]
        _write_outputs(report, out_dir, js_out, md_out_p)
        return report
    input_dir = Path(input_dir)
    mp = Path(manifest_path) if manifest_path is not None else input_dir / "manifest.json"
    loaded, blocked = load_and_validate_manifest(input_dir, mp)
    report["blocked_records"].extend(blocked)
    if loaded is None:
        _write_outputs(report, out_dir, js_out, md_out_p)
        return report
    report["input_provided"] = True
    entries = loaded["entries"]
    # 全量元数据校验失败项仍会留下 blocked；若存在 block 且没有可执行条目，维持 BLOCKED。
    catalog: dict[str, Any] = {}
    pre_digests: dict[str, tuple[int, str]] = {}
    collected: dict[str, list[tuple[Any, Any]]] = {}
    fx_cal_basis_by_series: dict[str, str] = {}
    for entry in sorted(entries, key=lambda e: ({"fx_calendar": 0, "macro_series": 0, "yield_calendar": 0}.get(e["family"], 1), e["family"], e["artifact_id"])):
        aid, fam = entry["artifact_id"], entry["family"]
        rel = entry["file_name"]
        path = (input_dir / rel).resolve(strict=False)
        rec: dict[str, Any] = {
            "artifact_id": aid, "family": fam,
            "redistribution_allowed": entry["redistribution_allowed"],
            "byte_size": None, "raw_sha256": None, "hash_unchanged": None,
            "period_coverage": f"{entry['period_start']}..{entry['period_end']}",
            "availability_basis": entry["availability_basis"], "provenance_tier": None,
            "status": None, "blocked_or_error_code": None, "row_count": 0,
            "unique_logical_key_count": 0,
            "status_distribution": {"reported": 0, "withdrawn": 0, "suppressed": 0, "missing": 0},
            "reconciliation_summary": {"checked_groups": 0, "hard_pass_groups": 0,
                                       "max_abs_diff_mn": None, "diff_classification": None},
            "headline_check_summary": {"checked_count": 0, "matched_count": 0,
                                       "max_abs_diff": None, "all_matched": None},
        }
        if entry["redistribution_allowed"]:
            rec["file_name"] = rel
        if not path.is_relative_to(input_dir.resolve()):
            report["blocked_records"].append(_block("CALIB_SYMLINK_ESCAPE", scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
            rec["blocked_or_error_code"] = "CALIB_SYMLINK_ESCAPE"
            report["artifacts"].append(rec)
            continue
        if not path.is_file():
            report["blocked_records"].append(_block("CALIB_RAW_MISSING", scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
            rec["blocked_or_error_code"] = "CALIB_RAW_MISSING"
            report["artifacts"].append(rec)
            continue
        try:
            st = path.stat()
            sample = path.read_bytes()
            actual_sha = hashlib.sha256(sample).hexdigest()
            rec.update({"byte_size": len(sample), "raw_sha256": actual_sha})
            if len(sample) == 0:
                raise CalibrationError("CALIB_RAW_EMPTY")
            if len(sample) != entry["byte_size"]:
                raise CalibrationError("CALIB_BYTE_SIZE_MISMATCH")
            if actual_sha != entry["raw_sha256"]:
                raise CalibrationError("CALIB_RAW_HASH_MISMATCH")
            controlled_xlsx = (
                fam in ("safe_conversion", "safe_crossborder")
                and entry.get("parser_format") in ("safe_conversion_xlsx", "safe_crossborder_xlsx")
                and entry["media_type"].split(";", 1)[0].strip().lower() == XLSX_MEDIA
            )
            controlled_xls = (
                fam == "safe_crossborder" and entry.get("parser_format") == "safe_crossborder_xls"
                and entry["media_type"].split(";", 1)[0].strip().lower() == XLS_MEDIA and path.suffix.lower() == ".xls"
            )
            if detect_unsupported_binary(path, entry["media_type"], sample, allow_controlled_xlsx=controlled_xlsx,
                                         allow_controlled_xls=controlled_xls):
                raise CalibrationError("CALIB_UNSUPPORTED_BINARY_FORMAT")
        except CalibrationError as exc:
            report["blocked_records"].append(_block(exc.code, scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
            rec["blocked_or_error_code"] = exc.code
            report["artifacts"].append(rec)
            continue
        pre_digests[aid] = (len(sample), actual_sha)
        rows, err, parsed, release = _calibrate_with_adapter(entry, path, input_dir, catalog, out_dir / "tmp_batches")
        if err is None:
            collected.setdefault(fam, []).append((release, parsed))
            if fam == "fx_calendar":
                for cr in _rows_of(parsed):
                    if hasattr(cr, "series_id") and hasattr(cr, "basis"):
                        fx_cal_basis_by_series[cr.series_id] = cr.basis
            if fam == "macro_series":
                for sr in _rows_of(parsed):
                    if hasattr(sr, "series_id"):
                        catalog[sr.series_id] = sr
        rec["row_count"] = rows
        # D8-5 聚合字段（按解析对象真实计算；无法计算时保持 n/a/null）
        try:
            stats_rows = _rows_of(parsed)
            if stats_rows:
                lk = []
                dist = {"reported": 0, "withdrawn": 0, "suppressed": 0, "missing": 0}
                for r in stats_rows:
                    if hasattr(r, "logical_key"):
                        lk.append(r.logical_key())
                    st = getattr(getattr(r, "status", None), "value", getattr(r, "status", None))
                    if isinstance(st, str) and st in dist:
                        dist[st] += 1
                rec["unique_logical_key_count"] = len(set(lk)) if lk else 0
                rec["status_distribution"] = dist
                rec["provenance_tier"] = "n/a"

        except Exception:
            pass
        rec["period_coverage"] = f"{entry['period_start']}..{entry['period_end']}"
        if fam.startswith("fx_"):
            try:
                from src.domains.rmb_fx.fx_monthly import classify_provenance
                meta = {"availability_basis": entry["availability_basis"], "source_url": entry["source_url"],
                        "raw_uri": build_sanitized_raw_uri(fam, entry["file_name"]),
                        "raw_sha256": release.raw_sha256 if release is not None else entry["raw_sha256"]}
                pr = _rows_of(parsed)
                sid = getattr(pr[0], "series_id", None) if pr else None
                cal_b = fx_cal_basis_by_series.get(sid)
                if cal_b is None and pr:
                    cal_b = getattr(pr[0], "basis", None)
                rec["provenance_tier"] = classify_provenance(cal_b, meta)
            except Exception:
                rec["provenance_tier"] = "n/a"
        status_override = None
        if err is None and fam in ("safe_conversion", "safe_crossborder"):
            rec["reconciliation_summary"], status_override, err = _safe_reconcile(parsed, entry)
        if err is None:
            rec["headline_check_summary"], err = _headline_check(entry, rows, _extract_metrics(parsed))
        if err is not None:
            rec["status"] = "FAIL"
            rec["blocked_or_error_code"] = err
            report["failed_records"].append({"status": "FAIL", "code": err, "scope": "artifact",
                                             "artifact_id": aid, "family": fam,
                                             "reason_summary": "artifact parse/reconciliation failed"})
        else:
            rec["status"] = status_override or "PASS"
        if not entry["redistribution_allowed"]:
            allowed_keys = {"artifact_id", "family", "redistribution_allowed", "byte_size", "raw_sha256",
                            "hash_unchanged", "period_coverage", "availability_basis", "provenance_tier",
                            "status", "blocked_or_error_code", "row_count", "unique_logical_key_count",
                            "status_distribution", "reconciliation_summary", "headline_check_summary"}
            rec = {k: rec.get(k) for k in allowed_keys}
        report["artifacts"].append(rec)
    all_releases = [rel for items in collected.values() for rel, _ in items if rel is not None]
    replay_as_of = as_of or (max(r.available_at for r in all_releases) if all_releases else _parse_iso_dt(loaded["manifest"]["generated_at"]))
    _publish_and_replay_families(collected, out_dir, _parse_iso_dt(loaded["manifest"]["generated_at"]), report,
                                  replay_as_of=replay_as_of)
    post = snapshot_file_digests(input_dir, [e for e in entries if e["artifact_id"] in pre_digests])
    changed = assert_origins_unchanged(pre_digests, post)
    report["hash_unchanged_all"] = all(changed.values()) if pre_digests else None
    for rec in report["artifacts"]:
        aid = rec["artifact_id"]
        if aid in changed:
            rec["hash_unchanged"] = changed[aid]
            if not changed[aid] and rec["status"] != "BLOCKED":
                rec["status"] = "FAIL"
                rec["blocked_or_error_code"] = "CALIB_ORIGIN_MUTATED"
                report["failed_records"].append({"status": "FAIL", "code": "CALIB_ORIGIN_MUTATED",
                                                 "scope": "artifact", "artifact_id": aid,
                                                 "family": rec["family"], "reason_summary": "原件后哈希变化"})
    supplied = {a["family"] for a in report["artifacts"]}
    for famrec in report["families"]:
        subs = famrec["subfamilies"]
        have = [s for s in subs if s in supplied]
        if not have:
            famrec["status"] = "UNVERIFIED"
        elif any(rec["status"] == "BLOCKED" for rec in report["artifacts"] if rec["family"] in have):
            famrec["status"] = "BLOCKED"
        elif (any(rec["status"] == "FAIL" for rec in report["artifacts"] if rec["family"] in have)
              or report.get("replay", {}).get(famrec["group"], {}).get("status") == "FAIL"):
            famrec["status"] = "FAIL"
        else:
            famrec["status"] = "PASS"
        famrec["rows"] = sum(rec.get("row_count", 0) for rec in report["artifacts"] if rec["family"] in have)
    if report["blocked_records"] or any(rec["status"] == "BLOCKED" for rec in report["artifacts"]) or not pre_digests:
        report["overall_status"] = "BLOCKED"
        report["exit_code"] = 2
    elif report["failed_records"] or any(rec["status"] == "FAIL" for rec in report["artifacts"]) or any(f["status"] == "FAIL" for f in report["families"]):
        report["overall_status"] = "FAIL"
        report["exit_code"] = 1
    else:
        report["overall_status"] = "PASS"
        report["exit_code"] = 0
    report["counts"] = {
        "provided": len(report["artifacts"]),
        "pass": sum(1 for a in report["artifacts"] if a["status"] in ("PASS", "PASS_WITH_EXPLAINED_ROUNDING")),
        "fail": sum(1 for a in report["artifacts"] if a["status"] == "FAIL"),
        "blocked": sum(1 for a in report["artifacts"] if a["status"] == "BLOCKED"),
        "failed": len(report.get("failed_records", [])),
        "unverified": sum(1 for f in report["families"] if f["status"] == "UNVERIFIED"),
    }
    _write_outputs(report, out_dir, js_out, md_out_p)
    return report


def render_summary_markdown(report: Mapping[str, Any]) -> str:
    lines = ["# D8 真实原件校准摘要", "", f"- 状态：**{report.get('overall_status')}**",
             f"- 输入：{'已提供' if report.get('input_provided') else '未提供'}",
             f"- 原件哈希零改动：{report.get('hash_unchanged_all')}", "",
             "## 五族结果", "", "| 族 | 状态 | 行数 |", "|---|---|---|"]
    for fam in report.get("families", []):
        status = fam["status"]
        label = "未验证" if status == "UNVERIFIED" else status
        lines.append(f"| {fam['group']} | {label} | {fam.get('rows', 0)} |")
    lines += ["", "## 阻塞记录", ""]
    for b in report.get("blocked_records", []):
        lines.append(f"- `{b.get('blocked_code')}`（{b.get('scope')}，{b.get('family') or '-'}）")
    if not report.get("blocked_records"):
        lines.append("- 无")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D8 离线真实原件校准执行器")
    parser.add_argument("--input-dir")
    parser.add_argument("--manifest")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--as-of")
    parser.add_argument("--json-out")
    parser.add_argument("--md-out")
    args = parser.parse_args(argv)
    input_text = args.input_dir or os.environ.get("RMB_FX_REAL_ORIGIN_DIR")
    manifest_text = args.manifest or os.environ.get("RMB_FX_REAL_ORIGIN_MANIFEST")
    in_dir = Path(input_text) if input_text else None
    mp = Path(manifest_text) if manifest_text else None
    parsed_as_of = None
    if args.as_of:
        try:
            parsed_as_of = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
            if parsed_as_of.tzinfo is None:
                return 2
        except ValueError:
            return 2
    try:
        report = run_calibration(
            in_dir, manifest_path=mp, output_dir=Path(args.output_dir), as_of=parsed_as_of,
            json_out=Path(args.json_out) if args.json_out else None,
            md_out=Path(args.md_out) if args.md_out else None,
        )
        return int(report.get("exit_code", 2))
    except OutputDirError:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
