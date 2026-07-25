from __future__ import annotations

from src.models import ValidationIssue, ValidationResult


def calculate_ttm_cashflow(financials: dict) -> dict:
    quarters = financials["quarters"][-4:]
    if len(quarters) < 4:
        raise ValueError("TTM requires at least four quarters")

    def total(metric: str) -> float:
        values = [item["metrics"].get(metric) for item in quarters]
        if any(value is None for value in values):
            raise ValueError(f"Missing {metric} in latest four quarters")
        return float(sum(values))

    cfo = total("operating_cash_flow")
    capex = total("capex")
    return {
        "ticker": financials["ticker"],
        "period_end": quarters[-1]["period_end"],
        "quarters_used": [item["period_end"] for item in quarters],
        "operating_cash_flow_ttm": cfo,
        "capex_ttm": capex,
        "free_cash_flow_ttm": cfo - capex,
        "formula": "operating_cash_flow_ttm - capex_ttm",
    }


def reconcile_cashflow(
    ttm: dict,
    reported_ttm_fcf: float | None,
    tolerance: float = 0.02,
) -> ValidationIssue | None:
    if reported_ttm_fcf is None:
        return ValidationIssue(
            rule_id="fcf_reconciliation_unavailable",
            status="WARN",
            message="No independently reported TTM FCF provided for reconciliation.",
            metrics=["free_cash_flow_ttm"],
        )

    calculated = float(ttm["free_cash_flow_ttm"])
    denominator = max(abs(calculated), 1.0)
    variance = abs(calculated - float(reported_ttm_fcf)) / denominator
    if variance > tolerance:
        return ValidationIssue(
            rule_id="fcf_reconciliation",
            status="BLOCK",
            message=(
                f"TTM FCF mismatch: calculated={calculated:.2f}, "
                f"reported={reported_ttm_fcf:.2f}, variance={variance:.2%}."
            ),
            metrics=["operating_cash_flow_ttm", "capex_ttm", "free_cash_flow_ttm"],
        )
    return None


def validate_financials(
    ticker: str,
    financials: dict,
    reported_ttm_fcf: float | None = None,
    consensus_eps_source: str | None = None,
    forward_pe: float | None = None,
) -> ValidationResult:
    issues: list[ValidationIssue] = []
    try:
        ttm = calculate_ttm_cashflow(financials)
        issue = reconcile_cashflow(ttm, reported_ttm_fcf)
        if issue:
            issues.append(issue)
    except ValueError as exc:
        issues.append(
            ValidationIssue(
                rule_id="ttm_cashflow_incomplete",
                status="BLOCK",
                message=str(exc),
                metrics=["operating_cash_flow", "capex"],
            )
        )

    if forward_pe is not None and not consensus_eps_source:
        issues.append(
            ValidationIssue(
                rule_id="forward_pe_source_missing",
                status="BLOCK",
                message="Forward PE is present but consensus EPS source is missing.",
                metrics=["forward_pe", "consensus_eps"],
            )
        )

    score = 100
    for issue in issues:
        score -= 40 if issue.status == "BLOCK" else 10

    status = "BLOCK" if any(item.status == "BLOCK" for item in issues) else (
        "WARN" if issues else "PASS"
    )
    return ValidationResult(
        ticker=ticker.upper(),
        as_of=financials["quarters"][-1]["period_end"],
        status=status,
        score=max(score, 0),
        issues=issues,
    )
