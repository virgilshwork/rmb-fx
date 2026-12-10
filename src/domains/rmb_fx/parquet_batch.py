"""Parquet 批次发布与按清单读取（本轮唯一新增能力）。

约定：
- 正式发布格式只有 Parquet；JSONL 仅保留在 publish.py 里作为测试候选格式。
- 下游唯一读取入口是批次目录里的 manifest.json：它记录 schema_version、
  对象名、数据文件路径、行数与 SHA-256。
- 清单不仅要"能读出来"，还要能**约束实际内容**：读取端按 object_name +
  schema_version 核对 Parquet 的列名与列类型，任一不符即拒读，
  即使哈希与行数都对。读取端不扫描目录、不回退 JSONL、不读暂存目录。
- 先写数据文件 → 回读校验行数 → 计算 SHA-256 → 写清单 → 原子改名；
  任一步失败，已发布的其它批次不受影响，本次不留任何可读产物。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import types
import typing
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, Sequence

import duckdb

from src.domains.rmb_fx.contracts import MacroObservation, ObservationStatus
from src.domains.rmb_fx.gates import check_business_key_unique
from src.domains.rmb_fx.publish import ROW_GATES, BatchSpec, PublishError

MANIFEST_NAME = "manifest.json"
DATA_NAME = "rows.parquet"
FORMAT = "parquet"
STAGING_PREFIX = ".staging-"


# --------------------------------------------------------------------------- #
# 允许的列契约：object_name → schema_version → 列名 → SQL 类型
# 这是读取端的白名单；清单里声明什么，实际 Parquet 就必须是什么。
# --------------------------------------------------------------------------- #
SCHEMAS: Mapping[str, Mapping[str, Mapping[str, str]]] = {
    "macro.observation": {
        "v1": {
            "series_id": "VARCHAR",
            "period_start": "DATE",
            "period_end": "DATE",
            "release_id": "VARCHAR",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "value": "DOUBLE",
            "observation_date": "DATE",
        },
    },
    "safe.crossborder_monthly": {
        "v1": {
            "period_month": "DATE",
            "item": "VARCHAR",
            "currency": "VARCHAR",
            "scope": "VARCHAR",
            "release_id": "VARCHAR",
            "income_mn": "DOUBLE",
            "expenditure_mn": "DOUBLE",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "original_unit": "VARCHAR",
            "conversion_basis": "VARCHAR",
        },
    },
    "safe.fx_conversion_monthly": {
        "v1": {
            "period_month": "DATE",
            "item": "VARCHAR",
            "scope": "VARCHAR",
            "currency": "VARCHAR",
            "release_id": "VARCHAR",
            "settlement_mn": "DOUBLE",
            "sale_mn": "DOUBLE",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "original_unit": "VARCHAR",
            "conversion_basis": "VARCHAR",
        },
    },
    "fx.price_month_end": {
        "v1": {
            "series_id": "VARCHAR",
            "report_month": "DATE",
            "release_id": "VARCHAR",
            "instrument_kind": "VARCHAR",
            "observed_date": "DATE",
            "value": "DOUBLE",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "quote_direction": "VARCHAR",
            "time_basis": "VARCHAR",
            "official_mom_pct": "DOUBLE",
        },
    },
}


def declared_schema(object_name: str, schema_version: str) -> Mapping[str, str] | None:
    return SCHEMAS.get(object_name, {}).get(schema_version)


class BatchReadError(Exception):
    """读取端错误。code 稳定可断言。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParquetManifest:
    batch_id: str
    dataset: str
    object_name: str
    schema_version: str
    row_count: int
    data_file: str
    data_sha256: str
    published_at: datetime
    business_keys: tuple[str, ...]
    path: Path


# --------------------------------------------------------------------------- #
# 类型映射
# --------------------------------------------------------------------------- #
_SCALAR_SQL = {
    str: "VARCHAR",
    float: "DOUBLE",
    int: "BIGINT",
    bool: "BOOLEAN",
    date: "DATE",
    datetime: "TIMESTAMP",
}


def _sql_type(annotation: Any) -> str:
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        annotation = args[0] if args else str
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return "VARCHAR"
    return _SCALAR_SQL.get(annotation, "VARCHAR")


def _columns(row: Any) -> tuple[list[str], list[str]]:
    hints = typing.get_type_hints(type(row))
    names = list(hints.keys())
    return names, [_sql_type(hints[n]) for n in names]


def _cell(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _write_parquet(path: Path, rows: Sequence[Any]) -> None:
    names, sql_types = _columns(rows[0])
    cols = ", ".join(f'"{n}" {t}' for n, t in zip(names, sql_types))
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE batch ({cols})")
        placeholders = ", ".join(["?"] * len(names))
        con.executemany(
            f"INSERT INTO batch VALUES ({placeholders})",
            [[_cell(getattr(r, n)) for n in names] for r in rows],
        )
        target = str(path).replace("'", "''")
        con.execute(f"COPY batch TO '{target}' (FORMAT PARQUET)")
    finally:
        con.close()


def _read_parquet_rows(path: Path) -> list[dict]:
    con = duckdb.connect()
    try:
        cur = con.execute("SELECT * FROM read_parquet(?)", [str(path)])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, rec)) for rec in cur.fetchall()]
    finally:
        con.close()


