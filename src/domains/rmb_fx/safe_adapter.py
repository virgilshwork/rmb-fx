"""SAFE 涉外收付款 / 银行结售汇 纯离线归档解析适配器（Task D6b）。

严格离线：只解析 ``RawArtifact`` 内的本地归档字节，不联网、不改写口径。
提供：
- 受控单位换算 ``SAFE_UNIT_FACTORS`` + ``safe_amount_to_mn``（统一百万单位并留痕）；
- 双表离线解析 ``parse_safe_crossborder_archive`` / ``parse_safe_conversion_archive``；
- 分项总分硬勾稽 ``check_safe_subitem_reconciliation`` 与三口径加总硬勾稽
  ``check_safe_scope_reconciliation``；
- 标准 Parquet 批次发布封装 ``publish_safe_archive_batches``。
Canonical 仅落原始双金额列（``income``/``expenditure`` 或 ``settlement``/``sale``），
绝不落盘净额。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from src.domains.rmb_fx.adapter_base import (
    CODE_ADAPTER_BASIS_MISMATCH,
    CODE_ADAPTER_DATE_OUT_OF_MONTH,
    CODE_ADAPTER_DUPLICATE_RECORD,
    CODE_ADAPTER_FORMAT_UNSUPPORTED,
    CODE_ADAPTER_PARSE_FAILED,
    CODE_ADAPTER_RECONCILIATION_MISMATCH,
    CODE_ADAPTER_RELEASE_INVALID,
    CODE_ADAPTER_VALUE_INVALID,
    AdapterError,
    RawArtifact,
)
from src.domains.rmb_fx.contracts import (
    ObservationStatus,
    Release,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.gates import (
    GateError,
    check_safe_conversion_row,
    check_safe_crossborder_row,
)
from src.domains.rmb_fx.parquet_batch import ParquetManifest, publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec

# --------------------------------------------------------------------------- #
# 受控常量
# --------------------------------------------------------------------------- #
SAFE_UNIT_FACTORS: Mapping[str, tuple[str, float, str]] = MappingProxyType({
    "亿元": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "人民币亿元": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "yi_cny": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "100_mn_cny": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "亿美元": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "yi_usd": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "100_mn_usd": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "百万元": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "人民币百万元": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "cny_mn": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "million cny": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "百万美元": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
    "usd_mn": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
    "million usd": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
})

ALLOWED_CROSSBORDER_SCOPES: frozenset[str] = frozenset(member.value for member in Scope)

_STATUS_VALUES = frozenset({"reported", "suppressed", "withdrawn"})
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_CSV_MEDIA = {"text/csv", "application/csv"}
_JSON_MEDIA = {"application/json", "text/json"}
_BATCH_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SPACES_RE = re.compile(r"\s+")


# --------------------------------------------------------------------------- #
# 单位换算
# --------------------------------------------------------------------------- #
def _normalize_unit_key(raw: str) -> str:
    return _SPACES_RE.sub(" ", raw.strip()).lower()


def _lookup_unit(original_unit: object) -> tuple[str, float, str, str]:
    """返回 (expected_currency, factor, conversion_basis, original_unit_clean)。"""
    if not isinstance(original_unit, str) or not original_unit.strip():
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "original_unit 必须为非空字符串")
    key = _normalize_unit_key(original_unit)
    if key not in SAFE_UNIT_FACTORS:
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"未登记的 SAFE 原始单位: {original_unit!r}")
    expected_currency, factor, basis = SAFE_UNIT_FACTORS[key]
    return expected_currency, factor, basis, original_unit.strip()


def _normalize_currency(currency: object) -> str:
    if not isinstance(currency, str) or not currency.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "currency 必须为非空字符串")
    return currency.strip().upper()


def safe_amount_to_mn(
    amount: object,
    *,
    original_unit: str,
    currency: str,
) -> tuple[float, str, str]:
    """将 SAFE 原始单位金额换算为百万单位，返回 (amount_mn, original_unit_clean, conversion_basis)。"""
    expected_currency, factor, basis, unit_clean = _lookup_unit(original_unit)
    ccy = _normalize_currency(currency)
    if ccy != expected_currency:
        raise AdapterError(
            CODE_ADAPTER_BASIS_MISMATCH,
            f"原始单位 {original_unit!r} 要求币种 {expected_currency}，行内 currency={currency!r}",
        )
    if isinstance(amount, bool) or amount is None:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额非法: {amount!r}")
    if isinstance(amount, str):
        stripped = amount.strip()
        if not stripped:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "SAFE 金额为空字符串")
        try:
            number = float(stripped)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额不是数值: {amount!r}") from exc
    elif isinstance(amount, (int, float)):
        try:
            number = float(amount)
        except OverflowError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额超出浮点范围: {amount!r}") from exc
    else:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额类型非法: {type(amount).__name__}")
    if not math.isfinite(number) or number < 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额必须为非负有限数: {amount!r}")
    converted = number * factor
    if not math.isfinite(converted) or converted < 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额换算溢出: {amount!r} * {factor}")
    if converted == 0.0:
        converted = 0.0
    return converted, unit_clean, basis


# --------------------------------------------------------------------------- #
# 公共解析基元
# --------------------------------------------------------------------------- #
def _require_artifact(artifact: object) -> RawArtifact:
    if not isinstance(artifact, RawArtifact):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "artifact 必须为 RawArtifact")
    return artifact


def _require_release_id(release_id: object) -> str:
    if not isinstance(release_id, str) or not release_id.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "release_id 必须为非空字符串")
    return release_id


def _check_default_unit(default_original_unit: object) -> None:
    if default_original_unit is not None:
        if not isinstance(default_original_unit, str) or not default_original_unit.strip():
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "default_original_unit 必须为非空字符串")


def _parse_period_month(raw: object) -> date:
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "period_month 必须为非空字符串")
    text = raw.strip()
    match = _MONTH_RE.match(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), 1)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"period_month 非法: {raw!r}") from exc
    match = _DAY_RE.match(text)
    if match:
        try:
            parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"period_month 非法日历日: {raw!r}") from exc
        if parsed.day != 1:
            raise AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, f"period_month 必须为当月月初: {raw!r}")
        return parsed
    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"period_month 格式非法: {raw!r}")


def _json_loads_strict(text: str) -> Any:
    def _reject_constant(token: str) -> Any:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"JSON 含非法数值常量: {token}")

    try:
        return json.loads(text, parse_constant=_reject_constant)
    except AdapterError:
        raise
    except json.JSONDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"JSON 解析失败: {exc}") from exc


def _decode_utf8(artifact: RawArtifact, encoding: str = "utf-8") -> str:
    try:
        return artifact.content_bytes.decode(encoding)
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"文本解码失败: {exc}") from exc


def _read_safe_tabular(artifact: RawArtifact) -> list[tuple[str, dict[str, Any]]]:
    """返回 [(source_locator, record_dict), ...]（CSV 物理行号 / JSON 记录下标）。"""
    media = str(artifact.media_type).split(";", 1)[0].strip().lower()
    if media in _CSV_MEDIA:
        reader = csv.DictReader(io.StringIO(_decode_utf8(artifact, "utf-8-sig")))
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
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "SAFE 归档无数据行")
        return rows
    if media in _JSON_MEDIA:
        payload = _json_loads_strict(_decode_utf8(artifact))
        if isinstance(payload, list):
            items = list(enumerate(payload))
        elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
            items = list(enumerate(payload["records"]))
        elif isinstance(payload, dict):
            items = [(0, payload)]
        else:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 顶层必须是对象、记录数组或 {records:[...]}")
        if not items:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "SAFE 归档无数据行")
        out: list[tuple[str, dict[str, Any]]] = []
        for idx, item in items:
            if not isinstance(item, dict):
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 记录必须为对象")
            out.append((f"json:records[{idx}]", item))
        return out
    raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"SAFE 归档 media_type 不支持: {artifact.media_type!r}")


def _require_keys(records: Sequence[tuple[str, dict[str, Any]]], keys: Sequence[str]) -> None:
    for locator, item in records:
        for key in keys:
            if key not in item:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"{locator} 缺少必填键: {key}")


def _is_empty_cell(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _parse_status(raw: object) -> ObservationStatus:
    if _is_empty_cell(raw):
        return ObservationStatus.REPORTED
    if not isinstance(raw, str) or raw.strip() not in _STATUS_VALUES:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 status: {raw!r}")
    return ObservationStatus(raw.strip())


def _require_item(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "item 必须为非空字符串")
    return raw.strip()


def _row_unit(original: object, default_original_unit: str | None) -> str:
    if _is_empty_cell(original):
        if default_original_unit is None:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "缺少 original_unit 且未提供 default_original_unit")
        return default_original_unit
    if not isinstance(original, str):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "original_unit 必须为字符串")
    return original


def _safe_amount_cell(value: object, *, original_unit: str, currency: str) -> float:
    if _is_empty_cell(value):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 行金额列不得为空")
    converted, _unit, _basis = safe_amount_to_mn(value, original_unit=original_unit, currency=currency)
    return converted


def _unit_traces(original_unit: object, currency_raw: object) -> tuple[str, str, str]:
    """校验单位+币种并返回 (currency_norm, unit_clean, conversion_basis)；不触碰金额。"""
    expected_currency, _factor, basis, unit_clean = _lookup_unit(original_unit)
    ccy = _normalize_currency(currency_raw)
    if ccy != expected_currency:
        raise AdapterError(
            CODE_ADAPTER_BASIS_MISMATCH,
            f"原始单位 {original_unit!r} 要求币种 {expected_currency}，行内 currency={currency_raw!r}",
        )
    return ccy, unit_clean, basis


# --------------------------------------------------------------------------- #
# 涉外收付款解析
# --------------------------------------------------------------------------- #
_CROSSBORDER_KEYS = ("period_month", "item", "currency", "scope", "income", "expenditure")


def parse_safe_crossborder_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeCrossborderMonthly, ...]:
    """解析 SAFE 涉外收付款离线归档（CSV/JSON），返回按 business_key 排序的行。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    _check_default_unit(default_original_unit)
    records = _read_safe_tabular(artifact)
    _require_keys(records, _CROSSBORDER_KEYS)

    rows: list[SafeCrossborderMonthly] = []
    seen: set[tuple[date, str, str, str]] = set()
    for locator, item in records:
        period_month = _parse_period_month(item.get("period_month"))
        item_name = _require_item(item.get("item"))
        scope_raw = item.get("scope")
        if not isinstance(scope_raw, str) or not scope_raw.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "scope 必须为非空字符串")
        scope_norm = scope_raw.strip().lower()
        if scope_norm not in ALLOWED_CROSSBORDER_SCOPES:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"涉外收付款 scope 非法: {scope_raw!r}")
        status = _parse_status(item.get("status"))
        unit = _row_unit(item.get("original_unit"), default_original_unit)
        ccy, unit_clean, basis = _unit_traces(unit, item.get("currency"))
        if status is ObservationStatus.REPORTED:
            income_mn = _safe_amount_cell(item.get("income"), original_unit=unit, currency=ccy)
            expenditure_mn = _safe_amount_cell(item.get("expenditure"), original_unit=unit, currency=ccy)
        else:
            if not _is_empty_cell(item.get("income")) or not _is_empty_cell(item.get("expenditure")):
                raise AdapterError(
                    CODE_ADAPTER_VALUE_INVALID,
                    f"{status.value} 行 income/expenditure 必须均为空",
                )
            income_mn = None
            expenditure_mn = None
        key = (period_month, item_name, ccy, scope_norm)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的逻辑键: {key}")
        seen.add(key)
        row = SafeCrossborderMonthly(
            period_month=period_month,
            item=item_name,
            currency=ccy,
            scope=scope_norm,
            release_id=release_id,
            income_mn=income_mn,
            expenditure_mn=expenditure_mn,
            status=status,
            source_locator=locator,
            original_unit=unit_clean,
            conversion_basis=basis,
        )
        try:
            check_safe_crossborder_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 银行结售汇解析
