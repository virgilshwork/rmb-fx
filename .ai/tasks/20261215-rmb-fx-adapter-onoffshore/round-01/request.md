# 规划请求：Phase 1b 同刻在岸 / 离岸价差离线解析适配器与只读派生 + D6c 复审收口（Task D6d）

- **任务 ID**：`20261215-rmb-fx-adapter-onoffshore`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `e34d9ed4c37fc564d2557cdeb83975d9206ca08b`（PR #19 Task D6c 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-adapter-onoffshore` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 7 / `test_rmb_fx_renderer.py` 20 / `test_rmb_fx_report_snapshot.py` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_spec_traceability.py` 12 / `test_rmb_fx_fx_adapter.py` 19 / `test_rmb_fx_safe_adapter.py` 18 / `test_rmb_fx_macro_adapter.py` 16 / `test_rmb_fx_*.py` 364 / 全量 `tests/` 389；规范附录 A 328 条（模块 18 / 对象 26 / 枚举与常量 34 / 错码 209 / 公式与门禁 41）
- **阶段与授权边界**：本任务为 **Phase 1b 第四任务（Task D6d，Phase 1b 离线适配器路线最后一环）**，严格限定为**纯离线本地归档文件解析 → Canonical Parquet 批次发布 → 只读同刻价差派生 → 端到端离线验收**。**严禁**外网抓取、禁止触碰生产数据目录或镜像、不新增第三方依赖，**不构成**线上抓取、调度或生产变更授权。

---

## 1. 背景、问题核实与目标拆分

规范 `docs/spec/unified_spec_v1_1.md` §8.3 第 2 条明确列出：**「同刻在岸 / 离岸价差：路透/CFETS 口径下的同刻采样与价差派生」**。D6a（PR #17）、D6b（PR #18）与 D6c（PR #19）已先后落地纯离线适配器底座 `adapter_base.py` 与 `fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`。

### 1.1 为什么既有 `fx.price_month_end` 不能直接计算同刻价差（已核实源码）

1. **收盘时刻错位 30 分钟**：实读 `src/domains/rmb_fx/fx_monthly.py:94-110`（`RULES`），`fx.usd_cny` 口径为 `CFETS 银行间 16:30 收盘价`（`16:30 Asia/Shanghai`，即 `08:30 UTC`），`fx.usd_cnh` 口径为 `香港离岸市场 17:00 收盘价`（`17:00 Asia/Hong_Kong`，即 `09:00 UTC`）。即便同一观察日，两者仍相差 30 分钟，不是同一瞬时；且两者各自使用独立交易日历（`cal-cny-2026` vs `cal-cnh-2026`），月末交易日可能错位。
2. **契约对象无瞬时时间戳且按月唯一**：实读 `src/domains/rmb_fx/contracts.py:173-212`，`FxPriceMonthEnd` 仅含 `report_month: date`、`observed_date: date` 与描述性文本 `time_basis: str | None`，逻辑键为 `(series_id, report_month)`，每序列每月至多 1 条收盘记录，无法承载带时区偏移的日内同刻瞬时采样；`MacroObservation` 亦全为 `DATE` 列且无 `quote_direction` / `quote_timezone`，无法承载双边同刻汇率。
3. **报告层门禁表冻结不可变**：实读 `src/domains/rmb_fx/report_snapshot.py:174-196` 与 `tests/test_rmb_fx_spec_traceability.py:530-566`，`RELEASE_GATE_TABLE_V1` 为冻结的 `MappingProxyType` 常量，`snapshot.json` 顶层 16 键、`summary` 4 键与 `sections` 四域结构已由 Phase 1a D2/D4/D5 锁定。因此**本任务不接入 `report_snapshot.py` 与 `renderer.py`**，确保报告层零改动、既有 39 + 20 + 7 条报告/渲染/政策事件测试零回归。

### 1.2 本轮三块纯离线目标（采用方案 A 为主方案，否决降级方案 B）

