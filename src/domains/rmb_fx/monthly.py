"""月报数据契约（隔离验收用）：月份与 as_of 分离，按 release.available_at 取可见值。

口径
- 报告月份：`month` 的自然月（period_start = 月初，period_end = 月末）。
- 截止时刻 as_of：月末最后一天 23:59:59.999999，时区固定 UTC+08:00（Asia/Shanghai 无夏令时），
  **边界包含**（available_at <= as_of 才可见）。
- 选版依据是 release.available_at；批次 published_at 不参与。
- 结果三态分开报：value / withdrawn / missing。
  * withdrawn：截止时刻可见的最新版本已撤回 → value = None，不复活旧值；
  * missing：目标期间在截止时刻没有任何可见版本 → 不借其他期间补值、不回退到更早期间。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from src.domains.rmb_fx.view import ViewStore

#: 固定 UTC+8（Asia/Shanghai 无夏令时，避免依赖镜像内 tzdata）
TZ = timezone(timedelta(hours=8), "UTC+08:00")
TZ_LABEL = "UTC+08:00 (Asia/Shanghai, no DST)"

STATE_VALUE = "value"
STATE_WITHDRAWN = "withdrawn"
STATE_SUPPRESSED = "suppressed"
STATE_MISSING = "missing"

#: 1–2 月合并期展示标签（短破折号 U+2013）
COMBINED_PERIOD_LABEL = "1–2 月"
#: 同比类宏观指标两期变动单位
UNIT_PP = "pp"

DISPLAY_REPORTED = "reported"
DISPLAY_PENDING_RELEASE = "pending_release"
DISPLAY_WITHDRAWN = "withdrawn"
DISPLAY_SUPPRESSED = "suppressed"
DISPLAY_INVALID = "invalid"

#: 上期参考值标签（明确非本月值、不参与归因）
PRIOR_REFERENCE_LABEL = "非本月值"


class MonthlyError(Exception):
    """月报取值的显式错误（同一 available_at 载荷冲突等）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MonthWindow:
    month: date
    period_start: date
    period_end: date
    cutoff: datetime
    cutoff_inclusive: bool = True

    def to_json(self) -> dict[str, Any]:
        return {
            "month": self.month.isoformat(),
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "as_of": self.cutoff.isoformat(),
            "timezone": TZ_LABEL,
            "cutoff_inclusive": self.cutoff_inclusive,
        }


def month_window(month: date) -> MonthWindow:
    """报告月份 → 期间边界与月末截止时刻（含边界）。"""
    first = month.replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    last = next_first - timedelta(days=1)
    cutoff = datetime(last.year, last.month, last.day, 23, 59, 59, 999999, tzinfo=TZ)
    return MonthWindow(month=first, period_start=first, period_end=last, cutoff=cutoff)


@dataclass(frozen=True)
class MonthlyValue:
    series_id: str
    month: date
    as_of: datetime
    state: str
    value: float | None
    release_id: str | None
    available_at: datetime | None
    source: str

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "state": self.state,
            "value": self.value,
            "release_id": self.release_id,
            "available_at": self.available_at.isoformat() if self.available_at else None,
            "selection_basis": self.source,
        }


def _is_finite_real(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _canonical_number(value: Any) -> tuple:
    """载荷归一：None / NaN / 实数各成形态，供同刻多载荷判定使用。"""
    if value is None:
        return ("none",)
    if isinstance(value, bool):
        return ("bool", bool(value))
    if isinstance(value, float) and math.isnan(value):
        return ("nan",)
    if isinstance(value, (int, float)):
        return ("value", float(value))
    return ("other", repr(value))


def _shift_month(first: date, delta_months: int) -> date:
    total = first.year * 12 + (first.month - 1) + delta_months
    year, month = divmod(total, 12)
    return date(year, month + 1, 1)


@dataclass(frozen=True)
class StepRateValue:
    """E 频阶梯序列的月末选版结果（期初=期末的生效日节点）。"""

    series_id: str
    month: date
    as_of: datetime
    state: str
    value: float | None
    effective_date: date | None
    release_id: str | None
    available_at: datetime | None
    source: str

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "state": self.state,
            "value": self.value,
            "effective_date": (
                self.effective_date.isoformat() if self.effective_date else None),
            "release_id": self.release_id,
            "available_at": (
                self.available_at.isoformat() if self.available_at else None),
            "selection_basis": self.source,
        }


