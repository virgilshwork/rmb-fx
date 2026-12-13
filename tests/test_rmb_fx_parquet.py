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
