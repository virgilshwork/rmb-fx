# 实现计划：Phase 1b 宏观与中美 10Y 利差离线解析适配器 + 官方月报第四章端到端验收 + D6b 复审收口（Task D6c）

---

## 1. 任务元信息与基线复核

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-macro-yield`（Task D6c，Phase 1b 第三任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `049fc3aeaa4130aa0a319ce1195804b57f2b69f8`（短 SHA `049fc3ae`，PR #18 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-adapter-macro-yield` → `main` |
| Plan 生成时间 | `2026-12-15T17:49:04Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出 `request.md` 与本 `plan.md`，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑，镜像内版本标为「未核实」，待执行方按第 11 节现场实测并回填） |

### 1.1 规划阶段实测仓库基线（可复现只读命令与真实输出）

以下全部数据均在规划阶段于 `049fc3aeaa4130aa0a319ce1195804b57f2b69f8` 工作区通过只读命令与直接读源码核实：

1. **Git 状态与基准 SHA**：
   - 命令：`git rev-parse HEAD && git status --short`
   - 真实输出：`049fc3aeaa4130aa0a319ce1195804b57f2b69f8`，工作区干净（无未跟踪源码变更）。
2. **源码与测试文件计数**：
   - 命令：`ls -1 src/domains/rmb_fx/*.py | wc -l && ls -1 tests/test_*.py | wc -l && ls -1 tests/test_rmb_fx_*.py | wc -l`
   - 真实输出：
     - `src/domains/rmb_fx/*.py`：**17** 个（Phase 1a 既有 14 个核心模块 + Phase 1b 既有 3 个离线适配器：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`）；
     - `tests/test_*.py`：**28** 个（其中 `tests/test_rmb_fx_*.py` 为 **22** 个、非 `rmb_fx` 为 **6** 个）。
3. **九组测试收集计数基线**：
   - 命令：`PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --collect-only -q -p no:cacheprovider ...`
   - 真实输出：
     - `tests/test_rmb_fx_policy_events.py`：**7**
     - `tests/test_rmb_fx_renderer.py`：**20**
     - `tests/test_rmb_fx_report_snapshot.py`：**39**
     - 既有定向（`test_rmb_fx_fx_monthly.py` + `test_rmb_fx_monthly.py` + `test_rmb_fx_parquet.py`）：**71**
     - `tests/test_rmb_fx_spec_traceability.py`：**12**
     - `tests/test_rmb_fx_fx_adapter.py`：**19**
     - `tests/test_rmb_fx_safe_adapter.py`：**15**
     - `tests/test_rmb_fx_*.py`：**345**
     - 全量 `tests/`：**370**（非 `rmb_fx` 用例固定 25 条）
4. **规范正文、附录 A 与 AST 错码基线**：
   - 命令：调用 `tests.test_rmb_fx_spec_traceability` 的 `parse_appendix_rows` / `scan_error_codes_ast` / `suggest_appendix_updates` / `check_redaction` 实测 `docs/spec/unified_spec_v1_1.md`
   - 真实输出：
     - `SPEC_LINES: 590`
     - `APPENDIX_ROWS: 318`，`ERRS: []`
     - `COUNTS: {'模块路径': 17, '枚举与常量': 31, '对象与字段': 25, '错码': 209, '公式与门禁': 36}`
     - `ADAPTER_BASE_CODES: 14`，`FX_ADAPTER_CODES: 0`，`SAFE_ADAPTER_CODES: 0`
     - `SUGGESTIONS: []`，`SPEC_REDACTION: []`
5. **待收口文件基线核实**：
   - `src/domains/rmb_fx/safe_adapter.py`：实测共 **713** 行（`L133` `number = float(amount)` 未捕获超大 `int` 的 `OverflowError`；`L498-507` `parent_item` 验空后未 `strip()`；`L545` / `L597` 仅判 `None` 未并检 `math.isfinite`）；
   - `tests/test_rmb_fx_safe_adapter.py`：实测共 **866** 行（`L756` `_build_world` 返回字典含未使用的 `"safe_specs": None`）。

---

## 2. 范围与约束逐条声明

### 2.1 `task_summary`

本任务为 Phase 1b 第三任务（Task D6c），在零改动 Phase 1a 既有 14 个核心模块、零改动 `adapter_base.py` 与 `fx_adapter.py`、零改动 `tests/test_rmb_fx_spec_traceability.py`、零外网抓取与零新增第三方依赖的前提下，完成三块纯离线能力：

1. **Part A（宏观与 10Y 利差离线解析适配器）**：平铺新增 `src/domains/rmb_fx/macro_adapter.py`，仅依赖 Python 标准库与既有域模块，提供宏观序列元数据解析（`parse_macro_series_archive` → `macro.series`）、宏观观测解析（`parse_macro_observation_archive` → `macro.observation`，支持 `M`/`Q`/`E`/`D` 频与 1–2 月合并期，严格校验频率×期间形态与恒等单位口径）、中美 10Y 国债日频收益率解析（`parse_yield_daily_archive` → `macro.observation`，严格日频三等式匹配且遵循「Fail-Closed、不静默换算」拒收 `bp`/小数）、债市交易日历解析（`parse_yield_calendar_archive` → `ref.trading_calendar`，支持 `require_verifiable=True` 占位拦截）与标准 Parquet 批次发布封装（`PublishedMacroBatches` + `publish_macro_archive_batches`）。全部错码复用 `adapter_base.py` 既有 14 个 `CODE_ADAPTER_*` 常量标识符，AST 错码扫描为 0。
2. **Part B（2026-10 `official v1` 月报第四章端到端闭环）**：新增 `tests/test_rmb_fx_macro_adapter.py`（16 条 `test_d6c_*` 用例，延迟导入、全 `tmp_path` 动态生成归档），覆盖解析器单测边界、去重、批次发布、`MonthlyReport` 特例（`E` 频阶梯 / 1–2 月合并期 / `pp_change`）、`YieldSpreadStore` 正/负利差与跨零差值，并串联 `fx_adapter` + `safe_adapter` + `macro_adapter` + 四大 Store + `build_report_snapshot(report_kind="official")` + `renderer` 完成 2026-10 月报第四章正常出数、倒挂负利差、5 类 `yield_spread` advisory、3 类 `macro` advisory、同刻异载荷 blocker 与逐字节确定性完整闭环。
3. **Part C（D6b 复审两条 Suggestion 收口 + 规范 v1.1 同步）**：在 `src/domains/rmb_fx/safe_adapter.py` 收口建议 1 的 3 处极端入参防御；在 `tests/test_rmb_fx_safe_adapter.py` 清理 `_build_world` 冗余键 `"safe_specs": None` 并新增 3 条 `test_d6c_s1_*` 回归；在 D6c `report.md` 记录 D6b `report.md` 行数勘误（绝不回改历史文档）；同步更新 `docs/spec/unified_spec_v1_1.md`（§2.2 / §2.3 / §8.3.1 与附录 A `318 → 328` 及 `safe_adapter.py` 6 条位移行号），保证 `tests/test_rmb_fx_spec_traceability.py` 零改动 12 条全绿且 `suggest_appendix_updates(...) == []`。

### 2.2 允许改动路径与禁改边界

**允许改动路径（仅此 6 处）**：
1. 新增：`src/domains/rmb_fx/macro_adapter.py`
2. 最小防御性修改：`src/domains/rmb_fx/safe_adapter.py`（仅限 D6b 建议 1 的 3 处极端入参防御；不改任何既有正常路径，不新增错码）
3. 新增：`tests/test_rmb_fx_macro_adapter.py`
4. 最小修改：`tests/test_rmb_fx_safe_adapter.py`（仅删 `L756` 未用键 `"safe_specs": None` + 末尾新增 3 条 `test_d6c_s1_*` 防御回归；既有 15 条 `test_d6b_*` 零删除、零放宽）
5. 同步更新：`docs/spec/unified_spec_v1_1.md`（§2.2 / §2.3 / §8.3.1 与附录 A；不改既有 Phase 1a 业务口径）
6. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/`（执行方仅新增 `report.md`；禁止回改 `request.md` 与 `plan.md`）

**禁止触碰路径（硬约束）**：
- **14 个既有 Phase 1a 核心模块全部零改动**：`src/domains/rmb_fx/` 下 `__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py` 严禁任何改动。
- **`adapter_base.py` 与 `fx_adapter.py` 零改动**（加上 14 个核心模块共 16 个既有模块零改动）。
- **除 `tests/test_rmb_fx_safe_adapter.py` 外的 27 个既有测试文件全部零改动**：特别强调 **`tests/test_rmb_fx_spec_traceability.py` 与 `tests/test_rmb_fx_fx_adapter.py` 严格零改动**，`tests/fixtures/` 零改动。
- **治理、历史与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 全部目录（含 D6a / D6b 的 `request.md`、`plan.md`、`report.md`、`review.md`）、生产数据目录与 Docker 镜像严禁触碰；严禁新增第三方依赖；严禁任何外网 I/O（`socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp` 零导入零调用）。

---

## 3. 关键设计决策（D6c-1 ~ D6c-5，含备选与否决理由）

### 3.1 D6c-1：单一新模块 `macro_adapter.py` 合一承载宏观、10Y 收益率与债市交易日历

- **定稿**：平铺新增单一模块 `src/domains/rmb_fx/macro_adapter.py`，同时承担 `macro.series`、`macro.observation`（常规宏观指标 + 中美 10Y 日频收益率）与 `ref.trading_calendar`（债市交易日历）的纯离线归档解析及 Parquet 批次发布。
- **备选与否决**：
  - *备选 A（拆为 `macro_adapter.py` + `yield_adapter.py` 两模块）*：违背本轮「仅新增 1 个适配器模块」的架构约束；且宏观与 10Y 收益率均写入 `macro.observation` 与 `macro.series`，共享 CSV/JSON 表格基元、日期校验与批次发布封装，合一更契合现有 `fx_adapter.py` / `safe_adapter.py` 按 Canonical 域划分的模块地图风格。
  - *备选 B（修改 `fx_adapter.parse_trading_calendar_archive` 放宽 `RULES` 检查以复用于债市日历）*：经实读 `fx_adapter.py:696`，该行强校验 `series_id not in RULES`（仅含 3 个 FX 序列）；修改它会扩大既有模块改动面并弱化 FX 日历强绑定契约。在 `macro_adapter.py` 独立提供 `parse_yield_calendar_archive` 可使 `fx_adapter.py` 保持 100% 零改动。

### 3.2 D6c-2：全部复用 `adapter_base.py` 既有 14 个受控错码，零新增错码

- **定稿**：`macro_adapter.py` 所有异常分支均复用 `adapter_base.py`（`L32-45`）既有 14 个 `CODE_ADAPTER_*` 常量，且一律以导入常量标识符传入 `AdapterError(...)`（严禁裸字符串字面量）。`adapter_base.py` 保持零改动，全仓 AST 错码总数维持 `209`。
- **备选与否决**：
  - *备选 A（新增 `CODE_ADAPTER_UNIT_MISMATCH` / `CODE_ADAPTER_FREQUENCY_MISMATCH` 等错码）*：与既有 `CODE_ADAPTER_BASIS_MISMATCH`（口径/单位/序列/频度不匹配）语义高度重叠，只会膨胀错码表并迫使改动 `adapter_base.py` 与更新其附录行号；复用 `CODE_ADAPTER_BASIS_MISMATCH` 并在错误详情中显式写明冲突字段与期望值更清晰、低侵入。

### 3.3 D6c-3：收益率与宏观单位门禁采用「恒等别名白名单 + 严禁静默换算（Fail-Closed）」

- **核实既有契约**：
  - `contracts.MacroObservation`（`contracts.py:335-345`）与 `SCHEMAS["macro.observation"]["v1"]`（`parquet_batch.py:76-87`）精确为 8 字段/8 列，**不含** `original_unit` / `conversion_basis` 换算留痕列（区别于 SAFE 两表）；
  - `contracts.Unit`（`contracts.py:64-71`）明文规定 `bp 仅用于利差派生值`；
  - `yield_spread.py:37-40, 516, 532` 固定 `INPUT_UNIT = Unit.PCT.value`（`"pct"`）、`SPREAD_UNIT = Unit.BP.value`（`"bp"`）、`spread_bp = (cn_yield - us_yield) * 100.0`。
- **定稿**：
  - `parse_yield_daily_archive` 定义 `YIELD_PCT_UNIT_ALIASES: frozenset[str] = frozenset({"pct", "%", "percent", "percentage"})`，只接受归一化（`strip().lower()`）命中该集合的纯百分数单位（因子恒为 `1.0`，零缩放）；遇到 `"bp"`、`"bps"`、`"decimal"`、`"ratio"`、缺失单位（且未提供 `default_unit`）或任何未知单位，一律 Fail-Closed 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；
  - `parse_macro_observation_archive` 定义 `MACRO_UNIT_ALIASES: Mapping[str, Unit] = MappingProxyType(...)`，仅提供同名/恒等别名到 `contracts.Unit` 的映射（不做数量级换算），当行内提供 `unit` 时须命中白名单且在传入 `series_catalog` 时严格等于 `series.unit`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - 带 `%` 符号的数值文本（如 `"2.15%"`）按非纯数值文本拒收（`CODE_ADAPTER_VALUE_INVALID`）。
- **备选与否决**：
  - *备选 A（自动将 `bp` 除以 `100` 或将小数 `0.0215` 乘以 `100` 转为 `pct`）*：因 `MacroObservation` 无换算留痕列且禁止改动 `contracts.py`/`parquet_batch.py`，任何静默乘除都会丢失原始单位与换算依据，直接违反「Fail-Closed、不静默换算」原则，且与 `contracts.Unit` 中 `bp 仅用于利差派生值` 的既定语义冲突，故否决。

### 3.4 D6c-4：频率 × 期间形态精确对齐与 1–2 月合并期兼容

- **定稿**：
  - `parse_macro_observation_archive` 要求归档显式携带 `period_start` 与 `period_end`（ISO `YYYY-MM-DD`），在传入 `series_catalog` 时按 `MacroSeries.frequency` 强校验期间形状（不符报 `CODE_ADAPTER_BASIS_MISMATCH`）：
    - `Frequency.D`：`period_start == period_end == observation_date`（`observation_date` 必填）；
    - `Frequency.M`：精确单月 `[YYYY-MM-01, month_end]` 或精确 1–2 月合并期 `[YYYY-01-01, 02-28/29]`（闰年自适应，与 `monthly.get_jan_feb_combined` 对齐）；
    - `Frequency.Q`：精确自然季（`01-01..03-31`、`04-01..06-30`、`07-01..09-30`、`10-01..12-31`）；
    - `Frequency.E`：`period_start == period_end`（生效日节点，与 `monthly.get_step_rate` 对齐）；
  - `parse_yield_daily_archive` 无条件强制日频三等式 `period_start == period_end == observation_date`；若归档同时含 `period_start` 或 `period_end` 列且不等于 `observation_date`（如月均行 `2026-10-01..2026-10-31`），立即抛 `CODE_ADAPTER_BASIS_MISMATCH` 拦截。
- **备选与否决**：
  - *备选 A（允许仅传 `period="2026-10"` 由适配器隐式推断起止日，或放任任意区间入库）*：隐式推断无法自然表达 1–2 月合并期与 `E` 频生效日，放任任意区间则会在 `MonthlyReport.get` 精确匹配 `[period_start, period_end]` 时造成静默漏数；显式起止日 + 按频率强校验可彻底消除错配。

### 3.5 D6c-5：Part C 改动落点与历史 `report.md` 勘误处理

- **定稿**：
  - 允许对 `src/domains/rmb_fx/safe_adapter.py` 仅做 D6b `review.md` 建议 1 的 3 处极端入参防御微调，并对 `tests/test_rmb_fx_safe_adapter.py` 清理 `_build_world` 未用键 `"safe_specs": None`（`L756`）并在末尾新增 3 条 `test_d6c_s1_*` 回归测试（既有 15 条 `test_d6b_*` 零放宽）；
  - `tests/test_rmb_fx_fx_adapter.py` 零改动；
  - 历史 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/report.md` 按已合并归档与 append-only 纪律**严格不改**，仅在 D6c `report.md` 中说明勘误（D6b `report.md` §2.2 记 `safe_adapter.py` 700 行，基准 `049fc3ae` 实测 713 行）。
- **备选与否决**：
  - *备选 A（把 `safe_adapter.py` 回归测试写进 `test_rmb_fx_fx_adapter.py` 或 `test_rmb_fx_macro_adapter.py`）*：建议 2 的 `_build_world` 冗余键本身位于 `tests/test_rmb_fx_safe_adapter.py:756`，且 SAFE 防御回归归位 `test_rmb_fx_safe_adapter.py` 才能令负向对照 B 精准隔离验证、保持测试文件职责一一对应。

---

## 4. 接口契约（既有核实 + 拟新增 `macro_adapter.py`）

### 4.1 复用既有契约、门禁与视图的实测清单（`049fc3ae` 实读核实）

| 既有模块 | 符号与实测签名 / 字段 | 实测行号 | 在本任务中的角色 |
|---|---|---|---|
| `contracts.py` | `Frequency`（`D`/`M`/`Q`/`E`）、`Measure`（6 值）、`Unit`（`pct`/`index_pt`/`usd_mn`/`cny_mn`/`bp`）、`SeasonalAdjustment`（`SA`/`NSA`/`NA`/`UNKNOWN`）、`ObservationStatus`、`AvailabilityBasis`、`Release` | `L30-78`, `L111-126` | 宏观元数据与观测枚举、发布契约 |
| `contracts.py` | `TradingCalendarEntry`（7 字段：`calendar_version`, `series_id`, `calendar_date`, `expected_value`, `basis`, `coverage_start`, `coverage_end`） | `L148-157` | 债市交易日历产出契约 |
| `contracts.py` | `MacroSeries`（12 字段：`series_id`, `label_zh`, `economy`, `theme`, `frequency`, `measure`, `unit`, `seasonal_adjustment`, `provider`, `definition`, `tenor`, `source_series_code`） | `L297-311` | `macro.series` 元数据契约（不在 `REQUIRES_RELEASE`） |
| `contracts.py` | `MacroObservation`（8 字段：`series_id`, `period_start`, `period_end`, `release_id`, `status`, `source_locator`, `value`, `observation_date`） | `L335-345` | `macro.observation` 观测契约（在 `REQUIRES_RELEASE`；不含派生列与换算列） |
| `gates.py` | `check_calendar_row`、`check_macro_observation_row`、`check_macro_series_row`、`check_release` | `L188-199`, `L277-287`, `L345-357`, `L90-133` | 解析器逐行复核与发布前置门禁 |
| `fx_monthly.py` | `_GENERIC_CAL_BASIS` | `L51` | 债市日历 `require_verifiable=True` 占位口径拦截复用 |
| `parquet_batch.py` | `SCHEMAS["core.release"/"macro.observation"/"macro.series"/"ref.trading_calendar"]["v1"]`、`REQUIRES_RELEASE`、`ParquetManifest`、`publish_parquet_batch`、`load_batch`、`read_macro_series`、`read_macro_observations` | `L57-87`, `L133-159`, `L180-187`, `L200-211`, `L310-440`, `L743-784` | 标准 Parquet 批次原子发布与元数据回读（注意：`macro.series` 与 `ref.trading_calendar` 不在 `REQUIRES_RELEASE`） |
| `view.py` | `VIEW_OBJECT`（`"macro.observation"`）、`ViewStore.load(batches, ...)` | `L30`, `L124-176`, `L203-210` | 宏观观测只读视图（**只接受 `macro.observation`**，拒收 `macro.series` 与 `core.release`） |
| `monthly.py` | `MonthlyReport`：`get`、`get_step_rate`、`get_jan_feb_combined`、`compute_pp_change`、`get_with_prior_reference` | `L270-681` | 宏观月度取值、E 频阶梯、1–2 月合并期、百分点变动与上期参考 |
| `yield_spread.py` | `OBS_OBJECT`、`CAL_OBJECT`、`CN10Y`（`"yield.cn_10y"`）、`US10Y`（`"yield.us_10y"`）、`CN10Y_CALENDAR_VERSION`（`"cal-cn-bond-2026"`）、`US10Y_CALENDAR_VERSION`（`"cal-us-tsy-2026"`）、`INPUT_UNIT`（`"pct"`）、`SPREAD_UNIT`（`"bp"`）、`SPREAD_FORMULA`（`"cn_10y - us_10y"`）、`YieldSpreadStore` | `L28-53`, `L114-620` | 共同观测日利差视图（**只接受 `macro.observation` 与 `ref.trading_calendar`**，拒收 `core.release` 与 `macro.series`） |
| `report_snapshot.py` | `_YIELD_ADVISORY_CODES`、`_MACRO_ADVISORY_CODES`、`RELEASE_GATE_TABLE_V1`、`classify_domain_issue`、`YieldSpreadSpec`、`DEFAULT_YIELD_SPEC`、`_collect_yield`、`_collect_macro`、`build_report_snapshot`、`write_report_snapshot`、`verify_snapshot_inputs` | `L147-217`, `L242-251`, `L561-697`, `L875-1191`, `L1657-1777` | `official v1` 四域总装、可选域 advisory/blocker 分类与上游批次核验 |
| `renderer.py` | `YIELD_NO_STITCH_DISCLAIMER`、`_yield_lines`、`_macro_lines`、`_display_label`、`render_report`、`write_rendered_report`、`verify_rendered_report` | `L57-58`, `L445-537`, `L674-1025` | 第四章渲染（4.1 利差 / 4.2 宏观 / 4.3 政策事件）与防篡改校验 |
| `adapter_base.py` | 14 个 `CODE_ADAPTER_*`、`DEDUP_NEW`/`DEDUP_DUPLICATE`、`AdapterError`、`RawArtifact`、`read_raw_artifact`、`build_release_from_artifact`、`compute_content_signature`、`dedup_decision` | `L32-59`, `L82-324` | 离线适配器底座（本轮零改动） |

### 4.2 拟新增模块：`src/domains/rmb_fx/macro_adapter.py` 完整接口契约

仅导入标准库（`calendar`、`csv`、`dataclasses`、`datetime`、`io`、`json`、`math`、`pathlib`、`re`、`types`、`typing`）及既有域模块（`adapter_base`、`contracts`、`fx_monthly`、`gates`、`parquet_batch`、`publish`、`yield_spread`）。严禁网络库导入；严禁导入 `report_snapshot`/`renderer`/`policy_events`；**严禁出现任何裸字符串错码字面量**（全部 `raise AdapterError(...)` 必须传从 `adapter_base` 导入的 `CODE_ADAPTER_*` 常量，确保 `scan_error_codes_ast` 检出 **0** 条）。

#### (1) 受控常量（拟新增，3 项，均入 `__all__` 与附录 A）

```python
DEFAULT_YIELD_SERIES: tuple[str, str] = (CN10Y, US10Y)

YIELD_PCT_UNIT_ALIASES: frozenset[str] = frozenset({
    "pct",
    "%",
    "percent",
    "percentage",
})

MACRO_UNIT_ALIASES: Mapping[str, Unit] = MappingProxyType({
    "pct": Unit.PCT,
    "%": Unit.PCT,
    "percent": Unit.PCT,
    "percentage": Unit.PCT,
    "index_pt": Unit.INDEX_PT,
    "index": Unit.INDEX_PT,
    "pt": Unit.INDEX_PT,
    "usd_mn": Unit.USD_MN,
    "million usd": Unit.USD_MN,
    "cny_mn": Unit.CNY_MN,
    "million cny": Unit.CNY_MN,
    "bp": Unit.BP,
    "bps": Unit.BP,
})
```

- 单位键归一化：`re.sub(r"\s+", " ", raw.strip()).lower()`。
- 任何未命中上述集合/映射的单位（含 `"亿元"`、`"万元"`、`"decimal"`、`"ratio"` 等）一律 Fail-Closed 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`。

#### (2) 公共表格解析与数值/日期基元（内部辅助）

- **支持 `media_type`**（取 `;` 前主类型小写）：CSV（`text/csv`、`application/csv`，`utf-8-sig` + `csv.DictReader`）与 JSON（`application/json`、`text/json`，支持顶层 `list`、`{"records": [...]}` 或单 `dict`）；其余抛 `CODE_ADAPTER_FORMAT_UNSUPPORTED`。
- **CSV 物理行号对齐**：复用 `safe_adapter.py:218-235` 已验证方式——`while True: row = next(reader); row_no = reader.line_num`，跳过全空行且不偏移物理行号，`source_locator = f"csv:row={row_no}"`；表头缺失、表头含重复列名、0 条数据行或 UTF-8 解码失败均抛 `CODE_ADAPTER_PARSE_FAILED`。
- **JSON 严格解析与逐条必填键**：`json.loads(..., parse_constant=...)` 拒绝 `NaN`/`Infinity`/`-Infinity`（抛 `CODE_ADAPTER_VALUE_INVALID`）；非法 JSON、非对象记录或 0 条记录抛 `CODE_ADAPTER_PARSE_FAILED`；**逐条**校验必填键存在性（缺键报 `CODE_ADAPTER_PARSE_FAILED`）；`source_locator = f"json:records[{idx}]"`。
- **严格数值解析 `_parse_finite_float(raw, label)`**：
  - 拒绝 `None`、`bool`、空串、含 `%`/逗号等非纯数值文本、不可解析文本；
  - `int`/`float` 转 `float` 时捕获 `OverflowError`（如 `10**400`）统一映射为 `CODE_ADAPTER_VALUE_INVALID`；
  - 拒绝 `NaN`/`Inf`（`math.isfinite` 校验，报 `CODE_ADAPTER_VALUE_INVALID`）；
  - 允许负数、零、正数，`-0.0` 归零为 `0.0`。
- **严格 ISO 日期解析 `_parse_iso_date(raw, label)`**：须为 `str` 且严格匹配 `^\d{4}-\d{2}-\d{2}$`（非 `str` / 格式错 / 非法日历日如 `2026-02-30` 均报 `CODE_ADAPTER_VALUE_INVALID`）。

#### (3) `parse_macro_series_archive`（拟新增）

```python
def parse_macro_series_archive(
    artifact: RawArtifact,
) -> tuple[MacroSeries, ...]:
    """解析宏观序列元数据归档（CSV/JSON），返回按 business_key() 排序的 MacroSeries 元组。"""
```

- **入参校验**：`artifact` 须为 `RawArtifact`（否则 `CODE_ADAPTER_VALUE_INVALID`）。
- **逐条必填键（10 项）**：`("series_id", "label_zh", "economy", "theme", "frequency", "measure", "unit", "seasonal_adjustment", "provider", "definition")`；可选键：`tenor`、`source_series_code`（缺失、`None` 或去空白为空串统一归一为 `None`；非 `str` 报 `CODE_ADAPTER_VALUE_INVALID`）。
- **字段与枚举校验**：
  - 6 个必填文本字段（`series_id`、`label_zh`、`economy`、`theme`、`provider`、`definition`）须为非空 `str`（`strip()` 后非空），否则 `CODE_ADAPTER_VALUE_INVALID`；
  - 4 个枚举字段：
    - `frequency` → `Frequency(raw.strip())`（未知报 `CODE_ADAPTER_BASIS_MISMATCH`）；
    - `measure` → `Measure(raw.strip())`（未知报 `CODE_ADAPTER_BASIS_MISMATCH`）；
    - `unit` → `Unit(raw.strip())`（未知报 `CODE_ADAPTER_BASIS_MISMATCH`）；
    - `seasonal_adjustment` → `SeasonalAdjustment(raw.strip())`（未知报 `CODE_ADAPTER_BASIS_MISMATCH`）；
    （以上四项非 `str` 或去空白为空报 `CODE_ADAPTER_VALUE_INVALID`）；
  - 重复 `series_id` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  - 逐行经 `gates.check_macro_series_row(row)` 复核（`GateError` 映射 `CODE_ADAPTER_VALUE_INVALID`）；
  - 按 `row.business_key()` 排序返回 `tuple[MacroSeries, ...]`。

#### (4) `parse_macro_observation_archive`（拟新增）

```python
def parse_macro_observation_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    series_catalog: Mapping[str, MacroSeries] | Sequence[MacroSeries] | None = None,
) -> tuple[MacroObservation, ...]:
    """解析宏观指标观测归档（CSV/JSON），支持 M/Q/E/D 及 1–2 月合并期，返回按 business_key() 排序的行。"""
```

- **入参校验**：
  - `artifact` 须为 `RawArtifact`、`release_id` 须为非空 `str`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `series_catalog` 若非 `None`：支持 `Mapping[str, MacroSeries]`（键须等于 `v.series_id`）或 `Sequence[MacroSeries]`（拒绝 `str`/`bytes`，重复 `series_id` 报 `CODE_ADAPTER_DUPLICATE_RECORD`，元素非 `MacroSeries` 报 `CODE_ADAPTER_VALUE_INVALID`）。
- **逐条必填键（4 项）**：`("series_id", "period_start", "period_end", "value")`；可选键：`status`（缺失或空串默认 `"reported"`）、`observation_date`（缺失或空串为 `None`）、`unit`（仅用于口径校验，不落盘）。归档内任何派生列（如 `pp_change`、`mom_pct`、`spread_bp`、`prior_value`）一律忽略。
- **逐条校验**：
  1. `series_id` 非空 `str`（`strip()` 后非空，否则 `CODE_ADAPTER_VALUE_INVALID`）；
  2. `period_start`、`period_end` 严格 ISO 日期，`period_start > period_end` → `CODE_ADAPTER_VALUE_INVALID`；
  3. `observation_date` 若非空则解析 ISO 日期，不在 `[period_start, period_end]` 内 → `CODE_ADAPTER_VALUE_INVALID`；
  4. `status` 须在 `{"reported", "suppressed", "withdrawn"}`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  5. 状态与数值一致性：`reported` 须非空有限实数（`-0.0 → 0.0`）；`suppressed`/`withdrawn` 须 `value` 为空（`None`/空串），否则 `CODE_ADAPTER_VALUE_INVALID`；
  6. `unit` 校验：若行内提供非空 `unit`（非 `str` 报 `CODE_ADAPTER_BASIS_MISMATCH`），须命中 `MACRO_UNIT_ALIASES` 得 `row_unit: Unit`（未命中报 `CODE_ADAPTER_BASIS_MISMATCH`）；
  7. 若传入 `series_catalog`：
     - `series_id` 未在目录登记 → `CODE_ADAPTER_BASIS_MISMATCH`；
     - 若行内含 `row_unit` 且 `row_unit is not series.unit` → `CODE_ADAPTER_BASIS_MISMATCH`；
     - 频率 × 期间形状校验（不符一律 `CODE_ADAPTER_BASIS_MISMATCH`）：
       - `Frequency.D`：`period_start == period_end == observation_date`（且 `observation_date is not None`）；
       - `Frequency.M`：精确自然月（`period_start.day == 1` 且 `period_end == date(y, m, monthrange(y, m)[1])`）**或**精确 1–2 月合并期（`period_start == date(y, 1, 1)` 且 `period_end == date(y, 2, monthrange(y, 2)[1])`）；
       - `Frequency.Q`：`period_start` 为季初（`01-01`/`04-01`/`07-01`/`10-01`）且 `period_end` 为对应季末（`03-31`/`06-30`/`09-30`/`12-31`，同年）；
       - `Frequency.E`：`period_start == period_end`；
  8. 重复逻辑键 `(series_id, period_start, period_end)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  9. 构造精确 8 字段 `MacroObservation`，经 `gates.check_macro_observation_row(row)` 复核（`GateError` 映射 `CODE_ADAPTER_VALUE_INVALID`）；按 `row.business_key()` 排序返回。

#### (5) `parse_yield_daily_archive`（拟新增）

```python
def parse_yield_daily_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_unit: str | None = None,
    allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES,
) -> tuple[MacroObservation, ...]:
    """解析中美 10Y 国债日频收益率离线归档（CSV/JSON），严格三等式匹配且仅接受 pct 口径。"""
```

- **入参校验**：
  - `artifact` 为 `RawArtifact`、`release_id` 为非空 `str`、`allowed_series` 为非空字符串序列（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `default_unit` 若提供则须为非空 `str`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）。
- **逐条必填键（3 项）**：`("series_id", "observation_date", "value")`；可选键：`status`（默认 `"reported"`）、`unit`（缺省回退 `default_unit`，仍缺报 `CODE_ADAPTER_BASIS_MISMATCH`）、`period_start`/`period_end`（若提供且非空，须严格等于 `observation_date`，否则报 `CODE_ADAPTER_BASIS_MISMATCH`，阻断月均行与跨日区间行）。任何派生列（`spread_bp`/`spread_pct`/`change_bp`）一律忽略。
- **逐条校验**：
  1. `series_id` 非空 `str`（空报 `CODE_ADAPTER_VALUE_INVALID`），且须属于 `allowed_series`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  2. `observation_date` 严格 ISO 日期；若提供 `period_start`/`period_end`，解析后须 `period_start == obs_date` 且 `period_end == obs_date`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  3. **单位门禁（Fail-Closed、不静默换算）**：取行内 `unit` 或回退 `default_unit`；非 `str`、为空或归一化后不在 `YIELD_PCT_UNIT_ALIASES`（包括 `"bp"`、`"bps"`、`"decimal"`、`"ratio"` 等）→ 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；无论 `reported` 或 `suppressed`/`withdrawn` 均强制校验；
  4. `status` 与 `value` 一致性：`reported` 须非空有限实数（`-0.0 → 0.0`；`"2.15%"`/`NaN`/`Inf`/`bool`/溢出 → `CODE_ADAPTER_VALUE_INVALID`）；`suppressed`/`withdrawn` 须 `value` 为空；
  5. 重复逻辑键 `(series_id, obs_date)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  6. 构造严格三等式 `MacroObservation(series_id=series_id, period_start=obs_date, period_end=obs_date, release_id=release_id, status=status, source_locator=locator, value=value, observation_date=obs_date)`，经 `gates.check_macro_observation_row(row)` 复核；按 `row.business_key()` 排序返回。

#### (6) `parse_yield_calendar_archive`（拟新增）

```python
def parse_yield_calendar_archive(
    artifact: RawArtifact,
    *,
    require_verifiable: bool = False,
    allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES,
) -> tuple[TradingCalendarEntry, ...]:
    """解析债市交易日历离线归档（CSV/JSON），返回按 business_key() 排序的 TradingCalendarEntry 元组。"""
```

- **逐条必填键（7 项）**：`("calendar_version", "series_id", "calendar_date", "expected_value", "basis", "coverage_start", "coverage_end")`。
- **校验逻辑**（与 `fx_adapter.parse_trading_calendar_archive` 同级严格，独立于 `fx_monthly.RULES`）：
  - `calendar_version`、`basis` 须为非空 `str`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `series_id` 须在 `allowed_series` 内（默认 `(CN10Y, US10Y)`，否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - `calendar_date`、`coverage_start`、`coverage_end` 严格 ISO 日期，且 `coverage_start <= calendar_date <= coverage_end`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `expected_value`：CSV 仅接受不区分大小写的 `"true"`/`"false"`，JSON 仅接受原生 `bool`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `require_verifiable=True` 时，若 `basis.strip().lower()` 命中 `fx_monthly._GENERIC_CAL_BASIS` 或含 `"synthetic"`/`"fixture"`，抛 `CODE_ADAPTER_BASIS_MISMATCH`；
  - 重复 `(calendar_version, series_id, calendar_date)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  - 逐行经 `gates.check_calendar_row(entry)` 复核；按 `entry.business_key()` 排序返回。

#### (7) `PublishedMacroBatches` 与 `publish_macro_archive_batches`（拟新增）

```python
@dataclass(frozen=True)
class PublishedMacroBatches:
    """宏观与 10Y 利差离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest | None
    series_manifest: ParquetManifest | None
    calendar_manifest: ParquetManifest | None
    observation_manifest: ParquetManifest | None
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def publish_macro_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release] = (),
    series_rows: Sequence[MacroSeries] = (),
    calendar_entries: Sequence[TradingCalendarEntry] = (),
    observations: Sequence[MacroObservation] = (),
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedMacroBatches:
```

- **前置校验**：
  - `batch_prefix` 匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$` 且不以 `.staging-` 开头 → 否则 `CODE_ADAPTER_VALUE_INVALID`；
  - `published_at` 须为带时区 `datetime` → 否则 `CODE_ADAPTER_RELEASE_INVALID`；
  - `releases`、`series_rows`、`calendar_entries`、`observations` 均须为非 `str`/`bytes` 序列 → 否则 `CODE_ADAPTER_VALUE_INVALID`；
  - `series_rows`、`calendar_entries`、`observations` 不得同时为空 → 否则 `CODE_ADAPTER_VALUE_INVALID`；
  - 若 `observations` 非空而 `releases` 为空 → `CODE_ADAPTER_VALUE_INVALID`；
  - 若 `series_rows` 与 `observations` 同时非空，校验每条观测的 `obs.series_id` 均存在于 `{s.series_id for s in series_rows}`，缺失则抛 `CODE_ADAPTER_BASIS_MISMATCH`。
- **固定发布顺序与清单元数据**（完全复用 `parquet_batch.publish_parquet_batch`）：
  1. 若 `releases` 非空：`core.release`（`batch_id=f"{batch_prefix}-release"`，按 `business_key()` 排序）；
  2. 若 `series_rows` 非空：`macro.series`（`batch_id=f"{batch_prefix}-series"`，按 `business_key()` 排序，不传 `release_batches`）；
  3. 若 `calendar_entries` 非空：`ref.trading_calendar`（`batch_id=f"{batch_prefix}-calendar"`，按 `business_key()` 排序，不传 `release_batches`）；
  4. 若 `observations` 非空：`macro.observation`（`batch_id=f"{batch_prefix}-observation"`，按 `business_key()` 排序，强制传 `release_batches=(release_manifest.path,)`）；
  5. `batch_dirs` 仅收录实际发布的批次路径（固定按上述顺序）；`PublishError` 与 `GateError` 一律原样透传。

---

## 5. Part C：D6b 复审两条 Suggestion 收口明细

### 5.1 `src/domains/rmb_fx/safe_adapter.py` 最小防御性修改（建议 1）与附录位移清单

仅做 3 处极端入参防御，不改任何正常行为、不新增错码：

| 修改点 | 当前位置（`049fc3ae`） | 精确改法 |
|---|---|---|
| 1. `safe_amount_to_mn` 捕获超大 `int` `OverflowError` | `L132-135` | 将 `number = float(amount)` 改为 `try: number = float(amount)` / `except OverflowError as exc: raise AdapterError(CODE_ADAPTER_VALUE_INVALID, f"SAFE 金额超出浮点范围: {amount!r}") from exc` |
| 2. `check_safe_subitem_reconciliation` 归一 `parent_item` | `L498-507` | 校验非空后紧接 `parent_item = parent_item.strip()`，确保 `text == parent_item`（子项冲突判重）、`needed = [parent_item, *children]` 与 `bucket[parent_item]` 均使用去空白后的键名 |
| 3. 两勾稽函数并检有限实数 | `L542-555`、`L595-607`（新增私有 `_as_finite_float` 辅助，位于两勾稽函数之前如 `L485` 附近） | 对 `parent_val`、`child_vals` 及 `customer`/`bank_self`/`all_row` 金额统一经 `_as_finite_float` 校验（拒 `None`/`bool`/非实数/`OverflowError`/`NaN`/`Inf`，一律抛 `CODE_ADAPTER_VALUE_INVALID`），并对 `total` 与 `diff` 复核 `math.isfinite`（防止未过 `gates` 的 `NaN` 导致 `diff > tol` 静默返回 `False`） |

- **受位移影响的 6 条既有附录 A 行（实现定稿后必须按最终源码 AST 精确重算同步）**：
  - 未位移（位于 `L133` 之前，预计保持不变，仍须 AST 复核）：`safe_adapter.py:1`、`SAFE_UNIT_FACTORS`（`:56`）、`ALLOWED_CROSSBORDER_SCOPES`（`:73`）、`def safe_amount_to_mn`（`:108`）；
  - **必位移（位于 `L133` 之后，6 条）**：
    1. `def parse_safe_crossborder_archive`（原 `:319`）
    2. `def parse_safe_conversion_archive`（原 `:389`）
    3. `def check_safe_subitem_reconciliation`（原 `:486`）
    4. `def check_safe_scope_reconciliation`（原 `:557`）
    5. `PublishedSafeBatches`（原 `:613-620`）
    6. `def publish_safe_archive_batches`（原 `:623`）

### 5.2 `tests/test_rmb_fx_safe_adapter.py` 最小修改（建议 2 + 建议 1 回归）

**硬约束**：既有 15 条 `test_d6b_*` 零删除、零放宽。

1. **建议 2 清理**：删除 `_build_world`（现 `L756`）返回字典中未使用的 `"safe_specs": None` 键；
2. **建议 1 精简回归测试（末尾新增 3 条，统一前缀 `test_d6c_s1_`）**：

| # | 新增用例名 | 核心断言要点 |
|---|---|---|
| 16 | `test_d6c_s1_safe_amount_to_mn_huge_int_overflow_maps_to_value_invalid` | 对 `10**400` 与 `-(10**400)` 调用 `safe_amount_to_mn(..., original_unit="亿元", currency="CNY")`，断言抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID)`（而非原生 `OverflowError`） |
| 17 | `test_d6c_s1_subitem_reconciliation_strips_parent_item` | `parent_item="  total  "` 与规范分项调用 `check_safe_subitem_reconciliation(..., require_complete=True)` 正常通过；分项超差准确报 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；`child_items=(" total ",)` 撞名报 `CODE_ADAPTER_VALUE_INVALID` |
| 18 | `test_d6c_s1_reconciliation_rejects_non_finite_amounts` | 构造绕过 `gates` 的含 `float("nan")` / `float("inf")` 金额行，断言 `check_safe_subitem_reconciliation` 与 `check_safe_scope_reconciliation` 均精准抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID)`（不因 `NaN > tol` 为 `False` 而静默放行） |

### 5.3 D6b `report.md` 行数勘误处置

- 严禁修改历史 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/report.md`；
- 在 D6c `report.md` 中单列一句说明：「勘误留痕：D6b `report.md` §2.2 记 `safe_adapter.py` 为 700 行，基准 `049fc3ae` 实测为 713 行（依 append-only 与冻结历史纪律未回改 D6b 归档）」。

---

## 6. Part B 端到端测试设计（`tests/test_rmb_fx_macro_adapter.py`）

### 6.1 模块结构、延迟导入与脱敏约束

- **顶层导入硬约束**：文件顶层**仅**导入 Python 标准库与 `pytest`；全部域模块通过 `_mod(name)`（`importlib.import_module("src.domains.rmb_fx." + name)`）延迟导入，确保负向对照 A 移除 `macro_adapter.py` 时零 collection error、16 条 `test_d6c_*` 逐条精准 `failed`。
- **归档样本**：全部 CSV/JSON/HTML/TXT 归档样本均在 `tmp_path` 现场生成，零外网访问，不提交静态外部归档文件；所有逻辑 `raw_uri` 使用 `archive://rmb-fx/...`，来源 URL 使用公开权威域名（如 `https://www.chinamoney.com.cn/...`、`https://www.safe.gov.cn/...`、`https://yield.chinabond.com.cn/...`、`https://home.treasury.gov/...`、`https://www.stats.gov.cn/...`），交付前全部经 `check_redaction` 实检零命中。

### 6.2 2026-10 `official v1` 第四章端到端数据锚点表

1. **FX 与 SAFE 归档**：沿用 D6a/D6b 已验证的 2026-09/2026-10 真实结构锚点（CFETS `103.77 / +0.55%`、`fx.usd_cny` `-0.98%`、SAFE 结售汇全口径 `+3,697.00 亿元` + 代客/银行自身三口径勾稽、SAFE 代客涉外收付款 `+5,170.00 亿元` + 4 分项勾稽，6/6 `verifiable_source`），截断时刻 `as_of = 2026-11-17T00:00:00+08:00`、`generated_at = 2026-11-17T09:00:00+08:00`。
2. **中美 10Y 国债日频收益率与债市交易日历（经 `macro_adapter` 解析发布，倒挂/负利差 + 共同观测日防跨日拼值）**：
   - 交易日历（`require_verifiable=True`）：
     - `cal-cn-bond-2026`（`yield.cn_10y`，`basis="中债估值中心 2026 年银行间债市交易日历"`）：2026-09 覆盖 `2026-09-01..2026-09-30`（`09-29`/`09-30` `true`）；2026-10 覆盖 `2026-10-01..2026-10-31`（`10-28`/`10-29`/`10-30` `true`）；
     - `cal-us-tsy-2026`（`yield.us_10y`，`basis="US Treasury and SIFMA 2026 bond market calendar"`）：2026-09 覆盖 `2026-09-01..2026-09-30`（`09-29`/`09-30` `true`）；2026-10 覆盖 `2026-10-01..2026-10-31`（`10-28`/`10-29` `true`，**`10-30` 为 `false`**）；
     - 共同观测日：2026-09 为 **`2026-09-30`**，2026-10 为 **`2026-10-29`**。
   - 日频收益率（`unit="pct"` / `"%"`，严格三等式 `period_start == period_end == observation_date`）：

| 月份 | 共同观测日 | `yield.cn_10y`（%） | `yield.us_10y`（%） | 派生利差 `cn - us`（bp） | 备注 |
|---|---|---:|---:|---:|---|
| 2026-09（基期） | `2026-09-30` | `2.1000` | `4.0500` | **`-195.00 bp`** | 倒挂基期 |
| 2026-10（当期） | `2026-10-29` | `2.1500` | `4.2800` | **`-213.00 bp`** | 倒挂当期；另附 `cn_10y` `2026-10-30 = 2.2000%` 验证绝不跨日拼接 |
| 两期变动 | — | — | — | **`-18.00 bp`** | 差值 `-213.00 - (-195.00) = -18.00 bp`（不做百分比） |

3. **宏观序列元数据（`macro.series`）与宏观观测（`macro.observation`）**：
   - 正常全就绪闭环（T-12）：`cn_cpi_yoy`（`M`/`yoy_pct`/`pct`/`NSA`，2026-09 `0.60` → 2026-10 `0.40`，`VERIFIED_DATE_ONLY` `2026-11-09` → `available_at=2026-11-10T00:00:00+08:00`）、`cn_pmi`（`M`/`level`/`index_pt`/`SA`，2026-09 `49.50` → 2026-10 `50.10`）均为 `reported`，全 4 域 `status == "ok"`、`advisories == ()`、`blockers == ()`。
   - 宏观多态 advisory 闭环（T-14）：`cn_cpi_yoy`（`reported` `0.40`）、`cn_pmi`（仅 2026-09 `49.50` 可见 → `pending_release` + 7 键 `prior_reference`）、`cn_ppi_yoy`（2026-10 v1 `-2.50` 后被 v2 `withdrawn` → `withdrawn`、`prior_reference=None`）、`cn_m2_yoy`（2026-10 `suppressed` → `suppressed`、`prior_reference=None`）。
   - `verify_snapshot_inputs` 核验（T-12）：7 个上游批次目录（`fx` 2 批 + `safe` 2 批 + `yield` 2 批 + `macro` 1 批）全部核验通过，返回精确 **7** 条 `BatchRef`；同时独立通过 `parquet_batch.read_macro_series` 校验 `macro.series` 元数据批次往返（且 `ViewStore` 拒收 `macro.series` 报 `VIEW_SCOPE_UNSUPPORTED`）。

### 6.3 16 条 `test_d6c_*` 用例清单（`tests/test_rmb_fx_macro_adapter.py`）

| # | 用例名 | 覆盖范围与核心断言要点 |
|---|---|---|
| 1 | `test_d6c_parse_macro_series_csv_and_json_roundtrip` | CSV 与 JSON（`list`/`{records:[...]}`）解析 `MacroSeries`（覆盖 `D`/`M`/`Q`/`E` 与 4 枚举、可选字段空串转 `None`、按 `business_key()` 排序、`gates.check_macro_series_row` 全过） |
| 2 | `test_d6c_parse_macro_series_fail_closed_enums_keys_and_duplicates` | 非法枚举 → `BASIS_MISMATCH`；空必填文本 → `VALUE_INVALID`；JSON 后续记录缺键/重复表头/空归档 → `PARSE_FAILED`；不支持 `media_type` → `FORMAT_UNSUPPORTED`；重复 `series_id` → `DUPLICATE_RECORD` |
| 3 | `test_d6c_parse_macro_observation_m_q_e_and_jan_feb_combined` | 带 `series_catalog` 解析单月 `M`、1–2 月合并期（平年 `02-28` 与闰年 `02-29`）、季度 `Q`、`E` 频生效日、负值/零/`-0.0 → 0.0`；验证额外派生列（`pp_change`/`mom_pct`/`spread_bp`）被忽略不落盘（精确 8 字段）；验证 CSV 空行物理行号 `csv:row=N` 对齐 |
| 4 | `test_d6c_parse_macro_observation_fail_closed_frequency_unit_status_and_duplicates` | 未登记 `series_id` / 频度与期间形状不符（`M` 给半月、`Q` 给单月、`E` 给跨日、`D` 缺 `observation_date`）/ 单位与 `series.unit` 不符（如 `pct` 给 `bp` 或 `亿元`）→ `BASIS_MISMATCH`；倒置区间、`observation_date` 越界、`reported` 缺值/NaN/Inf/bool/`10**400`、`suppressed`/`withdrawn` 带值 → `VALUE_INVALID`；重复逻辑键 → `DUPLICATE_RECORD`；JSON 后续记录缺键 → `PARSE_FAILED` |
| 5 | `test_d6c_parse_yield_daily_csv_and_json_strict_triple_equality_and_unit_gate` | CSV 与 JSON 解析 `yield.cn_10y`/`yield.us_10y`，覆盖 `YIELD_PCT_UNIT_ALIASES`（`pct`/`%`/`percent`/`percentage` 含大小写空白）与 `default_unit`；断言严格三等式 `period_start == period_end == observation_date`、忽略 `spread_bp` 派生列、CSV 空行物理行号对齐及 `suppressed`/`withdrawn` 合规行 |
| 6 | `test_d6c_parse_yield_daily_fail_closed_bp_decimal_non_daily_and_duplicates` | 拒收 `unit="bp"`/`"bps"`/`"decimal"`/未知单位/缺单位 → `BASIS_MISMATCH`（零静默换算）；拒收月均行 `period_start != observation_date` 或 `period_end != observation_date` → `BASIS_MISMATCH`；未知 `series_id` → `BASIS_MISMATCH`；`"2.15%"`/NaN/Inf/bool/`10**400`/`withdrawn` 带值 → `VALUE_INVALID`；重复 `(series_id, observation_date)` → `DUPLICATE_RECORD` |
| 7 | `test_d6c_parse_yield_calendar_csv_json_and_require_verifiable` | CSV（`true`/`false`）与 JSON（原生 `bool`）解析 `cal-cn-bond-2026`/`cal-us-tsy-2026`；`require_verifiable=True` 放行真实口径、拒绝占位/generic/synthetic/fixture → `BASIS_MISMATCH`；未知 `series_id` → `BASIS_MISMATCH`；日期越出覆盖窗 → `VALUE_INVALID`；重复键 → `DUPLICATE_RECORD`；JSON 后续缺键 → `PARSE_FAILED` |
| 8 | `test_d6c_macro_and_yield_dedup_new_duplicate_and_same_hash_conflict` | 串联 `compute_content_signature` + `dedup_decision` 覆盖 `MacroSeries`、`MacroObservation` 与债市 `TradingCalendarEntry`：首次 `DEDUP_NEW`、异 `release_id` 重解析同归档 `DEDUP_DUPLICATE`、同 `raw_sha256` 异载荷抛 `CODE_ADAPTER_AMBIGUOUS_RECORD` |
| 9 | `test_d6c_publish_macro_archive_batches_full_partial_and_fail_closed` | 4 批次全发布（`release`/`series`/`calendar`/`observation`）并经 `read_macro_series` / `load_batch` / `ViewStore.load` / `YieldSpreadStore.load` 校验（且确认 `ViewStore` 拒收 `macro.series`）；元数据单发（仅 `series` 或仅 `calendar` 无 `releases`）；修订批次仅发 `release` + `observation`；全空/观测缺 `releases`/非法 `batch_prefix` → `VALUE_INVALID`；naive `published_at` → `RELEASE_INVALID`；观测 `series_id` 未登记在同发 `series_rows` → `BASIS_MISMATCH`；重复前缀透传 `PublishError("BATCH_EXISTS")` |
| 10 | `test_d6c_monthly_report_step_rate_jan_feb_combined_and_pp_change_via_adapter` | 经 `macro_adapter` 发布并加载 `ViewStore` → `MonthlyReport`：验证 `E` 频政策利率两段选版（撤回不复活、`suppressed` 不回退）、1–2 月合并期 `get_jan_feb_combined` 与 2 月单月 `get` 严格隔离、以及 `compute_pp_change` 百分点变动（`unit="pp"`） |
| 11 | `test_d6c_yield_spread_positive_inverted_and_cross_zero_diff_no_pct` | 经 `macro_adapter` 发布并加载 `YieldSpreadStore`：验证正利差（`+50.00 bp`）、倒挂负利差（`-213.00 bp`）、跨零两期差值（`-263.00 bp`，不做百分比）及 CN 10-30 有报价但 US 休市时精确选 `2026-10-29` 不跨日拼值 |
| 12 | `test_d6c_e2e_official_v1_chapter4_full_normal_and_inverted_spread` | 完整四域（`fx_adapter`+`safe_adapter`+`macro_adapter`）2026-10 `official v1` 闭环：`build_report_snapshot` → `write_report_snapshot` → `verify_snapshot_inputs`（精确 7 条 `BatchRef`）→ `render_report` → `write_rendered_report` → `verify_rendered_report`；断言 `snapshot_status == "ready"`、`blockers == ()`、`advisories == ()`、第四章 4.1 精确含 `2026-10-29` / `2.1500%` / `4.2800%` / `-213.00 bp` / `-195.00 bp` / `-18.00 bp` / `YIELD_NO_STITCH_DISCLAIMER` 且无 `**利差状态与原因**`、4.2 精确含 `cn_cpi_yoy` `0.40` 与 `cn_pmi` `50.10`、`checklist.json` 原始浮点精确、6/6 `verifiable_source` 无合成警示 |
| 13 | `test_d6c_e2e_official_v1_yield_advisories_missing_calendar_suppressed_withdrawn` | 逐一验证 5 种 `yield_spread` 可选域异常在 `official v1` 中的 advisory 策略：① 共同观测日缺报价（`OBSERVATION_MISSING`，有前日报价不拼值）；② 基期缺报价（`BASE_OBSERVATION_MISSING`，当期 `-213.00 bp` 仍保留渲染，仅变动标 blocked）；③ 日历未覆盖/无共同交易日（`CALENDAR_UNCOVERED`）；④ 源端屏蔽（`OBSERVATION_SUPPRESSED`）；⑤ 最新版本撤回（`OBSERVATION_WITHDRAWN`，不复活旧版本）。全部断言 `sections["yield_spread"]["status"] == "advisory"`、`snapshot_status == "ready"`、`blockers == ()`、`advisories` 含精确错码、`render_report` 出稿含 `**利差状态与原因**` |
| 14 | `test_d6c_e2e_official_v1_macro_advisories_missing_withdrawn_suppressed` | 在 `official v1` 中验证 `macro` 4 指标并存：`cn_cpi_yoy`（`reported` `0.40`）、`cn_pmi`（`pending_release` + 7 键 `prior_reference` `2026-09-01 = 49.50` / `非本月值`）、`cn_ppi_yoy`（最新 `withdrawn`，`prior_reference=None` 不复活旧值）、`cn_m2_yoy`（`suppressed`，`prior_reference=None` 不补零）；断言 `sections["macro"]["status"] == "advisory"`、`snapshot_status == "ready"`、`advisories` 精确含 3 类 `MACRO_OBSERVATION_*` 码、Markdown 准确渲染三种状态标签与上期参考 |
| 15 | `test_d6c_e2e_official_v1_ambiguous_same_available_at_blocks_yield_and_macro` | 同刻异载荷 Fail-Closed 阻断对照：① 利差侧同 `available_at` 双版本异值 → `sections["yield_spread"]["status"] == "blocked"`、`snapshot_status == "blocked"`、`blockers` 含 `YIELD_SPREAD_AMBIGUOUS`，落盘（`allow_blocked=True`）后 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`；② 宏观侧同 `available_at` 双版本异值 → `sections["macro"]["status"] == "blocked"`、`snapshot_status == "blocked"`、`blockers` 含 `AVAILABLE_AT_AMBIGUOUS`，落盘后 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT` |
| 16 | `test_d6c_e2e_official_v1_chapter4_byte_for_byte_determinism` | 两独立 `tmp_path` 以相同离线归档与固定时点重跑完整四域 `official v1` 闭环，断言 `snapshot_dir` 与 `render_dir` 全文件逐字节一致，`manifest_sha256`、`markdown_bytes`、`checklist_bytes`、`render_sha256` 完全相等 |

---

## 7. 测试与附录 A 计数精确推算

### 7.1 测试分组精确计数（九组基线 + 新增组 = 10 组）

| 组别 | 测试范围 | `049fc3ae` 基线 | 本任务新增 | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py` | 7 | +0 | **7** |
| ② | `tests/test_rmb_fx_renderer.py` | 20 | +0 | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 39 | +0 | **39** |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_spec_traceability.py`（零改动） | 12 | +0 | **12** |
| ⑥ | `tests/test_rmb_fx_fx_adapter.py`（零改动） | 19 | +0 | **19** |
| ⑦ | `tests/test_rmb_fx_safe_adapter.py`（Part C 清理 + 3 条 `test_d6c_s1_*`） | 15 | **+3** | **18** |
| ⑧ | **新增**：`tests/test_rmb_fx_macro_adapter.py`（16 条 `test_d6c_*`） | 0 | **+16** | **16** |
| ⑨ | `tests/test_rmb_fx_*.py`（CI Step 6） | 345 | **+19** | **364** |
| ⑩ | `tests/` 全量（CI Step 7，含 25 条非 `rmb_fx` 用例） | 370 | **+19** | **389** |

自洽校验：`15 + 3 = 18`；`3 + 16 = 19`；`345 + 19 = 364`；`370 + 19 = 389`；`389 - 364 = 25`。

### 7.2 规范附录 A 分类精确计数

| 类别 | `049fc3ae` 基线 | 本任务新增 | 同步后精确总数 | 说明 |
|---|---:|---:|---:|---|
| `模块路径` | 17 | **+1** | **18** | 新增 `macro_adapter.py` |
| `对象与字段` | 25 | **+1** | **26** | 新增 `PublishedMacroBatches`（6 字段） |
| `枚举与常量` | 31 | **+3** | **34** | 新增 `DEFAULT_YIELD_SERIES`、`YIELD_PCT_UNIT_ALIASES`、`MACRO_UNIT_ALIASES` |
| `错码` | 209 | **+0** | **209** | 全复用 `adapter_base.py` 既有 14 个 `CODE_ADAPTER_*`（`macro_adapter.py` / `safe_adapter.py` 均为 0） |
| `公式与门禁` | 36 | **+5** | **41** | 新增 `macro_adapter.py` 5 个 `def <fn>` 入口 |
| **合计** | **318** | **+10** | **328** | `18 + 26 + 34 + 209 + 41 = 328` |

---

## 8. 规范同步清单（`docs/spec/unified_spec_v1_1.md`）

严格遵守 `tests/test_rmb_fx_spec_traceability.py`（零改动）全部护栏规则：模块路径双向一致、全文 `*.py:line` 有效且不越界、附录零重复、符号/字段/错码在声明行段命中、`def <fn>` 在对应 `§` 正文章节命中、`suggest_appendix_updates(...) == []`、`check_redaction == []`。

### 8.1 正文最小同步（不改既有 Phase 1a 业务口径）

1. **§2.2（现 `L50-52`）**：
   - 将 Phase 1b 离线解析适配器列表补充为：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`（均为纯离线本地归档解析，不含外网抓取）；
   - 将文件总数更新为：`（18 个文件，含 Phase 1b 纯离线归档解析适配器 4 个）`。
2. **§2.3（现 `L70`）**：
   - 依赖方向约束更新为：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py` 与 `macro_adapter.py` 只依赖标准库与 Canonical 发布 / 只读口径契约，不导入报告层或渲染层，不执行任何外网 I/O。
3. **§8.3.1（现 `L259-263`）**：
   - 标题扩展为 `### 8.3.1 Phase 1b 离线解析适配器进展（Task D6a–D6c，纯离线）`；
   - 新增 D6c 落地说明，**显式写出全部 5 个新入口函数名**（满足 `check_symbol_hits` 对 `§8` 章节归属的校验）：`macro_adapter.py`（`parse_macro_series_archive`、`parse_macro_observation_archive`、`parse_yield_daily_archive`、`parse_yield_calendar_archive`、`publish_macro_archive_batches`），明确复用 `adapter_base.py` 既有 14 个受控错码、严格日频三等式与不静默单位换算；
   - 更新「仍未授权」清单：移除宏观与 10Y 利差适配器（D6c），保留外网抓取 / 重试 / 调度、同刻在岸 / 离岸价差（D6d）、生产目录写入、镜像构建与定时任务。

### 8.2 附录 A 新增行清单（+10 行，追加于表末 `L590` 之后）与位移更新清单

**新增 10 行（`<l>` / `<s-e>` 须于代码定稿后按最终源码 AST 实算精确填入）**：

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处模板 |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/macro_adapter.py` | 宏观序列元数据、宏观观测、中美 10Y 日频收益率与债市交易日历纯离线归档解析及标准 Parquet 批次发布 | `src/domains/rmb_fx/macro_adapter.py:1` |
| 对象与字段 | §3 | `PublishedMacroBatches`（6 字段） | `release_manifest`、`series_manifest`、`calendar_manifest`、`observation_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/macro_adapter.py:<s-e>` |
| 枚举与常量 | §3 | `DEFAULT_YIELD_SERIES` | `yield.cn_10y`、`yield.us_10y`（中美 10Y 收益率默认序列白名单） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 枚举与常量 | §4 | `YIELD_PCT_UNIT_ALIASES` | `pct`、`%`、`percent`、`percentage`（收益率纯百分数恒等别名，拒绝 `bp` 与小数静默换算） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 枚举与常量 | §4 | `MACRO_UNIT_ALIASES` | 宏观观测受控恒等单位映射表（`MappingProxyType`，仅同名映射到 `Unit`，不做数量级换算） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_macro_series_archive` | `macro.series` 元数据离线归档解析（CSV/JSON、四枚举校验、经 `gates.check_macro_series_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_macro_observation_archive` | `macro.observation` 离线归档解析（支持 `M`/`Q`/`E`/`D` 与 1–2 月合并期、频率×期间对齐、不落派生列、经 `gates.check_macro_observation_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_yield_daily_archive` | 中美 10Y 国债日频收益率离线归档解析（严格三等式 `period_start == period_end == observation_date`、仅接受 `YIELD_PCT_UNIT_ALIASES` 不静默换算、不落利差列） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_yield_calendar_archive` | 债市交易日历离线归档解析（CSV/JSON、覆盖窗校验、`require_verifiable` 占位拦截、经 `gates.check_calendar_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:<l>` |
| 公式与门禁 | §8 | `def publish_macro_archive_batches` | 串联 `publish_parquet_batch` 按 `core.release` → `macro.series` → `ref.trading_calendar` → `macro.observation` 顺序发布标准 Parquet 批次 | `src/domains/rmb_fx/macro_adapter.py:<l>` |

**因 Part C 防御性微调须同步重算的既有附录 A 行（`safe_adapter.py` 共 6 条，以最终 AST 实算为准）**：
- `PublishedSafeBatches`（原 `safe_adapter.py:613-620`）
- `def parse_safe_crossborder_archive`（原 `safe_adapter.py:319`）
- `def parse_safe_conversion_archive`（原 `safe_adapter.py:389`）
- `def check_safe_subitem_reconciliation`（原 `safe_adapter.py:486`）
- `def check_safe_scope_reconciliation`（原 `safe_adapter.py:557`）
- `def publish_safe_archive_batches`（原 `safe_adapter.py:623`）

---

## 9. 负向对照方案（三组独立 `mktemp -d` 副本，零主工作区污染）

所有负向对照严禁修改主工作区文件，必须在独立 `mktemp -d` 副本与冻结镜像下执行并在末尾立即 `rm -rf` 清理：

### 9.1 对照 A：删除 `macro_adapter.py` → `test_rmb_fx_macro_adapter.py` 全部精准 `failed`（零 collection error）

```bash
TMP_A=$(mktemp -d /tmp/negctl_d6c_a.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_A"/
rm -f "$TMP_A/src/domains/rmb_fx/macro_adapter.py"

docker run --rm --network none -v "$TMP_A":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_macro_adapter.py"; echo "NEGCTL_A_EXIT=$?"

rm -rf "$TMP_A"
```

- **期望输出**：精确 **`16 failed`**（`0 passed, 0 skipped, 0 errors`），退出码 **`NEGCTL_A_EXIT=1`**，**零 collection error**。

### 9.2 对照 B：回退 `safe_adapter.py` 至 `049fc3ae` → D6b 建议 1 新增防御回归精准 `failed`

```bash
TMP_B=$(mktemp -d /tmp/negctl_d6c_b.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_B"/
git -C "$TMP_B" checkout 049fc3aeaa4130aa0a319ce1195804b57f2b69f8 -- src/domains/rmb_fx/safe_adapter.py

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py"; echo "NEGCTL_B_ALL_EXIT=$?"

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py -k d6c_s1_"; echo "NEGCTL_B_SUB_EXIT=$?"

rm -rf "$TMP_B"
```

- **期望输出**：
  - 全文件：精确 **`3 failed, 15 passed`**（`0 skipped, 0 errors`，`NEGCTL_B_ALL_EXIT=1`）；
  - 定向 `-k d6c_s1_`：精确 **`3 failed, 15 deselected`**（`0 errors`，`NEGCTL_B_SUB_EXIT=1`）。

### 9.3 对照 C：回退 `docs/spec/unified_spec_v1_1.md` 至 `049fc3ae` → `test_rmb_fx_spec_traceability.py` 精准失败

```bash
TMP_C=$(mktemp -d /tmp/negctl_d6c_c.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_C"/
git -C "$TMP_C" checkout 049fc3aeaa4130aa0a319ce1195804b57f2b69f8 -- docs/spec/unified_spec_v1_1.md

docker run --rm --network none -v "$TMP_C":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"; echo "NEGCTL_C_EXIT=$?"

rm -rf "$TMP_C"
```

- **期望输出**：精确 **`2 failed, 10 passed`**（`0 skipped, 0 errors`，`NEGCTL_C_EXIT=1`），精准失败于：
  1. `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（捕获附录 A 缺失新模块 `macro_adapter.py`）；
  2. `test_d5_1_appendix_a_symbol_and_range_hits`（捕获 Part C 修改 `safe_adapter.py` 引起的 6 条既有附录行号漂移）。
  （本轮零新增错码，故 `test_d5_1_ast_error_codes_bidirectional_parity` 保持通过。）

---

## 10. 验收标准（AC-1 ~ AC-13）

`report.md` 必须严格逐条沿用 `AC-1` ~ `AC-13` 原始编号，**严禁合并、删减或重排**，每条须附真实可复现命令与输出证据：

- **AC-1（路径范围与禁改边界）**：`git diff --name-only 049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD` 仅落于允许 6 处路径（且 `request.md` 与 `plan.md` 零改动）；14 个 Phase 1a 核心模块 + `adapter_base.py` + `fx_adapter.py`（共 16 个既有模块）零改动；除 `tests/test_rmb_fx_safe_adapter.py` 外的 27 个既有测试文件（**含 `tests/test_rmb_fx_spec_traceability.py` 与 `tests/test_rmb_fx_fx_adapter.py`**）及 `tests/fixtures/` 零改动；`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`（含 D6a/D6b 全部归档）零改动；无新增第三方依赖；`grep` 检查 `macro_adapter.py` / `safe_adapter.py` 零网络库导入与调用。
- **AC-2（五项决策 D6c-1 ~ D6c-5 落地）**：单模块 `macro_adapter.py` 承载宏观与 10Y 利差 + 日历；零新增错码且 `scan_error_codes_ast(macro_adapter.py) == {}`；收益率仅接受 `YIELD_PCT_UNIT_ALIASES` 拒 `bp`/小数；`series_catalog` 下强校验 `D`/`M`（含 1–2 月合并期）/`Q`/`E` 期间形状；Part C 落于 `safe_adapter.py` 与 `test_rmb_fx_safe_adapter.py` 且不回改历史 `report.md`。
- **AC-3（`macro.series` 与 `macro.observation` 解析完备性）**：`parse_macro_series_archive` 与 `parse_macro_observation_archive` 完整支持 CSV（`reader.line_num` 物理行号，空行不偏移）与 JSON（逐条必填键），覆盖四枚举、`M`/`Q`/`E`/`D` 与 1–2 月合并期（平年/闰年）、状态一致性、重复键 `DUPLICATE_RECORD`、恒等单位校验与逐行 `gates` 复核，绝不落盘任何派生列。
- **AC-4（10Y 日频收益率与债市日历解析完备性）**：`parse_yield_daily_archive` 强制三等式 `period_start == period_end == observation_date`、拦截月均行、仅接受 `YIELD_PCT_UNIT_ALIASES`（拒 `bp`/小数/缺失单位报 `BASIS_MISMATCH`）、绝不落盘 `spread_bp`；`parse_yield_calendar_archive` 支持 CSV/JSON、`require_verifiable=True` 拒占位 `basis`、覆盖窗校验与 `gates.check_calendar_row` 复核。
- **AC-5（去重与标准 Parquet 批次发布封装）**：`compute_content_signature` + `dedup_decision` 在 `MacroSeries`/`MacroObservation`/`TradingCalendarEntry` 上验证 `DEDUP_NEW`/`DEDUP_DUPLICATE`/同哈希异载荷阻断；`PublishedMacroBatches` + `publish_macro_archive_batches` 支持 4 批全发、元数据单发与观测修订单发、观测缺 `releases` 与未登记 `series_id` 拦截、`PublishError` 透传，且 `read_macro_series` / `ViewStore` / `YieldSpreadStore` 回读验证完整。
- **AC-6（`MonthlyReport` 与 `YieldSpreadStore` 专项口径直连）**：经 `macro_adapter` 产物直连验证 `E` 频政策利率两段选版（撤回不复活、`suppressed` 不回退）、1–2 月合并期与 2 月单月隔离、`pp_change` 百分点变动、正利差 / 倒挂负利差 / 跨零 bp 差值（不做百分比）与共同观测日防跨日拼值。
- **AC-7（Part C D6b 建议 1 与建议 2 收口）**：`safe_adapter.py` 完成 3 处极端入参防御（`OverflowError` → `VALUE_INVALID`、`parent_item.strip()`、两勾稽函数并检 `math.isfinite`）；`tests/test_rmb_fx_safe_adapter.py` 移除 `_build_world` 未用键 `"safe_specs": None` 并新增 3 条 `test_d6c_s1_*` 回归全部通过（18 passed），既有 15 条零放宽；D6c `report.md` 记录 D6b `report.md` 行数勘误且历史归档零改动。
- **AC-8（2026-10 `official v1` 月报第四章端到端与全部门禁验收）**：`tests/test_rmb_fx_macro_adapter.py` 16 条 `test_d6c_*`（延迟导入、全 `tmp_path` 动态生成）全绿；四域正常闭环（倒挂利差 `-213.00 bp`、变动 `-18.00 bp`、共同观测日 `2026-10-29`、`verify_snapshot_inputs` 返回 7 条 `BatchRef`、6/6 `verifiable_source` 无合成警示、`checklist.json` 精确、逐字节确定性）+ 5 种 `yield_spread` advisory + 3 种 `macro` advisory（含 7 键 `prior_reference` 与 `withdrawn`/`suppressed` `prior_reference=None`）+ 同刻异载荷 `YIELD_SPREAD_AMBIGUOUS` / `AVAILABLE_AT_AMBIGUOUS` blocker（`render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`）全部通过。
- **AC-9（负向对照 A / B / C 精准生效）**：在独立 `mktemp -d` 副本执行并清理：对照 A 精确 `16 failed`（`NEGCTL_A_EXIT=1`，0 collection error）；对照 B 全文件精确 `3 failed, 15 passed` 且 `-k d6c_s1_` 精确 `3 failed, 15 deselected`；对照 C 精确 `2 failed, 10 passed`（`NEGCTL_C_EXIT=1`）；临时副本零残留，主工作区零污染。
- **AC-10（本地隔离全组测试全绿与精确计数）**：在冻结镜像 `--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp` 下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`，精确计数：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / `spec_traceability` **12** / `fx_adapter` **19** / `safe_adapter` **18** / 新增 `macro_adapter` **16** / `tests/test_rmb_fx_*.py` **364** / `tests/` 全量 **389**。
- **AC-11（规范 v1.1 同步与追踪 CI 全绿）**：`docs/spec/unified_spec_v1_1.md` 完成 §2.2 / §2.3 / §8.3.1 与附录 A 更新（总行 `318 → 328`，精确分类：`模块路径 18 / 对象与字段 26 / 枚举与常量 34 / 错码 209 / 公式与门禁 41`），`safe_adapter.py` 6 条位移行号与 `macro_adapter.py` 10 条新行均与最终 AST 对齐，`tests/test_rmb_fx_spec_traceability.py` 零改动精确 `12 passed` 且 `suggest_appendix_updates(...) == []`。
- **AC-12（全量脱敏红线零命中）**：全部新增/修改实现文件、`git diff 049fc3ae..impl_sha` 以及本轮 `request.md`、`plan.md`、`report.md` 经 `check_redaction` 扫描均为 `[]`。
- **AC-13（双绿 CI 门槛、交付拆分与合并纪律）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`impl_sha` 与 `report_sha` 严格分离（`impl_sha..report_sha` 仅改动 `.ai/tasks/20261215-rmb-fx-adapter-macro-yield/`）；`report.md` 严格沿用 `AC-1` ~ `AC-13` 原始编号、含手写四段（`plan_decisions` / `new_modules` / `negative_control` / `deviations`）并遵守 append-only 纪律；作者 `hermes <hermes@local>`，评审方 `agy <agy@local>`；合并仅由用户明确授权后保留 **merge commit**（禁止 squash merge）。

---

## 11. 本地验证命令与期望输出

全部命令在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`（不挂载生产数据目录）下针对 `impl_sha` 执行：

```bash
# 0. 记录 40 位 impl_sha、改动文件列表与容器依赖版本
git rev-parse HEAD
git diff --name-only 049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. policy_events（期望：7 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py"

# 2. renderer（期望：20 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py"

# 3. report_snapshot（期望：39 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 4. 既有定向基线（期望：71 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py"

# 5. 规范追踪测试（零改动；期望：12 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"

# 6. CFETS/FX 适配器测试（零改动；期望：19 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py"

# 7. SAFE 适配器测试（Part C 清理 + 3 条建议 1 回归；期望：18 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py"

# 8. 新增宏观与 10Y 利差适配器 + 第四章端到端测试（期望：16 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_macro_adapter.py"

# 9. rmb_fx 全量回归（对应 CI Run rmb_fx tests；期望：364 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 10. 仓库全量回归（对应 CI Run full test suite；期望：389 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"

# 11. 禁改边界零改动检查 + 零网络导入检查
git diff --name-only 049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD -- \
  requirements.txt .github/workflows/ci.yml tests/fixtures/ \
  tests/test_rmb_fx_spec_traceability.py tests/test_rmb_fx_fx_adapter.py \
  src/domains/rmb_fx/__init__.py src/domains/rmb_fx/adapter_base.py \
  src/domains/rmb_fx/contracts.py src/domains/rmb_fx/fx_adapter.py \
  src/domains/rmb_fx/fx_monthly.py src/domains/rmb_fx/gates.py \
  src/domains/rmb_fx/monthly.py src/domains/rmb_fx/parquet_batch.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/publish.py \
  src/domains/rmb_fx/renderer.py src/domains/rmb_fx/report_snapshot.py \
  src/domains/rmb_fx/safe_view.py src/domains/rmb_fx/versioning.py \
  src/domains/rmb_fx/view.py src/domains/rmb_fx/yield_spread.py
git diff --name-only 049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD -- tests/ \
  | grep -Ev '^tests/(test_rmb_fx_macro_adapter|test_rmb_fx_safe_adapter)\.py$' || echo "ONLY_ALLOWED_TEST_FILES"
git diff --name-only 049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD -- .ai/ \
  | grep -Ev '^\.ai/tasks/20261215-rmb-fx-adapter-macro-yield/' || echo "ONLY_CURRENT_TASK_DIR"
grep -rnE "socket|urllib|requests|httpx|aiohttp|\bhttp\b" \
  src/domains/rmb_fx/macro_adapter.py src/domains/rmb_fx/safe_adapter.py \
  || echo "NO_NET_MATCH"

# 12. 附录 A 分类计数核验 + suggest_appendix_updates 为空 + 全量脱敏扫描（含 diff 与 .ai 文档）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c '
import subprocess
from collections import Counter
from pathlib import Path
from tests.test_rmb_fx_spec_traceability import (
    check_redaction, load_spec_text, parse_appendix_rows, scan_error_codes_ast, suggest_appendix_updates,
)

spec_path = Path("docs/spec/unified_spec_v1_1.md")
rows, errs = parse_appendix_rows(load_spec_text(spec_path))
assert not errs, errs
counts = Counter(r.category for r in rows)
expected = {"模块路径": 18, "对象与字段": 26, "枚举与常量": 34, "错码": 209, "公式与门禁": 41}
assert len(rows) == 328 and dict(counts) == expected, (len(rows), dict(counts))
ast_codes = scan_error_codes_ast(Path("src/domains/rmb_fx"))
assert len(ast_codes.get("adapter_base.py", {})) == 14
assert len(ast_codes.get("fx_adapter.py", {})) == 0
assert len(ast_codes.get("safe_adapter.py", {})) == 0
assert len(ast_codes.get("macro_adapter.py", {})) == 0
suggestions = suggest_appendix_updates(spec_path, Path("src/domains/rmb_fx"))
assert suggestions == [], suggestions
print("APPENDIX_COUNT_OK 328 err=209 SUGGESTIONS_EMPTY")

targets = [
    spec_path,
    Path("src/domains/rmb_fx/safe_adapter.py"),
    Path("src/domains/rmb_fx/macro_adapter.py"),
    Path("tests/test_rmb_fx_safe_adapter.py"),
    Path("tests/test_rmb_fx_macro_adapter.py"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/request.md"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/plan.md"),
]
report = Path(".ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/report.md")
if report.is_file():
    targets.append(report)
for target in targets:
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
diff_text = subprocess.check_output(
    ["git", "diff", "049fc3aeaa4130aa0a319ce1195804b57f2b69f8..HEAD"], text=True
)
diff_hits = check_redaction(diff_text)
assert not diff_hits, f"impl_diff: {diff_hits}"
print("REDACTION_CLEAN")
'
```

---

## 12. 交付与评审纪律

### 12.1 提交拆分与 PR 流程

1. **实现提交（`impl_sha`）**：仅包含 5 个允许实现文件：
   - `src/domains/rmb_fx/macro_adapter.py`
   - `src/domains/rmb_fx/safe_adapter.py`
   - `tests/test_rmb_fx_macro_adapter.py`
   - `tests/test_rmb_fx_safe_adapter.py`
   - `docs/spec/unified_spec_v1_1.md`
   （建议提交信息：`feat(rmb_fx): add macro and 10Y yield offline adapter, chapter 4 official v1 e2e and close D6b review items (Task D6c)`）。第 9 节全部负向对照与第 11 节全部本地隔离测试均针对 `impl_sha` 执行并记录完整 40 位 SHA。
2. **报告提交（`report_sha`）**：在 `impl_sha` 之上单独提交 `.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/` 交接产物（含 `report.md`，**严禁**回改 `request.md` 与 `plan.md`；建议提交信息：`docs(ai): round-01 implementation report for 20261215-rmb-fx-adapter-macro-yield`）。确保 `git diff --name-only impl_sha..report_sha` 仅含该任务目录文件，符合 `.ai/policies/ci-gate.md` §2.3。
3. **PR 与合并纪律**：推送 `feat/rmb-fx-adapter-macro-yield` 并创建面向 `main` 的 PR；待 GitHub Actions `CI / test` 在最新 `pr_head_sha` 双步骤跑绿（`364 passed` / `389 passed`）后交 `agy` 独立评审并撰写 `review.md`；**合并仅由用户明确授权后保留 merge commit**（禁止 squash merge；若为 draft PR，须经 GraphQL `markPullRequestReadyForReview` 转 ready 再合并）。

### 12.2 `report.md` 必备手写四段与 Append-Only 纪律

`report.md` 除元信息、完整 40 位 SHA、隔离测试原始输出与 `AC-1` ~ `AC-13` 逐条对账表外，必须包含以下 4 个手写具名段落（不可省略或合并）：
1. **`plan_decisions`**：逐条确认 D6c-1 ~ D6c-5 的最终落地签名与行为；
2. **`new_modules`**：概述 `macro_adapter.py` 导出接口、`safe_adapter.py` 与 `test_rmb_fx_safe_adapter.py` 对 D6b 建议 1/2 的收口明细（含 D6b `report.md` 行数勘误留痕），以及附录 A `318 → 328` 实测分类计数与行号同步结果；
3. **`negative_control`**：记录对照 A、B、C 在独立 `mktemp -d` 副本的真实命令、退出码、精准失败用例清单与清理确认；
4. **`deviations`**：如实披露实施过程中与本计划的任何偏离或微调（无偏离时明确写「无偏离」）。

**Append-Only 勘误纪律**：`report.md` 提交后如需回填云端 `run_id` 或勘正笔误，一律在文末追加新勘误小节，**严禁回改或删除既有已发布段落**。

### 12.3 提交作者与脱敏红线

- 提交作者统一使用 `hermes <hermes@local>`；评审使用 `agy <agy@local>`；
- 全部新增/修改代码、`impl_diff` 与本轮 `request.md`、`plan.md`、`report.md` 均须通过 `check_redaction` 零命中自检，不得出现私网 IP、私有绝对路径前缀、个人邮箱、凭据令牌或废弃旧路径。

---

## 13. 明确不做与风险防控

### 13.1 明确不做（Non-Goals）

- **绝不修改 14 个既有 Phase 1a 核心模块、`adapter_base.py` 与 `fx_adapter.py`**：若实施中发现任何看似需改动上述 16 个模块的需求，立即停机并在 `deviations` 中标注「不建议做」及适配器侧替代方案。
- **绝不修改 `tests/test_rmb_fx_spec_traceability.py`、`tests/test_rmb_fx_fx_adapter.py` 及另 25 个既有测试文件与 `tests/fixtures/`**。
- **绝不执行**外网抓取 / HTTP / Socket I/O、不触碰生产数据目录、不修改 `requirements.txt` / `.github/workflows/ci.yml` / Docker 镜像、不回改历史 `.ai/tasks/` 文档（含 D6a / D6b 归档）；本轮不含同刻在岸/离岸价差（留 D6d）。

### 13.2 风险与防控清单

1. **误将 `macro.series` 或 `core.release` 传给 `ViewStore.load` / `YieldSpreadStore.load` 触发 `VIEW_SCOPE_UNSUPPORTED` / `YIELD_SCOPE_UNSUPPORTED`**：防控——`ViewStore` 仅接收 `macro.observation` 批次，`YieldSpreadStore` 仅接收 `macro.observation` 与 `ref.trading_calendar` 批次；`macro.series` 单独通过 `parquet_batch.read_macro_series` 与 `load_batch` 核验。
2. **在 `macro_adapter.py` 书写裸字符串错码导致 AST 重复或漏登记**：防控——全部 `raise AdapterError(...)` 仅传从 `adapter_base` 导入的 `CODE_ADAPTER_*` 常量标识符，第 11 节第 12 项脚本强制断言 `len(ast_codes.get("macro_adapter.py", {})) == 0`。
3. **Part C 修改 `safe_adapter.py` 造成既有附录 A 行号漂移未同步**：防控——代码定稿后按最终源码 AST 重算 6 条位移行号并同步更新 `docs/spec/unified_spec_v1_1.md`，以 `pytest tests/test_rmb_fx_spec_traceability.py` 与 `suggest_appendix_updates(...) == []` 双重核验。
4. **`test_d6c_*` 中 `https://home.treasury.gov/...` 或负向路径测试自触 `check_redaction`**：防控——交付前对全部 5 个实现文件、`impl_diff` 与本轮交接文档逐一跑 `check_redaction`，负向私有路径样例若涉及须运行时分段拼接。
5. **负向对照污染主工作区**：防控——三组对照全在独立 `mktemp -d` 副本执行并在命令末尾立即 `rm -rf` 清理。
