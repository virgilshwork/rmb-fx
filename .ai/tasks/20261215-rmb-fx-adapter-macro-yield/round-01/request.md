# 规划请求：Phase 1b 宏观与中美 10Y 利差离线解析适配器 + 官方月报第四章端到端验收 + D6b 复审收口（Task D6c）

- **任务 ID**：`20261215-rmb-fx-adapter-macro-yield`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `049fc3aeaa4130aa0a319ce1195804b57f2b69f8`（PR #18 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-adapter-macro-yield` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 7 / `test_rmb_fx_renderer.py` 20 / `test_rmb_fx_report_snapshot.py` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_spec_traceability.py` 12 / `test_rmb_fx_fx_adapter.py` 19 / `test_rmb_fx_safe_adapter.py` 15 / `test_rmb_fx_*.py` 345 / 全量 `tests/` 370；规范附录 A 318 条（模块路径 17 / 对象与字段 25 / 枚举与常量 31 / 错码 209 / 公式与门禁 36）
- **阶段与授权边界**：本任务为 **Phase 1b 第三任务（D6c）**，严格限定为**纯离线本地归档文件解析 → Canonical Parquet 批次发布 → `macro` 与 `yield_spread`（中美 10Y 利差）在 `official v1` 月报第四章的端到端验收**。**严禁**外网抓取、禁止触碰生产数据目录或镜像、不新增第三方依赖，**不构成**线上抓取或生产变更授权。

---

## 1. 背景与目标拆分

D6a（PR #17）与 D6b（PR #18）已先后落地纯离线适配器底座 `adapter_base.py`、CFETS/FX 适配器 `fx_adapter.py` 与 SAFE 双表适配器 `safe_adapter.py`，打通了 `flash v1` 与前三章 `official v1` 闭环。本轮严格沿用 Phase 1b 路线 `CFETS/FX（D6a）→ SAFE（D6b）→ 宏观与 10Y 利差（D6c）→ 同刻价差（D6d）`，完成三块纯离线工作：

