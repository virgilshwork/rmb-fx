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
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta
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


# --------------------------------------------------------------------------- #
# 零依赖 OOXML .xlsx 解析（仅 Python 标准库）
# --------------------------------------------------------------------------- #
_XLSX_MEDIA = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
_XLSX_MAX_ENTRIES = 200
_XLSX_MAX_BYTES = 50 * 1024 * 1024
_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XLSX_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _xlsx_read_member(zf, name: str) -> bytes:
    try:
        with zf.open(name) as fh:
            chunks = []
            total = 0
            while True:
                chunk = fh.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > _XLSX_MAX_BYTES:
                    raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 解压总字节超过上限")
                chunks.append(chunk)
            data = b"".join(chunks)
    except AdapterError:
        raise
    except (KeyError, zipfile.BadZipFile, OSError) as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 成员读取失败: {name}") from exc
    upper = data.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX XML 禁止 DOCTYPE/ENTITY")
    return data


def _xlsx_open(artifact: RawArtifact):
    media = str(artifact.media_type).split(";", 1)[0].strip().lower()
    if media not in _XLSX_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"SAFE XLSX 仅接受 OOXML media_type: {artifact.media_type!r}")
    try:
        zf = zipfile.ZipFile(io.BytesIO(artifact.content_bytes))
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX ZIP 损坏或非法") from exc
    try:
        if len(infos) > _XLSX_MAX_ENTRIES:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 条目数超过上限")
        total = 0
        for info in infos:
            if info.file_size > _XLSX_MAX_BYTES:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 解压总字节超过上限")
            total += int(info.file_size or 0)
            if total > _XLSX_MAX_BYTES:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 解压总字节超过上限")
            parts = info.filename.replace("\\", "/").split("/")
            if info.filename.startswith("/") or ".." in parts:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 条目存在路径穿越")
        if "xl/workbook.xml" not in zf.namelist():
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 缺少 workbook.xml")
        return zf
    except Exception:
        zf.close()
        raise


def _xlsx_shared_strings(zf) -> list[str]:
    name = "xl/sharedStrings.xml"
    if name not in zf.namelist():
        return []
    try:
        root = ET.fromstring(_xlsx_read_member(zf, name))
    except ET.ParseError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX sharedStrings 损坏") from exc
    out: list[str] = []
    for si in root.findall(f".//{_XLSX_NS}si"):
        out.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
    return out


