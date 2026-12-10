"""清单结构校验 + core.release 批次引用 + 纯落盘多批次回放。

约定：观测批次与 release 批次必须发布在**同一个发布根**下，
引用按 <root>/<dataset>/<batch_id> 解析，跨根引用视为缺失。
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis,
    MacroObservation,
    ObservationStatus,
    Release,
    SafeFxConversionMonthly,
    Scope,
)
from src.domains.rmb_fx.parquet_batch import (
    MANIFEST_NAME,
    BatchReadError,
    load_replay,
    load_releases,
    publish_parquet_batch,
    read_manifest,
    read_rows,
)
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.versioning import select_as_of

CST = timezone(timedelta(hours=8))
FIXTURES = Path(__file__).parent / "fixtures" / "rmb_fx"


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #
def _release_rows() -> dict[str, Release]:
    payload = json.loads((FIXTURES / "releases.json").read_text(encoding="utf-8"))
    out = {}
    for p in payload["releases"]:
        out[p["release_id"]] = Release(
            release_id=p["release_id"],
            source_url=p["source_url"],
            source_vintage=p["source_vintage"],
            source_timezone=p["source_timezone"],
            availability_basis=AvailabilityBasis(p["availability_basis"]),
            available_at=datetime.fromisoformat(p["available_at"]),
            fetched_at=datetime.fromisoformat(p["fetched_at"]),
            raw_uri=p["raw_uri"],
            raw_sha256=p["raw_sha256"],
            published_date=datetime.fromisoformat(p["published_date"]).date() if p.get("published_date") else None,
            published_at=datetime.fromisoformat(p["published_at"]) if p.get("published_at") else None,
        )
    return out


def publish_releases(releases, out, batch_id="rel-batch-1", published_at=None):
    return publish_parquet_batch(
        BatchSpec(
            batch_id=batch_id,
            dataset="core.release",
            object_name="core.release",
            schema_version="v1",
            rows=list(releases),
            published_at=published_at or datetime(2026, 12, 10, 9, 0, tzinfo=CST),
        ),
        out,
    )


def macro_row(release_id, value, status="reported"):
    return MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=datetime(2026, 10, 1).date(),
        period_end=datetime(2026, 10, 31).date(),
        release_id=release_id,
        status=ObservationStatus(status),
        source_locator="synthetic",
        value=value,
    )


def publish_observations(rows, out, release_dirs=(), batch_id="obs-1", published_at=None):
    return publish_parquet_batch(
        BatchSpec(
            batch_id=batch_id,
            dataset="macro.observation",
            object_name="macro.observation",
            schema_version="v1",
            rows=rows,
            published_at=published_at or datetime(2026, 12, 10, 9, 0, tzinfo=CST),
        ),
        out,
        release_batches=list(release_dirs),
    )


def _patch_manifest(batch: Path, **changes) -> None:
    payload = json.loads((batch / MANIFEST_NAME).read_text(encoding="utf-8"))
    payload.update(changes)
    (batch / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")


def _manifest_only(out: Path) -> Path:
    """发布一个带 release 引用的观测批次，用于清单结构校验测试。"""
    ref = publish_releases([_release_rows()["rel_cpi_v1"]], out, batch_id="rel-for-manifest")
    return publish_observations([macro_row("rel_cpi_v1", 2.3)], out, [ref.path],
                                batch_id="obs-ok").path


# --------------------------------------------------------------------------- #
# 门禁 A · 清单结构校验
# --------------------------------------------------------------------------- #
def test_corrupt_json_is_manifest_invalid(tmp_path):
    man = _manifest_only(tmp_path / "store")
    (man / MANIFEST_NAME).write_text("{not json", encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"
    assert str(man) in exc.value.message


def test_non_object_json_is_manifest_invalid(tmp_path):
    man = _manifest_only(tmp_path / "store")
    (man / MANIFEST_NAME).write_text("[1, 2, 3]", encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"
    assert "顶层应为对象" in exc.value.message


def test_missing_field_is_manifest_invalid(tmp_path):
    man = _manifest_only(tmp_path / "store")
    payload = json.loads((man / MANIFEST_NAME).read_text(encoding="utf-8"))
    payload.pop("row_count")
    (man / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"
    assert "row_count" in exc.value.message


def test_wrong_field_type_is_manifest_invalid(tmp_path):
    man = _manifest_only(tmp_path / "store")
    _patch_manifest(man, row_count="2")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"
    assert "row_count" in exc.value.message


def test_bool_is_not_accepted_as_row_count(tmp_path):
    man = _manifest_only(tmp_path / "store")
    _patch_manifest(man, row_count=True)

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"


def test_bad_sha_shape_is_manifest_invalid(tmp_path):
    man = _manifest_only(tmp_path / "store")
    _patch_manifest(man, data_sha256="not-a-sha")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_INVALID"
    assert "data_sha256" in exc.value.message


def test_naive_published_at_is_rejected(tmp_path):
    man = _manifest_only(tmp_path / "store")
    _patch_manifest(man, published_at="2026-12-10T09:00:00")

    with pytest.raises(BatchReadError) as exc:
        read_manifest(man)
    assert exc.value.code == "MANIFEST_TIMESTAMP_INVALID"
    assert "时区" in exc.value.message


# --------------------------------------------------------------------------- #
# 门禁 B · core.release 批次引用
# --------------------------------------------------------------------------- #
def test_release_batch_round_trip_preserves_offset(tmp_path):
    out = tmp_path / "store"
    releases = _release_rows()
    rel_batch = publish_releases([releases["rel_safe_202610"]], out)

    back = read_rows(rel_batch.path)[0]
    assert back["available_at"] == "2026-11-17T00:00:00+08:00"
    assert back["published_at"] is None
    assert back["published_date"] == datetime(2026, 11, 16).date()
    assert back["source_timezone"] == "Asia/Shanghai"

    obs = publish_observations([macro_row("rel_safe_202610", 2.0)], out,
                               [rel_batch.path], batch_id="obs-safe")
    rel = load_releases(obs.path)["rel_safe_202610"]
    assert rel.available_at == datetime(2026, 11, 17, 0, 0, tzinfo=CST)
    assert rel.available_at.utcoffset() == timedelta(hours=8)
    assert rel.published_at is None
    assert rel.availability_basis is AvailabilityBasis.VERIFIED_DATE_ONLY


def test_replay_needs_no_test_json(tmp_path):
    out = tmp_path / "store"
    releases = _release_rows()
    rels = [releases["rel_cpi_v1"], releases["rel_cpi_v2_revised"], releases["rel_cpi_v3_withdrawn"]]
    rel_batch = publish_releases(rels, out)
    obs = publish_observations(
        [macro_row("rel_cpi_v1", 2.3), macro_row("rel_cpi_v2_revised", 2.4),
         macro_row("rel_cpi_v3_withdrawn", None, status="withdrawn")],
        out, [rel_batch.path], batch_id="obs-cpi",
        published_at=datetime(2027, 2, 1, 9, 0, tzinfo=CST),  # 批次发布晚于全部源数据可用时点
    )

    observations, restored = load_replay(obs.path)
    assert len(observations) == 3
    assert set(restored) == {"rel_cpi_v1", "rel_cpi_v2_revised", "rel_cpi_v3_withdrawn"}

    def pick(as_of: str):
        return select_as_of(observations, restored, datetime.fromisoformat(as_of))[0]

    assert pick("2026-11-10T00:00:00+08:00").value == 2.3
    assert pick("2026-12-10T00:00:00+08:00").value == 2.4
    late = pick("2027-01-20T00:00:00+08:00")
    assert late.status is ObservationStatus.WITHDRAWN
    assert late.value is None, "撤回不得复活旧值"


def test_missing_release_ref_is_rejected(tmp_path):
    man = _manifest_only(tmp_path / "store")
    # 发布时已强制引用；这里模拟"清单里引用被抹掉"的坏批次
    payload = json.loads((man / MANIFEST_NAME).read_text(encoding="utf-8"))
    payload.pop("release_batches", None)
    (man / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        load_releases(man)
    assert exc.value.code == "RELEASE_REF_MISSING"


def test_release_ref_hash_mismatch_is_rejected(tmp_path):
    out = tmp_path / "store"
    rel_batch = publish_releases([_release_rows()["rel_cpi_v1"]], out)
    obs = publish_observations([macro_row("rel_cpi_v1", 2.3)], out, [rel_batch.path])

    manifest_path = Path(rel_batch.path) / MANIFEST_NAME
    manifest_path.write_text(manifest_path.read_text(encoding="utf-8") + " ", encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        load_releases(obs.path)
    assert exc.value.code == "RELEASE_REF_MISMATCH"


def test_conflicting_release_id_across_refs_is_rejected(tmp_path):
    import dataclasses

    out = tmp_path / "store"
    base = _release_rows()["rel_cpi_v1"]
    first = publish_releases([base], out, batch_id="rel-a")
    # 同一个 release_id 的两份内容：可用时点与原文哈希都不同，但各自都是合法行
    changed = dataclasses.replace(
        base,
        published_at=datetime(2026, 11, 9, 11, 0, tzinfo=CST),
        available_at=datetime(2026, 11, 9, 11, 0, tzinfo=CST),
        raw_sha256="sha-cpi-v1-conflict",
    )
    second = publish_releases([changed], out, batch_id="rel-b")

    # 发布端已拦冲突；这里模拟"清单里被塞进第二个引用"的坏批次，验证读取端也拒
    obs = publish_observations([macro_row("rel_cpi_v1", 2.3)], out, [first.path])
    payload = json.loads((Path(obs.path) / MANIFEST_NAME).read_text(encoding="utf-8"))
    payload["release_batches"].append(
        {
            "dataset": "core.release",
            "batch_id": "rel-b",
            "manifest_sha256": hashlib.sha256((Path(second.path) / MANIFEST_NAME).read_bytes()).hexdigest(),
        }
    )
    (Path(obs.path) / MANIFEST_NAME).write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        load_releases(obs.path)
    assert exc.value.code == "RELEASE_CONFLICT"


def test_naive_available_at_in_data_is_rejected(tmp_path):
    out = tmp_path / "store"
    rel_batch = publish_releases([_release_rows()["rel_safe_202610"]], out)
    obs = publish_observations([macro_row("rel_safe_202610", 2.0)], out, [rel_batch.path])

    # 发布通过后再篡改 release 数据，验证读取端拒绝（发布端另有同类负向测试）
    data = Path(rel_batch.data_file)
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE r AS SELECT * FROM read_parquet(?)", [str(data)])
        con.execute(
            "COPY (SELECT release_id, source_url, source_vintage, source_timezone, availability_basis, "
            "'2026-11-17T00:00:00' AS available_at, fetched_at, raw_uri, raw_sha256, published_date, "
            "published_at, first_seen_at FROM r) TO ? (FORMAT PARQUET)",
            [str(data)],
        )
    finally:
        con.close()
    _patch_manifest(rel_batch.path, data_sha256=hashlib.sha256(data.read_bytes()).hexdigest(), row_count=1)
    # 同步更新观测清单里记录的引用哈希，否则会先被 RELEASE_REF_MISMATCH 拦住
    obs_payload = json.loads((Path(obs.path) / MANIFEST_NAME).read_text(encoding="utf-8"))
    obs_payload["release_batches"][0]["manifest_sha256"] = hashlib.sha256(
        (Path(rel_batch.path) / MANIFEST_NAME).read_bytes()
    ).hexdigest()
    (Path(obs.path) / MANIFEST_NAME).write_text(json.dumps(obs_payload), encoding="utf-8")

    with pytest.raises(BatchReadError) as exc:
        load_releases(obs.path)
    assert exc.value.code == "TIMESTAMP_NO_OFFSET"


# --------------------------------------------------------------------------- #
# 判别性验收 · 批次 published_at ≠ 源数据 available_at
# --------------------------------------------------------------------------- #
def test_date_only_evidence_uses_available_at_not_batch_published_at(tmp_path):
    out = tmp_path / "store"
    rel_batch = publish_releases([_release_rows()["rel_safe_202610"]], out)

    safe_row = SafeFxConversionMonthly(
        period_month=datetime(2026, 10, 1).date(),
        item="total",
        scope=Scope.ALL,
        currency="all",
        release_id="rel_safe_202610",
        settlement_mn=1816200.0,
        sale_mn=1446500.0,
        status=ObservationStatus.REPORTED,
        source_locator="synthetic",
    )
    batch = publish_parquet_batch(
        BatchSpec(
            batch_id="safe-202610",
            dataset="safe.fx_conversion_monthly",
            object_name="safe.fx_conversion_monthly",
            schema_version="v1",
            rows=[safe_row],
            published_at=datetime(2026, 11, 18, 9, 20, tzinfo=CST),  # 晚于源数据可用时点
        ),
        out,
        release_batches=[rel_batch.path],
    )

    rows = read_rows(batch.path)
    restored = load_releases(batch.path)
    observations = [
        SafeFxConversionMonthly(
            period_month=r["period_month"],
            item=r["item"],
            scope=Scope(r["scope"]),
            currency=r["currency"],
            release_id=r["release_id"],
            settlement_mn=r["settlement_mn"],
            sale_mn=r["sale_mn"],
            status=ObservationStatus(r["status"]),
            source_locator=r["source_locator"],
        )
        for r in rows
    ]

    def visible(moment: str) -> int:
        return len(select_as_of(observations, restored, datetime.fromisoformat(moment)))

    assert visible("2026-11-16T18:00:00+08:00") == 0, "仅日期证据在源站次日零点前不可见"
    assert visible("2026-11-17T00:00:00+08:00") == 1, "次日零点起可见"
    assert visible("2026-11-17T12:00:00+08:00") == 1, "不得用批次 published_at(11-18 09:20) 顶替 available_at"
