# 规划请求：Phase 1b 只读 DuckDB 分析视图（`macro_observations` / `rmb_fx_monthly`）+ SAFE 滚动三个月净额 + D6d 复审收口（Task D7a）

- **任务 ID**：`20261216-rmb-fx-readonly-views-and-rolling-net`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd`（PR #20 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-readonly-views-and-rolling-net` → `main`
- **起点测试基线**：`policy_events` 7 / `renderer` 20 / `report_snapshot` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `spec_traceability` 12 / `fx_adapter` 19 / `safe_adapter` 19 / `macro_adapter` 18 / `onoffshore_adapter` 14 / `test_rmb_fx_*.py` 381 / 全量 `tests/` 406
- **阶段与授权边界**：本任务为 **Phase 1b 后半程首任务（D7a）**，严格限定为**纯离线只读 DuckDB 分析视图 + SAFE 滚动三个月净额派生 + D6d 复审 3 条代码/注释收口**。**严禁**外网抓取、禁止写 Canonical、禁止修改报告层/门禁表、禁止触碰生产数据目录或 Docker 镜像，**不构成**生产变更或调度上线授权。

---

## 1. 背景与目标拆分

D6a–D6d 已全部合并，4 套离线适配器均已落盘并由规范追踪 CI（345 条附录 A）守护。对照 `docs/spec/unified_spec_v1_1.md` §1、§2、§8.3，离线开发侧还缺「面向 `finance-workspace` 的只读 DuckDB 视图」与「连续 13 个月回填/滚动三个月净额/五主线覆盖验收」。为控制单 PR 体积与风险，拆为 **D7a → D7b** 两步；本轮 D7a 完成三块工作：

1. **Part A（`safe_view.py` 扩展）**：为 `SafeStore` 新增 `rolling_net_3m()`，支持按统一 `as_of` 截面计算 `[M-2, M-1, M]` 连续三个月滚动净额（Fail-Closed，缺任一月绝不拼凑 1–2 个月残缺加总）。
2. **Part B（新增 `workspace_views.py` 只读 DuckDB 视图层）**：构建规范要求的 **`macro_observations`（长视图）** 与 **`rmb_fx_monthly`（月报宽视图）**，严格只读已发布 Parquet 批次、不回写 Canonical、不依赖报告层、同刻异载荷一律 Fail-Closed（绝不使用已废弃的 `ROW_NUMBER() ... release_id DESC` 静默择真）。
3. **Part C（D6d PR #20 复审 3 项代码/注释收口 + 规范 v1.1 同步）**：修复 `gates.py:377` 夏令时回拨偏移误拒、消除 `onoffshore_adapter.py:639-648` 二次 `load_batch` 读盘并强化原子替换、同步 `parquet_batch.py:193` 注释，并更新 `docs/spec/unified_spec_v1_1.md`（正文 + 附录 A）保证规范追踪 CI 全绿。

---

## 2. 核心设计要求

### 2.1 Part A：`src/domains/rmb_fx/safe_view.py` — `SafeStore.rolling_net_3m`

不改动既有 `monthly_net()` 与 `compute_net_change()` 的任何签名、逻辑与返回值；在其后新增 `rolling_net_3m()`：

1. **方法签名**：
   ```python
   def rolling_net_3m(
       self,
       object_name: str,
       month: date,
       *,
       item: str,
       scope: str,
       currency: str,
       as_of: datetime | None = None,
       strict: bool = False,
   ) -> dict:
   ```
