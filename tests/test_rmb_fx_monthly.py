"""月报数据契约：四种结果分开验收（截止前/恰好/截止后/撤回）+ 缺数不借用他期。"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis, MacroObservation, ObservationStatus, Release,
)
from src.domains.rmb_fx.monthly import (
    MonthlyError, MonthlyReport, STATE_MISSING, STATE_SUPPRESSED, STATE_VALUE, STATE_WITHDRAWN,
    month_window,
)
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.view import ViewStore, register_batches

CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)
SEP = date(2026, 9, 1)
CUTOFF = datetime(2026, 10, 31, 23, 59, 59, 999999, tzinfo=CST)


def _release(release_id, available_at, published_at=None):
    return Release(
        release_id=release_id,
        source_url=f"https://example/{release_id}",
        source_vintage=release_id,
        source_timezone="Asia/Shanghai",
        availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=available_at,
        fetched_at=available_at + timedelta(hours=1),
        raw_uri=f"file://fixture/{release_id}.xlsx",
        raw_sha256=f"sha-{release_id}",
        published_date=available_at.date(),
        published_at=published_at or available_at,
    )


def publish_month_batch(out: Path, *, month: date, release_id: str, available_at: datetime,
                        value=None, status="reported", batch_id=None, published_at=None):
    """一批 = 一个版本（release）+ 该版本在目标月份的一条观测。

    `published_at` 只用于**批次**的发布时刻（BatchSpec），release 的 published_at
    与 available_at 保持一致（verified_timestamp 门禁要求），因此批次发布时间
    不会冒充源数据可用时点。
    """
    rel = _release(release_id, available_at)
    rel_batch = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{release_id}", dataset="core.release",
                  object_name="core.release", schema_version="v1", rows=[rel],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )
    last = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    row = MacroObservation(
        series_id="cn_cpi_yoy",
        period_start=month.replace(day=1),
        period_end=last,
        release_id=release_id,
        status=ObservationStatus(status),
        source_locator=f"sheet!{release_id}",
        value=value,
    )
    return publish_parquet_batch(
        BatchSpec(batch_id=batch_id or f"obs-{release_id}", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1", rows=[row],
                  published_at=published_at or datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel_batch.path],
    ).path


def load_store(batches):
    store = ViewStore()
    refs = register_batches(batches)
    store.load(refs, batch_dirs=batches)  # 冻结登记输入
    return MonthlyReport(store)


# --------------------------------------------------------------------------- #
# 0 · 期间口径
# --------------------------------------------------------------------------- #
def test_month_window_declares_cutoff_timezone_and_inclusiveness():
    w = month_window(OCT)
    assert (w.period_start, w.period_end) == (date(2026, 10, 1), date(2026, 10, 31))
    assert w.cutoff == CUTOFF
    assert w.cutoff.utcoffset() == timedelta(hours=8)
    assert w.cutoff_inclusive is True
    assert w.to_json()["timezone"].startswith("UTC+08:00")


# --------------------------------------------------------------------------- #
# 1 · 截止前已有值
# --------------------------------------------------------------------------- #
def test_value_available_before_cutoff(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_early",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST), value=2.3,
                            # 批次发布时刻故意晚于截止时刻，不得影响选版
                            published_at=datetime(2026, 12, 1, 9, 0, tzinfo=CST)),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE
    assert got.value == 2.3
    assert got.release_id == "rel_oct_early"
    assert got.as_of == CUTOFF
    assert got.available_at == datetime(2026, 10, 20, 10, 0, tzinfo=CST)


# --------------------------------------------------------------------------- #
# 2 · 截止时刻恰好可用（边界包含）
# --------------------------------------------------------------------------- #
def test_value_available_exactly_at_cutoff_is_visible(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_edge",
                            available_at=CUTOFF, value=2.4),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE
    assert got.value == 2.4
    assert got.release_id == "rel_oct_edge"
    assert got.available_at == CUTOFF


# --------------------------------------------------------------------------- #
# 3 · 截止后才可用的修订不覆盖当时可见版本
# --------------------------------------------------------------------------- #
def test_revision_available_after_cutoff_does_not_override(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_v1",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST), value=2.3),
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_v2",
                            available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST), value=2.4),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE
    assert got.value == 2.3, "截止后才可用的修订不得覆盖当时可见版本"
    assert got.release_id == "rel_oct_v1"

    # 两个版本确实都在视图里（证明修订存在，只是截止时不可见），后续 as_of 能看到它
    store = report._store  # noqa: SLF001 - 仅用于确认两版本都已入库
    assert store.count()["release"] == 2
    later = {r["release_id"]: r for r in store.select_as_of(datetime(2026, 11, 10, tzinfo=CST))}
    assert later["rel_oct_v2"]["value"] == 2.4


def test_month_with_only_post_cutoff_release_is_missing(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_late",
                            available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST), value=2.4),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_MISSING
    assert got.value is None
    assert got.release_id is None


# --------------------------------------------------------------------------- #
# 4 · 撤回：withdrawn / NULL，不复活旧值
# --------------------------------------------------------------------------- #
def test_withdrawn_returns_null_without_resurrection(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_base",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST), value=2.3),
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_withdraw",
                            available_at=datetime(2026, 10, 25, 9, 0, tzinfo=CST),
                            value=None, status="withdrawn"),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_WITHDRAWN
    assert got.value is None
    assert got.release_id == "rel_oct_withdraw"
    assert "resurrection" in got.source


def test_withdraw_available_after_cutoff_is_not_yet_visible(tmp_path):
    """撤回在截止后才可用 → 当时仍是最新可见的 reported 值。"""
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_keep",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST), value=2.3),
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_late_wd",
                            available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST),
                            value=None, status="withdrawn"),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE
    assert got.value == 2.3
    assert got.release_id == "rel_oct_keep"


# --------------------------------------------------------------------------- #
# 6 · 同 available_at 冲突 / 源端显式缺数 / 次月零点边界
# --------------------------------------------------------------------------- #
def test_different_release_same_instant_same_value_is_not_ambiguous(tmp_path):
    """不同 release 在同一 available_at 给出相同载荷 → 不算歧义（release_id 不是业务载荷）。"""
    at = datetime(2026, 10, 20, 10, 0, tzinfo=CST)
    report = load_store([
        publish_month_batch(tmp_path / "a", month=OCT, release_id="rel_dup_a",
                            available_at=at, value=2.3),
        publish_month_batch(tmp_path / "b", month=OCT, release_id="rel_dup_b",
                            available_at=at, value=2.3),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE
    assert got.value == 2.3
    assert got.release_id in {"rel_dup_a", "rel_dup_b"}


def test_same_available_at_with_different_payload_is_ambiguous(tmp_path):
    same = datetime(2026, 10, 20, 10, 0, tzinfo=CST)
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_a",
                            available_at=same, value=2.3),
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_b",
                            available_at=same, value=2.5),
    ])
    with pytest.raises(MonthlyError) as exc:
        report.get("cn_cpi_yoy", OCT)
    assert exc.value.code == "AVAILABLE_AT_AMBIGUOUS"
    assert "rel_oct_a" in exc.value.message and "rel_oct_b" in exc.value.message


def test_same_available_at_with_identical_payload_is_not_ambiguous(tmp_path):
    same = datetime(2026, 10, 20, 10, 0, tzinfo=CST)
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_same",
                            available_at=same, value=2.3),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_VALUE and got.value == 2.3


def test_source_suppressed_is_reported_separately_from_missing(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_sup",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST),
                            value=None, status="suppressed"),
    ])
    got = report.get("cn_cpi_yoy", OCT)
    assert got.state == STATE_SUPPRESSED
    assert got.value is None
    assert got.release_id == "rel_oct_sup"
    assert "suppressed" in got.source

    # 与"无记录"区分：另一个月份仍是 missing
    missing = report.get("cn_cpi_yoy", SEP)
    assert missing.state == STATE_MISSING
    assert missing.release_id is None


def test_next_month_midnight_is_excluded_from_month_cutoff(tmp_path):
    boundary = datetime(2026, 11, 1, 0, 0, 0, tzinfo=CST)
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_midnight",
                            available_at=boundary, value=2.6),
    ])
    october = report.get("cn_cpi_yoy", OCT)
    assert october.state == STATE_MISSING, "次月零点严格晚于月末截止时刻，本月不可见"

    # 同一份数据、同一报告月份，只把 as_of 推到次月零点 → 可见（证明是边界而非数据缺失）
    after = report.get("cn_cpi_yoy", OCT, as_of=boundary)
    assert after.state == STATE_VALUE and after.value == 2.6
    assert after.as_of == boundary


# --------------------------------------------------------------------------- #
# 5 · 缺数不借用其他期间
# --------------------------------------------------------------------------- #
def test_missing_month_does_not_borrow_other_period(tmp_path):
    report = load_store([
        publish_month_batch(tmp_path / "s", month=OCT, release_id="rel_oct_only",
                            available_at=datetime(2026, 10, 20, 10, 0, tzinfo=CST), value=2.3),
    ])
    got = report.get("cn_cpi_yoy", SEP)
    assert got.state == STATE_MISSING
    assert got.value is None
    assert got.release_id is None

    # 同一 store 里 10 月有值，但 9 月不会拿 10 月的值顶上
    october = report.get("cn_cpi_yoy", OCT)
    assert october.state == STATE_VALUE and october.value == 2.3
