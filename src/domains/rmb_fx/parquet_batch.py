"""Parquet 批次发布与按清单读取（本轮唯一新增能力）。

约定：
- 正式发布格式只有 Parquet；JSONL 仅保留在 publish.py 里作为测试候选格式。
- 下游唯一读取入口是批次目录里的 manifest.json：它记录 schema_version、
  数据文件路径、行数与 SHA-256。读取端只按清单里的路径打开文件，
  不扫描目录、不回退到 JSONL。
- 先写数据文件 → 回读校验行数 → 计算 SHA-256 → 写清单 → 原子改名；
  任一步失败，已发布的其它批次不受影响，本次不留任何产物。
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
from typing import Any, Iterable, Mapping, Sequence

import duckdb

from src.domains.rmb_fx.contracts import MacroObservation, ObservationStatus
from src.domains.rmb_fx.gates import GateError, check_business_key_unique
from src.domains.rmb_fx.publish import ROW_GATES, BatchSpec, PublishError

MANIFEST_NAME = "manifest.json"
DATA_NAME = "rows.parquet"
FORMAT = "parquet"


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
# 类型映射（用于建表；数据以 dataclass 字段为准）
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
    if origin in (typing.Union, types.UnionType):  # 可选字段：取非 None 分支
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        annotation = args[0] if args else str
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return "VARCHAR"
    return _SCALAR_SQL.get(annotation, "VARCHAR")


def _columns(row: Any) -> tuple[list[str], list[str]]:
    hints = typing.get_type_hints(type(row))
    names = list(hints.keys())
    sql_types = [_sql_type(hints[n]) for n in names]
    return names, sql_types


def _cell(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    return value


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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- #
# 发布
# --------------------------------------------------------------------------- #
def publish_parquet_batch(spec: BatchSpec, out_dir: str | Path) -> ParquetManifest:
    """按顺序校验并发布一个 Parquet 批次；失败不留清单。"""
    rows = list(spec.rows)
    if not rows:
        raise PublishError("EMPTY_BATCH", "批次没有任何行")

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

    # 4 · 发布
    final_dir = out / spec.dataset / spec.batch_id
    if final_dir.exists():
        raise PublishError("BATCH_EXISTS", f"批次目录已存在: {final_dir}")

    published_at = spec.published_at or datetime.now(timezone.utc)
    staging = out / f".staging-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        data_path = staging / DATA_NAME
        _write_parquet(data_path, rows)

        # 数据文件写完先回读校验行数，再算哈希
        back = _read_parquet_rows(data_path)
        if len(back) != len(rows):
            raise PublishError(
                "ROW_COUNT_MISMATCH",
                f"写入行数 {len(rows)}，回读 {len(back)}",
            )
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
        os.replace(staging, final_dir)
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
def _load_manifest(batch_dir: str | Path) -> dict:
    path = Path(batch_dir) / MANIFEST_NAME
    if not path.is_file():
        raise BatchReadError("MANIFEST_MISSING", f"{batch_dir} 没有批次清单")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("format") != FORMAT:
        raise BatchReadError(
            "MANIFEST_FORMAT_MISMATCH",
            f"清单 format={payload.get('format')!r}，本入口只读 {FORMAT}（不回退其它格式）",
        )
    return payload


def read_manifest(batch_dir: str | Path) -> ParquetManifest:
    """校验清单与数据文件后返回清单对象；不扫描目录、不猜路径。"""
    base = Path(batch_dir)
    payload = _load_manifest(base)

    name = payload.get("data_file")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise BatchReadError("MANIFEST_INVALID", f"清单 data_file 非法: {name!r}")

    data_path = base / name
    if not data_path.is_file():
        raise BatchReadError("DATA_FILE_MISSING", f"清单指向的数据文件不存在: {data_path}")
    if data_path.parent.resolve() != base.resolve():
        raise BatchReadError("MANIFEST_INVALID", "数据文件不在批次目录内")

    digest = _sha256(data_path)
    if digest != payload.get("data_sha256"):
        raise BatchReadError(
            "DATA_SHA_MISMATCH",
            f"SHA-256 不匹配（清单 {payload.get('data_sha256')} / 实际 {digest}）",
        )

    rows = _read_parquet_rows(data_path)
    if len(rows) != payload.get("row_count"):
        raise BatchReadError(
            "ROW_COUNT_MISMATCH",
            f"清单行数 {payload.get('row_count')} / 实际 {len(rows)}",
        )

    return ParquetManifest(
        batch_id=payload["batch_id"],
        dataset=payload["dataset"],
        object_name=payload["object_name"],
        schema_version=payload["schema_version"],
        row_count=payload["row_count"],
        data_file=str(data_path),
        data_sha256=digest,
        published_at=datetime.fromisoformat(payload["published_at"]),
        business_keys=tuple(payload.get("business_keys") or ()),
        path=base,
    )


def read_rows(batch_dir: str | Path) -> list[dict]:
    manifest = read_manifest(batch_dir)
    return _read_parquet_rows(Path(manifest.data_file))


def read_macro_observations(batch_dir: str | Path) -> list[MacroObservation]:
    """把 macro.observation 批次读回为契约对象，供选版器直接使用。"""
    out: list[MacroObservation] = []
    for row in read_rows(batch_dir):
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
    "DATA_NAME",
    "MANIFEST_NAME",
    "publish_parquet_batch",
    "read_manifest",
    "read_rows",
    "read_macro_observations",
]
