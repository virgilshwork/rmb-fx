"""隔离 DuckDB 视图：只消费已校验的批次。

约束
- 输入是**显式批次集合**；每批通过 load_batch() 取得行与已校验 release 映射。
- 不扫 Parquet、不自动发现或筛选批次。
- 全部批次先校验，再写库；任一批次失败则整次加载失败，库内既有结果保持不变。
- 按时点选版用 release.available_at（epoch 秒），不用批次 published_at。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Sequence

import duckdb

from src.domains.rmb_fx.parquet_batch import (
    BatchReadError,
    LoadedBatch,
    load_batch,
)

_OBS_COLUMNS = (
    "series_id VARCHAR, period_start DATE, period_end DATE, release_id VARCHAR, "
    "status VARCHAR, source_locator VARCHAR, value DOUBLE, observation_date DATE, "
    "object_name VARCHAR, batch_id VARCHAR"
)
_REL_COLUMNS = (
    "release_id VARCHAR, source_vintage VARCHAR, availability_basis VARCHAR, "
    "available_at_iso VARCHAR, available_at_epoch DOUBLE, published_date DATE, "
    "source_timezone VARCHAR"
)


class ViewStore:
    """一个隔离的 DuckDB 视图；只接受 load_batch() 校验通过的批次。"""

    def __init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None:
        self._conn = conn or duckdb.connect()
        self._ensure_empty()

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        return self._conn

    def _ensure_empty(self) -> None:
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS obs ({_OBS_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS release ({_REL_COLUMNS})")

    # ------------------------------------------------------------------ #
    # 加载
    # ------------------------------------------------------------------ #
    def load(self, batches: Sequence[str | Path]) -> int:
        """加载显式批次集合；全量校验通过后才写库，返回观测行数。"""
        loaded: list[LoadedBatch] = [load_batch(b) for b in batches]  # 任一批失败 → 此处抛出，库未动

        obs_values: list[list] = []
        rel_values: dict[str, list] = {}
        for batch in loaded:
            for row in batch.rows:
                obs_values.append(
                    [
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
                )
            for release in batch.releases.values():
                rel_values[release.release_id] = [
                    release.release_id,
                    release.source_vintage,
                    release.availability_basis.value,
                    release.available_at.isoformat(),
                    release.available_at.timestamp(),
                    release.published_date,
                    release.source_timezone,
                ]

        self._conn.execute("BEGIN TRANSACTION")
        try:
            self._conn.execute("CREATE TABLE obs_new AS SELECT * FROM obs WHERE 1=0")
            self._conn.execute("CREATE TABLE release_new AS SELECT * FROM release WHERE 1=0")
            if obs_values:
                placeholders = ", ".join(["?"] * 10)
                self._conn.executemany(f"INSERT INTO obs_new VALUES ({placeholders})", obs_values)
            if rel_values:
                placeholders = ", ".join(["?"] * 7)
                self._conn.executemany(
                    f"INSERT INTO release_new VALUES ({placeholders})", list(rel_values.values())
                )
            self._conn.execute("DROP TABLE obs")
            self._conn.execute("DROP TABLE release")
            self._conn.execute("ALTER TABLE obs_new RENAME TO obs")
            self._conn.execute("ALTER TABLE release_new RENAME TO release")
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        return len(obs_values)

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


__all__ = ["ViewStore"]