2. **口径与窗口规则**：
   - `object_name` 必须属于 `SAFE_OBJECTS`，否则抛 `ViewError("SAFE_SCOPE_UNSUPPORTED", ...)`；
   - 将 `month` 经 `month_window(month)` 归一为月初 `M`，构造升序连续 3 个自然月窗口 `[M-2, M-1, M]`（正确跨年，例如 `2026-01` → `[2025-11-01, 2025-12-01, 2026-01-01]`）；
   - 截面 `cutoff = as_of or month_window(M).cutoff`，必须带时区（否则 `AS_OF_NAIVE`）；**窗口内 3 个月统一在同一 `cutoff` 截面下取值**（防止未来修订前视偏差）；
   - 逐月调用 `self.monthly_net(..., as_of=cutoff, strict=False)`（同刻异载荷沿用 `SAFE_AVAILABLE_AT_AMBIGUOUS` 阻断）。
3. **Fail-Closed 与输出字段**：
   - **三期全 `ok` 且数值有限**：
     - `rolling_status = "ok"`、`blocker_code = None`、`blocker_detail = None`；
     - `rolling_net_3m_mn` = 三月 `net_mn` 之和（`-0.0` 归零为 `0.0`）、`rolling_avg_3m_mn = rolling_net_3m_mn / 3.0`（`-0.0` 归零）；
     - `window_months` = `[m0_iso, m1_iso, m2_iso]`、`monthly_nets` = `{m_iso: net_mn, ...}`、`monthly_states` = `{m_iso: state, ...}`；
     - `rolling_source = f"computed_3m:{object_name}"`。
   - **任一月份非 `ok`**（缺失 / 撤回 / 屏蔽 / 单边缺失）：
     - **绝不**输出 1 个月或 2 个月残缺加总；
     - `rolling_status = "blocked"`、`rolling_net_3m_mn = None`、`rolling_avg_3m_mn = None`、`rolling_source = None`；
     - `blocker_code` 与 `blocker_detail` 精确指明首个阻断月份及对应错码（见待决项 D7a-1）；`strict=True` 时抛 `ViewError(blocker_code, blocker_detail)`。

### 2.2 Part B：`src/domains/rmb_fx/workspace_views.py` — 只读 DuckDB 分析视图层

严格遵守规范 §2.3 依赖方向：**只读层不得导入 `report_snapshot` / `renderer` / `policy_events`**；仅依赖 Python 标准库、`duckdb` 及既有只读/契约模块（`contracts.py`, `parquet_batch.py`, `versioning.py`, `view.py`, `fx_monthly.py`, `safe_view.py`, `yield_spread.py`, `monthly.py`）。

1. **只读容器与硬边界（`WorkspaceViews` / `WorkspaceViewError` 或复用 `ViewError` 见 D7a-2）**：
   - 仅接受显式传入的已发布 Parquet 批次目录列表（或 `BatchRef`），**严禁**扫描父目录自动发现、**严禁**读取 `.staging-*`、**严禁**加载报告层目录、**严禁**对源批次目录做任何写操作；
   - 支持内存 `duckdb.connect()`（默认）或调用方传入的连接，提供上下文管理器与 `close()`，对外暴露不可变 `registry: tuple[BatchRef, ...]` 及视图名常量：
     - `VIEW_MACRO_OBSERVATIONS = "macro_observations"`
     - `VIEW_RMB_FX_MONTHLY = "rmb_fx_monthly"`
   - **严禁调用已废弃的 `ViewStore.select_as_of()`**（杜绝 `ROW_NUMBER() ... release_id DESC` 静默择真）。
2. **长视图 `macro_observations`（支持全版本审计与 `as_of` 截面选版）**：
   - 关联已加载的 `macro.observation` + `core.release` + 可选 `macro.series` 元数据批次（提供 `macro.series` 时校验 `series_id` 元数据左联/引用完整，绝不静默丢弃未登记序列或覆盖原值）；
   - 注册 DuckDB SQL 视图 `macro_observations`，至少包含规范字段：
     - 观测字段：`series_id`, `period_start`, `period_end`, `observation_date`, `value`, `status`, `source_locator`, `release_id`；
     - 序列元数据（无 `macro.series` 批次时对应列为 `NULL`）：`label_zh`, `economy`, `theme`, `frequency`, `measure`, `unit`, `seasonal_adjustment`, `provider`, `tenor`；
     - 发布审计字段：`available_at`, `availability_basis`, `published_date`, `published_at`, `first_seen_at`, `source_vintage`, `source_url`, `raw_uri`, `raw_sha256`；
   - 提供只读截面查询方法 `query_macro_observations_as_of(as_of, *, series_ids=None) -> list[dict]`（或视图建构选项）：先筛 `available_at <= as_of`，再按 `(series_id, period_start, period_end)` 复用共享选版内核 `versioning.select_as_of`（同刻异载荷抛 `VERSION_ORDER_UNVERIFIED` / `AVAILABLE_AT_AMBIGUOUS`，撤回保留 `withdrawn` 态且 `value=None` 绝不复活旧值）。
