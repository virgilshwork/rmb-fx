# Task D11：全自动补齐月报缺项（SAFE 涉外收付款 `.xls` + 中债 10Y 利差 + 美联储利率 + 在岸 16:30 探针）

## 1. 元信息与基线
- **任务 ID**：`20261219-rmb-fx-autofill-missing-sources`（Task D11）
- **仓库与基线**：`virgilshwork/rmb-fx`，`main` @ `7215d4cbaf67ae0981faff5a16d4e0a850d6a71c`（PR #29 合并提交）
- **任务分支**：`feat/rmb-fx-d11-autofill-missing-sources` → `main`
- **起点基线**：`src/domains/rmb_fx/` 20 模块；`docs/spec/unified_spec_v1_1.md` 附录 A 372 行（`suggest_appendix_updates == []`）；`tests/test_rmb_fx_*.py` = 472、全量 `tests/` = 497
- **用户明确授权**：
  1. 授权在 `requirements.txt` 中新增纯 Python 只读依赖 **`xlrd>=2.0,<3.0`**（仅用于解析外管局旧版 `.xls`），并基于既有冻结镜像打一个带 `xlrd` 的新候选镜像标签用于本轮隔离测试（**保留旧镜像标签不覆盖**）；
  2. 沿用既有 5 域公开官网只读 GET 白名单（`home.treasury.gov`、`www.chinamoney.com.cn`、`www.safe.gov.cn`、`fred.stlouisfed.org`、`yield.chinabond.com.cn`）；
  3. **仍不触碰生产目录、不启用宿主机 systemd 定时器、不提交真实官网原件或含受限原始值的渲染月报正文入公仓**。

## 2. 本轮目标（约 230 行增量，小步 1 轮过审）

### 2.1 §2 全自动：SAFE 银行代客涉外收付款 `.xls`（授权引入 `xlrd`）
- **`requirements.txt`**：新增 `xlrd>=2.0,<3.0`（纯 Python、零 C 扩展、仅读 `.xls`）。
- **`src/domains/rmb_fx/safe_adapter.py`**：
  - 新增显式函数 `parse_safe_crossborder_xls(artifact: RawArtifact, *, release_id: str, default_original_unit: str | None = None) -> tuple[SafeCrossborderMonthly, ...]`（导出至 `__all__` 并同步规范附录 A）：
    - 强制校验 `media_type` 为 `application/vnd.ms-excel`、字节上限 ≤ 20 MiB、OLE2 魔数 `\xd0\xcf\x11\xe0`；
    - 通过 `xlrd.open_workbook(file_contents=artifact.content_bytes)` 解析外管局官网真实「银行代客涉外收付款数据时间序列」`.xls` 的月度工作表（Step 1 实网下载确认真实 sheet 名、表头、单位与收入/支出行标签）；
    - 仅落原始双金额列（`income_mn`、`expenditure_mn`，绝不落净额），保留 `scope="customer"`（及若表内含其他口径则严格对应）、`original_unit`、`conversion_basis` 与 `source_locator="xls:<sheet>:row=<N>"`；
    - 经 `gates.check_safe_crossborder_row` 复核，空结果抛 `CODE_ADAPTER_PARSE_FAILED`，非法/负值抛 `CODE_ADAPTER_VALUE_INVALID`，重复逻辑键抛 `CODE_ADAPTER_DUPLICATE_RECORD`；
    - **严禁改动既有 CSV/JSON/XLSX 函数与 `tolerance_mn=0.01` 默认硬阈值**。
- **`scripts/rmb_fx_official_fetch.py`**：
  - `safe_crossborder` 发现链接时同时支持 `.xlsx`（`parser_format="safe_crossborder_xlsx"`）与 `.xls`（`media_type="application/vnd.ms-excel"`、`parser_format="safe_crossborder_xls"`、`file="safe/bank_crossborder_receipts_payments_{year}.xls"`）；
  - 非 `safe_crossborder` 目标（含 `safe_conversion` 与其他目标）遇 `.xls` 仍保持 `FETCH_UNSUPPORTED_LEGACY_XLS` Fail-Closed；
  - 对应更新 `tests/test_rmb_fx_official_fetch.py` 中 `test_d8b2_fetch_safe_discovery_xlsx_and_legacy_xls_fail_closed`（`safe_crossborder` `.xls` 改为正常落盘断言，同时保留 `safe_conversion` 遇 `.xls` 仍命中 `FETCH_UNSUPPORTED_LEGACY_XLS` 断言）。
