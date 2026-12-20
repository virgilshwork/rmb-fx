# Task D13 — 券商研报级离线 HTML 月报渲染器（只读呈现层）

- **任务 ID**：`20261220-rmb-fx-html-report-renderer`
- **基线分支**：`main`（PR #31 合并后最新 commit `3ea07067`）
- **开发分支**：`feat/rmb-fx-d13-html-report-renderer`
- **架构红线**：
  1. **零核心改动**：**严禁修改** `src/domains/rmb_fx/` 下任何模块（20 个核心模块逐字节不变），**严禁修改** `requirements.txt`（纯 Python 标准库实现，零新增依赖）；
  2. **零验真破坏**：原版 `rendered/report.render/<kind>/<month>/vN/` 目录（`report.md`、`checklist.json`、`render_manifest.json`）逐字节保持不变，绝不向 `render_dir` 或 `snapshot_dir` 写入额外文件，确保 `verify_rendered_report` 永久通过；
  3. **只读呈现、绝不重算**：仅通过 `report_snapshot.load_report_snapshot(snapshot_dir)` 只读读取已验真的冻结快照（拒绝 `snapshot_status != "ready"` 或损坏快照），不重算任何金融公式、不编造因果归因；
  4. **100% 离线自包含**：产出的 `report.html` 禁止任何外网 `<script src="http...">`、`<link href="http...">`、外部字体或 CDN，采用纯内联 CSS + 内嵌 SVG + 极简内联 JS，离线双击打开、微信/邮件转发与打印 A4 PDF 效果一致；
  5. **安全与脱敏**：全部动态字段必须经 `html.escape(..., quote=True)` 转义；输出路径禁止指向仓库目录、`/data/canonical`、`/data/raw`、`snapshot_dir` 或 `render_dir`；输出内容经自包含脱敏扫描且禁止将真实月报或原始数据提交进仓库。

---

## 一、视觉与交互规格（按用户确认的 3 项偏好）

1. **配色与主题**：
   - **纯白卡片 + 浅米灰纸质研报风**：画布背景 `#F7F5F0`、卡片 `#FFFFFF`、细边框 `#E5E0D8`、藏青主色 `#1E3A5F`、正文炭黑 `#1F2937`、次级暖灰 `#57534E`；
   - **国内金融「红涨绿跌」**：正向变动用砖红 `#B91C1C`（`▲`），负向变动用森林绿 `#15803D`（`▼`），平盘/缺失用中性灰 `#6B7280`；
   - 数字列统一右对齐且启用 `font-variant-numeric: tabular-nums`；
   - 完整 `@media print` 样式（`@page { size: A4 portrait; margin: 14mm 12mm; }`，打印自动隐藏操作按钮、避免卡片跨页截断）。
2. **业务指标中文映射（保留原始键名作小号副标）**：
   - `cfets.rmb_index` → `CFETS 人民币汇率指数`
   - `fx.usd_cny` → `美元兑人民币（在岸 16:30）`
   - `fx.usd_cnh` → `美元兑人民币（离岸）`
   - `crossborder_customer_cny` → `银行代客涉外收付款`
   - `fx_conversion_customer_cny` → `银行代客结售汇`
   - `fx_conversion_all_cny` → `银行结售汇（全口径）`
   - `us_cpi_index` → `美国 CPI 指数`
   - `cn_lpr_1y` → `中国 1 年期 LPR`
   - `cn_lpr_5y` → `中国 5 年期 LPR`
   - `us_fed_funds_upper` → `美联储联邦基金目标上限`
   - 未命中映射的键安全回退为原键名（经 `html.escape`）。
3. **页面结构（同时兼容 `flash`、`official` 及可选子块缺失）**：
   - **刊头区**：`FLASH / OFFICIAL · vN` 徽标、规则版本、核验状态、报告期与基期、`as_of`、右上角 2 个纯内联 JS 按钮（「显示/隐藏百万原值 (mn)」+「打印 / 导出 A4 PDF」）；若快照含 `synthetic_fixture`，刊头底部保留规范 v1.1 诚实溯源提示条；
   - **顶部 KPI 看板（最多 4 卡，按实际可用数据动态渲染）**：
     - 汇率指数（`cfets.rmb_index` 点位与环比）
     - 代客涉外收付款净额及变动（若有）
     - 代客结售汇净额及变动（若有）
     - 中美 10Y 国债利差及较基期变动 bp（若有；若 omitted 则不渲染空壳卡或以灰色标注未提供）
   - **内嵌离线 SVG 图表区（条件渲染，纯标准库字符串拼装，零第三方画图库）**：
     - **图 1：外汇供求净额对照柱状图（亿元，基期 vs 当期）**：当 `safe` 指标非空时渲染，**必须动态支持正值和负值净额**（动态零轴、防除零）；
     - **图 2：中美政策利率与 10Y 收益率横向条形图（%）**：当存在政策利率阶梯或 10Y 利差时动态渲染，按中国（藏青 `#1E3A5F`）/ 美国（暖铜金 `#B45309`）区分；
   - **一至四章结构化金融表格**：
     - 一、汇率结果（双边汇率 + 汇率指数，缺失时如实说明）；
     - 二 & 三、SAFE 涉外收付款与结售汇（清晰标注「主体」vs「对照」标签，默认展示亿元，支持按钮切换显隐 `(mn)` 原值，保留非估算合规声明）；
     - 四、宏观基本面、中美 10Y 利差、政策利率阶梯（E 频，含 `missing`/`suppressed`/`withdrawn` 展示态）、1–2 月合并累计期（若有）与人工政策事件（若有）；
   - **五、可折叠审计与溯源附录（`<details>` 默认收起）**：
     - 完整保留 §5.1 披露项表、§5.2 溯源分类、§5.3 输入批次列表、§5.4 `snapshot_manifest_sha256` / `policy_events_sha256` 与规范免责声明。

