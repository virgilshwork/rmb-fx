"""隔离 DuckDB 视图：只消费已校验的宏观观测批次。

约束
- 输入是**显式批次集合**（调用方登记，或给出路径由本模块登记）；不自动发现、不筛选批次。
- 每批走 load_batch()，取行数据与已校验 release 映射；批次身份与清单哈希先登记再校验。
- 视图只接受 macro.observation；合法的 SAFE / FX 对象给明确范围错误。
- 合并：同 release_id 内容一致才去重，冲突整次拒绝。
- 全部校验通过后才在事务内替换表；异常回滚，旧结果与表结构不变。
- 按时点选版用 release.available_at（epoch 秒），不用批次 published_at。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

import duckdb

from src.domains.rmb_fx.contracts import Release
from src.domains.rmb_fx.parquet_batch import (
    MANIFEST_NAME,
    LoadedBatch,
    load_batch,
    read_manifest,
)

VIEW_OBJECT = "macro.observation"

_OBS_COLUMNS = (
    "series_id VARCHAR, period_start DATE, period_end DATE, release_id VARCHAR, "
    "status VARCHAR, source_locator VARCHAR, value DOUBLE, observation_date DATE, "
    "object_name VARCHAR, batch_id VARCHAR"
)
_REL_COLUMNS = (
    "release_id VARCHAR, source_vintage VARCHAR, availability_basis VARCHAR, "
    "available_at_iso VARCHAR, available_at_epoch DOUBLE, published_date DATE, "
    "source_timezone VARCHAR, raw_sha256 VARCHAR"
)


class ViewError(Exception):
    """视图层的显式错误：范围、登记、合并冲突、集合非法。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class BatchRef:
    """登记的批次身份：dataset / batch_id / 清单哈希。"""

    dataset: str
    batch_id: str
    manifest_sha256: str

    def to_json(self) -> dict:
        return {
            "dataset": self.dataset,
            "batch_id": self.batch_id,
            "manifest_sha256": self.manifest_sha256,
        }


def _manifest_sha(path: Path) -> str:
    return hashlib.sha256((Path(path) / MANIFEST_NAME).read_bytes()).hexdigest()


def register_batches(batches: Sequence[str | Path]) -> tuple[BatchRef, ...]:
    """显式登记：逐个读清单取身份与哈希（清单本身走 read_manifest 全套校验）。"""
    refs: list[BatchRef] = []
    for item in batches:
        manifest = read_manifest(item)
        refs.append(
            BatchRef(
                dataset=manifest.dataset,
                batch_id=manifest.batch_id,
                manifest_sha256=_manifest_sha(Path(item)),
            )
        )
    return tuple(refs)


def _release_signature(release: Release) -> tuple:
    return (
        release.source_url,
        release.source_vintage,
        release.source_timezone,
        release.availability_basis.value,
        release.available_at.isoformat(),
        release.published_date,
        release.raw_uri,
        release.raw_sha256,
    )


