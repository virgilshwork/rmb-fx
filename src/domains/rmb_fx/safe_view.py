"""SAFE 两张表的隔离取值：只接受 safe.crossborder_monthly / safe.fx_conversion_monthly。

口径
- 显式批次集合，逐批走 load_batch()；不自动发现、不扫 Parquet。
- 报告月份与显式 as_of 分开：默认 as_of = 月末 23:59:59.999999（UTC+08:00，含边界），可显式覆盖。
- 选版依据 release.available_at（不用批次 published_at）。
- 分组键 (item, scope, currency) 严格照 business_key 来查，不跨组取值。
- 三态 + 源端显式缺数分开报：value / withdrawn / suppressed / missing。
"""

from __future__ import annotations

import math

from dataclasses import dataclass
from datetime import date, datetime, timedelta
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

CODE_SAFE_OBSERVATION_MISSING = "SAFE_OBSERVATION_MISSING"
CODE_SAFE_OBSERVATION_WITHDRAWN = "SAFE_OBSERVATION_WITHDRAWN"
CODE_SAFE_OBSERVATION_SUPPRESSED = "SAFE_OBSERVATION_SUPPRESSED"
CODE_SAFE_PAIR_INCOMPLETE = "SAFE_PAIR_INCOMPLETE"
CODE_SAFE_BASE_OBSERVATION_MISSING = "SAFE_BASE_OBSERVATION_MISSING"
CODE_SAFE_BASE_MONTH_INVALID = "SAFE_BASE_MONTH_INVALID"

