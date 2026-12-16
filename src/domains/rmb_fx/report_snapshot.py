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
from types import MappingProxyType
from typing import Any, Callable, Mapping, Sequence

from src.domains.rmb_fx.contracts import Layer, ReportSnapshot
from src.domains.rmb_fx.fx_monthly import (
    CFETS, USDCNH, USDCNY, CODE_FLASH_BLOCKED, FxStore,
)
from src.domains.rmb_fx.gates import GateError, check_as_of_order, check_object_layer
from src.domains.rmb_fx.policy_events import (
    CODE_POLICY_EVENTS_HASH_MISMATCH as _PE_CODE_HASH_MISMATCH,
    PolicyEventsError,
    PolicyEventsManifest,
    parse_policy_events_dict,
)
from src.domains.rmb_fx.monthly import (
    COMBINED_PERIOD_LABEL, STATE_MISSING, STATE_SUPPRESSED, STATE_VALUE, STATE_WITHDRAWN, MonthlyError,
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
CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"
CODE_POLICY_EVENTS_MONTH_MISMATCH = "POLICY_EVENTS_MONTH_MISMATCH"
CODE_POLICY_EVENTS_HASH_MISMATCH = "POLICY_EVENTS_HASH_MISMATCH"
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

# --------------------------------------------------------------------------- #
# 固定 v1 分级发布门禁（冻结常量；禁止任何运行期开关改变发刊硬条件）
# --------------------------------------------------------------------------- #
KIND_FLASH = "flash"
KIND_OFFICIAL = "official"
KIND_CORRECTION_NOTICE = "correction_notice"
ALLOWED_REPORT_KINDS: tuple[str, ...] = (KIND_FLASH, KIND_OFFICIAL, KIND_CORRECTION_NOTICE)

STATUS_ADVISORY = "advisory"
STATUS_SKIPPED = "skipped"
STATUS_OMITTED = "omitted"

CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED = "SAFE_CUSTOMER_CONVERSION_REQUIRED"
CODE_YIELD_STORE_OMITTED = "YIELD_STORE_OMITTED"
CODE_CORRECTION_INVALID = "CORRECTION_INVALID"
CODE_CORRECTION_TARGET_INVALID = "CORRECTION_TARGET_INVALID"
CODE_CORRECTION_TARGET_MISMATCH = "CORRECTION_TARGET_MISMATCH"
CODE_INPUT_BATCH_MISSING = "INPUT_BATCH_MISSING"
CODE_INPUT_BATCH_HASH_MISMATCH = "INPUT_BATCH_HASH_MISMATCH"
CODE_INPUT_BATCH_IDENTITY_MISMATCH = "INPUT_BATCH_IDENTITY_MISMATCH"
CODE_INPUT_BATCH_INVALID = "INPUT_BATCH_INVALID"

MANIFEST_NAME_LOCAL = "manifest.json"

CORRECTION_REASON_CODES: tuple[str, ...] = (
    "DATA_WITHDRAWN",
    "DATA_REVISED",
    "CALENDAR_CORRECTED",
    "METHODOLOGY_CORRECTED",
    "ERRATA",
)

CORRECTION_AFFECTED_SECTIONS: tuple[str, ...] = (
    "fx",
    "safe",
    "yield_spread",
    "macro",
    "summary",
)

#: 发刊可选域中「缺数/未公布/撤回/屏蔽」类码 → advisories（不阻断发刊）。
#: 未列入本表的任何码（含未解决版本冲突、数据损坏、未知码）一律 Fail-Closed 进 blockers。
_YIELD_ADVISORY_CODES: frozenset[str] = frozenset({
    CODE_YIELD_STORE_OMITTED,
    "CALENDAR_UNCOVERED",
    "OBSERVATION_MISSING",
    "BASE_OBSERVATION_MISSING",
    "OBSERVATION_WITHDRAWN",
    "OBSERVATION_SUPPRESSED",
})

_MACRO_ADVISORY_CODES: frozenset[str] = frozenset({
    CODE_MACRO_OBSERVATION_MISSING,
    CODE_MACRO_OBSERVATION_WITHDRAWN,
    CODE_MACRO_OBSERVATION_SUPPRESSED,
})


@dataclass(frozen=True)
class ReleaseGatePolicy:
    """固定 v1 分级发布门禁策略（只读常量，禁止运行期覆写）。"""

    report_kind: str
    required_domains: tuple[str, ...]
    optional_domains: tuple[str, ...]
    require_customer_conversion: bool
    allow_build_snapshot: bool


RELEASE_GATE_TABLE_V1: Mapping[str, ReleaseGatePolicy] = MappingProxyType({
    KIND_FLASH: ReleaseGatePolicy(
        report_kind=KIND_FLASH,
        required_domains=("fx",),
        optional_domains=(),
        require_customer_conversion=False,
        allow_build_snapshot=True,
    ),
    KIND_OFFICIAL: ReleaseGatePolicy(
        report_kind=KIND_OFFICIAL,
        required_domains=("fx", "safe"),
        optional_domains=("yield_spread", "macro"),
        require_customer_conversion=True,
        allow_build_snapshot=True,
    ),
    KIND_CORRECTION_NOTICE: ReleaseGatePolicy(
        report_kind=KIND_CORRECTION_NOTICE,
        required_domains=(),
        optional_domains=(),
        require_customer_conversion=False,
        allow_build_snapshot=False,
    ),
})


def get_release_gate(report_kind: str) -> ReleaseGatePolicy:
    """查询固定 v1 门禁策略；未知或非字符串 report_kind 抛 REPORT_KIND_INVALID。"""
    if not isinstance(report_kind, str) or report_kind not in RELEASE_GATE_TABLE_V1:
        raise ViewError(CODE_REPORT_KIND_INVALID, f"report_kind 非法：{report_kind!r}")
    return RELEASE_GATE_TABLE_V1[report_kind]


def classify_domain_issue(report_kind: str, section: str, code: str | None) -> str:
    """判定单条域问题归属：'blocker'（致命，阻断发刊）或 'advisory'（发刊可选，仅披露）。"""
    policy = get_release_gate(report_kind)
    if section in policy.required_domains:
        return "blocker"
    if (section == "yield_spread" and section in policy.optional_domains
            and code in _YIELD_ADVISORY_CODES):
        return "advisory"
    if (section == "macro" and section in policy.optional_domains
            and code in _MACRO_ADVISORY_CODES):
        return "advisory"
    return "blocker"


@dataclass(frozen=True)
class SafeMetricSpec:
    """SAFE 指标规格：一条 (对象, 项目, 口径, 币种) 组合。"""

    key: str
    object_name: str
    item: str
    scope: str
    currency: str


DEFAULT_SAFE_SPECS: tuple[SafeMetricSpec, ...] = (
    SafeMetricSpec(key="fx_conversion_customer_cny", object_name=CONVERSION,
                   item="total", scope="customer", currency="CNY"),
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
    advisories: tuple[dict[str, str], ...] = ()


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
    advisories: tuple[dict[str, str], ...] = ()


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
    "CODE_POLICY_EVENTS_INVALID", "CODE_POLICY_EVENTS_MONTH_MISMATCH",
    "CODE_POLICY_EVENTS_HASH_MISMATCH",
    "CODE_MACRO_OBSERVATION_MISSING", "CODE_MACRO_OBSERVATION_WITHDRAWN",
    "CODE_MACRO_OBSERVATION_SUPPRESSED", "CODE_MACRO_OBSERVATION_INVALID",
    "SafeMetricSpec", "DEFAULT_SAFE_SPECS", "YieldSpreadSpec", "DEFAULT_YIELD_SPEC",
    "BuiltSnapshot", "WrittenSnapshot", "LoadedSnapshot",
    "verify_report_layer", "canonical_json_bytes",
    "build_report_snapshot", "write_report_snapshot", "load_report_snapshot",
    "KIND_FLASH", "KIND_OFFICIAL", "KIND_CORRECTION_NOTICE", "ALLOWED_REPORT_KINDS",
    "STATUS_ADVISORY", "STATUS_SKIPPED", "STATUS_OMITTED",
    "ReleaseGatePolicy", "RELEASE_GATE_TABLE_V1", "get_release_gate",
    "classify_domain_issue", "CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED",
    "CODE_YIELD_STORE_OMITTED", "CODE_CORRECTION_INVALID",
    "CODE_CORRECTION_TARGET_INVALID", "CODE_CORRECTION_TARGET_MISMATCH",
    "CODE_INPUT_BATCH_MISSING", "CODE_INPUT_BATCH_HASH_MISMATCH",
    "CODE_INPUT_BATCH_IDENTITY_MISMATCH", "CODE_INPUT_BATCH_INVALID",
    "CORRECTION_REASON_CODES", "CORRECTION_AFFECTED_SECTIONS",
    "build_correction_notice", "verify_snapshot_inputs",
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


def _finite_or_none(value: Any) -> Any:
    """非有限浮点（NaN/Inf）一律降为 None：载荷绝不允许出现非有限值。"""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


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


def _advisory_detail_yield(code: str | None, raw: Any, curr_start: date,
                           base_start: date) -> str:
    """利差 advisories 的固定文案模板（只含业务标识与 ISO 日期，不含路径/IP）。"""
    detail = str(raw or "")
    if code == "OBSERVATION_MISSING":
        return (f"yield_spread {curr_start.isoformat()} 共同观测日缺可见报价"
                f"（{detail}）；不跨日拼值")
    if code == "BASE_OBSERVATION_MISSING":
        return (f"yield_spread 基期 {base_start.isoformat()} 共同观测日缺可见报价"
                f"（{detail}）；不跨日拼值")
    if code == "CALENDAR_UNCOVERED":
        return (f"yield_spread {curr_start.isoformat()} 日历未覆盖或无共同交易日"
                f"（{detail}）；不跨日拼值")
    if code == "OBSERVATION_WITHDRAWN":
        return (f"yield_spread {curr_start.isoformat()} 共同观测日最新可见版本已撤回"
                f"（{detail}）；不复活旧值")
    if code == "OBSERVATION_SUPPRESSED":
        return (f"yield_spread {curr_start.isoformat()} 共同观测日被源端屏蔽"
                f"（{detail}）；不补零")
    return detail


def _advisory_detail_macro(state: str, series_id: str, curr_start: date) -> str:
    """宏观 advisories 的固定文案模板。"""
    if state == STATE_MISSING:
        return (f"{series_id} 在 {curr_start.isoformat()} 截至 as_of 尚未公布"
                f"（pending_release），不取值不借用前月旧值")
    if state == STATE_WITHDRAWN:
        return (f"{series_id} 在 {curr_start.isoformat()} 最新可见版本已撤回"
                f"（withdrawn），不取值不复活旧值")
    if state == STATE_SUPPRESSED:
        return (f"{series_id} 在 {curr_start.isoformat()} 被源端屏蔽"
                f"（suppressed），不取值不补零")
    return f"{series_id} 在 {curr_start.isoformat()} 的状态为 {state}，不取值不补零"


def _advisory_detail_macro_step_rate(state: str, series_id: str, curr_start: date,
                                     effective_date: date | None) -> str:
    """E 频政策利率阶梯 advisories 固定文案。"""
    if state == STATE_MISSING:
        return (f"{series_id} 在 {curr_start.isoformat()} 截至 as_of 无可见 E 频生效节点"
                f"（pending_release），不借用更早生效值")
    if state == STATE_WITHDRAWN:
        return (f"{series_id} 在 {curr_start.isoformat()} 最新可见 E 频生效节点已撤回"
                f"（withdrawn），不复活旧值")
    if state == STATE_SUPPRESSED:
        eff = effective_date.isoformat() if effective_date else "未知"
        return (f"{series_id} 在 {curr_start.isoformat()} 生效节点 {eff} 被源端屏蔽"
                f"（suppressed），不回退更早生效日")
    return f"{series_id} 在 {curr_start.isoformat()} 的 E 频阶梯状态为 {state}，不取值不补零"


def _advisory_detail_macro_combined(state: str, series_id: str,
                                    period_start: date, period_end: date) -> str:
    """1–2 月合并累计期 advisories 固定文案。"""
    span = f"{period_start.isoformat()}~{period_end.isoformat()}"
    if state == STATE_MISSING:
        return (f"{series_id} 的 1–2 月合并期 {span} 截至 as_of 尚未公布"
                f"（pending_release），不借用单月值")
    if state == STATE_WITHDRAWN:
        return (f"{series_id} 的 1–2 月合并期 {span} 最新可见版本已撤回"
                f"（withdrawn），不复活旧值")
    if state == STATE_SUPPRESSED:
        return (f"{series_id} 的 1–2 月合并期 {span} 被源端屏蔽"
                f"（suppressed），不取值不补零")
    return f"{series_id} 的 1–2 月合并期 {span} 状态为 {state}，不取值不补零"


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


def _collect_yield(report_kind: str, yield_store: YieldSpreadStore,
                   spec: YieldSpreadSpec, curr_start: date,
                   base_start: date, cutoff: datetime
                   ) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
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
    spread_non_finite: list[str] = []
    for field, value in list(spread_res.items()):
        if isinstance(value, float) and not math.isfinite(value):
            spread_res[field] = None
            spread_non_finite.append(field)
    change_non_finite: list[str] = []
    for field, value in list(change_res.items()):
        if isinstance(value, float) and not math.isfinite(value):
            change_res[field] = None
            change_non_finite.append(field)
    section = {
        "status": "ok",
        "spec": dict(kwargs),
        "monthly_spread": spread_res,
        "spread_change": change_res,
    }
    blockers: list[dict[str, str]] = []
    advisories: list[dict[str, str]] = []
    key = "cn_us_10y"
    candidates: list[tuple[Any, Any]] = []
    if spread_res.get("spread_status") != "ok":
        candidates.append((spread_res.get("blocker_code"), spread_res.get("blocker_detail")))
    if change_res.get("change_status") != "ok":
        same_code = spread_res.get("blocker_code") == change_res.get("blocker_code")
        if spread_res.get("spread_status") == "ok" or not same_code:
            candidates.append((change_res.get("blocker_code"),
                               change_res.get("blocker_detail")))
    for code, detail in candidates:
        if classify_domain_issue(report_kind, "yield_spread", code) == "advisory":
            advisories.append(_blocker(
                "yield_spread", key, code,
                _advisory_detail_yield(code, detail, curr_start, base_start),
            ))
        else:
            blockers.append(_blocker("yield_spread", key, code, detail))
    ok_non_finite: list[str] = []
    if spread_res.get("spread_status") == "ok":
        ok_non_finite.extend(spread_non_finite)
    if change_res.get("change_status") == "ok":
        ok_non_finite.extend(change_non_finite)
    if ok_non_finite and not any(b["code"] == "OBSERVATION_INVALID" for b in blockers):
        blockers.append(_blocker(
            "yield_spread", key, "OBSERVATION_INVALID",
            "yield_spread 结果含非有限浮点（"
            + ", ".join(sorted(set(ok_non_finite)))
            + "），按数据损坏阻断，不静默置空",
        ))
    if blockers:
        section["status"] = STATUS_BLOCKED
    elif advisories:
        section["status"] = STATUS_ADVISORY
    return section, blockers, advisories


def _collect_macro(report_kind: str, macro_store: ViewStore | None,
                   macro_series: Sequence[str], curr_start: date,
                   cutoff: datetime, *,
                   step_rate_series: Sequence[str] = (),
                   combined_jan_feb_series: Sequence[str] = ()
                   ) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    active_combined = tuple(combined_jan_feb_series) if curr_start.month == 2 else ()
    if not macro_series and not step_rate_series and not active_combined:
        return {"status": "ok", "series_ids": [], "items": {}}, [], []
    report = MonthlyReport(macro_store)
    items: dict[str, Any] = {}
    blockers: list[dict[str, str]] = []
    advisories: list[dict[str, str]] = []
    for sid in macro_series:
        try:
            mv = report.get_with_prior_reference(
                sid, curr_start, as_of=cutoff, max_lookback_months=1)
        except MonthlyError as exc:
            err_state = ("ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS"
                         else "invalid")
            items[sid] = {
                "series_id": sid, "month": curr_start.isoformat(),
                "as_of": cutoff.isoformat(), "state": err_state, "value": None,
                "release_id": None, "available_at": None, "selection_basis": exc.message,
                "display_status": err_state, "prior_reference": None,
            }
            if classify_domain_issue(report_kind, "macro", exc.code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, exc.code,
                    _advisory_detail_macro("ambiguous", sid, curr_start),
                ))
            else:
                blockers.append(_blocker("macro", sid, exc.code, exc.message))
            continue
        entry = mv.to_json()
        entry.setdefault("state", mv.state)
        entry["value"] = _finite_or_none(entry.get("value"))
        prior = entry.get("prior_reference")
        if isinstance(prior, dict):
            prior["value"] = _finite_or_none(prior.get("value"))
        items[sid] = entry
        if mv.state != STATE_VALUE or not (
            isinstance(mv.value, (int, float)) and not isinstance(mv.value, bool)
            and math.isfinite(mv.value)
        ):
            if mv.state == STATE_VALUE:
                code = CODE_MACRO_OBSERVATION_INVALID
            else:
                code = _MACRO_BLOCKER_CODES.get(mv.state, CODE_MACRO_OBSERVATION_INVALID)
            if classify_domain_issue(report_kind, "macro", code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, code,
                    _advisory_detail_macro(mv.state, sid, curr_start),
                ))
            else:
                blockers.append(_blocker(
                    "macro", sid, code,
                    f"{sid} 在 {curr_start.isoformat()} 的状态为 {mv.state}，不取值不补零",
                ))

    step_items: dict[str, Any] = {}
    for sid in step_rate_series:
        try:
            sv = report.get_step_rate(sid, curr_start, as_of=cutoff)
        except MonthlyError as exc:
            err_state = ("ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS"
                         else "invalid")
            step_items[sid] = {
                "series_id": sid, "month": curr_start.isoformat(),
                "as_of": cutoff.isoformat(), "state": err_state, "value": None,
                "effective_date": None, "release_id": None, "available_at": None,
                "selection_basis": exc.message,
            }
            if classify_domain_issue(report_kind, "macro", exc.code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, exc.code,
                    _advisory_detail_macro_step_rate(err_state, sid, curr_start, None),
                ))
            else:
                blockers.append(_blocker("macro", sid, exc.code, exc.message))
            continue
        entry = sv.to_json()
        entry["value"] = _finite_or_none(entry.get("value"))
        step_items[sid] = entry
        is_valid = (sv.state == STATE_VALUE and isinstance(sv.value, (int, float))
                    and not isinstance(sv.value, bool) and math.isfinite(sv.value))
        if not is_valid:
            if sv.state == STATE_VALUE:
                code = CODE_MACRO_OBSERVATION_INVALID
            else:
                code = _MACRO_BLOCKER_CODES.get(sv.state, CODE_MACRO_OBSERVATION_INVALID)
            if classify_domain_issue(report_kind, "macro", code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, code,
                    _advisory_detail_macro_step_rate(sv.state, sid, curr_start, sv.effective_date),
                ))
            else:
                blockers.append(_blocker(
                    "macro", sid, code,
                    f"{sid} 在 {curr_start.isoformat()} 的 E 频阶梯值非法，不取值不补零",
                ))

    combined_items: dict[str, Any] = {}
    comb_start = date(curr_start.year, 1, 1)
    comb_end = month_window(curr_start).period_end
    for sid in active_combined:
        try:
            cv = report.get_jan_feb_combined(sid, curr_start, as_of=cutoff)
        except MonthlyError as exc:
            err_state = ("ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS"
                         else "invalid")
            combined_items[sid] = {
                "series_id": sid, "month": curr_start.isoformat(),
                "period_start": comb_start.isoformat(), "period_end": comb_end.isoformat(),
                "period_label": COMBINED_PERIOD_LABEL, "is_combined_period": True,
                "as_of": cutoff.isoformat(), "state": err_state, "value": None,
                "release_id": None, "available_at": None, "selection_basis": exc.message,
            }
            if classify_domain_issue(report_kind, "macro", exc.code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, exc.code,
                    _advisory_detail_macro_combined(err_state, sid, comb_start, comb_end),
                ))
            else:
                blockers.append(_blocker("macro", sid, exc.code, exc.message))
            continue
        entry = cv.to_json()
        entry["value"] = _finite_or_none(entry.get("value"))
        combined_items[sid] = entry
        is_valid = (cv.state == STATE_VALUE and isinstance(cv.value, (int, float))
                    and not isinstance(cv.value, bool) and math.isfinite(cv.value))
        if not is_valid:
            if cv.state == STATE_VALUE:
                code = CODE_MACRO_OBSERVATION_INVALID
            else:
                code = _MACRO_BLOCKER_CODES.get(cv.state, CODE_MACRO_OBSERVATION_INVALID)
            if classify_domain_issue(report_kind, "macro", code) == "advisory":
                advisories.append(_blocker(
                    "macro", sid, code,
                    _advisory_detail_macro_combined(cv.state, sid, comb_start, comb_end),
                ))
            else:
                blockers.append(_blocker(
                    "macro", sid, code,
                    f"{sid} 的 1–2 月合并期值非法，不取值不补零",
                ))

    if blockers:
        status = STATUS_BLOCKED
    elif advisories:
        status = STATUS_ADVISORY
    else:
        status = "ok"
    section: dict[str, Any] = {
        "status": status,
        "series_ids": list(macro_series),
        "items": items,
    }
    if step_rate_series:
        section["step_rates"] = {"series_ids": list(step_rate_series), "items": step_items}
    if active_combined:
        section["jan_feb_combined"] = {
            "series_ids": list(active_combined), "items": combined_items,
        }
    return section, blockers, advisories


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

    safe_summary: dict[str, Any] | None
    if safe.get("status") == STATUS_SKIPPED:
        safe_summary = None
    else:
        safe_summary = {}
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

    yield_summary: dict[str, Any] | None
    if yield_section.get("status") == STATUS_SKIPPED:
        yield_summary = None
    else:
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
            "status": yield_section.get("status"),
        }

    macro_summary: dict[str, Any] | None
    if macro.get("status") == STATUS_SKIPPED:
        macro_summary = None
    else:
        macro_summary = {}
        for sid, item in (macro.get("items") or {}).items():
            macro_summary[sid] = {
                "value": item.get("value"),
                "state": item.get("state"),
                "release_id": item.get("release_id"),
                "available_at": item.get("available_at"),
                "selection_basis": item.get("selection_basis"),
                "display_status": item.get("display_status"),
                "prior_reference": item.get("prior_reference"),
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


def _validate_series_group(raw: Sequence[str] | None, label: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, (str, bytes, bytearray)) or not isinstance(raw, Sequence):
        raise ViewError(CODE_SPEC_INVALID, f"{label} 必须为字符串序列（不得传裸字符串）")
    out: list[str] = []
    for sid in raw:
        if not isinstance(sid, str) or not sid.strip() or sid != sid.strip():
            raise ViewError(CODE_SPEC_INVALID, f"{label} 含非法序列 {sid!r}")
        if sid not in out:
            out.append(sid)
    return tuple(out)


def _validate_specs(fx_series: Sequence[str], safe_specs: Sequence[SafeMetricSpec],
                    macro_series: Sequence[str], macro_store: object,
                    *, validate_safe: bool = True,
                    validate_macro: bool = True,
                    require_customer_conversion: bool = False,
                    macro_step_rate_series: Sequence[str] | None = (),
                    macro_combined_jan_feb_series: Sequence[str] | None = ()
                    ) -> tuple[tuple[str, ...], tuple[SafeMetricSpec, ...], tuple[str, ...],
                               tuple[str, ...], tuple[str, ...]]:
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
    if not validate_safe:
        specs = []
        safe_specs = ()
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
    if validate_safe and not specs:
        raise ViewError(CODE_SPEC_INVALID, "safe_specs 不能为空")
    if require_customer_conversion and not any(
        spec.object_name == CONVERSION and spec.scope == "customer" for spec in specs
    ):
        raise ViewError(
            CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED,
            "official 的 safe_specs 必须包含代客结售汇"
            "（safe.fx_conversion_monthly / scope='customer'），禁止仅用全口径替代",
        )

    macro_list: list[str] = []
    if not validate_macro:
        macro_series = ()
    for sid in macro_series or ():
        if not isinstance(sid, str) or not sid.strip():
            raise ViewError(CODE_SPEC_INVALID, f"macro_series 含非法序列 {sid!r}")
        if sid not in macro_list:
            macro_list.append(sid)
    step_list: tuple[str, ...] = ()
    combined_list: tuple[str, ...] = ()
    if validate_macro:
        step_list = _validate_series_group(
            macro_step_rate_series, "macro_step_rate_series")
        combined_list = _validate_series_group(
            macro_combined_jan_feb_series, "macro_combined_jan_feb_series")
        for left, right in ((set(macro_list), set(step_list)),
                            (set(macro_list), set(combined_list)),
                            (set(step_list), set(combined_list))):
            overlap = left & right
            if overlap:
                raise ViewError(
                    CODE_SPEC_INVALID,
                    f"宏观序列配置跨组重复：{sorted(overlap)}",
                )
        if (macro_list or step_list or combined_list) and macro_store is None:
            raise ViewError(CODE_SPEC_INVALID, "宏观序列非空时必须提供 macro_store")

    return (tuple(fx_list), tuple(specs), tuple(macro_list), step_list, combined_list)


def _sections_payload(fx_section: dict[str, Any], safe_section: dict[str, Any],
                      yield_section: dict[str, Any], macro_section: dict[str, Any],
                      policy_events: PolicyEventsManifest | None) -> dict[str, Any]:
    sections: dict[str, Any] = {
        "fx": fx_section, "safe": safe_section,
        "yield_spread": yield_section, "macro": macro_section,
    }
    if policy_events is not None:
        sections["policy_events"] = policy_events.to_dict()
    return sections


def build_report_snapshot(
    *,
    report_month: date,
    report_kind: str,
    report_version: int,
    rules_version: str,
    fx_store: FxStore,
    safe_store: SafeStore | None = None,
    yield_store: YieldSpreadStore | None = None,
    macro_store: ViewStore | None = None,
    base_month: date | None = None,
    as_of: datetime | None = None,
    generated_at: datetime | None = None,
    fx_series: Sequence[str] = DEFAULT_FX_SERIES,
    safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS,
    yield_spec: YieldSpreadSpec = DEFAULT_YIELD_SPEC,
    macro_series: Sequence[str] = (),
    macro_step_rate_series: Sequence[str] = (),
    macro_combined_jan_feb_series: Sequence[str] = (),
    policy_events: PolicyEventsManifest | None = None,
    strict: bool = False,
) -> BuiltSnapshot:
    """同截面总装：按固定 v1 分级门禁判定必选域（阻断）与可选域（披露）。"""
    policy = get_release_gate(report_kind)
    if not policy.allow_build_snapshot:
        raise ViewError(
            CODE_REPORT_KIND_INVALID,
            "correction_notice 必须通过 build_correction_notice() 构建",
        )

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

    if not isinstance(rules_version, str) or not rules_version.strip():
        raise ViewError(CODE_RULES_VERSION_INVALID, "rules_version 必须为非空字符串")
    if isinstance(report_version, bool) or not isinstance(report_version, int) \
            or report_version < 1:
        raise ViewError(CODE_REPORT_VERSION_INVALID, "report_version 必须为正整数")

    if not isinstance(fx_store, FxStore):
        raise ViewError(CODE_SPEC_INVALID, "fx_store 必须为 FxStore 实例")
    if safe_store is not None and not isinstance(safe_store, SafeStore):
        raise ViewError(CODE_SPEC_INVALID, "safe_store 必须为 SafeStore 实例或 None")
    if yield_store is not None and not isinstance(yield_store, YieldSpreadStore):
        raise ViewError(CODE_SPEC_INVALID, "yield_store 必须为 YieldSpreadStore 实例或 None")
    if macro_store is not None and not isinstance(macro_store, ViewStore):
        raise ViewError(CODE_SPEC_INVALID, "macro_store 必须为 ViewStore 实例或 None")

    need_safe = "safe" in policy.required_domains
    need_yield = "yield_spread" in policy.optional_domains
    need_macro = "macro" in policy.optional_domains
    if need_safe and safe_store is None:
        raise ViewError(CODE_SPEC_INVALID, "official 必须提供 SafeStore 实例")

    fx_list, specs, macro_list, step_rate_list, combined_list = _validate_specs(
        fx_series, safe_specs, macro_series, macro_store,
        validate_safe=need_safe,
        validate_macro=need_macro,
        require_customer_conversion=policy.require_customer_conversion,
        macro_step_rate_series=macro_step_rate_series,
        macro_combined_jan_feb_series=macro_combined_jan_feb_series,
    )

    validated_policy: PolicyEventsManifest | None = None
    if report_kind == KIND_OFFICIAL and policy_events is not None:
        if not isinstance(policy_events, PolicyEventsManifest):
            raise ViewError(
                CODE_POLICY_EVENTS_INVALID,
                "policy_events 必须为 PolicyEventsManifest 实例"
                f"（收到 {type(policy_events).__name__}）",
            )
        try:
            validated_policy = parse_policy_events_dict(policy_events.to_dict())
        except PolicyEventsError as exc:
            code = (CODE_POLICY_EVENTS_HASH_MISMATCH
                    if exc.code == _PE_CODE_HASH_MISMATCH
                    else CODE_POLICY_EVENTS_INVALID)
            raise ViewError(code, exc.message) from exc
        if validated_policy.report_month != curr_start:
            raise ViewError(
                CODE_POLICY_EVENTS_MONTH_MISMATCH,
                f"policy_events.report_month="
                f"{validated_policy.report_month.isoformat()} 与报告月份 "
                f"{curr_start.isoformat()} 不一致",
            )

    fx_section, fx_blockers = _collect_fx(fx_store, fx_list, curr_start, base_start, cutoff)
    blockers: list[dict[str, str]] = list(fx_blockers)
    advisories: list[dict[str, str]] = []
    stores: list[object] = [fx_store]

    if need_safe:
        safe_section, safe_blockers = _collect_safe(
            safe_store, specs, curr_start, base_start, cutoff
        )
        blockers.extend(safe_blockers)
        stores.append(safe_store)
    else:
        safe_section = {"status": STATUS_SKIPPED, "metrics": {}}

    if need_yield:
        if yield_store is None:
            reason = (f"official 未提供 yield_store，{curr_start.isoformat()} "
                      f"中美 10Y 利差不取值")
            yield_section = {
                "status": STATUS_OMITTED, "spec": None, "monthly_spread": None,
                "spread_change": None, "reason_code": CODE_YIELD_STORE_OMITTED,
                "reason_detail": reason,
            }
            advisories.append(_blocker(
                "yield_spread", "cn_us_10y", CODE_YIELD_STORE_OMITTED, reason))
        else:
            yield_section, yield_blockers, yield_advisories = _collect_yield(
                report_kind, yield_store, yield_spec, curr_start, base_start, cutoff
            )
            blockers.extend(yield_blockers)
            advisories.extend(yield_advisories)
            stores.append(yield_store)
    else:
        yield_section = {
            "status": STATUS_SKIPPED, "spec": None,
            "monthly_spread": None, "spread_change": None,
        }

    if need_macro:
        macro_section, macro_blockers, macro_advisories = _collect_macro(
            report_kind, macro_store, macro_list, curr_start, cutoff,
            step_rate_series=step_rate_list, combined_jan_feb_series=combined_list,
        )
        blockers.extend(macro_blockers)
        advisories.extend(macro_advisories)
        if macro_list or step_rate_list or (combined_list and curr_start.month == 2):
            stores.append(macro_store)
    else:
        macro_section = {"status": STATUS_SKIPPED, "series_ids": [], "items": {}}

    inputs, input_batches = _collect_input_batches(stores)

    blockers = _sort_blockers(blockers)
    advisories = _sort_blockers(advisories)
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
        "advisories": advisories,
        "sections": _sections_payload(
            fx_section, safe_section, yield_section, macro_section, validated_policy),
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
        advisories=tuple(advisories),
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
    if not isinstance(snap.report_kind, str) or snap.report_kind not in ALLOWED_REPORT_KINDS:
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
    if not isinstance(kind, str) or kind not in ALLOWED_REPORT_KINDS:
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


def _verify_macro_special_sections(payload: dict[str, Any],
                                   pointer: dict[str, Any]) -> None:
    """校验可选 macro 特例段（step_rates / jan_feb_combined）；缺省不启用。"""
    sections = payload.get("sections")
    if not isinstance(sections, dict):
        return
    macro = sections.get("macro")
    if not isinstance(macro, dict):
        return
    has_step = "step_rates" in macro
    has_comb = "jan_feb_combined" in macro
    if not has_step and not has_comb:
        return
    if pointer.get("report_kind") != KIND_OFFICIAL:
        raise ViewError(CODE_SNAPSHOT_INVALID, "flash 快照不得包含宏观特例段")
    report_month = pointer.get("report_month")
    regular = macro.get("series_ids")
    if not isinstance(regular, list):
        raise ViewError(CODE_SNAPSHOT_INVALID, "sections.macro.series_ids 必须为列表")
    regular_set = set(regular)
    try:
        rm = date.fromisoformat(report_month)
    except (TypeError, ValueError) as exc:
        raise ViewError(CODE_SNAPSHOT_INVALID, "pointer.report_month 非法") from exc
    if has_comb and rm.month != 2:
        raise ViewError(CODE_SNAPSHOT_INVALID, "非 2 月快照不得包含 jan_feb_combined")
    allowed_states = {STATE_VALUE, STATE_MISSING, STATE_WITHDRAWN,
                      STATE_SUPPRESSED, "ambiguous", "invalid"}
    groups: dict[str, set[str]] = {}
    for name in ("step_rates", "jan_feb_combined"):
        if name not in macro:
            continue
        block = macro.get(name)
        if not isinstance(block, dict) or not isinstance(block.get("series_ids"), list) \
                or not isinstance(block.get("items"), dict):
            raise ViewError(CODE_SNAPSHOT_INVALID, f"sections.macro.{name} 结构非法")
        sids = block["series_ids"]
        if not sids or any(not isinstance(s, str) or not s.strip() or s != s.strip()
                           for s in sids) or len(set(sids)) != len(sids):
            raise ViewError(CODE_SNAPSHOT_INVALID, f"sections.macro.{name}.series_ids 非法")
        items = block["items"]
        if set(items) != set(sids):
            raise ViewError(CODE_SNAPSHOT_INVALID, f"sections.macro.{name}.items 与 series_ids 不一致")
        overlap = regular_set & set(sids)
        if overlap:
            raise ViewError(CODE_SNAPSHOT_INVALID, f"宏观序列跨组重复：{sorted(overlap)}")
        groups[name] = set(sids)
        for sid in sids:
            item = items.get(sid)
            if not isinstance(item, dict):
                raise ViewError(CODE_SNAPSHOT_INVALID, f"{name}.{sid} 必须为对象")
            if item.get("series_id") != sid or item.get("month") != report_month:
                raise ViewError(CODE_SNAPSHOT_INVALID, f"{name}.{sid} 身份或月份不一致")
            state = item.get("state")
            if state not in allowed_states:
                raise ViewError(CODE_SNAPSHOT_INVALID, f"{name}.{sid}.state 非法")
            value = item.get("value")
            if state == STATE_VALUE:
                if (not isinstance(value, (int, float)) or isinstance(value, bool)
                        or not math.isfinite(value)):
                    raise ViewError(CODE_SNAPSHOT_INVALID, f"{name}.{sid}.value 必须为有限实数")
            elif value is not None:
                raise ViewError(CODE_SNAPSHOT_INVALID, f"{name}.{sid}.value 应为 null")
            if name == "step_rates":
                eff = item.get("effective_date")
                if eff is not None:
                    try:
                        date.fromisoformat(eff)
                    except (TypeError, ValueError) as exc:
                        raise ViewError(CODE_SNAPSHOT_INVALID,
                                        f"step_rates.{sid}.effective_date 非法") from exc
                if state == STATE_VALUE and eff is None:
                    raise ViewError(CODE_SNAPSHOT_INVALID,
                                    f"step_rates.{sid} state=value 缺 effective_date")
            else:
                comb_start = date(rm.year, 1, 1)
                comb_end = month_window(date(rm.year, 2, 1)).period_end
                if (item.get("period_label") != COMBINED_PERIOD_LABEL
                        or item.get("is_combined_period") is not True
                        or item.get("period_start") != comb_start.isoformat()
                        or item.get("period_end") != comb_end.isoformat()):
                    raise ViewError(CODE_SNAPSHOT_INVALID,
                                    f"jan_feb_combined.{sid} 期间标注/区间非法")
    if "step_rates" in groups and "jan_feb_combined" in groups \
            and groups["step_rates"] & groups["jan_feb_combined"]:
        raise ViewError(CODE_SNAPSHOT_INVALID, "step_rates 与 jan_feb_combined 序列重复")


def _verify_embedded_policy_events(payload: dict[str, Any],
                                   pointer: dict[str, Any]) -> None:
    sections = payload.get("sections")
    if sections is None:
        return
    if not isinstance(sections, dict):
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷 sections 必须为对象")
    if "policy_events" not in sections:
        return
    if pointer.get("report_kind") == KIND_FLASH:
        raise ViewError(
            CODE_SNAPSHOT_INVALID,
            "flash 快照不得包含 sections.policy_events（分级门禁跳过政策事件）",
        )
    if pointer.get("report_kind") != KIND_OFFICIAL:
        raise ViewError(
            CODE_SNAPSHOT_INVALID,
            f"{pointer.get('report_kind')!r} 快照不得包含 sections.policy_events",
        )
    try:
        parsed = parse_policy_events_dict(sections["policy_events"])
    except PolicyEventsError as exc:
        code = (CODE_POLICY_EVENTS_HASH_MISMATCH
                if exc.code == _PE_CODE_HASH_MISMATCH
                else CODE_POLICY_EVENTS_INVALID)
        raise ViewError(code, exc.message) from exc
    if parsed.report_month.isoformat() != pointer.get("report_month"):
        raise ViewError(
            CODE_POLICY_EVENTS_MONTH_MISMATCH,
            f"内嵌 policy_events.report_month={parsed.report_month.isoformat()} "
            f"与快照 report_month={pointer.get('report_month')} 不一致",
        )


def load_report_snapshot(
    snapshot_dir: str | Path,
    *,
    target_snapshot_dir: str | Path | None = None,
) -> LoadedSnapshot:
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
    advisories = payload.get("advisories", [])
    if not isinstance(advisories, list):
        raise ViewError(CODE_SNAPSHOT_INVALID, "载荷 advisories 必须为列表")
    _verify_embedded_policy_events(payload, pointer)
    _verify_macro_special_sections(payload, pointer)
    summary = payload.get("summary")
    if pointer["snapshot_status"] == STATUS_BLOCKED:
        if summary is not None or not blockers:
            raise ViewError(CODE_SNAPSHOT_INVALID, "阻断快照必须 summary=None 且 blockers 非空")
    else:
        if not isinstance(summary, dict) or blockers:
            raise ViewError(CODE_SNAPSHOT_INVALID, "就绪快照必须 summary 为字典且 blockers 为空")

    if pointer["report_kind"] == KIND_CORRECTION_NOTICE:
        correction = payload.get("correction")
        if not isinstance(correction, dict):
            raise ViewError(CODE_SNAPSHOT_INVALID, "更正通告载荷缺 correction 对象")
        required = ("target_report_month", "target_report_kind", "target_report_version",
                    "target_manifest_sha256", "reason_code", "reason_detail",
                    "affected_sections")
        missing = [k for k in required if k not in correction]
        if missing:
            raise ViewError(CODE_SNAPSHOT_INVALID, f"correction 缺必填键：{missing}")
        if "base_month" in payload or "sections" in payload:
            raise ViewError(CODE_SNAPSHOT_INVALID, "更正通告载荷不得含 base_month / sections")
        try:
            target_month = date.fromisoformat(str(correction["target_report_month"]))
        except ValueError as exc:
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.target_report_month 非法") from exc
        if target_month.day != 1 or target_month.isoformat() != pointer["report_month"]:
            raise ViewError(
                CODE_SNAPSHOT_INVALID,
                "correction.target_report_month 必须为月初且等于 report_month",
            )
        if correction["target_report_kind"] not in (KIND_FLASH, KIND_OFFICIAL):
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.target_report_kind 必须为 flash / official")
        target_version = correction["target_report_version"]
        if isinstance(target_version, bool) or not isinstance(target_version, int) \
                or target_version < 1:
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.target_report_version 必须为正整数")
        target_sha = correction["target_manifest_sha256"]
        if not isinstance(target_sha, str) or not _SHA256_RE.match(target_sha):
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.target_manifest_sha256 必须为 64 位小写 hex")
        if correction["reason_code"] not in CORRECTION_REASON_CODES:
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            f"correction.reason_code 非法：{correction['reason_code']!r}")
        reason_detail = correction["reason_detail"]
        if not isinstance(reason_detail, str) or not reason_detail.strip():
            raise ViewError(CODE_SNAPSHOT_INVALID, "correction.reason_detail 不能为空")
        affected = correction["affected_sections"]
        if not isinstance(affected, list) or not affected:
            raise ViewError(CODE_SNAPSHOT_INVALID, "correction.affected_sections 不能为空")
        if any(not isinstance(x, str) or x not in CORRECTION_AFFECTED_SECTIONS
               for x in affected):
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.affected_sections 含非法节名")
        if affected != sorted(set(affected)):
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "correction.affected_sections 必须去重升序")
        if payload.get("summary") != correction:
            raise ViewError(CODE_SNAPSHOT_INVALID,
                            "更正通告 summary 必须等于 correction")
        if target_snapshot_dir is not None:
            target_dir = Path(target_snapshot_dir)
        else:
            target_dir = (
                resolved_dir.parent.parent.parent
                / correction["target_report_kind"]
                / str(correction["target_report_month"])[:7]
                / f"v{correction['target_report_version']}"
            )
        target_loaded = load_report_snapshot(target_dir)
        if (target_loaded.snapshot.report_month != target_month
                or target_loaded.snapshot.report_kind != correction["target_report_kind"]
                or target_loaded.snapshot.report_version != target_version
                or target_loaded.snapshot.manifest_sha256 != target_sha
                or _sha256(target_loaded.snapshot_path.read_bytes()) != target_sha):
            raise ViewError(
                CODE_CORRECTION_TARGET_MISMATCH,
                "原快照身份或 SHA-256 与更正通告不一致（原快照可能被改写）",
            )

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
        advisories=tuple(advisories),
    )


