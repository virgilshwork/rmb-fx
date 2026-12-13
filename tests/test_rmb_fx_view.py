"""隔离 DuckDB 视图：显式批次集合 + 按时点选版 + 失败不留部分结果。"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    MacroObservation,
    ObservationStatus,
    Release,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.parquet_batch import (
    MANIFEST_NAME,
    BatchReadError,
    publish_parquet_batch,
)
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.view import BatchRef, ViewError, ViewStore, register_batches

CST = timezone(timedelta(hours=8))


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #
def _release(release_id, available_at, published_at=None, basis=AvailabilityBasis.VERIFIED_TIMESTAMP):
    return Release(
        release_id=release_id,
        source_url=f"https://example/{release_id}",
        source_vintage=release_id.split("_")[-1],
        source_timezone="Asia/Shanghai",
        availability_basis=basis,
        available_at=available_at,
        fetched_at=available_at + timedelta(hours=1),
        raw_uri=f"file://fixture/{release_id}.xlsx",
        raw_sha256=f"sha-{release_id}",
        published_date=available_at.date(),
        published_at=published_at if published_at is not None else available_at,
    )


def publish_release(out, rel, batch_id=None):
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id or f"rel-{rel.release_id}", dataset="core.release",
                  object_name="core.release", schema_version="v1", rows=[rel],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )


def publish_obs(out, rel_batch, release_id, value, status="reported",
                batch_id="obs-1", published_at=None):
    row = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id=release_id,
        status=ObservationStatus(status),
        source_locator="synthetic",
        value=value,
    )
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1", rows=[row],
                  published_at=published_at or datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out,
        release_batches=[rel_batch.path],
    )


def build_three_vintages(out: Path):
    """初值 / 修订 / 撤回各自独立批次；初值批次发布时间故意晚于其可用时点。"""
    v1 = publish_release(out, _release("rel_v1", datetime(2026, 11, 9, 9, 30, tzinfo=CST)))
    v2 = publish_release(out, _release("rel_v2", datetime(2026, 12, 9, 10, 0, tzinfo=CST)))
    v3 = publish_release(out, _release("rel_v3", datetime(2027, 1, 10, 10, 0, tzinfo=CST)))

    b1 = publish_obs(out, v1, "rel_v1", 2.3, batch_id="obs-initial",
                     published_at=datetime(2026, 11, 18, 9, 20, tzinfo=CST))  # ≠ available_at
    b2 = publish_obs(out, v2, "rel_v2", 2.4, batch_id="obs-revised",
                     published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST))
    b3 = publish_obs(out, v3, "rel_v3", None, status="withdrawn", batch_id="obs-withdrawn",
                     published_at=datetime(2027, 1, 11, 9, 0, tzinfo=CST))
    return [b1.path, b2.path, b3.path]


def build_bad_safe(out: Path) -> Path:
    """合法 SAFE 批次发布后，数据文件被追加一行引用未发布 release_id。"""
    ref = publish_release(out, _release("rel_safe", datetime(2026, 11, 17, 0, 0, tzinfo=CST)))
    row = SafeFxConversionMonthly(
        period_month=date(2026, 10, 1), item="total", scope=Scope.ALL, currency="all",
        release_id="rel_safe", settlement_mn=1816200.0, sale_mn=1446500.0,
        status=ObservationStatus.REPORTED, source_locator="synthetic",
    )
    man = publish_parquet_batch(
        BatchSpec(batch_id="safe-batch", dataset="safe.fx_conversion_monthly",
                  object_name="safe.fx_conversion_monthly", schema_version="v1", rows=[row],
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[ref.path],
    )
    data = Path(man.data_file)
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE t AS SELECT * FROM read_parquet(?)", [str(data)])
        con.execute(
            "INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ["2026-10-01", "total", "customer", "all", "rel_not_published",
             1.0, 1.0, "reported", "synthetic", None, None],
        )
        con.execute("COPY (SELECT * FROM t) TO ? (FORMAT PARQUET)", [str(data)])
    finally:
        con.close()

    import hashlib

    manifest_path = Path(man.path) / MANIFEST_NAME
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["data_sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
    payload["row_count"] = 2
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    return man.path


# --------------------------------------------------------------------------- #
# 1 · 多批次按时点选版
# --------------------------------------------------------------------------- #
def test_view_selects_by_available_at_across_three_batches(tmp_path):
    store = ViewStore()
    batches = build_three_vintages(tmp_path / "store")
    assert store.load(batches) == 3

    def pick(as_of: str):
        rows = store.select_as_of(datetime.fromisoformat(as_of))
        return rows[0] if rows else None

    assert pick("2026-11-01T00:00:00+08:00") is None, "首个可用时点之前不应有版本"

    first = pick("2026-11-10T00:00:00+08:00")
    assert first["value"] == 2.3 and first["release_id"] == "rel_v1"
    # 初值批次的 published_at 是 2026-11-18，若误用它，11-10 就不会有版本
    assert first["available_at_iso"] == "2026-11-09T09:30:00+08:00"

    revised = pick("2026-12-10T00:00:00+08:00")
    assert revised["value"] == 2.4 and revised["release_id"] == "rel_v2"

    late = pick("2027-01-20T00:00:00+08:00")
    assert late["status"] == "withdrawn"
    assert late["value"] is None, "撤回不得复活旧值"
    assert late["release_id"] == "rel_v3"


def test_view_rejects_naive_as_of(tmp_path):
    store = ViewStore()
    store.load(build_three_vintages(tmp_path / "store"))
    with pytest.raises(ValueError):
        store.select_as_of(datetime(2026, 12, 10, 0, 0))


# --------------------------------------------------------------------------- #
# 2 · 失败不暴露部分结果
# --------------------------------------------------------------------------- #
def test_failed_load_leaves_existing_view_untouched(tmp_path):
    out = tmp_path / "store"
    good_batches = build_three_vintages(out)
    store = ViewStore()
    assert store.load(good_batches[:2]) == 2

    before_counts = store.count()
    before_rows = store.select_as_of(datetime(2026, 12, 10, 0, 0, tzinfo=CST))

    bad_safe = build_bad_safe(out)
    with pytest.raises(BatchReadError) as exc:
        store.load([good_batches[0], bad_safe])
    assert exc.value.code == "RELEASE_COVERAGE_MISSING"

    # 库内既有结果完全不变
    assert store.count() == before_counts
    assert store.select_as_of(datetime(2026, 12, 10, 0, 0, tzinfo=CST)) == before_rows

    # 用 SQL 直接检查：没有 SAFE 对象行、没有坏批次残留
    safe_rows = store.conn.execute(
        "SELECT count(*) FROM obs WHERE object_name = 'safe.fx_conversion_monthly'"
    ).fetchone()[0]
    assert safe_rows == 0
    leaked = store.conn.execute(
        "SELECT count(*) FROM obs WHERE batch_id = 'safe-batch'"
    ).fetchone()[0]
    assert leaked == 0


def test_failed_load_on_empty_view_keeps_it_empty(tmp_path):
    out = tmp_path / "store"
    bad_safe = build_bad_safe(out)
    store = ViewStore()

    with pytest.raises(BatchReadError):
        store.load([bad_safe])

    assert store.count() == {"obs": 0, "release": 0}
    assert store.select_as_of(datetime(2027, 1, 1, tzinfo=CST)) == []


# --------------------------------------------------------------------------- #
# 3 · 显式批次集合登记
# --------------------------------------------------------------------------- #
def test_registry_records_identity_and_manifest_sha(tmp_path):
    out = tmp_path / "store"
    refs = register_batches(build_three_vintages(out))

    assert [r.batch_id for r in refs] == ["obs-initial", "obs-revised", "obs-withdrawn"]
    assert all(r.dataset == "macro.observation" for r in refs)
    assert all(len(r.manifest_sha256) == 64 for r in refs)

    store = ViewStore()
    dirs = build_three_vintages(tmp_path / "store2")
    refs2 = register_batches(dirs)
    assert store.load(refs2, batch_dirs=dirs) == 3
    assert store.registry == refs2


def test_tampered_manifest_after_registration_is_rejected(tmp_path):
    out = tmp_path / "store"
    dirs = build_three_vintages(out)
    refs = register_batches(dirs)

    manifest = Path(dirs[0]) / MANIFEST_NAME
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["published_at"] = "2026-12-10T10:00:00+08:00"  # 改了清单内容
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    store = ViewStore()
    with pytest.raises(ViewError) as exc:
        store.load(refs, batch_dirs=dirs)
    assert exc.value.code == "REGISTRY_MISMATCH"
    assert store.count() == {"obs": 0, "release": 0}


def test_batch_order_does_not_change_result(tmp_path):
    dirs = build_three_vintages(tmp_path / "store")

    forward = ViewStore()
    forward.load(dirs)
    backward = ViewStore()
    backward.load(list(reversed(dirs)))

    for as_of in ("2026-11-01T00:00:00+08:00", "2026-11-10T00:00:00+08:00",
                  "2026-12-10T00:00:00+08:00", "2027-01-20T00:00:00+08:00"):
        at = datetime.fromisoformat(as_of)
        assert forward.select_as_of(at) == backward.select_as_of(at)
    assert forward.count() == backward.count() == {"obs": 3, "release": 3}


# --------------------------------------------------------------------------- #
# 4 · 范围与合并冲突
# --------------------------------------------------------------------------- #
def build_good_safe(out: Path) -> Path:
    """完全合法的 SAFE 批次（不是坏批次）：用于范围错误。"""
    ref = publish_release(out, _release("rel_safe_ok", datetime(2026, 11, 17, 0, 0, tzinfo=CST)))
    row = SafeFxConversionMonthly(
        period_month=date(2026, 10, 1), item="total", scope=Scope.ALL, currency="all",
        release_id="rel_safe_ok", settlement_mn=1816200.0, sale_mn=1446500.0,
        status=ObservationStatus.REPORTED, source_locator="synthetic",
    )
    return publish_parquet_batch(
        BatchSpec(batch_id="safe-ok", dataset="safe.fx_conversion_monthly",
                  object_name="safe.fx_conversion_monthly", schema_version="v1", rows=[row],
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[ref.path],
    ).path


def test_legal_safe_batch_is_rejected_with_scope_error(tmp_path):
    out = tmp_path / "store"
    good_obs = build_three_vintages(out)
    safe_batch = build_good_safe(out)

    store = ViewStore()
    store.load(good_obs[:2])
    before = store.count()

    with pytest.raises(ViewError) as exc:
        store.load([good_obs[0], safe_batch])
    assert exc.value.code == "VIEW_SCOPE_UNSUPPORTED"
    assert "safe.fx_conversion_monthly" in exc.value.message
    assert store.count() == before


def build_conflicting_release(out: Path):
    """同一个 release_id 出现在两个批次里，内容不同。"""
    r_a = publish_release(out, _release("rel_dup", datetime(2026, 11, 9, 9, 30, tzinfo=CST)),
                          batch_id="rel-dup-a")
    b_a = publish_obs(out, r_a, "rel_dup", 2.3, batch_id="obs-dup-a")
    r_b = publish_release(out, _release("rel_dup", datetime(2026, 12, 9, 10, 0, tzinfo=CST)),
                          batch_id="rel-dup-b")
    b_b = publish_obs(out, r_b, "rel_dup", 2.4, batch_id="obs-dup-b")
    return b_a.path, b_b.path


def test_release_conflict_across_batches_rejects_whole_load(tmp_path):
    out = tmp_path / "store"
    stable = build_three_vintages(out)
    store = ViewStore()
    store.load(stable[:2])
    before_counts = store.count()
    before_rows = store.select_as_of(datetime(2026, 12, 10, tzinfo=CST))

    a, b = build_conflicting_release(out)
    with pytest.raises(ViewError) as exc:
        store.load([a, b])
    assert exc.value.code == "RELEASE_CONFLICT"
    assert "rel_dup" in exc.value.message

    assert store.count() == before_counts
    assert store.select_as_of(datetime(2026, 12, 10, tzinfo=CST)) == before_rows
    leaked = store.conn.execute(
        "SELECT count(*) FROM obs WHERE release_id = 'rel_dup'"
    ).fetchone()[0]
    assert leaked == 0


def test_identical_release_across_batches_is_deduped(tmp_path):
    """同一 release_id 内容一致：按批不去重、按 release 去重。"""
    out = tmp_path / "store"
    r = publish_release(out, _release("rel_shared", datetime(2026, 11, 9, 9, 30, tzinfo=CST)))
    b1 = publish_obs(out, r, "rel_shared", 2.3, batch_id="obs-s1")
    b2 = publish_obs(out, r, "rel_shared", 2.3, batch_id="obs-s2")  # 同引用、同行内容

    store = ViewStore()
    store.load([b1.path, b2.path])
    assert store.count() == {"obs": 1, "release": 1}


# --------------------------------------------------------------------------- #
# 6 · 冻结登记 JSON 复放
# --------------------------------------------------------------------------- #
def test_frozen_registry_json_replays_same_result(tmp_path):
    """用样例登记 JSON 重建 BatchRef，在新 ViewStore 中复放同一组三批次。"""
    out = tmp_path / "store"
    dirs = build_three_vintages(out)

    baseline = ViewStore()
    baseline.load(dirs)

    # 落一份冻结登记（样例 JSON），再从 JSON 重建 BatchRef —— 不用路径自动登记替代
    refs = register_batches(dirs)
    registry_path = tmp_path / "sample_batch_registry.json"
    registry_path.write_text(
        json.dumps(
            {
                "batch_set": "sample_three_vintages_20261210",
                "object_name": "macro.observation",
                "batches": [r.to_json() for r in refs],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )

    frozen = json.loads(registry_path.read_text(encoding="utf-8"))
    assert frozen["object_name"] == "macro.observation"
    rebuilt = tuple(BatchRef(**entry) for entry in frozen["batches"])
    assert rebuilt == refs

    replay = ViewStore()
    assert replay.load(rebuilt, batch_dirs=dirs) == 3
    assert replay.registry == rebuilt

    for as_of, expect in (
        ("2026-11-01T00:00:00+08:00", None),
        ("2026-11-10T00:00:00+08:00", ("rel_v1", "reported", 2.3)),
        ("2026-12-10T00:00:00+08:00", ("rel_v2", "reported", 2.4)),
        ("2027-01-20T00:00:00+08:00", ("rel_v3", "withdrawn", None)),
    ):
        at = datetime.fromisoformat(as_of)
        assert replay.select_as_of(at) == baseline.select_as_of(at), as_of
        rows = replay.select_as_of(at)
        if expect is None:
            assert rows == []
        else:
            assert (rows[0]["release_id"], rows[0]["status"], rows[0]["value"]) == expect


def test_registry_identity_mismatch_is_rejected(tmp_path):
    """错身份：把两个批次的 batch_id 互换，清单哈希仍对得上也应拒绝。"""
    out = tmp_path / "store"
    dirs = build_three_vintages(out)
    refs = register_batches(dirs)

    swapped = (
        BatchRef(refs[0].dataset, refs[1].batch_id, refs[0].manifest_sha256),
        BatchRef(refs[1].dataset, refs[0].batch_id, refs[1].manifest_sha256),
        refs[2],
    )
    store = ViewStore()
    with pytest.raises(ViewError) as exc:
        store.load(swapped, batch_dirs=dirs)
    assert exc.value.code == "REGISTRY_IDENTITY_MISMATCH"
    assert store.count() == {"obs": 0, "release": 0}


# --------------------------------------------------------------------------- #
# 7 · 同版本键不同载荷（正反序）
# --------------------------------------------------------------------------- #
def test_same_version_key_different_payload_rejected_in_both_orders(tmp_path):
    out = tmp_path / "store"
    r = publish_release(out, _release("rel_pk", datetime(2026, 11, 9, 9, 30, tzinfo=CST)))
    b1 = publish_obs(out, r, "rel_pk", 2.3, batch_id="obs-pk-1")
    b2 = publish_obs(out, r, "rel_pk", 9.9, batch_id="obs-pk-2")

    for order in ([b1.path, b2.path], [b2.path, b1.path]):
        store = ViewStore()
        with pytest.raises(ViewError) as exc:
            store.load(order)
        assert exc.value.code == "OBSERVATION_CONFLICT"
        assert "rel_pk" in exc.value.message
        assert store.count() == {"obs": 0, "release": 0}


# --------------------------------------------------------------------------- #
# 8 · 登记快照绑定提交（错身份 / 写后失败 / 提交后不访问清单）
# --------------------------------------------------------------------------- #
def test_registry_and_tables_unchanged_after_error_paths(tmp_path):
    out = tmp_path / "store"
    dirs = build_three_vintages(out)

    store = ViewStore()
    store.load(dirs)
    before_registry = store.registry
    before_counts = store.count()
    before_tables = store.table_names()
    before_rows = store.select_as_of(datetime(2026, 12, 10, tzinfo=CST))
    assert len(before_registry) == 3

    # 错身份：登记、表、查询结果都不得变
    swapped = (
        BatchRef(before_registry[0].dataset, before_registry[1].batch_id,
                 before_registry[0].manifest_sha256),
        BatchRef(before_registry[1].dataset, before_registry[0].batch_id,
                 before_registry[1].manifest_sha256),
        before_registry[2],
    )
    with pytest.raises(ViewError) as exc:
        store.load(swapped, batch_dirs=dirs)
    assert exc.value.code == "REGISTRY_IDENTITY_MISMATCH"
    assert store.registry == before_registry
    assert store.count() == before_counts
    assert store.table_names() == before_tables
    assert store.select_as_of(datetime(2026, 12, 10, tzinfo=CST)) == before_rows

    # 写后失败：登记同样不得变
    def boom():
        raise RuntimeError("写库之后、提交之前失败")

    with pytest.raises(RuntimeError):
        store.load(dirs, after_insert=boom)
    assert store.registry == before_registry
    assert store.count() == before_counts
    assert store.table_names() == before_tables
    assert store.select_as_of(datetime(2026, 12, 10, tzinfo=CST)) == before_rows


def test_success_path_does_not_read_manifests_after_writes(tmp_path, monkeypatch):
    import src.domains.rmb_fx.view as view_mod

    out = tmp_path / "store"
    dirs = build_three_vintages(out)
    refs = register_batches(dirs)

    calls: list[tuple[str, bool]] = []
    post_write = {"flag": False}
    orig_read, orig_sha = view_mod.read_manifest, view_mod._manifest_sha

    def wrapped_read(*args, **kwargs):
        calls.append(("read_manifest", post_write["flag"]))
        return orig_read(*args, **kwargs)

    def wrapped_sha(*args, **kwargs):
        calls.append(("_manifest_sha", post_write["flag"]))
        return orig_sha(*args, **kwargs)

    monkeypatch.setattr(view_mod, "read_manifest", wrapped_read)
    monkeypatch.setattr(view_mod, "_manifest_sha", wrapped_sha)

    def mark():
        post_write["flag"] = True  # 事务已开始、两表都已写入

    path_store = ViewStore()
    path_store.load(dirs, after_insert=mark)
    assert len(path_store.registry) == 3
    assert [c for c in calls if c[1]] == [], "提交阶段仍在读清单/算哈希（路径输入）"

    calls.clear()
    post_write["flag"] = False
    ref_store = ViewStore()
    ref_store.load(refs, batch_dirs=dirs, after_insert=mark)
    assert ref_store.registry == refs
    assert [c for c in calls if c[1]] == [], "提交阶段仍在读清单/算哈希（登记输入）"

    # 提交后再查，也不触发清单访问
    calls.clear()
    ref_store.select_as_of(datetime(2026, 12, 10, tzinfo=CST))
    ref_store.count()
    assert calls == []


# --------------------------------------------------------------------------- #
# 5 · 事务内回滚（事务已开始、已有写入之后失败）
# --------------------------------------------------------------------------- #
def test_failure_after_writes_rolls_back_without_temp_tables(tmp_path):
    out = tmp_path / "store"
    dirs = build_three_vintages(out)

    store = ViewStore()
    store.load(dirs[:2])
    before_counts = store.count()
    before_tables = store.table_names()
    before_rows = store.select_as_of(datetime(2026, 12, 10, tzinfo=CST))
    assert before_tables == ["obs", "release"]

    def boom():
        raise RuntimeError("模拟写库之后、提交之前失败")

    with pytest.raises(RuntimeError):
        store.load(dirs, after_insert=boom)

    # 旧结果不变
    assert store.count() == before_counts
    assert store.select_as_of(datetime(2026, 12, 10, tzinfo=CST)) == before_rows
    # 无临时表残留
    assert store.table_names() == ["obs", "release"]
    # 撤回批次没有漏进库
    leaked = store.conn.execute(
        "SELECT count(*) FROM obs WHERE batch_id = 'obs-withdrawn'"
    ).fetchone()[0]
    assert leaked == 0

    # 回滚之后仍可正常加载
    assert store.load(dirs) == 3
    assert store.table_names() == ["obs", "release"]
