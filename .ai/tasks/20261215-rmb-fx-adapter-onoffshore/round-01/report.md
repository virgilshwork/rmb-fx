# 实现报告：Phase 1b 同刻在岸/离岸价差离线适配器 + `fx.price_intraday` Canonical 扩展 + D6c 复审收口（Task D6d）

- **任务 ID**：`20261215-rmb-fx-adapter-onoffshore`（round-01，`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准 `base_sha`**：`e34d9ed4c37fc564d2557cdeb83975d9206ca08b`（main，PR #19 合并提交）
- **任务分支**：`feat/rmb-fx-adapter-onoffshore` → `main`
- **实现提交 `impl_sha`**：`96036281c0bccb16a7dc1d73c7f50efc9ab89997`
- **执行方**：Hermes（按 `plan.md` 实施）；规划方：agy
- **隔离镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`）
- **依赖版本**：`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. `plan_decisions`（手写段）

| 决策 | 落地签名与行为 |
|---|---|
| **D6d-1** | 方案 A 落地：新增 Canonical 对象 `fx.price_intraday`（`FxPriceIntraday`，10 字段/10 列，`parquet_batch.SCHEMAS` 登记，属 `REQUIRES_RELEASE`，行级门禁 `gates.check_fx_intraday_row`）；为保持 Phase 1a 冻结基线，`OBJECT_LAYERS`（8 项）与 `CANONICAL_OBJECTS`（7 个）零增删，另设 `contracts.PHASE1B_OBJECT_LAYERS = {"fx.price_intraday": Layer.CANONICAL}`，`contracts.object_layer` 与 `gates.check_object_layer` 改为合并查两表（`LAYER_MISMATCH` 语义不变）。 |
| **D6d-2** | 单一新增模块 `src/domains/rmb_fx/onoffshore_adapter.py`（732 行，零网络导入）承载同刻报价归档解析、标准 Parquet 批次发布与只读同刻价差派生；单侧报价落盘为纯 `fx.price_intraday`，**不落派生价差列**；全部复用 `adapter_base.py` 既有 14 个受控错码（`scan_error_codes_ast(onoffshore_adapter.py) == {}`，全仓错码总数保持 209）。 |
| **D6d-3** | 只读派生固定 `usd_cnh - usd_cny`（`ONOFFSHORE_SPREAD_FORMULA`），单位 `pips`（`ONOFFSHORE_SPREAD_UNIT`，1 pip = 0.0001，即差值×10000），不做百分比；两侧 `sampled_at_utc` 用 aware datetime 严格相等（同瞬时/跨时区等价可算，差 1 秒/30 分钟/跨日/跨月一律 `BASIS_MISMATCH`）；两侧必须 `cny_per_usd` 且 `reported` 有限正数；`-0.0` 归一为 `0.0`。 |
| **D6d-4** | 同刻语义：`quote_timestamp` 必须带显式偏移 ISO-8601 且与 IANA `quote_timezone` 在该瞬时偏移一致，归一 UTC `sampled_at_utc`；未知 IANA 时区/无时区/非法时间戳 → `VALUE_INVALID`；偏移矛盾/冗余 `sampled_at_utc` 不一致 → `BASIS_MISMATCH`；单位仅恒等别名 `{"cny_per_usd","rate","spot_rate"}`，拒 `bp`/`pips`/`pct`/`万元`。 |
| **D6d-5** | 只读视图 `OnOffshoreSpreadStore` 按 `release.available_at <= as_of` 选版：最新 `available_at` 唯一取值；同 `available_at` 异载荷 `AMBIGUOUS_RECORD`、同载荷不冲突；最新状态非 `reported`（withdrawn/suppressed）→ `VALUE_INVALID`，绝不复活旧版本；单侧缺失/时点不拼 → `BASIS_MISMATCH`；`load` 整体原子（失败不改已加载状态）。 |
| **D6d-6** | 不接入报告层：`report_snapshot.RELEASE_GATE_TABLE_V1` 保持 `MappingProxyType` 冻结（`flash`/`official`/`correction_notice` 与 `official.required_domains=("fx","safe")`、`optional_domains=("yield_spread","macro")` 不变），`onoffshore_adapter.py` 不导入 `report_snapshot`/`renderer`。 |
| **D6d-7** | Part C：D6c 评审 3 条 Suggestion 收口——① D6c report §4 deviation 措辞勘误记入本报告 §4 第 1 条（按 append-only 不改历史报告）；② `tests/test_rmb_fx_macro_adapter.py` 的 `_build_world` 改为宏观序列/宏观观测/收益率观测**全部落盘 CSV 后经 `macro_adapter` 归档解析入口**生成（不再直接构造对象），`yield_mode="withdrawn"` 改为「先 `yield-oct` reported ∈ 2026-10-29 US 10Y，后 `yield-oct-wd`（available_at=2026-10-31 10:00+08）同键 withdrawn」双版本不复活场景，并新增 2 条 `test_d6d_s2_*`；`tests/test_rmb_fx_safe_adapter.py` 新增 1 条 `test_d6d_s1_*` 回归「safe 段有顶层 `status`、fx 段仅 `flash_status`」。既有 34 条（macro 16 + safe 18）零放宽。 |

---

## 2. `new_modules`（手写段）

### 2.1 `src/domains/rmb_fx/onoffshore_adapter.py`（新增，732 行，纯标准库 + 既有域契约）

- **受控常量（6 项，入 `__all__`）**：`INTRADAY_OBJECT = "fx.price_intraday"`（`:57`）、`DEFAULT_ONOFFSHORE_SERIES = ("fx.usd_cny", "fx.usd_cnh")`（`:60`）、`ONOFFSHORE_QUOTE_UNIT_ALIASES`（`:61`，3 个恒等别名）、`ONOFFSHORE_SPREAD_FORMULA = "usd_cnh - usd_cny"`（`:66`）、`ONOFFSHORE_SPREAD_UNIT = "pips"`（`:67`）。
- **解析基元**：`_read_table`（CSV `utf-8-sig` + `DictReader` + `reader.line_num` 物理行号、重复表头 `PARSE_FAILED`；JSON 严格 `parse_constant` 拒 `NaN/Infinity`，支持 `records` 数组/列表/单对象，逐条必填键，`json:records[i]`；未知 media_type `FORMAT_UNSUPPORTED`）；`_parse_aware_timestamp`（强制显式偏移，无时区/非法文本 `VALUE_INVALID`）；`_parse_timezone`（`ZoneInfo`，未知/`CST`/`Mars/Olympus` → `VALUE_INVALID`）；`_parse_direction`（枚举外 → `BASIS_MISMATCH`）；`_parse_status`（缺省 `reported`，仅 reported/suppressed/withdrawn）；`_parse_positive_price`（拒 bool/NaN/Inf/0/负/`%`/逗号文本/`OverflowError`/`1e309`）；`_parse_unit`（恒等白名单）；`_validate_allowed_series`。
- **`parse_onoffshore_quote_archive(artifact, *, release_id, allowed_series=DEFAULT_ONOFFSHORE_SERIES, expected_month=None) -> tuple[FxPriceIntraday, ...]`（`:260`）**：`allowed_series` 白名单外 `BASIS_MISMATCH`；`quote_timestamp` 偏移与 IANA 时区矛盾 `BASIS_MISMATCH`；可选 `sampled_at_utc` 冗余列非 UTC 偏移或与归一瞬时不等 `BASIS_MISMATCH`；`expected_month`（当月 1 日纯 `date`）校验 UTC 月 `DATE_OUT_OF_MONTH`；`reported` 缺值/非正/非有限/bool/文本异常 `VALUE_INVALID`，`suppressed`/`withdrawn` 带值 `VALUE_INVALID`；空 `venue` 单元格归一 `None`，非字符串 `VALUE_INVALID`；派生列（`spread_*`/`spread_rate`）一律忽略；重复 `(series_id, sampled_at_utc)`（含不同时区写法同瞬时）→ `DUPLICATE_RECORD`；逐行 `gates.check_fx_intraday_row`；按 `business_key()` 排序；精确 10 字段。
- **`PublishedOnOffshoreBatches`（frozen，4 字段，`:347-353`）与 `publish_onoffshore_archive_batches(out_dir, *, batch_prefix, releases, quote_rows, published_at, schema_version="v1")`（`:360`）**：`batch_prefix` 形态（拒 `.staging-`、空、含 `/`、空白）；`published_at` 必须 aware（naive → `RELEASE_INVALID`）；`releases`/`quote_rows` 必须非空序列（否则 `VALUE_INVALID`）；固定顺序 `core.release` → `fx.price_intraday`（观测批次 `release_batches=(release_manifest.path,)`）；`PublishError`/`GateError` 透传（重复前缀 `BATCH_EXISTS`）。
- **`OnOffshoreSpread`（frozen，16 字段，`:406-424`）与 `compute_onoffshore_spread(onshore, offshore)`（`:451`）**：类型/序列交换（onshore 必须 `fx.usd_cny`、offshore 必须 `fx.usd_cnh`）/`sampled_at_utc` 不等/`quote_timestamp != sampled`/非 `cny_per_usd` → `BASIS_MISMATCH`；naive sampled → `VALUE_INVALID`；非 `reported`/NaN/Inf/非正/bool/溢出 → `VALUE_INVALID`；`spread_rate = offshore - onshore`，`spread_pips = spread_rate × 10000.0`，有限性校验，`-0.0 → 0.0`（`math.copysign` 为正）。
- **`OnOffshoreSpreadStore`（`:551` 起）**：`load(batches, *, batch_dirs=None)` 支持 BatchRef 模式（`view.register_batches` 产物+等长目录：`dataset` 非本对象 `BASIS_MISMATCH`、`batch_id`/清单身份不符 `VALUE_INVALID`、清单哈希 `RAW_HASH_MISMATCH`）与路径模式；`load_batch` 回读并逐行重建、校验 `object_name`、`release_id` 引用；跨批 release_id 同签名允许、异签名 `AMBIGUOUS_RECORD`；跨批同 `(series, sampled, release_id)` 同签名去重、异载荷 `AMBIGUOUS_RECORD`；整体原子提交（失败保持原状态/原 `registry`）。`spread_at(sampled_at, *, as_of)`（`:696-707`）与 `spreads_in_window(*, as_of, start_utc=None, end_utc=None)`（`:709-717`）、`list_common_instants` 两侧均可见才列为共同瞬时，窗口边界校验，按 UTC 升序。

### 2.2 核心文件最小扩展（4 个）

- `contracts.py`：新增 `PHASE1B_OBJECT_LAYERS`（`:412`）与 `FxPriceIntraday`（`:418-448`，10 字段 + `layer`/`object_name`/`business_key`/`logical_key`/`content_signature`），仅允许常量 `(series_id, sampled_at_utc, release_id)`；`object_layer()` 合并查 `OBJECT_LAYERS` 与 `PHASE1B_OBJECT_LAYERS`（Phase 1a 既有行 1–377 零位移）。
- `gates.py`：新增 `check_fx_intraday_row(row)`（`:361`，必填文本非空、`venue` 非空可选、UTC 偏移 0、`quote_timestamp == sampled_at_utc`、偏移与 IANA 时区一致、方向/状态枚举、状态-值一致、reported 正数）；`check_object_layer` 改合并查两表；并入 `__all__`。因 `check_object_layer` 内新增 1 行，`check_macro_series_row` 由 345 → **346**（已同步附录 A）。
- `publish.py`：`ROW_GATES["fx.price_intraday"] = check_fx_intraday_row`（新增导入行使文件 L6 起 6 个 `CODE_PUBLISH_*` 常量行号各 +1；附录已同步）。
- `parquet_batch.py`：`SCHEMAS["fx.price_intraday"]["v1"]`（10 列，`:160-173`），`REQUIRES_RELEASE` frozenset 增 `fx.price_intraday`（`:194-202`，文档字符串 4 处列举同步为 5 项）；`return root / dataset / batch_id` 由 497 → **512**（§2.2.1 已同步）；其后 `CODE_PUBLISH_*` 行号相应位移（附录已同步）。

### 2.3 规范 `docs/spec/unified_spec_v1_1.md` 同步

- §2.2 适配器清单增 `onoffshore_adapter.py`，模块总数 `18 → 19`（含 Phase 1b 适配器 5 个）；§2.2.1 `parquet_batch.py:497 → 512`；§2.3 依赖方向增 `onoffshore_adapter.py`；§3.1 新增 `fx.price_intraday` 行/门禁说明；§8.3.1 标题 `Task D6a–D6c → D6a–D6d`，登记 6 个入口名与「零新增错码 / 只落原始报价不落派生列 / 同刻语义 / `pips` / `RELEASE_GATE_TABLE_V1` 冻结不接报告」，未授权清单移除 D6d。
- 附录 A 新增 17 行并位移同步：总数 `328 → **345**`（模块 19 / 对象 30 / 枚举与常量 40 / 错码 209 / 公式与门禁 47）。
- 实测：`parse_appendix_rows` → `ERRS []`，`suggest_appendix_updates(...) == []`（SUGG 0）；`scan_error_codes_ast`：`adapter_base 14 / gates 26 / onoffshore_adapter 0 / 全仓 209`。

### 2.4 Part C 测试改动

- `tests/test_rmb_fx_macro_adapter.py`（16 → 18 条）：`_build_world` 全部宏观/收益率样例改走 CSV 落盘 + `parse_macro_series_archive` / `parse_macro_observation_archive` / `parse_yield_daily_archive` / `parse_yield_calendar_archive`；`yield_mode="withdrawn"` 改为 `yield-oct`(reported, available 10-30 20:00+08) + `yield-oct-wd`(withdrawn, available 10-31 10:00+08) 双版本；新增 `test_d6d_s2_e2e_world_parses_all_macro_and_yield_archives_via_adapter` 与 `test_d6d_s2_yield_withdrawn_supersedes_earlier_reported_without_resurrection`。
- `tests/test_rmb_fx_safe_adapter.py`（18 → 19 条）：新增 `test_d6d_s1_safe_section_has_top_level_status_and_fx_uses_flash_status`。

### 2.5 勘误留痕

- 勘误留痕：D6c `report.md` §4 deviation 第 1 条称「`fx_section`、`safe_section` 载荷不含 `status`」表述不准——实测 `_collect_safe` 返回含顶层 `status`/`metrics` 的 dict（D6c 测试 `test_rmb_fx_safe_adapter.py` 已覆盖），仅 `_collect_fx` 无顶层 `status`（含 `flash_status`）。依 append-only 与冻结历史纪律未回改 D6c 归档，在 `test_d6d_s1_*` 中固化正确契约。

---

## 3. `negative_control`（手写段）

全部在独立副本执行（`cp -r /tmp/rmbfx_d6d /tmp/neg_d6d_X`），完成后删除，副本残留 0。

| 对照 | 做法 | 结果 |
|---|---|---|
| **A** | 删 `onoffshore_adapter.py`，跑 `tests/test_rmb_fx_onoffshore_adapter.py` | **`13 failed, 1 passed`**，0 collection error（唯一通过为 `test_d6d_intraday_contract_and_gate_validation`，仅依赖 contracts/gates，不需适配器；其余 13 条因导入失败逐条 failed） |
| **B** | 回退 `publish.py`+`parquet_batch.py` 到 `e34d9ed4`，跑 `tests/test_rmb_fx_onoffshore_adapter.py` | **`8 failed, 6 passed`**（发布/parquet 契约相关） |
| **C** | 回退 `docs/spec/unified_spec_v1_1.md`，跑 `tests/test_rmb_fx_spec_traceability.py` | **`2 failed, 10 passed`**（精准失败 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`、`test_d5_1_appendix_a_symbol_and_range_hits`） |
| **D** | 删适配器 + 回退 4 个核心文件到 `e34d9ed4` | D1：`fx_adapter`+`safe_adapter`+`macro_adapter` **`56 passed`**（19+19+18，证明对既有适配器零影响）；D2：新测试 **`14 failed`**（0 passed） |