def _xlsx_col(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    if not letters:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 单元格引用非法: {ref!r}")
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx


def _xlsx_cell_text(cell, shared: list[str]) -> str:
    t = cell.get("t")
    if t == "inlineStr":
        isel = cell.find(f"{_XLSX_NS}is")
        return "".join(x.text or "" for x in isel.iter() if x.tag.endswith("}t")) if isel is not None else ""
    v = cell.find(f"{_XLSX_NS}v")
    if v is None or v.text is None:
        return ""
    if t == "s":
        try:
            return shared[int(v.text)]
        except (ValueError, IndexError) as exc:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX sharedStrings 索引非法") from exc
    return v.text


def _xlsx_sheets(zf) -> list[tuple[str, str]]:
    try:
        wb = ET.fromstring(_xlsx_read_member(zf, "xl/workbook.xml"))
        rels = ET.fromstring(_xlsx_read_member(zf, "xl/_rels/workbook.xml.rels"))
    except ET.ParseError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX workbook 损坏") from exc
    targets = {}
    for rel in rels:
        rid = rel.get("Id")
        target = rel.get("Target")
        if rid and target:
            target = target.lstrip("/")
            path = target if target.startswith("xl/") else "xl/" + target
            targets[rid] = path
    out: list[tuple[str, str]] = []
    for sh in wb.findall(f".//{_XLSX_NS}sheet"):
        name = sh.get("name") or ""
        rid = sh.get(f"{_XLSX_REL_NS}id")
        path = targets.get(rid or "")
        if not path or path not in zf.namelist():
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 工作表缺失: {name!r}")
        out.append((name, path))
    if not out:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 无工作表")
    return out


def _xlsx_grid(zf, path: str, shared: list[str]) -> dict[int, dict[int, str]]:
    try:
        root = ET.fromstring(_xlsx_read_member(zf, path))
    except ET.ParseError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 工作表 XML 损坏") from exc
    grid: dict[int, dict[int, str]] = {}
    for row in root.findall(f".//{_XLSX_NS}sheetData/{_XLSX_NS}row"):
        try:
            rno = int(row.get("r") or 0)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 行号非法") from exc
        if rno <= 0:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 行号缺失")
        cells: dict[int, str] = {}
        for cell in row.findall(f"{_XLSX_NS}c"):
            ref = cell.get("r") or ""
            cells[_xlsx_col(ref)] = _xlsx_cell_text(cell, shared)
        grid[rno] = cells
    return grid


def _xlsx_date(raw: str) -> date | None:
    text = (raw or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        try:
            serial = float(text)
        except ValueError:
            return None
        if serial < 1 or serial > 100000:
            return None
        return (date(1899, 12, 30) + timedelta(days=int(serial)))
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y/%m"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _xlsx_label(raw: str) -> str:
    return re.sub(r"\s+", "", str(raw or "")).replace("（", "(").replace("）", ")").replace("：", ":").strip()


def _xlsx_header(grid: dict[int, dict[int, str]]) -> tuple[int, dict[int, date]]:
    for rno in sorted(grid):
        cells = grid[rno]
        if _xlsx_label(cells.get(1, "")) != "项目":
            continue
        dates = {c: _xlsx_date(v) for c, v in cells.items() if c > 1}
        dates = {c: d.replace(day=1) for c, d in dates.items() if d is not None}
        if not dates:
            continue
        if len(set(dates.values())) != len(dates.values()):
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 表头存在重复月份列")
        return rno, dates
    raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 缺少项目/日期表头")


def _xlsx_unit(grid: dict[int, dict[int, str]], header_row: int) -> tuple[str, str, str]:
    for rno in sorted(grid):
        if rno > header_row:
            continue
        for value in grid[rno].values():
            text = str(value or "").strip()
            if not text.startswith("单位"):
                continue
            unit = re.split(r"[：:]", text, maxsplit=1)[-1].strip()
            if unit == "亿元人民币":
                unit = "亿元"
            expected, _factor, basis, unit_clean = _lookup_unit(unit)
            return expected, unit_clean, basis
    raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "XLSX 缺少受控单位声明")


def _xlsx_num(value: str | None, col: int, row: int) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        num = float(str(value).strip())
    except ValueError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"XLSX 金额非法 row={row} col={col}") from exc
    if not math.isfinite(num) or num < 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"XLSX 金额非法 row={row} col={col}")
    return num


def _xlsx_find_row(grid: dict[int, dict[int, str]], label: str, start: int, end: int) -> int | None:
    target = _xlsx_label(label)
    for rno in sorted(grid):
        if not (start <= rno < end):
            continue
        current = _xlsx_label(grid[rno].get(1, ""))
        if current == target or (target in ("银行自身", "银行代客") and current.endswith(target)):
            return rno
    return None


