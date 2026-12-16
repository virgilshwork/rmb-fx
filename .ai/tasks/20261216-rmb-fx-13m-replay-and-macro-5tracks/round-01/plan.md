# 实现计划：Phase 1b 宏观五主线全覆盖（含 E 频阶梯与 1–2 月合并期接入月报）+ 连续 13 个月历史回填与回放总验收（Task D7b）

---

## 1. 任务元信息与基线复核

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261216-rmb-fx-13m-replay-and-macro-5tracks`（Task D7b，Phase 1b 离线开发收官任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `faccdebbe09cc3217b297504953368041a926b9c`（短 SHA `faccdebb`，PR #21 Task D7a 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-13m-replay-and-macro-5tracks` → `main` |
| Plan 生成时间 | `2026-12-16T13:39:38Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出本 `plan.md`，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑；镜像内依赖版本待执行方按第 11 节现场实测回填，参考 D7a 实测为 python `3.12.16` / duckdb `1.5.5` / pytest `8.4.2`） |

### 1.1 规划阶段实测仓库基线（只读核实）

以下全部事实均于规划阶段在 `main @ faccdebbe09cc3217b297504953368041a926b9c` 通过直读源码与只读 AST/脚本核实：

1. **Git 与源码/测试规模**：
   - `git rev-parse HEAD`：`faccdebbe09cc3217b297504953368041a926b9c`；
   - `src/domains/rmb_fx/*.py`：**20** 个（Phase 1a 14 个核心/视图/报告模块 + Phase 1b 5 个离线适配器 + `workspace_views.py`）；
   - `tests/test_*.py`：**31** 个（其中 `tests/test_rmb_fx_*.py` 为 **25** 个，非 `rmb_fx` 测试 **6** 个共 25 条）。
2. **起点测试计数基线（宿主机无 `duckdb`，采用 AST 静态统计并对照 PR #21 D7a 报告与云端 CI 记录复核；运行态采集与执行须在冻结镜像内完成）**：
   - `tests/test_rmb_fx_policy_events.py`：**7**
   - `tests/test_rmb_fx_renderer.py`：**20**
   - `tests/test_rmb_fx_report_snapshot.py`：**39**
   - 既有定向（`test_rmb_fx_fx_monthly.py` + `test_rmb_fx_monthly.py` + `test_rmb_fx_parquet.py`）：**71**
   - `tests/test_rmb_fx_spec_traceability.py`：**12**
   - `tests/test_rmb_fx_fx_adapter.py`：**19**
   - `tests/test_rmb_fx_safe_adapter.py`：**19**
   - `tests/test_rmb_fx_macro_adapter.py`：**18**
   - `tests/test_rmb_fx_onoffshore_adapter.py`：**16**
   - `tests/test_rmb_fx_safe_monthly.py`：**20**
   - `tests/test_rmb_fx_workspace_views.py`：**12**
   - `tests/test_rmb_fx_*.py`：**400**
   - `tests/` 全量：**425**（`400 + 25`）
3. **规范与附录 A 基线（实跑 `tests/test_rmb_fx_spec_traceability.py` 纯标准库校验函数）**：
   - `docs/spec/unified_spec_v1_1.md`：**651** 行；
   - 附录 A：**365** 行，`ERRS: []`，`suggest_appendix_updates(...)`：`0 []`；
   - 分类计数：`{'模块路径': 20, '对象与字段': 32, '枚举与常量': 42, '错码': 220, '公式与门禁': 51}`；
   - AST 错码总数：**220**（其中 `report_snapshot.py: 37`，`renderer.py: 13`，`monthly.py: 10`，`workspace_views.py: 11` 等 14 个模块；其余 6 个模块为 `0`）。
4. **关键源码锚点实读核实**：
   - `src/domains/rmb_fx/report_snapshot.py`（共 1777 行）：
     - 导入 `monthly`：`L39-42`；错码常量：`L60-88`、`L117-125`；`_POINTER_KEYS`（14 键）：`L99-103`；`RELEASE_GATE_TABLE_V1`：`L174-196`；`classify_domain_issue`：`L206-217`；`DEFAULT_SAFE_SPECS`：`L231-238`；`DEFAULT_YIELD_SPEC`：`L251`；
     - `_collect_macro`：`L630-697`；`_build_summary`：`L703-789`（`fx` 汇总 `L707-719`，`macro_summary` `L770-785`，4 键返回 `L786-789`）；
     - `_validate_specs`：`L801-860`；`build_report_snapshot`：`L875-1091`（16 键 `payload` `L1041-1059`，`stores.append(macro_store)` `L1025-1026`）；
     - `write_report_snapshot`：`L1117-1191`（落盘路径 `L1143-1144`）；`_verify_embedded_policy_events`：`L1276-1308`；`load_report_snapshot`：`L1310-1511`（调用 `_verify_embedded_policy_events` 在 `L1418`）；
     - `build_correction_notice`：`L1517-1637`；`verify_snapshot_inputs`：`L1657-1777`。
   - `src/domains/rmb_fx/renderer.py`（共 1062 行）：
     - 顶层常量与免责声明：`L43-58`；13 个错码：`L60-72`；`_MANIFEST_KEYS`（13 键）：`L74-79`；`_DASH`：`L82`；
     - `_metrics_block`：`L197-301`（`macro` 块 `L263-287`，`policy_events` 条件块 `L289-300`）；
     - `_macro_lines`：`L491-526`；`_display_label`：`L529-537`；`_render_official`：`L594-627`（第四章 `L615-619`）；`_render_correction`：`L630-651`；
     - `render_report`：`L674-802`（`checklist` 16 键 `L749-766`）；`render_dir_for`：`L825-828`；`write_rendered_report`：`L831-881`；`verify_rendered_report`：`L946-1025`。
   - `src/domains/rmb_fx/monthly.py`（共 708 行）：
     - 常量：`STATE_VALUE="value"`、`STATE_WITHDRAWN="withdrawn"`、`STATE_SUPPRESSED="suppressed"`、`STATE_MISSING="missing"`（`L26-29`）、`COMBINED_PERIOD_LABEL = "1–2 月"`（U+2013，`L32`）、`UNIT_PP = "pp"`（`L34`）、`PRIOR_REFERENCE_LABEL = "非本月值"`（`L43`）；
     - `StepRateValue`（9 字段 / `to_json()` 9 键）：`L131-158`；`CombinedPeriodValue`（12 字段 / `to_json()` 12 键）：`L161-193`；
     - `MonthlyReport.get_step_rate(series_id, month, *, as_of=None)`：`L364-445`；
     - `MonthlyReport.get_jan_feb_combined(series_id, month, *, as_of=None)`：`L450-535`；
     - `MonthlyReport.compute_pp_change(series_id, month, *, base_month=None, as_of=None, strict=False)`：`L540-621`。
   - **现状与 `request.md` 差异显式披露（以仓库真实冻结代码为准）**：
     1. **中美 10Y 收益率序列 ID**：`request.md §2.2.1` 写为 `cn_gov_10y` / `us_tsy_10y`，但仓库既有的冻结模块均硬默认 **`yield.cn_10y` / `yield.us_10y`**（`yield_spread.py:32-35` 定义 `CN10Y="yield.cn_10y"`、`US10Y="yield.us_10y"`、`CN10Y_CALENDAR_VERSION="cal-cn-bond-2026"`、`US10Y_CALENDAR_VERSION="cal-us-tsy-2026"`；`macro_adapter.py:59` 定义 `DEFAULT_YIELD_SERIES=(CN10Y, US10Y)`；`report_snapshot.py:245-251` 定义 `DEFAULT_YIELD_SPEC`；且**禁改模块** `workspace_views.py:823-824` 调用 `yield_store.monthly_spread(month, as_of=cutoff, strict=False)` 时无参数覆写，固定查询 `yield.cn_10y` / `yield.us_10y`）。**裁决**：Part B 全链路必须使用代码唯一真相 **`yield.cn_10y`** 与 **`yield.us_10y`**（并配套 `cal-cn-bond-2026` / `cal-us-tsy-2026`），绝不触碰 18 个禁改模块。
     2. **既有夹具 `tests/fixtures/rmb_fx/` 覆盖度**：`tests/fixtures/rmb_fx/` 仅含 `cpi_vintages.json`、`releases.json`、`safe_202610.json` 三个 2026-10 单月文件，且 `safe_202610.json` 使用历史字段 `currency="all"`、`scope="non_bank_private"`（不匹配 `safe_adapter.py:73` `ALLOWED_CROSSBORDER_SCOPES=("customer","bank_self","all")` 与 `DEFAULT_SAFE_SPECS` 的 `currency="CNY"`、`scope="customer"`）。2026-10 三大锚点数值（CFETS `103.77 / +0.55%`、全口径净结汇 `369,700.0 mn` = `1,816,200 - 1,446,500`、代客涉外净收款 `517,000.0 mn` = `5,133,000 - 4,616,000`）与 `test_rmb_fx_renderer.py:51-108`、`test_rmb_fx_report_snapshot.py:310-322` **完全一致**。因此 Part B 在 `tests/test_rmb_fx_13m_replay.py` 内通过 `module` 级 `tmp_path_factory` 构造完整 13 个月离线归档文本/CSV/JSON 文件并全量经由 `fx_adapter` / `safe_adapter` / `macro_adapter` 解析发布，不改 `tests/fixtures/`。
     3. **既有防回归死代码守卫**：`tests/test_rmb_fx_report_snapshot.py:1850-1856`（`test_d3_s2_redundant_need_macro_dead_code_removed`）通过 `inspect.getsource(build_report_snapshot)` 断言源码中**不得出现**字面量 `"if not need_macro:"` 与 `"macro_list = ()"`。Part A 改写 `build_report_snapshot` 时须继续将 `flash` 跳过逻辑收敛于 `_validate_specs(..., validate_macro=need_macro)` 内，绝不引入上述字面量。

---

## 2. 范围、边界与非目标

### 2.1 允许改动路径（仅此 6 处）

1. **扩展源码**：`src/domains/rmb_fx/report_snapshot.py`（仅新增两个默认为空元组的宏观特例可选参数及校验/采集/回放结构校验，零改动既有默认路径与 `RELEASE_GATE_TABLE_V1`）
2. **扩展源码**：`src/domains/rmb_fx/renderer.py`（仅新增可选 `step_rates` 与 `jan_feb_combined` 子表渲染、常量 `COMBINED_PERIOD_DISCLAIMER` 与 `checklist["metrics"]` 条件键，零改动既有默认路径）
3. **新增测试**：`tests/test_rmb_fx_13m_replay.py`（8 条 `test_d7b_*`，采用 `module` 级 `tmp_path_factory` 夹具经真实离线适配器发布 13 个月批次）
4. **追加测试**：`tests/test_rmb_fx_report_snapshot.py`（仅文件末尾追加 6 条 `test_d7b_*`，既有 39 条零改动零放宽）
5. **追加测试**：`tests/test_rmb_fx_renderer.py`（仅文件末尾追加 4 条 `test_d7b_*`，既有 20 条零改动零放宽）
6. **同步规范与交接**：`docs/spec/unified_spec_v1_1.md`（正文 §3.2 / §5 / §7 / §8.3 与附录 A `365 → 367`）及 `.ai/tasks/20261216-rmb-fx-13m-replay-and-macro-5tracks/round-01/`（执行方仅新增 `report.md`，禁止回改 `request.md` 与 `plan.md`）

### 2.2 明确禁止触碰路径（硬约束）

- **18 个既有源码模块严格零改动**：`__init__.py`、`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`、`onoffshore_adapter.py`、`workspace_views.py`。
- **其余 29 个既有测试文件与 `tests/fixtures/` 全部零改动**：特别是 `tests/test_rmb_fx_spec_traceability.py` 及全部既有断言。
- **冻结契约与治理文件零改动**：`RELEASE_GATE_TABLE_V1`、`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档目录、生产数据目录与 Docker 镜像严禁触碰；零新增第三方依赖；零网络 I/O；不将 `fx.price_intraday` 接入报告层（维持 D6d 冻结边界）。

---

## 3. 决策定稿（D7b-1 ~ D7b-3 与关键边界分支）

### 3.1 D7b-1：`step_rates` / `jan_feb_combined` 存放结构、`summary["macro"]` 形状与 `load_report_snapshot` 校验

- **唯一裁决**：
  1. **`sections["macro"]` 条件挂载**：
     - 常规键保持 `{"status", "series_ids", "items"}` 不变；
     - 仅当 `report_kind == "official"` 且 `macro_step_rate_series` 非空时，在 `sections["macro"]` 增设 `"step_rates": {"series_ids": [...], "items": {sid: StepRateValue.to_json(), ...}}`；
     - 仅当 `report_kind == "official"` 且 `curr_start.month == 2` 且 `macro_combined_jan_feb_series` 非空时，在 `sections["macro"]` 增设 `"jan_feb_combined": {"series_ids": [...], "items": {sid: CombinedPeriodValue.to_json(), ...}}`；
     - 其余情形（默认 `()`、非 2 月份、`flash`）**严禁出现**这两个键，保证未启用时与基线逐字节一致。
  2. **`summary["macro"]` 保持纯常规序列映射不变**：
     - `summary` 顶层维持精确 4 键（`fx` / `safe` / `yield_spread` / `macro`）；
     - `summary["macro"]` 维持原有 `{series_id: {value, state, release_id, available_at, selection_basis, display_status, prior_reference}}` 同构字典结构（`flash` 时为 `None`，常规 `macro_series=()` 时为 `{}`），**不**向 `summary["macro"]` 混入 `"step_rates"` / `"jan_feb_combined"` 元键（沿用 D4 `policy_events` 只挂 `sections["policy_events"]`、不改 `summary` 的既有架构）。
  3. **`load_report_snapshot` 向后兼容结构校验**：
     - 新增内部校验 `_verify_macro_special_sections(payload, pointer)`，在 `load_report_snapshot` 调用 `_verify_embedded_policy_events(payload, pointer)` 后立即执行；
     - 若 `sections["macro"]` 不含 `"step_rates"` 与 `"jan_feb_combined"`，直接放行（100% 兼容历史快照）；
     - 若任一键存在，强校验：① `report_kind` 必须为 `"official"`（`flash` 注入抛 `CODE_SNAPSHOT_INVALID`）；② `"jan_feb_combined"` 存在时 `report_month.month` 必须为 `2`（非 2 月注入抛 `CODE_SNAPSHOT_INVALID`）；③ `series_ids` 为非空无重复非空白字符串列表且 `set(items) == set(series_ids)`；④ 跨组序列 ID 互不相交（与 `sections["macro"]["series_ids"]` 及彼此无交集）；⑤ 每条 `items[sid]` 的必填字段、类型、有限性、`series_id == sid`、`month == pointer["report_month"]`、`effective_date`（`step_rates` 为 `state=="value"` 时必为合法 ISO 日期）、`period_label == "1–2 月"`、`is_combined_period is True`、`period_start`/`period_end`（精确匹配 `YYYY-01-01` 与当年 2 月末，平/闰年自适应）全部合法，否则一律抛 `ViewError(CODE_SNAPSHOT_INVALID, ...)`。
- **备选与否决理由**：
  - *备选 A（把 `step_rates` / `jan_feb_combined` 塞进 `summary["macro"]`）*：破坏 `summary["macro"]` 作为 `dict[series_id, item]` 的同构契约，可能导致调用方遍历 `summary["macro"].items()` 触发 `KeyError` 或与保留字冲突，且与 D4 `policy_events` 仅存 `sections` 的设计不一致；
  - *备选 B（始终写入空 `"step_rates": {}` / `"jan_feb_combined": {}`）*：破坏未传参时的逐字节零回归铁律。

### 3.2 D7b-2：参数合法性、组内去重与跨组串用拦截时机及错码

- **唯一裁决**：
  - 全部前置校验统一在 `_validate_specs(..., validate_macro=need_macro)` 内完成，复用既有受控错码 **`CODE_SPEC_INVALID`（`"SPEC_INVALID"`）**，**不新增错码**（`report_snapshot.py` 错码维持 **37** 个、全库维持 **220** 个）：
    1. **容器类型**：`validate_macro=True` 时，`macro_step_rate_series` / `macro_combined_jan_feb_series` 若非 `Sequence` 或为裸 `str`/`bytes`/`bytearray`（`None` 按空 `()` 处理或直接拒非序列——默认值 `()`，显式传 `None` 按既有 `or ()` 习惯兼容，显式传裸 `str`/`bytes`/`int` 等非序列一律抛 `CODE_SPEC_INVALID`）；
    2. **元素校验**：每个元素须为非空 `str` 且不含首尾空白（`not isinstance(sid, str) or not sid.strip() or sid != sid.strip()` → 抛 `CODE_SPEC_INVALID`）；
    3. **组内重复**：沿用 `fx_series`（`L815-816`）与 `macro_series`（`L855-856`）语义，**去重并保留首次出现顺序**；
    4. **跨组串用拦截**：若同一 `series_id` 同时出现在 `{macro_list, step_rate_list, combined_list}` 中任意两组（`macro ∩ step_rate`、`macro ∩ combined` 或 `step_rate ∩ combined`），**无论报告月是否为 2 月，一律在 `_validate_specs` 立即抛 `ViewError(CODE_SPEC_INVALID, ...)`**，防止单月/阶梯/合并期语义串用与 `advisories`/`blockers` 键冲突；
    5. **`macro_store is None`**：在 `official`（`validate_macro=True`）下，只要 `macro_list`、`step_rate_list`、`combined_list` 三者之一非空且 `macro_store is None`，**无论报告月是否为 2 月，一律抛 `ViewError(CODE_SPEC_INVALID, ...)`**（配置 Fail-Fast 一致性）。
- **备选与否决理由**：
  - *备选 A（新增 `CODE_MACRO_SPEC_CONFLICT` 错码）*：无额外机器处理语义，反而破坏错误码集稳定并触发无谓的门禁/附录膨胀；
  - *备选 B（仅在 2 月校验 `macro_combined_jan_feb_series` 合法性与跨组冲突）*：导致同一份全年配置在 1 月/10 月静默通过、到 2 月才突然炸错，违背 Fail-Fast 原则。

### 3.3 D7b-3：`checklist["metrics"]` 新增键与空态规则

- **唯一裁决**：
  - 在 `renderer.py` 的 `_metrics_block` 中：
    - 仅当 `sections["macro"].get("step_rates")` 存在且 `series_ids` 非空时，在 `checklist["metrics"]` 顶层增设 **`"macro_step_rates"`** 键；
    - 仅当 `sections["macro"].get("jan_feb_combined")` 存在且 `series_ids` 非空时，在 `checklist["metrics"]` 顶层增设 **`"macro_jan_feb_combined"`** 键；
    - 两者均不存在或为空时（含全部基线 `official`、`flash`、`correction_notice` 快照），这两个键**绝不出现**在 `checklist["metrics"]` 中，确保既有 20 条 `renderer` 测试键集与哈希逐字节不变。
  - 原始值保留：两个新键内的 `"value"` 均经 `_zero(_finite(item.get("value")))` 处理（保留 `snapshot.json` 未舍入原始有限浮点，`-0.0 → 0.0`，缺失/屏蔽/撤回为 `None`）。
- **备选与否决理由**：
  - *备选（挂在 `checklist["metrics"]["macro"]` 下或恒输出 `None`/`{}`）*：前者污染 `metrics["macro"]` 同构键空间，后者直接破坏既有 `checklist.json` 与 `render_sha256` 逐字节一致铁律。

### 3.4 关键边界分支精确矩阵

| 场景 | `report_kind` | `curr_start.month` | `macro_store` | 行为与返回 / 错码 |
|---|---|---|---|---|
| 均为空 `()` | `official` | 任意 | `None` 或 `ViewStore` | 零改动基线路径；`sections["macro"]` 仅 3 键；`payload_bytes` / `manifest_sha256` 与 `faccdebb` 逐字节一致 |
| 任意特例参数非空 | `flash` | 任意 | `None` 或 `ViewStore` | 完全跳过不校验元素也不读 `macro_store`（与 `test_d2_flash_ignores_macro_series_and_macro_store` 一致）；`sections["macro"] = {"status":"skipped","series_ids":[],"items":{}}`；`summary["macro"] = None` |
| `macro_step_rate_series` 非空 | `official` | 任意 | `None` | 抛 `ViewError(CODE_SPEC_INVALID, ...)` |
| `macro_combined_jan_feb_series` 非空 | `official` | `!= 2` | `None` | 抛 `ViewError(CODE_SPEC_INVALID, ...)`（配置前置校验 Fail-Fast） |
| `macro_combined_jan_feb_series` 非空 | `official` | `!= 2` | `ViewStore` | 安全跳过，**不调用** `get_jan_feb_combined`，**不写入** `sections["macro"]["jan_feb_combined"]`，不报错、不产生 advisory；若此时 `macro_series=()` 且 `macro_step_rate_series=()`，不向 `stores` 追加 `macro_store` |
| `macro_combined_jan_feb_series` 非空 | `official` | `== 2` | `ViewStore` | 逐序列调用 `get_jan_feb_combined(sid, curr_start, as_of=cutoff)`，写入 `sections["macro"]["jan_feb_combined"]`，并确保 `macro_store` 进入 `stores` / `inputs` |
| `macro_step_rate_series` 非空且 `macro_series=()` | `official` | 任意 | `ViewStore` | 正常采集写入 `sections["macro"]["step_rates"]`，`sections["macro"]["items"] == {}`、`summary["macro"] == {}`，且 `macro_store` 必须进入 `stores` / `inputs`（供 `verify_snapshot_inputs` 复验） |

---

## 4. 零回归契约与逐字节等价验证设计

1. **既有接口与顶层形状冻结核对**：
   - `build_report_snapshot(...)`（`report_snapshot.py:875-894`）既有 17 个关键字参数名称、顺序、默认值与返回 `BuiltSnapshot` 完全不变，仅在 `macro_series: Sequence[str] = ()` 之后追加两个带默认值 `()` 的关键字参数：
     - `macro_step_rate_series: Sequence[str] = ()`
     - `macro_combined_jan_feb_series: Sequence[str] = ()`
   - `snapshot.json`（`flash`/`official`）顶层精确 **16 键**；`correction_notice` 顶层精确 **15 键**；`pointer.json` 精确 **14 键**；`summary` 顶层精确 **4 键**；`checklist.json` 精确 **16 键**；`render_manifest.json` 精确 **13 键**；`RELEASE_GATE_TABLE_V1`（`MappingProxyType`）一字不改。
2. **默认路径逐字节等价保证机制**：
   - 当 `macro_step_rate_series=()` 且 `macro_combined_jan_feb_series=()` 时：
     - `_collect_macro` 返回与基线完全相同的 `{"status": ..., "series_ids": [...], "items": {...}}`（不附带 `"step_rates"` / `"jan_feb_combined"` 键）；
     - `macro_used` 退化为 `bool(macro_list)`，与既有 `if macro_list: stores.append(macro_store)` 逻辑 100% 等价；
     - `_build_summary` 不改动；`canonical_json_bytes(payload)` 字节流与 `manifest_sha256` 逐字节不变；
     - `renderer.py` 的 `_macro_lines` 与 `_metrics_block` 在检测到 `sections["macro"]` 不含 `"step_rates"` 与 `"jan_feb_combined"` 时，走与基线完全一致的代码路径，`report.md`、`checklist.json`、`render_manifest.json`、`render_sha256` 逐字节不变。
3. **测试实证方法（严禁硬编码未实跑哈希）**：
   - 在 `tests/test_rmb_fx_report_snapshot.py` 追加 `test_d7b_default_empty_macro_special_params_byte_identical_to_baseline`：同一固定输入与 `generated_at` 下对比「省略新参数」vs「显式传 `macro_step_rate_series=(), macro_combined_jan_feb_series=()`」，断言 `payload_bytes`、`manifest_sha256`、16 键、14 键、4 键、`sections["macro"]` 精确 3 键、`summary["macro"]` 均逐字节/逐键相等；同时在负向对照 A（回退 `report_snapshot.py` & `renderer.py` 至 `faccdebb`）或专项脚本中可将 `faccdebb` 产出的 `manifest_sha256` / `render_sha256` 与本轮默认路径产出逐字节比对（报告中仅记录现场实跑得到的真实哈希）。

---

## 5. Part A 详细实现规格（`report_snapshot.py` & `renderer.py`）

### 5.1 `src/domains/rmb_fx/report_snapshot.py`

**行号与附录最小位移策略**：
- `L39-42` 的 `from src.domains.rmb_fx.monthly import (...)` 在原 4 行内补充导入 `COMBINED_PERIOD_LABEL`（保持 4 行不变），确保 `L1-320` 全部 43 条既有附录 A 记录（含全部 37 个错码常量、`RELEASE_GATE_TABLE_V1`、`DEFAULT_SAFE_SPECS`、`_POINTER_KEYS`、`classify_domain_issue`）**0 位移**；
- 禁止新增任何 `CODE_*` 常量或新的 `ViewError("NEW_LITERAL", ...)` 字面量，保持 AST 错码精确 **37** 个不变。

**具体改动点**：

1. **新增无路径固定文案辅助**（紧接 `_advisory_detail_macro` `L466` 之后，文案仅含 `series_id` 与 ISO 日期，不含 `/` 或本地路径）：
   - `_advisory_detail_macro_step_rate(state: str, series_id: str, curr_start: date, effective_date: date | None) -> str`
   - `_advisory_detail_macro_combined(state: str, series_id: str, period_start: date, period_end: date) -> str`
2. **扩展 `_collect_macro`**（`L630-697`）：
   - 签名增加关键字参数 `step_rate_series: Sequence[str] = ()`、`combined_jan_feb_series: Sequence[str] = ()`；
   - `active_combined = tuple(combined_jan_feb_series) if curr_start.month == 2 else ()`；
   - 若 `not macro_series and not step_rate_series and not active_combined`：直接返回 `{"status": "ok", "series_ids": [], "items": {}}, [], []`（与基线完全一致）；
   - 常规 `macro_series` 循环逻辑保持 100% 不变；
   - **`step_rate_series` 采集循环**（仅当 `step_rate_series` 非空）：
     - 调用 `sv = report.get_step_rate(sid, curr_start, as_of=cutoff)`；
     - 捕获 `MonthlyError as exc`：构造 9 键条目（`series_id`, `month=curr_start.isoformat()`, `as_of=cutoff.isoformat()`, `state="ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS" else "invalid"`, `value=None`, `effective_date=None`, `release_id=None`, `available_at=None`, `selection_basis=exc.message`）；按 `classify_domain_issue(report_kind, "macro", exc.code)` 归入 `blockers`（`AVAILABLE_AT_AMBIGUOUS` 与 `OBSERVATION_INVALID` 均不在 `_MACRO_ADVISORY_CODES`，必然 Fail-Closed 阻断）；
     - 正常返回时：`entry = sv.to_json()`；`entry["value"] = _finite_or_none(entry.get("value"))`；
     - 判断有效值：`is_valid = sv.state == STATE_VALUE and isinstance(sv.value, (int, float)) and not isinstance(sv.value, bool) and math.isfinite(sv.value)`；
     - 若非有效值：
       - 若 `sv.state == STATE_VALUE`（说明非有限浮点或 bool）：`code = CODE_MACRO_OBSERVATION_INVALID` → 经 `classify_domain_issue` 入 `blockers`，`entry["value"]` 已清洗为 `None`；
       - 否则 `code = _MACRO_BLOCKER_CODES.get(sv.state, CODE_MACRO_OBSERVATION_INVALID)`（`STATE_MISSING`→`CODE_MACRO_OBSERVATION_MISSING`，`STATE_WITHDRAWN`→`CODE_MACRO_OBSERVATION_WITHDRAWN`，`STATE_SUPPRESSED`→`CODE_MACRO_OBSERVATION_SUPPRESSED`）：在 `official` 下经 `classify_domain_issue` 归入 `advisories`（不阻断），`STATE_SUPPRESSED` 保留 `sv.effective_date` 不回退；
     - 写入 `section["step_rates"] = {"series_ids": list(step_rate_series), "items": step_items}`。
   - **`active_combined` 采集循环**（仅当 `curr_start.month == 2` 且 `combined_jan_feb_series` 非空）：
     - 预先算好 `comb_start = date(curr_start.year, 1, 1)`、`comb_end = month_window(curr_start).period_end`；
     - 调用 `cv = report.get_jan_feb_combined(sid, curr_start, as_of=cutoff)`；
     - 捕获 `MonthlyError as exc`：构造 12 键条目（`series_id`, `month`, `period_start`, `period_end`, `period_label=COMBINED_PERIOD_LABEL`, `is_combined_period=True`, `as_of`, `state="ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS" else "invalid"`, `value=None`, `release_id=None`, `available_at=None`, `selection_basis=exc.message`）；按 `classify_domain_issue` 归入 `blockers`；
     - 正常返回时：`entry = cv.to_json()`；`entry["value"] = _finite_or_none(entry.get("value"))`；
     - 非有效值处理与上完全对称：`STATE_MISSING`/`STATE_WITHDRAWN`/`STATE_SUPPRESSED` 归 `advisories` 不阻断，`STATE_VALUE` 但非有限浮点归 `CODE_MACRO_OBSERVATION_INVALID` 入 `blockers` 且 `value` 清洗为 `None`；
     - 写入 `section["jan_feb_combined"] = {"series_ids": list(active_combined), "items": combined_items}`。
   - `section["status"]`：`STATUS_BLOCKED` if `blockers` else (`STATUS_ADVISORY` if `advisories` else `"ok"`)。
3. **扩展 `_validate_specs`**（`L801-860`）：
   - 新增关键字参数 `macro_step_rate_series: Sequence[str] = ()`、`macro_combined_jan_feb_series: Sequence[str] = ()`，返回 5 元组 `(fx_tuple, safe_tuple, macro_tuple, step_rate_tuple, combined_tuple)`；
   - 实现私有辅助 `_validate_series_group(raw, label)`：
     - `raw is None` → 返回 `[]`；
     - `isinstance(raw, (str, bytes, bytearray)) or not isinstance(raw, Sequence)` → `raise ViewError(CODE_SPEC_INVALID, f"{label} 必须为字符串序列（不得传裸字符串）")`；
     - 逐元素校验 `isinstance(sid, str) and bool(sid.strip()) and sid == sid.strip()`（否则 `CODE_SPEC_INVALID`），去重保序；
   - 仅在 `validate_macro=True` 时校验 `macro_step_rate_series` 与 `macro_combined_jan_feb_series`；`validate_macro=False`（`flash`）直接置空 `()`；
   - 跨组交集校验（`validate_macro=True`）：
     - 依次检查 `set(macro_list) & set(step_list)`、`set(macro_list) & set(combined_list)`、`set(step_list) & set(combined_list)`，任一非空即抛 `ViewError(CODE_SPEC_INVALID, f"宏观序列配置跨组重复：{sorted(overlap)}")`；
   - `macro_store` 非空校验：
     - `if validate_macro and (macro_list or step_list or combined_list) and macro_store is None:` → `raise ViewError(CODE_SPEC_INVALID, ...)`。
4. **扩展 `build_report_snapshot`**（`L875-1091`）：
   - 在 `macro_series: Sequence[str] = ()` 后新增 `macro_step_rate_series: Sequence[str] = ()`、`macro_combined_jan_feb_series: Sequence[str] = ()`；
   - 调用 `_validate_specs` 接收 5 元组 `fx_list, specs, macro_list, step_rate_list, combined_list`；
   - `if need_macro:` 分支内调用 `_collect_macro(report_kind, macro_store, macro_list, curr_start, cutoff, step_rate_series=step_rate_list, combined_jan_feb_series=combined_list)`；
   - `stores.append(macro_store)` 条件改为 `if macro_list or step_rate_list or (combined_list and curr_start.month == 2): stores.append(macro_store)`；
   - **严格避开** `test_d3_s2_redundant_need_macro_dead_code_removed` 断言禁止的两个字面量（`"if not need_macro:"`、`"macro_list = ()"`）。
5. **扩展 `load_report_snapshot`（新增 `_verify_macro_special_sections`）**：
   - 按 §3.1 裁决实现 `_verify_macro_special_sections(payload, pointer)`，在 `load_report_snapshot` 中紧接 `_verify_embedded_policy_events(payload, pointer)` 之后调用；
   - 所有异常均抛 `ViewError(CODE_SNAPSHOT_INVALID, ...)`，不引入新错码。

### 5.2 `src/domains/rmb_fx/renderer.py`

**行号与附录最小位移策略**：
- 在 `L82`（`_DASH = "—"`）之后追加公开常量 `COMBINED_PERIOD_DISCLAIMER = "合并累计期，不替代 2 月单月值。"` 并加入 `__all__`（`L1028-1062`），使 `L1-82` 全部 16 条既有附录 A 记录（`RENDER_OBJECT`、`STAGING_PREFIX`、13 个 `CODE_*`、`_MANIFEST_KEYS`）**0 位移**；
- 禁止新增任何错码常量，保持 `renderer.py` 错码精确 **13** 个不变。

**具体改动点**：

1. **扩展 `_metrics_block`**（`L197-301`）：
   - 在 `metrics["macro"] = ...` 之后、`policy_manifest` 块之前，检查 `macro_section = sections.get("macro") or {}`：
     - 若 `isinstance(macro_section.get("step_rates"), dict)` 且 `macro_section["step_rates"].get("series_ids")` 非空：
       写入 `metrics["macro_step_rates"]`（按 `series_ids` 顺序映射每个 `sid` → `{"value": _zero(_finite(item.get("value"))), "state": item.get("state"), "effective_date": item.get("effective_date"), "release_id": item.get("release_id"), "available_at": item.get("available_at")}`）；
     - 若 `isinstance(macro_section.get("jan_feb_combined"), dict)` 且 `macro_section["jan_feb_combined"].get("series_ids")` 非空：
       写入 `metrics["macro_jan_feb_combined"]`（按 `series_ids` 顺序映射每个 `sid` → `{"value": _zero(_finite(item.get("value"))), "state": item.get("state"), "period_start": item.get("period_start"), "period_end": item.get("period_end"), "period_label": item.get("period_label"), "is_combined_period": item.get("is_combined_period"), "release_id": item.get("release_id"), "available_at": item.get("available_at")}`）；
     - 不存在或为空时绝不写入这两个键。
2. **扩展 `_macro_lines`**（`L491-526`）：
   - 读取 `step_section = section.get("step_rates")`（若为 `dict` 且 `series_ids` 非空则启用）与 `comb_section = section.get("jan_feb_combined")`（若为 `dict` 且 `series_ids` 非空则启用）；
   - 当 `not rows and not has_step and not has_comb` 时，原样返回 `[heading, "", f"{_DASH}（本期未配置宏观序列）", ""]`（与基线逐字节一致）；
   - 当 `rows` 非空时，先原样渲染常规 6 列表；
   - **子表 A：政策利率阶梯（仅 `has_step` 时渲染）**：
     - 子标题：`#### 政策利率阶梯（E 频，按生效日）`
     - 5 列表头：`| 序列 | 生效日 | 当期生效值 / 状态 | 发布版本 | 可用时刻 |`
     - 排序：严格按 `step_section["series_ids"]` 顺序；
     - 格式化：`state == "value"` 且值有限 → `_fmt(item.get("value"), 2)`（2 位小数、`-0.0` 归零为 `0.00`）；非值状态 → `f"{_DASH}（{_step_rate_state_label(state)}）"`（`missing`→`**无可见生效节点**`，`suppressed`→`**源端屏蔽**（不回退更早生效日）`，`withdrawn`→`**已撤回**（不复活旧值）`，其余→`数据无效`）；`生效日` / `发布版本` / `可用时刻` 经 `_text(...)` 渲染（空值统一 `—`）；
     - 尾注：`E 频阶梯按两段式选版（生效日 <= 月末，可用时刻 <= as_of）；撤回节点整点剔除，屏蔽节点不回退更早生效日。`
   - **子表 B：1–2 月合并累计指标（仅 `has_comb` 时渲染）**：
     - 子标题：`#### 1–2 月合并累计指标`
     - 6 列表头：`| 指标 | 期间标签 | 统计区间 | 合并期值 / 状态 | 发布版本 | 可用时刻 |`
     - 排序：严格按 `comb_section["series_ids"]` 顺序；
     - 格式化：`期间标签` 输出 `_text(item.get("period_label"))`（即 `1–2 月`，U+2013）；`统计区间` 输出 `f"{_text(item.get('period_start'))} ~ {_text(item.get('period_end'))}"`（如 `2026-01-01 ~ 2026-02-28`）；`合并期值 / 状态`：`state == "value"` 且值有限 → `_fmt(item.get("value"), 2)`，否则 `f"{_DASH}（{_combined_state_label(state)}）"`（`missing`→`**待公布**`，`withdrawn`→`**已撤回**（不复活旧值）`，`suppressed`→`**源端屏蔽**（不补零）`，其余→`数据无效`）；
     - 固定说明行：直接输出 `COMBINED_PERIOD_DISCLAIMER`（`合并累计期，不替代 2 月单月值。`）。
3. **`correction_notice` 边界**：
   - `_render_correction`（`L630-651`）完全不读取 `sections`，依然只输出通告元信息、受影响目标与合规声明，绝不输出 1–4 节数据表或宏观特例子表；`checklist["metrics"]` 不含 `"macro_step_rates"` / `"macro_jan_feb_combined"`。

---

## 6. Part B 详细测试设计（`tests/test_rmb_fx_13m_replay.py`）

### 6.1 架构与 `module` 级 `tmp_path_factory` 共享基准夹具

- **顶层导入规范**：模块顶层仅导入标准库、`pytest` 及既有稳定契约/适配器/视图模块（`report_snapshot` 与 `renderer` 经 `_rs()` / `_rd()` 延迟导入），确保任何回退或负向对照均 **0 collection error**。
- **性能与隔离架构**：
  - 定义 `module` 级夹具 `replay_world_13m(tmp_path_factory)`：一次性在共享只读根目录写入 `2025-10` 至 `2026-10`（共 **13 个自然月**）离线原始归档文件，并**100% 经由真实 D6a–D6c 适配器解析与发布**（严禁绕过适配器手塞表）：
    1. **FX 域（`fx_adapter`）**：
       - 1 份交易日历 JSON 归档覆盖 `2025-10-01`..`2026-12-31`（三序列 `fx.usd_cny`/`cal-cny-2026`、`fx.usd_cnh`/`cal-cnh-2026`、`cfets.rmb_index`/`cal-cfets-2026`，可核验官方日历说明）→ `read_raw_artifact` → `parse_trading_calendar_archive(..., require_verifiable=True)`；
       - 13 份月度 CFETS 中文公告纯文本/HTML 归档 → `parse_cfets_index_announcement`（其中 `2026-09` = `103.20 / +0.50%`，`2026-10` 锚点 = **`103.77 / +0.55%`**）；
       - 1 份（或按月）双边汇率 CSV 归档覆盖 13 个月 `fx.usd_cny`（`16:30 CST closing`）与 `fx.usd_cnh`（`17:00 HKT closing`）→ `parse_fx_bilateral_archive`（其中 `2026-09` USD/CNY `7.0500` / USD/CNH `7.0600`，`2026-10` USD/CNY `7.1200` / USD/CNH `7.1350`）；
       - 全部经 `build_release_from_artifact` + `publish_fx_archive_batches` 发布标准 Parquet 批次（各月 `available_at` 落在当月最后一个交易日收盘后 `18:00+08:00`，实现无前视自然月截止可见）。
    2. **SAFE 域（`safe_adapter`）**：
       - 13 个月银行结售汇 CSV 归档（含 `customer`、`bank_self`、`all` 三口径，原始单位 `亿元`，`currency="CNY"`）→ `parse_safe_conversion_archive(..., default_original_unit="亿元")` → **强制通过 `check_safe_scope_reconciliation(..., require_complete=True)`** 验证全部 13 个月满足 `customer + bank_self == all`；
       - 13 个月代客涉外收付款 CSV 归档（`scope="customer"`，原始单位 `亿元`，`currency="CNY"`）→ `parse_safe_crossborder_archive(..., default_original_unit="亿元")`；
       - 全部经 `build_release_from_artifact` + `publish_safe_archive_batches` 发布（每月 SAFE 数据 `available_at` 落在当月最后一日 `20:00+08:00`，便于 `month_window(M).cutoff` 无前视回放；同时保留 `2026-10` 等可测显式 `as_of`）。
    3. **宏观五主线 + 10Y 利差（`macro_adapter`）**：
       - 1 份 `macro.series` 元数据 JSON 归档登记全部 **9 条序列**（覆盖五大主线）→ `parse_macro_series_archive`：
         | 主线 | `series_id` | `frequency` | `measure` | `unit` | `seasonal_adjustment` | `economy` | 关键设计 |
         |---|---|---|---|---|---|---|---|
         | 需求与生产 | `cn_mfg_pmi` | `M` | `level` | `index_pt` | `SA` | `CN` | 13 个月连续值（`2025-10`..`2026-10`，`2026-10` = `50.20`） |
         | 需求与生产 | `cn_industrial_output_ytd_yoy` | `M` | `ytd_yoy_pct` | `pct` | `NSA` | `CN` | 仅发 `2026-01-01..2026-02-28` 合并累计期（`6.20`），不发 2 月单月行（证零串读） |
         | 物价 | `cn_cpi_yoy` | `M` | `yoy_pct` | `pct` | `NSA` | `CN` | 13 个月连续值：`2025-10` = `0.10`、…、`2026-09` = `0.60`、`2026-10` = `0.40`（12M 同比 `pp_change = +0.30 pp`） |
         | 信用与利率 | `cn_tsf_stock_yoy` | `M` | `yoy_pct` | `pct` | `NSA` | `CN` | `2025-10`..`2026-09`（`2026-09` = `8.10`）；`2026-10` 留空测 `pending_release` + 9 月 `prior_reference`（「非本月值」） |
         | 信用与利率 | `yield.cn_10y`（注：代码 SSOT，见 §1.1） | `D` | `yield_pct` | `pct` | `NA` | `CN` | `tenor="10Y"`；13 个月月末共同观测日日频（`2026-09` = `2.20%`，`2026-10` = `2.45%`），经 `parse_yield_daily_archive` |
         | 信用与利率 | `yield.us_10y`（注：代码 SSOT，见 §1.1） | `D` | `yield_pct` | `pct` | `NA` | `US` | `tenor="10Y"`；13 个月月末共同观测日日频（`2026-09` = `2.40%`，`2026-10` = `2.30%`，`2026-10` 利差 `+15.00 bp` / 变动 `+35.00 bp`） |
         | 外贸 | `cn_trade_balance_usd` | `M` | `balance` | `usd_mn` | `NSA` | `CN` | 13 个月连续值，含负值（`2026-01 = -12500.0`）、零值（`2026-02 = 0.0`）与正值（`2026-10 = 84500.0`） |
         | 外部美元环境 | `us_dxy` | `M` | `level` | `index_pt` | `NA` | `US` | 13 个月连续值（`2026-10 = 104.20`） |
         | 外部美元环境 | `us_fed_funds_upper` | `E` | `level` | `pct` | `NA` | `US` | 生效日阶梯：`2025-11-07=4.75`、`2025-12-18=4.50`（`2026-02` 生效）、`2026-06-18=4.25`、`2026-09-17=4.00`、`2026-10-29=3.75`（v1）→ 同日 `withdrawn`（v2，更晚 `available_at`）→ `2026-10` 选中 `2026-09-17 / 4.00` 且不复活 `3.75` |
       - 债市日历归档（`cal-cn-bond-2026` & `cal-us-tsy-2026`，覆盖 `2025-10-01`..`2026-12-31`）→ `parse_yield_calendar_archive(..., require_verifiable=True)`；
       - 全部经 `parse_macro_observation_archive(..., series_catalog=catalog)`、`parse_yield_daily_archive(..., default_unit="pct")` 与 `publish_macro_archive_batches` 发布；
       - 配套 `PolicyEventsManifest`（`2026-02` 与 `2026-10` 各 1 份，经 `build_policy_events_manifest` + `write_policy_events_manifest` 冻结）。
  - **严格只读基准隔离**：修订演练（用例 7）与撤回演练（用例 8）在各自函数级 `tmp_path` 中仅追加新的增量修订/撤回批次，并与只读共享基准批次合并传入只读 Store/Views，**绝不写入或修改共享基准目录**，整套执行预计 25–45 秒可控。

### 6.2 13 个月 SAFE 精确数据与滚动 3M 净额核对表（百万人民币 `mn`，原始归档按 `亿元` 输入）

| 月份 | 代客结售汇净额 | 代客结售汇 3M 滚动 | 全口径结售汇净额 | 全口径结售汇 3M 滚动 | 代客涉外净收款 | 代客涉外 3M 滚动 | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| `2025-10` | `-50,000.0` | **`NULL`** | `-20,000.0` | **`NULL`** | `+100,000.0` | **`NULL`** | 缺 `M-2`/`M-1`，`safe_status="partial"` |
| `2025-11` | `+50,000.0` | **`NULL`** | `+60,000.0` | **`NULL`** | `-50,000.0` | **`NULL`** | 缺 `M-2`，`safe_status="partial"` |
| `2025-12` | `+100,000.0` | `+100,000.0` | `+120,000.0` | `+160,000.0` | `+200,000.0` | `+250,000.0` | 首个完整 3M 窗口 |
| `2026-01` | `-80,000.0` | `+70,000.0` | `-60,000.0` | `+120,000.0` | `-100,000.0` | `+50,000.0` | **跨年窗口 `2025-11..2026-01`** |
| `2026-02` | `+30,000.0` | `+50,000.0` | `+40,000.0` | `+100,000.0` | `+100,000.0` | `+200,000.0` | 代表月 1（1–2 月合并期） |
| `2026-03` | `+60,000.0` | `+10,000.0` | `+80,000.0` | `+60,000.0` | `+150,000.0` | `+150,000.0` | |
| `2026-04` | `+50,000.0` | `+140,000.0` | `+40,000.0` | `+160,000.0` | `+80,000.0` | `+330,000.0` | |
| `2026-05` | `+90,000.0` | `+200,000.0` | `+110,000.0` | `+230,000.0` | `+150,000.0` | `+380,000.0` | |
| `2026-06` | `+120,000.0` | `+260,000.0` | `+140,000.0` | `+290,000.0` | `+200,000.0` | `+430,000.0` | |
| `2026-07` | `+70,000.0` | `+280,000.0` | `+90,000.0` | `+340,000.0` | `+120,000.0` | `+470,000.0` | |
| `2026-08` | `+100,000.0` | `+290,000.0` | `+130,000.0` | `+360,000.0` | `+180,000.0` | `+500,000.0` | 修订演练目标月（`+30,000.0 mn`） |
| `2026-09` | `-50,000.0` | `+120,000.0` | `-100,000.0` | `+120,000.0` | `+316,000.0` | `+616,000.0` | 与既有锚点基期一致 |
| `2026-10` | **`+300,000.0`** | `+350,000.0` | **`+369,700.0`** | `+399,700.0` | **`+517,000.0`** | `+1,013,000.0` | **2026-10 锚点**（全口径 `3,697 亿元`、涉外 `5,170 亿元`） |

（注：全部 13 个月同时入库 `bank_self = all - customer`，满足 `check_safe_scope_reconciliation(require_complete=True)`。）

### 6.3 `tests/test_rmb_fx_13m_replay.py` 逐条用例清单（8 条 `test_d7b_*`）

| # | 用例名 | 精确输入 / 操作 | 精确预期输出与断言 | 负向对照 A 预期 |
|---:|---|---|---|---|
| 1 | `test_d7b_13m_five_macro_tracks_adapter_ingest_and_macro_observations_view` | `replay_world_13m` 全量批次注入 `WorkspaceViews.build_macro_observations(..., require_series_coverage=True)` | 全部 9 序列（覆盖 5 主线）经真实适配器入库；`macro_observations` 精确 26 列且无 NULL 元数据（非利率序列 `tenor` 为 NULL、`yield.*` `tenor=="10Y"`）；`query_macro_observations_as_of` 在 `2026-10-30T10:00` 见 `us_fed_funds_upper@2026-10-29=3.75`，在 `2026-10-31T23:59` 见 `status=="withdrawn"` 且 `value is None`（不复活）；`cn_industrial_output_ytd_yoy` 合并期独立保留；13 月 SAFE 三口径硬勾稽通过 | PASS（仅用 D6a–D7a） |
| 2 | `test_d7b_13m_rmb_fx_monthly_wide_view_rolling_3m_anchors_and_zero_write` | 记录 13 月源 Parquet 目录全文件 SHA-256 → `WorkspaceViews.build_rmb_fx_monthly(months=[2025-10..2026-10])` → 再核对源目录 SHA-256 | 精确 **13 行** × **31 列**；`2025-10`/`2025-11` 三路 `rolling_3m_mn` 全为 `NULL`；`2025-12..2026-10` 全部 **11 月**（含跨年 `2026-01`）与 §6.2 精确逐值一致；`2026-10` 锚点：CFETS `103.77` / `official_mom_pct=+0.55`、全口径 `369,700.0 mn`、代客涉外 `517,000.0 mn`、代客结售汇 `300,000.0 mn`、利差 `+15.0 bp`；不含「净收款减净结汇」列；全量源 Parquet 目录前后哈希严格 **零写入** | PASS（仅用 D7a） |
| 3 | `test_d7b_13m_yoy_12m_pp_change_and_wide_view_sql_comparison` | `MonthlyReport(macro_store).compute_pp_change("cn_cpi_yoy", date(2026,10,1), base_month=date(2025,10,1))` + DuckDB SQL 自联 `rmb_fx_monthly` 与 `macro_observations` 比较 `2026-10` vs `2025-10` | `status=="ok"`、`unit=="pp"`、`base_value==0.10`、`current_value==0.40`、`pp_change==pytest.approx(0.30)`；SQL 直接得出 `2026-10` vs `2025-10` 12 个月同比点位/净额/CPI 差值并精确匹配 | PASS（仅用 D3/D7a） |
| 4 | `test_d7b_13m_official_2026_02_combined_period_and_step_rate_render` | 构筑 `2026-02 official v1`（`macro_series` 常规 5 序列 + `macro_step_rate_series=("us_fed_funds_upper",)` + `macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",)` + `policy_events(2026-02)`）→ 落盘 → `verify_snapshot_inputs` → 离线渲染落盘 → `verify_rendered_report` | `snapshot_status=="ready"`；`sections["macro"]["jan_feb_combined"]["items"]["cn_industrial_output_ytd_yoy"]` 含 `period_label=="1–2 月"`、`is_combined_period is True`、`2026-01-01..2026-02-28`、`value==6.20`；单月 `MonthlyReport.get("cn_industrial_output_ytd_yoy", date(2026,2,1)).state == STATE_MISSING`（零串读）；`report.md` 渲染 `1–2 月`、`2026-01-01 ~ 2026-02-28`、`合并累计期，不替代 2 月单月值` 与 `us_fed_funds_upper` 生效日 `2025-12-18` / `4.50`；`checklist["metrics"]["macro_jan_feb_combined"]` 与 `["macro_step_rates"]` 精确保留原始浮点；两项 `verify_*` 均通过 | **FAIL**（`TypeError`） |
| 5 | `test_d7b_13m_official_2026_10_five_tracks_anchors_and_non_feb_skip_render` | 用**同一套全年宏观配置**构筑 `2026-10 official v1`（含 `macro_combined_jan_feb_series=("cn_industrial_output_ytd_yoy",)` 与 `policy_events(2026-10)`）→ 落盘 → `verify_snapshot_inputs` → 离线渲染落盘 → `verify_rendered_report` | 五主线全展示；`cn_tsf_stock_yoy` 呈 `pending_release` + `2026-09-01 = 8.10（非本月值，不参与当月归因）`；非 2 月安全跳过合并期（`jan_feb_combined` 不在 `sections["macro"]`、不在 `report.md`、不在 `checklist["metrics"]`）；`us_fed_funds_upper` 展示 `effective_date=="2026-09-17"` / `4.00`（忽略已撤回 `2026-10-29` 节点）；三大锚点与代客/全口径分离（`3.1` 仅代客、`3.2` 全口径）断言全过；两项 `verify_*` 均通过 | **FAIL**（`TypeError`） |
| 6 | `test_d7b_13m_idempotent_rerun_and_adapter_dedup_duplicate` | 用同一份 13 月原始归档在第二个独立 `tmp_path` 经适配器完整重跑 → 构建宽表与 `2026-10 official v1` 快照/渲染；对同一归档调用 `dedup_decision` | 两个独立目录的 13 行宽表逐行逐列相等；快照 `manifest_sha256` 与渲染 `render_sha256` **逐字节一致**；重复归档 `dedup_decision(existing, art.raw_sha256, sig) == DEDUP_DUPLICATE` | **FAIL**（`TypeError`） |
| 7 | `test_d7b_13m_historical_revision_replay_updates_rolling_3m_and_prior_reference` | 在函数私有 `tmp_path` 经 `safe_adapter` 追加 `2026-08` 修订批次（`customer` 与 `all` 结汇各 `+300 亿元`=`+30,000 mn`，通过三口径勾稽）并经 `macro_adapter` 追加 `2026-09` `cn_cpi_yoy`（`0.60→0.70`）与 `cn_tsf_stock_yoy`（`8.10→8.30`）修订批次（`available_at = 2026-11-18T10:00+08:00`） | ① 修订前 `as_of=2026-11-17T00:00+08:00` 回放：宽表 `2026-10` 滚动 3M 维持 `350,000.0 / 399,700.0 mn`，CPI 维持 `0.60`，TSF 维持 `8.10`；② 修订后 `as_of=2026-11-19T00:00+08:00` 重建宽表与 `2026-10 official v2`：宽表 `2026-10` 滚动 3M 更新为 `380,000.0 / 429,700.0 mn`，`query_macro_observations_as_of` CPI=`0.70`，`official v2` 的 `cn_tsf_stock_yoy.prior_reference.value == 8.30`；③ 原 `official v1` 目录字节零改动 | **FAIL**（`TypeError`） |
| 8 | `test_d7b_13m_core_withdrawal_blocks_v3_and_issues_immutable_correction_notice` | 在函数私有 `tmp_path` 经 `safe_adapter` 追加撤回 `2026-10` SAFE `customer` 结售汇批次（`status="withdrawn"`，`available_at = 2026-11-20T10:00+08:00`） | ① 新截面 `official v3` 被门禁 `blocked`（`SAFE_OBSERVATION_WITHDRAWN`，旧值 `300,000.0` 不复活，`ready_for_render=False`，`summary=None`）；以 `allow_blocked=True` 落盘后 `render_report` 抛 `RenderError(CODE_RENDER_BLOCKED_SNAPSHOT)`；② 针对 `official v1` 生成 `correction_notice v1`（`reason_code="DATA_WITHDRAWN"`，`affected_sections=("safe",)`）：顶层 15 键、无 `base_month`/`sections`，离线渲染不含 1–4 节数据表、通过 `verify_rendered_report(..., snapshot_dir=notice_dir, target_snapshot_dir=v1_dir)`；③ 原 `official v1` 快照与渲染目录字节零改动 | **FAIL**（`TypeError`） |

---

## 7. 既有测试追加清单与精确计数推算

### 7.1 `tests/test_rmb_fx_report_snapshot.py`（仅末尾追加 **6** 条 `test_d7b_*`，既有 39 条零改动）

| # | 用例名 | 核心覆盖与断言要点 |
|---:|---|---|
| 1 | `test_d7b_default_empty_macro_special_params_byte_identical_to_baseline` | 省略新参数 vs 显式 `macro_step_rate_series=(), macro_combined_jan_feb_series=()` 产出 `payload_bytes`/`manifest_sha256` 逐字节相等；16/14/4 键与 `sections["macro"]` 精确 3 键；`RELEASE_GATE_TABLE_V1` 维持 `MappingProxyType` 冻结 |
| 2 | `test_d7b_official_step_rates_selection_advisories_and_non_finite_ambiguous_blockers` | `official` `step_rates`：`STATE_VALUE`（含组内去重保序、不污染 `items`/`summary["macro"]`）、`STATE_MISSING`/`STATE_SUPPRESSED`（不回退更早生效日）归 `advisories` 不阻断；`AVAILABLE_AT_AMBIGUOUS` 与非有限浮点（`NaN`/`Inf`）Fail-Closed 阻断并将非有限清洗为 `None` |
| 3 | `test_d7b_official_jan_feb_combined_feb_enabled_non_feb_skipped_and_states` | `2026-02` 启用写入 `jan_feb_combined`（含 `period_label="1–2 月"`、`is_combined_period=True`、`2026-01-01..2026-02-28`）、四态与歧义/非有限阻断；非 2 月（`2026-10`）安全跳过不调用 `get_jan_feb_combined`（monkeypatch 计数断言 0 次调用）且不写 `jan_feb_combined` 键 |
| 4 | `test_d7b_macro_special_params_validation_cross_group_overlap_and_flash_skip` | 裸字符串/非 `str`/空白/带首尾空白 → `CODE_SPEC_INVALID`；`macro_store=None`（含非 2 月 `official` 传 `macro_combined_jan_feb_series`）→ `CODE_SPEC_INVALID`；三对跨组交集全部抛 `CODE_SPEC_INVALID`；`flash` 模式完全跳过两新参数与 `macro_store=None` 且与未传参逐字节一致 |
| 5 | `test_d7b_load_report_snapshot_validates_macro_special_sections_and_rejects_tampering` | 合法 `step_rates` + `jan_feb_combined` 落盘回放通过；重算 `pointer.json` 哈希后注入篡改：`flash` 含 `step_rates`/`jan_feb_combined`、非 2 月含 `jan_feb_combined`、错误 `period_label`/`is_combined_period=False`、`state=="value"` 缺 `effective_date`、`series_ids` 与 `items` 键不符、跨组重叠均抛 `CODE_SNAPSHOT_INVALID` |
| 6 | `test_d7b_macro_special_params_only_records_macro_store_inputs_when_used` | 仅传 `macro_step_rate_series`（`macro_series=()`）时 `macro_store` 进入 `inputs` 且通过 `verify_snapshot_inputs`；非 2 月仅传 `macro_combined_jan_feb_series`（`macro_series=()`）时不向 `inputs` 塞入未读 `macro_store` 且快照与空配置逐字节等价 |

### 7.2 `tests/test_rmb_fx_renderer.py`（仅末尾追加 **4** 条 `test_d7b_*`，既有 20 条零改动）

| # | 用例名 | 核心覆盖与断言要点 |
|---:|---|---|
| 1 | `test_d7b_renderer_default_snapshot_byte_identical_and_no_special_metric_keys` | 默认 `official`（显式空 `()` vs 省略）渲染的 `markdown_bytes`、`checklist_bytes`、`render_sha256` 逐字节相等；`checklist["metrics"]` 不含 `"macro_step_rates"` 与 `"macro_jan_feb_combined"`；`report.md` 不含两特例子表标题 |
| 2 | `test_d7b_renderer_official_step_rates_subtable_and_checklist_metrics` | `official` 含 `step_rates`（含正常值、`-0.0` 正零归零、`suppressed` 保留生效日不回退、`missing`）渲染 `#### 政策利率阶梯（E 频，按生效日）` 5 列表、保序、无 `-0.0`、`checklist["metrics"]["macro_step_rates"]` 保留原始未舍入有限浮点并通过 `write_rendered_report` + `verify_rendered_report` |
| 3 | `test_d7b_renderer_official_feb_jan_feb_combined_subtable_and_checklist_metrics` | `2026-02 official` 同时含 `jan_feb_combined` 与 `step_rates`（另覆盖 `macro_series=()` 仅含特例场景）：渲染 `#### 1–2 月合并累计指标` 6 列表、显式 `1–2 月`、`2026-01-01 ~ 2026-02-28`、`COMBINED_PERIOD_DISCLAIMER`；`checklist["metrics"]["macro_jan_feb_combined"]` 原始值准确并通过 `verify_rendered_report` |
| 4 | `test_d7b_renderer_correction_notice_on_special_macro_official_omits_data_tables` | 针对含 `step_rates` + `jan_feb_combined` 的 `2026-02 official` 签发 `correction_notice v1` 并渲染：断言无 1–4 节数据表、无两特例子表标题、`checklist["metrics"]` 无 `"macro_step_rates"` / `"macro_jan_feb_combined"`、原 `official` 目录字节零改动 |

### 7.3 十一组 + 专项 + 全量测试计数更新表

| 编号 / 分组 | 测试目标 | 起点基线 | 本轮新增 | 目标预期 |
|---|---|---:|---:|---:|
| G1 | `tests/test_rmb_fx_policy_events.py` | 7 | 0 | **7** |
| G2 | `tests/test_rmb_fx_renderer.py` | 20 | +4 | **24** |
| G3 | `tests/test_rmb_fx_report_snapshot.py` | 39 | +6 | **45** |
| G4 | `tests/test_rmb_fx_fx_monthly.py` + `test_rmb_fx_monthly.py` + `test_rmb_fx_parquet.py` | 71 | 0 | **71** |
| G5 | `tests/test_rmb_fx_spec_traceability.py` | 12 | 0 | **12** |
| G6 | `tests/test_rmb_fx_fx_adapter.py` | 19 | 0 | **19** |
| G7 | `tests/test_rmb_fx_safe_adapter.py` | 19 | 0 | **19** |
| G8 | `tests/test_rmb_fx_macro_adapter.py` | 18 | 0 | **18** |
| G9 | `tests/test_rmb_fx_onoffshore_adapter.py` | 16 | 0 | **16** |
| 专项 | `tests/test_rmb_fx_safe_monthly.py` | 20 | 0 | **20** |
| 专项 | `tests/test_rmb_fx_workspace_views.py` | 12 | 0 | **12** |
| 新增专项 | `tests/test_rmb_fx_13m_replay.py` | 0 | +8 | **8** |
| G10 | `tests/test_rmb_fx_*.py` | 400 | +18 | **418** |
| G11 | `tests/` 全量 | 425 | +18 | **443** |

---

## 8. 负向对照计划（独立临时目录、真实 `$?`、禁止管道掩盖）

负向对照必须在冻结镜像内基于**独立临时副本目录**执行（以 `git archive HEAD` 或工作树复制构造，再以 `git show faccdebbe09cc3217b297504953368041a926b9c:<path>` 覆盖回退目标文件；**严禁**使用 `... | tee ...` 掩盖 `$?`，必须用 `set +e; pytest ...; RC=$?; echo "EXIT=$RC"` 真实捕获退出码）。

### 8.1 对照 A（回退 `report_snapshot.py` 与 `renderer.py` 至 `faccdebb`）

- **注入方式**：在独立临时副本 `NEG_A` 中将 `src/domains/rmb_fx/report_snapshot.py` 与 `src/domains/rmb_fx/renderer.py` 还原至 `faccdebbe09cc3217b297504953368041a926b9c`，保留其余全部本轮文件。
- **执行命令**（容器内，`NEG_A` 只读挂载至 `/workspace:ro`）：
  ```bash
  set +e
  pytest -q -p no:cacheprovider \
    tests/test_rmb_fx_report_snapshot.py \
    tests/test_rmb_fx_renderer.py \
    tests/test_rmb_fx_13m_replay.py \
    -k test_d7b_
  RC=$?
  echo "NEG_A_EXIT=$RC"
  ```
- **精确预期结果**：**`NEG_A_EXIT=1`**，**`0 collection error`、`0 setup error`**，共 18 条收集：**`15 failed, 3 passed`**。
  - **预期精准失败的 15 条用例**：
    - `test_rmb_fx_report_snapshot.py`（6/6 失败）：`test_d7b_default_empty_macro_special_params_byte_identical_to_baseline`、`test_d7b_official_step_rates_selection_advisories_and_non_finite_ambiguous_blockers`、`test_d7b_official_jan_feb_combined_feb_enabled_non_feb_skipped_and_states`、`test_d7b_macro_special_params_validation_cross_group_overlap_and_flash_skip`、`test_d7b_load_report_snapshot_validates_macro_special_sections_and_rejects_tampering`、`test_d7b_macro_special_params_only_records_macro_store_inputs_when_used`（均因基线 `build_report_snapshot` 无新关键字参数抛 `TypeError`）；
    - `test_rmb_fx_renderer.py`（4/4 失败）：`test_d7b_renderer_default_snapshot_byte_identical_and_no_special_metric_keys`、`test_d7b_renderer_official_step_rates_subtable_and_checklist_metrics`、`test_d7b_renderer_official_feb_jan_feb_combined_subtable_and_checklist_metrics`、`test_d7b_renderer_correction_notice_on_special_macro_official_omits_data_tables`（均因无新关键字参数或无新子表/metrics/常量失败）；
    - `test_rmb_fx_13m_replay.py`（5/8 失败）：`test_d7b_13m_official_2026_02_combined_period_and_step_rate_render`、`test_d7b_13m_official_2026_10_five_tracks_anchors_and_non_feb_skip_render`、`test_d7b_13m_idempotent_rerun_and_adapter_dedup_duplicate`、`test_d7b_13m_historical_revision_replay_updates_rolling_3m_and_prior_reference`、`test_d7b_13m_core_withdrawal_blocks_v3_and_issues_immutable_correction_notice`（均在调用 `build_report_snapshot` 传入新参数处精准失败）。
  - **预期通过的 3 条用例**：`test_d7b_13m_five_macro_tracks_adapter_ingest_and_macro_observations_view`、`test_d7b_13m_rmb_fx_monthly_wide_view_rolling_3m_anchors_and_zero_write`、`test_d7b_13m_yoy_12m_pp_change_and_wide_view_sql_comparison`（仅依赖未回退的 D3/D6a–D7a 模块，验证 `module` 级适配器夹具零错误）。

### 8.2 对照 B（回退 `docs/spec/unified_spec_v1_1.md` 至 `faccdebb`）

- **注入方式**：在独立临时副本 `NEG_B` 中仅将 `docs/spec/unified_spec_v1_1.md` 还原至 `faccdebbe09cc3217b297504953368041a926b9c`，保留本轮全部源码与测试。
- **执行命令**（容器内，`NEG_B` 只读挂载至 `/workspace:ro`）：
  ```bash
  set +e
  pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py
  RC=$?
  echo "NEG_B_EXIT=$RC"
  ```
- **精确预期结果**：**`NEG_B_EXIT=1`**，**`0 collection error`**，共 12 条收集：**`1 failed, 11 passed`**。
  - **预期精准失败用例**：`test_d5_1_appendix_a_symbol_and_range_hits`（因 `report_snapshot.py` 中 `snapshot.json`/`build_correction_notice`/`verify_snapshot_inputs` 与 `renderer.py` 中 `render_report`/`checklist.json`/`write_rendered_report`/`verify_rendered_report` 行段均发生下移，旧附录 A 声明行号精准失配）。

---

## 9. 规范同步规划（`docs/spec/unified_spec_v1_1.md`）

### 9.1 正文同步点

1. **顶部状态行（`L5`）**：更新为 `状态：Phase 1a + Phase 1b 离线开发已全部收官（D8–D10 仍未授权）`（不破坏 §1.2 历史 Phase 1a 说明）。
2. **§2.2.1（`L59`、`L61`）与 §4.2（`L147`）**：同步正文 3 处 `file:line` 引用至最终实测行号（`report_snapshot.py` `write_report_snapshot` 路径模板、`renderer.py` `render_dir_for` 路径模板、`report_snapshot.py` `_build_summary` `fx` 汇总段）。
3. **§3.2（报告层 3 对象）**：补充 `official` 下 `sections["macro"]` 的两个条件子节 `step_rates`（非空时出现）与 `jan_feb_combined`（仅 2 月且非空时出现），明示顶层 16 键、`pointer.json` 14 键、`summary` 4 键与 `summary["macro"]` 同构常规字典结构不变；补记 `load_report_snapshot` 的向后兼容结构/防篡改校验与 `checklist["metrics"]` 条件键 `macro_step_rates` / `macro_jan_feb_combined`。
4. **§5（§5.3 & §5.4）**：补记 `build_report_snapshot` 通过默认为空的两个可选参数 `macro_step_rate_series=()` 与 `macro_combined_jan_feb_series=()` 将 `E` 频阶梯与 1–2 月合并期接入 `official` 快照与离线渲染器的规则（含默认逐字节零回归、`flash` 跳过、非 2 月安全跳过合并期、`macro_store=None`/跨组重复抛 `CODE_SPEC_INVALID`、缺/撤/屏归 `advisories`、同刻歧义与非有限浮点阻断）。
5. **§7（固定 `v1` 分级发布门禁）**：在「报告层附加约束」增补 `build_report_snapshot(..., macro_step_rate_series=(), macro_combined_jan_feb_series=())` 默认零回归、`RELEASE_GATE_TABLE_V1` 维持绝对冻结、`renderer.py` 第四章 4.2 子表与 `COMBINED_PERIOD_DISCLAIMER`、`correction_notice` 仍不含 1–4 节数据表。
6. **§8.3（新增 `### 8.3.3 Phase 1b 宏观五主线接入月报与 13 个月全链路回放收官（Task D7b，纯离线）`）**：
   - 登记 D7b Part A/B/C 完整交付；
   - 明确声明 **Phase 1b 离线开发全部完成（D6a–D6d + D7a–D7b）**；
   - 明确声明 **D8（真实原件实盘校准）、D9（外网采集与生产落地）、D10（定时调度与对外发送）仍未授权**，禁止触碰生产目录或 Docker 镜像。

### 9.2 附录 A 精确变更表（`365 → 367`）

- **新增 2 行**（最终行号由执行方按实测 AST 填入，须使 `suggest_appendix_updates(...) == []`）：
  1. `| 枚举与常量 | §4 | \`COMBINED_PERIOD_DISCLAIMER\` | 合并累计期，不替代 2 月单月值。 | \`src/domains/rmb_fx/renderer.py:<最终行号，预计 84>\` |`
  2. `| 公式与门禁 | §7 | \`def build_report_snapshot\` | 同截面总装：按固定 v1 分级门禁采集四域及可选 E 频阶梯/1–2 月合并期并冻结快照 | \`src/domains/rmb_fx/report_snapshot.py:<最终 def 行号>\` |`
- **受影响需同步行号的既有 7 行（全部因上方新增代码下移；其余 358 行维持 0 位移）**：
  1. `report_snapshot.py`（当前 `L561`）：`对象与字段` · `snapshot.json`（flash / official）16 顶层键（现 `1041-1059` → 按最终 AST 同步）
  2. `report_snapshot.py`（当前 `L446`）：`公式与门禁` · `def build_correction_notice`（现 `1517` → 按最终 AST 同步）
  3. `report_snapshot.py`（当前 `L445`）：`公式与门禁` · `def verify_snapshot_inputs`（现 `1657` → 按最终 AST 同步）
  4. `renderer.py`（当前 `L448`）：`公式与门禁` · `def render_report`（现 `674` → 按最终 AST 同步）
  5. `renderer.py`（当前 `L327`）：`对象与字段` · `checklist.json`（16 键）（现 `749-766` → 按最终 AST 同步）
  6. `renderer.py`（当前 `L449`）：`公式与门禁` · `def write_rendered_report`（现 `831` → 按最终 AST 同步）
  7. `renderer.py`（当前 `L450`）：`公式与门禁` · `def verify_rendered_report`（现 `946` → 按最终 AST 同步）
- **更新后精确类别计数（总计 367）**：
  - `模块路径`：**20**（不变）
  - `对象与字段`：**32**（不变）
  - `枚举与常量`：**43**（`42 + 1`）
  - `错码`：**220**（不变：0 新增错码）
  - `公式与门禁`：**52**（`51 + 1`）
- **门禁要求**：`tests/test_rmb_fx_spec_traceability.py` 12/12 全绿，且实跑 `suggest_appendix_updates(SPEC_PATH, SRC_DIR) == []`。

---

## 10. 验收对账表（AC-1 ~ AC-14，供 `report.md` 严格沿用）

| AC | 验收维度 | 验收标准（PASS 判据） |
|---|---|---|
| **AC-1** | 范围与零回归基线 | `git diff --name-only faccdebb..impl_sha` 仅含 §2.1 允许的 6 处路径；18 个禁改源码模块、`RELEASE_GATE_TABLE_V1`、既有 39+20 条测试断言、`test_rmb_fx_spec_traceability.py`、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml` 全部零改动 |
| **AC-2** | Part A 可选参数与默认字节等价 | `build_report_snapshot` 新增 `macro_step_rate_series=()` 与 `macro_combined_jan_feb_series=()`；默认空 `()` 时 `sections["macro"]`（3 键）、`summary["macro"]`、16/14/4 键、`payload_bytes`、`manifest_sha256`、`report.md`、`checklist.json`、`render_sha256` 与基线逐字节等价；不触犯 `test_d3_s2_redundant_need_macro_dead_code_removed` |
| **AC-3** | D7b-2 参数校验与边界分支 | 裸 `str`/非 `str`/空白/首尾空白、三对跨组重复、`official` 下非空特例参数缺 `macro_store`（含非 2 月）均抛 `CODE_SPEC_INVALID`；组内去重保序；`flash` 模式完全跳过两新参数与 `macro_store=None` 且零回归；`report_snapshot.py` 错码维持 37 |
| **AC-4** | E 频阶梯与 1–2 月合并期语义 | `step_rates` 准确落入 `sections["macro"]["step_rates"]`（不污染 `items`/`summary["macro"]`）；`jan_feb_combined` 仅 2 月启用并保留 `period_label="1–2 月"` / `is_combined_period=True` / `01-01~02-28(29)`，非 2 月安全跳过零调用零写入；缺/撤/屏归 `advisories` 不阻断（`suppressed` 不回退更早生效日）；同刻歧义与非有限浮点 Fail-Closed 阻断并将非有限清洗为 `None`；仅在真实读取 `macro_store` 时入 `inputs` |
| **AC-5** | `load_report_snapshot` 校验与向后兼容 | 合法含特例快照回放与 `verify_snapshot_inputs` 通过；无特例历史快照向后兼容；篡改注入（`flash` 含特例、非 2 月含合并期、错 `period_label`/`is_combined_period`、缺失 `effective_date`、键集不符、跨组重叠）一律抛 `CODE_SNAPSHOT_INVALID` |
| **AC-6** | `renderer.py` 子表、`checklist` 与更正通告边界 | 第四章 4.2 条件渲染「政策利率阶梯（E 频，按生效日）」5 列表与「1–2 月合并累计指标」6 列表（含 `1–2 月`、统计区间与 `COMBINED_PERIOD_DISCLAIMER`）；`checklist["metrics"]` 条件增设 `"macro_step_rates"` / `"macro_jan_feb_combined"`（保留原始有限浮点、`-0.0→0.0`，空时不出现）；`correction_notice` 仍无 1–4 节数据表与特例 metrics 键 |
| **AC-7** | 13 个月五主线真实适配器回填 | `tests/test_rmb_fx_13m_replay.py` 全部 `2025-10`..`2026-10` 批次 100% 经 `fx_adapter` / `safe_adapter` / `macro_adapter` 解析发布（零手塞表），覆盖五大宏观主线 9 序列（10Y 用代码 SSOT `yield.cn_10y`/`yield.us_10y`），全 13 月 SAFE 通过三口径硬勾稽；`macro_observations` 26 列全覆盖、`us_fed_funds_upper` 撤回不复活 |
| **AC-8** | 13 行宽视图、滚动 3M、锚点、同比与零写入 | `rmb_fx_monthly` 精确产出 13 行 × 31 列；前 2 月 `rolling_3m_mn` 为 `NULL`、后 11 月（含跨年 `2025-11..2026-01`）精确匹配 §6.2；2026-10 三大锚点与代客/全口径分离精准核对；`compute_pp_change("cn_cpi_yoy", 2026-10, base_month=2025-10) == +0.30 pp` 且宽视图 SQL 可做 12M 同比对照；源 Parquet 目录前后哈希零写入 |
| **AC-9** | `2026-02` & `2026-10` 双代表月渲染 | 两月均完成快照冻结、`verify_snapshot_inputs`、离线渲染与 `verify_rendered_report`；`2026-02` 正确渲染 `1–2 月` 与不替代声明、2 月单月位零串读、阶梯 `2025-12-18 / 4.50`；`2026-10` 复用全年配置安全跳过合并期、五主线全展示、TSF 待公布附 9 月「非本月值」、阶梯 `2026-09-17 / 4.00` 忽略已撤回 `2026-10-29` |
| **AC-10** | 幂等重跑、历史修订回放与撤回更正通告 | 同归档双独立目录重跑宽表逐值相等、快照与渲染哈希逐字节一致、`dedup_decision == DEDUP_DUPLICATE`；`2026-08` SAFE + `2026-09` CPI/TSF 修订在早截面维持初值、晚截面精准更新宽表滚动 3M 与 `official v2` `prior_reference` 且 `v1` 零改动；撤回 `2026-10` 代客结售汇阻断 `v3`（`RENDER_BLOCKED_SNAPSHOT`）并针对 `v1` 签发/渲染不可变 15 键 `correction_notice v1` 且 `v1` 零改动 |
| **AC-11** | 负向对照 A & B | 独立临时副本、真实 `$?`（无管道掩盖）：对照 A `EXIT=1`（`15 failed, 3 passed, 0 errors`）；对照 B `EXIT=1`（`1 failed, 11 passed, 0 errors`） |
| **AC-12** | 规范同步与追踪全绿 | `docs/spec/unified_spec_v1_1.md` §3.2/§5/§7/§8.3（标明 Phase 1b 离线开发全部完成、D8–D10 未授权）与附录 A（**367** 行：`20/32/43/220/52`）完全同步；`test_rmb_fx_spec_traceability.py` 12/12 全绿且 `suggest_appendix_updates(...) == []` |
| **AC-13** | 脱敏与本地全量隔离绿灯 | 全部新增/修改文件、`impl_diff`、`request.md` / `plan.md` / `report.md` 经 `check_redaction` 零命中；冻结镜像内本地全组实跑零失败零跳过，精确计数 `7 / 24 / 45 / 71 / 12 / 19 / 19 / 18 / 16` + `20 / 12 / 8` + `418` + `443` |
| **AC-14** | 双绿 CI、交付拆分与合并治理 | 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`impl_sha` 与 `report_sha` 提交分离且作者使用规范本地标识（`hermes <hermes@local>`）；`report.md` 严格沿用 `AC-1`..`AC-14` 且云端 CI 回填仅在文末 append-only；须获 `agy` 独立评审 `PASS` + 用户明确授权后以 **merge commit** 合并（禁止 squash merge） |

---

## 11. 验证命令、超时评估与交付治理

### 11.1 冻结镜像隔离验证标准命令

在仓库根目录执行（全组统一使用只读源码挂载、断网、隔离 `HOME` 与无字节码写入）：

```bash
docker run --rm --network none \
  -v "$PWD":/workspace:ro \
  -w /workspace \
  -e HOME=/tmp \
  -e PYTHONPATH=/workspace \
  -e PYTHONDONTWRITEBYTECODE=1 \
  local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  pytest -q -p no:cacheprovider <target_tests>
```

必跑分组顺序与超时预算（对照 D7a 实测：`renderer` ~89s、`report_snapshot` ~197s、`test_rmb_fx_*.py` ~509s、`tests/` ~499s）：
1. 快速专项先行（每组建议单命令超时 `>= 300s`）：
   - `tests/test_rmb_fx_spec_traceability.py`（预期 12 passed，~1s）
   - `tests/test_rmb_fx_13m_replay.py`（预期 8 passed，因共享 `module` 级 13m 适配器夹具，预计 30–60s）
   - `tests/test_rmb_fx_policy_events.py`（7）、`fx_adapter`（19）、`safe_adapter`（19）、`macro_adapter`（18）、`onoffshore_adapter`（16）、`safe_monthly`（20）、`workspace_views`（12）
2. 中长耗时定向组（单命令超时 `>= 420s`）：
   - `tests/test_rmb_fx_renderer.py`（24，预计 ~110s）
   - `tests/test_rmb_fx_report_snapshot.py`（45，预计 ~230s）
   - `tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py`（71，预计 ~55s；注意禁止用 `parquet*.py` 通配以免与 71 口径混淆）
3. 全量回归组（单命令超时 `>= 900s`，防止在 443 用例处超时被杀）：
   - `tests/test_rmb_fx_*.py`（预期 **418 passed**，预计 ~580–650s）
   - `tests/`（预期 **443 passed**，预计 ~580–650s）
4. 规范与脱敏自检（容器内）：
   - 打印 `python3 --version`、`duckdb.__version__`、`pytest.__version__` 与 `git rev-parse HEAD`；
   - 运行 `suggest_appendix_updates(SPEC_PATH, SRC_DIR)` 确认返回 `[]`；
   - 运行 `check_redaction` 扫描全部变更文件、`git diff faccdebb..HEAD` 以及 `request.md` / `plan.md` / `report.md`，全部返回 `[]`。

### 11.2 提交拆分与交付纪律

1. **分支**：从 `main @ faccdebbe09cc3217b297504953368041a926b9c` 切出 `feat/rmb-fx-13m-replay-and-macro-5tracks`。
2. **两段提交拆分**：
   - **提交 1（`impl_sha`）**：包含 `src/domains/rmb_fx/report_snapshot.py`、`src/domains/rmb_fx/renderer.py`、三个测试文件、`docs/spec/unified_spec_v1_1.md` 及 `.ai/tasks/20261216-rmb-fx-13m-replay-and-macro-5tracks/round-01/{request,plan}.md`；在 `impl_sha` 上跑完 §11.1 全量本地隔离测试与负向对照 A/B。
   - **提交 2（`report_sha`）**：仅新增 `.ai/tasks/20261216-rmb-fx-13m-replay-and-macro-5tracks/round-01/report.md`，确保 `git diff --name-only impl_sha..report_sha` 仅含该单个文档文件（代码/测试/规范零改动）；推送并创建面向 `main` 的 PR 触发 GitHub Actions。
   - **提交 3（CI 回填，append-only）**：GitHub Actions 在 `report_sha` 跑绿后，仅在 `report.md` 文末 append-only 追加云端 CI 实测证据（PR 编号、`run_id`、`head_sha`、`418 passed` / `443 passed` 摘要），**严禁原地修改正文与 AC 表格**；如回填提交触发新 CI，须待最新 `pr_head_sha` 同样跑绿。
3. **脱敏与作者规范**：全部提交作者使用 `hermes <hermes@local>`，严禁出现私网 IP、个人邮箱、凭据令牌、宿主机私有路径或废弃旧路径。
4. **评审与合并门槛**：
   - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；
   - 必须获得 `agy` 独立评审 `PASS` 与项目负责人（用户）明确合并授权；
   - 合并至 `main` 时必须保留 **merge commit**（禁止 squash merge 与 rebase merge）。