1. **Part A（宏观与 10Y 利差离线解析适配器）**：平铺新增 `src/domains/rmb_fx/macro_adapter.py`，复用 `adapter_base.py` 的 `RawArtifact` / `read_raw_artifact` / `build_release_from_artifact` / `compute_content_signature` / `dedup_decision` 与既有 14 个 `CODE_ADAPTER_*` 错码（不改 `adapter_base.py`、不改 `fx_adapter.py`），支持离线解析宏观序列元数据归档（`macro.series`）、宏观指标观测归档（`macro.observation`，覆盖 `M`/`Q`/`E`/`D` 频及 1–2 月合并期）、中美 10Y 国债日频收益率归档（`yield.cn_10y`、`yield.us_10y`，写入 `macro.observation`，严格日频三等式匹配且遵循「Fail-Closed、不静默换算」原则）与债市交易日历归档（`ref.trading_calendar`，供 `YieldSpreadStore` 计算共同观测日），并经既有 `parquet_batch.publish_parquet_batch` 发布标准 Parquet 批次；绝不在 Canonical 落盘任何派生或估算列（利差 bp、环比、同比、百分点变动、上期参考均由下游只读层派生）。
2. **Part B（`official v1` 月报第四章端到端离线验收）**：新增 `tests/test_rmb_fx_macro_adapter.py`，串联 `fx_adapter` + `safe_adapter` + `macro_adapter` + `FxStore` + `SafeStore` + `YieldSpreadStore` + `ViewStore` + `build_report_snapshot(report_kind="official")` + `renderer`，在纯离线 `tmp_path` 动态生成归档样本上完成 2026-10 月报第四章「宏观基本面与中美 10Y 利差」的真实数值与状态门禁验收，覆盖正常出数、倒挂/负利差（利差固定 `cn_10y - us_10y`、两期变动用 bp 差值不做百分比）、共同观测日缺失 / 基期缺数 / 日历未覆盖 / 源端屏蔽 / 最新版本撤回等 `yield_spread` 既有状态的 advisory 行为、同刻异载荷的 `YIELD_SPREAD_AMBIGUOUS` / `AVAILABLE_AT_AMBIGUOUS` 阻断行为、以及 `macro` 指标缺失 / 撤回 / 屏蔽的既有策略与展示态验收。
3. **Part C（D6b 复审两条非阻断 Suggestion 收口 + 规范 v1.1 同步）**：
   - 在 `src/domains/rmb_fx/safe_adapter.py` 完成 D6b `review.md` 建议 1 的 3 处极端入参防御微调（`safe_amount_to_mn` 捕获超大 `int` 的 `OverflowError` 归一到 `CODE_ADAPTER_VALUE_INVALID`、`check_safe_subitem_reconciliation` 对 `parent_item` 做 `strip()` 归一、两勾稽函数对金额并检 `math.isfinite`）；
   - 在 `tests/test_rmb_fx_safe_adapter.py` 清理 `_build_world` 未用冗余键 `"safe_specs": None`（D6b `review.md` 建议 2），并在末尾新增针对建议 1 的精简防御回归测试（既有 15 条 `test_d6b_*` 零放宽）；历史 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/report.md` 按冻结合并历史与 append-only 纪律绝不回改，其 §2.2 行数勘误（记 700 行、基线 `049fc3ae` 实测 713 行）仅在 D6c `report.md` 说明；
   - 同步更新 `docs/spec/unified_spec_v1_1.md`（§2.2 模块清单与文件数 `17 → 18`、§2.3 依赖方向、§8.3.1 进展与未授权清单、附录 A 新增 `macro_adapter.py` 条目及 `safe_adapter.py` 位移行号），保证 `tests/test_rmb_fx_spec_traceability.py` 零改动全绿且 `suggest_appendix_updates(...) == []`。

---

## 2. 核心设计要求

### 2.1 Part A：`src/domains/rmb_fx/macro_adapter.py` — 宏观与 10Y 利差离线归档适配器

仅使用 Python 标准库（`csv`、`dataclasses`、`datetime`、`io`、`json`、`math`、`pathlib`、`re`、`types`、`typing`）及既有域模块（`adapter_base`、`contracts`、`fx_monthly`、 `gates`、`parquet_batch`、`publish`、`yield_spread`）；**严禁导入或调用任何网络 I/O 库**（禁止 `socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp`）；不导入报告层或渲染层。

1. **受控错码复用（零新增错码、零裸字面量）**：
   - 全部错误一律抛出 `AdapterError` 并使用从 `adapter_base.py` 导入的既有 `CODE_ADAPTER_*` 常量标识符（`PARSE_FAILED`、`FORMAT_UNSUPPORTED`、`VALUE_INVALID`、`BASIS_MISMATCH`、`DUPLICATE_RECORD`、`RELEASE_INVALID`、`AMBIGUOUS_RECORD`、`DATE_OUT_OF_MONTH` 等）；
   - 严禁在 `macro_adapter.py` 内出现裸字符串错码字面量，确保 `scan_error_codes_ast` 在 `macro_adapter.py` 检出 **0** 条错码、`adapter_base.py` 零改动。
2. **受控常量与单位/口径门禁（Fail-Closed、不静默换算）**：
   - `DEFAULT_YIELD_SERIES: tuple[str, str] = (CN10Y, US10Y)`（复用 `yield_spread.CN10Y="yield.cn_10y"`、`yield_spread.US10Y="yield.us_10y"`）；
   - `YIELD_PCT_UNIT_ALIASES: frozenset[str] = frozenset({"pct", "%", "percent", "percentage"})`：
     - 核实既定契约：`contracts.MacroObservation`（8 字段）与 `SCHEMAS["macro.observation"]["v1"]` 不含 `original_unit`/`conversion_basis` 换算留痕列，`contracts.Unit` 明文规定 `bp 仅用于利差派生值`，`yield_spread.INPUT_UNIT == "pct"` 且计算公式为 `(cn_10y - us_10y) * 100.0`；
     - 因此日频收益率归档**只接受**归一化后落入 `YIELD_PCT_UNIT_ALIASES` 的纯百分数口径（换算因子恒为 `1.0`，零缩放）；遇到 `"bp"`、`"bps"`、`"decimal"`、`"ratio"`、未知单位或缺失单位（且未提供 `default_unit`）一律 Fail-Closed 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`，**绝不静默除以 100 或乘以 100**；带 `%` 后缀的数值字符串（如 `"2.15%"`）按非法数值抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
   - `MACRO_UNIT_ALIASES: Mapping[str, Unit] = MappingProxyType({...})`：仅做同名/恒等别名映射至 `contracts.Unit`（`pct`/`%`/`percent`/`percentage` → `Unit.PCT`；`index_pt`/`index`/`pt` → `Unit.INDEX_PT`；`usd_mn`/`million usd` → `Unit.USD_MN`；`cny_mn`/`million cny` → `Unit.CNY_MN`；`bp`/`bps` → `Unit.BP`），不做任何数量级缩放（如 `"亿元"`/`"万元"` 均拒报 `CODE_ADAPTER_BASIS_MISMATCH`）。
