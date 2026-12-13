"""中美 10Y 利差：双序列共同观测日门禁与利差派生。

口径
- 只消费 macro.observation 与 ref.trading_calendar 两类已发布批次，逐批走 load_batch()。
- 先按日历确定当月最后一个两侧同时 expected_value=True 的共同观测日，再按同一截断时刻选版。
- 日频收益率严格三等式匹配 period_start == period_end == observation_date == 共同观测日，
  月均行与前一交易日一律不借用。
- 利差固定 cn_10y - us_10y（倒挂为负 bp），两期变动用差值，不做百分比。
"""

from __future__ import annotations

import math

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Sequence

import duckdb

from src.domains.rmb_fx.contracts import Unit
from src.domains.rmb_fx.monthly import (
    STATE_MISSING, STATE_SUPPRESSED, STATE_VALUE, STATE_WITHDRAWN, month_window,
)
from src.domains.rmb_fx.parquet_batch import LoadedBatch, load_batch, read_manifest
from src.domains.rmb_fx.view import BatchRef, ViewError, _manifest_sha, _release_signature

OBS_OBJECT = "macro.observation"
CAL_OBJECT = "ref.trading_calendar"
YIELD_SPREAD_OBJECTS = (OBS_OBJECT, CAL_OBJECT)

CN10Y = "yield.cn_10y"
US10Y = "yield.us_10y"
CN10Y_CALENDAR_VERSION = "cal-cn-bond-2026"
US10Y_CALENDAR_VERSION = "cal-us-tsy-2026"

INPUT_UNIT = Unit.PCT.value
SPREAD_UNIT = Unit.BP.value
SPREAD_FORMULA = "cn_10y - us_10y"
SPREAD_SOURCE = "computed:macro.observation"

CODE_CALENDAR_UNCOVERED = "CALENDAR_UNCOVERED"
CODE_OBSERVATION_MISSING = "OBSERVATION_MISSING"
CODE_BASE_OBSERVATION_MISSING = "BASE_OBSERVATION_MISSING"
CODE_OBSERVATION_WITHDRAWN = "OBSERVATION_WITHDRAWN"
CODE_OBSERVATION_SUPPRESSED = "OBSERVATION_SUPPRESSED"
CODE_OBSERVATION_INVALID = "OBSERVATION_INVALID"
CODE_AS_OF_NAIVE = "AS_OF_NAIVE"
CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"
CODE_YIELD_SPREAD_AMBIGUOUS = "YIELD_SPREAD_AMBIGUOUS"
CODE_YIELD_SCOPE_UNSUPPORTED = "YIELD_SCOPE_UNSUPPORTED"

STATE_AMBIGUOUS = "ambiguous"

_OBS_COLUMNS = (
    "series_id VARCHAR, period_start DATE, period_end DATE, release_id VARCHAR, status VARCHAR, "
    "source_locator VARCHAR, value DOUBLE, observation_date DATE, object_name VARCHAR, "
    "batch_id VARCHAR"
)
_CAL_COLUMNS = (
    "calendar_version VARCHAR, series_id VARCHAR, calendar_date DATE, expected_value BOOLEAN, "
    "basis VARCHAR, coverage_start DATE, coverage_end DATE, batch_id VARCHAR"
)
_REL_COLUMNS = (
    "release_id VARCHAR, source_vintage VARCHAR, availability_basis VARCHAR, "
    "available_at_iso VARCHAR, available_at_epoch DOUBLE, published_date DATE, "
    "source_timezone VARCHAR, raw_sha256 VARCHAR"
)

_STATUS_BLOCKERS = {
    "withdrawn": (STATE_WITHDRAWN, CODE_OBSERVATION_WITHDRAWN),
    "suppressed": (STATE_SUPPRESSED, CODE_OBSERVATION_SUPPRESSED),
}

__all__ = [
    "OBS_OBJECT", "CAL_OBJECT", "YIELD_SPREAD_OBJECTS",
    "CN10Y", "US10Y", "CN10Y_CALENDAR_VERSION", "US10Y_CALENDAR_VERSION",
    "INPUT_UNIT", "SPREAD_UNIT", "SPREAD_FORMULA", "SPREAD_SOURCE",
    "CODE_CALENDAR_UNCOVERED", "CODE_OBSERVATION_MISSING",
    "CODE_BASE_OBSERVATION_MISSING", "CODE_OBSERVATION_WITHDRAWN",
    "CODE_OBSERVATION_SUPPRESSED", "CODE_OBSERVATION_INVALID",
    "CODE_AS_OF_NAIVE", "CODE_BASE_MONTH_INVALID",
    "CODE_YIELD_SPREAD_AMBIGUOUS", "CODE_YIELD_SCOPE_UNSUPPORTED",
    "STATE_AMBIGUOUS", "YieldSpreadStore",
]


