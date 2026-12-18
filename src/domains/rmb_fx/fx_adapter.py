"""CFETS 人民币汇率指数 / 双边汇率 / 交易日历 纯离线归档解析适配器（Task D6a）。

严格离线：只解析 ``RawArtifact`` 内的本地归档字节，不联网、不硬编码价格。
所有输出经既有 ``gates`` 门禁校验，并通过既有 ``parquet_batch.publish_parquet_batch``
发布标准 Parquet 批次（不引入任何自定义存储格式）。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.domains.rmb_fx.adapter_base import (
    CODE_ADAPTER_AMBIGUOUS_RECORD,
    CODE_ADAPTER_BASIS_MISMATCH,
    CODE_ADAPTER_DATE_OUT_OF_MONTH,
    CODE_ADAPTER_DUPLICATE_RECORD,
    CODE_ADAPTER_FORMAT_UNSUPPORTED,
    CODE_ADAPTER_PARSE_FAILED,
    CODE_ADAPTER_RELEASE_INVALID,
    CODE_ADAPTER_VALUE_INVALID,
    AdapterError,
    RawArtifact,
)
from src.domains.rmb_fx.contracts import (
    FxPriceMonthEnd,
    InstrumentKind,
    ObservationStatus,
    QuoteDirection,
    Release,
    TradingCalendarEntry,
)
from src.domains.rmb_fx.fx_monthly import (
    CFETS,
    RULES,
    USDCNH,
    USDCNY,
    _GENERIC_CAL_BASIS,
)
from src.domains.rmb_fx.gates import (
    GateError,
    check_calendar_row,
    check_fx_price_row,
)
from src.domains.rmb_fx.parquet_batch import ParquetManifest, publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec

_HTML_MEDIA = {"text/html", "application/xhtml+xml"}
_TEXT_MEDIA = {"text/plain"}
_JSON_MEDIA = {"application/json", "text/json"}
_CSV_MEDIA = {"text/csv", "application/csv"}
_STATUS_VALUES = ("reported", "suppressed", "withdrawn")
_BLOCK_TAGS = {
    "p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "article", "table", "ul", "ol",
}
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_EN_DATE_RE = re.compile(
    r"(?:as\s+of\s+|on\s+)?(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\s+"
    r"(\d{1,2}),?\s+(\d{4})",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_ZH_DATE_RE = re.compile(r"(?:截至\s*)?(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_EN_INDEX_RE = re.compile(
    r"CFETS\s+RMB\s+Index[^.;\n]*?(?:stood\s+at|was|at|reached)\s+([+-]?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_ZH_INDEX_RE = re.compile(r"CFETS\s*人民币汇率指数[^。；\n]*?(?:为|报|收于|达)\s*([+-]?\d+(?:\.\d+)?)")
_CLAUSE_SPLIT_RE = re.compile(r"[。；;]|(?<!\d)\.(?!\d)")

_PCT = r"(\d+(?:\.\d+)?)\s*%"
_ZH_POS_RE = re.compile(r"(?:上涨|上升|升值|走高)\s*" + _PCT)
_ZH_NEG_RE = re.compile(r"(?:下跌|下降|贬值|回落|走低)\s*" + _PCT)
_ZH_FLAT_RE = re.compile(r"(?:持平|不变)")
_EN_POS_RE = re.compile(r"\b(?:up|rose|increased|gained|appreciated)\s+(?:by\s+)?" + _PCT, re.IGNORECASE)
_EN_NEG_RE = re.compile(r"\b(?:down|fell|declined|decreased|dropped|depreciated)\s+(?:by\s+)?" + _PCT, re.IGNORECASE)
_EN_FLAT_RE = re.compile(r"\b(?:unchanged|flat)\b", re.IGNORECASE)
_ANY_PCT_RE = re.compile(_PCT)
_BATCH_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

_BILATERAL_COLUMNS = ("series_id", "observed_date", "value", "quote_direction", "time_basis")
_CALENDAR_COLUMNS = (
    "calendar_version", "series_id", "calendar_date", "expected_value", "basis",
    "coverage_start", "coverage_end",
)


# --------------------------------------------------------------------------- #
# 公共小工具
# --------------------------------------------------------------------------- #
def _main_media(media_type: str) -> str:
    return str(media_type).split(";", 1)[0].strip().lower()


def _decode_utf8(artifact: RawArtifact) -> str:
    try:
        return artifact.content_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"UTF-8 解码失败: {exc}") from exc


def _parse_iso_date(text: object, *, missing_code: str = CODE_ADAPTER_VALUE_INVALID) -> date:
    if not isinstance(text, str):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"日期必须为 ISO 字符串，收到 {type(text).__name__}")
    raw = text.strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"日期格式非法: {text!r}")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise AdapterError(missing_code, f"非法日历日期: {text!r}") from exc


def _require_artifact(artifact: object) -> RawArtifact:
    if not isinstance(artifact, RawArtifact):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"artifact 必须为 RawArtifact，收到 {type(artifact).__name__}")
    return artifact


def _require_release_id(release_id: object) -> str:
    if not isinstance(release_id, str) or not release_id.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "release_id 必须为非空字符串")
    return release_id


def _validate_report_month_arg(report_month: object) -> date | None:
    if report_month is None:
        return None
    if not isinstance(report_month, date) or isinstance(report_month, datetime):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "report_month 必须为纯 date")
    if report_month.day != 1:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "report_month 必须为当月 1 日")
    return report_month


def _resolve_month(observed: date, explicit: date | None) -> date:
    derived = date(observed.year, observed.month, 1)
    if explicit is None:
        return derived
    if explicit != derived:
        raise AdapterError(
            CODE_ADAPTER_DATE_OUT_OF_MONTH,
            f"observed_date={observed.isoformat()} 不在 report_month={explicit.isoformat()} 所属自然月",
        )
    return explicit


def _finite_positive(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为数值（拒绝 bool/文本）")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为有限正数，收到 {value!r}")
    return number


def _finite_number_or_none(value: object, label: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为数值或空，收到 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{label} 必须为有限数，收到 {value!r}")
    return 0.0 if number == 0.0 else number


def _gate_or_invalid(row: Any, gate) -> Any:
    try:
        return gate(row)
    except GateError as exc:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{exc.code}: {exc.message}") from exc


# --------------------------------------------------------------------------- #
# HTML 去标签
# --------------------------------------------------------------------------- #
class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in ("script", "style"):
            self._skip_depth += 1
        elif lowered in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif lowered in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._chunks.append(data)

    def lines(self) -> list[str]:
        text = "".join(self._chunks)
        return [line.strip() for line in text.splitlines()]


def _html_to_lines(text: str) -> list[str]:
    parser = _TextExtractor()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:  # pragma: no cover - HTMLParser 容错，极端畸形输入
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"HTML 解析失败: {exc}") from exc
    return parser.lines()


# --------------------------------------------------------------------------- #
# CFETS 公告解析
# --------------------------------------------------------------------------- #
def _extract_observed_date(text: str) -> date:
    candidates: dict[date, None] = {}
    for regex in (_EN_DATE_RE, _ZH_DATE_RE, _ISO_DATE_RE):
        for match in regex.finditer(text):
            groups = match.groups()
            if len(groups) == 3 and match.re is not _ISO_DATE_RE:
                first, second, third = groups
                if isinstance(first, str) and first.isdigit() and len(first) == 4:
                    year, month, day = int(first), int(second), int(third)
                elif match.re is _ZH_DATE_RE:
                    year, month, day = int(first), int(second), int(third)
                else:
                    year, month, day = int(third), _MONTHS[first.lower().rstrip(".")], int(second)
            else:
                year, month, day = int(groups[0]), int(groups[1]), int(groups[2])
            try:
                parsed = date(year, month, day)
            except ValueError as exc:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"公告观测日为非法日期: {match.group(0)!r}") from exc
            candidates[parsed] = None
    if not candidates:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS 公告缺少观测日")
    if len(candidates) > 1:
        raise AdapterError(
            CODE_ADAPTER_AMBIGUOUS_RECORD,
            "CFETS 公告出现多个互不相同的观测日: " + ", ".join(sorted(d.isoformat() for d in candidates)),
        )
    return next(iter(candidates))


def _split_clauses(line: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_SPLIT_RE.split(line) if part.strip()]


def _parse_percent_block(clause: str) -> tuple[list[float], bool]:
    """从 CFETS 子句取方向和数值；返回 (带符号值列表, 是否命中方向词)。"""
    values: list[float] = []
    flat = False
    for regex in (_ZH_POS_RE, _EN_POS_RE):
        for match in regex.finditer(clause):
            values.append(abs(float(match.group(1))))
    for regex in (_ZH_NEG_RE, _EN_NEG_RE):
        for match in regex.finditer(clause):
            values.append(-abs(float(match.group(1))))
    if _ZH_FLAT_RE.search(clause) or _EN_FLAT_RE.search(clause):
        flat = True
    hit = bool(values) or flat
    if flat:
        if values and any(abs(v) > 0 for v in values):
            raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, "CFETS 子句同时出现持平与涨跌数值")
        return [0.0], True
    if not values:
        for match in _ANY_PCT_RE.finditer(clause):
            if abs(float(match.group(1))) > 0:
                raise AdapterError(
                    CODE_ADAPTER_PARSE_FAILED,
                    f"CFETS 子句含非零百分比但缺少涨跌方向词: {match.group(0)!r}",
                )
        return [], False
    distinct = {round(v, 6) for v in values}
    if len(distinct) > 1:
        raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, f"CFETS 子句存在冲突的环比方向/数值: {sorted(distinct)}")
    value = values[0]
    return [0.0 if value == 0.0 else value], True


def _parse_cfets_text(
    artifact: RawArtifact,
    *,
    release_id: str,
    report_month: date | None,
    is_html: bool,
) -> FxPriceMonthEnd:
    text = _decode_utf8(artifact)
    if is_html:
        lines = _html_to_lines(text)
        full_text = "\n".join(lines)
    else:
        lines = text.splitlines()
        full_text = text
    if not full_text.strip():
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS 公告正文为空")

    observed = _extract_observed_date(full_text)

    hits: list[tuple[int, str, float]] = []
    for line_no, line in enumerate(lines, start=1):
        if not line:
            continue
        for clause in _split_clauses(line):
            for regex in (_EN_INDEX_RE, _ZH_INDEX_RE):
                for match in regex.finditer(clause):
                    raw_value = match.group(1)
                    try:
                        number = float(raw_value)
                    except ValueError as exc:
                        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"CFETS 点位非法: {raw_value!r}") from exc
                    hits.append((line_no, clause, number))
    if not hits:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS 公告未找到指数点位")
    values = {round(number, 6) for _, _, number in hits}
    if len(values) > 1:
        raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, f"CFETS 公告存在互相冲突的指数点位: {sorted(values)}")
    value = _finite_positive(hits[0][2], "CFETS 指数点位")
    line_no = hits[0][0]
    merged_mom: dict[float, None] = {}
    for _hit_line, hit_clause, _hit_value in hits:
        clause_mom, _hit_flag = _parse_percent_block(hit_clause)
        if len(clause_mom) > 1:
            raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, "CFETS 子句出现多个环比值")
        if len(clause_mom) == 1:
            merged_mom[round(clause_mom[0], 6)] = None
    if len(merged_mom) > 1:
        raise AdapterError(
            CODE_ADAPTER_AMBIGUOUS_RECORD,
            f"CFETS 同点位多子句环比互相冲突: {sorted(merged_mom)}",
        )
    official_mom = next(iter(merged_mom)) if merged_mom else None
    if official_mom == 0.0:
        official_mom = 0.0

    resolved_month = _resolve_month(observed, report_month)
    locator = f"html:text:line={line_no}" if is_html else f"text:line={line_no}"
    row = FxPriceMonthEnd(
        series_id=CFETS,
        report_month=resolved_month,
        release_id=release_id,
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=observed,
        value=value,
        status=ObservationStatus.REPORTED,
        source_locator=locator,
        quote_direction=None,
        time_basis=None,
        official_mom_pct=official_mom,
    )
    return _gate_or_invalid(row, check_fx_price_row)


def _json_loads_strict(text: str) -> Any:
    def _reject_constant(token: str) -> Any:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"JSON 含非法数值常量: {token}")

    try:
        return json.loads(text, parse_constant=_reject_constant)
    except AdapterError:
        raise
    except json.JSONDecodeError as exc:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"JSON 解析失败: {exc}") from exc


def _json_records(payload: Any) -> tuple[list[tuple[int, Any]], str]:
    if isinstance(payload, list):
        return [(idx, item) for idx, item in enumerate(payload)], "records"
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return [(idx, item) for idx, item in enumerate(payload["records"])], "records"
    if isinstance(payload, dict):
        return [(0, payload)], "root"
    raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 顶层必须是对象、记录数组或 {records:[...]}")


def _cfets_from_json(
    artifact: RawArtifact, *, release_id: str, report_month: date | None
) -> FxPriceMonthEnd:
    payload = _json_loads_strict(_decode_utf8(artifact))
    records, shape = _json_records(payload)
    if not records:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 归档无任何记录")
    if any(not isinstance(item, dict) for _, item in records):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 记录必须为对象")
    if all("showDate" in item and "cfetsIndexRate" in item for _, item in records):
        normalized = []
        seen_dates = set()
        for idx, item in records:
            obs = _parse_iso_date(item.get("showDate"))
            if report_month is not None and (obs.year, obs.month) != (report_month.year, report_month.month):
                continue
            normalized.append((idx, {"observed_date": obs.isoformat(), "value": item.get("cfetsIndexRate"),
                                     "status": "reported"}))
            seen_dates.add(obs)
        if not normalized:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CFETS 官方历史 JSON 无目标月份记录")
        if len(seen_dates) < len(normalized):
            raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, "CFETS 官方历史 JSON 存在重复观测日")
        if report_month is None:
            months = {(date.fromisoformat(it["observed_date"]).year, date.fromisoformat(it["observed_date"]).month)
                      for _, it in normalized}
            if len(months) > 1:
                raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, "CFETS 官方历史 JSON 含多个月份，必须指定 report_month")
        latest_idx, latest = max(normalized, key=lambda pair: pair[1]["observed_date"])
        records = [(latest_idx, latest)]

    with_series = [(idx, item) for idx, item in records if "series_id" in item]
    if with_series:
        matched = [(idx, item) for idx, item in records if item.get("series_id") == CFETS]
        if not matched:
            if len(records) == 1 and records[0][1].get("series_id") not in (None, CFETS):
                raise AdapterError(
                    CODE_ADAPTER_BASIS_MISMATCH,
                    f"JSON 记录 series_id={records[0][1].get('series_id')!r} 不是 {CFETS}",
                )
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 归档未包含 CFETS 序列记录")
    else:
        matched = records
    if len(matched) > 1:
        raise AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, "JSON 归档包含多条 CFETS 记录")

    idx, item = matched[0]
    if item.get("quote_direction") not in (None, ""):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "CFETS 指数不得携带 quote_direction")
    if item.get("time_basis") not in (None, ""):
        raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "CFETS 指数不得携带 time_basis")
    if "observed_date" not in item or item.get("observed_date") in (None, ""):
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON CFETS 记录缺少 observed_date")
    observed = _parse_iso_date(item.get("observed_date"))
    status_raw = item.get("status", "reported")
    if status_raw not in _STATUS_VALUES:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 status: {status_raw!r}")

    embedded_month_raw = item.get("report_month")
    embedded_month: date | None = None
    if embedded_month_raw not in (None, ""):
        embedded_month = _parse_iso_date(embedded_month_raw)
        if embedded_month.day != 1:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "report_month 必须为当月 1 日")
        if embedded_month != date(observed.year, observed.month, 1):
            raise AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, "JSON 内嵌 report_month 与 observed_date 不同月")
        if report_month is not None and embedded_month != report_month:
            raise AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, "JSON 内嵌 report_month 与入参不一致")
    resolved_month = _resolve_month(observed, report_month)

    official_mom = _finite_number_or_none(item.get("official_mom_pct"), "official_mom_pct")
    if status_raw == "reported":
        if item.get("value") is None:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 记录必须带 value")
        value = _finite_positive(item.get("value"), "CFETS 指数点位")
    else:
        if item.get("value") not in (None, "") or official_mom is not None:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{status_raw} 记录不得携带 value/official_mom_pct")
        value = None
        official_mom = None

    locator = "json:root" if shape == "root" else f"json:records[{idx}]"
    row = FxPriceMonthEnd(
        series_id=CFETS,
        report_month=resolved_month,
        release_id=release_id,
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=observed,
        value=value,
        status=ObservationStatus(status_raw),
        source_locator=locator,
        quote_direction=None,
        time_basis=None,
        official_mom_pct=official_mom,
    )
    return _gate_or_invalid(row, check_fx_price_row)


def parse_cfets_index_announcement(
    artifact: RawArtifact,
    *,
    release_id: str,
    report_month: date | None = None,
) -> FxPriceMonthEnd:
    """解析 CFETS 人民币汇率指数月末公告（HTML / 纯文本 / JSON），返回 ``FxPriceMonthEnd``。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    explicit_month = _validate_report_month_arg(report_month)
    media = _main_media(artifact.media_type)
    if media in _HTML_MEDIA:
        return _parse_cfets_text(artifact, release_id=release_id, report_month=explicit_month, is_html=True)
    if media in _TEXT_MEDIA:
        return _parse_cfets_text(artifact, release_id=release_id, report_month=explicit_month, is_html=False)
    if media in _JSON_MEDIA:
        return _cfets_from_json(artifact, release_id=release_id, report_month=explicit_month)
    raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"CFETS 公告不支持的 media_type: {artifact.media_type!r}")


