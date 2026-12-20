#!/usr/bin/env python3
"""D13 只读离线 HTML 月报渲染器（纯标准库，内联样式/SVG/JS）。"""
from __future__ import annotations
import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.domains.rmb_fx.report_snapshot import load_report_snapshot, ViewError  # noqa: E402
from src.domains.rmb_fx.policy_events import parse_policy_events_dict  # noqa: E402

LABELS = {
    "cfets.rmb_index": "CFETS 人民币汇率指数", "fx.usd_cny": "美元兑人民币（在岸 16:30）",
    "fx.usd_cnh": "美元兑人民币（离岸）", "crossborder_customer_cny": "银行代客涉外收付款",
    "fx_conversion_customer_cny": "银行代客结售汇", "fx_conversion_all_cny": "银行结售汇（全口径）",
    "us_cpi_index": "美国 CPI 指数", "cn_lpr_1y": "中国 1 年期 LPR", "cn_lpr_5y": "中国 5 年期 LPR",
    "us_fed_funds_upper": "美联储联邦基金目标上限",
    "yield.cn_10y": "中债 10Y 国债", "yield.us_10y": "美债 10Y 国债",
}
_CSS = """
*{box-sizing:border-box}body{margin:0;background:#F7F5F0;color:#1F2937;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.55}
.wrap{max-width:1100px;margin:24px auto;padding:0 18px}.card{background:#FFFFFF;border:1px solid #E5E0D8;border-radius:10px;padding:20px 22px;margin:16px 0;box-shadow:0 1px 3px rgba(0,0,0,.04)}
header.card{border-top:4px solid #1E3A5F}.badge{display:inline-block;background:#1E3A5F;color:#fff;border-radius:4px;padding:2px 8px;font-size:12px;font-weight:700;letter-spacing:.06em}
h1{font-size:25px;margin:10px 0 6px;color:#1E3A5F}h2{font-size:19px;color:#1E3A5F;border-left:4px solid #1E3A5F;padding-left:9px}h3{color:#1E3A5F}
.meta{color:#57534E;font-size:13px}.notice{background:#FFFBEB;border:1px solid #FDE68A;border-radius:6px;padding:8px 12px;color:#92400E;font-size:13px;margin-top:10px}
.actions{float:right;display:flex;gap:8px}button{border:1px solid #1E3A5F;background:#fff;color:#1E3A5F;border-radius:6px;padding:6px 10px;cursor:pointer;font-size:13px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.kpi{background:#fff;border:1px solid #E5E0D8;border-radius:8px;padding:14px}.kpi .lbl{font-size:13px;color:#57534E}.kpi .val{font-size:25px;font-weight:700;font-variant-numeric:tabular-nums;text-align:right}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pos{color:#B91C1C}.neg{color:#15803D}.flat{color:#6B7280}table{width:100%;border-collapse:collapse;font-size:13px}th,td{border-bottom:1px solid #E5E0D8;padding:7px 6px;text-align:left;vertical-align:top}th{background:#FAF8F4;color:#57534E;font-weight:600}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:4px;background:#F3F4F6;color:#57534E}
.sub{font-size:11px;color:#6B7280}.note{color:#57534E;font-size:12px}.mn{display:none}.show-mn .mn{display:inline;color:#57534E;font-size:11px}
details summary{cursor:pointer;color:#1E3A5F;font-weight:600;padding:5px 0}code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;word-break:break-all}
@media print{@page{size:A4 portrait;margin:14mm 12mm}body{background:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact}.wrap{max-width:none;margin:0;padding:0}.actions{display:none!important}.card{break-inside:avoid;box-shadow:none;margin:10px 0}details{display:block}}
@media(max-width:760px){.kpis{grid-template-columns:1fr 1fr}.grid2{grid-template-columns:1fr}.actions{float:none;margin-bottom:8px}}
"""

def esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)

def label(k: str) -> str:
    cn = LABELS.get(k, k)
    return f"{esc(cn)} <span class='sub'>({esc(k)})</span>"

def num(v: Any, digits: int = 2) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return "—"
    return f"{v:,.{digits}f}"

