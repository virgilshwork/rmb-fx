"""八个逻辑对象的字段契约与枚举（统一实施规范 §2）。

分层约定：
- 七个 Canonical 事实对象：core.release / ref.trading_calendar /
  fx.price_month_end / safe.crossborder_monthly / safe.fx_conversion_monthly /
  macro.series / macro.observation
- 一个报告层对象：report.snapshot —— 属报告层，不与 Canonical 事实表一起发布

每个对象提供三种键：
- business_key()       存储主键（含 release_id，唯一标识一行）
- logical_key()        选版键（同一业务事实的各版本共享它）
- content_signature()  内容签名（只含影响取值/解释的字段，纯溯源字段不参与）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any


class Layer(str, Enum):
    """对象所属发布层。"""

    CANONICAL = "canonical"
    REPORT = "report"


class AvailabilityBasis(str, Enum):
    """可用时点的证据强度（规范 §3.1）。"""

    VERIFIED_TIMESTAMP = "verified_timestamp"
    VERIFIED_DATE_ONLY = "verified_date_only"
    FIRST_SEEN = "first_seen"


class ObservationStatus(str, Enum):
    REPORTED = "reported"
    SUPPRESSED = "suppressed"
    WITHDRAWN = "withdrawn"


class Frequency(str, Enum):
    """D=日，M=月，Q=季，E=生效日阶梯（政策利率等）。"""

    D = "D"
    M = "M"
    Q = "Q"
    E = "E"


class Measure(str, Enum):
    """计量方式。官方同比与自算同比必须使用不同 series。"""

    LEVEL = "level"
    YOY_PCT = "yoy_pct"
    YTD_YOY_PCT = "ytd_yoy_pct"
    MOM_PCT = "mom_pct"
    YIELD_PCT = "yield_pct"
    BALANCE = "balance"


class Unit(str, Enum):
    """入库单位白名单。金额一律百万，bp 仅用于利差派生值。"""

    PCT = "pct"
    INDEX_PT = "index_pt"
    USD_MN = "usd_mn"
    CNY_MN = "cny_mn"
    BP = "bp"


class SeasonalAdjustment(str, Enum):
    SA = "SA"
    NSA = "NSA"
    NA = "NA"
    UNKNOWN = "UNKNOWN"


class Scope(str, Enum):
    """结售汇统计范围。代客、银行自身、全口径必须显式区分。"""

    CUSTOMER = "customer"
    BANK_SELF = "bank_self"
    ALL = "all"


class QuoteDirection(str, Enum):
    """报价方向。原始报价方向不得改写。"""

    USD_PER_CNY = "usd_per_cny"
    CNY_PER_USD = "cny_per_usd"


class InstrumentKind(str, Enum):
    """价格序列的类型。篮子指数点位不是双边汇率，两者不可混用。"""

    BILATERAL_RATE = "bilateral_rate"
    INDEX_LEVEL = "index_level"


def _scope_text(scope: object) -> str:
    """取 scope 的文本值。非法类型抛 ValueError（不是 AttributeError），便于门禁先行拦截。"""
    if isinstance(scope, Scope):
        return scope.value
    raise ValueError(f"scope 非法（需要 Scope 枚举）: {scope!r}")


@dataclass(frozen=True)
class Release:
    """core.release —— 可辨认的发布版本。"""

    release_id: str
    source_url: str
    source_vintage: str
    source_timezone: str
    availability_basis: AvailabilityBasis
    available_at: datetime
    fetched_at: datetime
    raw_uri: str
    raw_sha256: str
    published_date: date | None = None
    published_at: datetime | None = None
    # 首次发现时间与抓取时间分离：重抓不得把历史可见时间往后推。
    first_seen_at: datetime | None = None

    layer = Layer.CANONICAL
    object_name = "core.release"

    def business_key(self) -> tuple[str]:
        return (self.release_id,)

    def logical_key(self) -> tuple[str]:
        return (self.release_id,)

    def content_signature(self) -> tuple:
        return (
            self.release_id,
            self.source_vintage,
            self.availability_basis.value if self.availability_basis else None,
            self.available_at,
            self.published_at,
        )


@dataclass(frozen=True)
class TradingCalendarEntry:
    """ref.trading_calendar —— 日历版本 × 序列 × 日期。"""

    calendar_version: str
    series_id: str
    calendar_date: date
    expected_value: bool
    basis: str
    coverage_start: date
    coverage_end: date

    layer = Layer.CANONICAL
    object_name = "ref.trading_calendar"

    def business_key(self) -> tuple[str, str, date]:
        return (self.calendar_version, self.series_id, self.calendar_date)

    def logical_key(self) -> tuple[str, str, date]:
        return self.business_key()

    def content_signature(self) -> tuple:
        return (self.expected_value, self.basis, self.coverage_start, self.coverage_end)


@dataclass(frozen=True)
class FxPriceMonthEnd:
    """fx.price_month_end —— 序列 × 所属月 × 发布版本。

    instrument_kind 区分两类价格：
    - BILATERAL_RATE：双边汇率，必须有 quote_direction 与 time_basis
    - INDEX_LEVEL：篮子指数点位（如 CFETS），不得带 quote_direction；
      官方环比存 official_mom_pct，自算环比仍是派生值
    """

    series_id: str
    report_month: date
    release_id: str
    instrument_kind: InstrumentKind
    observed_date: date
    value: float | None
    status: ObservationStatus
    source_locator: str
    quote_direction: QuoteDirection | None = None
    time_basis: str | None = None
    official_mom_pct: float | None = None

    layer = Layer.CANONICAL
    object_name = "fx.price_month_end"

    def business_key(self) -> tuple[str, date, str]:
        return (self.series_id, self.report_month, self.release_id)

    def logical_key(self) -> tuple[str, date]:
        return (self.series_id, self.report_month)

    def content_signature(self) -> tuple:
        return (
            self.value,
            self.status.value if self.status else None,
            self.observed_date,
            self.instrument_kind.value if self.instrument_kind else None,
            self.quote_direction.value if self.quote_direction else None,
            self.time_basis,
            self.official_mom_pct,
        )


@dataclass(frozen=True)
class SafeCrossborderMonthly:
    """safe.crossborder_monthly —— 月份 × 项目 × 币种及口径 × 发布版本。"""

    period_month: date
    item: str
    currency: str
    scope: str
    release_id: str
    income_mn: float | None
    expenditure_mn: float | None
    status: ObservationStatus
    source_locator: str
    original_unit: str | None = None
    conversion_basis: str | None = None

    layer = Layer.CANONICAL
    object_name = "safe.crossborder_monthly"

    def business_key(self) -> tuple[date, str, str, str, str]:
        return (self.period_month, self.item, self.currency, self.scope, self.release_id)

    def logical_key(self) -> tuple[date, str, str, str]:
        return (self.period_month, self.item, self.currency, self.scope)

    def content_signature(self) -> tuple:
        return (
            self.income_mn,
            self.expenditure_mn,
            self.status.value if self.status else None,
            self.scope,
            self.currency,
        )

    def net_mn(self) -> float | None:
        """净收款 = 收入 − 支出。任一侧缺失则返回 None，绝不按 0 补齐。"""
        if self.income_mn is None or self.expenditure_mn is None:
            return None
        return self.income_mn - self.expenditure_mn


@dataclass(frozen=True)
class SafeFxConversionMonthly:
    """safe.fx_conversion_monthly —— 月份 × 项目 × 统计范围 × 币种 × 发布版本。"""

    period_month: date
    item: str
    scope: Scope
    currency: str
    release_id: str
    settlement_mn: float | None
    sale_mn: float | None
    status: ObservationStatus
    source_locator: str
    original_unit: str | None = None
    conversion_basis: str | None = None

    layer = Layer.CANONICAL
    object_name = "safe.fx_conversion_monthly"

    def business_key(self) -> tuple[date, str, str, str, str]:
        return (self.period_month, self.item, _scope_text(self.scope), self.currency, self.release_id)

    def logical_key(self) -> tuple[date, str, str, str]:
        return (self.period_month, self.item, _scope_text(self.scope), self.currency)

    def content_signature(self) -> tuple:
        return (
            self.settlement_mn,
            self.sale_mn,
            self.status.value if self.status else None,
            _scope_text(self.scope),
        )

    def net_mn(self) -> float | None:
        """净结汇 = 结汇 − 售汇。任一侧缺失则返回 None。"""
        if self.settlement_mn is None or self.sale_mn is None:
            return None
        return self.settlement_mn - self.sale_mn


@dataclass(frozen=True)
class MacroSeries:
    """macro.series —— 一个 series_id 对应固定口径；口径实质变化时另建序列。"""

    series_id: str
    label_zh: str
    economy: str
    theme: str
    frequency: Frequency
    measure: Measure
    unit: Unit
    seasonal_adjustment: SeasonalAdjustment
    provider: str
    definition: str
    tenor: str | None = None
    source_series_code: str | None = None

    layer = Layer.CANONICAL
    object_name = "macro.series"

    def business_key(self) -> tuple[str]:
        return (self.series_id,)

    def logical_key(self) -> tuple[str]:
        return (self.series_id,)

    def content_signature(self) -> tuple:
        return (
            self.label_zh,
            self.frequency.value,
            self.measure.value,
            self.unit.value,
            self.seasonal_adjustment.value,
            self.tenor,
            self.definition,
        )


@dataclass(frozen=True)
class MacroObservation:
    """macro.observation —— series × 统计区间 × 发布版本。"""

    series_id: str
    period_start: date
    period_end: date
    release_id: str
    status: ObservationStatus
    source_locator: str
    value: float | None = None
    observation_date: date | None = None

    layer = Layer.CANONICAL
    object_name = "macro.observation"

    def business_key(self) -> tuple[str, date, date, str]:
        return (self.series_id, self.period_start, self.period_end, self.release_id)

    def logical_key(self) -> tuple[str, date, date]:
        return (self.series_id, self.period_start, self.period_end)

    def content_signature(self) -> tuple:
        # 观测日会影响取点与解释，必须参与签名；source_locator 等纯溯源字段不参与。
        return (
            self.value,
            self.status.value if self.status else None,
            self.observation_date,
        )


@dataclass(frozen=True)
class ReportSnapshot:
    """report.snapshot —— 报告层冻结清单指针，不与 Canonical 事实表一起发布。"""

    report_month: date
    report_kind: str
    report_version: int
    as_of: datetime
    generated_at: datetime
    rules_version: str
    manifest_uri: str
    manifest_sha256: str
    inputs: tuple[str, ...] = field(default_factory=tuple)

    layer = Layer.REPORT
    object_name = "report.snapshot"

    def business_key(self) -> tuple[date, str, int]:
        return (self.report_month, self.report_kind, self.report_version)

    def logical_key(self) -> tuple[date, str, int]:
        return self.business_key()

    def content_signature(self) -> tuple:
        return (self.as_of, self.manifest_sha256, self.rules_version)


# 规范更正项：八个逻辑对象，其中报告层对象单列。
OBJECT_LAYERS: dict[str, Layer] = {
    "core.release": Layer.CANONICAL,
    "ref.trading_calendar": Layer.CANONICAL,
    "fx.price_month_end": Layer.CANONICAL,
    "safe.crossborder_monthly": Layer.CANONICAL,
    "safe.fx_conversion_monthly": Layer.CANONICAL,
    "macro.series": Layer.CANONICAL,
    "macro.observation": Layer.CANONICAL,
    "report.snapshot": Layer.REPORT,
}

CANONICAL_OBJECTS: tuple[str, ...] = tuple(
    name for name, layer in OBJECT_LAYERS.items() if layer is Layer.CANONICAL
)
REPORT_OBJECTS: tuple[str, ...] = tuple(
    name for name, layer in OBJECT_LAYERS.items() if layer is Layer.REPORT
)


PHASE1B_OBJECT_LAYERS: dict[str, Layer] = {
    "fx.price_intraday": Layer.CANONICAL,
}


@dataclass(frozen=True)
class FxPriceIntraday:
    """fx.price_intraday —— 同刻在岸/离岸双边汇率单侧原始报价（不含派生价差）。"""

    series_id: str
    sampled_at_utc: datetime
    release_id: str
    quote_timestamp: datetime
    quote_timezone: str
    quote_direction: QuoteDirection
    value: float | None
    status: ObservationStatus
    source_locator: str
    venue: str | None = None

    layer = Layer.CANONICAL
    object_name = "fx.price_intraday"

    def business_key(self) -> tuple[str, datetime, str]:
        return (self.series_id, self.sampled_at_utc, self.release_id)

    def logical_key(self) -> tuple[str, datetime]:
        return (self.series_id, self.sampled_at_utc)

    def content_signature(self) -> tuple:
        return (
            self.value,
            self.status.value if self.status else None,
            self.quote_direction.value if self.quote_direction else None,
            self.quote_timezone,
            self.venue,
        )


def object_layer(obj: Any) -> Layer:
    """按实例反查所属层；不在契约内的类型直接拒绝。"""
    name = getattr(obj, "object_name", None)
    layer = OBJECT_LAYERS.get(name) or PHASE1B_OBJECT_LAYERS.get(name)
    if layer is None:
        raise ValueError(f"未登记的逻辑对象: {name!r}")
    return layer
