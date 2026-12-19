import ast
import fcntl
import hashlib
import importlib.util
import json
from datetime import date
from pathlib import Path

from tests.test_rmb_fx_monthly_report_pipeline import _archive

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "rmb_fx_schedule_runner.py"


def _mod():
    spec = importlib.util.spec_from_file_location("rmb_fx_schedule_runner_t", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(mod, work_root, archive, kind="official", extra=()):
    return mod.main(["--work-root", str(work_root), "--existing-archive", str(archive),
                     "--report-month", "2026-10", "--report-kind", kind, "--allow-derived-calendar-for-trial", *extra])


def _log_lines(work_root):
    return [json.loads(line) for line in (work_root / "logs" / "run_log.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def _tree_digest(path):
    h = hashlib.sha256()
    for item in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(str(item.relative_to(path)).encode()); h.update(item.read_bytes())
    return h.hexdigest()


def test_d10_static_ast_and_templates_redaction():
    tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
    forbidden = {"httpx", "urllib", "urllib.request", "http.client", "socket", "requests", "aiohttp"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(a.name not in forbidden and a.name.split(".")[0] not in forbidden for a in node.names)
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module not in forbidden and node.module.split(".")[0] not in forbidden
        if isinstance(node, ast.Attribute):
            assert node.attr != "select_as_of"
    from tests.test_rmb_fx_spec_traceability import check_redaction
    paths = [RUNNER, *sorted((ROOT / "deploy" / "systemd").glob("*")), ROOT / "docs" / "ops" / "d10_production_runbook.md"]
    for path in paths:
        assert path.is_file() and check_redaction(path.read_text(encoding="utf-8")) == [], str(path)
    assert len(list((ROOT / "deploy" / "systemd").glob("*"))) == 4


def test_d10_work_root_guard_and_default_month():
    mod = _mod()
    assert mod._default_report_month(date(2027, 1, 5)) == "2026-12"
    for bad in (ROOT, ROOT / "scripts", Path("/data/canonical"), Path("/data/raw")):
        assert mod.main(["--work-root", str(bad)]) == 2


def test_d10_first_run_v1_success(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    assert _run(mod, work, archive) == 0
    state = json.loads((work / "state" / "official-2026-10.json").read_text(encoding="utf-8"))
    assert state["latest_version"] == 1 and state["published_versions"] == [1]
    assert (work / "runs" / "official" / "2026-10" / "v1" / "build_summary.json").is_file()
    assert (work / "runs" / "official" / "2026-10" / "v1" / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").is_file()
    logs = _log_lines(work)
    assert len(logs) == 1 and logs[0]["status"] == "PASS" and logs[0]["version"] == 1
    assert not (work / "alerts" / "latest_alert.json").exists()


def test_d10_same_fingerprint_skips_idempotently(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    assert _run(mod, work, archive) == 0 and _run(mod, work, archive) == 0
    logs = _log_lines(work)
    assert len(logs) == 2 and logs[1]["status"] == "SKIPPED_IDEMPOTENT" and logs[1]["version"] == 1
    assert not (work / "runs" / "official" / "2026-10" / "v2").exists()
    assert json.loads((work / "state" / "official-2026-10.json").read_text(encoding="utf-8"))["latest_version"] == 1


def test_d10_revised_archive_creates_v2_without_touching_v1(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    assert _run(mod, work, archive) == 0
    v1 = work / "runs" / "official" / "2026-10" / "v1"; before = _tree_digest(v1)
    cf = archive / "cfets" / "rmbidx_history_2026.json"
    obj = json.loads(cf.read_text(encoding="utf-8")); body = json.dumps(obj, ensure_ascii=False, indent=1).encode()
    cf.write_bytes(body)
    manifest = archive / "manifest.json"; data = json.loads(manifest.read_text(encoding="utf-8"))
    for art in data["artifacts"]:
        if art["family"] == "fx_cfets":
            art.update({"byte_size": len(body), "raw_sha256": hashlib.sha256(body).hexdigest()})
    manifest.write_text(json.dumps(data), encoding="utf-8")
    assert _run(mod, work, archive) == 0
    state = json.loads((work / "state" / "official-2026-10.json").read_text(encoding="utf-8"))
    assert state["latest_version"] == 2 and state["published_versions"] == [1, 2]
    assert (work / "runs" / "official" / "2026-10" / "v2" / "build_summary.json").is_file()
    assert _tree_digest(v1) == before


def test_d10_lock_busy_fails_closed(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    lock = work / "locks" / "official-2026-10.lock"; lock.parent.mkdir(parents=True)
    with lock.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert _run(mod, work, archive) == 2
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    alert = json.loads((work / "alerts" / "latest_alert.json").read_text(encoding="utf-8"))
    assert alert["code"] == "SCHED_LOCK_BUSY" and alert["exit_code"] == 2
    assert _log_lines(work)[-1]["status"] == "ERROR"


def test_d10_build_failure_leaves_state_and_alerts_redacted(tmp_path):
    from tests.test_rmb_fx_spec_traceability import check_redaction
    mod = _mod(); archive = _archive(tmp_path, with_safe=False); work = tmp_path / "work"
    assert _run(mod, work, archive) == 2
    assert not (work / "state" / "official-2026-10.json").exists()
    alert_text = (work / "alerts" / "latest_alert.json").read_text(encoding="utf-8")
    log_text = (work / "logs" / "run_log.jsonl").read_text(encoding="utf-8")
    assert "BUILD_SAFE_MISSING" in alert_text
    assert check_redaction(alert_text) == [] and check_redaction(log_text) == []
    assert "Traceback" not in alert_text + log_text and str(tmp_path) not in alert_text + log_text


def test_d10_runs_without_pythonpath_from_non_repo_cwd(tmp_path, monkeypatch):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.chdir(tmp_path)
    assert _run(mod, work, archive) == 0
    state = json.loads((work / "state" / "official-2026-10.json").read_text(encoding="utf-8"))
    assert state["latest_version"] == 1
    assert (work / "runs" / "official" / "2026-10" / "v1" / "rendered" / "report.render" / "official" / "2026-10" / "v1" / "report.md").is_file()


def test_d10_force_new_version_keeps_v1_unchanged(tmp_path):
    mod = _mod(); archive = _archive(tmp_path); work = tmp_path / "work"
    assert _run(mod, work, archive) == 0
    v1 = work / "runs" / "official" / "2026-10" / "v1"; before = _tree_digest(v1)
    assert _run(mod, work, archive, extra=("--force-new-version",)) == 0
    state = json.loads((work / "state" / "official-2026-10.json").read_text(encoding="utf-8"))
    assert state["latest_version"] == 2 and state["published_versions"] == [1, 2]
    assert (work / "runs" / "official" / "2026-10" / "v2" / "build_summary.json").is_file()
    assert _tree_digest(v1) == before


def test_d11_official_fetch_targets_include_new_sources(tmp_path, monkeypatch):
    mod = _mod(); captured = {}
    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        (Path(cmd[cmd.index("--archive-dir") + 1]) / "manifest.json").write_text("{}", encoding="utf-8")
        return type("P", (), {"returncode": 0})()
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    mod._run_fetch("python3", tmp_path / "arch", "official", "2026-11")
    targets = captured["cmd"][captured["cmd"].index("--targets") + 1].split(",")
    for name in ("cfets", "safe_conversion", "safe_crossborder", "cfets_lpr", "nyfed_fed_upper", "fred_us_cpi", "us10y", "cn10y"):
        assert name in targets
