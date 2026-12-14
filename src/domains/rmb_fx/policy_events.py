"""结构化人工政策事件清单（报告层人工输入，绝非数值观测表）。

层隔离：本模块只产出 ``report.policy_events`` 只读清单，绝写入 ``macro.observation``
或任何 Canonical 表；渲染与快照只能引用其 ``manifest_sha256``。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from src.domains.rmb_fx.contracts import Layer

POLICY_EVENTS_OBJECT = "report.policy_events"
POLICY_EVENTS_SCHEMA_VERSION = "v1"
POLICY_EVENTS_FILENAME = "policy_events.json"
STAGING_PREFIX = ".staging-"

ALLOWED_ECONOMIES: tuple[str, ...] = ("CN", "US", "GLOBAL")
ALLOWED_EVENT_TYPES: tuple[str, ...] = (
    "policy_rate",
    "rrr",
    "fx_policy",
    "fiscal",
    "trade",
    "forward_guidance",
    "other",
)

CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"
CODE_POLICY_EVENTS_MONTH_INVALID = "POLICY_EVENTS_MONTH_INVALID"
CODE_POLICY_EVENT_FIELD_INVALID = "POLICY_EVENT_FIELD_INVALID"
CODE_POLICY_EVENT_ENUM_INVALID = "POLICY_EVENT_ENUM_INVALID"
CODE_POLICY_EVENT_DATE_INVALID = "POLICY_EVENT_DATE_INVALID"
CODE_POLICY_EVENT_DUPLICATE_ID = "POLICY_EVENT_DUPLICATE_ID"
CODE_POLICY_EVENTS_ALREADY_EXISTS = "POLICY_EVENTS_ALREADY_EXISTS"
CODE_POLICY_EVENTS_NOT_COMMITTED = "POLICY_EVENTS_NOT_COMMITTED"
CODE_SYMLINK_ESCAPE = "SYMLINK_ESCAPE"
CODE_POLICY_EVENTS_FILE_MISSING = "POLICY_EVENTS_FILE_MISSING"
CODE_POLICY_EVENTS_HASH_MISMATCH = "POLICY_EVENTS_HASH_MISMATCH"

_MANIFEST_KEYS = (
    "schema_version", "object_name", "report_month", "events", "manifest_sha256",
)
_EVENT_KEYS = (
    "event_id", "economy", "event_type", "announced_date", "effective_date",
    "summary", "raw_source",
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class PolicyEventsError(Exception):
    """政策事件清单错误；``code`` 为稳定错码，``message`` 为可读说明。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PolicyEvent:
    """单条人工政策事件（结构化冻结，不含任何数值观测）。"""

    event_id: str
    economy: str
    event_type: str
    announced_date: date
    effective_date: date | None
    summary: str
    raw_source: str

    layer = Layer.REPORT
    object_name = POLICY_EVENTS_OBJECT

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "economy": self.economy,
            "event_type": self.event_type,
            "announced_date": self.announced_date.isoformat(),
            "effective_date": (
                self.effective_date.isoformat() if self.effective_date else None),
            "summary": self.summary,
            "raw_source": self.raw_source,
        }


@dataclass(frozen=True)
class PolicyEventsManifest:
    """一个报告月的人工政策事件清单（确定性排序 + 密码学哈希）。"""

    report_month: date
    events: tuple[PolicyEvent, ...]
    manifest_sha256: str
    schema_version: str = POLICY_EVENTS_SCHEMA_VERSION
    object_name: str = POLICY_EVENTS_OBJECT

    layer = Layer.REPORT
    object_name_static = POLICY_EVENTS_OBJECT

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "object_name": self.object_name,
            "report_month": self.report_month.isoformat(),
            "events": [event.to_dict() for event in self.events],
            "manifest_sha256": self.manifest_sha256,
        }


@dataclass(frozen=True)
class WrittenPolicyEvents:
    manifest: PolicyEventsManifest
    manifest_dir: Path
    manifest_path: Path
    manifest_sha256: str


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _is_plain_date(value: Any) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise PolicyEventsError(
            CODE_POLICY_EVENT_FIELD_INVALID,
            f"{field} 必须为非空、非纯空白且无首尾空白的字符串（收到 {value!r}）",
        )
    return value


