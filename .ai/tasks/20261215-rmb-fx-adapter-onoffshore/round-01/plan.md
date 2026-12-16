# 实现计划：Phase 1b 同刻在岸 / 离岸价差离线解析适配器与只读派生 + D6c 复审收口（Task D6d）

---

## 1. 任务元信息与基线复核

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-onoffshore`（Task D6d，Phase 1b 第四任务，离线适配器路线最后一环） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `e34d9ed4c37fc564d2557cdeb83975d9206ca08b`（短 SHA `e34d9ed4`，PR #19 Task D6c 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-adapter-onoffshore` → `main` |
| Plan 生成时间 | `2026-12-16T02:28:49Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出 `request.md` 与本 `plan.md`，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑，镜像内版本标为「未核实」，待执行方按第 11 节现场实测并回填） |

### 1.1 规划阶段实测仓库基线（可复现只读命令与真实输出）

以下全部数据均在规划阶段于 `e34d9ed4c37fc564d2557cdeb83975d9206ca08b` 工作区通过只读命令与直接读源码核实：

1. **Git 状态与基准 SHA**：
   - 命令：`git rev-parse HEAD && git status -s`
   - 真实输出：`e34d9ed4c37fc564d2557cdeb83975d9206ca08b`，工作区干净（无未跟踪源码/测试/规范变更）。
2. **源码与测试文件计数**：
   - 命令：`ls -1 src/domains/rmb_fx/*.py | wc -l && ls -1 tests/test_*.py | wc -l && ls -1 tests/test_rmb_fx_*.py | wc -l`
   - 真实输出：
     - `src/domains/rmb_fx/*.py`：**18** 个（Phase 1a 既有 14 个核心模块 + Phase 1b 既有 4 个离线适配器：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`）；
     - `tests/test_*.py`：**29** 个（其中 `tests/test_rmb_fx_*.py` 为 **23** 个、非 `rmb_fx` 为 **6** 个）。
3. **十组测试收集计数基线**：
   - 命令：`PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --collect-only -q -p no:cacheprovider ...`
   - 真实输出：
     - `tests/test_rmb_fx_policy_events.py`：**7**
     - `tests/test_rmb_fx_renderer.py`：**20**
     - `tests/test_rmb_fx_report_snapshot.py`：**39**
     - 既有定向（`test_rmb_fx_fx_monthly.py` + `test_rmb_fx_monthly.py` + `test_rmb_fx_parquet.py`）：**71**
     - `tests/test_rmb_fx_spec_traceability.py`：**12**
     - `tests/test_rmb_fx_fx_adapter.py`：**19**
     - `tests/test_rmb_fx_safe_adapter.py`：**18**
     - `tests/test_rmb_fx_macro_adapter.py`：**16**
     - `tests/test_rmb_fx_*.py`：**364**
     - 全量 `tests/`：**389**（非 `rmb_fx` 用例固定 25 条）
4. **规范正文、附录 A 与 AST 错码基线**：
   - 实测 `docs/spec/unified_spec_v1_1.md`：
     - `SPEC_LINES: 601`
     - `APPENDIX_ROWS: 328`，`ERRS: []`
     - `COUNTS: {'模块路径': 18, '枚举与常量': 34, '对象与字段': 26, '错码': 209, '公式与门禁': 41}`
     - `AST_TOTAL: 209`，各模块分布：`adapter_base.py: 14`, `fx_monthly.py: 21`, `gates.py: 26`, `monthly.py: 10`, `parquet_batch.py: 27`, `policy_events.py: 11`, `publish.py: 6`, `renderer.py: 13`, `report_snapshot.py: 37`, `safe_view.py: 15`, `versioning.py: 5`, `view.py: 7`, `yield_spread.py: 17`（`fx_adapter.py` / `safe_adapter.py` / `macro_adapter.py` 均为 `0`）
     - `SUGGESTIONS: []`，`SPEC_REDACTION: []`
5. **关键源码事实实读核实**：
   - `src/domains/rmb_fx/fx_monthly.py:94-110`：`RULES["fx.usd_cny"].time_basis == "16:30 CST closing"`（`16:30 Asia/Shanghai`），`RULES["fx.usd_cnh"].time_basis == "17:00 HKT closing"`（`17:00 Asia/Hong_Kong`），两者存在 30 分钟时点差；
   - `src/domains/rmb_fx/contracts.py:173-212, 393-417`：`FxPriceMonthEnd` 仅含 `report_month: date` / `observed_date: date` / `time_basis: str | None`，逻辑键 `(series_id, report_month)`；`OBJECT_LAYERS` 共 8 项（`CANONICAL_OBJECTS` 7 项、`REPORT_OBJECTS` 1 项），被 `tests/test_rmb_fx_contracts.py:49-53` 硬断言 `len(OBJECT_LAYERS) == 8`、`len(CANONICAL_OBJECTS) == 7`；
   - `src/domains/rmb_fx/gates.py:12, 20, 28, 333-358`：已导入 `timedelta`；`check_object_layer` 位于 `L333-342`（`LAYER_MISMATCH` 在 `L341`）；`check_macro_series_row` 位于 `L345-357`；
   - `src/domains/rmb_fx/publish.py:27-35, 48-55`：`ROW_GATES` 实际定义于 `publish.py`（共 6 项）并被 `parquet_batch.py:43` 导入；
   - `src/domains/rmb_fx/parquet_batch.py:56-160, 180-187, 246-248, 368-369, 497`：`SCHEMAS` 登记 7 个 Canonical 对象，时刻类字段采用带偏移量 ISO-8601 `VARCHAR` 落盘（容器无 `pytz` 不可用 `TIMESTAMPTZ`）；`REQUIRES_RELEASE` 含 4 个观测对象；正文 §2.2.1 引用 `parquet_batch.py:497`（`_canonical_batch_dir` 的 `return root / dataset / batch_id`）；
   - `src/domains/rmb_fx/report_snapshot.py:174-196, 471-558`：`RELEASE_GATE_TABLE_V1` 为冻结 `MappingProxyType`（且被 `test_rmb_fx_spec_traceability.py:530-566` 锁死）；`_collect_fx` 返回 `flash_summary`（无顶层 `status`，用 `flash_status`），`_collect_safe` 返回 `{"status": status, "metrics": metrics}`（含顶层 `status`）；
   - `tests/test_rmb_fx_macro_adapter.py:906-1038`：`_build_world` 中 `y_obs`/`series_rows`/`m_obs` 现经辅助函数 `_obs()`/`_series_row()`/`_monthly_obs()` 构造而非归档解析入口，且 `yield_mode="withdrawn"`（`L953-958`）仅发布单条 `withdrawn` 行未构造先 `reported` 后 `withdrawn` 覆盖场景。

---

## 2. 范围与约束逐条声明

### 2.1 `task_summary`

本任务为 Phase 1b 第四任务（Task D6d，Phase 1b 离线适配器最后一环），采用**方案 A**（新增 Canonical 对象 `fx.price_intraday` + 单一离线适配器与只读价差派生模块 `onoffshore_adapter.py`），在不接入报告层（`report_snapshot.py` / `renderer.py` 零改动）、零新增错码、零新增第三方依赖、零外网抓取的前提下，完成三块纯离线能力：

1. **Part A（方案 A：Canonical `fx.price_intraday` 最小扩展 + `onoffshore_adapter.py`）**：
   - 最小扩展 `contracts.py`、`gates.py`、`publish.py`、`parquet_batch.py` 以支持 10 字段 Canonical 观测对象 `FxPriceIntraday`（`fx.price_intraday`，纳入 `ROW_GATES`、`SCHEMAS`、`REQUIRES_RELEASE`），同时保持 Phase 1a `OBJECT_LAYERS`（8 项）与 `CANONICAL_OBJECTS`（7 项）冻结不变（`test_rmb_fx_contracts.py` 零改动零回归）；
   - 平铺新增 `src/domains/rmb_fx/onoffshore_adapter.py`，提供离线归档解析（`parse_onoffshore_quote_archive`）、标准 Parquet 批次发布封装（`PublishedOnOffshoreBatches` + `publish_onoffshore_archive_batches`）与只读同刻价差派生（`OnOffshoreSpread`、`compute_onoffshore_spread`、`OnOffshoreSpreadStore`）；Canonical 只落两侧原始报价，绝不落盘派生价差列；全部错误复用 `adapter_base.py` 既有 14 个 `CODE_ADAPTER_*` 常量，AST 错码扫描为 `0`。
2. **Part B（端到端离线验收：`tests/test_rmb_fx_onoffshore_adapter.py`）**：
   - 新增 14 条 `test_d6d_*` 用例（延迟导入、全 `tmp_path` 动态生成 2026-10 路透/CFETS 风格归档），覆盖新契约与行门禁、CSV/JSON 往返、正/负/零价差、时区等价（`09:30:00Z` vs `17:30:00+08:00`）、时点不等阻断（`16:30 CST` vs `17:00 HKT`、跨日、跨月绝不拼接）、缺一侧、`as_of` 选版、同 `available_at` 异载荷阻断、撤回不复活、`dedup_decision`、批次发布回读、逐字节确定性、归档安全边界与报告层零干扰。
3. **Part C（D6c 复审 3 条 Suggestion 收口 + 规范 v1.1 同步）**：
   - 仅加固测试文件（`tests/test_rmb_fx_macro_adapter.py` `_build_world` 全经归档解析入口 + `yield_mode="withdrawn"` 双版本覆盖 + 2 条 `test_d6d_s2_*`；`tests/test_rmb_fx_safe_adapter.py` 末尾新增 1 条 `test_d6d_s1_*`），既有全部用例零删除零放宽；
   - 绝不回改历史 D6c `report.md`，仅在 D6d `report.md` §2.4 记勘误留痕；Suggestion 3 确认无需动作；
   - 同步更新 `docs/spec/unified_spec_v1_1.md`（§2.2 / §2.2.1 / §2.3 / §3.1 / §8.3.1 与附录 A `328 → 345` + `publish.py` / `parquet_batch.py` 位移行号同步），确保 `tests/test_rmb_fx_spec_traceability.py` 零改动 12 条全绿且 `suggest_appendix_updates(...) == []`。

### 2.2 允许改动路径与禁改边界

**允许改动路径（仅此 10 处）**：
1. 最小扩展：`src/domains/rmb_fx/contracts.py`（仅 `L412` 后新增 `FxPriceIntraday`、`PHASE1B_OBJECT_LAYERS` 与 `object_layer` 兼容查询）
2. 最小扩展：`src/domains/rmb_fx/gates.py`（仅 `L20`/`L28` 同行引入、`L333-342` 等行兼容 `check_object_layer`、`L357` 后新增 `check_fx_intraday_row` 与 `__all__`）
3. 最小扩展：`src/domains/rmb_fx/publish.py`（仅导入 `check_fx_intraday_row` 并在 `ROW_GATES` 登记 `"fx.price_intraday"`）
4. 最小扩展：`src/domains/rmb_fx/parquet_batch.py`（仅在 `SCHEMAS` 新增 `"fx.price_intraday"]["v1"]` 10 列、在 `REQUIRES_RELEASE` 新增 `"fx.price_intraday"`）
5. 新增：`src/domains/rmb_fx/onoffshore_adapter.py`
6. 新增：`tests/test_rmb_fx_onoffshore_adapter.py`
7. Part C 加固：`tests/test_rmb_fx_macro_adapter.py`（`_build_world` 归档解析加固 + 双版本 `withdrawn` + 末尾 2 条 `test_d6d_s2_*`；既有 16 条零删除零放宽）
8. Part C 加固：`tests/test_rmb_fx_safe_adapter.py`（仅末尾新增 1 条 `test_d6d_s1_*`；既有 18 条零删除零放宽）
9. 同步更新：`docs/spec/unified_spec_v1_1.md`（§2.2 / §2.2.1 / §2.3 / §3.1 / §8.3.1 与附录 A）
10. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/`（执行方仅新增 `report.md`；禁止回改 `request.md` 与 `plan.md`）

**禁止触碰路径（硬约束）**：
- **14 个既有源码模块严格零改动**：
  - 10 个 Phase 1a 核心/视图/报告模块：`__init__.py`、`fx_monthly.py`、`monthly.py`、`policy_events.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py`；
  - 4 个 Phase 1b 既有适配器：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`。
- **除 `tests/test_rmb_fx_macro_adapter.py` 与 `tests/test_rmb_fx_safe_adapter.py` 外的 27 个既有测试文件全部零改动**：特别强调 **`tests/test_rmb_fx_spec_traceability.py`、`tests/test_rmb_fx_contracts.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_fx_adapter.py`** 严格零改动，`tests/fixtures/` 零改动。
- **治理、历史与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`（含 D6a / D6b / D6c 全部归档）、生产数据目录与 Docker 镜像严禁触碰；零新增第三方依赖；零网络 I/O（`socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp` 零导入零调用）。

---

## 3. 关键设计决策（D6d-1 ~ D6d-6，含备选与否决理由）

### 3.1 D6d-1：Canonical 承载选型——采用方案 A（新 Canonical 对象 `fx.price_intraday`），否决方案 B（降级同观察日近似）

- **定稿（方案 A）**：新增 Canonical 观测对象 `FxPriceIntraday`（`object_name = "fx.price_intraday"`，10 字段）并最小扩展 `contracts.py`、`gates.py`、`publish.py`、`parquet_batch.py`；新增单一模块 `src/domains/rmb_fx/onoffshore_adapter.py` 同时承担离线归档解析、标准 Parquet 批次发布与只读同刻价差派生。
- **被否方案与量化否决理由（方案 B）**：
  - *方案 B（不新增 Canonical 对象，改为对 `fx.price_month_end` 做同观察日收盘价差并附免责声明）*：
    1. **口径失真（量化差距 30 分钟）**：实测 `fx_monthly.RULES:95-110`，`fx.usd_cny` 取 `16:30 CST`（`08:30 UTC`），`fx.usd_cnh` 取 `17:00 HKT`（`09:00 UTC`），两者相差 **30 分钟**，且日历独立（`cal-cny-2026` vs `cal-cnh-2026`）。外汇高波动时段 30 分钟价差漂移可达数十至上百 pips，直接相减在金融口径上不成立；
    2. **不满足规范 §8.3 第 2 条**：规范明确要求「**同刻采样与价差派生**」，方案 B 只能降级为「同观察日非同刻近似」，无法承载日内多时刻采样（`08:30Z`、`09:30Z` 等）与跨时区瞬时对齐；
    3. **方案 A 核心改动可控且零回归**：仅 4 个核心文件做最小纯增量扩展（见 D6d-6），其余 14 个既有源码模块与全部 29 个既有测试中除 Part C 外的 27 个测试 100% 零改动，零回归风险已被量化验证。
- **被否备选 C（拆为 `onoffshore_adapter.py` + `onoffshore_view.py` 两模块）**：本轮解析与只读价差派生共享 `INTRADAY_OBJECT`、`DEFAULT_ONOFFSHORE_SERIES`、`ONOFFSHORE_SPREAD_FORMULA`、`ONOFFSHORE_SPREAD_UNIT` 与既有 `adapter_base` 14 错码，合一为单一模块可延续 D6a/D6b/D6c「每任务 1 个新模块」的扁平结构并令负向对照 A 精准隔离。

### 3.2 D6d-2：不接入报告层（`report_snapshot.py` / `renderer.py` 严格零改动）

- **定稿**：本任务不修改 `report_snapshot.py` 与 `renderer.py`，不新增报告章节或快照键，仅提供 Canonical 批次发布与只读视图 `OnOffshoreSpreadStore` / `compute_onoffshore_spread`。
- **实核依据**：
  - `report_snapshot.py:174-196` 将 `RELEASE_GATE_TABLE_V1` 固化为 `MappingProxyType`（`flash` 必选 `("fx",)` 可选 `()`；`official` 必选 `("fx", "safe")` 可选 `("yield_spread", "macro")`；`correction_notice` 禁建快照），且 `test_rmb_fx_spec_traceability.py:530-566` 硬校验该表；
  - `unified_spec_v1_1.md` §3.2 锁定 `snapshot.json` 顶层 16 键、`summary` 4 键与 `CORRECTION_AFFECTED_SECTIONS` 5 值；强行塞入新章节会破坏既有冻结快照契约与渲染模板；
  - 保持 `report_snapshot.py`、`renderer.py`、`policy_events.py` 零改动，即自动对 `test_rmb_fx_report_snapshot.py`（39）、`test_rmb_fx_renderer.py`（20）、`test_rmb_fx_policy_events.py`（7）达成 **100% 零回归**。

### 3.3 D6d-3：严格「同刻」语义定义（显式 UTC 瞬时 + 源端时点/时区一致性）

- **定稿**：
  1. 每条单侧报价记录均须同时携带：显式带偏移量（`Z` 或 `±HH:MM`）的 `quote_timestamp`、合法 IANA `quote_timezone`（如 `Asia/Shanghai`、`Asia/Hong_Kong`、`UTC`），并强制校验 `quote_timestamp.utcoffset() == ZoneInfo(quote_timezone).utcoffset(quote_timestamp)`；
  2. 解析期统一归一为 `sampled_at_utc = quote_timestamp.astimezone(timezone.utc)`（偏移量严格为 `0`），作为 `logical_key() = (series_id, sampled_at_utc)` 的时点锚；由此 `2026-10-29T09:30:00Z`（`UTC`）与 `2026-10-29T17:30:00+08:00`（`Asia/Shanghai`）精确等价为同一瞬时 `2026-10-29T09:30:00+00:00`；
  3. 价差派生强制要求 **`onshore.sampled_at_utc == offshore.sampled_at_utc`**（微秒级严格相等）；任何时点不等（哪怕相差 1 秒或 30 分钟）、缺一侧、跨日或跨月，一律 Fail-Closed 拒算，绝不做时间窗近似匹配或借用相邻时刻报价。
- **备选与否决**：*备选（允许 ±5 分钟或同观察日容差窗口配对）*——会引入隐藏时滞误差且违背规范「同刻采样」与 Fail-Closed 红线，故否决。

### 3.4 D6d-4：价差方向、固定公式、单位与「Canonical 不落派生列」纪律

- **定稿**：
  - 固定方向与公式：`ONOFFSHORE_SPREAD_FORMULA = "usd_cnh - usd_cny"`，仅在两侧均为 `QuoteDirection.CNY_PER_USD` 时允许派生（不自动倒数 `usd_per_cny`，双侧方向不一致或非 `cny_per_usd` 一律抛 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - 固定单位：`ONOFFSHORE_SPREAD_UNIT = "pips"`（中国银行间/路透人民币即期市场惯例：**1 pip = `0.0001` CNY/USD**），`spread_rate = offshore - onshore`，`spread_pips = (offshore - onshore) * 10000.0`，`-0.0` 双归零为 `0.0`；**不做百分比**（价差天然跨零）；
    - 正值（如 `+65.0 pips`）：离岸 USD/CNH 高于在岸 USD/CNY（离岸人民币偏弱）；
    - 负值（如 `-80.0 pips`）：在岸 USD/CNY 高于离岸 USD/CNH（离岸人民币偏强）；
    - 零值（`0.0 pips`）：两岸同价平盘。
  - **绝不落盘派生列**：Canonical `fx.price_intraday` 仅落单侧原始报价 10 字段，归档内附带的 `spread` / `spread_pips` / `spread_bp` / `spread_rate` 一律忽略不入 Parquet，严格延续 D6b/D6c 纪律；采用 `"pips"` 亦与 `contracts.py:65` 中「`bp` 仅用于利差派生值（0.01%）」保持语义隔离。

### 3.5 D6d-5：零新增错码（全部复用 `adapter_base` 既有 14 错码与 `gates.py` 既有错码）

- **定稿**：
  - `onoffshore_adapter.py` 全部异常均抛 `AdapterError` 并使用从 `adapter_base.py` 导入的既有 `CODE_ADAPTER_*` 常量标识符（严禁裸字符串字面量），保证 `scan_error_codes_ast` 在 `onoffshore_adapter.py` 检出 **0** 条、`adapter_base.py` 零改动；
  - `gates.py` 新增 `check_fx_intraday_row` 仅复用 `gates.py` 既有错码（`FIELD_INVALID`、`TZ_UNKNOWN`、`NAIVE_DATETIME`、`ENUM_INVALID`、`VALUE_MISSING`、`AMOUNT_INVALID`、`NOT_FINITE`、`VALUE_UNEXPECTED`），`gates.py` AST 错码数保持 **26** 不变；
  - 全仓 AST 错码总数严格维持 **209**。
- **备选与否决**：*备选（新增 `CODE_ADAPTER_TIMESTAMP_MISMATCH` / `CODE_ADAPTER_SIDE_MISSING`）*——会迫使改动 `adapter_base.py` 与更新其附录行号；复用 `CODE_ADAPTER_BASIS_MISMATCH`（口径/时点/方向/单位/缺对侧）与 `CODE_ADAPTER_AMBIGUOUS_RECORD`（同 `available_at` 异载荷）已具完整机器区分度且零侵入。

### 3.6 D6d-6：最小核心扩展策略与 `OBJECT_LAYERS` 冻结兼容（零改动 `test_rmb_fx_contracts.py`）

- **实核冲突**：`tests/test_rmb_fx_contracts.py:49-53` 硬断言 `len(OBJECT_LAYERS) == 8`、`len(CANONICAL_OBJECTS) == 7`、`REPORT_OBJECTS == ("report.snapshot",)`；直接往 `OBJECT_LAYERS` 添加第 9 项会导致该冻结基线测试失败。
- **定稿（沿用 Phase 1a D4 `report.policy_events` / `report.render` 先例）**：
  - `contracts.py` 保持 `OBJECT_LAYERS`（8 项）、`CANONICAL_OBJECTS`（7 项）、`REPORT_OBJECTS`（1 项）冻结不变；在文件末尾（`L412` 之后）新增 `PHASE1B_OBJECT_LAYERS: dict[str, Layer] = {"fx.price_intraday": Layer.CANONICAL}` 与 `FxPriceIntraday` dataclass，并令 `object_layer()`（`L412-417`）与 `gates.check_object_layer()`（`L333-342`）依次查 `OBJECT_LAYERS` 和 `PHASE1B_OBJECT_LAYERS`；
  - 由此：`tests/test_rmb_fx_contracts.py` **零改动 100% 通过**，同时 `object_layer(FxPriceIntraday(...))` 与 `check_object_layer(FxPriceIntraday(...), Layer.CANONICAL)` 均返回/通过 `Layer.CANONICAL`（未登记对象仍拒绝），且 `contracts.py` 与 `gates.py` 既有全部附录 A 行号 **0 位移**！

---

## 4. 接口契约（核心最小扩展 + 拟新增 `onoffshore_adapter.py`）

### 4.1 四个核心文件最小扩展精确行位与回归证明

| 文件 | 当前行位（`e34d9ed4`） | 精确改动内容 | 附录 A 位移影响与零回归证明 |
|---|---|---|---|
| `src/domains/rmb_fx/contracts.py` | 仅改 `L412-417` 并在 `L417` 后追加（`L1-L411` 零改动） | 1. 在 `L417` 后新增 `PHASE1B_OBJECT_LAYERS: dict[str, Layer] = {"fx.price_intraday": Layer.CANONICAL}` 与 `@dataclass(frozen=True) class FxPriceIntraday`（10 字段，含 `business_key`/`logical_key`/`content_signature`）；<br>2. 更新 `object_layer`（`L412-417`）为 `layer = OBJECT_LAYERS.get(name) or PHASE1B_OBJECT_LAYERS.get(name)`，空则仍抛 `ValueError(f"未登记的逻辑对象: {name!r}")`。 | 既有 19 条附录行全部位于 `L1-L377`，**0 位移**；`OBJECT_LAYERS` 仍为 8、`CANONICAL_OBJECTS` 仍为 7，`test_rmb_fx_contracts.py` 零改动全过；无新增 `Enum`，`check_enum_contracts` 零影响。 |
| `src/domains/rmb_fx/gates.py` | `L20`、`L28`（同行扩展）、`L333-342`（等行 10 行不变）、`L357` 后追加 | 1. `L20` 同行改为 `FxPriceIntraday, FxPriceMonthEnd,`；`L28` 同行改为 `OBJECT_LAYERS, PHASE1B_OBJECT_LAYERS,`；<br>2. `check_object_layer`（`L333-342`，保持 10 行、`LAYER_MISMATCH` 仍在 `L341`）兼容查 `PHASE1B_OBJECT_LAYERS`；<br>3. 在 `L357` 之后（`__all__` 之前）新增 `def check_fx_intraday_row(row: FxPriceIntraday) -> FxPriceIntraday`（仅复用既有错码）并在 `__all__` 导出。 | 既有 28 条附录行（含 `L341` `LAYER_MISMATCH`、`L345` `check_macro_series_row`）**0 位移**；AST 错码保持 **26** 不变；`test_rmb_fx_gates.py` / `test_rmb_fx_gates_strict.py` 零改动全过。 |
| `src/domains/rmb_fx/publish.py` | `L27-35`（导入）与 `L48-55`（`ROW_GATES`） | 1. 从 `gates` 导入 `check_fx_intraday_row`；<br>2. 在 `ROW_GATES` 末项后新增 `"fx.price_intraday": check_fx_intraday_row,`。 | 零新增错码；6 条既有错码（原 `L90/108/116/126/139/194`）随插入行数整体下移（约 +2 行），由最终 AST 同步附录 A；`test_rmb_fx_publish.py` 零改动全过。 |
| `src/domains/rmb_fx/parquet_batch.py` | `L159` 后（`SCHEMAS`）与 `L180-187`（`REQUIRES_RELEASE`） | 1. 在 `SCHEMAS["ref.trading_calendar"]` 之后（`L159` 后）新增 `"fx.price_intraday": {"v1": {...}}`（精确 10 列，顺序与 `FxPriceIntraday` 一致：`value` 为 `DOUBLE`，其余 9 列为 `VARCHAR`）；<br>2. 在 `REQUIRES_RELEASE`（`L180-187`）新增 `"fx.price_intraday"`。 | 零新增错码；`SCHEMAS` 前 7 项（`L57-159`）**0 位移**；§2.2.1 `parquet_batch.py:497`、`REQUIRES_RELEASE` 与 27 条既有错码行号整体下移（约 +15 行），由最终 AST 同步规范正文与附录 A；`test_rmb_fx_parquet*.py` 全套零改动全过。 |

#### `FxPriceIntraday` 精确定义（拟新增于 `contracts.py` 末尾）

```python
PHASE1B_OBJECT_LAYERS: dict[str, Layer] = {
    "fx.price_intraday": Layer.CANONICAL,
}


@dataclass(frozen=True)
class FxPriceIntraday:
    """fx.price_intraday —— 同刻在岸/离岸双边汇率单侧原始报价（不含派生价差）。"""

    series_id: str
    sampled_at_utc: datetime
    release_id: str
    quote_timestamp: datetime
    quote_timezone: str
    quote_direction: QuoteDirection
    value: float | None
    status: ObservationStatus
    source_locator: str
    venue: str | None = None

    layer = Layer.CANONICAL
    object_name = "fx.price_intraday"

    def business_key(self) -> tuple[str, datetime, str]:
        return (self.series_id, self.sampled_at_utc, self.release_id)

    def logical_key(self) -> tuple[str, datetime]:
        return (self.series_id, self.sampled_at_utc)

    def content_signature(self) -> tuple:
        return (
            self.value,
            self.status.value if self.status else None,
            self.quote_direction.value if self.quote_direction else None,
            self.quote_timezone,
            self.venue,
        )
```

#### `SCHEMAS["fx.price_intraday"]["v1"]` 精确列契约（拟新增于 `parquet_batch.py` `L159` 后）

```python
    "fx.price_intraday": {
        "v1": {
            "series_id": "VARCHAR",
            "sampled_at_utc": "VARCHAR",
            "release_id": "VARCHAR",
            "quote_timestamp": "VARCHAR",
            "quote_timezone": "VARCHAR",
            "quote_direction": "VARCHAR",
            "value": "DOUBLE",
            "status": "VARCHAR",
            "source_locator": "VARCHAR",
            "venue": "VARCHAR",
        },
    },
```

#### `check_fx_intraday_row` 校验步骤（拟新增于 `gates.py` `L357` 后）

1. `_require_text` 校验 `series_id`、`release_id`、`source_locator`、`quote_timezone`（`FIELD_INVALID`）；`venue is not None` 时 `_require_text(row.venue, "venue")`（`FIELD_INVALID`）；
2. `tz = _tz(row.quote_timezone)`（`TZ_UNKNOWN`）；
3. `sampled = _require_aware(row.sampled_at_utc, "sampled_at_utc")`（`NAIVE_DATETIME`）；若 `sampled.utcoffset() != timedelta(0)` → `GateError("FIELD_INVALID", ...)`；
4. `quote_ts = _require_aware(row.quote_timestamp, "quote_timestamp")`（`NAIVE_DATETIME`）；若 `quote_ts != sampled` → `GateError("FIELD_INVALID", ...)`；若 `quote_ts.utcoffset() != tz.utcoffset(quote_ts)` → `GateError("FIELD_INVALID", ...)`；
5. `check_enum(row.quote_direction, QuoteDirection, "quote_direction")`、`status = check_enum(row.status, ObservationStatus, "status")`（`ENUM_INVALID`）；
6. `check_status_value_consistency(status, row.value)`；若 `status is ObservationStatus.REPORTED` 且 `float(row.value) <= 0.0` → `GateError("AMOUNT_INVALID", "双边汇率报价必须为正数")`；返回 `row`。

### 4.2 拟新增模块：`src/domains/rmb_fx/onoffshore_adapter.py` 完整接口契约

仅导入 Python 标准库（`csv`、`dataclasses`、`datetime`、`io`、`json`、`math`、`pathlib`、`re`、`typing`、`zoneinfo`）及既有域模块（`adapter_base`、`contracts`、`fx_monthly`、`gates`、`parquet_batch`、`publish`、`view`）。**严禁**导入网络库、报告层或渲染层；**严禁**裸字符串错码字面量（确保 `scan_error_codes_ast` 检出 **0** 条）。

#### (1) 受控常量（5 项，入 `__all__` 与附录 A）

```python
INTRADAY_OBJECT = "fx.price_intraday"
DEFAULT_ONOFFSHORE_SERIES: tuple[str, str] = (USDCNY, USDCNH)
ONOFFSHORE_QUOTE_UNIT_ALIASES: frozenset[str] = frozenset({
    "cny_per_usd",
    "rate",
    "spot_rate",
})
ONOFFSHORE_SPREAD_FORMULA = "usd_cnh - usd_cny"
ONOFFSHORE_SPREAD_UNIT = "pips"
```

#### (2) `parse_onoffshore_quote_archive`（拟新增）

```python
def parse_onoffshore_quote_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    allowed_series: Sequence[str] = DEFAULT_ONOFFSHORE_SERIES,
    expected_month: date | None = None,
) -> tuple[FxPriceIntraday, ...]:
    """解析路透/CFETS 同刻在岸/离岸报价离线归档（CSV/JSON），仅落原始报价、不落派生列。"""
```

- **入参校验**：`artifact` 为 `RawArtifact`、`release_id` 非空 `str`、`allowed_series` 非空 `str` 序列（否则 `CODE_ADAPTER_VALUE_INVALID`）；`expected_month` 若非 `None` 须为当月 1 日纯 `date`（否则 `CODE_ADAPTER_VALUE_INVALID`）。
- **表格读取**：CSV（`utf-8-sig` + `reader.line_num` 物理行号 `csv:row=N`，空行跳过不偏移；缺表头/重名列/空数据报 `CODE_ADAPTER_PARSE_FAILED`）；JSON（`list`/`{"records":[...]}`/单 `dict`，严格 `parse_constant` 拒 `NaN`/`Infinity` 报 `CODE_ADAPTER_VALUE_INVALID`，逐条必填键检查，`json:records[i]`）；其他 `media_type` 报 `CODE_ADAPTER_FORMAT_UNSUPPORTED`。
- **逐条必填键（5 项）**：`("series_id", "quote_timestamp", "quote_timezone", "quote_direction", "value")`；可选键：`status`、`venue`、`unit`、`sampled_at_utc`；额外派生列（`spread`、`spread_pips`、`spread_bp`、`spread_rate` 等）一律忽略。
- **逐条校验与错码映射**（见 §4.3 全表）：按 `row.business_key()` 排序返回 `tuple[FxPriceIntraday, ...]`。

#### (3) `PublishedOnOffshoreBatches` 与 `publish_onoffshore_archive_batches`（拟新增）

```python
@dataclass(frozen=True)
class PublishedOnOffshoreBatches:
    """同刻在岸/离岸报价离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest
    intraday_manifest: ParquetManifest
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def publish_onoffshore_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    quote_rows: Sequence[FxPriceIntraday],
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedOnOffshoreBatches:
```

- 前置校验：`batch_prefix` 匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$` 且不以 `.staging-` 开头（`CODE_ADAPTER_VALUE_INVALID`）；`published_at` 须带时区（`CODE_ADAPTER_RELEASE_INVALID`）；`releases`、`quote_rows` 须为非空非 `str`/`bytes` 序列（`CODE_ADAPTER_VALUE_INVALID`）。
- 固定顺序调用 `publish_parquet_batch`（按 `business_key()` 排序）：
  1. `core.release`（`batch_id=f"{batch_prefix}-release"`）
  2. `fx.price_intraday`（`batch_id=f"{batch_prefix}-intraday"`，强制传 `release_batches=(release_manifest.path,)`）
- `batch_dirs = (release_manifest.path, intraday_manifest.path)`；`PublishError` 与 `GateError` 原样透传。

#### (4) 只读同刻价差派生：`OnOffshoreSpread`、`compute_onoffshore_spread` 与 `OnOffshoreSpreadStore`（拟新增）

```python
@dataclass(frozen=True)
class OnOffshoreSpread:
    """同刻在岸/离岸只读派生价差（绝不回写 Canonical）。"""

    sampled_at_utc: datetime
    onshore_series_id: str
    offshore_series_id: str
    onshore_quote_timestamp: datetime
    offshore_quote_timestamp: datetime
    onshore_quote_timezone: str
    offshore_quote_timezone: str
    onshore_value: float
    offshore_value: float
    onshore_release_id: str
    offshore_release_id: str
    quote_direction: str
    spread_rate: float
    spread_pips: float
    unit: str
    formula: str


def compute_onoffshore_spread(
    onshore: FxPriceIntraday,
    offshore: FxPriceIntraday,
) -> OnOffshoreSpread:
    """纯函数只读派生同刻价差：两侧 sampled_at_utc 必须严格相等、方向均为 cny_per_usd、均为有限正数。"""
```

```python
class OnOffshoreSpreadStore:
    """fx.price_intraday 已提交 Parquet 批次的隔离只读视图（按 as_of 选版 + 严格同刻价差派生）。"""

    def __init__(self) -> None: ...

    @property
    def registry(self) -> tuple[BatchRef, ...]: ...

    def count(self) -> dict[str, int]: ...  # {"quotes": N, "releases": M}

    def load(
        self,
        batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
    ) -> int: ...

    def list_common_instants(
        self,
        *,
        as_of: datetime,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
    ) -> tuple[datetime, ...]: ...

    def spread_at(
        self,
        sampled_at: datetime,
        *,
        as_of: datetime,
    ) -> OnOffshoreSpread: ...

    def spreads_in_window(
        self,
        *,
        as_of: datetime,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
    ) -> tuple[OnOffshoreSpread, ...]: ...
```

- `OnOffshoreSpreadStore` 关键纪律：
  - **只读与批次校验**：每批调用 `parquet_batch.load_batch(d)`（校验清单、Parquet schema、SHA-256 与 `release_batches` 覆盖，`BatchReadError` 原样上抛）；非 `"fx.price_intraday"` 批次抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；支持 `BatchRef` + 等长 `batch_dirs` 校验身份与清单哈希（哈希不符抛 `CODE_ADAPTER_RAW_HASH_MISMATCH`，身份/长度不符抛 `CODE_ADAPTER_VALUE_INVALID`）；
  - **跨批合并冲突 Fail-Closed**：同 `release_id` 签名冲突或同业务键 `(series_id, sampled_at_utc, release_id)` 载荷冲突均抛 `AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, ...)`，加载失败不污染旧内存态与 `registry`；
  - **`as_of` 选版红线**：`as_of` 无时区抛 `CODE_ADAPTER_RELEASE_INVALID`；`sampled_at`/`start_utc`/`end_utc` 无时区或 `start_utc > end_utc` 抛 `CODE_ADAPTER_VALUE_INVALID`；单侧选版仅筛精确 `row.sampled_at_utc == target_utc` 且 `release.available_at <= as_of` 的行，取最新 `available_at`；同 `available_at` 存在多个不同 `content_signature()` → 抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`（绝不按 `release_id` 字典序挑一个）；最新为 `withdrawn` 绝不复活旧值（抛 `CODE_ADAPTER_VALUE_INVALID`）；最新为 `suppressed` 抛 `CODE_ADAPTER_VALUE_INVALID`；任一侧无可见报价抛 `CODE_ADAPTER_BASIS_MISMATCH`（绝不跨时点/跨日/跨月借值）。

### 4.3 Fail-Closed 全景错码映射表（零新增错码）

| Fail-Closed 触发场景 | 触发入口 | 异常类型与精确既有错码常量 |
|---|---|---|
| 原始文件缺失 / 0 字节 / SHA-256 不符 / 符号链接外逃 / `raw_uri` 含私有路径或 `..` | `adapter_base.read_raw_artifact` | `AdapterError`：`CODE_ADAPTER_RAW_MISSING` / `RAW_EMPTY` / `RAW_HASH_MISMATCH` / `SYMLINK_ESCAPE` / `RAW_URI_INVALID` |
| 不支持的 `media_type`（非 CSV/JSON） | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED)` |
| UTF-8 解码错 / CSV 缺表头或重名列 / 空数据 / JSON 语法错 / 逐条缺必填键 | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_PARSE_FAILED)` |
| 非法或未允许 `series_id` / 非法 `quote_direction` / 未知 `unit`（如 `bp`/`pips`/`pct`） / `quote_timestamp` 偏移与 `quote_timezone` 矛盾 / 冗余 `sampled_at_utc` 不等 | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_BASIS_MISMATCH)` |
| 时区无法解析（非 IANA 如 `Mars/Olympus`/`CST`）/ 无时区 `quote_timestamp` / `0` 或负价格 / `NaN`/`Inf`/`bool`/溢出/含 `%` / `withdrawn` 或 `suppressed` 带值 | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_VALUE_INVALID)` |
| 报价超出 `expected_month` 自然月 | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH)` |
| 同一归档内重复逻辑键 `(series_id, sampled_at_utc)`（含异时区同瞬时写法） | `parse_onoffshore_quote_archive` | `AdapterError(CODE_ADAPTER_DUPLICATE_RECORD)` |
| 两侧 `sampled_at_utc` 不等（1 秒 / 30 分钟 / 跨日 / 跨月）/ 缺一侧 / 非 `cny_per_usd` 或两侧方向不同 / 加载非 `fx.price_intraday` 批次 | `compute_onoffshore_spread` / `OnOffshoreSpreadStore` | `AdapterError(CODE_ADAPTER_BASIS_MISMATCH)` |
| 同一 `available_at` 多版本异载荷（`AVAILABLE_AT_AMBIGUOUS` 风格）/ 跨批 `release_id` 或业务键载荷冲突 / `dedup_decision` 同哈希异载荷 | `OnOffshoreSpreadStore` / `dedup_decision` | `AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD)` |
| 最新可见版本为 `withdrawn`（不复活旧值）或 `suppressed` / 价格非有限或非正 / `sampled_at` 无时区 / `start_utc > end_utc` | `compute_onoffshore_spread` / `OnOffshoreSpreadStore` | `AdapterError(CODE_ADAPTER_VALUE_INVALID)` |
| `published_at` 或 `as_of` 无时区 | `publish_onoffshore_archive_batches` / `OnOffshoreSpreadStore` | `AdapterError(CODE_ADAPTER_RELEASE_INVALID)` |
| `BatchRef` 清单哈希不符 | `OnOffshoreSpreadStore.load` | `AdapterError(CODE_ADAPTER_RAW_HASH_MISMATCH)` |

---

## 5. Part C：D6c 复审 3 条 Suggestion 收口明细

严格限定为**测试加固 + 勘误留痕**，不改 `macro_adapter.py` / `safe_adapter.py` / `report_snapshot.py`，不回改历史 D6c `report.md`，既有测试零删除零放宽：

| D6c `review.md` Suggestion | 核实事实 | 本轮收口动作与精确落点 |
|---|---|---|
| **Suggestion 1**：D6c `report.md` §4 deviation 第 1 条称 `fx_section`、`safe_section` 均无顶层 `status` 键（实仅 `_collect_fx` 无，`_collect_safe` 有） | 已实读 `report_snapshot.py:471-504`（`_collect_fx` 用 `flash_status`）与 `L507-558`（`_collect_safe` 返回 `{"status": status, "metrics": metrics}`） | 1. 历史 `.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/report.md` **严禁修改**；<br>2. 在 D6d `report.md` §2.4 勘误留痕中明确写明该事实差异；<br>3. 在 `tests/test_rmb_fx_safe_adapter.py` 末尾新增 1 条 `test_d6d_s1_safe_section_has_top_level_status_and_fx_uses_flash_status`（既有 18 条零放宽）。 |
| **Suggestion 2**：`tests/test_rmb_fx_macro_adapter.py` 的 `_build_world`（`L906-1038`）未全部走归档解析入口，且 `yield_mode="withdrawn"`（`L953-958`）未构造先 `reported` 后 `withdrawn` 覆盖场景 | 已实读 `tests/test_rmb_fx_macro_adapter.py:937-1020`，确认 `y_obs`/`series_rows`/`m_obs` 走 `_obs()`/`_series_row()`/`_monthly_obs()`，且 `yield_mode="withdrawn"` 仅单条 `withdrawn` | 仅加固 `tests/test_rmb_fx_macro_adapter.py`（既有 16 条 `test_d6c_*` 断言零放宽）：<br>1. 重构 `_build_world` 中 `y_obs`、`series_rows`、`m_obs` 全部在 `tmp_path` 落盘 CSV 并经 `read_raw_artifact` + `parse_yield_daily_archive` / `parse_macro_series_archive` / `parse_macro_observation_archive` 解析构造；<br>2. 将 `yield_mode="withdrawn"` 升级为双版本（先 `yield-oct` `reported 4.2800` @ `2026-10-30T20:00+08:00`，后 `yield-oct-wd` `withdrawn` @ `2026-10-31T10:00+08:00`）；<br>3. 末尾新增 2 条回归：`test_d6d_s2_e2e_world_parses_all_macro_and_yield_archives_via_adapter` 与 `test_d6d_s2_yield_withdrawn_supersedes_earlier_reported_without_resurrection`。 |
| **Suggestion 3**：D6c `report.md` §7.1 回填 SHA 说明 | 已实读 D6c `review.md:39` | 无需任何代码或文档改动，在 D6d `report.md` 标明已核实无需动作。 |

---

## 6. Part B 端到端测试设计（`tests/test_rmb_fx_onoffshore_adapter.py`）

### 6.1 延迟导入、归档生成与脱敏约束

- **顶层导入硬约束**：模块顶层**仅**导入 Python 标准库与 `pytest`；全部域模块通过 `_mod(name)`（`importlib.import_module("src.domains.rmb_fx." + name)`）延迟导入，确保负向对照 A 移除 `onoffshore_adapter.py` 时零 collection error、14 条 `test_d6d_*` 逐条精准 `failed`。
- **归档样例**：全部 2026-10 路透/CFETS 风格 CSV/JSON 归档均在 `tmp_path` 现场生成，零外网；逻辑 `raw_uri` 统一 `archive://rmb-fx/2026-10/onoffshore/...`，来源 URL 使用公开权威域名（如 `https://www.chinamoney.com.cn/chinese/bkccpr/`、`https://www.reuters.com/markets/currencies/`）；测试私有路径拒收样例须运行时分段拼接构造，交付前通过 `check_redaction` 零命中校验。

### 6.2 2026-10 同刻价差端到端测试数据锚点表

| 采样 UTC 瞬时 | 在岸 `fx.usd_cny`（时点 / 时区 / 报价） | 离岸 `fx.usd_cnh`（时点 / 时区 / 报价） | 预期结果（`usd_cnh - usd_cny`） | 验证点 |
|---|---|---|---|---|
| `2026-10-15T08:30:00+00:00` | `2026-10-15T16:30:00+08:00` / `Asia/Shanghai` / `7.1200` | `2026-10-15T16:30:00+08:00` / `Asia/Hong_Kong` / `7.1265` | `spread_rate = +0.0065`，**`spread_pips = +65.0`** | 离岸高于在岸（正价差） |
| `2026-10-22T09:30:00+00:00` | `2026-10-22T17:30:00+08:00` / `Asia/Shanghai` / `7.1320` | `2026-10-22T09:30:00Z` / `UTC` / `7.1240` | `spread_rate = -0.0080`，**`spread_pips = -80.0`** | 在岸高于离岸（负价差）+ 跨时区同瞬时等价 |
| `2026-10-29T08:30:00+00:00` | `2026-10-29T16:30:00+08:00` / `Asia/Shanghai` / `7.1250` | `2026-10-29T16:30:00+08:00` / `Asia/Hong_Kong` / `7.1250` | `spread_rate = 0.0`，**`spread_pips = 0.0`**（非 `-0.0`） | 恰好相等（平盘归零） |
| `2026-10-30T08:30Z` vs `09:00Z` | `2026-10-30T16:30:00+08:00` / `Asia/Shanghai` / `7.1210` | `2026-10-30T17:00:00+08:00` / `Asia/Hong_Kong` / `7.1290` | **阻断 `CODE_ADAPTER_BASIS_MISMATCH`**，不在 `list_common_instants` | 16:30 CST vs 17:00 HKT 错位 30 分钟绝不拼接 |
| `2026-10-29T09:30:00+00:00`（专项） | `2026-10-29T17:30:00+08:00` / `Asia/Shanghai` / `7.1200` | `2026-10-29T09:30:00Z` / `UTC` / `7.1265`（含 v1/v2/v3 withdrawn 与同刻异载荷分枝） | v1 `+65.0` → v2 `+40.0` → v3 `withdrawn` 拒复活（`VALUE_INVALID`）；同 `available_at` 异载荷 → `AMBIGUOUS_RECORD` | 时区等价 + `as_of` 选版 + 同刻歧义 + 撤回不复活 |

### 6.3 14 条 `test_d6d_*` 用例清单（`tests/test_rmb_fx_onoffshore_adapter.py`）

> 分组设计：**T-01 ~ T-06（6 条）**纯契约/门禁/解析/价差公式/去重单测（不调用 Parquet 发布），**T-07 ~ T-14（8 条）**全部走 Parquet 批次发布/回读/`OnOffshoreSpreadStore`/端到端，确保负向对照 B（回退 `publish.py` + `parquet_batch.py`）精准呈现 `8 failed, 6 passed`。

| # | 用例名 | 覆盖范围与核心断言要点 |
|---|---|---|
| 1 | `test_d6d_intraday_contract_and_gate_validation` | `FxPriceIntraday` 10 字段、`layer`/`object_name`/`object_layer`/`check_object_layer`、三键与 `content_signature`（排除 `source_locator`）；断言 `len(OBJECT_LAYERS) == 8` & `len(CANONICAL_OBJECTS) == 7` 未破；`check_fx_intraday_row` 拦截无时区时间（`NAIVE_DATETIME`）、非 UTC `sampled_at_utc`（`FIELD_INVALID`）、未知时区（`TZ_UNKNOWN`）、`quote_timestamp != sampled_at_utc` 或偏移矛盾（`FIELD_INVALID`）、非正/NaN/Inf 报价（`AMOUNT_INVALID`/`NOT_FINITE`）、非 `reported` 带值（`VALUE_UNEXPECTED`）、空白 `venue`（`FIELD_INVALID`） |
| 2 | `test_d6d_parse_onoffshore_archive_csv_and_json_roundtrip_and_tz_equivalence` | CSV（含空行校验物理行号 `csv:row=N`）与 JSON（`list`/`{records:[...]}`/单对象）解析 2026-10 路透/CFETS 归档；验证 `2026-10-29T17:30:00+08:00`（`Asia/Shanghai`）与 `2026-10-29T09:30:00Z`（`UTC`）归一为完全相同 `sampled_at_utc`；验证 `unit` 白名单、`venue`、`suppressed`/`withdrawn`、`expected_month=2026-10-01` 及额外派生列（`spread_pips`/`spread_bp`/`spread_rate`）被忽略不落盘（精确 10 字段） |
| 3 | `test_d6d_parse_onoffshore_archive_fail_closed_tz_value_direction_unit_and_duplicates` | 不支持 `media_type`（`FORMAT_UNSUPPORTED`）；缺表头/重名列/空归档/JSON 后续缺键（`PARSE_FAILED`）；非法 `series_id`/非法 `quote_direction`/未知 `unit`（`bp`/`pips`/`pct`）/偏移与 `quote_timezone` 矛盾/冗余 `sampled_at_utc` 不等（`BASIS_MISMATCH`）；未知时区（`Mars/Olympus`/`CST`）/无时区 `quote_timestamp`/0/负值/NaN/Inf/bool/`10**400`/`"7.12%"`/`withdrawn` 带值（`VALUE_INVALID`）；跨 `expected_month`（`DATE_OUT_OF_MONTH`）；同归档异时区同瞬时重复键（`DUPLICATE_RECORD`） |
| 4 | `test_d6d_compute_onoffshore_spread_positive_negative_zero_and_tz_equivalent` | 离岸高于在岸（`7.1265 - 7.1200 → +65.0 pips`）、在岸高于离岸（`7.1240 - 7.1320 → -80.0 pips`）、平盘（`7.1250 - 7.1250 → 0.0 pips` 且 `copysign > 0` 非 `-0.0`）、跨时区同瞬时（`09:30Z` vs `17:30+08:00`）保留双方原始时点与时区；断言 `unit == "pips"`、`formula == "usd_cnh - usd_cny"` |
| 5 | `test_d6d_compute_onoffshore_spread_fail_closed_mismatched_instant_direction_and_status` | 时点不等（差 1 秒、16:30 CST vs 17:00 HKT 差 30 分钟、跨日、跨月）、反向 `usd_per_cny`、双侧方向不一、传错序列 → 全部 `BASIS_MISMATCH`；`withdrawn`/`suppressed`、绕过门禁的 NaN/Inf/负值 → `VALUE_INVALID` |
| 6 | `test_d6d_onoffshore_dedup_new_duplicate_and_same_hash_conflict` | `compute_content_signature` + `dedup_decision`：首次 `DEDUP_NEW`、异 `release_id` 重解析同归档 `DEDUP_DUPLICATE`、同 `raw_sha256` 异报价载荷 → `CODE_ADAPTER_AMBIGUOUS_RECORD` |
| 7 | `test_d6d_parquet_contract_roundtrip_and_requires_release` | 断言 `"fx.price_intraday"` 在 `SCHEMAS["fx.price_intraday"]["v1"]`（精确 10 列等于 `FxPriceIntraday` 字段）、在 `ROW_GATES`、在 `REQUIRES_RELEASE`；无 `release_batches` 报 `PublishError("RELEASE_REF_MISSING")`、漏覆盖报 `RELEASE_COVERAGE_MISSING`；`publish_onoffshore_archive_batches` 落盘后经 `read_manifest` / `load_batch` / `read_rows` 回读验证且 Parquet schema 零派生列 |
| 8 | `test_d6d_publish_onoffshore_archive_batches_fail_closed` | 非法 `batch_prefix`（`.staging-x`/空/含斜杠）、空 `releases`/空 `quote_rows` → `VALUE_INVALID`；无时区 `published_at` → `RELEASE_INVALID`；重复 `batch_prefix` 原样透传 `PublishError("BATCH_EXISTS")` |
| 9 | `test_d6d_store_load_batch_ref_isolation_and_conflict_fail_closed` | `OnOffshoreSpreadStore.load` 路径与 `BatchRef`+`batch_dirs` 双向加载；空列表（`VALUE_INVALID`）、非 `fx.price_intraday` 批次如 `fx.price_month_end`（`BASIS_MISMATCH`）、篡改 `BatchRef` 清单哈希（`RAW_HASH_MISMATCH`）、跨批 `release_id` 或业务键载荷冲突（`AMBIGUOUS_RECORD`），且失败后旧内存态与 `registry` 原子保持不变 |
| 10 | `test_d6d_store_strict_simultaneous_pairing_no_cross_time_day_or_month_stitching` | 含 16:30 CST 仅在岸 + 17:00 HKT 仅离岸、跨日仅单侧、跨月仅单侧、以及 `2026-10-29T17:30+08:00` 与 `2026-10-29T09:30Z` 真同刻双侧；断言 `list_common_instants` 仅含唯一真同刻瞬时；查询任一错位/缺侧瞬时均抛 `BASIS_MISMATCH`；用 `+08:00` 或 `Z` 查询真同刻瞬时均得 `+65.0 pips` |
| 11 | `test_d6d_store_as_of_versioning_same_available_at_ambiguous_and_withdrawn_no_resurrection` | 多版本 `as_of` 演进（不可见 `BASIS_MISMATCH` → v1 `+65.0` → v2 `+40.0` → v3 `withdrawn` 拒复活 `VALUE_INVALID`）；`suppressed` → `VALUE_INVALID`；同 `available_at` 异载荷双版本 → `AMBIGUOUS_RECORD`（同载荷不冲突）；naive `as_of` → `RELEASE_INVALID`；naive `sampled_at` → `VALUE_INVALID` |
| 12 | `test_d6d_e2e_2026_10_reuters_cfets_simultaneous_spread_archive_to_store` | 完整 2026-10 离线闭环（`read_raw_artifact` 带 `archive_root`+`expected_raw_sha256` → `build_release_from_artifact` → `parse_onoffshore_quote_archive` → `dedup_decision` → `publish_onoffshore_archive_batches` → `OnOffshoreSpreadStore.load` → `spreads_in_window`）：精确产出 `+65.0`、`-80.0`、`0.0` 三条同刻价差，同时排除 `10-30 16:30/17:00` 错位收盘对 |
| 13 | `test_d6d_e2e_determinism_and_report_layer_zero_interference` | 双独立 `tmp_path` 重跑全闭环，断言 `rows.parquet`、`manifest.json`、`OnOffshoreSpread` 逐字节完全一致；断言 `report_snapshot.RELEASE_GATE_TABLE_V1` 未变且 `onoffshore_adapter` 未导入 `report_snapshot` / `renderer` |
| 14 | `test_d6d_raw_artifact_security_symlink_escape_and_private_uri_rejected` | 经 `read_raw_artifact` 拦截符号链接外逃（`SYMLINK_ESCAPE`）、篡改 SHA-256（`RAW_HASH_MISMATCH`）与私有路径 `raw_uri`（`RAW_URI_INVALID`，运行时分段构造），阻断期间未生成任何批次；随后合法归档正常走通 `publish_onoffshore_archive_batches` + `OnOffshoreSpreadStore` |

---

## 7. 测试与附录 A 计数精确推算

### 7.1 测试分组精确计数（十组基线 + 新增组 = 11 组）

| 组别 | 测试范围 | `e34d9ed4` 基线 | 本任务新增 | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py`（零改动） | 7 | +0 | **7** |
| ② | `tests/test_rmb_fx_renderer.py`（零改动） | 20 | +0 | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py`（零改动） | 39 | +0 | **39** |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13，零改动） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_spec_traceability.py`（零改动） | 12 | +0 | **12** |
| ⑥ | `tests/test_rmb_fx_fx_adapter.py`（零改动） | 19 | +0 | **19** |
| ⑦ | `tests/test_rmb_fx_safe_adapter.py`（Part C 建议 1：`+1` 条 `test_d6d_s1_*`） | 18 | **+1** | **19** |
| ⑧ | `tests/test_rmb_fx_macro_adapter.py`（Part C 建议 2：`_build_world` 加固 + `+2` 条 `test_d6d_s2_*`） | 16 | **+2** | **18** |
| ⑨ | **新增**：`tests/test_rmb_fx_onoffshore_adapter.py`（14 条 `test_d6d_*`） | 0 | **+14** | **14** |
| ⑩ | `tests/test_rmb_fx_*.py`（CI Step 6） | 364 | **+17** | **381** |
| ⑪ | `tests/` 全量（CI Step 7，含 25 条非 `rmb_fx` 用例） | 389 | **+17** | **406** |

自洽校验：`18 + 1 = 19`；`16 + 2 = 18`；`1 + 2 + 14 = 17`；`364 + 17 = 381`；`389 + 17 = 406`；`406 - 381 = 25`。

### 7.2 规范附录 A 分类精确计数

| 类别 | `e34d9ed4` 基线 | 本任务新增 | 同步后精确总数 | 说明 |
|---|---:|---:|---:|---|
| `模块路径` | 18 | **+1** | **19** | 新增 `onoffshore_adapter.py` |
| `对象与字段` | 26 | **+4** | **30** | 新增 `FxPriceIntraday`、`SCHEMAS["fx.price_intraday"]["v1"]`、`OnOffshoreSpread`、`PublishedOnOffshoreBatches`（既有 `REQUIRES_RELEASE` 原地更新） |
| `枚举与常量` | 34 | **+6** | **40** | 新增 `PHASE1B_OBJECT_LAYERS`、`INTRADAY_OBJECT`、`DEFAULT_ONOFFSHORE_SERIES`、`ONOFFSHORE_QUOTE_UNIT_ALIASES`、`ONOFFSHORE_SPREAD_FORMULA`、`ONOFFSHORE_SPREAD_UNIT` |
| `错码` | 209 | **+0** | **209** | 零新增错码（`onoffshore_adapter.py` 为 0，`gates.py` 维持 26，`adapter_base.py` 维持 14） |
| `公式与门禁` | 41 | **+6** | **47** | 新增 `def check_fx_intraday_row`、`def parse_onoffshore_quote_archive`、`def compute_onoffshore_spread`、`def publish_onoffshore_archive_batches`、`OnOffshoreSpreadStore.spread_at`、`OnOffshoreSpreadStore.spreads_in_window` |
| **合计** | **328** | **+17** | **345** | `19 + 30 + 40 + 209 + 47 = 345` |

---

## 8. 规范同步清单（`docs/spec/unified_spec_v1_1.md`）

严格遵守 `tests/test_rmb_fx_spec_traceability.py`（零改动）全部护栏规则：模块路径双向一致、全文 `*.py:line` 有效且不越界、附录零重复、符号/字段/错码在声明行段命中、`def <fn>` 在对应 `§` 正文章节命中、`suggest_appendix_updates(...) == []`、`check_redaction == []`。

### 8.1 正文最小同步（不改既有 Phase 1a 业务口径）

1. **§2.2（现 `L50-52`）**：
   - 将 Phase 1b 离线解析适配器清单更新为：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`、`onoffshore_adapter.py`（均为纯离线本地归档解析/只读派生，不含外网抓取）；
   - 将文件总数更新为：`（19 个文件，含 Phase 1b 纯离线归档解析适配器 5 个）`。
2. **§2.2.1（现 `L58`）**：
   - 将 `parquet_batch.py:497` 同步更新为 `parquet_batch.py` 扩展后 `_canonical_batch_dir` 的 `return root / dataset / batch_id` 实测行号。
3. **§2.3（现 `L70`）**：
   - 依赖方向约束补充 `onoffshore_adapter.py`（只依赖标准库与 Canonical 发布 / 只读口径契约，不导入报告层或渲染层，不执行任何外网 I/O）。
4. **§3.1（现 `L76-88`）**：
   - 保持 Phase 1a Canonical 7 对象表完整，在表下补充一条 Phase 1b 扩展对象说明：`fx.price_intraday`（10 列，属 `REQUIRES_RELEASE`，行级门禁 `check_fx_intraday_row`，`sampled_at_utc` 与 `quote_timestamp` 以带偏移量 ISO-8601 `VARCHAR` 落盘，不落派生价差列；`PHASE1B_OBJECT_LAYERS` 登记，保持 Phase 1a `OBJECT_LAYERS` 8 项基线不变）。（**显式写出 `check_fx_intraday_row`**，满足 `§3.1` 章节归属校验。）
5. **§8.3.1（现 `L259-265`）**：
   - 标题扩展为 `### 8.3.1 Phase 1b 离线解析适配器进展（Task D6a–D6d，纯离线）`；
   - 新增 D6d 落地说明，**显式写出全部新入口函数名**（满足 `§8` 章节归属校验）：`onoffshore_adapter.py`（`parse_onoffshore_quote_archive`、`compute_onoffshore_spread`、`publish_onoffshore_archive_batches`、`OnOffshoreSpreadStore`），明确复用 `adapter_base.py` 既有 14 个受控错码、新增 `fx.price_intraday`（仅落单侧原始报价，不落派生列）、严格 `sampled_at_utc` 相等与 `usd_cnh - usd_cny`（`pips`，1 pip = `0.0001`）、且不修改冻结报告门禁表 `RELEASE_GATE_TABLE_V1`；
   - 更新「仍未授权」清单：移除同刻在岸/离岸价差离线解析（D6d），保留外网抓取 / 重试 / 调度、生产目录写入、镜像构建与定时任务。

### 8.2 附录 A 新增行清单（+17 行，追加于表末 `L601` 之后）与原地/位移同步清单

**新增 17 行（`<l>` / `<s-e>` 须于代码定稿后按最终源码 AST 精确填入）**：

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处模板 |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/onoffshore_adapter.py` | 路透/CFETS 同刻在岸/离岸汇率纯离线归档解析、标准 Parquet 批次发布与只读同刻价差派生 | `src/domains/rmb_fx/onoffshore_adapter.py:1` |
| 对象与字段 | §3 | `FxPriceIntraday`（10 字段） | `series_id`、`sampled_at_utc`、`release_id`、`quote_timestamp`、`quote_timezone`、`quote_direction`、`value`、`status`、`source_locator`、`venue` | `src/domains/rmb_fx/contracts.py:<s-e>` |
| 对象与字段 | §3 | `SCHEMAS["fx.price_intraday"]["v1"]`（10 列） | `series_id`:VARCHAR、`sampled_at_utc`:VARCHAR、`release_id`:VARCHAR、`quote_timestamp`:VARCHAR、`quote_timezone`:VARCHAR、`quote_direction`:VARCHAR、`value`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`venue`:VARCHAR | `src/domains/rmb_fx/parquet_batch.py:<s-e>` |
| 对象与字段 | §3 | `OnOffshoreSpread`（16 字段） | `sampled_at_utc`、`onshore_series_id`、`offshore_series_id`、`onshore_quote_timestamp`、`offshore_quote_timestamp`、`onshore_quote_timezone`、`offshore_quote_timezone`、`onshore_value`、`offshore_value`、`onshore_release_id`、`offshore_release_id`、`quote_direction`、`spread_rate`、`spread_pips`、`unit`、`formula` | `src/domains/rmb_fx/onoffshore_adapter.py:<s-e>` |
| 对象与字段 | §3 | `PublishedOnOffshoreBatches`（4 字段） | `release_manifest`、`intraday_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/onoffshore_adapter.py:<s-e>` |
| 枚举与常量 | §3 | `PHASE1B_OBJECT_LAYERS` | `fx.price_intraday`（Phase 1b 扩展 Canonical 层映射，保持 Phase 1a `OBJECT_LAYERS` 8 项冻结不变） | `src/domains/rmb_fx/contracts.py:<l>` |
| 枚举与常量 | §3 | `INTRADAY_OBJECT` | `fx.price_intraday` | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 枚举与常量 | §3 | `DEFAULT_ONOFFSHORE_SERIES` | `fx.usd_cny`、`fx.usd_cnh`（同刻在岸/离岸默认序列白名单） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 枚举与常量 | §4 | `ONOFFSHORE_QUOTE_UNIT_ALIASES` | `cny_per_usd`、`rate`、`spot_rate`（同刻报价可选单位白名单，拒 `bp`/`pips`/`pct` 静默换算） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 枚举与常量 | §6 | `ONOFFSHORE_SPREAD_FORMULA` | `usd_cnh - usd_cny`（固定方向，不做百分比） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 枚举与常量 | §6 | `ONOFFSHORE_SPREAD_UNIT` | `pips`（1 pip = 0.0001 CNY/USD，即差值乘 10000） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 公式与门禁 | §3.1 | `def check_fx_intraday_row` | `fx.price_intraday` 行级门禁（UTC 瞬时、IANA 时区偏移一致、报价方向与状态-正值校验） | `src/domains/rmb_fx/gates.py:<l>` |
| 公式与门禁 | §8 | `def parse_onoffshore_quote_archive` | 同刻在岸/离岸报价离线归档解析（CSV/JSON、时区归一、不落派生列、经 `gates.check_fx_intraday_row` 复核） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 公式与门禁 | §8 | `def compute_onoffshore_spread` | 同刻在岸/离岸纯函数只读价差派生（`sampled_at_utc` 严格相等、`cny_per_usd`、`usd_cnh - usd_cny` 转 `pips`） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 公式与门禁 | §8 | `def publish_onoffshore_archive_batches` | 串联 `publish_parquet_batch` 按 `core.release` → `fx.price_intraday` 顺序原子发布标准 Parquet 批次 | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 公式与门禁 | §8 | `OnOffshoreSpreadStore.spread_at` | 只读视图按 `as_of` 选版并在精确 `sampled_at_utc` 上派生同刻价差（同刻异载荷 Fail-Closed、撤回不复活、绝不跨时点拼接） | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |
| 公式与门禁 | §8 | `OnOffshoreSpreadStore.spreads_in_window` | 只读视图在指定 UTC 窗口内枚举两侧共同瞬时并逐点派生 `OnOffshoreSpread` | `src/domains/rmb_fx/onoffshore_adapter.py:<l>` |

**原地/位移同步的既有附录 A 行（全部以最终源码 AST 实算为准）**：
- `contracts.py`（19 条）：**0 位移**；
- `gates.py`（28 条）：**0 位移**（若实现阶段发生意外位移须按 AST 同步）；
- `publish.py`（6 条错码，原 `L90/108/116/126/139/194`）：按最终 AST 同步行号；
- `parquet_batch.py`：
  - `REQUIRES_RELEASE`（原 `L180-187`）：口径值补充 `fx.price_intraday`，并按最终 AST 更新起止行段；
  - 27 条既有错码（原 `L318..L915`）：按最终 AST 全部同步行号。

---

## 9. 负向对照方案（三组独立 `mktemp -d` 副本，零主工作区污染）

所有负向对照严禁修改主工作区文件，必须在独立 `mktemp -d` 副本与冻结镜像下执行并在末尾立即 `rm -rf` 清理：

### 9.1 对照 A：删除 `onoffshore_adapter.py` → `test_rmb_fx_onoffshore_adapter.py` 全部精准 `failed`（零 collection error）

```bash
TMP_A=$(mktemp -d /tmp/negctl_d6d_a.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_A"/
rm -f "$TMP_A/src/domains/rmb_fx/onoffshore_adapter.py"

docker run --rm --network none -v "$TMP_A":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_onoffshore_adapter.py"; echo "NEGCTL_A_EXIT=$?"

rm -rf "$TMP_A"
```

- **期望输出**：精确 **`14 failed`**（`0 passed, 0 skipped, 0 errors`），退出码 **`NEGCTL_A_EXIT=1`**，**零 collection error**。

### 9.2 对照 B：回退 `publish.py` 与 `parquet_batch.py` 至 `e34d9ed4` → Parquet 发布/存储/端到端精准 `failed`

```bash
TMP_B=$(mktemp -d /tmp/negctl_d6d_b.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_B"/
git -C "$TMP_B" checkout e34d9ed4c37fc564d2557cdeb83975d9206ca08b -- \
  src/domains/rmb_fx/publish.py src/domains/rmb_fx/parquet_batch.py

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_onoffshore_adapter.py"; echo "NEGCTL_B_EXIT=$?"

rm -rf "$TMP_B"
```

- **期望输出**：精确 **`8 failed, 6 passed`**（`0 skipped, 0 errors`，`NEGCTL_B_EXIT=1`）——T-01~T-06（纯契约/门禁/解析/公式/去重）全部通过，T-07~T-14（Parquet 契约/发布/只读视图/端到端）因缺失 `fx.price_intraday` 的 `SCHEMAS`/`ROW_GATES`/`REQUIRES_RELEASE` 精准失败（`UNSUPPORTED_OBJECT`）。

### 9.3 对照 C：回退 `docs/spec/unified_spec_v1_1.md` 至 `e34d9ed4` → `test_rmb_fx_spec_traceability.py` 精准失败

```bash
TMP_C=$(mktemp -d /tmp/negctl_d6d_c.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_C"/
git -C "$TMP_C" checkout e34d9ed4c37fc564d2557cdeb83975d9206ca08b -- docs/spec/unified_spec_v1_1.md

docker run --rm --network none -v "$TMP_C":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"; echo "NEGCTL_C_EXIT=$?"

rm -rf "$TMP_C"
```

- **期望输出**：精确 **`2 failed, 10 passed`**（`0 skipped, 0 errors`，`NEGCTL_C_EXIT=1`），精准失败于：
  1. `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（捕获附录 A 缺失新模块 `onoffshore_adapter.py`）；
  2. `test_d5_1_appendix_a_symbol_and_range_hits`（捕获 `publish.py` 与 `parquet_batch.py` 行号漂移）。
  （零新增错码且核心文件仅增行未删行，故 `test_d5_1_ast_error_codes_bidirectional_parity` 与 `test_d5_1_all_line_refs_valid_and_in_bounds` 仍通过。）

---

## 10. 验收标准（AC-1 ~ AC-13）

`report.md` 必须严格逐条沿用 `AC-1` ~ `AC-13` 原始编号，**严禁合并、删减或重排**，每条须附真实可复现命令与输出证据：

- **AC-1（路径范围与禁改边界）**：`git diff --name-only e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD` 仅落于允许 10 处路径（且 `request.md` 与 `plan.md` 零改动）；14 个禁改既有源码模块（10 个 Phase 1a 核心/视图/报告模块含 `report_snapshot.py`/`renderer.py` + 4 个 Phase 1b 既有适配器含 `adapter_base.py`/`fx_adapter.py`/`safe_adapter.py`/`macro_adapter.py`）零改动；其余 27 个既有测试文件（**含 `tests/test_rmb_fx_spec_traceability.py`、`tests/test_rmb_fx_contracts.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_fx_adapter.py`**）及 `tests/fixtures/` 零改动；`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`（含 D6a/D6b/D6c 全部归档）零改动；零新增第三方依赖；`grep` 检查 `onoffshore_adapter.py` 与 4 个微扩核心模块零网络库导入与调用。
- **AC-2（六项决策 D6d-1 ~ D6d-6 落地）**：方案 A 落地 `FxPriceIntraday`（`fx.price_intraday`）与单一新模块 `onoffshore_adapter.py`；不接入报告层（`RELEASE_GATE_TABLE_V1` 零改动）；严格 `sampled_at_utc` 相等；固定公式 `usd_cnh - usd_cny`（`pips`，不做百分比，Canonical 不落派生列）；零新增错码（`scan_error_codes_ast(onoffshore_adapter.py) == {}`，全仓错码维持 `209`）；`OBJECT_LAYERS` 维持 8 项、`CANONICAL_OBJECTS` 维持 7 项、`PHASE1B_OBJECT_LAYERS` 兼容 `object_layer` / `check_object_layer`。
- **AC-3（Canonical 契约、行门禁与 Parquet 批次发布完备性）**：`FxPriceIntraday` 10 字段、`check_fx_intraday_row`、`ROW_GATES["fx.price_intraday"]`、`SCHEMAS["fx.price_intraday"]["v1"]`（10 列）、`"fx.price_intraday" in REQUIRES_RELEASE` 全部就位；`publish_onoffshore_archive_batches` 按 `core.release` → `fx.price_intraday` 发布并通过 `read_manifest`/`load_batch`/`read_rows` 回读验证；缺 `release_batches` 报 `RELEASE_REF_MISSING`、重复前缀报 `BATCH_EXISTS`。
- **AC-4（离线归档解析与 Fail-Closed 完备性）**：`parse_onoffshore_quote_archive` 支持 CSV（`reader.line_num` 物理行号，空行不偏移）与 JSON（逐条必填键、严格 `parse_constant`），验证时区等价归一（`09:30Z == 17:30+08:00`）、派生列忽略不落盘，且全量覆盖非法时区、无时区、偏移与 IANA 时区矛盾、非有限/零/负价格、非法 `quote_direction`、未知 `unit`（拒 `bp`/`pips`/`pct`）、跨 `expected_month`、异时区同瞬时重复逻辑键等 Fail-Closed 错码。
- **AC-5（只读同刻价差派生与绝不跨时点拼接）**：`compute_onoffshore_spread` 与 `OnOffshoreSpreadStore` 验证正价差（`+65.0 pips`）、负价差（`-80.0 pips`）、零价差（`0.0 pips` 非 `-0.0`）与跨时区同瞬时配对；严格拦截 1 秒 / 30 分钟（`16:30 CST` vs `17:00 HKT`）/ 跨日 / 跨月错位与缺一侧（`CODE_ADAPTER_BASIS_MISMATCH`），绝不跨时点/跨日/跨月拼接；拒收 `usd_per_cny` 或方向不一致（`CODE_ADAPTER_BASIS_MISMATCH`）。
- **AC-6（只读视图 `as_of` 选版、同刻歧义、撤回不复活与去重）**：`OnOffshoreSpreadStore` 验证 `BatchRef` 防篡改、非 `fx.price_intraday` 批次拦截、跨批冲突与失败回滚保持旧态；验证 `as_of` 版本演进、同 `available_at` 异载荷抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`（绝不字典序择真）、`withdrawn` 绝不复活旧值（`CODE_ADAPTER_VALUE_INVALID`）、`suppressed` 阻断；`compute_content_signature` + `dedup_decision` 验证 `new` / `deduplicated` / 同哈希异载荷阻断。
- **AC-7（2026-10 路透/CFETS 离线端到端闭环、安全拦截与确定性）**：`tests/test_rmb_fx_onoffshore_adapter.py` 14 条 `test_d6d_*`（延迟导入、全 `tmp_path` 生成）全绿；完整闭环精准输出 `+65.0` / `-80.0` / `0.0` 三条价差并排除 `10-30 16:30/17:00` 错位对；双独立目录重跑 `rows.parquet`/`manifest.json`/`OnOffshoreSpread` 逐字节一致；`read_raw_artifact` 拦截符号链接外逃、篡改哈希与私有路径 `raw_uri`；确认报告层零干扰。
- **AC-8（Part C D6c 复审 3 条 Suggestion 收口）**：`tests/test_rmb_fx_safe_adapter.py` 新增 1 条 `test_d6d_s1_*` 通过（19 passed，既有 18 条零放宽）；`tests/test_rmb_fx_macro_adapter.py` 完成 `_build_world` 全归档解析加固、`yield_mode="withdrawn"` 双版本不复活升级与 2 条 `test_d6d_s2_*` 通过（18 passed，既有 16 条零放宽）；D6d `report.md` §2.4 记 D6c deviation #1 勘误且历史 D6c 归档零改动；Suggestion 3 确认无需动作。
- **AC-9（负向对照 A / B / C 精准生效）**：在独立 `mktemp -d` 副本执行并清理：对照 A 精确 `14 failed`（`NEGCTL_A_EXIT=1`，0 collection error）；对照 B 精确 `8 failed, 6 passed`（`NEGCTL_B_EXIT=1`）；对照 C 精确 `2 failed, 10 passed`（`NEGCTL_C_EXIT=1`）；临时副本零残留，主工作区零污染。
- **AC-10（本地隔离十一组测试全绿与精确计数）**：在冻结镜像 `--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp` 下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`，精确计数：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / `spec_traceability` **12** / `fx_adapter` **19** / `safe_adapter` **19** / `macro_adapter` **18** / 新增 `onoffshore_adapter` **14** / `tests/test_rmb_fx_*.py` **381** / `tests/` 全量 **406**。
- **AC-11（规范 v1.1 同步与追踪 CI 全绿）**：`docs/spec/unified_spec_v1_1.md` 完成 §2.2 / §2.2.1 / §2.3 / §3.1 / §8.3.1 与附录 A 更新（总行 `328 → 345`，精确分类：`模块路径 19 / 对象与字段 30 / 枚举与常量 40 / 错码 209 / 公式与门禁 47`），`publish.py` / `parquet_batch.py` 全部位移行号与新增 17 行均与最终 AST 对齐，`tests/test_rmb_fx_spec_traceability.py` 零改动精确 `12 passed` 且 `suggest_appendix_updates(...) == []`。
- **AC-12（全量脱敏红线零命中）**：全部新增/修改实现文件、`git diff e34d9ed4..impl_sha` 以及本轮 `request.md`、`plan.md`、`report.md` 经 `check_redaction` 扫描均为 `[]`。
- **AC-13（双绿 CI 门槛、交付拆分与合并纪律）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`impl_sha` 与 `report_sha` 严格分离（`impl_sha..report_sha` 仅改动 `.ai/tasks/20261215-rmb-fx-adapter-onoffshore/`）；`report.md` 严格沿用 `AC-1` ~ `AC-13` 原始编号、含手写四段（`plan_decisions` / `new_modules` / `negative_control` / `deviations`）并遵守 append-only 纪律；作者 `hermes <hermes@local>`，评审方 `agy <agy@local>`；合并仅由用户明确授权后保留 **merge commit**（禁止 squash merge）。

---

## 11. 本地验证命令与期望输出

全部命令在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`（不挂载生产数据目录）下针对 `impl_sha` 执行：

```bash
# 0. 记录 40 位 impl_sha、改动文件列表与容器依赖版本
git rev-parse HEAD
git diff --name-only e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD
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

# 7. SAFE 适配器测试（Part C 建议 1 +1；期望：19 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py"

# 8. 宏观与 10Y 利差适配器测试（Part C 建议 2 加固 +2；期望：18 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_macro_adapter.py"

# 9. 新增同刻在岸/离岸价差测试（期望：14 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_onoffshore_adapter.py"

# 10. rmb_fx 全量回归（对应 CI Run rmb_fx tests；期望：381 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 11. 仓库全量回归（对应 CI Run full test suite；期望：406 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"

# 12. 禁改边界零改动检查 + 零网络导入检查
git diff --name-only e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD -- \
  requirements.txt .github/workflows/ci.yml tests/fixtures/ \
  tests/test_rmb_fx_spec_traceability.py tests/test_rmb_fx_contracts.py \
  tests/test_rmb_fx_report_snapshot.py tests/test_rmb_fx_renderer.py \
  tests/test_rmb_fx_fx_adapter.py \
  src/domains/rmb_fx/__init__.py src/domains/rmb_fx/adapter_base.py \
  src/domains/rmb_fx/fx_adapter.py src/domains/rmb_fx/fx_monthly.py \
  src/domains/rmb_fx/macro_adapter.py src/domains/rmb_fx/monthly.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/renderer.py \
  src/domains/rmb_fx/report_snapshot.py src/domains/rmb_fx/safe_adapter.py \
  src/domains/rmb_fx/safe_view.py src/domains/rmb_fx/versioning.py \
  src/domains/rmb_fx/view.py src/domains/rmb_fx/yield_spread.py
git diff --name-only e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD -- tests/ \
  | grep -Ev '^tests/(test_rmb_fx_onoffshore_adapter|test_rmb_fx_macro_adapter|test_rmb_fx_safe_adapter)\.py$' \
  || echo "ONLY_ALLOWED_TEST_FILES"
git diff --name-only e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD -- .ai/ \
  | grep -Ev '^\.ai/tasks/20261215-rmb-fx-adapter-onoffshore/' || echo "ONLY_CURRENT_TASK_DIR"
grep -rnE "socket|urllib|requests|httpx|aiohttp|\bhttp\b" \
  src/domains/rmb_fx/onoffshore_adapter.py src/domains/rmb_fx/contracts.py \
  src/domains/rmb_fx/gates.py src/domains/rmb_fx/publish.py src/domains/rmb_fx/parquet_batch.py \
  || echo "NO_NET_MATCH"

# 13. 附录 A 分类计数核验 + suggest_appendix_updates 为空 + 全量脱敏扫描（含 diff 与 .ai 文档）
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
expected = {"模块路径": 19, "对象与字段": 30, "枚举与常量": 40, "错码": 209, "公式与门禁": 47}
assert len(rows) == 345 and dict(counts) == expected, (len(rows), dict(counts))
ast_codes = scan_error_codes_ast(Path("src/domains/rmb_fx"))
assert len(ast_codes.get("adapter_base.py", {})) == 14
assert len(ast_codes.get("gates.py", {})) == 26
assert len(ast_codes.get("onoffshore_adapter.py", {})) == 0
assert sum(len(v) for v in ast_codes.values()) == 209
suggestions = suggest_appendix_updates(spec_path, Path("src/domains/rmb_fx"))
assert suggestions == [], suggestions
print("APPENDIX_COUNT_OK 345 err=209 SUGGESTIONS_EMPTY")

targets = [
    spec_path,
    Path("src/domains/rmb_fx/contracts.py"),
    Path("src/domains/rmb_fx/gates.py"),
    Path("src/domains/rmb_fx/publish.py"),
    Path("src/domains/rmb_fx/parquet_batch.py"),
    Path("src/domains/rmb_fx/onoffshore_adapter.py"),
    Path("tests/test_rmb_fx_onoffshore_adapter.py"),
    Path("tests/test_rmb_fx_macro_adapter.py"),
    Path("tests/test_rmb_fx_safe_adapter.py"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/request.md"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/plan.md"),
]
report = Path(".ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/report.md")
if report.is_file():
    targets.append(report)
for target in targets:
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
diff_text = subprocess.check_output(
    ["git", "diff", "e34d9ed4c37fc564d2557cdeb83975d9206ca08b..HEAD"], text=True
)
diff_hits = check_redaction(diff_text)
assert not diff_hits, f"impl_diff: {diff_hits}"
print("REDACTION_CLEAN")
'
```

---

## 12. 交付与评审纪律

### 12.1 提交拆分与 PR 流程

1. **实现提交（`impl_sha`）**：仅包含 9 个允许实现/测试/规范文件：
   - `src/domains/rmb_fx/contracts.py`
   - `src/domains/rmb_fx/gates.py`
   - `src/domains/rmb_fx/publish.py`
   - `src/domains/rmb_fx/parquet_batch.py`
   - `src/domains/rmb_fx/onoffshore_adapter.py`
   - `tests/test_rmb_fx_onoffshore_adapter.py`
   - `tests/test_rmb_fx_macro_adapter.py`
   - `tests/test_rmb_fx_safe_adapter.py`
   - `docs/spec/unified_spec_v1_1.md`
   （建议提交信息：`feat(rmb_fx): add simultaneous onshore/offshore FX spread offline adapter, fx.price_intraday contract and close D6c review items (Task D6d)`）。第 9 节全部负向对照与第 11 节全部本地隔离测试均针对 `impl_sha` 执行并记录完整 40 位 SHA。
2. **报告提交（`report_sha`）**：在 `impl_sha` 之上单独提交 `.ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/` 交接产物（含 `report.md`，**严禁**回改 `request.md` 与 `plan.md`；建议提交信息：`docs(ai): round-01 implementation report for 20261215-rmb-fx-adapter-onoffshore`）。确保 `git diff --name-only impl_sha..report_sha` 仅含该任务目录文件，符合 `.ai/policies/ci-gate.md` §2.3。
3. **PR 与合并纪律**：推送 `feat/rmb-fx-adapter-onoffshore` 并创建面向 `main` 的 PR；待 GitHub Actions `CI / test` 在最新 `pr_head_sha` 双步骤跑绿（`381 passed` / `406 passed`）后交 `agy` 独立评审并撰写 `review.md`；**合并仅由用户明确授权后保留 merge commit**（禁止 squash merge；若为 draft PR，须经 GraphQL `markPullRequestReadyForReview` 转 ready 再合并）。

### 12.2 `report.md` 必备手写四段与 Append-Only 纪律

`report.md` 除元信息、完整 40 位 SHA、十一组隔离测试原始输出与 `AC-1` ~ `AC-13` 逐条对账表外，必须包含以下 4 个手写具名段落（不可省略或合并）：
1. **`plan_decisions`**：逐条确认 D6d-1 ~ D6d-6 的最终落地签名与行为；
2. **`new_modules`**：概述 4 个核心文件的最小扩展、`onoffshore_adapter.py` 导出接口、Part C 测试加固与 §2.4 勘误留痕（D6c `report.md` §4 deviation #1 实核差异与 Suggestion 3 无需动作），以及附录 A `328 → 345` 实测分类计数与行号同步结果；
3. **`negative_control`**：记录对照 A、B、C 在独立 `mktemp -d` 副本的真实命令、退出码、精准失败用例清单与清理确认；
4. **`deviations`**：如实披露实施过程中与本计划的任何偏离或微调（无偏离时明确写「无偏离」）。

**Append-Only 勘误纪律**：`report.md` 提交后如需回填云端 `run_id` 或勘正笔误，一律在文末追加新勘误小节，**严禁回改或删除既有已发布段落**。

### 12.3 提交作者与脱敏红线

- 提交作者统一使用 `hermes <hermes@local>`；评审使用 `agy <agy@local>`；
- 全部新增/修改代码、`impl_diff` 与本轮 `request.md`、`plan.md`、`report.md` 均须通过 `check_redaction` 零命中自检，不得出现私网 IP、私有绝对路径前缀、个人邮箱、凭据令牌或废弃旧路径。

---

## 13. 明确不做与风险防控

### 13.1 明确不做（Non-Goals）

- **绝不修改 `report_snapshot.py`、`renderer.py`、`policy_events.py` 及其他 11 个禁改源码模块**：不改动冻结的 `RELEASE_GATE_TABLE_V1` 与报告章节。
- **绝不修改 `OBJECT_LAYERS` / `CANONICAL_OBJECTS` / `REPORT_OBJECTS` 的 Phase 1a 基线数量**（保持 8 / 7 / 1，不改动 `tests/test_rmb_fx_contracts.py`）。
- **绝不修改 `tests/test_rmb_fx_spec_traceability.py` 及除 Part C 外其余 26 个既有测试文件与 `tests/fixtures/`**。
- **绝不执行**外网抓取 / HTTP / Socket I/O、不触碰生产数据目录、不修改 `requirements.txt` / `.github/workflows/ci.yml` / Docker 镜像、不回改历史 `.ai/tasks/` 文档（含 D6a / D6b / D6c 归档）。

### 13.2 风险与防控清单

1. **Parquet 时间戳列误用 `TIMESTAMPTZ` 导致冻结镜像缺 `pytz` 读回崩溃**：防控——严格沿用 `core.release` 在 `parquet_batch.py:64-68` 的既定规范，`sampled_at_utc` 与 `quote_timestamp` 在 `SCHEMAS["fx.price_intraday"]["v1"]` 中声明为 `VARCHAR`，写入时经 `_cell` 序列化为带偏移量 ISO-8601，读回时解析并强制校验偏移量。
2. **`publish.py` 与 `parquet_batch.py` 扩展后忘记同步正文 §2.2.1 `parquet_batch.py:497` 或附录 A 位移行号**：防控——代码定稿后按最终源码 AST 重算全部行号并运行 `tests/test_rmb_fx_spec_traceability.py` 与 `suggest_appendix_updates(...) == []` 双重核验。
3. **`onoffshore_adapter.py` 或 `gates.check_fx_intraday_row` 意外引入新错码字面量**：防控——`onoffshore_adapter.py` 仅使用从 `adapter_base` 导入的 `CODE_ADAPTER_*` 常量，`check_fx_intraday_row` 仅使用 `gates.py` 既有错码，第 11 节第 13 项脚本强制断言 `len(ast_codes.get("onoffshore_adapter.py", {})) == 0`、`len(ast_codes.get("gates.py", {})) == 26`、全仓错码总量 `209`。
4. **负向路径测试字面量触发 `check_redaction`**：防控——测试私有路径拦截用例（T-14）时在运行时分段拼接字符串，交付前对全部改动文件、`impl_diff` 与本轮 `.ai` 文档逐一跑 `check_redaction`。
5. **负向对照污染主工作区**：防控——三组对照全在独立 `mktemp -d` 副本执行并在命令末尾立即 `rm -rf` 清理。