# --------------------------------------------------------------------------- #
# 更正通告（不可变更正机制）
# --------------------------------------------------------------------------- #
def build_correction_notice(
    *,
    target_snapshot_dir: str | Path,
    target_manifest_sha256: str,
    report_version: int,
    rules_version: str,
    reason_code: str,
    reason_detail: str,
    affected_sections: Sequence[str],
    as_of: datetime,
    generated_at: datetime | None = None,
) -> BuiltSnapshot:
    """针对已冻结快照追加独立更正通告；绝不修改或覆盖原快照。"""
    _aware(as_of, CODE_AS_OF_NAIVE, "as_of")
    gen_at = datetime.now(TZ) if generated_at is None else generated_at
    if not isinstance(gen_at, datetime):
        raise ViewError(CODE_GENERATED_AT_NAIVE, "generated_at 必须是 datetime")
    try:
        check_as_of_order(as_of, gen_at)
    except GateError as exc:
        raise _map_gate(exc) from exc

    if not isinstance(report_version, bool) and isinstance(report_version, int) \
            and report_version >= 1:
        pass
    else:
        raise ViewError(CODE_REPORT_VERSION_INVALID, "report_version 必须为正整数")
    if not isinstance(rules_version, str) or not rules_version.strip():
        raise ViewError(CODE_RULES_VERSION_INVALID, "rules_version 必须为非空字符串")
    if not isinstance(reason_code, str) or reason_code not in CORRECTION_REASON_CODES:
        raise ViewError(CODE_CORRECTION_INVALID, f"reason_code 非法：{reason_code!r}")
    if not isinstance(reason_detail, str) or not reason_detail.strip():
        raise ViewError(CODE_CORRECTION_INVALID, "reason_detail 必须为非空字符串")
    if isinstance(affected_sections, str) or not isinstance(affected_sections, Sequence):
        raise ViewError(
            CODE_CORRECTION_INVALID,
            "affected_sections 必须为字符串序列（不得传裸字符串）",
        )
    listed = list(affected_sections)
    if not listed or any(
        not isinstance(x, str) or x not in CORRECTION_AFFECTED_SECTIONS for x in listed
    ):
        raise ViewError(CODE_CORRECTION_INVALID, "affected_sections 含非法节名或为空")
    sections = sorted(set(listed))
    if not isinstance(target_manifest_sha256, str) \
            or not _SHA256_RE.match(target_manifest_sha256):
        raise ViewError(
            CODE_CORRECTION_TARGET_MISMATCH,
            "target_manifest_sha256 必须为 64 位小写 hex",
        )

    target = load_report_snapshot(target_snapshot_dir)
    if (target.snapshot.report_kind not in (KIND_FLASH, KIND_OFFICIAL)
            or target.snapshot_status != STATUS_READY):
        raise ViewError(
            CODE_CORRECTION_TARGET_INVALID,
            "更正通告的目标必须是已冻结且 ready 的 flash / official 快照",
        )
    if target.snapshot.manifest_sha256 != target_manifest_sha256:
        raise ViewError(
            CODE_CORRECTION_TARGET_MISMATCH,
            "目标快照 manifest_sha256 与更正通告声明不一致",
        )
    if as_of < target.snapshot.as_of:
        raise ViewError(
            CODE_CORRECTION_INVALID,
            "更正通告 as_of 不得早于目标快照截面",
        )

    correction: dict[str, Any] = {
        "target_report_month": target.snapshot.report_month.isoformat(),
        "target_report_kind": target.snapshot.report_kind,
        "target_report_version": target.snapshot.report_version,
        "target_manifest_sha256": target_manifest_sha256,
        "reason_code": reason_code,
        "reason_detail": reason_detail.strip(),
        "affected_sections": sections,
    }
    payload: dict[str, Any] = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "object_name": SNAPSHOT_OBJECT,
        "report_month": target.snapshot.report_month.isoformat(),
        "report_kind": KIND_CORRECTION_NOTICE,
        "report_version": report_version,
        "as_of": as_of.isoformat(),
        "cutoff_source": "explicit as_of",
        "rules_version": rules_version,
        "snapshot_status": STATUS_READY,
        "ready_for_render": True,
        "input_batches": [],
        "blockers": [],
        "advisories": [],
        "summary": dict(correction),
        "correction": dict(correction),
    }
    payload_bytes = canonical_json_bytes(payload)
    manifest_sha256 = _sha256(payload_bytes)

    snapshot_ptr = ReportSnapshot(
        report_month=target.snapshot.report_month,
        report_kind=KIND_CORRECTION_NOTICE,
        report_version=report_version,
        as_of=as_of,
        generated_at=gen_at,
        rules_version=rules_version,
        manifest_uri=SNAPSHOT_NAME,
        manifest_sha256=manifest_sha256,
        inputs=(),
    )
    verify_report_layer(snapshot_ptr)

    return BuiltSnapshot(
        snapshot=snapshot_ptr,
        payload=payload,
        payload_bytes=payload_bytes,
        snapshot_status=STATUS_READY,
        ready_for_render=True,
        blockers=(),
        summary=dict(correction),
        advisories=(),
    )


