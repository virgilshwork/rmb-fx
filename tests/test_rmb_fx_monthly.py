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


# --------------------------------------------------------------------------- #
# Task D3 · 宏观特例规则（E 频阶梯 / 1–2 月合并期 / pp 变动 / 上期参考）
# --------------------------------------------------------------------------- #
def _d3_obs(out, *, sid, ps, pe, value, status="reported", rid=None, at=None):
    """发布单条 macro.observation（自建 release），返回批次目录路径。"""
    rid = rid or f"d3-{sid}-{ps.isoformat()}-{status}"
    at = at or datetime(2026, 10, 20, 18, 0, tzinfo=CST)
    rel_batch = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)),
        out,
    )
    row = MacroObservation(
        series_id=sid, period_start=ps, period_end=pe, release_id=rid,
        status=ObservationStatus(status), source_locator=f"fixture!{sid}",
        value=value, observation_date=None,
    )
    return publish_parquet_batch(
        BatchSpec(batch_id=f"obs-{rid}", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1", rows=[row],
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel_batch.path],
    ).path


POLICY = "policy.rate.7d"


def test_d3_step_rate_month_end_latest_effective_and_same_date_revision(tmp_path):
    out = tmp_path / "s1"
    batches = [
        _d3_obs(out, sid=POLICY, ps=date(2026, 9, 15), pe=date(2026, 9, 15), value=1.80,
                rid="step-sep", at=datetime(2026, 9, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="step-oct-init", at=datetime(2026, 10, 10, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.65,
                rid="step-oct-rev", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.60,
                rid="step-oct-late",
                at=datetime(2026, 11, 1, 0, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 11, 2), pe=date(2026, 11, 2), value=1.50,
                rid="step-nov", at=datetime(2026, 10, 25, 10, 0, tzinfo=CST)),
    ]
    report = load_store(batches)
    res = report.get_step_rate(POLICY, OCT)
    assert res.state == STATE_VALUE
    assert res.value == pytest.approx(1.65)
    assert res.effective_date == date(2026, 10, 10)
    assert res.month == OCT
    payload = res.to_json()
    assert set(payload) == {"series_id", "month", "as_of", "state", "value",
                            "effective_date", "release_id", "available_at",
                            "selection_basis"}
    assert len(payload) == 9

    later = report.get_step_rate(POLICY, OCT, as_of=datetime(2026, 11, 1, 0, 0, tzinfo=CST))
    assert later.value == pytest.approx(1.60), "截止后修订仅在显式更晚截面可见"

    edge = report.get_step_rate(POLICY, OCT, as_of=CUTOFF)
    assert edge.value == pytest.approx(1.65), "微秒边界包含生效"


def test_d3_step_rate_withdrawn_drops_node_without_resurrection_and_falls_back(tmp_path):
    out = tmp_path / "s2"
    a = [
        _d3_obs(out, sid=POLICY, ps=date(2026, 9, 15), pe=date(2026, 9, 15), value=1.80,
                rid="a-sep", at=datetime(2026, 9, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="a-oct-init", at=datetime(2026, 10, 10, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=None,
                status="withdrawn", rid="a-oct-wd",
                at=datetime(2026, 10, 25, 10, 0, tzinfo=CST)),
    ]
    res_a = load_store(a).get_step_rate(POLICY, OCT)
    assert res_a.state == STATE_VALUE
    assert res_a.value == pytest.approx(1.80), "同生效日撤回后整点剔除，绝不复活旧值"
    assert res_a.effective_date == date(2026, 9, 15)

    out_b = tmp_path / "s2b"
    b = [
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="b-oct-init", at=datetime(2026, 10, 10, 10, 0, tzinfo=CST)),
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=None,
                status="withdrawn", rid="b-oct-wd",
                at=datetime(2026, 10, 25, 10, 0, tzinfo=CST)),
    ]
    res_b = load_store(b).get_step_rate(POLICY, OCT)
    assert res_b.state == STATE_MISSING
    assert res_b.value is None and res_b.effective_date is None
    assert res_b.release_id is None

    out_c = tmp_path / "s2c"
    empty = [_d3_obs(out_c, sid=POLICY, ps=date(2026, 9, 15), pe=date(2026, 9, 15),
                     value=1.80, rid="c-sep", at=datetime(2026, 9, 15, 10, 0, tzinfo=CST))]
    res_c = load_store(empty).get_step_rate("policy.rate.unknown", OCT)
    assert res_c.state == STATE_MISSING and res_c.value is None


def test_d3_step_rate_suppressed_preserved_without_fallback_and_excludes_monthly_rows(tmp_path):
    out = tmp_path / "s3"
    a = [
        _d3_obs(out, sid=POLICY, ps=date(2026, 9, 15), pe=date(2026, 9, 15), value=1.80,
                rid="s3-sep", at=datetime(2026, 9, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=None,
                status="suppressed", rid="s3-oct-sp",
                at=datetime(2026, 10, 12, 10, 0, tzinfo=CST)),
    ]
    res_a = load_store(a).get_step_rate(POLICY, OCT)
    assert res_a.state == STATE_SUPPRESSED
    assert res_a.value is None
    assert res_a.effective_date == date(2026, 10, 10), "suppressed 不得回退到更早生效日"

    out_b = tmp_path / "s3b"
    b = [
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 9, 15), pe=date(2026, 9, 15), value=1.80,
                rid="s3b-sep", at=datetime(2026, 9, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 10, 1), pe=date(2026, 10, 31), value=9.99,
                rid="s3b-month", at=datetime(2026, 10, 31, 10, 0, tzinfo=CST)),
    ]
    res_b = load_store(b).get_step_rate(POLICY, OCT)
    assert res_b.value == pytest.approx(1.80), "整月区间行不得混入阶梯选版"


def test_d3_step_rate_ambiguous_and_naive_as_of_errors(tmp_path):
    out = tmp_path / "s4"
    a = [
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="s4-a", at=datetime(2026, 10, 20, 18, 0, tzinfo=CST)),
        _d3_obs(out, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.65,
                rid="s4-b", at=datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc)),
    ]
    with pytest.raises(MonthlyError) as exc:
        load_store(a).get_step_rate(POLICY, OCT)
    assert exc.value.code == "AVAILABLE_AT_AMBIGUOUS"
    assert "s4-a" in exc.value.message and "s4-b" in exc.value.message

    out_b = tmp_path / "s4b"
    b = [
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="s4b-1", at=datetime(2026, 10, 20, 18, 0, tzinfo=CST)),
        _d3_obs(out_b, sid=POLICY, ps=date(2026, 10, 10), pe=date(2026, 10, 10), value=1.70,
                rid="s4b-2", at=datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc)),
    ]
    res_b = load_store(b).get_step_rate(POLICY, OCT)
    assert res_b.state == STATE_VALUE and res_b.value == pytest.approx(1.70)

    report = load_store(b)
    with pytest.raises(MonthlyError) as exc:
        report.get_step_rate(POLICY, OCT, as_of=datetime(2026, 10, 20, 18, 0))
    assert exc.value.code == "AS_OF_NAIVE"

    nan_report = load_store(b)
    nan_report._store.conn.execute(
        "UPDATE obs SET value = ? WHERE series_id = ?", [float("nan"), POLICY])
    with pytest.raises(MonthlyError) as exc:
        nan_report.get_step_rate(POLICY, OCT)
    assert exc.value.code == "OBSERVATION_INVALID"


