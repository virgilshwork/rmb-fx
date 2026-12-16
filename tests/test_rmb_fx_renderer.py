"""renderer：只读离线渲染、确定性产物、原子落盘与防篡改校验（2026-10 Phase 1a）。"""

import importlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import test_rmb_fx_report_snapshot as rs
from src.domains.rmb_fx.contracts import InstrumentKind, ObservationStatus, QuoteDirection
from src.domains.rmb_fx.fx_monthly import CFETS, USDCNH, USDCNY, FxStore
from src.domains.rmb_fx.parquet_batch import publish_parquet_batch
from src.domains.rmb_fx.publish import BatchSpec
from src.domains.rmb_fx.safe_view import CROSSBORDER, CONVERSION, SafeStore
from src.domains.rmb_fx.view import ViewStore
from src.domains.rmb_fx.yield_spread import YieldSpreadStore

TZ8 = rs.TZ8
SEP, OCT = rs.SEP, rs.OCT
macro_series = ("cn_cpi_yoy", "cn_pmi", "cn_ppi_yoy")



def _pe():
    return importlib.import_module("src.domains.rmb_fx.policy_events")


def _mod():
    return importlib.import_module("src.domains.rmb_fx.renderer")


def _rs_mod():
    return importlib.import_module("src.domains.rmb_fx.report_snapshot")


def policy_manifest(month=OCT):
    events = [
        _pe().PolicyEvent(
            event_id="cn-rate-1", economy="CN", event_type="policy_rate",
            announced_date=date(2026, 10, 15), effective_date=date(2026, 10, 20),
            summary="公开市场操作利率下调 10bp", raw_source="PBOC 公告 fixture-001"),
        _pe().PolicyEvent(
            event_id="us-fed-1", economy="US", event_type="forward_guidance",
            announced_date=date(2026, 10, 25), effective_date=None,
            summary="美联储官员释放鸽派信号", raw_source="FED fixture-002"),
    ]
    return _pe().build_policy_events_manifest(month, events)


