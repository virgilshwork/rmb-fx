# 规划请求：Phase 1b 宏观五主线全覆盖（含 E 频阶梯与 1–2 月合并期接入月报）+ 连续 13 个月历史回填与回放总验收（Task D7b）

- **任务 ID**：`20261216-rmb-fx-13m-replay-and-macro-5tracks`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `faccdebbe09cc3217b297504953368041a926b9c`（PR #21 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-13m-replay-and-macro-5tracks` → `main`
- **起点测试基线**：`policy_events` 7 / `renderer` 20 / `report_snapshot` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `spec_traceability` 12 / `fx_adapter` 19 / `safe_adapter` 19 / `macro_adapter` 18 / `onoffshore_adapter` 16 / `safe_monthly` 20 / `workspace_views` 12 / `test_rmb_fx_*.py` 400 / 全量 `tests/` 425
- **阶段与授权边界**：本任务为 **Phase 1b 离线开发收官任务（D7b）**，全部基于纯离线归档样本与 `tmp_path` 执行。**严禁**外网抓取、禁止改动 `RELEASE_GATE_TABLE_V1` 固定门禁条件、禁止触碰生产数据目录或 Docker 镜像，**不构成**真实原件上线（D8）、外网采集（D9）或定时调度（D10）授权。

---

## 1. 背景与目标拆分

D7a（PR #21）已补齐只读 DuckDB 宽/长视图（`macro_observations` 26 列、`rmb_fx_monthly` 31 列）与 `SafeStore.rolling_net_3m()`。对照《统一实施规范》§6（Phase 1b：验证覆盖）与 `docs/spec/unified_spec_v1_1.md` §8.3，离线引擎距离 100% 完工只剩最后两块拼图：

1. **Part A（`report_snapshot.py` & `renderer.py` 向后兼容可选扩展）**：将 D3 已实现的 `E` 频政策利率阶梯（`get_step_rate`）与 1–2 月合并期（`get_jan_feb_combined`）以**默认为空的可选参数**接入 `official` 快照与离线渲染器，做到“未传参时与基线逐字节完全一致，传参时准确冻结并渲染 `effective_date` 与「1–2 月」标注”。
2. **Part B（五主线覆盖 + 连续 13 个月全链路回填与回放总验收）**：新增 `tests/test_rmb_fx_13m_replay.py`，全程经 D6a–D6c 真实离线适配器发布 `2025-10` 至 `2026-10` 连续 13 个月完整批次，端到端验收宏观五条主线全覆盖、`2026-02`（1–2 月合并期）与 `2026-10`（三大锚点 + 五主线）两份完整离线月报、13 个月宽/长视图查询与滚动 3M 净额、12 个月跨度同比 `pp_change` 对照、幂等重跑、历史修订联动回放以及核心数据撤回 → 不可变 `correction_notice` 全生命周期。
3. **Part C（规范 v1.1 同步收官）**：同步更新 `docs/spec/unified_spec_v1_1.md` 正文与附录 A，标记 Phase 1b 离线开发全部闭环并保持 `tests/test_rmb_fx_spec_traceability.py` 全绿。

---

## 2. 核心设计要求

### 2.1 Part A：`report_snapshot.py` 与 `renderer.py` 宏观特例可选接入（零破坏向后兼容）

