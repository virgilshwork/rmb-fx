"""宏观序列、宏观观测、中美 10Y 国债日频收益率与债市交易日历纯离线适配器（Task D6c）。

严格离线：只解析 ``RawArtifact`` 内的本地归档字节，不联网、不改写口径。
- 复用 ``adapter_base`` 既有 14 个受控错码（零新增错码、零裸字符串字面量）；
- 单位门禁只做恒等别名白名单，严禁静默换算（``bp`` / 小数一律拒收）；
- 观测期间形状按 ``series_catalog`` 的 ``frequency`` 强校验（D/M/Q/E 与 1–2 月合并期）；
- 绝不落盘任何派生列（利差 bp、环比、百分点变动、上期参考等由下游只读层派生）；
- 沿用 ``safe_adapter`` / ``fx_adapter`` 的 CSV 物理行号（``reader.line_num``）与 JSON 逐条必填键解析风格。
"""
from __future__ import annotations

import calendar as _calendar
import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence; from html.parser import HTMLParser

from src.domains.rmb_fx.adapter_base import (
    CODE_ADAPTER_BASIS_MISMATCH,
    CODE_ADAPTER_DUPLICATE_RECORD,
    CODE_ADAPTER_FORMAT_UNSUPPORTED,
    CODE_ADAPTER_PARSE_FAILED,
    CODE_ADAPTER_RELEASE_INVALID,
    CODE_ADAPTER_VALUE_INVALID,
    AdapterError,
    RawArtifact,
)
from src.domains.rmb_fx.contracts import (
    Frequency,
    MacroObservation,
    MacroSeries,
    Measure,
    ObservationStatus,
    Release,
    SeasonalAdjustment,
    TradingCalendarEntry,
    Unit,
)
from src.domains.rmb_fx.fx_monthly import _GENERIC_CAL_BASIS
from src.domains.rmb_fx.gates import (
    GateError,
    check_calendar_row,
    check_macro_observation_row,
    check_macro_series_row,
)
from src.domains.rmb_fx.parquet_batch import ParquetManifest, publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.yield_spread import CN10Y, US10Y

# --------------------------------------------------------------------------- #
# 受控常量
# --------------------------------------------------------------------------- #
DEFAULT_YIELD_SERIES: tuple[str, str] = (CN10Y, US10Y)

YIELD_PCT_UNIT_ALIASES: frozenset[str] = frozenset({
    "pct",
    "%",
    "percent",
    "percentage",
})

MACRO_UNIT_ALIASES: Mapping[str, Unit] = MappingProxyType({
    "pct": Unit.PCT,
    "%": Unit.PCT,
    "percent": Unit.PCT,
    "percentage": Unit.PCT,
    "index_pt": Unit.INDEX_PT,
    "index": Unit.INDEX_PT,
    "pt": Unit.INDEX_PT,
    "usd_mn": Unit.USD_MN,
    "million usd": Unit.USD_MN,
    "cny_mn": Unit.CNY_MN,
    "million cny": Unit.CNY_MN,
    "bp": Unit.BP,
    "bps": Unit.BP,
})

_CSV_MEDIA = {"text/csv", "application/csv"}
_JSON_MEDIA = {"application/json", "text/json"}
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BATCH_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SPACES_RE = re.compile(r"\s+")

_SERIES_KEYS = (
    "series_id", "label_zh", "economy", "theme", "frequency", "measure",
    "unit", "seasonal_adjustment", "provider", "definition",
)
_OBS_REQUIRED = ("series_id", "period_start", "period_end", "value")
_YIELD_REQUIRED = ("series_id", "observation_date", "value")
_CAL_REQUIRED = (
    "calendar_version", "series_id", "calendar_date", "expected_value",
    "basis", "coverage_start", "coverage_end",
)
_STATUS_VALUES = frozenset({"reported", "suppressed", "withdrawn"})


# --------------------------------------------------------------------------- #
# 基础辅助
# --------------------------------------------------------------------------- #
def _normalize_key(raw: str) -> str:
    return _SPACES_RE.sub(" ", raw.strip()).lower()


def _require_artifact(artifact: object) -> RawArtifact:
    if not isinstance(artifact, RawArtifact):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "artifact 必须为 RawArtifact")
    return artifact


def _require_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为非空字符串")
    return value.strip()


def _optional_text(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为字符串或空")
    text = value.strip()
    return text or None


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _decode(artifact: RawArtifact, encoding: str = "utf-8") -> str:
    try:
        return artifact.content_bytes.decode(encoding)
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"文本解码失败: {exc}") from exc