3. **宏观序列元数据解析：`parse_macro_series_archive(artifact: RawArtifact) -> tuple[MacroSeries, ...]`**：
   - 支持 CSV（`utf-8-sig` + `csv.DictReader`，表头缺失/重复列名报 `PARSE_FAILED`）与 JSON（`list` / `{"records": [...]}` / 单对象，严格 `parse_constant` 拒 `NaN`/`Infinity`，逐条检查必填键）；不支持 `media_type` 报 `FORMAT_UNSUPPORTED`；
   - 必填键（10 项）：`series_id`、`label_zh`、`economy`、`theme`、`frequency`、`measure`、`unit`、`seasonal_adjustment`、`provider`、`definition`；可选键：`tenor`、`source_series_code`（空串/纯空白归一为 `None`）；
   - 四枚举（`Frequency`、`Measure`、`Unit`、`SeasonalAdjustment`）严格校验（非法值报 `CODE_ADAPTER_BASIS_MISMATCH`）；必填文本空或非 `str` 报 `CODE_ADAPTER_VALUE_INVALID`；重复 `series_id` 报 `CODE_ADAPTER_DUPLICATE_RECORD`；
   - 逐行经 `gates.check_macro_series_row(row)` 复核（`GateError` 映射 `CODE_ADAPTER_VALUE_INVALID`），按 `business_key()` 排序返回。
4. **宏观观测归档解析：`parse_macro_observation_archive(artifact: RawArtifact, *, release_id: str, series_catalog: Mapping[str, MacroSeries] | Sequence[MacroSeries] | None = None) -> tuple[MacroObservation, ...]`**：
   - 支持 CSV（用 `reader.line_num` 精确记录 `csv:row=N` 物理行号，空行跳过不偏移）与 JSON（`json:records[i]`，逐条必填键校验）；
   - 必填键：`series_id`、`period_start`、`period_end`、`value`；可选键：`status`（默认 `"reported"`）、`observation_date`（空归一为 `None`）、`unit`（可选口径校验列，不落盘 Canonical）；
   - **绝不落盘派生列**：归档中如含 `pp_change`、`mom_pct`、`yoy_calc`、`spread_bp`、`prior_value` 等衍生列一律忽略，严格产出 8 字段 `MacroObservation`；
   - 状态与数值一致性：`reported` 须为非空有限实数（允许正/零/负数，`-0.0 → 0.0`；拒绝 `bool`/`NaN`/`Inf`/溢出/文本）；`suppressed`/`withdrawn` 须 `value` 为空（带值报 `CODE_ADAPTER_VALUE_INVALID`）；`period_start > period_end` 或 `observation_date` 超出 `[period_start, period_end]` 报 `CODE_ADAPTER_VALUE_INVALID`；
   - **口径与频率对齐门禁（提供 `series_catalog` 时强制校验）**：
     - `series_id` 须已登记在 `series_catalog`（未登记报 `CODE_ADAPTER_BASIS_MISMATCH`）；
     - 频率-期间形状严格校验（不符报 `CODE_ADAPTER_BASIS_MISMATCH`）：
       - `Frequency.D`：`period_start == period_end == observation_date`（`observation_date` 不得为空）；
       - `Frequency.M`：精确自然月 `[YYYY-MM-01, month_end]` 或精确 1–2 月合并期 `[YYYY-01-01, 02-28/29]`（闰年自适应，与 `monthly.get_jan_feb_combined` 对齐）；
       - `Frequency.Q`：精确自然季（`01-01..03-31`、`04-01..06-30`、`07-01..09-30`、`10-01..12-31`）；
       - `Frequency.E`：生效日节点 `period_start == period_end`（与 `monthly.get_step_rate` 对齐）；
     - 若行内含非空 `unit`，须经 `MACRO_UNIT_ALIASES` 恒等映射且精确等于 `series.unit`（否则报 `CODE_ADAPTER_BASIS_MISMATCH`）；未传 `series_catalog` 时，若行内含非空 `unit` 亦须命中 `MACRO_UNIT_ALIASES`；
   - 重复逻辑键 `(series_id, period_start, period_end)` 报 `CODE_ADAPTER_DUPLICATE_RECORD`；逐行经 `gates.check_macro_observation_row(row)` 复核；按 `business_key()` 排序返回。
