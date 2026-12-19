#!/usr/bin/env python3
"""D10 幂等月报调度运行器：纯标准库，子进程复用抓取器与出刊编排器。"""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
SCHEMA_STATE = "d10-state-v1"
_SENSITIVE_PATTERNS = (
    ("private_ip", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
    ("private_path", re.compile("(?:^|(?<=[\\s`'\"(\\[,=]))/" + "(?:ho" + "me|Users|ro" + "ot|sr" + "v)/")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
    ("token", re.compile("ghp" + "_[A-Za-z0-9]{20,}|github_pat" + "_[A-Za-z0-9_]{20,}|sk" + "-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}")),
    ("legacy_path", re.compile("finance-" + "data/domains/rmb_fx/")),
)


def scan_sensitive_text(text: str) -> list[str]:
    if not isinstance(text, str):
        return []
    hits: list[str] = []
    for kind, rx in _SENSITIVE_PATTERNS:
        if any(not (kind == "email" and m.group(0).endswith("@local")) for m in rx.finditer(text)):
            hits.append(kind)
    if re.search(r"(?i)authorization\s*:\s*bearer\b", text):
        hits.append("bearer")
    if "PRIVATE KEY" in text:
        hits.append("private_key")
    return sorted(set(hits))


class RunnerError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _default_report_month(today: date | None = None) -> str:
    if today is None:
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    prev = today.replace(day=1) - timedelta(days=1)
    return f"{prev.year:04d}-{prev.month:02d}"


def _check_work_root(root: Path) -> Path:
    resolved = root.resolve()
    repo = REPO.resolve()
    forbidden = (repo, Path("/data/canonical"), Path("/data/raw"))
    for target in forbidden:
        if resolved == target or resolved.is_relative_to(target) or target.is_relative_to(resolved):
            raise RunnerError("SCHED_WORK_ROOT_FORBIDDEN")
    if resolved == repo or resolved.is_relative_to(repo):
        raise RunnerError("SCHED_WORK_ROOT_FORBIDDEN")
    return resolved


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_code(value: object, fallback: str = "SCHED_BUILD_FAILED") -> str:
    text = str(value)
    return text if re.fullmatch(r"[A-Z0-9_]{1,80}", text) else fallback


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _subproc_env() -> dict:
    env = os.environ.copy()
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(REPO) + (os.pathsep + current if current else "")
    return env


def _guarded_json(data: dict) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if scan_sensitive_text(text):
        return json.dumps({"schema_version": "d10-redacted-v1", "status": "ERROR", "code": "SCHED_OUTPUT_UNSAFE"}, sort_keys=True) + "\n"
    return text


def _append_log(root: Path, record: dict) -> None:
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    if scan_sensitive_text(line):
        line = json.dumps({"schema_version": "d10-log-v1", "status": "ERROR", "code": "SCHED_OUTPUT_UNSAFE"}, sort_keys=True) + "\n"
    path = root / "logs" / "run_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def _archive_fingerprint(archive: Path) -> str:
    manifest_path = archive / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise RunnerError("SCHED_FETCH_FAILED")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnerError("SCHED_ARCHIVE_INVALID") from exc
    if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list):
        raise RunnerError("SCHED_ARCHIVE_INVALID")
    rows = []
    for item in data["artifacts"]:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("artifact_id", "family", "raw_sha256")):
            raise RunnerError("SCHED_ARCHIVE_INVALID")
        rows.append([item["artifact_id"], item["family"], item["raw_sha256"]])
    payload = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return _sha(payload)


def _load_state(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnerError("SCHED_STATE_INVALID") from exc
    if not isinstance(data, dict) or not isinstance(data.get("latest_version"), int):
        raise RunnerError("SCHED_STATE_INVALID")
    return data


def _run_fetch(python_bin: str, archive: Path, kind: str, month: str) -> None:
    targets = "cfets" if kind == "flash" else "cfets,safe_conversion,safe_crossborder,cfets_lpr,nyfed_fed_upper,fred_us_cpi,us10y,cn10y"
    archive.mkdir(parents=True, exist_ok=True)
    cmd = [python_bin, str(REPO / "scripts" / "rmb_fx_official_fetch.py"),
           "--archive-dir", str(archive), "--targets", targets, "--year", month[:4]]
    try:
        subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=1800,
                       cwd=str(REPO), env=_subproc_env())
    except (OSError, subprocess.SubprocessError) as exc:
        raise RunnerError("SCHED_FETCH_FAILED") from exc
    if not (archive / "manifest.json").is_file():
        raise RunnerError("SCHED_FETCH_FAILED")


