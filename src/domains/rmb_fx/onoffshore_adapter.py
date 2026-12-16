"""同刻在岸 / 离岸美元兑人民币报价纯离线适配器与只读价差派生（Task D6d）。

严格离线：只解析 ``RawArtifact`` 内的本地归档字节，不联网、不改写口径。
- 复用 ``adapter_base`` 既有 14 个受控错码（零新增错码、零裸字符串错码字面量）；
- 归档解析只落单侧原始报价（``fx.price_intraday``，10 字段），绝不落盘派生价差列；
- 同刻语义：显式带偏移 ``quote_timestamp`` 与 IANA ``quote_timezone`` 偏移一致，归一 UTC；
- 只读派生 ``compute_onoffshore_spread`` 强制两侧 ``sampled_at_utc`` 严格相等、
  两侧均 ``cny_per_usd`` 且为有限正数，固定公式 ``usd_cnh - usd_cny``（单位 ``pips``）；
- 只读视图 ``OnOffshoreSpreadStore`` 按 ``as_of`` 选版：同 ``available_at`` 异载荷抛
  ``CODE_ADAPTER_AMBIGUOUS_RECORD``，撤回/屏蔽抛 ``CODE_ADAPTER_VALUE_INVALID``，绝不复活旧值；
- 绝不接入报告层（不导入 ``report_snapshot`` / ``renderer``）。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass, fields
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.domains.rmb_fx.adapter_base import (
    CODE_ADAPTER_AMBIGUOUS_RECORD,
    CODE_ADAPTER_BASIS_MISMATCH,
    CODE_ADAPTER_DATE_OUT_OF_MONTH,
    CODE_ADAPTER_DUPLICATE_RECORD,
    CODE_ADAPTER_FORMAT_UNSUPPORTED,
    CODE_ADAPTER_PARSE_FAILED,
    CODE_ADAPTER_RAW_HASH_MISMATCH,
    CODE_ADAPTER_RELEASE_INVALID,
    CODE_ADAPTER_VALUE_INVALID,
    AdapterError,
    RawArtifact,
)
from src.domains.rmb_fx.contracts import (
    FxPriceIntraday,
    ObservationStatus,
    QuoteDirection,
    Release,
)
from src.domains.rmb_fx.gates import GateError, check_fx_intraday_row
from src.domains.rmb_fx.parquet_batch import (
    ParquetManifest,
    load_batch,
    publish_parquet_batch,
)
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.view import BatchRef, _manifest_sha

# --------------------------------------------------------------------------- #
# 受控常量
# --------------------------------------------------------------------------- #
INTRADAY_OBJECT = "fx.price_intraday"
USDCNY = "fx.usd_cny"
USDCNH = "fx.usd_cnh"
DEFAULT_ONOFFSHORE_SERIES: tuple[str, str] = (USDCNY, USDCNH)
ONOFFSHORE_QUOTE_UNIT_ALIASES: frozenset[str] = frozenset({
    "cny_per_usd",
    "rate",
    "spot_rate",
})
ONOFFSHORE_SPREAD_FORMULA = "usd_cnh - usd_cny"
ONOFFSHORE_SPREAD_UNIT = "pips"

_CSV_MEDIA = {"text/csv", "application/csv"}
_JSON_MEDIA = {"application/json", "text/json"}
_REQUIRED_KEYS = ("series_id", "quote_timestamp", "quote_timezone", "quote_direction", "value")
_BATCH_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SPACES_RE = re.compile(r"\s+")


# --------------------------------------------------------------------------- #
# 解析基元
# --------------------------------------------------------------------------- #
def _require_artifact(artifact: object) -> RawArtifact:
    if not isinstance(artifact, RawArtifact):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "artifact 必须为 RawArtifact")
    return artifact


def _require_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为非空字符串")
    return value.strip()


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


def _require_keys(records: Sequence[tuple[str, dict[str, Any]]]) -> None:
    for locator, item in records:
        for key in _REQUIRED_KEYS:
            if key not in item:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"{locator} 缺少必填键: {key}")


def _parse_aware_timestamp(raw: object, label: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为 ISO-8601 字符串")
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 非法时间: {raw!r}") from exc
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须带显式时区偏移: {raw!r}")
    return parsed


def _parse_timezone(raw: object) -> ZoneInfo:
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "quote_timezone 必须为非空字符串")
    try:
        return ZoneInfo(raw.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 IANA 时区: {raw!r}") from exc


def _parse_direction(raw: object) -> QuoteDirection:
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "quote_direction 必须为非空字符串")
    try:
        return QuoteDirection(raw.strip())
    except ValueError as exc:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"非法 quote_direction: {raw!r}") from exc


def _parse_status(raw: object) -> ObservationStatus:
    if _is_blank(raw):
        return ObservationStatus.REPORTED
    if not isinstance(raw, str) or raw.strip().lower() not in {"reported", "suppressed", "withdrawn"}:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 status: {raw!r}")
    return ObservationStatus(raw.strip().lower())


def _parse_positive_price(raw: object) -> float:
    if isinstance(raw, bool) or raw is None:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价非法: {raw!r}")
    if isinstance(raw, str):
        text = raw.strip()
        if not text or "%" in text or "," in text:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价非纯数值文本: {raw!r}")
        try:
            number = float(text)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价不是数值: {raw!r}") from exc
    elif isinstance(raw, (int, float)):
        try:
            number = float(raw)
        except OverflowError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价超出浮点范围: {raw!r}") from exc
    else:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价类型非法: {type(raw).__name__}")
    if not math.isfinite(number):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"报价必须为有限实数: {raw!r}")
    if number <= 0.0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"双边汇率报价必须为正数: {raw!r}")
    return number


def _parse_unit(raw: object) -> None:
    if _is_blank(raw):
        return
    if not isinstance(raw, str):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "unit 必须为字符串")
    key = _SPACES_RE.sub(" ", raw.strip()).lower()
    if key not in ONOFFSHORE_QUOTE_UNIT_ALIASES:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"未登记的同刻报价单位: {raw!r}")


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


# --------------------------------------------------------------------------- #
# 归档解析
# --------------------------------------------------------------------------- #
def parse_onoffshore_quote_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    allowed_series: Sequence[str] = DEFAULT_ONOFFSHORE_SERIES,
    expected_month: date | None = None,
) -> tuple[FxPriceIntraday, ...]:
    """解析同刻在岸/离岸报价离线归档（CSV/JSON），仅落原始报价、不落派生价差列。"""
    _require_artifact(artifact)
    release_id = _require_text(release_id, "release_id")
    allowed = _validate_allowed_series(allowed_series)
    if expected_month is not None:
        if (not isinstance(expected_month, date) or isinstance(expected_month, datetime)
                or expected_month.day != 1):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "expected_month 必须为当月 1 日纯 date")
    records, _shape = _read_table(artifact)
    _require_keys(records)

    rows: list[FxPriceIntraday] = []
    seen: set[tuple[str, datetime]] = set()
    for locator, item in records:
        series_id = _require_text(item.get("series_id"), "series_id")
        if series_id not in allowed:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"series_id 不在白名单: {series_id!r}")
        tz = _parse_timezone(item.get("quote_timezone"))
        quote_ts = _parse_aware_timestamp(item.get("quote_timestamp"), "quote_timestamp")
        if quote_ts.utcoffset() != quote_ts.astimezone(tz).utcoffset():
            raise AdapterError(
                CODE_ADAPTER_BASIS_MISMATCH,
                f"quote_timestamp 偏移与 quote_timezone={tz.key!r} 矛盾: {item.get('quote_timestamp')!r}",
            )
        sampled = quote_ts.astimezone(timezone.utc)
        if not _is_blank(item.get("sampled_at_utc")):
            declared = _parse_aware_timestamp(item.get("sampled_at_utc"), "sampled_at_utc")
            if declared.utcoffset() != timezone.utc.utcoffset(declared):
                raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "sampled_at_utc 必须为 UTC 偏移 0")
            if declared != sampled:
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"sampled_at_utc={declared.isoformat()} 与 quote_timestamp 归一值不一致",
                )
        if expected_month is not None:
            actual_month = date(sampled.year, sampled.month, 1)
            if actual_month != expected_month:
                raise AdapterError(
                    CODE_ADAPTER_DATE_OUT_OF_MONTH,
                    f"报价 UTC 月度 {actual_month.isoformat()} 超出 expected_month={expected_month.isoformat()}",
                )
        _parse_unit(item.get("unit"))
        direction = _parse_direction(item.get("quote_direction"))
        status = _parse_status(item.get("status"))
        if status is ObservationStatus.REPORTED:
            if _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 行 value 不得为空")
            value: float | None = _parse_positive_price(item.get("value"))
        else:
            if not _is_blank(item.get("value")):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{status.value} 行 value 必须为空")
            value = None
        venue = item.get("venue")
        if venue is not None:
            if not isinstance(venue, str):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "venue 必须为字符串或空")
            venue = venue.strip() or None
        key = (series_id, sampled)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的逻辑键: {key}")
        seen.add(key)
        row = FxPriceIntraday(
            series_id=series_id, sampled_at_utc=sampled, release_id=release_id,
            quote_timestamp=quote_ts, quote_timezone=tz.key,
            quote_direction=direction, value=value, status=status,
            source_locator=locator, venue=venue,
        )
        try:
            check_fx_intraday_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 标准 Parquet 批次发布
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PublishedOnOffshoreBatches:
    """同刻在岸/离岸报价离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest
    intraday_manifest: ParquetManifest
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def _is_nonempty_sequence(value: object) -> bool:
    return not isinstance(value, (str, bytes)) and isinstance(value, Sequence) and len(value) > 0


