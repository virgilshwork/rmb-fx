"""Parquet 批次发布与按清单读取的验收测试（观测批次一律带 release 引用）。"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx import parquet_batch
from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    MacroObservation,
    ObservationStatus,
    Release,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.gates import GateError
from src.domains.rmb_fx.parquet_batch import (
    BatchReadError,
    publish_parquet_batch,
    read_manifest,
    read_macro_observations,
    read_rows,
)
from src.domains.rmb_fx.publish import BatchSpec, publish_batch
from src.domains.rmb_fx.versioning import select_as_of

FIXTURES = Path(__file__).parent / "fixtures" / "rmb_fx"
CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)


def release_row(release_id="rel_safe_202610", **over) -> Release:
    base = dict(
        release_id=release_id,
        source_url="https://example/fixture",
        source_vintage="v1",
        source_timezone="Asia/Shanghai",
        availability_basis=AvailabilityBasis.VERIFIED_DATE_ONLY,
        published_date=date(2026, 11, 16),
        published_at=None,
        available_at=datetime(2026, 11, 17, 0, 0, tzinfo=CST),
        fetched_at=datetime(2026, 11, 18, 9, 12, tzinfo=CST),
        raw_uri="file://fixture/x.xlsx",
        raw_sha256="sha-fixture",
    )
    base.update(over)
    return Release(**base)


def publish_release(out, rows=None, batch_id="rel-1"):
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=rows or [release_row()],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )


def conversion(scope, settlement, sale, item="total", release_id="rel_safe_202610"):
    return SafeFxConversionMonthly(
        period_month=OCT,
        item=item,
        scope=scope,
        currency="all",
        release_id=release_id,
        settlement_mn=settlement,
        sale_mn=sale,
        status=ObservationStatus.REPORTED,
        source_locator="synthetic",
    )


def spec(rows, batch_id="b1", dataset="safe.fx_conversion_monthly"):
    return BatchSpec(
        batch_id=batch_id,
        dataset=dataset,
        object_name="safe.fx_conversion_monthly",
        schema_version="v1",
        rows=rows,
    )


def publish_safe(rows, out, batch_id="b1"):
    ref = publish_release(out)
    return publish_parquet_batch(spec(rows, batch_id=batch_id), out, release_batches=[ref.path])


def macro_spec(rows, batch_id, dataset="macro.observation"):
    return BatchSpec(
        batch_id=batch_id,
        dataset=dataset,
        object_name="macro.observation",
        schema_version="v1",
        rows=rows,
    )


# --------------------------------------------------------------------------- #
# 1 · 合法批次往返
# --------------------------------------------------------------------------- #
def test_legal_batch_round_trip(tmp_path):
    out = tmp_path / "b"
    man = publish_safe(
        [conversion(Scope.ALL, 1816200.0, 1446500.0),
         conversion(Scope.CUSTOMER, 1680000.0, 1500000.0)], out
    )

    assert man.path.is_dir()
    assert man.row_count == 2
    assert Path(man.data_file).name == "rows.parquet"

    on_disk = read_manifest(man.path)
    assert on_disk.row_count == 2
    assert on_disk.schema_version == "v1"
    assert on_disk.data_sha256 == man.data_sha256
    assert len(on_disk.business_keys) == 2
    assert on_disk.release_batches and on_disk.release_batches[0]["dataset"] == "core.release"

    rows = read_rows(man.path)
    by_scope = {r["scope"]: r for r in rows}
    assert by_scope["all"]["settlement_mn"] == 1816200.0
    assert by_scope["customer"]["sale_mn"] == 1500000.0
    assert all(r["period_month"] == OCT for r in rows)

    assert sorted(p.name for p in man.path.iterdir()) == ["manifest.json", "rows.parquet"]


# --------------------------------------------------------------------------- #
# 2 · 非法 SAFE scope 不留清单
# --------------------------------------------------------------------------- #
def test_illegal_scope_leaves_nothing(tmp_path):
    out = tmp_path / "b"
    ref = publish_release(out)
    with pytest.raises(GateError) as exc:
        publish_parquet_batch(
            spec([conversion(Scope.ALL, 1.0, 1.0), conversion("bogus", 2.0, 2.0)]),
            out, release_batches=[ref.path],
        )
    assert exc.value.code == "ENUM_INVALID"
    assert not (out / "safe.fx_conversion_monthly" / "b1").exists()
    assert sorted(p.name for p in Path(ref.path).iterdir()) == ["manifest.json", "rows.parquet"]


# --------------------------------------------------------------------------- #
# 3 · 只有 Parquet、没有清单 → 不可读
# --------------------------------------------------------------------------- #
def test_parquet_without_manifest_is_unreadable(tmp_path):
    man = publish_safe([conversion(Scope.ALL, 1.0, 1.0)], tmp_path / "b")
    (man.path / "manifest.json").unlink()

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "MANIFEST_MISSING"
    with pytest.raises(BatchReadError):
        read_rows(man.path)


# --------------------------------------------------------------------------- #
# 4 · 数据文件缺失 / 哈希不匹配 / 行数不符 → 拒读
# --------------------------------------------------------------------------- #
def test_missing_data_file_is_refused(tmp_path):
    man = publish_safe([conversion(Scope.ALL, 1.0, 1.0)], tmp_path / "b")
    Path(man.data_file).unlink()

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "DATA_FILE_MISSING"


def test_sha_mismatch_is_refused(tmp_path):
    man = publish_safe([conversion(Scope.ALL, 1.0, 1.0)], tmp_path / "b")
    data = Path(man.data_file)
    data.write_bytes(data.read_bytes() + b"\x00tampered")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "DATA_SHA_MISMATCH"


def test_row_count_mismatch_is_refused(tmp_path):
    man = publish_safe([conversion(Scope.ALL, 1.0, 1.0)], tmp_path / "b")
    payload = json.loads((man.path / "manifest.json").read_text(encoding="utf-8"))
    payload["row_count"] = 5
    (man.path / "manifest.json").write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man.path)
    assert exc.value.code == "ROW_COUNT_MISMATCH"


# --------------------------------------------------------------------------- #
# 5 · 写入中断：已发布批次不受影响
# --------------------------------------------------------------------------- #
def test_interrupted_write_keeps_published_batch_intact(tmp_path, monkeypatch):
    out = tmp_path / "b"
    ref = publish_release(out)
    good = publish_parquet_batch(spec([conversion(Scope.ALL, 1.0, 1.0)], "batch-good"), out,
                                 release_batches=[ref.path])
    good_sha = read_manifest(good.path).data_sha256

    def boom(_path):
        raise RuntimeError("模拟写盘中断")

    monkeypatch.setattr(parquet_batch, "_sha256", boom)
    with pytest.raises(RuntimeError):
        publish_parquet_batch(spec([conversion(Scope.CUSTOMER, 2.0, 2.0)], "batch-bad"), out,
                              release_batches=[ref.path])
    monkeypatch.undo()

    assert not (out / "safe.fx_conversion_monthly" / "batch-bad").exists(), "中断的批次不得留下目录"
    assert not [p for p in out.iterdir() if p.name.startswith(".staging-")]

    again = read_manifest(good.path)
    assert again.data_sha256 == good_sha
    assert len(read_rows(good.path)) == 1


# --------------------------------------------------------------------------- #
# 6 · 读取端不回退 JSONL
# --------------------------------------------------------------------------- #
def test_jsonl_manifest_is_not_readable_by_parquet_reader(tmp_path):
    jsonl_dir = tmp_path / "jsonl"
    publish_batch(spec([conversion(Scope.ALL, 1.0, 1.0)]), jsonl_dir)
    target = jsonl_dir / "safe.fx_conversion_monthly" / "b1"
    assert (target / "rows.jsonl").is_file()

    with pytest.raises(BatchReadError) as exc:
        read_manifest(target)
    # 结构校验先于格式检查：JSONL 清单没有 format 字段，先是 MANIFEST_INVALID；
    # 即便手工补上 format=jsonl，也会被 MANIFEST_FORMAT_MISMATCH 拒绝——两条路径都不回退。
    assert exc.value.code in {"MANIFEST_INVALID", "MANIFEST_FORMAT_MISMATCH"}
    assert not (target / "rows.parquet").exists()


# --------------------------------------------------------------------------- #
# 7 · 初值 / 修订 / 撤回：读回后选版结果仍正确
# --------------------------------------------------------------------------- #
def _cpi_releases():
    payload = json.loads((FIXTURES / "releases.json").read_text(encoding="utf-8"))
    rows = []
    for p in payload["releases"]:
        if p["release_id"] not in {"rel_cpi_v1", "rel_cpi_v2_revised", "rel_cpi_v3_withdrawn"}:
            continue
        rows.append(
            Release(
                release_id=p["release_id"],
                source_url=p["source_url"],
                source_vintage=p["source_vintage"],
                source_timezone=p["source_timezone"],
                availability_basis=AvailabilityBasis(p["availability_basis"]),
                available_at=datetime.fromisoformat(p["available_at"]),
                fetched_at=datetime.fromisoformat(p["fetched_at"]),
                raw_uri=p["raw_uri"],
                raw_sha256=p["raw_sha256"],
                published_date=date.fromisoformat(p["published_date"]) if p.get("published_date") else None,
                published_at=datetime.fromisoformat(p["published_at"]) if p.get("published_at") else None,
            )
        )
    return rows


def _macro_rows():
    payload = json.loads((FIXTURES / "cpi_vintages.json").read_text(encoding="utf-8"))
    return [
        MacroObservation(
            series_id=r["series_id"],
            period_start=date.fromisoformat(r["period_start"]),
            period_end=date.fromisoformat(r["period_end"]),
            release_id=r["release_id"],
            status=ObservationStatus(r["status"]),
            source_locator=r["source_locator"],
            value=r["value"],
        )
        for r in payload["observations"]
    ]


def test_vintages_read_back_and_selector_still_correct(tmp_path):
    out = tmp_path / "macro"
    ref = publish_parquet_batch(
        BatchSpec(batch_id="rel-cpi", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=_cpi_releases(),
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )
    man = publish_parquet_batch(macro_spec(_macro_rows(), "batch-cpi"), out,
                                release_batches=[ref.path])

    merged = read_macro_observations(man.path)
    assert len(merged) == 3

    releases = {r.release_id: r for r in _cpi_releases()}
    key = ("cn_cpi_yoy", date(2026, 10, 1), date(2026, 10, 31))

    def pick(as_of: str):
        sels = [s for s in select_as_of(merged, releases, datetime.fromisoformat(as_of))
                if (s.payload.series_id, s.payload.period_start, s.payload.period_end) == key]
        return sels[0]

    assert pick("2026-11-10T00:00:00+08:00").value == 2.3
    assert pick("2026-12-10T00:00:00+08:00").value == 2.4
    after = pick("2027-01-20T00:00:00+08:00")
    assert after.status is ObservationStatus.WITHDRAWN
    assert after.value is None, "撤回不得复活旧值"


# --------------------------------------------------------------------------- #
# Task D3 · macro.series 元数据批次契约
# --------------------------------------------------------------------------- #
def _ms(series_id="cn_lpr_1y", **over):
    from src.domains.rmb_fx.contracts import (
        Frequency, MacroSeries, Measure, SeasonalAdjustment, Unit,
    )
    base = dict(
        series_id=series_id,
        label_zh="贷款市场报价利率(1Y)",
        economy="CN",
        theme="policy_rate",
        frequency=Frequency.E,
        measure=Measure.LEVEL,
        unit=Unit.PCT,
        seasonal_adjustment=SeasonalAdjustment.NA,
        provider="PBOC",
        definition="1 年期贷款市场报价利率",
        tenor="1Y",
        source_series_code=None,
    )
    base.update(over)
    return MacroSeries(**base)


def _publish_series(tmp_path, rows, batch_id="ms-1"):
    from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
    from src.domains.rmb_fx.publish import BatchSpec
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="macro.series", object_name="macro.series",
                  schema_version="v1", rows=rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        tmp_path / "ms",
    )


def _rewrite_parquet(batch_dir, select_sql):
    import hashlib
    import json as _json

    import duckdb

    data = Path(batch_dir) / "rows.parquet"
    tmp = Path(batch_dir) / "rewritten.parquet"
    duckdb.connect().execute(f"COPY ({select_sql}) TO '{tmp}' (FORMAT PARQUET)")
    tmp.replace(data)
    manifest_path = Path(batch_dir) / "manifest.json"
    manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["data_sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
    manifest_path.write_text(
        _json.dumps(manifest, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def test_d3_macro_series_parquet_round_trip_without_release_and_contract_alignment(tmp_path):
    import dataclasses as _dc

    from src.domains.rmb_fx.contracts import (
        Frequency, MacroSeries, Measure, SeasonalAdjustment, Unit,
    )
    from src.domains.rmb_fx.parquet_batch import (
        REQUIRES_RELEASE, SCHEMAS, load_batch, read_macro_series, read_manifest, read_rows,
    )
    from src.domains.rmb_fx.publish import ROW_GATES, BatchSpec, publish_batch

    expected = {f.name for f in _dc.fields(MacroSeries)}
    assert set(SCHEMAS["macro.series"]["v1"]) == expected
    assert len(SCHEMAS["macro.series"]["v1"]) == 12
    assert "macro.series" not in REQUIRES_RELEASE
    assert "macro.series" in ROW_GATES

    rows = [
        _ms(),
        _ms("cn_m2_yoy", label_zh="M2 同比", frequency=Frequency.M,
            measure=Measure.YOY_PCT, unit=Unit.PCT,
            seasonal_adjustment=SeasonalAdjustment.NSA, tenor=None,
            source_series_code="A0B01"),
        _ms("cn_bop_goods", label_zh="货物贸易差额", theme="external",
            frequency=Frequency.M, measure=Measure.BALANCE, unit=Unit.BP,
            seasonal_adjustment=SeasonalAdjustment.UNKNOWN, tenor=None),
    ]
    manifest = _publish_series(tmp_path, rows)
    assert manifest.release_batches == ()
    assert manifest.row_count == 3

    reread = read_manifest(manifest.path)
    assert reread.object_name == "macro.series" and reread.release_batches == ()
    loaded = load_batch(manifest.path)
    assert loaded.object_name == "macro.series" and loaded.releases == {}
    assert len(read_rows(manifest.path)) == 3
    assert read_macro_series(manifest.path) == rows

    assert publish_batch(
        BatchSpec(batch_id="ms-2", dataset="macro.series", object_name="macro.series",
                  schema_version="v1", rows=[_ms("cn_cpi_yoy")]),
        tmp_path / "ms2") is not None


def test_d3_macro_series_gate_rejects_illegal_enums_and_blank_fields(tmp_path):
    from src.domains.rmb_fx.gates import GateError

    text_cases = [
        dict(series_id="  "), dict(label_zh=""), dict(economy=""),
        dict(theme=" "), dict(provider=""), dict(definition=""),
        dict(tenor=""), dict(source_series_code="   "),
    ]
    for idx, over in enumerate(text_cases):
        with pytest.raises(GateError) as exc:
            _publish_series(tmp_path / f"bad-t{idx}", [_ms(**over)], batch_id=f"bad-t{idx}")
        assert exc.value.code == "FIELD_INVALID", over

    enum_cases = [
        dict(frequency="E"), dict(measure="LEVEL"), dict(unit="BP"),
        dict(seasonal_adjustment="NA"),
    ]
    for idx, over in enumerate(enum_cases):
        with pytest.raises(GateError) as exc:
            _publish_series(tmp_path / f"bad-e{idx}", [_ms(**over)], batch_id=f"bad-e{idx}")
        assert exc.value.code == "ENUM_INVALID", over

    with pytest.raises(GateError) as exc:
        _publish_series(tmp_path / "dup", [_ms(), _ms()], batch_id="dup")
    assert exc.value.code == "DUPLICATE_BUSINESS_KEY"

    assert [p for p in tmp_path.rglob("manifest.json")] == []
    assert not [p for p in tmp_path.rglob(".staging-*")]


def test_d3_macro_series_schema_tampering_rejected_on_read(tmp_path):
    from src.domains.rmb_fx.contracts import MacroObservation, ObservationStatus
    from src.domains.rmb_fx.parquet_batch import (
        BatchReadError, publish_parquet_batch, read_macro_series,
    )
    from src.domains.rmb_fx.publish import BatchSpec

    manifest = _publish_series(tmp_path / "t1", [_ms()], batch_id="ms-t1")
    data = manifest.path / "rows.parquet"
    _rewrite_parquet(manifest.path, (
        "SELECT series_id, label_zh, economy, theme, frequency, measure, unit, "
        f"seasonal_adjustment, provider, definition, tenor FROM read_parquet('{data}')"))
    with pytest.raises(BatchReadError) as exc:
        read_macro_series(manifest.path)
    assert exc.value.code == "SCHEMA_COLUMN_MISMATCH"

    manifest2 = _publish_series(tmp_path / "t2", [_ms()], batch_id="ms-t2")
    data2 = manifest2.path / "rows.parquet"
    _rewrite_parquet(manifest2.path, (
        "SELECT series_id, label_zh, economy, theme, frequency, measure, unit, "
        "seasonal_adjustment, provider, definition, "
        f"CAST(NULL AS DOUBLE) AS tenor, source_series_code FROM read_parquet('{data2}')"))
    with pytest.raises(BatchReadError) as exc:
        read_macro_series(manifest2.path)
    assert exc.value.code == "SCHEMA_TYPE_MISMATCH"

    obs_out = tmp_path / "obs"
    obs_manifest = publish_parquet_batch(
        BatchSpec(batch_id="d3-obs", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1",
                  rows=[MacroObservation(series_id="cn_cpi_yoy", period_start=OCT,
                                         period_end=date(2026, 10, 31),
                                         release_id="rel_safe_202610",
                                         status=ObservationStatus.REPORTED,
                                         source_locator="fixture", value=0.4)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        obs_out, release_batches=[publish_release(obs_out).path])
    with pytest.raises(BatchReadError) as exc:
        read_macro_series(obs_manifest.path)
    assert exc.value.code == "OBJECT_MISMATCH"


def test_d3_view_store_keeps_single_responsibility_rejecting_macro_series(tmp_path):
    from src.domains.rmb_fx.parquet_batch import read_manifest
    from src.domains.rmb_fx.view import ViewError, ViewStore, register_batches

    manifest = _publish_series(tmp_path, [_ms()], batch_id="ms-view")
    store = ViewStore()
    with pytest.raises(ViewError) as exc:
        store.load(register_batches([manifest.path]), batch_dirs=[manifest.path])
    assert exc.value.code == "VIEW_SCOPE_UNSUPPORTED"
    assert store.count() == {"obs": 0, "release": 0}
    assert read_manifest(manifest.path).object_name == "macro.series"