def _json_loads_strict(text: str) -> Any:
    def _reject(token: str) -> Any:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"JSON 含非法数值常量: {token}")

    try:
        return json.loads(text, parse_constant=_reject)
    except AdapterError:
        raise
    except json.JSONDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"JSON 解析失败: {exc}") from exc


def _read_table(artifact: RawArtifact) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    media = str(artifact.media_type).split(";", 1)[0].strip().lower()
    if media in _CSV_MEDIA:
        reader = csv.DictReader(io.StringIO(_decode(artifact, "utf-8-sig")))
        if reader.fieldnames is None:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CSV 缺少表头")
        header = [(name or "").strip() for name in reader.fieldnames]
        if len(set(header)) != len(header):
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CSV 表头存在重复列名")
        rows: list[tuple[str, dict[str, Any]]] = []
        while True:
            try:
                row = next(reader)
            except StopIteration:
                break
            row_no = reader.line_num
            if row is None:
                continue
            cleaned: dict[str, Any] = {}
            for key, value in row.items():
                if key is None:
                    continue
                cleaned[key.strip()] = value.strip() if isinstance(value, str) else value
            if all(value in (None, "") for value in cleaned.values()):
                continue
            rows.append((f"csv:row={row_no}", cleaned))
        if not rows:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "归档无数据行")
        return rows, "csv"
    if media in _JSON_MEDIA:
        payload = _json_loads_strict(_decode(artifact))
        if isinstance(payload, list):
            items = list(enumerate(payload))
        elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
            items = list(enumerate(payload["records"]))
        elif isinstance(payload, dict):
            items = [(0, payload)]
        else:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 顶层必须是对象、记录数组或 {records:[...]}")
        if not items:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "归档无数据行")
        out: list[tuple[str, dict[str, Any]]] = []
        for idx, item in items:
            if not isinstance(item, dict):
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 记录必须为对象")
            out.append((f"json:records[{idx}]", item))
        return out, "json"
    raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"归档 media_type 不支持: {artifact.media_type!r}")


def _require_keys(records: Sequence[tuple[str, dict[str, Any]]], keys: Sequence[str]) -> None:
    for locator, item in records:
        for key in keys:
            if key not in item:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"{locator} 缺少必填键: {key}")


def _parse_iso_date(raw: object, label: str) -> date:
    if not isinstance(raw, str) or not _DAY_RE.match(raw.strip()):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为 ISO 日期 YYYY-MM-DD: {raw!r}")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 非法日历日: {raw!r}") from exc


def _parse_finite_float(raw: object, label: str) -> float:
    if isinstance(raw, bool) or raw is None:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 非法数值: {raw!r}")
    if isinstance(raw, str):
        text = raw.strip()
        if not text or "%" in text or "," in text:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 非纯数值文本: {raw!r}")
        try:
            number = float(text)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 不是数值: {raw!r}") from exc
    elif isinstance(raw, (int, float)):
        try:
            number = float(raw)
        except OverflowError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 超出浮点范围: {raw!r}") from exc
    else:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 类型非法: {type(raw).__name__}")
    if not math.isfinite(number):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为有限实数: {raw!r}")
    return 0.0 if number == 0.0 else number


def _parse_status(raw: object) -> ObservationStatus:
    if _is_blank(raw):
        return ObservationStatus.REPORTED
    if not isinstance(raw, str) or raw.strip().lower() not in _STATUS_VALUES:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 status: {raw!r}")
    return ObservationStatus(raw.strip().lower())


def _parse_enum(raw: object, enum_cls: type, label: str):
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为非空字符串")
    try:
        return enum_cls(raw.strip())
    except ValueError as exc:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"{label} 非法枚举值: {raw!r}") from exc


def _month_end(year: int, month: int) -> date:
    return date(year, month, _calendar.monthrange(year, month)[1])


def _quarter_end(year: int, month: int) -> date:
    q_end_month = {1: 3, 4: 6, 7: 9, 10: 12}.get(month)
    if q_end_month is None:
        return date(year, month, 1)  # 非季初：永不匹配调用方的期望
    return _month_end(year, q_end_month)


