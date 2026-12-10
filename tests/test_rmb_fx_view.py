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
from src.domains.rmb_fx.view import ViewStore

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


def publish_release(out, rel):
    return publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rel.release_id}", dataset="core.release",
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