@dataclass(frozen=True)
class CombinedPeriodValue:
    """1–2 月合并期的显式读取结果。"""

    series_id: str
    month: date
    period_start: date
    period_end: date
    as_of: datetime
    state: str
    value: float | None
    release_id: str | None
    available_at: datetime | None
    source: str
    period_label: str = COMBINED_PERIOD_LABEL
    is_combined_period: bool = True

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "period_label": self.period_label,
            "is_combined_period": self.is_combined_period,
            "as_of": self.as_of.isoformat(),
            "state": self.state,
            "value": self.value,
            "release_id": self.release_id,
            "available_at": (
                self.available_at.isoformat() if self.available_at else None),
            "selection_basis": self.source,
        }


@dataclass(frozen=True)
class PpChangeValue:
    """同比类指标两期百分点变动（unit = "pp"，不做百分比）。"""

    series_id: str
    month: date
    base_month: date
    as_of: datetime
    cutoff_source: str
    unit: str
    status: str
    base_state: str
    current_state: str
    base_value: float | None
    current_value: float | None
    pp_change: float | None
    base_release_id: str | None
    current_release_id: str | None
    blocker_code: str | None
    blocker_detail: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "base_month": self.base_month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "cutoff_source": self.cutoff_source,
            "unit": self.unit,
            "status": self.status,
            "base_state": self.base_state,
            "current_state": self.current_state,
            "base_value": self.base_value,
            "current_value": self.current_value,
            "pp_change": self.pp_change,
            "base_release_id": self.base_release_id,
            "current_release_id": self.current_release_id,
            "blocker_code": self.blocker_code,
            "blocker_detail": self.blocker_detail,
        }


@dataclass(frozen=True)
class MacroWithPriorValue:
    """当月取值 + 展示态 + 非本月上期参考（不参与归因）。"""

    series_id: str
    month: date
    as_of: datetime
    state: str
    value: float | None
    release_id: str | None
    available_at: datetime | None
    source: str
    display_status: str
    prior_reference: dict[str, Any] | None

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "state": self.state,
            "value": self.value,
            "release_id": self.release_id,
            "available_at": (
                self.available_at.isoformat() if self.available_at else None),
            "selection_basis": self.source,
            "display_status": self.display_status,
            "prior_reference": (
                dict(self.prior_reference) if self.prior_reference is not None else None),
        }