def publish_onoffshore_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    quote_rows: Sequence[FxPriceIntraday],
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedOnOffshoreBatches:
    """按 core.release → fx.price_intraday 顺序原子发布标准 Parquet 批次。"""
    if (not isinstance(batch_prefix, str) or not _BATCH_PREFIX_RE.match(batch_prefix)
            or batch_prefix.startswith(".staging-")):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"batch_prefix 非法: {batch_prefix!r}")
    if (not isinstance(published_at, datetime) or published_at.tzinfo is None
            or published_at.tzinfo.utcoffset(published_at) is None):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "published_at 必须为带时区 datetime")
    if not _is_nonempty_sequence(releases):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "releases 必须为非空序列")
    if not _is_nonempty_sequence(quote_rows):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "quote_rows 必须为非空序列")

    out = Path(out_dir)
    release_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-release", dataset="core.release",
            object_name="core.release", schema_version=schema_version,
            rows=sorted(releases, key=lambda row: row.business_key()),
            published_at=published_at,
        ), out)
    intraday_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-intraday", dataset=INTRADAY_OBJECT,
            object_name=INTRADAY_OBJECT, schema_version=schema_version,
            rows=sorted(quote_rows, key=lambda row: row.business_key()),
            published_at=published_at,
        ), out, release_batches=(release_manifest.path,))
    return PublishedOnOffshoreBatches(
        release_manifest=release_manifest, intraday_manifest=intraday_manifest,
        batch_dirs=(release_manifest.path, intraday_manifest.path), out_dir=out,
    )