1. **`build_report_snapshot(...)` 可选关键字参数**：
   - 新增两个默认为空元组的参数：
     - `macro_step_rate_series: Sequence[str] = ()`
     - `macro_combined_jan_feb_series: Sequence[str] = ()`
   - **零回归铁律**：
     - 当两者均为空 `()` 时，**`sections["macro"]`、`summary["macro"]`、`payload_bytes`、`manifest_sha256` 与 `faccdebb` 逐字节完全一致**；
     - `snapshot.json` 顶层维持 **16 键**、`pointer.json` 维持 **14 键**、`summary` 顶层维持 **4 键（`fx`/`safe`/`yield_spread`/`macro`）**、`RELEASE_GATE_TABLE_V1` 维持**绝对冻结不变**。
   - **`macro_step_rate_series` 语义（仅 `official` 启用，`flash` 跳过）**：
     - 非空时必须提供 `macro_store`（否则 `CODE_SPEC_INVALID`），序列名校验非空且去重保序；
     - 逐序列调用既有 `MonthlyReport(macro_store).get_step_rate(sid, curr_start, as_of=cutoff)`：
       - `STATE_VALUE` 且有限：记录 `value`, `effective_date`, `release_id`, `available_at`, `selection_basis`, `state`；
       - `STATE_MISSING` / `STATE_WITHDRAWN` / `STATE_SUPPRESSED`：归宏观可选域 `advisories` 披露，不阻断 `official`（`suppressed` 保留状态不回退更早生效日）；
       - `AVAILABLE_AT_AMBIGUOUS` 或非有限浮点：Fail-Closed 阻断 `official`（`blockers`）并将非有限值清洗为 `None`。
     - 结果仅在非空时写入 `sections["macro"]["step_rates"]`（及 `summary["macro"]` 约定子槽位或 `sections` 读取，见待决项 D7b-1），不污染常规 `sections["macro"]["items"]`。
   - **`macro_combined_jan_feb_series` 语义（仅 `official` 且仅 `curr_start.month == 2` 时启用）**：
     - 非空时必须提供 `macro_store`（`flash` 跳过）；
     - **当 `curr_start.month == 2` 时**：逐序列调用既有 `MonthlyReport(macro_store).get_jan_feb_combined(sid, curr_start, as_of=cutoff)`，保留 `period_label="1–2 月"`、`is_combined_period=True`、`period_start`、`period_end`、`value`、`state`、`release_id`、`available_at`；缺数/撤回/屏蔽入 `advisories` 不阻断，同刻冲突/非有限浮点 Fail-Closed 阻断；
     - **当 `curr_start.month != 2` 时**：安全跳过不调用 `get_jan_feb_combined`，**绝不将 1–2 月合并期写入非 2 月快照**，且不报错（允许同一份配置复用于全年 12 个月）。
2. **`renderer.py` 增量渲染（只读消费冻结快照）**：
   - 仅当冻结快照 `sections["macro"]` 含非空 `step_rates` 时，在 `official` 第四章 `4.2` 下渲染「政策利率阶梯（`E` 频，按生效日）」子表（列明序列、生效日 `effective_date`、当期生效值/状态、发布版本、可用时刻），并在 `checklist["metrics"]` 保留未舍入原始有限浮点（`-0.0` 归零）；
   - 仅当冻结快照 `sections["macro"]` 含非空 `jan_feb_combined` 时，在 `official` 第四章 `4.2` 下渲染「1–2 月合并累计指标」子表，显式标注 **`1–2 月`**（`COMBINED_PERIOD_LABEL`）、区间 `YYYY-01-01 ~ YYYY-02-28(29)` 及固定说明「合并累计期，不替代 2 月单月值」，并在 `checklist["metrics"]` 保留原始值；
   - 当两者均不存在时，`report.md`、`checklist.json`、`render_manifest.json` 哈希与基线逐字节一致；`correction_notice` 依然不含 1–4 节数据表。

### 2.2 Part B：宏观五主线 + 连续 13 个月回填与回放总验收（`tests/test_rmb_fx_13m_replay.py`）

全部用例命名 `test_d7b_*`，采用 **`module` 级 `tmp_path_factory` 夹具**一次性通过 **D6a–D6c 真实离线适配器**（`fx_adapter` / `safe_adapter` / `macro_adapter`，禁止绕过适配器手塞表）构建 `2025-10` 至 `2026-10` 连续 13 个月只读基准批次（修订/撤回演练在各自函数私有 `tmp_path` 追加增量批次，不污染共享基准，控制整套执行耗时）：

1. **五条宏观主线全覆盖（全部经 `macro_adapter` 解析 `macro.series` + `macro.observation` 发布）**：
   - **需求与生产**：`cn_mfg_pmi`（`M`, `level`, `index_pt`）+ `cn_industrial_output_ytd_yoy`（1–2 月合并累计 `ytd_yoy_pct`, `pct`）；
   - **物价**：`cn_cpi_yoy`（`M`, `yoy_pct`, `pct`）；
   - **信用与利率**：`cn_tsf_stock_yoy`（`M`, `yoy_pct`, `pct`；2026-10 留空测 `pending_release` + `2026-09` `prior_reference` 标「非本月值」）+ 中美 10Y 收益率 `cn_gov_10y` / `us_tsy_10y`（共同观测日利差）；
   - **外贸**：`cn_trade_balance_usd`（`M`, `balance`, `usd_mn`，覆盖跨零/正负余额）；
   - **外部美元环境**：`us_dxy`（`M`, `level`, `index_pt`）+ `us_fed_funds_upper`（`E` 频政策利率阶梯，含跨月调整生效日与同日 `withdrawn` 不复活场景）+ 冻结 `PolicyEventsManifest`。