1. **Part A（方案 A：Canonical 同刻报价对象最小扩展 + `onoffshore_adapter.py` 离线解析与只读价差派生）**：
   - 最小扩展既有 4 个核心发布文件以支持新 Canonical 对象 **`fx.price_intraday`**（`FxPriceIntraday`，10 字段）：
     - `contracts.py`：在末尾追加 `FxPriceIntraday`（`layer = Layer.CANONICAL`，`object_name = "fx.price_intraday"`）与 `PHASE1B_OBJECT_LAYERS`（保持 Phase 1a `OBJECT_LAYERS` 8 对象 / `CANONICAL_OBJECTS` 7 对象冻结不变，确保 `test_rmb_fx_contracts.py` 零改动零回归）；
     - `gates.py`：新增 `check_fx_intraday_row`（复用既有 `gates.py` 错码，零新增错码）；
     - `publish.py`：在 `ROW_GATES` 登记 `"fx.price_intraday": check_fx_intraday_row`；
     - `parquet_batch.py`：在 `SCHEMAS` 登记 `"fx.price_intraday": {"v1": {...}}`（10 列，时刻字段遵循 `core.release` 纪律存带偏移量 ISO-8601 `VARCHAR`，避免容器无 `pytz` 导致 `TIMESTAMPTZ` 回读失败）并在 `REQUIRES_RELEASE` 新增 `"fx.price_intraday"`。
   - 平铺新增单一模块 `src/domains/rmb_fx/onoffshore_adapter.py`：
     - 纯离线解析路透/CFETS 口径「同刻在岸/离岸美元兑人民币报价」归档（CSV/JSON）为 `FxPriceIntraday`（**只落两侧原始报价，绝不落盘任何派生价差列**）；
     - 串联 `parquet_batch.publish_parquet_batch` 按 `core.release` → `fx.price_intraday` 顺序原子发布标准 Parquet 批次；
     - 提供只读价差派生入口 `compute_onoffshore_spread` 与只读视图 `OnOffshoreSpreadStore`（经 `parquet_batch.load_batch` 读取已提交批次、按 `as_of` 选版并对同 `available_at` 异载荷 Fail-Closed、严格要求两侧 `sampled_at_utc` 完全相等才派生价差）。
   - 全部错误复用 `adapter_base.py` 既有 14 个 `CODE_ADAPTER_*` 常量（零新增错码、零裸字面量）。
2. **Part B（端到端离线验收：`tests/test_rmb_fx_onoffshore_adapter.py`）**：
   - 新增 14 条 `test_d6d_*` 用例（模块顶层仅标准库 + `pytest`，全部业务模块延迟导入；全部 2026-10 路透/CFETS 风格样例在 `tmp_path` 现场生成、零外网），覆盖新契约与行门禁、CSV/JSON 往返与物理行号、正/负/零价差（离岸高于在岸 / 在岸高于离岸 / 平盘）、时区等价（`2026-10-29T09:30:00Z` vs `2026-10-29T17:30:00+08:00`）、时点不等阻断（含 `16:30 CST` vs `17:00 HKT`、跨日、跨月绝不拼接）、缺一侧、`as_of` 选版、同刻异载荷阻断、撤回不复活、屏蔽、重复键、非法时区/方向/单位/非有限/负值、`dedup_decision`、批次发布回读、逐字节确定性及报告层零干扰。
3. **Part C（D6c 复审 3 条 Suggestion 收口 + 规范 v1.1 同步）**：
   - **Suggestion 1（D6c `report.md` §4 deviation 第 1 条措辞勘误）**：遵守 append-only 与冻结历史纪律，**绝不修改** `.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/report.md`；在 D6d `report.md` §2.4 记录勘误说明（实读 `report_snapshot.py:471-558`：仅 `_collect_fx` 无顶层 `status` 键而用 `flash_status`，`_collect_safe` 实际返回 `{"status": status, "metrics": metrics}`），并在 `tests/test_rmb_fx_safe_adapter.py` 末尾新增 1 条 `test_d6d_s1_*` 回归断言（既有 18 条零放宽）；
   - **Suggestion 2（D6c E2E `_build_world` 归档解析收紧与 `yield_mode="withdrawn"` 双版本不复活）**：仅加固 `tests/test_rmb_fx_macro_adapter.py`（不改 `macro_adapter.py`），将 `_build_world` 改为全经 `read_raw_artifact` + `parse_yield_daily_archive` / `parse_macro_series_archive` / `parse_macro_observation_archive` 构造观测与序列，将 `yield_mode="withdrawn"` 升级为先 `reported` 后 `withdrawn` 覆盖场景，并在末尾新增 2 条 `test_d6d_s2_*` 回归（既有 16 条 `test_d6c_*` 零删除零放宽）；
   - **Suggestion 3（D6c `report.md` §7.1 回填 SHA 说明）**：无需任何动作，记录闭环即可；
   - **规范同步**：更新 `docs/spec/unified_spec_v1_1.md`（§2.2 / §2.2.1 / §2.3 / §3.1 / §8.3.1 与附录 A `328 → 345` + `publish.py` / `parquet_batch.py` 位移行号同步），确保 `tests/test_rmb_fx_spec_traceability.py` 零改动 12 条全绿且 `suggest_appendix_updates(...) == []`。