# --------------------------------------------------------------------------- #
# macro.series
# --------------------------------------------------------------------------- #
def parse_macro_series_archive(
    artifact: RawArtifact,
) -> tuple[MacroSeries, ...]:
    """解析宏观序列元数据归档（CSV/JSON），返回按 business_key() 排序的 MacroSeries 元组。"""
    _require_artifact(artifact)
    records, _shape = _read_table(artifact)
    _require_keys(records, _SERIES_KEYS)
    rows: list[MacroSeries] = []
    seen: set[str] = set()
    for _locator, item in records:
        series_id = _require_text(item.get("series_id"), "series_id")
        label_zh = _require_text(item.get("label_zh"), "label_zh")
        economy = _require_text(item.get("economy"), "economy")
        theme = _require_text(item.get("theme"), "theme")
        provider = _require_text(item.get("provider"), "provider")
        definition = _require_text(item.get("definition"), "definition")
        frequency = _parse_enum(item.get("frequency"), Frequency, "frequency")
        measure = _parse_enum(item.get("measure"), Measure, "measure")
        unit = _parse_enum(item.get("unit"), Unit, "unit")
        seasonal = _parse_enum(item.get("seasonal_adjustment"), SeasonalAdjustment, "seasonal_adjustment")
        tenor = _optional_text(item.get("tenor"), "tenor")
        source_code = _optional_text(item.get("source_series_code"), "source_series_code")
        if series_id in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的 series_id: {series_id}")
        seen.add(series_id)
        row = MacroSeries(
            series_id=series_id, label_zh=label_zh, economy=economy, theme=theme,
            frequency=frequency, measure=measure, unit=unit, seasonal_adjustment=seasonal,
            provider=provider, definition=definition, tenor=tenor, source_series_code=source_code,
        )
        try:
            check_macro_series_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# macro.observation
# --------------------------------------------------------------------------- #
def _series_catalog_map(series_catalog: object) -> dict[str, MacroSeries] | None:
    if series_catalog is None:
        return None
    if isinstance(series_catalog, Mapping):
        out: dict[str, MacroSeries] = {}
        for key, value in series_catalog.items():
            if not isinstance(value, MacroSeries):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "series_catalog 元素必须为 MacroSeries")
            if key != value.series_id:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"series_catalog 键与 series_id 不一致: {key!r}")
            out[key] = value
        return out
    if isinstance(series_catalog, (str, bytes)) or not isinstance(series_catalog, Sequence):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "series_catalog 必须为映射或序列")
    out = {}
    for value in series_catalog:
        if not isinstance(value, MacroSeries):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "series_catalog 元素必须为 MacroSeries")
        if value.series_id in out:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"series_catalog 重复 series_id: {value.series_id}")
        out[value.series_id] = value
    return out


def _resolve_macro_unit(raw: object) -> Unit | None:
    if _is_blank(raw):
        return None
    if not isinstance(raw, str):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "unit 必须为字符串")
    key = _normalize_key(raw)
    if key not in MACRO_UNIT_ALIASES:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"未登记的宏观单位: {raw!r}")
    return MACRO_UNIT_ALIASES[key]


def _period_shape_ok(frequency: Frequency, period_start: date, period_end: date,
                     observation_date: date | None) -> bool:
    if frequency is Frequency.D:
        return period_start == period_end == observation_date
    if frequency is Frequency.E:
        return period_start == period_end
    if frequency is Frequency.M:
        if period_start.day == 1 and period_end == _month_end(period_start.year, period_start.month):
            return True
        return (period_start == date(period_start.year, 1, 1)
                and period_end == date(period_start.year, 2, _calendar.monthrange(period_start.year, 2)[1]))
    if frequency is Frequency.Q:
        if period_start.day != 1 or period_start.month not in (1, 4, 7, 10):
            return False
        return period_end == _quarter_end(period_start.year, period_start.month)
    return False


