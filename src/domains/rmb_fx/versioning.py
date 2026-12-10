"""共享选版内核：纯内存实现，不做任何持久化读写。

规则（规范 §3.2）：
1. 先筛 available_at <= as_of
2. 按对象类型 + logical_key() 分组（FX / SAFE / 宏观各自提供逻辑键）
3. 组内取 available_at 最新的候选；若同一 available_at 上出现内容签名不一致
   的多个版本且顺序无法核实 → VERSION_ORDER_UNVERIFIED，不得用 ID 字典序择真
4. 内容签名一致（内容与解释口径未变）的重复不触发冲突，按 release_id 稳定择一
5. 选中版本为 withdrawn 时返回 withdrawn 状态，不回退更早版本

不含（后续批次）：共同观测日缺报价、基线缺失、Flash/正式门禁。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

from src.domains.rmb_fx.contracts import ObservationStatus, Release


class VersionOrderUnverified(Exception):
    """同一逻辑键在同一可用时点存在内容不一致的多个版本，且修订顺序无法核实。"""

    code = "VERSION_ORDER_UNVERIFIED"

    def __init__(self, logical_key: tuple, release_ids: Sequence[str]) -> None:
        super().__init__(
            f"{self.code}: 逻辑键 {logical_key} 在同一 available_at 上存在不一致版本 "
            f"{sorted(release_ids)}"
        )
        self.logical_key = logical_key
        self.release_ids = tuple(sorted(release_ids))


class SelectionError(Exception):
    """选版输入本身不合法（对象不可选、发布记录缺失等）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Selection:
    """一条选中记录。payload 保留原契约对象，值语义由资产类别决定。"""

    payload: Any
    release_id: str
    status: ObservationStatus
    available_at: datetime

    @property
    def logical_key(self) -> tuple:
        return self.payload.logical_key()

    @property
    def value(self) -> float | None:
        """宏观/价格类对象返回单值；SAFE 双金额行返回 None（需读 payload）。"""
        return getattr(self.payload, "value", None)

    # 兼容早期调用方
    @property
    def series_id(self) -> str | None:
        return getattr(self.payload, "series_id", None)

    @property
    def period_start(self):
        return getattr(self.payload, "period_start", None)

    @property
    def period_end(self):
        return getattr(self.payload, "period_end", None)


def _logical_key_of(obj: Any) -> tuple:
    key_fn = getattr(obj, "logical_key", None)
    if key_fn is None:
        raise SelectionError(
            "NOT_SELECTABLE", f"{type(obj).__name__} 未提供 logical_key()，不能参与选版"
        )
    return key_fn()


def _signature_of(obj: Any) -> tuple:
    sig_fn = getattr(obj, "content_signature", None)
    if sig_fn is None:
        raise SelectionError(
            "NOT_SELECTABLE", f"{type(obj).__name__} 未提供 content_signature()，无法判断版本是否一致"
        )
    return sig_fn()


def select_as_of(
    objects: Iterable[Any],
    releases: Mapping[str, Release],
    as_of: datetime,
) -> list[Selection]:
    """返回 as_of 时点上、每个逻辑键各一条可读记录。"""
    if as_of.tzinfo is None or as_of.tzinfo.utcoffset(as_of) is None:
        raise SelectionError("AS_OF_NAIVE", "as_of 必须带时区")

    visible: dict[tuple, list[Any]] = {}
    for obj in objects:
        logical_key = _logical_key_of(obj)
        release_id = getattr(obj, "release_id", None)
        if release_id is None:
            raise SelectionError("RELEASE_MISSING", f"{obj.object_name} 缺少 release_id")
        release = releases.get(release_id)
        if release is None:
            raise SelectionError("RELEASE_MISSING", f"发布记录缺失: {release_id}")
        if release.available_at <= as_of:
            group_key = (getattr(obj, "object_name", type(obj).__name__), logical_key)
            visible.setdefault(group_key, []).append(obj)

    selections: list[Selection] = []
    for group_key in sorted(visible, key=repr):
        group = visible[group_key]
        latest_at = max(releases[o.release_id].available_at for o in group)
        candidates = [o for o in group if releases[o.release_id].available_at == latest_at]

        signatures = {_signature_of(o) for o in candidates}
        if len(signatures) > 1:
            raise VersionOrderUnverified(group_key[1], [o.release_id for o in candidates])

        chosen = sorted(candidates, key=lambda o: o.release_id)[0]
        selections.append(
            Selection(
                payload=chosen,
                release_id=chosen.release_id,
                status=chosen.status,
                available_at=latest_at,
            )
        )
    return selections


def select_one(
    objects: Iterable[Any],
    releases: Mapping[str, Release],
    as_of: datetime,
    logical_key: tuple,
    *,
    object_name: str | None = None,
) -> Selection | None:
    """按「对象类型 + logical_key」定位单条记录。

    先按类型与键过滤，再在过滤后的池里选版：池内其它类型的版本冲突不会污染结果。
    同形键命中多个对象类型时报 AMBIGUOUS_LOGICAL_KEY，必须显式给 object_name。
    """
    pool: list[Any] = []
    for obj in objects:
        name = getattr(obj, "object_name", type(obj).__name__)
        if object_name is not None and name != object_name:
            continue
        pool.append(obj)

    matches = [obj for obj in pool if _logical_key_of(obj) == logical_key]
    if not matches:
        return None

    names = {getattr(obj, "object_name", type(obj).__name__) for obj in matches}
    if len(names) > 1:
        raise SelectionError(
            "AMBIGUOUS_LOGICAL_KEY",
            f"logical_key {logical_key} 命中多个对象类型 {sorted(names)}，请指定 object_name",
        )

    picked = select_as_of(matches, releases, as_of)
    return picked[0] if picked else None


__all__ = [
    "Selection",
    "SelectionError",
    "VersionOrderUnverified",
    "select_as_of",
    "select_one",
]
