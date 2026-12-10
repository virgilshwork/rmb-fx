"""观测批次提交前的 release 引用覆盖校验（宏观 / FX / 两张 SAFE 表）。"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    FxPriceMonthEnd,
    InstrumentKind,
    MacroObservation,
    ObservationStatus,
    Release,
    SafeCrossborderMonthly,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.parquet_batch import (
    MANIFEST_NAME,
    BatchReadError,
    load_releases,
    publish_parquet_batch,
    read_manifest,
)
from src.domains.rmb_fx.publish import BatchSpec, PublishError

CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #
def release(release_id="rel_safe_202610", **over) -> Release:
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


def publish_release(out: Path, rows=None, batch_id="rel-1"):
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id, dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=rows or [release()],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )


def safe_conversion(release_id="rel_safe_202610"):
    return SafeFxConversionMonthly(
        period_month=OCT, item="total", scope=Scope.ALL, currency="all", release_id=release_id,
        settlement_mn=1816200.0, sale_mn=1446500.0, status=ObservationStatus.REPORTED,
        source_locator="synthetic",
    )


def safe_crossborder(release_id="rel_safe_202610"):
    return SafeCrossborderMonthly(
        period_month=OCT, item="total", currency="all", scope="all", release_id=release_id,
        income_mn=51330.0, expenditure_mn=46160.0, status=ObservationStatus.REPORTED,
        source_locator="synthetic",
    )


def fx_price(release_id="rel_safe_202610"):
    return FxPriceMonthEnd(
        series_id="cfets_rmb_index", report_month=OCT, release_id=release_id,
        instrument_kind=InstrumentKind.INDEX_LEVEL, observed_date=date(2026, 10, 30),
        value=103.77, status=ObservationStatus.REPORTED, source_locator="synthetic",
        official_mom_pct=0.55,
    )


def macro_obs(release_id="rel_safe_202610"):
    return MacroObservation(
        series_id="cn_cpi_yoy", period_start=OCT, period_end=date(2026, 10, 31),
        release_id=release_id, status=ObservationStatus.REPORTED,
        source_locator="synthetic", value=2.3,
    )


def obs_spec(rows, object_name, dataset, batch_id="obs-1"):
    return BatchSpec(batch_id=batch_id, dataset=dataset, object_name=object_name,
                     schema_version="v1", rows=rows,
                     published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST))


# --------------------------------------------------------------------------- #
# 提交前：无引用 / 引用不覆盖
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "object_name,dataset,row_factory",
    [
        ("safe.fx_conversion_monthly", "safe.fx_conversion_monthly", safe_conversion),
        ("safe.crossborder_monthly", "safe.crossborder_monthly", safe_crossborder),
        ("fx.price_month_end", "fx.price_month_end", fx_price),
        ("macro.observation", "macro.observation", macro_obs),
    ],
)
def test_observation_without_release_ref_is_rejected(
    tmp_path, object_name, dataset, row_factory
):
    out = tmp_path / "store"
    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(obs_spec([row_factory()], object_name, dataset), out)
    assert exc.value.code == "RELEASE_REF_MISSING"
    assert not (out / dataset / "obs-1").exists()
    assert list(tmp_path.rglob(MANIFEST_NAME)) == []


@pytest.mark.parametrize(
    "object_name,dataset,row_factory",
    [
        ("safe.fx_conversion_monthly", "safe.fx_conversion_monthly", safe_conversion),
        ("safe.crossborder_monthly", "safe.crossborder_monthly", safe_crossborder),
        ("fx.price_month_end", "fx.price_month_end", fx_price),
        ("macro.observation", "macro.observation", macro_obs),
    ],
)
def test_release_batch_without_the_needed_id_is_rejected(
    tmp_path, object_name, dataset, row_factory
):
    """引用批次存在、身份与校验都通过，但行的 release_id 不在其中 → 发布拒绝。"""
    out = tmp_path / "store"
    ref = publish_release(out, [release("rel_other_202610")])

    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(
            obs_spec([row_factory("rel_safe_202610")], object_name, dataset), out,
            release_batches=[ref.path],
        )
    assert exc.value.code == "RELEASE_COVERAGE_MISSING"
    assert "rel_safe_202610" in exc.value.message
    assert not (out / dataset / "obs-1").exists(), "失败不得留下已提交清单"


def test_cross_root_release_ref_is_rejected(tmp_path):
    inside = tmp_path / "store"
    outside = tmp_path / "elsewhere"
    ref = publish_release(outside)

    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(
            obs_spec([safe_conversion()], "safe.fx_conversion_monthly", "safe.fx_conversion_monthly"),
            inside, release_batches=[ref.path],
        )
    assert exc.value.code == "RELEASE_REF_NOT_SAME_ROOT"
    assert not (inside / "safe.fx_conversion_monthly" / "obs-1").exists()


def test_corrupted_release_batch_data_is_rejected_at_publish(tmp_path):
    out = tmp_path / "store"
    ref = publish_release(out)
    data = Path(ref.data_file)
    data.write_bytes(data.read_bytes() + b"\x00corrupt")

    with pytest.raises(BatchReadError) as exc:
        publish_parquet_batch(
            obs_spec([safe_conversion()], "safe.fx_conversion_monthly", "safe.fx_conversion_monthly"),
            out, release_batches=[ref.path],
        )
    assert exc.value.code == "DATA_SHA_MISMATCH"
    assert not (out / "safe.fx_conversion_monthly" / "obs-1").exists()


def test_release_data_identity_must_be_core_release(tmp_path):
    out = tmp_path / "store"
    ref = publish_release(out)
    # 用观测批次冒充 release 批次（自身合法，但不是 core.release）
    fake = publish_parquet_batch(
        obs_spec([macro_obs()], "macro.observation", "macro.observation", batch_id="not-release"),
        out, release_batches=[ref.path],
    )
    with pytest.raises(PublishError) as exc:
        publish_parquet_batch(
            obs_spec([safe_conversion()], "safe.fx_conversion_monthly", "safe.fx_conversion_monthly"),
            out, release_batches=[fake.path],
        )
    assert exc.value.code == "RELEASE_REF_MISMATCH"


# --------------------------------------------------------------------------- #
# 读取已有坏批次：引用存在但缺该 release_id
# --------------------------------------------------------------------------- #
def test_reading_existing_bad_safe_batch_is_rejected(tmp_path):
    out = tmp_path / "store"
    ref = publish_release(out)
    man = publish_parquet_batch(
        obs_spec([safe_conversion()], "safe.fx_conversion_monthly", "safe.fx_conversion_monthly"),
        out, release_batches=[ref.path],
    )

    # 在数据文件里追加一行引用了未随批次发布的 release_id，并同步哈希与行数
    data = Path(man.data_file)
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE t AS SELECT * FROM read_parquet(?)", [str(data)])
        con.execute(
            "INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ["2026-10-01", "total", "customer", "all", "rel_not_published",
             1.0, 1.0, "reported", "synthetic", None, None],
        )
        con.execute("COPY (SELECT * FROM t) TO ? (FORMAT PARQUET)", [str(data)])
    finally:
        con.close()

    import hashlib
    import json

    manifest_path = Path(man.path) / MANIFEST_NAME
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["data_sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
    payload["row_count"] = 2
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        load_releases(man.path)
    assert exc.value.code == "RELEASE_COVERAGE_MISSING"
    assert "rel_not_published" in exc.value.message


def test_covered_safe_batch_still_reads(tmp_path):
    out = tmp_path / "store"
    ref = publish_release(out)
    man = publish_parquet_batch(
        obs_spec([safe_conversion()], "safe.fx_conversion_monthly", "safe.fx_conversion_monthly"),
        out, release_batches=[ref.path],
    )
    releases = load_releases(man.path)
    assert set(releases) == {"rel_safe_202610"}
    assert read_manifest(man.path).release_batches[0]["dataset"] == "core.release"
