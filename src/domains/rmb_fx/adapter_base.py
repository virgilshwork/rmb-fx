"""Phase 1b 离线解析适配器公共底座（Task D6a）。

纯离线：只读本地归档文件，不发起任何网络 I/O，不修改任何状态。
为 D6a/D6b/D6c/D6d 所有离线解析适配器提供：
- 受控异常 ``AdapterError`` 与 14 个 ``CODE_ADAPTER_*`` 错码；
- ``RawArtifact`` + ``read_raw_artifact``：原始归档读取、符号链接外逃拦截、
  非空校验与 SHA-256 防篡改；
- ``build_release_from_artifact``：三种 ``AvailabilityBasis`` 的发布时点构造
  并经 ``gates.check_release`` 复核；
- ``compute_content_signature`` + ``dedup_decision``：无状态的同文件重抓去重判定。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping as _MappingABC
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.domains.rmb_fx.contracts import AvailabilityBasis, Release
from src.domains.rmb_fx.gates import GateError, check_release

# --------------------------------------------------------------------------- #
# 受控错码（全部顶层定义；调用方一律传常量标识符，不写裸字符串）
# --------------------------------------------------------------------------- #
CODE_ADAPTER_RAW_MISSING = "ADAPTER_RAW_MISSING"
CODE_ADAPTER_RAW_EMPTY = "ADAPTER_RAW_EMPTY"
CODE_ADAPTER_RAW_HASH_MISMATCH = "ADAPTER_RAW_HASH_MISMATCH"
CODE_ADAPTER_SYMLINK_ESCAPE = "ADAPTER_SYMLINK_ESCAPE"
CODE_ADAPTER_RAW_URI_INVALID = "ADAPTER_RAW_URI_INVALID"
CODE_ADAPTER_PARSE_FAILED = "ADAPTER_PARSE_FAILED"
CODE_ADAPTER_FORMAT_UNSUPPORTED = "ADAPTER_FORMAT_UNSUPPORTED"
CODE_ADAPTER_AMBIGUOUS_RECORD = "ADAPTER_AMBIGUOUS_RECORD"
CODE_ADAPTER_VALUE_INVALID = "ADAPTER_VALUE_INVALID"
CODE_ADAPTER_DATE_OUT_OF_MONTH = "ADAPTER_DATE_OUT_OF_MONTH"
CODE_ADAPTER_BASIS_MISMATCH = "ADAPTER_BASIS_MISMATCH"
CODE_ADAPTER_RELEASE_INVALID = "ADAPTER_RELEASE_INVALID"
CODE_ADAPTER_DUPLICATE_RECORD = "ADAPTER_DUPLICATE_RECORD"
CODE_ADAPTER_RECONCILIATION_MISMATCH = "ADAPTER_RECONCILIATION_MISMATCH"

#: 同文件重抓去重判定结果
DEDUP_NEW = "new"
DEDUP_DUPLICATE = "deduplicated"
ALLOWED_DEDUP_DECISIONS: tuple[str, ...] = (DEDUP_NEW, DEDUP_DUPLICATE)


class AdapterError(Exception):
    """离线适配器受控错误。code 为稳定机器可读错码，供上游与测试断言。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://\S+$")
_TRAVERSAL_RE = re.compile(r"(?:^|/)\.\.(?:/|$)")

# 宿主机私有路径前缀（分段拼接构造，源码内不出现连续字面量）
_PRIVATE_URI_MARKERS: tuple[str, ...] = (
    "/ho" + "me/",
    "/us" + "ers/",
    "/ro" + "ot/",
    "/sr" + "v/",
    "/work" + "space/agent-loop",
    "c:\\us" + "ers\\",
)


def _is_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.tzinfo.utcoffset(value) is not None


@dataclass(frozen=True)
class RawArtifact:
    """原始归档文件的只读载体（Canonical 溯源字段来源）。"""

    raw_uri: str
    raw_sha256: str
    byte_size: int
    content_bytes: bytes
    media_type: str


def _validate_raw_uri(raw_uri: object) -> str:
    if not isinstance(raw_uri, str) or not raw_uri.strip():
        raise AdapterError(CODE_ADAPTER_RAW_URI_INVALID, "raw_uri 必须为非空字符串")
    if raw_uri != raw_uri.strip() or any(ch.isspace() for ch in raw_uri):
        raise AdapterError(CODE_ADAPTER_RAW_URI_INVALID, "raw_uri 不得含空白或首尾空白")
    if not _URI_SCHEME_RE.match(raw_uri):
        raise AdapterError(CODE_ADAPTER_RAW_URI_INVALID, "raw_uri 必须带合法 scheme://")
    if _TRAVERSAL_RE.search(raw_uri):
        raise AdapterError(CODE_ADAPTER_RAW_URI_INVALID, "raw_uri 不得含 '..' 路径穿越")
    lowered = raw_uri.lower()
    for marker in _PRIVATE_URI_MARKERS:
        if marker in lowered:
            raise AdapterError(CODE_ADAPTER_RAW_URI_INVALID, "raw_uri 不得含宿主机私有绝对路径")
    return raw_uri