# --------------------------------------------------------------------------- #
# 双边汇率归档解析
# --------------------------------------------------------------------------- #
def _read_tabular(artifact: RawArtifact) -> tuple[list[dict[str, Any]], str, list[int]]:
    """返回 (records, shape, locator indexes)。CSV 使用 1-based 行号（表头为第 1 行）。"""
    media = _main_media(artifact.media_type)
    if media in _CSV_MEDIA:
        text = None
        try:
            text = artifact.content_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"CSV UTF-8 解码失败: {exc}") from exc
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None:
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CSV 缺少表头")
        header = [(name or "").strip() for name in reader.fieldnames]
        if len(set(header)) != len(header):
            raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "CSV 表头存在重复列名")
        records: list[dict[str, Any]] = []
        csv_locators: list[dict[str, Any]] = []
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
            records.append(cleaned)
            csv_locators.append({"kind": "csv", "row": row_no})
        return records, "csv", csv_locators  # type: ignore[return-value]
    if media in _JSON_MEDIA:
        payload = _json_loads_strict(_decode_utf8(artifact))
        records, shape = _json_records(payload)
        out: list[dict[str, Any]] = []
        for idx, item in records:
            if not isinstance(item, dict):
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "JSON 记录必须为对象")
            out.append(item)
        return out, shape, [{"kind": "json", "idx": idx} for idx, _ in records]  # type: ignore[return-value]
    raise AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, f"归档 media_type 不支持: {artifact.media_type!r}")