def _canonical_float(value):
    """载荷比较口径：NaN 归一为哨兵，避免 nan != nan 误判成两个载荷。"""
    if value is None:
        return ("none",)
    if isinstance(value, float) and math.isnan(value):
        return ("nan",)
    return ("value", float(value))


def _finite(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


class _AmbiguousSide(Exception):
    """同刻多载荷：携带侧别与说明，供上层按 strict 处置。"""

    def __init__(self, side: str, detail: str) -> None:
        super().__init__(detail)
        self.side = side
        self.detail = detail


class YieldSpreadStore:
    """macro.observation + ref.trading_calendar 的隔离视图。"""

    def __init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None:
        self._conn = conn or duckdb.connect()
        self._registry: tuple[BatchRef, ...] = ()
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS obs ({_OBS_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS cal ({_CAL_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS release ({_REL_COLUMNS})")

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        return self._conn

    @property
    def registry(self) -> tuple[BatchRef, ...]:
        return self._registry

    def count(self) -> dict[str, int]:
        def rows(table: str) -> int:
            return int(self._conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])

        return {"obs": rows("obs"), "cal": rows("cal"), "release": rows("release")}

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
        obs_values, cal_values, rel_values = self._merge(loaded)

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
            self._conn.execute("CREATE TABLE cal_new AS SELECT * FROM cal WHERE 1=0")
            self._conn.execute("CREATE TABLE release_new AS SELECT * FROM release WHERE 1=0")
            if obs_values:
                self._conn.executemany(
                    f"INSERT INTO obs_new VALUES ({', '.join(['?'] * 10)})", obs_values
                )
            if cal_values:
                self._conn.executemany(
                    f"INSERT INTO cal_new VALUES ({', '.join(['?'] * 8)})", cal_values
                )
            if rel_values:
                self._conn.executemany(
                    f"INSERT INTO release_new VALUES ({', '.join(['?'] * 8)})",
                    list(rel_values.values()),
                )
            if after_insert is not None:
                after_insert()
            self._conn.execute("DROP TABLE obs")
            self._conn.execute("DROP TABLE cal")
            self._conn.execute("DROP TABLE release")
            self._conn.execute("ALTER TABLE obs_new RENAME TO obs")
            self._conn.execute("ALTER TABLE cal_new RENAME TO cal")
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
        if loaded.object_name not in YIELD_SPREAD_OBJECTS:
            raise ViewError(
                CODE_YIELD_SCOPE_UNSUPPORTED,
                f"{batch_dir}: object_name={loaded.object_name!r}，"
                f"利差视图只接受 {YIELD_SPREAD_OBJECTS}",
            )
        return loaded

    def _merge(self, loaded: Sequence[LoadedBatch]):
        obs: dict[tuple, list] = {}
        obs_payloads: dict[tuple, tuple] = {}
        cal: dict[tuple, list] = {}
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
                    release.release_id, release.source_vintage, release.availability_basis.value,
                    release.available_at.isoformat(), release.available_at.timestamp(),
                    release.published_date, release.source_timezone, release.raw_sha256,
                ]
            if batch.object_name == CAL_OBJECT:
                for row in batch.rows:
                    key = (
                        row["calendar_version"], row["series_id"], row["calendar_date"],
                    )
                    payload = (
                        bool(row["expected_value"]), row["basis"],
                        row["coverage_start"], row["coverage_end"],
                    )
                    seen = cal.get(key)
                    if seen is not None and tuple(seen[3:7]) != payload:
                        raise ViewError(
                            "CALENDAR_CONFLICT",
                            f"日历键 {key} 在两个批次中出现不同载荷"
                            f"（{tuple(seen[3:7])} vs {payload}）",
                        )
                    cal[key] = [
                        row["calendar_version"], row["series_id"], row["calendar_date"],
                        payload[0], payload[1], payload[2], payload[3],
                        batch.manifest.batch_id,
                    ]
                continue
            for row in batch.rows:
                key = (
                    row["series_id"], row["period_start"], row["period_end"], row["release_id"],
                )
                payload = (
                    str(row["status"]), row["source_locator"],
                    _canonical_float(row.get("value")), row.get("observation_date"),
                )
                seen_payload = obs_payloads.get(key)
                if seen_payload is not None and seen_payload != payload:
                    raise ViewError(
                        "OBSERVATION_CONFLICT",
                        f"观测键 {key} 在同一批次集合中出现不同载荷"
                        f"（{seen_payload} vs {payload}）",
                    )
                obs_payloads[key] = payload
                obs[key] = [
                    row["series_id"], row["period_start"], row["period_end"],
                    row["release_id"], str(row["status"]), payload[1],
                    row.get("value"), row.get("observation_date"),
                    batch.object_name, batch.manifest.batch_id,
                ]
        return list(obs.values()), list(cal.values()), rel

    # ------------------------------------------------------------------ #
    def _cutoff(self, month: date, as_of: datetime | None) -> tuple[datetime, str]:
        window = month_window(month)
        cutoff = as_of or window.cutoff
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise ViewError(CODE_AS_OF_NAIVE, "显式 as_of 必须带时区")
        return cutoff, "explicit as_of" if as_of is not None else "month_window default"

    def _month_coverage(
        self, series_id: str, calendar_version: str, window
    ) -> None:
        spans = self._conn.execute(
            "SELECT DISTINCT coverage_start, coverage_end FROM cal "
            "WHERE series_id = ? AND calendar_version = ? "
            "ORDER BY coverage_start, coverage_end",
            [series_id, calendar_version],
        ).fetchall()
        if not spans:
            raise ViewError(
                CODE_CALENDAR_UNCOVERED,
                f"{series_id}/{calendar_version} 无任何日历行（版本缺失）",
            )
        merged: list[list[date]] = []
        for start, end in spans:
            if merged and start <= merged[-1][1] + timedelta(days=1):
                if end > merged[-1][1]:
                    merged[-1][1] = end
            else:
                merged.append([start, end])
        if not any(m[0] <= window.period_start and m[1] >= window.period_end for m in merged):
            raise ViewError(
                CODE_CALENDAR_UNCOVERED,
                f"{series_id}/{calendar_version} 对 {window.period_start.isoformat()} 所在月的"
                f"覆盖不连续（合并后 {[(m[0].isoformat(), m[1].isoformat()) for m in merged]}）",
            )

    def common_observation_date(
        self,
        month: date,
        *,
        cn_series: str = CN10Y,
        us_series: str = US10Y,
        cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
        us_calendar_version: str = US10Y_CALENDAR_VERSION,
    ) -> date:
        window = month_window(month)
        self._month_coverage(cn_series, cn_calendar_version, window)
        self._month_coverage(us_series, us_calendar_version, window)
        row = self._conn.execute(
            """
            SELECT max(c.calendar_date)
            FROM cal c JOIN cal u ON c.calendar_date = u.calendar_date
            WHERE c.series_id = ? AND c.calendar_version = ? AND c.expected_value = TRUE
              AND u.series_id = ? AND u.calendar_version = ? AND u.expected_value = TRUE
              AND c.calendar_date BETWEEN ? AND ?
            """,
            [
                cn_series, cn_calendar_version, us_series, us_calendar_version,
                window.period_start, window.period_end,
            ],
        ).fetchone()
        if row is None or row[0] is None:
            raise ViewError(
                CODE_CALENDAR_UNCOVERED,
                f"{cn_series}/{us_series} 在 {window.period_start.isoformat()} 所在月"
                f"无共同应有交易日",
            )
        return row[0]

    def _select_side(
        self, side: str, series_id: str, common_date: date, cutoff: datetime
    ) -> dict:
        rows = self._conn.execute(
            """
            SELECT o.release_id, o.status, o.value, o.observation_date, r.available_at_iso
            FROM obs o JOIN release r USING (release_id)
            WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ?
              AND o.observation_date = ?
            """,
            [series_id, common_date, common_date, common_date],
        ).fetchall()
        candidates = []
        for release_id, status, value, observation_date, iso in rows:
            available = datetime.fromisoformat(iso)
            if available <= cutoff:
                candidates.append(
                    {
                        "release_id": release_id, "status": str(status), "value": value,
                        "observation_date": observation_date, "available": available,
                        "payload": (
                            str(status), _canonical_float(value), observation_date
                        ),
                    }
                )
        if not candidates:
            return {
                "state": STATE_MISSING, "blocker_code": CODE_OBSERVATION_MISSING,
                "value": None, "release_id": None, "available_at": None,
                "detail": f"{series_id} 在共同观测日 {common_date.isoformat()} 无可见报价",
            }
        candidates.sort(key=lambda r: (r["available"], r["release_id"]), reverse=True)
        latest = candidates[0]["available"]
        tied = [r for r in candidates if r["available"] == latest]
        if len({r["payload"] for r in tied}) > 1:
            raise _AmbiguousSide(
                side,
                f"{series_id} 在共同观测日 {common_date.isoformat()} 的最新可见时点 "
                f"{latest.isoformat()} 有多个不同载荷"
                f"（{sorted(r['release_id'] for r in tied)}）",
            )
        chosen = candidates[0]
        status = chosen["status"]
        if status in _STATUS_BLOCKERS:
            state, code = _STATUS_BLOCKERS[status]
            return {
                "state": state, "blocker_code": code, "value": None,
                "release_id": chosen["release_id"],
                "available_at": chosen["available"].isoformat(),
                "detail": f"{series_id} 在 {common_date.isoformat()} 的状态为 {status}",
            }
        if status != "reported":
            return {
                "state": STATE_VALUE, "blocker_code": CODE_OBSERVATION_INVALID, "value": None,
                "release_id": chosen["release_id"],
                "available_at": chosen["available"].isoformat(),
                "detail": f"{series_id} 在 {common_date.isoformat()} 出现未知状态 {status!r}",
            }
        if not _finite(chosen["value"]):
            return {
                "state": STATE_VALUE, "blocker_code": CODE_OBSERVATION_INVALID, "value": None,
                "release_id": chosen["release_id"],
                "available_at": chosen["available"].isoformat(),
                "detail": (
                    f"{series_id} 在 {common_date.isoformat()} 的数值非有限"
                    f"（value={chosen['value']!r}），不补零"
                ),
            }
        return {
            "state": STATE_VALUE, "blocker_code": None, "value": float(chosen["value"]),
            "release_id": chosen["release_id"],
            "available_at": chosen["available"].isoformat(), "detail": None,
        }

    # ------------------------------------------------------------------ #
    def monthly_spread(
        self,
        month: date,
        *,
        as_of: datetime | None = None,
        strict: bool = False,
        cn_series: str = CN10Y,
        us_series: str = US10Y,
        cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
        us_calendar_version: str = US10Y_CALENDAR_VERSION,
    ) -> dict:
        cutoff, cutoff_source = self._cutoff(month, as_of)
        window = month_window(month)
        base = {
            "report_month": window.period_start.isoformat(),
            "as_of": cutoff.isoformat(),
            "cutoff_source": cutoff_source,
            "cn_series": cn_series,
            "us_series": us_series,
            "cn_calendar_version": cn_calendar_version,
            "us_calendar_version": us_calendar_version,
        }

        def blocked(common, cn_state, us_state, cn_sel, us_sel, code, detail) -> dict:
            if strict:
                raise ViewError(code, detail)
            return {
                **base,
                "common_observation_date": common,
                "cn_state": cn_state,
                "us_state": us_state,
                "cn_release_id": None if cn_sel is None else cn_sel.get("release_id"),
                "us_release_id": None if us_sel is None else us_sel.get("release_id"),
                "cn_available_at": None if cn_sel is None else cn_sel.get("available_at"),
                "us_available_at": None if us_sel is None else us_sel.get("available_at"),
                "cn_yield_pct": None if cn_sel is None else cn_sel.get("value"),
                "us_yield_pct": None if us_sel is None else us_sel.get("value"),
                "input_unit": INPUT_UNIT,
                "unit": SPREAD_UNIT,
                "spread_formula": SPREAD_FORMULA,
                "spread_pct": None,
                "spread_bp": None,
                "spread_source": None,
                "spread_status": "blocked",
                "blocker_code": code,
                "blocker_detail": detail,
            }

        try:
            common = self.common_observation_date(
                month, cn_series=cn_series, us_series=us_series,
                cn_calendar_version=cn_calendar_version,
                us_calendar_version=us_calendar_version,
            )
        except ViewError as exc:
            if exc.code != CODE_CALENDAR_UNCOVERED:
                raise
            return blocked(None, None, None, None, None, exc.code, exc.message)

        cn_sel = us_sel = None
        try:
            cn_sel = self._select_side("cn", cn_series, common, cutoff)
        except _AmbiguousSide as exc:
            return blocked(
                common.isoformat(), STATE_AMBIGUOUS, None, None, None,
                CODE_YIELD_SPREAD_AMBIGUOUS, exc.detail,
            )
        try:
            us_sel = self._select_side("us", us_series, common, cutoff)
        except _AmbiguousSide as exc:
            return blocked(
                common.isoformat(), cn_sel["state"], STATE_AMBIGUOUS, cn_sel, None,
                CODE_YIELD_SPREAD_AMBIGUOUS, exc.detail,
            )

        for sel in (cn_sel, us_sel):
            if sel["blocker_code"] is not None:
                return blocked(
                    common.isoformat(), cn_sel["state"], us_sel["state"],
                    cn_sel, us_sel, sel["blocker_code"], sel["detail"],
                )

        cn_yield = cn_sel["value"]
        us_yield = us_sel["value"]
        spread_pct = cn_yield - us_yield
        return {
            **base,
            "common_observation_date": common.isoformat(),
            "cn_state": cn_sel["state"],
            "us_state": us_sel["state"],
            "cn_release_id": cn_sel["release_id"],
            "us_release_id": us_sel["release_id"],
            "cn_available_at": cn_sel["available_at"],
            "us_available_at": us_sel["available_at"],
            "cn_yield_pct": cn_yield,
            "us_yield_pct": us_yield,
            "input_unit": INPUT_UNIT,
            "unit": SPREAD_UNIT,
            "spread_formula": SPREAD_FORMULA,
            "spread_pct": spread_pct,
            "spread_bp": spread_pct * 100.0,
            "spread_source": SPREAD_SOURCE,
            "spread_status": "ok",
            "blocker_code": None,
            "blocker_detail": None,
        }

    def compute_spread_change(
        self,
        month: date,
        *,
        base_month: date | None = None,
        as_of: datetime | None = None,
        strict: bool = False,
        cn_series: str = CN10Y,
        us_series: str = US10Y,
        cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
        us_calendar_version: str = US10Y_CALENDAR_VERSION,
    ) -> dict:
        curr_window = month_window(month)
        curr_start = curr_window.period_start
        if base_month is not None:
            base_start = month_window(base_month).period_start
        else:
            base_start = (curr_start - timedelta(days=1)).replace(day=1)
        if base_start >= curr_start:
            raise ViewError(
                CODE_BASE_MONTH_INVALID,
                f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}",
            )
        cutoff, cutoff_source = self._cutoff(month, as_of)
        kwargs = dict(
            cn_series=cn_series, us_series=us_series,
            cn_calendar_version=cn_calendar_version,
            us_calendar_version=us_calendar_version,
        )
        base = self.monthly_spread(base_start, as_of=cutoff, strict=False, **kwargs)
        current = self.monthly_spread(curr_start, as_of=cutoff, strict=False, **kwargs)

        result = {
            "report_month": curr_start.isoformat(),
            "base_month": base_start.isoformat(),
            "as_of": cutoff.isoformat(),
            "cutoff_source": cutoff_source,
            "cn_series": cn_series,
            "us_series": us_series,
            "cn_calendar_version": cn_calendar_version,
            "us_calendar_version": us_calendar_version,
            "unit": SPREAD_UNIT,
            "spread_formula": SPREAD_FORMULA,
            "base_common_observation_date": base["common_observation_date"],
            "current_common_observation_date": current["common_observation_date"],
            "base_spread_status": base["spread_status"],
            "current_spread_status": current["spread_status"],
            "base_spread_bp": base["spread_bp"],
            "current_spread_bp": current["spread_bp"],
        }

        blocker_code = None
        blocker_detail = None
        if base["spread_status"] != "ok":
            blocker_code = base["blocker_code"]
            if blocker_code == CODE_OBSERVATION_MISSING:
                blocker_code = CODE_BASE_OBSERVATION_MISSING
            blocker_detail = f"基期 {base_start.isoformat()}: {base['blocker_detail']}"
        elif current["spread_status"] != "ok":
            blocker_code = current["blocker_code"]
            blocker_detail = f"当期 {curr_start.isoformat()}: {current['blocker_detail']}"

        if blocker_code is not None:
            if strict:
                raise ViewError(blocker_code, blocker_detail)
            return {
                **result,
                "spread_change_bp": None,
                "change_source": None,
                "change_status": "blocked",
                "blocker_code": blocker_code,
                "blocker_detail": blocker_detail,
            }

        return {
            **result,
            "spread_change_bp": current["spread_bp"] - base["spread_bp"],
            "change_source": SPREAD_SOURCE,
            "change_status": "ok",
            "blocker_code": None,
            "blocker_detail": None,
        }
