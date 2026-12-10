"""as_of 选版：纯内存实现，不做任何持久化读写。

规则（规范 §3.2）：
1. 先筛 available_at <= as_of
2. 按业务键 (series_id, period_start, period_end) 分组
3. 组内取 available_at 最新的候选；若同一 available_at 上出现内容不一致
   （value 或 status 不同）的多个版本且顺序无法核实 → VERSION_ORDER_UNVERIFIED，
   不得用 ID 字典序择真
4. 内容与状态完全一致的重复（同文件重抓）不触发冲突，按 release_id 稳定择一
5. 选中版本为 withdrawn 时返回 withdrawn 状态且无值，不回退更早版本

不含（后续批次）：共同观测日缺报价、基线缺失、Flash/正式门禁。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Mapping, Sequence

from src.domains.rmb_fx.contracts import MacroObservation, ObservationStatus, Release


class VersionOrderUnverified(Exception):
    """同一业务键在同一可用时点存在内容不一致的多个版本，且修订顺序无法核实。"""

    code = "VERSION_ORDER_UNVERIFIED"

    def __init__(self, business_key: tuple, release_ids: Sequence[str]) -> None:
        super().__init__(
            f"{self.code}: 业务键 {business_key} 在同一 available_at 上存在不一致版本 "
            f"{sorted(release_ids)}"
        )
        self.business_key = business_key
        self.release_ids = tuple(sorted(release_ids))


@dataclass(frozen=True)
class Selection:
    series_id: str
    period_start: date
    period_end: date
    release_id: str
    status: ObservationStatus
    available_at: datetime
    value: float | None


def _content_signature(obs: MacroObservation) -> tuple:
    """判断“是否同一内容的重复”只看向外可见的事实：值、状态与统计区间。"""
    return (obs.value, obs.status.value, obs.period_start, obs.period_end)


def select_as_of(
    observations: Iterable[MacroObservation],
    releases: Mapping[str, Release],
    as_of: datetime,
) -> list[Selection]:
    """返回 as_of 时点上、每个业务键各一条可读记录。"""
    if as_of.tzinfo is None or as_of.tzinfo.utcoffset(as_of) is None:
        raise ValueError("as_of 必须带时区")

        # 1) 按可用时点过滤
    visible: dict[tuple[str, date, date], list[MacroObservation]] = {}
    for obs in observations:
        release = releases.get(obs.release_id)
        if release is None:
            raise KeyError(f"release 缺失: {obs.release_id}")
        if release.available_at <= as_of:
            visible.setdefault((obs.series_id, obs.period_start, obs.period_end), []).append(obs)

    selections: list[Selection] = []
    for key in sorted(visible, key=lambda k: (k[0], k[1], k[2])):
        group = visible[key]
        latest_at = max(releases[o.release_id].available_at for o in group)
        candidates = [o for o in group if releases[o.release_id].available_at == latest_at]

        signatures = {_content_signature(o) for o in candidates}
        if len(signatures) > 1:
            raise VersionOrderUnverified(key, [o.release_id for o in candidates])

        chosen = sorted(candidates, key=lambda o: o.release_id)[0]
        selections.append(
            Selection(
                series_id=chosen.series_id,
                period_start=chosen.period_start,
                period_end=chosen.period_end,
                release_id=chosen.release_id,
                status=chosen.status,
                available_at=latest_at,
                value=chosen.value,
            )
        )
    return selections


def select_one(
    observations: Iterable[MacroObservation],
    releases: Mapping[str, Release],
    as_of: datetime,
    business_key: tuple[str, date, date],
) -> Selection | None:
    """按业务键取单条；尚不可见或不存在时返回 None（不伪造缺失语义）。"""
    for sel in select_as_of(observations, releases, as_of):
        if (sel.series_id, sel.period_start, sel.period_end) == business_key:
            return sel
    return None


__all__ = ["Selection", "VersionOrderUnverified", "select_as_of", "select_one"]
