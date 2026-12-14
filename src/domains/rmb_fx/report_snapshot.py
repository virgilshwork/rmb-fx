"""report.snapshot 报告层：四域同截面总装、确定性冻结、原子落盘与离线回放。

边界
- 只消费已加载的隔离视图（FxStore / SafeStore / YieldSpreadStore / ViewStore），
  不扫目录、不自动发现批次、不回写 Canonical、不联网、不接渲染器。
- 报告层对象与 Canonical 事实表目录完全分离，按不可变版本路径落盘。
- Fail-Closed：任一必选区非 ok 即整份 blocked，绝不输出残缺结论或替代值。
- snapshot.json 不含墙钟时刻（generated_at 只在 pointer.json），保证同一输入反复总装
  得到逐字节相同的 manifest_sha256。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import uuid

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Sequence

from src.domains.rmb_fx.contracts import Layer, ReportSnapshot
from src.domains.rmb_fx.fx_monthly import (
    CFETS, USDCNH, USDCNY, CODE_FLASH_BLOCKED, FxStore,
)
from src.domains.rmb_fx.gates import GateError, check_as_of_order, check_object_layer
from src.domains.rmb_fx.monthly import (
    STATE_MISSING, STATE_SUPPRESSED, STATE_VALUE, STATE_WITHDRAWN, MonthlyError,
    MonthlyReport, TZ, month_window,
)
from src.domains.rmb_fx.safe_view import CROSSBORDER, CONVERSION, SAFE_OBJECTS, SafeStore
from src.domains.rmb_fx.view import BatchRef, ViewStore, ViewError
from src.domains.rmb_fx.yield_spread import (
    CN10Y, CN10Y_CALENDAR_VERSION, US10Y, US10Y_CALENDAR_VERSION, YieldSpreadStore,
)

SNAPSHOT_OBJECT = "report.snapshot"
SNAPSHOT_SCHEMA_VERSION = "v1"
POINTER_NAME = "pointer.json"
SNAPSHOT_NAME = "snapshot.json"
STAGING_PREFIX = ".staging-"

STATUS_READY = "ready"
STATUS_BLOCKED = "blocked"

DEFAULT_FX_SERIES: tuple[str, ...] = (USDCNY, USDCNH, CFETS)

CODE_REPORT_MONTH_INVALID = "REPORT_MONTH_INVALID"
CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"
CODE_AS_OF_NAIVE = "AS_OF_NAIVE"
CODE_GENERATED_AT_NAIVE = "GENERATED_AT_NAIVE"
CODE_AS_OF_AFTER_GENERATED = "AS_OF_AFTER_GENERATED"
CODE_REPORT_KIND_INVALID = "REPORT_KIND_INVALID"
CODE_RULES_VERSION_INVALID = "RULES_VERSION_INVALID"
CODE_REPORT_VERSION_INVALID = "REPORT_VERSION_INVALID"
CODE_SPEC_INVALID = "SPEC_INVALID"
CODE_INPUT_BATCH_CONFLICT = "INPUT_BATCH_CONFLICT"
CODE_SNAPSHOT_NON_FINITE = "SNAPSHOT_NON_FINITE"
CODE_SNAPSHOT_BLOCKED = "SNAPSHOT_BLOCKED"
CODE_LAYER_MISMATCH = "LAYER_MISMATCH"
CODE_SNAPSHOT_ALREADY_EXISTS = "SNAPSHOT_ALREADY_EXISTS"
CODE_SNAPSHOT_NOT_COMMITTED = "SNAPSHOT_NOT_COMMITTED"
CODE_SYMLINK_ESCAPE = "SYMLINK_ESCAPE"
CODE_POINTER_MISSING = "POINTER_MISSING"
CODE_POINTER_INVALID = "POINTER_INVALID"
CODE_SNAPSHOT_FILE_MISSING = "SNAPSHOT_FILE_MISSING"
CODE_SNAPSHOT_INVALID = "SNAPSHOT_INVALID"
CODE_SNAPSHOT_HASH_MISMATCH = "SNAPSHOT_HASH_MISMATCH"

CODE_MACRO_OBSERVATION_MISSING = "MACRO_OBSERVATION_MISSING"
CODE_MACRO_OBSERVATION_WITHDRAWN = "MACRO_OBSERVATION_WITHDRAWN"
CODE_MACRO_OBSERVATION_SUPPRESSED = "MACRO_OBSERVATION_SUPPRESSED"
CODE_MACRO_OBSERVATION_INVALID = "MACRO_OBSERVATION_INVALID"

_MACRO_BLOCKER_CODES = {
    STATE_MISSING: CODE_MACRO_OBSERVATION_MISSING,
    STATE_WITHDRAWN: CODE_MACRO_OBSERVATION_WITHDRAWN,
    STATE_SUPPRESSED: CODE_MACRO_OBSERVATION_SUPPRESSED,
}

_REPORT_KIND_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_POINTER_KEYS = (
    "schema_version", "object_name", "layer", "report_month", "report_kind",
    "report_version", "as_of", "generated_at", "rules_version", "manifest_uri",
    "manifest_sha256", "inputs", "snapshot_status", "ready_for_render",
)


@dataclass(frozen=True)
class SafeMetricSpec:
    """SAFE 指标规格：一条 (对象, 项目, 口径, 币种) 组合。"""

    key: str
    object_name: str
    item: str
    scope: str
    currency: str


DEFAULT_SAFE_SPECS: tuple[SafeMetricSpec, ...] = (
    SafeMetricSpec(key="fx_conversion_all_cny", object_name=CONVERSION,
                   item="total", scope="all", currency="CNY"),
    SafeMetricSpec(key="crossborder_customer_cny", object_name=CROSSBORDER,
                   item="total", scope="customer", currency="CNY"),
)


@dataclass(frozen=True)
class YieldSpreadSpec:
    """中美 10Y 利差序列与日历版本。"""

    cn_series: str = CN10Y
    us_series: str = US10Y
    cn_calendar_version: str = CN10Y_CALENDAR_VERSION
    us_calendar_version: str = US10Y_CALENDAR_VERSION


DEFAULT_YIELD_SPEC = YieldSpreadSpec()


@dataclass(frozen=True)
class BuiltSnapshot:
    snapshot: ReportSnapshot
    payload: dict[str, Any]
    payload_bytes: bytes
    snapshot_status: str
    ready_for_render: bool
    blockers: tuple[dict[str, str], ...]
    summary: dict[str, Any] | None


@dataclass(frozen=True)
class WrittenSnapshot:
    snapshot: ReportSnapshot
    snapshot_dir: Path
    pointer_path: Path
    snapshot_path: Path
    manifest_sha256: str
    snapshot_status: str
    ready_for_render: bool


@dataclass(frozen=True)
class LoadedSnapshot:
    snapshot: ReportSnapshot
    payload: dict[str, Any]
    snapshot_dir: Path
    pointer_path: Path
    snapshot_path: Path
    snapshot_status: str
    ready_for_render: bool
    blockers: tuple[dict[str, str], ...]
    summary: dict[str, Any] | None


__all__ = [
    "SNAPSHOT_OBJECT", "SNAPSHOT_SCHEMA_VERSION", "POINTER_NAME", "SNAPSHOT_NAME",
    "STAGING_PREFIX", "STATUS_READY", "STATUS_BLOCKED", "DEFAULT_FX_SERIES",
    "CODE_REPORT_MONTH_INVALID", "CODE_BASE_MONTH_INVALID", "CODE_AS_OF_NAIVE",
    "CODE_GENERATED_AT_NAIVE", "CODE_AS_OF_AFTER_GENERATED", "CODE_REPORT_KIND_INVALID",
    "CODE_RULES_VERSION_INVALID", "CODE_REPORT_VERSION_INVALID", "CODE_SPEC_INVALID",
    "CODE_INPUT_BATCH_CONFLICT", "CODE_SNAPSHOT_NON_FINITE", "CODE_SNAPSHOT_BLOCKED",
    "CODE_LAYER_MISMATCH", "CODE_SNAPSHOT_ALREADY_EXISTS", "CODE_SNAPSHOT_NOT_COMMITTED",
    "CODE_SYMLINK_ESCAPE", "CODE_POINTER_MISSING", "CODE_POINTER_INVALID",
    "CODE_SNAPSHOT_FILE_MISSING", "CODE_SNAPSHOT_INVALID", "CODE_SNAPSHOT_HASH_MISMATCH",
    "CODE_MACRO_OBSERVATION_MISSING", "CODE_MACRO_OBSERVATION_WITHDRAWN",
    "CODE_MACRO_OBSERVATION_SUPPRESSED", "CODE_MACRO_OBSERVATION_INVALID",
    "SafeMetricSpec", "DEFAULT_SAFE_SPECS", "YieldSpreadSpec", "DEFAULT_YIELD_SPEC",
    "BuiltSnapshot", "WrittenSnapshot", "LoadedSnapshot",
    "verify_report_layer", "canonical_json_bytes",
    "build_report_snapshot", "write_report_snapshot", "load_report_snapshot",
]


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _aware(moment: datetime, code: str, label: str) -> datetime:
    if not isinstance(moment, datetime):
        raise ViewError(code, f"{label} 必须是 datetime")
    if moment.tzinfo is None or moment.tzinfo.utcoffset(moment) is None:
        raise ViewError(code, f"{label} 必须带时区")
    return moment


def _map_gate(exc: GateError) -> ViewError:
    code = CODE_GENERATED_AT_NAIVE if exc.code == "NAIVE_DATETIME" else exc.code
    return ViewError(code, exc.message)


def verify_report_layer(obj: object) -> None:
    """确认对象属报告层；Canonical 对象不得混入。"""
    try:
        check_object_layer(obj, Layer.REPORT)
    except GateError as exc:
        raise _map_gate(exc) from exc


def _normalize_json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _normalize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize_json_value(v) for v in value]
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ViewError(CODE_SNAPSHOT_NON_FINITE, f"载荷含非有限浮点 {value!r}")
        return 0.0 if value == 0.0 else float(value)
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise ViewError(CODE_SNAPSHOT_INVALID, f"载荷含不可序列化类型 {type(value)!r}")


def canonical_json_bytes(payload: Any) -> bytes:
    """确定性 UTF-8 JSON：键排序、紧凑分隔符、拒绝 NaN/Inf。"""
    return json.dumps(
        _normalize_json_value(payload),
        sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ref_code(ref: BatchRef) -> str:
    return f"{ref.dataset}/{ref.batch_id}@{ref.manifest_sha256}"


def _collect_input_batches(stores: Sequence[object]) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    hashes: dict[tuple[str, str], str] = {}
    for store in stores:
        if store is None:
            continue
        for ref in getattr(store, "registry", ()) or ():
            key = (ref.dataset, ref.batch_id)
            seen = hashes.get(key)
            if seen is not None and seen != ref.manifest_sha256:
                raise ViewError(
                    CODE_INPUT_BATCH_CONFLICT,
                    f"{ref.dataset}/{ref.batch_id} 在不同 store 的清单哈希不一致"
                    f"（{seen} vs {ref.manifest_sha256}）",
                )
            hashes[key] = ref.manifest_sha256
    refs = [
        BatchRef(dataset=ds, batch_id=bid, manifest_sha256=sha)
        for (ds, bid), sha in hashes.items()
    ]
    refs.sort(key=_ref_code)
    inputs = tuple(_ref_code(r) for r in refs)
    structured = [
        {"dataset": r.dataset, "batch_id": r.batch_id, "manifest_sha256": r.manifest_sha256}
        for r in refs
    ]
    return inputs, structured


def _blocker(section: str, key: str, code: str | None, detail: str | None) -> dict[str, str]:
    return {
        "section": section,
        "key": key,
        "code": str(code or "UNKNOWN"),
        "detail": str(detail or ""),
    }


def _sort_blockers(blockers: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(blockers, key=lambda b: (b["section"], b["key"], b["code"], b["detail"]))


# --------------------------------------------------------------------------- #
# 四域采集
# --------------------------------------------------------------------------- #
def _collect_fx(fx_store: FxStore, fx_series: Sequence[str], curr_start: date,
                base_start: date, cutoff: datetime) -> tuple[dict[str, Any], list[dict[str, str]]]:
    result = fx_store.flash_report(
        list(fx_series), curr_start, base_month=base_start, as_of=cutoff,
        raise_on_block=False,
    )
    provenance = result.get("provenance") or {}
    for name in ("synthetic_fixture", "verifiable_source"):
        entries = provenance.get(name)
        if isinstance(entries, list):
            provenance[name] = sorted(
                entries, key=lambda e: (str(e.get("series_id")), str(e.get("month")))
            )
    result["provenance"] = provenance

    blockers: list[dict[str, str]] = []
    if result.get("flash_status") != STATUS_READY:
        raw = result.get("blockers") or []
        for item in raw:
            blockers.append(_blocker(
                "fx", str(item.get("series_id") or "fx"),
                item.get("code") or CODE_FLASH_BLOCKED, item.get("detail"),
            ))
        if not raw:
            blockers.append(_blocker(
                "fx", "fx", CODE_FLASH_BLOCKED, "flash 结论未就绪且未给出阻断明细",
            ))
    for sid, item in (result.get("items") or {}).items():
        if item.get("mom_status") != "ok" and not any(b["key"] == sid for b in blockers):
            blockers.append(_blocker(
                "fx", sid, item.get("blocker_code") or CODE_FLASH_BLOCKED,
                item.get("blocker_detail"),
            ))
    return result, blockers


def _collect_safe(safe_store: SafeStore, safe_specs: Sequence[SafeMetricSpec],
                  curr_start: date, base_start: date,
                  cutoff: datetime) -> tuple[dict[str, Any], list[dict[str, str]]]:
    metrics: dict[str, Any] = {}
    blockers: list[dict[str, str]] = []
    for spec in safe_specs:
        entry: dict[str, Any] = {
            "spec": {
                "key": spec.key, "object_name": spec.object_name, "item": spec.item,
                "scope": spec.scope, "currency": spec.currency,
            }
        }
        try:
            net_res = safe_store.monthly_net(
                spec.object_name, curr_start, item=spec.item, scope=spec.scope,
                currency=spec.currency, as_of=cutoff, strict=False,
            )
            change_res = safe_store.compute_net_change(
                spec.object_name, curr_start, item=spec.item, scope=spec.scope,
                currency=spec.currency, base_month=base_start, as_of=cutoff, strict=False,
            )
        except ViewError as exc:
            if exc.code != "SAFE_AVAILABLE_AT_AMBIGUOUS":
                raise
            entry["monthly_net"] = {"net_status": STATUS_BLOCKED, "blocker_code": exc.code,
                                    "blocker_detail": exc.message}
            entry["net_change"] = {"change_status": STATUS_BLOCKED, "blocker_code": exc.code,
                                   "blocker_detail": exc.message}
            metrics[spec.key] = entry
            blockers.append(_blocker("safe", spec.key, exc.code, exc.message))
            continue

        entry["monthly_net"] = net_res
        entry["net_change"] = change_res
        metrics[spec.key] = entry

        net_ok = net_res.get("net_status") == "ok"
        change_ok = change_res.get("change_status") == "ok"
        if not net_ok:
            blockers.append(_blocker(
                "safe", spec.key, net_res.get("blocker_code"), net_res.get("blocker_detail"),
            ))
        if not change_ok and (
            net_ok or change_res.get("blocker_code") != net_res.get("blocker_code")
        ):
            blockers.append(_blocker(
                "safe", spec.key, change_res.get("blocker_code"),
                change_res.get("blocker_detail"),
            ))

    status = "ok" if not blockers else STATUS_BLOCKED
    return {"status": status, "metrics": metrics}, blockers


def _collect_yield(yield_store: YieldSpreadStore, spec: YieldSpreadSpec, curr_start: date,
                   base_start: date, cutoff: datetime
                   ) -> tuple[dict[str, Any], list[dict[str, str]]]:
    kwargs = {
        "cn_series": spec.cn_series, "us_series": spec.us_series,
        "cn_calendar_version": spec.cn_calendar_version,
        "us_calendar_version": spec.us_calendar_version,
    }
    spread_res = yield_store.monthly_spread(
        curr_start, as_of=cutoff, strict=False, **kwargs
    )
    change_res = yield_store.compute_spread_change(
        curr_start, base_month=base_start, as_of=cutoff, strict=False, **kwargs
    )
    section = {
        "status": "ok",
        "spec": dict(kwargs),
        "monthly_spread": spread_res,
        "spread_change": change_res,
    }
    blockers: list[dict[str, str]] = []
    key = "cn_us_10y"
    spread_ok = spread_res.get("spread_status") == "ok"
    change_ok = change_res.get("change_status") == "ok"
    if not spread_ok:
        blockers.append(_blocker(
            "yield_spread", key, spread_res.get("blocker_code"), spread_res.get("blocker_detail"),
        ))
    if not change_ok:
        same_code = spread_res.get("blocker_code") == change_res.get("blocker_code")
        if spread_ok or not same_code:
            blockers.append(_blocker(
                "yield_spread", key, change_res.get("blocker_code"),
                change_res.get("blocker_detail"),
            ))
    if blockers:
        section["status"] = STATUS_BLOCKED
    return section, blockers


def _collect_macro(macro_store: ViewStore | None, macro_series: Sequence[str],
                   curr_start: date, cutoff: datetime
                   ) -> tuple[dict[str, Any], list[dict[str, str]]]:
    if not macro_series:
        return {"status": "ok", "series_ids": [], "items": {}}, []
    report = MonthlyReport(macro_store)
    items: dict[str, Any] = {}
    blockers: list[dict[str, str]] = []
    for sid in macro_series:
        try:
            mv = report.get(sid, curr_start, as_of=cutoff)
        except MonthlyError as exc:
            items[sid] = {
                "series_id": sid, "month": curr_start.isoformat(),
                "as_of": cutoff.isoformat(), "state": "ambiguous", "value": None,
                "release_id": None, "available_at": None, "selection_basis": exc.message,
            }
            blockers.append(_blocker("macro", sid, exc.code, exc.message))
            continue
        items[sid] = mv.to_json()
        if mv.state != STATE_VALUE or not (
            isinstance(mv.value, (int, float)) and not isinstance(mv.value, bool)
            and math.isfinite(mv.value)
        ):
            code = _MACRO_BLOCKER_CODES.get(mv.state, CODE_MACRO_OBSERVATION_INVALID)
            blockers.append(_blocker(
                "macro", sid, code,
                f"{sid} 在 {curr_start.isoformat()} 的状态为 {mv.state}，不取值不补零",
            ))
    section = {
        "status": "ok" if not blockers else STATUS_BLOCKED,
        "series_ids": list(macro_series),
        "items": items,
    }
    return section, blockers


# --------------------------------------------------------------------------- #
# 摘要构造
# --------------------------------------------------------------------------- #
def _build_summary(fx: dict, safe: dict, yield_section: dict,
                   macro: dict) -> dict[str, Any]:
    fx_summary: dict[str, Any] = {}
    conclusion = fx.get("conclusion") or {}
    items = fx.get("items") or {}
    for sid, conv in conclusion.items():
        item = items.get(sid) or {}
        fx_summary[sid] = {
            "level": conv.get("level"),
            "level_source": conv.get("level_source"),
            "self_mom_pct": conv.get("self_mom_pct"),
            "self_mom_source": conv.get("self_mom_source"),
            "official_mom_pct": conv.get("official_mom_pct"),
            "official_mom_source": conv.get("official_mom_source"),
            "instrument_kind": item.get("instrument_kind"),
            "quote_direction": item.get("quote_direction"),
            "time_basis": item.get("time_basis"),
            "rmb_appreciation_pct": conv.get("rmb_appreciation_pct"),
            "rmb_appreciation_formula": conv.get("rmb_appreciation_formula"),
            "mom_reconciliation_diff_pp": conv.get("mom_reconciliation_diff_pp"),
        }

    safe_summary: dict[str, Any] = {}
    for key, entry in (safe.get("metrics") or {}).items():
        net_res = entry.get("monthly_net") or {}
        change_res = entry.get("net_change") or {}
        safe_summary[key] = {
            "object_name": entry["spec"]["object_name"],
            "metric_name": net_res.get("metric_name"),
            "group": {
                "item": entry["spec"]["item"], "scope": entry["spec"]["scope"],
                "currency": entry["spec"]["currency"],
            },
            "net_mn": net_res.get("net_mn"),
            "net_source": net_res.get("net_source"),
            "base_net_mn": change_res.get("base_net_mn"),
            "net_change_mn": change_res.get("net_change_mn"),
            "change_source": change_res.get("change_source"),
        }

    spread_res = yield_section.get("monthly_spread") or {}
    change_res = yield_section.get("spread_change") or {}
    yield_summary = {
        "common_observation_date": spread_res.get("common_observation_date"),
        "base_common_observation_date": change_res.get("base_common_observation_date"),
        "cn_yield_pct": spread_res.get("cn_yield_pct"),
        "us_yield_pct": spread_res.get("us_yield_pct"),
        "spread_pct": spread_res.get("spread_pct"),
        "spread_bp": spread_res.get("spread_bp"),
        "base_spread_bp": change_res.get("base_spread_bp"),
        "spread_change_bp": change_res.get("spread_change_bp"),
        "unit": spread_res.get("unit"),
        "input_unit": spread_res.get("input_unit"),
        "spread_formula": spread_res.get("spread_formula"),
        "spread_source": spread_res.get("spread_source"),
        "change_source": change_res.get("change_source"),
    }

    macro_summary: dict[str, Any] = {}
    for sid, item in (macro.get("items") or {}).items():
        macro_summary[sid] = {
            "value": item.get("value"),
            "release_id": item.get("release_id"),
            "available_at": item.get("available_at"),
            "selection_basis": item.get("selection_basis"),
        }

    return {
        "fx": fx_summary, "safe": safe_summary,
        "yield_spread": yield_summary, "macro": macro_summary,
    }


# --------------------------------------------------------------------------- #
# 总装
# --------------------------------------------------------------------------- #
def _validate_month(value: Any, code: str, label: str) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ViewError(code, f"{label} 必须是 date（不能是 datetime）")
    return value


def _validate_specs(fx_series: Sequence[str], safe_specs: Sequence[SafeMetricSpec],
                    macro_series: Sequence[str], macro_store: object) -> tuple[
                        tuple[str, ...], tuple[SafeMetricSpec, ...], tuple[str, ...]]:
    from src.domains.rmb_fx.fx_monthly import RULES

    fx_list: list[str] = []
    for sid in fx_series or ():
        if not isinstance(sid, str) or not sid.strip():
            raise ViewError(CODE_SPEC_INVALID, f"fx_series 含非法序列 {sid!r}")
        if sid not in RULES:
            raise ViewError(CODE_SPEC_INVALID, f"fx_series 含未登记序列 {sid!r}")
        if sid not in fx_list:
            fx_list.append(sid)
    if not fx_list:
        raise ViewError(CODE_SPEC_INVALID, "fx_series 不能为空")

    specs: list[SafeMetricSpec] = []
    keys: set[str] = set()
    for spec in safe_specs or ():
        if not isinstance(spec, SafeMetricSpec):
            raise ViewError(CODE_SPEC_INVALID, f"safe_specs 元素类型非法 {type(spec)!r}")
        if spec.object_name not in SAFE_OBJECTS:
            raise ViewError(CODE_SPEC_INVALID, f"safe_specs 含未登记对象 {spec.object_name!r}")
        for field in ("key", "item", "scope", "currency"):
            text = getattr(spec, field)
            if not isinstance(text, str) or not text.strip():
                raise ViewError(CODE_SPEC_INVALID, f"{spec.key}: {field} 不能为空")
        if spec.key in keys:
            raise ViewError(CODE_SPEC_INVALID, f"safe_specs 的 key 重复：{spec.key}")
        keys.add(spec.key)
        specs.append(spec)
    if not specs:
        raise ViewError(CODE_SPEC_INVALID, "safe_specs 不能为空")

    macro_list: list[str] = []
    for sid in macro_series or ():
        if not isinstance(sid, str) or not sid.strip():
            raise ViewError(CODE_SPEC_INVALID, f"macro_series 含非法序列 {sid!r}")
        if sid not in macro_list:
            macro_list.append(sid)
    if macro_list and macro_store is None:
        raise ViewError(CODE_SPEC_INVALID, "macro_series 非空时必须提供 macro_store")

    return tuple(fx_list), tuple(specs), tuple(macro_list)


def build_report_snapshot(
    *,
    report_month: date,
    report_kind: str,
    report_version: int,
    rules_version: str,
    fx_store: FxStore,
    safe_store: SafeStore,
    yield_store: YieldSpreadStore,
    macro_store: ViewStore | None = None,
    base_month: date | None = None,
    as_of: datetime | None = None,
    generated_at: datetime | None = None,
    fx_series: Sequence[str] = DEFAULT_FX_SERIES,
    safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS,
    yield_spec: YieldSpreadSpec = DEFAULT_YIELD_SPEC,
    macro_series: Sequence[str] = (),
    strict: bool = False,
) -> BuiltSnapshot:
    """四域同截面总装；任一必选区阻断即整份 blocked（Fail-Closed）。"""
    _validate_month(report_month, CODE_REPORT_MONTH_INVALID, "report_month")
    curr_window = month_window(report_month)
    curr_start = curr_window.period_start

    if base_month is not None:
        _validate_month(base_month, CODE_BASE_MONTH_INVALID, "base_month")
        base_start = month_window(base_month).period_start
    else:
        base_start = (curr_start - timedelta(days=1)).replace(day=1)
    if base_start >= curr_start:
        raise ViewError(
            CODE_BASE_MONTH_INVALID,
            f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}",
        )

    cutoff = curr_window.cutoff if as_of is None else as_of
    cutoff_source = "month_window default" if as_of is None else "explicit as_of"
    _aware(cutoff, CODE_AS_OF_NAIVE, "as_of")

    gen_at = datetime.now(TZ) if generated_at is None else generated_at
    if not isinstance(gen_at, datetime):
        raise ViewError(CODE_GENERATED_AT_NAIVE, "generated_at 必须是 datetime")
    try:
        check_as_of_order(cutoff, gen_at)
    except GateError as exc:
        raise _map_gate(exc) from exc

    if not isinstance(report_kind, str) or report_kind != report_kind.strip() \
            or not _REPORT_KIND_RE.match(report_kind or ""):
        raise ViewError(CODE_REPORT_KIND_INVALID, f"report_kind 非法：{report_kind!r}")
    if not isinstance(rules_version, str) or not rules_version.strip():
        raise ViewError(CODE_RULES_VERSION_INVALID, "rules_version 必须为非空字符串")
    if isinstance(report_version, bool) or not isinstance(report_version, int) \
            or report_version < 1:
        raise ViewError(CODE_REPORT_VERSION_INVALID, "report_version 必须为正整数")

    fx_list, specs, macro_list = _validate_specs(
        fx_series, safe_specs, macro_series, macro_store
    )

    fx_section, fx_blockers = _collect_fx(fx_store, fx_list, curr_start, base_start, cutoff)
    safe_section, safe_blockers = _collect_safe(
        safe_store, specs, curr_start, base_start, cutoff
    )
    yield_section, yield_blockers = _collect_yield(
        yield_store, yield_spec, curr_start, base_start, cutoff
    )
    macro_section, macro_blockers = _collect_macro(
        macro_store, macro_list, curr_start, cutoff
    )

    stores: list[object] = [fx_store, safe_store, yield_store]
    if macro_list:
        stores.append(macro_store)
    inputs, input_batches = _collect_input_batches(stores)

    blockers = _sort_blockers(fx_blockers + safe_blockers + yield_blockers + macro_blockers)
    status = STATUS_READY if not blockers else STATUS_BLOCKED
    ready = status == STATUS_READY
    summary = (
        _build_summary(fx_section, safe_section, yield_section, macro_section)
        if ready else None
    )

    payload: dict[str, Any] = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "object_name": SNAPSHOT_OBJECT,
        "report_month": curr_start.isoformat(),
        "base_month": base_start.isoformat(),
        "report_kind": report_kind,
        "report_version": report_version,
        "as_of": cutoff.isoformat(),
        "cutoff_source": cutoff_source,
        "rules_version": rules_version,
        "snapshot_status": status,
        "ready_for_render": ready,
        "input_batches": input_batches,
        "blockers": blockers,
        "sections": {
            "fx": fx_section, "safe": safe_section,
            "yield_spread": yield_section, "macro": macro_section,
        },
        "summary": summary,
    }
    payload_bytes = canonical_json_bytes(payload)
    manifest_sha256 = _sha256(payload_bytes)

    snapshot_ptr = ReportSnapshot(
        report_month=curr_start,
        report_kind=report_kind,
        report_version=report_version,
        as_of=cutoff,
        generated_at=gen_at,
        rules_version=rules_version,
        manifest_uri=SNAPSHOT_NAME,
        manifest_sha256=manifest_sha256,
        inputs=inputs,
    )
    verify_report_layer(snapshot_ptr)

    if blockers and strict:
        listing = "；".join(
            f"{b['section']}/{b['key']}={b['code']}" for b in blockers
        )
        raise ViewError(CODE_SNAPSHOT_BLOCKED, f"快照被阻断：{listing}")

    return BuiltSnapshot(
        snapshot=snapshot_ptr,
        payload=payload,
        payload_bytes=payload_bytes,
        snapshot_status=status,
        ready_for_render=ready,
        blockers=tuple(blockers),
        summary=summary,
    )


# --------------------------------------------------------------------------- #
# 落盘
# --------------------------------------------------------------------------- #
def _pointer_payload(built: BuiltSnapshot) -> dict[str, Any]:
    snap = built.snapshot
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "object_name": SNAPSHOT_OBJECT,
        "layer": Layer.REPORT.value,
        "report_month": snap.report_month.isoformat(),
        "report_kind": snap.report_kind,
        "report_version": snap.report_version,
        "as_of": snap.as_of.isoformat(),
        "generated_at": snap.generated_at.isoformat(),
        "rules_version": snap.rules_version,
        "manifest_uri": SNAPSHOT_NAME,
        "manifest_sha256": snap.manifest_sha256,
        "inputs": list(snap.inputs),
        "snapshot_status": built.snapshot_status,
        "ready_for_render": built.ready_for_render,
    }


def write_report_snapshot(
    built: BuiltSnapshot,
    out_dir: str | Path,
    *,
    allow_blocked: bool = False,
    after_write: Callable[[Path], None] | None = None,
) -> WrittenSnapshot:
    """原子落盘：暂存 → 回读校验 → 原子改名；同版本拒绝覆盖。"""
    if not isinstance(built, BuiltSnapshot):
        raise ViewError(CODE_SNAPSHOT_INVALID, "write_report_snapshot 只接受 BuiltSnapshot")
    snap = built.snapshot
    verify_report_layer(snap)
    try:
        check_as_of_order(snap.as_of, snap.generated_at)
    except GateError as exc:
        raise _map_gate(exc) from exc
    if not isinstance(snap.report_kind, str) or not _REPORT_KIND_RE.match(snap.report_kind):
        raise ViewError(CODE_REPORT_KIND_INVALID, f"report_kind 非法：{snap.report_kind!r}")
    if _sha256(built.payload_bytes) != snap.manifest_sha256:
        raise ViewError(CODE_SNAPSHOT_HASH_MISMATCH, "payload_bytes 与指针哈希不一致")
    if not built.ready_for_render and not allow_blocked:
        raise ViewError(
            CODE_SNAPSHOT_BLOCKED,
            "默认拒绝落盘阻断快照；如确需审计留痕请显式传 allow_blocked=True",
        )

    root = Path(out_dir) / SNAPSHOT_OBJECT / snap.report_kind
    final_dir = root / f"{snap.report_month:%Y-%m}" / f"v{snap.report_version}"
    if final_dir.exists() or final_dir.is_symlink():
        raise ViewError(
            CODE_SNAPSHOT_ALREADY_EXISTS,
            f"{final_dir}: 版本目录已存在，报告层不可变，拒绝覆盖",
        )

    final_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = final_dir.parent / f"{STAGING_PREFIX}{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        (staging / SNAPSHOT_NAME).write_bytes(built.payload_bytes)
        if _sha256((staging / SNAPSHOT_NAME).read_bytes()) != snap.manifest_sha256:
            raise ViewError(CODE_SNAPSHOT_HASH_MISMATCH, "写后回读哈希不一致")
        pointer_bytes = canonical_json_bytes(_pointer_payload(built))
        (staging / POINTER_NAME).write_bytes(pointer_bytes)
        reread = json.loads((staging / POINTER_NAME).read_text(encoding="utf-8"))
        if reread.get("manifest_sha256") != snap.manifest_sha256:
            raise ViewError(CODE_SNAPSHOT_HASH_MISMATCH, "pointer 回读哈希不一致")
        if after_write is not None:
            after_write(staging)
        if final_dir.exists() or final_dir.is_symlink():
            raise ViewError(
                CODE_SNAPSHOT_ALREADY_EXISTS,
                f"{final_dir}: 版本目录已存在，报告层不可变，拒绝覆盖",
            )
        try:
            os.replace(staging, final_dir)
        except OSError as exc:
            if final_dir.exists() or final_dir.is_symlink():
                raise ViewError(
                    CODE_SNAPSHOT_ALREADY_EXISTS,
                    f"{final_dir}: 版本目录已存在，报告层不可变，拒绝覆盖",
                ) from exc
            raise
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return WrittenSnapshot(
        snapshot=snap,
        snapshot_dir=final_dir,
        pointer_path=final_dir / POINTER_NAME,
        snapshot_path=final_dir / SNAPSHOT_NAME,
        manifest_sha256=snap.manifest_sha256,
        snapshot_status=built.snapshot_status,
        ready_for_render=built.ready_for_render,
    )


# --------------------------------------------------------------------------- #
# 回放
# --------------------------------------------------------------------------- #
def _pointer_invalid(detail: str) -> ViewError:
    return ViewError(CODE_POINTER_INVALID, detail)


def _parse_pointer(pointer: Any) -> dict[str, Any]:
    if not isinstance(pointer, dict):
        raise _pointer_invalid("pointer.json 顶层必须是对象")
    missing = [k for k in _POINTER_KEYS if k not in pointer]
    if missing:
        raise _pointer_invalid(f"pointer.json 缺必填键：{missing}")
    if pointer["schema_version"] != SNAPSHOT_SCHEMA_VERSION:
        raise _pointer_invalid(f"schema_version 非法：{pointer['schema_version']!r}")
    for key in ("object_name", "layer"):
        if not isinstance(pointer[key], str) or not pointer[key].strip():
            raise _pointer_invalid(f"{key} 必须为非空字符串")
    try:
        report_month = date.fromisoformat(str(pointer["report_month"]))
    except ValueError as exc:
        raise _pointer_invalid(f"report_month 非法：{pointer['report_month']!r}") from exc
    if report_month.day != 1:
        raise _pointer_invalid("report_month 必须为自然月月初")
    kind = pointer["report_kind"]
    if not isinstance(kind, str) or not _REPORT_KIND_RE.match(kind) \
            or kind != kind.strip():
        raise _pointer_invalid(f"report_kind 非法：{kind!r}")
    version = pointer["report_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise _pointer_invalid("report_version 必须为正整数")
    moments: dict[str, datetime] = {}
    for key in ("as_of", "generated_at"):
        raw = pointer[key]
        if not isinstance(raw, str):
            raise _pointer_invalid(f"{key} 必须为 ISO-8601 字符串")
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise _pointer_invalid(f"{key} 非法：{raw!r}") from exc
        if moment.tzinfo is None or moment.tzinfo.utcoffset(moment) is None:
            raise _pointer_invalid(f"{key} 必须带时区")
        moments[key] = moment
    if not isinstance(pointer["rules_version"], str) or not pointer["rules_version"].strip():
        raise _pointer_invalid("rules_version 必须为非空字符串")
    uri = pointer["manifest_uri"]
    if not isinstance(uri, str) or not uri:
        raise _pointer_invalid("manifest_uri 必须为非空字符串")
    if "/" in uri or "\\" in uri or uri in (".", "..") or Path(uri).name != uri:
        raise ViewError(CODE_SYMLINK_ESCAPE, f"manifest_uri 不得含路径段：{uri!r}")
    if uri != SNAPSHOT_NAME:
        raise _pointer_invalid(f"manifest_uri 必须为 {SNAPSHOT_NAME}")
    if not isinstance(pointer["manifest_sha256"], str) \
            or not _SHA256_RE.match(pointer["manifest_sha256"]):
        raise _pointer_invalid("manifest_sha256 必须为 64 位小写 hex")
    inputs = pointer["inputs"]
    if not isinstance(inputs, list) or any(
        not isinstance(x, str) or not x for x in inputs
    ):
        raise _pointer_invalid("inputs 必须为非空字符串列表")
    status = pointer["snapshot_status"]
    if status not in (STATUS_READY, STATUS_BLOCKED):
        raise _pointer_invalid(f"snapshot_status 非法：{status!r}")
    ready = pointer["ready_for_render"]
    if not isinstance(ready, bool) or ready != (status == STATUS_READY):
        raise _pointer_invalid("ready_for_render 与 snapshot_status 矛盾")
    pointer = {**pointer, "as_of_dt": moments["as_of"],
               "generated_at_dt": moments["generated_at"],
               "report_month_date": report_month}
    return pointer


def _assert_inside(path: Path, resolved_dir: Path, label: str) -> Path:
    if path.is_symlink():
        target = path.resolve()
        if target.parent != resolved_dir:
            raise ViewError(
                CODE_SYMLINK_ESCAPE, f"{label} 经符号链接指向快照目录之外：{target}"
            )
        return target
    return path


def load_report_snapshot(snapshot_dir: str | Path) -> LoadedSnapshot:
    """离线只读回放：6 阶段校验，任一阶段失败即刻拒读。"""
    base = Path(snapshot_dir)

    # 阶段 1 · staging 拒读
    if any(part.startswith(STAGING_PREFIX) for part in base.parts):
        raise ViewError(CODE_SNAPSHOT_NOT_COMMITTED, f"{base}: 暂存目录尚未提交")
    try:
        resolved_dir = base.resolve()
    except (OSError, RuntimeError) as exc:
        raise ViewError(CODE_SYMLINK_ESCAPE, f"{base}: 路径解析失败（疑似符号链接循环）") from exc
    if any(part.startswith(STAGING_PREFIX) for part in resolved_dir.parts):
        raise ViewError(CODE_SNAPSHOT_NOT_COMMITTED, f"{base}: 解析后的路径仍在暂存目录内")

    # 阶段 2 · 符号链接外逃
    if base.is_symlink():
        raise ViewError(CODE_SYMLINK_ESCAPE, f"{base}: 已提交版本目录不得为符号链接")
    if not resolved_dir.is_dir():
        raise ViewError(CODE_POINTER_MISSING, f"{base}: 快照目录不存在")
    pointer_path = base / POINTER_NAME
    snapshot_path = base / SNAPSHOT_NAME
    resolved_pointer = _assert_inside(pointer_path, resolved_dir, POINTER_NAME)
    resolved_snapshot = _assert_inside(snapshot_path, resolved_dir, SNAPSHOT_NAME)
    if not resolved_pointer.exists() or not resolved_pointer.is_file():
        raise ViewError(CODE_POINTER_MISSING, f"{pointer_path}: pointer.json 不存在")

    # 阶段 3 · pointer 结构与类型
    try:
        pointer = json.loads(resolved_pointer.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise _pointer_invalid(f"{pointer_path}: 读取或解析失败（{exc}）") from exc
    pointer = _parse_pointer(pointer)

    # 阶段 4 · as_of <= generated_at
    try:
        check_as_of_order(pointer["as_of_dt"], pointer["generated_at_dt"])
    except GateError as exc:
        raise _map_gate(exc) from exc

    # 阶段 5 · Layer.REPORT 核验
    if pointer["layer"] != Layer.REPORT.value or pointer["object_name"] != SNAPSHOT_OBJECT:
        raise ViewError(
            CODE_LAYER_MISMATCH,
            f"{pointer_path}: layer={pointer['layer']!r}/object_name={pointer['object_name']!r} "
            f"不属于报告层",
        )
    snapshot_ptr = ReportSnapshot(
        report_month=pointer["report_month_date"],
        report_kind=pointer["report_kind"],
        report_version=pointer["report_version"],
        as_of=pointer["as_of_dt"],
        generated_at=pointer["generated_at_dt"],
        rules_version=pointer["rules_version"],
        manifest_uri=pointer["manifest_uri"],
        manifest_sha256=pointer["manifest_sha256"],
        inputs=tuple(pointer["inputs"]),
    )
    verify_report_layer(snapshot_ptr)

    # 阶段 6 · SHA-256 与载荷一致性
    if not resolved_snapshot.exists() or not resolved_snapshot.is_file():
        raise ViewError(CODE_SNAPSHOT_FILE_MISSING, f"{snapshot_path}: snapshot.json 不存在")
    raw_bytes = resolved_snapshot.read_bytes()
    actual_sha = _sha256(raw_bytes)
    if actual_sha != snapshot_ptr.manifest_sha256:
        raise ViewError(
            CODE_SNAPSHOT_HASH_MISMATCH,
            f"{snapshot_path}: 重算哈希 {actual_sha} 与 pointer 记录 "
            f"{snapshot_ptr.manifest_sha256} 不一致（内容被篡改）",
        )
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ViewError(CODE_SNAPSHOT_INVALID, f"{snapshot_path}: 载荷解析失败（{exc}）") from exc
    if not isinstance(payload, dict):
        raise ViewError(CODE_SNAPSHOT_INVALID, "snapshot.json 顶层必须是对象")

    if payload.get("object_name") != SNAPSHOT_OBJECT \
            or payload.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷身份与报告层契约不一致")
    for key in ("report_month", "report_kind", "report_version", "as_of", "rules_version"):
        expected = pointer[key] if key != "report_month" else pointer["report_month"]
        if payload.get(key) != expected:
            raise ViewError(
                CODE_SNAPSHOT_INVALID, f"载荷 {key}={payload.get(key)!r} 与 pointer {expected!r} 不一致"
            )
    if payload.get("snapshot_status") != pointer["snapshot_status"] \
            or payload.get("ready_for_render") is not pointer["ready_for_render"]:
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷状态与 pointer 不一致")
    structured = payload.get("input_batches")
    if not isinstance(structured, list):
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷 input_batches 必须为列表")
    encoded = [
        f"{entry.get('dataset')}/{entry.get('batch_id')}@{entry.get('manifest_sha256')}"
        for entry in structured if isinstance(entry, dict)
    ]
    if encoded != pointer["inputs"]:
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷 input_batches 与 pointer inputs 不一致")
    blockers = payload.get("blockers")
    if not isinstance(blockers, list):
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷 blockers 必须为列表")
    summary = payload.get("summary")
    if pointer["snapshot_status"] == STATUS_BLOCKED:
        if summary is not None or not blockers:
            raise ViewError(CODE_SNAPSHOT_INVALID, "阻断快照必须 summary=None 且 blockers 非空")
    else:
        if not isinstance(summary, dict) or blockers:
            raise ViewError(CODE_SNAPSHOT_INVALID, "就绪快照必须 summary 为字典且 blockers 为空")

    return LoadedSnapshot(
        snapshot=snapshot_ptr,
        payload=payload,
        snapshot_dir=resolved_dir,
        pointer_path=resolved_pointer,
        snapshot_path=resolved_snapshot,
        snapshot_status=pointer["snapshot_status"],
        ready_for_render=pointer["ready_for_render"],
        blockers=tuple(blockers),
        summary=summary,
    )