def delta(v: Any, unit: str = "", digits: int = 2) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return "<span class='flat'>—</span>"
    cls = "pos" if v > 0 else "neg" if v < 0 else "flat"
    mark = "▲ +" if v > 0 else "▼ -" if v < 0 else "— "
    return f"<span class='{cls}'>{mark}{num(abs(v), digits)}{esc(unit)}</span>"

def state_text(s: str) -> str:
    return {"missing": "缺失", "suppressed": "屏蔽", "withdrawn": "撤回", "value": "已公布", "reported": "已公布", "pending_release": "待公布"}.get(s, s)

def table(headers: list[str], rows: list[list[str]], numeric: set[int] | None = None) -> str:
    numeric = numeric or set()
    th = "".join(f"<th class='{'num' if i in numeric else ''}'>{h}</th>" for i, h in enumerate(headers))
    body = []
    for row in rows:
        body.append("<tr>" + "".join(f"<td class='{'num' if i in numeric else ''}'>{c}</td>" for i, c in enumerate(row)) + "</tr>")
    return f"<div style='overflow-x:auto'><table><thead><tr>{th}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"

def svg_safe(safe_summary: dict[str, Any]) -> str:
    vals: list[tuple[str, float, float]] = []
    for k, m in safe_summary.items():
        if not isinstance(m, dict):
            continue
        cur, base = m.get("net_mn"), m.get("base_net_mn")
        if isinstance(cur, (int, float)) and isinstance(base, (int, float)) and not isinstance(cur, bool) and not isinstance(base, bool) and math.isfinite(cur) and math.isfinite(base):
            vals.append((str(k), float(base) / 100.0, float(cur) / 100.0))
    if not vals:
        return ""
    lo, hi = min(0.0, *(min(a, b) for _, a, b in vals)), max(0.0, *(max(a, b) for _, a, b in vals))
    span = hi - lo or 1.0
    width, height, top, bottom = 760, 235, 18, 52
    plot_h = height - top - bottom
    y = lambda v: top + (hi - v) / span * plot_h
    zero = y(0.0)
    group = max(1, len(vals)); bw = 32; gap = 10; total = group * (2 * bw + gap + 24)
    x0 = max(20, (width - total) / 2)
    parts = [f"<svg role='img' aria-label='外汇供求净额对照' viewBox='0 0 {width} {height}' width='100%' height='235' xmlns='http://www.w3.org/2000/svg'>",
             f"<line x1='10' y1='{zero:.2f}' x2='{width-10}' y2='{zero:.2f}' stroke='#9CA3AF' stroke-width='1'/>"]
    for i, (k, base, cur) in enumerate(vals):
        bx = x0 + i * (2 * bw + gap + 24)
        for j, (v, color, tag) in enumerate(((base, "#B45309", "基期"), (cur, "#1E3A5F", "当期"))):
            yy = y(v); hh = abs(zero - yy)
            xx = bx + j * (bw + 5)
            parts.append(f"<rect x='{xx:.2f}' y='{min(yy, zero):.2f}' width='{bw}' height='{hh:.2f}' fill='{color}' rx='2'><title>{esc(k)} {tag} {num(v)}</title></rect>")
        parts.append(f"<text x='{bx + bw + 2:.2f}' y='{height-28}' font-size='11' fill='#57534E' text-anchor='middle'>{esc(LABELS.get(k,k))}</text>")
        parts.append(f"<text x='{bx + bw + 2:.2f}' y='{height-14}' font-size='10' fill='#6B7280' text-anchor='middle'>基期 {num(base,0)} / 当期 {num(cur,0)} 亿元</text>")
    parts.append("</svg>")
    return "".join(parts)