---

## 2. 核心设计要求（逐条可验收）

### 2.1 Canonical 新对象与最小核心扩展（方案 A）

1. **`FxPriceIntraday`（`contracts.py`，拟新增于 `L417` 之后，10 字段）**：
   - 字段顺序与类型：`series_id: str`、`sampled_at_utc: datetime`、`release_id: str`、`quote_timestamp: datetime`、`quote_timezone: str`、`quote_direction: QuoteDirection`、`value: float | None`、`status: ObservationStatus`、`source_locator: str`、`venue: str | None = None`。
   - 类属性：`layer = Layer.CANONICAL`、`object_name = "fx.price_intraday"`。
   - 三键：`business_key() -> (series_id, sampled_at_utc, release_id)`；`logical_key() -> (series_id, sampled_at_utc)`；`content_signature() -> (value, status.value, quote_direction.value, quote_timezone, venue)`（纯溯源字段 `source_locator` 不参与内容签名）。
   - `PHASE1B_OBJECT_LAYERS: dict[str, Layer] = {"fx.price_intraday": Layer.CANONICAL}`；`object_layer()` 兼容查询 `OBJECT_LAYERS` 与 `PHASE1B_OBJECT_LAYERS`，同时保持 `OBJECT_LAYERS`（8 项）与 `CANONICAL_OBJECTS`（7 项）零变更。
2. **行级门禁 `check_fx_intraday_row`（`gates.py`，拟新增于 `L357` 之后，复用既有错码、零新增错码）**：
   - 必填文本非空（`series_id`、`release_id`、`source_locator`、`quote_timezone` → 空报 `FIELD_INVALID`）；可选文本 `venue` 非 `None` 时须非空（`FIELD_INVALID`）；
   - `quote_timezone` 须为合法 IANA 时区（`_tz()` → `TZ_UNKNOWN`）；
   - `sampled_at_utc` 与 `quote_timestamp` 均须带时区（`_require_aware()` → `NAIVE_DATETIME`）；`sampled_at_utc.utcoffset() == timedelta(0)`（否则 `FIELD_INVALID`）；`quote_timestamp == sampled_at_utc`（同一瞬时，否则 `FIELD_INVALID`）；`quote_timestamp.utcoffset() == ZoneInfo(quote_timezone).utcoffset(quote_timestamp)`（偏移量与声明 IANA 时区一致，否则 `FIELD_INVALID`）；
   - `quote_direction` 须为 `QuoteDirection` 枚举、`status` 须为 `ObservationStatus` 枚举（`ENUM_INVALID`）；状态-数值一致性（`check_status_value_consistency` → `VALUE_MISSING`/`VALUE_UNEXPECTED`/`AMOUNT_INVALID`/`NOT_FINITE`）；`reported` 时 `value > 0`（零或负值报 `AMOUNT_INVALID`）。
3. **发布与 Parquet 契约注册**：
   - `publish.py`：`ROW_GATES["fx.price_intraday"] = check_fx_intraday_row`；
   - `parquet_batch.py`：`SCHEMAS["fx.price_intraday"]["v1"]` 精确 10 列（`value` 为 `DOUBLE`，其余 9 列为 `VARCHAR`，其中 `sampled_at_utc`/`quote_timestamp` 按带偏移量 ISO-8601 文本落盘）；`REQUIRES_RELEASE` 新增 `"fx.price_intraday"`。

### 2.2 `src/domains/rmb_fx/onoffshore_adapter.py` — 离线解析、发布与只读同刻价差视图

仅使用 Python 标准库及既有域模块（`adapter_base`、`contracts`、`fx_monthly`、`gates`、`parquet_batch`、`publish`、`view`）；**严禁导入或调用任何网络 I/O 库**（禁止 `socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp`）；不导入报告层或渲染层；全部异常均抛出 `AdapterError` 并使用从 `adapter_base` 导入的既有 14 个 `CODE_ADAPTER_*` 常量（零新增错码、零裸字面量，`scan_error_codes_ast` 检出 0 条）。