# --------------------------------------------------------------------------- #
# 只读同刻价差派生
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class OnOffshoreSpread:
    """同刻在岸/离岸只读派生价差（绝不回写 Canonical）。"""

    sampled_at_utc: datetime
    onshore_series_id: str
    offshore_series_id: str
    onshore_quote_timestamp: datetime
    offshore_quote_timestamp: datetime
    onshore_quote_timezone: str
    offshore_quote_timezone: str
    onshore_value: float
    offshore_value: float
    onshore_release_id: str
    offshore_release_id: str
    quote_direction: str
    spread_rate: float
    spread_pips: float
    unit: str
    formula: str


def _require_aware_dt(value: object, label: str, code: str) -> datetime:
    if (not isinstance(value, datetime) or value.tzinfo is None
            or value.tzinfo.utcoffset(value) is None):
        raise AdapterError(code, f"{label} 必须为带时区 datetime")
    return value


def _quote_price(row: FxPriceIntraday) -> float:
    if row.status is not ObservationStatus.REPORTED:
        raise AdapterError(
            CODE_ADAPTER_VALUE_INVALID,
            f"{row.series_id}@{row.sampled_at_utc.isoformat()} 最新状态 {row.status.value}，不派生价差",
        )
    if isinstance(row.value, bool) or not isinstance(row.value, (int, float)):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{row.series_id} 报价非法: {row.value!r}")
    try:
        number = float(row.value)
    except OverflowError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{row.series_id} 报价溢出") from exc
    if not math.isfinite(number) or number <= 0.0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{row.series_id} 报价必须为有限正数")
    return number