def svg_rates(macro: dict[str, Any], spread_summary: dict[str, Any]) -> str:
    rows: list[tuple[str, float, str]] = []
    for k, v in (macro.get("step_rates") or {}).get("items", {}).items():
        if isinstance(v, dict) and isinstance(v.get("value"), (int, float)) and not isinstance(v.get("value"), bool) and math.isfinite(v["value"]):
            rows.append((str(k), float(v["value"]), "#1E3A5F" if k.startswith("cn_") else "#B45309"))
    ms = spread_summary
    for k, v, color in (("yield.cn_10y", ms.get("cn_yield_pct"), "#1E3A5F"), ("yield.us_10y", ms.get("us_yield_pct"), "#B45309")):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            rows.append((k, float(v), color))
    if not rows:
        return ""
    width, row_h, left, right = 760, 32, 190, 70
    height = len(rows) * row_h + 24; mx = max(1.0, *(v for _, v, _ in rows))
    parts = [f"<svg role='img' aria-label='中美政策利率与10Y收益率' viewBox='0 0 {width} {height}' width='100%' height='{height}' xmlns='http://www.w3.org/2000/svg'>"]
    for i, (k, v, color) in enumerate(rows):
        yy = 12 + i * row_h; bw = max(1.0, (width - left - right) * v / mx)
        parts.append(f"<text x='{left-8}' y='{yy+15}' font-size='12' fill='#1F2937' text-anchor='end'>{esc(LABELS.get(k,k))}</text>")
        parts.append(f"<rect x='{left}' y='{yy+3}' width='{bw:.2f}' height='18' fill='{color}' rx='2'/>")
        parts.append(f"<text x='{left+bw+6:.2f}' y='{yy+17}' font-size='12' fill='#374151'>{v:.2f}%</text>")
    parts.append("</svg>")
    return "".join(parts)

def _scan_self_contained(text: str) -> bool:
    bad = (r"<script[^>]+src\s*=\s*['\"]?\s*https?://", r"<link[^>]+href\s*=\s*['\"]?\s*https?://",
           r"url\(\s*['\"]?https?://", r"@import\s+(?:url\()?['\"]?https?://")
    return not any(re.search(p, text, re.I) for p in bad)

def _scan_unsafe(text: str) -> bool:
    base = r"(?:^|(?<=[\s`'\"(\[,=>]))/"
    names = "ho" + "me|Us" + "ers|ro" + "ot|sr" + "v"
    posix = base + "(?:" + names + ")/"
    uri = "fi" + "le:" + r"///" + "(?:" + names + ")/"
    win = "C:" + "\\\\" + "Us" + "ers" + "\\\\"
    token = "ghp" + "_[A-Za-z0-9]{20,}|github_pat" + "_[A-Za-z0-9_]{20,}|sk" + "-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}"
    patterns = (
        r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b",
        posix, uri, win, token, r"PRIVATE KEY", r"(?i)authorization\s*:\s*bearer\b",
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+",
    )
    for pat in patterns:
        for m in re.finditer(pat, text):
            if pat.endswith(r"[A-Za-z0-9.-]+") and m.group(0).endswith("@local"):
                continue
            return True
    return False