# --------------------------------------------------------------------------- #
_CONVERSION_KEYS = ("period_month", "item", "scope", "currency", "settlement", "sale")


def parse_safe_conversion_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeFxConversionMonthly, ...]:
    """解析 SAFE 银行结售汇离线归档（CSV/JSON），返回按 business_key 排序的行。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    _check_default_unit(default_original_unit)
    records = _read_safe_tabular(artifact)
    _require_keys(records, _CONVERSION_KEYS)

    rows: list[SafeFxConversionMonthly] = []
    seen: set[tuple[date, str, str, str]] = set()
    for locator, item in records:
        period_month = _parse_period_month(item.get("period_month"))
        item_name = _require_item(item.get("item"))
        scope_raw = item.get("scope")
        if not isinstance(scope_raw, str) or not scope_raw.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "scope 必须为非空字符串")
        scope_norm = scope_raw.strip().lower()
        try:
            scope = Scope(scope_norm)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"结售汇 scope 非法: {scope_raw!r}") from exc
        status = _parse_status(item.get("status"))
        unit = _row_unit(item.get("original_unit"), default_original_unit)
        ccy, unit_clean, basis = _unit_traces(unit, item.get("currency"))
        if status is ObservationStatus.REPORTED:
            settlement_mn = _safe_amount_cell(item.get("settlement"), original_unit=unit, currency=ccy)
            sale_mn = _safe_amount_cell(item.get("sale"), original_unit=unit, currency=ccy)
        else:
            if not _is_empty_cell(item.get("settlement")) or not _is_empty_cell(item.get("sale")):
                raise AdapterError(
                    CODE_ADAPTER_VALUE_INVALID,
                    f"{status.value} 行 settlement/sale 必须均为空",
                )
            settlement_mn = None
            sale_mn = None
        key = (period_month, item_name, ccy, scope.value)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的逻辑键: {key}")
        seen.add(key)
        row = SafeFxConversionMonthly(
            period_month=period_month,
            item=item_name,
            scope=scope,
            currency=ccy,
            release_id=release_id,
            settlement_mn=settlement_mn,
            sale_mn=sale_mn,
            status=status,
            source_locator=locator,
            original_unit=unit_clean,
            conversion_basis=basis,
        )
        try:
            check_safe_conversion_row(row)
        except GateError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
        rows.append(row)
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 硬勾稽
# --------------------------------------------------------------------------- #
def _is_nonempty_sequence(value: object) -> bool:
    return not isinstance(value, (str, bytes)) and isinstance(value, Sequence) and len(value) > 0


def _validate_tolerance(tolerance_mn: object) -> float:
    if isinstance(tolerance_mn, bool) or not isinstance(tolerance_mn, (int, float)):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "tolerance_mn 必须为实数")
    tol = float(tolerance_mn)
    if not math.isfinite(tol) or tol < 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "tolerance_mn 必须为有限非负数")
    return tol


def _scope_text(row: Any) -> str:
    scope = row.scope
    return scope.value if isinstance(scope, Scope) else str(scope)


def _table_kind(rows: Sequence[Any], *, allow_crossborder: bool) -> str:
    if all(isinstance(row, SafeCrossborderMonthly) for row in rows):
        if not allow_crossborder:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "该接口只接受 safe.fx_conversion_monthly 行")
        return "crossborder"
    if all(isinstance(row, SafeFxConversionMonthly) for row in rows):
        return "conversion"
    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "rows 必须同属一张 SAFE 表且类型合法")


def _as_finite_float(value: object, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 金额非法: {value!r}")
    try:
        number = float(value)
    except OverflowError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 金额超出浮点范围: {value!r}") from exc
    if not math.isfinite(number):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 金额必须为有限实数: {value!r}")
    return number


def check_safe_subitem_reconciliation(
    rows: Sequence[SafeCrossborderMonthly] | Sequence[SafeFxConversionMonthly],
    *,
    parent_item: str = "total",
    child_items: Sequence[str],
    tolerance_mn: float = 0.01,
    require_complete: bool = False,
) -> None:
    """分项总分硬勾稽：仅当组内 parent 与全部 children 齐备且均为 reported 时硬校验。"""
    if not _is_nonempty_sequence(rows):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "rows 必须为非空序列")
    kind = _table_kind(rows, allow_crossborder=True)
    if not isinstance(parent_item, str) or not parent_item.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "parent_item 必须为非空字符串")
    parent_item = parent_item.strip()
    if not _is_nonempty_sequence(child_items):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "child_items 必须为非空字符串序列")
    children: list[str] = []
    for child in child_items:
        if not isinstance(child, str) or not child.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "child_items 每项必须为非空字符串")
        text = child.strip()
        if text == parent_item:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "child_items 不得包含 parent_item")
        if text in children:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"child_items 含重复项: {text}")
        children.append(text)
    tol = _validate_tolerance(tolerance_mn)

    groups: dict[tuple[date, str, str], dict[str, Any]] = {}
    for row in rows:
        group_key = (row.period_month, _scope_text(row), row.currency)
        bucket = groups.setdefault(group_key, {})
        if row.item in bucket:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"同组重复 item={row.item} @ {group_key}")
        bucket[row.item] = row

    for group_key in sorted(groups):
        bucket = groups[group_key]
        needed = [parent_item, *children]
        missing = [name for name in needed if name not in bucket]
        non_reported = [
            name for name in needed
            if name in bucket and bucket[name].status is not ObservationStatus.REPORTED
        ]
        if missing or non_reported:
            if require_complete:
                raise AdapterError(
                    CODE_ADAPTER_RECONCILIATION_MISMATCH,
                    f"分项总分勾稽不完整 group={group_key} missing={missing} non_reported={non_reported}",
                )
            continue
        parent_row = bucket[parent_item]
        if kind == "crossborder":
            columns = (("income_mn", "income_mn"), ("expenditure_mn", "expenditure_mn"))
        else:
            columns = (("settlement_mn", "settlement_mn"), ("sale_mn", "sale_mn"))
        for _label, attr in columns:
            parent_val = getattr(parent_row, attr)
            child_vals = [getattr(bucket[name], attr) for name in children]
            parent_num = _as_finite_float(parent_val, label=f"{attr} parent")
            child_nums = [_as_finite_float(v, label=f"{attr} child") for v in child_vals]
            total = sum(child_nums)
            if not math.isfinite(total):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{attr} 分项合计非有限 group={group_key}")
            diff = abs(total - parent_num)
            if not math.isfinite(diff):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{attr} 分项差值非有限 group={group_key}")
            if diff > tol:
                raise AdapterError(
                    CODE_ADAPTER_RECONCILIATION_MISMATCH,
                    f"分项总分勾稽超差 group={group_key} col={attr} sum(children)={total} "
                    f"parent={parent_val} diff={diff} tolerance={tol}",
                )


def check_safe_scope_reconciliation(
    conversion_rows: Sequence[SafeFxConversionMonthly],
    *,
    tolerance_mn: float = 0.01,
    require_complete: bool = False,
) -> None:
    """三口径加总硬勾稽：customer + bank_self == all（双列）。"""
    if not _is_nonempty_sequence(conversion_rows):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "conversion_rows 必须为非空序列")
    _table_kind(conversion_rows, allow_crossborder=False)
    tol = _validate_tolerance(tolerance_mn)

    groups: dict[tuple[date, str, str], dict[Scope, Any]] = {}
    for row in conversion_rows:
        group_key = (row.period_month, row.item, row.currency)
        bucket = groups.setdefault(group_key, {})
        if row.scope in bucket:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"同组重复 scope={row.scope.value} @ {group_key}")
        bucket[row.scope] = row

    required = (Scope.CUSTOMER, Scope.BANK_SELF, Scope.ALL)
    for group_key in sorted(groups):
        bucket = groups[group_key]
        missing = [scope.value for scope in required if scope not in bucket]
        non_reported = [
            scope.value for scope in required
            if scope in bucket and bucket[scope].status is not ObservationStatus.REPORTED
        ]
        if missing or non_reported:
            if require_complete:
                raise AdapterError(
                    CODE_ADAPTER_RECONCILIATION_MISMATCH,
                    f"三口径加总勾稽不完整 group={group_key} missing={missing} non_reported={non_reported}",
                )
            continue
        customer = bucket[Scope.CUSTOMER]
        bank_self = bucket[Scope.BANK_SELF]
        all_row = bucket[Scope.ALL]
        for attr in ("settlement_mn", "sale_mn"):
            values = (getattr(customer, attr), getattr(bank_self, attr), getattr(all_row, attr))
            nums = [
                _as_finite_float(values[0], label=f"{attr} customer"),
                _as_finite_float(values[1], label=f"{attr} bank_self"),
                _as_finite_float(values[2], label=f"{attr} all"),
            ]
            total = nums[0] + nums[1]
            if not math.isfinite(total):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{attr} 三口径合计非有限 group={group_key}")
            diff = abs(total - nums[2])
            if not math.isfinite(diff):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{attr} 三口径差值非有限 group={group_key}")
            if diff > tol:
                raise AdapterError(
                    CODE_ADAPTER_RECONCILIATION_MISMATCH,
                    f"三口径加总勾稽超差 group={group_key} col={attr} customer+bank_self={total} "
                    f"all={values[2]} diff={diff} tolerance={tol}",
                )


# --------------------------------------------------------------------------- #
# 标准 Parquet 批次发布封装
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PublishedSafeBatches:
    """SAFE 离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest
    crossborder_manifest: ParquetManifest | None
    conversion_manifest: ParquetManifest | None
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def publish_safe_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    crossborder_rows: Sequence[SafeCrossborderMonthly] = (),
    conversion_rows: Sequence[SafeFxConversionMonthly] = (),
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedSafeBatches:
    """按顺序原子发布 core.release → safe.crossborder_monthly → safe.fx_conversion_monthly。"""
    if not isinstance(batch_prefix, str) or not _BATCH_PREFIX_RE.match(batch_prefix) or batch_prefix.startswith(".staging-"):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"batch_prefix 非法: {batch_prefix!r}")
    if (
        not isinstance(published_at, datetime)
        or published_at.tzinfo is None
        or published_at.tzinfo.utcoffset(published_at) is None
    ):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "published_at 必须为带时区 datetime")
    if not _is_nonempty_sequence(releases):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "releases 必须为非空序列")
    if isinstance(crossborder_rows, (str, bytes)) or not isinstance(crossborder_rows, Sequence):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "crossborder_rows 必须为序列")
    if isinstance(conversion_rows, (str, bytes)) or not isinstance(conversion_rows, Sequence):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "conversion_rows 必须为序列")
    if len(crossborder_rows) == 0 and len(conversion_rows) == 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "crossborder_rows 与 conversion_rows 不得同时为空")

    out = Path(out_dir)
    release_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-release",
            dataset="core.release",
            object_name="core.release",
            schema_version=schema_version,
            rows=sorted(releases, key=lambda row: row.business_key()),
            published_at=published_at,
        ),
        out,
    )
    batch_dirs: list[Path] = [release_manifest.path]
    crossborder_manifest: ParquetManifest | None = None
    conversion_manifest: ParquetManifest | None = None
    if len(crossborder_rows) > 0:
        crossborder_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-crossborder",
                dataset="safe.crossborder_monthly",
                object_name="safe.crossborder_monthly",
                schema_version=schema_version,
                rows=sorted(crossborder_rows, key=lambda row: row.business_key()),
                published_at=published_at,
            ),
            out,
            release_batches=(release_manifest.path,),
        )
        batch_dirs.append(crossborder_manifest.path)
    if len(conversion_rows) > 0:
        conversion_manifest = publish_parquet_batch(
            BatchSpec(
                batch_id=f"{batch_prefix}-conversion",
                dataset="safe.fx_conversion_monthly",
                object_name="safe.fx_conversion_monthly",
                schema_version=schema_version,
                rows=sorted(conversion_rows, key=lambda row: row.business_key()),
                published_at=published_at,
            ),
            out,
            release_batches=(release_manifest.path,),
        )
        batch_dirs.append(conversion_manifest.path)
    return PublishedSafeBatches(
        release_manifest=release_manifest,
        crossborder_manifest=crossborder_manifest,
        conversion_manifest=conversion_manifest,
        batch_dirs=tuple(batch_dirs),
        out_dir=out,
    )


__all__ = [
    "SAFE_UNIT_FACTORS",
    "ALLOWED_CROSSBORDER_SCOPES",
    "safe_amount_to_mn",
    "parse_safe_crossborder_archive",
    "parse_safe_conversion_archive",
    "check_safe_subitem_reconciliation",
    "check_safe_scope_reconciliation",
    "PublishedSafeBatches",
    "publish_safe_archive_batches",
]