def anchor_world(tmp_path, *, safe_available_at=None):
    """2026-10 首期锚点夹具：CFETS 103.20→103.77（官方 +0.55%）。"""
    out = tmp_path / "w"
    cal = rs.publish_calendar(out / "cal", [
        (rs.CNY_CAL, USDCNY, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNY_CAL, USDCNY, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 9, 29), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 10, 29), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
    ], batch_id="anchor-cal")

    sep_fx = rs.publish_fx(out / "fx-sep", rid="a-fx-sep",
                           at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), rows=[
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0500,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 7.0600,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
        (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), 103.20,
         "reported", None, None, 0.50),
    ])
    oct_fx = rs.publish_fx(
        out / "fx-oct", rid="a-fx-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
        url="https://www.chinamoney.com.cn/fixture", raw_uri="https://example/raw/fx-oct.xlsx",
        sha="sha-verifiable", rows=[
            (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.1200,
             "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
            (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 7.1350,
             "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
            (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 103.77,
             "reported", None, None, 0.55),
        ])
    fx_store = FxStore()
    fx_store.load([cal, sep_fx, oct_fx])

    safe_batches = []
    for rid, month, object_name, scope, a, b, at in (
        ("a-conv-sep", SEP, CONVERSION, rs.Scope.ALL, 1500000.0, 1600000.0,
         datetime(2026, 9, 30, 18, 0, tzinfo=TZ8)),
        ("a-conv-sep-cust", SEP, CONVERSION, rs.Scope.CUSTOMER, 1200000.0, 1250000.0,
         datetime(2026, 9, 30, 18, 5, tzinfo=TZ8)),
        ("a-cb-sep", SEP, CROSSBORDER, rs.Scope.CUSTOMER, 4616000.0, 4300000.0,
         datetime(2026, 9, 30, 18, 10, tzinfo=TZ8)),
    ):
        safe_batches.append(rs.publish_safe(
            out / rid, rid=rid, at=at, object_name=object_name,
            rows=[(month, "total", scope, "CNY", a, b, ObservationStatus.REPORTED)]))
    oct_at = safe_available_at or datetime(2026, 10, 30, 18, 0, tzinfo=TZ8)
    for rid, object_name, scope, a, b in (
        ("a-conv-oct", CONVERSION, rs.Scope.ALL, 1816200.0, 1446500.0),
        ("a-conv-oct-cust", CONVERSION, rs.Scope.CUSTOMER, 1450000.0, 1150000.0),
        ("a-cb-oct", CROSSBORDER, rs.Scope.CUSTOMER, 5133000.0, 4616000.0),
    ):
        safe_batches.append(rs.publish_safe(
            out / rid, rid=rid, at=oct_at, object_name=object_name,
            rows=[(OCT, "total", scope, "CNY", a, b, ObservationStatus.REPORTED)]))
    safe_store = SafeStore()
    safe_store.load(safe_batches)

    yld_store = rs.yield_fixture(tmp_path / "yld")

    macro_rows = [
        ("cn_cpi_yoy", OCT, date(2026, 10, 31), 0.40, None, ObservationStatus.REPORTED),
        ("cn_pmi", SEP, date(2026, 9, 30), 49.5, None, ObservationStatus.REPORTED),
        ("cn_ppi_yoy", SEP, date(2026, 9, 30), 1.1, None, ObservationStatus.REPORTED),
        ("cn_ppi_yoy", OCT, date(2026, 10, 31), None, None, ObservationStatus.WITHDRAWN),
    ]
    macro_out = tmp_path / "macro"
    macro_batches = [rs.publish_macro(
        macro_out, rid="a-macro", at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        rows=macro_rows)]
    macro_store = ViewStore()
    macro_store.load(macro_batches)

    stores = {"fx_store": fx_store, "safe_store": safe_store,
              "yield_store": yld_store, "macro_store": macro_store}
    yld_dirs = sorted(p.parent for p in (tmp_path / "yld").rglob("manifest.json"))
    batches = [cal, sep_fx, oct_fx, *safe_batches, *macro_batches] + yld_dirs
    return stores, batches, safe_batches


def official_snapshot(tmp_path, *, with_policy=True, as_of=None, generated_at=None,
                      safe_available_at=None):
    mod = _rs_mod()
    stores, batches, _ = anchor_world(tmp_path, safe_available_at=safe_available_at)
    manifest = policy_manifest() if with_policy else None
    built = mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"],
        safe_store=stores["safe_store"], yield_store=stores["yield_store"],
        macro_store=stores["macro_store"], macro_series=macro_series,
        policy_events=manifest,
        as_of=as_of or datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=generated_at or datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    return built, manifest, batches


def flash_snapshot(tmp_path, *, as_of=None):
    mod = _rs_mod()
    stores, batches, _ = anchor_world(tmp_path)
    built = mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"],
        as_of=as_of or datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    return built, batches


def test_d4_flash_render_structure_and_byte_determinism(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, _ = flash_snapshot(tmp_path)
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")

    rendered = mod.render_report(written.snapshot_dir)
    assert rendered.report_kind == "flash"
    assert rendered.markdown.startswith("# 人民币汇率月度速览（2026-10）")
    assert "- 报告月份：2026-10（基期：2026-09）" in rendered.markdown
    assert "- 报告档位：flash（v1）" in rendered.markdown
    assert "截止时刻 (as_of)：2026-10-31T18:00:00+08:00" in rendered.markdown
    assert built.snapshot.manifest_sha256 in rendered.markdown
    assert "generated_at" not in rendered.markdown
    assert "2026-11-01T09:00:00" not in rendered.markdown
    assert "## 一、汇率结果" in rendered.markdown
    assert "### 1.1 双边汇率（主口径：人民币升贬值幅度）" in rendered.markdown
    assert "### 1.2 人民币汇率指数（主口径：官方公告环比）" in rendered.markdown
    assert f"| {USDCNY} |" in rendered.markdown
    assert "-0.98%" in rendered.markdown and "贬值" in rendered.markdown
    assert "+0.55%" in rendered.markdown
    assert "`base / current - 1`" in rendered.markdown
    assert "## 二、溯源披露" in rendered.markdown
    assert "synthetic_fixture" in rendered.markdown
    assert "## 三、合规声明与核对清单" in rendered.markdown
    assert mod.OFFLINE_DRAFT_DISCLAIMER in rendered.markdown
    assert rendered.checklist["report_kind"] == "flash"
    assert rendered.checklist["snapshot_generated_at"] == "2026-11-01T09:00:00+08:00"
    assert rendered.checklist["metrics"]["safe"] == {}
    assert rendered.checklist["metrics"]["macro"] is None
    assert rendered.checklist["metrics"]["yield_spread"] is None
    assert rendered.checklist["metrics"]["fx"][USDCNY]["rmb_appreciation_pct"] == \
        pytest.approx((7.05 / 7.12 - 1) * 100)

    again = mod.render_report(written.snapshot_dir)
    assert again.markdown_bytes == rendered.markdown_bytes
    assert again.checklist_bytes == rendered.checklist_bytes
    assert again.render_sha256 == rendered.render_sha256
    assert b"\r\n" not in rendered.markdown_bytes
    assert not rendered.markdown_bytes.startswith(b"\xef\xbb\xbf")


def test_d4_official_render_sections_disclaimers_and_macro_states(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, manifest, _ = official_snapshot(tmp_path)
    assert built.snapshot_status == "ready"
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")

    rendered = mod.render_report(written.snapshot_dir)
    md = rendered.markdown
    assert md.startswith("# 人民币汇率与外汇供求月报（2026-10）")
    assert rendered.policy_events_sha256 == manifest.manifest_sha256
    assert manifest.manifest_sha256 in md
    assert "## 二、跨境资金流（SAFE 涉外收付款）" in md
    assert "## 三、实际换汇（SAFE 结售汇）· 3.1 银行代客结售汇（主体）" in md
    assert "### 3.2 全口径与银行自身结售汇（对照，不得替代代客口径）" in md
    assert mod.SAFE_NON_ESTIMATION_DISCLAIMER in md
    assert "+5,170.00 亿元 (+517,000.00 mn)" in md
    assert "+3,697.00 亿元 (+369,700.00 mn)" in md
    customer_idx = md.index("3.1 银行代客结售汇（主体）")
    all_idx = md.index("3.2 全口径与银行自身结售汇")
    assert customer_idx < all_idx
    assert "fx_conversion_customer_cny" in md[customer_idx:all_idx]
    assert "fx_conversion_all_cny" not in md[customer_idx:all_idx]

    assert "## 四、宏观基本面与中美 10Y 利差" in md
    assert "### 4.1 中美 10Y 利差（仅共同观测日）" in md
    assert "+15.00 bp" in md and "+35.00 bp" in md
    assert mod.YIELD_NO_STITCH_DISCLAIMER in md
    assert "### 4.2 宏观基本面指标" in md
    assert "**待公布**" in md
    assert "2026-09-01 = 49.50（非本月值，不参与当月归因）" in md
    assert "**已撤回**（不复活旧值）" in md
    assert "已公布" in md
    assert "### 4.3 已冻结人工政策事件清单" in md
    assert "公开市场操作利率下调 10bp" in md
    assert "美联储官员释放鸽派信号" in md
    assert "## 五、合规声明与核对清单 · 5.1 披露项" in md
    assert "### 5.3 输入批次" in md
    assert mod.OFFLINE_DRAFT_DISCLAIMER in md
    assert "2026-11-17T09:00:00" not in md

    assert rendered.checklist["metrics"]["safe"]["fx_conversion_customer_cny"][
        "net_mn"] == pytest.approx(300000.0)
    assert rendered.checklist["metrics"]["safe"]["fx_conversion_all_cny"][
        "income_or_settlement_mn"] == pytest.approx(1816200.0)
    assert rendered.checklist["metrics"]["yield_spread"]["spread_bp"] == pytest.approx(15.0)
    assert rendered.checklist["metrics"]["macro"]["cn_pmi"]["display_status"] == \
        "pending_release"
    assert rendered.checklist["metrics"]["macro"]["cn_pmi"]["prior_reference"][
        "value"] == pytest.approx(49.5)
    assert rendered.checklist["metrics"]["policy_events"]["event_count"] == 2


def test_d4_policy_events_embedded_external_agreement_and_mismatch(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, manifest, _ = official_snapshot(tmp_path)
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")

    embedded_only = mod.render_report(written.snapshot_dir)
    external_same = mod.render_report(written.snapshot_dir, policy_events=manifest)
    assert embedded_only.render_sha256 == external_same.render_sha256

    from_disk = mod.render_report(written.snapshot_dir,
                                  policy_events=_pe().write_policy_events_manifest(
                                      manifest, tmp_path / "pe").manifest_dir)
    assert from_disk.render_sha256 == embedded_only.render_sha256

    other = _pe().build_policy_events_manifest(OCT, [
        _pe().PolicyEvent(
            event_id="cn-rate-2", economy="CN", event_type="rrr",
            announced_date=date(2026, 10, 18), effective_date=date(2026, 10, 18),
            summary="准备金率下调", raw_source="PBOC fixture-009")])
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(written.snapshot_dir, policy_events=other)
    assert exc.value.code == "POLICY_EVENTS_MISMATCH"

    sep_manifest = _pe().build_policy_events_manifest(SEP, [])
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(written.snapshot_dir, policy_events=sep_manifest)
    assert exc.value.code == "POLICY_EVENTS_MONTH_MISMATCH"

    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(written.snapshot_dir, policy_events={"events": []})
    assert exc.value.code == "POLICY_EVENTS_INVALID"


def test_d4_correction_notice_render_is_notice_only(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, _, _ = official_snapshot(tmp_path)
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")
    notice = rs_mod.build_correction_notice(
        target_snapshot_dir=written.snapshot_dir,
        target_manifest_sha256=built.snapshot.manifest_sha256,
        report_version=1, rules_version="rules-v1",
        reason_code="DATA_WITHDRAWN",
        reason_detail="SAFE 代客结售汇原始表撤回",
        affected_sections=("safe",), as_of=datetime(2026, 11, 20, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 21, 9, 0, tzinfo=TZ8),
    )
    notice_written = rs_mod.write_report_snapshot(notice, tmp_path / "snap")

    rendered = mod.render_report(notice_written.snapshot_dir)
    md = rendered.markdown
    assert md.startswith("> **不可变更正通告**")
    assert rendered.report_kind == "correction_notice"
    assert mod.CORRECTION_IMMUTABLE_DISCLAIMER in md
    assert "## 一、通告元信息" in md
    assert "## 二、受影响目标与更正内容" in md
    assert "DATA_WITHDRAWN" in md
    assert "SAFE 代客结售汇原始表撤回" in md
    assert built.snapshot.manifest_sha256 in md
    assert "## 三、合规声明" in md
    assert "## 一、汇率结果" not in md
    assert "## 二、跨境资金流" not in md
    assert f"| {USDCNY} |" not in md
    assert "2026-11-21T09:00:00" not in md
    assert rendered.policy_events_sha256 is None


def test_d4_render_rejects_blocked_snapshot_and_store_objects(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    stores, _, _ = anchor_world(tmp_path)
    blocked = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1",
        fx_store=rs.fx_fixture(tmp_path / "bx", sep_cfets=False),
        safe_store=rs.safe_fixture(tmp_path / "bx"),
        as_of=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    assert blocked.snapshot_status == "blocked"
    blocked_written = rs_mod.write_report_snapshot(blocked, tmp_path / "b", allow_blocked=True)
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(blocked_written.snapshot_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"

    from src.domains.rmb_fx.monthly import MonthlyReport
    monthly = MonthlyReport(stores["macro_store"])
    for bad in (stores["fx_store"], stores["safe_store"], stores["macro_store"],
                stores["yield_store"], monthly, blocked, blocked.snapshot,
                {"report_kind": "flash"}):
        with pytest.raises(mod.RenderError) as exc:
            mod.render_report(bad)
        assert exc.value.code == "RENDER_INVALID_INPUT", type(bad).__name__

    empty_dir = tmp_path / "empty-snapshot"
    empty_dir.mkdir()
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(empty_dir)
    assert exc.value.code == "RENDER_SNAPSHOT_LOAD_FAILED"


def test_d4_write_and_verify_roundtrip_with_tamper_detection(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, _, _ = official_snapshot(tmp_path)
    snapshot_dir = rs_mod.write_report_snapshot(built, tmp_path / "snap").snapshot_dir
    rendered = mod.render_report(snapshot_dir)

    written = mod.write_rendered_report(rendered, tmp_path / "out")
    assert written.render_dir == (tmp_path / "out" / "report.render" / "official"
                                  / "2026-10" / "v1")
    for name in ("report.md", "checklist.json", "render_manifest.json"):
        assert (written.render_dir / name).is_file()
    assert (written.render_dir / "report.md").read_bytes() == rendered.markdown_bytes
    assert (written.render_dir / "checklist.json").read_bytes() == rendered.checklist_bytes
    manifest_on_disk = json.loads(
        (written.render_dir / "render_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest_on_disk) == 13
    assert manifest_on_disk["render_sha256"] == rendered.render_sha256

    verified = mod.verify_rendered_report(written.render_dir, snapshot_dir=snapshot_dir)
    assert verified.render_sha256 == rendered.render_sha256
    assert verified.snapshot_manifest_sha256 == built.snapshot.manifest_sha256

    with pytest.raises(mod.RenderError) as exc:
        mod.write_rendered_report(rendered, tmp_path / "out")
    assert exc.value.code == "RENDER_ALREADY_EXISTS"

    md_path = written.render_dir / "report.md"
    original = md_path.read_bytes()
    md_path.write_bytes(original + "\n篡改".encode("utf-8"))
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir)
    assert exc.value.code == "RENDER_HASH_MISMATCH"
    md_path.write_bytes(original)

    checklist_path = written.render_dir / "checklist.json"
    original_checklist = checklist_path.read_bytes()
    checklist_path.write_bytes(original_checklist + b" ")
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir)
    assert exc.value.code in ("RENDER_HASH_MISMATCH", "RENDER_MANIFEST_INVALID")
    checklist_path.write_bytes(original_checklist)

    staging = written.render_dir.parent / ".staging-deadbeef"
    staging.mkdir()
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(staging)
    assert exc.value.code == "RENDER_NOT_COMMITTED"
    staging.rmdir()

    with pytest.raises(mod.RenderError) as exc:
        mod.write_rendered_report("not-a-rendered-report", tmp_path / "out2")
    assert exc.value.code == "RENDER_INVALID_INPUT"

    def boom(path):
        raise RuntimeError("注入失败")

    with pytest.raises(RuntimeError):
        mod.write_rendered_report(rendered, tmp_path / "out3", after_write=boom)
    assert not [p for p in (tmp_path / "out3").rglob(".staging-*")]


def test_d4_verify_detects_snapshot_mismatch_and_missing_files(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, _, _ = official_snapshot(tmp_path / "a")
    snapshot_dir = rs_mod.write_report_snapshot(built, tmp_path / "a" / "snap").snapshot_dir
    rendered = mod.render_report(snapshot_dir)
    written = mod.write_rendered_report(rendered, tmp_path / "out")

    other = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=rs.fx_fixture(tmp_path / "b"),
        safe_store=rs.safe_fixture(tmp_path / "b"),
        as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    other_dir = rs_mod.write_report_snapshot(other, tmp_path / "b" / "snap").snapshot_dir
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir, snapshot_dir=other_dir)
    assert exc.value.code == "RENDER_SNAPSHOT_MISMATCH"

    outside = tmp_path / "outside.md"
    outside.write_bytes(b"x")
    link_dir = tmp_path / "link-render"
    link_dir.mkdir()
    (link_dir / "report.md").symlink_to(outside)
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(link_dir)
    assert exc.value.code in ("SYMLINK_ESCAPE", "RENDER_FILE_MISSING")

    manifest_path = written.render_dir / "render_manifest.json"
    good_manifest = manifest_path.read_text(encoding="utf-8")
    bad = json.loads(good_manifest)
    bad["report_kind"] = "draft"
    manifest_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir)
    assert exc.value.code == "RENDER_MANIFEST_INVALID"
    manifest_path.write_text(good_manifest, encoding="utf-8")

    (written.render_dir / "checklist.json").unlink()
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir)
    assert exc.value.code == "RENDER_FILE_MISSING"


def test_d4_end_to_end_2026_10_anchors_across_markdown_and_checklist(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, manifest, batches = official_snapshot(tmp_path)
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")
    loaded = rs_mod.load_report_snapshot(written.snapshot_dir)
    refs = rs_mod.verify_snapshot_inputs(loaded, batches)
    assert len(refs) == len(built.snapshot.inputs)

    rendered = mod.render_report(written.snapshot_dir)
    md = rendered.markdown
    metrics = rendered.checklist["metrics"]

    assert "103.20" in md and "103.77" in md
    assert "+0.55%" in md
    diff = metrics["fx"][CFETS]["mom_reconciliation_diff_pp"]
    assert diff == pytest.approx((103.77 / 103.20 - 1) * 100 - 0.55)
    assert f"{diff:+.4f} pp" in md

    assert metrics["fx"][USDCNY]["rmb_appreciation_pct"] == \
        pytest.approx((7.05 / 7.12 - 1) * 100)
    assert metrics["fx"][USDCNH]["rmb_appreciation_pct"] == \
        pytest.approx((7.06 / 7.135 - 1) * 100)

    assert metrics["safe"]["fx_conversion_all_cny"]["income_or_settlement_mn"] == \
        pytest.approx(1816200.0)
    assert metrics["safe"]["fx_conversion_all_cny"]["net_mn"] == pytest.approx(369700.0)
    assert metrics["safe"]["crossborder_customer_cny"]["net_mn"] == \
        pytest.approx(517000.0)
    assert metrics["safe"]["fx_conversion_customer_cny"]["net_mn"] == \
        pytest.approx(300000.0)
    assert "18,162.00 亿元 (1,816,200.00 mn)" in md
    assert "14,465.00 亿元 (1,446,500.00 mn)" in md

    assert metrics["yield_spread"]["common_observation_date"] == "2026-10-30"
    assert metrics["yield_spread"]["base_common_observation_date"] == "2026-09-30"
    assert metrics["yield_spread"]["spread_change_bp"] == pytest.approx(35.0)
    assert "2.4500%" in md and "2.3000%" in md

    assert metrics["macro"]["cn_cpi_yoy"]["display_status"] == "reported"
    assert metrics["macro"]["cn_pmi"]["display_status"] == "pending_release"
    assert metrics["macro"]["cn_ppi_yoy"]["display_status"] == "withdrawn"
    assert metrics["policy_events"]["manifest_sha256"] == manifest.manifest_sha256

    written_render = mod.write_rendered_report(rendered, tmp_path / "out")
    verified = mod.verify_rendered_report(
        written_render.render_dir, snapshot_dir=written.snapshot_dir)
    assert verified.checklist["metrics"]["safe"]["fx_conversion_all_cny"][
        "net_mn"] == pytest.approx(369700.0)
    assert json.loads(written_render.checklist_path.read_text(
        encoding="utf-8"))["metrics"]["fx"][CFETS]["official_mom_pct"] == \
        pytest.approx(0.55)


def test_d4_safe_verified_date_only_boundary_2026_11_16(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    available_at = datetime(2026, 11, 17, 0, 0, tzinfo=TZ8)
    stores, batches, safe_batches = anchor_world(tmp_path)
    safe_store = SafeStore()
    extra = []
    for rid, object_name, scope, a, b in (
        ("b-conv-oct", CONVERSION, rs.Scope.ALL, 1816200.0, 1446500.0),
        ("b-conv-oct-cust", CONVERSION, rs.Scope.CUSTOMER, 1450000.0, 1150000.0),
        ("b-cb-oct", CROSSBORDER, rs.Scope.CUSTOMER, 5133000.0, 4616000.0),
    ):
        extra.append(rs.publish_safe(
            tmp_path / "w" / rid, rid=rid, at=available_at, object_name=object_name,
            rows=[(OCT, "total", scope, "CNY", a, b, ObservationStatus.REPORTED)]))
    sep_batches = [b for b in safe_batches
                   if "a-conv-sep" in str(b) or "a-cb-sep" in str(b)]
    safe_store.load([*sep_batches, *extra])

    before = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"], safe_store=safe_store,
        yield_store=stores["yield_store"], macro_store=stores["macro_store"],
        macro_series=macro_series, policy_events=policy_manifest(),
        as_of=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    assert before.snapshot_status == "blocked"
    assert "SAFE_OBSERVATION_MISSING" in {b["code"] for b in before.blockers}
    blocked_dir = rs_mod.write_report_snapshot(
        before, tmp_path / "snap-before", allow_blocked=True).snapshot_dir
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(blocked_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"

    flash = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"],
        as_of=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    assert flash.snapshot_status == "ready"
    flash_dir = rs_mod.write_report_snapshot(flash, tmp_path / "snap-flash").snapshot_dir
    assert mod.render_report(flash_dir).report_kind == "flash"

    after = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"], safe_store=safe_store,
        yield_store=stores["yield_store"], macro_store=stores["macro_store"],
        macro_series=macro_series, policy_events=policy_manifest(),
        as_of=available_at,
        generated_at=datetime(2026, 11, 17, 9, 0, tzinfo=TZ8))
    assert after.snapshot_status == "ready"
    assert after.blockers == ()
    after_dir = rs_mod.write_report_snapshot(after, tmp_path / "snap-after").snapshot_dir
    loaded = rs_mod.load_report_snapshot(after_dir)
    assert len(rs_mod.verify_snapshot_inputs(loaded, batches + extra)) == \
        len(after.snapshot.inputs)

    rendered = mod.render_report(after_dir)
    written = mod.write_rendered_report(rendered, tmp_path / "out")
    verified = mod.verify_rendered_report(
        written.render_dir, snapshot_dir=after_dir)
    assert verified.snapshot_manifest_sha256 == after.snapshot.manifest_sha256
    assert "截止时刻 (as_of)：2026-11-17T00:00:00+08:00" in rendered.markdown


def test_d4_three_kinds_coexist_and_offline_rerun_is_byte_identical(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, manifest, _ = official_snapshot(tmp_path)
    snap_root = tmp_path / "snap"
    official_dir = rs_mod.write_report_snapshot(built, snap_root).snapshot_dir
    official_sha_before = (official_dir / "snapshot.json").read_bytes()

    flash_built, _ = flash_snapshot(tmp_path / "flash")
    flash_dir = rs_mod.write_report_snapshot(flash_built, snap_root).snapshot_dir

    notice = rs_mod.build_correction_notice(
        target_snapshot_dir=official_dir,
        target_manifest_sha256=built.snapshot.manifest_sha256,
        report_version=1, rules_version="rules-v1", reason_code="DATA_WITHDRAWN",
        reason_detail="代客结售汇原始表撤回", affected_sections=("safe",),
        as_of=datetime(2026, 11, 20, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 21, 9, 0, tzinfo=TZ8))
    notice_dir = rs_mod.write_report_snapshot(notice, snap_root).snapshot_dir

    assert len({official_dir, flash_dir, notice_dir}) == 3
    assert (official_dir / "snapshot.json").read_bytes() == official_sha_before

    out = tmp_path / "out"
    first = {}
    for label, path in (("flash", flash_dir), ("official", official_dir),
                        ("correction_notice", notice_dir)):
        rendered = mod.render_report(path)
        written = mod.write_rendered_report(rendered, out)
        assert written.render_dir.parts[-3] == label
        first[label] = (rendered.markdown_bytes, rendered.checklist_bytes,
                        rendered.render_sha256)

    for label, path in (("flash", flash_dir), ("official", official_dir),
                        ("correction_notice", notice_dir)):
        again = mod.render_report(path)
        assert (again.markdown_bytes, again.checklist_bytes,
                again.render_sha256) == first[label]
        assert mod.verify_rendered_report(
            mod.render_dir_for(again, out),
            snapshot_dir=path).render_sha256 == again.render_sha256

    tampered_dir = tmp_path / "tampered"
    tampered_dir.mkdir()
    (tampered_dir / "report.md").write_bytes(first["official"][0] + b"x")
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(tampered_dir)
    assert exc.value.code in ("RENDER_FILE_MISSING", "RENDER_HASH_MISMATCH")

    snapshot_path = official_dir / "snapshot.json"
    original = snapshot_path.read_bytes()
    payload = json.loads(original.decode("utf-8"))
    payload["sections"]["fx"]["items"][USDCNY]["current_value"] = 7.5000
    snapshot_path.write_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    with pytest.raises(Exception) as exc:
        mod.render_report(official_dir)
    assert getattr(exc.value, "code", "") in (
        "RENDER_SNAPSHOT_LOAD_FAILED", "SNAPSHOT_HASH_MISMATCH")
    snapshot_path.write_bytes(original)


# --------------------------------------------------------------------------- #
# Task D5 · U-1 / U-2 / U-3 / U-4 收口回归 + S-4 补测
# --------------------------------------------------------------------------- #
import hashlib
import math
from pathlib import Path

from src.domains.rmb_fx.contracts import TradingCalendarEntry
def _rehash_render_dir(render_dir: Path, mutate):
    """按需改写三文件并重算 checklist_sha256 / render_sha256，保持内部自洽。"""
    mod = _mod()
    checklist_path = Path(render_dir) / "checklist.json"
    manifest_path = Path(render_dir) / "render_manifest.json"
    checklist = json.loads(checklist_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mutate(checklist, manifest)
    checklist_bytes = mod.canonical_json_bytes(checklist)
    checklist_path.write_bytes(checklist_bytes)
    manifest["checklist_sha256"] = hashlib.sha256(checklist_bytes).hexdigest()
    core = {k: manifest[k] for k in manifest if k != "render_sha256"}
    manifest["render_sha256"] = hashlib.sha256(
        mod.canonical_json_bytes(core)).hexdigest()
    manifest_path.write_bytes(mod.canonical_json_bytes(manifest))
    return checklist, manifest


def _yield_store_variant(tmp_path, *, oct_calendar=True, sep_us="reported",
                         oct_us="reported", sep_cn="reported", oct_cn="reported"):
    """自定义中美 10Y 夹具：可控制日历覆盖与四态，覆盖利差 6 类非 ok 场景。"""
    out = tmp_path / "yv"
    cal_rows = [
        (rs.CN10Y_CALENDAR_VERSION, rs.CN10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (rs.US10Y_CALENDAR_VERSION, rs.US10Y, date(2026, 9, 30), True,
         date(2026, 9, 1), date(2026, 9, 30)),
        (rs.CN10Y_CALENDAR_VERSION, rs.CN10Y, date(2026, 10, 30), True,
         date(2026, 10, 1), date(2026, 10, 31)),
    ]
    if oct_calendar:
        cal_rows.append((rs.US10Y_CALENDAR_VERSION, rs.US10Y, date(2026, 10, 30),
                         True, date(2026, 10, 1), date(2026, 10, 31)))
    batches = [rs.publish_calendar(out / "cal", cal_rows, batch_id="d5-ycal")]

    def obs(rid, series, ps, value, status):
        return rs.publish_yield_obs(
            out / rid, rid=rid, at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
            series=series, rows=[(ps, ps, (None if status in ("withdrawn", "suppressed")
                                           else value), ps, ObservationStatus(status))])

    batches.append(obs("d5-cn-sep", rs.CN10Y, date(2026, 9, 30), 2.10, sep_cn))
    if sep_us != "absent":
        batches.append(obs("d5-us-sep", rs.US10Y, date(2026, 9, 30), 2.30, sep_us))
    batches.append(obs("d5-cn-oct", rs.CN10Y, date(2026, 10, 30), 2.45, oct_cn))
    if oct_us != "absent":
        batches.append(obs("d5-us-oct", rs.US10Y, date(2026, 10, 30), 2.30, oct_us))
    store = YieldSpreadStore()
    store.load(batches)
    return store


def _official_with_yield(tmp_path, store):
    rs_mod = _rs_mod()
    fx = rs.fx_fixture(tmp_path / "fx")
    safe = rs.safe_fixture(tmp_path / "safe")
    return rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=fx, safe_store=safe,
        yield_store=store, as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))


def test_d5_u1_yield_ok_omits_empty_status_block(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    built, _, _ = official_snapshot(tmp_path)
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")
    md = mod.render_report(written.snapshot_dir).markdown

    assert "**利差状态与原因**" not in md
    start = md.index("### 4.1 中美 10Y 利差（仅共同观测日）")
    end = md.index("### 4.2 宏观基本面指标")
    section = md[start:end]
    assert "\n- —" not in section
    assert "+15.00 bp" in section and "+35.00 bp" in section
    assert "2.4500%" in section and "2.3000%" in section
    assert mod.YIELD_NO_STITCH_DISCLAIMER in section


def test_d5_u2_fx_tables_move_time_basis_to_bilateral_and_drop_index_col(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    header_11 = ("| 序列 | 报价方向 | 取价口径 | 基期点位 | 期末点位 | 原始报价变动率 "
                 "| 人民币升贬值 | 方向 | 升贬值公式 |")
    header_12 = "| 序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值 |"

    for label, snapshot in (
        ("flash", flash_snapshot(tmp_path / "f")[0]),
        ("official", official_snapshot(tmp_path / "o")[0]),
    ):
        written = rs_mod.write_report_snapshot(snapshot, tmp_path / label / "snap")
        md = mod.render_report(written.snapshot_dir).markdown
        assert header_11 in md, label
        assert md.count("|---|---|---|---|---|---|---|---|---|") == 1, label
        assert header_12 in md, label
        assert "时间基准" not in md, label
        cny_row = [line for line in md.splitlines() if line.startswith(f"| {USDCNY} |")]
        cnh_row = [line for line in md.splitlines() if line.startswith(f"| {USDCNH} |")]
        assert len(cny_row) == 1 and "16:30 CST closing" in cny_row[0], label
        assert len(cnh_row) == 1 and "17:00 HKT closing" in cnh_row[0], label
        assert cny_row[0].count("|") == 10, label
        index_row = [line for line in md.splitlines()
                     if line.startswith(f"| {CFETS} |")]
        assert len(index_row) == 1 and index_row[0].count("|") == 7, label
        assert "| — |" not in index_row[0], label
        checklist = mod.render_report(written.snapshot_dir).checklist
        assert set(checklist["metrics"]["fx"][USDCNY]) == {
            "base_value", "current_value", "level", "self_mom_pct",
            "official_mom_pct", "rmb_appreciation_pct", "mom_reconciliation_diff_pp"}


def test_d5_u3_external_policy_events_populates_checklist_metrics(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    pe = _pe()
    built, _, _ = official_snapshot(tmp_path, with_policy=False)
    manifest = policy_manifest()
    assert "policy_events" not in built.payload["sections"]
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")

    plain = mod.render_report(written.snapshot_dir)
    assert plain.policy_events_sha256 is None
    assert "policy_events" not in plain.checklist["metrics"]

    by_object = mod.render_report(written.snapshot_dir, policy_events=manifest)
    assert by_object.checklist["policy_events_sha256"] == manifest.manifest_sha256
    assert by_object.checklist["metrics"]["policy_events"] == {
        "manifest_sha256": manifest.manifest_sha256, "event_count": 2}

    on_disk = pe.write_policy_events_manifest(manifest, tmp_path / "pe")
    by_dir = mod.render_report(written.snapshot_dir,
                              policy_events=on_disk.manifest_dir)
    assert by_dir.checklist["metrics"]["policy_events"] == {
        "manifest_sha256": manifest.manifest_sha256, "event_count": 2}
    assert by_dir.render_sha256 == by_object.render_sha256

    empty = pe.build_policy_events_manifest(OCT, [])
    zero = mod.render_report(written.snapshot_dir, policy_events=empty)
    assert zero.checklist["metrics"]["policy_events"] == {
        "manifest_sha256": empty.manifest_sha256, "event_count": 0}


def test_d5_u4_verify_rejects_tampered_snapshot_generated_at(tmp_path):
    mod = _mod()
    built, _, _ = official_snapshot(tmp_path)
    snapshot_dir = _rs_mod().write_report_snapshot(
        built, tmp_path / "snap").snapshot_dir
    written = mod.write_rendered_report(mod.render_report(snapshot_dir), tmp_path / "out")

    def mutate(checklist, manifest):
        shifted = "2026-11-17T10:00:00+08:00"
        checklist["snapshot_generated_at"] = shifted
        manifest["snapshot_generated_at"] = shifted

    _rehash_render_dir(written.render_dir, mutate)
    assert mod.verify_rendered_report(written.render_dir).render_sha256
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir, snapshot_dir=snapshot_dir)
    assert exc.value.code == "RENDER_SNAPSHOT_MISMATCH"
    assert "snapshot_generated_at" in exc.value.message


def test_d5_u4_verify_rejects_checklist_policy_events_sha_mismatch(tmp_path):
    mod = _mod()
    built, manifest, _ = official_snapshot(tmp_path)
    snapshot_dir = _rs_mod().write_report_snapshot(
        built, tmp_path / "snap").snapshot_dir
    written = mod.write_rendered_report(mod.render_report(snapshot_dir), tmp_path / "out")

    def mutate(checklist, manifest):
        assert checklist["policy_events_sha256"] == manifest["policy_events_sha256"]
        checklist["policy_events_sha256"] = "0" * 64

    _rehash_render_dir(written.render_dir, mutate)
    with pytest.raises(mod.RenderError) as exc:
        mod.verify_rendered_report(written.render_dir)
    assert exc.value.code == "RENDER_MANIFEST_INVALID"
    assert "policy_events_sha256" in exc.value.message


def test_d5_s4_flat_bilateral_rate_eliminates_negative_zero(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    out = tmp_path / "flat"
    cal = rs.publish_calendar(out / "cal", [
        (rs.CNY_CAL, USDCNY, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNY_CAL, USDCNY, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
    ], batch_id="flat-cal")
    sep = rs.publish_fx(out / "sep", rid="flat-sep",
                        at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), rows=[
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.1000,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.1000,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
        (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), 100.00,
         "reported", None, None, 0.50)])
    octb = rs.publish_fx(out / "oct", rid="flat-oct",
                         at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8), rows=[
        (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.1000,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
        (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.100001,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
        (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 100.50,
         "reported", None, None, 0.50)])
    store = FxStore()
    store.load([cal, sep, octb])
    built = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=store,
        as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")
    rendered = mod.render_report(written.snapshot_dir)

    row = [line for line in rendered.markdown.splitlines()
           if line.startswith(f"| {USDCNY} |")][0]
    assert "| 0.00% | 0.00% | 平盘 |" in row
    assert "-0.00%" not in rendered.markdown
    assert "-0.00" not in rendered.markdown
    assert b"-0.0" not in rendered.checklist_bytes
    assert math.copysign(1.0, mod._zero(-0.0)) > 0
    assert mod._direction(-0.0) == "平盘"
    assert mod._fmt(-0.0, 2, sign=True, suffix="%") == "0.00%"


def test_d5_s4_yield_all_six_non_ok_states_and_base_missing_preserves_current(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()

    omitted = _official_with_yield(tmp_path / "omitted", None)
    assert omitted.snapshot_status == "ready"
    omitted_dir = rs_mod.write_report_snapshot(
        omitted, tmp_path / "omitted" / "snap").snapshot_dir
    md = mod.render_report(omitted_dir).markdown
    assert "YIELD_STORE_OMITTED" in md and mod.YIELD_NO_STITCH_DISCLAIMER in md

    cases = [
        ("calendar", dict(oct_calendar=False), "CALENDAR_UNCOVERED", True),
        ("missing", dict(oct_us="absent"), "OBSERVATION_MISSING", True),
        ("base_missing", dict(sep_us="absent"), "BASE_OBSERVATION_MISSING", True),
        ("withdrawn", dict(oct_us="withdrawn"), "OBSERVATION_WITHDRAWN", True),
        ("suppressed", dict(oct_us="suppressed"), "OBSERVATION_SUPPRESSED", True),
    ]
    for tag, kwargs, code, keep_current in cases:
        store = _yield_store_variant(tmp_path / tag, **kwargs)
        built = _official_with_yield(tmp_path / tag, store)
        assert built.snapshot_status == "ready", tag
        written = rs_mod.write_report_snapshot(built, tmp_path / tag / "snap")
        rendered = mod.render_report(written.snapshot_dir)
        md = rendered.markdown
        assert mod.YIELD_NO_STITCH_DISCLAIMER in md, tag
        start = md.index("### 4.1 中美 10Y 利差（仅共同观测日）")
        section = md[start:md.index("### 4.2 宏观基本面指标")]
        assert "**利差状态与原因**" in section, tag
        assert code in section, tag
        metrics = rendered.checklist["metrics"]["yield_spread"]
        if code == "BASE_OBSERVATION_MISSING":
            assert "2.4500%" in section and "2.3000%" in section, tag
            assert "+15.00 bp" in section, tag
            assert metrics["spread_bp"] == pytest.approx(15.0), tag
            assert metrics["spread_change_bp"] is None, tag
            assert "—（BASE_OBSERVATION_MISSING）" in section, tag
        elif code == "CALENDAR_UNCOVERED" or code == "OBSERVATION_MISSING":
            assert "—（当期不可用）" in section, tag
            assert metrics["spread_bp"] is None, tag
        elif code == "OBSERVATION_WITHDRAWN" or code == "OBSERVATION_SUPPRESSED":
            assert "—（当期不可用）" in section, tag
        assert keep_current is True


def test_d5_s4_safe_negative_net_bank_self_and_non_cny_units(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    from src.domains.rmb_fx.report_snapshot import SafeMetricSpec
    from src.domains.rmb_fx.safe_view import SafeStore

    specs = [
        SafeMetricSpec(key="fx_conversion_customer_cny", object_name=CONVERSION,
                       item="total", scope=rs.Scope.CUSTOMER, currency="CNY"),
        SafeMetricSpec(key="fx_conversion_bank_self_cny", object_name=CONVERSION,
                       item="total", scope=rs.Scope.BANK_SELF, currency="CNY"),
        SafeMetricSpec(key="fx_conversion_all_usd", object_name=CONVERSION,
                       item="total", scope=rs.Scope.ALL, currency="USD"),
    ]
    out = tmp_path / "safe5"
    batches = []
    plan_rows = [
        ("s5-sep-cust", SEP, rs.Scope.CUSTOMER, "CNY", 1200000.0, 1250000.0,
         datetime(2026, 9, 30, 18, 0, tzinfo=TZ8)),
        ("s5-oct-cust", OCT, rs.Scope.CUSTOMER, "CNY", 1450000.0, 1150000.0,
         datetime(2026, 10, 30, 18, 0, tzinfo=TZ8)),
        ("s5-sep-bank", SEP, rs.Scope.BANK_SELF, "CNY", 100000.0, 0.0,
         datetime(2026, 9, 30, 18, 5, tzinfo=TZ8)),
        ("s5-oct-bank", OCT, rs.Scope.BANK_SELF, "CNY", 0.0, 150000.0,
         datetime(2026, 10, 30, 18, 5, tzinfo=TZ8)),
        ("s5-sep-usd", SEP, rs.Scope.ALL, "USD", 200.0, 0.0,
         datetime(2026, 9, 30, 18, 10, tzinfo=TZ8)),
        ("s5-oct-usd", OCT, rs.Scope.ALL, "USD", 0.0, 500.0,
         datetime(2026, 10, 30, 18, 10, tzinfo=TZ8)),
    ]
    for rid, month, scope, currency, a, b, at in plan_rows:
        batches.append(rs.publish_safe(
            out / rid, rid=rid, at=at, object_name=CONVERSION,
            rows=[(month, "total", scope, currency, a, b, ObservationStatus.REPORTED)]))
    store = SafeStore()
    store.load(batches)
    built = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=rs.fx_fixture(tmp_path / "fx5"),
        safe_store=store, safe_specs=specs,
        as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    assert built.snapshot_status == "ready"
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap5")
    md = mod.render_report(written.snapshot_dir).markdown

    body_start = md.index("## 三、实际换汇（SAFE 结售汇）· 3.1 银行代客结售汇（主体）")
    body_end = md.index("### 3.2 全口径与银行自身结售汇")
    customer_section = md[body_start:body_end]
    contrast_section = md[body_end:]
    assert "fx_conversion_customer_cny" in customer_section
    assert "fx_conversion_bank_self_cny" not in customer_section
    assert "fx_conversion_all_usd" not in customer_section
    assert "fx_conversion_bank_self_cny" in contrast_section
    assert "fx_conversion_all_usd" in contrast_section

    assert "-1,500.00 亿元 (-150,000.00 mn)" in md
    assert "-2,500.00 亿元 (-250,000.00 mn)" in md
    assert "-500.00 USD mn" in md
    assert "-700.00 USD mn" in md
    usd_row = [line for line in md.splitlines()
               if "fx_conversion_all_usd" in line][0]
    assert "亿元" not in usd_row
    assert mod.SAFE_NON_ESTIMATION_DISCLAIMER in md


def test_d5_s4_provenance_dual_columns_both_non_empty(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    out = tmp_path / "prov"
    real_basis = "CFETS 2026 银行间外汇市场交易日历公告"
    cal_rows = [
        (rs.CNY_CAL, USDCNY, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNY_CAL, USDCNY, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 9, 29), True, rs.COV_START, rs.COV_END),
        (rs.CNH_CAL, USDCNH, date(2026, 10, 29), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 9, 30), True, rs.COV_START, rs.COV_END),
        (rs.CFETS_CAL, CFETS, date(2026, 10, 30), True, rs.COV_START, rs.COV_END),
    ]
    rows = [
        TradingCalendarEntry(calendar_version=cv, series_id=sid, calendar_date=d,
                             expected_value=exp,
                             basis=(real_basis if cv == rs.CNY_CAL else "official calendar"),
                             coverage_start=cs, coverage_end=ce)
        for (cv, sid, d, exp, cs, ce) in cal_rows
    ]
    cal = publish_parquet_batch(
        BatchSpec(batch_id="prov-cal", dataset="ref.trading_calendar",
                  object_name="ref.trading_calendar", schema_version="v1", rows=rows,
                  published_at=datetime(2026, 12, 10, 9, 0, tzinfo=TZ8)), out / "cal").path

    sep = rs.publish_fx(out / "sep", rid="prov-sep",
                        at=datetime(2026, 9, 30, 18, 0, tzinfo=TZ8), rows=[
        (USDCNY, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 30), 7.0500,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
        (USDCNH, SEP, InstrumentKind.BILATERAL_RATE, date(2026, 9, 29), 7.0600,
         "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
        (CFETS, SEP, InstrumentKind.INDEX_LEVEL, date(2026, 9, 30), 100.00,
         "reported", None, None, 0.50)])
    octb = rs.publish_fx(
        out / "oct", rid="prov-oct", at=datetime(2026, 10, 30, 18, 0, tzinfo=TZ8),
        url="https://www.chinamoney.com.cn/chinese/mkdatapfx/",
        raw_uri="https://www.chinamoney.com.cn/raw/fx-oct.xlsx",
        sha="9f2c" + "0" * 60, rows=[
            (USDCNY, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 30), 7.1200,
             "reported", QuoteDirection.CNY_PER_USD, rs.CNY_BASIS, None),
            (USDCNH, OCT, InstrumentKind.BILATERAL_RATE, date(2026, 10, 29), 7.1350,
             "reported", QuoteDirection.CNY_PER_USD, rs.CNH_BASIS, None),
            (CFETS, OCT, InstrumentKind.INDEX_LEVEL, date(2026, 10, 30), 100.50,
             "reported", None, None, 0.50)])
    store = FxStore()
    store.load([cal, sep, octb])
    built = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=store,
        as_of=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
    written = rs_mod.write_report_snapshot(built, tmp_path / "snap")
    provenance = built.payload["sections"]["fx"]["provenance"]
    assert provenance["verifiable_source"] and provenance["synthetic_fixture"]
    md = mod.render_report(written.snapshot_dir).markdown
    assert "⚠ 本期含合成夹具来源数据（synthetic_fixture）" in md
    assert "本期无可核验来源条目" not in md
    assert "本期无合成夹具条目" not in md
    assert "https://www.chinamoney.com.cn/chinese/mkdatapfx/" in md
    assert "file://fixture/" in md
    verifiable_block = md[md.index("**可核验来源（verifiable_source）**"):md.index(
        "**合成夹具（synthetic_fixture）**")]
    synthetic_block = md[md.index("**合成夹具（synthetic_fixture）**"):]
    assert "fx.usd_cny" in verifiable_block and "chinamoney" in verifiable_block
    assert "file://fixture/" not in verifiable_block
    assert "cfets.rmb_index" in synthetic_block


def test_d5_s4_verified_date_only_real_gate_boundary_2026_11_16(tmp_path):
    mod = _mod()
    rs_mod = _rs_mod()
    from src.domains.rmb_fx.gates import GateError
    from src.domains.rmb_fx.contracts import AvailabilityBasis, Release
    from src.domains.rmb_fx.safe_view import SafeStore

    def release(rid, available_at):
        return Release(
            release_id=rid, source_url=f"https://www.safe.gov.cn/{rid}",
            source_vintage=rid, source_timezone="Asia/Shanghai",
            availability_basis=AvailabilityBasis.VERIFIED_DATE_ONLY,
            available_at=available_at, fetched_at=datetime(2026, 11, 18, 9, 0, tzinfo=TZ8),
            raw_uri=f"https://www.safe.gov.cn/raw/{rid}.xlsx",
            raw_sha256="a" * 64, published_date=date(2026, 11, 16), published_at=None,
        )

    stores, batches, safe_batches = anchor_world(tmp_path)
    out = tmp_path / "w"

    wrong = release("vd-wrong", datetime(2026, 11, 16, 0, 0, tzinfo=TZ8))
    with pytest.raises(GateError) as exc:
        publish_parquet_batch(
            BatchSpec(batch_id="vd-wrong", dataset="core.release",
                      object_name="core.release", schema_version="v1", rows=[wrong],
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=TZ8)),
            out / "relroot")
    assert exc.value.code == "AVAILABLE_AT_MISMATCH"

    right_at = datetime(2026, 11, 17, 0, 0, tzinfo=TZ8)
    oct_batches = []
    for rid, object_name, scope, a, b in (
        ("vd-conv-oct", CONVERSION, rs.Scope.ALL, 1816200.0, 1446500.0),
        ("vd-conv-oct-cust", CONVERSION, rs.Scope.CUSTOMER, 1450000.0, 1150000.0),
        ("vd-cb-oct", CROSSBORDER, rs.Scope.CUSTOMER, 5133000.0, 4616000.0),
    ):
        rel = publish_parquet_batch(
            BatchSpec(batch_id=f"rel-{rid}", dataset="core.release",
                      object_name="core.release", schema_version="v1",
                      rows=[release(rid, right_at)],
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=TZ8)),
            out / "relroot").path
        if object_name == CONVERSION:
            from src.domains.rmb_fx.contracts import SafeFxConversionMonthly
            row = SafeFxConversionMonthly(
                period_month=OCT, item="total", scope=scope, currency="CNY",
                release_id=rid, settlement_mn=a, sale_mn=b,
                status=ObservationStatus.REPORTED,
                source_locator=f"sheet!{scope.value}")
        else:
            from src.domains.rmb_fx.contracts import SafeCrossborderMonthly
            row = SafeCrossborderMonthly(
                period_month=OCT, item="total", scope=scope, currency="CNY",
                release_id=rid, income_mn=a, expenditure_mn=b,
                status=ObservationStatus.REPORTED,
                source_locator=f"sheet!{scope.value}")
        oct_batches.append(publish_parquet_batch(
            BatchSpec(batch_id=f"obs-{rid}", dataset=object_name,
                      object_name=object_name, schema_version="v1", rows=[row],
                      published_at=datetime(2026, 12, 10, 9, 0, tzinfo=TZ8)),
            out / "relroot", release_batches=[rel]).path)

    sep_batches = [b for b in safe_batches if "sep" in Path(b).name]
    assert len(sep_batches) == 3
    safe_store = SafeStore()
    safe_store.load([*sep_batches, *oct_batches])

    before = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"], safe_store=safe_store,
        yield_store=stores["yield_store"], macro_store=stores["macro_store"],
        macro_series=macro_series, policy_events=policy_manifest(),
        as_of=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 18, 9, 0, tzinfo=TZ8))
    assert before.snapshot_status == "blocked"
    assert "SAFE_OBSERVATION_MISSING" in {b["code"] for b in before.blockers}
    blocked_dir = rs_mod.write_report_snapshot(
        before, tmp_path / "snap-before", allow_blocked=True).snapshot_dir
    with pytest.raises(mod.RenderError) as exc:
        mod.render_report(blocked_dir)
    assert exc.value.code == "RENDER_BLOCKED_SNAPSHOT"

    flash = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="flash", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"],
        as_of=datetime(2026, 11, 16, 18, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 18, 9, 0, tzinfo=TZ8))
    assert flash.snapshot_status == "ready"
    flash_dir = rs_mod.write_report_snapshot(flash, tmp_path / "snap-flash").snapshot_dir
    assert mod.render_report(flash_dir).report_kind == "flash"

    after = rs_mod.build_report_snapshot(
        report_month=OCT, report_kind="official", report_version=1,
        rules_version="rules-v1", fx_store=stores["fx_store"], safe_store=safe_store,
        yield_store=stores["yield_store"], macro_store=stores["macro_store"],
        macro_series=macro_series, policy_events=policy_manifest(),
        as_of=right_at, generated_at=datetime(2026, 11, 18, 9, 0, tzinfo=TZ8))
    assert after.snapshot_status == "ready" and after.blockers == ()
    after_dir = rs_mod.write_report_snapshot(after, tmp_path / "snap-after").snapshot_dir
    rendered = mod.render_report(after_dir)
    assert "截止时刻 (as_of)：2026-11-17T00:00:00+08:00" in rendered.markdown
    written = mod.write_rendered_report(rendered, tmp_path / "out")
    verified = mod.verify_rendered_report(written.render_dir, snapshot_dir=after_dir)
    assert verified.snapshot_manifest_sha256 == after.snapshot.manifest_sha256


# --------------------------------------------------------------------------- #
# D7b · 特例宏观子表渲染与 checklist 条件键
# --------------------------------------------------------------------------- #
def _d7b_render_special_store(tmp_path):
    out = tmp_path / "special_macro_render"
    rows = [
        ("us_fed_funds_upper", date(2025, 12, 18), date(2025, 12, 18), 4.50,
         date(2025, 12, 18), ObservationStatus.REPORTED),
        ("us_fed_funds_upper", date(2026, 9, 17), date(2026, 9, 17), 4.00,
         date(2026, 9, 17), ObservationStatus.REPORTED),
        ("us_fed_supp", date(2026, 9, 17), date(2026, 9, 17), None,
         date(2026, 9, 17), ObservationStatus.SUPPRESSED),
    ]
    store = ViewStore()
    store.load([rs.publish_macro(out, rid="d7b-special", at=datetime(2026, 10, 31, 18, 0, tzinfo=TZ8),
                                 rows=rows)])
    return store


def _d7b_render_step_snapshot(tmp_path):
    rsmod = rs._mod()
    rd = _mod()
    store = _d7b_render_special_store(tmp_path)
    stores = rs.world(tmp_path / "w", macro=store)
    built = rs.build(rsmod, stores, macro_step_rate_series=("us_fed_funds_upper", "us_fed_supp"))
    written = rsmod.write_report_snapshot(built, tmp_path / "snap")
    rendered = rd.render_report(written.snapshot_dir)
    return built, written, rendered, rd


def test_d7b_renderer_default_snapshot_byte_identical_and_no_special_metric_keys(tmp_path):
    rd = _mod()
    rsmod = rs._mod()
    stores = rs.world(tmp_path / "w", macro=rs.macro_fixture(tmp_path / "w"))
    built = rs.build(rsmod, stores, macro_series=("cn_cpi_yoy",))
    r1 = rd.render_report(rsmod.write_report_snapshot(built, tmp_path / "s1").snapshot_dir)
    built2 = rs.build(rsmod, stores, macro_series=("cn_cpi_yoy",),
                      macro_step_rate_series=(), macro_combined_jan_feb_series=())
    r2 = rd.render_report(rsmod.write_report_snapshot(built2, tmp_path / "s2").snapshot_dir)
    assert r1.markdown_bytes == r2.markdown_bytes
    assert r1.checklist_bytes == r2.checklist_bytes
    assert "macro_step_rates" not in r1.checklist["metrics"]
    assert "macro_jan_feb_combined" not in r1.checklist["metrics"]
    assert "政策利率阶梯" not in r1.markdown and "1–2 月合并累计指标" not in r1.markdown


def test_d7b_renderer_official_step_rates_subtable_and_checklist_metrics(tmp_path):
    built, written, rendered, rd = _d7b_render_step_snapshot(tmp_path)
    md = rendered.markdown
    assert "#### 政策利率阶梯（E 频，按生效日）" in md
    assert "us_fed_funds_upper" in md and "2026-09-17" in md and "4.00" in md
    assert "**源端屏蔽**（不回退更早生效日）" in md
    metrics = rendered.checklist["metrics"]["macro_step_rates"]
    assert metrics["us_fed_funds_upper"]["value"] == pytest.approx(4.0)
    assert metrics["us_fed_funds_upper"]["effective_date"] == "2026-09-17"
    assert metrics["us_fed_supp"]["state"] == "suppressed"
    out = rd.write_rendered_report(rendered, tmp_path / "render")
    verified = rd.verify_rendered_report(out.render_dir, snapshot_dir=written.snapshot_dir)
    assert verified.checklist["metrics"]["macro_step_rates"]["us_fed_funds_upper"]["value"] == pytest.approx(4.0)


def test_d7b_renderer_official_feb_jan_feb_combined_subtable_and_checklist_metrics(tmp_path):
    rd = _mod()
    sections = {"macro": {
        "status": "advisory", "series_ids": [], "items": {},
        "step_rates": {"series_ids": ["us_fed_funds_upper"], "items": {
            "us_fed_funds_upper": {"series_id": "us_fed_funds_upper", "state": "value",
                                   "value": -0.0, "effective_date": "2025-12-18",
                                   "release_id": "r1", "available_at": "2025-12-18T18:00:00+08:00"}}},
        "jan_feb_combined": {"series_ids": ["cn_industrial_output_ytd_yoy"], "items": {
            "cn_industrial_output_ytd_yoy": {
                "series_id": "cn_industrial_output_ytd_yoy", "state": "value", "value": 6.2,
                "period_label": "1–2 月", "is_combined_period": True,
                "period_start": "2026-01-01", "period_end": "2026-02-28",
                "release_id": "r2", "available_at": "2026-02-28T18:00:00+08:00"}}},
    }}
    summary = {"macro": {}}
    md = "\n".join(rd._macro_lines(sections, summary, "### 4.2 宏观基本面指标"))
    assert "#### 1–2 月合并累计指标" in md
    assert "1–2 月" in md and "2026-01-01 ~ 2026-02-28" in md
    assert rd.COMBINED_PERIOD_DISCLAIMER in md
    assert "政策利率阶梯" in md and "0.00" in md and "-0.00" not in md
    metrics = rd._metrics_block({"sections": sections}, summary)
    assert metrics["macro_jan_feb_combined"]["cn_industrial_output_ytd_yoy"]["value"] == pytest.approx(6.2)
    assert metrics["macro_step_rates"]["us_fed_funds_upper"]["value"] == 0.0
    assert str(metrics["macro_step_rates"]["us_fed_funds_upper"]["value"]) == "0.0"


def test_d7b_renderer_correction_notice_on_special_macro_official_omits_data_tables(tmp_path):
    rsmod = rs._mod()
    rd = _mod()
    built, written, _, _ = _d7b_render_step_snapshot(tmp_path)
    notice = rsmod.build_correction_notice(
        target_snapshot_dir=written.snapshot_dir,
        target_manifest_sha256=written.manifest_sha256,
        report_version=1, rules_version="rules-v1",
        reason_code="DATA_WITHDRAWN", reason_detail="上游撤回后发布不可变更正通告",
        affected_sections=["macro"], as_of=datetime(2026, 11, 3, 9, 0, tzinfo=TZ8),
        generated_at=datetime(2026, 11, 3, 9, 30, tzinfo=TZ8))
    wnotice = rsmod.write_report_snapshot(notice, tmp_path / "snap")
    rendered = rd.render_report(wnotice.snapshot_dir, target_snapshot_dir=written.snapshot_dir)
    assert "政策利率阶梯" not in rendered.markdown
    assert "#### 1–2 月合并累计指标" not in rendered.markdown
    assert "macro_step_rates" not in rendered.checklist["metrics"]
    assert "macro_jan_feb_combined" not in rendered.checklist["metrics"]
    out = rd.write_rendered_report(rendered, tmp_path / "render_notice")
    rd.verify_rendered_report(out.render_dir, snapshot_dir=wnotice.snapshot_dir,
                              target_snapshot_dir=written.snapshot_dir)
    assert (written.snapshot_dir / "snapshot.json").read_bytes() == built.payload_bytes
