# 人民币汇率与外汇供求月报 · 统一实施规范 v1.1

> **本文件是本项目唯一权威实施规范（SSOT）。** 此前分散存在的基础版、宏观扩展版、DuckDB 表设计草案与 v1.0 基线，均以本文件为准；旧文档与旧 DDL 仅作历史参考。
>
> 版本：`v1.1`　｜　适用范围：`src/domains/rmb_fx/`　｜　状态：Phase 1a + Phase 1b 离线开发已全部收官（D8–D10 仍未授权）
>
> 一致性约定：本文所有字段名、枚举、错码、公式、路径均以仓库源码为唯一真相，逐条出处见 **附录 A：源码事实核对表（Code Truth Traceability Matrix）**。

---

## 1. 文档定位、版本与治理边界

### 1.1 版本与替代关系

- **版本 `v1.1`**：替代此前的分散文档（基础版、宏观扩展版、DuckDB 表设计草案、v1.0 基线）。冲突处一律以本文件与源码为准。
- **唯一真相（Source of Truth）**：代码行为 > 本文件描述 > 任何历史草案。若本文件与源码不一致，以源码为准并同时修正本文件；不允许出现「文档一套、代码一套」。

### 1.2 当前阶段与授权边界

- **Phase 1a 已收官**：离线机制（契约、门禁、批次发布、只读选版、分级发刊、冻结快照、人工政策事件清单、只读离线渲染器）已由 D1–D5 逐项验收，验收基于**纯合成夹具**，2026-10 首期端到端场景亦为合成验收。
- **Phase 1a 收官 ≠ 生产授权**：下列事项**均未获授权**，须由负责人另行单独批准：
  1. 外部数据源抓取与真源解析适配器（Phase 1b）；
  2. 生产数据目录的写入与切换；
  3. Docker 镜像重建与生产镜像切换；
  4. 定时调度与任何对外发送。
- **本规范的约束力**：任何实现变更若改变门禁硬条件、数值口径、单位或哈希覆盖范围，必须先改本规范并同步代码，再经评审；不得以运行期开关绕过。

### 1.3 本轮明确不做的事

- **不迁移金额列物理类型**：v1.1 锁定 `DOUBLE`（见第 4 章），不迁移表结构与历史产物。
- 不引入第三方依赖；不改 `.github/workflows/ci.yml` 与 `requirements.txt`。

---

## 2. 数据所有权、代码路径与物理链路

### 2.1 统一代码路径

- 唯一路径前缀：**`src/domains/rmb_fx/`**。
- 历史草案中出现过的旧域目录前缀已彻底废弃；本规范全文不再使用该写法，旧 DDL 仅作历史参考。

### 2.2 三层物理分离

| 层 | 职责 | 代表模块 | 硬约束 |
|---|---|---|---|
| **Canonical 发布层** | 唯一写入方 | `contracts.py`、`gates.py`、`publish.py`、`parquet_batch.py` | 只走「暂存 → 回读校验 → 原子改名」；不读取未提交的 `.staging-*`；批次清单含 SHA-256 |
| **只读分析 / 选版层** | 只读派生 | `view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`versioning.py`、`workspace_views.py` | 严格只读已发布批次；不写 Canonical；同刻异载荷一律 Fail-Closed；`versioning.py` 为**共享选版内核（纯内存实现，不做任何持久化读写）** |
| **独立报告与离线渲染层** | 冻结与出稿 | `policy_events.py`、`report_snapshot.py`、`renderer.py` | 只消费冻结快照与冻结人工事件清单；不联网、不重选版、不写 Canonical、不修改源快照 |

**Phase 1b 离线解析适配器（纯离线，不含外网抓取）**：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`、`onoffshore_adapter.py` —— Canonical 发布前置离线解析适配器：纯离线读取本地归档文件，经既有 `gates` / `parquet_batch` 发布标准 Parquet 批次，不发起任何外网 I/O。

模块级用途与出处（20 个文件，含 Phase 1b 纯离线归档解析适配器 5 个、只读分析视图层 1 个）见附录 A「模块路径」类别。

### 2.2.1 四组落盘物理路径模板

| 对象 | 路径模板 | 出处 |
|---|---|---|
| Canonical Parquet 批次 | `{root}/{dataset}/{batch_id}/` | `parquet_batch.py:512` |
| `report.snapshot`（含 `correction_notice`） | `{out_dir}/report.snapshot/{report_kind}/{YYYY-MM}/v{N}/` | `report_snapshot.py:1310-1311` |
| `report.policy_events` | `{out_dir}/report.policy_events/{YYYY-MM}/policy_events.json` | `policy_events.py:362-364` |
| `report.render` | `{out_dir}/report.render/{report_kind}/{YYYY-MM}/v{N}/` | `renderer.py:918-921` |

- 版本目录已存在一律拒绝覆盖（报告层不可变）；暂存目录统一前缀 `.staging-`，读侧拒读该前缀。
- `workspace_views.py` 仅在内存 DuckDB 注册只读 SQL 视图（不写盘），输入只接受显式已发布 Parquet 批次目录/`BatchRef`，拒绝 `.staging-*` 与报告层目录及产物，且不扫描父目录。

### 2.3 依赖方向（禁止反向）

- 报告/渲染层可依赖只读层与契约；**只读层不得导入报告层**。
- `policy_events.py` 只依赖标准库与 `contracts.Layer`，不导入 `report_snapshot` / `duckdb` / 任何 Store。
- `renderer.py` 只做「读快照 → 出文本」，其入参白名单见第 7 章。
- `adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py` 与 `onoffshore_adapter.py` 只依赖标准库与 Canonical 发布 / 只读口径契约，不导入报告层或渲染层，不执行任何外网 I/O。
- `workspace_views.py` 属只读分析/选版层：仅依赖标准库、`duckdb` 与既有只读/契约模块（`contracts`/`parquet_batch`/`versioning`/`view`/`fx_monthly`/`safe_view`/`yield_spread`/`monthly`），禁止导入 `report_snapshot` / `renderer` / `policy_events` 或网络库，禁止调用已废弃的按发布号排序择真只读接口；仅接受显式批次目录或 `BatchRef`，不扫描父目录、不读取 `.staging-*`、不加载报告层目录与产物，对源批次目录零写入。

---

## 3. 逻辑对象与持久化契约总表

### 3.1 Canonical 7 对象

| 对象 | 列数 / 关键点 | 是否进 `REQUIRES_RELEASE` |
|---|---|---|
| `core.release` | 12 列，含 `first_seen_at`、`availability_basis`、`source_timezone`、`published_date`、`published_at` | 否 |
| `ref.trading_calendar` | 7 列：`calendar_version`、`series_id`、`calendar_date`、`expected_value`、`basis`、`coverage_start`、`coverage_end` | 否 |
| `fx.price_month_end` | 11 列，含 `instrument_kind`、`quote_direction`、`time_basis`、`official_mom_pct` | **是** |
| `safe.crossborder_monthly` | 11 列，双金额列 `income_mn` / `expenditure_mn`（原始百万单位） | **是** |
| `safe.fx_conversion_monthly` | 11 列，双金额列 `settlement_mn` / `sale_mn` | **是** |
| `macro.series` | **12 列全 `VARCHAR`** 元数据；**不在** `REQUIRES_RELEASE`（与 `ref.trading_calendar` 同类元数据批次） | **否** |
| `macro.observation` | 8 列：`series_id`、`period_start`、`period_end`、`release_id`、`status`、`source_locator`、`value`、`observation_date` | **是** |

- 行级门禁 `check_macro_series_row` 校验：必填文本非空（`series_id`、`label_zh`、`economy`、`theme`、`provider`、`definition`）+ 四个枚举合法（`frequency`、`measure`、`unit`、`seasonal_adjustment`）+ 可选文本非空串。
- **Phase 1b 扩展对象**：`fx.price_intraday`（10 列，属 `REQUIRES_RELEASE`，行级门禁 `check_fx_intraday_row`，`sampled_at_utc` 与 `quote_timestamp` 以带偏移量 ISO-8601 `VARCHAR` 落盘，不落派生价差列；由 `PHASE1B_OBJECT_LAYERS` 登记，Phase 1a `OBJECT_LAYERS` 8 项基线保持不变）。

### 3.2 报告层 3 对象

| 对象 | 形态 | 键数 / 主键 |
|---|---|---|
| `report.snapshot` | `snapshot.json`（`Layer.REPORT`） | `flash` / `official` 顶层 **16 键**；`correction_notice` **15 键**（14 公共 + `correction`，无 `base_month`/`sections`）；主键 `(report_month, report_kind, report_version)` |
| `pointer.json` | 指针与校验 | **14 键**，含 `generated_at`（快照生成墙钟，唯一存放处） |
| `report.policy_events` | 人工事件清单 | **5 键**清单（`schema_version`、`object_name`、`report_month`、`events`、`manifest_sha256`）；事件 7 字段；**绝不进入 `macro.observation` 或任何数值表** |
| `report.render` | 渲染产物 | 三文件：`report.md`、`checklist.json`（**16 键**）、`render_manifest.json`（**13 键**，含 `render_sha256`） |

- 政策事件清单 5 字段清单（`report_month`、`events`、`schema_version`、`object_name`、`manifest_sha256`）与 `PolicyEvent` 7 字段（`event_id`、`economy`、`event_type`、`announced_date`、`effective_date`、`summary`、`raw_source`）见附录 A。
- `correction_notice` 顶层 15 键 = 14 个公共键（`schema_version`、`object_name`、`report_month`、`report_kind`、`report_version`、`as_of`、`cutoff_source`、`rules_version`、`snapshot_status`、`ready_for_render`、`input_batches`、`blockers`、`advisories`、`summary`）+ `correction`；**无** `base_month` 与 `sections`。
- `sections` 在 `official` 下含 `fx` / `safe` / `yield_spread` / `macro`，可选 `policy_events`；`flash` 按分级门禁跳过 `macro` 并**拒绝**被注入 `sections.policy_events`（`SNAPSHOT_INVALID`）。
- `sections.macro` 在 D7b 可选扩展：仅当 `official` 传入非空 `macro_step_rate_series` 时出现 `"step_rates": {"series_ids": [...], "items": {...}}`（E 频两段式阶梯，状态/生效日/原始值）；仅当 `official` 且报告月为 2 月传入非空 `macro_combined_jan_feb_series` 时出现 `"jan_feb_combined"`（`period_label="1–2 月"`、`is_combined_period=True`、精确 01-01~02-28/29）。两者缺省/Flash/非 2 月绝不出现，`summary["macro"]` 仍维持单一常规序列映射，`load_report_snapshot` 对存在段落强校验（`flash` / 非 2 月 / 字段或跨组重叠异常一律 `SNAPSHOT_INVALID`）。
- 更正通告 `correction` 为 7 键：`target_report_month`、`target_report_kind`、`target_report_version`、`target_manifest_sha256`、`reason_code`、`reason_detail`、`affected_sections`；`reason_code` 取值见 `CORRECTION_REASON_CODES`。

### 3.3 枚举与常量清单

- `Layer`：`canonical`、`report`
- `AvailabilityBasis`：`verified_timestamp`、`verified_date_only`、`first_seen`
- `ObservationStatus`：`reported`、`suppressed`、`withdrawn`
- `Frequency`：`D`、`M`、`Q`、`E`
- `Measure`：`level`、`yoy_pct`、`ytd_yoy_pct`、`mom_pct`、`yield_pct`、`balance`
- `Unit`：`pct`、`index_pt`、`usd_mn`、`cny_mn`、`bp`
- `SeasonalAdjustment`：`SA`、`NSA`、`NA`、`UNKNOWN`
- `Scope`：`customer`、`bank_self`、`all`
- `QuoteDirection`：`usd_per_cny`、`cny_per_usd`
- `InstrumentKind`：`bilateral_rate`、`index_level`
- 报告层枚举：`ALLOWED_REPORT_KINDS`（`flash` / `official` / `correction_notice`）、`CORRECTION_REASON_CODES`（`DATA_WITHDRAWN` / `DATA_REVISED` / `CALENDAR_CORRECTED` / `METHODOLOGY_CORRECTED` / `ERRATA`）、`CORRECTION_AFFECTED_SECTIONS`（`fx` / `safe` / `yield_spread` / `macro` / `summary`）
- 政策事件枚举：`ALLOWED_ECONOMIES`（`CN` / `US` / `GLOBAL`）、`ALLOWED_EVENT_TYPES`（`policy_rate` / `rrr` / `fx_policy` / `fiscal` / `trade` / `forward_guidance` / `other`）

---

## 4. 物理数值类型、精度与核对口径（固化裁决）

### 4.1 物理类型：`DOUBLE`（冻结）

- 当前 Parquet / DuckDB 全链路数值列采用 **`DOUBLE`**，v1.1 **不迁移**为定点类型。
- 与 `DOUBLE` 配套的三道防线：
  1. **入库**：门禁与发布校验拒绝 `NaN` / `Inf`（`math.isfinite`）；
  2. **载荷**：`canonical_json_bytes` 拒绝非有限浮点（`allow_nan=False`），报告层对可选域清洗为 `None` 并记录阻断/披露码；
  3. **出稿**：`-0.0` 双重归零（入 `checklist.json` 前一次、Markdown 舍入后再次），严禁出现 `-0.00%` / `-0.0`。
- **若后续财务/监管对账确需金额逐位一致**：另案立项评估「金额列定点迁移」（精度、舍入规则、历史批次兼容、回放验收）。**v1.1 不迁移表结构，不改历史产物。**

### 4.2 单位与展示

- 1–2 月合并期固定声明常量为 `COMBINED_PERIOD_DISCLAIMER`（`合并累计期，不替代 2 月单月值。`），由离线渲染器第四章 4.2 仅当冻结快照含 `jan_feb_combined` 时输出。

- **入库**：金额统一**百万单位**（`cny_mn` / `usd_mn`），Canonical 只存**原始双金额列**（收入/支出、结汇/售汇），净额与变动一律**下游派生**。
- **Markdown 展示**：
  - 双边汇率点位 4 位；指数点位 2 位；百分比 2 位带显式符号；勾稽差值 4 位 `pp`；
  - 收益率 4 位 `%`；利差与变动 2 位带符号 `bp`；宏观值 2 位；
  - `CNY` 金额**亿元 + mn 双单位**（`1 亿元 = 100 mn`，千分位 2 位）；非 `CNY` 仅原币种百万单位；
  - 缺失统一渲染 `—`（U+2014），**不得**以 `0` 或 `0.00` 替代。