def compute_onoffshore_spread(
    onshore: FxPriceIntraday,
    offshore: FxPriceIntraday,
) -> OnOffshoreSpread:
    """纯函数只读派生同刻价差：两侧 sampled_at_utc 严格相等、方向 cny_per_usd、有限正数。"""
    if not isinstance(onshore, FxPriceIntraday) or not isinstance(offshore, FxPriceIntraday):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "两侧报价必须为 FxPriceIntraday")
    if onshore.series_id != USDCNY or offshore.series_id != USDCNH:
        raise AdapterError(
            CODE_ADAPTER_BASIS_MISMATCH,
            f"价差要求 onshore={USDCNY!r} 且 offshore={USDCNH!r}，"
            f"收到 {onshore.series_id!r}/{offshore.series_id!r}",
        )
    on_ts = _require_aware_dt(onshore.sampled_at_utc, "onshore.sampled_at_utc", CODE_ADAPTER_VALUE_INVALID)
    off_ts = _require_aware_dt(offshore.sampled_at_utc, "offshore.sampled_at_utc", CODE_ADAPTER_VALUE_INVALID)
    if on_ts != off_ts:
        raise AdapterError(
            CODE_ADAPTER_BASIS_MISMATCH,
            f"两侧 sampled_at_utc 不等（{on_ts.isoformat()} vs {off_ts.isoformat()}），拒绝派生",
        )
    for row in (onshore, offshore):
        q_ts = _require_aware_dt(row.quote_timestamp, "quote_timestamp", CODE_ADAPTER_VALUE_INVALID)
        if q_ts != on_ts:
            raise AdapterError(
                CODE_ADAPTER_BASIS_MISMATCH,
                f"{row.series_id} quote_timestamp 与 sampled_at_utc 不同瞬时",
            )
        if row.quote_direction is not QuoteDirection.CNY_PER_USD:
            raise AdapterError(
                CODE_ADAPTER_BASIS_MISMATCH,
                f"{row.series_id} 方向必须为 cny_per_usd，收到 {row.quote_direction!r}",
            )
    on_value = _quote_price(onshore)
    off_value = _quote_price(offshore)
    spread_rate = off_value - on_value
    if not math.isfinite(spread_rate):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "spread_rate 非有限")
    if spread_rate == 0.0:
        spread_rate = 0.0
    spread_pips = spread_rate * 10000.0
    if not math.isfinite(spread_pips):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "spread_pips 非有限")
    if spread_pips == 0.0:
        spread_pips = 0.0
    return OnOffshoreSpread(
        sampled_at_utc=on_ts.astimezone(timezone.utc),
        onshore_series_id=onshore.series_id, offshore_series_id=offshore.series_id,
        onshore_quote_timestamp=onshore.quote_timestamp,
        offshore_quote_timestamp=offshore.quote_timestamp,
        onshore_quote_timezone=onshore.quote_timezone,
        offshore_quote_timezone=offshore.quote_timezone,
        onshore_value=on_value, offshore_value=off_value,
        onshore_release_id=onshore.release_id, offshore_release_id=offshore.release_id,
        quote_direction=QuoteDirection.CNY_PER_USD.value,
        spread_rate=spread_rate, spread_pips=spread_pips,
        unit=ONOFFSHORE_SPREAD_UNIT, formula=ONOFFSHORE_SPREAD_FORMULA,
    )


_RELEASE_FIELDS = tuple(f.name for f in fields(Release))


def _release_signature(release: Release) -> tuple:
    return tuple(getattr(release, name) for name in _RELEASE_FIELDS)


def _row_from_loaded(item: dict[str, Any], release_id: str, release: Release) -> FxPriceIntraday:
    try:
        sampled = _parse_aware_timestamp(item.get("sampled_at_utc"), "sampled_at_utc")
        quote_ts = _parse_aware_timestamp(item.get("quote_timestamp"), "quote_timestamp")
        if sampled.utcoffset() != timezone.utc.utcoffset(sampled) or sampled != quote_ts:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "已发布行 sampled_at_utc/quote_timestamp 不自洽")
        row = FxPriceIntraday(
            series_id=item["series_id"], sampled_at_utc=sampled,
            release_id=str(item["release_id"]), quote_timestamp=quote_ts,
            quote_timezone=item["quote_timezone"],
            quote_direction=QuoteDirection(item["quote_direction"]),
            value=item["value"], status=ObservationStatus(item["status"]),
            source_locator=item["source_locator"], venue=item.get("venue"),
        )
        check_fx_intraday_row(row)
    except (KeyError, TypeError, ValueError, GateError) as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"已发布行非法: {exc}") from exc
    if release.release_id != row.release_id or release.availability_basis is None:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "已发布行 release 引用不一致")
    return row


