"""Batch 2 第一步：批次发布入口集成测试。

验收顺序：行级校验 → 构造业务键 → 唯一性 → 发布清单。
所有产物只写 pytest 的 tmp_path，不碰生产 Canonical / DuckDB。
"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    InstrumentKind,
    MacroObservation,
    ObservationStatus,
    QuoteDirection,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.gates import GateError
from src.domains.rmb_fx.publish import (
    BatchSpec,
    PublishError,
    publish_batch,
    read_manifest,
)

OCT = date(2026, 10, 1)
PUBLISHED_AT = datetime.fromisoformat("2026-11-17T09:00:00+08:00")


def conversion(scope, settlement=1816200.0, sale=1446500.0, item="total"):
    return SafeFxConversionMonthly(
        period_month=OCT,
        item=item,
        scope=scope,
        currency="all",
        release_id="rel_safe_202610",
        settlement_mn=settlement,
        sale_mn=sale,
        status=ObservationStatus.REPORTED,
        source_locator=f"sheet:结售汇!{scope}",
    )


def spec(rows, *, batch_id="batch-202610-conv", dataset="safe.fx_conversion_monthly"):
    return BatchSpec(
        batch_id=batch_id,
        dataset=dataset,
        object_name="safe.fx_conversion_monthly",
        schema_version="v1",
        rows=rows,
        published_at=PUBLISHED_AT,
    )


# --------------------------------------------------------------------------- #
# 失败路径：非法 scope 走完整入口 → ENUM_INVALID，且不留清单
# --------------------------------------------------------------------------- #
def test_illegal_scope_returns_enum_invalid_and_publishes_nothing(tmp_path):
    out = tmp_path / "batches"
    rows = [conversion(Scope.ALL), conversion("bogus")]  # 第二行非法

    with pytest.raises(GateError) as exc:
        publish_batch(spec(rows), out)
    assert exc.value.code == "ENUM_INVALID"

    assert not out.exists() or list(out.rglob("*")) == [], "失败批次不得留下任何文件"
    assert list(tmp_path.rglob("manifest.json")) == [], "失败批次不得留下清单"

    with pytest.raises(PublishError) as read_exc:
        read_manifest(out / "safe.fx_conversion_monthly" / "batch-202610-conv")
    assert read_exc.value.code == "MANIFEST_MISSING"


def test_row_gate_runs_before_business_key_construction(tmp_path, monkeypatch):
    """顺序证据：非法行在构造业务键之前就被拒，键构造根本没被调用。"""
    called = []

    def exploding_business_key(self):
        called.append(self)
        raise AssertionError("business_key() 不应在行级校验通过前被调用")

    monkeypatch.setattr(
        SafeFxConversionMonthly, "business_key", exploding_business_key, raising=True
    )

    with pytest.raises(GateError) as exc:
        publish_batch(spec([conversion("bogus")]), tmp_path / "batches")
    assert exc.value.code == "ENUM_INVALID"
    assert called == [], "业务键构造必须晚于行级校验"


def test_duplicate_business_key_stops_before_publish(tmp_path):
    out = tmp_path / "batches"
    rows = [conversion(Scope.ALL), conversion(Scope.ALL)]  # 同 scope 同 item → 同业务键

    with pytest.raises(GateError) as exc:
        publish_batch(spec(rows), out)
    assert exc.value.code == "DUPLICATE_BUSINESS_KEY"
    assert list(tmp_path.rglob("manifest.json")) == []


def test_mixed_object_rows_are_rejected(tmp_path):
    cross = SafeCrossborderMonthly(
        period_month=OCT,
        item="total",
        currency="all",
        scope="non_bank_private",
        release_id="rel_safe_202610",
        income_mn=5133000.0,
        expenditure_mn=4616000.0,
        status=ObservationStatus.REPORTED,
        source_locator="x",
    )
    with pytest.raises(PublishError) as exc:
        publish_batch(spec([conversion(Scope.ALL), cross]), tmp_path / "batches")
    assert exc.value.code == "OBJECT_MISMATCH"


def test_unregistered_object_name_is_rejected(tmp_path):
    report_like = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=OCT,
        period_end=date(2026, 10, 31),
        release_id="rel_cpi_v1",
        status=ObservationStatus.REPORTED,
        source_locator="x",
        value=2.3,
    )
    bad = BatchSpec(
        batch_id="b1",
        dataset="report.snapshot",
        object_name="report.snapshot",
        schema_version="v1",
        rows=[report_like],
        published_at=PUBLISHED_AT,
    )
    with pytest.raises(PublishError) as exc:
        publish_batch(bad, tmp_path / "batches")
    assert exc.value.code == "UNSUPPORTED_OBJECT"


def test_empty_batch_is_rejected(tmp_path):
    with pytest.raises(PublishError) as exc:
        publish_batch(spec([]), tmp_path / "batches")
    assert exc.value.code == "EMPTY_BATCH"


# --------------------------------------------------------------------------- #
# 正向：合法批次真的发布，清单可被下游读取
# --------------------------------------------------------------------------- #
def test_legal_batch_publishes_readable_manifest(tmp_path):
    out = tmp_path / "batches"
    rows = [conversion(Scope.ALL), conversion(Scope.CUSTOMER, settlement=1680000.0, sale=1500000.0)]

    manifest = publish_batch(spec(rows), out)

    assert manifest.path.is_dir()
    assert manifest.row_count == 2
    assert Path(manifest.data_file).is_file()

    on_disk = read_manifest(manifest.path)
    assert on_disk["batch_id"] == "batch-202610-conv"
    assert on_disk["dataset"] == "safe.fx_conversion_monthly"
    assert on_disk["object_name"] == "safe.fx_conversion_monthly"
    assert on_disk["schema_version"] == "v1"
    assert on_disk["row_count"] == 2
    assert on_disk["published_at"] == PUBLISHED_AT.isoformat()
    assert on_disk["data_sha256"] == manifest.data_sha256
    assert len(on_disk["business_keys"]) == 2
    assert "not production canonical" in on_disk["note"]

    # 数据文件与清单哈希一致，且逐行可解析
    import hashlib

    digest = hashlib.sha256(Path(manifest.data_file).read_bytes()).hexdigest()
    assert digest == on_disk["data_sha256"]
    lines = Path(manifest.data_file).read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["scope"] == "all"
    assert first["settlement_mn"] == 1816200.0

    # 无残留临时目录
    assert not [p for p in out.iterdir() if p.name.startswith(".staging-")]


def test_republishing_same_batch_id_is_rejected(tmp_path):
    out = tmp_path / "batches"
    publish_batch(spec([conversion(Scope.ALL)]), out)
    with pytest.raises(PublishError) as exc:
        publish_batch(spec([conversion(Scope.ALL)]), out)
    assert exc.value.code == "BATCH_EXISTS"


def test_fx_batch_publishes_through_same_entry(tmp_path):
    from src.domains.rmb_fx.contracts import FxPriceMonthEnd

    row = FxPriceMonthEnd(
        series_id="cfets_rmb_index",
        report_month=OCT,
        release_id="rel_cfets_202610",
        instrument_kind=InstrumentKind.INDEX_LEVEL,
        observed_date=date(2026, 10, 30),
        value=103.77,
        status=ObservationStatus.REPORTED,
        source_locator="announcement:3443302",
        official_mom_pct=0.55,
    )
    batch = BatchSpec(
        batch_id="batch-202610-fx",
        dataset="fx.price_month_end",
        object_name="fx.price_month_end",
        schema_version="v1",
        rows=[row],
        published_at=PUBLISHED_AT,
    )
    manifest = publish_batch(batch, tmp_path / "batches")
    assert read_manifest(manifest.path)["row_count"] == 1
    # 批次清单记录的是业务键（含 release），不是选版用的逻辑键
    assert manifest.business_keys == (
        "('cfets_rmb_index', datetime.date(2026, 10, 1), 'rel_cfets_202610')",
    )


def test_macro_batch_rejects_observation_date_outside_period(tmp_path):
    row = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=OCT,
        period_end=date(2026, 10, 31),
        release_id="rel_cpi_v1",
        status=ObservationStatus.REPORTED,
        source_locator="x",
        value=2.3,
        observation_date=date(2026, 11, 9),
    )
    batch = BatchSpec(
        batch_id="batch-202610-cpi",
        dataset="macro.observation",
        object_name="macro.observation",
        schema_version="v1",
        rows=[row],
        published_at=PUBLISHED_AT,
    )
    with pytest.raises(GateError) as exc:
        publish_batch(batch, tmp_path / "batches")
    assert exc.value.code == "OBSERVATION_DATE_OUT_OF_PERIOD"
    assert list(tmp_path.rglob("manifest.json")) == []


def test_quote_direction_enum_is_validated_through_publish(tmp_path):
    from src.domains.rmb_fx.contracts import FxPriceMonthEnd

    row = FxPriceMonthEnd(
        series_id="usd_cny_onshore",
        report_month=OCT,
        release_id="rel_fx_202610",
        instrument_kind=InstrumentKind.BILATERAL_RATE,
        observed_date=date(2026, 10, 30),
        quote_direction="bogus",
        time_basis="interbank_close_1630",
        value=7.1023,
        status=ObservationStatus.REPORTED,
        source_locator="quote",
    )
    batch = BatchSpec(
        batch_id="batch-202610-usdcny",
        dataset="fx.price_month_end",
        object_name="fx.price_month_end",
        schema_version="v1",
        rows=[row],
        published_at=PUBLISHED_AT,
    )
    with pytest.raises(GateError) as exc:
        publish_batch(batch, tmp_path / "batches")
    assert exc.value.code == "ENUM_INVALID"
    assert list(tmp_path.rglob("manifest.json")) == []
