"""只读 DuckDB 分析视图层：macro_observations 长视图与 rmb_fx_monthly 宽视图（Task D7a）。

硬边界
- 仅接受显式传入的已发布 Parquet 批次目录或 BatchRef（含等长 batch_dirs）；不扫描父目录。
- 拒绝 .staging-* 目录、报告层目录/产物与 report.* 对象清单。
- 只读输入批次，绝不对源批次目录执行写操作；查询结果与视图都在内存 DuckDB。
- 不导入 report_snapshot / renderer / policy_events / 网络库；不调用已废弃的
  历史按 release_id 排序择真接口，SQL 中绝不使用窗口函数按发布号静默择真。
- 同刻异载荷与跨批冲突一律 Fail-Closed（复用 ViewError / VersionOrderUnverified）。
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Sequence

import duckdb

from src.domains.rmb_fx.contracts import (
    MacroObservation,
    ObservationStatus,
    Release,
)
from src.domains.rmb_fx.fx_monthly import CFETS, FxStore, USDCNH, USDCNY
from src.domains.rmb_fx.monthly import month_window
from src.domains.rmb_fx.parquet_batch import (
    MANIFEST_NAME,
    LoadedBatch,
    load_batch,
    read_manifest,
)
from src.domains.rmb_fx.safe_view import CROSSBORDER, CONVERSION, SafeStore
from src.domains.rmb_fx.versioning import VersionOrderUnverified, select_as_of
from src.domains.rmb_fx.view import BatchRef, ViewError, _manifest_sha, _release_signature
from src.domains.rmb_fx.yield_spread import (
    CODE_OBSERVATION_INVALID,
    CODE_YIELD_SPREAD_AMBIGUOUS,
    YieldSpreadStore,
)

# --------------------------------------------------------------------------- #
# 顶层常量
# --------------------------------------------------------------------------- #
VIEW_MACRO_OBSERVATIONS = "macro_observations"
VIEW_RMB_FX_MONTHLY = "rmb_fx_monthly"

CODE_WORKSPACE_BATCH_SET_INVALID = "WORKSPACE_BATCH_SET_INVALID"
CODE_WORKSPACE_BATCH_NOT_COMMITTED = "WORKSPACE_BATCH_NOT_COMMITTED"
CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN = "WORKSPACE_REPORT_LAYER_FORBIDDEN"
CODE_WORKSPACE_REGISTRY_MISMATCH = "WORKSPACE_REGISTRY_MISMATCH"
CODE_WORKSPACE_SCOPE_UNSUPPORTED = "WORKSPACE_SCOPE_UNSUPPORTED"
CODE_WORKSPACE_DATA_CONFLICT = "WORKSPACE_DATA_CONFLICT"
CODE_WORKSPACE_MONTHS_INVALID = "WORKSPACE_MONTHS_INVALID"
CODE_WORKSPACE_AS_OF_NAIVE = "WORKSPACE_AS_OF_NAIVE"
CODE_WORKSPACE_VIEW_NOT_BUILT = "WORKSPACE_VIEW_NOT_BUILT"
CODE_WORKSPACE_NON_FINITE = "WORKSPACE_NON_FINITE"
CODE_WORKSPACE_CLOSED = "WORKSPACE_CLOSED"

MACRO_OBSERVATIONS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("series_id", "VARCHAR"),
    ("period_start", "DATE"),
    ("period_end", "DATE"),
    ("observation_date", "DATE"),
    ("value", "DOUBLE"),
    ("status", "VARCHAR"),
    ("source_locator", "VARCHAR"),
    ("release_id", "VARCHAR"),
    ("label_zh", "VARCHAR"),
    ("economy", "VARCHAR"),
    ("theme", "VARCHAR"),
    ("frequency", "VARCHAR"),
    ("measure", "VARCHAR"),
    ("unit", "VARCHAR"),
    ("seasonal_adjustment", "VARCHAR"),
    ("provider", "VARCHAR"),
    ("tenor", "VARCHAR"),
    ("available_at", "VARCHAR"),
    ("availability_basis", "VARCHAR"),
    ("published_date", "DATE"),
    ("published_at", "VARCHAR"),
    ("first_seen_at", "VARCHAR"),
    ("source_vintage", "VARCHAR"),
    ("source_url", "VARCHAR"),
    ("raw_uri", "VARCHAR"),
    ("raw_sha256", "VARCHAR"),
)

RMB_FX_MONTHLY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("report_month", "DATE"),
    ("base_month", "DATE"),
    ("as_of", "VARCHAR"),
    ("fx_status", "VARCHAR"),
    ("safe_status", "VARCHAR"),
    ("yield_status", "VARCHAR"),
    ("usd_cny_level", "DOUBLE"),
    ("usd_cny_rmb_appreciation_pct", "DOUBLE"),
    ("usd_cny_self_mom_pct", "DOUBLE"),
    ("usd_cnh_level", "DOUBLE"),
    ("usd_cnh_rmb_appreciation_pct", "DOUBLE"),
    ("usd_cnh_self_mom_pct", "DOUBLE"),
    ("cfets_level", "DOUBLE"),
    ("cfets_official_mom_pct", "DOUBLE"),
    ("cfets_self_mom_pct", "DOUBLE"),
    ("cfets_reconciliation_diff_pp", "DOUBLE"),
    ("safe_conv_customer_net_mn", "DOUBLE"),
    ("safe_conv_customer_net_change_mn", "DOUBLE"),
    ("safe_conv_customer_rolling_3m_mn", "DOUBLE"),
    ("safe_conv_all_net_mn", "DOUBLE"),
    ("safe_conv_all_net_change_mn", "DOUBLE"),
    ("safe_conv_all_rolling_3m_mn", "DOUBLE"),
    ("safe_cb_customer_net_mn", "DOUBLE"),
    ("safe_cb_customer_net_change_mn", "DOUBLE"),
    ("safe_cb_customer_rolling_3m_mn", "DOUBLE"),
    ("yield_common_date", "DATE"),
    ("cn_10y_pct", "DOUBLE"),
    ("us_10y_pct", "DOUBLE"),
    ("cn_us_10y_spread_bp", "DOUBLE"),
    ("cn_us_10y_spread_change_bp", "DOUBLE"),
    ("yield_blocker_code", "VARCHAR"),
)

_REPORT_DIR_PARTS = frozenset({"report.snapshot", "report.policy_events", "report.render"})
_REPORT_FILES = frozenset({
    "snapshot.json", "pointer.json", "policy_events.json",
    "render_manifest.json", "checklist.json", "report.md",
})
_GUARDED_FILE_SUFFIXES = (".info.json",)
_MACRO_OBS_COLS = tuple(name for name, _ in MACRO_OBSERVATIONS_COLUMNS)
_METADATA_COLS = ("label_zh", "economy", "theme", "frequency", "measure", "unit",
                  "seasonal_adjustment", "provider", "tenor")
_FLOAT_COLS = tuple(name for name, typ in RMB_FX_MONTHLY_COLUMNS if typ == "DOUBLE")
_MACRO_OBS_OBJECT = "macro.observation"
_MACRO_SERIES_OBJECT = "macro.series"
_FX_OBJECTS = frozenset({"fx.price_month_end", "ref.trading_calendar"})
_SAFE_OBJECTS = frozenset({CROSSBORDER, CONVERSION})
_YIELD_OBJECTS = frozenset({"macro.observation", "ref.trading_calendar"})


def _column_sql(columns: Sequence[tuple[str, str]]) -> str:
    return ", ".join(f"{name} {typ}" for name, typ in columns)


def _is_plain_date(value: object) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _as_release_map(releases: dict[str, Release]) -> dict[str, Release]:
    return dict(releases)


class WorkspaceViews:
    """只读 DuckDB 分析视图容器的公开契约（生命周期、批次登记、两类视图构建/查询）。"""

    def __init__(
        self,
        *,
        conn: duckdb.DuckDBPyConnection | None = None,
        macro_batches: Sequence[str | Path | BatchRef] | None = None,
        macro_batch_dirs: Sequence[str | Path] | None = None,
        series_batches: Sequence[str | Path | BatchRef] | None = None,
        series_batch_dirs: Sequence[str | Path] | None = None,
        fx_batches: Sequence[str | Path | BatchRef] | None = None,
        fx_batch_dirs: Sequence[str | Path] | None = None,
        safe_batches: Sequence[str | Path | BatchRef] | None = None,
        safe_batch_dirs: Sequence[str | Path] | None = None,
        yield_batches: Sequence[str | Path | BatchRef] | None = None,
        yield_batch_dirs: Sequence[str | Path] | None = None,
        months: Sequence[date] | None = None,
        as_of: datetime | None = None,
        require_series_coverage: bool = False,
    ) -> None:
        self._conn = conn if conn is not None else duckdb.connect()
        self._owns_conn = conn is None
        self._closed = False
        self._views: list[str] = []
        self._macro_refs: tuple[BatchRef, ...] = ()
        self._monthly_refs: tuple[BatchRef, ...] = ()
        self._macro_built = False
        self._monthly_built = False
        self._macro_objects: list[MacroObservation] = []
        self._macro_releases: dict[str, Release] = {}
        self._macro_series: dict[str, dict[str, Any]] = {}
        self._monthly_rows: list[dict[str, Any]] = []

        try:
            if series_batches is not None and macro_batches is None:
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "提供 series_batches 时必须同时提供 macro_batches")
            monthly_args_given = any(v is not None for v in (
                fx_batches, safe_batches, yield_batches, months))
            if monthly_args_given and (months is None or fx_batches is None):
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "提供 months/fx/safe/yield 时必须同时提供 months 与 fx_batches")
            if months is not None and fx_batches is None:
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "提供 months 时必须同时提供 fx_batches")
            if macro_batches is not None:
                self.build_macro_observations(
                    macro_batches, batch_dirs=macro_batch_dirs,
                    series_batches=series_batches, series_batch_dirs=series_batch_dirs,
                    require_series_coverage=require_series_coverage,
                )
            if months is not None:
                self.build_rmb_fx_monthly(
                    months=months, fx_batches=fx_batches, fx_batch_dirs=fx_batch_dirs,
                    safe_batches=safe_batches, safe_batch_dirs=safe_batch_dirs,
                    yield_batches=yield_batches, yield_batch_dirs=yield_batch_dirs,
                    as_of=as_of,
                )
        except BaseException:
            if self._owns_conn:
                try:
                    self._conn.close()
                except Exception:
                    pass
            raise

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #
    def _raise(self, code: str, message: str) -> None:
        raise ViewError(code, message)

    def _ensure_open(self) -> None:
        if self._closed:
            self._raise(CODE_WORKSPACE_CLOSED, "WorkspaceViews 已关闭")

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        self._ensure_open()
        return self._conn

    @property
    def registry(self) -> tuple[BatchRef, ...]:
        seen: set[tuple[str, str, str]] = set()
        out: list[BatchRef] = []
        for ref in (*self._macro_refs, *self._monthly_refs):
            key = (ref.dataset, ref.batch_id, ref.manifest_sha256)
            if key not in seen:
                seen.add(key)
                out.append(ref)
        return tuple(out)

    @property
    def views(self) -> tuple[str, ...]:
        return tuple(self._views)

    def __enter__(self) -> "WorkspaceViews":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._owns_conn:
            try:
                self._conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ #
    # 输入批次校验
    # ------------------------------------------------------------------ #
    def _guard_batch_path(self, path: Path) -> None:
        raw_parts = path.parts
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        for part in (*raw_parts, *resolved.parts):
            if part.startswith(".staging-"):
                self._raise(CODE_WORKSPACE_BATCH_NOT_COMMITTED,
                            f"批次路径 {path} 属于未提交的 .staging-* 目录")
            if part in _REPORT_DIR_PARTS:
                self._raise(CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN,
                            f"批次路径 {path} 指向报告层目录 {part}")
        if path.is_file():
            if path.name in _REPORT_FILES:
                self._raise(CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN,
                            f"{path.name} 属报告层产物，只读视图拒绝加载")
            self._raise(CODE_WORKSPACE_BATCH_SET_INVALID,
                        f"批次输入必须是已发布批次目录，不接受普通文件: {path}")
        if path.is_dir():
            for name in _REPORT_FILES:
                if (path / name).is_file():
                    self._raise(CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN,
                                f"目录 {path} 含报告层产物 {name}")
            manifest_path = path / MANIFEST_NAME
            if manifest_path.is_file():
                try:
                    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                except Exception:
                    payload = None
                if isinstance(payload, dict):
                    object_name = payload.get("object_name")
                    if isinstance(object_name, str) and (
                        object_name in _REPORT_DIR_PARTS or object_name.startswith("report.")
                    ):
                        self._raise(CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN,
                                    f"目录 {path} 的清单声明报告层对象 {object_name}")

    def _validate_ref(self, ref: BatchRef, path: Path) -> None:
        manifest = read_manifest(path)
        if (manifest.dataset != ref.dataset or manifest.batch_id != ref.batch_id):
            self._raise(CODE_WORKSPACE_REGISTRY_MISMATCH,
                        f"{path}: 清单身份 {manifest.dataset}/{manifest.batch_id} 与登记身份 "
                        f"{ref.dataset}/{ref.batch_id} 不一致")
        if _manifest_sha(path) != ref.manifest_sha256:
            self._raise(CODE_WORKSPACE_REGISTRY_MISMATCH,
                        f"{path}: 清单哈希与登记值不一致")

    def _resolve_batch_dirs(
        self,
        batches: Sequence[str | Path | BatchRef] | None,
        batch_dirs: Sequence[str | Path] | None,
    ) -> list[Path]:
        if batches is None:
            self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "显式批次集合不能为空")
        if isinstance(batches, (str, bytes, bytearray)) or not isinstance(batches, Sequence) or len(batches) == 0:
            self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "显式批次集合必须为非空序列")
        items = list(batches)
        if isinstance(items[0], BatchRef):
            if batch_dirs is None:
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "传入 BatchRef 时必须提供等长 batch_dirs")
            if isinstance(batch_dirs, (str, bytes, bytearray)) or not isinstance(batch_dirs, Sequence):
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "batch_dirs 必须为路径序列")
            if len(batch_dirs) != len(items):
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "batch_dirs 长度必须与 batches 一致")
            paths: list[Path] = []
            for ref, item in zip(items, batch_dirs):
                if not isinstance(ref, BatchRef) or not isinstance(item, (str, Path)):
                    self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "BatchRef 模式不得混用路径与 BatchRef")
                p = Path(item)
                self._guard_batch_path(p)
                self._validate_ref(ref, p)
                paths.append(p)
            return paths
        if any(isinstance(item, BatchRef) for item in items):
            self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "不得混用 BatchRef 与路径")
        if batch_dirs is not None:
            self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "路径模式不得额外提供 batch_dirs")
        paths = []
        for item in items:
            if not isinstance(item, (str, Path)):
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, f"批次路径非法: {item!r}")
            p = Path(item)
            self._guard_batch_path(p)
            paths.append(p)
        return paths

    def _load_slot(
        self,
        batches: Sequence[str | Path | BatchRef] | None,
        batch_dirs: Sequence[str | Path] | None,
        allowed: frozenset[str],
    ) -> tuple[list[Path], list[LoadedBatch], tuple[BatchRef, ...]]:
        paths = self._resolve_batch_dirs(batches, batch_dirs)
        loaded: list[LoadedBatch] = []
        refs: list[BatchRef] = []
        for path in paths:
            batch = load_batch(path)
            if batch.object_name not in allowed:
                self._raise(CODE_WORKSPACE_SCOPE_UNSUPPORTED,
                            f"{path}: object_name={batch.object_name!r} 不在允许集合 {sorted(allowed)}")
            loaded.append(batch)
            refs.append(BatchRef(
                dataset=batch.manifest.dataset, batch_id=batch.manifest.batch_id,
                manifest_sha256=_manifest_sha(path)))
        return paths, loaded, tuple(refs)

    @staticmethod
    def _merge_releases(batches: Sequence[LoadedBatch]) -> dict[str, Release]:
        releases: dict[str, Release] = {}
        signatures: dict[str, tuple] = {}
        for batch in batches:
            for release in batch.releases.values():
                sig = _release_signature(release)
                seen = signatures.get(release.release_id)
                if seen is not None and seen != sig:
                    raise ViewError(CODE_WORKSPACE_DATA_CONFLICT,
                                    f"release_id={release.release_id} 跨批内容不一致")
                signatures[release.release_id] = sig
                releases[release.release_id] = release
        return releases

    # ------------------------------------------------------------------ #
    # 长视图 macro_observations
    # ------------------------------------------------------------------ #
    def build_macro_observations(
        self,
        macro_batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
        series_batches: Sequence[str | Path | BatchRef] | None = None,
        series_batch_dirs: Sequence[str | Path] | None = None,
        require_series_coverage: bool = False,
    ) -> int:
        self._ensure_open()
        _, macro_loaded, macro_refs = self._load_slot(macro_batches, batch_dirs, frozenset({_MACRO_OBS_OBJECT}))
        series_loaded: list[LoadedBatch] = []
        series_refs: tuple[BatchRef, ...] = ()
        if series_batches is not None:
            _, series_loaded, series_refs = self._load_slot(
                series_batches, series_batch_dirs, frozenset({_MACRO_SERIES_OBJECT}))

        all_loaded = [*macro_loaded, *series_loaded]
        releases = self._merge_releases(all_loaded)

        observations: dict[tuple[str, date, date, str], MacroObservation] = {}
        seen_payload: dict[tuple[str, date, date, str], tuple] = {}
        for batch in macro_loaded:
            for row in batch.rows:
                try:
                    obj = MacroObservation(
                        series_id=row["series_id"],
                        period_start=row["period_start"],
                        period_end=row["period_end"],
                        release_id=row["release_id"],
                        status=ObservationStatus(row["status"]),
                        source_locator=row["source_locator"],
                        value=row["value"],
                        observation_date=row["observation_date"],
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise ViewError(CODE_WORKSPACE_DATA_CONFLICT, f"macro.observation 行非法: {exc}") from exc
                key = obj.business_key()
                payload = (obj.value, obj.status.value, obj.observation_date)
                seen = seen_payload.get(key)
                if seen is not None and seen != payload:
                    self._raise(CODE_WORKSPACE_DATA_CONFLICT, f"macro.observation 版本键 {key} 载荷冲突")
                seen_payload[key] = payload
                observations[key] = obj

        series_map: dict[str, dict[str, Any]] = {}
        series_sig: dict[str, tuple] = {}
        for batch in series_loaded:
            for row in batch.rows:
                sid = row["series_id"]
                payload = tuple(row.get(col) for col in (
                    "label_zh", "economy", "theme", "frequency", "measure", "unit",
                    "seasonal_adjustment", "provider", "definition", "tenor",
                    "source_series_code"))
                seen = series_sig.get(sid)
                if seen is not None and seen != payload:
                    self._raise(CODE_WORKSPACE_DATA_CONFLICT, f"macro.series {sid} 跨批载荷冲突")
                series_sig[sid] = payload
                series_map[sid] = dict(row)

        obs_objs = sorted(observations.values(), key=lambda o: (
            o.series_id, o.period_start, o.period_end, releases[o.release_id].available_at, o.release_id))
        for obj in obs_objs:
            if obj.release_id not in releases:
                self._raise(CODE_WORKSPACE_DATA_CONFLICT, f"macro.observation 行缺少 release 记录: {obj.release_id}")
        if require_series_coverage:
            missing = sorted({o.series_id for o in obs_objs} - set(series_map))
            if missing:
                self._raise(CODE_WORKSPACE_DATA_CONFLICT, f"序列元数据未覆盖: {missing}")

        joined: list[dict[str, Any]] = []
        for o in obs_objs:
            rel = releases[o.release_id]
            meta = series_map.get(o.series_id, {})
            joined.append({
                "series_id": o.series_id,
                "period_start": o.period_start,
                "period_end": o.period_end,
                "observation_date": o.observation_date,
                "value": o.value,
                "status": o.status.value,
                "source_locator": o.source_locator,
                "release_id": o.release_id,
                **{col: meta.get(col) for col in _METADATA_COLS},
                "available_at": rel.available_at.isoformat(),
                "availability_basis": rel.availability_basis.value,
                "published_date": rel.published_date,
                "published_at": _iso(rel.published_at),
                "first_seen_at": _iso(rel.first_seen_at),
                "source_vintage": rel.source_vintage,
                "source_url": rel.source_url,
                "raw_uri": rel.raw_uri,
                "raw_sha256": rel.raw_sha256,
            })

        obs_rows = [
            (
                o.series_id, o.period_start, o.period_end, o.observation_date, o.value,
                o.status.value, o.source_locator, o.release_id,
            )
            for o in obs_objs
        ]
        release_rows = []
        for rid in sorted(releases):
            rel = releases[rid]
            release_rows.append((
                rid, rel.available_at.isoformat(), rel.available_at.timestamp(),
                rel.availability_basis.value, rel.published_date, _iso(rel.published_at),
                _iso(rel.first_seen_at), rel.source_vintage, rel.source_url,
                rel.raw_uri, rel.raw_sha256,
            ))
        series_rows = []
        for sid in sorted(series_map):
            m = series_map[sid]
            series_rows.append((sid, *(m.get(col) for col in _METADATA_COLS)))

        conn = self._conn
        try:
            conn.execute("BEGIN TRANSACTION")
            conn.execute("CREATE OR REPLACE TABLE _ws_macro_obs_new ("
                         "series_id VARCHAR, period_start DATE, period_end DATE, observation_date DATE, "
                         "value DOUBLE, status VARCHAR, source_locator VARCHAR, release_id VARCHAR)")
            conn.execute("CREATE OR REPLACE TABLE _ws_macro_release_new ("
                         "release_id VARCHAR, available_at VARCHAR, available_at_epoch DOUBLE, "
                         "availability_basis VARCHAR, published_date DATE, published_at VARCHAR, "
                         "first_seen_at VARCHAR, source_vintage VARCHAR, source_url VARCHAR, "
                         "raw_uri VARCHAR, raw_sha256 VARCHAR)")
            conn.execute("CREATE OR REPLACE TABLE _ws_macro_series_new ("
                         "series_id VARCHAR, label_zh VARCHAR, economy VARCHAR, theme VARCHAR, "
                         "frequency VARCHAR, measure VARCHAR, unit VARCHAR, seasonal_adjustment VARCHAR, "
                         "provider VARCHAR, tenor VARCHAR)")
            if obs_rows:
                conn.executemany(
                    "INSERT INTO _ws_macro_obs_new VALUES (?, ?, ?, ?, ?, ?, ?, ?)", obs_rows)
            if release_rows:
                conn.executemany(
                    "INSERT INTO _ws_macro_release_new VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", release_rows)
            if series_rows:
                conn.executemany(
                    "INSERT INTO _ws_macro_series_new VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", series_rows)
            conn.execute("DROP TABLE IF EXISTS _ws_macro_obs")
            conn.execute("DROP TABLE IF EXISTS _ws_macro_release")
            conn.execute("DROP TABLE IF EXISTS _ws_macro_series")
            conn.execute("ALTER TABLE _ws_macro_obs_new RENAME TO _ws_macro_obs")
            conn.execute("ALTER TABLE _ws_macro_release_new RENAME TO _ws_macro_release")
            conn.execute("ALTER TABLE _ws_macro_series_new RENAME TO _ws_macro_series")
            conn.execute(
                "CREATE OR REPLACE VIEW macro_observations AS "
                "SELECT o.series_id, o.period_start, o.period_end, o.observation_date, o.value, "
                "o.status, o.source_locator, o.release_id, s.label_zh, s.economy, s.theme, "
                "s.frequency, s.measure, s.unit, s.seasonal_adjustment, s.provider, s.tenor, "
                "r.available_at, r.availability_basis, r.published_date, r.published_at, "
                "r.first_seen_at, r.source_vintage, r.source_url, r.raw_uri, r.raw_sha256 "
                "FROM _ws_macro_obs o INNER JOIN _ws_macro_release r ON o.release_id = r.release_id "
                "LEFT JOIN _ws_macro_series s ON o.series_id = s.series_id "
                "ORDER BY o.series_id ASC, o.period_start ASC, o.period_end ASC, "
                "r.available_at_epoch ASC, o.release_id ASC"
            )
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

        self._macro_objects = obs_objs
        self._macro_releases = releases
        self._macro_series = series_map
        self._macro_rows = joined
        self._macro_refs = tuple([*macro_refs, *series_refs])
        self._macro_built = True
        if VIEW_MACRO_OBSERVATIONS not in self._views:
            self._views.append(VIEW_MACRO_OBSERVATIONS)
        return len(joined)

    def query_macro_observations_as_of(
        self,
        as_of: datetime,
        *,
        series_ids: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        if not self._macro_built:
            self._raise(CODE_WORKSPACE_VIEW_NOT_BUILT, "macro_observations 尚未构建")
        if (not isinstance(as_of, datetime) or as_of.tzinfo is None
                or as_of.tzinfo.utcoffset(as_of) is None):
            self._raise(CODE_WORKSPACE_AS_OF_NAIVE, "as_of 必须为带时区 datetime")
        pool: list[MacroObservation] = list(self._macro_objects)
        if series_ids is not None:
            if (isinstance(series_ids, (str, bytes, bytearray))
                    or not isinstance(series_ids, Sequence)
                    or any(not isinstance(s, str) or not s for s in series_ids)):
                self._raise(CODE_WORKSPACE_BATCH_SET_INVALID, "series_ids 必须为字符串序列")
            wanted = set(series_ids)
            pool = [o for o in pool if o.series_id in wanted]
        selections = select_as_of(pool, self._macro_releases, as_of)
        rows: list[dict[str, Any]] = []
        for sel in selections:
            o = sel.payload
            rel = self._macro_releases[o.release_id]
            meta = self._macro_series.get(o.series_id, {})
            rows.append({
                "series_id": o.series_id,
                "period_start": o.period_start,
                "period_end": o.period_end,
                "observation_date": o.observation_date,
                "value": o.value,
                "status": o.status.value,
                "source_locator": o.source_locator,
                "release_id": o.release_id,
                **{col: meta.get(col) for col in _METADATA_COLS},
                "available_at": rel.available_at.isoformat(),
                "availability_basis": rel.availability_basis.value,
                "published_date": rel.published_date,
                "published_at": _iso(rel.published_at),
                "first_seen_at": _iso(rel.first_seen_at),
                "source_vintage": rel.source_vintage,
                "source_url": rel.source_url,
                "raw_uri": rel.raw_uri,
                "raw_sha256": rel.raw_sha256,
            })
        rows.sort(key=lambda r: (r["series_id"], r["period_start"], r["period_end"]))
        return rows

    # ------------------------------------------------------------------ #
    # 宽视图 rmb_fx_monthly
    # ------------------------------------------------------------------ #
    @staticmethod
    def _sanitize_float(value: object, column: str) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ViewError(CODE_WORKSPACE_NON_FINITE, f"{column} 必须为有限浮点: {value!r}")
        number = float(value)
        if not math.isfinite(number):
            raise ViewError(CODE_WORKSPACE_NON_FINITE, f"{column} 非有限: {value!r}")
        return 0.0 if number == 0.0 else number

    def _normalize_months(self, months: Sequence[date]) -> tuple[date, ...]:
        if isinstance(months, (str, bytes, bytearray)) or not isinstance(months, Sequence) or len(months) == 0:
            self._raise(CODE_WORKSPACE_MONTHS_INVALID, "months 必须为非空 date 序列")
        out: list[date] = []
        for item in months:
            if not _is_plain_date(item):
                self._raise(CODE_WORKSPACE_MONTHS_INVALID, f"months 元素必须为纯 date: {item!r}")
            out.append(month_window(item).period_start)
        for prev, cur in zip(out, out[1:]):
            if cur <= prev:
                self._raise(CODE_WORKSPACE_MONTHS_INVALID, "months 归一后必须严格升序且不得重复")
        return tuple(out)

    def build_rmb_fx_monthly(
        self,
        *,
        months: Sequence[date],
        fx_batches: Sequence[str | Path | BatchRef],
        fx_batch_dirs: Sequence[str | Path] | None = None,
        safe_batches: Sequence[str | Path | BatchRef] | None = None,
        safe_batch_dirs: Sequence[str | Path] | None = None,
        yield_batches: Sequence[str | Path | BatchRef] | None = None,
        yield_batch_dirs: Sequence[str | Path] | None = None,
        as_of: datetime | None = None,
    ) -> int:
        self._ensure_open()
        normalized_months = self._normalize_months(months)
        if as_of is not None and (not isinstance(as_of, datetime) or as_of.tzinfo is None
                                  or as_of.tzinfo.utcoffset(as_of) is None):
            self._raise(CODE_WORKSPACE_AS_OF_NAIVE, "显式 as_of 必须为带时区 datetime")

        fx_dirs, _, fx_refs = self._load_slot(fx_batches, fx_batch_dirs, _FX_OBJECTS)
        safe_dirs: list[Path] = []
        safe_refs: tuple[BatchRef, ...] = ()
        if safe_batches is not None:
            safe_dirs, _, safe_refs = self._load_slot(safe_batches, safe_batch_dirs, _SAFE_OBJECTS)
        yield_dirs: list[Path] = []
        yield_refs: tuple[BatchRef, ...] = ()
        if yield_batches is not None:
            yield_dirs, _, yield_refs = self._load_slot(yield_batches, yield_batch_dirs, _YIELD_OBJECTS)

        fx_store = FxStore()
        safe_store = SafeStore() if safe_batches is not None else None
        yield_store = YieldSpreadStore() if yield_batches is not None else None
        try:
            fx_store.load([Path(p) for p in fx_dirs])
            if safe_store is not None:
                safe_store.load([Path(p) for p in safe_dirs])
            if yield_store is not None:
                yield_store.load([Path(p) for p in yield_dirs])
            rows: list[dict[str, Any]] = []
            for m in normalized_months:
                cutoff = as_of if as_of is not None else month_window(m).cutoff
                rows.append(self._build_month_row(
                    m, cutoff, fx_store, safe_store, yield_store))
        finally:
            for store in (fx_store, safe_store, yield_store):
                if store is not None:
                    try:
                        store.conn.close()
                    except Exception:
                        pass

        conn = self._conn
        table_cols = _column_sql(RMB_FX_MONTHLY_COLUMNS)
        try:
            conn.execute("BEGIN TRANSACTION")
            conn.execute(f"CREATE OR REPLACE TABLE _ws_rmb_fx_monthly_new ({table_cols})")
            if rows:
                placeholders = ", ".join(["?"] * len(RMB_FX_MONTHLY_COLUMNS))
                values = [[row[name] for name, _ in RMB_FX_MONTHLY_COLUMNS] for row in rows]
                conn.executemany(f"INSERT INTO _ws_rmb_fx_monthly_new VALUES ({placeholders})", values)
            conn.execute("DROP TABLE IF EXISTS _ws_rmb_fx_monthly")
            conn.execute("ALTER TABLE _ws_rmb_fx_monthly_new RENAME TO _ws_rmb_fx_monthly")
            conn.execute(
                "CREATE OR REPLACE VIEW rmb_fx_monthly AS "
                "SELECT * FROM _ws_rmb_fx_monthly ORDER BY report_month ASC"
            )
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

        self._monthly_rows = rows
        self._monthly_refs = tuple([*fx_refs, *safe_refs, *yield_refs])
        self._monthly_built = True
        if VIEW_RMB_FX_MONTHLY not in self._views:
            self._views.append(VIEW_RMB_FX_MONTHLY)
        return len(rows)

    def _build_month_row(
        self,
        month: date,
        cutoff: datetime,
        fx_store: FxStore,
        safe_store: SafeStore | None,
        yield_store: YieldSpreadStore | None,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {name: None for name, _ in RMB_FX_MONTHLY_COLUMNS}
        row["report_month"] = month
        row["base_month"] = (month - timedelta(days=1)).replace(day=1)
        row["as_of"] = cutoff.isoformat()

        # ---- FX 域 ----
        fx_points: dict[str, dict[str, Any]] = {}
        mom_ok: dict[str, bool] = {}
        fx_any_value = False
        fx_any_ok = False
        for sid in (USDCNY, USDCNH, CFETS):
            try:
                got = fx_store.get(sid, month, as_of=cutoff)
            except ViewError as exc:
                if exc.code in ("CALENDAR_UNCOVERED", "FX_BASIS_MISMATCH"):
                    got = None
                else:
                    raise
            if got is not None and got.get("state") == "value":
                fx_any_value = True
            mom = fx_store.compute_mom(sid, month, as_of=cutoff, strict=False)
            blocker = mom.get("blocker_code")
            if blocker == "FX_AVAILABLE_AT_AMBIGUOUS":
                raise ViewError(blocker, str(mom.get("blocker_detail")))
            ok = mom.get("mom_status") == "ok"
            mom_ok[sid] = ok
            fx_any_ok = fx_any_ok or ok
            fx_points[sid] = {"got": got, "mom": mom}

        def _level(sid: str) -> float | None:
            got = fx_points[sid]["got"]
            return None if got is None or got.get("state") != "value" else got.get("value")

        cny_mom = fx_points[USDCNY]["mom"]
        cnh_mom = fx_points[USDCNH]["mom"]
        cfets_mom = fx_points[CFETS]["mom"]
        row["usd_cny_level"] = _level(USDCNY)
        row["usd_cnh_level"] = _level(USDCNH)
        row["cfets_level"] = _level(CFETS)
        if mom_ok[USDCNY]:
            row["usd_cny_rmb_appreciation_pct"] = cny_mom.get("rmb_appreciation_pct")
            row["usd_cny_self_mom_pct"] = cny_mom.get("self_mom_pct")
        if mom_ok[USDCNH]:
            row["usd_cnh_rmb_appreciation_pct"] = cnh_mom.get("rmb_appreciation_pct")
            row["usd_cnh_self_mom_pct"] = cnh_mom.get("self_mom_pct")
        if mom_ok[CFETS]:
            row["cfets_official_mom_pct"] = cfets_mom.get("official_mom_pct")
            row["cfets_self_mom_pct"] = cfets_mom.get("self_mom_pct")
            row["cfets_reconciliation_diff_pp"] = cfets_mom.get("mom_reconciliation_diff_pp")
        row["fx_status"] = "ok" if all(mom_ok.values()) else (
            "partial" if (fx_any_value or fx_any_ok) else "blocked")

        # ---- SAFE 域 ----
        safe_specs = (
            ("safe_conv_customer", CONVERSION, "total", "customer", "CNY"),
            ("safe_conv_all", CONVERSION, "total", "all", "CNY"),
            ("safe_cb_customer", CROSSBORDER, "total", "customer", "CNY"),
        )
        if safe_store is None:
            row["safe_status"] = "omitted"
        else:
            all_ok = True
            any_net_ok = False
            for prefix, obj, item, scope, currency in safe_specs:
                net = safe_store.monthly_net(
                    obj, month, item=item, scope=scope, currency=currency,
                    as_of=cutoff, strict=False)
                change = safe_store.compute_net_change(
                    obj, month, item=item, scope=scope, currency=currency,
                    as_of=cutoff, strict=False)
                rolling = safe_store.rolling_net_3m(
                    obj, month, item=item, scope=scope, currency=currency,
                    as_of=cutoff, strict=False)
                if net["net_status"] == "ok":
                    any_net_ok = True
                    row[f"{prefix}_net_mn"] = net["net_mn"]
                if change["change_status"] == "ok":
                    row[f"{prefix}_net_change_mn"] = change["net_change_mn"]
                if rolling["rolling_status"] == "ok":
                    row[f"{prefix}_rolling_3m_mn"] = rolling["rolling_net_3m_mn"]
                all_ok = all_ok and net["net_status"] == "ok" \
                    and change["change_status"] == "ok" and rolling["rolling_status"] == "ok"
            row["safe_status"] = "ok" if all_ok else ("partial" if any_net_ok else "blocked")

        # ---- YIELD 域 ----
        if yield_store is None:
            row["yield_status"] = "omitted"
        else:
            spread = yield_store.monthly_spread(month, as_of=cutoff, strict=False)
            change = yield_store.compute_spread_change(month, as_of=cutoff, strict=False)
            for result in (spread, change):
                if result.get("blocker_code") in (CODE_YIELD_SPREAD_AMBIGUOUS, CODE_OBSERVATION_INVALID):
                    raise ViewError(result["blocker_code"], result.get("blocker_detail") or "yield 数据损坏")
            common_raw = spread.get("common_observation_date")
            common = date.fromisoformat(common_raw) if common_raw else None
            row["yield_common_date"] = common
            if spread.get("spread_status") == "ok":
                row["cn_10y_pct"] = spread.get("cn_yield_pct")
                row["us_10y_pct"] = spread.get("us_yield_pct")
                row["cn_us_10y_spread_bp"] = spread.get("spread_bp")
                if change.get("change_status") == "ok":
                    row["cn_us_10y_spread_change_bp"] = change.get("spread_change_bp")
                    row["yield_status"] = "ok"
                    row["yield_blocker_code"] = None
                else:
                    row["yield_status"] = "partial"
                    row["yield_blocker_code"] = change.get("blocker_code")
            else:
                row["yield_status"] = "blocked"
                row["yield_blocker_code"] = spread.get("blocker_code")

        for col in _FLOAT_COLS:
            row[col] = self._sanitize_float(row[col], col)
        return row


__all__ = [
    "VIEW_MACRO_OBSERVATIONS",
    "VIEW_RMB_FX_MONTHLY",
    "CODE_WORKSPACE_BATCH_SET_INVALID",
    "CODE_WORKSPACE_BATCH_NOT_COMMITTED",
    "CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN",
    "CODE_WORKSPACE_REGISTRY_MISMATCH",
    "CODE_WORKSPACE_SCOPE_UNSUPPORTED",
    "CODE_WORKSPACE_DATA_CONFLICT",
    "CODE_WORKSPACE_MONTHS_INVALID",
    "CODE_WORKSPACE_AS_OF_NAIVE",
    "CODE_WORKSPACE_VIEW_NOT_BUILT",
    "CODE_WORKSPACE_NON_FINITE",
    "CODE_WORKSPACE_CLOSED",
    "MACRO_OBSERVATIONS_COLUMNS",
    "RMB_FX_MONTHLY_COLUMNS",
    "WorkspaceViews",
]
