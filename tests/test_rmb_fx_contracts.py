"""八个逻辑对象契约：登记、分层与业务键形状。"""

from datetime import date, datetime

from src.domains.rmb_fx.contracts import (
    CANONICAL_OBJECTS,
    OBJECT_LAYERS,
    REPORT_OBJECTS,
    AvailabilityBasis,
    Frequency,
    InstrumentKind,
    Layer,
    MacroObservation,
    MacroSeries,
    Measure,
    Release,
    ReportSnapshot,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    SeasonalAdjustment,
    Scope,
    TradingCalendarEntry,
    FxPriceMonthEnd,
    ObservationStatus,
    QuoteDirection,
    Unit,
    object_layer,
)


def _release(rid: str = "r1") -> Release:
    tz = "Asia/Shanghai"
    ts = datetime.fromisoformat("2026-11-09T09:30:00+08:00")
    return Release(
        release_id=rid,
        source_url="https://example.invalid/x",
        source_vintage="v1",
        source_timezone=tz,
        availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=ts,
        fetched_at=ts,
        raw_uri="file://fixture/x.xlsx",
        raw_sha256="sha-x",
        published_date=date(2026, 11, 9),
        published_at=ts,
    )


def test_eight_logical_objects_split_seven_plus_one():
    assert len(OBJECT_LAYERS) == 8
    assert len(CANONICAL_OBJECTS) == 7
    assert REPORT_OBJECTS == ("report.snapshot",)
    assert set(CANONICAL_OBJECTS) | set(REPORT_OBJECTS) == set(OBJECT_LAYERS)


def test_report_snapshot_is_report_layer_only():
    snap = ReportSnapshot(
        report_month=date(2026, 11, 1),
        report_kind="official",
        report_version=1,
        as_of=datetime.fromisoformat("2026-11-17T00:00:00+08:00"),
        generated_at=datetime.fromisoformat("2026-11-18T09:00:00+08:00"),
        rules_version="rules-v1",
        manifest_uri="file://manifest.json",
        manifest_sha256="sha-m",
    )
    assert object_layer(snap) is Layer.REPORT
    assert "report.snapshot" not in CANONICAL_OBJECTS


def test_object_layer_rejects_unknown_object():
    class Unknown:
        object_name = "not.registered"

    try:
        object_layer(Unknown())
    except ValueError as exc:
        assert "未登记" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("未登记对象应被拒绝")


def test_business_keys_are_shaped_per_spec():
    rel = _release()
    assert rel.business_key() == ("r1",)

    cal = TradingCalendarEntry(
        calendar_version="cal-2026",
        series_id="cn_ust10y",
        calendar_date=date(2026, 10, 30),
        expected_value=True,
        basis="market_calendar",
        coverage_start=date(2026, 1, 1),
        coverage_end=date(2026, 12, 31),
    )
    assert cal.business_key() == ("cal-2026", "cn_ust10y", date(2026, 10, 30))

    fx = FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=date(2026, 10, 1),
        release_id="r1",
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=103.77,
        status=ObservationStatus.REPORTED,
        source_locator="announcement:3443302",
        official_mom_pct=0.55,
    )
    assert fx.business_key() == ("cfets_rmb_index", date(2026, 10, 1), "r1")

    series = MacroSeries(
        series_id="cn_cpi_yoy",
        label_zh="CPI 同比",
        economy="CN",
        theme="prices",
        frequency=Frequency.M,
        measure=Measure.YOY_PCT,
        unit=Unit.PCT,
        seasonal_adjustment=SeasonalAdjustment.NSA,
        provider="NBS",
        definition="居民消费价格指数同比",
    )
    assert series.business_key() == ("cn_cpi_yoy",)

    obs = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        release_id="r1",
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B2",
        value=2.3,
    )
    assert obs.business_key() == ("cn_cpi_yoy", date(2026, 10, 1), date(2026, 10, 31), "r1")


def test_merged_period_is_preserved_not_collapsed():
    """1–2 月合并期保存完整区间，不压成单月。"""
    obs = MacroObservation(
        series_id="cn_industrial_output_yoy",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 2, 28),
        release_id="r1",
        status=ObservationStatus.REPORTED,
        source_locator="sheet1!B2",
        value=0.8,
    )
    key = obs.business_key()
    assert key[1] == date(2026, 1, 1) and key[2] == date(2026, 2, 28)
    assert (key[2] - key[1]).days > 27


def test_net_amounts_refuse_to_fill_missing_side():
    """任一侧缺失时净额返回 None，绝不按 0 补齐。"""
    cross = SafeCrossborderMonthly(
        period_month=date(2026, 10, 1),
        item="goods",
        currency="all",
        scope="non_bank_private",
        release_id="r1",
        income_mn=3200000.0,
        expenditure_mn=None,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    assert cross.net_mn() is None

    conv = SafeFxConversionMonthly(
        period_month=date(2026, 10, 1),
        item="total",
        scope=Scope.ALL,
        currency="all",
        release_id="r1",
        settlement_mn=1816200.0,
        sale_mn=None,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    assert conv.net_mn() is None