def _csv_number(raw: Any, label: str) -> Any:
    """CSV 文本数值列转 float；空串保留 None，非法文本抛 VALUE_INVALID。"""
    if raw is None:
        return None
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped == "":
            return None
        try:
            return float(stripped)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"CSV {label} 不是合法数值: {raw!r}") from exc
    return raw


def _locator_text(tag: Mapping[str, Any]) -> str:
    if tag.get("kind") == "csv":
        return f"csv:row={tag['row']}"
    return f"json:records[{tag['idx']}]"


def parse_fx_bilateral_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    report_month: date | None = None,
    allowed_series: Sequence[str] = (USDCNY, USDCNH),
) -> tuple[FxPriceMonthEnd, ...]:
    """解析双边汇率月末收盘离线归档（CSV/JSON），返回按 (series_id, report_month) 排序的行。"""
    _require_artifact(artifact)
    _require_release_id(release_id)
    explicit_month = _validate_report_month_arg(report_month)
    records, shape, locators = _read_tabular(artifact)
    if not records:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "双边汇率归档无数据行")
    for item in records:
        for column in _BILATERAL_COLUMNS:
            if column not in item:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"双边汇率归档记录缺少列: {column}")
    if shape == "csv":
        for item in records:
            item["value"] = _csv_number(item.get("value"), "value")
            if "official_mom_pct" in item:
                item["official_mom_pct"] = _csv_number(item.get("official_mom_pct"), "official_mom_pct")

    rows: list[FxPriceMonthEnd] = []
    seen: set[tuple[str, date]] = set()
    for idx, item in enumerate(records):
        locator = _locator_text(locators[idx])
        series_id = item.get("series_id")
        if series_id not in allowed_series or series_id not in RULES:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"未知或不允许的 series_id: {series_id!r}")
        rule = RULES[series_id]
        if rule.instrument_kind != "bilateral_rate":
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"{series_id} 不是双边汇率序列")
        direction_raw = item.get("quote_direction")
        try:
            direction = QuoteDirection(direction_raw)
        except ValueError as exc:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"quote_direction 非法: {direction_raw!r}") from exc
        time_basis = item.get("time_basis")
        if time_basis != rule.time_basis:
            raise AdapterError(
                CODE_ADAPTER_BASIS_MISMATCH,
                f"{series_id} time_basis 必须为 {rule.time_basis!r}，收到 {time_basis!r}",
            )
        if "official_mom_pct" in item and item.get("official_mom_pct") not in (None, ""):
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, "双边汇率行不得携带 official_mom_pct")
        status_raw = item.get("status", "reported")
        if status_raw not in _STATUS_VALUES:
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"未知 status: {status_raw!r}")
        if status_raw == "reported":
            if item.get("value") in (None, ""):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "reported 行必须带 value")
            value = _finite_positive(item.get("value"), "双边汇率 value")
        else:
            if item.get("value") not in (None, ""):
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"{status_raw} 行不得携带 value")
            value = None
        observed = _parse_iso_date(item.get("observed_date"))

        row_month_raw = item.get("report_month")
        row_month: date | None = None
        if row_month_raw not in (None, ""):
            parsed_row_month = _parse_iso_date(row_month_raw)
            if parsed_row_month.day != 1:
                raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "report_month 必须为当月 1 日")
            if explicit_month is not None and parsed_row_month != explicit_month:
                raise AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, "行内 report_month 与入参不一致")
            row_month = parsed_row_month
        resolved_month = _resolve_month(observed, row_month if row_month is not None else explicit_month)
        key = (series_id, resolved_month)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的 (series_id, report_month): {key}")
        seen.add(key)
        row = FxPriceMonthEnd(
            series_id=series_id,
            report_month=resolved_month,
            release_id=release_id,
            instrument_kind=InstrumentKind.BILATERAL_RATE,
            observed_date=observed,
            value=value,
            status=ObservationStatus(status_raw),
            source_locator=locator,
            quote_direction=direction,
            time_basis=time_basis,
            official_mom_pct=None,
        )
        rows.append(_gate_or_invalid(row, check_fx_price_row))
    rows.sort(key=lambda r: (r.series_id, r.report_month))
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 交易日历归档解析
# --------------------------------------------------------------------------- #
def _parse_bool_cell(raw: Any, *, source_kind: str) -> bool:
    if source_kind == "csv":
        if not isinstance(raw, str):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "CSV expected_value 必须为文本 true/false")
        lowered = raw.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"CSV expected_value 非法: {raw!r}")
    if not isinstance(raw, bool):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"JSON expected_value 必须为原生 bool，收到 {type(raw).__name__}")
    return raw