说明：脚本用 `tail -4` 管道取摘要，`$?` 被管道末段 `tail` 覆盖为 0（观测到 `A_EXIT=0` 等非真实退出码）；失败数以 pytest 原始汇总行为准（failed>0 即失败），此处如实披露未伪造退出码。

---

## 4. `deviations`（手写段）

1. **D6c report deviation 措辞勘误**（Part C）：见 §2.5，历史报告未改。
2. **`PHASE1B_OBJECT_LAYERS` 位置**：plan 写「追加在 contracts 末尾」，实际定义在 `object_layer()` 之前（便于就近引用），Phase 1a 既有行 1–377 仍零位移；附录行号已按 AST 实测同步（`PHASE1B_OBJECT_LAYERS :412`、`FxPriceIntraday :418-448`）。
3. **`gates.check_object_layer` 行数 +1**：由 4 行扩为 5 行（查两表），导致 `check_macro_series_row` 345→346；`LAYER_MISMATCH` 仍在 341，其余行号不变；附录已同步。
4. **explicit exit code**：见 §3 末尾（A/B/C/D 通过/失败数以 pytest 汇总为准）。
5. **A 组预期 13+1 而非 14 failed**：契约/门禁用例不依赖新适配器，删模块后仍通过，属正确隔离行为；已如实记录。
6. **e2e「D6d 原始归档」全部测试内 `tmp_path` 现场生成**：无外网，锚点为 2026-10 人工构造样式；时间戳/时区语义均经解析入口验证。
7. **无其它偏离**：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`、14 个 Phase 1a 模块其余 10 个、`tests/test_rmb_fx_spec_traceability.py`、`test_rmb_fx_fx_adapter.py`、其余既有测试、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 零改动（见 AC-1）。

---

## 5. 验收对账（严格沿用 plan `AC-1` ~ `AC-14` 编号）

| AC | 验收项 | 状态 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁改边界 | PASS | `git diff --name-only e34d9ed4..96036281` 9 路径：`docs/spec/unified_spec_v1_1.md`、`contracts.py`、`gates.py`、`publish.py`、`parquet_batch.py`、`onoffshore_adapter.py`、`test_rmb_fx_onoffshore_adapter.py`、`test_rmb_fx_macro_adapter.py`、`test_rmb_fx_safe_adapter.py`；其余所有源码/测试/fixtures/requirements/ci.yml 禁改边界 diff 0 |
| AC-2 | 契约与门禁 | PASS | 新对象 10 字段/10 列精确顺序，`OBJECT_LAYERS` 8 项与 `CANONICAL_OBJECTS` 7 个基线不变，`PHASE1B_OBJECT_LAYERS` 单独登记；`object_layer`/`check_object_layer` 两表合并、`LAYER_MISMATCH`；门禁 14 类非法输入均抛预期 `GateError`（T-01） |
| AC-3 | 归档解析与时区语义 | PASS | T-02：CSV 物理行号 `csv:row=2/4/5`、空白行不占号、`+08:00`/`Z` 同瞬时归一、可选 `sampled_at_utc` 一致通过、suppressed/withdrawn 空值、单位别名/派生列忽略；JSON `records`/`record` 源定位与 10 字段无派生属性 |
| AC-4 | Fail-Closed 解析 | PASS | T-03：未知媒体类型/缺表头/重复表头/空归档/缺必填键/白名单外 series/非法方向/单位 `bp`/`pips`/`pct`/`万元`/偏移矛盾/冗余 sampled 不等/`Mars`/`CST`/naive/非法数值 NaN/Inf/0/负/%/1e309/空/`withdrawn` 带值/月外/同瞬时重复键，全部预期错码 |
| AC-5 | 纯函数价差与拒绝条件 | PASS | T-04：`+65.00 pips`、`-80.00 pips`、`0.0 pips`（符号正）、UTC 归一/时区等价、公式与单位；T-05：1 秒/30 分钟/跨日/跨月/方向不符/反向/传错序列/withdrawn/suppressed/NaN/Inf/负/零/naive/quote_timestamp 不等等全拒 |
| AC-6 | 去重 | PASS | T-06：`MacroSeries` 样例解析后 `DEDUP_NEW → DEDUP_DUPLICATE`，不同 `release_id` 同签名仍 duplicate，同哈希异载荷 `AMBIGUOUS_RECORD` 且输入映射不变 |
| AC-7 | Parquet 契约与发布 | PASS | T-07：`SCHEMAS["fx.price_intraday"]["v1"]` 列顺序与字段一致、`REQUIRES_RELEASE`、`ROW_GATES` 指向门禁；缺 `release_batches` `RELEASE_REF_MISSING`、缺覆盖 release `RELEASE_COVERAGE_MISSING`；发布 2 批回读列集精确 10 列无派生列、`release` 回读；T-08 非法前缀/naive `published_at`/空序列/重复前缀 `BATCH_EXISTS` |
| AC-8 | 只读视图加载隔离 | PASS | T-09：路径与 BatchRef 两种加载等价、registry 记录、空列表/混用/路径模式带 batch_dirs 拒绝、非本对象 `BASIS_MISMATCH`、BatchRef 哈希/身份/数据集篡改拒绝、跨批 release 与业务键载荷冲突 `AMBIGUOUS_RECORD`、失败后旧状态与 registry 不变 |
| AC-9 | 严格同刻不拼接 | PASS | T-10：仅 10-15 一条共同瞬时；10-29 单侧、10-30 16:30 vs 17:00 错位、10-31/11-02 单侧均 `BASIS_MISMATCH`；`+08:00`/`Z` 两种写法同一点均可查；窗口过滤与参数校验生效 |
| AC-10 | as_of 选版/异载荷/撤回不复活 | PASS | T-11：10-29 18:00 前 `BASIS_MISMATCH`；as_of 10-30 09:00 v1 `+65.0`；13:00 v2 `+40.0`；10-31 09:00 最新 withdrawn `VALUE_INVALID`（不回退 v2/v1）；suppressed 同理；同 available_at 异载荷 `AMBIGUOUS_RECORD`、同载荷 `+10.0` 正常解析 |
| AC-11 | 2026-10 e2e 端到端 | PASS | T-12：8 行归档解析→去重→发布→视图：`list_common_instants` 精确 3 点，`spreads_in_window` 精确 `+65.0 / -80.0 / 0.0`，含 10-30 错位对排除；`quote_direction`/`unit`/`formula` 恒定 |
| AC-12 | 确定性与报告层零干扰 | PASS | T-13：两次重跑 parquet 字节、manifest 字节、价差序列逐字节/逐值一致；AST 确认适配器导入仅 stdlib+域契约无 `report_snapshot`/`renderer`；`RELEASE_GATE_TABLE_V1` 为只读映射且三键与 `official` required/optional 域不变 |
| AC-13 | RawArtifact 安全与端到端可用 | PASS | T-14：符号链接逃逸 `SYMLINK_ESCAPE`、哈希不符 `RAW_HASH_MISMATCH`、私有绝对路径 URI `RAW_URI_INVALID`；失败时未创建批次目录；合法样例可解析→发布→派生 `+65.0 pips` |
| AC-14 | 本地隔离全组、规范与 CI | PASS | 十一组全绿（见 §6）；附录 `345`（19/30/40/209/47）`ERRS []` `SUGG 0`；`test_rmb_fx_spec_traceability.py` 零改动 `12 passed`；负向对照 A/B/C/D 见 §3；GitHub Actions run `49708658824`（pull_request，head `ea2838bf`）success：job `test` 10/10，日志 **`381 passed in 209.08s`** / **`406 passed in 210.06s`** |

### 5.1 待回填

- AC-14：推送分支与 PR、确认 GitHub Actions 同 SHA success 后 append-only 回填（CI run 计数 + 本地十一组对照）。

---

## 6. 附：十一组隔离测试原始输出（`impl_sha 96036281`）

```
G1: 7 passed in 0.17s
G2: 20 passed in 88.64s (0:01:28)
G3: 39 passed in 194.52s (0:03:14)
G4: 71 passed in 54.89s
G5: 12 passed in 0.86s
G6: 19 passed in 2.36s
G7: 19 passed in 7.06s
G8: 18 passed in 26.46s
G9: 14 passed in 5.08s
G10: 381 passed in 447.05s (0:07:27)
G11: 406 passed in 433.36s (0:07:13)
```

（G1–G11 全部 EXIT=0、0 skipped、0 errors；G5 为 `test_rmb_fx_spec_traceability.py` 零改动 12 条。）

### 5.2 回填（append-only，2026-12-16）

- PR #20（`feat/rmb-fx-adapter-onoffshore` → `main`），report 提交 `ea2838bf4c3150c00b78572cb9819d85144ed682`，GitHub Actions run **`49708658824`**（event=pull_request）**success**：job `test` steps 10/10、日志 **`381 passed in 209.08s`** / **`406 passed in 210.06s`**；本地十一组 `7 / 20 / 39 / 71 / 12 / 19 / 19 / 18 / 14 / 381 / 406` 与云端完全一致。