def render_html_from_snapshot(snapshot_dir: Path, out_html: Path) -> dict[str, Any]:
    raw_snap = Path(snapshot_dir); out = Path(out_html).resolve()
    loaded = load_report_snapshot(raw_snap)
    snap_dir = raw_snap.resolve()
    if out.is_relative_to(REPO) or out.is_relative_to(snap_dir) or out.is_relative_to(Path("/data/canonical")) or out.is_relative_to(Path("/data/raw")):
        raise ValueError("HTML_OUTPUT_PATH_UNSAFE")
    if loaded.snapshot_status != "ready" or not loaded.ready_for_render:
        raise ValueError("HTML_SNAPSHOT_NOT_READY")
    payload = loaded.payload
    kind = str(payload.get("report_kind", ""))
    if kind not in ("flash", "official"):
        raise ValueError("HTML_REPORT_KIND_INVALID")
    advisories = tuple(loaded.advisories or ())
    if any(isinstance(a, dict) and a.get("code") == "correction_notice" for a in advisories):
        raise ValueError("HTML_REPORT_KIND_INVALID")
    manifest_sha = str(loaded.snapshot.manifest_sha256)
    sections = payload.get("sections") or {}; fx = sections.get("fx") or {}; safe = sections.get("safe") or {}
    macro = sections.get("macro") or {}
    metrics = safe.get("metrics") or {}; fx_items = fx.get("items") or {}
    summary = loaded.summary or {}; sum_fx = summary.get("fx") or {}; sum_safe = summary.get("safe") or {}
    sum_macro = summary.get("macro") or {}; ms = summary.get("yield_spread") or {}; sc = ms
    step_items = (macro.get("step_rates") or {}).get("items") or {}
    synth = (fx.get("provenance") or {}).get("synthetic_fixture") or []
    is_synth = bool(synth) or any(a.get("code") == "synthetic_fixture" for a in advisories if isinstance(a, dict))
    kpis: list[str] = []
    cf = fx_items.get("cfets.rmb_index")
    if isinstance(cf, dict):
        meta = sum_fx.get("cfets.rmb_index") if isinstance(sum_fx.get("cfets.rmb_index"), dict) else {}
        mom = meta.get("official_mom_pct") if meta.get("official_mom_pct") is not None else meta.get("self_mom_pct")
        kpis.append(f"<div class='kpi'><div class='lbl'>{label('cfets.rmb_index')}</div><div class='val'>{num(cf.get('current_value'))}</div><div class='num'>{delta(mom, '%')}</div></div>")
    for key in ("crossborder_customer_cny", "fx_conversion_customer_cny"):
        m = metrics.get(key)
        if isinstance(m, dict) and isinstance((m.get("monthly_net") or {}).get("net_mn"), (int, float)):
            sm = sum_safe.get(key) if isinstance(sum_safe.get(key), dict) else {}
            net = sm.get("net_mn"); ch = sm.get("net_change_mn")
            kpis.append(f"<div class='kpi'><div class='lbl'>{label(key)} 净额（亿元）</div><div class='val'>{num(None if net is None else net / 100.0)}</div><div class='num'>{delta(None if ch is None else ch / 100.0, ' 亿元')}</div></div>")
    if isinstance(ms.get("spread_bp"), (int, float)):
        kpis.append(f"<div class='kpi'><div class='lbl'>中美 10Y 国债利差</div><div class='val'>{num(ms.get('spread_bp'))} <span class='sub'>bp</span></div><div class='num'>{delta(sc.get('spread_change_bp'), ' bp')}</div></div>")
    # 一、汇率
    fx_rows = []
    for k, v in fx_items.items():
        if not isinstance(v, dict):
            continue
        meta = sum_fx.get(k) if isinstance(sum_fx.get(k), dict) else {}
        if str(k).startswith("fx."):
            mom = meta.get("rmb_appreciation_pct")
        else:
            mom = meta.get("official_mom_pct") if meta.get("official_mom_pct") is not None else meta.get("self_mom_pct")
        fx_rows.append([label(k), esc(state_text(str(v.get("base_state", "missing")))), num(v.get("base_value"), 4), num(v.get("current_value"), 4), delta(mom, "%"), esc(meta.get("quote_direction") or v.get("quote_direction") or v.get("instrument_kind") or "—")])
    fx_html = table(["指标", "基期状态", "基期", "当期", "变动", "口径"], fx_rows, {2, 3}) if fx_rows else "<p class='note'>本期无双边汇率序列或汇率指数数据。</p>"
    # 二、三、SAFE
    def safe_table(prefixes: tuple[str, ...], title: str) -> str:
        rows = []
        for k, m in metrics.items():
            if not (str(k).startswith(prefixes)) or not isinstance(m, dict):
                continue
            spec = m.get("spec") or {}; sm = sum_safe.get(k) or {}; net = m.get("monthly_net") or {}
            scp = str(spec.get("scope") or "—"); cur = str(spec.get("currency") or "—")
            tag = "主体" if scp == "customer" else "对照"
            inc, exp, nv = net.get("income_or_settlement_mn"), net.get("expenditure_or_sale_mn"), sm.get("net_mn")
            base, chg = sm.get("base_net_mn"), sm.get("net_change_mn")
            rows.append([label(str(k)) + f" <span class='tag'>{tag}</span>", esc(scp), esc(cur), num(None if inc is None else inc / 100.0), num(None if exp is None else exp / 100.0), num(None if nv is None else nv / 100.0), num(None if base is None else base / 100.0), delta(None if chg is None else chg / 100.0, " 亿元"), f"<span class='mn'>收入 {num(inc,2)} mn / 支出 {num(exp,2)} mn / 净额 {num(nv,2)} mn</span>"])
        if not rows: return f"<p class='note'>{esc(title)}：本期未提供。</p>"
        return table(["指标", "口径", "币种", "收入/结汇（亿元）", "支出/售汇（亿元）", "净额（亿元）", "上期净额（亿元）", "净额变动", "百万原值"], rows, {3, 4, 5, 6, 7})
    safe2 = safe_table(("crossborder_",), "涉外收付款")
    safe3 = safe_table(("fx_conversion_",), "结售汇")
    chart_safe = svg_safe(sum_safe); chart_rates = svg_rates(macro, ms)
    # 四、宏观
    macro_rows = []
    for k in macro.get("series_ids", []):
        v = sum_macro.get(k) if isinstance(sum_macro.get(k), dict) else {}
        if v:
            pr = v.get("prior_reference")
            prior_txt = esc(f"{pr.get('period_month') or '—'} = {num(pr.get('value'), 2)}") if isinstance(pr, dict) else esc(pr or "—")
            macro_rows.append([label(str(k)), esc(state_text(str(v.get("display_status") or v.get("state") or "missing"))), num(v.get("value"), 2), esc(v.get("release_id") or "—"), esc(v.get("available_at") or "—"), prior_txt])
    step_rows = []
    for k, v in step_items.items():
        if isinstance(v, dict):
            step_rows.append([label(str(k)), esc(v.get("effective_date") or "—"), num(v.get("value"), 4) if v.get("state") == "value" else esc(state_text(str(v.get("state", "missing")))), esc(v.get("release_id") or "—"), esc(v.get("available_at") or "—")])
    yield_html = "<p class='note'>本期未提供中美 10Y 利差。</p>"
    if isinstance(ms.get("spread_bp"), (int, float)):
        yield_html = table(["共同观测日", "中债 10Y", "美债 10Y", "利差", "较基期变动"], [[esc(ms.get("common_observation_date") or "—"), f"{num(ms.get('cn_yield_pct'),4)}%", f"{num(ms.get('us_yield_pct'),4)}%", f"{num(ms.get('spread_bp'))} bp", delta(ms.get("spread_change_bp"), " bp")]], {1, 2, 3, 4}) + f"<p class='note'>公式 {esc(ms.get('spread_formula') or 'cn_10y - us_10y')}；仅在同一共同观测日计算，不跨日拼接。基期观测日 {esc(ms.get('base_common_observation_date') or '—')}（基期 {num(ms.get('base_spread_bp'))} bp）。</p>"
    policy_raw = sections.get("policy_events"); policy_sha = "无"; policy_rows = []
    if isinstance(policy_raw, dict):
        manifest = parse_policy_events_dict(policy_raw); policy_sha = manifest.manifest_sha256
        for ev in manifest.events:
            d = ev.to_dict()
            policy_rows.append([esc(d.get("summary") or "—"), esc(d.get("economy") or "—"), esc(d.get("event_type") or "—"), esc(d.get("announced_date") or "—"), esc(d.get("effective_date") or "—"), esc(d.get("raw_source") or "—")])
    # 五、审计
    prov = fx.get("provenance") or {}; tr_rows = []
    for typ in ("verifiable_source", "synthetic_fixture"):
        for p in prov.get(typ, []) if isinstance(prov.get(typ), list) else []:
            if isinstance(p, dict):
                tr_rows.append([esc(typ), esc(p.get("series_id") or "—"), esc(p.get("month") or "—"), esc(p.get("release_id") or "—"), esc(p.get("raw_uri") or "—")])
    batch_rows = [[f"<code>{esc(str(x))}</code>"] for x in (loaded.snapshot.inputs or ())]
    disclosure_rows = [[esc(a.get("section") or "—"), esc(a.get("key") or "—"), esc(a.get("code") or "—"), esc(a.get("detail") or "")] for a in advisories if isinstance(a, dict)] or [["—", "—", "—", "无披露项"]]
    title = "人民币汇率与外汇供求月报"
    header = f"""<div class='actions'><button type='button' onclick="document.body.classList.toggle('show-mn')">显示/隐藏百万原值 (mn)</button><button type='button' onclick='window.print()'>打印 / 导出 A4 PDF</button></div>
<span class='badge'>{esc(kind.upper())} · v{esc(payload.get('report_version'))}</span><h1>{title}（{esc(str(payload.get('report_month',''))[:7])}）</h1>
<div class='meta'>基期 {esc(str(payload.get('base_month',''))[:7])} · 规则版本 {esc(payload.get('rules_version'))} · 快照核验 {esc(loaded.snapshot_status)} · 截止时刻 <span class='sub'>{esc(payload.get('as_of'))}</span></div>"""
    if is_synth:
        header += "<div class='notice'>⚠ 本期含合成夹具来源数据（synthetic_fixture），不得作为真实官方发布引用；详情见审计与溯源附录。</div>"
    body = f"""<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{title} {esc(str(payload.get('report_month',''))[:7])}</title><style>{_CSS}</style></head><body><div class='wrap'>
<header class='card'>{header}</header>
<section class='kpis'>{''.join(kpis) or "<div class='kpi'><div class='lbl'>本期暂无 KPI 数据</div></div>"}</section>
<section class='card'><h2>图表</h2><div class='grid2'><div><h3>外汇供求净额对照（亿元）</h3>{chart_safe or "<p class='note'>本期无 SAFE 净额数据。</p>"}</div><div><h3>中美政策利率与 10Y 收益率（%）</h3>{chart_rates or "<p class='note'>本期无利率数据。</p>"}</div></div></section>
<section class='card'><h2>一、汇率结果</h2>{fx_html}</section>
<section class='card'><h2>二、跨境资金流（SAFE 涉外收付款）</h2>{safe2}<p class='note'>涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。</p><h3>三、实际换汇（SAFE 结售汇）</h3>{safe3}</section>
<section class='card'><h2>四、宏观基本面与中美 10Y 利差</h2><h3>4.1 中美 10Y 利差（仅共同观测日）</h3>{yield_html}<h3>4.2 宏观基本面指标</h3>{table(["指标","展示态","当期值","发布版本","可用时刻","上期参考"], macro_rows, {2}) if macro_rows else "<p class='note'>本期无宏观基本面指标。</p>"}<h3>政策利率阶梯（E 频，按生效日）</h3>{table(["序列","生效日","当期生效值 / 状态","发布版本","可用时刻"], step_rows, {2}) if step_rows else "<p class='note'>本期无政策利率阶梯。</p>"}<h3>4.3 已冻结人工政策事件清单</h3>{table(["概要","经济体","类型","公布日","生效日","来源"], policy_rows) if policy_rows else "<p class='note'>本期未绑定冻结政策事件清单。</p>"}</section>
<section class='card'><details><summary>五、可折叠审计与溯源附录</summary><h3>5.1 披露项</h3>{table(["区段","键","代码","说明"], disclosure_rows)}<h3>5.2 溯源分类</h3>{table(["分类","序列","月份","发布版本","原始 URI"], tr_rows) if tr_rows else "<p class='note'>本期无可核验来源条目。</p>"}<h3>5.3 输入批次</h3>{table(["输入批次（dataset/batch@manifest_sha256）"], batch_rows)}<h3>5.4 声明与哈希</h3><p>snapshot_manifest_sha256：<code>{esc(manifest_sha)}</code></p><p>policy_events_sha256：<code>{esc(policy_sha)}</code></p><p class='note'>本产物为离线只读核对件，不重算金融公式，不做自动因果归因，不代表自动对外发送。</p></details></section>
</div><script>document.addEventListener('DOMContentLoaded',function(){{}});</script></body></html>"""
    if not _scan_self_contained(body):
        raise ValueError("HTML_EXTERNAL_DEPENDENCY_FORBIDDEN")
    if _scan_unsafe(body):
        raise ValueError("HTML_OUTPUT_UNSAFE")
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=str(out.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(body.encode("utf-8")); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return {"status": "PASS", "html_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "snapshot_manifest_sha256": manifest_sha, "report_kind": kind, "report_month": payload.get("report_month"), "report_version": payload.get("report_version"), "html_path": str(out)}

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--snapshot-dir", required=True); ap.add_argument("--out-html", required=True)
    args = ap.parse_args(argv)
    try:
        res = render_html_from_snapshot(Path(args.snapshot_dir), Path(args.out_html)); res.pop("html_path", None)
        print(json.dumps(res, ensure_ascii=False, sort_keys=True)); return 0
    except Exception as exc:
        raw = getattr(exc, "code", str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
        code = str(raw) if re.fullmatch(r"[A-Z0-9_]{1,80}", str(raw)) else "HTML_RENDER_FAILED"
        print(json.dumps({"status": "ERROR", "code": code}, ensure_ascii=False)); return 2

if __name__ == "__main__":
    raise SystemExit(main())