- **`checklist.json`**：保留 `snapshot.json` 原始有限浮点（仅 `-0.0 → 0.0`），零舍入，供机器对账。
- **FX 表格精确表头（D5 U-2 收口后）**：
  - 表 1.1 双边汇率（9 列）：`序列 | 报价方向 | 取价口径 | 基期点位 | 期末点位 | 原始报价变动率 | 人民币升贬值 | 方向 | 升贬值公式`
  - 表 1.2 汇率指数（6 列）：`序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值`
  - `取价口径` 读快照顶层 `summary["fx"][series]["time_basis"]`（由 `sections["fx"]["items"][series]["time_basis"]` 汇总而来，`report_snapshot.py:834-848`）；指数 `time_basis` 恒为 `None`，故不再设该列。
- **无墙钟约束**：`report.md` 与 `checklist.json` 不输出 `generated_at` / 渲染时刻；墙钟时刻仅 `pointer.json` 携带（`snapshot_generated_at` 由快照 `pointer.json` 传入 `checklist.json`，不写入 Markdown）。

---

## 5. 时点、选版与宏观特例规则

### 5.1 时点语义

- 三类 `availability_basis`：
  - `verified_timestamp`：`available_at` 必须等于 `published_at`（源站带时间戳）；
  - `verified_date_only`：`available_at` 必须由 `published_date + 1 天` 按 `source_timezone`（标准 IANA 时区）换算到次日零点；
  - `first_seen`：`available_at` 必须等于 `first_seen_at`（重抓不后推历史可见时间）。
- 时点单调：`available_at <= as_of <= generated_at`；无时区的 `as_of` / `generated_at` 直接拒绝。

### 5.2 选版红线

- **撤回不复活**：最新可见版本为 `withdrawn` 即整点剔除，不得回退到同生效日旧值。
- **禁止字典序择真**：历史草案中的 `ORDER BY available_at DESC, release_id DESC`（`ROW_NUMBER()` 择真）写法**已明文废弃**；现行正式链路对**同刻异载荷**一律 Fail-Closed（阻断 `AVAILABLE_AT_AMBIGUOUS`），不以 `release_id` 排序挑一个。
- 未知状态、非有限值：阻断，不补零不借值。
- **历史遗留陷阱（必须知晓）**：`src/domains/rmb_fx/view.py:286-310` 的 `ViewStore.select_as_of()` 现网代码仍保留 `ROW_NUMBER() OVER (... ORDER BY r.available_at_epoch DESC, o.release_id DESC)` 的字典序择真写法。该方法是**历史底层辅助方法，严禁正式月报 / 快照链路调用**；正式链路只走 `versioning.py` 共享选版内核与 `monthly.py` / `fx_monthly.py` / `safe_view.py` / `yield_spread.py` 的 Fail-Closed 入口（同刻异载荷 → `AVAILABLE_AT_AMBIGUOUS` / `VERSION_ORDER_UNVERIFIED`）。

### 5.3 `E` 频政策利率阶梯（两段式）

- 只取 `period_start == period_end` 的生效日节点（整月区间行与合并期行天然排除）。
- **第一段**：按生效日分组，筛 `available_at <= cutoff`，同生效日多载荷判歧义；最新版本 `withdrawn` 则整点剔除该生效日。
- **第二段**：取 `period_start`（生效日）最大的节点；`suppressed` **保留状态不回退**到更早生效日；`reported` 校验有限后返回 `effective_date`；无节点返回 `STATE_MISSING`。
- **报告层接入（D7b）**：`official` 的 `macro_step_rate_series` 逐序列调用 `get_step_rate(sid, curr_start, as_of=cutoff)`；`STATE_VALUE` 写入 `step_rates`，`missing/withdrawn/suppressed` 入宏观 `advisories` 不阻断（`suppressed` 保留生效日不回退），`AVAILABLE_AT_AMBIGUOUS` 与非有限值 `Fail-Closed` 入 `blockers` 并清洗为 `None`；`flash` 跳过且不校验。

### 5.4 1–2 月合并期

- 单月位隔离：`2 月` 单月读取**只**匹配 `[02-01, 02-28/29]`，合并期行绝不进入。
- 显式读取 `get_jan_feb_combined`：仅接受 2 月入参（否则 `INVALID_COMBINED_MONTH`），精确匹配 `[01-01, 02-28/29]`（平年/闰年自适应），四态均带 `period_label = "1–2 月"` 与 `is_combined_period = True`。
- **报告层接入（D7b）**：`official` 且 `curr_start.month == 2` 时逐序列调用 `get_jan_feb_combined(sid, curr_start, as_of=cutoff)`；非 2 月或 `flash` 安全跳过不调用、不写入、不报错（同一份配置可全年复用）；缺/撤/屏入 `advisories`，同刻歧义/非有限入 `blockers` 且值清洗为 `None`；仅在真实读取 `macro_store` 时登记其批次输入。

### 5.5 宏观展示态与上期参考

- `display_status` 五态：`reported` / `pending_release` / `withdrawn` / `suppressed` / `invalid`。
- **仅** `pending_release` 可附带 `prior_reference`（7 键：`period_month`、`value`、`release_id`、`available_at`、`is_current_month`、`excluded_from_attribution`、`label`），并强制 `is_current_month = False`、`excluded_from_attribution = True`、`label = "非本月值"`。
- `withdrawn` / `suppressed` 时 `prior_reference` **恒为 `None`**（不得用旧值掩盖撤回或屏蔽）。
- 回看遇歧义（`AVAILABLE_AT_AMBIGUOUS`）立即上抛；回看值非有限抛 `OBSERVATION_INVALID`。

---

## 6. 指标变换、方向公式与单位表

| 指标 | 主口径 | 公式 / 规则 | 备注 |
|---|---|---|---|
| 双边汇率 `fx.usd_cny`、`fx.usd_cnh` | 人民币升贬值 `rmb_appreciation_pct` | `cny_per_usd`：`base / current - 1`；`usd_per_cny`：`current / base - 1`（乘 100 得 `%`） | `current == 0` 且为 `cny_per_usd` → `CURRENT_VALUE_ZERO` 阻断；`base == 0` 全类型阻断；`self_mom_pct` 保留为**原始报价变动率**兼容字段 |
| 人民币汇率指数 `cfets.rmb_index` | 官方公告环比 `official_mom_pct` | `rmb_appreciation_pct = None`，**不得**标成双边人民币升幅 | `self_mom_pct` 为点位重算值；`mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` 仅留痕，**不设**未经验证的硬阈值 |
| SAFE 涉外收付款 | 净收款 | `净收款 = 收入 − 支出` | 跨零用**金额变动** `net_change_mn`，不用百分比 |
| SAFE 结售汇 | 净结汇 | `净结汇 = 结汇 − 售汇`；代客（`scope="customer"`）为主体，全口径与银行自身仅作对照 | 合规声明：涉外收付款含人民币，**不得**用净收款减净结汇估算未结汇资金 |
| 中美 10Y 利差 | 共同观测日利差 | `spread_bp = (CN − US) × 100`（`bp`） | **不跨日拼值**；基期缺报价时保留当期已成立利差，仅变动标 `blocked` |
| 同比类宏观变动 | 百分点变化 | `pp_change = current − base`（`unit = "pp"`） | 缺省 `as_of` 两期同截面；平盘归一 `0.0`（无 `-0.0`） |
| 政策利率（`E` 频） | 月末适用利率 | 两段式选版（见 §5.3） | `suppressed` 不回退、`withdrawn` 整点剔除 |
| 1–2 月合并期 | 合并口径 | 见 §5.4 | 与 2 月单月严格隔离 |

补充：

- `SafeStore.rolling_net_3m`（只读派生）：连续三个月窗口 `[M-2, M-1, M]` 在同一 `as_of` 截面下取值，任一月 `missing`/`withdrawn`/`suppressed`/单边缺失即 `rolling_status="blocked"` 并置空滚动合计与均值（绝不拼凑 1–2 月残缺加总）；`workspace_views.py` 的 `rmb_fx_monthly` 宽视图严格分离代客结售汇 / 全口径结售汇 / 代客涉外收付款三路列，不含「净收款减净结汇」列，并在 `yield_status="omitted"` / `safe_status="omitted"` 时对应列全为 `NULL`。

- **溯源两档**：`verifiable_source`（`verified_timestamp` / `verified_date_only`，来源 URL 非占位、`raw_uri` 非 fixture、`raw_sha256` 非空、日历口径写明真实出处）与 `synthetic_fixture`（占位来源 / 通用日历口径 / `file://fixture/`）。渲染时**两栏严格分列**，含合成条目时顶部必须保留警示。
- **勾稽差值方向**：`self - official`；正负号原样保留，不取绝对值。

---

## 7. 固定 `v1` 分级发布门禁机器契约表（`RELEASE_GATE_TABLE_V1`）

**硬约束**：门禁表写死为 `MappingProxyType` 常量，**不得**引入可在不同运行间改变发刊硬条件的动态开关。

| `report_kind` | 必选域（缺/阻断 → 整份 `blocked`） | 可选域（缺失仅披露） | 特殊约束 |
|---|---|---|---|
| **`flash`** | `fx` | 无（`safe` / `yield_spread` / `macro` 一律 `skipped`） | 与正式版独立目录、独立版本；`policy_events` 与 `macro` 均跳过；`sections.policy_events` 被注入即 `SNAPSHOT_INVALID` |
| **`official`** | `fx` + `safe`（且 `safe` 必须含 `CONVERSION / scope="customer"` 代客结售汇） | `yield_spread`、`macro` | 未解决版本冲突（`AVAILABLE_AT_AMBIGUOUS` 等）与非有限数据损坏仍阻断；缺数/未公布/日历未覆盖/撤回/屏蔽入 `advisories` 不阻断 |
| **`correction_notice`** | 目标已冻结快照引用 + `reason_code` + `reason_detail` + `affected_sections` | — | 独立不可变目录；**绝不**修改/覆盖原快照；`allow_build_snapshot = False`（只能经 `build_correction_notice` 构建）；渲染不得伪造 1–4 节数据表 |

归属判定：`classify_domain_issue(report_kind, section, code)` → `blocker` / `advisory`；未列入 `advisories` 白名单的异常码一律 Fail-Closed 归 `blockers`。
- `build_report_snapshot` 新增两个默认为 `()` 的可选关键字参数 `macro_step_rate_series` 与 `macro_combined_jan_feb_series`：仅在 `official` 启用，序列名须为非空字符串且组内去重保序，三组宏观配置（常规/阶梯/合并期）跨组任何交集、以及非空特例参数缺 `macro_store` 均以 `SPEC_INVALID` 早失败；`flash` 完全不校验不读取。`report_snapshot.py` 错码维持 37 个、`RELEASE_GATE_TABLE_V1` 逐字不变、默认空参数下 16 键/14 键/4 键与字节哈希同基线。

报告层附加约束：

- `build_report_snapshot(..., policy_events=None)` 默认路径与不传时**逐字节一致**；`official` 内嵌 `sections.policy_events`，不改变顶层 16 键与 `summary` 4 键。
- 上游批次复验 `verify_snapshot_inputs`：逐条核对 `inputs`（`dataset/batch_id@manifest_sha256`）与磁盘批次清单哈希。
- 渲染器 `render_report` 入参白名单只有 `LoadedSnapshot | str | Path`；拒绝任何 Store、`MonthlyReport`、`BuiltSnapshot`、`dict`（`RENDER_INVALID_INPUT`）；快照非 `ready` 或 `ready_for_render` 为假一律 `RENDER_BLOCKED_SNAPSHOT` 拒出稿。
- 渲染产物 `verify_rendered_report` 校验：三文件哈希、`render_sha256`（12 键核心清单）、`checklist` 与 `render_manifest` 的 9 项元信息自洽（含 `policy_events_sha256`）、可选源快照联检（含 `snapshot_generated_at`）；拒读 `.staging-*`、拒符号链接外逃。

---

## 8. v1.0 → v1.1 冲突裁决记录（S-1 ~ S-7）与里程碑边界

### 8.1 七项历史冲突的唯一裁决

| 编号 | 冲突点 | 裁决 | 依据 |
|---|---|---|---|
| **S-1** | `macro.series` 的枚举取值范围与列形态 | 12 列**全 `VARCHAR`** 元数据；`frequency ∈ {D, M, Q, E}`、`measure` 含 `ytd_yoy_pct`/`balance`、`unit` 含 `bp`、`seasonal_adjustment ∈ {SA, NSA, NA, UNKNOWN}`；**不进** `REQUIRES_RELEASE` | 见附录 A 的 `MacroSeries` 与 `SCHEMAS["macro.series"]["v1"]` |
| **S-2** | `report.snapshot` 的主键与层归属 | 主键 `(report_month, report_kind, report_version)`，`layer = Layer.REPORT`；目录 `report.snapshot/{report_kind}/{YYYY-MM}/v{N}` | 附录 A `ReportSnapshot` / `Layer` |
| **S-3** | `core.release` 是否含 `first_seen_at` | **含**；`first_seen` 的 `available_at` 必须等于 `first_seen_at`（重抓不后推可见时间） | 附录 A `Release` 字段与 `gates.py` 时点门禁 |
| **S-4** | 历史 DDL 用 `ROW_NUMBER()` 按 `available_at DESC, release_id DESC` 静默择真 | **已废弃**；正式链路同刻异载荷一律 Fail-Closed 阻断（`AVAILABLE_AT_AMBIGUOUS` / `VERSION_ORDER_UNVERIFIED`），不以 ID 字典序选真。现存 `view.py:286-310` 的 `ViewStore.select_as_of()` 为历史底层辅助方法，见 §5.2 与附录 A 对应行 | 附录 A 错码 `AVAILABLE_AT_AMBIGUOUS`（`monthly.py`）、`VERSION_ORDER_UNVERIFIED`（`versioning.py`）与 `ViewStore.select_as_of`（`view.py:286-310`） |
| **S-5** | SAFE 双金额列与宏观拆表 | SAFE 两个对象各自只存**原始双金额列**，净额/变动下游派生；宏观拆为 `macro.series`（元数据）+ `macro.observation`（数值）两对象 | 附录 A 两个 SAFE 对象与 `SCHEMAS` |
| **S-6** | CFETS 环比以哪一列为正文主口径 | 正文主口径为 `official_mom_pct`；点位重算 `self_mom_pct` 与勾稽差值仅留痕，**不**标为双边人民币升幅、**不**设硬阈值 | 附录 A `FORMULA_*` 与 `mom_reconciliation_diff_pp` |
| **S-7** | 代码路径前缀与数值物理类型 | 路径统一 `src/domains/rmb_fx/`；数值列锁定 `DOUBLE`（不迁移） | 附录 A「模块路径」类别全表 |

