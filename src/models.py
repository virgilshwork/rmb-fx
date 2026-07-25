from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


Status = Literal["PASS", "WARN", "BLOCK"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SourceRef:
    source_id: str
    source_url: str
    retrieved_at: str = field(default_factory=utc_now)
    source_type: str = "api"
    vendor_revision: str | None = None


@dataclass
class Metric:
    ticker: str
    metric: str
    value: float | None
    currency: str
    unit: str
    period: str
    period_end: str
    basis: str
    formula: str
    source_refs: list[SourceRef]
    status: Status = "PASS"
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationIssue:
    rule_id: str
    status: Status
    message: str
    metrics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationResult:
    ticker: str
    as_of: str
    status: Status
    score: int
    issues: list[ValidationIssue]
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "as_of": self.as_of,
            "status": self.status,
            "score": self.score,
            "issues": [issue.to_dict() for issue in self.issues],
            "created_at": self.created_at,
        }
