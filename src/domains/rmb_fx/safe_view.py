"""SAFE 两张表的隔离取值：只接受 safe.crossborder_monthly / safe.fx_conversion_monthly。

口径
- 显式批次集合，逐批走 load_batch()；不自动发现、不扫 Parquet。
- 报告月份与显式 as_of 分开：默认 as_of = 月末 23:59:59.999999（UTC+08:00，含边界），可显式覆盖。
- 选版依据 release.available_at（不用批次 published_at）。
- 分组键 (item, scope, currency) 严格照 business_key 来查，不跨组取值。
- 三态 + 源端显式缺数分开报：value / withdrawn / suppressed / missing。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Sequence

import duckdb

from src.domains.rmb_fx.monthly import (
    STATE_MISSING, STATE_SUPPRESSED, STATE_VALUE, STATE_WITHDRAWN, month_window,
)
from src.domains.rmb_fx.parquet_batch import LoadedBatch, load_batch, read_manifest
from src.domains.rmb_fx.view import BatchRef, ViewError, _manifest_sha, _release_signature

CROSSBORDER = "safe.crossborder_monthly"
CONVERSION = "safe.fx_conversion_monthly"
SAFE_OBJECTS = (CROSSBORDER, CONVERSION)

_SAFE_COLUMNS = (
    "period_month DATE, item VARCHAR, scope VARCHAR, currency VARCHAR, release_id VARCHAR, "
    "status VARCHAR, amount_a DOUBLE, amount_b DOUBLE, object_name VARCHAR, batch_id VARCHAR"
)
_REL_COLUMNS = (
    "release_id VARCHAR, source_vintage VARCHAR, availability_basis VARCHAR, "
    "available_at_iso VARCHAR, available_at_epoch DOUBLE, published_date DATE, "
    "source_timezone VARCHAR, raw_sha256 VARCHAR"
)


class SafeStore:
    """SAFE 两张表的隔离视图（与 macro 视图互不接受对方的对象）。"""

    def __init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None:
        self._conn = conn or duckdb.connect()
        self._registry: tuple[BatchRef, ...] = ()
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS safe_obs ({_SAFE_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS release ({_REL_COLUMNS})")

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        return self._conn

    @property
    def registry(self) -> tuple[BatchRef, ...]:
        return self._registry

    # ------------------------------------------------------------------ #
    def load(
        self,
        batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
        after_insert: Callable[[], None] | None = None,
    ) -> int:
        if not batches:
            raise ViewError("BATCH_SET_EMPTY", "显式批次集合不能为空")
        dirs = self._resolve_dirs(batches, batch_dirs)
        loaded = [self._load_one(d) for d in dirs]
        obs_values, rel_values = self._merge(loaded)

        if isinstance(batches[0], BatchRef):
            snapshot = tuple(batches)
        else:
            snapshot = tuple(
                BatchRef(lb.manifest.dataset, lb.manifest.batch_id, _manifest_sha(Path(d)))
                for d, lb in zip(dirs, loaded)
            )

        self._conn.execute("BEGIN TRANSACTION")
        try:
            self._conn.execute("CREATE TABLE safe_obs_new AS SELECT * FROM safe_obs WHERE 1=0")
            self._conn.execute("CREATE TABLE release_new AS SELECT * FROM release WHERE 1=0")
            if obs_values:
                self._conn.executemany(
                    f"INSERT INTO safe_obs_new VALUES ({', '.join(['?'] * 10)})", obs_values
                )
            if rel_values:
                self._conn.executemany(
                    f"INSERT INTO release_new VALUES ({', '.join(['?'] * 8)})",
                    list(rel_values.values()),
                )
            if after_insert is not None:
                after_insert()
            self._conn.execute("DROP TABLE safe_obs")
            self._conn.execute("DROP TABLE release")
            self._conn.execute("ALTER TABLE safe_obs_new RENAME TO safe_obs")
            self._conn.execute("ALTER TABLE release_new RENAME TO release")
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise

        self._registry = snapshot
        return len(obs_values)

    def _resolve_dirs(self, batches, batch_dirs) -> list[Path]:
        if isinstance(batches[0], BatchRef):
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
                    raise ViewError("REGISTRY_MISMATCH", f"{item}: 清单哈希与登记值不一致")
            return [Path(p) for p in batch_dirs]
        return [Path(p) for p in batches]

    def _load_one(self, batch_dir: Path) -> LoadedBatch:
        loaded = load_batch(batch_dir)
        if loaded.object_name not in SAFE_OBJECTS:
            raise ViewError(
                "SAFE_SCOPE_UNSUPPORTED",
                f"{batch_dir}: object_name={loaded.object_name!r}，SAFE 视图只接受 {SAFE_OBJECTS}",
            )
        return loaded

    def _merge(self, loaded: Sequence[LoadedBatch]) -> tuple[list[list], dict[str, list]]:
        obs: dict[tuple, list] = {}
        rel: dict[str, list] = {}
        signatures: dict[str, tuple] = {}
        seen_payloads: dict[tuple, tuple] = {}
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
                    release.release_id, release.source_vintage, release.availability_basis.value,
                    release.available_at.isoformat(), release.available_at.timestamp(),
                    release.published_date, release.source_timezone, release.raw_sha256,
                ]
            for row in batch.rows:
                amount_a = row.get("income_mn", row.get("settlement_mn"))
                amount_b = row.get("expenditure_mn", row.get("sale_mn"))
                key = (
                    batch.object_name, row["period_month"], row["item"], str(row["scope"]),
                    row["currency"], row["release_id"],
                )
                payload = (str(row["status"]), amount_a, amount_b)
                seen = seen_payloads.get(key)
                if seen is not None and seen != payload:
                    raise ViewError(
                        "SAFE_OBSERVATION_CONFLICT",
                        f"{batch.object_name} 版本键 {key[1:]} 在同一批次集合中出现不同载荷"
                        f"（{seen} vs {payload}）",
                    )
                seen_payloads[key] = payload
                obs[key] = [
                    row["period_month"], row["item"], str(row["scope"]), row["currency"],
                    row["release_id"], str(row["status"]), amount_a, amount_b,
                    batch.object_name, batch.manifest.batch_id,
                ]
        return list(obs.values()), rel

    # ------------------------------------------------------------------ #
    def monthly(
        self,
        object_name: str,
        month: date,
        *,
        item: str,
        scope: str,
        currency: str,
        as_of: datetime | None = None,
    ) -> dict:
        if object_name not in SAFE_OBJECTS:
            raise ViewError("SAFE_SCOPE_UNSUPPORTED", f"object_name={object_name!r} 不在 SAFE 范围")
        window = month_window(month)
        cutoff = as_of or window.cutoff
        if cutoff.tzinfo is None:
            raise ViewError("AS_OF_NAIVE", "显式 as_of 必须带时区")
        cur = self._conn.execute(
            """
            SELECT release_id, status, amount_a, amount_b, available_at_iso, available_at_epoch
            FROM safe_obs JOIN release USING (release_id)
            WHERE object_name = ? AND period_month = ? AND item = ? AND scope = ? AND currency = ?
              AND available_at_epoch <= ?
            ORDER BY available_at_epoch DESC, release_id DESC
            """,
            [object_name, window.period_start, item, scope, currency, cutoff.timestamp()],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        base = {
            "object_name": object_name,
            "month": month.replace(day=1).isoformat(),
            "as_of": cutoff.isoformat(),
            "cutoff_source": "explicit as_of" if as_of is not None else "month_window default",
            "group": {"item": item, "scope": scope, "currency": currency},
        }
        if not rows:
            return {**base, "state": STATE_MISSING, "release_id": None, "available_at": None,
                    "income_or_settlement_mn": None, "expenditure_or_sale_mn": None}
        latest = datetime.fromisoformat(rows[0]["available_at_iso"])
        tied = [r for r in rows if datetime.fromisoformat(r["available_at_iso"]) == latest]
        # 载荷不含 release_id：不同 release 在同一时点给出相同载荷不算歧义
        if len({(r["status"], r["amount_a"], r["amount_b"]) for r in tied}) > 1:
            raise ViewError(
                "SAFE_AVAILABLE_AT_AMBIGUOUS",
                f"{object_name}/{item}/{scope}/{currency} {month}: 最新可见时点 {latest.isoformat()} "
                f"有多个不同载荷（{sorted(r['release_id'] for r in tied)}），不靠选版顺序决定",
            )
        row = rows[0]
        state = {
            "withdrawn": STATE_WITHDRAWN,
            "suppressed": STATE_SUPPRESSED,
        }.get(row["status"], STATE_VALUE)
        return {
            **base,
            "state": state,
            "release_id": row["release_id"],
            "available_at": latest.isoformat(),
            "income_or_settlement_mn": None if state != STATE_VALUE else row["amount_a"],
            "expenditure_or_sale_mn": None if state != STATE_VALUE else row["amount_b"],
        }

    def count(self) -> dict[str, int]:
        return {
            "safe_obs": self._conn.execute("SELECT count(*) FROM safe_obs").fetchone()[0],
            "release": self._conn.execute("SELECT count(*) FROM release").fetchone()[0],
        }


__all__ = ["CROSSBORDER", "CONVERSION", "SAFE_OBJECTS", "SafeStore"]