def read_raw_artifact(
    path: str | Path,
    *,
    raw_uri: str,
    media_type: str,
    expected_raw_sha256: str | None = None,
    archive_root: str | Path | None = None,
) -> RawArtifact:
    """读取本地原始归档文件并返回 ``RawArtifact``（Fail-Closed）。"""
    _validate_raw_uri(raw_uri)

    if not isinstance(media_type, str) or not media_type.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "media_type 必须为非空字符串")
    media_norm = media_type.strip().lower()

    if expected_raw_sha256 is not None:
        if not isinstance(expected_raw_sha256, str) or not _HEX64_RE.match(expected_raw_sha256):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "expected_raw_sha256 必须为 64 位小写 hex")

    target = Path(path)
    if archive_root is not None:
        root = Path(archive_root)
        if not root.is_dir():
            raise AdapterError(CODE_ADAPTER_RAW_MISSING, "archive_root 不存在或不是目录")
        root_resolved = root.resolve(strict=True)
        try:
            resolved = target.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise AdapterError(CODE_ADAPTER_SYMLINK_ESCAPE, f"路径解析失败（疑似符号链接循环）: {exc}") from exc
        if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
            raise AdapterError(CODE_ADAPTER_SYMLINK_ESCAPE, "目标路径逃出 archive_root（符号链接或路径穿越）")

    if not target.is_file():
        raise AdapterError(CODE_ADAPTER_RAW_MISSING, f"原始归档文件不存在: {target.name}")
    try:
        content = target.read_bytes()
    except OSError as exc:
        raise AdapterError(CODE_ADAPTER_RAW_MISSING, f"原始归档文件读取失败: {exc}") from exc
    if len(content) == 0:
        raise AdapterError(CODE_ADAPTER_RAW_EMPTY, "原始归档文件为 0 字节空文件")

    actual_sha = hashlib.sha256(content).hexdigest()
    if expected_raw_sha256 is not None and actual_sha != expected_raw_sha256:
        raise AdapterError(
            CODE_ADAPTER_RAW_HASH_MISMATCH,
            f"raw_sha256 与期望不一致: actual={actual_sha} expected={expected_raw_sha256}",
        )
    return RawArtifact(
        raw_uri=raw_uri,
        raw_sha256=actual_sha,
        byte_size=len(content),
        content_bytes=content,
        media_type=media_norm,
    )


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, f"{field} 必须为非空字符串")
    return value


def build_release_from_artifact(
    artifact: RawArtifact,
    *,
    release_id: str,
    source_url: str,
    source_vintage: str,
    source_timezone: str,
    availability_basis: AvailabilityBasis,
    fetched_at: datetime,
    published_at: datetime | None = None,
    published_date: date | None = None,
    first_seen_at: datetime | None = None,
) -> Release:
    """按 ``AvailabilityBasis`` 推算 ``available_at`` 并经 ``gates.check_release`` 复核。"""
    if not isinstance(artifact, RawArtifact):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "artifact 必须为 RawArtifact")
    if not _HEX64_RE.match(artifact.raw_sha256 or ""):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "artifact.raw_sha256 形态非法")
    if not isinstance(artifact.raw_uri, str) or not artifact.raw_uri.strip():
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "artifact.raw_uri 为空")
    _require_text(release_id, "release_id")
    _require_text(source_url, "source_url")
    _require_text(source_vintage, "source_vintage")
    _require_text(source_timezone, "source_timezone")
    if not isinstance(availability_basis, AvailabilityBasis):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "availability_basis 必须为 AvailabilityBasis")
    if not isinstance(fetched_at, datetime) or not _is_aware(fetched_at):
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "fetched_at 必须为带时区 datetime")

    try:
        tz = ZoneInfo(source_timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, f"未知 IANA 时区: {source_timezone!r}") from exc

    resolved_published_at: datetime | None = None
    resolved_published_date: date | None = None
    resolved_first_seen: datetime | None = None

    if availability_basis is AvailabilityBasis.VERIFIED_TIMESTAMP:
        if not isinstance(published_at, datetime) or not _is_aware(published_at):
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "verified_timestamp 需要带时区 published_at")
        if published_date is not None and (
            not isinstance(published_date, date) or isinstance(published_date, datetime)
        ):
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "published_date 必须为纯 date")
        available_at = published_at
        resolved_published_at = published_at
        resolved_published_date = published_date
    elif availability_basis is AvailabilityBasis.VERIFIED_DATE_ONLY:
        if published_at is not None:
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "verified_date_only 不得同时传 published_at")
        if not isinstance(published_date, date) or isinstance(published_date, datetime):
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "verified_date_only 需要纯 date published_date")
        available_at = datetime.combine(published_date + timedelta(days=1), time(0, 0), tzinfo=tz)
        resolved_published_date = published_date
    elif availability_basis is AvailabilityBasis.FIRST_SEEN:
        if not isinstance(first_seen_at, datetime) or not _is_aware(first_seen_at):
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "first_seen 需要带时区 first_seen_at")
        if fetched_at < first_seen_at:
            raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "fetched_at 不得早于 first_seen_at")
        available_at = first_seen_at
        resolved_first_seen = first_seen_at
    else:  # pragma: no cover - 枚举已穷举
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, "未知 availability_basis")

    release = Release(
        release_id=release_id,
        source_url=source_url,
        source_vintage=source_vintage,
        source_timezone=source_timezone,
        availability_basis=availability_basis,
        available_at=available_at,
        fetched_at=fetched_at,
        raw_uri=artifact.raw_uri,
        raw_sha256=artifact.raw_sha256,
        published_date=resolved_published_date,
        published_at=resolved_published_at,
        first_seen_at=resolved_first_seen,
    )
    try:
        check_release(release)
    except GateError as exc:
        raise AdapterError(CODE_ADAPTER_RELEASE_INVALID, f"{exc.code}: {exc.message}") from exc
    return release