1. **受控常量（5 项，入 `__all__`）**：
   - `INTRADAY_OBJECT = "fx.price_intraday"`
   - `DEFAULT_ONOFFSHORE_SERIES: tuple[str, str] = (USDCNY, USDCNH)`（即 `("fx.usd_cny", "fx.usd_cnh")`）
   - `ONOFFSHORE_QUOTE_UNIT_ALIASES: frozenset[str] = frozenset({"cny_per_usd", "rate", "spot_rate"})`
   - `ONOFFSHORE_SPREAD_FORMULA = "usd_cnh - usd_cny"`
   - `ONOFFSHORE_SPREAD_UNIT = "pips"`（固定 1 pip = `0.0001` CNY/USD，即 `spread_pips = (usd_cnh - usd_cny) * 10000.0`，不做百分比；保留原始 `spread_rate = usd_cnh - usd_cny`，`-0.0` 双归零为 `0.0`）
2. **离线归档解析：`parse_onoffshore_quote_archive(artifact, *, release_id, allowed_series=DEFAULT_ONOFFSHORE_SERIES, expected_month=None) -> tuple[FxPriceIntraday, ...]`**：
   - 支持 CSV（`utf-8-sig` + `reader.line_num` 物理行号 `csv:row=N`，空行不偏移）与 JSON（`list` / `{"records":[...]}` / 单对象，严格 `parse_constant` 拒 `NaN`/`Infinity`，逐条必填键，`json:records[i]`）；不支持 `media_type` 报 `CODE_ADAPTER_FORMAT_UNSUPPORTED`；
   - 必填键（5 项）：`series_id`、`quote_timestamp`、`quote_timezone`、`quote_direction`、`value`；可选键：`status`（缺省 `"reported"`）、`venue`、`unit`（仅校验不落盘，拒 `bp`/`pips`/`pct`/未知单位 → `CODE_ADAPTER_BASIS_MISMATCH`）、`sampled_at_utc`（若提供须为 UTC 偏移 0 且与 `quote_timestamp` 同一瞬时，否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
   - **绝不落盘派生列**：归档若含 `spread` / `spread_pips` / `spread_bp` / `spread_rate` 等列一律忽略；
   - **同刻与时区门禁**：`quote_timezone` 须为合法 IANA 时区（非法/不可解析报 `CODE_ADAPTER_VALUE_INVALID`）；`quote_timestamp` 须为带显式偏移（`Z` 或 `±HH:MM`）的 ISO-8601 字符串（无时区或格式错报 `CODE_ADAPTER_VALUE_INVALID`）；其偏移量须与 `ZoneInfo(quote_timezone)` 在该瞬时的偏移一致（矛盾报 `CODE_ADAPTER_BASIS_MISMATCH`）；统一归一 `sampled_at_utc = quote_ts.astimezone(timezone.utc)`；若传 `expected_month`（当月 1 日 `date`），`date(sampled_at_utc.year, sampled_at_utc.month, 1) != expected_month` 报 `CODE_ADAPTER_DATE_OUT_OF_MONTH`；
   - **数值与去重门禁**：`reported` 须为有限正实数（零/负/非有限/bool/溢出/含 `%` 均报 `CODE_ADAPTER_VALUE_INVALID`）；`suppressed`/`withdrawn` 须 `value` 为空；同一归档内重复逻辑键 `(series_id, sampled_at_utc)`（含不同时区写法指向同一 UTC 瞬时）报 `CODE_ADAPTER_DUPLICATE_RECORD`；逐行经 `gates.check_fx_intraday_row` 复核；按 `business_key()` 排序返回。
3. **标准 Parquet 批次发布封装：`PublishedOnOffshoreBatches`（4 字段：`release_manifest`、`intraday_manifest`、`batch_dirs`、`out_dir`）+ `publish_onoffshore_archive_batches(...)`**：
   - 前置校验 `batch_prefix`（拒 `.staging-`）、带时区 `published_at`、非空 `releases` 与 `quote_rows`；
   - 按 `core.release`（`{batch_prefix}-release`）→ `fx.price_intraday`（`{batch_prefix}-intraday`，强制传 `release_batches=(release_manifest.path,)`）顺序原子发布，`PublishError`/`GateError` 原样透传。