_NET_METRIC = {
    CROSSBORDER: "net_crossborder_mn",
    CONVERSION: "net_conversion_mn",
}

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

    # ------------------------------------------------------------------ #
    def monthly_net(
        self,
        object_name: str,
        month: date,
        *,
        item: str,
        scope: str,
        currency: str,
        as_of: datetime | None = None,
        strict: bool = False,
    ) -> dict:
        """单期净额派生：结售汇 net=settlement-sale，涉外收付 net=income-expenditure。

        阻断时绝不补零、绝不借值、绝不复活撤回值；strict=True 直接抛 ViewError。
        """
        got = self.monthly(
            object_name, month, item=item, scope=scope, currency=currency, as_of=as_of
        )
        metric_name = _NET_METRIC[object_name]
        a = got["income_or_settlement_mn"]
        b = got["expenditure_or_sale_mn"]
        blocker_code = None
        if got["state"] == STATE_MISSING:
            blocker_code = CODE_SAFE_OBSERVATION_MISSING
        elif got["state"] == STATE_WITHDRAWN:
            blocker_code = CODE_SAFE_OBSERVATION_WITHDRAWN
        elif got["state"] == STATE_SUPPRESSED:
            blocker_code = CODE_SAFE_OBSERVATION_SUPPRESSED
        elif not (
            isinstance(a, (int, float))
            and isinstance(b, (int, float))
            and math.isfinite(a)
            and math.isfinite(b)
        ):
            blocker_code = CODE_SAFE_PAIR_INCOMPLETE

        if blocker_code is not None:
            detail = (
                f"{object_name}/{item}/{scope}/{currency} {got['month']}: {blocker_code}"
                f"（state={got['state']}，release_id={got['release_id']!r}，as_of={got['as_of']}）"
            )
            if strict:
                raise ViewError(blocker_code, detail)
            return {
                **got,
                "metric_name": metric_name,
                "net_mn": None,
                "net_source": None,
                "net_status": "blocked",
                "blocker_code": blocker_code,
                "blocker_detail": detail,
            }

        return {
            **got,
            "metric_name": metric_name,
            "net_mn": a - b,
            "net_source": f"computed:{object_name}",
            "net_status": "ok",
            "blocker_code": None,
            "blocker_detail": None,
        }

    def compute_net_change(
        self,
        object_name: str,
        month: date,
        *,
        item: str,
        scope: str,
        currency: str,
        base_month: date | None = None,
        as_of: datetime | None = None,
        strict: bool = False,
    ) -> dict:
        """两期净额差：net_change=current_net-base_net，基期缺省为上月。

        流量净额可正可负或为零，一律用差值，不计算易除零或符号失真的百分比。
        """
        if object_name not in SAFE_OBJECTS:
            raise ViewError(
                "SAFE_SCOPE_UNSUPPORTED", f"object_name={object_name!r} 不在 SAFE 范围"
            )
        curr_window = month_window(month)
        curr_start = curr_window.period_start
        if base_month is not None:
            base_start = month_window(base_month).period_start
        else:
            base_start = (curr_start - timedelta(days=1)).replace(day=1)
        if base_start >= curr_start:
            raise ViewError(
                CODE_SAFE_BASE_MONTH_INVALID,
                f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}",
            )
        cutoff = as_of or curr_window.cutoff
        if cutoff.tzinfo is None:
            raise ViewError("AS_OF_NAIVE", "显式 as_of 必须带时区")

        base = self.monthly_net(
            object_name, base_start, item=item, scope=scope, currency=currency,
            as_of=cutoff, strict=False,
        )
        current = self.monthly_net(
            object_name, curr_start, item=item, scope=scope, currency=currency,
            as_of=cutoff, strict=False,
        )

        result = {
            "object_name": object_name,
            "metric_name": base["metric_name"],
            "report_month": curr_start.isoformat(),
            "base_month": base_start.isoformat(),
            "as_of": cutoff.isoformat(),
            "cutoff_source": "explicit as_of" if as_of is not None else "month_window default",
            "group": {"item": item, "scope": scope, "currency": currency},
            "base_state": base["state"],
            "current_state": current["state"],
            "base_net_mn": base["net_mn"],
            "current_net_mn": current["net_mn"],
        }

        blocker_code = None
        blocker_detail = None
        if base["net_status"] != "ok":
            blocker_code = base["blocker_code"]
            if blocker_code == CODE_SAFE_OBSERVATION_MISSING:
                blocker_code = CODE_SAFE_BASE_OBSERVATION_MISSING
            blocker_detail = f"基期 {base_start.isoformat()}: {base['blocker_detail']}"
        elif current["net_status"] != "ok":
            blocker_code = current["blocker_code"]
            blocker_detail = f"当期 {curr_start.isoformat()}: {current['blocker_detail']}"

        if blocker_code is not None:
            if strict:
                raise ViewError(blocker_code, blocker_detail)
            return {
                **result,
                "net_change_mn": None,
                "change_source": None,
                "change_status": "blocked",
                "blocker_code": blocker_code,
                "blocker_detail": blocker_detail,
            }

        return {
            **result,
            "net_change_mn": current["net_mn"] - base["net_mn"],
            "change_source": f"computed:{object_name}",
            "change_status": "ok",
            "blocker_code": None,
            "blocker_detail": None,
        }

    def rolling_net_3m(
        self,
        object_name: str,
        month: date,
        *,
        item: str,
        scope: str,
        currency: str,
        as_of: datetime | None = None,
        strict: bool = False,
    ) -> dict:
        """连续三个月滚动净额：统一 as_of 截面，缺任一月绝不拼凑 1–2 月残缺加总。"""
        if object_name not in SAFE_OBJECTS:
            raise ViewError(
                "SAFE_SCOPE_UNSUPPORTED", f"object_name={object_name!r} 不在 SAFE 范围"
            )
        curr_window = month_window(month)
        m2 = curr_window.period_start
        m0 = _shift_month(m2, -2)
        m1 = _shift_month(m2, -1)
        months = (m0, m1, m2)
        cutoff = curr_window.cutoff if as_of is None else as_of
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise ViewError("AS_OF_NAIVE", "显式 as_of 必须带时区")
        cutoff_source = "explicit as_of" if as_of is not None else "month_window default"

        results = [
            self.monthly_net(
                object_name, m, item=item, scope=scope, currency=currency,
                as_of=cutoff, strict=False,
            )
            for m in months
        ]
        window_months = [m.isoformat() for m in months]
        monthly_states = {
            m.isoformat(): res["state"] for m, res in zip(months, results)
        }
        monthly_nets = {
            m.isoformat(): (
                _normalize_zero(float(res["net_mn"]))
                if res["net_status"] == "ok"
                and res["net_mn"] is not None
                and not isinstance(res["net_mn"], bool)
                and math.isfinite(res["net_mn"])
                else None
            )
            for m, res in zip(months, results)
        }
        base = {
            "object_name": object_name,
            "metric_name": results[0]["metric_name"],
            "report_month": m2.isoformat(),
            "window_months": window_months,
            "as_of": cutoff.isoformat(),
            "cutoff_source": cutoff_source,
            "group": {"item": item, "scope": scope, "currency": currency},
            "monthly_states": monthly_states,
            "monthly_nets": monthly_nets,
        }

        blocker_code = None
        blocker_detail = None
        for m, res in zip(months, results):
            net_mn = res["net_mn"]
            if (
                res["net_status"] != "ok"
                or net_mn is None
                or isinstance(net_mn, bool)
                or not math.isfinite(net_mn)
            ):
                blocker_code = res["blocker_code"] or CODE_SAFE_PAIR_INCOMPLETE
                blocker_detail = (
                    f"滚动3月窗口首个阻断月份 {m.isoformat()}: {res['blocker_detail']}"
                )
                break

        if blocker_code is None:
            total = sum(float(res["net_mn"]) for res in results)
            avg = total / 3.0
            if not (math.isfinite(total) and math.isfinite(avg)):
                blocker_code = CODE_SAFE_PAIR_INCOMPLETE
                blocker_detail = "滚动3月窗口合计或均值非有限"
        if blocker_code is not None:
            if strict:
                raise ViewError(blocker_code, blocker_detail)
            return {
                **base,
                "rolling_net_3m_mn": None,
                "rolling_avg_3m_mn": None,
                "rolling_source": None,
                "rolling_status": "blocked",
                "blocker_code": blocker_code,
                "blocker_detail": blocker_detail,
            }
        return {
            **base,
            "rolling_net_3m_mn": _normalize_zero(total),
            "rolling_avg_3m_mn": _normalize_zero(avg),
            "rolling_source": f"computed_3m:{object_name}",
            "rolling_status": "ok",
            "blocker_code": None,
            "blocker_detail": None,
        }

    def count(self) -> dict[str, int]:
        return {
            "safe_obs": self._conn.execute("SELECT count(*) FROM safe_obs").fetchone()[0],
            "release": self._conn.execute("SELECT count(*) FROM release").fetchone()[0],
        }


def _shift_month(first: date, delta_months: int) -> date:
    total = first.year * 12 + (first.month - 1) + delta_months
    year, month_idx = divmod(total, 12)
    return date(year, month_idx + 1, 1)


def _normalize_zero(value: float) -> float:
    return 0.0 if value == 0.0 else float(value)


__all__ = [
    "CROSSBORDER", "CONVERSION", "SAFE_OBJECTS", "SafeStore",
    "CODE_SAFE_OBSERVATION_MISSING", "CODE_SAFE_OBSERVATION_WITHDRAWN",
    "CODE_SAFE_OBSERVATION_SUPPRESSED", "CODE_SAFE_PAIR_INCOMPLETE",
    "CODE_SAFE_BASE_OBSERVATION_MISSING", "CODE_SAFE_BASE_MONTH_INVALID",
]
