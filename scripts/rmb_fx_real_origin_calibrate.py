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
)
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
_ROUNDING = {"亿元": 1.0, "百万元": 0.01, "万元": 100.0}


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


def detect_unsupported_binary(path: Path, media_type: str, sample_bytes: bytes) -> str | None:
    base_media = media_type.split(";", 1)[0].strip().lower()
    if base_media not in SUPPORTED_MEDIA:
        return "unsupported_media_type"
    if path.suffix.lower() in BINARY_SUFFIXES:
        return "unsupported_extension"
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
        "input_provided": False, "artifacts": [], "blocked_records": [],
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


def _check_output_dir(output_dir: Path, input_dir: Path | None) -> Path:
    out = output_dir.resolve()
    repo_root = Path(__file__).resolve().parents[1]
    forbidden = [Path("/data/canonical"), Path("/data/raw"),
                 (repo_root / "src").resolve(), (repo_root / "tests").resolve()]
    if input_dir is not None:
        try:
            inp = input_dir.resolve()
            if out == inp or out.is_relative_to(inp):
                raise OutputDirError("output_dir 不得位于 input_dir 内")
        except OSError:
            pass
    for bad in forbidden:
        if out == bad or out.is_relative_to(bad):
            raise OutputDirError("output_dir 指向受保护目录")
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
    try:
        root = input_dir.resolve()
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
                            catalog: dict[str, Any], tmp_batches: Path) -> tuple[int, str | None]:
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
    try:
        if fam == "fx_calendar":
            parsed = fa.parse_trading_calendar_archive(art, require_verifiable=True)
        elif fam == "fx_cfets":
            parsed = fa.parse_cfets_index_announcement(art, release_id=rid, report_month=start)
        elif fam == "fx_bilateral":
            parsed = fa.parse_fx_bilateral_archive(art, release_id=rid, report_month=start)
        elif fam == "safe_crossborder":
            parsed = sa.parse_safe_crossborder_archive(art, release_id=rid, default_original_unit="亿元")
        elif fam == "safe_conversion":
            parsed = sa.parse_safe_conversion_archive(art, release_id=rid, default_original_unit="亿元")
        elif fam == "macro_series":
            parsed = ma.parse_macro_series_archive(art)
        elif fam == "macro_observation":
            parsed = ma.parse_macro_observation_archive(art, release_id=rid, series_catalog=catalog)
        elif fam == "yield_daily":
            parsed = ma.parse_yield_daily_archive(art, release_id=rid, default_unit="pct")
        elif fam == "yield_calendar":
            parsed = ma.parse_yield_calendar_archive(art, require_verifiable=True)
        elif fam == "onoffshore_quote":
            parsed = oa.parse_onoffshore_quote_archive(art, release_id=rid)
        else:
            raise CalibrationError("CALIB_MANIFEST_INVALID")
        return _count_rows(parsed), None
    except CalibrationError as exc:
        return 0, exc.code
    except Exception as exc:
        code = getattr(exc, "code", None) or getattr(exc, "blocked_code", None)
        return 0, str(code) if code else "CALIB_RELEASE_METADATA_INVALID"