3. **月报宽视图 `rmb_fx_monthly`（支持单月与连续多月，直接为 D7b 13 个月回填铺路）**：
   - 接收有序目标月份序列 `months: Sequence[date]`（须非空、去重升序，各元素归一为自然月月初）、可选统一 `as_of: datetime | None`（缺省时每一月 `M` 各自使用 `month_window(M).cutoff`，实现无前视历史回放；若显式传入带时区 `as_of`，则全部月份统一在该截面下求值）；
   - 按月调用既有可信计算链路（`FxStore.compute_mom`、`SafeStore.monthly_net` + `compute_net_change` + `rolling_net_3m`、`YieldSpreadStore.monthly_spread` + `compute_spread_change`），将规范化后的结果注册为 DuckDB SQL 视图 `rmb_fx_monthly`（一行一月，按 `report_month ASC` 排序）；
   - 核心宽表列（严格遵循规范 §4 / §6，绝不包含“净收款减净结汇”列，浮点执行有限性校验与 `-0.0 -> 0.0` 归零）：
     - 索引与元信息：`report_month`, `base_month`, `as_of`, `fx_status`, `safe_status`, `yield_status`；
     - FX 列：`usd_cny_level`, `usd_cny_rmb_appreciation_pct`, `usd_cny_self_mom_pct`, `usd_cnh_level`, `usd_cnh_rmb_appreciation_pct`, `usd_cnh_self_mom_pct`, `cfets_level`, `cfets_official_mom_pct`, `cfets_self_mom_pct`, `cfets_reconciliation_diff_pp`；
     - SAFE 列（显式分离代客 / 全口径 / 涉外）：
       - 代客结售汇：`safe_conv_customer_net_mn`, `safe_conv_customer_net_change_mn`, `safe_conv_customer_rolling_3m_mn`；
       - 全口径结售汇：`safe_conv_all_net_mn`, `safe_conv_all_net_change_mn`, `safe_conv_all_rolling_3m_mn`；
       - 代客涉外收付款：`safe_cb_customer_net_mn`, `safe_cb_customer_net_change_mn`, `safe_cb_customer_rolling_3m_mn`；
     - 利差列：`yield_common_date`, `cn_10y_pct`, `us_10y_pct`, `cn_us_10y_spread_bp`, `cn_us_10y_spread_change_bp`, `yield_blocker_code`（缺失/日历未覆盖时数值为 `NULL` 并记明状态码，绝不跨日拼值）；
   - 任何单月若遇未解决版本冲突（`FX_AVAILABLE_AT_AMBIGUOUS` / `SAFE_AVAILABLE_AT_AMBIGUOUS` / `YIELD_SPREAD_AMBIGUOUS`），一律 Fail-Closed 抛出，绝不静默择真；普通缺数（如首两月缺 3 个月滚动基期或利差未覆盖）对应派生列置 `NULL` 并如实标注状态，不虚构数值。

### 2.3 Part C：PR #20（D6d）复审 3 条代码/注释收口 + 规范 v1.1 同步

