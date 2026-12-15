# 实现报告：Phase 1b 宏观与中美 10Y 利差离线解析适配器 + 官方月报第四章端到端验收 + D6b 复审收口（Task D6c）

- **任务 ID**：`20261215-rmb-fx-adapter-macro-yield`（round-01，`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准 `base_sha`**：`049fc3aeaa4130aa0a319ce1195804b57f2b69f8`（main，PR #18 合并提交）
- **任务分支**：`feat/rmb-fx-adapter-macro-yield` → `main`
- **实现提交 `impl_sha`**：`2765ff93bfb23ac9e8a1e88752c6cedcf09b7d7d`
- **执行方**：Hermes（按 `plan.md` 实施）；规划方：agy
- **隔离镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`）
- **依赖版本**：`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. `plan_decisions`（手写段）

| 决策 | 落地签名与行为 |
|---|---|
| **D6c-1** | 单一新模块 `src/domains/rmb_fx/macro_adapter.py`（704 行实现，零网络导入）承载 `macro.series`、`macro.observation`（宏观指标 + 中美 10Y 日频收益率）与 `ref.trading_calendar`（债市日历）的纯离线解析及 Parquet 发布；不改 `fx_adapter.py`（其 `parse_trading_calendar_archive` 强校验 FX `RULES`），债市日历独立解析。 |
| **D6c-2** | 零新增错码：`macro_adapter.py` 全部 `AdapterError` 使用 `adapter_base.py` 既有 14 个 `CODE_ADAPTER_*` 常量（`scan_error_codes_ast(macro_adapter.py) == {}`）；`adapter_base.py` 零改动，全仓错码总数保持 209。 |
| **D6c-3** | `YIELD_PCT_UNIT_ALIASES = frozenset({"pct", "%", "percent", "percentage"})`（`L61`）；`parse_yield_daily_archive` 对 `reported` 与 `suppressed`/`withdrawn` 一律强制单位命中白名单，拒 `bp`/`bps`/`decimal`/`ratio`/缺失单位 → `BASIS_MISMATCH`，不静默乘除；`MACRO_UNIT_ALIASES`（`MappingProxyType`，`L68`）仅做同名恒等映射到 `contracts.Unit`，不做数量级换算；带 `%` 的数值文本按非纯数值 `VALUE_INVALID`。 |
| **D6c-4** | 传入 `series_catalog` 时按 `MacroSeries.frequency` 强校验期间形状：`D` 三等式、`M` 自然月或 1–2 月合并期（闰年自适应）、`Q` 自然季、`E` 生效日节点；`parse_yield_daily_archive` 无条件构造 `period_start == period_end == observation_date`，若归档含 `period_start`/`period_end` 且不等于 `observation_date`（如月均行 `2026-10-01..2026-10-31`）→ `BASIS_MISMATCH`。 |
| **D6c-5** | Part C：`safe_adapter.py` 仅 3 处极防御微调（`safe_amount_to_mn` 捕获 `int`→`float` `OverflowError`；`check_safe_subitem_reconciliation` 对 `parent_item` `strip()` 归一；新增 `_as_finite_float` 并在两勾稽函数对金额/合计/差值并检 `math.isfinite` 与 `OverflowError`）；`tests/test_rmb_fx_safe_adapter.py` 删除 `_build_world` 冗余键 `"safe_specs": None` 并新增 3 条 `test_d6c_s1_*`；`test_rmb_fx_fx_adapter.py` 零改动；历史 D6b `report.md` 零改动。 |

---

## 2. `new_modules`（手写段）

### 2.1 `src/domains/rmb_fx/macro_adapter.py`（新增，纯标准库 + 既有域契约）

- **受控常量（3 项，入 `__all__`）**：`DEFAULT_YIELD_SERIES = (CN10Y, US10Y)`（`L59`）、`YIELD_PCT_UNIT_ALIASES`（`L61`）、`MACRO_UNIT_ALIASES`（`L68`，13 条恒等别名）。
- **公共基元**：`_read_table`（CSV `utf-8-sig` + `DictReader` + `reader.line_num` 物理行号，表头缺失/重复列名 `PARSE_FAILED`；JSON 严格 `parse_constant` 拒 `NaN/Infinity`，支持 `list`/`{"records":[...]}`/单对象，逐条必填键，`json:records[i]`）；`_parse_iso_date` 严格 `YYYY-MM-DD`；`_parse_finite_float` 拒 bool/空/`%`/逗号文本/非法文本/`OverflowError`/NaN/Inf，`-0.0 → 0.0`；`_parse_status` 大小写不敏感且仅 `reported/suppressed/withdrawn`。
- **`parse_macro_series_archive(artifact) -> tuple[MacroSeries, ...]`（`L274`）**：必填键 10 项，6 个必填文本非空，`frequency/measure/unit/seasonal_adjustment` 四枚举（非法 → `BASIS_MISMATCH`），`tenor`/`source_series_code` 空白归一 `None`，重复 `series_id` → `DUPLICATE_RECORD`，逐行 `gates.check_macro_series_row`，按 `business_key()` 排序。
- **`parse_macro_observation_archive(artifact, *, release_id, series_catalog=None) -> tuple[MacroObservation, ...]`（`L369`）**：必填键 `series_id/period_start/period_end/value`，可选 `status`（缺省 `reported`）、`observation_date`、`unit`（仅口径校验不落盘），派生列（`pp_change`/`mom_pct`/`spread_bp`/`prior_value`）一律忽略；倒置区间、越界 `observation_date`、`reported` 缺值/NaN/Inf/bool/`10**400`、`suppressed`/`withdrawn` 带值 → `VALUE_INVALID`；`series_catalog` 未登记/单位与 `series.unit` 不符/期间形状不符 → `BASIS_MISMATCH`；重复 `(series_id, period_start, period_end)` → `DUPLICATE_RECORD`；逐行 `gates.check_macro_observation_row`；精确 8 字段、零派生列。
- **`parse_yield_daily_archive(artifact, *, release_id, default_unit=None, allowed_series=DEFAULT_YIELD_SERIES) -> tuple[MacroObservation, ...]`（`L466`）**：必填键 `series_id/observation_date/value`；`series_id` 须在白名单；单位强门禁（行内 `unit` 或 `default_unit` 归一后须在 `YIELD_PCT_UNIT_ALIASES`）；若归档含 `period_start`/`period_end` 非空值且不等于 `observation_date` → `BASIS_MISMATCH`（拦截月均/跨日区间行）；无条件构造严格三等式 8 字段 `MacroObservation`；重复 `(series_id, observation_date)` → `DUPLICATE_RECORD`；`gates.check_macro_observation_row` 复核。
- **`parse_yield_calendar_archive(artifact, *, require_verifiable=False, allowed_series=DEFAULT_YIELD_SERIES) -> tuple[TradingCalendarEntry, ...]`（`L543`）**：7 个必填键；`series_id` 白名单；`expected_value` CSV 文本 `true/false`（大小写不敏感）、JSON 仅原生 `bool`；`coverage_start <= calendar_date <= coverage_end`；`require_verifiable=True` 拒 `fx_monthly._GENERIC_CAL_BASIS` 及含 `synthetic`/`fixture` 的 `basis` → `BASIS_MISMATCH`；重复 `(calendar_version, series_id, calendar_date)` → `DUPLICATE_RECORD`；`gates.check_calendar_row` 复核。
- **`PublishedMacroBatches`（frozen，6 字段，`L595-603`）与 `publish_macro_archive_batches(out_dir, *, batch_prefix, releases=(), series_rows=(), calendar_entries=(), observations=(), published_at, schema_version="v1")`（`L610`）**：`batch_prefix` 形态拒 `.staging-`、带时区 `published_at`、序列类型校验、三类行不得同时为空、`observations` 非空须带 `releases`、`series_rows` 与 `observations` 同发时观测 `series_id` 须已登记（否则 `BASIS_MISMATCH`）；按 `core.release` → `macro.series` → `ref.trading_calendar` → `macro.observation` 固定顺序调用 `publish_parquet_batch`（观测批次强制 `release_batches=(release_manifest.path,)`），`batch_dirs` 仅含实际发布目录；`PublishError`/`GateError` 透传。

### 2.2 Part C：`safe_adapter.py` 防御性微调 + 测试

- `safe_amount_to_mn`：`int`/`float` 转 `float` 捕获 `OverflowError` → `AdapterError(CODE_ADAPTER_VALUE_INVALID, "SAFE 金额超出浮点范围: ...")`。
- 新增 `_as_finite_float(value, *, label)`：拒 bool/非实数、捕获 `OverflowError`、`math.isfinite` 校验；分项与三口径勾稽的 parent/children/合计/差值统一走此辅助，防止未过 `gates` 的 `NaN` 使 `diff > tol` 静默 `False`。
- `check_safe_subitem_reconciliation`：非空校验后紧接 `parent_item = parent_item.strip()`，子项撞名判重与组内查表均用去空白键。
- `tests/test_rmb_fx_safe_adapter.py`：删除 `_build_world` 冗余键 `"safe_specs": None`；新增 3 条 `test_d6c_s1_*`（超大 `int`、`parent_item` 归一、`NaN`/`Inf` 金额拦截），既有 15 条 `test_d6b_*` 零放宽。
- 源码行位移（AST 实算，已同步附录 A）：`parse_safe_crossborder_archive` 319→322、`parse_safe_conversion_archive` 389→392、`check_safe_subitem_reconciliation` 486→501、`check_safe_scope_reconciliation` 557→577、`PublishedSafeBatches` 613-620→640-647、`publish_safe_archive_batches` 623→650；`safe_amount_to_mn` 仍 `:108`、常量 `:56`/`:73` 不变。

### 2.3 规范 `docs/spec/unified_spec_v1_1.md` 同步

- §2.2 适配器清单加 `macro_adapter.py`，文件数 `17 → 18`（含 4 个纯离线适配器）；§2.3 依赖方向加 `macro_adapter.py`；§8.3.1 标题扩为 `Task D6a–D6c`，登记 5 个新入口与「复用既有 14 个错码 / 严格三等式 / 不静默换算」，未授权清单移除 D6c。
- 附录 A 新增 10 行（模块 1 / 对象 1 / 常量 3 / 公式门禁 5）：模块 `macro_adapter.py:1`、`PublishedMacroBatches` `:595-603`、`DEFAULT_YIELD_SERIES` `:59`、`YIELD_PCT_UNIT_ALIASES` `:61`、`MACRO_UNIT_ALIASES` `:68`、5 个入口 `:274`/`:369`/`:466`/`:543`/`:610`；实测总数 **328**（模块 18 / 对象 26 / 枚举与常量 34 / 错码 209 / 公式与门禁 41），`suggest_appendix_updates(...) == []`。

### 2.4 勘误留痕

勘误留痕：D6b `report.md` §2.2 记 `safe_adapter.py` 为 700 行，基准 `049fc3ae` 实测为 713 行（依 append-only 与冻结历史纪律未回改 D6b 归档）。

---

## 3. `negative_control`（手写段）

全部在独立 `mktemp -d` 副本执行，主工作区零污染；副本残留 0。

| 对照 | 做法 | 结果 |
|---|---|---|
| **A** | 删 `macro_adapter.py`，跑 `tests/test_rmb_fx_macro_adapter.py` | **`16 failed in 1.18s`**，`NEGCTL_A_EXIT=1`，零 collection error |
| **B** | `safe_adapter.py` 回退 `049fc3ae`，跑 `tests/test_rmb_fx_safe_adapter.py` | **`3 failed, 15 passed in 6.07s`**，`NEGCTL_B_EXIT=1`；`-k d6c_s1_` → **`3 failed, 15 deselected in 0.37s`**，`NEGCTL_B_K_EXIT=1`（精准失败三条 `test_d6c_s1_*`） |
| **C** | 规范回退 `049fc3ae`，跑 `tests/test_rmb_fx_spec_traceability.py` | **`2 failed, 10 passed in 0.88s`**，`NEGCTL_C_EXIT=1`；精准失败 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（缺新模块）与 `test_d5_1_appendix_a_symbol_and_range_hits`（6 条位移行号） |

---

## 4. `deviations`（手写段）

1. **e2e 测试中 fx/safe 段无顶层 `status` 键**：`build_report_snapshot` 的 `fx_section`、`safe_section` 载荷不含 `status` 字段（仅 yield/macro 段含）。测试改为断言 `snapshot.status == ready`、`blockers==()`、`advisories==()` 及 `verifiable_source`/metrics，与 plan AC 的语义一致，未改任何实现。
2. **`_yield_cal` / 测试样例细节**：为覆盖「跨零两期差值 -263.00 bp」，`test_d6c_yield_spread_positive_inverted_and_cross_zero_diff_no_pct` 在测试内日历增加了 `2026-08-31` 覆盖行（仅测试内样例，非实现逻辑）；`get_jan_feb_combined` 的 1–2 月合并期样例使用独立 `rel-feb` 版本（`available_at=2026-02-28`）以在其 2 月截面前可见。
3. **`_parse_status` 大小写**：`macro_adapter` 对 `status` 采用 `strip().lower()`（遵循 `ObservationStatus` 字面量），未放宽任何非法取值。
4. **测试名与 plan 一致性**：`tests/test_rmb_fx_macro_adapter.py` 16 条与 `tests/test_rmb_fx_safe_adapter.py` 3 条 `test_d6c_s1_*` 均与 plan §6.3/§5.2 用例名一一对应。
5. **无其它偏离**：既有 16 个模块（14 个 Phase 1a + `adapter_base` + `fx_adapter`）、其余 27 个既有测试（含 `test_rmb_fx_spec_traceability.py`、`test_rmb_fx_fx_adapter.py`）、`tests/fixtures/`、`requirements.txt`、`ci.yml`、历史 `.ai/tasks/` 零改动（见 AC-1）。

---

## 5. 验收对账（严格沿用 plan `AC-1` ~ `AC-13` 编号）

| AC | 验收项 | 状态 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁改边界 | PASS | `git diff --name-only 049fc3ae..HEAD` 仅 5 个文件：`docs/spec/unified_spec_v1_1.md`、`src/domains/rmb_fx/{macro_adapter,safe_adapter}.py`、`tests/test_rmb_fx_{macro_adapter,safe_adapter}.py`；16 个既有模块 diff `0`；其余 27 个既有测试与 `tests/fixtures/` diff `0`；`requirements.txt`/`ci.yml` diff `0`；`grep -nE "import (socket\|urllib\|requests\|http\|httpx\|aiohttp)"` 对 `macro_adapter.py` 零命中 |
| AC-2 | 决策 D6c-1 ~ D6c-5 落地 | PASS | 单模块 `macro_adapter.py`（704 行，无网络库导入）；`scan_error_codes_ast(macro_adapter.py) == {}` 且 `adapter_base.py` 零改动；`YIELD_PCT_UNIT_ALIASES` 仅 4 别名、`parse_yield_daily_archive` 拒 `bp`/小数/缺单位（T-06）；`series_catalog` 强校验 D/M（含 1–2 月合并期）/Q/E（T-04 及 T-03）；Part C 仅落 `safe_adapter.py` 与 `test_rmb_fx_safe_adapter.py`，D6b `report.md` 零改动 |
| AC-3 | `macro.series` 与 `macro.observation` 解析完备性 | PASS | T-01 ~ T-04（16 条组内全部 passed，见 §6）：四枚举、CSV/JSON 往返、逐条必填键、可选文本归一、`M/Q/E/D` 与平年/闰年 1–2 月合并期、`-0.0→0.0`、派生列被忽略（精确 8 字段）、CSV 物理行号 `csv:row=2/7`、状态一致性、重复键 `DUPLICATE_RECORD` |
| AC-4 | 10Y 日频收益率与债市日历解析完备性 | PASS | T-05 ~ T-07：严格三等式 `period_start == period_end == observation_date`、`YIELD_PCT_UNIT_ALIASES` 大小写/空白归一、`default_unit`、拒 `bp`/`bps`/`decimal`/`ratio`/`亿元`/缺单位、拒月均与跨日行、`"2.15%"`/NaN/Inf/bool/`10**400` `VALUE_INVALID`、`spread_bp` 被忽略；日历 CSV/JSON、`require_verifiable=True` 拒占位/generic/synthetic/fixture、覆盖窗校验、JSON 布尔严格要求、重复键 |
| AC-5 | 去重与标准 Parquet 批次发布封装 | PASS | T-08：`MacroSeries`/`MacroObservation`/`TradingCalendarEntry` 全 `DEDUP_NEW`→`DEDUP_DUPLICATE`，异 `release_id` 重解析同签名，同哈希异载荷 `CODE_ADAPTER_AMBIGUOUS_RECORD`。T-09：4 批全发、`batch_dirs` 名称/顺序、观测批次 `release_batches` 指 `d6c-pub-release`、`read_macro_series`/`ViewStore`/`YieldSpreadStore` 回读、`ViewStore` 拒 `macro.series`（`VIEW_SCOPE_UNSUPPORTED`）、仅 `series`/仅 `calendar`/修订 `release+observation`、全空/缺 `releases`/非法 `batch_prefix`/naive `published_at`/未登记 `series_id` 与重复前缀 `BATCH_EXISTS` |
| AC-6 | `MonthlyReport` 与 `YieldSpreadStore` 直连 | PASS | T-10：`E` 频两段选版（生效日 `2026-10-10` v1 1.70 后同日 `withdrawn` → 落到更早生效节点 `2026-09-15` 1.80，`suppressed` → state=suppressed 不回退）、`get_jan_feb_combined` 0.90 与 2 月单月 0.80 隔离、`compute_pp_change` -0.20 `unit="pp"`。T-11：正利差 +50.00 bp、倒挂 -213.00 bp（共同观测日 `2026-10-29`，CN 10-30 有报价且 US 休市不跨日拼接）、跨零差值 -263.00 bp |
| AC-7 | Part C D6b 建议 1/2 收口 | PASS | `safe_adapter.py` 3 处防御改法全部落地；`tests/test_rmb_fx_safe_adapter.py` 18 passed（15 既有 + 3 新 `test_d6c_s1_*`），`_build_world` 无 `safe_specs` 键；D6c report §2.4 记录 D6b 行数勘误且历史 D6b 归档 diff 0 |
| AC-8 | 2026-10 `official v1` 第四章端到端与全部门禁 | PASS | T-12 ~ T-16 全过（见 §6，16 passed）：正常四域 ready、`len(refs)==7`（去重后 dataset 含 `fx.price_month_end`/`ref.trading_calendar`/`safe.crossborder_monthly`/`safe.fx_conversion_monthly`/`macro.observation`）、6/6 `verifiable_source`、无合成警示、Markdown 含 `2026-10-29`/`2.1500%`/`4.2800%`/`-213.00 bp`/`-195.00 bp`/`-18.00 bp`/`YIELD_NO_STITCH_DISCLAIMER`/`cn_cpi_yoy` `0.40`/`cn_pmi` `50.10`、`checklist.json` 含 `-213.0` 与 `-18.0`；5 种 yield advisory（`OBSERVATION_MISSING`/`BASE_OBSERVATION_MISSING`/`CALENDAR_UNCOVERED`/`OBSERVATION_SUPPRESSED`/`OBSERVATION_WITHDRAWN`）均 `ready + advisory + **利差状态与原因**`；macro advisory（`pending_release` + 7 键 `prior_reference` `2026-09-01=49.50`/`非本月值`、`withdrawn`/`suppressed` prior=None、三码齐全）；同刻异载荷 `YIELD_SPREAD_AMBIGUOUS` 与 `AVAILABLE_AT_AMBIGUOUS` 均 `blocked` 且 `RENDER_BLOCKED_SNAPSHOT`；两次重跑逐字节一致 |
| AC-9 | 负向对照 A/B/C 精准生效 | PASS | 见 §3：A `16 failed`、B `3 failed, 15 passed`（`-k d6c_s1_` `3 failed, 15 deselected`）、C `2 failed, 10 passed`；三组 EXIT=1、0 collection error、临时副本残留 0 |
| AC-10 | 本地隔离全组测试全绿与精确计数 | PASS | 1) `7 passed in 0.17s`；2) `20 passed in 88.11s`；3) `39 passed in 195.05s`；4) `71 passed in 54.95s`；5) `12 passed in 0.80s`；6) `19 passed in 2.28s`；7) `18 passed in 6.04s`；8) `16 passed in 22.63s`；9) `364 passed in 430.46s`；10) `389 passed in 429.14s`（全部 EXIT=0、0 skipped、0 errors） |
| AC-11 | 规范 v1.1 同步与追踪 CI 全绿 | PASS | 附录 `TOTAL 328 {'模块路径': 18, '对象与字段': 26, '枚举与常量': 34, '错码': 209, '公式与门禁': 41}`；`ERRS []`；`SUGG 0`；`test_rmb_fx_spec_traceability.py` 零改动 `12 passed in 0.80s` |
| AC-12 | 全量脱敏红线零命中 | PASS | `check_redaction`：`unified_spec_v1_1.md`、`macro_adapter.py`、`safe_adapter.py`、`tests/test_rmb_fx_macro_adapter.py`、`tests/test_rmb_fx_safe_adapter.py` 均 0；本轮 `request.md`/`plan.md` 亦 0 命中（本报告 0 命中，见 §6 回填） |
| AC-13 | 双绿 CI 门槛、交付拆分与合并纪律 | PENDING（本地已绿） | 本地隔离 10 组全绿；`impl_sha 2765ff93` 与 report 提交分离；GitHub Actions 同 SHA 双绿与 append-only 回填待推送后执行；合并保留 merge commit |

### 5.1 待回填

- AC-13：推送分支与 PR、确认 GitHub Actions 同 SHA success 后 append-only 回填（CI 计数 + 本地十组对照）。

---

## 6. 附：十组隔离测试原始输出（`impl_sha 2765ff93`）

```
G1: 7 passed in 0.17s
G2: 20 passed in 88.11s (0:01:28)
G3: 39 passed in 195.05s (0:03:15)
G4: 71 passed in 54.95s
G5: 12 passed in 0.80s
G6: 19 passed in 2.28s
G7: 18 passed in 6.04s
G8: 16 passed in 22.63s
G9: 364 passed in 430.46s (0:07:10)
G10: 389 passed in 429.14s (0:07:09)
```

---

## 7. 勘误与补充（append-only）

### 7.1 AC-13 云端双绿回填

PR #19（head `2f5d7f205a128531cd83e244a4301b7b2348b614`）：

```
run 49655073656   event=pull_request   conclusion=success   job test 10/10 success
step 6 Run rmb_fx tests      → 364 passed in 239.70s
step 7 Run full test suite   → 389 passed in 238.66s
```

云端计数与本地隔离第九、十组（`364 / 389`）一致，AC-13 闭合。