def parse_safe_conversion_xlsx(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeFxConversionMonthly, ...]:
    """解析 SAFE 银行结售汇时间序列 .xlsx（月度 CN/ USD 工作表，仅保留 total 三口径）。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    _check_default_unit(default_original_unit)
    zf = _xlsx_open(artifact)
    try:
        shared = _xlsx_shared_strings(zf)
        rows: list[SafeFxConversionMonthly] = []
        seen: set[tuple[date, str, str, str]] = set()
        for sheet_name, sheet_path in _xlsx_sheets(zf):
            if "月度" not in sheet_name:
                continue
            grid = _xlsx_grid(zf, sheet_path, shared)
            header_row, dates = _xlsx_header(grid)
            currency, unit_clean, basis = _xlsx_unit(grid, header_row)
            if default_original_unit is not None:
                _unit_traces(default_original_unit, currency)
            _unit_traces(unit_clean, currency)
            all_s = _xlsx_find_row(grid, "一、结汇", header_row + 1, max(grid) + 1)
            all_p = _xlsx_find_row(grid, "二、售汇", header_row + 1, max(grid) + 1)
            if all_s is None or all_p is None or all_p <= all_s:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 缺少结汇/售汇区块: {sheet_name}")
            self_s = _xlsx_find_row(grid, "银行自身", all_s + 1, all_p)
            self_p = _xlsx_find_row(grid, "银行自身", all_p + 1, max(grid) + 1)
            cust_s = _xlsx_find_row(grid, "银行代客", all_s + 1, all_p)
            cust_p = _xlsx_find_row(grid, "银行代客", all_p + 1, max(grid) + 1)
            pairs = {
                Scope.ALL: (all_s, all_p),
                Scope.BANK_SELF: (self_s, self_p),
                Scope.CUSTOMER: (cust_s, cust_p),
            }
            if any(s is None or p is None for s, p in pairs.values()):
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 三口径行不完整: {sheet_name}")
            for col, month in sorted(dates.items()):
                for scope, (srow, prow) in pairs.items():
                    s_raw = grid.get(srow, {}).get(col, "")
                    p_raw = grid.get(prow, {}).get(col, "")
                    if str(s_raw).strip() == "" and str(p_raw).strip() == "":
                        continue
                    settlement = _safe_amount_cell(_xlsx_num(s_raw, col, srow), original_unit=unit_clean, currency=currency)
                    sale = _safe_amount_cell(_xlsx_num(p_raw, col, prow), original_unit=unit_clean, currency=currency)
                    key = (month, "total", scope.value, currency)
                    if key in seen:
                        raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"XLSX 重复逻辑键: {key}")
                    seen.add(key)
                    row = SafeFxConversionMonthly(
                        period_month=month, item="total", scope=scope, currency=currency,
                        release_id=release_id, settlement_mn=settlement, sale_mn=sale,
                        status=ObservationStatus.REPORTED,
                        source_locator=f"xlsx:{sheet_name}:row={srow}",
                        original_unit=unit_clean, conversion_basis=basis,
                    )
                    try:
                        check_safe_conversion_row(row)
                    except GateError as exc:
                        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
                    rows.append(row)
        if not rows:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 无有效银行结售汇月度数据")
        rows.sort(key=lambda row: row.business_key())
        return tuple(rows)
    finally:
        zf.close()


def parse_safe_crossborder_xlsx(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeCrossborderMonthly, ...]:
    """解析 SAFE 涉外收付款时间序列 .xlsx（支持月度宽表：收入/支出行按口径配对）。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    _check_default_unit(default_original_unit)
    zf = _xlsx_open(artifact)
    try:
        shared = _xlsx_shared_strings(zf)
        rows: list[SafeCrossborderMonthly] = []
        seen: set[tuple[date, str, str, str]] = set()
        for sheet_name, sheet_path in _xlsx_sheets(zf):
            if "月度" not in sheet_name:
                continue
            grid = _xlsx_grid(zf, sheet_path, shared)
            header_row, dates = _xlsx_header(grid)
            currency, unit_clean, basis = _xlsx_unit(grid, header_row)
            if default_original_unit is not None:
                _unit_traces(default_original_unit, currency)
            labels: list[tuple[int, str]] = []
            for rno in sorted(grid):
                if rno <= header_row:
                    continue
                label = _xlsx_label(grid[rno].get(1, ""))
                if not label:
                    continue
                if "收入" in label and "支出" not in label:
                    labels.append((rno, label))
                elif "支出" in label and "收入" not in label:
                    labels.append((rno, label))
            if not labels:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"XLSX 缺少收入/支出行: {sheet_name}")
            # 支持 “银行代客涉外收入/支出” 或 “一、收入/二、支出” 两类标签；只解析可唯一配对的行
            income_rows = [(r, l) for r, l in labels if "收入" in l]
            expense_rows = [(r, l) for r, l in labels if "支出" in l]
            used: set[int] = set()
            for irow, ilabel in income_rows:
                if irow in used:
                    continue
                scope = "all"
                if "代客" in ilabel:
                    scope = "customer"
                elif "自身" in ilabel:
                    scope = "bank_self"
                basis_label = re.sub(r"^[一二三四五六七八九十]+、", "", ilabel.replace("收入", ""))
                # 配对同口径且同项目前缀的支出行
                for erow, elabel in expense_rows:
                    if erow in used:
                        continue
                    if "代客" in ilabel and "代客" not in elabel:
                        continue
                    if "自身" in ilabel and "自身" not in elabel:
                        continue
                    if re.sub(r"^[一二三四五六七八九十]+、", "", elabel.replace("支出", "")) != basis_label:
                        continue
                    used.add(irow); used.add(erow)
                    item = "total"
                    for col, month in sorted(dates.items()):
                        inc_raw = grid.get(irow, {}).get(col, "")
                        exp_raw = grid.get(erow, {}).get(col, "")
                        if str(inc_raw).strip() == "" and str(exp_raw).strip() == "":
                            continue
                        income = _safe_amount_cell(_xlsx_num(inc_raw, col, irow), original_unit=unit_clean, currency=currency)
                        expenditure = _safe_amount_cell(_xlsx_num(exp_raw, col, erow), original_unit=unit_clean, currency=currency)
                        key = (month, item, scope, currency)
                        if key in seen:
                            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"XLSX 重复逻辑键: {key}")
                        seen.add(key)
                        row = SafeCrossborderMonthly(
                            period_month=month, item=item, currency=currency, scope=scope,
                            release_id=release_id, income_mn=income, expenditure_mn=expenditure,
                            status=ObservationStatus.REPORTED,
                            source_locator=f"xlsx:{sheet_name}:row={irow}",
                            original_unit=unit_clean, conversion_basis=basis,
                        )
                        try:
                            check_safe_crossborder_row(row)
                        except GateError as exc:
                            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
                        rows.append(row)
                    break
        if not rows:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLSX 无有效涉外收付款月度数据")
        rows.sort(key=lambda row: row.business_key())
        return tuple(rows)
    finally:
        zf.close()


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