def parse_macro_observation_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    series_catalog: Mapping[str, MacroSeries] | Sequence[MacroSeries] | None = None,
) -> tuple[MacroObservation, ...]:
    """解析宏观指标观测归档（CSV/JSON），支持 M/Q/E/D 及 1–2 月合并期，返回按 business_key() 排序的行。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    catalog = _series_catalog_map(series_catalog)
    records, _shape = _read_table(artifact)
    _require_keys(records, _OBS_REQUIRED)

    rows: list[MacroObservation] = []
    seen: set[tuple[str, date, date]] = set()
    for locator, item in records:
        series_id = _require_text(item.get("series_id"), "series_id")
        period_start = _parse_iso_date(item.get("period_start"), "period_start")
        period_end = _parse_iso_date(item.get("period_end"), "period_end")
        if period_start > period_end:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"period_start {period_start} 晚于 period_end {period_end}")
        observation_date = None
        if not _is_blank(item.get("observation_date")):
            observation_date = _parse_iso_date(item.get("observation_date"), "observation_date")
            if not (period_start <= observation_date <= period_end):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID,
                                   f"observation_date={observation_date} 不在 {period_start}..{period_end} 内")
        status = _parse_status(item.get("status"))
        row_unit = _resolve_macro_unit(item.get("unit"))
        if status is ObservationStatus.REPORTED:
            if _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 行 value 不得为空")
            value: float | None = _parse_finite_float(item.get("value"), "value")
        else:
            if not _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{status.value} 行 value 必须为空")
            value = None
        if catalog is not None:
            series = catalog.get(series_id)
            if series is None:
                raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"series_id 未在 catalog 登记: {series_id!r}")
            if row_unit is not None and row_unit is not series.unit:
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"{series_id} unit={series.unit.value}，行内 unit={row_unit.value}",
                )
            if not _period_shape_ok(series.frequency, period_start, period_end, observation_date):
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"{series_id}（frequency={series.frequency.value}）的期间形状不符: "
                    f"{period_start}..{period_end}, observation_date={observation_date}",
                )
        key = (series_id, period_start, period_end)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的逻辑键: {key}")
        seen.add(key)
        row = MacroObservation(
            series_id=series_id, period_start=period_start, period_end=period_end,
            release_id=release_id, status=status, source_locator=locator,
            value=value, observation_date=observation_date,
        )
        try:
            check_macro_observation_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 10Y 日频收益率
# --------------------------------------------------------------------------- #
def _validate_allowed_series(allowed_series: object) -> tuple[str, ...]:
    if isinstance(allowed_series, (str, bytes)) or not isinstance(allowed_series, Sequence):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "allowed_series 必须为字符串序列")
    series: list[str] = []
    for value in allowed_series:
        if not isinstance(value, str) or not value.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "allowed_series 每项必须为非空字符串")
        series.append(value.strip())
    if not series:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "allowed_series 不得为空")
    return tuple(series)


def _yield_unit(raw: object, default_unit: object) -> None:
    candidate = raw if not _is_blank(raw) else default_unit
    if not isinstance(candidate, str) or not candidate.strip():
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "收益率归档缺少单位（unit/default_unit）")
    if _normalize_key(candidate) not in YIELD_PCT_UNIT_ALIASES:
        raise AdapterError(
            CODE_ADAPTER_BASIS_MISMATCH,
            f"收益率单位只接受纯百分数 pct 别名，收到: {candidate!r}（禁止静默换算）",
        )


def parse_us_treasury_yield_curve_csv(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_unit: str = "pct",
) -> tuple[MacroObservation, ...]:
    """解析美国财政部 Daily Treasury Par Yield Curve Rates 宽表 CSV（仅取 10 Yr，单位 pct）。"""
    _require_artifact(artifact)
    if str(artifact.media_type).split(";", 1)[0].strip().lower() not in _CSV_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, "US Treasury 解析仅支持 CSV")
    release_id = _require_text(release_id, "release_id")
    if _normalize_key(default_unit) not in YIELD_PCT_UNIT_ALIASES:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"US Treasury 10Y 单位只接受 pct: {default_unit!r}")
    try:
        text = artifact.content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"US Treasury CSV UTF-8 解码失败: {exc}") from exc
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "US Treasury CSV 缺少表头")
    header = [(name or "").strip() for name in reader.fieldnames]
    if len(set(header)) != len(header):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "US Treasury CSV 表头存在重复列名")
    if "Date" not in header or "10 Yr" not in header:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "US Treasury CSV 表头必须包含 Date 与 10 Yr")
    rows: list[MacroObservation] = []
    seen: set[date] = set()
    while True:
        try:
            raw = next(reader)
        except StopIteration:
            break
        row_no = reader.line_num
        if not raw:
            continue
        cleaned = {((k or "").strip()): v for k, v in raw.items() if k is not None}
        date_raw = (cleaned.get("Date") or "").strip()
        value_raw = (cleaned.get("10 Yr") or "").strip()
        if not date_raw:
            continue
        if len(date_raw) == 10 and date_raw[4] == "-" and date_raw[7] == "-":
            obs = _parse_iso_date(date_raw, "Date")
        else:
            try:
                obs = datetime.strptime(date_raw, "%m/%d/%Y").date()
            except ValueError as exc:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"US Treasury Date 非法: {date_raw!r}") from exc
        if value_raw == "" or value_raw.upper() == "N/A":
            continue
        if "%" in value_raw:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"US Treasury 10 Yr 不得带百分号: {value_raw!r}")
        value = _parse_finite_float(value_raw, "10 Yr")
        if obs in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"US Treasury 重复观测日: {obs.isoformat()}")
        seen.add(obs)
        row = MacroObservation(
            series_id=US10Y, period_start=obs, period_end=obs, release_id=release_id,
            status=ObservationStatus.REPORTED, source_locator=f"csv:row={row_no}",
            value=value, observation_date=obs,
        )
        try:
            check_macro_observation_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "US Treasury CSV 无有效 10 Yr 数据行")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)

def parse_fred_macro_csv(
    artifact: RawArtifact,
    *,
    release_id: str,
    series_id: str,
    frequency: str,
) -> tuple[MacroObservation, ...]:
    """解析 FRED fredgraph CSV（observation_date/DATE + 值列；E 阶梯 / M 月频）。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    series_id = _require_text(series_id, "series_id")
    if frequency not in ("M", "E"):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"FRED frequency 仅支持 M/E: {frequency!r}")
    if str(artifact.media_type).split(";", 1)[0].strip().lower() not in _CSV_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, "FRED 解析仅支持 CSV")
    try:
        text = artifact.content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "FRED CSV UTF-8 解码失败") from exc
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "FRED CSV 缺少表头")
    header = [(name or "").strip() for name in reader.fieldnames]
    if len(set(header)) != len(header):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "FRED CSV 表头存在重复列名")
    lower = {name.lower(): name for name in header}
    date_col = lower.get("observation_date") or lower.get("date")
    value_candidates = [name for name in header if name not in (date_col, "")]
    if date_col is None:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "FRED CSV 表头缺少 observation_date/DATE")
    if series_id in value_candidates:
        value_col = series_id
    elif "value" in lower:
        value_col = lower["value"]
    elif len(value_candidates) == 1:
        value_col = value_candidates[0]
    else:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"FRED CSV 缺少值列: {series_id}")
    rows: list[MacroObservation] = []
    seen: set[tuple[date, date]] = set()
    while True:
        try:
            raw = next(reader)
        except StopIteration:
            break
        row_no = reader.line_num
        if not raw:
            continue
        cleaned = {(k or "").strip(): v for k, v in raw.items() if k is not None}
        date_raw = (cleaned.get(date_col) or "").strip()
        value_raw = (cleaned.get(value_col) or "").strip()
        if not date_raw:
            continue
        obs = _parse_iso_date(date_raw, "observation_date")
        if value_raw == "" or value_raw == ".":
            continue
        if "%" in value_raw:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "FRED 值不得带百分号")
        value = _parse_finite_float(value_raw, "value")
        if frequency == "E":
            start = end = obs
            observation_date = obs
        else:
            start = obs.replace(day=1)
            end = _month_end(obs.year, obs.month)
            observation_date = None
        key = (start, end)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"FRED 重复观测期: {key}")
        seen.add(key)
        row = MacroObservation(
            series_id=series_id, period_start=start, period_end=end,
            release_id=release_id, status=ObservationStatus.REPORTED,
            source_locator=f"csv:row={row_no}", value=value,
            observation_date=observation_date,
        )
        try:
            check_macro_observation_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "FRED CSV 无有效观测行")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


