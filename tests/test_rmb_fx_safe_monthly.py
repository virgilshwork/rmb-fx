"""SAFE 两张表的隔离取值：月末不可见 / 发布后可见 / item·scope·currency 不串组。"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.domains.rmb_fx.contracts import (
    AvailabilityBasis, ObservationStatus, Release, SafeCrossborderMonthly,
    SafeFxConversionMonthly, Scope,
)
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.safe_view import CROSSBORDER, CONVERSION, SafeStore
from src.domains.rmb_fx.view import ViewError, ViewStore

CST = timezone(timedelta(hours=8))
OCT = date(2026, 10, 1)
NOV = date(2026, 11, 1)


def _release(rid, at):
    return Release(
        release_id=rid, source_url=f"https://example/{rid}", source_vintage=rid,
        source_timezone="Asia/Shanghai", availability_basis=AvailabilityBasis.VERIFIED_TIMESTAMP,
        available_at=at, fetched_at=at + timedelta(hours=1),
        raw_uri=f"file://fixture/{rid}.xlsx", raw_sha256=f"sha-{rid}",
        published_date=at.date(), published_at=at,
    )


def publish_crossborder(out: Path, *, rid: str, available_at: datetime, rows):
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, available_at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)
    payload = [
        SafeCrossborderMonthly(
            period_month=month, item=item, currency=currency, scope=scope, release_id=rid,
            income_mn=income, expenditure_mn=expenditure,
            status=ObservationStatus.REPORTED, source_locator=f"sheet!{item}",
        )
        for (month, item, currency, scope, income, expenditure) in rows
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=f"obs-{rid}", dataset="safe.crossborder_monthly",
                  object_name="safe.crossborder_monthly", schema_version="v1", rows=payload,
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel.path]).path


def publish_conversion(out: Path, *, rid: str, available_at: datetime, rows):
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, available_at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)
    payload = [
        SafeFxConversionMonthly(
            period_month=month, item=item, scope=scope, currency=currency, release_id=rid,
            settlement_mn=settlement, sale_mn=sale,
            status=ObservationStatus.REPORTED, source_locator=f"sheet!{item}:{scope.value}",
        )
        for (month, item, scope, currency, settlement, sale) in rows
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=f"obs-{rid}", dataset="safe.fx_conversion_monthly",
                  object_name="safe.fx_conversion_monthly", schema_version="v1", rows=payload,
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel.path]).path


def make_store(batches) -> SafeStore:
    store = SafeStore()
    store.load(batches)
    return store


# --------------------------------------------------------------------------- #
# 1 · 月末不可见 / 发布后可见
# --------------------------------------------------------------------------- #
def test_crossborder_invisible_at_month_end_visible_after_publication(tmp_path):
    # 10 月数据 11-05 才可用：10 月末截面不可见；11 月窗口可见
    store = make_store([
        publish_crossborder(tmp_path / "s", rid="rel_cb_oct",
                            available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST),
                            rows=[(OCT, "goods", "USD", "customer", 1816200.0, 1446500.0)]),
    ])
    at_cutoff = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")
    assert at_cutoff["state"] == "missing"
    assert at_cutoff["as_of"] == "2026-10-31T23:59:59.999999+08:00"

    after_pub = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD",
                              as_of=datetime(2026, 11, 5, 9, 0, tzinfo=CST))
    assert after_pub["state"] == "value"
    assert after_pub["cutoff_source"] == "explicit as_of"
    assert after_pub["income_or_settlement_mn"] == 1816200.0
    assert after_pub["expenditure_or_sale_mn"] == 1446500.0
    assert after_pub["release_id"] == "rel_cb_oct"


def test_conversion_respects_explicit_as_of(tmp_path):
    store = make_store([
        publish_conversion(tmp_path / "s", rid="rel_fx_oct",
                           available_at=datetime(2026, 11, 5, 9, 0, tzinfo=CST),
                           rows=[(OCT, "bank_self_settlement", Scope.BANK_SELF, "CNY",
                                  369700.0, 180000.0)]),
    ])
    before = store.monthly(CONVERSION, OCT, item="bank_self_settlement", scope="bank_self",
                           currency="CNY", as_of=datetime(2026, 11, 4, 23, 59, 59, tzinfo=CST))
    assert before["state"] == "missing"
    assert before["cutoff_source"] == "explicit as_of"

    exactly = store.monthly(CONVERSION, OCT, item="bank_self_settlement", scope="bank_self",
                            currency="CNY", as_of=datetime(2026, 11, 5, 9, 0, tzinfo=CST))
    assert exactly["state"] == "value"
    assert exactly["income_or_settlement_mn"] == 369700.0  # settlement_mn
    assert exactly["expenditure_or_sale_mn"] == 180000.0   # sale_mn


def test_crossborder_and_conversion_do_not_mix(tmp_path):
    store = make_store([
        publish_crossborder(tmp_path / "s", rid="rel_cb",
                            available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                            rows=[(OCT, "goods", "USD", "customer", 1000.0, 500.0)]),
        publish_conversion(tmp_path / "s", rid="rel_fx",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(OCT, "goods", Scope.CUSTOMER, "USD", 7000.0, 3000.0)]),
    ])
    cb = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")
    fx = store.monthly(CONVERSION, OCT, item="goods", scope="customer", currency="USD")
    assert (cb["income_or_settlement_mn"], cb["expenditure_or_sale_mn"]) == (1000.0, 500.0)
    assert (fx["income_or_settlement_mn"], fx["expenditure_or_sale_mn"]) == (7000.0, 3000.0)


# --------------------------------------------------------------------------- #
# 2 · item / scope / currency 不串组
# --------------------------------------------------------------------------- #
def test_groups_do_not_bleed_across_item_scope_currency(tmp_path):
    store = make_store([
        publish_crossborder(tmp_path / "s", rid="rel_cb_multi",
                            available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                            rows=[
                                (OCT, "goods", "USD", "customer", 1816200.0, 1446500.0),
                                (OCT, "goods", "USD", "all", 5133000.0, 4616000.0),
                                (OCT, "services", "USD", "customer", 900000.0, 800000.0),
                                (OCT, "goods", "EUR", "customer", 300000.0, 250000.0),
                            ]),
    ])
    goods_customer_usd = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer",
                                       currency="USD")
    assert goods_customer_usd["income_or_settlement_mn"] == 1816200.0

    goods_all_usd = store.monthly(CROSSBORDER, OCT, item="goods", scope="all", currency="USD")
    assert goods_all_usd["income_or_settlement_mn"] == 5133000.0

    services_customer_usd = store.monthly(CROSSBORDER, OCT, item="services", scope="customer",
                                          currency="USD")
    assert services_customer_usd["income_or_settlement_mn"] == 900000.0

    goods_customer_eur = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer",
                                       currency="EUR")
    assert goods_customer_eur["income_or_settlement_mn"] == 300000.0

    # 不存在的组合 → 缺数，而不是借用相邻组
    absent = store.monthly(CROSSBORDER, OCT, item="services", scope="all", currency="EUR")
    assert absent["state"] == "missing"
    assert absent["income_or_settlement_mn"] is None


def test_conversion_scopes_are_distinct(tmp_path):
    store = make_store([
        publish_conversion(tmp_path / "s", rid="rel_fx_scopes",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[
                               (OCT, "settlement", Scope.CUSTOMER, "CNY", 369700.0, 180000.0),
                               (OCT, "settlement", Scope.BANK_SELF, "CNY", 120000.0, 90000.0),
                               (OCT, "settlement", Scope.ALL, "CNY", 489700.0, 270000.0),
                           ]),
    ])
    for scope, expect in (("customer", 369700.0), ("bank_self", 120000.0), ("all", 489700.0)):
        got = store.monthly(CONVERSION, OCT, item="settlement", scope=scope, currency="CNY")
        assert got["income_or_settlement_mn"] == expect, scope


# --------------------------------------------------------------------------- #
# 4 · 合并键含 object_name / 同刻载荷不含 release_id
# --------------------------------------------------------------------------- #
def test_same_release_across_tables_does_not_overwrite(tmp_path):
    """同一个 release 在两张表里给出同名 item/scope/currency：互不覆盖。"""
    at = datetime(2026, 10, 20, 9, 0, tzinfo=CST)
    cb = publish_crossborder(tmp_path / "s", rid="rel_dual", available_at=at,
                             rows=[(OCT, "goods", "USD", "customer", 1000.0, 500.0)])
    fx = publish_conversion(tmp_path / "s2", rid="rel_dual", available_at=at,
                            rows=[(OCT, "goods", Scope.CUSTOMER, "USD", 7000.0, 3000.0)])
    store = SafeStore()
    assert store.load([cb, fx]) == 2
    assert store.count()["safe_obs"] == 2, "两表同键行不得互相覆盖"

    got_cb = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")
    got_fx = store.monthly(CONVERSION, OCT, item="goods", scope="customer", currency="USD")
    assert (got_cb["income_or_settlement_mn"], got_cb["expenditure_or_sale_mn"]) == (1000.0, 500.0)
    assert (got_fx["income_or_settlement_mn"], got_fx["expenditure_or_sale_mn"]) == (7000.0, 3000.0)


def test_same_table_conflict_rejected_in_both_orders(tmp_path):
    """同一张表、同一 release、同一版本键，两批载荷不同 → 正反序都整次拒绝。"""
    out = tmp_path / "s"
    base = publish_crossborder(out, rid="rel_base", available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                               rows=[(OCT, "goods", "USD", "customer", 100.0, 50.0)])

    store = SafeStore()
    store.load([base])
    before_counts = store.count()
    before_registry = store.registry
    before = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")

    # 同一个 release（同一份版本内容），两批各写一条同键不同载荷的观测
    shared = publish_parquet_batch(
        BatchSpec(batch_id="rel-shared", dataset="core.release", object_name="core.release",
                  schema_version="v1",
                  rows=[_release("rel_shared", datetime(2026, 10, 25, 9, 0, tzinfo=CST))],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)

    def obs_batch(batch_id: str, income: float):
        return publish_parquet_batch(
            BatchSpec(batch_id=batch_id, dataset="safe.crossborder_monthly",
                      object_name="safe.crossborder_monthly", schema_version="v1",
                      rows=[SafeCrossborderMonthly(
                          period_month=OCT, item="goods", currency="USD", scope="customer",
                          release_id="rel_shared", income_mn=income, expenditure_mn=60.0,
                          status=ObservationStatus.REPORTED, source_locator="sheet!goods")],
                      published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
            out, release_batches=[shared.path]).path

    cand_a = obs_batch("obs-cand-a", 200.0)
    cand_b = obs_batch("obs-cand-b", 300.0)

    for order in ([cand_a, cand_b], [cand_b, cand_a]):
        with pytest.raises(ViewError) as exc:
            store.load(order)
        assert exc.value.code == "SAFE_OBSERVATION_CONFLICT"
        assert "goods" in exc.value.message
        # 已有数据与登记均不变
        assert store.count() == before_counts
        assert store.registry == before_registry
        assert store.monthly(CROSSBORDER, OCT, item="goods", scope="customer",
                             currency="USD") == before


def test_different_release_same_instant_same_payload_is_not_ambiguous(tmp_path):
    at = datetime(2026, 10, 20, 9, 0, tzinfo=CST)
    a = publish_crossborder(tmp_path / "a", rid="rel_tie_a", available_at=at,
                            rows=[(OCT, "goods", "USD", "customer", 500.0, 400.0)])
    b = publish_crossborder(tmp_path / "b", rid="rel_tie_b", available_at=at,
                            rows=[(OCT, "goods", "USD", "customer", 500.0, 400.0)])
    store = SafeStore()
    store.load([a, b])
    got = store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")
    assert got["state"] == "value"
    assert (got["income_or_settlement_mn"], got["expenditure_or_sale_mn"]) == (500.0, 400.0)


def test_same_instant_different_payload_is_ambiguous(tmp_path):
    at = datetime(2026, 10, 20, 9, 0, tzinfo=CST)
    a = publish_crossborder(tmp_path / "a", rid="rel_amb_a", available_at=at,
                            rows=[(OCT, "goods", "USD", "customer", 500.0, 400.0)])
    b = publish_crossborder(tmp_path / "b", rid="rel_amb_b", available_at=at,
                            rows=[(OCT, "goods", "USD", "customer", 900.0, 400.0)])
    store = SafeStore()
    store.load([a, b])
    with pytest.raises(ViewError) as exc:
        store.monthly(CROSSBORDER, OCT, item="goods", scope="customer", currency="USD")
    assert exc.value.code == "SAFE_AVAILABLE_AT_AMBIGUOUS"
    assert "rel_amb_a" in exc.value.message and "rel_amb_b" in exc.value.message


# --------------------------------------------------------------------------- #
# 3 · 对象范围隔离
# --------------------------------------------------------------------------- #
def test_macro_object_is_rejected_by_safe_store(tmp_path):
    from src.domains.rmb_fx.contracts import MacroObservation
    from src.domains.rmb_fx.parquet_batch import publish_parquet_batch as pub

    rel = publish_parquet_batch(
        BatchSpec(batch_id="rel-macro", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release("rel_macro", datetime(2026, 10, 20, 9, 0, tzinfo=CST))],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), tmp_path / "s")
    macro = pub(
        BatchSpec(batch_id="obs-macro", dataset="macro.observation",
                  object_name="macro.observation", schema_version="v1",
                  rows=[MacroObservation(series_id="cn_cpi_yoy", period_start=OCT,
                                         period_end=date(2026, 10, 31), release_id="rel_macro",
                                         status=ObservationStatus.REPORTED,
                                         source_locator="s", value=2.3)],
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        tmp_path / "s", release_batches=[rel.path])

    store = SafeStore()
    with pytest.raises(ViewError) as exc:
        store.load([macro.path])
    assert exc.value.code == "SAFE_SCOPE_UNSUPPORTED"
    assert store.count() == {"safe_obs": 0, "release": 0}

    # 反向：SAFE 批次也不能进 macro 视图
    cb = publish_crossborder(tmp_path / "s2", rid="rel_cb2",
                             available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                             rows=[(OCT, "goods", "USD", "customer", 1.0, 1.0)])
    macro_store = ViewStore()
    with pytest.raises(ViewError) as exc2:
        macro_store.load([cb])
    assert exc2.value.code == "VIEW_SCOPE_UNSUPPORTED"


# --------------------------------------------------------------------------- #
# 5 · 净额派生与两期净额变动（round-01 新增）
# --------------------------------------------------------------------------- #
SEP = date(2026, 9, 1)


def _publish_cb_status(out, *, rid, available_at, rows, status=ObservationStatus.REPORTED):
    rel = publish_parquet_batch(
        BatchSpec(batch_id=f"rel-{rid}", dataset="core.release", object_name="core.release",
                  schema_version="v1", rows=[_release(rid, available_at)],
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=CST)), out)
    payload = [
        SafeCrossborderMonthly(
            period_month=m, item=i, currency=c, scope=s, release_id=rid,
            income_mn=income, expenditure_mn=expenditure,
            status=status, source_locator=f"sheet!{i}",
        )
        for (m, i, c, s, income, expenditure) in rows
    ]
    return publish_parquet_batch(
        BatchSpec(batch_id=f"obs-{rid}", dataset="safe.crossborder_monthly",
                  object_name="safe.crossborder_monthly", schema_version="v1", rows=payload,
                  published_at=datetime(2026, 12, 10, 9, 5, tzinfo=CST)),
        out, release_batches=[rel.path]).path


def test_monthly_net_anchor_values_for_conversion_and_crossborder(tmp_path):
    from src.domains.rmb_fx import safe_view as safe_view_mod

    store = make_store([
        publish_conversion(
            tmp_path / "fx", rid="rel_net_fx",
            available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
            rows=[(OCT, "total", Scope.ALL, "CNY", 1816200.0, 1446500.0)]),
        publish_crossborder(
            tmp_path / "cb", rid="rel_net_cb",
            available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
            rows=[(OCT, "total", "CNY", "customer", 5133000.0, 4616000.0)]),
    ])

    fx = store.monthly_net(CONVERSION, OCT, item="total", scope="all", currency="CNY")
    assert fx["net_status"] == "ok"
    assert fx["metric_name"] == "net_conversion_mn"
    assert fx["net_source"] == "computed:safe.fx_conversion_monthly"
    assert fx["net_mn"] == 369700.0            # 1816200 - 1446500
    assert fx["blocker_code"] is None

    cb = store.monthly_net(CROSSBORDER, OCT, item="total", scope="customer", currency="CNY")
    assert cb["net_status"] == "ok"
    assert cb["metric_name"] == "net_crossborder_mn"
    assert cb["net_source"] == "computed:safe.crossborder_monthly"
    assert cb["net_mn"] == 517000.0            # 5133000 - 4616000

    for name in (
        "CODE_SAFE_OBSERVATION_MISSING", "CODE_SAFE_OBSERVATION_WITHDRAWN",
        "CODE_SAFE_OBSERVATION_SUPPRESSED", "CODE_SAFE_PAIR_INCOMPLETE",
        "CODE_SAFE_BASE_OBSERVATION_MISSING", "CODE_SAFE_BASE_MONTH_INVALID",
    ):
        assert name in safe_view_mod.__all__, name
        assert getattr(safe_view_mod, name) == name[5:]


def test_monthly_net_blocks_missing_withdrawn_suppressed_and_incomplete_pair(tmp_path):
    store = make_store([
        _publish_cb_status(tmp_path / "a", rid="rel_wd_val",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(OCT, "wd_item", "CNY", "customer", 800.0, 300.0)]),
        _publish_cb_status(tmp_path / "b", rid="rel_wd_out",
                           available_at=datetime(2026, 10, 25, 9, 0, tzinfo=CST),
                           rows=[(OCT, "wd_item", "CNY", "customer", None, None)],
                           status=ObservationStatus.WITHDRAWN),
        _publish_cb_status(tmp_path / "c", rid="rel_sup",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(OCT, "sup_item", "CNY", "customer", None, None)],
                           status=ObservationStatus.SUPPRESSED),
    ])

    missing = store.monthly_net(CROSSBORDER, NOV, item="none", scope="customer", currency="CNY")
    assert missing["net_status"] == "blocked"
    assert missing["blocker_code"] == "SAFE_OBSERVATION_MISSING"
    assert missing["net_mn"] is None and missing["net_source"] is None

    withdrawn = store.monthly_net(CROSSBORDER, OCT, item="wd_item", scope="customer", currency="CNY")
    assert withdrawn["state"] == "withdrawn"
    assert withdrawn["blocker_code"] == "SAFE_OBSERVATION_WITHDRAWN"
    assert withdrawn["net_mn"] is None, "撤回值不得复活"

    suppressed = store.monthly_net(CROSSBORDER, OCT, item="sup_item", scope="customer", currency="CNY")
    assert suppressed["blocker_code"] == "SAFE_OBSERVATION_SUPPRESSED"
    assert suppressed["net_mn"] is None

    # 视图层防御：库内出现单边缺失坏行（amount_b 为空）时不得补零算出净额
    store.conn.execute(
        "INSERT INTO release VALUES (?,?,?,?,?,?,?,?)",
        ["rel_bad_dir", "bad", "verified_timestamp", "2026-10-26T09:00:00+08:00",
         datetime(2026, 10, 26, 9, 0, tzinfo=CST).timestamp(), date(2026, 10, 26),
         "Asia/Shanghai", "sha-bad"],
    )
    store.conn.execute(
        "INSERT INTO safe_obs VALUES (?,?,?,?,?,?,?,?,?,?)",
        [OCT, "pair_item", "customer", "CNY", "rel_bad_dir", "reported", 100.0, None,
         CROSSBORDER, "manual-bad-row"],
    )
    pair = store.monthly_net(CROSSBORDER, OCT, item="pair_item", scope="customer", currency="CNY")
    assert pair["state"] == "value"
    assert pair["blocker_code"] == "SAFE_PAIR_INCOMPLETE"
    assert pair["net_mn"] is None

    for kwargs, code in (
        (dict(month=NOV, item="none", scope="customer", currency="CNY"),
         "SAFE_OBSERVATION_MISSING"),
        (dict(month=OCT, item="wd_item", scope="customer", currency="CNY"),
         "SAFE_OBSERVATION_WITHDRAWN"),
        (dict(month=OCT, item="sup_item", scope="customer", currency="CNY"),
         "SAFE_OBSERVATION_SUPPRESSED"),
        (dict(month=OCT, item="pair_item", scope="customer", currency="CNY"),
         "SAFE_PAIR_INCOMPLETE"),
    ):
        with pytest.raises(ViewError) as exc:
            store.monthly_net(CROSSBORDER, strict=True, **kwargs)
        assert exc.value.code == code


def test_compute_net_change_handles_sign_flip_zero_base_and_default_cutoff(tmp_path):
    store = make_store([
        _publish_cb_status(tmp_path / "a", rid="rel_flip",
                           available_at=datetime(2026, 10, 15, 9, 0, tzinfo=CST),
                           rows=[(SEP, "flip", "CNY", "customer", 4000000.0, 4050000.0),
                                 (OCT, "flip", "CNY", "customer", 5030000.0, 5000000.0)]),
        _publish_cb_status(tmp_path / "b", rid="rel_zero",
                           available_at=datetime(2026, 10, 30, 9, 0, tzinfo=CST),
                           rows=[(SEP, "zero", "CNY", "customer", 1000.0, 1000.0),
                                 (OCT, "zero", "CNY", "customer", 13000.0, 1000.0)]),
    ])

    flip = store.compute_net_change(CROSSBORDER, OCT, item="flip", scope="customer", currency="CNY")
    assert flip["change_status"] == "ok"
    assert flip["base_net_mn"] == -50000.0
    assert flip["current_net_mn"] == 30000.0
    assert flip["net_change_mn"] == 80000.0, "逆差转顺差用差值，不做百分比"
    assert flip["as_of"] == "2026-10-31T23:59:59.999999+08:00"
    assert flip["cutoff_source"] == "month_window default"
    assert flip["base_month"] == "2026-09-01"
    assert flip["report_month"] == "2026-10-01"

    zero = store.compute_net_change(CROSSBORDER, OCT, item="zero", scope="customer", currency="CNY")
    assert zero["base_net_mn"] == 0.0
    assert zero["net_change_mn"] == 12000.0, "零基期不得除零"

    # 基期 9 月数据晚于 10 月末才发布 → 同一截面看不到基期
    late = make_store([
        _publish_cb_status(tmp_path / "c", rid="rel_late",
                           available_at=datetime(2026, 11, 1, 0, 0, tzinfo=CST),
                           rows=[(SEP, "late", "CNY", "customer", 900.0, 400.0),
                                 (OCT, "late", "CNY", "customer", 1500.0, 700.0)]),
    ])
    blocked = late.compute_net_change(CROSSBORDER, OCT, item="late", scope="customer", currency="CNY")
    assert blocked["change_status"] == "blocked"
    assert blocked["blocker_code"] == "SAFE_BASE_OBSERVATION_MISSING"
    assert blocked["net_change_mn"] is None


def test_compute_net_change_blocks_base_missing_withdrawn_and_cross_group(tmp_path):
    store = make_store([
        _publish_cb_status(tmp_path / "a", rid="rel_cur_only",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(OCT, "nomatch", "CNY", "customer", 1000.0, 400.0)]),
        _publish_cb_status(tmp_path / "b", rid="rel_wd_cur_val",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(SEP, "wdcur", "CNY", "customer", 800.0, 300.0),
                                 (OCT, "wdcur", "CNY", "customer", 800.0, 300.0)]),
        _publish_cb_status(tmp_path / "c", rid="rel_wd_cur_out",
                           available_at=datetime(2026, 10, 25, 9, 0, tzinfo=CST),
                           rows=[(OCT, "wdcur", "CNY", "customer", None, None)],
                           status=ObservationStatus.WITHDRAWN),
        _publish_cb_status(tmp_path / "d", rid="rel_wd_base_val",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(SEP, "bwd", "CNY", "customer", 500.0, 100.0)]),
        _publish_cb_status(tmp_path / "e", rid="rel_wd_base_out",
                           available_at=datetime(2026, 10, 26, 9, 0, tzinfo=CST),
                           rows=[(SEP, "bwd", "CNY", "customer", None, None)],
                           status=ObservationStatus.WITHDRAWN),
        _publish_cb_status(tmp_path / "f", rid="rel_bwd_cur",
                           available_at=datetime(2026, 10, 26, 9, 0, tzinfo=CST),
                           rows=[(OCT, "bwd", "CNY", "customer", 900.0, 300.0)]),
    ])

    base_missing = store.compute_net_change(CROSSBORDER, OCT, item="nomatch", scope="customer",
                                            currency="CNY")
    assert base_missing["blocker_code"] == "SAFE_BASE_OBSERVATION_MISSING"
    assert base_missing["change_status"] == "blocked"

    # 不借相邻 scope：9 月只有 customer 记录，查 all 视为基期缺失
    cross_scope = store.compute_net_change(CROSSBORDER, OCT, item="nomatch", scope="all",
                                           currency="CNY")
    assert cross_scope["blocker_code"] == "SAFE_BASE_OBSERVATION_MISSING"

    base_withdrawn = store.compute_net_change(CROSSBORDER, OCT, item="bwd", scope="customer",
                                              currency="CNY")
    assert base_withdrawn["blocker_code"] == "SAFE_OBSERVATION_WITHDRAWN"

    current_withdrawn = store.compute_net_change(CROSSBORDER, OCT, item="wdcur", scope="customer",
                                                 currency="CNY")
    assert current_withdrawn["blocker_code"] == "SAFE_OBSERVATION_WITHDRAWN"

    current_missing = store.compute_net_change(CROSSBORDER, NOV, item="nomatch", scope="customer",
                                               currency="CNY")
    assert current_missing["blocker_code"] == "SAFE_OBSERVATION_MISSING"

    with pytest.raises(ViewError) as exc:
        store.compute_net_change(CROSSBORDER, OCT, item="nomatch", scope="customer",
                                 currency="CNY", strict=True)
    assert exc.value.code == "SAFE_BASE_OBSERVATION_MISSING"


def test_compute_net_change_rejects_invalid_base_month_and_naive_as_of(tmp_path):
    store = make_store([
        _publish_cb_status(tmp_path / "a", rid="rel_guard",
                           available_at=datetime(2026, 10, 20, 9, 0, tzinfo=CST),
                           rows=[(OCT, "guard", "CNY", "customer", 1000.0, 400.0)]),
    ])

    # 同月：报告月 10-15（归一到 10-01）配基期 10-01 → 立即失败，strict=False 也抛
    with pytest.raises(ViewError) as exc:
        store.compute_net_change(CROSSBORDER, date(2026, 10, 15), item="guard", scope="customer",
                                 currency="CNY", base_month=OCT, strict=False)
    assert exc.value.code == "SAFE_BASE_MONTH_INVALID"

    # 未来基期
    with pytest.raises(ViewError) as exc2:
        store.compute_net_change(CROSSBORDER, OCT, item="guard", scope="customer",
                                 currency="CNY", base_month=NOV, strict=False)
    assert exc2.value.code == "SAFE_BASE_MONTH_INVALID"

    # 无时区 as_of
    with pytest.raises(ViewError) as exc3:
        store.compute_net_change(CROSSBORDER, OCT, item="guard", scope="customer",
                                 currency="CNY", as_of=datetime(2026, 10, 31, 23, 59, 59))
    assert exc3.value.code == "AS_OF_NAIVE"

    # 非 SAFE 对象
    with pytest.raises(ViewError) as exc4:
        store.compute_net_change("macro.observation", OCT, item="guard", scope="customer",
                                 currency="CNY")
    assert exc4.value.code == "SAFE_SCOPE_UNSUPPORTED"


# --------------------------------------------------------------------------- #
# D7a · SafeStore.rolling_net_3m
# --------------------------------------------------------------------------- #
def test_d7a_rolling_net_3m_cross_year_sign_flip_and_zero_normalization(tmp_path):
    store = make_store([
        publish_crossborder(tmp_path / "cb", rid="rb_3m",
                            available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                            rows=[
                                (date(2025, 11, 1), "total", "CNY", "customer", 600.0, 500.0),
                                (date(2025, 12, 1), "total", "CNY", "customer", 250.0, 500.0),
                                (date(2026, 1, 1), "total", "CNY", "customer", 650.0, 500.0),
                            ]),
        publish_conversion(tmp_path / "fx", rid="rc_3m",
                           available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                           rows=[
                               (date(2025, 11, 1), "total", Scope.CUSTOMER, "CNY", 530.0, 500.0),
                               (date(2025, 12, 1), "total", Scope.CUSTOMER, "CNY", 560.0, 500.0),
                               (date(2026, 1, 1), "total", Scope.CUSTOMER, "CNY", 590.0, 500.0),
                           ]),
    ])
    res = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 20), item="total", scope="customer",
                               currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST))
    assert res["rolling_status"] == "ok" and res["blocker_code"] is None
    assert res["window_months"] == ["2025-11-01", "2025-12-01", "2026-01-01"]
    assert res["monthly_nets"] == {"2025-11-01": 100.0, "2025-12-01": -250.0, "2026-01-01": 150.0}
    assert res["monthly_states"] == {"2025-11-01": "value", "2025-12-01": "value", "2026-01-01": "value"}
    assert res["rolling_net_3m_mn"] == 0.0
    assert res["rolling_avg_3m_mn"] == 0.0
    assert str(res["rolling_net_3m_mn"]) == "0.0"
    assert res["rolling_source"] == "computed_3m:safe.crossborder_monthly"
    assert res["metric_name"] == "net_crossborder_mn" and res["report_month"] == "2026-01-01"
    assert res["group"] == {"item": "total", "scope": "customer", "currency": "CNY"}
    assert len(res) == 15
    conv = store.rolling_net_3m(CONVERSION, date(2026, 1, 1), item="total", scope="customer",
                                currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST))
    assert conv["rolling_net_3m_mn"] == 180.0
    assert conv["rolling_avg_3m_mn"] == 60.0
    assert conv["rolling_source"] == "computed_3m:safe.fx_conversion_monthly"


def test_d7a_rolling_net_3m_unified_as_of_cutoff_and_revision_isolation(tmp_path):
    store = make_store([
        publish_crossborder(tmp_path / "b", rid="r_upd0",
                            available_at=datetime(2026, 1, 5, 9, 0, tzinfo=CST),
                            rows=[
                                (date(2025, 11, 1), "total", "CNY", "customer", 600.0, 500.0),
                                (date(2025, 12, 1), "total", "CNY", "customer", 700.0, 500.0),
                                (date(2026, 1, 1), "total", "CNY", "customer", 800.0, 500.0),
                            ]),
        publish_crossborder(tmp_path / "b", rid="r_upd1",
                            available_at=datetime(2026, 2, 1, 9, 0, tzinfo=CST),
                            rows=[(date(2025, 12, 1), "total", "CNY", "customer", 750.0, 500.0)]),
    ])
    early = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                 currency="CNY", as_of=datetime(2026, 1, 20, 9, 0, tzinfo=CST))
    assert early["rolling_net_3m_mn"] == 600.0 and early["rolling_avg_3m_mn"] == 200.0
    assert early["cutoff_source"] == "explicit as_of"
    late = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                currency="CNY", as_of=datetime(2026, 2, 2, 9, 0, tzinfo=CST))
    assert late["rolling_net_3m_mn"] == 650.0
    assert late["rolling_avg_3m_mn"] == 650.0 / 3.0
    default = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                   currency="CNY")
    assert default["cutoff_source"] == "month_window default"
    assert default["rolling_net_3m_mn"] == 600.0  # 2 月修订晚于 1 月 cutoff，无前视


def test_d7a_rolling_net_3m_blocks_missing_withdrawn_suppressed_and_pair_incomplete(tmp_path):
    months = [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1)]
    base_rows = [(m, "total", "CNY", "customer", 600.0, 500.0) for m in months]

    def build(case: str):
        d = tmp_path / case
        batches = []
        for m in months:
            if case == "missing" and m == months[2]:
                continue
            if case == "withdrawn" and m == months[1]:
                batches.append(_publish_cb_status(
                    d, rid=f"r_{case}_{m.isoformat()}", available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                    rows=[(m, "total", "CNY", "customer", None, None)], status=ObservationStatus.WITHDRAWN))
            elif case == "suppressed" and m == months[2]:
                batches.append(_publish_cb_status(
                    d, rid=f"r_{case}_{m.isoformat()}", available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                    rows=[(m, "total", "CNY", "customer", None, None)], status=ObservationStatus.SUPPRESSED))
            else:
                batches.append(publish_crossborder(
                    d, rid=f"r_{case}_{m.isoformat()}", available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                    rows=[(m, "total", "CNY", "customer", 600.0, 500.0)]))
        for rel in batches:
            pass
        return make_store(batches)

    expected = {
        "missing": ("2026-01-01", "SAFE_OBSERVATION_MISSING"),
        "withdrawn": ("2025-12-01", "SAFE_OBSERVATION_WITHDRAWN"),
        "suppressed": ("2026-01-01", "SAFE_OBSERVATION_SUPPRESSED"),
    }
    for case, (blocked_month, code) in expected.items():
        store = build(case)
        res = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                   currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST))
        assert res["rolling_status"] == "blocked"
        assert res["rolling_net_3m_mn"] is None and res["rolling_avg_3m_mn"] is None
        assert res["rolling_source"] is None
        assert res["blocker_code"] == code
        assert blocked_month in res["blocker_detail"]
        assert res["monthly_nets"][blocked_month] is None
        assert sum(1 for v in res["monthly_nets"].values() if v is not None) <= 2
        with pytest.raises(ViewError) as exc:
            store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                 currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST),
                                 strict=True)
        assert exc.value.code == code

    # 单边缺失（SAFE_PAIR_INCOMPLETE）在滚动窗口内阻断：用数据层残留的缺侧行验证
    orig = make_store([
        publish_crossborder(tmp_path / "okpair", rid="r_okp",
                            available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                            rows=[(m, "total", "CNY", "customer", 600.0, 500.0) for m in months]),
    ])
    orig_monthly = orig.monthly_net

    def fake_monthly_net(obj, month, **kw):
        res = orig_monthly(obj, month, **kw)
        if month == months[1]:
            res = dict(res)
            res.update({"net_status": "blocked", "net_mn": None,
                        "blocker_code": "SAFE_PAIR_INCOMPLETE",
                        "blocker_detail": "单边缺失"})
        return res

    orig.monthly_net = fake_monthly_net
    pair_res = orig.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                                   currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST))
    assert pair_res["rolling_status"] == "blocked"
    assert pair_res["blocker_code"] == "SAFE_PAIR_INCOMPLETE"
    assert pair_res["rolling_net_3m_mn"] is None


def test_d7a_rolling_net_3m_strict_mode_and_earliest_blocker_selection(tmp_path):
    store = make_store([
        _publish_cb_status(tmp_path / "b", rid="r_sep_ok",
                           available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                           rows=[(date(2025, 11, 1), "total", "CNY", "customer", 600.0, 500.0)]),
        _publish_cb_status(tmp_path / "b", rid="r_dec_wd",
                           available_at=datetime(2026, 2, 5, 9, 0, tzinfo=CST),
                           rows=[(date(2025, 12, 1), "total", "CNY", "customer", None, None)],
                           status=ObservationStatus.WITHDRAWN),
    ])
    res = store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                               currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST))
    assert res["rolling_status"] == "blocked"
    # 按时间最早的非 ok 月份：2025-12-01 withdrawn（2026-01 也缺，但 12 月更早）
    assert res["monthly_states"]["2025-12-01"] == "withdrawn"
    assert res["monthly_states"]["2026-01-01"] == "missing"
    assert res["blocker_code"] == "SAFE_OBSERVATION_WITHDRAWN"
    assert "2025-12-01" in res["blocker_detail"]
    assert res["monthly_nets"]["2025-11-01"] == 100.0
    with pytest.raises(ViewError) as exc:
        store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                             currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST),
                             strict=True)
    assert exc.value.code == "SAFE_OBSERVATION_WITHDRAWN"


def test_d7a_rolling_net_3m_same_instant_ambiguous_naive_as_of_and_scope_guard(tmp_path):
    at = datetime(2026, 2, 5, 9, 0, tzinfo=CST)
    store = make_store([
        publish_crossborder(tmp_path / "a", rid="r_amb1", available_at=at,
                            rows=[(date(2025, 11, 1), "total", "CNY", "customer", 600.0, 500.0)]),
        publish_crossborder(tmp_path / "a", rid="r_amb2", available_at=at,
                            rows=[(date(2025, 11, 1), "total", "CNY", "customer", 650.0, 500.0)]),
    ])
    with pytest.raises(ViewError) as exc:
        store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                             currency="CNY", as_of=datetime(2026, 2, 10, 9, 0, tzinfo=CST),
                             strict=False)
    assert exc.value.code == "SAFE_AVAILABLE_AT_AMBIGUOUS"
    with pytest.raises(ViewError) as exc2:
        store.rolling_net_3m(CROSSBORDER, date(2026, 1, 1), item="total", scope="customer",
                             currency="CNY", as_of=datetime(2026, 2, 10, 9, 0))
    assert exc2.value.code == "AS_OF_NAIVE"
    with pytest.raises(ViewError) as exc3:
        store.rolling_net_3m("macro.observation", date(2026, 1, 1), item="total", scope="customer",
                             currency="CNY")
    assert exc3.value.code == "SAFE_SCOPE_UNSUPPORTED"