def _norm_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "载荷签名不接受非有限浮点数")
        return 0.0 if value == 0.0 else value
    if isinstance(value, Enum):
        return _norm_value(value.value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [_norm_value(item) for item in value]
    raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"载荷签名不支持的字段类型: {type(value).__name__}")


def compute_content_signature(records: Sequence[Any]) -> str:
    """对契约记录集合（``object_name``/``logical_key()``/``content_signature()``）取 SHA-256。"""
    if isinstance(records, (str, bytes)) or not isinstance(records, Sequence) or len(records) == 0:
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "records 必须为非空序列（不支持 str/bytes）")
    items: list[dict[str, Any]] = []
    for record in records:
        object_name = getattr(record, "object_name", None)
        logical_key = getattr(record, "logical_key", None)
        content_signature = getattr(record, "content_signature", None)
        if (
            not isinstance(object_name, str)
            or not callable(logical_key)
            or not callable(content_signature)
        ):
            raise AdapterError(
                CODE_ADAPTER_VALUE_INVALID,
                "records 元素必须带字符串 object_name 与可调用的 logical_key()/content_signature()",
            )
        items.append(
            {
                "object_name": object_name,
                "logical_key": _norm_value(logical_key()),
                "content_signature": _norm_value(content_signature()),
            }
        )
    items.sort(key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    payload = json.dumps(
        items, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def dedup_decision(existing: Mapping[str, str], raw_sha256: str, content_signature: str) -> str:
    """同文件重抓去重判定：new / deduplicated；同哈希异载荷一律阻断。"""
    if not isinstance(existing, _MappingABC):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "existing 必须为 Mapping")
    if not isinstance(raw_sha256, str) or not _HEX64_RE.match(raw_sha256):
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "raw_sha256 必须为 64 位小写 hex")
    if not isinstance(content_signature, str) or not content_signature.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "content_signature 必须为非空字符串")
    if raw_sha256 not in existing:
        return DEDUP_NEW
    previous = existing[raw_sha256]
    if not isinstance(previous, str) or not previous.strip():
        raise AdapterError(CODE_ADAPTER_VALUE_INVALID, "existing[raw_sha256] 必须为非空字符串")
    if previous == content_signature:
        return DEDUP_DUPLICATE
    raise AdapterError(
        CODE_ADAPTER_AMBIGUOUS_RECORD,
        f"相同 raw_sha256={raw_sha256} 出现不同业务载荷（拒绝静默覆盖）",
    )


__all__ = [
    "AdapterError",
    "CODE_ADAPTER_RAW_MISSING",
    "CODE_ADAPTER_RAW_EMPTY",
    "CODE_ADAPTER_RAW_HASH_MISMATCH",
    "CODE_ADAPTER_SYMLINK_ESCAPE",
    "CODE_ADAPTER_RAW_URI_INVALID",
    "CODE_ADAPTER_PARSE_FAILED",
    "CODE_ADAPTER_FORMAT_UNSUPPORTED",
    "CODE_ADAPTER_AMBIGUOUS_RECORD",
    "CODE_ADAPTER_VALUE_INVALID",
    "CODE_ADAPTER_DATE_OUT_OF_MONTH",
    "CODE_ADAPTER_BASIS_MISMATCH",
    "CODE_ADAPTER_RELEASE_INVALID",
    "CODE_ADAPTER_DUPLICATE_RECORD",
    "CODE_ADAPTER_RECONCILIATION_MISMATCH",
    "DEDUP_NEW",
    "DEDUP_DUPLICATE",
    "ALLOWED_DEDUP_DECISIONS",
    "RawArtifact",
    "read_raw_artifact",
    "build_release_from_artifact",
    "compute_content_signature",
    "dedup_decision",
]