def parse_cfets_lpr_json(
    artifact: RawArtifact,
    *,
    release_id: str,
) -> tuple[MacroObservation, ...]:
    """解析 CFETS LPR 官方历史 JSON（1Y/5Y，E 频阶梯观测）。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    if str(artifact.media_type).split(";", 1)[0].strip().lower() not in _JSON_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, "CFETS LPR 解析仅支持 JSON")
    def _reject_constant(token: str) -> Any:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"CFETS LPR JSON 含非法数值常量: {token}")

    try:
        payload = json.loads(artifact.content_bytes.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS LPR JSON 解析失败") from exc
    if not isinstance(payload, Mapping) or not isinstance(payload.get("records"), list):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS LPR JSON 缺少 records")
    rows: list[MacroObservation] = []
    seen: set[tuple[str, date]] = set()
    for idx, item in enumerate(payload["records"]):
        if not isinstance(item, Mapping):
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS LPR records 条目非法")
        date_raw = item.get("showDateCN")
        obs = _parse_iso_date(date_raw, "showDateCN")
        for key, sid in (("1Y", "cn_lpr_1y"), ("5Y", "cn_lpr_5y")):
            raw = item.get(key)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            if isinstance(raw, str) and "%" in raw:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "LPR 值不得带百分号")
            value = _parse_finite_float(raw, key)
            logical = (sid, obs)
            if logical in seen:
                raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"CFETS LPR 重复观测日: {logical}")
            seen.add(logical)
            row = MacroObservation(
                series_id=sid, period_start=obs, period_end=obs,
                release_id=release_id, status=ObservationStatus.REPORTED,
                source_locator=f"json:records[{idx}]", value=value, observation_date=obs,
            )
            try:
                check_macro_observation_row(row)
            except GateError as exc:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
            rows.append(row)
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS LPR JSON 无有效观测行")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


def parse_yield_daily_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_unit: str | None = None,
    allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES,
) -> tuple[MacroObservation, ...]:
    """解析中美 10Y 国债日频收益率离线归档（CSV/JSON），严格三等式匹配且仅接受 pct 口径。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    allowed = _validate_allowed_series(allowed_series)
    if default_unit is not None and (not isinstance(default_unit, str) or not default_unit.strip()):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "default_unit 必须为非空字符串")
    records, _shape = _read_table(artifact)
    _require_keys(records, _YIELD_REQUIRED)

    rows: list[MacroObservation] = []
    seen: set[tuple[str, date]] = set()
    for locator, item in records:
        series_id = _require_text(item.get("series_id"), "series_id")
        if series_id not in allowed:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"收益率 series_id 不在白名单: {series_id!r}")
        obs_date = _parse_iso_date(item.get("observation_date"), "observation_date")
        for key in ("period_start", "period_end"):
            if not _is_blank(item.get(key)):
                bound = _parse_iso_date(item.get(key), key)
                if bound != obs_date:
                    raise AdapterError(
                        CODE_ADAPTER_BASIS_MISMATCH,
                        f"收益率必须日频三等式（period_start == period_end == observation_date），"
                        f"{key}={bound} 与 observation_date={obs_date} 不一致",
                    )
        _yield_unit(item.get("unit"), default_unit)
        status = _parse_status(item.get("status"))
        if status is ObservationStatus.REPORTED:
            if _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 行 value 不得为空")
            value: float | None = _parse_finite_float(item.get("value"), "value")
        else:
            if not _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{status.value} 行 value 必须为空")
            value = None
        key = (series_id, obs_date)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的逻辑键: {key}")
        seen.add(key)
        row = MacroObservation(
            series_id=series_id, period_start=obs_date, period_end=obs_date,
            release_id=release_id, status=status, source_locator=locator,
            value=value, observation_date=obs_date,
        )
        try:
            check_macro_observation_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 债市交易日历