2. **连续 13 个月宽/长视图 + 滚动 3M 净额 + 12 个月同比对照**：
   - `WorkspaceViews` 加载 13 个月全量批次构建 `macro_observations` 与 `rmb_fx_monthly(months=[2025-10..2026-10])`：
     - 精确产出 **13 行**；
     - `2025-10`、`2025-11` 的 SAFE `rolling_3m_mn` 为 `NULL`（不拼凑残缺加总）；`2025-12` ~ `2026-10` 全部 **11 个月**（含跨年 `2025-11..2026-01`）精确算出 3 个月滚动净额并与逐月 `net_mn` 之和一致；
     - 2026-10 锚点核对：CFETS `103.77 / +0.55%`、全口径净结汇 `369,700.0 mn`（`3,697` 亿元）、代客涉外净收款 `517,000.0 mn`（`5,170` 亿元），且全部 13 个月 SAFE 通过三口径硬勾稽；
     - 同比对照：`MonthlyReport.compute_pp_change("cn_cpi_yoy", date(2026, 10, 1), base_month=date(2025, 10, 1))` 精确得出百分点变化 `pp`，宽视图 SQL 可直接做 `2026-10` vs `2025-10` 12 个月同比对照；
     - 确认 13 个月源 Parquet 批次目录在全套视图与快照回放后字节零改动。
3. **双代表月完整离线月报渲染（`2026-02` & `2026-10`）**：
   - **`2026-02` `official v1`**：验证 1–2 月合并期渲染 `1–2 月`（`2026-01-01 ~ 2026-02-28`）与「不替代 2 月单月值」声明、2 月单月位零串读、且 `us_fed_funds_upper` 政策利率阶梯准确呈现 `effective_date`；
   - **`2026-10` `official v1`**：验证五主线全展示、`cn_tsf_stock_yoy` 待公布附 9 月「非本月值」、非 2 月份安全忽略 1–2 月合并期配置、`us_fed_funds_upper` 展示最新生效节点（忽略已撤回节点）、三大锚点与代客/全口径分离完整、通过 `verify_snapshot_inputs` 与 `verify_rendered_report`。
4. **幂等重跑 + 历史修订联动回放 + 核心撤回更正通告全生命周期**：
   - **幂等重跑**：相同 13 个月归档在两个独立输出目录重跑，宽表 13 行逐值相等、快照 `manifest_sha256` 与渲染 `render_sha256` 逐字节一致；同文件重抓 `dedup_decision == DEDUP_DUPLICATE`；
   - **修订回放**：对 `2026-08` SAFE（在 `2026-10` 滚动 3M 窗口内）与 `2026-09` CPI 追加更晚 `available_at` 的修订批次：
     - 在修订前 `as_of` 回放，严格维持初值；
     - 在修订后 `as_of` 重建宽视图与 `2026-10 official v2`，精准反映修订后 `2026-10` 滚动 3M 净额与 `prior_reference`，同时原 `official v1` 目录字节零改动；
   - **核心数据撤回 → 更正通告**：追加撤回 `2026-10` SAFE 代客结售汇批次后，新截面尝试生成 `official v3` 被门禁 `blocked`（不复活旧值、`render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`），随后针对 `official v1` 生成并离线渲染 `correction_notice v1`（15 键、无 1–4 节数据表、原 `official v1` 字节零改动）。

### 2.3 Part C：同步 `docs/spec/unified_spec_v1_1.md`
- 更新正文 §3.2 / §5 / §7 / §8.3：补记 `report_snapshot.py` & `renderer.py` 的 `E` 频阶梯与 1–2 月合并期可选接入规则，并在 §8.3 清晰登记 **Phase 1b 离线开发全部完成（D6a–D6d + D7a–D7b）**、**D8 真实原件实盘校准 / D9 外网采集与生产落地 / D10 定时调度仍未授权**；
- 同步更新附录 A 全部受影响行号与新增符号，确保 `tests/test_rmb_fx_spec_traceability.py` 全绿且 `suggest_appendix_updates(...) == []`。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D7b-1（`step_rates` 与 `jan_feb_combined` 在 `snapshot.json` 内的存放结构）**：建议仅在非空时挂在 `sections["macro"]["step_rates"]` 与 `sections["macro"]["jan_feb_combined"]`（不改顶层 16 键与 `summary` 顶层 4 键；`summary["macro"]` 保持既有常规序列字典结构或仅在非空时挂清晰元数据，确保不与既有单测键集冲突），并由 `load_report_snapshot` 在存在时做结构校验；请 `agy` 定稿。
- **D7b-2（`build_report_snapshot` 校验重复序列跨组冲突）**：确认当 `macro_step_rate_series` 或 `macro_combined_jan_feb_series` 传入非字符串/空白元素时抛 `CODE_SPEC_INVALID`；当同一 `series_id` 同时误配进常规 `macro_series` 与 `macro_step_rate_series`（或 `macro_combined_jan_feb_series`）时，建议抛 `CODE_SPEC_INVALID` 拦截配置串用；请 `agy` 核定。
- **D7b-3（`checklist["metrics"]` 中特例指标结构）**：建议仅当快照存在非空 `step_rates` / `jan_feb_combined` 时在 `checklist["metrics"]` 增设 `"macro_step_rates"` / `"macro_jan_feb_combined"` 键（空时不出现，保证既有 20 条 `renderer` 测试哈希与键集零变动）；请 `agy` 确认。