### 8.2 Phase 1a 交付验收清单（D1–D5，离线）

| 任务 | 交付 | 验收要点 |
|---|---|---|
| D1 | 双边人民币升幅 `rmb_appreciation_pct` 与 `rmb_appreciation_formula`、CFETS 勾稽差值留痕 | 方向正确、`mom_reconciliation_diff_pp = self - official`、零值阻断 |
| D2 | 固定 `v1` 分级门禁表、`flash`/`official`/`correction_notice` 三档、SAFE 补齐代客结售汇、`verify_snapshot_inputs` | 门禁表不可变；`official` 必须含代客口径；更正通告不可变 |
| D3 | 参数化 `E` 频阶梯选版、1–2 月合并期、`pp_change`、`display_status` + `prior_reference`、`macro.series` 契约 | 选版两段式；合并期不串月；仅 `pending_release` 带上期参考 |
| D4 | `policy_events.py`、`renderer.py`、2026-10 端到端合成验收 | 只读、离线、逐字节确定、防篡改；三档渲染 |
| D5 | 渲染层 4 项收口（U-1..U-4）、S-4 补测、本规范 v1.1 | 正常 `official` 不再多印空状态块；`time_basis` 回到双边表；外传政策事件统计闭合；`verify` 覆盖 `snapshot_generated_at` |

### 8.3 Phase 1b 后续边界（均未授权、待单独立项）

1. **真源解析适配器**：外部来源抓取、清洗与入库（含重试、抓取留痕、`raw_sha256` 校验）；
2. **同刻在岸 / 离岸价差**：路透/CFETS 口径下的同刻采样与价差派生；
3. **13 个月回填与总分勾稽**：历史月份回填、分项与总量勾稽；
4. **只读 DuckDB 视图**：与外部工作区的只读对接（不写 Canonical）；
5. **生产运维审批**：生产目录、镜像、定时调度与对外发送。

### 8.3.1 Phase 1b 离线解析适配器进展（Task D6a–D6d，纯离线）