class OnOffshoreSpreadStore:
    """fx.price_intraday 已提交 Parquet 批次的隔离只读视图（按 as_of 选版 + 严格同刻价差派生）。"""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, datetime, str], FxPriceIntraday] = {}
        self._releases: dict[str, Release] = {}
        self._registry: tuple[BatchRef, ...] = ()

    @property
    def registry(self) -> tuple[BatchRef, ...]:
        return self._registry

    def count(self) -> dict[str, int]:
        return {"quotes": len(self._rows), "releases": len(self._releases)}

    def _resolve_dirs(self, batches: Sequence[Any], batch_dirs: Sequence[str | Path] | None) -> list[Path]:
        if not isinstance(batches, Sequence) or isinstance(batches, (str, bytes)) or len(batches) == 0:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "批次集合必须为非空序列")
        dirs = list(batch_dirs) if batch_dirs is not None else None
        if dirs is not None and len(dirs) != len(batches):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "batch_dirs 长度必须与 batches 一致")
        if isinstance(batches[0], BatchRef):
            if not all(isinstance(ref, BatchRef) for ref in batches):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "batches 不得混用 BatchRef 与路径")
            if dirs is None:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "传入 BatchRef 时必须同时提供等长 batch_dirs")
            out: list[Path] = []
            for ref, item in zip(batches, dirs):
                path = Path(item)
                if ref.dataset != INTRADAY_OBJECT:
                    raise AdapterError(
                        CODE_ADAPTER_BASIS_MISMATCH,
                        f"BatchRef.dataset={ref.dataset!r}，只接受 {INTRADAY_OBJECT!r}",
                    )
                if not path.is_dir():
                    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"批次目录不存在: {item}")
                manifest_path = path / "manifest.json"
                if not manifest_path.is_file():
                    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"批次目录缺 manifest.json: {item}")
                from src.domains.rmb_fx.parquet_batch import read_manifest
                manifest = read_manifest(path)
                if manifest.dataset != ref.dataset or manifest.batch_id != ref.batch_id:
                    raise AdapterError(
                        CODE_ADAPTER_VALUE_INVALID,
                        f"BatchRef 身份与清单不一致: {ref.dataset}/{ref.batch_id} vs "
                        f"{manifest.dataset}/{manifest.batch_id}",
                    )
                if _manifest_sha(path) != ref.manifest_sha256:
                    raise AdapterError(CODE_ADAPTER_RAW_HASH_MISMATCH, f"BatchRef 清单哈希不符: {item}")
                out.append(path)
            return out
        if dirs is not None:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "路径模式不得额外提供 batch_dirs")
        paths: list[Path] = []
        for item in batches:
            if not isinstance(item, (str, Path)):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"批次路径非法: {item!r}")
            paths.append(Path(item))
        return paths

    def load(
        self,
        batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
    ) -> int:
        paths = self._resolve_dirs(batches, batch_dirs)
        rows: dict[tuple[str, datetime, str], FxPriceIntraday] = {}
        releases: dict[str, Release] = {}
        release_sigs: dict[str, tuple] = {}
        new_registry: list[BatchRef] = []
        for path in paths:
            loaded = load_batch(path)
            if loaded.object_name != INTRADAY_OBJECT:
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"{path}: object_name={loaded.object_name!r}，只接受 {INTRADAY_OBJECT!r}",
                )
            new_registry.append(
                BatchRef(
                    dataset=loaded.manifest.dataset,
                    batch_id=loaded.manifest.batch_id,
                    manifest_sha256=_manifest_sha(path),
                )
            )
            for release in loaded.releases.values():
                sig = _release_signature(release)
                seen = release_sigs.get(release.release_id)
                if seen is not None and seen != sig:
                    raise AdapterError(
                        CODE_ADAPTER_AMBIGUOUS_RECORD,
                        f"release_id={release.release_id!r} 跨批签名冲突",
                    )
                release_sigs[release.release_id] = sig
                releases[release.release_id] = release
            for item in loaded.rows:
                rid = item.get("release_id")
                if rid not in loaded.releases:
                    raise AdapterError(
                        CODE_ADAPTER_VALUE_INVALID,
                        f"行 release_id={rid!r} 无已校验 release 记录",
                    )
                row = _row_from_loaded(item, rid, loaded.releases[rid])
                key = row.business_key()
                seen_row = rows.get(key)
                if seen_row is not None and seen_row.content_signature() != row.content_signature():
                    raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, f"业务键载荷冲突: {key}")
                rows[key] = row
        self._rows = rows
        self._releases = releases
        self._registry = tuple(new_registry)
        return len(rows)

    def _visible_side(self, series_id: str, target_utc: datetime, as_of: datetime) -> FxPriceIntraday:
        candidates = [
            row for row in self._rows.values()
            if row.series_id == series_id and row.sampled_at_utc == target_utc
            and self._releases[row.release_id].available_at <= as_of
        ]
        if not candidates:
            raise AdapterError(
                CODE_ADAPTER_BASIS_MISMATCH,
                f"{series_id} 在 {target_utc.isoformat()} 无可见报价（available_at <= {as_of.isoformat()}）",
            )
        latest = max(self._releases[row.release_id].available_at for row in candidates)
        tied = [row for row in candidates if self._releases[row.release_id].available_at == latest]
        if len({row.content_signature() for row in tied}) > 1:
            raise AdapterError(
                CODE_ADAPTER_AMBIGUOUS_RECORD,
                f"{series_id} 在 {target_utc.isoformat()} 同刻 {latest.isoformat()} 存在异载荷 "
                f"{sorted(row.release_id for row in tied)}",
            )
        return tied[0]

    def list_common_instants(
        self,
        *,
        as_of: datetime,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
    ) -> tuple[datetime, ...]:
        as_of = _require_aware_dt(as_of, "as_of", CODE_ADAPTER_RELEASE_INVALID)
        start = None if start_utc is None else _require_aware_dt(
            start_utc, "start_utc", CODE_ADAPTER_VALUE_INVALID).astimezone(timezone.utc)
        end = None if end_utc is None else _require_aware_dt(
            end_utc, "end_utc", CODE_ADAPTER_VALUE_INVALID).astimezone(timezone.utc)
        if start is not None and end is not None and start > end:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "start_utc 不得晚于 end_utc")
        onshore = {row.sampled_at_utc for row in self._rows.values()
                   if row.series_id == USDCNY and self._releases[row.release_id].available_at <= as_of}
        offshore = {row.sampled_at_utc for row in self._rows.values()
                    if row.series_id == USDCNH and self._releases[row.release_id].available_at <= as_of}
        common = sorted(onshore & offshore)
        return tuple(
            instant for instant in common
            if (start is None or instant >= start) and (end is None or instant <= end)
        )

    def spread_at(
        self,
        sampled_at: datetime,
        *,
        as_of: datetime,
    ) -> OnOffshoreSpread:
        as_of = _require_aware_dt(as_of, "as_of", CODE_ADAPTER_RELEASE_INVALID)
        sampled = _require_aware_dt(sampled_at, "sampled_at", CODE_ADAPTER_VALUE_INVALID)
        target = sampled.astimezone(timezone.utc)
        onshore = self._visible_side(USDCNY, target, as_of)
        offshore = self._visible_side(USDCNH, target, as_of)
        return compute_onoffshore_spread(onshore, offshore)

    def spreads_in_window(
        self,
        *,
        as_of: datetime,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
    ) -> tuple[OnOffshoreSpread, ...]:
        instants = self.list_common_instants(as_of=as_of, start_utc=start_utc, end_utc=end_utc)
        return tuple(self.spread_at(instant, as_of=as_of) for instant in instants)


__all__ = [
    "INTRADAY_OBJECT",
    "DEFAULT_ONOFFSHORE_SERIES",
    "ONOFFSHORE_QUOTE_UNIT_ALIASES",
    "ONOFFSHORE_SPREAD_FORMULA",
    "ONOFFSHORE_SPREAD_UNIT",
    "parse_onoffshore_quote_archive",
    "PublishedOnOffshoreBatches",
    "publish_onoffshore_archive_batches",
    "OnOffshoreSpread",
    "compute_onoffshore_spread",
    "OnOffshoreSpreadStore",
]