5. **中美 10Y 国债日频收益率解析：`parse_yield_daily_archive(artifact: RawArtifact, *, release_id: str, default_unit: str | None = None, allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES) -> tuple[MacroObservation, ...]`**：
   - 支持 CSV（`reader.line_num` 物理行号）与 JSON（逐条必填键校验）；
   - 必填键：`series_id`、`observation_date`、`value`；可选键：`status`（默认 `"reported"`）、`unit`（缺省回退 `default_unit`，仍缺报 `CODE_ADAPTER_BASIS_MISMATCH`）、`period_start`/`period_end`（若提供且非空，必须严格等于 `observation_date`，拦截月均行/跨日区间行并报 `CODE_ADAPTER_BASIS_MISMATCH`）；
   - `series_id` 须在 `allowed_series` 内（默认 `("yield.cn_10y", "yield.us_10y")`，否则报 `CODE_ADAPTER_BASIS_MISMATCH`）；
   - 单位强门禁：无论 `reported` 或 `suppressed`/`withdrawn`，归一化 `unit` 均须落入 `YIELD_PCT_UNIT_ALIASES`（拒 `bp`/小数/未知单位，报 `CODE_ADAPTER_BASIS_MISMATCH`）；
   - 强制构造严格三等式 `period_start = period_end = observation_date` 的 8 字段 `MacroObservation`（绝不落盘 `spread_bp` 等派生列）；重复 `(series_id, observation_date)` 报 `CODE_ADAPTER_DUPLICATE_RECORD`；逐行经 `gates.check_macro_observation_row(row)` 复核；按 `business_key()` 排序返回。
6. **债市交易日历解析：`parse_yield_calendar_archive(artifact: RawArtifact, *, require_verifiable: bool = False, allowed_series: Sequence[str] = DEFAULT_YIELD_SERIES) -> tuple[TradingCalendarEntry, ...]`**：
   - 支持 CSV（`true`/`false` 文本布尔）与 JSON（原生 `bool`，逐条必填键校验）；
   - 必填键：`calendar_version`、`series_id`、`calendar_date`、`expected_value`、`basis`、`coverage_start`、`coverage_end`；
   - `series_id` 须在 `allowed_series` 内（否则 `BASIS_MISMATCH`）；`coverage_start <= calendar_date <= coverage_end`（否则 `VALUE_INVALID`）；`require_verifiable=True` 时拒绝 `fx_monthly._GENERIC_CAL_BASIS` 及含 `synthetic`/`fixture` 的占位 `basis`（报 `BASIS_MISMATCH`）；重复 `(calendar_version, series_id, calendar_date)` 报 `DUPLICATE_RECORD`；逐行经 `gates.check_calendar_row(entry)` 复核；按 `business_key()` 排序返回。
