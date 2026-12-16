"""门禁：枚举、数值、引用登记、状态-数值、SAFE 双金额列、可用时点与 as_of 顺序。

设计原则（评审 P1-1 / P1-2 修订）：
- 枚举与数值一律显式校验，非法值返回稳定的 GateError.code，不靠属性访问崩溃
- 引用登记表为空集表示“没有登记”，不是“跳过检查”；跳过必须显式传 None
"""

from __future__ import annotations

import math
import numbers
from datetime import date, datetime, time, timedelta
from typing import Iterable, Type

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    Frequency,
    FxPriceIntraday, FxPriceMonthEnd,
    InstrumentKind,
    Layer,
    MacroObservation,
    MacroSeries,
    Measure,
    SeasonalAdjustment,
    Unit,
    OBJECT_LAYERS, PHASE1B_OBJECT_LAYERS,
    ObservationStatus,
    QuoteDirection,
    Release,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
    TradingCalendarEntry,
)


class GateError(Exception):
    """门禁失败。code 为稳定的机器可读标识，供测试与报告引用。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:  # pragma: no cover - 环境缺 tzdata 时触发
        raise GateError("TZ_UNKNOWN", f"无法解析时区 {name!r}") from exc


def _require_aware(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise GateError("NAIVE_DATETIME", f"{field} 必须是 datetime（收到 {type(value).__name__}）")
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise GateError("NAIVE_DATETIME", f"{field} 必须带时区")
    return value


def check_enum(value: object, enum_cls: Type, field: str):
    """枚举校验。字符串不会自动转换——非法取值直接拒绝。"""
    if isinstance(value, enum_cls):
        return value
    allowed = [member.value for member in enum_cls]
    raise GateError("ENUM_INVALID", f"{field} 非法取值 {value!r}，允许 {allowed}")


def check_amount(value: object, field: str, *, allow_none: bool = True) -> float | None:
    """金额/数值校验：必须是有限实数；bool 不算数值；零是合法值。"""
    if value is None:
        if allow_none:
            return None
        raise GateError("VALUE_MISSING", f"{field} 不得为空")
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise GateError(
            "AMOUNT_INVALID", f"{field} 必须是数值（收到 {type(value).__name__}: {value!r}）"
        )
    numeric = float(value)
    if math.isnan(numeric) or math.isinf(numeric):
        raise GateError("NOT_FINITE", f"{field} 不得为 NaN/Inf（收到 {value!r}）")
    return numeric


# --------------------------------------------------------------------------- #
# 发布与可用时点（规范 §3.1）
# --------------------------------------------------------------------------- #
def check_release(release: Release) -> Release:
    """校验发布记录，并确认 available_at 与 availability_basis 自洽。"""
    basis = check_enum(release.availability_basis, AvailabilityBasis, "availability_basis")

    if basis is AvailabilityBasis.VERIFIED_TIMESTAMP:
        if release.published_at is None:
            raise GateError("PUBLISHED_AT_MISSING", "verified_timestamp 必须有 published_at")
        published = _require_aware(release.published_at, "published_at")
        available = _require_aware(release.available_at, "available_at")
        if available != published:
            raise GateError(
                "AVAILABLE_AT_MISMATCH",
                "verified_timestamp 的 available_at 必须等于 published_at",
            )
    elif basis is AvailabilityBasis.VERIFIED_DATE_ONLY:
        if release.published_date is None:
            raise GateError("PUBLISHED_DATE_MISSING", "verified_date_only 必须有 published_date")
        available = _require_aware(release.available_at, "available_at")
        expected = datetime.combine(
            release.published_date + timedelta(days=1), time(0, 0), tzinfo=_tz(release.source_timezone)
        )
        if available != expected:
            raise GateError(
                "AVAILABLE_AT_MISMATCH",
                f"verified_date_only 的 available_at 必须为源站时区次日零点（期望 {expected.isoformat()}）",
            )
    elif basis is AvailabilityBasis.FIRST_SEEN:
        # 首次发现时间单独记录：重抓不会把历史可见时间往后推
        if release.first_seen_at is None:
            raise GateError("FIRST_SEEN_MISSING", "first_seen 必须有 first_seen_at")
        first_seen = _require_aware(release.first_seen_at, "first_seen_at")
        available = _require_aware(release.available_at, "available_at")
        if available != first_seen:
            raise GateError("AVAILABLE_AT_MISMATCH", "first_seen 的 available_at 必须等于 first_seen_at")
        fetched = _require_aware(release.fetched_at, "fetched_at")
        if fetched < first_seen:
            raise GateError("FETCH_BEFORE_FIRST_SEEN", "fetched_at 不得早于 first_seen_at")

    _tz(release.source_timezone)  # 校验 IANA 时区名可用，DST 由 ZoneInfo 处理
    if not release.raw_sha256:
        raise GateError("RAW_SHA256_MISSING", "发布记录必须带 raw_sha256")
    if not release.raw_uri:
        raise GateError("RAW_URI_MISSING", "发布记录必须带 raw_uri")
    return release


def check_as_of_order(as_of: datetime, generated_at: datetime) -> None:
    """规范 §3.3：as_of 不得晚于生成时点。"""
    if _require_aware(as_of, "as_of") > _require_aware(generated_at, "generated_at"):
        raise GateError("AS_OF_AFTER_GENERATED", "as_of 不能晚于 generated_at")


# --------------------------------------------------------------------------- #
# 基础形状
# --------------------------------------------------------------------------- #
def check_period(period_start: date, period_end: date) -> None:
    if period_start > period_end:
        raise GateError("PERIOD_INVERTED", f"{period_start} > {period_end}")


def check_status_value_consistency(status: object, value: object) -> None:
    """reported 必须有有限数值；非 reported 必须无值。状态必须是合法枚举。"""
    status = check_enum(status, ObservationStatus, "status")
    if status is ObservationStatus.REPORTED:
        check_amount(value, "value", allow_none=False)
    elif value is not None:
        raise GateError("VALUE_UNEXPECTED", f"{status.value} 记录不得携带数值")


def check_safe_double_column(
    first: object, second: object, status: object, *, labels: str
) -> None:
    """SAFE 双金额列：reported 时双侧都有有限值，否则双侧都为空。

    单边缺失（一侧有值一侧为空）不得标 reported —— 规范 §2 末段。
    """
    status = check_enum(status, ObservationStatus, f"{labels}.status")
    check_amount(first, f"{labels}.first")
    check_amount(second, f"{labels}.second")

    has_first = first is not None
    has_second = second is not None
    if status is ObservationStatus.REPORTED:
        if not (has_first and has_second):
            raise GateError(
                "INCONSISTENT_PAIR",
                f"{labels} 双侧必须同时有值才可标 reported（first={first!r}, second={second!r}）",
            )
    elif has_first or has_second:
        raise GateError(
            "INCONSISTENT_PAIR",
            f"{labels} 在 {status.value} 状态下双侧必须为空（first={first!r}, second={second!r}）",
        )


# --------------------------------------------------------------------------- #
# 日历行：日期必须落在该版本声明的覆盖窗口内
# --------------------------------------------------------------------------- #
def check_calendar_row(row: TradingCalendarEntry) -> TradingCalendarEntry:
    """交易日历行：文本口径齐全，且日历日期必须在覆盖窗口内。"""
    _require_text(row.calendar_version, "calendar_version")
    _require_text(row.series_id, "series_id")
    _require_text(row.basis, "basis")
    if not (row.coverage_start <= row.calendar_date <= row.coverage_end):
        raise GateError(
            "CALENDAR_OUT_OF_COVERAGE",
            f"{row.calendar_version}/{row.series_id}: 日期 {row.calendar_date} "
            f"不在覆盖窗口 {row.coverage_start}..{row.coverage_end} 内",
        )
    return row


# --------------------------------------------------------------------------- #
# 价格行：指数点位 vs 双边汇率（写 Parquet 前必须锁定）
# --------------------------------------------------------------------------- #
def check_fx_price_row(row: FxPriceMonthEnd) -> FxPriceMonthEnd:
    """校验 fx.price_month_end 的类型一致性。"""
    kind = check_enum(row.instrument_kind, InstrumentKind, "instrument_kind")
    status = check_enum(row.status, ObservationStatus, "status")
    check_status_value_consistency(status, row.value)
    check_amount(row.official_mom_pct, "official_mom_pct")

    # 撤回/未披露的行不得携带环比：非 reported 的任何数值都是谎报
    if status is not ObservationStatus.REPORTED and row.official_mom_pct is not None:
        raise GateError(
            "FX_MOM_UNEXPECTED", f"{status.value} 行不得携带 official_mom_pct"
        )

    if kind is InstrumentKind.INDEX_LEVEL:
        if row.quote_direction is not None:
            raise GateError(
                "FX_KIND_CONFLICT", "index_level 不得携带 quote_direction（篮子指数不是双边汇率）"
            )
        if row.time_basis is not None:
            raise GateError(
                "FX_KIND_CONFLICT", "index_level 不得携带双边收盘 time_basis"
            )
    else:
        if row.quote_direction is None:
            raise GateError("FX_KIND_CONFLICT", "bilateral_rate 必须有 quote_direction")
        check_enum(row.quote_direction, QuoteDirection, "quote_direction")
        if not row.time_basis:
            raise GateError("FX_KIND_CONFLICT", "bilateral_rate 必须有 time_basis（取价口径）")
        if row.official_mom_pct is not None:
            raise GateError(
                "FX_KIND_CONFLICT", "official_mom_pct 仅适用于 index_level 的官方公告环比"
            )
    return row


# --------------------------------------------------------------------------- #
# SAFE 行级门禁：非法 scope / 空字段必须在构造业务键之前被拦
# --------------------------------------------------------------------------- #
def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GateError("FIELD_INVALID", f"{field} 必须是非空字符串（收到 {value!r}）")
    return value


def check_safe_crossborder_row(row: SafeCrossborderMonthly) -> SafeCrossborderMonthly:
    """涉外收付款行：文本口径齐全 + 双金额列自洽。"""
    _require_text(row.item, "item")
    _require_text(row.currency, "currency")
    _require_text(row.scope, "scope")  # 代客/银行自身/全口径等口径标签
    check_safe_double_column(
        row.income_mn,
        row.expenditure_mn,
        row.status,
        labels=f"crossborder:{row.item}",
    )
    return row


def check_safe_conversion_row(row: SafeFxConversionMonthly) -> SafeFxConversionMonthly:
    """结售汇行：先校验 scope 枚举（先于 business_key），再校验双金额列。"""
    scope = check_enum(row.scope, Scope, "scope")
    _require_text(row.item, "item")
    _require_text(row.currency, "currency")
    check_safe_double_column(
        row.settlement_mn,
        row.sale_mn,
        row.status,
        labels=f"conversion:{row.item}:{scope.value}",
    )
    return row


def check_macro_observation_row(row: MacroObservation) -> MacroObservation:
    """宏观观测行：统计区间有序 + 状态与数值一致。"""
    check_period(row.period_start, row.period_end)
    check_status_value_consistency(row.status, row.value)
    if row.observation_date is not None:
        if not (row.period_start <= row.observation_date <= row.period_end):
            raise GateError(
                "OBSERVATION_DATE_OUT_OF_PERIOD",
                f"observation_date={row.observation_date} 不在 {row.period_start}~{row.period_end} 内",
            )
    return row


# --------------------------------------------------------------------------- #
# 业务键与引用
# --------------------------------------------------------------------------- #
def check_business_key_unique(objects: Iterable[object]) -> None:
    """同一业务键不得重复。release 主键重复同样视为冲突。"""
    seen: set[tuple] = set()
    for obj in objects:
        key_fn = getattr(obj, "business_key", None)
        if key_fn is None:
            raise GateError("NOT_A_CONTRACT_OBJECT", f"{type(obj).__name__} 无 business_key()")
        name = getattr(obj, "object_name", type(obj).__name__)
        key = (name, key_fn())
        if key in seen:
            raise GateError("DUPLICATE_BUSINESS_KEY", f"{name} 业务键重复: {key_fn()}")
        seen.add(key)


def check_references(
    objects: Iterable[object],
    *,
    release_ids: Iterable[str],
    series_ids: Iterable[str] | None = None,
) -> None:
    """事实表引用的 release / series 必须已登记。

    - release_ids 必须提供；空表示没有任何已登记发布 → 任何引用都失败
    - series_ids=None 表示显式跳过序列登记检查（调用方明确声明不检查）
    - series_ids=[] 表示“已登记集合为空” → 任何 series 引用都失败
    """
    releases = set(release_ids)
    require_series = series_ids is not None
    series = set(series_ids) if series_ids is not None else set()

    for obj in objects:
        name = getattr(obj, "object_name", type(obj).__name__)
        rid = getattr(obj, "release_id", None)
        if rid is not None and rid not in releases:
            raise GateError("REFERENCE_INVALID", f"{name} 引用未登记的 release_id={rid}")
        sid = getattr(obj, "series_id", None)
        if require_series and sid is not None and sid not in series:
            raise GateError("REFERENCE_INVALID", f"{name} 引用未登记的 series_id={sid}")


def check_object_layer(obj: object, expected: Layer) -> None:
    """确认对象落在预期层：Canonical 事实表与报告层不得混发布。"""
    name = getattr(obj, "object_name", None)
    layer = OBJECT_LAYERS.get(name) or PHASE1B_OBJECT_LAYERS.get(name)
    if layer is None:
        raise GateError("NOT_A_CONTRACT_OBJECT", f"未登记对象 {name!r}")
    actual = layer
    if actual is not expected:
        raise GateError(
            "LAYER_MISMATCH", f"{name} 属 {actual.value} 层，不应出现在 {expected.value} 层"
        )


def check_macro_series_row(row: MacroSeries) -> MacroSeries:
    """macro.series 元数据行：必填文本非空 + 四个枚举合法；可选文本不得为空串。"""
    for field in ("series_id", "label_zh", "economy", "theme", "provider", "definition"):
        _require_text(getattr(row, field), field)
    check_enum(row.frequency, Frequency, "frequency")
    check_enum(row.measure, Measure, "measure")
    check_enum(row.unit, Unit, "unit")
    check_enum(row.seasonal_adjustment, SeasonalAdjustment, "seasonal_adjustment")
    for field in ("tenor", "source_series_code"):
        value = getattr(row, field)
        if value is not None:
            _require_text(value, field)
    return row


def check_fx_intraday_row(row: FxPriceIntraday) -> FxPriceIntraday:
    """fx.price_intraday 行：UTC 瞬时、IANA 时区偏移一致、方向与状态-正值校验。"""
    for field in ("series_id", "release_id", "source_locator", "quote_timezone"):
        _require_text(getattr(row, field), field)
    if row.venue is not None:
        _require_text(row.venue, "venue")
    tz = _tz(row.quote_timezone)
    sampled = _require_aware(row.sampled_at_utc, "sampled_at_utc")
    if sampled.utcoffset() != timedelta(0):
        raise GateError("FIELD_INVALID", f"sampled_at_utc 必须为 UTC 瞬时: {row.sampled_at_utc!r}")
    quote_ts = _require_aware(row.quote_timestamp, "quote_timestamp")
    if quote_ts != sampled:
        raise GateError(
            "FIELD_INVALID",
            f"quote_timestamp={quote_ts.isoformat()} 与 sampled_at_utc={sampled.isoformat()} 不同瞬时",
        )
    if quote_ts.utcoffset() != quote_ts.astimezone(tz).utcoffset():
        raise GateError(
            "FIELD_INVALID",
            f"quote_timestamp 偏移与 quote_timezone={row.quote_timezone!r} 不一致",
        )
    check_enum(row.quote_direction, QuoteDirection, "quote_direction")
    status = check_enum(row.status, ObservationStatus, "status")
    check_status_value_consistency(status, row.value)
    if status is ObservationStatus.REPORTED and float(row.value) <= 0.0:
        raise GateError("AMOUNT_INVALID", "双边汇率报价必须为正数")
    return row


__all__ = [
    "GateError",
    "check_enum",
    "check_amount",
    "check_release",
    "check_as_of_order",
    "check_period",
    "check_status_value_consistency",
    "check_safe_double_column",
    "check_safe_crossborder_row",
    "check_safe_conversion_row",
    "check_calendar_row",
    "check_fx_price_row",
    "check_fx_intraday_row",
    "check_macro_observation_row",
    "check_macro_series_row",
    "check_business_key_unique",
    "check_references",
    "check_object_layer",
]
