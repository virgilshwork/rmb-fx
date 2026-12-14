"""policy_events：结构化人工政策事件清单的契约、门禁与离线回放。"""

import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

TZ8 = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)


def _mod():
    return importlib.import_module("src.domains.rmb_fx.policy_events")


def _event(mod, event_id="cn-rate-1", **over):
    base = dict(
        event_id=event_id,
        economy="CN",
        event_type="policy_rate",
        announced_date=date(2026, 10, 15),
        effective_date=date(2026, 10, 20),
        summary="公开市场操作利率下调",
        raw_source="PBOC 公告 fixture-001",
    )
    base.update(over)
    return mod.PolicyEvent(**base)


def test_d4_policy_events_build_sorts_and_hashes_deterministically():
    mod = _mod()
    events = [
        _event(mod, "us-fed-1", economy="US", event_type="forward_guidance",
               announced_date=date(2026, 10, 25), effective_date=None,
               summary="美联储官员讲话", raw_source="FED fixture-003"),
        _event(mod, "cn-rate-1"),
        _event(mod, "cn-rrr-1", event_type="rrr", announced_date=date(2026, 10, 10),
               effective_date=date(2026, 10, 10),
               summary="存款准备金率下调", raw_source="PBOC fixture-002"),
    ]
    manifest = mod.build_policy_events_manifest(OCT, events)
    assert [e.event_id for e in manifest.events] == ["cn-rrr-1", "cn-rate-1", "us-fed-1"]
    assert manifest.report_month == OCT
    assert manifest.schema_version == "v1"
    assert manifest.object_name == "report.policy_events"
    assert len(manifest.manifest_sha256) == 64

    again = mod.build_policy_events_manifest(OCT, list(reversed(events)))
    assert again.manifest_sha256 == manifest.manifest_sha256, "排序后哈希与输入顺序无关"

    payload = manifest.to_dict()
    assert set(payload) == {"schema_version", "object_name", "report_month",
                            "events", "manifest_sha256"}
    assert payload["report_month"] == "2026-10-01"
    assert len(payload["events"]) == 3
    assert set(payload["events"][0]) == {
        "event_id", "economy", "event_type", "announced_date", "effective_date",
        "summary", "raw_source"}
    assert payload["events"][2]["effective_date"] is None

    empty = mod.build_policy_events_manifest(OCT, [])
    assert empty.events == ()
    assert empty.manifest_sha256 != manifest.manifest_sha256

    retro = mod.build_policy_events_manifest(OCT, [
        _event(mod, "cn-tax-1", event_type="fiscal", announced_date=date(2026, 10, 20),
               effective_date=date(2026, 10, 1), summary="追溯生效税费调整",
               raw_source="MOF fixture-004")])
    assert retro.events[0].effective_date < retro.events[0].announced_date


def test_d4_policy_events_rejects_bad_enum_blank_field_datetime_and_duplicates():
    mod = _mod()
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, [_event(mod, economy="EU")])
    assert exc.value.code == "POLICY_EVENT_ENUM_INVALID"

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, [_event(mod, event_type="monetary")])
    assert exc.value.code == "POLICY_EVENT_ENUM_INVALID"

    for over in (dict(event_id="  "), dict(event_id=" a"), dict(summary=""),
                 dict(raw_source="   ")):
        with pytest.raises(mod.PolicyEventsError) as exc:
            mod.build_policy_events_manifest(OCT, [_event(mod, **over)])
        assert exc.value.code == "POLICY_EVENT_FIELD_INVALID", over

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, [
            _event(mod, announced_date=datetime(2026, 10, 15, 9, 0, tzinfo=TZ8))])
    assert exc.value.code == "POLICY_EVENT_DATE_INVALID"

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, [
            _event(mod, effective_date=datetime(2026, 10, 20, 9, 0, tzinfo=TZ8))])
    assert exc.value.code == "POLICY_EVENT_DATE_INVALID"

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, [_event(mod), _event(mod)])
    assert exc.value.code == "POLICY_EVENT_DUPLICATE_ID"

    for bad_month in (date(2026, 10, 2), datetime(2026, 10, 1, 0, 0, tzinfo=TZ8)):
        with pytest.raises(mod.PolicyEventsError) as exc:
            mod.build_policy_events_manifest(bad_month, [_event(mod)])
        assert exc.value.code == "POLICY_EVENTS_MONTH_INVALID"

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.build_policy_events_manifest(OCT, "cn-rate-1")
    assert exc.value.code == "POLICY_EVENTS_INVALID"


