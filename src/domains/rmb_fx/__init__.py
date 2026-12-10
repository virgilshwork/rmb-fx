"""rmb_fx domain: Canonical 字段契约、门禁与（纯内存）选版。

首批范围（Phase 1a batch 1）：
- contracts.py   八个逻辑对象的字段契约与枚举
- gates.py       业务键/引用/枚举/状态-数值/SAFE 双金额列/时点门禁
- versioning.py  as_of 选版的纯内存实现（不做任何持久化读写）

明确不含：Parquet 发布、批次清单、文件读写、DuckDB、抓取与调度。
"""

from src.domains.rmb_fx.contracts import (  # noqa: F401
    CANONICAL_OBJECTS,
    REPORT_OBJECTS,
    OBJECT_LAYERS,
    AvailabilityBasis,
    Frequency,
    Layer,
    Measure,
    MacroObservation,
    MacroSeries,
    ObservationStatus,
    Release,
    ReportSnapshot,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    SeasonalAdjustment,
    TradingCalendarEntry,
    FxPriceMonthEnd,
    Unit,
)
from src.domains.rmb_fx.gates import (  # noqa: F401
    GateError,
    check_as_of_order,
    check_business_key_unique,
    check_period,
    check_references,
    check_release,
    check_safe_double_column,
    check_status_value_consistency,
)
from src.domains.rmb_fx.versioning import (  # noqa: F401
    Selection,
    VersionOrderUnverified,
    select_as_of,
)

__all__ = [
    "CANONICAL_OBJECTS",
    "REPORT_OBJECTS",
    "OBJECT_LAYERS",
    "AvailabilityBasis",
    "Frequency",
    "Layer",
    "Measure",
    "ObservationStatus",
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
    "check_as_of_order",
    "check_business_key_unique",
    "check_period",
    "check_references",
    "check_release",
    "check_safe_double_column",
    "check_status_value_consistency",
    "Selection",
    "VersionOrderUnverified",
    "select_as_of",
]
