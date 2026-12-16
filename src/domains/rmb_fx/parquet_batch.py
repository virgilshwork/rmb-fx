"""Parquet 批次发布与按清单读取。

约定：
- 正式格式只有 Parquet；JSONL 仅保留在 publish.py 里作为测试候选格式。
- 下游唯一读取入口是批次目录里的 manifest.json，读取端不扫描目录、不回退其它格式、不读暂存目录。
- 清单结构先校验：JSON 损坏 / 非对象 / 字段缺失 / 字段类型错 / SHA 形状错 / 时间无时区，
  一律返回 BatchReadError，并带上可定位的批次路径。
- 清单声明必须约束实际内容：按 object_name + schema_version 核对 Parquet 列名与类型，不符即拒读。
- 发布元数据与观测分离：core.release 走版本化批次，观测批次清单引用其批次 ID 与清单哈希；
  回放只靠已发布产物，缺引用 / 哈希不匹配 / 同一 release_id 内容冲突均拒绝。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    Frequency,
    MacroObservation,
    MacroSeries,
    Measure,
    ObservationStatus,
    Release,
    SeasonalAdjustment,
    Unit,
)
from src.domains.rmb_fx.gates import check_business_key_unique, check_release
from src.domains.rmb_fx.publish import ROW_GATES, BatchSpec, PublishError

MANIFEST_NAME = "manifest.json"
DATA_NAME = "rows.parquet"
FORMAT = "parquet"
STAGING_PREFIX = ".staging-"
RELEASE_OBJECT = "core.release"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


# --------------------------------------------------------------------------- #
# 允许的列契约：object_name → schema_version → 列名 → SQL 类型
# --------------------------------------------------------------------------- #
SCHEMAS: Mapping[str, Mapping[str, Mapping[str, str]]] = {
    "core.release": {
        "v1": {
            "release_id": "VARCHAR",
            "source_url": "VARCHAR",
            "source_vintage": "VARCHAR",
            "source_timezone": "VARCHAR",
            "availability_basis": "VARCHAR",
            # 可用时点是"时刻"，必须保留原始偏移；TIMESTAMPTZ 在当前镜像里读回需要 pytz（未装，
            # 且本轮不许改依赖），裸 TIMESTAMP 又会丢掉可用时点语义，故用 ISO-8601 文本存储，
            # 读回时解析并要求带偏移量。
            "available_at": "VARCHAR",
            "fetched_at": "VARCHAR",
            "raw_uri": "VARCHAR",
            "raw_sha256": "VARCHAR",
            "published_date": "DATE",
            "published_at": "VARCHAR",
            "first_seen_at": "VARCHAR",
        },
    },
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
    "macro.series": {
        "v1": {
            "series_id": "VARCHAR",
            "label_zh": "VARCHAR",
            "economy": "VARCHAR",
            "theme": "VARCHAR",
            "frequency": "VARCHAR",
            "measure": "VARCHAR",
            "unit": "VARCHAR",
            "seasonal_adjustment": "VARCHAR",
            "provider": "VARCHAR",
            "definition": "VARCHAR",
            "tenor": "VARCHAR",
            "source_series_code": "VARCHAR",
        },
    },
    "ref.trading_calendar": {
        "v1": {
            "calendar_version": "VARCHAR",
            "series_id": "VARCHAR",
            "calendar_date": "DATE",
            "expected_value": "BOOLEAN",
            "basis": "VARCHAR",
            "coverage_start": "DATE",
            "coverage_end": "DATE",
        },
    },
    "fx.price_intraday": {
        "v1": {
            "series_id": "VARCHAR",
            "sampled_at_utc": "VARCHAR",
            "release_id": "VARCHAR",
            "quote_timestamp": "VARCHAR",
            "quote_timezone": "VARCHAR",
            "quote_direction": "VARCHAR",
            "value": "DOUBLE",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "venue": "VARCHAR",
        },
    },
}

MANIFEST_REQUIRED: Mapping[str, type] = {
    "batch_id": str,
    "dataset": str,
    "object_name": str,
    "schema_version": str,
    "format": str,
    "row_count": int,
    "data_file": str,
    "data_sha256": str,
    "published_at": str,
}


def declared_schema(object_name: str, schema_version: str) -> Mapping[str, str] | None:
    return SCHEMAS.get(object_name, {}).get(schema_version)


# 这五类对象是"观测"，提交前必须带有 release 引用，且每行 release_id 都要有记录
REQUIRES_RELEASE: frozenset[str] = frozenset(
    {
        "macro.observation",
        "safe.fx_conversion_monthly",
        "safe.crossborder_monthly",
        "fx.price_month_end",
        "fx.price_intraday",
    }
)


class BatchReadError(Exception):
    """读取端错误。code 稳定可断言；message 必须带可定位路径。"""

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
    release_batches: tuple[Mapping[str, str], ...] = ()


# --------------------------------------------------------------------------- #
# 类型与 I/O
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


def _cell(value: Any, sql_type: str) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime) and sql_type == "VARCHAR":
        # 时刻类字段按 ISO-8601 带偏移量落盘，避免退化成本地无时区时间
        return value.isoformat()
    return value


def _write_parquet(path: Path, rows: Sequence[Any], schema: Mapping[str, str]) -> None:
    """按契约类型建表写出（不靠 dataclass 注解推断，保证 TIMESTAMPTZ 等不被降级）。"""
    columns = list(schema.items())
    cols = ", ".join(f'"{n}" {t}' for n, t in columns)
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE batch ({cols})")
        placeholders = ", ".join(["?"] * len(columns))
        con.executemany(
            f"INSERT INTO batch VALUES ({placeholders})",
            [[_cell(getattr(r, n), t) for n, t in columns] for r in rows],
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


def _keys_for(object_name: str, rows: Sequence[Any]) -> list:
    if object_name == RELEASE_OBJECT:
        return [r.release_id for r in rows]
    return [r.business_key() for r in rows]


# --------------------------------------------------------------------------- #
# 发布
# --------------------------------------------------------------------------- #
def publish_parquet_batch(
    spec: BatchSpec,
    out_dir: str | Path,
    release_batches: Sequence[str | Path] | None = None,
) -> ParquetManifest:
    """按顺序校验并发布；release_batches 传入已发布的 core.release 批次目录。"""
    rows = list(spec.rows)
    if not rows:
        raise PublishError("EMPTY_BATCH", "批次没有任何行")

    expected = declared_schema(spec.object_name, spec.schema_version)
    if expected is None:
        if spec.object_name not in SCHEMAS:
            raise PublishError("UNSUPPORTED_OBJECT", f"{spec.object_name} 不在列契约白名单内")
        raise PublishError(
            "UNKNOWN_SCHEMA_VERSION",
            f"{spec.object_name} 未登记 schema_version={spec.schema_version!r}",
        )

    out = Path(out_dir)

    # 1 · 行级校验（复用已验收门禁；core.release 用 gates.check_release）
    gate = ROW_GATES.get(spec.object_name)
    if spec.object_name == RELEASE_OBJECT:
        gate = check_release
    if gate is None:
        raise PublishError("UNSUPPORTED_OBJECT", f"{spec.object_name} 没有行级门禁")
    for row in rows:
        if spec.object_name == RELEASE_OBJECT:
            if not isinstance(row, Release):
                raise PublishError("OBJECT_MISMATCH", f"批次声明 core.release，但行是 {type(row).__name__}")
        else:
            owner = getattr(row, "object_name", type(row).__name__)
            if owner != spec.object_name:
                raise PublishError("OBJECT_MISMATCH", f"批次声明 {spec.object_name}，但行属于 {owner}")
        gate(row)

    # 2 · 业务键
    keys = _keys_for(spec.object_name, rows)

    # 3 · 唯一性（core.release 用 release_id 在本批次内唯一）
    if spec.object_name == RELEASE_OBJECT:
        if len(set(keys)) != len(keys):
            raise PublishError("DUPLICATE_BUSINESS_KEY", "同一批次内 release_id 重复")
    else:
        check_business_key_unique(rows)

    # 3.5 · 实际行的列名/类型必须等于声明契约
    names, sql_types = _columns(rows[0])
    actual = dict(zip(names, sql_types))
    mismatched = {}
    for key, exp in expected.items():
        act = actual.get(key)
        if act is None:
            mismatched[key] = (None, exp)
            continue
        if act == "TIMESTAMP" and exp == "TIMESTAMPTZ":
            continue  # 注解推不出时区语义，由契约指定 TIMESTAMPTZ 写出
        if exp == "VARCHAR" and act in {"TIMESTAMP", "DATE", "DOUBLE", "BIGINT", "BOOLEAN"}:
            continue  # 契约要求文本存储：由 _cell 序列化为带偏移量的 ISO-8601，读回再解析校验
        if act != exp:
            mismatched[key] = (act, exp)
    if mismatched or set(actual) != set(expected):
        raise PublishError(
            "SCHEMA_MISMATCH",
            f"实际列 {names}/{sql_types} 与 {spec.object_name}@{spec.schema_version} 契约不一致: {mismatched}",
        )

    # 3.6 · 发布元数据引用 + 逐行覆盖校验（观测批次提交前必过）
    refs, known_releases = _collect_release_refs(out, release_batches)
    if spec.object_name in REQUIRES_RELEASE:
        _require_release_coverage(spec.object_name, rows, known_releases, out)

    # 4 · 发布
    final_dir = out / spec.dataset / spec.batch_id
    if final_dir.exists():
        raise PublishError("BATCH_EXISTS", f"批次目录已存在: {final_dir}")

    published_at = spec.published_at or datetime.now(timezone.utc)
    if published_at.tzinfo is None:
        raise PublishError("PUBLISHED_AT_NAIVE", "批次 published_at 必须带时区")

    staging = out / f"{STAGING_PREFIX}{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        data_path = staging / DATA_NAME
        _write_parquet(data_path, rows, expected)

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
            "release_batches": refs,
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
        release_batches=tuple(refs),
    )


def _normalize_sql(sql_type: str | None) -> str | None:
    if sql_type is None:
        return None
    # dataclass 注解推不出带时区的时刻类型；由契约指定 TIMESTAMPTZ
    if sql_type == "TIMESTAMP" :
        return "TIMESTAMP"
    return sql_type.upper()


def _raise_batch_read_error(code: str, message: str) -> None:
    raise BatchReadError(code, message)


def _single_segment(value: str, label: str, fail) -> bool:
    if (
        not isinstance(value, str)
        or not value
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
    ):
        fail("RELEASE_REF_DIRECTORY_MISMATCH", f"{label}={value!r} 必须是单一路径段")
        return False
    return True


def _check_batch_location(root_resolved: Path, batch_dir: Path, fail) -> tuple[str, str] | None:
    """打开清单前：段合法性 + 实际解析位置 == root/<dataset>/<batch_id>（规范位置不再 resolve）。

    `root_resolved` 必须是**解析后的**发布根；规范化路径由它直接拼接，
    不再对规范位置调用 resolve()，否则会跟随 dataset 层级的符号链接而误判为合法。
    """
    dataset = Path(batch_dir).parent.name
    batch_id = Path(batch_dir).name
    if not _single_segment(dataset, "dataset", fail) or not _single_segment(batch_id, "batch_id", fail):
        return None
    canonical = root_resolved / dataset / batch_id
    actual = Path(batch_dir).resolve()
    if actual != canonical:
        fail(
            "RELEASE_REF_DIRECTORY_MISMATCH",
            f"{batch_dir} 实际解析到 {actual}，规范位置应为 {canonical}",
        )
        return None
    return dataset, batch_id


def _canonical_batch_dir(root: Path, dataset: str, batch_id: str) -> Path:
    """发布与回放共用：由 dataset/batch_id 构造唯一规范位置。"""
    for label, value in (("dataset", dataset), ("batch_id", batch_id)):
        if not isinstance(value, str) or not value:
            raise ValueError(f"{label} 不能为空")
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError(f"{label}={value!r} 必须是单一路径段")
    return root / dataset / batch_id


def _collect_release_refs(
    out: Path, release_batches: Sequence[str | Path] | None
) -> tuple[list[dict], dict[str, Release]]:
    """校验同根 release 批次的身份、清单与数据完整性，并读出 release 记录。"""

    def _fail(code: str, message: str):
        raise PublishError(code, message)

    refs: list[dict] = []
    releases: dict[str, Release] = {}
    signatures: dict[str, str] = {}
    root = out.resolve()

    for item in release_batches or ():
        base = Path(item)
        # 先判同根（按字面路径，不跟随符号链接），再判规范位置（按解析路径）
        lexical = Path(os.path.abspath(Path(item)))
        if not lexical.is_relative_to(Path(os.path.abspath(out))):
            _fail(
                "RELEASE_REF_NOT_SAME_ROOT",
                f"{item} 不在发布根 {root} 下，观测批次只能引用同根 release 批次",
            )
        ident = _check_batch_location(root, base, _fail)
        if ident is None:
            continue
        dataset, batch_id = ident

        # 身份/清单/数据：走与读取端同一套校验（结构、列契约、SHA-256、行数、暂存目录）
        ref_manifest = read_manifest(base)
        if ref_manifest.object_name != RELEASE_OBJECT:
            _fail(
                "RELEASE_REF_MISMATCH",
                f"{base} 的 object_name={ref_manifest.object_name!r}，不是 {RELEASE_OBJECT}",
            )
        if ref_manifest.dataset != dataset or ref_manifest.batch_id != batch_id:
            _fail(
                "RELEASE_REF_DIRECTORY_MISMATCH",
                f"{base} 的目录身份 ({dataset}/{batch_id}) 与清单声明"
                f" ({ref_manifest.dataset}/{ref_manifest.batch_id}) 不一致",
            )
        for row in _read_parquet_rows(Path(ref_manifest.data_file)):
            rel = _release(row, Path(ref_manifest.data_file))
            if rel.release_id in releases and signatures[rel.release_id] != _release_signature(rel):
                _fail(
                    "RELEASE_CONFLICT",
                    f"{base}: release_id={rel.release_id} 与其他引用的 release 批次内容冲突",
                )
            releases[rel.release_id] = rel
            signatures[rel.release_id] = _release_signature(rel)
        refs.append(
            {
                "dataset": ref_manifest.dataset,
                "batch_id": ref_manifest.batch_id,
                "manifest_sha256": _sha256(base / MANIFEST_NAME),
            }
        )
    return refs, releases


def _require_release_coverage(
    object_name: str, rows: Sequence[Any], releases: Mapping[str, Release], out: Path
) -> None:
    if not releases:
        raise PublishError(
            "RELEASE_REF_MISSING",
            f"{object_name} 批次属于观测，提交前必须引用同根 {RELEASE_OBJECT} 批次（{out}）",
        )
    referenced = {getattr(r, "release_id", None) for r in rows}
    uncovered = sorted(x for x in referenced if x not in releases)
    if uncovered:
        raise PublishError(
            "RELEASE_COVERAGE_MISSING",
            f"{object_name} 的行引用了未随本批次发布的 release_id: {uncovered}",
        )


# --------------------------------------------------------------------------- #
# 清单结构校验
# --------------------------------------------------------------------------- #
def _load_manifest(batch_dir: Path, raise_as: type[Exception] = BatchReadError) -> dict:
    staging = any(part.startswith(STAGING_PREFIX) for part in batch_dir.parts)
    if staging:
        raise raise_as("BATCH_NOT_COMMITTED", f"{batch_dir} 是暂存目录（{STAGING_PREFIX}*），未被提交")

    path = batch_dir / MANIFEST_NAME
    if not path.is_file():
        raise raise_as("MANIFEST_MISSING", f"{path} 不存在")

    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise raise_as("MANIFEST_INVALID", f"{path} 读取失败: {exc}") from exc

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise raise_as("MANIFEST_INVALID", f"{path} 不是合法 JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise raise_as(
            "MANIFEST_INVALID",
            f"{path} 顶层应为对象，实际是 {type(payload).__name__}",
        )

    for name, expected_type in MANIFEST_REQUIRED.items():
        if name not in payload:
            raise raise_as("MANIFEST_INVALID", f"{path} 缺少字段 {name}")
        value = payload[name]
        if expected_type is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, expected_type)
        if not ok:
            raise raise_as(
                "MANIFEST_INVALID",
                f"{path} 字段 {name} 类型应为 {expected_type.__name__}，实际 {type(value).__name__}",
            )

    if not _SHA_RE.match(payload["data_sha256"]):
        raise raise_as("MANIFEST_INVALID", f"{path} 字段 data_sha256 不是 64 位小写十六进制")

    if payload["row_count"] < 0:
        raise raise_as("MANIFEST_INVALID", f"{path} 字段 row_count 为负数")

    try:
        published_at = datetime.fromisoformat(payload["published_at"])
    except ValueError as exc:
        raise raise_as("MANIFEST_TIMESTAMP_INVALID", f"{path} 字段 published_at 不是 ISO 时间: {exc}") from exc
    if published_at.tzinfo is None:
        raise raise_as(
            "MANIFEST_TIMESTAMP_INVALID",
            f"{path} 字段 published_at={payload['published_at']!r} 缺少时区偏移",
        )

    refs = payload.get("release_batches")
    if refs is not None:
        if not isinstance(refs, list):
            raise raise_as("MANIFEST_INVALID", f"{path} 字段 release_batches 应为数组")
        for ref in refs:
            if not isinstance(ref, dict) or not all(
                isinstance(ref.get(k), str) and ref.get(k)
                for k in ("dataset", "batch_id", "manifest_sha256")
            ):
                raise raise_as("MANIFEST_INVALID", f"{path} 字段 release_batches 条目结构非法: {ref!r}")

    return payload


def _check_declared(payload: dict, path: Path) -> Mapping[str, str]:
    object_name = payload["object_name"]
    schema_version = payload["schema_version"]
    if object_name not in SCHEMAS:
        raise BatchReadError("UNSUPPORTED_OBJECT", f"{path}: object_name={object_name!r} 不在列契约白名单内")
    expected = declared_schema(object_name, schema_version)
    if expected is None:
        raise BatchReadError(
            "UNKNOWN_SCHEMA_VERSION",
            f"{path}: {object_name} 未登记 schema_version={schema_version!r}",
        )
    return expected


# --------------------------------------------------------------------------- #
# 读取（唯一入口 = 清单）
# --------------------------------------------------------------------------- #
def read_manifest(batch_dir: str | Path) -> ParquetManifest:
    base = Path(batch_dir)
    payload = _load_manifest(base)
    expected = _check_declared(payload, base / MANIFEST_NAME)

    if payload["format"] != FORMAT:
        raise BatchReadError(
            "MANIFEST_FORMAT_MISMATCH",
            f"{base / MANIFEST_NAME}: format={payload['format']!r}，本入口只读 {FORMAT}",
        )

    name = payload["data_file"]
    if Path(name).name != name:
        raise BatchReadError("MANIFEST_INVALID", f"{base / MANIFEST_NAME}: data_file 不得含路径分隔符: {name!r}")

    data_path = base / name
    if not data_path.is_file():
        raise BatchReadError("DATA_FILE_MISSING", f"{data_path} 不存在")

    resolved_base = base.resolve()
    resolved_data = data_path.resolve()
    if resolved_data.parent != resolved_base:
        raise BatchReadError(
            "MANIFEST_INVALID",
            f"{data_path} 解析后位于 {resolved_data.parent}，不在批次目录 {resolved_base} 内",
        )
    if any(part.startswith(STAGING_PREFIX) for part in resolved_base.parts):
        raise BatchReadError("BATCH_NOT_COMMITTED", f"{resolved_base} 是暂存目录，未被提交")

    digest = _sha256(resolved_data)
    if digest != payload["data_sha256"]:
        raise BatchReadError(
            "DATA_SHA_MISMATCH",
            f"{resolved_data}: SHA-256 不匹配（清单 {payload['data_sha256']} / 实际 {digest}）",
        )

    rows = _read_parquet_rows(resolved_data)
    if len(rows) != payload["row_count"]:
        raise BatchReadError(
            "ROW_COUNT_MISMATCH",
            f"{resolved_base}: 清单行数 {payload['row_count']} / 实际 {len(rows)}",
        )

    actual = _parquet_schema(resolved_data)
    if list(actual.keys()) != list(expected.keys()):
        raise BatchReadError(
            "SCHEMA_COLUMN_MISMATCH",
            f"{resolved_data}: 实际列 {list(actual.keys())} 与契约 {list(expected.keys())} 不一致",
        )
    bad_types = {k: (actual[k], expected[k]) for k in expected if actual[k] != expected[k]}
    if bad_types:
        raise BatchReadError("SCHEMA_TYPE_MISMATCH", f"{resolved_data}: 列类型不符 {bad_types}")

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
        release_batches=tuple(payload.get("release_batches") or ()),
    )


@dataclass(frozen=True)
class LoadedBatch:
    """单一口径的批次视图：行数据与已校验 release 映射一起交付。"""

    object_name: str
    manifest: ParquetManifest
    rows: list[dict]
    releases: dict[str, Release]


def load_batch(batch_dir: str | Path) -> LoadedBatch:
    """视图唯一入口：行数据与已校验 release 映射同时返回，坏批次整次失败。"""
    manifest = read_manifest(batch_dir)
    rows = _read_parquet_rows(Path(manifest.data_file))
    if manifest.object_name in REQUIRES_RELEASE:
        releases = load_releases(batch_dir)  # 缺引用/覆盖缺口/身份不符都在这里整次失败
    else:
        releases = {}
    return LoadedBatch(
        object_name=manifest.object_name,
        manifest=manifest,
        rows=rows,
        releases=releases,
    )


def read_rows(batch_dir: str | Path) -> list[dict]:
    """取行数据。观测对象会先走 load_batch，避免绕过引用校验。"""
    manifest = read_manifest(batch_dir)
    if manifest.object_name in REQUIRES_RELEASE:
        return load_batch(batch_dir).rows
    return _read_parquet_rows(Path(manifest.data_file))


def read_macro_observations(batch_dir: str | Path) -> list[MacroObservation]:
    manifest = read_manifest(batch_dir)
    if manifest.object_name != "macro.observation":
        raise BatchReadError(
            "OBJECT_MISMATCH",
            f"{manifest.path}: object_name={manifest.object_name!r}，不是 macro.observation",
        )
    return [_observation(r) for r in _read_parquet_rows(Path(manifest.data_file))]


def read_macro_series(batch_dir: str | Path) -> list[MacroSeries]:
    manifest = read_manifest(batch_dir)
    if manifest.object_name != "macro.series":
        raise BatchReadError(
            "OBJECT_MISMATCH",
            f"{manifest.path}: object_name={manifest.object_name!r}，不是 macro.series",
        )
    return [_macro_series(r) for r in _read_parquet_rows(Path(manifest.data_file))]


def _macro_series(row: Mapping[str, Any]) -> MacroSeries:
    return MacroSeries(
        series_id=row["series_id"],
        label_zh=row["label_zh"],
        economy=row["economy"],
        theme=row["theme"],
        frequency=Frequency(row["frequency"]),
        measure=Measure(row["measure"]),
        unit=Unit(row["unit"]),
        seasonal_adjustment=SeasonalAdjustment(row["seasonal_adjustment"]),
        provider=row["provider"],
        definition=row["definition"],
        tenor=row.get("tenor"),
        source_series_code=row.get("source_series_code"),
    )


def _observation(row: Mapping[str, Any]) -> MacroObservation:
    return MacroObservation(
        series_id=row["series_id"],
        period_start=row["period_start"],
        period_end=row["period_end"],
        release_id=row["release_id"],
        status=ObservationStatus(row["status"]),
        source_locator=row["source_locator"],
        value=row["value"],
        observation_date=row.get("observation_date"),
    )


def _parse_instant(value: Any, path: Path, field_name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise BatchReadError(
                "TIMESTAMP_INVALID",
                f"{path}: 字段 {field_name}={value!r} 不是 ISO-8601 时间: {exc}",
            ) from exc
    if parsed.tzinfo is None:
        raise BatchReadError(
            "TIMESTAMP_NO_OFFSET",
            f"{path}: 字段 {field_name}={value!r} 缺少时区偏移，无法还原可用时点",
        )
    return parsed


def _require_instant(value: Any, path: Path, field_name: str) -> datetime:
    parsed = _parse_instant(value, path, field_name)
    if parsed is None:
        raise BatchReadError("TIMESTAMP_MISSING", f"{path}: 字段 {field_name} 为空，无法还原可用时点")
    return parsed


def _release(row: Mapping[str, Any], path: Path) -> Release:
    return Release(
        release_id=row["release_id"],
        source_url=row["source_url"],
        source_vintage=row["source_vintage"],
        source_timezone=row["source_timezone"],
        availability_basis=AvailabilityBasis(row["availability_basis"]),
        available_at=_require_instant(row["available_at"], path, "available_at"),
        fetched_at=_require_instant(row["fetched_at"], path, "fetched_at"),
        raw_uri=row["raw_uri"],
        raw_sha256=row["raw_sha256"],
        published_date=row.get("published_date"),
        published_at=_parse_instant(row.get("published_at"), path, "published_at"),
        first_seen_at=_parse_instant(row.get("first_seen_at"), path, "first_seen_at"),
    )


# --------------------------------------------------------------------------- #
# 回放：只依赖已发布产物
# --------------------------------------------------------------------------- #
def load_releases(batch_dir: str | Path) -> dict[str, Release]:
    """按清单引用还原 release 集合；缺引用 / 哈希不匹配 / 同 id 内容冲突均拒绝。"""
    base = Path(batch_dir)
    manifest = read_manifest(base)
    if not manifest.release_batches:
        raise BatchReadError(
            "RELEASE_REF_MISSING",
            f"{manifest.path}: 批次未引用任何 core.release 批次，无法还原 available_at",
        )

    root = manifest.path.parent.parent.resolve()  # <root>/<dataset>/<batch_id>，用解析后的根
    releases: dict[str, Release] = {}
    signatures: dict[str, str] = {}

    for ref in manifest.release_batches:
        if not _single_segment(ref.get("dataset", ""), "dataset", _raise_batch_read_error):
            continue
        if not _single_segment(ref.get("batch_id", ""), "batch_id", _raise_batch_read_error):
            continue
        ref_dir = root / ref["dataset"] / ref["batch_id"]
        ref_manifest_path = ref_dir / MANIFEST_NAME
        if not ref_manifest_path.is_file():
            raise BatchReadError("RELEASE_REF_MISSING", f"{ref_manifest_path} 不存在（引用自 {manifest.path}）")
        # 打开清单之前：目标解析位置必须就是规范位置
        ident = _check_batch_location(root, ref_dir, _raise_batch_read_error)
        if ident is None:
            continue
        actual = _sha256(ref_manifest_path)
        if actual != ref["manifest_sha256"]:
            raise BatchReadError(
                "RELEASE_REF_MISMATCH",
                f"{ref_manifest_path}: 清单哈希 {actual} ≠ 引用记录 {ref['manifest_sha256']}",
            )
        ref_manifest = read_manifest(ref_dir)
        if ref_manifest.object_name != RELEASE_OBJECT:
            raise BatchReadError(
                "RELEASE_REF_MISMATCH",
                f"{ref_dir}: object_name={ref_manifest.object_name!r}，不是 {RELEASE_OBJECT}",
            )
        if ref_manifest.batch_id != ref["batch_id"] or ref_manifest.dataset != ref["dataset"]:
            raise BatchReadError(
                "RELEASE_REF_DIRECTORY_MISMATCH",
                f"{ref_dir}: 目录解析到 {ref['dataset']}/{ref['batch_id']}，"
                f"但清单声明 {ref_manifest.dataset}/{ref_manifest.batch_id}",
            )
        for row in _read_parquet_rows(Path(ref_manifest.data_file)):
            rel = _release(row, Path(ref_manifest.data_file))
            if rel.release_id in releases:
                if signatures[rel.release_id] != _release_signature(rel):
                    raise BatchReadError(
                        "RELEASE_CONFLICT",
                        f"{ref_dir}: release_id={rel.release_id} 与另一引用批次内容冲突",
                    )
                continue
            releases[rel.release_id] = rel
            signatures[rel.release_id] = _release_signature(rel)

    if manifest.object_name in REQUIRES_RELEASE:
        rows = _read_parquet_rows(Path(manifest.data_file))
        missing = sorted({str(r["release_id"]) for r in rows} - set(releases))
        if missing:
            raise BatchReadError(
                "RELEASE_COVERAGE_MISSING",
                f"{manifest.path}: 批次行引用了未随批次发布的 release_id: {missing}",
            )
    return releases


def _observations_of(manifest: ParquetManifest) -> list[MacroObservation]:
    if manifest.object_name != "macro.observation":
        return []
    return [_observation(r) for r in _read_parquet_rows(Path(manifest.data_file))]

def load_replay(batch_dir: str | Path) -> tuple[list[MacroObservation], dict[str, Release]]:
    """从已发布批次还原观测与 release；不读测试 JSON、不猜可用时点。"""
    base = Path(batch_dir)
    manifest = read_manifest(base)
    if manifest.object_name != "macro.observation":
        raise BatchReadError("OBJECT_MISMATCH", f"{manifest.path}: 不是 macro.observation 批次")
    observations = [_observation(r) for r in read_rows(base)]
    releases = load_releases(base)
    return observations, releases


def _release_signature(rel: Release) -> str:
    payload = {
        "available_at": rel.available_at.isoformat(),
        "published_date": rel.published_date.isoformat() if rel.published_date else None,
        "published_at": rel.published_at.isoformat() if rel.published_at else None,
        "availability_basis": rel.availability_basis.value,
        "source_vintage": rel.source_vintage,
        "raw_sha256": rel.raw_sha256,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


__all__ = [
    "BatchReadError",
    "ParquetManifest",
    "SCHEMAS",
    "RELEASE_OBJECT",
    "DATA_NAME",
    "MANIFEST_NAME",
    "declared_schema",
    "publish_parquet_batch",
    "read_manifest",
    "read_rows",
    "read_macro_observations",
    "read_macro_series",
    "load_batch",
    "LoadedBatch",
    "load_releases",
    "load_replay",
]