# --------------------------------------------------------------------------- #
def _parse_bool(raw: object, shape: str, label: str) -> bool:
    if shape == "csv":
        if isinstance(raw, str):
            text = raw.strip().lower()
            if text == "true":
                return True
            if text == "false":
                return False
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为 true/false: {raw!r}")
    if isinstance(raw, bool):
        return raw
    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为原生布尔值: {raw!r}")


def parse_yield_calendar_archive(
    artifact: RawArtifact,
    *,
    require_verifiable: bool = False,
    allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES,
) -> tuple[TradingCalendarEntry, ...]:
    """解析债市交易日历离线归档（CSV/JSON），返回按 business_key() 排序的 TradingCalendarEntry 元组。"""
    _require_artifact(artifact)
    allowed = _validate_allowed_series(allowed_series)
    records, shape = _read_table(artifact)
    _require_keys(records, _CAL_REQUIRED)

    rows: list[TradingCalendarEntry] = []
    seen: set[tuple[str, str, date]] = set()
    for _locator, item in records:
        calendar_version = _require_text(item.get("calendar_version"), "calendar_version")
        series_id = _require_text(item.get("series_id"), "series_id")
        if series_id not in allowed:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"债市日历 series_id 不在白名单: {series_id!r}")
        basis = _require_text(item.get("basis"), "basis")
        if require_verifiable:
            basis_l = basis.lower()
            if basis_l in _GENERIC_CAL_BASIS or any(k in basis_l for k in ("synthetic", "fixture")):
                raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"债市日历 basis 为占位口径: {basis!r}")
        cal_date = _parse_iso_date(item.get("calendar_date"), "calendar_date")
        cov_start = _parse_iso_date(item.get("coverage_start"), "coverage_start")
        cov_end = _parse_iso_date(item.get("coverage_end"), "coverage_end")
        if not (cov_start <= cal_date <= cov_end):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID,
                               f"calendar_date={cal_date} 不在覆盖窗 {cov_start}..{cov_end}")
        expected = _parse_bool(item.get("expected_value"), shape, "expected_value")
        key = (calendar_version, series_id, cal_date)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的日历键: {key}")
        seen.add(key)
        row = TradingCalendarEntry(
            calendar_version=calendar_version, series_id=series_id, calendar_date=cal_date,
            expected_value=expected, basis=basis, coverage_start=cov_start, coverage_end=cov_end,
        )
        try:
            check_calendar_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 标准 Parquet 批次发布封装
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PublishedMacroBatches:
    """宏观与 10Y 利差离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest | None
    series_manifest: ParquetManifest | None
    calendar_manifest: ParquetManifest | None
    observation_manifest: ParquetManifest | None
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def _is_sequence(value: object) -> bool:
    return not isinstance(value, (str, bytes)) and isinstance(value, Sequence)


def publish_macro_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release] = (),
    series_rows: Sequence[MacroSeries] = (),
    calendar_entries: Sequence[TradingCalendarEntry] = (),
    observations: Sequence[MacroObservation] = (),
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedMacroBatches:
    """按 core.release → macro.series → ref.trading_calendar → macro.observation 顺序发布。"""
    if (not isinstance(batch_prefix, str) or not _BATCH_PREFIX_RE.match(batch_prefix)
            or batch_prefix.startswith(".staging-")):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"batch_prefix 非法: {batch_prefix!r}")
    if (not isinstance(published_at, datetime) or published_at.tzinfo is None
            or published_at.tzinfo.utcoffset(published_at) is None):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "published_at 必须为带时区 datetime")
    for name, seq in (("releases", releases), ("series_rows", series_rows),
                      ("calendar_entries", calendar_entries), ("observations", observations)):
        if not _is_sequence(seq):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{name} 必须为序列")
    if not series_rows and not calendar_entries and not observations:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "series_rows/calendar_entries/observations 不得同时为空")
    if observations and not releases:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "发布观测批次必须提供 releases")
    if series_rows and observations:
        known = {row.series_id for row in series_rows}
        for obs in observations:
            if obs.series_id not in known:
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"观测 series_id={obs.series_id!r} 未在 series_rows 中登记",
                )

    out = Path(out_dir)
    release_manifest: ParquetManifest | None = None
    series_manifest: ParquetManifest | None = None
    calendar_manifest: ParquetManifest | None = None
    observation_manifest: ParquetManifest | None = None
    batch_dirs: list[Path] = []
    if releases:
        release_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-release", dataset="core.release",
                object_name="core.release", schema_version=schema_version,
                rows=sorted(releases, key=lambda row: row.business_key()),
                published_at=published_at,
            ), out)
        batch_dirs.append(release_manifest.path)
    if series_rows:
        series_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-series", dataset="macro.series",
                object_name="macro.series", schema_version=schema_version,
                rows=sorted(series_rows, key=lambda row: row.business_key()),
                published_at=published_at,
            ), out)
        batch_dirs.append(series_manifest.path)
    if calendar_entries:
        calendar_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-calendar", dataset="ref.trading_calendar",
                object_name="ref.trading_calendar", schema_version=schema_version,
                rows=sorted(calendar_entries, key=lambda row: row.business_key()),
                published_at=published_at,
            ), out)
        batch_dirs.append(calendar_manifest.path)
    if observations:
        observation_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-observation", dataset="macro.observation",
                object_name="macro.observation", schema_version=schema_version,
                rows=sorted(observations, key=lambda row: row.business_key()),
                published_at=published_at,
            ), out, release_batches=(release_manifest.path,))
        batch_dirs.append(observation_manifest.path)
    return PublishedMacroBatches(
        release_manifest=release_manifest, series_manifest=series_manifest,
        calendar_manifest=calendar_manifest, observation_manifest=observation_manifest,
        batch_dirs=tuple(batch_dirs), out_dir=out,
    )



class _HTMLTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None


def parse_chinabond_yield_html(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_unit: str = "pct",
) -> tuple[MacroObservation, ...]:
    """解析中债国债收益率曲线历史查询 HTML 表格中的 10 年期日频收益率。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    media = str(artifact.media_type).split(";", 1)[0].strip().lower()
    if media not in ("text/html", "application/xhtml+xml"):
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"中债 10Y 仅接受 HTML: {artifact.media_type!r}")
    _yield_unit(None, default_unit)
    try:
        text = artifact.content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "中债 HTML UTF-8 解码失败") from exc
    parser = _HTMLTableParser()
    try:
        parser.feed(text)
    except Exception as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "中债 HTML 解析失败") from exc
    rows: list[MacroObservation] = []
    seen: set[date] = set()
    for table in parser.tables:
        col_idx = None
        date_col = 1
        header_row = None
        for ri, row in enumerate(table):
            for ci, cell in enumerate(row):
                cleaned = re.sub(r"\s+", "", cell)
                if cleaned in ("10年", "10年期", "10Y"):
                    col_idx = ci
                if "日期" in cleaned and any("10" in re.sub(r"\s+", "", c) for c in row):
                    header_row = ri
            if header_row is not None:
                date_col = next((ci for ci, c in enumerate(table[header_row]) if "日期" in re.sub(r"\s+", "", c)), 1)
            if col_idx is not None and header_row is not None:
                break
        if col_idx is None or header_row is None:
            continue
        for ri in range(header_row + 1, len(table)):
            row = table[ri]
            if not row or len(row) <= max(1, col_idx):
                continue
            if "中债国债收益率曲线" not in re.sub(r"\s+", "", row[0]):
                continue
            dtext = row[date_col].strip() if len(row) > date_col else ""
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dtext):
                continue
            try:
                obs = date.fromisoformat(dtext)
            except ValueError as exc:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"中债日期非法: {dtext!r}") from exc
            raw = row[col_idx].strip()
            if raw in ("", "-", "—"):
                continue
            if "%" in raw:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"中债收益率禁止 % 字面量: {raw!r}")
            value = _parse_finite_float(raw, "value")
            if obs in seen:
                raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"中债 10Y 重复日期: {obs}")
            seen.add(obs)
            row_obj = MacroObservation(
                series_id=CN10Y, period_start=obs, period_end=obs, release_id=release_id,
                status=ObservationStatus.REPORTED, source_locator=f"html:table:row={ri}", value=value,
                observation_date=obs,
            )
            try:
                check_macro_observation_row(row_obj)
            except GateError as exc:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
            rows.append(row_obj)
        if rows:
            break
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "中债 HTML 无有效 10Y 国债收益率行")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)

