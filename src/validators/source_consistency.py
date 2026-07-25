from __future__ import annotations

from src.models import ValidationIssue


def compare_numeric_sources(
    metric: str,
    primary_value: float | None,
    secondary_value: float | None,
    tolerance: float = 0.01,
) -> ValidationIssue | None:
    if primary_value is None or secondary_value is None:
        return ValidationIssue(
            rule_id=f"{metric}_cross_source_missing",
            status="WARN",
            message=f"Cannot cross-check {metric}; one source is missing.",
            metrics=[metric],
        )

    denominator = max(abs(primary_value), 1.0)
    variance = abs(primary_value - secondary_value) / denominator
    if variance > tolerance:
        return ValidationIssue(
            rule_id=f"{metric}_cross_source_mismatch",
            status="BLOCK",
            message=(
                f"{metric} differs across sources: primary={primary_value:.2f}, "
                f"secondary={secondary_value:.2f}, variance={variance:.2%}."
            ),
            metrics=[metric],
        )
    return None


def validate_bar_series(bars: list[dict]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    previous_date = None
    for bar in bars:
        if any(bar.get(key) is None for key in ("date", "open", "high", "low", "close")):
            issues.append(
                ValidationIssue(
                    rule_id="bar_required_field_missing",
                    status="BLOCK",
                    message=f"OHLC field missing at {bar.get('date')}.",
                    metrics=["ohlcv"],
                )
            )
            continue

        if not (bar["low"] <= bar["open"] <= bar["high"]):
            issues.append(
                ValidationIssue(
                    rule_id="bar_open_out_of_range",
                    status="BLOCK",
                    message=f"Open outside high-low range at {bar['date']}.",
                    metrics=["ohlcv"],
                )
            )
        if not (bar["low"] <= bar["close"] <= bar["high"]):
            issues.append(
                ValidationIssue(
                    rule_id="bar_close_out_of_range",
                    status="BLOCK",
                    message=f"Close outside high-low range at {bar['date']}.",
                    metrics=["ohlcv"],
                )
            )
        if previous_date and bar["date"] <= previous_date:
            issues.append(
                ValidationIssue(
                    rule_id="bar_dates_not_strictly_ascending",
                    status="BLOCK",
                    message=f"Non-ascending date sequence at {bar['date']}.",
                    metrics=["ohlcv"],
                )
            )
        previous_date = bar["date"]
    return issues
