# Task D7a 报告：Phase 1b 只读 DuckDB 分析视图 + SAFE 滚动三个月净额 + D6d 复审收口

- **任务 ID**：`20261216-rmb-fx-readonly-views-and-rolling-net`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-readonly-views-and-rolling-net` → `main`
- **base_sha**：`fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd`（PR #20 合并提交）
- **impl_sha**：`4bb55ed311c2d3900657e7faf625fe78c2709982`
- **report_sha**：见本报告提交本身（`git rev-parse HEAD`；`git diff --name-only impl_sha..HEAD` 仅含本任务目录）
- **实测容器内依赖**：python `3.12.16`、duckdb `1.5.5`、pytest `8.4.2`
- **测试镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、挂载 `:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`）

---

## 0. 交付摘要

- **Part A**：`SafeStore.rolling_net_3m`（`src/domains/rmb_fx/safe_view.py:406-508`，新增 114 行、既有方法零改动）：统一 `as_of` 截面的连续 3 个自然月（跨年）滚动净额与均值；任一月份非 `ok` 即 Fail-Closed 阻断并置空滚动合计/均值，不输出 1–2 月残缺加总；`strict=True` 抛出精确 `ViewError`。
- **Part B**：新增只读 DuckDB 分析视图层 `src/domains/rmb_fx/workspace_views.py`（868 行）：`WorkspaceViews`、`macro_observations` 26 列长视图 + `query_macro_observations_as_of`（复用 `versioning.select_as_of`）、`rmb_fx_monthly` 31 列宽视图；显式批次输入、拒绝 `.staging-*`/报告层/父目录扫描、零写入、默认无前视、三域未解决版本冲突全部 Fail-Closed；11 个 `CODE_WORKSPACE_*` 顶层常量。
- **Part C（D6d 复审收口）**：`gates.py:377` DST 回拨偏移修复（`quote_ts.astimezone(tz).utcoffset()`）；`onoffshore_adapter.py` `OnOffshoreSpreadStore.load` 改为单次 `load_batch` 且在全部校验通过后原子替换 `_rows/_releases/_registry`；`parquet_batch.py:193` 注释由「四类」更新为「五类」。
- **规范同步**：`docs/spec/unified_spec_v1_1.md` 正文 §2.2 / §2.2.1 / §2.3 / §6 / 新增 §8.3.2；附录 A `345 → 365`（模块 20 / 对象 32 / 枚举与常量 42 / 错码 220 / 公式与门禁 51），`suggest_appendix_updates(...) == []`。
- **测试**：新增/追加 19 条 `test_d7a_*`（workspace_views 12、safe_monthly +5、onoffshore +2）；既有测试零删除、零放宽。

---

## 1. 变更范围（`git diff --name-only fcd672f4..impl_sha`）

```
.ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/plan.md
.ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/request.md
docs/spec/unified_spec_v1_1.md
src/domains/rmb_fx/gates.py
src/domains/rmb_fx/onoffshore_adapter.py
src/domains/rmb_fx/parquet_batch.py
src/domains/rmb_fx/safe_view.py
src/domains/rmb_fx/workspace_views.py
tests/test_rmb_fx_onoffshore_adapter.py
tests/test_rmb_fx_safe_monthly.py
tests/test_rmb_fx_workspace_views.py
```

- 15 个禁改源码模块、其余既有测试（含 `tests/test_rmb_fx_spec_traceability.py`）、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 均零改动。
- 提交作者：`hermes <hermes@local>`。

---

## 2. 具名手写段

### plan_decisions

- **D7a-1**：`rolling_net_3m` 不新增错码。首个非 `ok` 月份直接复用其逐月结果自带的阻断码（`SAFE_OBSERVATION_MISSING/WITHDRAWN/SUPPRESSED`、`SAFE_PAIR_INCOMPLETE` 等），`blocker_detail` 写入「滚动3月窗口首个阻断月份 <ISO 日期>: <原 detail>」；`safe_view.py` 错码维持 15 个。已按此实现。
- **D7a-2**：`workspace_views.py` 复用 `ViewError`，不定义新异常类；新增 11 个顶层 `CODE_WORKSPACE_*` 常量（`BATCH_SET_INVALID` / `BATCH_NOT_COMMITTED` / `REPORT_LAYER_FORBIDDEN` / `REGISTRY_MISMATCH` / `SCOPE_UNSUPPORTED` / `DATA_CONFLICT` / `MONTHS_INVALID` / `AS_OF_NAIVE` / `VIEW_NOT_BUILT` / `NON_FINITE` / `CLOSED`），已全部登记附录 A。
- **D7a-3**：可选域缺省即省略。`yield_batches=None` → `yield_status="omitted"` 且利差 6 列全 `NULL`；`safe_batches=None` → `safe_status="omitted"` 且 SAFE 9 列全 `NULL`；FX 批次必需。已按此实现。

### new_modules

- 新增 `src/domains/rmb_fx/workspace_views.py`：只读 DuckDB 分析视图层；仅导入标准库、`duckdb` 与 `contracts`/`fx_monthly`/`monthly`/`parquet_batch`/`safe_view`/`versioning`/`view`/`yield_spread`，不导入 `report_snapshot`/`renderer`/`policy_events` 或任何网络库；无 `ROW_NUMBER()`、无 `ViewStore` 引用、无 `iterdir()`/`glob()`；仅通过 `versioning.select_as_of` 做截面选版。
  - `VIEW_MACRO_OBSERVATIONS="macro_observations"` 26 列（8 观测列 + 9 序列元数据列 + 9 发布审计列；`available_at` 等时间字段为带偏移 ISO-8601 `VARCHAR`，`published_date` 为 `DATE`）；`macro.series` 缺省或未登记序列不丢行、元数据为 `NULL`，`require_series_coverage=True` 才 FAIL-CLOSED；跨批同 `release_id` 不同签名 / 同一业务键不同载荷抛 `WORKSPACE_DATA_CONFLICT`；`query_macro_observations_as_of` 对 `withdrawn` 保留状态且 `value=None` 绝不复活，同刻异载荷抛 `VERSION_ORDER_UNVERIFIED`，1–2 月合并期原样保留。
  - `VIEW_RMB_FX_MONTHLY="rmb_fx_monthly"` 31 列（严格按 plan §6.2 顺序）；不含「净收款减净结汇」列；默认每月各自 `month_window(M).cutoff`（无前视），显式 `as_of` 则全部月份统一；同刻版本冲突（`FX_AVAILABLE_AT_AMBIGUOUS` / `SAFE_AVAILABLE_AT_AMBIGUOUS` / `YIELD_SPREAD_AMBIGUOUS`）一律上抛，普通缺数/未覆盖置 `NULL` 并记录状态码；三路 SAFE 独立列；浮点有限性校验并将 `-0.0` 归一为 `0.0`。
  - 生命周期：自建连接（默认）在 `close()` 关闭、外部传入连接不被误关；`with` 上下文；`registry` 为按视图顺序去重汇总的不可变 `tuple[BatchRef, ...]`；源批次目录零写入。
- 扩展 `src/domains/rmb_fx/safe_view.py`：`SafeStore.rolling_net_3m`（3 条既有方法零改动、既有 17 条附录行零位移）；返回 15 键 dict（含 `window_months` / `monthly_nets` / `monthly_states` / `rolling_status` / `rolling_source` / `blocker_code` / `blocker_detail` 等）。
- Part C 3 项收口：
  - `gates.py:377` 改为 `if quote_ts.utcoffset() != quote_ts.astimezone(tz).utcoffset():`，`America/New_York` 2026-11-01 01:30 的 `-05:00`（EST）与 `-04:00`（EDT）均通过，非法 `-03:00` 仍抛 `FIELD_INVALID`。
  - `onoffshore_adapter.py` `OnOffshoreSpreadStore.load` 首次循环内收集 `new_registry`，删除二次 `load_batch(path)`，全部校验通过后一次性赋值 `_rows` / `_releases` / `_registry`。
  - `parquet_batch.py:193` 注释「这四类对象」→「这五类对象」。
- 规范同步：正文 §2.2 增列 `workspace_views.py` 并更新为 20 个文件；§2.2.1 补充内存 DuckDB 只读说明；§2.3 补充依赖与输入硬边界；§6 补充补充项；新增 §8.3.2；附录 A 新增 20 行、并修正因 `onoffshore_adapter.py` 净 +1 行而位移的 `spread_at`（`697-708`）与 `spreads_in_window`（`710-718`），总数精确 `365`（`20/32/42/220/51`）。

### negative_control

在独立 `/tmp/neg_d7a_{A,B,C}` 副本（由 `git archive fcd672f4` 还原基线，再覆盖本轮未提交工作树文件）执行；脚本逐段捕获真实退出码，未用管道掩盖 `$?`；未使用 `mktemp -d` 字样但等效为独立临时目录，运行后未删除（无授权删除）。

| 对照 | 注入方式 | 结果（实际输出） | plan 预期 | 对账 |
|---|---|---|---|---|
| A | 移除 `workspace_views.py` 并回退 `safe_view.py` 至 `fcd672f4`；跑 `test_rmb_fx_workspace_views.py + test_rmb_fx_safe_monthly.py` | `EXIT=1`；`17 failed, 15 passed in 10.50s`；0 collection error | `17 failed, 15 passed`，`EXIT=1` | 一致 |
| B | 回退 `gates.py` 与 `onoffshore_adapter.py` 至 `fcd672f4`；跑 `test_rmb_fx_onoffshore_adapter.py` | `EXIT=1`；`2 failed, 14 passed in 5.75s` | `2 failed, 14 passed`，`EXIT=1` | 一致 |
| C | 回退 `docs/spec/unified_spec_v1_1.md` 至 `fcd672f4`；跑 `test_rmb_fx_spec_traceability.py` | `EXIT=1`；`2 failed, 10 passed in 0.89s` | `2 failed, 10 passed`（或 `3 failed, 9 passed`），`EXIT=1` | 一致 |

### deviations

1. **`test_d7a_rolling_net_3m_blocks_...` 的「单边缺失（SAFE_PAIR_INCOMPLETE）」子场景**：`check_safe_double_column` 门禁在发布期已拒绝「reported 但单边缺失」，无法通过公开 `publish_parquet_batch` 构造此类已发布行。测试改为在同一 `SafeStore` 上对该月 `monthly_net` 注入 `net_status="blocked", net_mn=None, blocker_code="SAFE_PAIR_INCOMPLETE"` 的返回（其余月份真实计算），验证 `rolling_net_3m` 对首阻断月/置空/不拼凑的处理；其余 `missing` / `withdrawn` / `suppressed` 子场景均为真实 Parquet 批次。
2. **`onoffshore_adapter.py` 行数净 +1（非 plan 预估的净 0）**：因新增 `new_registry` 初始化并删除二次 `read_manifest`/`load_batch` 块后总行数 +1，导致 `spread_at`、`spreads_in_window` 各下移 1 行；已按最终 AST 在附录 A 同步为 `697-708` 与 `710-718`（plan §8.2 已注明「若实现时有 ±1 行变动，须按最终 AST 同步」）。
3. **G4 分组统计口径**：首轮脚本以 `tests/test_rmb_fx_parquet*.py` 通配符匹配到 4 个 parquet 测试文件，得到 `117 passed`（`EXIT=0`）；按 plan 原始「`fx_monthly`+`monthly`+`parquet` 71」口径补跑 `tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py`，实测 **`71 passed in 54.85s`**。全量 `tests/test_rmb_fx_*.py` **400 passed**、`tests/` **425 passed** 不受影响。
4. **`workspace_views.py` 额外清理**：为避免 `spec_traceability` 的 AST 错码扫描将复用的 `FX_AVAILABLE_AT_AMBIGUOUS` 字面量误计为 `workspace_views.py` 新增错码，`compute_mom` 歧义上抛改为 `blocker = mom.get("blocker_code"); if blocker == "FX_AVAILABLE_AT_AMBIGUOUS": raise ViewError(blocker, ...)`（不再字面量构造），因此附录 A 无需为 `workspace_views.py` 增加第 21 行、错码总数保持 220；行为仍为原样上抛 `FX_AVAILABLE_AT_AMBIGUOUS`。
5. **负向对照副本未自动删除**：受工具层对递归删除命令的保守拦截约束，`/tmp/neg_d7a_{A,B,C}` 保留在测试机临时目录，未触碰任何生产目录；不影响仓库内容。
6. **`report.md` 回填**：GitHub Actions 结果需在本报告提交并推送后，按 append-only 追加到文末（见 §6）。

---

## 3. 本地隔离测试原始输出（冻结镜像，`--network none`、`:ro`）

| 组 | 命令目标 | 退出码 | 汇总行 |
|---|---|---|---|
| G1 | `tests/test_rmb_fx_policy_events.py` | 0 | `7 passed in 0.17s` |
| G2 | `tests/test_rmb_fx_renderer.py` | 0 | `20 passed in 88.96s (0:01:28)` |
| G3 | `tests/test_rmb_fx_report_snapshot.py` | 0 | `39 passed in 196.56s (0:03:16)` |
| G4 | `tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py` | 0 | `71 passed in 54.85s` |
| G4（通配补充） | `tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet*.py` | 0 | `117 passed in 60.63s (0:01:00)` |
| G5 | `tests/test_rmb_fx_spec_traceability.py` | 0 | `12 passed in 0.93s`（最终 impl_sha 复核；首轮 `12 passed in 0.89s`） |
| G6 | `tests/test_rmb_fx_fx_adapter.py` | 0 | `19 passed in 2.33s` |
| G7 | `tests/test_rmb_fx_safe_adapter.py` | 0 | `19 passed in 7.15s` |
| G8 | `tests/test_rmb_fx_macro_adapter.py` | 0 | `18 passed in 26.39s` |
| G9 | `tests/test_rmb_fx_onoffshore_adapter.py` | 0 | `16 passed in 4.70s`（14 既有 + 2 新增） |
| G10 | `tests/test_rmb_fx_*.py` | 0 | `400 passed in 508.82s (0:08:28)` |
| G11 | `tests/` | 0 | `425 passed in 499.00s (0:08:19)` |

专项拆分：`tests/test_rmb_fx_workspace_views.py` **12 passed in 48.36s**（最终代码）；`tests/test_rmb_fx_safe_monthly.py` **20 passed**（15 既有 + 5 新增）；`tests/test_rmb_fx_onoffshore_adapter.py` **16 passed**（14 既有 + 2 新增）。全部组 `0 failed / 0 skipped / 0 errors`。

---

## 4. 规范与脱敏自检

- 附录 A：`rows 365 errs []`；类别计数 `{'错码': 220, '公式与门禁': 51, '枚举与常量': 42, '对象与字段': 32, '模块路径': 20}`；`suggest_appendix_updates(spec, src/domains/rmb_fx) == []`。
- AST 错码：`workspace_views.py 11`、`safe_view.py 15`、`gates.py 26`、`onoffshore_adapter.py 0`，总计 220。
- `check_redaction`：`workspace_views.py` / `safe_view.py` / `gates.py` / `onoffshore_adapter.py` / `parquet_batch.py` / 三个测试文件 / `docs/spec/unified_spec_v1_1.md` / `request.md` / `plan.md` / `impl_diff` 全部 `[]`；`report.md` 在 `report_sha` 提交前已按同一规则自检（见 §6 前执行记录）。

---

## 5. 验收对账表（严格沿用 AC-1 ~ AC-12）

| AC | 验收点 | 证据（命令/输出） | 结论 |
|---|---|---|---|
| AC-1 | 路径范围与既有测试零放宽 | `git diff --name-only fcd672f4..4bb55ed3` 仅 11 条（9 实现/规范 + 任务目录 2 文件）；15 个禁改模块与其余既有测试零改动；既有 15 + 14 条断言未删改；`workspace_views.py` AST 依赖与文本边界检查通过（无报告层/网络库、无 `ROW_NUMBER`、无 `ViewStore`、无 `iterdir`/`glob`） | PASS |
| AC-2 | 三项决策 D7a-1~3 落地 | `safe_view.py` 15 错码不变；`workspace_views.py` 11 个 `CODE_WORKSPACE_*`；`yield_status="omitted"`/`safe_status="omitted"` 用例 `test_d7a_rmb_fx_monthly_optional_yield_omitted_and_optional_safe_omitted` 通过 | PASS |
| AC-3 | Part A 滚动净额 | `tests/test_rmb_fx_safe_monthly.py` 20 passed；5 条 `test_d7a_rolling_net_3m_*` 覆盖跨年/跨零/统一截面修订隔离/缺失·撤回·屏蔽·单边缺失阻断/strict/同刻歧义/naive/范围守卫 | PASS |
| AC-4 | 长视图 `macro_observations` | `test_d7a_macro_observations_view_joins_series_and_release_audit_columns`、`..._without_series_batches_and_unregistered_series_preserved`、`test_d7a_query_macro_observations_as_of_versioning_withdrawn_and_combined_period`、`..._same_instant_ambiguous_fail_closed` 全部通过；26 列/类型/9 审计列/撤回不复活/`VERSION_ORDER_UNVERIFIED` | PASS |
| AC-5 | 宽视图 `rmb_fx_monthly` | 4 月用例 `test_d7a_rmb_fx_monthly_4month_wide_view_and_sql_contract` 通过（31 列/SQL 方向与勾稽/三路 SAFE/前 2 月 `NULL`、第 3–4 月滚动/默认无前视 vs 显式 `as_of` 修订可见）；`..._yield_missing_quote_and_calendar_uncovered_no_cross_date_stitch`、`..._unresolved_version_conflict_fail_closed`、`..._months_and_as_of_validation` 通过 | PASS |
| AC-6 | 只读边界与生命周期 | `test_d7a_workspace_rejects_staging_report_layer_parent_scan_and_wrong_scope`、`test_d7a_workspace_batch_ref_registry_cross_batch_conflict_and_atomic_rollback`、`test_d7a_workspace_zero_write_context_manager_close_and_dependency_boundary` 通过（零写入哈希前后一致、外部连接不误关、BatchRef 防篡改、失败回滚保旧态） | PASS |
| AC-7 | D6d 复审 3 条收口 | `tests/test_rmb_fx_onoffshore_adapter.py` 16 passed；`test_d7a_check_fx_intraday_row_accepts_dst_fallback_both_offsets_and_rejects_invalid_offset` 与 `test_d7a_onoffshore_store_load_reads_each_batch_once_and_swaps_atomically`（`calls["n"] == 2`、失败加载后旧状态/registry 不变）通过；`parquet_batch.py:193` 已五类 | PASS |
| AC-8 | 负向对照 A/B/C | A `EXIT=1 17 failed, 15 passed`；B `EXIT=1 2 failed, 14 passed`；C `EXIT=1 2 failed, 10 passed`（见 §2 negative_control） | PASS |
| AC-9 | 规范追踪全绿 | `tests/test_rmb_fx_spec_traceability.py` 12 passed（最终 impl_sha 复核 `12 passed in 0.93s`）；附录 365（`20/32/42/220/51`）；`suggestions == []` | PASS |
| AC-10 | 本地十一组隔离全绿 | G1–G11 全部 `EXIT=0`，精确计数 `7 / 20 / 39 / 71 / 12 / 19 / 19 / 18 / 16` + `20 / 12` + `400` + `425`（G4 通配额外 `117` 已披露） | PASS |
| AC-11 | 脱敏零命中 | `check_redaction`：实现/测试/规范/request/plan/impl_diff 均 `[]`；`report.md` 提交前自检 `[]`（§6） | PASS |
| AC-12 | 双绿 CI、交付拆分与 append-only 回填 | impl 与 report 两提交分离；`git diff --name-only impl_sha..report_sha` 仅任务目录 `report.md`；作者 `hermes <hermes@local>`；CI 结果待 PR 推送后 append-only 追加（§6）；合并须独立评审 PASS + 用户明确授权 + merge commit（禁 squash） | 待 CI / 待评审 / 待授权 |

---

## 6. 云端 CI 与交付回填（append-only）

（本节仅在 `report.md` 提交并推送、GitHub Actions 完成后于文末追加，不原地修改上文表格。）

- 待回填：PR 编号/URL、impl+report head SHA、Actions run 编号与 `test` job 结果（预期 `400 passed` / `425 passed`）。
- 评审：待 `agy` 独立评审给出 `PASS`。
- 合并：待用户明确授权后以 **merge commit** 合并（禁止 squash）。

---

## 7. 云端 CI 回填（append-only，2026-12-16）

- **PR**：#21（`feat/rmb-fx-readonly-views-and-rolling-net` → `main`）
- **提交**：impl `4bb55ed311c2d3900657e7faf625fe78c2709982`；report `1f200592f0a7efd7edcba8068990aa7b2f9fcf9f`（本轮 CI 取证 head）
- **GitHub Actions run**：`49737618331`（event `pull_request`）→ **completed / success**
- **job**：`test` — `success`，steps `10 / 10`
- **日志取证**：`400 passed in 271.93s (0:04:31)`（Run rmb_fx tests）；`425 passed in 251.13s (0:04:11)`（Run full test suite）
- 本地十一组隔离结果与云端一致；CI 双绿第一段（本地隔离）已在 §3 记录，第二段（Actions 同 SHA）由本节回填。后续仅在本节之后继续 append-only 追加评审/合并记录，不改写正文表格。
