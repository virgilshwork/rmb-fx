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

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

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

CODE_CALENDAR_UNCOVERED = "CALENDAR_UNCOVERED"
CODE_OBSERVATION_MISSING = "OBSERVATION_MISSING"
CODE_FX_BASIS_MISMATCH = "FX_BASIS_MISMATCH"
CODE_BASE_OBSERVATION_MISSING = "BASE_OBSERVATION_MISSING"
CODE_OBSERVATION_WITHDRAWN = "OBSERVATION_WITHDRAWN"
CODE_OBSERVATION_SUPPRESSED = "OBSERVATION_SUPPRESSED"
CODE_BASE_VALUE_ZERO = "BASE_VALUE_ZERO"
CODE_CURRENT_VALUE_ZERO = "CURRENT_VALUE_ZERO"

#: 双边汇率的人民币升幅公式字面量（下游以精确字符串匹配，勿改）
FORMULA_CNY_PER_USD = "base / current - 1"
FORMULA_USD_PER_CNY = "current / base - 1"
CODE_FLASH_BLOCKED = "FLASH_BLOCKED"
CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"

_PLACEHOLDER_MARKERS = ("example/", "example.", "fixture", "invalid")
_GENERIC_CAL_BASIS = {"", "official calendar", "calendar", "synthetic", "fixture"}