def parse_trading_calendar_archive(
    artifact: RawArtifact,
    *,
    require_verifiable: bool = False,
    allowed_series: Sequence[str] = (USDCNY, USDCNH, CFETS),
) -> tuple[TradingCalendarEntry, ...]:
    """解析交易日历离线归档（CSV/JSON），返回按 (calendar_version, series_id, date) 排序的行。"""
    _require_artifact(artifact)
    records, shape, _locators = _read_tabular(artifact)
    if not records:
        raise AdapterError(CODE_ADAPTER_PARSE_FAILED, "交易日历归档无数据行")
    for item in records:
        for column in _CALENDAR_COLUMNS:
            if column not in item:
                raise AdapterError(CODE_ADAPTER_PARSE_FAILED, f"交易日历归档记录缺少列: {column}")

    rows: list[TradingCalendarEntry] = []
    seen: set[tuple[str, str, date]] = set()
    for item in records:
        calendar_version = item.get("calendar_version")
        if not isinstance(calendar_version, str) or not calendar_version.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "calendar_version 必须为非空字符串")
        series_id = item.get("series_id")
        if series_id not in allowed_series or series_id not in RULES:
            raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"日历 series_id 未知或未允许: {series_id!r}")
        calendar_date = _parse_iso_date(item.get("calendar_date"))
        coverage_start = _parse_iso_date(item.get("coverage_start"))
        coverage_end = _parse_iso_date(item.get("coverage_end"))
        if not (coverage_start <= calendar_date <= coverage_end):
            raise AdapterError(
                CODE_ADAPTER_VALUE_INVALID,
                f"calendar_date={calendar_date} 不在覆盖窗 {coverage_start}..{coverage_end} 内",
            )
        expected_value = _parse_bool_cell(item.get("expected_value"), source_kind=shape)
        basis = item.get("basis")
        if not isinstance(basis, str) or not basis.strip():
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "basis 必须为非空字符串")
        if require_verifiable:
            lowered = basis.strip().lower()
            if lowered in _GENERIC_CAL_BASIS or "synthetic" in lowered or "fixture" in lowered:
                raise AdapterError(CODE_ADAPTER_BASIS_MISMATCH, f"require_verifiable 拒收占位 basis: {basis!r}")
        key = (calendar_version, series_id, calendar_date)
        if key in seen:
            raise AdapterError(CODE_ADAPTER_DUPLICATE_RECORD, f"重复的日历键: {key}")
        seen.add(key)
        entry = TradingCalendarEntry(
            calendar_version=calendar_version,
            series_id=series_id,
            calendar_date=calendar_date,
            expected_value=expected_value,
            basis=basis,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
        )
        rows.append(_gate_or_invalid(entry, check_calendar_row))
    rows.sort(key=lambda r: (r.calendar_version, r.series_id, r.calendar_date))
    return tuple(rows)


