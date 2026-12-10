"""门禁：业务键、引用、枚举、状态-数值、SAFE 双金额列、可用时点与 as_of 顺序。

首批范围只覆盖规范 §6 Phase 1a 的机制验证项：
业务键与引用、SAFE 双金额列、发布时点边界（由 available_at 规则体现）。

不含（后续批次）：交易日历缺报价（CALENDAR_UNCOVERED / OBSERVATION_MISSING）、
9 月基期缺失（BASELINE_MISSING）、Flash 正式门禁。这些在首批不实现、不计通过。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    Layer,
    OBJECT_LAYERS,
    ObservationStatus,
    QuoteDirection,
    Release,
    Scope,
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
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise GateError("NAIVE_DATETIME", f"{field} 必须带时区")
    return value


# --------------------------------------------------------------------------- #
# 发布与可用时点（规范 §3.1）
# --------------------------------------------------------------------------- #
def check_release(release: Release) -> Release:
    """校验发布记录，并确认 available_at 与 availability_basis 自洽。"""
    basis = release.availability_basis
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
        fetched = _require_aware(release.fetched_at, "fetched_at")
        available = _require_aware(release.available_at, "available_at")
        if available != fetched:
            raise GateError("AVAILABLE_AT_MISMATCH", "first_seen 的 available_at 必须等于 fetched_at")
    else:  # pragma: no cover - Enum 已封闭
        raise GateError("BASIS_UNKNOWN", f"未知 availability_basis: {basis!r}")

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


def check_status_value_consistency(status: ObservationStatus, value: float | None) -> None:
    """reported 必须有值；非 reported 必须无值。"""
    if status is ObservationStatus.REPORTED:
        if value is None:
            raise GateError("VALUE_MISSING", "reported 记录必须有数值")
    elif value is not None:
        raise GateError("VALUE_UNEXPECTED", f"{status.value} 记录不得携带数值")


def check_safe_double_column(
    first: float | None, second: float | None, status: ObservationStatus, *, labels: str
) -> None:
    """SAFE 双金额列：同为 reported 且都有值，或同为空且非 reported。

    单边缺失（一侧有值一侧为空）不得标 reported —— 规范 §2 末段。
    """
    has_first = first is not None
    has_second = second is not None
    if status is ObservationStatus.REPORTED:
        if not (has_first and has_second):
            raise GateError(
                "INCONSISTENT_PAIR",
                f"{labels} 双侧必须同时有值才可标 reported（first={first!r}, second={second!r}）",
            )
    else:
        if has_first or has_second:
            raise GateError(
                "INCONSISTENT_PAIR",
                f"{labels} 在 {status.value} 状态下双侧必须为空（first={first!r}, second={second!r}）",
            )


# --------------------------------------------------------------------------- #
# 业务键与引用
# --------------------------------------------------------------------------- #
def check_business_key_unique(objects: Iterable[object]) -> None:
    """同一业务键不得重复。release 主键重复同样视为冲突。"""
    seen: dict[tuple, str] = {}
    for obj in objects:
        key_fn = getattr(obj, "business_key", None)
        if key_fn is None:
            raise GateError("NOT_A_CONTRACT_OBJECT", f"{type(obj).__name__} 无 business_key()")
        name = getattr(obj, "object_name", type(obj).__name__)
        key = (name, key_fn())
        if key in seen:
            raise GateError(
                "DUPLICATE_BUSINESS_KEY", f"{name} 业务键重复: {key_fn()}"
            )
        seen[key] = name


def check_references(
    objects: Iterable[object],
    *,
    release_ids: Iterable[str],
    series_ids: Iterable[str] = (),
) -> None:
    """事实表引用的 release / series 必须存在。"""
    releases = set(release_ids)
    series = set(series_ids)
    for obj in objects:
        rid = getattr(obj, "release_id", None)
        if rid is not None and rid not in releases:
            raise GateError(
                "REFERENCE_INVALID", f"{obj.object_name} 引用不存在的 release_id={rid}"
            )
        sid = getattr(obj, "series_id", None)
        if sid is not None and series and sid not in series:
            raise GateError(
                "REFERENCE_INVALID", f"{obj.object_name} 引用不存在的 series_id={sid}"
            )


def check_object_layer(obj: object, expected: Layer) -> None:
    """确认对象落在预期层：Canonical 事实表与报告层不得混发布。"""
    name = getattr(obj, "object_name", None)
    if name not in OBJECT_LAYERS:
        raise GateError("NOT_A_CONTRACT_OBJECT", f"未登记对象 {name!r}")
    actual = OBJECT_LAYERS[name]
    if actual is not expected:
        raise GateError(
            "LAYER_MISMATCH", f"{name} 属 {actual.value} 层，不应出现在 {expected.value} 层"
        )


__all__ = [
    "GateError",
    "check_release",
    "check_as_of_order",
    "check_period",
    "check_status_value_consistency",
    "check_safe_double_column",
    "check_business_key_unique",
    "check_references",
    "check_object_layer",
]