---

## 二、精确文件改动清单

1. **新增 `scripts/rmb_fx_render_html.py`**（纯标准库，约 280–360 行）：
   - 公开函数：
     - `render_html_from_snapshot(snapshot_dir: Path, out_html: Path) -> dict[str, Any]`（调用 `load_report_snapshot`，校验 `snapshot_status == "ready"` 与 `report_kind in ("flash", "official")`，校验输出路径安全，生成自包含 HTML，执行自包含敏感信息扫描，经 PID 临时文件原子写入 `out_html`，返回 `{"status": "PASS", "html_sha256": ..., "snapshot_manifest_sha256": ..., "report_kind": ..., "report_month": ..., "report_version": ...}`）；
   - CLI：`python3 scripts/rmb_fx_render_html.py --snapshot-dir <DIR> --out-html <PATH>`（成功退出 `0` 打印脱敏 JSON；失败退出 `2` 打印脱敏错误码 JSON）。
2. **微调 `scripts/rmb_fx_build_monthly_report.py`**：
   - 在 `verified = rr.verify_rendered_report(...)` 通过后，调用 `render_html_from_snapshot(frozen.snapshot_dir, out / "report.html")`；
   - 在 `build_summary.json` 新增两个只读展示字段：`"html_path": "report.html"` 与 `"html_sha256": html_res["html_sha256"]`；
   - 仍保证 `rendered/report.render/.../vN/` 零额外文件、`verify_rendered_report` 零影响。
3. **更新 `docs/spec/unified_spec_v1_1.md`**：
   - 仅在 §8.3 补充 Task D13 一句话进展说明（不改核心模块、不改附录 A 代码行号；`test_rmb_fx_spec_traceability.py` 保持 `12 passed` 且 `suggest_appendix_updates == []`）。
4. **新增与更新离线单测（禁止 `@pytest.fixture`）**：
   - **新增 `tests/test_rmb_fx_html_renderer.py`**（至少覆盖 8 条用例）：
     1. 完整 `official` 快照渲染：验证生成 `report.html`、包含中文业务名、国内红涨绿跌色值（`#B91C1C` / `#15803D`）、浅米灰 `#F7F5F0`、内嵌 `<svg`、折叠 `<details`、`snapshot_manifest_sha256`、`@media print`，且**零**外部 `http://`/`https://` `<script>`/`<link>` 引用；
     2. `flash` 快照渲染（无 SAFE/无利差/无宏观）：不崩溃、正常产出 `report.html` 且无空壳报错；
     3. 负净额 SAFE 场景：柱状图零轴与 SVG 坐标均合法（无负 `height`、无 `NaN`）；
     4. XSS / HTML 转义安全：快照中含 `<script>alert(1)</script>` 的政策事件或说明文本，输出中必须完整转义为 `&lt;script&gt;`；
     5. 非 `ready` / 损坏快照或 `correction_notice` 拒绝（退出码 `2`）；
     6. 输出路径安全门禁：拒绝写入仓库内、`snapshot_dir` 内、`/data/canonical`、`/data/raw`；
     7. 确定性复跑：同快照两次渲染逐字节一致（`html_sha256` 相同）；
     8. 脱敏验证：测试产物 `check_redaction == []`。
   - **更新 `tests/test_rmb_fx_monthly_report_pipeline.py`**：
     - 断言 `official` 与 `flash` 编排产物均自动生成 `out / "report.html"`、`build_summary["html_path"] == "report.html"`、`len(build_summary["html_sha256"]) == 64`，且 `verify_rendered_report` 依然通过。

---

## 三、两步推进节奏（先停在 Step 1 白盒预检点）

### Step 1（本轮执行）
1. 在 `feat/rmb-fx-d13-html-report-renderer` 完成上述脚本、规范与单测改动；
2. 确认 `src/domains/rmb_fx/` 与 `requirements.txt` 零改动；
3. 跑定向测试全绿：
   ```bash
   pytest tests/test_rmb_fx_html_renderer.py \
          tests/test_rmb_fx_monthly_report_pipeline.py \
          tests/test_rmb_fx_schedule_runner.py \
          tests/test_rmb_fx_spec_traceability.py -q
   ```
4. 确认所有改动文件 `check_redaction == []`；
5. 在仓外临时目录用既有离线快照演练生成一份 `report.html`，验证其只读性、脱敏与零外部 CDN（**绝不将真实数据或 HTML 成品提交进仓库**）；
6. 推送创建 PR #32，等待 `impl_sha` 的 GitHub Actions CI `completed / success`，**暂停在预检点**等待白盒复核（暂不写 `.ai/tasks/` 交接文档、暂不跑全量回归）。

### Step 2（白盒预检确认后启动）
- 在冻结候选镜像（`--network none` + `:ro`）跑完 `tests/test_rmb_fx_*.py` 与 `tests/` 全量回归；
- 单次提交 `.ai/tasks/20261220-rmb-fx-html-report-renderer/round-01/` 交接文档并交本地 `agy` 独立只读终审；
- 合并后，仅需拉取生产只读目录 `<PROD_REPO_DIR>`（零镜像重建）即可让后续每月定时出刊自动附带 `report.html`，并可一键为已发布的 `2026-11` 补生成 `report.html`。