_XLS_MAX_BYTES = 20 * 1024 * 1024
_XLS_MEDIA = "application/vnd.ms-excel"


def parse_safe_crossborder_xls(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeCrossborderMonthly, ...]:
    """解析 SAFE 涉外收付款时间序列旧版 .xls（月度宽表，仅落收入/支出口径）。"""
    import xlrd

    _require_artifact(artifact)
    _require_release_id(release_id)
    _check_default_unit(default_original_unit)
    media = str(artifact.media_type).split(";", 1)[0].strip().lower()
    if media != _XLS_MEDIA:
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"SAFE XLS 仅接受 {_XLS_MEDIA}: {artifact.media_type!r}")
    body = bytes(artifact.content_bytes)
    if len(body) > _XLS_MAX_BYTES:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLS 字节超过 20 MiB 上限")
    if not body.startswith(b"\xd0\xcf\x11\xe0"):
        raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, "XLS 缺少 OLE2 魔数")
    try:
        book = xlrd.open_workbook(file_contents=body)
    except Exception as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLS 损坏或无法解析") from exc
    rows: list[SafeCrossborderMonthly] = []
    seen: set[tuple[date, str, str, str]] = set()
    for sh in book.sheets():
        if "月度" not in (sh.name or ""):
            continue
        header_row = None
        dates: dict[int, date] = {}
        for r in range(sh.nrows):
            if _xlsx_label(sh.cell_value(r, 0)) != "项目":
                continue
            cand: dict[int, date] = {}
            for c in range(1, sh.ncols):
                val = sh.cell_value(r, c)
                if val in ("", None):
                    continue
                try:
                    if sh.cell_type(r, c) in (xlrd.XL_CELL_DATE, xlrd.XL_CELL_NUMBER):
                        dt = xlrd.xldate_as_datetime(float(val), book.datemode)
                        cand[c] = dt.date().replace(day=1)
                except Exception:
                    continue
            if cand:
                if len(set(cand.values())) != len(cand):
                    raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLS 表头存在重复月份列")
                header_row, dates = r, cand
                break
        if header_row is None:
            continue
        unit = None
        for r in range(header_row + 1):
            for c in range(sh.ncols):
                text = str(sh.cell_value(r, c) or "").strip()
                if text.startswith("单位"):
                    raw_unit = re.split(r"[：:]", text, maxsplit=1)[-1].strip()
                    if raw_unit == "亿元人民币":
                        raw_unit = "亿元"
                    unit = raw_unit
                    break
            if unit:
                break
        if not unit:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "XLS 缺少受控单位声明")
        currency, _factor, basis, unit_clean = _lookup_unit(unit)
        if default_original_unit is not None:
            _unit_traces(default_original_unit, currency)
        customer_default = any("银行代客" in str(sh.cell_value(r, c) or "")
                               for r in range(header_row + 1) for c in range(sh.ncols))
        labels: list[tuple[int, str]] = []
        for r in range(header_row + 1, sh.nrows):
            label = _xlsx_label(sh.cell_value(r, 0))
            if ("收入" in label and "支出" not in label) or ("支出" in label and "收入" not in label):
                labels.append((r, label))
        incomes = [(r, l) for r, l in labels if "收入" in l]
        expenses = [(r, l) for r, l in labels if "支出" in l]
        used: set[int] = set()
        for irow, ilabel in incomes:
            if irow in used:
                continue
            scope = "customer" if ("代客" in ilabel or "代客" in sh.name or customer_default) else ("bank_self" if "自身" in ilabel else "all")
            for erow, elabel in expenses:
                if erow in used:
                    continue
                if ("代客" in ilabel and "代客" not in elabel) or ("自身" in ilabel and "自身" not in elabel):
                    continue
                used.add(irow); used.add(erow)
                for col, month in sorted(dates.items()):
                    iv = sh.cell_value(irow, col); ev = sh.cell_value(erow, col)
                    si = "" if iv is None else str(iv).strip(); se = "" if ev is None else str(ev).strip()
                    if si in ("", "-") and se in ("", "-"):
                        continue
                    if si in ("", "-") or se in ("", "-"):
                        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"XLS 收支列缺失 row={irow}/{erow} col={col}")
                    income = _safe_amount_cell(iv, original_unit=unit_clean, currency=currency)
                    expenditure = _safe_amount_cell(ev, original_unit=unit_clean, currency=currency)
                    key = (month, "total", scope, currency)
                    if key in seen:
                        raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"XLS 重复逻辑键: {key}")
                    seen.add(key)
                    row = SafeCrossborderMonthly(
                        period_month=month, item="total", currency=currency, scope=scope,
                        release_id=release_id, income_mn=income, expenditure_mn=expenditure,
                        status=ObservationStatus.REPORTED,
                        source_locator=f"xls:{sh.name}:row={irow}",
                        original_unit=unit_clean, conversion_basis=basis,
                    )
                    try:
                        check_safe_crossborder_row(row)
                    except GateError as exc:
                        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc
                    rows.append(row)
                break
    if not rows:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "XLS 无有效涉外收付款月度数据")
    rows.sort(key=lambda row: row.business_key())
    return tuple(rows)

__all__ = [
    "SAFE_UNIT_FACTORS",
    "ALLOWED_CROSSBORDER_SCOPES",
    "safe_amount_to_mn",
    "parse_safe_crossborder_archive",
    "parse_safe_conversion_archive",
    "parse_safe_crossborder_xls",
    "parse_safe_crossborder_xlsx",
    "parse_safe_conversion_xlsx",
    "check_safe_subitem_reconciliation",
    "check_safe_scope_reconciliation",
    "PublishedSafeBatches",
    "publish_safe_archive_batches",
]
