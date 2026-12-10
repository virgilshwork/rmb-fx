"""清单必须约束实际 schema，且正式入口只读已提交批次（门禁 1 / 门禁 2）。"""

import json
import os
from datetime import date
from pathlib import Path

import duckdb
import pytest

from src.domains.rmb_fx import parquet_batch
from src.domains.rmb_fx.contracts import (
    MacroObservation,
    ObservationStatus,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.parquet_batch import (
    BatchReadError,
    MANIFEST_NAME,
    publish_parquet_batch,
    read_macro_observations,
    read_manifest,
    read_rows,
)
from src.domains.rmb_fx.publish import BatchSpec, PublishError

OCT = date(2026, 10, 1)


def conversion(scope=Scope.ALL, settlement=1816200.0, sale=1446500.0):
    return SafeFxConversionMonthly(
        period_month=OCT,
        item="total",
        scope=scope,
        currency="all",
        release_id="rel_safe_202610",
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
    )


def macro(row_dict):
    return MacroObservation(
        series_id=row_dict["series_id"],
        period_start=date.fromisoformat(row_dict["period_start"]),
        period_end=date.fromisoformat(row_dict["period_end"]),
        release_id=row_dict["release_id"],
        status=ObservationStatus(row_dict["status"]),
        source_locator=row_dict["source_locator"],
        value=row_dict["value"],
    )


def _rewrite_data(path: Path, select_sql: str, ddl: str) -> str:
    """用指定 DDL/数据重写 Parquet（模拟被改过的数据文件），返回新 sha256。"""
    con = duckdb.connect()
    try:
        con.execute(ddl)
        target = str(path).replace("'", "''")
        con.execute(f"COPY ({select_sql}) TO '{target}' (FORMAT PARQUET)")
    finally:
        con.close()
    import hashlib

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
    man = publish_parquet_batch(spec(), tmp_path / "b")
    _patch_manifest(man.path, schema_version="v9")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "UNKNOWN_SCHEMA_VERSION"
    with pytest.raises(BatchReadError):
        read_rows(man.path)


def test_object_mismatch_rejected_on_read(tmp_path):
    man = publish_parquet_batch(spec(), tmp_path / "b")
    _patch_manifest(man.path, object_name="macro.observation")  # 版本合法，但对象不符

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "SCHEMA_COLUMN_MISMATCH"


def test_missing_column_rejected_even_if_hash_and_rows_match(tmp_path):
    man = publish_parquet_batch(spec(), tmp_path / "b")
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
    man = publish_parquet_batch(spec(), tmp_path / "b")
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
    man = publish_parquet_batch(spec(), tmp_path / "b")  # SAFE 批次，不是宏观观测
    with pytest.raises(BatchReadError) as exc:
        read_macro_observations(man.path)
    assert exc.value.code == "OBJECT_MISMATCH"


def test_macro_batch_still_reads_after_contract_gate(tmp_path):
    row = macro({"series_id": "cn_cpi_yoy", "period_start": "2026-10-01", "period_end": "2026-10-31",
                 "release_id": "rel_cpi_v1", "status": "reported", "source_locator": "synthetic", "value": 2.3})
    man = publish_parquet_batch(
        spec([row], batch_id="m1", dataset="macro.observation", object_name="macro.observation"),
        tmp_path / "m",
    )
    back = read_macro_observations(man.path)
    assert len(back) == 1
    assert back[0].value == 2.3 and back[0].series_id == "cn_cpi_yoy"


# --------------------------------------------------------------------------- #
# 门禁 2 · 只让下游读到已提交批次
# --------------------------------------------------------------------------- #
def test_staging_dir_is_rejected_by_formal_entry(tmp_path):
    man = publish_parquet_batch(spec(), tmp_path / "b")
    staging = tmp_path / "b" / f"{parquet_batch.STAGING_PREFIX}deadbeef"
    staging.mkdir()
    for name in (MANIFEST_NAME, "rows.parquet"):
        (staging / name).write_bytes((man.path / name).read_bytes())

    with pytest.raises(BatchReadError) as exc:
        read_manifest(staging)
    assert exc.value.code == "BATCH_NOT_COMMITTED"


def test_symlinked_data_file_escaping_batch_dir_is_rejected(tmp_path):
    man = publish_parquet_batch(spec(), tmp_path / "b")
    outside = tmp_path / "outside.parquet"
    outside.write_bytes(Path(man.data_file).read_bytes())
    Path(man.data_file).unlink()
    Path(man.data_file).symlink_to(outside)

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "MANIFEST_INVALID"


def test_rename_failure_keeps_old_batch_and_hides_new_one(tmp_path, monkeypatch):
    """模拟"清单已写、改名失败"：新批次对正式入口不可见，旧批次不变。

    这是注入式故障模拟，只验证清理与可见性，不代表断电/掉电恢复能力。
    """
    out = tmp_path / "batches"
    old = publish_parquet_batch(spec(batch_id="batch-old"), out)
    old_sha = read_manifest(old.path).data_sha256

    def boom(_src, _dst):
        raise OSError("模拟改名失败")

    monkeypatch.setattr(parquet_batch, "_atomic_replace", boom)
    with pytest.raises(OSError):
        publish_parquet_batch(spec([conversion(Scope.CUSTOMER, 1.0, 1.0)], batch_id="batch-new"), out)
    monkeypatch.undo()

    assert not (out / "safe.fx_conversion_monthly" / "batch-new").exists()
    assert not [p for p in out.iterdir() if p.name.startswith(parquet_batch.STAGING_PREFIX)]

    assert read_manifest(old.path).data_sha256 == old_sha
    assert len(read_rows(old.path)) == 1


def test_committed_batch_survives_failed_sibling_batch(tmp_path):
    out = tmp_path / "batches"
    old = publish_parquet_batch(spec(batch_id="batch-old"), out)

    with pytest.raises(PublishError):  # 重复 batch_id 被拒
        publish_parquet_batch(spec([conversion(Scope.CUSTOMER, 1.0, 1.0)], batch_id="batch-old"), out)

    assert read_manifest(old.path).row_count == 1
    assert [p["scope"] for p in read_rows(old.path)] == ["all"]