1. **`src/domains/rmb_fx/gates.py:377`（D6d Suggestion #2）**：
   - 将 `if quote_ts.utcoffset() != tz.utcoffset(quote_ts):` 改为 `if quote_ts.utcoffset() != quote_ts.astimezone(tz).utcoffset():`，解决 `America/New_York` 秋季夏令时回拨重叠时段（如 `2026-11-01T01:30:00-05:00`）误拒合法 EST 时间戳的问题。
2. **`src/domains/rmb_fx/onoffshore_adapter.py:639-648`（D6d Suggestion #3）**：
   - 在 `OnOffshoreSpreadStore.load` 首次循环内直接收集 `new_registry`（复用当次已读 `loaded.manifest.batch_id` 与 `_manifest_sha(path)`），删除 `L644` 的二次 `load_batch(path)`，并在全部校验通过后一次性原子赋值 `self._rows` / `self._releases` / `self._registry`。
3. **`src/domains/rmb_fx/parquet_batch.py:193`（D6d Suggestion #4）**：
   - 注释 `# 这四类对象是"观测"` 更新为 `# 这五类对象是"观测"`。
4. **同步 `docs/spec/unified_spec_v1_1.md`**：
   - 正文 §2.2 / §2.3 / §8.3 补充 `workspace_views.py`（模块数 `19 → 20`）与 `SafeStore.rolling_net_3m` 进展；
   - 附录 A 补齐 `workspace_views.py` 模块、核心对象/视图常量/错码/入口函数及 `rolling_net_3m`，并核对所有行号更新，使 `tests/test_rmb_fx_spec_traceability.py` 零错误通过且 `suggest_appendix_updates(...) == []`。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D7a-1（`rolling_net_3m` 窗口缺失时的阻断错码）**：建议复用既有 `CODE_SAFE_OBSERVATION_*`（沿用首个缺失/撤回/屏蔽/半残月份的对应码），或在 `safe_view.py` 新增 `CODE_SAFE_WINDOW_INCOMPLETE` 并在 `blocker_detail` 注明逐月原因；请 `agy` 核定唯一错码并同步登记附录 A。
- **D7a-2（`workspace_views.py` 错误类与错码策略）**：建议复用既有 `ViewError`（来自 `view.py`）并按需定义清晰 `CODE_WORKSPACE_*` 顶层常量（避免无谓新造异常层级），请 `agy` 在 `plan.md` 固化并登记附录 A。
- **D7a-3（`rmb_fx_monthly` 对缺失可选域的处理）**：当调用方仅加载了 FX + SAFE（未提供 `yield_batches`）时，允许 `rmb_fx_monthly` 正常建视图且 `yield_status = "omitted"`、利差列全 `NULL`，与固定 `v1` 门禁口径保持一致；请 `agy` 确认。

---

## 4. 允许改动范围与非目标

### 允许改动路径
- 新增：`src/domains/rmb_fx/workspace_views.py`
- 扩展：`src/domains/rmb_fx/safe_view.py`（仅新增 `rolling_net_3m` 及对应常量/导出，零改动既有方法）
- 微修（D6d 收口）：`src/domains/rmb_fx/gates.py`（仅 L377 DST 偏移修复）、`src/domains/rmb_fx/onoffshore_adapter.py`（仅消除二次 `load_batch` 与原子替换）、`src/domains/rmb_fx/parquet_batch.py`（仅 L193 注释）
- 新增：`tests/test_rmb_fx_workspace_views.py`（全部 `test_d7a_*`，模块顶层延迟导入新模块以确保负向对照零 collection error）
- 追加：`tests/test_rmb_fx_safe_monthly.py`（仅追加 `rolling_net_3m` 回归用例 `test_d7a_*`，禁止改动既有断言）
- 追加：`tests/test_rmb_fx_onoffshore_adapter.py`（仅追加 DST 回拨与单次读盘回归用例 `test_d7a_*`，禁止改动既有 14 条）
- 同步更新：`docs/spec/unified_spec_v1_1.md`
- 交接目录：`.ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/`

