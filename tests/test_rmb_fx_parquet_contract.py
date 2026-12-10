"""清单必须约束实际 schema，且正式入口只读已提交批次（门禁 1 / 门禁 2）。"""

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from src.domains.rmb_fx import parquet_batch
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
    read_macro_observations,
    read_manifest,
    read_rows,
)
from src.domains.rmb_fx.publish import BatchSpec, PublishError

CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)


def release_row(release_id="rel_safe_202610") -> Release:
    return Release(
        release_id=release_id,
        source_url="https://example/fixture",
        source_vintage="v1",
        source_timezone="Asia/Shanghai",
        availability_basis=AvailabilityBasis.VERIFIED_DATE_ONLY,
        published_date=date(2026, 11, 16),
        published_at=None,
        available_at=datetime(2026, 11, 17, 0, 0, tzinfo=CST),
        fetched_at=datetime(2026, 11, 18, 9, 12, tzinfo=CST),
        raw_uri="file://fixture/x.xlsx",
        raw_sha256="sha-fixture",
    )


def publish_release(out, rows=None, batch_id="rel-1"):
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=rows or [release_row()],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )


def conversion(scope=Scope.ALL, settlement=1816200.0, sale=1446500.0, release_id="rel_safe_202610"):
    return SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=scope,
        currency="all",
        release_id=release_id,
        settlement_mn=settlement,
        sale_mn=sale,
        status=ObservationStatus.REPORTED,
        source_locator="synthetic",
    )


def spec(rows=None, batch_id="b1", dataset="safe.fx_conversion_monthly",
         object_name="safe.fx_conversion_monthly", schema_version="v1"):
    return BatchSpec(
        batch_id=batch_id,
        dataset=dataset,
        object_name=object_name,
        schema_version=schema_version,
        rows=rows if rows is not None else [conversion()],
        published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST),
    )


def publish_safe(out, rows=None, batch_id="b1"):
    ref = publish_release(out)
    return publish_parquet_batch(spec(rows, batch_id=batch_id), out, release_batches=[ref.path])


def macro_obs(release_id="rel_safe_202610"):
    return MacroObservation(
        series_id="cn_cpi_yoy", period_start=OCT, period_end=date(2026, 10, 31),
        release_id=release_id, status=ObservationStatus.REPORTED,
        source_locator="synthetic", value=2.3,
    )


def publish_macro(out, batch_id="m1"):
    ref = publish_release(out)
    return publish_parquet_batch(
        spec([macro_obs()], batch_id=batch_id, dataset="macro.observation",
             object_name="macro.observation"),
        out, release_batches=[ref.path],
    )