- **`scripts/rmb_fx_real_origin_calibrate.py` & `scripts/rmb_fx_build_monthly_report.py`**：
  - 校准器仅对 `family == "safe_crossborder"` + `parser_format == "safe_crossborder_xls"` + `media_type == "application/vnd.ms-excel"` + OLE2 魔数放行受控 `.xls` 并路由至 `sa.parse_safe_crossborder_xls`（既有测试 #5 非 SAFE `.xlsx`/`.pdf`/NUL 阻断断言零改动！）；
  - 出刊编排器路由 `safe_crossborder_xls` 至 `sa.parse_safe_crossborder_xls`，自动点亮月报 **§2 银行代客涉外收付款**。

### 2.2 §4.1 全自动：中债 10Y 国债收益率 + 中美 10Y 利差
- **`scripts/rmb_fx_official_fetch.py`**：
  - 启用 `cn10y` 目标：向白名单 `yield.chinabond.com.cn` 发送只读 GET：
    `https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery?startDate={year}-01-01&endDate={year}-12-31&gjqx=10&qxId=hzsylqx&locale=cn_ZH`
    （Step 1 实网核查响应编码、表结构与是否需按日期范围截止今日；原样落盘 `yield/chinabond_10y_{year}.html`，`family="yield_daily"`、`media_type="text/html"`、`parser_format="chinabond_yield_html"`、`redistribution_allowed=False`；若遇反爬/挑战页/空表仍按 Fail-Closed 拦截）。
- **`src/domains/rmb_fx/macro_adapter.py`**：
  - 新增纯标准库函数 `parse_chinabond_yield_html(artifact: RawArtifact, *, release_id: str, default_unit: str = "pct") -> tuple[MacroObservation, ...]`（导出至 `__all__` 并同步规范附录 A）：
    - 强制校验 `media_type` 为 `text/html` / `application/xhtml+xml`，使用标准库 `html.parser` 解析表格，筛选曲线名含「中债国债收益率曲线」且日期合法的行，提取 `10年` 收益率列生成 `MacroObservation(series_id="yield.cn_10y", period_start=obs, period_end=obs, observation_date=obs, status=reported, source_locator="html:table:row=<N>")`；
    - 跳过空白/`-` 单元格，拒 `%`、非有限值、重复日期与 0 有效行；经 `gates.check_macro_observation_row` 复核。
- **`scripts/rmb_fx_real_origin_calibrate.py` & `scripts/rmb_fx_build_monthly_report.py`**：
  - `yield_daily` 白名单 `parser_format` 新增 `"chinabond_yield_html"` 并路由至 `ma.parse_chinabond_yield_html`；
  - 编排器在 `official` 档位中，当 `yield.cn_10y` 与 `yield.us_10y` 均存在时：
    - 若提供 `--yield-calendar` 或归档内 `yield_calendar`（可核验）→ `yield_calendar_mode="provided"`、`yield_mode="enabled"`；
    - 若未提供可核验债市日历，**仅当**显式传 `--allow-derived-calendar-for-trial` 时，按各序列实际观测日分别派生带 `"placeholder"` 标记的试刊债市日历（`CN10Y_CALENDAR_VERSION` / `US10Y_CALENDAR_VERSION`，摘要记 `yield_calendar_mode="derived_trial"`、`yield_mode="enabled"`；`YieldSpreadStore` 仍严格仅在**真实共同观测日**算利差，绝不跨日拼值！）；
    - 两者皆无则保持 Fail-Closed `yield_mode="omitted"`。

### 2.3 §4.2 美联储利率上限 + §1.1 在岸 16:30 收盘价探针
- **`scripts/rmb_fx_schedule_runner.py`**：
  - 将 `official` 默认抓取目标更新为 `"cfets,safe_conversion,safe_crossborder,cfets_lpr,fred_fed_upper,fred_us_cpi,us10y,cn10y"`（若下方探针确认了真实 16:30 `cfets_usd_cny` 则一并纳入）。
- **`cfets_usd_cny` 实网探针（严守口径红线）**：
  - Step 1 在 `server01` 上只读探查 `www.chinamoney.com.cn` 是否存在公开免反爬的 **USD/CNY 16:30 CST 即期收盘价** 历史 JSON/HTML；
  - 若确认存在真实的 16:30 收盘价公开接口 → 接入 `fx_adapter.py` + `rmb_fx_official_fetch.py` 并自动点亮 §1.1；
  - 若官网遇反爬拦截或仅提供 9:15 中间价 → **严禁拿 9:15 中间价冒充 16:30 收盘价**，保持 `cfets_usd_cny` 为 `FETCH_UNVERIFIED_SOURCE` 并如实记录。