---

## 4. 允许改动范围与非目标

### 允许改动路径
- 扩展：`src/domains/rmb_fx/report_snapshot.py`（仅新增默认为空的两个可选宏观特例参数及其校验/采集/回放支持，零改动既有默认路径与 `RELEASE_GATE_TABLE_V1`）
- 扩展：`src/domains/rmb_fx/renderer.py`（仅新增可选 `step_rates` 与 `jan_feb_combined` 子表渲染及 checklist 统计，零改动既有默认路径）
- 新增：`tests/test_rmb_fx_13m_replay.py`（全部 `test_d7b_*`）
- 追加：`tests/test_rmb_fx_report_snapshot.py` & `tests/test_rmb_fx_renderer.py`（仅追加 `test_d7b_*` 用例，禁止修改/删减既有 39 + 20 条断言）
- 同步更新：`docs/spec/unified_spec_v1_1.md`
- 交接目录：`.ai/tasks/20261216-rmb-fx-13m-replay-and-macro-5tracks/`

### 明确非目标（禁止触碰）
- **禁止修改其余 18 个 `src/domains/rmb_fx/` 模块**（`contracts.py`, `gates.py`, `versioning.py`, `publish.py`, `parquet_batch.py`, `view.py`, `fx_monthly.py`, `safe_view.py`, `yield_spread.py`, `monthly.py`, `policy_events.py`, `adapter_base.py`, `fx_adapter.py`, `safe_adapter.py`, `macro_adapter.py`, `onoffshore_adapter.py`, `workspace_views.py`, `__init__.py` 全部零改动）。
- 禁止修改 `tests/test_rmb_fx_spec_traceability.py` 及其他未列出的既有测试文件。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档文档、生产目录与 Docker 镜像。
- 本轮不接入外网抓取、不引入真实未脱敏外部文件、不将 `fx.price_intraday` 接入报告层（维持 D6d 冻结边界）。

---

## 5. 验收与治理要求

1. **向后兼容逐字节实证**：新增专项测试证明 `macro_step_rate_series=()` 与 `macro_combined_jan_feb_series=()` 时，`report_snapshot` 与 `renderer` 产出与基线 `faccdebb` 键集与字节完全等价。
2. **负向对照（独立临时目录并验证真实 `$?`，禁止管道掩盖）**：
   - 对照 A（回退 `src/domains/rmb_fx/report_snapshot.py` 与 `src/domains/rmb_fx/renderer.py` 至 `faccdebb`）：运行 `tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_renderer.py` 与 `tests/test_rmb_fx_13m_replay.py` 的 `-k test_d7b_`，涉及特例接入的新用例须精准失败（`EXIT=1`，0 collection error）；
   - 对照 B（回退 `docs/spec/unified_spec_v1_1.md` 至 `faccdebb`）：`tests/test_rmb_fx_spec_traceability.py` 精准失败（`EXIT=1`）。
3. **规范追踪 CI 全绿**：`tests/test_rmb_fx_spec_traceability.py` 零错误通过且 `suggest_appendix_updates(...) == []`。
4. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
5. **测试计数与零回归**：既有 `7 / 20 / 39 / 71 / 12 / 19 / 19 / 18 / 16 / 20 / 12 / 400 / 425` 全部通过并精确叠加新增用例，零跳过、零放宽既有断言。
6. **交付与脱敏纪律**：
   - `report.md` 验收表**必须严格沿用 `plan.md` 原始 AC 编号**，CI 回填严格在文末 append-only（不原地改写正文表格）；
   - 全部新增/修改文件、`impl_diff` 以及本轮 `request.md` / `plan.md` / `report.md` 均须通过 `check_redaction` 零命中自检，作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。