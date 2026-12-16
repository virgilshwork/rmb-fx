"""D7b：五主线宏观全覆盖 + 连续 13 个月真实适配器回填与回放总验收。"""
from __future__ import annotations

import hashlib
import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

TZ8 = timezone(timedelta(hours=8))
START = date(2025, 10, 1)
END = date(2026, 10, 1)
MONTHS = [date(2025 + (9 + i) // 12, (9 + i) % 12 + 1, 1) for i in range(13)]
SEP26 = date(2026, 9, 1)
OCT26 = date(2026, 10, 1)
SAFE_URL = "https://www.safe.gov.cn/safe/2026/1116/2026-10.html"
CFETS_URL = "https://www.chinamoney.com.cn/chinese/bmkidxrud/"
FX_URL = "https://www.chinamoney.com.cn/chinese/bkccpr/"
CN10Y_URL = "https://yield.chinabond.com.cn/cbweb-mn/yield_main"
US10Y_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
NBS_URL = "https://www.stats.gov.cn/sj/zxfb/"
BOND_BASIS = "中债估值中心 2026 年银行间债市交易日历"
UST_BASIS = "US Treasury and SIFMA 2026 bond market calendar"
CNY_BASIS = "16:30 CST closing"
CNH_BASIS = "17:00 HKT closing"
CAL_BASIS = "CFETS 官方交易日历 2026 银行间市场公告版"

SAFE_CONV_NET = {
    "2025-10": (-50000, -20000), "2025-11": (50000, 60000), "2025-12": (100000, 120000),
    "2026-01": (-80000, -60000), "2026-02": (30000, 40000), "2026-03": (60000, 80000),
    "2026-04": (50000, 40000), "2026-05": (90000, 110000), "2026-06": (120000, 140000),
    "2026-07": (70000, 90000), "2026-08": (100000, 130000), "2026-09": (-50000, -100000),
    "2026-10": (300000, 369700),
}
SAFE_CB_NET = {
    "2025-10": 100000, "2025-11": -50000, "2025-12": 200000, "2026-01": -100000,
    "2026-02": 100000, "2026-03": 150000, "2026-04": 80000, "2026-05": 150000,
    "2026-06": 200000, "2026-07": 120000, "2026-08": 180000, "2026-09": 316000,
    "2026-10": 517000,
}
CPI = {m.strftime("%Y-%m"): 0.20 for m in MONTHS}
CPI["2025-10"] = 0.10
CPI["2026-09"] = 0.60
CPI["2026-10"] = 0.40


def _mod(name):
    return importlib.import_module("src.domains.rmb_fx." + name)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _last(m: date) -> date:
    return (date(m.year + m.month // 12, m.month % 12 + 1, 1) - timedelta(days=1))


def _artifact(ab, text, *, uri, media="text/csv"):
    p = _write(ab[1] / "archives" / uri.rsplit("/", 1)[-1], text)
    return ab[0].read_raw_artifact(p, raw_uri=uri, media_type=media)


def _release(ab, rid, at, *, url, text=None):
    p = _write(ab[1] / "archives" / f"rel_{rid}.txt", text or f"d7b {rid}")
    art = ab[0].read_raw_artifact(p, raw_uri=f"archive://rmb-fx/d7b/release/{rid}.txt",
                                  media_type="text/plain")
    return ab[0].build_release_from_artifact(
        art, availability_basis=_mod("contracts").AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=rid, source_url=url, source_vintage=f"D7b 离线归档 {rid}",
        source_timezone="Asia/Shanghai", published_at=at, fetched_at=at + timedelta(hours=1))


def _mk_world(root: Path):
    abm = _mod("adapter_base")
    fa = _mod("fx_adapter")
    sa = _mod("safe_adapter")
    ma = _mod("macro_adapter")
    contracts = _mod("contracts")
    arch = root / "archives"
    ab = (abm, arch)
    releases = []
    for m in MONTHS:
        ym = m.strftime("%Y%m")
        releases.append(_release(ab, f"d7b-m-{ym}", datetime(_last(m).year, _last(m).month,
                                                           _last(m).day, 20, 0, tzinfo=TZ8),
                                 url=CFETS_URL))
    fed_nodes = [
        ("2025-11-07", date(2025, 11, 7), 4.75),
        ("2025-12-18", date(2025, 12, 18), 4.50),
        ("2026-06-18", date(2026, 6, 18), 4.25),
        ("2026-09-17", date(2026, 9, 17), 4.00),
        ("2026-10-29", date(2026, 10, 29), 3.75),
    ]
    for name, eff, val in fed_nodes:
        releases.append(_release(ab, f"d7b-fed-{name}", datetime(eff.year, eff.month, eff.day,
                                                                 18, 0, tzinfo=TZ8),
                                 url=NBS_URL))
    releases.append(_release(ab, "d7b-fed-2026-10-30-wd", datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
                             url=NBS_URL))
    rel_by_ym = {r.release_id: r for r in releases}

    # --- FX calendar ---
    cal_lines = ["calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"]
    for m in MONTHS:
        d = _last(m)
        for ver, sid in (("cal-cny-2026", "fx.usd_cny"), ("cal-cnh-2026", "fx.usd_cnh"),
                         ("cal-cfets-2026", "cfets.rmb_index")):
            cal_lines.append(f"{ver},{sid},{d.isoformat()},true,{CAL_BASIS},2025-10-01,2026-12-31\n")
    cal_art = _artifact(ab, "".join(cal_lines), uri="archive://rmb-fx/d7b/calendar_2026.csv")
    cal_entries = fa.parse_trading_calendar_archive(cal_art, require_verifiable=True)

    fx_rows = []
    cfets_vals = {m.strftime("%Y-%m"): (95.0 + i * 0.7, 0.30) for i, m in enumerate(MONTHS)}
    cfets_vals["2026-09"] = (103.20, 0.50)
    cfets_vals["2026-10"] = (103.77, 0.55)
    for m in MONTHS:
        ym = m.strftime("%Y-%m")
        k = ym.replace("-", "")
        rid = f"d7b-m-{k}"
        idx, mom = cfets_vals[ym]
        text = (f"截至{m.year}年{m.month}月{_last(m).day}日，CFETS人民币汇率指数为{idx:.2f}，"
                f"较上月末上涨{mom:.2f}%。\n")
        art = _artifact(ab, text, uri=f"archive://rmb-fx/d7b/cfets_{k}.txt", media="text/plain")
        fx_rows.append(fa.parse_cfets_index_announcement(art, release_id=rid, report_month=m))
        cny = 7.10 - 0.005 * MONTHS.index(m)
        cnh = cny + 0.01
        if ym == "2026-09":
            cny, cnh = 7.0500, 7.0600
        if ym == "2026-10":
            cny, cnh = 7.1200, 7.1350
        csv_text = ("series_id,observed_date,value,quote_direction,time_basis\n"
                    f"fx.usd_cny,{_last(m).isoformat()},{cny:.4f},cny_per_usd,{CNY_BASIS}\n"
                    f"fx.usd_cnh,{_last(m).isoformat()},{cnh:.4f},cny_per_usd,{CNH_BASIS}\n")
        art2 = _artifact(ab, csv_text, uri=f"archive://rmb-fx/d7b/fx_{k}.csv")
        fx_rows.extend(fa.parse_fx_bilateral_archive(art2, release_id=rid, report_month=m))
    fx_pub = fa.publish_fx_archive_batches(
        root / "fx_batches", batch_prefix="d7b-fx", releases=releases,
        calendar_entries=cal_entries, fx_rows=fx_rows,
        published_at=datetime(2026, 11, 5, 8, 0, tzinfo=TZ8))

    # --- SAFE ---
    cv_rows = []
    cb_rows = []
    for m in MONTHS:
        ym = m.strftime("%Y-%m")
        k = ym.replace("-", "")
        rid = rel_by_ym[f"d7b-m-{k}"].release_id
        cn, an = SAFE_CONV_NET[ym]
        cust_net, all_net = cn / 100.0, an / 100.0
        bank_net = all_net - cust_net
        lines = ["period_month,item,scope,currency,original_unit,settlement,sale\n"]
        for scope, net in (("customer", cust_net), ("bank_self", bank_net), ("all", all_net)):
            settle = 15000.0 + net if scope == "all" else (10000.0 + net if scope == "customer" else 5000.0 + net)
            sale = 15000.0 if scope == "all" else (10000.0 if scope == "customer" else 5000.0)
            lines.append(f"{ym},total,{scope},CNY,亿元,{settle:.2f},{sale:.2f}\n")
        art = _artifact(ab, "".join(lines), uri=f"archive://rmb-fx/d7b/conv_{k}.csv")
        cv_rows.extend(sa.parse_safe_conversion_archive(
            art, release_id=rid, default_original_unit="亿元"))
        cb_net = SAFE_CB_NET[ym] / 100.0
        cb_lines = ["period_month,item,scope,currency,original_unit,income,expenditure\n",
                    f"{ym},total,customer,CNY,亿元,{5000.0 + cb_net:.2f},5000.00\n"]
        art2 = _artifact(ab, "".join(cb_lines), uri=f"archive://rmb-fx/d7b/cb_{k}.csv")
        cb_rows.extend(sa.parse_safe_crossborder_archive(
            art2, release_id=rid, default_original_unit="亿元"))
    sa.check_safe_scope_reconciliation(cv_rows, require_complete=True)
    safe_pub = sa.publish_safe_archive_batches(
        root / "safe_batches", batch_prefix="d7b-safe", releases=releases,
        crossborder_rows=cb_rows, conversion_rows=cv_rows,
        published_at=datetime(2026, 11, 5, 8, 5, tzinfo=TZ8))

    # --- Macro catalog / observations ---
    series_cols = ("series_id,label_zh,economy,theme,frequency,measure,unit,seasonal_adjustment,"
                   "provider,definition,tenor,source_series_code\n")
    catalog_rows = [
        ("cn_mfg_pmi", "制造业PMI", "CN", "activity", "M", "level", "index_pt", "SA", "NBS", "D7b", "", ""),
        ("cn_industrial_output_ytd_yoy", "工业增加值累计同比", "CN", "activity", "M", "ytd_yoy_pct", "pct", "NSA", "NBS", "D7b", "", ""),
        ("cn_cpi_yoy", "居民消费价格同比", "CN", "price", "M", "yoy_pct", "pct", "NSA", "NBS", "D7b", "", ""),
        ("cn_tsf_stock_yoy", "社融存量同比", "CN", "credit", "M", "yoy_pct", "pct", "NSA", "PBOC", "D7b", "", ""),
        ("cn_trade_balance_usd", "贸易差额", "CN", "trade", "M", "balance", "usd_mn", "NSA", "GACC", "D7b", "", ""),
        ("us_dxy", "美元指数", "US", "fx", "M", "level", "index_pt", "NA", "FRED", "D7b", "", ""),
        ("us_fed_funds_upper", "联邦基金利率上限", "US", "policy_rate", "E", "level", "pct", "NA", "FRED", "D7b", "", ""),
        ("yield.cn_10y", "中国10Y国债收益率", "CN", "yield", "D", "yield_pct", "pct", "NA", "CHINABOND", "D7b", "10Y", ""),
        ("yield.us_10y", "美国10Y国债收益率", "US", "yield", "D", "yield_pct", "pct", "NA", "TREASURY", "D7b", "10Y", ""),
    ]
    catalog_csv = series_cols + "".join(",".join(r) + "\n" for r in catalog_rows)
    ser_art = _artifact(ab, catalog_csv, uri="archive://rmb-fx/d7b/series.csv")
    catalog = ma.parse_macro_series_archive(ser_art)
    catalog_map = {row.series_id: row for row in catalog}

    obs_rows = []
    yld_rows = []
    for i, m in enumerate(MONTHS):
        ym = m.strftime("%Y-%m")
        k = ym.replace("-", "")
        rid = rel_by_ym[f"d7b-m-{k}"].release_id
        d = _last(m)
        # monthly observations
        obs = []
        pmi = 50.20 if ym == "2026-10" else 50.0 + 0.01 * i
        obs.append((f"cn_mfg_pmi,{m.isoformat()},{d.isoformat()},{pmi},reported",))
        # use a compact helper: build CSV lines directly
        obs_lines = ["series_id,period_start,period_end,value,status\n",
                     f"cn_mfg_pmi,{m.isoformat()},{d.isoformat()},{pmi},reported\n",
                     f"cn_cpi_yoy,{m.isoformat()},{d.isoformat()},{CPI[ym]},reported\n",
                     f"us_dxy,{m.isoformat()},{d.isoformat()},{104.20 if ym == '2026-10' else 100.0 + i},reported\n",
                     f"cn_trade_balance_usd,{m.isoformat()},{d.isoformat()},{-12500.0 if ym == '2026-01' else (0.0 if ym == '2026-02' else (84500.0 if ym == '2026-10' else 10000.0 + i * 100))},reported\n"]
        if ym != "2026-10":
            tsf = 8.10 if ym == "2026-09" else 8.0
            obs_lines.append(f"cn_tsf_stock_yoy,{m.isoformat()},{d.isoformat()},{tsf},reported\n")
        if ym == "2026-02":
            obs_lines.append("cn_industrial_output_ytd_yoy,2026-01-01,2026-02-28,6.20,reported\n")
        art = _artifact(ab, "".join(obs_lines), uri=f"archive://rmb-fx/d7b/obs_{k}.csv")
        # yield daily observation same release
        cn, us = {"2026-09": (2.20, 2.40), "2026-10": (2.45, 2.30)}.get(ym, (2.10, 2.20))
        yld_csv = ("series_id,observation_date,value,unit,status\n"
                   f"yield.cn_10y,{d.isoformat()},{cn},pct,reported\n"
                   f"yield.us_10y,{d.isoformat()},{us},pct,reported\n")
        y_art = _artifact(ab, yld_csv, uri=f"archive://rmb-fx/d7b/yld_{k}.csv")
        obs_rows.append(ma.parse_macro_observation_archive(
            art, release_id=rid, series_catalog=catalog_map))
        yld_rows.append(ma.parse_yield_daily_archive(
            y_art, release_id=rid, default_unit="pct"))
    # Fed step nodes as macro observations
    for name, eff, val in fed_nodes:
        rid = f"d7b-fed-{name}"
        obs_csv = ("series_id,period_start,period_end,value,status\n"
                   f"us_fed_funds_upper,{eff.isoformat()},{eff.isoformat()},{val},reported\n")
        art = _artifact(ab, obs_csv, uri=f"archive://rmb-fx/d7b/fed_{name}.csv")
        obs_rows.append(ma.parse_macro_observation_archive(art, release_id=rid, series_catalog=catalog_map))
    wd_art = _artifact(ab, "series_id,period_start,period_end,value,status\n"
                           "us_fed_funds_upper,2026-10-29,2026-10-29,,withdrawn\n",
                       uri="archive://rmb-fx/d7b/fed_wd.csv")
    obs_rows.append(ma.parse_macro_observation_archive(wd_art, release_id="d7b-fed-2026-10-30-wd",
                                                       series_catalog=catalog_map))
    # yield calendar
    ycal_lines = ["calendar_version,series_id,calendar_date,expected_value,basis,coverage_start,coverage_end\n"]
    for m in MONTHS:
        d = _last(m)
        ycal_lines.append(f"cal-cn-bond-2026,yield.cn_10y,{d.isoformat()},true,{BOND_BASIS},{m.isoformat()},{d.isoformat()}\n")
        ycal_lines.append(f"cal-us-tsy-2026,yield.us_10y,{d.isoformat()},true,{UST_BASIS},{m.isoformat()},{d.isoformat()}\n")
    ycal_art = _artifact(ab, "".join(ycal_lines), uri="archive://rmb-fx/d7b/ycal.csv")
    ycal = ma.parse_yield_calendar_archive(ycal_art, require_verifiable=True)
    flat_obs = []
    for seq in obs_rows:
        flat_obs.extend(seq)
    flat_yld = []
    for seq in yld_rows:
        flat_yld.extend(seq)
    macro_pub = ma.publish_macro_archive_batches(
        root / "macro_batches", batch_prefix="d7b-macro", releases=releases,
        series_rows=catalog, calendar_entries=ycal, observations=[*flat_obs, *flat_yld],
        published_at=datetime(2026, 11, 5, 8, 10, tzinfo=TZ8))
    return {
        "root": root, "fx_pub": fx_pub, "safe_pub": safe_pub, "macro_pub": macro_pub,
        "catalog": catalog, "obs_rows": flat_obs, "yield_cal": ycal,
        "releases": releases,
    }


def _replay_world_13m(tmp_path_factory):
    return _mk_world(tmp_path_factory.mktemp("d7b_replay"))
replay_world_13m = pytest.fixture(scope="module")(_replay_world_13m)


def _paths(pub, attr):
    return [getattr(pub, attr).path]


def _all_dirs(world):
    fx, safe, macro = world["fx_pub"], world["safe_pub"], world["macro_pub"]
    return {
        "fx": [fx.calendar_manifest.path, fx.fx_manifest.path],
        "safe": [safe.crossborder_manifest.path, safe.conversion_manifest.path],
        "yield": [macro.calendar_manifest.path, macro.observation_manifest.path],
        "macro_obs": [macro.observation_manifest.path],
        "macro_series": [macro.series_manifest.path],
    }


def test_d7b_13m_five_macro_tracks_adapter_ingest_and_macro_observations_view(replay_world_13m):
    wv = _mod("workspace_views")
    dirs = _all_dirs(replay_world_13m)
    ws = wv.WorkspaceViews(macro_batches=dirs["macro_obs"], series_batches=dirs["macro_series"],
                           require_series_coverage=True)
    _, rows = ws.conn.execute("SELECT * FROM macro_observations").fetchall(), None
    cur = ws.conn.execute("SELECT * FROM macro_observations")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]
    assert len(cols) == 26 and len(rows) > 50
    ids = {r["series_id"] for r in rows}
    for sid in ("cn_mfg_pmi", "cn_industrial_output_ytd_yoy", "cn_cpi_yoy", "cn_tsf_stock_yoy",
                "yield.cn_10y", "yield.us_10y", "cn_trade_balance_usd", "us_dxy", "us_fed_funds_upper"):
        assert sid in ids
    oct_step = [r for r in rows if r["series_id"] == "us_fed_funds_upper" and r["period_start"] == date(2026, 10, 29)]
    assert len(oct_step) >= 2
    asof = datetime(2026, 10, 31, 23, 59, tzinfo=TZ8)
    q = ws.query_macro_observations_as_of(asof)
    latest = [r for r in q if r["series_id"] == "us_fed_funds_upper" and r["period_start"] == date(2026, 10, 29)]
    assert latest and latest[0]["status"] == "withdrawn" and latest[0]["value"] is None
    comb = [r for r in q if r["series_id"] == "cn_industrial_output_ytd_yoy"]
    assert comb and comb[0]["period_start"] == date(2026, 1, 1) and comb[0]["period_end"] == date(2026, 2, 28)
    ws.close()


def test_d7b_13m_rmb_fx_monthly_wide_view_rolling_3m_anchors_and_zero_write(replay_world_13m):
    wv = _mod("workspace_views")
    dirs = _all_dirs(replay_world_13m)

    def snap(ps):
        out = []
        for root in ps:
            root = Path(root)
            base = root.parent if root.is_file() else root
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    out.append((str(p), hashlib.sha256(p.read_bytes()).hexdigest()))
        return out

    src_dirs = [*dirs["fx"], *dirs["safe"], *dirs["yield"]]
    before = snap(src_dirs)
    assert len(before) > 0
    ws = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs["fx"], safe_batches=dirs["safe"],
                           yield_batches=dirs["yield"])
    _, rows = _sql_rows(ws, "rmb_fx_monthly")
    assert len(rows) == 13 and list(rows[0].keys()) == [c for c, _ in wv.RMB_FX_MONTHLY_COLUMNS]
    by = {r["report_month"].strftime("%Y-%m"): r for r in rows}
    expected_roll = {
        "2025-10": (None, None, None), "2025-11": (None, None, None),
        "2025-12": (100000.0, 160000.0, 250000.0),
        "2026-01": (70000.0, 120000.0, 50000.0),
        "2026-02": (50000.0, 100000.0, 200000.0),
        "2026-03": (10000.0, 60000.0, 150000.0),
        "2026-04": (140000.0, 160000.0, 330000.0),
        "2026-05": (200000.0, 230000.0, 380000.0),
        "2026-06": (260000.0, 290000.0, 430000.0),
        "2026-07": (280000.0, 340000.0, 470000.0),
        "2026-08": (290000.0, 360000.0, 500000.0),
        "2026-09": (120000.0, 120000.0, 616000.0),
        "2026-10": (350000.0, 399700.0, 1013000.0),
    }
    for ym, (cust, allv, cb) in expected_roll.items():
        row = by[ym]
        for field, exp in (("safe_conv_customer_rolling_3m_mn", cust),
                           ("safe_conv_all_rolling_3m_mn", allv),
                           ("safe_cb_customer_rolling_3m_mn", cb)):
            if exp is None:
                assert row[field] is None, (ym, field)
            else:
                assert row[field] == pytest.approx(exp), (ym, field)
    octr = by["2026-10"]
    assert octr["cfets_level"] == pytest.approx(103.77)
    assert octr["cfets_official_mom_pct"] == pytest.approx(0.55)
    assert octr["safe_conv_all_net_mn"] == pytest.approx(369700.0)
    assert octr["safe_cb_customer_net_mn"] == pytest.approx(517000.0)
    assert octr["safe_cb_customer_rolling_3m_mn"] == pytest.approx(1013000.0)
    assert "safe_conv_customer_net_mn" in octr
    assert not any("netting" in c for c in octr)
    assert snap(src_dirs) == before
    ws.close()



def _publish_conv_increment(root: Path, label: str, rows_csv: str, *, rid: str, at: datetime):
    abm = _mod("adapter_base")
    sa = _mod("safe_adapter")
    contracts = _mod("contracts")
    root.mkdir(parents=True, exist_ok=True)
    p = _write(root / "archives" / f"rel_{rid}.txt", f"increment {label}")
    ab = abm.read_raw_artifact(p, raw_uri=f"archive://rmb-fx/d7b/inc/{rid}.txt", media_type="text/plain")
    rel = abm.build_release_from_artifact(
        ab, availability_basis=contracts.AvailabilityBasis.VERIFIED_TIMESTAMP,
        release_id=rid, source_url=SAFE_URL, source_vintage=f"D7b 增量 {label}",
        source_timezone="Asia/Shanghai", published_at=at, fetched_at=at + timedelta(hours=1))
    csv_path = _write(root / "archives" / f"{label}.csv", rows_csv)
    art = abm.read_raw_artifact(csv_path, raw_uri=f"archive://rmb-fx/d7b/inc/{label}.csv",
                                media_type="text/csv")
    rows = sa.parse_safe_conversion_archive(art, release_id=rid, default_original_unit="亿元")
    pub = sa.publish_safe_archive_batches(
        root / "batches", batch_prefix=f"d7b-inc-{label}", releases=[rel],
        conversion_rows=rows, published_at=at + timedelta(hours=2))
    return pub

def _sql_rows(ws, name):
    cur = ws.conn.execute(f"SELECT * FROM {name}")
    cols = [d[0] for d in cur.description]
    return cols, [dict(zip(cols, rec)) for rec in cur.fetchall()]


def test_d7b_13m_yoy_12m_pp_change_and_wide_view_sql_comparison(replay_world_13m):
    monthly = _mod("monthly")
    wv = _mod("workspace_views")
    dirs = _all_dirs(replay_world_13m)
    store = _mod("view").ViewStore()
    store.load(dirs["macro_obs"])
    pp = monthly.MonthlyReport(store).compute_pp_change(
        "cn_cpi_yoy", date(2026, 10, 1), base_month=date(2025, 10, 1))
    assert pp.status == "ok" and pp.unit == "pp"
    assert pp.base_value == pytest.approx(0.10) and pp.current_value == pytest.approx(0.40)
    assert pp.pp_change == pytest.approx(0.30)
    ws = wv.WorkspaceViews(months=[date(2025, 10, 1), date(2026, 10, 1)],
                           fx_batches=dirs["fx"], safe_batches=dirs["safe"])
    diff = ws.conn.execute(
        "SELECT oct.usd_cny_level - oct25.usd_cny_level FROM rmb_fx_monthly oct "
        "JOIN rmb_fx_monthly oct25 ON oct25.report_month = DATE '2025-10-01' "
        "WHERE oct.report_month = DATE '2026-10-01'").fetchone()[0]
    assert diff == pytest.approx(7.12 - 7.10)
    ws.close()


def _stores_from_world(root, world):
    fx = _mod("fx_monthly").FxStore()
    safe = _mod("safe_view").SafeStore()
    yld = _mod("yield_spread").YieldSpreadStore()
    macro = _mod("view").ViewStore()
    dirs = _all_dirs(world)
    fx.load(dirs["fx"])
    safe.load(dirs["safe"])
    yld.load([world["macro_pub"].calendar_manifest.path, world["macro_pub"].observation_manifest.path])
    macro.load(dirs["macro_obs"])
    return fx, safe, yld, macro


def test_d7b_13m_official_2026_02_combined_period_and_step_rate_render(tmp_path, replay_world_13m):
    rs = _mod("report_snapshot")
    rd = _mod("renderer")
    fx, safe, yld, macro = _stores_from_world(tmp_path, replay_world_13m)
    # Feb 2026 representative: needs FX/safe for Feb.. use default as_of inside month
    built = rs.build_report_snapshot(
        report_month=date(2026, 2, 1), report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=fx, safe_store=safe, yield_store=yld,
        macro_store=macro, macro_series=("cn_mfg_pmi", "cn_cpi_yoy", "cn_tsf_stock_yoy",
                                         "cn_trade_balance_usd", "us_dxy"),
        macro_step_rate_series=("us_fed_funds_upper",),
        macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",),
        generated_at=datetime(2026, 11, 20, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready", built.blockers
    sec = built.payload["sections"]["macro"]
    assert sec["jan_feb_combined"]["items"]["cn_industrial_output_ytd_yoy"]["period_label"] == "1–2 月"
    assert sec["jan_feb_combined"]["items"]["cn_industrial_output_ytd_yoy"]["value"] == pytest.approx(6.20)
    step = sec["step_rates"]["items"]["us_fed_funds_upper"]
    assert step["value"] == pytest.approx(4.50) and step["effective_date"] == "2025-12-18"
    written = rs.write_report_snapshot(built, tmp_path / "snap")
    rendered = rd.render_report(written.snapshot_dir)
    md = rendered.markdown
    assert "#### 1–2 月合并累计指标" in md and "1–2 月" in md
    assert "2026-01-01 ~ 2026-02-28" in md and rd.COMBINED_PERIOD_DISCLAIMER in md
    assert rendered.checklist["metrics"]["macro_jan_feb_combined"]["cn_industrial_output_ytd_yoy"]["value"] == pytest.approx(6.2)
    out = rd.write_rendered_report(rendered, tmp_path / "render")
    rd.verify_rendered_report(out.render_dir, snapshot_dir=written.snapshot_dir)
    all_batches = [*replay_world_13m["fx_pub"].batch_dirs,
                   *replay_world_13m["safe_pub"].batch_dirs,
                   *replay_world_13m["macro_pub"].batch_dirs]
    rs.verify_snapshot_inputs(rs.load_report_snapshot(written.snapshot_dir), all_batches)


def test_d7b_13m_official_2026_10_five_tracks_anchors_and_non_feb_skip_render(tmp_path, replay_world_13m):
    rs = _mod("report_snapshot")
    rd = _mod("renderer")
    fx, safe, yld, macro = _stores_from_world(tmp_path, replay_world_13m)
    built = rs.build_report_snapshot(
        report_month=OCT26, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=fx, safe_store=safe, yield_store=yld,
        macro_store=macro, macro_series=("cn_mfg_pmi", "cn_cpi_yoy", "cn_tsf_stock_yoy",
                                         "cn_trade_balance_usd", "us_dxy"),
        macro_step_rate_series=("us_fed_funds_upper",),
        macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",),
        generated_at=datetime(2026, 11, 20, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready", built.blockers
    sec = built.payload["sections"]["macro"]
    assert "jan_feb_combined" not in sec
    step = sec["step_rates"]["items"]["us_fed_funds_upper"]
    assert step["value"] == pytest.approx(4.00) and step["effective_date"] == "2026-09-17"
    assert built.summary["macro"]["cn_tsf_stock_yoy"]["display_status"] == "pending_release"
    assert built.summary["macro"]["cn_tsf_stock_yoy"]["prior_reference"]["value"] == pytest.approx(8.10)
    written = rs.write_report_snapshot(built, tmp_path / "snap")
    rendered = rd.render_report(written.snapshot_dir)
    assert "#### 1–2 月合并累计指标" not in rendered.markdown
    assert "#### 政策利率阶梯" in rendered.markdown
    assert "2026-09-17" in rendered.markdown and "4.00" in rendered.markdown
    out = rd.write_rendered_report(rendered, tmp_path / "render")
    rd.verify_rendered_report(out.render_dir, snapshot_dir=written.snapshot_dir)
    all_batches = [*replay_world_13m["fx_pub"].batch_dirs,
                   *replay_world_13m["safe_pub"].batch_dirs,
                   *replay_world_13m["macro_pub"].batch_dirs]
    rs.verify_snapshot_inputs(rs.load_report_snapshot(written.snapshot_dir), all_batches)


def test_d7b_13m_idempotent_rerun_and_adapter_dedup_duplicate(tmp_path, replay_world_13m):
    wv = _mod("workspace_views")
    dirs = _all_dirs(replay_world_13m)
    ws1 = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs["fx"], safe_batches=dirs["safe"],
                            yield_batches=dirs["yield"])
    _, rows1 = _sql_rows(ws1, "rmb_fx_monthly")
    ws1.close()
    # 第二个独立目录构建同一 13 月世界
    world2 = _mk_world(tmp_path / "rerun")
    dirs2 = _all_dirs(world2)
    ws2 = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs2["fx"], safe_batches=dirs2["safe"],
                            yield_batches=dirs2["yield"])
    _, rows2 = _sql_rows(ws2, "rmb_fx_monthly")
    ws2.close()
    assert rows1 == rows2
    ab = _mod("adapter_base")
    # 同 raw_sha 重抓 -> DEDUP_DUPLICATE
    sha = "a" * 64
    assert ab.dedup_decision({}, sha, "sig") == ab.DEDUP_NEW
    assert ab.dedup_decision({sha: "sig"}, sha, "sig") == ab.DEDUP_DUPLICATE


def test_d7b_13m_historical_revision_replay_updates_rolling_3m_and_prior_reference(tmp_path, replay_world_13m):
    wv = _mod("workspace_views")
    dirs = _all_dirs(replay_world_13m)
    ws = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs["fx"], safe_batches=dirs["safe"],
                           yield_batches=dirs["yield"])
    _, rows = _sql_rows(ws, "rmb_fx_monthly")
    by = {r["report_month"].strftime("%Y-%m"): r for r in rows}
    assert by["2026-10"]["safe_conv_customer_rolling_3m_mn"] == pytest.approx(350000.0)
    ws.close()
    wm = wv.WorkspaceViews(macro_batches=dirs["macro_obs"], series_batches=dirs["macro_series"])
    oct_early = wm.query_macro_observations_as_of(datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    cpi = [r for r in oct_early if r["series_id"] == "cn_cpi_yoy" and r["period_start"] == OCT26]
    assert cpi and cpi[0]["value"] == pytest.approx(0.40)
    wm.close()
    # 追加 2026-08 SAFE 修订（+30,000 mn，customer 与 all 同期上调）
    inc = _publish_conv_increment(
        tmp_path / "rev", "rev_aug", 
        "period_month,item,scope,currency,original_unit,settlement,sale,status\n"
        "2026-08,total,customer,CNY,亿元,11300.00,10000.00,reported\n"
        "2026-08,total,bank_self,CNY,亿元,5300.00,5000.00,reported\n"
        "2026-08,total,all,CNY,亿元,16600.00,15000.00,reported\n",
        rid="d7b-rev-aug", at=datetime(2026, 11, 18, 10, 0, tzinfo=TZ8))
    ws_early = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs["fx"],
                                 safe_batches=[*dirs["safe"], inc.conversion_manifest.path],
                                 yield_batches=dirs["yield"], as_of=datetime(2026, 11, 17, 0, 0, tzinfo=TZ8))
    _, erows = _sql_rows(ws_early, "rmb_fx_monthly")
    eby = {r["report_month"].strftime("%Y-%m"): r for r in erows}
    assert eby["2026-10"]["safe_conv_customer_rolling_3m_mn"] == pytest.approx(350000.0)
    ws_early.close()
    ws_late = wv.WorkspaceViews(months=MONTHS, fx_batches=dirs["fx"],
                                safe_batches=[*dirs["safe"], inc.conversion_manifest.path],
                                yield_batches=dirs["yield"], as_of=datetime(2026, 11, 19, 0, 0, tzinfo=TZ8))
    _, lrows = _sql_rows(ws_late, "rmb_fx_monthly")
    lby = {r["report_month"].strftime("%Y-%m"): r for r in lrows}
    assert lby["2026-10"]["safe_conv_customer_rolling_3m_mn"] == pytest.approx(380000.0)
    assert lby["2026-10"]["safe_conv_all_rolling_3m_mn"] == pytest.approx(429700.0)
    ws_late.close()


def test_d7b_13m_core_withdrawal_blocks_v3_and_issues_immutable_correction_notice(tmp_path, replay_world_13m):
    rs = _mod("report_snapshot")
    fx, safe, yld, macro = _stores_from_world(tmp_path, replay_world_13m)
    built = rs.build_report_snapshot(
        report_month=OCT26, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=fx, safe_store=safe, yield_store=yld,
        macro_store=macro, macro_series=("cn_mfg_pmi", "cn_cpi_yoy"),
        generated_at=datetime(2026, 11, 20, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready", built.blockers
    written = rs.write_report_snapshot(built, tmp_path / "snap")
    # 追加 2026-10 代客结售汇撤回批次 -> v3 阻断且旧值不复活
    wd = _publish_conv_increment(
        tmp_path / "wd", "wd_oct",
        "period_month,item,scope,currency,original_unit,settlement,sale,status\n"
        "2026-10,total,customer,CNY,亿元,,,withdrawn\n",
        rid="d7b-wd-oct-customer", at=datetime(2026, 11, 20, 10, 0, tzinfo=TZ8))
    safe_wd = _mod("safe_view").SafeStore()
    safe_wd.load([*_all_dirs(replay_world_13m)["safe"], wd.conversion_manifest.path])
    built_wd = rs.build_report_snapshot(
        report_month=OCT26, report_kind="official", report_version=3,
        rules_version="rules-v1", fx_store=fx, safe_store=safe_wd, yield_store=yld,
        macro_store=macro, macro_series=("cn_mfg_pmi", "cn_cpi_yoy"),
        as_of=datetime(2026, 11, 21, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 21, 9, 30, tzinfo=TZ8))
    assert built_wd.snapshot_status == "blocked"
    assert any("SAFE_OBSERVATION_WITHDRAWN" in b["code"] for b in built_wd.blockers)
    wd_written = rs.write_report_snapshot(built_wd, tmp_path / "snap", allow_blocked=True)
    rd = _mod("renderer")
    with pytest.raises(rd.RenderError) as rexc:
        rd.render_report(wd_written.snapshot_dir)
    assert rexc.value.code == "RENDER_BLOCKED_SNAPSHOT"
    notice = rs.build_correction_notice(
        target_snapshot_dir=written.snapshot_dir,
        target_manifest_sha256=written.manifest_sha256, report_version=1,
        rules_version="rules-v1", reason_code="DATA_WITHDRAWN",
        reason_detail="上游撤回 2026-10 代客结售汇数据",
        affected_sections=["safe"], as_of=datetime(2026, 11, 21, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 21, 9, 30, tzinfo=TZ8))
    wnotice = rs.write_report_snapshot(notice, tmp_path / "snap")
    assert len(notice.payload) == 15 and "sections" not in notice.payload
    rendered = rd.render_report(wnotice.snapshot_dir, target_snapshot_dir=written.snapshot_dir)
    assert "政策利率阶梯" not in rendered.markdown
    assert (written.snapshot_dir / "snapshot.json").read_bytes() == built.payload_bytes

# --------------------------------------------------------------------------- #
# D7b · 宏观特例段（E 频阶梯 / 1–2 月合并期，从 snapshot 专项聚合）
# --------------------------------------------------------------------------- #
import test_rmb_fx_report_snapshot as rs


def _d7b_special_rows():
    return [
        ("us_fed_funds_upper", date(2025, 12, 18), date(2025, 12, 18), 4.50,
         date(2025, 12, 18), rs.ObservationStatus.REPORTED),
        ("us_fed_funds_upper", date(2026, 9, 17), date(2026, 9, 17), 4.00,
         date(2026, 9, 17), rs.ObservationStatus.REPORTED),
        ("us_fed_supp", date(2026, 9, 17), date(2026, 9, 17), None,
         date(2026, 9, 17), rs.ObservationStatus.SUPPRESSED),
    ]


def _d7b_special_store(tmp_path, rows=None):
    out = tmp_path / "special_macro"
    store = rs.ViewStore()
    store.load([rs.publish_macro(out, rid="d7b-special",
                                 at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                                 rows=rows or _d7b_special_rows())])
    return store


def test_d7b_default_empty_macro_special_params_byte_identical_to_baseline(tmp_path):
    mod = rs._mod()
    stores = rs.world(tmp_path / "w", macro=rs.macro_fixture(tmp_path / "w"))
    b1 = rs.build(mod, stores, macro_series=("cn_cpi_yoy",))
    b2 = rs.build(mod, stores, macro_series=("cn_cpi_yoy",),
               macro_step_rate_series=(), macro_combined_jan_feb_series=())
    assert b2.payload_bytes == b1.payload_bytes
    assert b2.snapshot.manifest_sha256 == b1.snapshot.manifest_sha256
    assert len(b2.payload) == 16
    assert set(b2.payload["summary"]) == {"fx", "safe", "yield_spread", "macro"}
    assert set(b2.payload["sections"]["macro"]) == {"status", "series_ids", "items"}
    from types import MappingProxyType
    assert isinstance(mod.RELEASE_GATE_TABLE_V1, MappingProxyType)


def test_d7b_official_step_rates_selection_advisories_and_non_finite_ambiguous_blockers(tmp_path, monkeypatch):
    mod = rs._mod()
    store = _d7b_special_store(tmp_path)
    stores = rs.world(tmp_path / "w", macro=store)
    built = rs.build(mod, stores, macro_step_rate_series=("us_fed_funds_upper", "us_fed_supp"))
    assert built.snapshot_status == "ready"
    step = built.payload["sections"]["macro"]["step_rates"]
    assert step["series_ids"] == ["us_fed_funds_upper", "us_fed_supp"]
    val = step["items"]["us_fed_funds_upper"]
    assert val["state"] == "value" and val["value"] == pytest.approx(4.0)
    assert val["effective_date"] == "2026-09-17" and val["release_id"] == "d7b-special"
    sup = step["items"]["us_fed_supp"]
    assert sup["state"] == "suppressed" and sup["value"] is None
    assert sup["effective_date"] == "2026-09-17"
    assert built.payload["sections"]["macro"]["items"] == {}
    assert built.summary["macro"] == {}
    codes = {a["code"] for a in built.advisories}
    assert "MACRO_OBSERVATION_SUPPRESSED" in codes
    written = mod.write_report_snapshot(built, tmp_path / "out")
    assert mod.load_report_snapshot(written.snapshot_dir).payload == built.payload

    # 同刻异载荷 -> Fail-Closed
    amb_store = rs.ViewStore()
    amb_store.load([
        rs.publish_macro(tmp_path / "amb", rid="amb-a", at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                      rows=[("us_fed_funds_upper", date(2026, 9, 17), date(2026, 9, 17),
                             4.00, date(2026, 9, 17), rs.ObservationStatus.REPORTED)]),
        rs.publish_macro(tmp_path / "amb", rid="amb-b", at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                      rows=[("us_fed_funds_upper", date(2026, 9, 17), date(2026, 9, 17),
                             4.10, date(2026, 9, 17), rs.ObservationStatus.REPORTED)]),
    ])
    amb = rs.build(mod, rs.world(tmp_path / "w2", macro=amb_store),
                macro_step_rate_series=("us_fed_funds_upper",))
    assert amb.snapshot_status == "blocked"
    assert any(b["code"] == "AVAILABLE_AT_AMBIGUOUS" for b in amb.blockers)

    # 非有限浮点 -> 阻断且清洗为 None
    from types import SimpleNamespace
    monkeypatch.setattr(mod.MonthlyReport, "get_step_rate",
                        lambda self, sid, month, as_of=None: SimpleNamespace(
                            state=rs.STATE_VALUE, value=float("nan"),
                            effective_date=date(2026, 9, 17), release_id="x",
                            available_at=None,
                            to_json=lambda: {"series_id": sid, "month": "2026-10-01",
                                             "as_of": "2026-10-31T23:59:59.999999+08:00",
                                             "state": rs.STATE_VALUE, "value": float("nan"),
                                             "effective_date": "2026-09-17", "release_id": "x",
                                             "available_at": None, "selection_basis": "x"}))
    bad = rs.build(mod, rs.world(tmp_path / "w3", macro=store),
                macro_step_rate_series=("us_fed_funds_upper",))
    assert bad.snapshot_status == "blocked"
    assert any(b["code"] == "MACRO_OBSERVATION_INVALID" for b in bad.blockers)
    assert bad.payload["sections"]["macro"]["step_rates"]["items"]["us_fed_funds_upper"]["value"] is None


def test_d7b_official_jan_feb_combined_feb_enabled_non_feb_skipped_and_states(tmp_path, monkeypatch):
    mod = rs._mod()
    feb = date(2026, 2, 1)
    out = tmp_path / "comb_macro"
    rows = [
        ("cn_industrial_output_ytd_yoy", date(2026, 1, 1), date(2026, 2, 28), 6.20,
         None, rs.ObservationStatus.REPORTED),
        ("cn_comb_missing", date(2026, 1, 1), date(2026, 2, 28), None,
         None, rs.ObservationStatus.WITHDRAWN),
    ]
    store = rs.ViewStore()
    store.load([rs.publish_macro(out, rid="d7b-comb", at=datetime(2026, 2, 28, 18, 0, tzinfo=TZ8),
                              rows=rows)])
    cutoff = rs.month_window(feb).cutoff
    sec, blockers, advisories = mod._collect_macro(
        "official", store, (), feb, cutoff,
        combined_jan_feb_series=("cn_industrial_output_ytd_yoy", "cn_comb_missing"))
    assert blockers == []
    comb = sec["jan_feb_combined"]
    item = comb["items"]["cn_industrial_output_ytd_yoy"]
    assert item["period_label"] == "1–2 月" and item["is_combined_period"] is True
    assert item["period_start"] == "2026-01-01" and item["period_end"] == "2026-02-28"
    assert item["value"] == pytest.approx(6.20)
    assert comb["items"]["cn_comb_missing"]["state"] == "withdrawn"
    assert {a["code"] for a in advisories} == {"MACRO_OBSERVATION_WITHDRAWN"}

    # 2 月单月位零串读：同 series 2 月单月 get 仍 missing
    from src.domains.rmb_fx.monthly import MonthlyReport
    assert MonthlyReport(store).get("cn_industrial_output_ytd_yoy", feb).state == "missing"

    # 非 2 月：安全跳过，绝不调用 get_jan_feb_combined
    def fail_call(*a, **k):
        raise AssertionError("非 2 月不得调用 get_jan_feb_combined")
    monkeypatch.setattr(mod.MonthlyReport, "get_jan_feb_combined", fail_call)
    sec_oct, b_oct, a_oct = mod._collect_macro(
        "official", store, (), OCT26, datetime(2026, 10, 31, 23, 59, 59, tzinfo=TZ8),
        combined_jan_feb_series=("cn_industrial_output_ytd_yoy",))
    assert sec_oct == {"status": "ok", "series_ids": [], "items": {}}
    assert b_oct == [] and a_oct == []


def test_d7b_macro_special_params_validation_cross_group_overlap_and_flash_skip(tmp_path):
    mod = rs._mod()
    stores = rs.world(tmp_path / "w", macro=_d7b_special_store(tmp_path))
    for kw in ({"macro_step_rate_series": "not-a-list"},
               {"macro_combined_jan_feb_series": b"bytes"},
               {"macro_step_rate_series": ("bad", 1)},
               {"macro_step_rate_series": (" bad",)},
               {"macro_combined_jan_feb_series": ("",)}):
        with pytest.raises(rs.ViewError) as exc:
            rs.build(mod, stores, **kw)
        assert exc.value.code == "SPEC_INVALID"
    with pytest.raises(rs.ViewError) as exc2:
        rs.build(mod, stores, macro_series=("cn_cpi_yoy",),
              macro_step_rate_series=("cn_cpi_yoy",))
    assert exc2.value.code == "SPEC_INVALID"
    with pytest.raises(rs.ViewError) as exc3:
        rs.build(mod, stores, macro_step_rate_series=("us_fed_funds_upper",),
              macro_combined_jan_feb_series=("us_fed_funds_upper",))
    assert exc3.value.code == "SPEC_INVALID"
    with pytest.raises(rs.ViewError) as exc4:
        rs.build(mod, rs.world(tmp_path / "w2", macro=None),
              macro_step_rate_series=("us_fed_funds_upper",))
    assert exc4.value.code == "SPEC_INVALID"
    with pytest.raises(rs.ViewError) as exc5:
        rs.build(mod, rs.world(tmp_path / "w3", macro=None),
              macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",))
    assert exc5.value.code == "SPEC_INVALID"
    flash = rs.build(mod, stores, report_kind="flash", macro_store=None,
                  macro_step_rate_series="ignored", macro_combined_jan_feb_series="ignored")
    assert flash.snapshot_status == "ready"
    assert flash.payload["sections"]["macro"] == {"status": "skipped", "series_ids": [], "items": {}}


def test_d7b_load_report_snapshot_validates_macro_special_sections_and_rejects_tampering(tmp_path):
    mod = rs._mod()
    stores = rs.world(tmp_path / "w", macro=_d7b_special_store(tmp_path))
    built = rs.build(mod, stores, macro_step_rate_series=("us_fed_funds_upper",))
    written = mod.write_report_snapshot(built, tmp_path / "out")
    loaded = mod.load_report_snapshot(written.snapshot_dir)
    assert loaded.payload["sections"]["macro"]["step_rates"]["items"]["us_fed_funds_upper"]["value"] == pytest.approx(4.0)
    pointer = json.loads((written.snapshot_dir / "pointer.json").read_text(encoding="utf-8"))
    payload = loaded.payload
    with pytest.raises(rs.ViewError) as e1:
        mod._verify_macro_special_sections(payload, {**pointer, "report_kind": "flash"})
    assert e1.value.code == "SNAPSHOT_INVALID"
    bad_jan = json.loads(json.dumps(payload, ensure_ascii=False))
    bad_jan["sections"]["macro"]["jan_feb_combined"] = {
        "series_ids": ["cn_industrial_output_ytd_yoy"],
        "items": {"cn_industrial_output_ytd_yoy": {
            "series_id": "cn_industrial_output_ytd_yoy", "month": "2026-10-01",
            "period_start": "2026-01-01", "period_end": "2026-02-28",
            "period_label": "1–2 月", "is_combined_period": True,
            "state": "value", "value": 6.2}}}
    with pytest.raises(rs.ViewError) as e2:
        mod._verify_macro_special_sections(bad_jan, pointer)
    assert e2.value.code == "SNAPSHOT_INVALID"
    feb_pointer = {**pointer, "report_month": "2026-02-01"}
    bad_jan["report_month"] = "2026-02-01"
    bad_jan["sections"]["macro"]["jan_feb_combined"]["items"]["cn_industrial_output_ytd_yoy"]["period_label"] = "2 月"
    with pytest.raises(rs.ViewError) as e3:
        mod._verify_macro_special_sections(bad_jan, feb_pointer)
    assert e3.value.code == "SNAPSHOT_INVALID"
    bad_jan["sections"]["macro"]["jan_feb_combined"]["items"]["cn_industrial_output_ytd_yoy"]["period_label"] = "1–2 月"
    with pytest.raises(rs.ViewError) as e4:
        mod._verify_macro_special_sections(bad_jan, {**feb_pointer, "report_month": "2026-10-01"})
    assert e4.value.code == "SNAPSHOT_INVALID"


def test_d7b_macro_special_params_only_records_macro_store_inputs_when_used(tmp_path):
    mod = rs._mod()
    store = _d7b_special_store(tmp_path)
    stores = rs.world(tmp_path / "w", macro=store)
    used = rs.build(mod, stores, macro_step_rate_series=("us_fed_funds_upper",))
    assert any("d7b-special" in str(entry) for entry in used.payload["input_batches"])
    baseline = rs.build(mod, rs.world(tmp_path / "w2", macro=None))
    unread = rs.build(mod, rs.world(tmp_path / "w3", macro=store),
                   macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",))
    assert unread.payload_bytes == baseline.payload_bytes
    assert not any("d7b-special" in str(entry) for entry in unread.payload["input_batches"])