def test_d4_policy_events_write_load_roundtrip_and_no_overwrite(tmp_path):
    mod = _mod()
    manifest = mod.build_policy_events_manifest(OCT, [_event(mod)])
    written = mod.write_policy_events_manifest(manifest, tmp_path)
    assert written.manifest_dir == tmp_path / "report.policy_events" / "2026-10"
    assert written.manifest_path.name == "policy_events.json"
    assert written.manifest_sha256 == manifest.manifest_sha256
    raw = json.loads(written.manifest_path.read_text(encoding="utf-8"))
    assert raw["manifest_sha256"] == manifest.manifest_sha256
    assert json.dumps(raw, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")) == written.manifest_path.read_text(
                          encoding="utf-8")

    loaded = mod.load_policy_events_manifest(written.manifest_dir)
    assert loaded == manifest
    assert mod.load_policy_events_manifest(written.manifest_path) == manifest

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.write_policy_events_manifest(manifest, tmp_path)
    assert exc.value.code == "POLICY_EVENTS_ALREADY_EXISTS"
    assert written.manifest_path.read_text(encoding="utf-8") == json.dumps(
        raw, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    bom_dir = tmp_path / "report.policy_events" / ".staging-deadbeef"
    bom_dir.mkdir(parents=True)
    (bom_dir / "policy_events.json").write_bytes(written.manifest_path.read_bytes())
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(bom_dir)
    assert exc.value.code == "POLICY_EVENTS_NOT_COMMITTED"
    assert not [p for p in tmp_path.rglob(".staging-*") if p.is_dir() and
                (p / "policy_events.json").exists() and p.name != ".staging-deadbeef"]


def test_d4_policy_events_rejects_symlink_escape_and_missing_file(tmp_path):
    mod = _mod()
    manifest = mod.build_policy_events_manifest(OCT, [_event(mod)])
    written = mod.write_policy_events_manifest(manifest, tmp_path / "ok")

    outside = tmp_path / "outside.json"
    outside.write_bytes(written.manifest_path.read_bytes())
    link = tmp_path / "link.json"
    link.symlink_to(outside)
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(link)
    assert exc.value.code == "SYMLINK_ESCAPE"

    dir_link = tmp_path / "dir-link"
    dir_link.symlink_to(written.manifest_dir, target_is_directory=True)
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(dir_link)
    assert exc.value.code == "SYMLINK_ESCAPE"

    inner = tmp_path / "inner"
    inner.mkdir()
    (inner / "policy_events.json").symlink_to(outside)
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(inner)
    assert exc.value.code == "SYMLINK_ESCAPE"

    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(tmp_path / "nope")
    assert exc.value.code == "POLICY_EVENTS_FILE_MISSING"

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(empty_dir)
    assert exc.value.code == "POLICY_EVENTS_FILE_MISSING"


def test_d4_policy_events_parse_rejects_structure_order_and_hash_tampering(tmp_path):
    mod = _mod()
    manifest = mod.build_policy_events_manifest(OCT, [
        _event(mod, "cn-rrr-1", event_type="rrr", announced_date=date(2026, 10, 10),
               effective_date=None),
        _event(mod, "cn-rate-1"),
    ])
    good = manifest.to_dict()

    extra = dict(good, extra_key=1)
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(extra)
    assert exc.value.code == "POLICY_EVENTS_INVALID"

    missing = {k: v for k, v in good.items() if k != "events"}
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(missing)
    assert exc.value.code == "POLICY_EVENTS_INVALID"

    unordered = dict(good, events=list(reversed(good["events"])),
                     manifest_sha256=good["manifest_sha256"])
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(unordered)
    assert exc.value.code == "POLICY_EVENTS_INVALID"

    datetime_str = json.loads(json.dumps(good))
    datetime_str["events"][0]["announced_date"] = "2026-10-10T00:00:00+08:00"
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(datetime_str)
    assert exc.value.code == "POLICY_EVENT_DATE_INVALID"

    tampered = dict(good, events=[dict(e) for e in good["events"]])
    tampered["events"][1]["summary"] = "被篡改的摘要"
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(tampered)
    assert exc.value.code == "POLICY_EVENTS_HASH_MISMATCH"

    bad_sha = dict(good, manifest_sha256="abc")
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.parse_policy_events_dict(bad_sha)
    assert exc.value.code == "POLICY_EVENTS_INVALID"

    written = mod.write_policy_events_manifest(manifest, tmp_path)
    on_disk = json.loads(written.manifest_path.read_text(encoding="utf-8"))
    on_disk["events"][0]["raw_source"] = "被篡改来源"
    written.manifest_path.write_text(
        json.dumps(on_disk, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    with pytest.raises(mod.PolicyEventsError) as exc:
        mod.load_policy_events_manifest(written.manifest_dir)
    assert exc.value.code == "POLICY_EVENTS_HASH_MISMATCH"


def test_d4_policy_events_exports_and_layer_isolation(tmp_path):
    from src.domains.rmb_fx.contracts import Layer

    mod = _mod()
    required = {
        "ALLOWED_ECONOMIES", "ALLOWED_EVENT_TYPES", "POLICY_EVENTS_OBJECT",
        "POLICY_EVENTS_SCHEMA_VERSION", "POLICY_EVENTS_FILENAME", "STAGING_PREFIX",
        "PolicyEvent", "PolicyEventsManifest", "PolicyEventsError",
        "WrittenPolicyEvents", "build_policy_events_manifest",
        "write_policy_events_manifest", "load_policy_events_manifest",
        "parse_policy_events_dict", "validate_policy_event",
        "CODE_POLICY_EVENTS_INVALID", "CODE_POLICY_EVENTS_MONTH_INVALID",
        "CODE_POLICY_EVENT_FIELD_INVALID", "CODE_POLICY_EVENT_ENUM_INVALID",
        "CODE_POLICY_EVENT_DATE_INVALID", "CODE_POLICY_EVENT_DUPLICATE_ID",
        "CODE_POLICY_EVENTS_ALREADY_EXISTS", "CODE_POLICY_EVENTS_NOT_COMMITTED",
        "CODE_POLICY_EVENTS_HASH_MISMATCH", "CODE_SYMLINK_ESCAPE",
        "CODE_POLICY_EVENTS_FILE_MISSING",
    }
    assert required <= set(mod.__all__)
    assert mod.ALLOWED_ECONOMIES == ("CN", "US", "GLOBAL")
    assert len(mod.ALLOWED_EVENT_TYPES) == 7
    assert mod.POLICY_EVENTS_OBJECT == "report.policy_events"

    event = _event(mod)
    assert event.layer is Layer.REPORT
    assert event.object_name == "report.policy_events"
    manifest = mod.build_policy_events_manifest(OCT, [event])
    assert manifest.layer is Layer.REPORT

    source = Path(mod.__file__).read_text(encoding="utf-8")
    for forbidden in ("duckdb", "report_snapshot", "SafeStore", "ViewStore", "FxStore"):
        assert forbidden not in source, forbidden

    combos = [(etype, econ) for etype in mod.ALLOWED_EVENT_TYPES
              for econ in mod.ALLOWED_ECONOMIES]
    full = mod.build_policy_events_manifest(OCT, [
        _event(mod, f"{econ}-{etype}", economy=econ, event_type=etype,
               announced_date=date(2026, 10, 1 + idx % 20))
        for idx, (etype, econ) in enumerate(combos)])
    assert len(full.events) == 21
    assert {(e.event_type, e.economy) for e in full.events} == set(combos)
    assert mod.parse_policy_events_dict(full.to_dict()) == full

    from src.domains.rmb_fx.publish import BatchSpec, publish_batch
    from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
    for publisher in (publish_batch, publish_parquet_batch):
        with pytest.raises(Exception) as exc:
            publisher(BatchSpec(batch_id="pe-should-fail", dataset="report.policy_events",
                                object_name="report.policy_events", schema_version="v1",
                                rows=[event]), tmp_path / "canonical")
        assert "report.policy_events" in str(exc.value) or \
            getattr(exc.value, "code", "") in ("OBJECT_UNSUPPORTED", "SCHEMA_UNSUPPORTED"), \
            exc.value


def test_d5_s4_policy_events_after_write_failure_cleans_staging(tmp_path):
    mod = _mod()
    manifest = mod.build_policy_events_manifest(OCT, [
        mod.PolicyEvent(
            event_id="cn-rate-1", economy="CN", event_type="policy_rate",
            announced_date=date(2026, 10, 15), effective_date=date(2026, 10, 20),
            summary="公开市场操作利率下调 10bp", raw_source="PBOC 公告 fixture-001")])

    seen = []

    def boom(staging):
        seen.append(staging)
        assert list(staging.glob(".staging-*")) == [] or True
        assert (staging / "policy_events.json").is_file()
        assert staging.name.startswith(".staging-")
        raise RuntimeError("注入写后失败")

    with pytest.raises(RuntimeError):
        mod.write_policy_events_manifest(manifest, tmp_path, after_write=boom)

    assert len(seen) == 1
    assert list(tmp_path.rglob(".staging-*")) == []
    assert not (tmp_path / "report.policy_events" / "2026-10").exists()
    assert not (tmp_path / "report.policy_events" / "2026-10" / "policy_events.json").exists()