- D6a 已落地 `adapter_base.py`（`read_raw_artifact`、`build_release_from_artifact`、`compute_content_signature`、`dedup_decision`）与 `fx_adapter.py`（`parse_cfets_index_announcement`、`parse_fx_bilateral_archive`、`parse_trading_calendar_archive`、`publish_fx_archive_batches`），均为纯离线归档解析（无外网抓取、无第三方依赖、经既有 `gates` / `parquet_batch` 校验发布）。
- D6b 已落地 `safe_adapter.py`（`safe_amount_to_mn`、`parse_safe_crossborder_archive`、`parse_safe_conversion_archive`、`check_safe_subitem_reconciliation`、`check_safe_scope_reconciliation`、`publish_safe_archive_batches`）与 `adapter_base.py` 新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH`：SAFE 涉外收付款 / 银行结售汇纯离线归档解析、受控单位换算、分项总分与三口径硬勾稽及标准 Parquet 批次发布。
- D6c 已落地 `macro_adapter.py`（`parse_macro_series_archive`、`parse_macro_observation_archive`、`parse_yield_daily_archive`、`parse_yield_calendar_archive`、`publish_macro_archive_batches`），复用 `adapter_base.py` 既有 14 个受控错码：宏观序列元数据 / 宏观观测（M/Q/E/D 与 1–2 月合并期）/ 中美 10Y 日频收益率（严格三等式、仅接受 pct 恒等别名、不静默换算）与债市交易日历纯离线归档解析及标准 Parquet 批次发布。
- D6d 已落地 `onoffshore_adapter.py`（`parse_onoffshore_quote_archive`、`compute_onoffshore_spread`、`publish_onoffshore_archive_batches`、`OnOffshoreSpreadStore`、`OnOffshoreSpreadStore.spread_at`、`OnOffshoreSpreadStore.spreads_in_window`）与 `fx.price_intraday` 新 Canonical 对象（`FxPriceIntraday`，10 字段/10 列，`PHASE1B_OBJECT_LAYERS` 登记，`OBJECT_LAYERS`/`CANONICAL_OBJECTS` Phase 1a 基线不变）：复用 `adapter_base.py` 既有 14 个受控错码、零新增错码；只落单侧原始报价、不落派生价差列；同刻语义为显式偏移 `quote_timestamp` 与 IANA `quote_timezone` 偏移一致并归一 UTC `sampled_at_utc`；只读价差固定 `usd_cnh - usd_cny`（`pips`，1 pip = 0.0001，不做百分比），两侧 `sampled_at_utc` 严格相等、同 `available_at` 异载荷 Fail-Closed、撤回/屏蔽不复活；`RELEASE_GATE_TABLE_V1` 保持冻结不变，不接入报告层。
- 仍**未授权**：外网抓取 / 重试 / 调度、生产目录写入、镜像构建与定时任务。

### 8.3.2 Phase 1b 只读 DuckDB 分析视图与 SAFE 滚动三个月净额进展（Task D7a，纯离线）

- D7a 已落地 `SafeStore.rolling_net_3m`（`safe_view.py`，复用既有 `CODE_SAFE_OBSERVATION_*` / `CODE_SAFE_PAIR_INCOMPLETE`，`safe_view.py` 错码维持 15 个）：统一 `as_of` 截面的连续 3 个月滚动净额与均值，跨年自然月窗口，任一月非 `ok` 即阻断且不输出 1–2 月残缺加总。
- D7a 已落地只读分析视图层 `workspace_views.py`（`WorkspaceViews`、`VIEW_MACRO_OBSERVATIONS="macro_observations"`、`VIEW_RMB_FX_MONTHLY="rmb_fx_monthly"`、`MACRO_OBSERVATIONS_COLUMNS` 26 列、`RMB_FX_MONTHLY_COLUMNS` 31 列、`build_macro_observations`、`query_macro_observations_as_of`、`build_rmb_fx_monthly`）：复用 `ViewError` 并定义 11 个 `CODE_WORKSPACE_*` 顶层常量；`query_macro_observations_as_of` 调用共享内核 `versioning.select_as_of`（同刻异载荷抛 `VERSION_ORDER_UNVERIFIED`、`withdrawn` 保留 `value=None` 绝不复活旧值）；宽视图每月独立或统一 `as_of` 截面求值（默认无前视），`yield_batches=None` 时 `yield_status="omitted"`、`safe_batches=None` 时 `safe_status="omitted"`，不设「净收款减净结汇」列；拒绝 `.staging-*`、报告层目录/产物与父目录自动发现，对源批次零写入。
- D7a 完成 D6d 复审 3 条 Suggestion 收口：`gates.py` DST 回拨换取价偏移判定（`astimezone(tz)`）、`onoffshore_adapter.py` `OnOffshoreSpreadStore.load` 单次 `load_batch` 读取并原子替换状态与 `registry`、`parquet_batch.py` `REQUIRES_RELEASE` 注释同步为「五类」。
- D7b 已完成 **Phase 1b 离线开发全部收官**：`build_report_snapshot` / `renderer.py` 可选接入 E 频阶梯与 1–2 月合并期（默认不启用时逐字节零回归；第四章 4.2 条件渲染「政策利率阶梯（E 频，按生效日）」与「1–2 月合并累计指标」并保留 `checklist["metrics"]` 精确原始值；`correction_notice` 仍不含 1–4 节数据表），`tests/test_rmb_fx_13m_replay.py` 经真实 D6a–D6c 适配器完成 2025-10..2026-10 连续 13 个月回填与五主线总验收。
- 阶段闭环口径：**D6a–D6d（解析适配器）+ D7a–D7b（只读视图/报告层特例/13 月回填总验收）= Phase 1b 离线开发全部完成**。
- Phase 1b 历史基线未授权：D8 真实原件实盘校准、D9 外网采集与生产落地、D10 定时调度与生产目录/镜像变更；D8/D8b-1 已按用户授权推进，D9/D10 仍须另行立项。
- Task D8 真实原件校准已由 PR #23 合并；Task D8b-1 按用户明确授权新增白名单官网只读下载器（`scripts/rmb_fx_official_fetch.py`），仅对 `home.treasury.gov` 与 `www.chinamoney.com.cn` 执行只读 HTTP GET，产物落仓外目录；新增 US Treasury 宽表 10Y CSV 解析与 CFETS 官方历史 JSON 最小字段映射，仍不构成 D9 生产采集或 D10 定时调度授权；Task D8b-2 已扩展 `www.safe.gov.cn` 白名单并新增标准库零依赖 `.xlsx` 解析与受控校准路由；Task D8b-3 已新增 `fred.stlouisfed.org` 与 `yield.chinabond.com.cn` 白名单及 FRED/LPR 宏观解析与实盘回放，仍不构成 D9/D10 授权。 Task D9 已新增离线一键月报编排器 `scripts/rmb_fx_build_monthly_report.py`（仓外归档只读校验、批次发布、快照冻结与渲染验真；不写入生产目录/不改镜像或定时任务）；Task D9b 已补齐双边汇率、10Y 利差、政策事件与多序列日历插槽接线（仍仅仓外离线试刊，不构成 D10 授权）；Task D10 已新增幂等调度运行器、脱敏 systemd 模板与生产部署手册（仅代码与模板交付，未触碰生产目录或启用定时任务）；Task D11 已新增 SAFE 涉外收付款 .xls 与中债 10Y HTML 自动解析及调度默认目标接线（仍仅仓外试刊，不触碰生产）。 Task D12 已授权 markets.newyorkfed.org 只读入口并新增 NYFed EFFR JSON 解析（nyfed_fed_upper 替换调度默认目标，仍保留 fred_fed_upper 兼容）。

---

## 附录 A：源码事实核对表（Code Truth Traceability Matrix）

> 生成方式：按 AST 与正则从 `src/domains/rmb_fx/` 逐文件提取（模块、dataclass 字段、枚举、错码常量、公式与门禁入口），行号为生成时点实测值。**任何字段/枚举/错码/公式改动后必须重新生成并复核本表。**

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处（file:line） |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/__init__.py` | 聚合导出公开符号（纯 re-export，无业务逻辑） | `src/domains/rmb_fx/__init__.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/contracts.py` | Canonical / 报告层冻结数据契约与枚举定义 | `src/domains/rmb_fx/contracts.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/fx_monthly.py` | FX 月末值选版、人民币升贬值口径与勾稽差值、溯源分类 | `src/domains/rmb_fx/fx_monthly.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/gates.py` | 行级门禁：字段、枚举、时点与金额列校验 | `src/domains/rmb_fx/gates.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/monthly.py` | 宏观月度取值：状态机、E 频阶梯选版、1–2 月合并期、pp 变动、上期参考 | `src/domains/rmb_fx/monthly.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/parquet_batch.py` | Parquet 批次的 SCHEMAS / 写入 / 读取与列契约校验 | `src/domains/rmb_fx/parquet_batch.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/policy_events.py` | 报告层人工政策事件清单（只读契约 + 确定性哈希 + 原子落盘/回放） | `src/domains/rmb_fx/policy_events.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/publish.py` | Canonical 批次发布入口（暂存→回读→原子落盘，含行级门禁串联） | `src/domains/rmb_fx/publish.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/renderer.py` | 只读离线渲染器：三档月报 Markdown / checklist 与防篡改校验 | `src/domains/rmb_fx/renderer.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/report_snapshot.py` | report.snapshot 四域总装、分级发布门禁、冻结落盘与离线回放 | `src/domains/rmb_fx/report_snapshot.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/safe_view.py` | SAFE 涉外收付款与结售汇选版、净额与金额变动派生 | `src/domains/rmb_fx/safe_view.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/versioning.py` | 共享选版内核：纯内存实现，不做任何持久化读写 | `src/domains/rmb_fx/versioning.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/view.py` | 只读分析视图 ViewStore（已发布批次 → 内存 DuckDB） | `src/domains/rmb_fx/view.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/yield_spread.py` | 中美 10Y 利差：仅共同观测日计算与较基期变动 | `src/domains/rmb_fx/yield_spread.py:1` |
| 枚举与常量 | §3 | `Layer` | `canonical` / `report` | `src/domains/rmb_fx/contracts.py:23` |
| 枚举与常量 | §3 | `AvailabilityBasis` | `verified_timestamp` / `verified_date_only` / `first_seen` | `src/domains/rmb_fx/contracts.py:30` |
| 枚举与常量 | §3 | `ObservationStatus` | `reported` / `suppressed` / `withdrawn` | `src/domains/rmb_fx/contracts.py:38` |
| 枚举与常量 | §3 | `Frequency` | `D` / `M` / `Q` / `E` | `src/domains/rmb_fx/contracts.py:44` |
| 枚举与常量 | §3 | `Measure` | `level` / `yoy_pct` / `ytd_yoy_pct` / `mom_pct` / `yield_pct` / `balance` | `src/domains/rmb_fx/contracts.py:53` |
| 枚举与常量 | §3 | `Unit` | `pct` / `index_pt` / `usd_mn` / `cny_mn` / `bp` | `src/domains/rmb_fx/contracts.py:64` |
| 枚举与常量 | §3 | `SeasonalAdjustment` | `SA` / `NSA` / `NA` / `UNKNOWN` | `src/domains/rmb_fx/contracts.py:74` |
| 枚举与常量 | §3 | `Scope` | `customer` / `bank_self` / `all` | `src/domains/rmb_fx/contracts.py:81` |
| 枚举与常量 | §3 | `QuoteDirection` | `usd_per_cny` / `cny_per_usd` | `src/domains/rmb_fx/contracts.py:89` |
| 枚举与常量 | §3 | `InstrumentKind` | `bilateral_rate` / `index_level` | `src/domains/rmb_fx/contracts.py:96` |
| 对象与字段 | §3 | `Release`（12 字段） | `release_id`、`source_url`、`source_vintage`、`source_timezone`、`availability_basis`、`available_at`、`fetched_at`、`raw_uri`、`raw_sha256`、`published_date`、`published_at`、`first_seen_at` | `src/domains/rmb_fx/contracts.py:111-126` |
| 对象与字段 | §3 | `TradingCalendarEntry`（7 字段） | `calendar_version`、`series_id`、`calendar_date`、`expected_value`、`basis`、`coverage_start`、`coverage_end` | `src/domains/rmb_fx/contracts.py:148-157` |
| 对象与字段 | §3 | `FxPriceMonthEnd`（11 字段） | `series_id`、`report_month`、`release_id`、`instrument_kind`、`observed_date`、`value`、`status`、`source_locator`、`quote_direction`、`time_basis`、`official_mom_pct` | `src/domains/rmb_fx/contracts.py:173-192` |
| 对象与字段 | §3 | `SafeCrossborderMonthly`（11 字段） | `period_month`、`item`、`currency`、`scope`、`release_id`、`income_mn`、`expenditure_mn`、`status`、`source_locator`、`original_unit`、`conversion_basis` | `src/domains/rmb_fx/contracts.py:216-229` |
| 对象与字段 | §3 | `SafeFxConversionMonthly`（11 字段） | `period_month`、`item`、`scope`、`currency`、`release_id`、`settlement_mn`、`sale_mn`、`status`、`source_locator`、`original_unit`、`conversion_basis` | `src/domains/rmb_fx/contracts.py:257-270` |
| 对象与字段 | §3 | `MacroSeries`（12 字段） | `series_id`、`label_zh`、`economy`、`theme`、`frequency`、`measure`、`unit`、`seasonal_adjustment`、`provider`、`definition`、`tenor`、`source_series_code` | `src/domains/rmb_fx/contracts.py:297-311` |
| 对象与字段 | §3 | `MacroObservation`（8 字段） | `series_id`、`period_start`、`period_end`、`release_id`、`status`、`source_locator`、`value`、`observation_date` | `src/domains/rmb_fx/contracts.py:335-345` |
| 对象与字段 | §3 | `ReportSnapshot`（9 字段） | `report_month`、`report_kind`、`report_version`、`as_of`、`generated_at`、`rules_version`、`manifest_uri`、`manifest_sha256`、`inputs` | `src/domains/rmb_fx/contracts.py:366-377` |
| 对象与字段 | §3 | `SCHEMAS["core.release"]["v1"]`（12 列） | `release_id`:VARCHAR、`source_url`:VARCHAR、`source_vintage`:VARCHAR、`source_timezone`:VARCHAR、`availability_basis`:VARCHAR、`available_at`:VARCHAR、`fetched_at`:VARCHAR、`raw_uri`:VARCHAR、`raw_sha256`:VARCHAR、`published_date`:DATE、`published_at`:VARCHAR、`first_seen_at`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:57-75` |
| 对象与字段 | §3 | `SCHEMAS["macro.observation"]["v1"]`（8 列） | `series_id`:VARCHAR、`period_start`:DATE、`period_end`:DATE、`release_id`:VARCHAR、`status`:VARCHAR、`source_locator`:VARCHAR、`value`:DOUBLE、`observation_date`:DATE | `src/domains/rmb_fx/parquet_batch.py:76-87` |
| 对象与字段 | §3 | `SCHEMAS["safe.crossborder_monthly"]["v1"]`（11 列） | `period_month`:DATE、`item`:VARCHAR、`currency`:VARCHAR、`scope`:VARCHAR、`release_id`:VARCHAR、`income_mn`:DOUBLE、`expenditure_mn`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`original_unit`:VARCHAR、`conversion_basis`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:88-102` |
| 对象与字段 | §3 | `SCHEMAS["safe.fx_conversion_monthly"]["v1"]`（11 列） | `period_month`:DATE、`item`:VARCHAR、`scope`:VARCHAR、`currency`:VARCHAR、`release_id`:VARCHAR、`settlement_mn`:DOUBLE、`sale_mn`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`original_unit`:VARCHAR、`conversion_basis`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:103-117` |
| 对象与字段 | §3 | `SCHEMAS["fx.price_month_end"]["v1"]`（11 列） | `series_id`:VARCHAR、`report_month`:DATE、`release_id`:VARCHAR、`instrument_kind`:VARCHAR、`observed_date`:DATE、`value`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`quote_direction`:VARCHAR、`time_basis`:VARCHAR、`official_mom_pct`:DOUBLE | `src/domains/rmb_fx/parquet_batch.py:118-132` |
| 对象与字段 | §3 | `SCHEMAS["macro.series"]["v1"]`（12 列） | `series_id`:VARCHAR、`label_zh`:VARCHAR、`economy`:VARCHAR、`theme`:VARCHAR、`frequency`:VARCHAR、`measure`:VARCHAR、`unit`:VARCHAR、`seasonal_adjustment`:VARCHAR、`provider`:VARCHAR、`definition`:VARCHAR、`tenor`:VARCHAR、`source_series_code`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:133-148` |
| 对象与字段 | §3 | `SCHEMAS["ref.trading_calendar"]["v1"]`（7 列） | `calendar_version`:VARCHAR、`series_id`:VARCHAR、`calendar_date`:DATE、`expected_value`:BOOLEAN、`basis`:VARCHAR、`coverage_start`:DATE、`coverage_end`:DATE | `src/domains/rmb_fx/parquet_batch.py:149-159` |
| 对象与字段 | §3 | `REQUIRES_RELEASE` | `macro.observation`、`safe.fx_conversion_monthly`、`safe.crossborder_monthly`、`fx.price_month_end`、`fx.price_intraday`（**不含** `macro.series` 与 `ref.trading_calendar`） | `src/domains/rmb_fx/parquet_batch.py:194-202` |
| 对象与字段 | §3 | `checklist.json`（16 键） | `schema_version`、`object_name`、`report_month`、`report_kind`、`report_version`、`as_of`、`snapshot_generated_at`、`rules_version`、`snapshot_manifest_sha256`、`policy_events_sha256`、`markdown_sha256`、`snapshot_status`、`advisories`、`inputs`、`metrics`、`disclaimer` | `src/domains/rmb_fx/renderer.py:842-859` |
| 对象与字段 | §3 | `render_manifest.json`（13 键） | `schema_version`、`object_name`、`report_month`、`report_kind`、`report_version`、`as_of`、`snapshot_generated_at`、`rules_version`、`snapshot_manifest_sha256`、`policy_events_sha256`、`markdown_sha256`、`checklist_sha256`、`render_sha256` | `src/domains/rmb_fx/renderer.py:74-79` |
| 枚举与常量 | §3 | `ALLOWED_REPORT_KINDS` | `flash`、`official`、`correction_notice` | `src/domains/rmb_fx/report_snapshot.py:111` |
| 枚举与常量 | §3 | `CORRECTION_REASON_CODES` | `DATA_WITHDRAWN`、`DATA_REVISED`、`CALENDAR_CORRECTED`、`METHODOLOGY_CORRECTED`、`ERRATA` | `src/domains/rmb_fx/report_snapshot.py:129-135` |
| 枚举与常量 | §3 | `CORRECTION_AFFECTED_SECTIONS` | 更正通告允许声明的受影响章节元组 | `src/domains/rmb_fx/report_snapshot.py:137-143` |
| 枚举与常量 | §3 | `ALLOWED_ECONOMIES` | `CN`、`US`、`GLOBAL` | `src/domains/rmb_fx/policy_events.py:27` |
| 枚举与常量 | §3 | `ALLOWED_EVENT_TYPES` | `policy_rate`、`rrr`、`fx_policy`、`fiscal`、`trade`、`forward_guidance`、`other` | `src/domains/rmb_fx/policy_events.py:28` |
| 枚举与常量 | §3 | `RELEASE_GATE_TABLE_V1` | 固定 v1 分级发布门禁表（`flash` / `official` / `correction_notice`） | `src/domains/rmb_fx/report_snapshot.py:174` |
| 枚举与常量 | §3 | `DEFAULT_SAFE_SPECS` | 三条核心 SAFE 规格：代客结售汇 / 全口径结售汇 / 代客涉外收付款 | `src/domains/rmb_fx/report_snapshot.py:231` |
| 枚举与常量 | §3 | `DEFAULT_FX_SERIES` | FX 三序列：`fx.usd_cny`、`fx.usd_cnh`、`cfets.rmb_index` | `src/domains/rmb_fx/report_snapshot.py:58` |
| 枚举与常量 | §3 | `_PLACEHOLDER_MARKERS` | 溯源分类的占位标记集合 | `src/domains/rmb_fx/fx_monthly.py:50` |
| 枚举与常量 | §3 | `_GENERIC_CAL_BASIS` | 被视为合成夹具的通用日历口径集合 | `src/domains/rmb_fx/fx_monthly.py:51` |
| 枚举与常量 | §3 | `COMBINED_PERIOD_LABEL` | `1–2 月`（U+2013 短破折号） | `src/domains/rmb_fx/monthly.py:32` |
| 枚举与常量 | §3 | `UNIT_PP` | `pp` | `src/domains/rmb_fx/monthly.py:34` |
| 枚举与常量 | §3 | `PRIOR_REFERENCE_LABEL` | `非本月值` | `src/domains/rmb_fx/monthly.py:43` |
| 枚举与常量 | §3 | `POLICY_EVENTS_OBJECT` | `report.policy_events` | `src/domains/rmb_fx/policy_events.py:22` |
| 枚举与常量 | §3 | `RENDER_OBJECT` | `report.render` | `src/domains/rmb_fx/renderer.py:43` |
| 枚举与常量 | §3 | `STAGING_PREFIX` | `.staging-` | `src/domains/rmb_fx/renderer.py:48` |
| 错码 | §7 | `CODE_CALENDAR_UNCOVERED` | `CALENDAR_UNCOVERED` | `src/domains/rmb_fx/fx_monthly.py:35` |
| 错码 | §7 | `CODE_OBSERVATION_MISSING` | `OBSERVATION_MISSING` | `src/domains/rmb_fx/fx_monthly.py:36` |
| 错码 | §7 | `CODE_FX_BASIS_MISMATCH` | `FX_BASIS_MISMATCH` | `src/domains/rmb_fx/fx_monthly.py:37` |
| 错码 | §7 | `CODE_BASE_OBSERVATION_MISSING` | `BASE_OBSERVATION_MISSING` | `src/domains/rmb_fx/fx_monthly.py:38` |
| 错码 | §7 | `CODE_OBSERVATION_WITHDRAWN` | `OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/fx_monthly.py:39` |
| 错码 | §7 | `CODE_OBSERVATION_SUPPRESSED` | `OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/fx_monthly.py:40` |
| 错码 | §7 | `CODE_BASE_VALUE_ZERO` | `BASE_VALUE_ZERO` | `src/domains/rmb_fx/fx_monthly.py:41` |
| 错码 | §7 | `CODE_CURRENT_VALUE_ZERO` | `CURRENT_VALUE_ZERO` | `src/domains/rmb_fx/fx_monthly.py:42` |
| 错码 | §7 | `CODE_FLASH_BLOCKED` | `FLASH_BLOCKED` | `src/domains/rmb_fx/fx_monthly.py:47` |
| 错码 | §7 | `CODE_BASE_MONTH_INVALID` | `BASE_MONTH_INVALID` | `src/domains/rmb_fx/fx_monthly.py:48` |
| 错码 | §7 | `CODE_POLICY_EVENTS_INVALID` | `POLICY_EVENTS_INVALID` | `src/domains/rmb_fx/policy_events.py:38` |
| 错码 | §7 | `CODE_POLICY_EVENTS_MONTH_INVALID` | `POLICY_EVENTS_MONTH_INVALID` | `src/domains/rmb_fx/policy_events.py:39` |
| 错码 | §7 | `CODE_POLICY_EVENT_FIELD_INVALID` | `POLICY_EVENT_FIELD_INVALID` | `src/domains/rmb_fx/policy_events.py:40` |
| 错码 | §7 | `CODE_POLICY_EVENT_ENUM_INVALID` | `POLICY_EVENT_ENUM_INVALID` | `src/domains/rmb_fx/policy_events.py:41` |
| 错码 | §7 | `CODE_POLICY_EVENT_DATE_INVALID` | `POLICY_EVENT_DATE_INVALID` | `src/domains/rmb_fx/policy_events.py:42` |
| 错码 | §7 | `CODE_POLICY_EVENT_DUPLICATE_ID` | `POLICY_EVENT_DUPLICATE_ID` | `src/domains/rmb_fx/policy_events.py:43` |
| 错码 | §7 | `CODE_POLICY_EVENTS_ALREADY_EXISTS` | `POLICY_EVENTS_ALREADY_EXISTS` | `src/domains/rmb_fx/policy_events.py:44` |
| 错码 | §7 | `CODE_POLICY_EVENTS_NOT_COMMITTED` | `POLICY_EVENTS_NOT_COMMITTED` | `src/domains/rmb_fx/policy_events.py:45` |
| 错码 | §7 | `CODE_SYMLINK_ESCAPE` | `SYMLINK_ESCAPE` | `src/domains/rmb_fx/policy_events.py:46` |
| 错码 | §7 | `CODE_POLICY_EVENTS_FILE_MISSING` | `POLICY_EVENTS_FILE_MISSING` | `src/domains/rmb_fx/policy_events.py:47` |
| 错码 | §7 | `CODE_POLICY_EVENTS_HASH_MISMATCH` | `POLICY_EVENTS_HASH_MISMATCH` | `src/domains/rmb_fx/policy_events.py:48` |
| 错码 | §7 | `CODE_RENDER_INVALID_INPUT` | `RENDER_INVALID_INPUT` | `src/domains/rmb_fx/renderer.py:60` |
| 错码 | §7 | `CODE_RENDER_BLOCKED_SNAPSHOT` | `RENDER_BLOCKED_SNAPSHOT` | `src/domains/rmb_fx/renderer.py:61` |
| 错码 | §7 | `CODE_RENDER_SNAPSHOT_LOAD_FAILED` | `RENDER_SNAPSHOT_LOAD_FAILED` | `src/domains/rmb_fx/renderer.py:62` |
| 错码 | §7 | `CODE_POLICY_EVENTS_INVALID` | `POLICY_EVENTS_INVALID` | `src/domains/rmb_fx/renderer.py:63` |
| 错码 | §7 | `CODE_POLICY_EVENTS_MONTH_MISMATCH` | `POLICY_EVENTS_MONTH_MISMATCH` | `src/domains/rmb_fx/renderer.py:64` |
| 错码 | §7 | `CODE_POLICY_EVENTS_MISMATCH` | `POLICY_EVENTS_MISMATCH` | `src/domains/rmb_fx/renderer.py:65` |
| 错码 | §7 | `CODE_RENDER_ALREADY_EXISTS` | `RENDER_ALREADY_EXISTS` | `src/domains/rmb_fx/renderer.py:66` |
| 错码 | §7 | `CODE_RENDER_NOT_COMMITTED` | `RENDER_NOT_COMMITTED` | `src/domains/rmb_fx/renderer.py:67` |
| 错码 | §7 | `CODE_SYMLINK_ESCAPE` | `SYMLINK_ESCAPE` | `src/domains/rmb_fx/renderer.py:68` |
| 错码 | §7 | `CODE_RENDER_FILE_MISSING` | `RENDER_FILE_MISSING` | `src/domains/rmb_fx/renderer.py:69` |
| 错码 | §7 | `CODE_RENDER_MANIFEST_INVALID` | `RENDER_MANIFEST_INVALID` | `src/domains/rmb_fx/renderer.py:70` |
| 错码 | §7 | `CODE_RENDER_HASH_MISMATCH` | `RENDER_HASH_MISMATCH` | `src/domains/rmb_fx/renderer.py:71` |
| 错码 | §7 | `CODE_RENDER_SNAPSHOT_MISMATCH` | `RENDER_SNAPSHOT_MISMATCH` | `src/domains/rmb_fx/renderer.py:72` |
| 错码 | §7 | `CODE_REPORT_MONTH_INVALID` | `REPORT_MONTH_INVALID` | `src/domains/rmb_fx/report_snapshot.py:60` |
| 错码 | §7 | `CODE_BASE_MONTH_INVALID` | `BASE_MONTH_INVALID` | `src/domains/rmb_fx/report_snapshot.py:61` |
| 错码 | §7 | `CODE_AS_OF_NAIVE` | `AS_OF_NAIVE` | `src/domains/rmb_fx/report_snapshot.py:62` |
| 错码 | §7 | `CODE_GENERATED_AT_NAIVE` | `GENERATED_AT_NAIVE` | `src/domains/rmb_fx/report_snapshot.py:63` |
| 错码 | §7 | `CODE_AS_OF_AFTER_GENERATED` | `AS_OF_AFTER_GENERATED` | `src/domains/rmb_fx/report_snapshot.py:64` |
| 错码 | §7 | `CODE_REPORT_KIND_INVALID` | `REPORT_KIND_INVALID` | `src/domains/rmb_fx/report_snapshot.py:65` |
| 错码 | §7 | `CODE_RULES_VERSION_INVALID` | `RULES_VERSION_INVALID` | `src/domains/rmb_fx/report_snapshot.py:66` |
| 错码 | §7 | `CODE_REPORT_VERSION_INVALID` | `REPORT_VERSION_INVALID` | `src/domains/rmb_fx/report_snapshot.py:67` |
| 错码 | §7 | `CODE_SPEC_INVALID` | `SPEC_INVALID` | `src/domains/rmb_fx/report_snapshot.py:68` |
| 错码 | §7 | `CODE_INPUT_BATCH_CONFLICT` | `INPUT_BATCH_CONFLICT` | `src/domains/rmb_fx/report_snapshot.py:69` |
| 错码 | §7 | `CODE_SNAPSHOT_NON_FINITE` | `SNAPSHOT_NON_FINITE` | `src/domains/rmb_fx/report_snapshot.py:70` |
| 错码 | §7 | `CODE_SNAPSHOT_BLOCKED` | `SNAPSHOT_BLOCKED` | `src/domains/rmb_fx/report_snapshot.py:71` |
| 错码 | §7 | `CODE_LAYER_MISMATCH` | `LAYER_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:72` |
| 错码 | §7 | `CODE_SNAPSHOT_ALREADY_EXISTS` | `SNAPSHOT_ALREADY_EXISTS` | `src/domains/rmb_fx/report_snapshot.py:73` |
| 错码 | §7 | `CODE_SNAPSHOT_NOT_COMMITTED` | `SNAPSHOT_NOT_COMMITTED` | `src/domains/rmb_fx/report_snapshot.py:74` |
| 错码 | §7 | `CODE_SYMLINK_ESCAPE` | `SYMLINK_ESCAPE` | `src/domains/rmb_fx/report_snapshot.py:75` |
| 错码 | §7 | `CODE_POINTER_MISSING` | `POINTER_MISSING` | `src/domains/rmb_fx/report_snapshot.py:76` |
| 错码 | §7 | `CODE_POINTER_INVALID` | `POINTER_INVALID` | `src/domains/rmb_fx/report_snapshot.py:77` |
| 错码 | §7 | `CODE_SNAPSHOT_FILE_MISSING` | `SNAPSHOT_FILE_MISSING` | `src/domains/rmb_fx/report_snapshot.py:78` |
| 错码 | §7 | `CODE_SNAPSHOT_INVALID` | `SNAPSHOT_INVALID` | `src/domains/rmb_fx/report_snapshot.py:79` |
| 错码 | §7 | `CODE_POLICY_EVENTS_INVALID` | `POLICY_EVENTS_INVALID` | `src/domains/rmb_fx/report_snapshot.py:80` |
| 错码 | §7 | `CODE_POLICY_EVENTS_MONTH_MISMATCH` | `POLICY_EVENTS_MONTH_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:81` |
| 错码 | §7 | `CODE_POLICY_EVENTS_HASH_MISMATCH` | `POLICY_EVENTS_HASH_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:82` |
| 错码 | §7 | `CODE_SNAPSHOT_HASH_MISMATCH` | `SNAPSHOT_HASH_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:83` |
| 错码 | §7 | `CODE_MACRO_OBSERVATION_MISSING` | `MACRO_OBSERVATION_MISSING` | `src/domains/rmb_fx/report_snapshot.py:85` |
| 错码 | §7 | `CODE_MACRO_OBSERVATION_WITHDRAWN` | `MACRO_OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/report_snapshot.py:86` |
| 错码 | §7 | `CODE_MACRO_OBSERVATION_SUPPRESSED` | `MACRO_OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/report_snapshot.py:87` |
| 错码 | §7 | `CODE_MACRO_OBSERVATION_INVALID` | `MACRO_OBSERVATION_INVALID` | `src/domains/rmb_fx/report_snapshot.py:88` |
| 错码 | §7 | `CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED` | `SAFE_CUSTOMER_CONVERSION_REQUIRED` | `src/domains/rmb_fx/report_snapshot.py:117` |
| 错码 | §7 | `CODE_YIELD_STORE_OMITTED` | `YIELD_STORE_OMITTED` | `src/domains/rmb_fx/report_snapshot.py:118` |
| 错码 | §7 | `CODE_CORRECTION_INVALID` | `CORRECTION_INVALID` | `src/domains/rmb_fx/report_snapshot.py:119` |
| 错码 | §7 | `CODE_CORRECTION_TARGET_INVALID` | `CORRECTION_TARGET_INVALID` | `src/domains/rmb_fx/report_snapshot.py:120` |
| 错码 | §7 | `CODE_CORRECTION_TARGET_MISMATCH` | `CORRECTION_TARGET_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:121` |
| 错码 | §7 | `CODE_INPUT_BATCH_MISSING` | `INPUT_BATCH_MISSING` | `src/domains/rmb_fx/report_snapshot.py:122` |
| 错码 | §7 | `CODE_INPUT_BATCH_HASH_MISMATCH` | `INPUT_BATCH_HASH_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:123` |
| 错码 | §7 | `CODE_INPUT_BATCH_IDENTITY_MISMATCH` | `INPUT_BATCH_IDENTITY_MISMATCH` | `src/domains/rmb_fx/report_snapshot.py:124` |
| 错码 | §7 | `CODE_INPUT_BATCH_INVALID` | `INPUT_BATCH_INVALID` | `src/domains/rmb_fx/report_snapshot.py:125` |
| 错码 | §7 | `CODE_SAFE_OBSERVATION_MISSING` | `SAFE_OBSERVATION_MISSING` | `src/domains/rmb_fx/safe_view.py:32` |
| 错码 | §7 | `CODE_SAFE_OBSERVATION_WITHDRAWN` | `SAFE_OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/safe_view.py:33` |
| 错码 | §7 | `CODE_SAFE_OBSERVATION_SUPPRESSED` | `SAFE_OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/safe_view.py:34` |
| 错码 | §7 | `CODE_SAFE_PAIR_INCOMPLETE` | `SAFE_PAIR_INCOMPLETE` | `src/domains/rmb_fx/safe_view.py:35` |
| 错码 | §7 | `CODE_SAFE_BASE_OBSERVATION_MISSING` | `SAFE_BASE_OBSERVATION_MISSING` | `src/domains/rmb_fx/safe_view.py:36` |
| 错码 | §7 | `CODE_SAFE_BASE_MONTH_INVALID` | `SAFE_BASE_MONTH_INVALID` | `src/domains/rmb_fx/safe_view.py:37` |
| 错码 | §7 | `CODE_CALENDAR_UNCOVERED` | `CALENDAR_UNCOVERED` | `src/domains/rmb_fx/yield_spread.py:42` |
| 错码 | §7 | `CODE_OBSERVATION_MISSING` | `OBSERVATION_MISSING` | `src/domains/rmb_fx/yield_spread.py:43` |
| 错码 | §7 | `CODE_BASE_OBSERVATION_MISSING` | `BASE_OBSERVATION_MISSING` | `src/domains/rmb_fx/yield_spread.py:44` |
| 错码 | §7 | `CODE_OBSERVATION_WITHDRAWN` | `OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/yield_spread.py:45` |
| 错码 | §7 | `CODE_OBSERVATION_SUPPRESSED` | `OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/yield_spread.py:46` |
| 错码 | §7 | `CODE_OBSERVATION_INVALID` | `OBSERVATION_INVALID` | `src/domains/rmb_fx/yield_spread.py:47` |
| 错码 | §7 | `CODE_AS_OF_NAIVE` | `AS_OF_NAIVE` | `src/domains/rmb_fx/yield_spread.py:48` |
| 错码 | §7 | `CODE_BASE_MONTH_INVALID` | `BASE_MONTH_INVALID` | `src/domains/rmb_fx/yield_spread.py:49` |
| 错码 | §7 | `CODE_YIELD_SPREAD_AMBIGUOUS` | `YIELD_SPREAD_AMBIGUOUS` | `src/domains/rmb_fx/yield_spread.py:50` |
| 错码 | §7 | `CODE_YIELD_SCOPE_UNSUPPORTED` | `YIELD_SCOPE_UNSUPPORTED` | `src/domains/rmb_fx/yield_spread.py:51` |
| 公式与门禁 | §6 | `FORMULA_CNY_PER_USD` | 双边（`cny_per_usd`）人民币升幅 `base / current - 1` | `src/domains/rmb_fx/fx_monthly.py:45` |
| 公式与门禁 | §6 | `FORMULA_USD_PER_CNY` | 反向报价（`usd_per_cny`）升幅 `current / base - 1` | `src/domains/rmb_fx/fx_monthly.py:46` |
| 公式与门禁 | §6 | `compute_mom` | `compute_mom`：FX 月变动、升贬值与勾稽差值主入口 | `src/domains/rmb_fx/fx_monthly.py:500` |
| 公式与门禁 | §6 | `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` | `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct`（仅留痕，不硬阻断） | `src/domains/rmb_fx/fx_monthly.py:625` |
| 公式与门禁 | §6 | `verifiable_source` | 溯源分类：`verifiable_source` / `synthetic_fixture` 两档规则 | `src/domains/rmb_fx/fx_monthly.py:54` |
| 公式与门禁 | §6 | `flash_report` | `flash_report`：速览结论与 provenance 透出 | `src/domains/rmb_fx/fx_monthly.py:628` |
| 公式与门禁 | §6 | `SAFE 净额与金额变动（跨零用金额变动而非百分比）` | SAFE 净额与金额变动（跨零用金额变动而非百分比） | `src/domains/rmb_fx/safe_view.py:316` |
| 公式与门禁 | §6 | `(CN - US) * 100` | 中美 10Y 利差 `(CN - US) * 100`（bp），仅共同观测日 | `src/domains/rmb_fx/yield_spread.py:532` |
| 公式与门禁 | §6 | `pp_change = current - base` | `pp_change = current - base`（`unit="pp"`） | `src/domains/rmb_fx/monthly.py:540` |
| 公式与门禁 | §6 | `E 频政策利率阶梯两段式月末选版` | E 频政策利率阶梯两段式月末选版 | `src/domains/rmb_fx/monthly.py:364` |
| 公式与门禁 | §6 | `period_label="1–2 月"` | 1–2 月合并期显式读取（`period_label="1–2 月"`） | `src/domains/rmb_fx/monthly.py:450` |
| 公式与门禁 | §6 | `pending_release` | 展示态与上期参考（仅 `pending_release` 附带 7 键 `prior_reference`） | `src/domains/rmb_fx/monthly.py:626` |
| 公式与门禁 | §7 | `def classify_domain_issue` | 按固定门禁表判定 blocker / advisory 归属 | `src/domains/rmb_fx/report_snapshot.py:206` |
| 公式与门禁 | §7 | `def verify_snapshot_inputs` | 上游批次复验（`dataset/batch_id@manifest_sha256`） | `src/domains/rmb_fx/report_snapshot.py:1913` |
| 公式与门禁 | §7 | `def build_correction_notice` | 不可变更正通告构建（不修改原快照） | `src/domains/rmb_fx/report_snapshot.py:1773` |
| 公式与门禁 | §3.1 | `def check_macro_series_row` | `macro.series` 行级门禁（必填非空 + 四枚举） | `src/domains/rmb_fx/gates.py:346` |
| 公式与门禁 | §7 | `def render_report` | 只读离线渲染入口（拒绝 Store / 非快照入参） | `src/domains/rmb_fx/renderer.py:767` |
| 公式与门禁 | §7 | `def write_rendered_report` | 渲染产物原子落盘（三文件） | `src/domains/rmb_fx/renderer.py:924` |
| 公式与门禁 | §7 | `def verify_rendered_report` | 渲染产物防篡改校验（三哈希 + 清单自洽 + 源快照联检） | `src/domains/rmb_fx/renderer.py:1039` |
| 公式与门禁 | §7 | `def build_policy_events_manifest` | 政策事件清单构建（确定性排序 + 哈希） | `src/domains/rmb_fx/policy_events.py:206` |
| 公式与门禁 | §7 | `def write_policy_events_manifest` | 政策事件清单原子落盘（拒绝覆盖） | `src/domains/rmb_fx/policy_events.py:352` |
| 错码 | §7 | `BATCH_SET_EMPTY` | `BATCH_SET_EMPTY`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:165` |
| 错码 | §7 | `BATCH_SET_INVALID` | `BATCH_SET_INVALID`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:213` |
| 错码 | §7 | `REGISTRY_IDENTITY_MISMATCH` | `REGISTRY_IDENTITY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:218` |
| 错码 | §7 | `REGISTRY_MISMATCH` | `REGISTRY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:222` |
| 错码 | §7 | `FX_SCOPE_UNSUPPORTED` | `FX_SCOPE_UNSUPPORTED`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:230` |
| 错码 | §7 | `RELEASE_CONFLICT` | `RELEASE_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:246` |
| 错码 | §7 | `CALENDAR_CONFLICT` | `CALENDAR_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:262` |
| 错码 | §7 | `FX_OBSERVATION_CONFLICT` | `FX_OBSERVATION_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:279` |
| 错码 | §7 | `UNKNOWN_SERIES` | `UNKNOWN_SERIES`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:296` |
| 错码 | §7 | `AS_OF_NAIVE` | `AS_OF_NAIVE`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:348` |
| 错码 | §7 | `FX_AVAILABLE_AT_AMBIGUOUS` | `FX_AVAILABLE_AT_AMBIGUOUS`（字面量抛错） | `src/domains/rmb_fx/fx_monthly.py:396` |
| 错码 | §7 | `TZ_UNKNOWN` | `TZ_UNKNOWN`（字面量抛错） | `src/domains/rmb_fx/gates.py:52` |
| 错码 | §7 | `NAIVE_DATETIME` | `NAIVE_DATETIME`（字面量抛错） | `src/domains/rmb_fx/gates.py:57` |
| 错码 | §7 | `ENUM_INVALID` | `ENUM_INVALID`（字面量抛错） | `src/domains/rmb_fx/gates.py:68` |
| 错码 | §7 | `VALUE_MISSING` | `VALUE_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:76` |
| 错码 | §7 | `AMOUNT_INVALID` | `AMOUNT_INVALID`（字面量抛错） | `src/domains/rmb_fx/gates.py:79` |
| 错码 | §7 | `NOT_FINITE` | `NOT_FINITE`（字面量抛错） | `src/domains/rmb_fx/gates.py:83` |
| 错码 | §7 | `PUBLISHED_AT_MISSING` | `PUBLISHED_AT_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:96` |
| 错码 | §7 | `AVAILABLE_AT_MISMATCH` | `AVAILABLE_AT_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/gates.py:101` |
| 错码 | §7 | `PUBLISHED_DATE_MISSING` | `PUBLISHED_DATE_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:106` |
| 错码 | §7 | `FIRST_SEEN_MISSING` | `FIRST_SEEN_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:119` |
| 错码 | §7 | `FETCH_BEFORE_FIRST_SEEN` | `FETCH_BEFORE_FIRST_SEEN`（字面量抛错） | `src/domains/rmb_fx/gates.py:126` |
| 错码 | §7 | `RAW_SHA256_MISSING` | `RAW_SHA256_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:130` |
| 错码 | §7 | `RAW_URI_MISSING` | `RAW_URI_MISSING`（字面量抛错） | `src/domains/rmb_fx/gates.py:132` |
| 错码 | §7 | `AS_OF_AFTER_GENERATED` | `AS_OF_AFTER_GENERATED`（字面量抛错） | `src/domains/rmb_fx/gates.py:139` |
| 错码 | §7 | `PERIOD_INVERTED` | `PERIOD_INVERTED`（字面量抛错） | `src/domains/rmb_fx/gates.py:147` |
| 错码 | §7 | `VALUE_UNEXPECTED` | `VALUE_UNEXPECTED`（字面量抛错） | `src/domains/rmb_fx/gates.py:156` |
| 错码 | §7 | `INCONSISTENT_PAIR` | `INCONSISTENT_PAIR`（字面量抛错） | `src/domains/rmb_fx/gates.py:175` |
| 错码 | §7 | `CALENDAR_OUT_OF_COVERAGE` | `CALENDAR_OUT_OF_COVERAGE`（字面量抛错） | `src/domains/rmb_fx/gates.py:195` |
| 错码 | §7 | `FX_MOM_UNEXPECTED` | `FX_MOM_UNEXPECTED`（字面量抛错） | `src/domains/rmb_fx/gates.py:215` |
| 错码 | §7 | `FX_KIND_CONFLICT` | `FX_KIND_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/gates.py:221` |
| 错码 | §7 | `FIELD_INVALID` | `FIELD_INVALID`（字面量抛错） | `src/domains/rmb_fx/gates.py:245` |
| 错码 | §7 | `OBSERVATION_DATE_OUT_OF_PERIOD` | `OBSERVATION_DATE_OUT_OF_PERIOD`（字面量抛错） | `src/domains/rmb_fx/gates.py:284` |
| 错码 | §7 | `NOT_A_CONTRACT_OBJECT` | `NOT_A_CONTRACT_OBJECT`（字面量抛错） | `src/domains/rmb_fx/gates.py:299` |
| 错码 | §7 | `DUPLICATE_BUSINESS_KEY` | `DUPLICATE_BUSINESS_KEY`（字面量抛错） | `src/domains/rmb_fx/gates.py:303` |
| 错码 | §7 | `REFERENCE_INVALID` | `REFERENCE_INVALID`（字面量抛错） | `src/domains/rmb_fx/gates.py:327` |
| 错码 | §7 | `LAYER_MISMATCH` | `LAYER_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/gates.py:342` |
| 错码 | §7 | `AS_OF_NAIVE` | `AS_OF_NAIVE`（字面量抛错） | `src/domains/rmb_fx/monthly.py:284` |
| 错码 | §7 | `AVAILABLE_AT_AMBIGUOUS` | `AVAILABLE_AT_AMBIGUOUS`（字面量抛错） | `src/domains/rmb_fx/monthly.py:320` |
| 错码 | §7 | `OBSERVATION_INVALID` | `OBSERVATION_INVALID`（字面量抛错） | `src/domains/rmb_fx/monthly.py:430` |
| 错码 | §7 | `INVALID_COMBINED_MONTH` | `INVALID_COMBINED_MONTH`（字面量抛错） | `src/domains/rmb_fx/monthly.py:456` |
| 错码 | §7 | `BASE_MONTH_INVALID` | `BASE_MONTH_INVALID`（字面量抛错） | `src/domains/rmb_fx/monthly.py:553` |
| 错码 | §7 | `LOOKBACK_INVALID` | `LOOKBACK_INVALID`（字面量抛错） | `src/domains/rmb_fx/monthly.py:634` |
| 错码 | §7 | `EMPTY_BATCH` | `EMPTY_BATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:333` |
| 错码 | §7 | `UNSUPPORTED_OBJECT` | `UNSUPPORTED_OBJECT`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:338` |
| 错码 | §7 | `UNKNOWN_SCHEMA_VERSION` | `UNKNOWN_SCHEMA_VERSION`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:340` |
| 错码 | §7 | `OBJECT_MISMATCH` | `OBJECT_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:355` |
| 错码 | §7 | `DUPLICATE_BUSINESS_KEY` | `DUPLICATE_BUSINESS_KEY`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:368` |
| 错码 | §7 | `SCHEMA_MISMATCH` | `SCHEMA_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:389` |
| 错码 | §7 | `BATCH_EXISTS` | `BATCH_EXISTS`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:401` |
| 错码 | §7 | `PUBLISHED_AT_NAIVE` | `PUBLISHED_AT_NAIVE`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:405` |
| 错码 | §7 | `ROW_COUNT_MISMATCH` | `ROW_COUNT_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:415` |
| 错码 | §7 | `RELEASE_REF_MISSING` | `RELEASE_REF_MISSING`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:579` |
| 错码 | §7 | `RELEASE_COVERAGE_MISSING` | `RELEASE_COVERAGE_MISSING`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:586` |
| 错码 | §7 | `MANIFEST_FORMAT_MISMATCH` | `MANIFEST_FORMAT_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:687` |
| 错码 | §7 | `MANIFEST_INVALID` | `MANIFEST_INVALID`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:606` |
| 错码 | §7 | `DATA_FILE_MISSING` | `DATA_FILE_MISSING`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:697` |
| 错码 | §7 | `BATCH_NOT_COMMITTED` | `BATCH_NOT_COMMITTED`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:597` |
| 错码 | §7 | `DATA_SHA_MISMATCH` | `DATA_SHA_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:712` |
| 错码 | §7 | `SCHEMA_COLUMN_MISMATCH` | `SCHEMA_COLUMN_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:726` |
| 错码 | §7 | `SCHEMA_TYPE_MISMATCH` | `SCHEMA_TYPE_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:731` |
| 错码 | §7 | `TIMESTAMP_INVALID` | `TIMESTAMP_INVALID`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:842` |
| 错码 | §7 | `TIMESTAMP_NO_OFFSET` | `TIMESTAMP_NO_OFFSET`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:847` |
| 错码 | §7 | `TIMESTAMP_MISSING` | `TIMESTAMP_MISSING`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:856` |
| 错码 | §7 | `RELEASE_REF_MISMATCH` | `RELEASE_REF_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:546` |
| 错码 | §7 | `RELEASE_REF_DIRECTORY_MISMATCH` | `RELEASE_REF_DIRECTORY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:479` |
| 错码 | §7 | `RELEASE_CONFLICT` | `RELEASE_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:559` |
| 错码 | §7 | `UNSUPPORTED_OBJECT` | `UNSUPPORTED_OBJECT`（字面量抛错） | `src/domains/rmb_fx/publish.py:92` |
| 错码 | §7 | `NOT_A_CONTRACT_OBJECT` | `NOT_A_CONTRACT_OBJECT`（字面量抛错） | `src/domains/rmb_fx/publish.py:110` |
| 错码 | §7 | `EMPTY_BATCH` | `EMPTY_BATCH`（字面量抛错） | `src/domains/rmb_fx/publish.py:118` |
| 错码 | §7 | `OBJECT_MISMATCH` | `OBJECT_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/publish.py:128` |
| 错码 | §7 | `BATCH_EXISTS` | `BATCH_EXISTS`（字面量抛错） | `src/domains/rmb_fx/publish.py:141` |
| 错码 | §7 | `MANIFEST_MISSING` | `MANIFEST_MISSING`（字面量抛错） | `src/domains/rmb_fx/publish.py:196` |
| 错码 | §7 | `BATCH_SET_EMPTY` | `BATCH_SET_EMPTY`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:81` |
| 错码 | §7 | `BATCH_SET_INVALID` | `BATCH_SET_INVALID`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:124` |
| 错码 | §7 | `REGISTRY_IDENTITY_MISMATCH` | `REGISTRY_IDENTITY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:129` |
| 错码 | §7 | `REGISTRY_MISMATCH` | `REGISTRY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:134` |
| 错码 | §7 | `SAFE_SCOPE_UNSUPPORTED` | `SAFE_SCOPE_UNSUPPORTED`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:142` |
| 错码 | §7 | `RELEASE_CONFLICT` | `RELEASE_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:158` |
| 错码 | §7 | `SAFE_OBSERVATION_CONFLICT` | `SAFE_OBSERVATION_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:178` |
| 错码 | §7 | `AS_OF_NAIVE` | `AS_OF_NAIVE`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:206` |
| 错码 | §7 | `SAFE_AVAILABLE_AT_AMBIGUOUS` | `SAFE_AVAILABLE_AT_AMBIGUOUS`（字面量抛错） | `src/domains/rmb_fx/safe_view.py:234` |
| 错码 | §7 | `NOT_SELECTABLE` | `NOT_SELECTABLE`（字面量抛错） | `src/domains/rmb_fx/versioning.py:82` |
| 错码 | §7 | `AS_OF_NAIVE` | `AS_OF_NAIVE`（字面量抛错） | `src/domains/rmb_fx/versioning.py:103` |
| 错码 | §7 | `RELEASE_MISSING` | `RELEASE_MISSING`（字面量抛错） | `src/domains/rmb_fx/versioning.py:110` |
| 错码 | §7 | `AMBIGUOUS_LOGICAL_KEY` | `AMBIGUOUS_LOGICAL_KEY`（字面量抛错） | `src/domains/rmb_fx/versioning.py:167` |
| 错码 | §7 | `BATCH_SET_EMPTY` | `BATCH_SET_EMPTY`（字面量抛错） | `src/domains/rmb_fx/view.py:137` |
| 错码 | §7 | `BATCH_SET_INVALID` | `BATCH_SET_INVALID`（字面量抛错） | `src/domains/rmb_fx/view.py:186` |
| 错码 | §7 | `REGISTRY_IDENTITY_MISMATCH` | `REGISTRY_IDENTITY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/view.py:191` |
| 错码 | §7 | `REGISTRY_MISMATCH` | `REGISTRY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/view.py:197` |
| 错码 | §7 | `VIEW_SCOPE_UNSUPPORTED` | `VIEW_SCOPE_UNSUPPORTED`（字面量抛错） | `src/domains/rmb_fx/view.py:207` |
| 错码 | §7 | `RELEASE_CONFLICT` | `RELEASE_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/view.py:224` |
| 错码 | §7 | `OBSERVATION_CONFLICT` | `OBSERVATION_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/view.py:254` |
| 错码 | §7 | `BATCH_SET_EMPTY` | `BATCH_SET_EMPTY`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:147` |
| 错码 | §7 | `BATCH_SET_INVALID` | `BATCH_SET_INVALID`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:197` |
| 错码 | §7 | `REGISTRY_IDENTITY_MISMATCH` | `REGISTRY_IDENTITY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:202` |
| 错码 | §7 | `REGISTRY_MISMATCH` | `REGISTRY_MISMATCH`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:207` |
| 错码 | §7 | `RELEASE_CONFLICT` | `RELEASE_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:233` |
| 错码 | §7 | `CALENDAR_CONFLICT` | `CALENDAR_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:254` |
| 错码 | §7 | `OBSERVATION_CONFLICT` | `OBSERVATION_CONFLICT`（字面量抛错） | `src/domains/rmb_fx/yield_spread.py:275` |
| 错码 | §7 | `RELEASE_REF_NOT_SAME_ROOT` | `RELEASE_REF_NOT_SAME_ROOT`（字面量抛错） | `src/domains/rmb_fx/parquet_batch.py:534` |
| 错码 | §7 | `VERSION_ORDER_UNVERIFIED` | `VERSION_ORDER_UNVERIFIED`（异常类属性 `code`） | `src/domains/rmb_fx/versioning.py:26` |
| 错码 | §7 | `MANIFEST_MISSING` | `MANIFEST_MISSING`（`raise_as` 动态异常抛错） | `src/domains/rmb_fx/parquet_batch.py:601` |
| 错码 | §7 | `MANIFEST_TIMESTAMP_INVALID` | `MANIFEST_TIMESTAMP_INVALID`（`raise_as` 动态异常抛错） | `src/domains/rmb_fx/parquet_batch.py:642` |
| 错码 | §7 | `BASE_OBSERVATION_MISSING` | `BASE_OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:569` |
| 错码 | §7 | `OBSERVATION_MISSING` | `OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:581` |
| 错码 | §7 | `OBSERVATION_WITHDRAWN` | `OBSERVATION_WITHDRAWN`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:570` |
| 错码 | §7 | `OBSERVATION_SUPPRESSED` | `OBSERVATION_SUPPRESSED`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:571` |
| 对象与字段 | §3 | `snapshot.json`（flash / official）16 顶层键（含 `base_month`） | `schema_version`、`object_name`、`report_month`、`base_month`、`report_kind`、`report_version`、`as_of`、`cutoff_source`、`rules_version`、`snapshot_status`、`ready_for_render`、`input_batches`、`blockers`、`advisories`、`sections`、`summary` | `src/domains/rmb_fx/report_snapshot.py:1208-1226` |
| 对象与字段 | §3 | `pointer.json` 14 键 | 见该元组字面量 | `src/domains/rmb_fx/report_snapshot.py:99-103` |
| 对象与字段 | §3 | `PolicyEvent`（7 字段） | `event_id`、`economy`、`event_type`、`announced_date`、`effective_date`、`summary`、`raw_source` | `src/domains/rmb_fx/policy_events.py:71-83` |
| 对象与字段 | §3 | `PolicyEventsManifest`（5 字段） | `report_month`、`events`、`schema_version`、`object_name`、`manifest_sha256` | `src/domains/rmb_fx/policy_events.py:99-109` |
| 公式与门禁 | §5 | `ViewStore.select_as_of`（历史底层辅助方法） | **现网仍含 `ROW_NUMBER() ... ORDER BY available_at_epoch DESC, release_id DESC`，属已废弃的字典序择真写法；严禁正式月报 / 快照链路调用** | `src/domains/rmb_fx/view.py:286-310` |
| 模块路径 | §2 | `src/domains/rmb_fx/adapter_base.py` | 纯离线适配器公共底座：原始归档校验、SHA-256 防篡改、Release 时点构造与同文件重抓去重 | `src/domains/rmb_fx/adapter_base.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/fx_adapter.py` | CFETS 指数公告、双边汇率收盘与交易日历纯离线归档解析及标准 Parquet 批次发布 | `src/domains/rmb_fx/fx_adapter.py:1` |
| 对象与字段 | §3 | `RawArtifact`（5 字段） | `raw_uri`、`raw_sha256`、`byte_size`、`content_bytes`、`media_type` | `src/domains/rmb_fx/adapter_base.py:82-89` |
| 对象与字段 | §3 | `FxPublishedBatches`（5 字段） | `release_manifest`、`calendar_manifest`、`fx_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/fx_adapter.py:757-764` |
| 枚举与常量 | §5 | `DEDUP_NEW` | `new`（同文件重抓去重：首次文件允许入库） | `src/domains/rmb_fx/adapter_base.py:48` |
| 枚举与常量 | §5 | `DEDUP_DUPLICATE` | `deduplicated`（同文件重抓去重：同哈希同载荷幂等跳过） | `src/domains/rmb_fx/adapter_base.py:49` |
| 枚举与常量 | §5 | `ALLOWED_DEDUP_DECISIONS` | `new`、`deduplicated` | `src/domains/rmb_fx/adapter_base.py:50` |
| 错码 | §7 | `CODE_ADAPTER_RAW_MISSING` | `ADAPTER_RAW_MISSING`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:32` |
| 错码 | §7 | `CODE_ADAPTER_RAW_EMPTY` | `ADAPTER_RAW_EMPTY`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:33` |
| 错码 | §7 | `CODE_ADAPTER_RAW_HASH_MISMATCH` | `ADAPTER_RAW_HASH_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:34` |
| 错码 | §7 | `CODE_ADAPTER_SYMLINK_ESCAPE` | `ADAPTER_SYMLINK_ESCAPE`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:35` |
| 错码 | §7 | `CODE_ADAPTER_RAW_URI_INVALID` | `ADAPTER_RAW_URI_INVALID`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:36` |
| 错码 | §7 | `CODE_ADAPTER_PARSE_FAILED` | `ADAPTER_PARSE_FAILED`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:37` |
| 错码 | §7 | `CODE_ADAPTER_FORMAT_UNSUPPORTED` | `ADAPTER_FORMAT_UNSUPPORTED`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:38` |
| 错码 | §7 | `CODE_ADAPTER_AMBIGUOUS_RECORD` | `ADAPTER_AMBIGUOUS_RECORD`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:39` |
| 错码 | §7 | `CODE_ADAPTER_VALUE_INVALID` | `ADAPTER_VALUE_INVALID`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:40` |
| 错码 | §7 | `CODE_ADAPTER_DATE_OUT_OF_MONTH` | `ADAPTER_DATE_OUT_OF_MONTH`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:41` |
| 错码 | §7 | `CODE_ADAPTER_BASIS_MISMATCH` | `ADAPTER_BASIS_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:42` |
| 错码 | §7 | `CODE_ADAPTER_RELEASE_INVALID` | `ADAPTER_RELEASE_INVALID`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:43` |
| 错码 | §7 | `CODE_ADAPTER_DUPLICATE_RECORD` | `ADAPTER_DUPLICATE_RECORD`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:44` |
| 公式与门禁 | §8 | `def read_raw_artifact` | 离线原始归档读取：符号链接外逃拦截、非空、SHA-256 防篡改与私有路径 `raw_uri` 拒绝 | `src/domains/rmb_fx/adapter_base.py:108` |
| 公式与门禁 | §8 | `def build_release_from_artifact` | 三种 `AvailabilityBasis` 时点推算（含 `ZoneInfo` DST）与 `gates.check_release` 复核 | `src/domains/rmb_fx/adapter_base.py:170` |
| 公式与门禁 | §8 | `def compute_content_signature` | 契约对象规范化 JSON 的 SHA-256 载荷摘要（排除纯溯源字段） | `src/domains/rmb_fx/adapter_base.py:274` |
| 公式与门禁 | §8 | `def dedup_decision` | 同文件重抓去重判定（`new` / `deduplicated` / 同哈希异载荷阻断） | `src/domains/rmb_fx/adapter_base.py:306` |
| 公式与门禁 | §8 | `def parse_cfets_index_announcement` | CFETS 月末指数公告离线解析（HTML/文本/JSON、中英文方向与跨月 Fail-Closed） | `src/domains/rmb_fx/fx_adapter.py:493` |
| 公式与门禁 | §8 | `def parse_fx_bilateral_archive` | 双边汇率月末收盘离线归档解析（CSV/JSON、强校验 `time_basis` 与状态一致性） | `src/domains/rmb_fx/fx_adapter.py:584` |
| 公式与门禁 | §8 | `def parse_trading_calendar_archive` | 交易日历离线归档解析（CSV/JSON、覆盖窗与 `require_verifiable` 占位拦截） | `src/domains/rmb_fx/fx_adapter.py:694` |
| 公式与门禁 | §8 | `def publish_fx_archive_batches` | 串联 `publish_parquet_batch` 依次原子发布 `core.release`、`ref.trading_calendar`、`fx.price_month_end` | `src/domains/rmb_fx/fx_adapter.py:767` |
| 模块路径 | §2 | `src/domains/rmb_fx/safe_adapter.py` | SAFE 涉外收付款与银行结售汇纯离线归档解析、受控单位换算、分项/口径硬勾稽及标准 Parquet 批次发布 | `src/domains/rmb_fx/safe_adapter.py:1` |
| 对象与字段 | §3 | `PublishedSafeBatches`（5 字段） | `release_manifest`、`crossborder_manifest`、`conversion_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/safe_adapter.py:1036-1044` |
| 枚举与常量 | §4 | `SAFE_UNIT_FACTORS` | SAFE 受控原始单位换算表（`MappingProxyType`，亿元/亿美元/百万元/百万美元 14 别名 → 百万单位） | `src/domains/rmb_fx/safe_adapter.py:58` |
| 枚举与常量 | §3 | `ALLOWED_CROSSBORDER_SCOPES` | `customer`、`bank_self`、`all`（涉外收付款受控口径集合，与 `Scope` 对齐） | `src/domains/rmb_fx/safe_adapter.py:75` |
| 错码 | §7 | `CODE_ADAPTER_RECONCILIATION_MISMATCH` | `ADAPTER_RECONCILIATION_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:45` |
| 公式与门禁 | §8 | `def safe_amount_to_mn` | SAFE 原始单位受控换算至百万单位（币种一致性、非负有限性、`-0.0` 归零与 `conversion_basis` 留痕） | `src/domains/rmb_fx/safe_adapter.py:110` |
| 公式与门禁 | §8 | `def parse_safe_crossborder_archive` | SAFE 涉外收付款离线归档解析（CSV 物理行号/JSON 逐条必填键、不落盘净额、经 `gates.check_safe_crossborder_row` 复核） | `src/domains/rmb_fx/safe_adapter.py:718` |
| 公式与门禁 | §8 | `def parse_safe_conversion_archive` | SAFE 银行结售汇离线归档解析（`Scope` 枚举映射、双金额状态一致性、经 `gates.check_safe_conversion_row` 复核） | `src/domains/rmb_fx/safe_adapter.py:788` |
| 公式与门禁 | §8 | `def parse_safe_conversion_xlsx` | SAFE 银行结售汇时间序列 OOXML .xlsx 解析（标准库 zipfile+xml、ZIP 安全门禁） | `src/domains/rmb_fx/safe_adapter.py:494` |
| 公式与门禁 | §8 | `def parse_safe_crossborder_xlsx` | SAFE 涉外收付款时间序列 OOXML .xlsx 解析（标准库 zipfile+xml、ZIP 安全门禁） | `src/domains/rmb_fx/safe_adapter.py:565` |
| 公式与门禁 | §8 | `def parse_safe_crossborder_xls` | SAFE 涉外收付款旧版 .xls 月度宽表解析（xlrd、OLE2 魔数/20MiB 门禁、仅落收入/支出双金额列） | `src/domains/rmb_fx/safe_adapter.py:1131` |
| 公式与门禁 | §8 | `def check_safe_subitem_reconciliation` | SAFE 分项总分硬勾稽（按 `(period_month, scope, currency)` 分组；齐备全 `reported` 硬校验，缺项默认跳过、`require_complete=True` 阻断） | `src/domains/rmb_fx/safe_adapter.py:897` |
| 公式与门禁 | §8 | `def check_safe_scope_reconciliation` | SAFE 银行结售汇三口径加总硬勾稽（`customer + bank_self == all` 双列校验；缺口径默认跳过、`require_complete=True` 阻断） | `src/domains/rmb_fx/safe_adapter.py:973` |
| 公式与门禁 | §8 | `def publish_safe_archive_batches` | 串联 `publish_parquet_batch` 发布 `core.release` 及非空 `safe.crossborder_monthly` / `safe.fx_conversion_monthly` 批次 | `src/domains/rmb_fx/safe_adapter.py:1046` |
| 模块路径 | §2 | `src/domains/rmb_fx/macro_adapter.py` | 宏观序列元数据、宏观观测、中美 10Y 日频收益率与债市交易日历纯离线归档解析及标准 Parquet 批次发布 | `src/domains/rmb_fx/macro_adapter.py:1` |
| 对象与字段 | §3 | `PublishedMacroBatches`（6 字段） | `release_manifest`、`series_manifest`、`calendar_manifest`、`observation_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/macro_adapter.py:805-813` |
| 枚举与常量 | §3 | `DEFAULT_YIELD_SERIES` | `yield.cn_10y`、`yield.us_10y`（中美 10Y 收益率默认序列白名单） | `src/domains/rmb_fx/macro_adapter.py:59` |
| 枚举与常量 | §4 | `YIELD_PCT_UNIT_ALIASES` | `pct`、`%`、`percent`、`percentage`（收益率纯百分数恒等别名，拒绝 `bp` 与小数静默换算） | `src/domains/rmb_fx/macro_adapter.py:61` |
| 枚举与常量 | §4 | `MACRO_UNIT_ALIASES` | 宏观观测受控恒等单位映射表（`MappingProxyType`，仅同名映射到 `Unit`，不做数量级换算） | `src/domains/rmb_fx/macro_adapter.py:68` |
| 公式与门禁 | §8 | `def parse_macro_series_archive` | `macro.series` 元数据离线归档解析（CSV/JSON、四枚举校验、经 `gates.check_macro_series_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:274` |
| 公式与门禁 | §8 | `def parse_macro_observation_archive` | `macro.observation` 离线归档解析（支持 `M`/`Q`/`E`/`D` 与 1–2 月合并期、频率×期间对齐、不落派生列、经 `gates.check_macro_observation_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:369` |
| 公式与门禁 | §8 | `def parse_us_treasury_yield_curve_csv` | US Treasury 宽表 10Y CSV 离线解析（CSV 门禁、表头空白规范化、N/A 跳过） | `src/domains/rmb_fx/macro_adapter.py:466` |
| 公式与门禁 | §8 | `def parse_fred_macro_csv` | FRED fredgraph CSV 离线解析（M/E 频、UTF-8-SIG、重复日期/空结果阻断） | `src/domains/rmb_fx/macro_adapter.py:536` |
| 公式与门禁 | §8 | `def parse_cfets_lpr_json` | CFETS LPR 官方历史 JSON 离线解析（1Y/5Y E 频阶梯、重复日期/空结果阻断） | `src/domains/rmb_fx/macro_adapter.py:623` |
| 公式与门禁 | §8 | `def parse_yield_daily_archive` | 中美 10Y 国债日频收益率离线归档解析（严格三等式 `period_start == period_end == observation_date`、仅接受 `YIELD_PCT_UNIT_ALIASES` 不静默换算、不落利差列） | `src/domains/rmb_fx/macro_adapter.py:676` |
| 公式与门禁 | §8 | `def parse_yield_calendar_archive` | 债市交易日历离线归档解析（CSV/JSON、覆盖窗校验、`require_verifiable` 占位拦截、经 `gates.check_calendar_row` 复核） | `src/domains/rmb_fx/macro_adapter.py:753` |
| 公式与门禁 | §8 | `def parse_nyfed_effr_json` | 纽约联储 EFFR JSON 目标区间上限解析（仅 EFFR、拒绝 NaN/重复日期、经宏观测门禁复核） | `src/domains/rmb_fx/macro_adapter.py:1017` |
| 公式与门禁 | §8 | `def parse_chinabond_yield_html` | 中债国债收益率曲线 HTML 表格 10Y 日频解析（标准库 html.parser、仅 reported、禁 % 与重复日期） | `src/domains/rmb_fx/macro_adapter.py:937` |
| 公式与门禁 | §8 | `def publish_macro_archive_batches` | 串联 `publish_parquet_batch` 按 `core.release` → `macro.series` → `ref.trading_calendar` → `macro.observation` 顺序发布标准 Parquet 批次 | `src/domains/rmb_fx/macro_adapter.py:820` |
| 模块路径 | §2 | `src/domains/rmb_fx/onoffshore_adapter.py` | 路透/CFETS 同刻在岸/离岸汇率纯离线归档解析、标准 Parquet 批次发布与只读同刻价差派生 | `src/domains/rmb_fx/onoffshore_adapter.py:1` |
| 对象与字段 | §3 | `FxPriceIntraday`（10 字段） | `series_id`、`sampled_at_utc`、`release_id`、`quote_timestamp`、`quote_timezone`、`quote_direction`、`value`、`status`、`source_locator`、`venue` | `src/domains/rmb_fx/contracts.py:418-448` |
| 对象与字段 | §3 | `SCHEMAS["fx.price_intraday"]["v1"]`（10 列） | `series_id`:VARCHAR、`sampled_at_utc`:VARCHAR、`release_id`:VARCHAR、`quote_timestamp`:VARCHAR、`quote_timezone`:VARCHAR、`quote_direction`:VARCHAR、`value`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`venue`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:160-173` |
| 对象与字段 | §3 | `OnOffshoreSpread`（16 字段） | `sampled_at_utc`、`onshore_series_id`、`offshore_series_id`、`onshore_quote_timestamp`、`offshore_quote_timestamp`、`onshore_quote_timezone`、`offshore_quote_timezone`、`onshore_value`、`offshore_value`、`onshore_release_id`、`offshore_release_id`、`quote_direction`、`spread_rate`、`spread_pips`、`unit`、`formula` | `src/domains/rmb_fx/onoffshore_adapter.py:406-424` |
| 对象与字段 | §3 | `PublishedOnOffshoreBatches`（4 字段） | `release_manifest`、`intraday_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/onoffshore_adapter.py:347-353` |
| 枚举与常量 | §3 | `PHASE1B_OBJECT_LAYERS` | `fx.price_intraday`（Phase 1b 扩展 Canonical 层映射，保持 Phase 1a `OBJECT_LAYERS` 8 项冻结不变） | `src/domains/rmb_fx/contracts.py:412` |
| 枚举与常量 | §3 | `INTRADAY_OBJECT` | `fx.price_intraday` | `src/domains/rmb_fx/onoffshore_adapter.py:57` |
| 枚举与常量 | §3 | `DEFAULT_ONOFFSHORE_SERIES` | `fx.usd_cny`、`fx.usd_cnh`（同刻在岸/离岸默认序列白名单） | `src/domains/rmb_fx/onoffshore_adapter.py:60` |
| 枚举与常量 | §4 | `ONOFFSHORE_QUOTE_UNIT_ALIASES` | `cny_per_usd`、`rate`、`spot_rate`（同刻报价可选单位白名单，拒 `bp`/`pips`/`pct` 静默换算） | `src/domains/rmb_fx/onoffshore_adapter.py:61` |
| 枚举与常量 | §6 | `ONOFFSHORE_SPREAD_FORMULA` | `usd_cnh - usd_cny`（固定方向，不做百分比） | `src/domains/rmb_fx/onoffshore_adapter.py:66` |
| 枚举与常量 | §6 | `ONOFFSHORE_SPREAD_UNIT` | `pips`（1 pip = 0.0001 CNY/USD，即差值乘 10000） | `src/domains/rmb_fx/onoffshore_adapter.py:67` |
| 公式与门禁 | §3.1 | `def check_fx_intraday_row` | `fx.price_intraday` 行级门禁（UTC 瞬时、IANA 时区偏移一致、报价方向与状态-正值校验） | `src/domains/rmb_fx/gates.py:361` |
| 公式与门禁 | §8 | `def parse_onoffshore_quote_archive` | 同刻在岸/离岸报价离线归档解析（CSV/JSON、时区归一、不落派生列、经 `gates.check_fx_intraday_row` 复核） | `src/domains/rmb_fx/onoffshore_adapter.py:260` |
| 公式与门禁 | §8 | `def compute_onoffshore_spread` | 同刻在岸/离岸纯函数只读价差派生（`sampled_at_utc` 严格相等、`cny_per_usd`、`usd_cnh - usd_cny` 转 `pips`） | `src/domains/rmb_fx/onoffshore_adapter.py:451` |
| 公式与门禁 | §8 | `def publish_onoffshore_archive_batches` | 串联 `publish_parquet_batch` 按 `core.release` → `fx.price_intraday` 顺序原子发布标准 Parquet 批次 | `src/domains/rmb_fx/onoffshore_adapter.py:360` |
| 公式与门禁 | §8 | `OnOffshoreSpreadStore.spread_at` | 只读视图按 `as_of` 选版并在精确 `sampled_at_utc` 上派生同刻价差（同刻异载荷 Fail-Closed、撤回不复活、绝不跨时点拼接） | `src/domains/rmb_fx/onoffshore_adapter.py:697-708` |
| 公式与门禁 | §8 | `OnOffshoreSpreadStore.spreads_in_window` | 只读视图在指定 UTC 窗口内枚举两侧共同瞬时并逐点派生 `OnOffshoreSpread` | `src/domains/rmb_fx/onoffshore_adapter.py:710-718` |
| 模块路径 | §2 | `src/domains/rmb_fx/workspace_views.py` | 面向工作区的纯离线只读 DuckDB 分析视图层（`macro_observations` 长视图与 `rmb_fx_monthly` 宽视图） | `src/domains/rmb_fx/workspace_views.py:1` |
| 对象与字段 | §2 | `MACRO_OBSERVATIONS_COLUMNS`（26 列） | `series_id`:VARCHAR、`period_start`:DATE、`period_end`:DATE、`observation_date`:DATE、`value`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`release_id`:VARCHAR、`label_zh`:VARCHAR、`economy`:VARCHAR、`theme`:VARCHAR、`frequency`:VARCHAR、`measure`:VARCHAR、`unit`:VARCHAR、`seasonal_adjustment`:VARCHAR、`provider`:VARCHAR、`tenor`:VARCHAR、`available_at`:VARCHAR、`availability_basis`:VARCHAR、`published_date`:DATE、`published_at`:VARCHAR、`first_seen_at`:VARCHAR、`source_vintage`:VARCHAR、`source_url`:VARCHAR、`raw_uri`:VARCHAR、`raw_sha256`:VARCHAR | `src/domains/rmb_fx/workspace_views.py:61-88` |
| 对象与字段 | §2 | `RMB_FX_MONTHLY_COLUMNS`（31 列） | `report_month`:DATE、`base_month`:DATE、`as_of`:VARCHAR、`fx_status`:VARCHAR、`safe_status`:VARCHAR、`yield_status`:VARCHAR、`usd_cny_level`:DOUBLE、`usd_cny_rmb_appreciation_pct`:DOUBLE、`usd_cny_self_mom_pct`:DOUBLE、`usd_cnh_level`:DOUBLE、`usd_cnh_rmb_appreciation_pct`:DOUBLE、`usd_cnh_self_mom_pct`:DOUBLE、`cfets_level`:DOUBLE、`cfets_official_mom_pct`:DOUBLE、`cfets_self_mom_pct`:DOUBLE、`cfets_reconciliation_diff_pp`:DOUBLE、`safe_conv_customer_net_mn`:DOUBLE、`safe_conv_customer_net_change_mn`:DOUBLE、`safe_conv_customer_rolling_3m_mn`:DOUBLE、`safe_conv_all_net_mn`:DOUBLE、`safe_conv_all_net_change_mn`:DOUBLE、`safe_conv_all_rolling_3m_mn`:DOUBLE、`safe_cb_customer_net_mn`:DOUBLE、`safe_cb_customer_net_change_mn`:DOUBLE、`safe_cb_customer_rolling_3m_mn`:DOUBLE、`yield_common_date`:DATE、`cn_10y_pct`:DOUBLE、`us_10y_pct`:DOUBLE、`cn_us_10y_spread_bp`:DOUBLE、`cn_us_10y_spread_change_bp`:DOUBLE、`yield_blocker_code`:VARCHAR | `src/domains/rmb_fx/workspace_views.py:90-122` |
| 枚举与常量 | §2 | `VIEW_MACRO_OBSERVATIONS` | `macro_observations`（宏观观测全版本只读长视图名） | `src/domains/rmb_fx/workspace_views.py:46` |
| 枚举与常量 | §2 | `VIEW_RMB_FX_MONTHLY` | `rmb_fx_monthly`（人民币汇率与供求月报只读宽视图名） | `src/domains/rmb_fx/workspace_views.py:47` |
| 错码 | §7 | `CODE_WORKSPACE_BATCH_SET_INVALID` | `WORKSPACE_BATCH_SET_INVALID`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:49` |
| 错码 | §7 | `CODE_WORKSPACE_BATCH_NOT_COMMITTED` | `WORKSPACE_BATCH_NOT_COMMITTED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:50` |
| 错码 | §7 | `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN` | `WORKSPACE_REPORT_LAYER_FORBIDDEN`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:51` |
| 错码 | §7 | `CODE_WORKSPACE_REGISTRY_MISMATCH` | `WORKSPACE_REGISTRY_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:52` |
| 错码 | §7 | `CODE_WORKSPACE_SCOPE_UNSUPPORTED` | `WORKSPACE_SCOPE_UNSUPPORTED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:53` |
| 错码 | §7 | `CODE_WORKSPACE_DATA_CONFLICT` | `WORKSPACE_DATA_CONFLICT`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:54` |
| 错码 | §7 | `CODE_WORKSPACE_MONTHS_INVALID` | `WORKSPACE_MONTHS_INVALID`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:55` |
| 错码 | §7 | `CODE_WORKSPACE_AS_OF_NAIVE` | `WORKSPACE_AS_OF_NAIVE`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:56` |
| 错码 | §7 | `CODE_WORKSPACE_VIEW_NOT_BUILT` | `WORKSPACE_VIEW_NOT_BUILT`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:57` |
| 错码 | §7 | `CODE_WORKSPACE_NON_FINITE` | `WORKSPACE_NON_FINITE`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:58` |
| 错码 | §7 | `CODE_WORKSPACE_CLOSED` | `WORKSPACE_CLOSED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:59` |
| 公式与门禁 | §6 | `SafeStore.rolling_net_3m` | SAFE 连续 3 个月滚动净额与均值派生（统一 `as_of` 截面、Fail-Closed 绝不拼凑残缺加总） | `src/domains/rmb_fx/safe_view.py:406-508` |
| 公式与门禁 | §8 | `WorkspaceViews.build_macro_observations` | 只读加载 `macro.observation`/`core.release`/可选 `macro.series` 并注册 26 列 `macro_observations` 视图 | `src/domains/rmb_fx/workspace_views.py:395-569` |
| 公式与门禁 | §8 | `WorkspaceViews.query_macro_observations_as_of` | 复用 `versioning.select_as_of` 按 `as_of` 选版（撤回不复活、同刻异载荷抛 `VERSION_ORDER_UNVERIFIED`） | `src/domains/rmb_fx/workspace_views.py:571-618` |
| 公式与门禁 | §8 | `WorkspaceViews.build_rmb_fx_monthly` | 串联 FX/SAFE/YIELD 只读链路注册 31 列 `rmb_fx_monthly` 宽视图（无前视默认截面、同刻冲突 Fail-Closed） | `src/domains/rmb_fx/workspace_views.py:647-725` |
| 枚举与常量 | §4 | `COMBINED_PERIOD_DISCLAIMER` | `合并累计期，不替代 2 月单月值。` | `src/domains/rmb_fx/renderer.py:83` |
| 公式与门禁 | §7 | `def build_report_snapshot` | 同截面总装：按固定 v1 分级门禁采集四域及可选 E 频阶梯/1–2 月合并期并冻结快照 | `src/domains/rmb_fx/report_snapshot.py:1037` |


## §8.3 D13 进展（HTML 呈现）

Task D13 新增纯标准库、只读离线的 `scripts/rmb_fx_render_html.py`，从已验真冻结快照生成自包含 `report.html`（内联 CSS/SVG/JS，零外链、零核心模块改动、不重算金融公式），并在月报编排验真通过后附带输出；规范附录 A 行号不变。