4. **只读同刻价差派生：`OnOffshoreSpread`（16 字段）+ `compute_onoffshore_spread(onshore, offshore)` + `OnOffshoreSpreadStore`**：
   - `compute_onoffshore_spread`：强校验两侧为 `fx.usd_cny` / `fx.usd_cnh`、**`onshore.sampled_at_utc == offshore.sampled_at_utc` 严格相等**（任何不等含 1 秒 / 30 分钟 / 跨日 / 跨月一律抛 `CODE_ADAPTER_BASIS_MISMATCH`）、双方均为 `QuoteDirection.CNY_PER_USD`（否则 `CODE_ADAPTER_BASIS_MISMATCH`，绝不倒数）、双方均为 `reported` 且有限正数（否则 `CODE_ADAPTER_VALUE_INVALID`）；计算 `spread_rate = offshore - onshore`、`spread_pips = (offshore - onshore) * 10000.0`（`-0.0 → 0.0`）；
   - `OnOffshoreSpreadStore`：严格只读已提交 `fx.price_intraday` Parquet 批次（经 `parquet_batch.load_batch` 校验清单/列契约/SHA-256/`release_batches`，支持 `Path` 与 `BatchRef` + `batch_dirs`，原子替换内存态，拒收非 `fx.price_intraday` 批次）；
   - `spread_at(sampled_at, *, as_of)`：将 `sampled_at` 归一到 UTC，对两侧分别筛选精确 `sampled_at_utc == target_utc` 且 `release.available_at <= as_of` 的可见候选，取最新 `available_at`；**同 `available_at` 异载荷一律抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`**（绝不按 `release_id` 字典序择真）；最新为 `withdrawn` 绝不复活旧值（抛 `CODE_ADAPTER_VALUE_INVALID`）；最新为 `suppressed` 抛 `CODE_ADAPTER_VALUE_INVALID`；任一侧在该瞬时无可见报价抛 `CODE_ADAPTER_BASIS_MISMATCH`（绝不跨时点/跨日/跨月拼接）；
   - `list_common_instants(*, as_of, start_utc=None, end_utc=None)` 与 `spreads_in_window(*, as_of, start_utc=None, end_utc=None)`：返回两侧同瞬时均有可见记录的有序 UTC 瞬时与对应 `OnOffshoreSpread` 元组。

### 2.3 Part B 与 Part C 验收要求

- **Part B**：`tests/test_rmb_fx_onoffshore_adapter.py` 14 条 `test_d6d_*` 用例，延迟导入、全 `tmp_path` 动态生成 2026-10 样例，覆盖方案 A 全链路与所有 Fail-Closed 边界；
- **Part C**：
  - `tests/test_rmb_fx_safe_adapter.py` 末尾新增 1 条 `test_d6d_s1_*`（既有 18 条零放宽）；
  - `tests/test_rmb_fx_macro_adapter.py` 将 `_build_world` 全改走归档解析入口并将 `yield_mode="withdrawn"` 加固为双版本不复活，末尾新增 2 条 `test_d6d_s2_*`（既有 16 条 `test_d6c_*` 零删除零放宽）；
  - 历史 `.ai/tasks/20261215-rmb-fx-adapter-macro-yield/round-01/report.md` 严禁回改，仅在 D6d `report.md` §2.4 记勘误留痕。

---

## 3. 允许改动范围与禁改边界

### 允许改动路径（仅此 10 处）
1. 最小扩展：`src/domains/rmb_fx/contracts.py`（仅末尾 `L412` 后新增 `FxPriceIntraday`、`PHASE1B_OBJECT_LAYERS` 与 `object_layer` 兼容查询；`OBJECT_LAYERS`/`CANONICAL_OBJECTS`/`REPORT_OBJECTS` 与 `L1-L411` 零改动）
2. 最小扩展：`src/domains/rmb_fx/gates.py`（仅 `L20`/`L28` 同行引入、`L333-342` 等行兼容 `check_object_layer`、`L357` 后新增 `check_fx_intraday_row` 与 `__all__`；零新增错码、既有 28 条附录行号零位移）
3. 最小扩展：`src/domains/rmb_fx/publish.py`（仅导入 `check_fx_intraday_row` 并在 `ROW_GATES` 登记 `"fx.price_intraday"`；零新增错码）
4. 最小扩展：`src/domains/rmb_fx/parquet_batch.py`（仅在 `SCHEMAS` 新增 `"fx.price_intraday"]["v1"]` 10 列、在 `REQUIRES_RELEASE` 新增 `"fx.price_intraday"`；零新增错码）
5. 新增：`src/domains/rmb_fx/onoffshore_adapter.py`
6. 新增：`tests/test_rmb_fx_onoffshore_adapter.py`
7. Part C 加固：`tests/test_rmb_fx_macro_adapter.py`（`_build_world` 归档解析加固 + 双版本 `withdrawn` + 末尾 2 条 `test_d6d_s2_*`；既有 16 条零删除零放宽）
8. Part C 加固：`tests/test_rmb_fx_safe_adapter.py`（仅末尾新增 1 条 `test_d6d_s1_*`；既有 18 条零删除零放宽）
9. 同步更新：`docs/spec/unified_spec_v1_1.md`（§2.2 / §2.2.1 / §2.3 / §3.1 / §8.3.1 与附录 A）
10. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/`（执行方仅新增 `report.md`；禁止回改 `request.md` 与 `plan.md`）