def validate_policy_event(event: PolicyEvent) -> PolicyEvent:
    """单条事件八步校验（顺序固定）。"""
    if not isinstance(event, PolicyEvent):
        raise PolicyEventsError(
            CODE_POLICY_EVENT_FIELD_INVALID,
            f"事件必须为 PolicyEvent（收到 {type(event).__name__}）",
        )
    _require_text(event.event_id, "event_id")
    if not isinstance(event.economy, str) or event.economy not in ALLOWED_ECONOMIES:
        raise PolicyEventsError(
            CODE_POLICY_EVENT_ENUM_INVALID,
            f"economy 必须属于 {ALLOWED_ECONOMIES}（收到 {event.economy!r}）",
        )
    if not isinstance(event.event_type, str) or event.event_type not in ALLOWED_EVENT_TYPES:
        raise PolicyEventsError(
            CODE_POLICY_EVENT_ENUM_INVALID,
            f"event_type 必须属于 {ALLOWED_EVENT_TYPES}（收到 {event.event_type!r}）",
        )
    if not _is_plain_date(event.announced_date):
        raise PolicyEventsError(
            CODE_POLICY_EVENT_DATE_INVALID,
            f"announced_date 必须为纯 date（收到 {event.announced_date!r}）",
        )
    if event.effective_date is not None and not _is_plain_date(event.effective_date):
        raise PolicyEventsError(
            CODE_POLICY_EVENT_DATE_INVALID,
            f"effective_date 必须为纯 date 或 None（收到 {event.effective_date!r}）",
        )
    _require_text(event.summary, "summary")
    _require_text(event.raw_source, "raw_source")
    return event


def _order_key(event: PolicyEvent) -> tuple:
    return (event.announced_date, event.economy, event.event_id)


def _manifest_sha256(report_month: date, events: Sequence[PolicyEvent],
                     schema_version: str, object_name: str) -> str:
    preimage = {
        "schema_version": schema_version,
        "object_name": object_name,
        "report_month": report_month.isoformat(),
        "events": [event.to_dict() for event in events],
    }
    return hashlib.sha256(_canonical_json_bytes(preimage)).hexdigest()


def _require_month(value: Any, field: str = "report_month") -> date:
    if not _is_plain_date(value) or value.day != 1:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_MONTH_INVALID,
            f"{field} 必须为自然月月初的纯 date（收到 {value!r}）",
        )
    return value


def build_policy_events_manifest(
        report_month: date, events: Sequence[PolicyEvent]) -> PolicyEventsManifest:
    """校验并冻结一个月的人工政策事件清单。"""
    _require_month(report_month)
    if isinstance(events, (str, bytes)) or not isinstance(events, Sequence):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"events 必须为 PolicyEvent 序列（收到 {type(events).__name__}）",
        )
    seen: set[str] = set()
    checked: list[PolicyEvent] = []
    for event in events:
        validate_policy_event(event)
        if event.event_id in seen:
            raise PolicyEventsError(
                CODE_POLICY_EVENT_DUPLICATE_ID,
                f"event_id 重复：{event.event_id!r}（不静默覆盖或丢弃）",
            )
        seen.add(event.event_id)
        checked.append(event)
    ordered = tuple(sorted(checked, key=_order_key))
    sha = _manifest_sha256(report_month, ordered, POLICY_EVENTS_SCHEMA_VERSION,
                           POLICY_EVENTS_OBJECT)
    return PolicyEventsManifest(
        report_month=report_month, events=ordered, manifest_sha256=sha,
    )