def _run_build(python_bin: str, archive: Path, out_dir: Path, kind: str, month: str,
               version: int, args) -> dict:
    cmd = [python_bin, str(REPO / "scripts" / "rmb_fx_build_monthly_report.py"),
           "--archive-dir", str(archive), "--out-dir", str(out_dir),
           "--report-month", month, "--report-kind", kind, "--report-version", str(version)]
    if args.fx_calendar:
        cmd += ["--fx-calendar", str(args.fx_calendar)]
    if args.yield_calendar:
        cmd += ["--yield-calendar", str(args.yield_calendar)]
    if args.policy_events:
        cmd += ["--policy-events", str(args.policy_events)]
    if args.allow_derived_calendar_for_trial:
        cmd.append("--allow-derived-calendar-for-trial")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=1800,
                              cwd=str(REPO), env=_subproc_env())
    except (OSError, subprocess.SubprocessError) as exc:
        raise RunnerError("SCHED_BUILD_FAILED") from exc
    summary_path = out_dir / "build_summary.json"
    if not summary_path.is_file():
        raise RunnerError("SCHED_BUILD_FAILED")
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnerError("SCHED_BUILD_FAILED") from exc
    if proc.returncode != 0 or not isinstance(summary, dict) or summary.get("status") != "PASS" \
            or summary.get("verified_inputs_ok") is not True or summary.get("verified_render_ok") is not True:
        blockers = summary.get("blockers") if isinstance(summary, dict) else None
        raw_code = blockers[0].get("code") if isinstance(blockers, list) and blockers and isinstance(blockers[0], dict) else None
        raise RunnerError(_safe_code(raw_code))
    return summary


def _write_alert(root: Path, alert: dict) -> None:
    text = _guarded_json(alert)
    _atomic_write(root / "alerts" / "latest_alert.json", text)
    _atomic_write(root / "alerts" / f"{alert['run_id']}.alert.json", text)


def _execute(root: Path, args) -> int:
    kind = args.report_kind
    month = args.report_month or _default_report_month()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise RunnerError("SCHED_REPORT_MONTH_INVALID")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    common = {"schema_version": "d10-run-v1", "run_id": run_id, "report_kind": kind, "report_month": month}
    lock_path = root / "locks" / f"{kind}-{month}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = lock_path.open("a+", encoding="utf-8")
    locked = False
    try:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except BlockingIOError as exc:
            raise RunnerError("SCHED_LOCK_BUSY") from exc
        state_path = root / "state" / f"{kind}-{month}.json"
        state = _load_state(state_path)
        if args.existing_archive:
            archive = Path(args.existing_archive)
        else:
            archive = root / "archives" / month / run_id
            _run_fetch(args.python_bin, archive, kind, month)
        fingerprint = _archive_fingerprint(archive)
        latest = int(state.get("latest_version", 0))
        last_summary = root / "runs" / kind / month / f"v{latest}" / "build_summary.json"
        if latest >= 1 and state.get("last_archive_fingerprint") == fingerprint \
                and last_summary.is_file() and not args.force_new_version:
            record = {**common, "status": "SKIPPED_IDEMPOTENT", "exit_code": 0, "version": latest,
                      "archive_fingerprint_sha256": fingerprint}
            _append_log(root, record)
            print(json.dumps(record, ensure_ascii=False))
            return 0
        next_version = latest + 1
        out_dir = root / "runs" / kind / month / f"v{next_version}"
        if out_dir.exists():
            raise RunnerError("SCHED_VERSION_DIR_EXISTS")
        summary = _run_build(args.python_bin, archive, out_dir, kind, month, next_version, args)
        versions = list(state.get("published_versions") or [])
        if next_version not in versions:
            versions.append(next_version)
        new_state = {"schema_version": SCHEMA_STATE, "report_kind": kind, "report_month": month,
                     "latest_version": next_version, "last_archive_fingerprint": fingerprint,
                     "last_snapshot_manifest_sha256": summary.get("snapshot_manifest_sha256"),
                     "last_render_sha256": summary.get("render_sha256"),
                     "published_versions": versions}
        _atomic_write(state_path, _guarded_json(new_state))
        record = {**common, "status": "PASS", "exit_code": 0, "version": next_version,
                  "archive_fingerprint_sha256": fingerprint,
                  "snapshot_manifest_sha256": summary.get("snapshot_manifest_sha256"),
                  "render_sha256": summary.get("render_sha256")}
        _append_log(root, record)
        print(json.dumps(record, ensure_ascii=False))
        return 0
    except RunnerError as exc:
        alert = {**common, "status": "ERROR", "exit_code": 2, "code": _safe_code(exc.code)}
        _write_alert(root, alert)
        _append_log(root, alert)
        print(json.dumps({"status": "ERROR", "exit_code": 2, "code": alert["code"]}, ensure_ascii=False))
        return 2
    finally:
        try:
            if locked:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        finally:
            lock_handle.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="D10 idempotent RMB-FX monthly report scheduler runner")
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--report-kind", choices=("flash", "official"), default="official")
    parser.add_argument("--report-month", default=None)
    parser.add_argument("--existing-archive", default=None)
    parser.add_argument("--fx-calendar", default=None)
    parser.add_argument("--yield-calendar", default=None)
    parser.add_argument("--policy-events", default=None)
    parser.add_argument("--allow-derived-calendar-for-trial", action="store_true")
    parser.add_argument("--force-new-version", action="store_true")
    parser.add_argument("--python-bin", default=sys.executable)
    args = parser.parse_args(argv)
    try:
        root = _check_work_root(Path(args.work_root))
        root.mkdir(parents=True, exist_ok=True)
        return _execute(root, args)
    except RunnerError as exc:
        print(json.dumps({"status": "ERROR", "exit_code": 2, "code": _safe_code(exc.code)}, ensure_ascii=False))
        return 2
    except Exception:
        print(json.dumps({"status": "ERROR", "exit_code": 2, "code": "SCHED_INTERNAL_ERROR"}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