# --------------------------------------------------------------------------- #
# 上游输入批次复验
# --------------------------------------------------------------------------- #
def _snapshot_of(loaded_or_snapshot: object) -> ReportSnapshot:
    if isinstance(loaded_or_snapshot, (LoadedSnapshot, BuiltSnapshot)):
        snap = loaded_or_snapshot.snapshot
    elif isinstance(loaded_or_snapshot, ReportSnapshot):
        snap = loaded_or_snapshot
    else:
        raise ViewError(
            CODE_SNAPSHOT_INVALID,
            "verify_snapshot_inputs 只接受 LoadedSnapshot / BuiltSnapshot / ReportSnapshot",
        )
    verify_report_layer(snap)
    return snap


def verify_snapshot_inputs(
    loaded_or_snapshot: LoadedSnapshot | BuiltSnapshot | ReportSnapshot,
    batch_dirs: Sequence[str | Path] | Mapping[tuple[str, str], str | Path],
) -> tuple[BatchRef, ...]:
    """逐条核对快照登记的上游批次与磁盘实际批次清单哈希。"""
    from src.domains.rmb_fx.parquet_batch import BatchReadError, read_manifest
    from src.domains.rmb_fx.view import _manifest_sha

    snap = _snapshot_of(loaded_or_snapshot)
    refs: list[BatchRef] = []
    seen: dict[tuple[str, str], str] = {}
    for text in snap.inputs or ():
        if not isinstance(text, str) or text.count("@") != 1:
            raise ViewError(CODE_SNAPSHOT_INVALID, f"inputs 条目非法：{text!r}")
        left, declared = text.split("@")
        if not _SHA256_RE.match(declared or ""):
            raise ViewError(CODE_SNAPSHOT_INVALID, f"inputs 哈希非法：{text!r}")
        dataset, _, batch_id = left.partition("/")
        if (not dataset.strip() or not batch_id.strip()
                or "/" in dataset or "/" in batch_id):
            raise ViewError(CODE_SNAPSHOT_INVALID, f"inputs 身份非法：{text!r}")
        key = (dataset, batch_id)
        if key in seen:
            raise ViewError(
                CODE_INPUT_BATCH_CONFLICT, f"{dataset}/{batch_id} 在 inputs 中重复登记")
        seen[key] = declared
        refs.append(BatchRef(dataset=dataset, batch_id=batch_id,
                             manifest_sha256=declared))
    if not refs:
        return ()

    index: dict[tuple[str, str], Path] = {}
    disk_sha: dict[tuple[str, str], str] = {}
    if isinstance(batch_dirs, Mapping):
        for key, path in batch_dirs.items():
            if (not isinstance(key, tuple) or len(key) != 2
                    or any(not isinstance(x, str) or not x.strip() for x in key)):
                raise ViewError(CODE_INPUT_BATCH_INVALID, f"batch_dirs 键非法：{key!r}")
            index[key] = Path(path)
    elif isinstance(batch_dirs, (str, Path)) or not isinstance(batch_dirs, Sequence):
        raise ViewError(
            CODE_INPUT_BATCH_INVALID,
            "batch_dirs 必须为显式批次目录序列或 (dataset, batch_id) 映射，"
            "绝不扫描父目录自动发现",
        )
    else:
        for raw in batch_dirs:
            path = Path(raw)
            if any(part.startswith(STAGING_PREFIX) for part in path.parts):
                raise ViewError(CODE_INPUT_BATCH_INVALID, "batch_dirs 不得包含暂存目录")
            manifest_path = path / MANIFEST_NAME_LOCAL
            if not manifest_path.is_file():
                raise ViewError(CODE_INPUT_BATCH_INVALID, f"{path.name}: 缺 manifest.json")
            try:
                header = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ViewError(
                    CODE_INPUT_BATCH_INVALID, f"{path.name}: manifest.json 解析失败") from exc
            dataset = header.get("dataset")
            batch_id = header.get("batch_id")
            if (not isinstance(dataset, str) or not isinstance(batch_id, str)
                    or not dataset.strip() or not batch_id.strip()):
                raise ViewError(
                    CODE_INPUT_BATCH_INVALID, f"{path.name}: manifest 缺 dataset/batch_id")
            key = (dataset, batch_id)
            sha = _manifest_sha(path)
            if key in index:
                if disk_sha.get(key) != sha:
                    raise ViewError(
                        CODE_INPUT_BATCH_CONFLICT,
                        f"{dataset}/{batch_id} 对应多个不同清单哈希",
                    )
                continue
            index[key] = path
            disk_sha[key] = sha

    verified: list[BatchRef] = []
    for ref in sorted(refs, key=_ref_code):
        key = (ref.dataset, ref.batch_id)
        path = index.get(key)
        if path is None:
            raise ViewError(
                CODE_INPUT_BATCH_MISSING, f"缺少上游批次 {ref.dataset}/{ref.batch_id}")
        if any(part.startswith(STAGING_PREFIX) for part in path.parts):
            raise ViewError(
                CODE_INPUT_BATCH_INVALID, f"{path.name}: 暂存目录不得作为已发布批次")
        manifest_path = path / MANIFEST_NAME_LOCAL
        if not manifest_path.is_file():
            raise ViewError(CODE_INPUT_BATCH_INVALID, f"{path.name}: 缺 manifest.json")
        if isinstance(batch_dirs, Mapping):
            try:
                header = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise ViewError(
                    CODE_INPUT_BATCH_INVALID, f"{path.name}: manifest.json 解析失败") from exc
            if (header.get("dataset"), header.get("batch_id")) != key:
                raise ViewError(
                    CODE_INPUT_BATCH_IDENTITY_MISMATCH,
                    f"{path.name}: manifest 身份与映射键不一致",
                )
        actual = _manifest_sha(path)
        if actual != ref.manifest_sha256:
            raise ViewError(
                CODE_INPUT_BATCH_HASH_MISMATCH,
                f"{ref.dataset}/{ref.batch_id}: 清单哈希 {actual} 与快照登记 "
                f"{ref.manifest_sha256} 不一致",
            )
        try:
            manifest = read_manifest(path)
        except BatchReadError as exc:
            raise ViewError(
                CODE_INPUT_BATCH_INVALID,
                f"{ref.dataset}/{ref.batch_id}: 批次完整性校验失败（{exc.code}）",
            ) from exc
        if manifest.dataset != ref.dataset or manifest.batch_id != ref.batch_id:
            raise ViewError(
                CODE_INPUT_BATCH_IDENTITY_MISMATCH,
                f"{path.name}: 批次身份与快照登记不一致",
            )
        verified.append(ref)
    return tuple(verified)