def _parquet_schema(path: Path) -> dict[str, str]:
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet(?))",
            [str(path)],
        ).fetchall()
        return {name: str(typ).upper() for name, typ in rows}
    finally:
        con.close()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_replace(src: Path, dst: Path) -> None:
    """提交动作：原子改名。单独成函数便于故障注入测试。"""
    os.replace(src, dst)


# --------------------------------------------------------------------------- #
# 发布
# --------------------------------------------------------------------------- #
def publish_parquet_batch(spec: BatchSpec, out_dir: str | Path) -> ParquetManifest:
    """按顺序校验并发布一个 Parquet 批次；失败不留清单。"""
    rows = list(spec.rows)
    if not rows:
        raise PublishError("EMPTY_BATCH", "批次没有任何行")

    # 0 · 声明必须落在允许的列契约里
    expected = declared_schema(spec.object_name, spec.schema_version)
    if expected is None:
        if spec.object_name not in SCHEMAS:
            raise PublishError("UNSUPPORTED_OBJECT", f"{spec.object_name} 不在列契约白名单内")
        raise PublishError(
            "UNKNOWN_SCHEMA_VERSION",
            f"{spec.object_name} 未登记 schema_version={spec.schema_version!r}",
        )

    out = Path(out_dir)

    # 1 · 行级校验（复用已验收门禁）
    gate = ROW_GATES.get(spec.object_name)
    if gate is None:
        raise PublishError("UNSUPPORTED_OBJECT", f"{spec.object_name} 没有行级门禁")
    for row in rows:
        owner = getattr(row, "object_name", type(row).__name__)
        if owner != spec.object_name:
            raise PublishError("OBJECT_MISMATCH", f"批次声明 {spec.object_name}，但行属于 {owner}")
        gate(row)

    # 2 · 业务键
    keys = [row.business_key() for row in rows]

    # 3 · 唯一性（复用已验收检查）
    check_business_key_unique(rows)

    # 3.5 · 实际行的列名/类型必须等于声明契约
    names, sql_types = _columns(rows[0])
    actual = dict(zip(names, sql_types))
    if list(actual.items()) != list(expected.items()):
        raise PublishError(
            "SCHEMA_MISMATCH",
            f"实际列 {names}/{sql_types} 与 {spec.object_name}@{spec.schema_version} 契约不一致",
        )

    # 4 · 发布
    final_dir = out / spec.dataset / spec.batch_id
    if final_dir.exists():
        raise PublishError("BATCH_EXISTS", f"批次目录已存在: {final_dir}")

    published_at = spec.published_at or datetime.now(timezone.utc)
    staging = out / f"{STAGING_PREFIX}{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        data_path = staging / DATA_NAME
        _write_parquet(data_path, rows)

        back = _read_parquet_rows(data_path)
        if len(back) != len(rows):
            raise PublishError("ROW_COUNT_MISMATCH", f"写入行数 {len(rows)}，回读 {len(back)}")
        digest = _sha256(data_path)

        manifest_payload = {
            "batch_id": spec.batch_id,
            "dataset": spec.dataset,
            "object_name": spec.object_name,
            "schema_version": spec.schema_version,
            "format": FORMAT,
            "row_count": len(rows),
            "data_file": DATA_NAME,
            "data_sha256": digest,
            "published_at": published_at.isoformat(),
            "business_keys": [repr(k) for k in keys],
            "note": "parquet batch candidate; manifest is the only read entry",
        }
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )

        final_dir.parent.mkdir(parents=True, exist_ok=True)
        _atomic_replace(staging, final_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return ParquetManifest(
        batch_id=spec.batch_id,
        dataset=spec.dataset,
        object_name=spec.object_name,
        schema_version=spec.schema_version,
        row_count=len(rows),
        data_file=str(final_dir / DATA_NAME),
        data_sha256=digest,
        published_at=published_at,
        business_keys=tuple(repr(k) for k in keys),
        path=final_dir,
    )


# --------------------------------------------------------------------------- #
# 读取（唯一入口 = 清单）
# --------------------------------------------------------------------------- #
def _load_manifest(batch_dir: Path) -> dict:
    if any(part.startswith(STAGING_PREFIX) for part in batch_dir.parts):
        raise BatchReadError(
            "BATCH_NOT_COMMITTED",
            f"{batch_dir} 是暂存目录（{STAGING_PREFIX}*），未被提交，正式入口不读",
        )
    path = batch_dir / MANIFEST_NAME
    if not path.is_file():
        raise BatchReadError("MANIFEST_MISSING", f"{batch_dir} 没有批次清单")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("format") != FORMAT:
        raise BatchReadError(
            "MANIFEST_FORMAT_MISMATCH",
            f"清单 format={payload.get('format')!r}，本入口只读 {FORMAT}（不回退其它格式）",
        )
    return payload


def _check_declared(payload: dict) -> Mapping[str, str]:
    object_name = payload.get("object_name")
    schema_version = payload.get("schema_version")
    if object_name not in SCHEMAS:
        raise BatchReadError("UNSUPPORTED_OBJECT", f"清单 object_name={object_name!r} 不在列契约白名单内")
    expected = declared_schema(object_name, schema_version)
    if expected is None:
        raise BatchReadError(
            "UNKNOWN_SCHEMA_VERSION",
            f"{object_name} 未登记 schema_version={schema_version!r}",
        )
    return expected


def read_manifest(batch_dir: str | Path) -> ParquetManifest:
    """校验清单、路径、内容完整性与列契约后返回清单对象。"""
    base = Path(batch_dir)
    payload = _load_manifest(base)

    # 1 · 声明必须落在允许的列契约里（先于读文件，开销小）
    expected = _check_declared(payload)

    # 2 · 数据文件必须是批次目录内的真实文件（拒绝符号链接外逃与路径越界）
    name = payload.get("data_file")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise BatchReadError("MANIFEST_INVALID", f"清单 data_file 非法: {name!r}")

    data_path = base / name
    if not data_path.is_file():
        raise BatchReadError("DATA_FILE_MISSING", f"清单指向的数据文件不存在: {data_path}")

    resolved_base = base.resolve()
    resolved_data = data_path.resolve()
    if resolved_data.parent != resolved_base:
        raise BatchReadError(
            "MANIFEST_INVALID",
            f"数据文件解析后位于 {resolved_data.parent}，不在批次目录 {resolved_base} 内",
        )
    if any(part.startswith(STAGING_PREFIX) for part in resolved_base.parts):
        raise BatchReadError("BATCH_NOT_COMMITTED", f"{resolved_base} 是暂存目录，未被提交")

    # 3 · 内容完整性
    digest = _sha256(resolved_data)
    if digest != payload.get("data_sha256"):
        raise BatchReadError(
            "DATA_SHA_MISMATCH",
            f"SHA-256 不匹配（清单 {payload.get('data_sha256')} / 实际 {digest}）",
        )

    rows = _read_parquet_rows(resolved_data)
    if len(rows) != payload.get("row_count"):
        raise BatchReadError(
            "ROW_COUNT_MISMATCH",
            f"清单行数 {payload.get('row_count')} / 实际 {len(rows)}",
        )

    # 4 · 实际列名与列类型必须等于声明契约（哈希与行数都对也要拦）
    actual = _parquet_schema(resolved_data)
    if list(actual.keys()) != list(expected.keys()):
        raise BatchReadError(
            "SCHEMA_COLUMN_MISMATCH",
            f"实际列 {list(actual.keys())} 与契约 {list(expected.keys())} 不一致",
        )
    bad_types = {k: (actual[k], expected[k]) for k in expected if actual[k] != expected[k]}
    if bad_types:
        raise BatchReadError("SCHEMA_TYPE_MISMATCH", f"列类型不符: {bad_types}")

    return ParquetManifest(
        batch_id=payload["batch_id"],
        dataset=payload["dataset"],
        object_name=payload["object_name"],
        schema_version=payload["schema_version"],
        row_count=payload["row_count"],
        data_file=str(resolved_data),
        data_sha256=digest,
        published_at=datetime.fromisoformat(payload["published_at"]),
        business_keys=tuple(payload.get("business_keys") or ()),
        path=base,
    )


def read_rows(batch_dir: str | Path) -> list[dict]:
    manifest = read_manifest(batch_dir)
    return _read_parquet_rows(Path(manifest.data_file))


def read_macro_observations(batch_dir: str | Path) -> list[MacroObservation]:
    """把 macro.observation 批次读回为契约对象；先确认批次确实是宏观观测。"""
    manifest = read_manifest(batch_dir)
    if manifest.object_name != "macro.observation":
        raise BatchReadError(
            "OBJECT_MISMATCH",
            f"批次 object_name={manifest.object_name!r}，不是 macro.observation",
        )
    out: list[MacroObservation] = []
    for row in _read_parquet_rows(Path(manifest.data_file)):
        out.append(
            MacroObservation(
                series_id=row["series_id"],
                period_start=row["period_start"],
                period_end=row["period_end"],
                release_id=row["release_id"],
                status=ObservationStatus(row["status"]),
                source_locator=row["source_locator"],
                value=row["value"],
                observation_date=row.get("observation_date"),
            )
        )
    return out


__all__ = [
    "BatchReadError",
    "ParquetManifest",
    "SCHEMAS",
    "DATA_NAME",
    "MANIFEST_NAME",
    "declared_schema",
    "publish_parquet_batch",
    "read_manifest",
    "read_rows",
    "read_macro_observations",
]
