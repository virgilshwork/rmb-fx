"""只读离线月报与核对清单渲染器。

红线：只消费已冻结的 ``report.snapshot``（及其内嵌/外传的冻结政策事件清单），
不联网、不重选版、不写 Canonical、不修改源快照，也不接受任何 Store 对象。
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
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from src.domains.rmb_fx.policy_events import (
    CODE_POLICY_EVENTS_HASH_MISMATCH as _PE_CODE_HASH_MISMATCH,
    CODE_POLICY_EVENTS_INVALID as _PE_CODE_INVALID,
    POLICY_EVENTS_OBJECT,
    PolicyEventsError,
    PolicyEventsManifest,
    load_policy_events_manifest,
    parse_policy_events_dict,
)
from src.domains.rmb_fx.report_snapshot import (
    KIND_CORRECTION_NOTICE,
    KIND_FLASH,
    KIND_OFFICIAL,
    STATUS_ADVISORY,
    STATUS_OMITTED,
    STATUS_READY,
    LoadedSnapshot,
    ViewError,
    canonical_json_bytes,
    load_report_snapshot,
)

RENDER_OBJECT = "report.render"
RENDER_SCHEMA_VERSION = "v1"
REPORT_MD_NAME = "report.md"
CHECKLIST_NAME = "checklist.json"
RENDER_MANIFEST_NAME = "render_manifest.json"
STAGING_PREFIX = ".staging-"

SAFE_NON_ESTIMATION_DISCLAIMER = (
    "涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。")
OFFLINE_DRAFT_DISCLAIMER = (
    "本产物为离线草稿/核对件，不做自动因果归因，不代表自动对外发送。")
CORRECTION_IMMUTABLE_DISCLAIMER = (
    "本文件为独立不可变更正通告：未原地修改原冻结快照，"
    "不构成新的完整月报，且不得据此重建 1–4 节数据表。")
YIELD_NO_STITCH_DISCLAIMER = (
    "利差仅在同一共同观测日内计算，不跨日拼接收益率，不借用旧值充抵当期。")

CODE_RENDER_INVALID_INPUT = "RENDER_INVALID_INPUT"
CODE_RENDER_BLOCKED_SNAPSHOT = "RENDER_BLOCKED_SNAPSHOT"
CODE_RENDER_SNAPSHOT_LOAD_FAILED = "RENDER_SNAPSHOT_LOAD_FAILED"
CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"
CODE_POLICY_EVENTS_MONTH_MISMATCH = "POLICY_EVENTS_MONTH_MISMATCH"
CODE_POLICY_EVENTS_MISMATCH = "POLICY_EVENTS_MISMATCH"
CODE_RENDER_ALREADY_EXISTS = "RENDER_ALREADY_EXISTS"
CODE_RENDER_NOT_COMMITTED = "RENDER_NOT_COMMITTED"
CODE_SYMLINK_ESCAPE = "SYMLINK_ESCAPE"
CODE_RENDER_FILE_MISSING = "RENDER_FILE_MISSING"
CODE_RENDER_MANIFEST_INVALID = "RENDER_MANIFEST_INVALID"
CODE_RENDER_HASH_MISMATCH = "RENDER_HASH_MISMATCH"
CODE_RENDER_SNAPSHOT_MISMATCH = "RENDER_SNAPSHOT_MISMATCH"

_MANIFEST_KEYS = (
    "schema_version", "object_name", "report_month", "report_kind",
    "report_version", "as_of", "snapshot_generated_at", "rules_version",
    "snapshot_manifest_sha256", "policy_events_sha256", "markdown_sha256",
    "checklist_sha256", "render_sha256",
)
_CORE_KEYS = tuple(k for k in _MANIFEST_KEYS if k != "render_sha256")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DASH = "—"
COMBINED_PERIOD_DISCLAIMER = "合并累计期，不替代 2 月单月值。"


class RenderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class RenderedReport:
    schema_version: str
    object_name: str
    report_month: str
    report_kind: str
    report_version: int
    as_of: str
    snapshot_generated_at: str
    rules_version: str
    snapshot_manifest_sha256: str
    policy_events_sha256: str | None
    markdown: str
    markdown_bytes: bytes
    markdown_sha256: str
    checklist: dict[str, Any]
    checklist_bytes: bytes
    checklist_sha256: str
    render_sha256: str


@dataclass(frozen=True)
class WrittenRenderedReport:
    rendered: RenderedReport
    render_dir: Path
    report_md_path: Path
    checklist_path: Path
    render_manifest_path: Path
    render_sha256: str


@dataclass(frozen=True)
class VerifiedRenderedReport:
    render_dir: Path
    report_kind: str
    report_month: str
    report_version: int
    snapshot_manifest_sha256: str
    markdown_sha256: str
    checklist_sha256: str
    render_sha256: str
    render_manifest: dict[str, Any]
    checklist: dict[str, Any]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zero(value: Any) -> Any:
    if isinstance(value, float) and value == 0.0:
        return 0.0
    return value


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _fmt(value: Any, digits: int, *, sign: bool = False, suffix: str = "",
         comma: bool = False) -> str:
    number = _finite(value)
    if number is None:
        return _DASH
    rounded = round(_zero(number), digits)
    if rounded == 0.0:
        rounded = 0.0
    text = f"{rounded:{',' if comma else ''}.{digits}f}"
    if sign and rounded > 0:
        text = "+" + text
    return text + suffix


def _fmt_money(value: Any, currency: str | None, *, sign: bool = False) -> str:
    number = _finite(value)
    if number is None:
        return _DASH
    if currency == "CNY":
        yi = _fmt(number / 100.0, 2, sign=sign, suffix=" 亿元", comma=True)
        return f"{yi} ({_fmt(number, 2, sign=sign, suffix=' mn', comma=True)})"
    return f"{_fmt(number, 2, sign=sign, comma=True)} {currency or ''} mn".strip()


def _direction(value: Any) -> str:
    number = _finite(value)
    if number is None:
        return _DASH
    if number > 0:
        return "升值"
    if number < 0:
        return "贬值"
    return "平盘"


def _text(value: Any) -> str:
    if value is None:
        return _DASH
    text = str(value)
    return text if text.strip() else _DASH


def _metrics_block(
        payload: dict[str, Any],
        summary: dict[str, Any] | None,
        *,
        policy_manifest: PolicyEventsManifest | None = None,
) -> dict[str, Any]:
    sections = payload.get("sections") or {}
    metrics: dict[str, Any] = {}

    fx_section = sections.get("fx") or {}
    fx_items = fx_section.get("items") or {}
    fx_summary = (summary or {}).get("fx") or {}
    fx_metrics: dict[str, Any] = {}
    for sid in fx_section.get("series_ids") or []:
        item = fx_items.get(sid) or {}
        smry = fx_summary.get(sid) or {}
        fx_metrics[sid] = {
            "base_value": _zero(_finite(item.get("base_value"))),
            "current_value": _zero(_finite(item.get("current_value"))),
            "level": _zero(_finite(smry.get("level"))),
            "self_mom_pct": _zero(_finite(smry.get("self_mom_pct"))),
            "official_mom_pct": _zero(_finite(smry.get("official_mom_pct"))),
            "rmb_appreciation_pct": _zero(_finite(smry.get("rmb_appreciation_pct"))),
            "mom_reconciliation_diff_pp": _zero(
                _finite(smry.get("mom_reconciliation_diff_pp"))),
        }
    metrics["fx"] = fx_metrics

    safe_section = sections.get("safe") or {}
    safe_summary = (summary or {}).get("safe") or {}
    safe_metrics: dict[str, Any] = {}
    for key, entry in sorted((safe_section.get("metrics") or {}).items()):
        monthly = entry.get("monthly_net") or {}
        smry = safe_summary.get(key) or {}
        spec = entry.get("spec") or {}
        safe_metrics[key] = {
            "object_name": spec.get("object_name"),
            "scope": spec.get("scope"),
            "currency": spec.get("currency"),
            "income_or_settlement_mn": _zero(_finite(monthly.get("income_or_settlement_mn"))),
            "expenditure_or_sale_mn": _zero(_finite(monthly.get("expenditure_or_sale_mn"))),
            "net_mn": _zero(_finite(smry.get("net_mn"))),
            "base_net_mn": _zero(_finite(smry.get("base_net_mn"))),
            "net_change_mn": _zero(_finite(smry.get("net_change_mn"))),
        }
    metrics["safe"] = safe_metrics

    yield_section = sections.get("yield_spread") or {}
    yield_summary = (summary or {}).get("yield_spread")
    if yield_summary is None:
        metrics["yield_spread"] = None
    else:
        metrics["yield_spread"] = {
            "status": yield_section.get("status"),
            "spread_status": (yield_section.get("monthly_spread") or {}).get("spread_status"),
            "change_status": (yield_section.get("spread_change") or {}).get("change_status"),
            "common_observation_date": yield_summary.get("common_observation_date"),
            "base_common_observation_date": yield_summary.get("base_common_observation_date"),
            "cn_yield_pct": _zero(_finite(yield_summary.get("cn_yield_pct"))),
            "us_yield_pct": _zero(_finite(yield_summary.get("us_yield_pct"))),
            "spread_pct": _zero(_finite(yield_summary.get("spread_pct"))),
            "spread_bp": _zero(_finite(yield_summary.get("spread_bp"))),
            "base_spread_bp": _zero(_finite(yield_summary.get("base_spread_bp"))),
            "spread_change_bp": _zero(_finite(yield_summary.get("spread_change_bp"))),
        }

    macro_section = sections.get("macro") or {}
    macro_summary = (summary or {}).get("macro")
    if macro_summary is None:
        metrics["macro"] = None
    else:
        macro_metrics: dict[str, Any] = {}
        for sid in macro_section.get("series_ids") or []:
            smry = macro_summary.get(sid) or {}
            prior = smry.get("prior_reference")
            macro_metrics[sid] = {
                "value": _zero(_finite(smry.get("value"))),
                "display_status": smry.get("display_status"),
                "release_id": smry.get("release_id"),
                "available_at": smry.get("available_at"),
                "prior_reference": (
                    None if not isinstance(prior, dict) else {
                        "period_month": prior.get("period_month"),
                        "value": _zero(_finite(prior.get("value"))),
                        "release_id": prior.get("release_id"),
                        "is_current_month": prior.get("is_current_month"),
                        "excluded_from_attribution": prior.get("excluded_from_attribution"),
                        "label": prior.get("label"),
                    }),
            }
        metrics["macro"] = macro_metrics

    macro_special = sections.get("macro") or {}
    step_block = macro_special.get("step_rates")
    if isinstance(step_block, dict) and step_block.get("series_ids"):
        step_metrics: dict[str, Any] = {}
        for sid in step_block.get("series_ids") or []:
            item = (step_block.get("items") or {}).get(sid) or {}
            step_metrics[sid] = {
                "value": _zero(_finite(item.get("value"))),
                "state": item.get("state"),
                "effective_date": item.get("effective_date"),
                "release_id": item.get("release_id"),
                "available_at": item.get("available_at"),
            }
        metrics["macro_step_rates"] = step_metrics
    comb_block = macro_special.get("jan_feb_combined")
    if isinstance(comb_block, dict) and comb_block.get("series_ids"):
        comb_metrics: dict[str, Any] = {}
        for sid in comb_block.get("series_ids") or []:
            item = (comb_block.get("items") or {}).get(sid) or {}
            comb_metrics[sid] = {
                "value": _zero(_finite(item.get("value"))),
                "state": item.get("state"),
                "period_start": item.get("period_start"),
                "period_end": item.get("period_end"),
                "period_label": item.get("period_label"),
                "is_combined_period": item.get("is_combined_period"),
                "release_id": item.get("release_id"),
                "available_at": item.get("available_at"),
            }
        metrics["macro_jan_feb_combined"] = comb_metrics

    if policy_manifest is not None:
        metrics["policy_events"] = {
            "manifest_sha256": policy_manifest.manifest_sha256,
            "event_count": len(policy_manifest.events),
        }
    else:
        policy_section = sections.get("policy_events")
        if isinstance(policy_section, dict):
            metrics["policy_events"] = {
                "manifest_sha256": policy_section.get("manifest_sha256"),
                "event_count": len(policy_section.get("events") or []),
            }
    return metrics


def _fx_tables(sections: dict[str, Any], summary: dict[str, Any]) -> list[str]:
    fx_section = sections.get("fx") or {}
    items = fx_section.get("items") or {}
    fx_summary = summary.get("fx") or {}
    series_ids = list(fx_section.get("series_ids") or [])
    bilateral = [sid for sid in series_ids
                 if (items.get(sid) or {}).get("instrument_kind") == "bilateral_rate"]
    index_level = [sid for sid in series_ids
                   if (items.get(sid) or {}).get("instrument_kind") == "index_level"]
    lines: list[str] = ["## 一、汇率结果", ""]
    lines += ["### 1.1 双边汇率（主口径：人民币升贬值幅度）", ""]
    if bilateral:
        lines += ["| 序列 | 报价方向 | 取价口径 | 基期点位 | 期末点位 | 原始报价变动率 | 人民币升贬值 | 方向 | 升贬值公式 |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for sid in bilateral:
            item = items.get(sid) or {}
            smry = fx_summary.get(sid) or {}
            lines.append(
                f"| {sid} | {_text(smry.get('quote_direction'))} | "
                f"{_text(smry.get('time_basis'))} | "
                f"{_fmt(item.get('base_value'), 4)} | {_fmt(item.get('current_value'), 4)} | "
                f"{_fmt(smry.get('self_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('rmb_appreciation_pct'), 2, sign=True, suffix='%')} | "
                f"{_direction(smry.get('rmb_appreciation_pct'))} | "
                f"`{_text(smry.get('rmb_appreciation_formula'))}` |")
        lines += ["", "原始报价变动率 `self_mom_pct` 仅供核对；人民币升贬值以 "
                      "`rmb_appreciation_pct` 为准（升值为正）。", ""]
    else:
        lines += ["本期无双边汇率序列。", ""]
    lines += ["### 1.2 人民币汇率指数（主口径：官方公告环比）", ""]
    if index_level:
        lines += ["| 序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值 |",
                  "|---|---|---|---|---|---|"]
        for sid in index_level:
            item = items.get(sid) or {}
            smry = fx_summary.get(sid) or {}
            lines.append(
                f"| {sid} | {_fmt(item.get('base_value'), 2)} | "
                f"{_fmt(item.get('current_value'), 2)} | "
                f"{_fmt(smry.get('official_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('self_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('mom_reconciliation_diff_pp'), 4, sign=True, suffix=' pp')} |")
        lines += ["", "指数环比不代表双边人民币升贬值幅度；勾稽差值仅作核对留痕，不设阈值阻断。", ""]
    else:
        lines += ["本期无汇率指数序列。", ""]
    return lines


def _provenance_lines(sections: dict[str, Any], heading: str) -> list[str]:
    provenance = (sections.get("fx") or {}).get("provenance") or {}
    verifiable = provenance.get("verifiable_source") or []
    synthetic = provenance.get("synthetic_fixture") or []
    lines = [heading, ""]
    if synthetic:
        lines += ["> ⚠ 本期含合成夹具来源数据（synthetic_fixture），不得作为真实官方发布引用。", ""]
    lines += ["**可核验来源（verifiable_source）**", ""]
    if verifiable:
        for entry in verifiable:
            lines.append(
                f"- {_text(entry.get('series_id'))} / {_text(entry.get('month'))}："
                f"release={_text(entry.get('release_id'))}，"
                f"source={_text(entry.get('source_url'))}")
    else:
        lines.append(f"- {_DASH}（本期无可核验来源条目）")
    lines += ["", "**合成夹具（synthetic_fixture）**", ""]
    if synthetic:
        for entry in synthetic:
            lines.append(
                f"- {_text(entry.get('series_id'))} / {_text(entry.get('month'))}："
                f"release={_text(entry.get('release_id'))}，"
                f"raw={_text(entry.get('raw_uri'))}")
    else:
        lines.append(f"- {_DASH}（本期无合成夹具条目）")
    lines.append("")
    return lines


def _advisory_lines(advisories: list[dict[str, Any]], heading: str) -> list[str]:
    lines = [heading, ""]
    if advisories:
        lines += ["| 域 | 键 | 代码 | 说明 |", "|---|---|---|---|"]
        for entry in advisories:
            lines.append(
                f"| {_text(entry.get('section'))} | {_text(entry.get('key'))} | "
                f"{_text(entry.get('code'))} | {_text(entry.get('detail'))} |")
    else:
        lines.append("无披露项。")
    lines.append("")
    return lines


def _inputs_lines(inputs: tuple[str, ...] | list[str], heading: str) -> list[str]:
    lines = [heading, ""]
    if inputs:
        for entry in inputs:
            lines.append(f"- `{entry}`")
    else:
        lines.append(f"- {_DASH}")
    lines.append("")
    return lines


def _safe_block(sections: dict[str, Any], summary: dict[str, Any], *,
                object_name: str, heading: str, customer_only: bool,
                disclaimer: str | None = None) -> list[str]:
    safe_section = sections.get("safe") or {}
    safe_summary = summary.get("safe") or {}
    metrics = safe_section.get("metrics") or {}
    rows = []
    for key, entry in metrics.items():
        spec = entry.get("spec") or {}
        if spec.get("object_name") != object_name:
            continue
        is_customer = spec.get("scope") == "customer"
        if is_customer != customer_only:
            continue
        rows.append((spec.get("scope") != "customer", key, entry, spec))
    rows.sort(key=lambda row: (row[0], str(row[3].get("scope")), row[1]))
    lines = [heading, ""]
    if not rows:
        lines += [f"{_DASH}（本期未配置该口径）", ""]
        return lines
    lines += ["| 指标键 | 口径 | 币种 | 收入/结汇 | 支出/售汇 | 净额 | 上期净额 | 净额变动 |",
              "|---|---|---|---|---|---|---|---|"]
    for _, key, entry, spec in rows:
        monthly = entry.get("monthly_net") or {}
        smry = safe_summary.get(key) or {}
        currency = spec.get("currency")
        lines.append(
            f"| {key} | {_text(spec.get('scope'))} | {_text(currency)} | "
            f"{_fmt_money(monthly.get('income_or_settlement_mn'), currency)} | "
            f"{_fmt_money(monthly.get('expenditure_or_sale_mn'), currency)} | "
            f"{_fmt_money(smry.get('net_mn'), currency, sign=True)} | "
            f"{_fmt_money(smry.get('base_net_mn'), currency, sign=True)} | "
            f"{_fmt_money(smry.get('net_change_mn'), currency, sign=True)} |")
    lines.append("")
    if disclaimer:
        lines += [disclaimer, ""]
    return lines


def _yield_lines(sections: dict[str, Any], summary: dict[str, Any],
                 advisories: list[dict[str, Any]], heading: str) -> list[str]:
    section = sections.get("yield_spread") or {}
    status = section.get("status")
    smry = summary.get("yield_spread")
    monthly = section.get("monthly_spread") or {}
    change = section.get("spread_change") or {}
    lines = [heading, ""]
    if status == STATUS_OMITTED:
        lines += [f"本期未提供利差输入：{_text(section.get('reason_code'))}"
                  f"（{_text(section.get('reason_detail'))}）。", ""]
        lines += [YIELD_NO_STITCH_DISCLAIMER, ""]
        return lines
    if smry is not None and smry.get("spread_bp") is not None:
        lines += [f"- 共同观测日：{_text(smry.get('common_observation_date'))}",
                  f"- 中债 10Y：{_fmt(smry.get('cn_yield_pct'), 4, suffix='%')}　"
                  f"美债 10Y：{_fmt(smry.get('us_yield_pct'), 4, suffix='%')}",
                  f"- 利差：{_fmt(smry.get('spread_bp'), 2, sign=True, suffix=' bp')}"
                  f"（原始单位 {_text(smry.get('input_unit'))}，"
                  f"公式 `{_text(smry.get('spread_formula'))}`）"]
    else:
        lines.append(f"- 当期利差：{_DASH}（当期不可用）")
    if smry is not None and smry.get("spread_change_bp") is not None:
        lines.append(
            f"- 较基期共同观测日（{_text(smry.get('base_common_observation_date'))}，"
            f"基期 {_fmt(smry.get('base_spread_bp'), 2, sign=True, suffix=' bp')}）变动："
            f"{_fmt(smry.get('spread_change_bp'), 2, sign=True, suffix=' bp')}")
    else:
        lines.append(
            f"- 较基期变动：{_DASH}（{_text(change.get('blocker_code') or change.get('change_status'))}）")
    lines.append("")
    section_advisories = [a for a in advisories if a.get("section") == "yield_spread"]
    if status != "ok" or monthly.get("spread_status") != "ok" \
            or change.get("change_status") != "ok":
        lines.append("**利差状态与原因**")
        lines.append("")
        if section_advisories:
            for entry in section_advisories:
                lines.append(f"- {_text(entry.get('code'))}：{_text(entry.get('detail'))}")
        else:
            lines.append(f"- {_DASH}")
        lines.append("")
    lines += [YIELD_NO_STITCH_DISCLAIMER, ""]
    return lines


def _step_rate_state_label(state: Any) -> str:
    mapping = {
        "missing": "**无可见生效节点**",
        "suppressed": "**源端屏蔽**（不回退更早生效日）",
        "withdrawn": "**已撤回**（不复活旧值）",
    }
    return mapping.get(state, "数据无效")


def _combined_state_label(state: Any) -> str:
    mapping = {
        "missing": "**待公布**",
        "withdrawn": "**已撤回**（不复活旧值）",
        "suppressed": "**源端屏蔽**（不补零）",
    }
    return mapping.get(state, "数据无效")


def _macro_lines(sections: dict[str, Any], summary: dict[str, Any], heading: str) -> list[str]:
    section = sections.get("macro") or {}
    status = section.get("status")
    lines = [heading, ""]
    if status == "skipped":
        lines += [f"{_DASH}（本期未启用宏观指标）", ""]
        return lines
    macro_summary = summary.get("macro") or {}
    rows = []
    for sid in section.get("series_ids") or []:
        smry = macro_summary.get(sid) or {}
        rows.append((sid, smry))
    step_block = section.get("step_rates")
    has_step = isinstance(step_block, dict) and bool(step_block.get("series_ids"))
    comb_block = section.get("jan_feb_combined")
    has_comb = isinstance(comb_block, dict) and bool(comb_block.get("series_ids"))
    if not rows and not has_step and not has_comb:
        lines += [f"{_DASH}（本期未配置宏观序列）", ""]
        return lines
    if rows:
        lines += ["| 指标 | 展示态 | 当期值 | 发布版本 | 可用时刻 | 上期参考 |",
                  "|---|---|---|---|---|---|"]
        for sid, smry in rows:
            display = smry.get("display_status")
            value_text = _fmt(smry.get("value"), 2)
            if display == "pending_release" or display == "withdrawn" \
                    or display == "suppressed" or display == "invalid":
                value_text = f"{_DASH}（{_display_label(display)}）"
            prior = smry.get("prior_reference")
            if isinstance(prior, dict):
                prior_text = (f"{_text(prior.get('period_month'))} = "
                              f"{_fmt(prior.get('value'), 2)}（{_text(prior.get('label'))}，"
                              f"不参与当月归因）")
            else:
                prior_text = _DASH
            lines.append(
                f"| {sid} | {_display_label(display)} | {value_text} | "
                f"{_text(smry.get('release_id'))} | {_text(smry.get('available_at'))} | "
                f"{prior_text} |")
        lines.append("")
    if has_step:
        items = step_block.get("items") or {}
        lines += ["#### 政策利率阶梯（E 频，按生效日）", "",
                  "| 序列 | 生效日 | 当期生效值 / 状态 | 发布版本 | 可用时刻 |",
                  "|---|---|---|---|---|"]
        for sid in step_block.get("series_ids") or []:
            item = items.get(sid) or {}
            state = item.get("state")
            value = item.get("value")
            if state == "value" and _finite(value) is not None:
                value_text = _fmt(value, 2)
            else:
                value_text = f"{_DASH}（{_step_rate_state_label(state)}）"
            lines.append(
                f"| {sid} | {_text(item.get('effective_date'))} | {value_text} | "
                f"{_text(item.get('release_id'))} | {_text(item.get('available_at'))} |")
        lines += ["",
                  "E 频阶梯按两段式选版（生效日 <= 月末，可用时刻 <= as_of）；"
                  "撤回节点整点剔除，屏蔽节点不回退更早生效日。", ""]
    if has_comb:
        items = comb_block.get("items") or {}
        lines += ["#### 1–2 月合并累计指标", "",
                  "| 指标 | 期间标签 | 统计区间 | 合并期值 / 状态 | 发布版本 | 可用时刻 |",
                  "|---|---|---|---|---|---|"]
        for sid in comb_block.get("series_ids") or []:
            item = items.get(sid) or {}
            state = item.get("state")
            value = item.get("value")
            if state == "value" and _finite(value) is not None:
                value_text = _fmt(value, 2)
            else:
                value_text = f"{_DASH}（{_combined_state_label(state)}）"
            lines.append(
                f"| {sid} | {_text(item.get('period_label'))} | "
                f"{_text(item.get('period_start'))} ~ {_text(item.get('period_end'))} | "
                f"{value_text} | {_text(item.get('release_id'))} | "
                f"{_text(item.get('available_at'))} |")
        lines += ["", COMBINED_PERIOD_DISCLAIMER, ""]
    return lines


def _display_label(display: Any) -> str:
    mapping = {
        "reported": "已公布",
        "pending_release": "**待公布**",
        "withdrawn": "**已撤回**（不复活旧值）",
        "suppressed": "**源端屏蔽**（不补零）",
        "invalid": "数据无效",
    }
    return mapping.get(display, _text(display))


def _policy_lines(manifest: PolicyEventsManifest | None, heading: str) -> list[str]:
    lines = [heading, ""]
    if manifest is None:
        lines += [f"{_DASH}（本期未绑定冻结政策事件清单，共 0 条）", ""]
        return lines
    lines += [f"- 清单哈希：`{manifest.manifest_sha256}`",
              f"- 事件条数：{len(manifest.events)}", ""]
    if not manifest.events:
        lines += ["本期政策事件清单为 0 条。", ""]
        return lines
    lines += ["| 经济体 | 事件类型 | 公告日 | 生效日 | 摘要 | 原始来源 |",
              "|---|---|---|---|---|---|"]
    for event in manifest.events:
        lines.append(
            f"| {event.economy} | {event.event_type} | {event.announced_date.isoformat()} | "
            f"{event.effective_date.isoformat() if event.effective_date else _DASH} | "
            f"{event.summary} | {event.raw_source} |")
    lines.append("")
    return lines


def _header_lines(loaded: LoadedSnapshot, payload: dict[str, Any], title: str,
                  policy_sha: str | None) -> list[str]:
    snapshot = loaded.snapshot
    month = snapshot.report_month.strftime("%Y-%m")
    base = str(payload.get("base_month") or "")[:7]
    lines = [f"# {title}（{month}）", ""]
    if base:
        lines.append(f"- 报告月份：{month}（基期：{base}）")
    else:
        lines.append(f"- 报告月份：{month}")
    lines += [f"- 报告档位：{snapshot.report_kind}（v{snapshot.report_version}）",
              f"- 截止时刻 (as_of)：{snapshot.as_of.isoformat()}",
              f"- 规则版本：{snapshot.rules_version}",
              f"- 快照哈希 (snapshot_manifest_sha256)：`{snapshot.manifest_sha256}`"]
    if snapshot.report_kind == KIND_OFFICIAL:
        lines.append(f"- 政策事件清单哈希 (policy_events_sha256)："
                     f"{'`' + policy_sha + '`' if policy_sha else '无'}")
    lines.append("")
    return lines


def _render_flash(loaded: LoadedSnapshot, payload: dict[str, Any], summary: dict[str, Any],
                  advisories: list[dict[str, Any]], policy_sha: str | None) -> str:
    sections = payload.get("sections") or {}
    lines = _header_lines(loaded, payload, "人民币汇率月度速览", policy_sha)
    lines += _fx_tables(sections, summary)
    lines += _provenance_lines(sections, "## 二、溯源披露")
    lines += _advisory_lines(advisories, "## 三、合规声明与核对清单")
    lines += _inputs_lines(loaded.snapshot.inputs, "### 3.1 输入批次")
    lines += ["### 3.2 声明", "", OFFLINE_DRAFT_DISCLAIMER, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _render_official(loaded: LoadedSnapshot, payload: dict[str, Any],
                     summary: dict[str, Any], advisories: list[dict[str, Any]],
                     policy_manifest: PolicyEventsManifest | None,
                     policy_sha: str | None) -> str:
    sections = payload.get("sections") or {}
    lines = _header_lines(loaded, payload, "人民币汇率与外汇供求月报", policy_sha)
    lines += _fx_tables(sections, summary)
    lines += _safe_block(
        sections, summary, object_name="safe.crossborder_monthly",
        heading="## 二、跨境资金流（SAFE 涉外收付款）", customer_only=True)
    lines += _safe_block(
        sections, summary, object_name="safe.crossborder_monthly",
        heading="### 2.1 其他口径对照（不得替代代客口径）", customer_only=False)
    lines += _safe_block(
        sections, summary, object_name="safe.fx_conversion_monthly",
        heading="## 三、实际换汇（SAFE 结售汇）· 3.1 银行代客结售汇（主体）",
        customer_only=True, disclaimer=SAFE_NON_ESTIMATION_DISCLAIMER)
    lines += _safe_block(
        sections, summary, object_name="safe.fx_conversion_monthly",
        heading="### 3.2 全口径与银行自身结售汇（对照，不得替代代客口径）",
        customer_only=False)
    lines += ["## 四、宏观基本面与中美 10Y 利差", ""]
    lines += _yield_lines(sections, summary, advisories,
                          "### 4.1 中美 10Y 利差（仅共同观测日）")
    lines += _macro_lines(sections, summary, "### 4.2 宏观基本面指标")
    lines += _policy_lines(policy_manifest, "### 4.3 已冻结人工政策事件清单")
    lines += _advisory_lines(advisories, "## 五、合规声明与核对清单 · 5.1 披露项")
    lines += _provenance_lines(sections, "### 5.2 溯源分类")
    lines += _inputs_lines(loaded.snapshot.inputs, "### 5.3 输入批次")
    lines += ["### 5.4 声明与哈希", "",
              f"- snapshot_manifest_sha256：`{loaded.snapshot.manifest_sha256}`",
              f"- policy_events_sha256：{policy_sha if policy_sha else '无'}",
              "", OFFLINE_DRAFT_DISCLAIMER, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _render_correction(loaded: LoadedSnapshot, payload: dict[str, Any],
                       policy_sha: str | None) -> str:
    correction = payload.get("correction") or {}
    lines = ["> **不可变更正通告**：未原地修改原冻结快照。", ""]
    lines += _header_lines(loaded, payload, "月报更正通告", policy_sha)
    lines += ["## 一、通告元信息", "",
              f"- 通告版本：v{loaded.snapshot.report_version}",
              f"- 截止时刻 (as_of)：{loaded.snapshot.as_of.isoformat()}",
              f"- 规则版本：{loaded.snapshot.rules_version}",
              f"- 快照哈希：`{loaded.snapshot.manifest_sha256}`", ""]
    lines += ["## 二、受影响目标与更正内容", "",
              f"- 目标报告月份：{_text(correction.get('target_report_month'))}",
              f"- 目标档位：{_text(correction.get('target_report_kind'))}",
              f"- 目标版本：v{_text(correction.get('target_report_version'))}",
              f"- 目标快照哈希：`{_text(correction.get('target_manifest_sha256'))}`",
              f"- 更正原因码：{_text(correction.get('reason_code'))}",
              f"- 更正说明：{_text(correction.get('reason_detail'))}",
              f"- 受影响章节：{_text(', '.join(correction.get('affected_sections') or []))}",
              ""]
    lines += ["## 三、合规声明", "", CORRECTION_IMMUTABLE_DISCLAIMER, "",
              OFFLINE_DRAFT_DISCLAIMER, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _load_policy_events_arg(policy_events: Any) -> PolicyEventsManifest | None:
    if policy_events is None:
        return None
    if isinstance(policy_events, PolicyEventsManifest):
        try:
            return parse_policy_events_dict(policy_events.to_dict())
        except PolicyEventsError as exc:
            raise RenderError(CODE_POLICY_EVENTS_INVALID, exc.message) from exc
    if isinstance(policy_events, (str, Path)):
        try:
            return load_policy_events_manifest(policy_events)
        except PolicyEventsError as exc:
            raise RenderError(CODE_POLICY_EVENTS_INVALID, exc.message) from exc
    raise RenderError(
        CODE_POLICY_EVENTS_INVALID,
        "policy_events 必须为 PolicyEventsManifest | 路径 | None"
        f"（收到 {type(policy_events).__name__}）",
    )


def render_report(snapshot_or_dir: LoadedSnapshot | str | Path, *,
                  policy_events: PolicyEventsManifest | str | Path | None = None,
                  target_snapshot_dir: str | Path | None = None) -> RenderedReport:
    """只读渲染已冻结快照；不联网、不重选版、不写回快照目录。"""
    if not isinstance(snapshot_or_dir, (LoadedSnapshot, str, Path)):
        raise RenderError(
            CODE_RENDER_INVALID_INPUT,
            "仅接受 LoadedSnapshot 或已冻结快照目录（禁止传入任何 Store / "
            f"MonthlyReport / dict；收到 {type(snapshot_or_dir).__name__}）",
        )
    if isinstance(snapshot_or_dir, LoadedSnapshot):
        loaded = snapshot_or_dir
    else:
        try:
            loaded = load_report_snapshot(
                snapshot_or_dir, target_snapshot_dir=target_snapshot_dir)
        except ViewError as exc:
            raise RenderError(
                CODE_RENDER_SNAPSHOT_LOAD_FAILED, f"{exc.code}: {exc.message}") from exc
    if (loaded.snapshot_status != STATUS_READY or loaded.ready_for_render is not True
            or not isinstance(loaded.summary, dict)):
        raise RenderError(
            CODE_RENDER_BLOCKED_SNAPSHOT,
            f"快照不可出稿：status={loaded.snapshot_status!r}、"
            f"ready_for_render={loaded.ready_for_render!r}"
            "（阻断码：" + ", ".join(b.get("code", "") for b in loaded.blockers) + "）",
        )
    kind = loaded.snapshot.report_kind
    if kind not in (KIND_FLASH, KIND_OFFICIAL, KIND_CORRECTION_NOTICE):
        raise RenderError(CODE_RENDER_INVALID_INPUT, f"未知 report_kind={kind!r}")

    payload = loaded.payload
    summary = loaded.summary
    advisories = list(loaded.advisories)

    effective: PolicyEventsManifest | None = None
    if kind == KIND_OFFICIAL:
        embedded_raw = (payload.get("sections") or {}).get("policy_events")
        embedded = None
        if embedded_raw is not None:
            try:
                embedded = parse_policy_events_dict(embedded_raw)
            except PolicyEventsError as exc:
                code = (CODE_POLICY_EVENTS_INVALID)
                raise RenderError(code, exc.message) from exc
        external = _load_policy_events_arg(policy_events)
        if external is not None and external.report_month != loaded.snapshot.report_month:
            raise RenderError(
                CODE_POLICY_EVENTS_MONTH_MISMATCH,
                f"外传清单月份 {external.report_month.isoformat()} 与快照月份 "
                f"{loaded.snapshot.report_month.isoformat()} 不一致",
            )
        if embedded is not None and external is not None \
                and embedded.manifest_sha256 != external.manifest_sha256:
            raise RenderError(
                CODE_POLICY_EVENTS_MISMATCH,
                f"快照内嵌清单哈希 {embedded.manifest_sha256} 与外传 "
                f"{external.manifest_sha256} 不一致",
            )
        effective = embedded if embedded is not None else external
    elif policy_events is not None:
        effective = None

    policy_sha = effective.manifest_sha256 if effective is not None else None
    if kind == KIND_FLASH:
        markdown = _render_flash(loaded, payload, summary, advisories, policy_sha)
    elif kind == KIND_OFFICIAL:
        markdown = _render_official(
            loaded, payload, summary, advisories, effective, policy_sha)
    else:
        markdown = _render_correction(loaded, payload, policy_sha)

    markdown_bytes = markdown.encode("utf-8")
    markdown_sha256 = _sha256(markdown_bytes)
    snapshot = loaded.snapshot
    checklist: dict[str, Any] = {
        "schema_version": RENDER_SCHEMA_VERSION,
        "object_name": RENDER_OBJECT,
        "report_month": snapshot.report_month.isoformat(),
        "report_kind": snapshot.report_kind,
        "report_version": snapshot.report_version,
        "as_of": snapshot.as_of.isoformat(),
        "snapshot_generated_at": snapshot.generated_at.isoformat(),
        "rules_version": snapshot.rules_version,
        "snapshot_manifest_sha256": snapshot.manifest_sha256,
        "policy_events_sha256": policy_sha,
        "markdown_sha256": markdown_sha256,
        "snapshot_status": loaded.snapshot_status,
        "advisories": advisories,
        "inputs": list(snapshot.inputs),
        "metrics": _metrics_block(payload, summary, policy_manifest=effective),
        "disclaimer": OFFLINE_DRAFT_DISCLAIMER,
    }
    checklist_bytes = canonical_json_bytes(checklist)
    checklist_sha256 = _sha256(checklist_bytes)
    core = {
        "schema_version": RENDER_SCHEMA_VERSION,
        "object_name": RENDER_OBJECT,
        "report_month": snapshot.report_month.isoformat(),
        "report_kind": snapshot.report_kind,
        "report_version": snapshot.report_version,
        "as_of": snapshot.as_of.isoformat(),
        "snapshot_generated_at": snapshot.generated_at.isoformat(),
        "rules_version": snapshot.rules_version,
        "snapshot_manifest_sha256": snapshot.manifest_sha256,
        "policy_events_sha256": policy_sha,
        "markdown_sha256": markdown_sha256,
        "checklist_sha256": checklist_sha256,
    }
    render_sha256 = _sha256(canonical_json_bytes(core))
    return RenderedReport(
        schema_version=RENDER_SCHEMA_VERSION,
        object_name=RENDER_OBJECT,
        report_month=snapshot.report_month.isoformat(),
        report_kind=snapshot.report_kind,
        report_version=snapshot.report_version,
        as_of=snapshot.as_of.isoformat(),
        snapshot_generated_at=snapshot.generated_at.isoformat(),
        rules_version=snapshot.rules_version,
        snapshot_manifest_sha256=snapshot.manifest_sha256,
        policy_events_sha256=policy_sha,
        markdown=markdown,
        markdown_bytes=markdown_bytes,
        markdown_sha256=markdown_sha256,
        checklist=checklist,
        checklist_bytes=checklist_bytes,
        checklist_sha256=checklist_sha256,
        render_sha256=render_sha256,
    )


def render_manifest_payload(rendered: RenderedReport) -> dict[str, Any]:
    core = {
        "schema_version": rendered.schema_version,
        "object_name": rendered.object_name,
        "report_month": rendered.report_month,
        "report_kind": rendered.report_kind,
        "report_version": rendered.report_version,
        "as_of": rendered.as_of,
        "snapshot_generated_at": rendered.snapshot_generated_at,
        "rules_version": rendered.rules_version,
        "snapshot_manifest_sha256": rendered.snapshot_manifest_sha256,
        "policy_events_sha256": rendered.policy_events_sha256,
        "markdown_sha256": rendered.markdown_sha256,
        "checklist_sha256": rendered.checklist_sha256,
    }
    payload = dict(core)
    payload["render_sha256"] = rendered.render_sha256
    return payload


def render_dir_for(rendered: RenderedReport, out_dir: str | Path) -> Path:
    month = rendered.report_month[:7]
    return (Path(out_dir) / RENDER_OBJECT / rendered.report_kind / month
            / f"v{rendered.report_version}")


def write_rendered_report(
        rendered: RenderedReport, out_dir: str | Path, *,
        after_write: Callable[[Path], None] | None = None) -> WrittenRenderedReport:
    """原子落盘三文件；同版本目录已存在拒绝覆盖。"""
    if not isinstance(rendered, RenderedReport):
        raise RenderError(
            CODE_RENDER_INVALID_INPUT,
            f"rendered 必须为 RenderedReport（收到 {type(rendered).__name__}）",
        )
    if _sha256(rendered.markdown_bytes) != rendered.markdown_sha256 \
            or _sha256(rendered.checklist_bytes) != rendered.checklist_sha256 \
            or _sha256(canonical_json_bytes(
                {k: v for k, v in render_manifest_payload(rendered).items()
                 if k != "render_sha256"})) != rendered.render_sha256:
        raise RenderError(CODE_RENDER_HASH_MISMATCH, "RenderedReport 内部三哈希不自洽")
    final_dir = render_dir_for(rendered, out_dir)
    if final_dir.exists() or final_dir.is_symlink():
        raise RenderError(
            CODE_RENDER_ALREADY_EXISTS, f"渲染目录已存在，拒绝覆盖：{final_dir}")
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = final_dir.parent / f"{STAGING_PREFIX}{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True)
        (staging / REPORT_MD_NAME).write_bytes(rendered.markdown_bytes)
        (staging / CHECKLIST_NAME).write_bytes(rendered.checklist_bytes)
        (staging / RENDER_MANIFEST_NAME).write_bytes(
            canonical_json_bytes(render_manifest_payload(rendered)))
        if _sha256((staging / REPORT_MD_NAME).read_bytes()) != rendered.markdown_sha256:
            raise RenderError(CODE_RENDER_HASH_MISMATCH, "回读 report.md 哈希不一致")
        if _sha256((staging / CHECKLIST_NAME).read_bytes()) != rendered.checklist_sha256:
            raise RenderError(CODE_RENDER_HASH_MISMATCH, "回读 checklist.json 哈希不一致")
        reread_manifest = (staging / RENDER_MANIFEST_NAME).read_bytes()
        if _sha256(reread_manifest) != _sha256(
                canonical_json_bytes(render_manifest_payload(rendered))):
            raise RenderError(CODE_RENDER_HASH_MISMATCH, "回读 render_manifest.json 不一致")
        if after_write is not None:
            after_write(staging)
        if final_dir.exists() or final_dir.is_symlink():
            raise RenderError(
                CODE_RENDER_ALREADY_EXISTS, f"渲染目录已存在，拒绝覆盖：{final_dir}")
        os.replace(staging, final_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return WrittenRenderedReport(
        rendered=rendered, render_dir=final_dir,
        report_md_path=final_dir / REPORT_MD_NAME,
        checklist_path=final_dir / CHECKLIST_NAME,
        render_manifest_path=final_dir / RENDER_MANIFEST_NAME,
        render_sha256=rendered.render_sha256,
    )


def _reject_staging(raw: Path) -> Path:
    try:
        resolved = raw.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise RenderError(CODE_SYMLINK_ESCAPE, f"路径解析失败：{exc}") from exc
    for path in (raw, resolved):
        if any(part.startswith(STAGING_PREFIX) for part in path.parts):
            raise RenderError(
                CODE_RENDER_NOT_COMMITTED, f"拒绝读取未提交的暂存目录：{raw}")
    return resolved


def _require_file(path: Path, root: Path) -> None:
    if path.is_symlink():
        target = path.resolve(strict=False)
        if target.parent != root:
            raise RenderError(CODE_SYMLINK_ESCAPE, f"文件指向目录外：{path}")
    if not path.is_file():
        raise RenderError(CODE_RENDER_FILE_MISSING, f"文件缺失：{path}")


def _check_manifest_shape(manifest: dict[str, Any]) -> None:
    if set(manifest) != set(_MANIFEST_KEYS):
        raise RenderError(
            CODE_RENDER_MANIFEST_INVALID,
            f"render_manifest.json 必须为精确 13 键，实际 {sorted(manifest)}")
    if manifest["schema_version"] != RENDER_SCHEMA_VERSION \
            or manifest["object_name"] != RENDER_OBJECT:
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "render_manifest 身份字段不合法")
    for field in ("snapshot_manifest_sha256", "markdown_sha256", "checklist_sha256",
                  "render_sha256"):
        value = manifest[field]
        if not isinstance(value, str) or not _HEX64.match(value):
            raise RenderError(
                CODE_RENDER_MANIFEST_INVALID, f"{field} 必须为 64 位小写 hex")
    policy_sha = manifest["policy_events_sha256"]
    if policy_sha is not None and (not isinstance(policy_sha, str)
                                   or not _HEX64.match(policy_sha)):
        raise RenderError(
            CODE_RENDER_MANIFEST_INVALID, "policy_events_sha256 必须为 null 或 64 位 hex")
    if manifest["report_kind"] not in (KIND_FLASH, KIND_OFFICIAL, KIND_CORRECTION_NOTICE):
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "report_kind 不合法")
    if isinstance(manifest["report_version"], bool) \
            or not isinstance(manifest["report_version"], int):
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "report_version 必须为整数")
    for field in ("report_month", "as_of", "snapshot_generated_at"):
        value = manifest[field]
        if not isinstance(value, str) or not value:
            raise RenderError(CODE_RENDER_MANIFEST_INVALID, f"{field} 必须为非空字符串")
    try:
        date.fromisoformat(manifest["report_month"])
        as_of = datetime.fromisoformat(manifest["as_of"])
        generated_at = datetime.fromisoformat(manifest["snapshot_generated_at"])
    except ValueError as exc:
        raise RenderError(
            CODE_RENDER_MANIFEST_INVALID, f"时间字段无法解析：{exc}") from exc
    if as_of.tzinfo is None or generated_at.tzinfo is None:
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "时间字段必须带时区")
    if as_of > generated_at:
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "as_of 不得晚于 snapshot_generated_at")


def verify_rendered_report(render_dir: str | Path, *,
                           snapshot_dir: str | Path | None = None,
                           target_snapshot_dir: str | Path | None = None
                           ) -> VerifiedRenderedReport:
    """离线防篡改校验：三文件哈希、清单自洽、可选源快照联检。"""
    raw = Path(render_dir)
    resolved = _reject_staging(raw)
    if raw.is_symlink():
        raise RenderError(CODE_SYMLINK_ESCAPE, f"拒绝读取符号链接目录：{raw}")
    if not resolved.is_dir():
        raise RenderError(CODE_RENDER_FILE_MISSING, f"渲染目录不存在：{raw}")
    md_path = resolved / REPORT_MD_NAME
    checklist_path = resolved / CHECKLIST_NAME
    manifest_path = resolved / RENDER_MANIFEST_NAME
    for path in (md_path, checklist_path, manifest_path):
        _require_file(path, resolved)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RenderError(
            CODE_RENDER_MANIFEST_INVALID, f"render_manifest.json 解析失败：{exc}") from exc
    if not isinstance(manifest, dict):
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "render_manifest.json 必须为对象")
    _check_manifest_shape(manifest)
    if _sha256(md_path.read_bytes()) != manifest["markdown_sha256"]:
        raise RenderError(CODE_RENDER_HASH_MISMATCH, "report.md 哈希与清单不一致")
    checklist_bytes = checklist_path.read_bytes()
    if _sha256(checklist_bytes) != manifest["checklist_sha256"]:
        raise RenderError(CODE_RENDER_HASH_MISMATCH, "checklist.json 哈希与清单不一致")
    core = {k: manifest[k] for k in _CORE_KEYS}
    if _sha256(canonical_json_bytes(core)) != manifest["render_sha256"]:
        raise RenderError(CODE_RENDER_HASH_MISMATCH, "render_sha256 与 12 键核心清单不一致")
    try:
        checklist = json.loads(checklist_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RenderError(
            CODE_RENDER_MANIFEST_INVALID, f"checklist.json 解析失败：{exc}") from exc
    if not isinstance(checklist, dict):
        raise RenderError(CODE_RENDER_MANIFEST_INVALID, "checklist.json 必须为对象")
    for field in ("report_month", "report_kind", "report_version", "as_of",
                  "snapshot_generated_at", "rules_version",
                  "snapshot_manifest_sha256", "policy_events_sha256",
                  "markdown_sha256"):
        if checklist.get(field) != manifest[field]:
            raise RenderError(
                CODE_RENDER_MANIFEST_INVALID,
                f"checklist.{field}={checklist.get(field)!r} 与清单 {manifest[field]!r} 不一致")
    if snapshot_dir is not None:
        try:
            loaded = load_report_snapshot(
                snapshot_dir, target_snapshot_dir=target_snapshot_dir)
        except ViewError as exc:
            raise RenderError(
                CODE_RENDER_SNAPSHOT_LOAD_FAILED, f"{exc.code}: {exc.message}") from exc
        snapshot = loaded.snapshot
        pairs = {
            "snapshot_manifest_sha256": snapshot.manifest_sha256,
            "report_month": snapshot.report_month.isoformat(),
            "report_kind": snapshot.report_kind,
            "report_version": snapshot.report_version,
            "as_of": snapshot.as_of.isoformat(),
            "snapshot_generated_at": snapshot.generated_at.isoformat(),
        }
        for field, expected in pairs.items():
            if manifest[field] != expected:
                raise RenderError(
                    CODE_RENDER_SNAPSHOT_MISMATCH,
                    f"{field} 与源快照不一致（清单 {manifest[field]!r} vs 快照 {expected!r}）")
    return VerifiedRenderedReport(
        render_dir=resolved,
        report_kind=manifest["report_kind"],
        report_month=manifest["report_month"],
        report_version=manifest["report_version"],
        snapshot_manifest_sha256=manifest["snapshot_manifest_sha256"],
        markdown_sha256=manifest["markdown_sha256"],
        checklist_sha256=manifest["checklist_sha256"],
        render_sha256=manifest["render_sha256"],
        render_manifest=manifest,
        checklist=checklist,
    )


__all__ = [
    "CHECKLIST_NAME",
    "CODE_POLICY_EVENTS_INVALID",
    "CODE_POLICY_EVENTS_MISMATCH",
    "CODE_POLICY_EVENTS_MONTH_MISMATCH",
    "CODE_RENDER_ALREADY_EXISTS",
    "CODE_RENDER_BLOCKED_SNAPSHOT",
    "CODE_RENDER_FILE_MISSING",
    "CODE_RENDER_HASH_MISMATCH",
    "CODE_RENDER_INVALID_INPUT",
    "CODE_RENDER_MANIFEST_INVALID",
    "CODE_RENDER_NOT_COMMITTED",
    "CODE_RENDER_SNAPSHOT_LOAD_FAILED",
    "CODE_RENDER_SNAPSHOT_MISMATCH",
    "CODE_SYMLINK_ESCAPE",
    "COMBINED_PERIOD_DISCLAIMER",
    "CORRECTION_IMMUTABLE_DISCLAIMER",
    "OFFLINE_DRAFT_DISCLAIMER",
    "POLICY_EVENTS_OBJECT",
    "RENDER_MANIFEST_NAME",
    "RENDER_OBJECT",
    "RENDER_SCHEMA_VERSION",
    "REPORT_MD_NAME",
    "RenderedReport",
    "RenderError",
    "SAFE_NON_ESTIMATION_DISCLAIMER",
    "STAGING_PREFIX",
    "VerifiedRenderedReport",
    "WrittenRenderedReport",
    "YIELD_NO_STITCH_DISCLAIMER",
    "render_dir_for",
    "render_manifest_payload",
    "render_report",
    "verify_rendered_report",
    "write_rendered_report",
]