def classify_provenance(cal_basis: str | None, release_meta: Mapping[str, Any] | None) -> str:
    """把一条 (序列, 月份) 的日历与发布时点来源分成两档：合成夹具 / 可核对来源。

    - synthetic_fixture：日历口径为空或合成占位（official calendar / fixture / synthetic），
      或 release 缺失、来源 URL 是 example/fixture/invalid 占位、raw_uri 是 file://fixture/。
    - verifiable_source：availability_basis 为 verified_timestamp / verified_date_only，
      且 source_url 指向非占位来源、raw_uri 非 fixture、raw_sha256 非空、日历口径写明真实出处。
    """
    basis = (cal_basis or "").strip()
    basis_l = basis.lower()
    if (not basis) or basis_l in _GENERIC_CAL_BASIS or any(k in basis_l for k in ("synthetic", "fixture")):
        return "synthetic_fixture"
    if release_meta is None:
        return "synthetic_fixture"

    availability = str(release_meta.get("availability_basis") or "").lower()
    source_url = str(release_meta.get("source_url") or "")
    raw_uri = str(release_meta.get("raw_uri") or "")
    raw_sha = str(release_meta.get("raw_sha256") or "")
    placeholder = any(k in source_url.lower() for k in _PLACEHOLDER_MARKERS) or \
        raw_uri.lower().startswith("file://fixture/")
    if placeholder:
        return "synthetic_fixture"
    if availability in ("verified_timestamp", "verified_date_only") and source_url and raw_uri and raw_sha:
        return "verifiable_source"
    return "synthetic_fixture"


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
    "source_timezone VARCHAR, raw_sha256 VARCHAR, source_url VARCHAR, raw_uri VARCHAR"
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
                rel_rows = list(rel_values.values())
                self._conn.executemany(
                    f"INSERT INTO rel_new VALUES ({', '.join(['?'] * len(rel_rows[0]))})",
                    rel_rows)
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
                    release.source_url, release.raw_uri,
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
        spans = self._conn.execute(
            "SELECT DISTINCT coverage_start, coverage_end FROM cal "
            "WHERE series_id = ? AND calendar_version = ? "
            "ORDER BY coverage_start, coverage_end",
            [series_id, rule.calendar_version],
        ).fetchall()
        if not spans:
            raise ViewError(CODE_CALENDAR_UNCOVERED,
                            f"{series_id} 无日历 {rule.calendar_version} 的任何条目")
        merged: list[list[date]] = []
        for start, end in spans:
            if merged and start <= merged[-1][1] + timedelta(days=1):
                if end > merged[-1][1]:
                    merged[-1][1] = end
            else:
                merged.append([start, end])
        if not any(m[0] <= window.period_start and m[1] >= window.period_end for m in merged):
            spans_txt = "、".join(f"{m[0]}..{m[1]}" for m in merged)
            raise ViewError(
                CODE_CALENDAR_UNCOVERED,
                f"{series_id} 日历 {rule.calendar_version} 覆盖 {spans_txt}，"
                f"不含报告月 {window.period_start}..{window.period_end}",
            )
        row = self._conn.execute(
            "SELECT max(calendar_date) FROM cal WHERE series_id = ? AND calendar_version = ? "
            "AND expected_value AND calendar_date BETWEEN ? AND ?",
            [series_id, rule.calendar_version, window.period_start, window.period_end],
        ).fetchone()
        if not row or row[0] is None:
            raise ViewError(
                CODE_CALENDAR_UNCOVERED,
                f"{series_id} {month} 日历内没有任何 expected_value=True 的观测日",
            )
        return row[0]

    def get(self, series_id: str, month: date, *, as_of: datetime | None = None,
            require_observation: bool = False) -> dict:
        """取该月可见值。

        require_observation=False（默认）：缺报价返回 state=missing 并带
        error_code=OBSERVATION_MISSING，向后兼容。
        require_observation=True：缺报价直接抛 ViewError(OBSERVATION_MISSING)，
        以便调用方把\"日历不覆盖\"与\"应有报价缺失\"两种阻断分开处理。
        """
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
            "error_code": None,
        }

        cur = self._conn.execute(
            """
            SELECT series_id, instrument_kind, release_id, value, status, observed_date,
                   quote_direction, time_basis, official_mom_pct, available_at_iso
            FROM fx_obs JOIN release USING (release_id)
            WHERE series_id = ? AND report_month = ? AND available_at_epoch <= ?
            ORDER BY available_at_epoch DESC, release_id DESC
            """,
            [series_id, window.period_start, cutoff.timestamp()],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        if not rows:
            return self._observation_missing(
                base, series_id, expected, require_observation, "no visible release at as_of")

        # 先定观测日：只认该序列日历指定日的候选（其他观测日的噪音不得参与选版）
        on_date = [r for r in rows if r["observed_date"] == expected]
        if not on_date:
            return self._observation_missing(
                base, series_id, expected, require_observation,
                "calendar expects a quote on expected_observed_date")

        # 再按时点选版：应有观测日上的最新可用时点，比对同刻候选的完整业务载荷
        latest = datetime.fromisoformat(on_date[0]["available_at_iso"])
        tied = [r for r in rows if datetime.fromisoformat(r["available_at_iso"]) == latest]
        payloads = {
            (r["value"], r["status"], r["observed_date"], r["instrument_kind"],
             r["quote_direction"], r["time_basis"], r["official_mom_pct"])
            for r in tied
        }
        if len(payloads) > 1:
            raise ViewError(
                "FX_AVAILABLE_AT_AMBIGUOUS",
                f"{series_id} {month}: 应有观测日 {expected} 的可见时点 {latest.isoformat()} "
                f"上候选在数值/状态/观测日/类型/报价方向/取价口径/环比上不一致"
                f"（{sorted(r['release_id'] for r in tied)}）",
            )

        row = on_date[0]
        _validate_series_basis(rule, row)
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

    def _observation_missing(self, base: dict, series_id: str, expected: date,
                             require_observation: bool, why: str) -> dict:
        """日历明确应有报价、但无可见报价：与 CALENDAR_UNCOVERED 分开报。"""
        detail = (
            f"{series_id} 报告月 {base['report_month']} 的应有观测日 {expected.isoformat()} "
            f"无可见报价（{why}）；不回填前一交易日，也不借用其他市场报价"
        )
        if require_observation:
            raise ViewError(CODE_OBSERVATION_MISSING, detail)
        return {
            **base,
            "state": STATE_MISSING,
            "value": None,
            "release_id": None,
            "observed_date": None,
            "quote_direction": None,
            "time_basis": None,
            "official_mom_pct": None,
            "error_code": CODE_OBSERVATION_MISSING,
            "reason": f"{why}; no backfill from earlier business day or other market",
            "missing_detail": detail,
        }

    # ------------------------------------------------------------------ #
    # T3：来源分级 / 环比自算 / Flash 结论
    # ------------------------------------------------------------------ #
    def provenance_table(self, series_ids: Sequence[str], months: Sequence[date], *,
                         as_of: datetime | None = None) -> dict[str, list[dict]]:
        """按 合成夹具 / 可核对来源 两栏汇总每个 (series_id, month) 的日历与发布来源。"""
        buckets: dict[str, list[dict]] = {"synthetic_fixture": [], "verifiable_source": []}
        for sid in series_ids:
            rule = RULES.get(sid)
            if rule is None:
                raise ViewError("UNKNOWN_SERIES", f"series_id={sid!r} 未定义口径")
            for month in months:
                window = month_window(month)
                cal_row = self._conn.execute(
                    "SELECT basis FROM cal WHERE series_id = ? AND calendar_version = ? "
                    "AND calendar_date BETWEEN ? AND ? ORDER BY calendar_date DESC LIMIT 1",
                    [sid, rule.calendar_version, window.period_start, window.period_end],
                ).fetchone()
                cal_basis = cal_row[0] if cal_row else None

                release_id = None
                meta: dict[str, Any] | None = None
                state = "missing"
                try:
                    got = self.get(sid, month, as_of=as_of)
                    state = got["state"]
                    release_id = got.get("release_id")
                except ViewError as exc:
                    if exc.code in ("AS_OF_NAIVE", "UNKNOWN_SERIES"):
                        raise
                    # 数据/口径类阻断不得中断来源汇总：保守记状态并归合成栏
                    state = "uncovered" if exc.code == CODE_CALENDAR_UNCOVERED else f"blocked:{exc.code}"
                if release_id:
                    rel = self._conn.execute(
                        "SELECT availability_basis, available_at_iso, source_url, raw_uri, raw_sha256 "
                        "FROM release WHERE release_id = ?", [release_id]).fetchone()
                    if rel:
                        meta = {
                            "availability_basis": rel[0], "available_at": rel[1],
                            "source_url": rel[2], "raw_uri": rel[3], "raw_sha256": rel[4],
                        }
                tier = classify_provenance(cal_basis, meta)
                buckets[tier].append({
                    "series_id": sid,
                    "month": window.period_start.isoformat(),
                    "state": state,
                    "calendar_version": rule.calendar_version,
                    "calendar_basis": cal_basis,
                    "release_id": release_id,
                    "availability_basis": (meta or {}).get("availability_basis"),
                    "available_at": (meta or {}).get("available_at"),
                    "source_url": (meta or {}).get("source_url"),
                    "raw_uri": (meta or {}).get("raw_uri"),
                })
        return buckets

    def compute_mom(self, series_id: str, month: date, *, base_month: date | None = None,
                    as_of: datetime | None = None, strict: bool = False) -> dict:
        """9 月基期 / 10 月环比：自算与官方分字段分来源；基期不合格一律阻断，不补零不借值。"""
        rule = RULES.get(series_id)
        if rule is None:
            raise ViewError("UNKNOWN_SERIES", f"series_id={series_id!r} 未定义口径")
        curr_window = month_window(month)
        curr_start = curr_window.period_start
        base_start = month_window(base_month).period_start if base_month else \
            (curr_start - timedelta(days=1)).replace(day=1)
        if base_start >= curr_start:
            raise ViewError(
                CODE_BASE_MONTH_INVALID,
                f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")
        cutoff = as_of or curr_window.cutoff
        if cutoff.tzinfo is None:
            raise ViewError("AS_OF_NAIVE", "as_of 必须带时区")

        result: dict[str, Any] = {
            "series_id": series_id,
            "report_month": curr_start.isoformat(),
            "base_month": base_start.isoformat(),
            "as_of": cutoff.isoformat(),
            "instrument_kind": rule.instrument_kind,
            "calendar_version": rule.calendar_version,
            "time_basis": rule.time_basis,
            "self_mom_pct": None,
            "self_mom_source": None,
            "official_mom_pct": None,
            "official_mom_source": None,
            "rmb_appreciation_pct": None,
            "rmb_appreciation_formula": None,
            "mom_reconciliation_diff_pp": None,
            "mom_status": "blocked",
            "blocker_code": None,
            "blocker_detail": None,
        }

        try:
            base = self.get(series_id, base_start, as_of=cutoff)
            current = self.get(series_id, curr_start, as_of=cutoff)
        except ViewError as exc:
            if exc.code in ("AS_OF_NAIVE", "UNKNOWN_SERIES") or strict:
                raise
            result.update({
                "blocker_code": exc.code,
                "blocker_detail": exc.message,
                "base_state": None,
                "current_state": None,
            })
            return result

        result.update({
            "base_state": base["state"],
            "current_state": current["state"],
            "base_value": base.get("value"),
            "current_value": current.get("value"),
            "quote_direction": current.get("quote_direction"),
        })

        if (current["state"] == "value" and current["instrument_kind"] == "index_level"
                and current.get("official_mom_pct") is not None):
            result["official_mom_pct"] = current["official_mom_pct"]
            result["official_mom_source"] = "official:cfets.announcement"

        blocker = None
        detail = None
        if base["state"] == "missing":
            blocker, detail = CODE_BASE_OBSERVATION_MISSING, (
                f"{series_id} 基期 {base_start} 截至 as_of 无可见值（不补零、不借值）")
        elif current["state"] == "missing":
            blocker, detail = CODE_OBSERVATION_MISSING, (
                f"{series_id} 当期 {curr_start} 截至 as_of 无可见值")
        elif "withdrawn" in (base["state"], current["state"]):
            blocker, detail = CODE_OBSERVATION_WITHDRAWN, (
                f"{series_id} 基期/当期最新可见版本已撤回（不复活旧值）")
        elif "suppressed" in (base["state"], current["state"]):
            blocker, detail = CODE_OBSERVATION_SUPPRESSED, (
                f"{series_id} 基期/当期被源端屏蔽")
        else:
            try:
                check_fx_comparable(base, current)
            except ViewError as exc:
                blocker, detail = exc.code, exc.message
            else:
                if not (math.isfinite(base["value"]) and math.isfinite(current["value"])):
                    blocker, detail = CODE_FX_BASIS_MISMATCH, "基期或当期数值非有限"
                elif base["value"] == 0.0:
                    blocker, detail = CODE_BASE_VALUE_ZERO, (
                        f"{series_id} 基期 {base_start} 值为 0，不补零、不做除零")
                elif (current["instrument_kind"] == "bilateral_rate"
                      and current.get("quote_direction") == "cny_per_usd"
                      and current.get("value") == 0.0):
                    blocker, detail = CODE_CURRENT_VALUE_ZERO, (
                        f"{series_id} 当期 {curr_start} 值为 0，人民币升幅分母为零，"
                        f"不补零、不做除零")

        if blocker:
            result["blocker_code"], result["blocker_detail"] = blocker, detail
            if strict:
                raise ViewError(blocker, detail)
            return result

        self_mom_pct = (current["value"] - base["value"]) / base["value"] * 100.0
        result.update({
            "mom_status": "ok",
            "self_mom_pct": self_mom_pct,
            "self_mom_source": "computed:fx.price_month_end",
        })

        # 规范 §4：双边汇率的人民币升幅 = 直接标价法下 base / current - 1
        if current["instrument_kind"] == "bilateral_rate":
            direction = current.get("quote_direction")
            if direction == "cny_per_usd":
                result["rmb_appreciation_pct"] = (
                    (base["value"] / current["value"] - 1.0) * 100.0)
                result["rmb_appreciation_formula"] = FORMULA_CNY_PER_USD
            elif direction == "usd_per_cny":
                result["rmb_appreciation_pct"] = (
                    (current["value"] / base["value"] - 1.0) * 100.0)
                result["rmb_appreciation_formula"] = FORMULA_USD_PER_CNY
        elif current["instrument_kind"] == "index_level":
            # CFETS 不标双边人民币升幅；仅在同为 ok 时留痕勾稽差值，不做硬阻断
            if result["official_mom_pct"] is not None and math.isfinite(result["official_mom_pct"]):
                result["mom_reconciliation_diff_pp"] = (
                    self_mom_pct - result["official_mom_pct"])
        return result

    def flash_report(self, series_ids: Sequence[str], month: date, *,
                     base_month: date | None = None, as_of: datetime | None = None,
                     raise_on_block: bool = False) -> dict:
        """Flash 结论：任一依赖序列的环比被阻断 → 整份结论阻断，不输出替代值。"""
        if not series_ids:
            raise ViewError(CODE_FLASH_BLOCKED, "flash_report 需要至少一个序列")
        curr_window = month_window(month)
        curr_start = curr_window.period_start
        base_start = month_window(base_month).period_start if base_month else \
            (curr_start - timedelta(days=1)).replace(day=1)
        if base_start >= curr_start:
            raise ViewError(
                CODE_BASE_MONTH_INVALID,
                f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")
        cutoff = as_of or curr_window.cutoff
        if cutoff.tzinfo is None:
            raise ViewError("AS_OF_NAIVE", "as_of 必须带时区")

        items = {
            sid: self.compute_mom(sid, month, base_month=base_start, as_of=cutoff, strict=False)
            for sid in series_ids
        }
        blockers = [
            {"series_id": sid, "code": res["blocker_code"], "detail": res["blocker_detail"]}
            for sid, res in items.items() if res["mom_status"] != "ok"
        ]
        provenance = self.provenance_table(list(series_ids), [base_start, curr_start], as_of=cutoff)

        report: dict[str, Any] = {
            "report_month": curr_start.isoformat(),
            "base_month": base_start.isoformat(),
            "as_of": cutoff.isoformat(),
            "series_ids": list(series_ids),
            "items": items,
            "blockers": blockers,
            "provenance": provenance,
            "flash_status": "blocked",
            "conclusion": None,
        }
        if blockers:
            if raise_on_block:
                msg = "；".join(f"{b['series_id']}={b['code']}" for b in blockers)
                raise ViewError(CODE_FLASH_BLOCKED, f"Flash 结论被阻断：{msg}")
            return report

        report["flash_status"] = "ready"
        report["conclusion"] = {
            sid: {
                "level": res["current_value"],
                "level_source": "fx.price_month_end",
                "self_mom_pct": res["self_mom_pct"],
                "self_mom_source": res["self_mom_source"],
                "official_mom_pct": res["official_mom_pct"],
                "official_mom_source": res["official_mom_source"],
                "rmb_appreciation_pct": res["rmb_appreciation_pct"],
                "rmb_appreciation_formula": res["rmb_appreciation_formula"],
                "mom_reconciliation_diff_pp": res["mom_reconciliation_diff_pp"],
            }
            for sid, res in items.items()
        }
        return report

    def count(self) -> dict[str, int]:
        return {
            "fx_obs": self._conn.execute("SELECT count(*) FROM fx_obs").fetchone()[0],
            "cal": self._conn.execute("SELECT count(*) FROM cal").fetchone()[0],
            "release": self._conn.execute("SELECT count(*) FROM release").fetchone()[0],
        }


def _validate_series_basis(rule: SeriesRule, row: Mapping[str, Any]) -> None:
    """选中行必须符合该序列登记的口径；不一致即 FX_BASIS_MISMATCH（不改写、不倒数）。"""
    if row["instrument_kind"] != rule.instrument_kind:
        raise ViewError(
            CODE_FX_BASIS_MISMATCH,
            f"{rule.series_id}: 行类型 {row['instrument_kind']!r} 与登记口径 "
            f"{rule.instrument_kind!r} 不一致",
        )
    if rule.instrument_kind == "bilateral_rate":
        if row["quote_direction"] not in ("cny_per_usd", "usd_per_cny"):
            raise ViewError(
                CODE_FX_BASIS_MISMATCH,
                f"{rule.series_id}: 双边汇率报价方向 {row['quote_direction']!r} 非法",
            )
        if row["time_basis"] != rule.time_basis:
            raise ViewError(
                CODE_FX_BASIS_MISMATCH,
                f"{rule.series_id}: 取价口径 {row['time_basis']!r} 与登记口径 "
                f"{rule.time_basis!r} 不一致",
            )
    elif row["quote_direction"] is not None or row["time_basis"] is not None:
        raise ViewError(
            CODE_FX_BASIS_MISMATCH,
            f"{rule.series_id}: 指数口径不得携带 quote_direction/time_basis"
            f"（{row['quote_direction']!r}/{row['time_basis']!r}）",
        )


def check_fx_comparable(base: Mapping[str, Any], target: Mapping[str, Any]) -> None:
    """两期自算前的口径一致性门禁：同序列、同类型、同日历版本、同取价口径、同报价方向。

    任一不一致抛 ViewError(FX_BASIS_MISMATCH)；不补值、不倒数、不跨序列借用。
    """
    for field, label in (
        ("series_id", "序列"),
        ("instrument_kind", "类型"),
        ("calendar_version", "日历版本"),
        ("time_basis", "取价口径"),
    ):
        if base.get(field) != target.get(field):
            raise ViewError(
                CODE_FX_BASIS_MISMATCH,
                f"自算可比性失败：{label}({field}) 不一致 "
                f"base={base.get(field)!r} target={target.get(field)!r}",
            )
    if base.get("instrument_kind") == "bilateral_rate":
        bd, td = base.get("quote_direction"), target.get("quote_direction")
        if bd is None or td is None:
            raise ViewError(CODE_FX_BASIS_MISMATCH, "双边汇率自算必须有报价方向")
        if bd != td:
            raise ViewError(
                CODE_FX_BASIS_MISMATCH,
                f"自算可比性失败：报价方向不一致 base={bd!r} target={td!r}（不自动倒数）",
            )
    elif base.get("quote_direction") is not None or target.get("quote_direction") is not None:
        raise ViewError(CODE_FX_BASIS_MISMATCH, "指数口径自算不得携带报价方向")


__all__ = ["CFETS", "CODE_BASE_MONTH_INVALID", "CODE_BASE_OBSERVATION_MISSING",
           "CODE_BASE_VALUE_ZERO", "CODE_CURRENT_VALUE_ZERO",
           "FORMULA_CNY_PER_USD", "FORMULA_USD_PER_CNY",
           "CODE_CALENDAR_UNCOVERED", "CODE_FLASH_BLOCKED", "CODE_FX_BASIS_MISMATCH",
           "CODE_OBSERVATION_MISSING", "CODE_OBSERVATION_SUPPRESSED",
           "CODE_OBSERVATION_WITHDRAWN", "FxStore", "RULES", "SeriesRule", "USDCNH", "USDCNY",
           "check_fx_comparable", "classify_provenance"]