def parse_nyfed_effr_json(
    artifact: RawArtifact,
    *,
    release_id: str,
    series_id: str = "us_fed_funds_upper",
) -> tuple[MacroObservation, ...]:
    """解析纽约联储 Markets Data API EFFR JSON 的目标区间上限（仅 EFFR 条目）。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    series_id = _require_text(series_id, "series_id")
    if str(artifact.media_type).split(";", 1)[0].strip().lower() not in _JSON_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, "NYFed EFFR 仅支持 JSON")
    def _reject_constant(token: str) -> Any:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"NYFed EFFR JSON 含非法数值常量: {token}")

    try:
        payload = json.loads(artifact.content_bytes.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "NYFed EFFR JSON 解析失败") from exc
    if not isinstance(payload, Mapping) or not isinstance(payload.get("refRates"), list):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "NYFed EFFR JSON 缺少 refRates")
    rows: list[MacroObservation] = []
    seen: set[date] = set()
    for idx, item in enumerate(payload["refRates"]):
        if not isinstance(item, Mapping):
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "NYFed EFFR refRates 条目非法")
        kind = item.get("type")
        if kind is not None:
            if not isinstance(kind, str):
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "NYFed EFFR type 字段非法")
            if kind.strip().upper() != "EFFR":
                continue
        obs = _parse_iso_date(item.get("effectiveDate"), "effectiveDate")
        raw = item.get("targetRateTo")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        if isinstance(raw, bool) or (isinstance(raw, str) and "%" in raw):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "NYFed EFFR targetRateTo 非法数值")
        value = _parse_finite_float(raw, "targetRateTo")
        if obs in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"NYFed EFFR 重复生效日: {obs}")
        seen.add(obs)
        row = MacroObservation(
            series_id=series_id, period_start=obs, period_end=obs,
            release_id=release_id, status=ObservationStatus.REPORTED,
            source_locator=f"json:refRates[{idx}]", value=value, observation_date=obs,
        )
        try:
            check_macro_observation_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "NYFed EFFR JSON 无有效观测行")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


__all__ = [
    "DEFAULT_YIELD_SERIES",
    "YIELD_PCT_UNIT_ALIASES",
    "MACRO_UNIT_ALIASES",
    "parse_macro_series_archive",
    "parse_macro_observation_archive",
    "parse_yield_daily_archive",
    "parse_us_treasury_yield_curve_csv",
    "parse_fred_macro_csv",
    "parse_chinabond_yield_html",
    "parse_nyfed_effr_json",
    "parse_cfets_lpr_json",
    "parse_yield_calendar_archive",
    "PublishedMacroBatches",
    "publish_macro_archive_batches",
]