def test_d3_jan_feb_combined_common_and_leap_year_and_non_feb_rejected(tmp_path):
    out = tmp_path / "jf"
    a = [
        _d3_obs(out, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28), value=5.2,
                rid="jf-2026", at=datetime(2026, 3, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="cn_gdp_yoy", ps=date(2024, 1, 1), pe=date(2024, 2, 29), value=7.0,
                rid="jf-2024", at=datetime(2024, 3, 15, 10, 0, tzinfo=CST)),
    ]
    report = load_store(a)
    mar = datetime(2026, 3, 20, 10, 0, tzinfo=CST)
    res = report.get_jan_feb_combined("cn_gdp_yoy", date(2026, 2, 1), as_of=mar)
    assert res.state == STATE_VALUE and res.value == pytest.approx(5.2)
    assert res.period_start == date(2026, 1, 1) and res.period_end == date(2026, 2, 28)
    assert res.period_label == "1–2 月" and res.is_combined_period is True
    assert len(res.to_json()) == 12

    leap = report.get_jan_feb_combined(
        "cn_gdp_yoy", date(2024, 2, 1), as_of=datetime(2024, 3, 20, 10, 0, tzinfo=CST))
    assert leap.value == pytest.approx(7.0) and leap.period_end == date(2024, 2, 29)

    missing = report.get_jan_feb_combined(
        "cn_gdp_yoy", date(2025, 2, 1), as_of=datetime(2025, 3, 20, 10, 0, tzinfo=CST))
    assert missing.state == STATE_MISSING and missing.value is None
    assert missing.period_label == "1–2 月"

    for bad in (date(2026, 1, 1), date(2026, 3, 1)):
        with pytest.raises(MonthlyError) as exc:
            report.get_jan_feb_combined("cn_gdp_yoy", bad)
        assert exc.value.code == "INVALID_COMBINED_MONTH"
    with pytest.raises(MonthlyError) as exc:
        report.get_jan_feb_combined("cn_gdp_yoy", date(2026, 2, 1),
                                    as_of=datetime(2026, 3, 1, 0, 0))
    assert exc.value.code == "AS_OF_NAIVE"

    amb_dir = tmp_path / "jf-amb"
    amb = [
        _d3_obs(amb_dir, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28),
                value=5.2, rid="jfa", at=datetime(2026, 3, 15, 18, 0, tzinfo=CST)),
        _d3_obs(amb_dir, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28),
                value=5.9, rid="jfb", at=datetime(2026, 3, 15, 10, 0, tzinfo=timezone.utc)),
    ]
    with pytest.raises(MonthlyError) as exc:
        load_store(amb).get_jan_feb_combined("cn_gdp_yoy", date(2026, 2, 1), as_of=mar)
    assert exc.value.code == "AVAILABLE_AT_AMBIGUOUS"

    wd_dir = tmp_path / "jf-wd"
    wd = [
        _d3_obs(wd_dir, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28),
                value=None, status="withdrawn", rid="jfwd",
                at=datetime(2026, 3, 15, 10, 0, tzinfo=CST)),
    ]
    res_wd = load_store(wd).get_jan_feb_combined(
        "cn_gdp_yoy", date(2026, 2, 1), as_of=mar)
    assert res_wd.state == STATE_WITHDRAWN and res_wd.value is None

    sp_dir = tmp_path / "jf-sp"
    sp = [
        _d3_obs(sp_dir, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28),
                value=None, status="suppressed", rid="jfsp",
                at=datetime(2026, 3, 15, 10, 0, tzinfo=CST)),
    ]
    res_sp = load_store(sp).get_jan_feb_combined(
        "cn_gdp_yoy", date(2026, 2, 1), as_of=mar)
    assert res_sp.state == STATE_SUPPRESSED and res_sp.value is None


