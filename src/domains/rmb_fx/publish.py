"""批次发布入口（Batch 2 第一步）：只做入口与顺序约束，不做 Parquet。

强制顺序（验收项）：
    1 行级校验（逐行过 ROW_GATES）
    2 构造业务键（business_key()）
    3 业务键唯一性检查
    4 发布批次清单（manifest 原子落地）

任一环节失败：不产生任何可供下游读取的清单，已写入的临时文件被清除。
产物只写调用方给的目录（测试里是 tmp_path），不碰生产 Canonical 或 DuckDB。
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from src.domains.rmb_fx.gates import (
    check_calendar_row,
    check_business_key_unique,
    check_fx_price_row,
    check_fx_intraday_row,
    check_macro_observation_row,
    check_macro_series_row,
    check_safe_conversion_row,
    check_safe_crossborder_row,
)


class PublishError(Exception):
    """发布入口自身的错误。code 稳定可断言。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# 对象类型 → 行级校验函数。顺序在 publish_batch 内强制，不在调用方。
ROW_GATES: Mapping[str, Callable[[Any], Any]] = {
    "safe.crossborder_monthly": check_safe_crossborder_row,
    "safe.fx_conversion_monthly": check_safe_conversion_row,
    "fx.price_month_end": check_fx_price_row,
    "ref.trading_calendar": check_calendar_row,
    "macro.observation": check_macro_observation_row,
    "macro.series": check_macro_series_row,
    "fx.price_intraday": check_fx_intraday_row,
}


@dataclass(frozen=True)
class BatchSpec:
    """一次发布的输入。rows 必须是同一 object_name 的契约对象。"""

    batch_id: str
    dataset: str
    object_name: str
    schema_version: str
    rows: Sequence[Any]
    published_at: datetime | None = None


@dataclass(frozen=True)
class Manifest:
    """已发布批次的读取入口。"""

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


def _gate_for(object_name: str) -> Callable[[Any], Any]:
    gate = ROW_GATES.get(object_name)
    if gate is None:
        raise PublishError(
            "UNSUPPORTED_OBJECT",
            f"{object_name} 没有行级门禁，不能进入发布入口（已登记 {sorted(ROW_GATES)}）",
        )
    return gate


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _serialize_row(row: Any) -> dict:
    if not dataclasses.is_dataclass(row):
        raise PublishError("NOT_A_CONTRACT_OBJECT", f"{type(row).__name__} 不是契约对象")
    return {f.name: _jsonable(getattr(row, f.name)) for f in dataclasses.fields(row)}


def publish_batch(spec: BatchSpec, out_dir: str | Path) -> Manifest:
    """按固定顺序校验并发布一个批次；失败不留清单。"""
    rows = list(spec.rows)
    if not rows:
        raise PublishError("EMPTY_BATCH", "批次没有任何行")

    out = Path(out_dir)

    # 1 · 行级校验（先于任何键构造）
    gate = _gate_for(spec.object_name)
    for row in rows:
        owner = getattr(row, "object_name", type(row).__name__)
        if owner != spec.object_name:
            raise PublishError(
                "OBJECT_MISMATCH", f"批次声明 {spec.object_name}，但行属于 {owner}"
            )
        gate(row)

    # 2 · 构造业务键
    keys = [row.business_key() for row in rows]

    # 3 · 唯一性
    check_business_key_unique(rows)

    # 4 · 发布
    final_dir = out / spec.dataset / spec.batch_id
    if final_dir.exists():
        raise PublishError("BATCH_EXISTS", f"批次目录已存在: {final_dir}")

    published_at = spec.published_at or datetime.now(timezone.utc)
    staging = out / f".staging-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        data_path = staging / "rows.jsonl"
        payload = "".join(
            json.dumps(_serialize_row(row), ensure_ascii=False, sort_keys=True) + "\n"
            for row in rows
        )
        data_path.write_text(payload, encoding="utf-8")
        digest = hashlib.sha256(data_path.read_bytes()).hexdigest()

        manifest_payload = {
            "batch_id": spec.batch_id,
            "dataset": spec.dataset,
            "object_name": spec.object_name,
            "schema_version": spec.schema_version,
            "row_count": len(rows),
            "data_file": "rows.jsonl",
            "data_sha256": digest,
            "published_at": published_at.isoformat(),
            "business_keys": [repr(key) for key in keys],
            "note": "batch candidate; not production canonical",
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest_payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )

        final_dir.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staging, final_dir)  # 同一文件系统内原子改名
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return Manifest(
        batch_id=spec.batch_id,
        dataset=spec.dataset,
        object_name=spec.object_name,
        schema_version=spec.schema_version,
        row_count=len(rows),
        data_file=str(final_dir / "rows.jsonl"),
        data_sha256=digest,
        published_at=published_at,
        business_keys=tuple(repr(key) for key in keys),
        path=final_dir,
    )


def read_manifest(batch_dir: str | Path) -> dict:
    """下游唯一读取入口；没有清单就明确失败，不做兜底推断。"""
    path = Path(batch_dir) / "manifest.json"
    if not path.is_file():
        raise PublishError("MANIFEST_MISSING", f"{batch_dir} 没有可读的批次清单")
    return json.loads(path.read_text(encoding="utf-8"))


__all__ = [
    "BatchSpec",
    "Manifest",
    "PublishError",
    "ROW_GATES",
    "publish_batch",
    "read_manifest",
]