### 明确非目标（禁止触碰）
- **禁止修改其余 15 个 `src/domains/rmb_fx/` 模块**（`contracts.py`, `versioning.py`, `publish.py`, `view.py`, `fx_monthly.py`, `yield_spread.py`, `monthly.py`, `policy_events.py`, `report_snapshot.py`, `renderer.py`, `adapter_base.py`, `fx_adapter.py`, `safe_adapter.py`, `macro_adapter.py`, `__init__.py` 全部零改动）。
- 禁止修改 `tests/test_rmb_fx_spec_traceability.py` 及其他未列出的既有测试文件。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档文档、生产目录与 Docker 镜像。
- 本轮不做 13 个月全量回填与五主线快照/渲染接入（留给下一轮 **D7b**），不做外网抓取与生产调度（留给 **D8**）。

---

## 5. 验收与治理要求

1. **核心功能验收场景**：
   - `rolling_net_3m`：正常 3 月累加（含跨年 `2025-11..2026-01`、跨零正负相抵、`0.0` 无 `-0.0`）；同一 `as_of` 截面下反映历史修订且隔离晚于 `as_of` 的修订；任一月 `missing` / `withdrawn` / `suppressed` / 单边缺失均阻断不输出残缺加总；`strict=True` 抛精确 `ViewError`；同刻异载荷抛 `SAFE_AVAILABLE_AT_AMBIGUOUS`。
   - `macro_observations` 长视图：关联 `macro.series` 元数据与 `core.release` 审计字段；`query_macro_observations_as_of` 严格复现撤回不复活、同刻异载荷 Fail-Closed（绝不静默按 `release_id` 择真）、支持 1–2 月合并期区间原样保留；对输入批次目录零写改动。
   - `rmb_fx_monthly` 宽视图：连续 4 个月合成批次构建宽表（前 2 月 `rolling_3m_mn` 为 `NULL`、第 3–4 月精准产出 3 个月滚动净额）；SQL 查询核对双边人民币升贬值公式方向、CFETS 官方环比与勾稽差值、SAFE 代客/全口径/涉外三路独立列（不含“净收款减净结汇”列）、利差共同观测日与缺报价/日历未覆盖 `NULL` 披露；拒绝报告层目录与 `.staging-*` 目录。
   - D6d 收口回归：`America/New_York` 秋季回拨 `2026-11-01T01:30:00-05:00` 与 `-04:00` 均通过 `check_fx_intraday_row`、非法偏移 `-03:00` 仍被拒；`OnOffshoreSpreadStore.load` 经 monkeypatch 计数确认每个批次目录只调用 `load_batch` 1 次（不再二次读盘）。
2. **负向对照（隔离临时副本并自动清理，禁止管道掩盖 `$?`）**：
   - 对照 A（移除 `workspace_views.py` 并回退 `safe_view.py` 至 `fcd672f4`）：新视图与滚动净额 `test_d7a_*` 精准失败（`EXIT=1`，0 collection error）；
   - 对照 B（回退 `gates.py` 与 `onoffshore_adapter.py` 至 `fcd672f4`）：D6d 复审收口 `test_d7a_*` 精准失败（`EXIT=1`）；
   - 对照 C（回退 `docs/spec/unified_spec_v1_1.md` 至 `fcd672f4`）：`tests/test_rmb_fx_spec_traceability.py` 精准失败（`EXIT=1`）。
3. **规范追踪 CI 全绿**：`tests/test_rmb_fx_spec_traceability.py` 零错误通过且 `suggest_appendix_updates(...) == []`。
4. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
5. **交付与脱敏纪律**：
   - `report.md` 验收表**必须严格沿用 `plan.md` 原始 AC 编号**（不改号、不合并、不重排），CI 回填严格采用文末 append-only（不原地改写正文表格）；
   - 所有实现文件、`impl_diff` 以及本轮 `request.md` / `plan.md` / `report.md` 均须通过 `check_redaction` 零命中自检，作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。