def test_d3_feb_single_month_get_never_reads_jan_feb_combined_row(tmp_path):
    out = tmp_path / "iso"
    a = [
        _d3_obs(out, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28), value=5.2,
                rid="iso-2026-combined", at=datetime(2026, 3, 15, 10, 0, tzinfo=CST)),
    ]
    report = load_store(a)
    mar = datetime(2026, 3, 20, 10, 0, tzinfo=CST)
    single = report.get("cn_gdp_yoy", date(2026, 2, 1), as_of=mar)
    assert single.state == STATE_MISSING and single.value is None
    assert report.get_jan_feb_combined(
        "cn_gdp_yoy", date(2026, 2, 1), as_of=mar).value == pytest.approx(5.2)

    out_b = tmp_path / "iso2"
    b = [
        _d3_obs(out_b, sid="cn_gdp_yoy", ps=date(2026, 1, 1), pe=date(2026, 2, 28), value=5.2,
                rid="iso2-combined", at=datetime(2026, 3, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out_b, sid="cn_gdp_yoy", ps=date(2026, 2, 1), pe=date(2026, 2, 28), value=4.1,
                rid="iso2-single", at=datetime(2026, 3, 16, 10, 0, tzinfo=CST)),
    ]
    report_b = load_store(b)
    mar_b = datetime(2026, 3, 20, 10, 0, tzinfo=CST)
    assert report_b.get("cn_gdp_yoy", date(2026, 2, 1), as_of=mar_b).value == pytest.approx(4.1)
    assert report_b.get_jan_feb_combined(
        "cn_gdp_yoy", date(2026, 2, 1), as_of=mar_b).value == pytest.approx(5.2)

    out_c = tmp_path / "iso3"
    c = [
        _d3_obs(out_c, sid="cn_gdp_yoy", ps=date(2024, 1, 1), pe=date(2024, 2, 29), value=7.0,
                rid="iso3-combined", at=datetime(2024, 3, 15, 10, 0, tzinfo=CST)),
    ]
    report_c = load_store(c)
    mar_c = datetime(2024, 3, 20, 10, 0, tzinfo=CST)
    assert report_c.get("cn_gdp_yoy", date(2024, 2, 1), as_of=mar_c).state == STATE_MISSING
    assert report_c.get_jan_feb_combined(
        "cn_gdp_yoy", date(2024, 2, 1), as_of=mar_c).value == pytest.approx(7.0)


def test_d3_compute_pp_change_formula_same_cutoff_and_fast_fail(tmp_path):
    out = tmp_path / "pp"
    a = [
        _d3_obs(out, sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5,
                rid="pp-sep-init", at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.6,
                rid="pp-sep-rev", at=datetime(2026, 10, 15, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.9,
                rid="pp-sep-late", at=datetime(2026, 11, 5, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.3,
                rid="pp-oct", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
    ]
    report = load_store(a)

    early = report.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP,
                                     as_of=datetime(2026, 10, 1, 0, 0, tzinfo=CST))
    assert early.base_value == pytest.approx(1.5)

    res = report.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert res.status == "ok"
    assert res.unit == "pp"
    assert res.base_value == pytest.approx(1.6), "缺省 as_of 两期同截面"
    assert res.current_value == pytest.approx(2.3)
    assert res.pp_change == pytest.approx(0.7)

    plain_dir = tmp_path / "pp-plain"
    plain = [
        _d3_obs(plain_dir, sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5,
                rid="plain-sep", at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        _d3_obs(plain_dir, sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.3,
                rid="plain-oct", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
    ]
    plain_res = load_store(plain).compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert plain_res.pp_change == pytest.approx(0.8), "1.5 → 2.3 = +0.8 pp"
    assert res.cutoff_source == "month_window default"
    assert len(res.to_json()) == 16

    flat_dir = tmp_path / "pp-flat"
    flat = [
        _d3_obs(flat_dir, sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=2.0,
                rid="flat-sep", at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        _d3_obs(flat_dir, sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.0,
                rid="flat-oct", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
    ]
    flat_res = load_store(flat).compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert flat_res.pp_change == 0.0
    assert str(flat_res.pp_change) == "0.0", "平盘不得出现 -0.0"

    with pytest.raises(MonthlyError) as exc:
        report.compute_pp_change("cn_cpi_yoy", SEP, base_month=SEP)
    assert exc.value.code == "BASE_MONTH_INVALID"
    with pytest.raises(MonthlyError) as exc:
        report.compute_pp_change("cn_cpi_yoy", OCT, as_of=datetime(2026, 11, 1, 0, 0))
    assert exc.value.code == "AS_OF_NAIVE"


def test_d3_compute_pp_change_blocks_on_missing_withdrawn_suppressed_invalid_and_ambiguous(
        tmp_path):
    def build(tag, rows):
        out = tmp_path / tag
        return load_store([_d3_obs(out, **r) for r in rows])

    base_missing = build("bm", [
        dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.3, rid="bm-oct",
             at=datetime(2026, 10, 20, 10, 0, tzinfo=CST))])
    res = base_missing.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert res.status == "blocked" and res.pp_change is None
    assert res.blocker_code == "BASE_OBSERVATION_MISSING"

    cur_missing = build("cm", [
        dict(sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="cm-sep",
             at=datetime(2026, 9, 25, 10, 0, tzinfo=CST))])
    res = cur_missing.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert res.blocker_code == "OBSERVATION_MISSING"

    withdrawn = build("wd", [
        dict(sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="wd-sep",
             at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=None, status="withdrawn",
             rid="wd-oct", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST))])
    res = withdrawn.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert res.blocker_code == "OBSERVATION_WITHDRAWN"
    with pytest.raises(MonthlyError) as exc:
        withdrawn.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP, strict=True)
    assert exc.value.code == "OBSERVATION_WITHDRAWN"

    suppressed = build("sp", [
        dict(sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="sp-sep",
             at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=None,
             status="suppressed", rid="sp-oct",
             at=datetime(2026, 10, 20, 10, 0, tzinfo=CST))])
    res = suppressed.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert res.blocker_code == "OBSERVATION_SUPPRESSED"

    for bad in (float("nan"), float("inf")):
        tag = "inv-nan" if bad != bad else "inv-inf"
        inv = build(tag, [
            dict(sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid=f"{tag}-sep",
                 at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
            dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.3, rid=f"{tag}-oct",
                 at=datetime(2026, 10, 20, 10, 0, tzinfo=CST))])
        inv._store.conn.execute(
            "UPDATE obs SET value = ? WHERE series_id = ? AND period_start = ?",
            [bad, "cn_cpi_yoy", OCT])
        res = inv.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
        assert res.blocker_code == "OBSERVATION_INVALID", bad

    amb = build("amb", [
        dict(sid="cn_cpi_yoy", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="amb-sep",
             at=datetime(2026, 9, 25, 10, 0, tzinfo=CST)),
        dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.3, rid="amb-oct-a",
             at=datetime(2026, 10, 20, 18, 0, tzinfo=CST)),
        dict(sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=2.4, rid="amb-oct-b",
             at=datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc))])
    with pytest.raises(MonthlyError) as exc:
        amb.compute_pp_change("cn_cpi_yoy", OCT, base_month=SEP)
    assert exc.value.code == "AVAILABLE_AT_AMBIGUOUS"


def test_d3_get_with_prior_reference_reported_pending_withdrawn_suppressed(tmp_path):
    out = tmp_path / "pr"
    a = [
        _d3_obs(out, sid="s_ok", ps=OCT, pe=date(2026, 10, 31), value=0.4, rid="pr-ok",
                at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_pending", ps=SEP, pe=date(2026, 9, 30), value=49.5,
                rid="pr-pend-sep", at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_double_missing", ps=SEP, pe=date(2026, 9, 30), value=1.1,
                rid="pr-dm-sep", at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_wd", ps=SEP, pe=date(2026, 9, 30), value=2.2, rid="pr-wd-sep",
                at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_wd", ps=OCT, pe=date(2026, 10, 31), value=None,
                status="withdrawn", rid="pr-wd-oct",
                at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_sp", ps=SEP, pe=date(2026, 9, 30), value=3.3, rid="pr-sp-sep",
                at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s_sp", ps=OCT, pe=date(2026, 10, 31), value=None,
                status="suppressed", rid="pr-sp-oct",
                at=datetime(2026, 10, 20, 10, 0, tzinfo=CST)),
    ]
    report = load_store(a)

    ok = report.get_with_prior_reference("s_ok", OCT)
    assert ok.display_status == "reported" and ok.prior_reference is None

    pending = report.get_with_prior_reference("s_pending", OCT)
    assert pending.display_status == "pending_release"
    ref = pending.prior_reference
    assert ref is not None
    assert set(ref) == {"period_month", "value", "release_id", "available_at",
                        "is_current_month", "excluded_from_attribution", "label"}
    assert ref["period_month"] == "2026-09-01"
    assert ref["value"] == pytest.approx(49.5)
    assert ref["is_current_month"] is False
    assert ref["excluded_from_attribution"] is True
    assert ref["label"] == "非本月值"
    assert len(pending.to_json()) == 10

    double_missing = report.get_with_prior_reference(
        "s_double_missing", date(2026, 12, 1))
    assert double_missing.display_status == "pending_release"
    assert double_missing.prior_reference is None

    wd = report.get_with_prior_reference("s_wd", OCT)
    assert wd.display_status == "withdrawn" and wd.prior_reference is None
    sp = report.get_with_prior_reference("s_sp", OCT)
    assert sp.display_status == "suppressed" and sp.prior_reference is None


def test_d3_get_with_prior_reference_lookback_semantics_and_ambiguous_prior_raises(tmp_path):
    out = tmp_path / "lb"
    a = [
        _d3_obs(out, sid="s1", ps=date(2025, 11, 1), pe=date(2025, 11, 30), value=8.8,
                rid="lb-2025-11", at=datetime(2025, 12, 10, 10, 0, tzinfo=CST)),
        _d3_obs(out, sid="s2", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="lb-s2-sep",
                at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
    ]
    report = load_store(a)

    no_look = report.get_with_prior_reference("s2", OCT, max_lookback_months=0)
    assert no_look.display_status == "pending_release"
    assert no_look.prior_reference is None

    cross = report.get_with_prior_reference("s1", date(2026, 1, 1), max_lookback_months=2)
    assert cross.display_status == "pending_release"
    assert cross.prior_reference["period_month"] == "2025-11-01"

    for bad in (-1, True, 1.5):
        with pytest.raises(MonthlyError) as exc:
            report.get_with_prior_reference("s2", OCT, max_lookback_months=bad)
        assert exc.value.code == "LOOKBACK_INVALID", bad

    amb_dir = tmp_path / "lb-amb"
    amb = [
        _d3_obs(amb_dir, sid="s3", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="lb-amb-a",
                at=datetime(2026, 9, 20, 18, 0, tzinfo=CST)),
        _d3_obs(amb_dir, sid="s3", ps=SEP, pe=date(2026, 9, 30), value=1.6, rid="lb-amb-b",
                at=datetime(2026, 9, 20, 10, 0, tzinfo=timezone.utc)),
    ]
    with pytest.raises(MonthlyError) as exc:
        load_store(amb).get_with_prior_reference("s3", OCT)
    assert exc.value.code == "AVAILABLE_AT_AMBIGUOUS"

    nan_dir = tmp_path / "lb-nan"
    nan_store = [
        _d3_obs(nan_dir, sid="s4", ps=SEP, pe=date(2026, 9, 30), value=1.5, rid="lb-nan-sep",
                at=datetime(2026, 9, 20, 10, 0, tzinfo=CST)),
    ]
    nan_report = load_store(nan_store)
    nan_report._store.conn.execute(
        "UPDATE obs SET value = ? WHERE series_id = ?", [float("nan"), "s4"])
    with pytest.raises(MonthlyError) as exc:
        nan_report.get_with_prior_reference("s4", OCT)
    assert exc.value.code == "OBSERVATION_INVALID"


def test_d3_monthly_exports_and_existing_get_contract_preserved(tmp_path):
    from src.domains.rmb_fx import monthly as mod

    legacy = {"MonthlyError", "MonthlyReport", "MonthlyValue", "MonthWindow",
              "STATE_VALUE", "STATE_WITHDRAWN", "STATE_SUPPRESSED", "STATE_MISSING",
              "TZ", "TZ_LABEL", "month_window"}
    new_names = {"COMBINED_PERIOD_LABEL", "CombinedPeriodValue", "DISPLAY_INVALID",
                 "DISPLAY_PENDING_RELEASE", "DISPLAY_REPORTED", "DISPLAY_SUPPRESSED",
                 "DISPLAY_WITHDRAWN", "MacroWithPriorValue", "PRIOR_REFERENCE_LABEL",
                 "PpChangeValue", "StepRateValue", "UNIT_PP"}
    assert legacy <= set(mod.__all__)
    assert new_names <= set(mod.__all__)
    for name in legacy | new_names:
        assert hasattr(mod, name), name

    out = tmp_path / "ex"
    report = load_store([
        _d3_obs(out, sid="cn_cpi_yoy", ps=OCT, pe=date(2026, 10, 31), value=0.4,
                rid="ex-oct", at=datetime(2026, 10, 20, 10, 0, tzinfo=CST))])
    mv = report.get("cn_cpi_yoy", OCT)
    assert isinstance(mv, mod.MonthlyValue)
    assert len(mv.to_json()) == 8