def parse_policy_events_dict(payload: Any) -> PolicyEventsManifest:
    """从外部 JSON 对象严格解析清单；校验结构、顺序、去重与哈希自洽。"""
    if not isinstance(payload, dict):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"清单必须为 JSON 对象（收到 {type(payload).__name__}）",
        )
    if set(payload) != set(_MANIFEST_KEYS):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"清单顶层必须为精确 5 键，实际 {sorted(payload)}",
        )
    if payload["schema_version"] != POLICY_EVENTS_SCHEMA_VERSION:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"schema_version 必须为 {POLICY_EVENTS_SCHEMA_VERSION!r}"
            f"（收到 {payload['schema_version']!r}）",
        )
    if payload["object_name"] != POLICY_EVENTS_OBJECT:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"object_name 必须为 {POLICY_EVENTS_OBJECT!r}"
            f"（收到 {payload['object_name']!r}）",
        )
    raw_month = payload["report_month"]
    if not isinstance(raw_month, str) or not _ISO_DATE.match(raw_month):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_MONTH_INVALID,
            f"report_month 必须为 YYYY-MM-DD 字符串（收到 {raw_month!r}）",
        )
    try:
        report_month = date.fromisoformat(raw_month)
    except ValueError as exc:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_MONTH_INVALID,
            f"report_month 无法解析：{exc}",
        ) from exc
    _require_month(report_month)
    recorded = payload["manifest_sha256"]
    if not isinstance(recorded, str) or not _HEX64.match(recorded):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            "manifest_sha256 必须为 64 位小写 hex",
        )
    raw_events = payload["events"]
    if not isinstance(raw_events, list):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"events 必须为列表（收到 {type(raw_events).__name__}）",
        )
    events: list[PolicyEvent] = []
    seen: set[str] = set()
    for idx, raw in enumerate(raw_events):
        if not isinstance(raw, dict) or set(raw) != set(_EVENT_KEYS):
            raise PolicyEventsError(
                CODE_POLICY_EVENTS_INVALID,
                f"events[{idx}] 必须为精确 7 键对象",
            )
        for field in ("announced_date", "effective_date"):
            raw_value = raw[field]
            if raw_value is None:
                if field == "announced_date":
                    raise PolicyEventsError(
                        CODE_POLICY_EVENT_DATE_INVALID,
                        f"events[{idx}].announced_date 不得为 null",
                    )
                continue
            if not isinstance(raw_value, str) or not _ISO_DATE.match(raw_value):
                raise PolicyEventsError(
                    CODE_POLICY_EVENT_DATE_INVALID,
                    f"events[{idx}].{field} 必须为 YYYY-MM-DD 字符串"
                    f"（收到 {raw_value!r}；含时间成分的 datetime 字符串一概拒绝）",
                )
            try:
                date.fromisoformat(raw_value)
            except ValueError as exc:
                raise PolicyEventsError(
                    CODE_POLICY_EVENT_DATE_INVALID,
                    f"events[{idx}].{field} 无法解析：{exc}",
                ) from exc
        event = PolicyEvent(
            event_id=raw["event_id"],
            economy=raw["economy"],
            event_type=raw["event_type"],
            announced_date=date.fromisoformat(raw["announced_date"]),
            effective_date=(
                date.fromisoformat(raw["effective_date"])
                if raw["effective_date"] else None),
            summary=raw["summary"],
            raw_source=raw["raw_source"],
        )
        validate_policy_event(event)
        if event.event_id in seen:
            raise PolicyEventsError(
                CODE_POLICY_EVENT_DUPLICATE_ID,
                f"event_id 重复：{event.event_id!r}",
            )
        seen.add(event.event_id)
        events.append(event)
    for prev, curr in zip(events, events[1:]):
        if _order_key(prev) >= _order_key(curr):
            raise PolicyEventsError(
                CODE_POLICY_EVENTS_INVALID,
                "events 必须严格按 (announced_date, economy, event_id) 升序，"
                f"实际 {prev.event_id!r} 未早于 {curr.event_id!r}",
            )
    recomputed = _manifest_sha256(
        report_month, events, payload["schema_version"], payload["object_name"])
    if recomputed != recorded:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_HASH_MISMATCH,
            f"manifest_sha256 与内容不一致：记录 {recorded}，实算 {recomputed}",
        )
    return PolicyEventsManifest(
        report_month=report_month, events=tuple(events), manifest_sha256=recorded,
    )


