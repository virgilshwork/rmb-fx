"""fx.price_month_end 隔离取值：USD/CNY、USD/CNH 按各自日历与收盘口径；CFETS 按官方指数口径。

口径
- 先定"应有观测日"（该序列自己版本的日历里，该月最后一个 expected_value=True 的交易日），再按 as_of 选版。
- 两个双边汇率各有自己的 calendar_version 与收盘口径；CFETS 是篮子指数，单列 observed_date 与 release.available_at，
  不带 quote_direction。
- 日历不覆盖该月 → CALENDAR_UNCOVERED（与"缺报价"分开）。
- 日历明确应有报价、但该日没有可见报价 → OBSERVATION_MISSING：不回填前一交易日，也不借另一市场报价。
- 原始报价语义保留：不改写、不倒数；同一 available_at 的候选按
  (value, status, observed_date, quote_direction, time_basis, official_mom_pct) 比对，不一致即拒绝。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Sequence

import duckdb

from src.domains.rmb_fx.monthly import STATE_MISSING, STATE_VALUE, STATE_WITHDRAWN, month_window
from src.domains.rmb_fx.parquet_batch import LoadedBatch, load_batch, read_manifest
from src.domains.rmb_fx.view import BatchRef, ViewError, _manifest_sha, _release_signature

FX_OBJECT = "fx.price_month_end"
CAL_OBJECT = "ref.trading_calendar"
USDCNY = "fx.usd_cny"
USDCNH = "fx.usd_cnh"
CFETS = "cfets.rmb_index"

STATE_WITHDRAWN = "withdrawn"


@dataclass(frozen=True)
class SeriesRule:
    """序列口径：日历版本 + 收盘口径（或指数观测口径）。"""

    series_id: str
    instrument_kind: str
    calendar_version: str
    closing_basis: str
    closes_at: str          # 本地收盘/观测时刻，例如 "16:30 Asia/Shanghai"
    time_basis: str | None   # 双边汇率的取价口径；指数为 None


RULES: dict[str, SeriesRule] = {
    USDCNY: SeriesRule(
        series_id=USDCNY,
        instrument_kind="bilateral_rate",
        calendar_version="cal-cny-2026",
        closing_basis="CFETS 银行间 16:30 收盘价",
        closes_at="16:30 Asia/Shanghai (UTC+08:00)",
        time_basis="16:30 CST closing",
    ),
    USDCNH: SeriesRule(
        series_id=USDCNH,
        instrument_kind="bilateral_rate",
        calendar_version="cal-cnh-2026",
        closing_basis="香港离岸市场 17:00 收盘价",
        closes_at="17:00 Asia/Hong_Kong (UTC+08:00)",
        time_basis="17:00 HKT closing",
    ),
    CFETS: SeriesRule(
        series_id=CFETS,
        instrument_kind="index_level",
        calendar_version="cal-cfets-2026",
        closing_basis="官方 CFETS 人民币汇率指数（指数点位，非双边报价）",
        closes_at="官方发布时点（以 release.available_at 为准）",
        time_basis=None,
    ),
}

_SAFE_STYLE_COLUMNS = (
    "series_id VARCHAR, report_month DATE, release_id VARCHAR, instrument_kind VARCHAR, "
    "observed_date DATE, value DOUBLE, status VARCHAR, source_locator VARCHAR, "
    "quote_direction VARCHAR, time_basis VARCHAR, official_mom_pct DOUBLE, "
    "object_name VARCHAR, batch_id VARCHAR"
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


class FxStore:
    """fx.price_month_end + ref.trading_calendar 的隔离视图。"""

    def __init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None:
        self._conn = conn or duckdb.connect()
        self._registry: tuple[BatchRef, ...] = ()
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS fx_obs ({_SAFE_STYLE_COLUMNS})")
        self._conn.execute(f"CREATE TABLE IF NOT EXISTS cal ({_CAL_COLUMNS})")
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
        fx_values, cal_values, rel_values = self._merge(loaded)

        if isinstance(batches[0], BatchRef):
            snapshot = tuple(batches)
        else:
            snapshot = tuple(
                BatchRef(lb.manifest.dataset, lb.manifest.batch_id, _manifest_sha(Path(d)))
                for d, lb in zip(dirs, loaded)
            )

        self._conn.execute("BEGIN TRANSACTION")
        try:
            self._conn.execute("CREATE TABLE fx_new AS SELECT * FROM fx_obs WHERE 1=0")
            self._conn.execute("CREATE TABLE cal_new AS SELECT * FROM cal WHERE 1=0")
            self._conn.execute("CREATE TABLE rel_new AS SELECT * FROM release WHERE 1=0")
            if fx_values:
                self._conn.executemany(
                    f"INSERT INTO fx_new VALUES ({', '.join(['?'] * 13)})", fx_values)
            if cal_values:
                self._conn.executemany(
                    f"INSERT INTO cal_new VALUES ({', '.join(['?'] * 8)})", cal_values)
            if rel_values:
                self._conn.executemany(
                    f"INSERT INTO rel_new VALUES ({', '.join(['?'] * 8)})",
                    list(rel_values.values()))
            if after_insert is not None:
                after_insert()
            self._conn.execute("DROP TABLE fx_obs")
            self._conn.execute("DROP TABLE cal")
            self._conn.execute("DROP TABLE release")
            self._conn.execute("ALTER TABLE fx_new RENAME TO fx_obs")
            self._conn.execute("ALTER TABLE cal_new RENAME TO cal")
            self._conn.execute("ALTER TABLE rel_new RENAME TO release")
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise

        self._registry = snapshot
        return len(fx_values)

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
                        f"与登记身份 {ref.dataset}/{ref.batch_id} 不一致")
                if ref.manifest_sha256 != _manifest_sha(Path(item)):
                    raise ViewError("REGISTRY_MISMATCH", f"{item}: 清单哈希与登记值不一致")
            return [Path(p) for p in batch_dirs]
        return [Path(p) for p in batches]

    def _load_one(self, batch_dir: Path) -> LoadedBatch:
        loaded = load_batch(batch_dir)
        if loaded.object_name not in (FX_OBJECT, CAL_OBJECT):
            raise ViewError(
                "FX_SCOPE_UNSUPPORTED",
                f"{batch_dir}: object_name={loaded.object_name!r}，FX 视图只接受 "
                f"{FX_OBJECT} / {CAL_OBJECT}")
        return loaded

    def _merge(self, loaded: Sequence[LoadedBatch]):
        fx: dict[tuple, list] = {}
        cal: dict[tuple, list] = {}
        rel: dict[str, list] = {}
        signatures: dict[str, tuple] = {}
        seen: dict[tuple, tuple] = {}

        for batch in loaded:
            for release in batch.releases.values():
                sig = _release_signature(release)
                if signatures.get(release.release_id, sig) != sig:
                    raise ViewError("RELEASE_CONFLICT",
                                    f"release_id={release.release_id} 在多个批次中内容不一致")
                signatures[release.release_id] = sig
                rel[release.release_id] = [
                    release.release_id, release.source_vintage, release.availability_basis.value,
                    release.available_at.isoformat(), release.available_at.timestamp(),
                    release.published_date, release.source_timezone, release.raw_sha256,
                ]

            for row in batch.rows:
                if batch.object_name == CAL_OBJECT:
                    key = (row["calendar_version"], row["series_id"], row["calendar_date"])
                    payload = (bool(row["expected_value"]), row["basis"],
                               row["coverage_start"], row["coverage_end"])
                    if seen.get(key, payload) != payload:
                        raise ViewError("CALENDAR_CONFLICT",
                                        f"日历条目 {key} 在同一批次集合中内容不一致")
                    seen[key] = payload
                    cal[key] = [
                        row["calendar_version"], row["series_id"], row["calendar_date"],
                        bool(row["expected_value"]), row["basis"],
                        row["coverage_start"], row["coverage_end"], batch.manifest.batch_id,
                    ]
                    continue

                key = (row["series_id"], row["report_month"], row["release_id"])
                payload = (
                    row["value"], str(row["status"]), row["observed_date"],
                    row["quote_direction"], row["time_basis"], row["official_mom_pct"],
                )
                if seen.get(key, payload) != payload:
                    raise ViewError(
                        "FX_OBSERVATION_CONFLICT",
                        f"fx 版本键 {key} 在同一批次集合中出现不同载荷（{seen[key]} vs {payload}）")
                seen[key] = payload
                fx[key] = [
                    row["series_id"], row["report_month"], row["release_id"],
                    row["instrument_kind"], row["observed_date"], row["value"],
                    str(row["status"]), row["source_locator"], row["quote_direction"],
                    row["time_basis"], row["official_mom_pct"], batch.object_name,
                    batch.manifest.batch_id,
                ]
        return list(fx.values()), list(cal.values()), rel

    # ------------------------------------------------------------------ #
    def expected_observation(self, series_id: str, month: date) -> date:
        """该序列自己版本的日历里，该月最后一个应有观测日；不覆盖则 CALENDAR_UNCOVERED。"""
        rule = RULES.get(series_id)
        if rule is None:
            raise ViewError("UNKNOWN_SERIES", f"series_id={series_id!r} 未定义口径")
        window = month_window(month)
        rng = self._conn.execute(
            "SELECT min(coverage_start), max(coverage_end) FROM cal "
            "WHERE series_id = ? AND calendar_version = ?",
            [series_id, rule.calendar_version],
        ).fetchone()
        if rng is None or rng[0] is None:
            raise ViewError("CALENDAR_UNCOVERED",
                            f"{series_id} 无日历 {rule.calendar_version} 的任何条目")
        coverage_start, coverage_end = rng
        if window.period_start < coverage_start or window.period_end > coverage_end:
            raise ViewError(
                "CALENDAR_UNCOVERED",
                f"{series_id} 日历 {rule.calendar_version} 覆盖 {coverage_start}..{coverage_end}，"
                f"不含报告月 {window.period_start}..{window.period_end}",
            )
        row = self._conn.execute(
            "SELECT max(calendar_date) FROM cal WHERE series_id = ? AND calendar_version = ? "
            "AND expected_value AND calendar_date BETWEEN ? AND ?",
            [series_id, rule.calendar_version, window.period_start, window.period_end],
        ).fetchone()
        if not row or row[0] is None:
            raise ViewError(
                "CALENDAR_UNCOVERED",
                f"{series_id} {month} 日历内没有任何 expected_value=True 的观测日",
            )
        return row[0]

    def get(self, series_id: str, month: date, *, as_of: datetime | None = None) -> dict:
        rule = RULES.get(series_id)
        if rule is None:
            raise ViewError("UNKNOWN_SERIES", f"series_id={series_id!r} 未定义口径")
        window = month_window(month)
        cutoff = as_of or window.cutoff
        if cutoff.tzinfo is None:
            raise ViewError("AS_OF_NAIVE", "as_of 必须带时区")

        expected = self.expected_observation(series_id, month)  # 可能抛 CALENDAR_UNCOVERED
        base = {
            "series_id": series_id,
            "report_month": window.period_start.isoformat(),
            "expected_observed_date": expected.isoformat(),
            "as_of": cutoff.isoformat(),
            "instrument_kind": rule.instrument_kind,
            "calendar_version": rule.calendar_version,
            "closing_basis": rule.closing_basis,
            "closes_at": rule.closes_at,
        }

        cur = self._conn.execute(
            """
            SELECT release_id, value, status, observed_date, quote_direction, time_basis,
                   official_mom_pct, available_at_iso
            FROM fx_obs JOIN release USING (release_id)
            WHERE series_id = ? AND report_month = ? AND available_at_epoch <= ?
            ORDER BY available_at_epoch DESC, release_id DESC
            """,
            [series_id, window.period_start, cutoff.timestamp()],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        if not rows:
            return {**base, "state": STATE_MISSING, "value": None, "release_id": None,
                    "observed_date": None, "quote_direction": None, "time_basis": None,
                    "official_mom_pct": None, "reason": "no visible release at as_of"}

        latest = datetime.fromisoformat(rows[0]["available_at_iso"])
        tied = [r for r in rows if datetime.fromisoformat(r["available_at_iso"]) == latest]
        payloads = {
            (r["value"], r["status"], r["observed_date"], r["quote_direction"],
             r["time_basis"], r["official_mom_pct"])
            for r in tied
        }
        if len(payloads) > 1:
            raise ViewError(
                "FX_AVAILABLE_AT_AMBIGUOUS",
                f"{series_id} {month}: 最新可见时点 {latest.isoformat()} 的候选在数值/状态/"
                f"观测日/报价方向上不一致（{sorted(r['release_id'] for r in tied)}）",
            )

        # 日历明确该日应有报价：只认 observed_date == expected 的版本
        on_date = [r for r in rows if r["observed_date"] == expected]
        if not on_date:
            return {**base, "state": STATE_MISSING, "value": None, "release_id": None,
                    "observed_date": None, "quote_direction": None, "time_basis": None,
                    "official_mom_pct": None,
                    "reason": "calendar expects a quote on expected_observed_date; "
                              "no backfill from earlier business day or other market"}

        row = on_date[0]
        if row["status"] == "withdrawn":
            return {**base, "state": STATE_WITHDRAWN, "value": None,
                    "release_id": row["release_id"],
                    "observed_date": row["observed_date"].isoformat(),
                    "quote_direction": row["quote_direction"], "time_basis": row["time_basis"],
                    "official_mom_pct": None, "reason": "latest visible release withdrawn"}
        return {
            **base, "state": "suppressed" if row["status"] == "suppressed" else STATE_VALUE,
            "value": row["value"] if row["status"] == "reported" else None,
            "release_id": row["release_id"],
            "observed_date": row["observed_date"].isoformat(),
            # 原始报价语义：方向与口径原样返回，不改写、不倒数
            "quote_direction": row["quote_direction"],
            "time_basis": row["time_basis"],
            "official_mom_pct": row["official_mom_pct"],
        }

    def count(self) -> dict[str, int]:
        return {
            "fx_obs": self._conn.execute("SELECT count(*) FROM fx_obs").fetchone()[0],
            "cal": self._conn.execute("SELECT count(*) FROM cal").fetchone()[0],
            "release": self._conn.execute("SELECT count(*) FROM release").fetchone()[0],
        }


__all__ = ["CFETS", "FxStore", "RULES", "SeriesRule", "USDCNH", "USDCNY"]