7. **标准 Parquet 批次发布封装（`PublishedMacroBatches` + `publish_macro_archive_batches`）**：
   - `PublishedMacroBatches`（frozen dataclass，6 字段：`release_manifest`、`series_manifest`、`calendar_manifest`、`observation_manifest`、`batch_dirs`、`out_dir`）；
   - 前置校验：`batch_prefix` 匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$` 且不以 `.staging-` 开头（`VALUE_INVALID`）；`published_at` 带时区（`RELEASE_INVALID`）；四类行参均须为非 `str`/`bytes` 序列且 `series_rows`/`calendar_entries`/`observations` 不得同时为空（`VALUE_INVALID`）；当 `observations` 非空时 `releases` 不得为空（`VALUE_INVALID`）；当 `series_rows` 与 `observations` 同时非空时，每条观测的 `series_id` 须已登记在 `series_rows` 中（否则 `BASIS_MISMATCH`）；
   - 按固定顺序依次调用 `parquet_batch.publish_parquet_batch` 发布（各行按 `business_key()` 排序）：
     1. `core.release`（若 `releases` 非空，`batch_id=f"{batch_prefix}-release"`）
     2. `macro.series`（若 `series_rows` 非空，`batch_id=f"{batch_prefix}-series"`，无 `release_batches`）
     3. `ref.trading_calendar`（若 `calendar_entries` 非空，`batch_id=f"{batch_prefix}-calendar"`，无 `release_batches`）
     4. `macro.observation`（若 `observations` 非空，`batch_id=f"{batch_prefix}-observation"`，`release_batches=(release_manifest.path,)`）
   - `batch_dirs` 仅按上述顺序收录实际发布的批次目录；`PublishError` 与 `GateError` 原样透传。

### 2.2 Part B：端到端离线验收（`tests/test_rmb_fx_macro_adapter.py`）

全部用例命名 `test_d6c_*`、模块顶层**仅导入标准库与 `pytest`**（全部业务模块延迟导入，保证缺失 `macro_adapter.py` 时零 collection error、逐条 `failed`），全部归档样例在 `tmp_path` 现场生成、零外网：

1. **解析器与发布单测边界**：覆盖 `parse_macro_series_archive`、`parse_macro_observation_archive`（含 `M`/`Q`/`E`/`D` 与 1–2 月合并期）、`parse_yield_daily_archive`（含 `%` 别名、拒 `bp`/小数、拒非日频月均行）、`parse_yield_calendar_archive`（含 `require_verifiable=True`）、`dedup_decision` 去重与 `publish_macro_archive_batches` 全/部分发布与 Fail-Closed 边界；
2. **`MonthlyReport` 与 `YieldSpreadStore` 口径直连**：验证 `E` 频政策利率阶梯两段选版（撤回不复活、屏蔽不回退）、1–2 月合并期与 2 月单月隔离、`pp_change` 百分点变动、正利差 / 倒挂负利差 / 跨零变动（纯 bp 差值不做百分比）与共同观测日防跨日拼值；
3. **2026-10 `official v1` 月报第四章端到端验收**：
   - 串联 `fx_adapter` + `safe_adapter` + `macro_adapter` + 四大 Store + `build_report_snapshot(report_kind="official")` + `write_report_snapshot` + `verify_snapshot_inputs`（7 条 `BatchRef`）+ `render_report` + `write_rendered_report` + `verify_rendered_report`；
   - **正常与倒挂负利差出数**：2026-09 基期共同观测日 `2026-09-30`（CN `2.1000%` / US `4.0500%` → `-195.00 bp`）、2026-10 当期共同观测日 `2026-10-29`（CN 10-30 虽有报价但 US 休市，不跨日拼接；CN `2.1500%` / US `4.2800%` → `-213.00 bp`，较基期变动 `-18.00 bp`）；校验第四章 4.1 / 4.2 精确数值、`YIELD_NO_STITCH_DISCLAIMER`、`checklist.json` 原始有限浮点、6/6 `verifiable_source` 无合成警示与两次独立重跑逐字节确定性；
   - **`yield_spread` 既有状态门禁**：逐一验证 `OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`（保留当期 `-213.00 bp`，仅变动阻断）、`CALENDAR_UNCOVERED`、`OBSERVATION_SUPPRESSED`、`OBSERVATION_WITHDRAWN`（最新撤回不复活旧值）在 `official v1` 中均归入 `advisories`（不阻断整份发刊，Markdown 渲染 `**利差状态与原因**`），而同刻异载荷 `YIELD_SPREAD_AMBIGUOUS` 归入 `blockers`（整份 `blocked`，`render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`）；
   - **`macro` 既有策略行为**：验证 `reported`、`pending_release`（附 7 键 `prior_reference`，`is_current_month=False`/`excluded_from_attribution=True`/`label="非本月值"`）、`withdrawn`（`prior_reference=None`，不复活旧值）、`suppressed`（`prior_reference=None`，不补零）均按可选域归 `advisories` 不阻断发刊；而同刻异载荷 `AVAILABLE_AT_AMBIGUOUS` 归 `blockers` 阻断发刊。

### 2.3 Part C：D6b 复审两条非阻断 Suggestion 收口 + 规范 v1.1 同步

1. **`src/domains/rmb_fx/safe_adapter.py`（仅防御性微调，既有测试零放宽）**：
   - `safe_amount_to_mn`（现 `L133`）：对 `int` 转 `float` 捕获 `OverflowError` 并统一转为 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
   - `check_safe_subitem_reconciliation`（现 `L498-507`）：对 `parent_item` 执行 `parent_item = parent_item.strip()` 归一，使 `text == parent_item` 与组内查表一致；
   - `check_safe_subitem_reconciliation`（现 `L545`）与 `check_safe_scope_reconciliation`（现 `L597`）：金额校验除判 `None` 外并检有限实数（`math.isfinite` + 捕获 `OverflowError` + 拒 `bool`），且对加总与差值校验有限性，避免传入未过 `gates` 的含 `NaN` 行时 `diff > tol` 静默为 `False`。
2. **`tests/test_rmb_fx_safe_adapter.py`（最小清理 + 3 条精简回归，既有 15 条零放宽）**：
   - 删除 `_build_world`（现 `L756`）未用返回键 `"safe_specs": None`；
   - 在文件末尾新增 3 条 `test_d6c_s1_*` 回归用例，分别覆盖超大 `int` `OverflowError`、`parent_item` 空白归一、以及两勾稽函数对 `NaN`/`Inf` 金额的拦截。
3. **D6b `report.md` 行数勘误处理**：
   - 历史 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/report.md` 严禁回改；仅在 D6c `report.md` 记录说明（D6b `report.md` §2.2 记 `safe_adapter.py` 700 行，基准 `049fc3ae` 实测为 713 行）。
