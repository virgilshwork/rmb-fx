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


__all__ = [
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
