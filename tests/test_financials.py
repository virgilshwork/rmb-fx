from src.validators.financials import calculate_ttm_cashflow, validate_financials


def sample_financials():
    return {
        "ticker": "TEST",
        "quarters": [
            {
                "period_end": "2025-06-30",
                "metrics": {"operating_cash_flow": 100, "capex": 20},
            },
            {
                "period_end": "2025-09-30",
                "metrics": {"operating_cash_flow": 110, "capex": 25},
            },
            {
                "period_end": "2025-12-31",
                "metrics": {"operating_cash_flow": 120, "capex": 30},
            },
            {
                "period_end": "2026-03-31",
                "metrics": {"operating_cash_flow": 130, "capex": 35},
            },
        ],
    }


def test_ttm_cashflow():
    ttm = calculate_ttm_cashflow(sample_financials())
    assert ttm["operating_cash_flow_ttm"] == 460
    assert ttm["capex_ttm"] == 110
    assert ttm["free_cash_flow_ttm"] == 350


def test_fcf_conflict_blocks_research():
    result = validate_financials(
        ticker="TEST",
        financials=sample_financials(),
        reported_ttm_fcf=200,
        forward_pe=25.0,
        consensus_eps_source="fixture",
    )
    assert result.status == "BLOCK"
    assert any(issue.rule_id == "fcf_reconciliation" for issue in result.issues)


def test_forward_pe_without_source_blocks_research():
    result = validate_financials(
        ticker="TEST",
        financials=sample_financials(),
        reported_ttm_fcf=350,
        forward_pe=25.0,
        consensus_eps_source=None,
    )
    assert result.status == "BLOCK"
    assert any(issue.rule_id == "forward_pe_source_missing" for issue in result.issues)
