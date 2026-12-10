"""rmb_fx domain: Canonical 字段契约、门禁与（纯内存）共享选版内核。

本批（Phase 1a batch 1 修订）：
- contracts.py   八个逻辑对象的字段契约、枚举、逻辑键与内容签名
- gates.py       枚举/数值/引用登记/状态-数值/SAFE 双金额列/时点门禁
- versioning.py  FX、SAFE、宏观共用的 as_of 选版内核（不做任何持久化读写）

明确不含：Parquet 发布、批次清单、文件读写、DuckDB、抓取与调度。
"""

from src.domains.rmb_fx.contracts import (  # noqa: F401
    CANONICAL_OBJECTS,
    OBJECT_LAYERS,
    REPORT_OBJECTS,
    AvailabilityBasis,
    Frequency,
    InstrumentKind,
    Layer,
    MacroObservation,
    MacroSeries,
    Measure,
    ObservationStatus,
    QuoteDirection,
    Release,
    ReportSnapshot,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
    SeasonalAdjustment,
    TradingCalendarEntry,
    FxPriceMonthEnd,
    Unit,
)
from src.domains.rmb_fx.gates import (  # noqa: F401
    GateError,
    check_amount,
    check_as_of_order,
    check_business_key_unique,
    check_enum,
    check_fx_price_row,
    check_object_layer,
    check_period,
    check_references,
    check_release,
    check_safe_conversion_row,
    check_safe_crossborder_row,
    check_safe_double_column,
    check_status_value_consistency,
)
from src.domains.rmb_fx.versioning import (  # noqa: F401
    Selection,
    SelectionError,
    VersionOrderUnverified,
    select_as_of,
    select_one,
)

__all__ = [
    "CANONICAL_OBJECTS",
    "REPORT_OBJECTS",
    "OBJECT_LAYERS",
    "AvailabilityBasis",
    "Frequency",
    "InstrumentKind",
    "Layer",
    "Measure",
    "ObservationStatus",
    "QuoteDirection",
    "Scope",
    "SeasonalAdjustment",
    "Unit",
    "Release",
    "TradingCalendarEntry",
    "FxPriceMonthEnd",
    "SafeCrossborderMonthly",
    "SafeFxConversionMonthly",
    "MacroSeries",
    "MacroObservation",
    "ReportSnapshot",
    "GateError",
    "check_amount",
    "check_as_of_order",
    "check_business_key_unique",
    "check_enum",
    "check_fx_price_row",
    "check_object_layer",
    "check_period",
    "check_references",
    "check_release",
    "check_safe_double_column",
    "check_safe_crossborder_row",
    "check_safe_conversion_row",
    "check_status_value_consistency",
    "Selection",
    "SelectionError",
    "VersionOrderUnverified",
    "select_as_of",
    "select_one",
]