4. **同步 `docs/spec/unified_spec_v1_1.md`**：
   - 更新 §2.2（模块数 `17 → 18`，含 Phase 1b 纯离线归档解析适配器 4 个，补充 `macro_adapter.py`）、§2.3（依赖方向补充 `macro_adapter.py`）、§8.3.1（标题扩为 `Task D6a–D6c`，显式列出 `macro_adapter.py` 5 个新入口函数名，未授权清单移除 D6c、保留外网抓取/D6d/生产运维）；
   - 更新附录 A（新增 10 条至 **328** 条，并按最终源码 AST 同步 `safe_adapter.py` 因防御性微调产生位移的 6 条既有行号），确保 `tests/test_rmb_fx_spec_traceability.py` 零改动全绿且 `suggest_appendix_updates(...) == []`。

---

## 3. 允许改动范围与禁改边界

### 允许改动路径（仅此 6 处）
1. 新增：`src/domains/rmb_fx/macro_adapter.py`
2. 最小防御性修改：`src/domains/rmb_fx/safe_adapter.py`（仅收口 D6b 复审建议 1 的 3 处极端入参防御；不改任何正常行为，不新增错码）
3. 新增：`tests/test_rmb_fx_macro_adapter.py`
4. 最小修改：`tests/test_rmb_fx_safe_adapter.py`（仅清理 `_build_world` 未用键 `"safe_specs": None` + 末尾新增 3 条 `test_d6c_s1_*` 回归；既有 15 条 `test_d6b_*` 零删除、零放宽）
5. 同步更新：`docs/spec/unified_spec_v1_1.md`（§2.2 / §2.3 / §8.3.1 与附录 A）
6. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/`（执行方仅新增 `report.md`；禁止回改 `request.md` 与 `plan.md`）

### 明确非目标与禁改边界（硬约束）
- **14 个 Phase 1a 核心模块零改动**：`src/domains/rmb_fx/` 下的 `__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py` 全部零改动。
- **`adapter_base.py` 与 `fx_adapter.py` 零改动**：本轮复用既有 14 个错码并在新模块独立解析债市交易日历，无需修改 `adapter_base.py` 与 `fx_adapter.py`。
- **其余 27 个既有测试文件全部零改动**（当前 `049fc3ae` 共 28 个 `tests/test_*.py`，除上述允许最小修改的 `tests/test_rmb_fx_safe_adapter.py` 外，其余 27 个均严禁改动，**特别强调 `tests/test_rmb_fx_spec_traceability.py` 与 `tests/test_rmb_fx_fx_adapter.py` 严格零改动**），`tests/fixtures/` 零改动。
- **治理、历史与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`（含 D6a/D6b 全部归档）、生产数据目录与 Docker 镜像严禁触碰；零新增第三方依赖；零网络 I/O；不含同刻在岸/离岸价差（留 D6d）与任何外网抓取或定时调度。