class MonthlyReport:
    """月报取值：只读已加载视图，不访问批次目录，不自动发现批次。"""

    def __init__(self, store: ViewStore) -> None:
        self._store = store

    def window(self, month: date) -> MonthWindow:
        return month_window(month)

    def get(self, series_id: str, month: date, *, as_of: datetime | None = None) -> MonthlyValue:
        """当月取值。`month` 是报告月份，`as_of` 是显式截面时刻（缺省用月末截止时刻）。"""
        window = month_window(month)
        cutoff = as_of or window.cutoff
        if cutoff.tzinfo is None:
            raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")
        # 直接取该期间全部可见行（不止选版赢家），才能发现同一 available_at 的不同载荷
        cur = self._store.conn.execute(
            """
            SELECT o.release_id, o.status, o.value, r.available_at_iso, r.available_at_epoch
            FROM obs o JOIN release r USING (release_id)
            WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ?
              AND r.available_at_epoch <= ?
            ORDER BY r.available_at_epoch DESC, o.release_id DESC
            """,
            [series_id, window.period_start, window.period_end, cutoff.timestamp()],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]
        if not rows:
            return MonthlyValue(
                series_id=series_id,
                month=window.month,
                as_of=cutoff,
                state=STATE_MISSING,
                value=None,
                release_id=None,
                available_at=None,
                source="no visible release at cutoff; no backfill",
            )

        latest = datetime.fromisoformat(rows[0]["available_at_iso"])
        tied = [
            r for r in rows
            if datetime.fromisoformat(r["available_at_iso"]) == latest
        ]
        if len(tied) > 1:
            # 载荷不含 release_id：不同 release 在同一时点给出相同载荷不算歧义
            payloads = {(r["status"], r["value"]) for r in tied}
            if len(payloads) > 1:
                raise MonthlyError(
                    "AVAILABLE_AT_AMBIGUOUS",
                    f"{series_id} {window.month}: 最新可见时点 {latest.isoformat()} 有多个不同载荷"
                    f"（{sorted(r['release_id'] for r in tied)}），不能靠选版顺序决定",
                )

        row = rows[0]
        available_at = latest
        if row["status"] == "withdrawn":
            return MonthlyValue(
                series_id=series_id,
                month=window.month,
                as_of=cutoff,
                state=STATE_WITHDRAWN,
                value=None,
                release_id=row["release_id"],
                available_at=available_at,
                source="latest visible release withdrawn; no resurrection",
            )
        if row["status"] == "suppressed":
            return MonthlyValue(
                series_id=series_id,
                month=window.month,
                as_of=cutoff,
                state=STATE_SUPPRESSED,
                value=None,
                release_id=row["release_id"],
                available_at=available_at,
                source="source explicitly suppressed this period; not counted as missing",
            )
        return MonthlyValue(
            series_id=series_id,
            month=window.month,
            as_of=cutoff,
            state=STATE_VALUE,
            value=row["value"],
            release_id=row["release_id"],
            available_at=available_at,
            source="release.available_at <= cutoff (inclusive)",
        )


    # ------------------------------------------------------------------ #
    # E 频阶梯序列：两段式月末选版
    # ------------------------------------------------------------------ #
    def get_step_rate(self, series_id: str, month: date,
                      *, as_of: datetime | None = None) -> StepRateValue:
        """政策利率等 E 频序列：先按生效日选版剔除撤回，再取月末前最新生效节点。"""
        window = month_window(month)
        cutoff = window.cutoff if as_of is None else as_of
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")
        cur = self._store.conn.execute(
            """
            SELECT o.period_start, o.period_end, o.release_id, o.status, o.value,
                   r.available_at_iso
            FROM obs o JOIN release r USING (release_id)
            WHERE o.series_id = ? AND o.period_start = o.period_end
              AND o.period_start <= ?
            """,
            [series_id, window.period_end],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]

        groups: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            available_at = datetime.fromisoformat(row["available_at_iso"])
            if available_at > cutoff:
                continue
            row["_available_at"] = available_at
            groups.setdefault(row["period_start"], []).append(row)

        surviving: list[dict[str, Any]] = []
        for eff_date in sorted(groups):
            group = groups[eff_date]
            latest = max(r["_available_at"] for r in group)
            tied = [r for r in group if r["_available_at"] == latest]
            payloads = {(r["status"], _canonical_number(r["value"])) for r in tied}
            if len(payloads) > 1:
                raise MonthlyError(
                    "AVAILABLE_AT_AMBIGUOUS",
                    f"{series_id} {eff_date.isoformat()}: 最新可见时点 "
                    f"{latest.isoformat()} 有多个不同载荷"
                    f"（{sorted(str(r['release_id']) for r in tied)}），不能靠选版顺序决定",
                )
            winner = max(tied, key=lambda r: str(r["release_id"]))
            if winner["status"] == "withdrawn":
                continue
            surviving.append(winner)

        if not surviving:
            return StepRateValue(
                series_id=series_id, month=window.month, as_of=cutoff,
                state=STATE_MISSING, value=None, effective_date=None,
                release_id=None, available_at=None,
                source="no visible step-rate node at cutoff; no backfill",
            )

        node = max(surviving, key=lambda r: r["period_start"])
        eff_date = node["period_start"]
        if node["status"] == "suppressed":
            return StepRateValue(
                series_id=series_id, month=window.month, as_of=cutoff,
                state=STATE_SUPPRESSED, value=None, effective_date=eff_date,
                release_id=node["release_id"], available_at=node["_available_at"],
                source="latest effective step-rate node suppressed; no fallback "
                       "to earlier effective date",
            )
        if node["status"] != "reported":
            raise MonthlyError(
                "OBSERVATION_INVALID",
                f"{series_id} {eff_date.isoformat()}: 未知状态 {node['status']!r}",
            )
        if not _is_finite_real(node["value"]):
            raise MonthlyError(
                "OBSERVATION_INVALID",
                f"{series_id} {eff_date.isoformat()}: 生效日数值非有限实数"
                f"（{node['value']!r}），不取当月值",
            )
        return StepRateValue(
            series_id=series_id, month=window.month, as_of=cutoff,
            state=STATE_VALUE, value=float(node["value"]), effective_date=eff_date,
            release_id=node["release_id"], available_at=node["_available_at"],
            source="two-stage step-rate selection (effective_date <= month_end, "
                   "available_at <= cutoff)",
        )

    # ------------------------------------------------------------------ #
    # 1–2 月合并期
    # ------------------------------------------------------------------ #
    def get_jan_feb_combined(self, series_id: str, month: date,
                             *, as_of: datetime | None = None) -> CombinedPeriodValue:
        """只读 1–2 月合并期行；绝不把合并期行混入 2 月单月位。"""
        if (not isinstance(month, date) or isinstance(month, datetime)
                or month.month != 2):
            raise MonthlyError(
                "INVALID_COMBINED_MONTH",
                f"1–2 月合并期仅接受 2 月入参，收到 {month!r}",
            )
        window = month_window(month)
        combined_start = date(window.month.year, 1, 1)
        combined_end = window.period_end
        cutoff = window.cutoff if as_of is None else as_of
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")

        cur = self._store.conn.execute(
            """
            SELECT o.release_id, o.status, o.value, r.available_at_iso
            FROM obs o JOIN release r USING (release_id)
            WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ?
            """,
            [series_id, combined_start, combined_end],
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]
        visible: list[dict[str, Any]] = []
        for row in rows:
            available_at = datetime.fromisoformat(row["available_at_iso"])
            if available_at > cutoff:
                continue
            row["_available_at"] = available_at
            visible.append(row)

        base_kwargs = dict(
            series_id=series_id, month=window.month, period_start=combined_start,
            period_end=combined_end, as_of=cutoff,
            period_label=COMBINED_PERIOD_LABEL, is_combined_period=True,
        )
        if not visible:
            return CombinedPeriodValue(
                **base_kwargs, state=STATE_MISSING, value=None, release_id=None,
                available_at=None,
                source="no visible jan-feb combined release at cutoff; "
                       "no fallback to single-month",
            )

        latest = max(r["_available_at"] for r in visible)
        tied = [r for r in visible if r["_available_at"] == latest]
        payloads = {(r["status"], _canonical_number(r["value"])) for r in tied}
        if len(payloads) > 1:
            raise MonthlyError(
                "AVAILABLE_AT_AMBIGUOUS",
                f"{series_id} {combined_start.isoformat()}~{combined_end.isoformat()}: "
                f"最新可见时点 {latest.isoformat()} 有多个不同载荷"
                f"（{sorted(str(r['release_id']) for r in tied)}），不能靠选版顺序决定",
            )
        winner = max(tied, key=lambda r: str(r["release_id"]))
        status = winner["status"]
        if status == "withdrawn":
            return CombinedPeriodValue(
                **base_kwargs, state=STATE_WITHDRAWN, value=None,
                release_id=winner["release_id"], available_at=latest,
                source="latest visible jan-feb release withdrawn; no resurrection",
            )
        if status == "suppressed":
            return CombinedPeriodValue(
                **base_kwargs, state=STATE_SUPPRESSED, value=None,
                release_id=winner["release_id"], available_at=latest,
                source="source explicitly suppressed jan-feb combined period",
            )
        if status != "reported":
            raise MonthlyError(
                "OBSERVATION_INVALID",
                f"{series_id} 1–2 月合并期: 未知状态 {status!r}",
            )
        if not _is_finite_real(winner["value"]):
            raise MonthlyError(
                "OBSERVATION_INVALID",
                f"{series_id} 1–2 月合并期: 数值非有限实数（{winner['value']!r}）",
            )
        return CombinedPeriodValue(
            **base_kwargs, state=STATE_VALUE, value=float(winner["value"]),
            release_id=winner["release_id"], available_at=latest,
            source="jan-feb combined period exact match (01-01 ~ 02-28/29)",
        )

    # ------------------------------------------------------------------ #
    # 同比类指标：百分点变动
    # ------------------------------------------------------------------ #
    def compute_pp_change(self, series_id: str, month: date, *,
                          base_month: date | None = None,
                          as_of: datetime | None = None,
                          strict: bool = False) -> PpChangeValue:
        """两期百分点变动 pp_change = current - base；不做百分比。"""
        curr_window = month_window(month)
        curr_start = curr_window.period_start
        if base_month is not None:
            base_start = month_window(base_month).period_start
        else:
            base_start = (curr_start - timedelta(days=1)).replace(day=1)
        if base_start >= curr_start:
            raise MonthlyError(
                "BASE_MONTH_INVALID",
                f"基期月份 {base_start.isoformat()} 必须早于报告月份 "
                f"{curr_start.isoformat()}",
            )
        cutoff = curr_window.cutoff if as_of is None else as_of
        cutoff_source = "month_window default" if as_of is None else "explicit as_of"
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")

        base = self.get(series_id, base_start, as_of=cutoff)
        current = self.get(series_id, curr_start, as_of=cutoff)

        blocker_code: str | None = None
        blocker_detail: str | None = None
        if base.state != STATE_VALUE:
            blocker_code = {
                STATE_MISSING: "BASE_OBSERVATION_MISSING",
                STATE_WITHDRAWN: "OBSERVATION_WITHDRAWN",
                STATE_SUPPRESSED: "OBSERVATION_SUPPRESSED",
            }.get(base.state, "OBSERVATION_INVALID")
            blocker_detail = (f"{series_id} 基期 {base_start.isoformat()} 状态为 "
                              f"{base.state}，不补零不借值")
        elif not _is_finite_real(base.value):
            blocker_code = "OBSERVATION_INVALID"
            blocker_detail = (f"{series_id} 基期 {base_start.isoformat()} 数值非有限实数，"
                              f"不参与计算")
        elif current.state != STATE_VALUE:
            blocker_code = {
                STATE_MISSING: "OBSERVATION_MISSING",
                STATE_WITHDRAWN: "OBSERVATION_WITHDRAWN",
                STATE_SUPPRESSED: "OBSERVATION_SUPPRESSED",
            }.get(current.state, "OBSERVATION_INVALID")
            blocker_detail = (f"{series_id} 当期 {curr_start.isoformat()} 状态为 "
                              f"{current.state}，不补零不借值")
        elif not _is_finite_real(current.value):
            blocker_code = "OBSERVATION_INVALID"
            blocker_detail = (f"{series_id} 当期 {curr_start.isoformat()} 数值非有限实数，"
                              f"不参与计算")
        else:
            diff = float(current.value) - float(base.value)
            if not math.isfinite(diff):
                blocker_code = "OBSERVATION_INVALID"
                blocker_detail = f"{series_id} 百分点差值非有限，按数据损坏阻断"
            else:
                if diff == 0.0:
                    diff = 0.0
                return PpChangeValue(
                    series_id=series_id, month=curr_start, base_month=base_start,
                    as_of=cutoff, cutoff_source=cutoff_source, unit=UNIT_PP,
                    status="ok", base_state=base.state, current_state=current.state,
                    base_value=float(base.value), current_value=float(current.value),
                    pp_change=diff, base_release_id=base.release_id,
                    current_release_id=current.release_id,
                    blocker_code=None, blocker_detail=None,
                )

        if strict:
            raise MonthlyError(blocker_code or "OBSERVATION_INVALID",
                               blocker_detail or "百分点变动被阻断")
        return PpChangeValue(
            series_id=series_id, month=curr_start, base_month=base_start,
            as_of=cutoff, cutoff_source=cutoff_source, unit=UNIT_PP,
            status="blocked", base_state=base.state, current_state=current.state,
            base_value=(float(base.value) if _is_finite_real(base.value) else None),
            current_value=(float(current.value) if _is_finite_real(current.value) else None),
            pp_change=None, base_release_id=base.release_id,
            current_release_id=current.release_id,
            blocker_code=blocker_code, blocker_detail=blocker_detail,
        )

    # ------------------------------------------------------------------ #
    # 展示态 + 非本月上期参考
    # ------------------------------------------------------------------ #
    def get_with_prior_reference(self, series_id: str, month: date, *,
                                 as_of: datetime | None = None,
                                 max_lookback_months: int = 1) -> MacroWithPriorValue:
        """当月值 + display_status；仅 pending_release 时附带非本月上期参考。"""
        if (isinstance(max_lookback_months, bool)
                or not isinstance(max_lookback_months, int)
                or max_lookback_months < 0):
            raise MonthlyError(
                "LOOKBACK_INVALID",
                f"max_lookback_months 必须为非负整数（收到 {max_lookback_months!r}）",
            )
        window = month_window(month)
        cutoff = window.cutoff if as_of is None else as_of
        if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None:
            raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")

        current = self.get(series_id, window.period_start, as_of=cutoff)
        prior: dict[str, Any] | None = None
        if current.state == STATE_VALUE:
            display = (DISPLAY_REPORTED if _is_finite_real(current.value)
                       else DISPLAY_INVALID)
        elif current.state == STATE_WITHDRAWN:
            display = DISPLAY_WITHDRAWN
        elif current.state == STATE_SUPPRESSED:
            display = DISPLAY_SUPPRESSED
        else:
            display = DISPLAY_PENDING_RELEASE
            for k in range(1, max_lookback_months + 1):
                prev_month = _shift_month(window.period_start, -k)
                prev = self.get(series_id, prev_month, as_of=cutoff)
                if prev.state != STATE_VALUE:
                    continue
                if not _is_finite_real(prev.value):
                    raise MonthlyError(
                        "OBSERVATION_INVALID",
                        f"{series_id} 上期 {prev.month.isoformat()} 数值非有限实数，"
                        f"不写入上期参考",
                    )
                prior = {
                    "period_month": prev.month.isoformat(),
                    "value": float(prev.value),
                    "release_id": prev.release_id,
                    "available_at": (
                        prev.available_at.isoformat() if prev.available_at else None),
                    "is_current_month": False,
                    "excluded_from_attribution": True,
                    "label": PRIOR_REFERENCE_LABEL,
                }
                break

        return MacroWithPriorValue(
            series_id=series_id, month=window.month, as_of=cutoff,
            state=current.state, value=current.value, release_id=current.release_id,
            available_at=current.available_at, source=current.source,
            display_status=display, prior_reference=prior,
        )


__all__ = [
    "COMBINED_PERIOD_LABEL",
    "CombinedPeriodValue",
    "DISPLAY_INVALID",
    "DISPLAY_PENDING_RELEASE",
    "DISPLAY_REPORTED",
    "DISPLAY_SUPPRESSED",
    "DISPLAY_WITHDRAWN",
    "MacroWithPriorValue",
    "PRIOR_REFERENCE_LABEL",
    "PpChangeValue",
    "StepRateValue",
    "UNIT_PP",
    "MonthlyError",
    "MonthlyReport",
    "MonthlyValue",
    "MonthWindow",
    "STATE_VALUE",
    "STATE_WITHDRAWN",
    "STATE_SUPPRESSED",
    "STATE_MISSING",
    "TZ",
    "TZ_LABEL",
    "month_window",
]