### 明确非目标与禁改边界（硬约束）
- **14 个既有源码模块严格零改动**：10 个 Phase 1a 核心/视图/报告模块（`__init__.py`、`fx_monthly.py`、`monthly.py`、`policy_events.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py`）+ 4 个 Phase 1b 既有适配器（`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`）。
- **不接入报告层**：不修改 `report_snapshot.py` 的 `RELEASE_GATE_TABLE_V1`、`sections`、`summary` 或 `renderer.py` 任何渲染模板。
- **其余 27 个既有测试文件全部零改动**（含 `tests/test_rmb_fx_spec_traceability.py`、`tests/test_rmb_fx_contracts.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_fx_adapter.py`），`tests/fixtures/` 零改动；既有全部测试零删除、零放宽。
- **治理、历史与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`（含 D6a / D6b / D6c 全部归档）、生产数据目录与 Docker 镜像严禁触碰；零新增第三方依赖；零网络 I/O（`socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp` 零导入零调用）。

---

## 4. 交付物、验收口径与纪律

1. **验收标准**：以 `plan.md` 第 10 节 `AC-1` ~ `AC-13` 为唯一验收清单，`report.md` 必须严格沿用原始 AC 编号，不合并、不删减、不重排。
2. **三组负向对照**（均在独立 `mktemp -d` 副本 + 冻结镜像执行并清理，主工作区零污染）：
   - 对照 A（移除 `onoffshore_adapter.py`）：`tests/test_rmb_fx_onoffshore_adapter.py` 全部 14 条 `test_d6d_*` 精准 `failed`（`EXIT=1`，零 collection error）；
   - 对照 B（回退 `publish.py` 与 `parquet_batch.py` 至 `e34d9ed4`）：`tests/test_rmb_fx_onoffshore_adapter.py` 精确 `8 failed, 6 passed`（T-01~T-06 纯单测通过，T-07~T-14 Parquet 发布/存储/端到端精准 `UNSUPPORTED_OBJECT` 失败，`EXIT=1`）；
   - 对照 C（回退 `docs/spec/unified_spec_v1_1.md` 至 `e34d9ed4`）：`tests/test_rmb_fx_spec_traceability.py` 精确 `2 failed, 10 passed`（`EXIT=1`）。
3. **测试纪律与十一组计数基线**：在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`HOME=/tmp`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`）下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`；十一组精确预期通过数为 `7 / 20 / 39 / 71 / 12 / 19 / 19 / 18 / 14 / 381 / 406`；规范附录 A 精确为 **345** 条（模块 19 / 对象 30 / 枚举与常量 40 / 错码 209 / 公式与门禁 47），`suggest_appendix_updates(...) == []`。
4. **双绿与交付纪律**：
   - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；
   - 实现提交（`impl_sha`）与报告提交（`report_sha`）严格分离；`report.md` 严格 append-only；评审 `review.md` 由评审方 `agy` 撰写；
   - **合并仅由用户明确授权后使用 merge commit**（禁止 squash merge）；
   - 公开仓库严格脱敏：所有新增/修改代码、`impl_diff` 与本轮 `request.md` / `plan.md` / `report.md` 均须通过 `check_redaction` 零命中自检（不得含私网 IP、私有绝对路径前缀、个人邮箱、凭据令牌或废弃旧路径；示例路径统一使用公网或 `archive://rmb-fx/...` URI 风格）；提交作者统一使用规范本地标识（`hermes <hermes@local>` / `agy <agy@local>`）。