### 2.4 单测与 2026-11 全自动实盘复出
- **离线单测（不使用 `@pytest.fixture`，全量 `check_redaction == []`）**：
  - `tests/test_rmb_fx_safe_adapter.py`：新增 `parse_safe_crossborder_xls` 测试（含合法 `.xls` 合成字节或最小合法 BIFF8 夹具/Mock，覆盖解析、非 `.xls` media 阻断、损坏字节阻断、负金额阻断）；
  - `tests/test_rmb_fx_macro_adapter.py`：新增 `parse_chinabond_yield_html` 测试（正常 HTML 表解析、过滤非国债曲线、跳过空值、拒 `%`/非法值/重复日期/非 HTML/空表）；
  - `tests/test_rmb_fx_official_fetch.py`：更新 SAFE `.xls` 发现测试 + 新增 `cn10y` MockTransport 测试；
  - `tests/test_rmb_fx_real_origin_calibration.py`（保持严格 10 个测试函数不变）：在既有测试内补 `chinabond_yield_html` 与 `safe_crossborder_xls` 路由断言；
  - `tests/test_rmb_fx_monthly_report_pipeline.py` & `tests/test_rmb_fx_schedule_runner.py`：补 `official` 试刊债市派生日历出利差 + `schedule_runner` 默认目标含 `safe_crossborder,fred_fed_upper,cn10y` 断言。
- **仓外 2026-11 全自动实盘验证**：
  - 在新候选冻结镜像内，通过 `scripts/rmb_fx_schedule_runner.py --work-root /tmp/rmb_fx_nov2026_d11 --report-month 2026-11 --report-kind official --allow-derived-calendar-for-trial` 一键实跑真网抓取 + 离线冻结出刊，核验 §2 涉外收付款、§4.1 中美 10Y 利差、§4.2 美联储利率（若 FRED 未 403）均已成功出表且 `verified_inputs_ok == true`、`verified_render_ok == true`（真实正文留在仓外供本地审阅，严禁入公仓）。

## 3. 允许改动与严格禁区
- **允许改动**：
  - `requirements.txt`（仅追加 `xlrd>=2.0,<3.0`）
  - `src/domains/rmb_fx/safe_adapter.py`、`src/domains/rmb_fx/macro_adapter.py`（仅若探针证实真实 16:30 接口时才允许改 `fx_adapter.py`）
  - `scripts/rmb_fx_official_fetch.py`、`scripts/rmb_fx_real_origin_calibrate.py`、`scripts/rmb_fx_build_monthly_report.py`、`scripts/rmb_fx_schedule_runner.py`
  - `docs/spec/unified_spec_v1_1.md`（同步附录 A 新增函数/行号 + §8.3 补充 D11 进展，保持 `test_rmb_fx_spec_traceability.py` `12 passed`、`suggest_appendix_updates == []`）
  - 对应测试文件与交接目录 `.ai/tasks/20261219-rmb-fx-autofill-missing-sources/round-01/`（Step 2 写入）
- **严格禁区**：
  - 其余冻结核心模块（`contracts.py`、`gates.py`、`report_snapshot.py`、`renderer.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py` 等）、`.github/workflows/ci.yml`、`tests/fixtures/` 零改动；
  - 严禁绕过反爬、严禁拿 9:15 中间价冒充 16:30 收盘价、严禁提交真实官网原件或含受限原始值的渲染月报入公仓；全部改动文件 `check_redaction == []`。

## 4. 两步交付流程（保持连续 1 轮 PASS 纪录）
- **Step 1（实网探针 + 新候选镜像 + 代码/规范/单测 + 仓外 2026-11 全自动试跑，暂停预检）**：
  1. 先实网探查 SAFE 涉外收付款 `.xls` 真实结构、中债 10Y `historyQuery` HTML 真实结构与 CFETS 16:30 收盘价可达性；
  2. 完成上述代码、规范附录 A 同步与离线单测，跑通定向测试（含 `test_rmb_fx_spec_traceability.py` `12 passed`、`suggest_appendix_updates == []`）与全改动文件 `check_redaction == []`；
  3. 仓外实跑 2026-11 全自动 `official` 月报，回传各模块成功/阻断状态与脱敏摘要（`snapshot_manifest_sha256`、`render_sha256`、`yield_mode`、`advisories`）；
  4. 推送至新 PR，等 `run_impl` 绿灯后回传 `impl_sha`、`run_impl` 与实盘结果，**暂停等待白盒预检**（暂不写交接文档、暂不跑全量）。
- **Step 2（预检通过后）**：
  - 零代码改动，跑冻结镜像全量 + 单次落盘交接目录文档 → 等 `run_report` 绿灯 → 交本地 `agy` 终审。
