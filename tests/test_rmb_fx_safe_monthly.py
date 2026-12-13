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