# --------------------------------------------------------------------------- #
# 标准 Parquet 批次发布封装
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FxPublishedBatches:
    """三个 Canonical 批次（release → calendar → fx）的发布回执。"""

    release_manifest: ParquetManifest
    calendar_manifest: ParquetManifest
    fx_manifest: ParquetManifest
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def publish_fx_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    calendar_entries: Sequence[TradingCalendarEntry],
    fx_rows: Sequence[FxPriceMonthEnd],
    published_at: datetime,
    schema_version: str = "v1",
) -> FxPublishedBatches:
    """按固定顺序（core.release → ref.trading_calendar → fx.price_month_end）原子发布。"""
    if not isinstance(batch_prefix, str) or not _BATCH_PREFIX_RE.match(batch_prefix) or batch_prefix.startswith(".staging-"):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"batch_prefix 非法: {batch_prefix!r}")
    if (
        not isinstance(published_at, datetime)
        or published_at.tzinfo is None
        or published_at.tzinfo.utcoffset(published_at) is None
    ):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "published_at 必须为带时区 datetime")
    if not isinstance(releases, Sequence) or isinstance(releases, (str, bytes)) or not releases:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "releases 必须为非空序列")
    if not isinstance(calendar_entries, Sequence) or isinstance(calendar_entries, (str, bytes)) or not calendar_entries:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "calendar_entries 必须为非空序列")
    if not isinstance(fx_rows, Sequence) or isinstance(fx_rows, (str, bytes)) or not fx_rows:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "fx_rows 必须为非空序列")

    out = Path(out_dir)
    releases_sorted = sorted(releases, key=lambda row: row.business_key())
    calendar_sorted = sorted(calendar_entries, key=lambda row: row.business_key())
    fx_sorted = sorted(fx_rows, key=lambda row: row.business_key())

    release_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-release",
            dataset="core.release",
            object_name="core.release",
            schema_version=schema_version,
            rows=releases_sorted,
            published_at=published_at,
        ),
        out,
    )
    calendar_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-calendar",
            dataset="ref.trading_calendar",
            object_name="ref.trading_calendar",
            schema_version=schema_version,
            rows=calendar_sorted,
            published_at=published_at,
        ),
        out,
    )
    fx_manifest = publish_parquet_batch(
        BatchSpec(
            batch_id=f"{batch_prefix}-fx",
            dataset="fx.price_month_end",
            object_name="fx.price_month_end",
            schema_version=schema_version,
            rows=fx_sorted,
            published_at=published_at,
        ),
        out,
        release_batches=(release_manifest.path,),
    )
    return FxPublishedBatches(
        release_manifest=release_manifest,
        calendar_manifest=calendar_manifest,
        fx_manifest=fx_manifest,
        batch_dirs=(release_manifest.path, calendar_manifest.path, fx_manifest.path),
        out_dir=out,
    )


__all__ = [
    "FxPublishedBatches",
    "parse_cfets_index_announcement",
    "parse_fx_bilateral_archive",
    "parse_trading_calendar_archive",
    "publish_fx_archive_batches",
]