def _rewrite_data(path: Path, select_sql: str, ddl: str) -> str:
    con = duckdb.connect()
    try:
        con.execute(ddl)
        target = str(path).replace("'", "''")
        con.execute(f"COPY ({select_sql}) TO '{target}' (FORMAT PARQUET)")
    finally:
        con.close()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _patch_manifest(batch: Path, **changes) -> None:
    payload = json.loads((batch / MANIFEST_NAME).read_text(encoding="utf-8"))
    payload.update(changes)
    (batch / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")


# --------------------------------------------------------------------------- #
# 门禁 1 · 清单声明必须约束实际 schema
# --------------------------------------------------------------------------- #
def test_unknown_schema_version_rejected_on_publish(tmp_path):
    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(spec(schema_version="v9"), tmp_path / "b")
    assert exc.value.code == "UNKNOWN_SCHEMA_VERSION"
    assert not list(tmp_path.rglob("*.parquet"))


def test_unknown_object_rejected_on_publish(tmp_path):
    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(spec(object_name="safe.unknown_table"), tmp_path / "b")
    assert exc.value.code == "UNSUPPORTED_OBJECT"


def test_unknown_schema_version_rejected_on_read(tmp_path):
    man = publish_safe(tmp_path / "b")
    _patch_manifest(man.path, schema_version="v9")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "UNKNOWN_SCHEMA_VERSION"
    with pytest.raises(BatchReadError):
        read_rows(man.path)


def test_object_mismatch_rejected_on_read(tmp_path):
    man = publish_safe(tmp_path / "b")
    _patch_manifest(man.path, object_name="macro.observation")  # 版本合法，但对象不符

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "SCHEMA_COLUMN_MISMATCH"


def test_missing_column_rejected_even_if_hash_and_rows_match(tmp_path):
    man = publish_safe(tmp_path / "b")
    data = Path(man.data_file)
    sha = _rewrite_data(
        data,
        "SELECT period_month, item, scope, currency, release_id, settlement_mn, sale_mn, "
        "status, source_locator, original_unit FROM batch",  # 少了 conversion_basis
        f"CREATE TABLE batch AS SELECT * FROM read_parquet('{str(data).replace(chr(39), chr(39) * 2)}')",
    )
    _patch_manifest(man.path, data_sha256=sha, row_count=1)

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "SCHEMA_COLUMN_MISMATCH"


def test_wrong_column_type_rejected_even_if_hash_and_rows_match(tmp_path):
    man = publish_safe(tmp_path / "b")
    data = Path(man.data_file)
    sha = _rewrite_data(
        data,
        "SELECT period_month, item, scope, currency, release_id, "
        "CAST(settlement_mn AS VARCHAR) AS settlement_mn, sale_mn, status, "
        "source_locator, original_unit, conversion_basis FROM batch",
        f"CREATE TABLE batch AS SELECT * FROM read_parquet('{str(data).replace(chr(39), chr(39) * 2)}')",
    )
    _patch_manifest(man.path, data_sha256=sha, row_count=1)

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "SCHEMA_TYPE_MISMATCH"


def test_read_macro_observations_requires_macro_batch(tmp_path):
    man = publish_safe(tmp_path / "b")
    with pytest.raises(BatchReadError) as exc:
        read_macro_observations(man.path)
    assert exc.value.code == "OBJECT_MISMATCH"


def test_macro_batch_still_reads_after_contract_gate(tmp_path):
    man = publish_macro(tmp_path / "m")
    back = read_macro_observations(man.path)
    assert len(back) == 1
    assert back[0].value == 2.3 and back[0].series_id == "cn_cpi_yoy"


# --------------------------------------------------------------------------- #
# 门禁 2 · 只让下游读到已提交批次
# --------------------------------------------------------------------------- #
def test_staging_dir_is_rejected_by_formal_entry(tmp_path):
    man = publish_safe(tmp_path / "b")
    staging = tmp_path / "b" / f"{parquet_batch.STAGING_PREFIX}deadbeef"
    staging.mkdir()
    for name in (MANIFEST_NAME, "rows.parquet"):
        (staging / name).write_bytes((man.path / name).read_bytes())

    with pytest.raises(BatchReadError) as exc:
        read_manifest(staging)
    assert exc.value.code == "BATCH_NOT_COMMITTED"


def test_symlinked_data_file_escaping_batch_dir_is_rejected(tmp_path):
    man = publish_safe(tmp_path / "b")
    outside = tmp_path / "outside.parquet"
    outside.write_bytes(Path(man.data_file).read_bytes())
    Path(man.data_file).unlink()
    Path(man.data_file).symlink_to(outside)

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "MANIFEST_INVALID"


def test_rename_failure_keeps_old_batch_and_hides_new_one(tmp_path, monkeypatch):
    """注入式故障模拟：只验证清理与可见性，不代表断电恢复能力。"""
    out = tmp_path / "batches"
    ref = publish_release(out)
    old = publish_parquet_batch(spec(batch_id="batch-old"), out, release_batches=[ref.path])
    old_sha = read_manifest(old.path).data_sha256

    def boom(_src, _dst):
        raise OSError("模拟改名失败")

    monkeypatch.setattr(parquet_batch, "_atomic_replace", boom)
    with pytest.raises(OSError):
        publish_parquet_batch(spec([conversion(Scope.CUSTOMER, 1.0, 1.0)], batch_id="batch-new"),
                              out, release_batches=[ref.path])
    monkeypatch.undo()

    assert not (out / "safe.fx_conversion_monthly" / "batch-new").exists()
    assert not [p for p in out.iterdir() if p.name.startswith(parquet_batch.STAGING_PREFIX)]

    assert read_manifest(old.path).data_sha256 == old_sha
    assert len(read_rows(old.path)) == 1


def test_committed_batch_survives_failed_sibling_batch(tmp_path):
    out = tmp_path / "batches"
    ref = publish_release(out)
    old = publish_parquet_batch(spec(batch_id="batch-old"), out, release_batches=[ref.path])

    with pytest.raises(PublishError):  # 重复 batch_id 被拒
        publish_parquet_batch(spec([conversion(Scope.CUSTOMER, 1.0, 1.0)], batch_id="batch-old"),
                              out, release_batches=[ref.path])

    assert read_manifest(old.path).row_count == 1
    assert [p["scope"] for p in read_rows(old.path)] == ["all"]