---

## 4. 交付物、验收口径与纪律

1. **验收标准**：以 `plan.md` 第 10 节 `AC-1` ~ `AC-13` 为唯一验收清单，`report.md` 必须严格沿用原始 AC 编号，不合并、不删减、不重排。
2. **三组负向对照**（均在独立 `mktemp -d` 副本 + 冻结镜像执行并清理，主工作区零污染）：
   - 对照 A（移除 `macro_adapter.py`）：`tests/test_rmb_fx_macro_adapter.py` 全部 16 条 `test_d6c_*` 精准 `failed`（`EXIT=1`，零 collection error）；
   - 对照 B（回退 `safe_adapter.py` 至 `049fc3ae`）：`tests/test_rmb_fx_safe_adapter.py` 精确 `3 failed, 15 passed`（`-k d6c_s1_` 精确 `3 failed, 15 deselected`，`EXIT=1`）；
   - 对照 C（回退 `docs/spec/unified_spec_v1_1.md` 至 `049fc3ae`）：`tests/test_rmb_fx_spec_traceability.py` 精确 `2 failed, 10 passed`（`EXIT=1`）。
3. **测试纪律与计数基线**：在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`HOME=/tmp`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`）下全组退出码 `0`、`0 skipped`、`0 errors`；九组基线精确叠加为 `7 / 20 / 39 / 71 / 12 / 19 / 18 / 364 / 389`（另含新增组 `test_rmb_fx_macro_adapter.py` 16）；规范附录 A 精确为 328 条（模块 18 / 对象 26 / 枚举与常量 34 / 错码 209 / 公式与门禁 41），`suggest_appendix_updates(...) == []`。
4. **双绿与交付纪律**：
   - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；
   - 实现提交（`impl_sha`）与报告提交（`report_sha`）严格分离；`report.md` 严格 append-only；评审 `review.md` 由评审方 `agy` 撰写；
   - **合并仅由用户明确授权后使用 merge commit**（禁止 squash merge）；
   - 公开仓库严格脱敏：所有新增/修改代码、`impl_diff` 与本轮 `request.md` / `plan.md` / `report.md` 均须通过 `check_redaction` 零命中自检（禁止私网 IP、私有绝对路径前缀、个人邮箱、凭据令牌或废弃旧路径），提交作者统一使用规范本地标识（`hermes <hermes@local>` / `agy <agy@local>`）。