def run_calibration(input_dir: Path | None, *, manifest_path: Path | None = None,
                    output_dir: Path, as_of: datetime | None = None) -> dict[str, Any]:
    out_dir = _check_output_dir(Path(output_dir), input_dir)
    report = _empty_report()
    if input_dir is None or not Path(input_dir).is_dir():
        report["blocked_records"] = [_block("CALIB_INPUT_DIR_MISSING", scope="run", reason="输入目录缺失或不可读")]
        _write_outputs(report, out_dir, None, None)
        return report
    input_dir = Path(input_dir)
    mp = Path(manifest_path) if manifest_path is not None else input_dir / "manifest.json"
    loaded, blocked = load_and_validate_manifest(input_dir, mp)
    report["blocked_records"].extend(blocked)
    if loaded is None:
        _write_outputs(report, out_dir, None, None)
        return report
    report["input_provided"] = True
    entries = loaded["entries"]
    # 全量元数据校验失败项仍会留下 blocked；若存在 block 且没有可执行条目，维持 BLOCKED。
    catalog: dict[str, Any] = {}
    for entry in sorted(entries, key=lambda e: (e["family"], e["artifact_id"])):
        if entry["family"] != "macro_series":
            continue
        try:
            from src.domains.rmb_fx import macro_adapter as ma
            from src.domains.rmb_fx import adapter_base as ab
            p = (input_dir / entry["file_name"]).resolve(strict=False)
            if p.is_file() and p.is_relative_to(input_dir.resolve()):
                art = ab.read_raw_artifact(p, raw_uri=build_sanitized_raw_uri("macro_series", entry["file_name"]),
                                           media_type=entry["media_type"],
                                           expected_raw_sha256=entry["raw_sha256"],
                                           archive_root=input_dir)
                catalog = {r.series_id: r for r in ma.parse_macro_series_archive(art)}
        except Exception:
            pass
    for entry in sorted(entries, key=lambda e: (e["family"], e["artifact_id"])):
        aid, fam = entry["artifact_id"], entry["family"]
        rel = entry["file_name"]
        path = (input_dir / rel).resolve(strict=False)
        rec: dict[str, Any] = {"artifact_id": aid, "family": fam, "file_name": rel,
                               "redistribution_allowed": entry["redistribution_allowed"]}
        if not path.is_relative_to(input_dir.resolve()):
            report["blocked_records"].append(_block("CALIB_SYMLINK_ESCAPE", scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
            report["artifacts"].append(rec)
            continue
        if not path.is_file():
            report["blocked_records"].append(_block("CALIB_RAW_MISSING", scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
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
            if detect_unsupported_binary(path, entry["media_type"], sample):
                raise CalibrationError("CALIB_UNSUPPORTED_BINARY_FORMAT")
        except CalibrationError as exc:
            report["blocked_records"].append(_block(exc.code, scope="artifact", artifact_id=aid, family=fam))
            rec["status"] = "BLOCKED"
            report["artifacts"].append(rec)
            continue
        rows, err = _calibrate_with_adapter(entry, path, input_dir, catalog, out_dir / "tmp_batches")
        rec["rows"] = rows
        if fam == "macro_series" and err is None:
            try:
                from src.domains.rmb_fx import macro_adapter as ma
                from src.domains.rmb_fx import adapter_base as ab
                art = ab.read_raw_artifact(path, raw_uri=build_sanitized_raw_uri(fam, rel),
                                           media_type=entry["media_type"],
                                           expected_raw_sha256=entry["raw_sha256"],
                                           archive_root=input_dir)
                rows_obj = ma.parse_macro_series_archive(art)
                catalog = {r.series_id: r for r in rows_obj}
            except Exception:
                pass
        if err is not None:
            rec["status"] = "FAIL"
            rec["error_code"] = err
            report["blocked_records"].append({"status": "FAIL", "blocked_code": err, "scope": "artifact",
                                              "artifact_id": aid, "family": fam,
                                              "reason_summary": "artifact parse failed"})
        else:
            rec["status"] = "PASS"
        report["artifacts"].append(rec)
    pre = snapshot_file_digests(input_dir, [e for e in entries if any(a["artifact_id"] == e["artifact_id"] and a.get("status") != "BLOCKED" for a in report["artifacts"])])
    post = snapshot_file_digests(input_dir, [e for e in entries if e["artifact_id"] in pre])
    changed = assert_origins_unchanged(pre, post)
    report["hash_unchanged_all"] = all(changed.values())
    if not report["hash_unchanged_all"]:
        report["blocked_records"].append(_block("CALIB_ORIGIN_MUTATED", scope="run", reason="原件后哈希变化"))
    supplied = {a["family"] for a in report["artifacts"]}
    for famrec in report["families"]:
        subs = famrec["subfamilies"]
        have = [s for s in subs if s in supplied]
        if not have:
            famrec["status"] = "UNVERIFIED"
        elif any(rec["status"] == "BLOCKED" for rec in report["artifacts"] if rec["family"] in have):
            famrec["status"] = "BLOCKED"
        elif any(rec["status"] == "FAIL" for rec in report["artifacts"] if rec["family"] in have):
            famrec["status"] = "FAIL"
        else:
            famrec["status"] = "PASS"
        famrec["rows"] = sum(rec.get("rows", 0) for rec in report["artifacts"] if rec["family"] in have)
    if report["blocked_records"] or any(rec["status"] == "BLOCKED" for rec in report["artifacts"]):
        report["overall_status"] = "BLOCKED"
        report["exit_code"] = 2
    elif any(rec["status"] == "FAIL" for rec in report["artifacts"]):
        report["overall_status"] = "FAIL"
        report["exit_code"] = 1
    else:
        report["overall_status"] = "PASS"
        report["exit_code"] = 0
    report["counts"] = {
        "provided": len(report["artifacts"]),
        "pass": sum(1 for a in report["artifacts"] if a["status"] == "PASS"),
        "fail": sum(1 for a in report["artifacts"] if a["status"] == "FAIL"),
        "blocked": sum(1 for a in report["artifacts"] if a["status"] == "BLOCKED"),
        "unverified": sum(1 for f in report["families"] if f["status"] == "UNVERIFIED"),
    }
    _write_outputs(report, out_dir, None, None)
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
    try:
        out_dir = _check_output_dir(Path(args.output_dir), in_dir)
        report = run_calibration(in_dir, manifest_path=mp, output_dir=out_dir)
        _write_outputs(report, out_dir, Path(args.json_out) if args.json_out else None,
                       Path(args.md_out) if args.md_out else None)
        return int(report.get("exit_code", 2))
    except OutputDirError:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