class ViewStore:
    """一个隔离的 DuckDB 视图；只接受登记过的宏观观测批次。"""

    def __init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None:
        self._conn = conn or duckdb.connect()
        self._registry: tuple[BatchRef, ...] = ()
        self._ensure_tables()

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        return self._conn

    @property
    def registry(self) -> tuple[BatchRef, ...]:
        return self._registry

    def _ensure_tables(self) -> None:
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS obs ({_OBS_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS release ({_REL_COLUMNS})")

    # ------------------------------------------------------------------ #
    # 加载
    # ------------------------------------------------------------------ #
    def load(
        self,
        batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
        after_insert: Callable[[], None] | None = None,
    ) -> int:
        """加载显式批次集合。

        - 传入 BatchRef 时须同时给等长 batch_dirs，并校验清单哈希与登记值一致；
        - after_insert 仅供故障注入（模拟"事务已开始、已有写入之后"失败）。
        """
        if not batches:
            raise ViewError("BATCH_SET_EMPTY", "显式批次集合不能为空")
        dirs = self._resolve_dirs(batches, batch_dirs)
        loaded = [self._load_one(d) for d in dirs]  # 任一批坏 → 整次失败，库未动
        obs_values, rel_values = self._merge(loaded)

        # 写库前就把登记快照绑定到本次实际加载的输入（此后不再读清单、不再算哈希）
        if isinstance(batches[0], BatchRef):
            snapshot = tuple(batches)
        else:
            snapshot = tuple(
                BatchRef(lb.manifest.dataset, lb.manifest.batch_id, _manifest_sha(Path(d)))
                for d, lb in zip(dirs, loaded)
            )

        self._conn.execute("BEGIN TRANSACTION")
        try:
            self._conn.execute("CREATE TABLE obs_new AS SELECT * FROM obs WHERE 1=0")
            self._conn.execute("CREATE TABLE release_new AS SELECT * FROM release WHERE 1=0")
            if obs_values:
                self._conn.executemany(
                    f"INSERT INTO obs_new VALUES ({', '.join(['?'] * 10)})", obs_values
                )
            if rel_values:
                self._conn.executemany(
                    f"INSERT INTO release_new VALUES ({', '.join(['?'] * 8)})",
                    list(rel_values.values()),
                )
            if after_insert is not None:
                after_insert()
            self._conn.execute("DROP TABLE obs")
            self._conn.execute("DROP TABLE release")
            self._conn.execute("ALTER TABLE obs_new RENAME TO obs")
            self._conn.execute("ALTER TABLE release_new RENAME TO release")
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise

        self._registry = snapshot  # COMMIT 成功后只赋值
        return len(obs_values)

    def _resolve_dirs(
        self,
        batches: Sequence[str | Path | BatchRef],
        batch_dirs: Sequence[str | Path] | None,
    ) -> list[Path]:
        first = batches[0]
        if isinstance(first, BatchRef):
            if batch_dirs is None or len(batch_dirs) != len(batches):
                raise ViewError("BATCH_SET_INVALID", "传入 BatchRef 时必须提供等长的 batch_dirs")
            for ref, item in zip(batches, batch_dirs):
                manifest = read_manifest(item)
                if manifest.dataset != ref.dataset or manifest.batch_id != ref.batch_id:
                    raise ViewError(
                        "REGISTRY_IDENTITY_MISMATCH",
                        f"{item}: 清单身份 {manifest.dataset}/{manifest.batch_id} "
                        f"与登记身份 {ref.dataset}/{ref.batch_id} 不一致",
                    )
                if ref.manifest_sha256 != _manifest_sha(Path(item)):
                    raise ViewError(
                        "REGISTRY_MISMATCH",
                        f"{item}: 清单哈希与登记值 {ref.manifest_sha256} 不一致",
                    )
            return [Path(p) for p in batch_dirs]
        return [Path(p) for p in batches]

    def _load_one(self, batch_dir: Path) -> LoadedBatch:
        loaded = load_batch(batch_dir)  # 身份/清单/数据/引用覆盖校验
        if loaded.object_name != VIEW_OBJECT:
            raise ViewError(
                "VIEW_SCOPE_UNSUPPORTED",
                f"{batch_dir}: object_name={loaded.object_name!r}，视图只接受 {VIEW_OBJECT}",
            )
        return loaded

    def _merge(self, loaded: Sequence[LoadedBatch]) -> tuple[list[list], dict[str, list]]:
        obs: dict[tuple, list] = {}
        seen_payloads: dict[tuple, tuple] = {}
        rel: dict[str, list] = {}
        signatures: dict[str, tuple] = {}

        for batch in loaded:
            for release in batch.releases.values():
                sig = _release_signature(release)
                seen = signatures.get(release.release_id)
                if seen is not None and seen != sig:
                    raise ViewError(
                        "RELEASE_CONFLICT",
                        f"release_id={release.release_id} 在多个批次中内容不一致",
                    )
                signatures[release.release_id] = sig
                rel[release.release_id] = [
                    release.release_id,
                    release.source_vintage,
                    release.availability_basis.value,
                    release.available_at.isoformat(),
                    release.available_at.timestamp(),
                    release.published_date,
                    release.source_timezone,
                    release.raw_sha256,
                ]
            for row in batch.rows:
                version_key = (
                    row["series_id"],
                    row["period_start"],
                    row["period_end"],
                    row["release_id"],
                )
                payload = (
                    row["status"],
                    row.get("source_locator"),
                    row.get("value"),
                    row.get("observation_date"),
                )
                seen = seen_payloads.get(version_key)
                if seen is not None and seen != payload:
                    raise ViewError(
                        "OBSERVATION_CONFLICT",
                        f"观测版本键 {version_key} 在同一批次集合中出现不同载荷"
                        f"（{seen} vs {payload}）",
                    )
                seen_payloads[version_key] = payload
                key = (
                    row["series_id"],
                    row["period_start"],
                    row["period_end"],
                    row["release_id"],
                    row["status"],
                    row.get("source_locator"),
                    row.get("value"),
                    row.get("observation_date"),
                )
                obs[key] = [
                    row["series_id"],
                    row["period_start"],
                    row["period_end"],
                    row["release_id"],
                    row["status"],
                    row.get("source_locator"),
                    row.get("value"),
                    row.get("observation_date"),
                    batch.object_name,
                    batch.manifest.batch_id,
                ]
        return list(obs.values()), rel

    # ------------------------------------------------------------------ #
    # 查询
    # ------------------------------------------------------------------ #
    def select_as_of(self, as_of: datetime) -> list[dict]:
        """按 release.available_at 选版；撤回行 value 恒为 NULL。"""
        if as_of.tzinfo is None:
            raise ValueError("as_of 必须带时区")
        cur = self._conn.execute(
            """
            WITH ranked AS (
                SELECT o.*, r.available_at_iso, r.available_at_epoch,
                       ROW_NUMBER() OVER (
                           PARTITION BY o.series_id, o.period_start, o.period_end, o.object_name
                           ORDER BY r.available_at_epoch DESC, o.release_id DESC
                       ) AS rn
                FROM obs o JOIN release r USING (release_id)
                WHERE r.available_at_epoch <= ?
            )
            SELECT series_id, period_start, period_end, release_id, status,
                   CASE WHEN status = 'withdrawn' THEN NULL ELSE value END AS value,
                   available_at_iso
            FROM ranked WHERE rn = 1
            ORDER BY series_id, period_start
            """,
            [as_of.timestamp()],
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, rec)) for rec in cur.fetchall()]

    def count(self) -> dict[str, int]:
        obs = self._conn.execute("SELECT count(*) FROM obs").fetchone()[0]
        rel = self._conn.execute("SELECT count(*) FROM release").fetchone()[0]
        return {"obs": obs, "release": rel}

    def table_names(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='main' ORDER BY table_name"
        ).fetchall()
        return [r[0] for r in rows]


__all__ = ["VIEW_OBJECT", "BatchRef", "ViewError", "ViewStore", "register_batches"]