def write_policy_events_manifest(
        manifest: PolicyEventsManifest, out_dir: str | Path, *,
        after_write: Callable[[Path], None] | None = None) -> WrittenPolicyEvents:
    """暂存 → 回读校验 → 原子落盘；同路径已存在拒绝覆盖。"""
    if not isinstance(manifest, PolicyEventsManifest):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID,
            f"manifest 必须为 PolicyEventsManifest（收到 {type(manifest).__name__}）",
        )
    validated = parse_policy_events_dict(manifest.to_dict())
    final_dir = (Path(out_dir) / POLICY_EVENTS_OBJECT
                 / f"{validated.report_month:%Y-%m}")
    final_path = final_dir / POLICY_EVENTS_FILENAME
    if final_dir.exists() or final_dir.is_symlink():
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_ALREADY_EXISTS,
            f"清单目录已存在，拒绝覆盖：{final_dir}",
        )
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = final_dir.parent / f"{STAGING_PREFIX}{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True)
        (staging / POLICY_EVENTS_FILENAME).write_bytes(
            _canonical_json_bytes(validated.to_dict()))
        reread = parse_policy_events_dict(
            json.loads((staging / POLICY_EVENTS_FILENAME).read_text(encoding="utf-8")))
        if reread.manifest_sha256 != validated.manifest_sha256:
            raise PolicyEventsError(
                CODE_POLICY_EVENTS_HASH_MISMATCH,
                "回读 manifest_sha256 与写入值不一致",
            )
        if after_write is not None:
            after_write(staging)
        if final_dir.exists() or final_dir.is_symlink():
            raise PolicyEventsError(
                CODE_POLICY_EVENTS_ALREADY_EXISTS,
                f"清单目录已存在，拒绝覆盖：{final_dir}",
            )
        os.replace(staging, final_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return WrittenPolicyEvents(
        manifest=validated, manifest_dir=final_dir, manifest_path=final_path,
        manifest_sha256=validated.manifest_sha256,
    )


def _reject_staging(raw: Path) -> None:
    try:
        resolved = raw.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise PolicyEventsError(
            CODE_SYMLINK_ESCAPE, f"路径解析失败：{exc}") from exc
    candidates = list(raw.parts) + list(resolved.parts)
    if any(part.startswith(STAGING_PREFIX) for part in candidates):
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_NOT_COMMITTED,
            f"拒绝读取未提交的暂存目录：{raw}",
        )


def load_policy_events_manifest(
        manifest_dir_or_file: str | Path) -> PolicyEventsManifest:
    """只读加载并防篡改校验；拒 staging、拒符号链接外逃。"""
    raw = Path(manifest_dir_or_file)
    _reject_staging(raw)
    if raw.is_symlink():
        raise PolicyEventsError(
            CODE_SYMLINK_ESCAPE, f"拒绝读取符号链接：{raw}")
    if not raw.exists():
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_FILE_MISSING, f"清单路径不存在：{raw}")
    if raw.is_dir():
        path = raw / POLICY_EVENTS_FILENAME
        if path.is_symlink():
            target = path.resolve(strict=False)
            if target.parent != raw.resolve(strict=False):
                raise PolicyEventsError(
                    CODE_SYMLINK_ESCAPE,
                    f"清单文件指向目录外：{path}",
                )
        if not path.is_file():
            raise PolicyEventsError(
                CODE_POLICY_EVENTS_FILE_MISSING, f"清单文件缺失：{path}")
    else:
        path = raw
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyEventsError(
            CODE_POLICY_EVENTS_INVALID, f"清单无法解析：{exc}") from exc
    return parse_policy_events_dict(payload)


__all__ = [
    "ALLOWED_ECONOMIES",
    "ALLOWED_EVENT_TYPES",
    "CODE_POLICY_EVENTS_ALREADY_EXISTS",
    "CODE_POLICY_EVENTS_FILE_MISSING",
    "CODE_POLICY_EVENTS_HASH_MISMATCH",
    "CODE_POLICY_EVENTS_INVALID",
    "CODE_POLICY_EVENTS_MONTH_INVALID",
    "CODE_POLICY_EVENTS_NOT_COMMITTED",
    "CODE_POLICY_EVENT_DATE_INVALID",
    "CODE_POLICY_EVENT_DUPLICATE_ID",
    "CODE_POLICY_EVENT_ENUM_INVALID",
    "CODE_POLICY_EVENT_FIELD_INVALID",
    "CODE_SYMLINK_ESCAPE",
    "POLICY_EVENTS_FILENAME",
    "POLICY_EVENTS_OBJECT",
    "POLICY_EVENTS_SCHEMA_VERSION",
    "PolicyEvent",
    "PolicyEventsError",
    "PolicyEventsManifest",
    "STAGING_PREFIX",
    "WrittenPolicyEvents",
    "build_policy_events_manifest",
    "load_policy_events_manifest",
    "parse_policy_events_dict",
    "validate_policy_event",
    "write_policy_events_manifest",
]
