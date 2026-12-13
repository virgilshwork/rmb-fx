# Round-01 实施计划：中美 10Y 利差与双序列共同观测日门禁

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261213-rmb-fx-yield-spread` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `d414be07dc7bf4319d3642d933a710ee84c8c828`（短 SHA `d414be0`） |
| 规划输入 HEAD | `feat/rmb-fx-yield-spread` @ `3c9cc89d65674e1b06e8dc25d49dd2c0a0abfa9e`（短 SHA `3c9cc89`，含 `request.md`） |
| 任务分支与 PR 目标 | `feat/rmb-fx-yield-spread` → `main` |
| 规划方 / 执行方 | `agy` / `Hermes` |
| 执行方报告路径 | `.ai/tasks/20261213-rmb-fx-yield-spread/round-01/report.md` |
| 现状测试基线 | `tests/test_rmb_fx_safe_monthly.py`：**15 passed**；`tests/test_rmb_fx_*.py`：**201 passed**；`tests/` 全量：**226 passed** |
| 允许改动路径 | 仅新增 `src/domains/rmb_fx/yield_spread.py`、`tests/test_rmb_fx_yield_spread.py` 与 `.ai/tasks/20261213-rmb-fx-yield-spread/round-01/report.md` |

---

## 2. 现状基线核对

以下签名、字段与行号均经直接读取当前仓库源码核实：

1. **`src/domains/rmb_fx/contracts.py`**
   - `ObservationStatus`（L38-L41）：`REPORTED = "reported"`、`SUPPRESSED = "suppressed"`、`WITHDRAWN = "withdrawn"`。
   - `Unit`（L64-L71）：`PCT = "pct"`、`INDEX_PT = "index_pt"`、`USD_MN = "usd_mn"`、`CNY_MN = "cny_mn"`、`BP = "bp"`（注释明确 "`bp` 仅用于利差派生值"）。
   - `TradingCalendarEntry`（L147-L170）：字段 `calendar_version: str`、`series_id: str`、`calendar_date: date`、`expected_value: bool`、`basis: str`、`coverage_start: date`、`coverage_end: date`；`object_name = "ref.trading_calendar"`（L160）；`business_key() -> (calendar_version, series_id, calendar_date)`（L162-L163）；`content_signature() -> (expected_value, basis, coverage_start, coverage_end)`（L168-L169）。
   - `MacroObservation`（L334-L363）：字段 `series_id: str`、`period_start: date`、`period_end: date`、`release_id: str`、`status: ObservationStatus`、`source_locator: str`、`value: float | None = None`、`observation_date: date | None = None`；`object_name = "macro.observation"`（L348）；`business_key() -> (series_id, period_start, period_end, release_id)`（L350-L351）；`logical_key() -> (series_id, period_start, period_end)`（L353-L354）；`content_signature() -> (value, status.value, observation_date)`（L356-L362）。
2. **`src/domains/rmb_fx/gates.py`**
   - `check_calendar_row(row: TradingCalendarEntry)`（L183-L194）：校验 `calendar_version` / `series_id` / `basis` 非空，且 `coverage_start <= calendar_date <= coverage_end`（否则 `CALENDAR_OUT_OF_COVERAGE`）。
   - `check_macro_observation_row(row: MacroObservation)`（L272-L282）：校验 `period_start <= period_end`、`reported` 必有有限数值、非 `reported` 必为 `None`，且若 `observation_date is not None` 则必满足 `period_start <= observation_date <= period_end`（否则 `OBSERVATION_DATE_OUT_OF_PERIOD`）。
3. **`src/domains/rmb_fx/publish.py` 与 `src/domains/rmb_fx/parquet_batch.py`**
   - `BatchSpec`（`publish.py` L56-L65）：`batch_id`、`dataset`、`object_name`、`schema_version`、`rows`、`published_at: datetime | None = None`。
   - `ROW_GATES`（`publish.py` L47-L53）：已登记 `"ref.trading_calendar": check_calendar_row` 与 `"macro.observation": check_macro_observation_row`。
   - `SCHEMAS`（`parquet_batch.py` L51-L139）：已定义 `"core.release"@"v1"`（L52-L70）、`"macro.observation"@"v1"`（L71-L82，含 `observation_date: DATE`）、`"ref.trading_calendar"@"v1"`（L128-L138）。
   - `REQUIRES_RELEASE`（`parquet_batch.py` L159-L166）：包含 `"macro.observation"`，不包含 `"ref.trading_calendar"`（日历批次发布无需 `release_batches`，`load_batch()` 返回 `releases={}`）。
   - `publish_parquet_batch(spec, out_dir, release_batches=None) -> ParquetManifest`（`parquet_batch.py` L289-L419）：批次布局 `<out_dir>/<dataset>/<batch_id>/{manifest.json, rows.parquet}`（L363、L374、L396）。
   - `LoadedBatch`（L712-L719）与 `load_batch(batch_dir: str | Path) -> LoadedBatch`（L722-L735）：唯一校验读取入口，自动完成清单结构、列契约、SHA-256、行数与 `release_batches` 覆盖校验。
4. **`src/domains/rmb_fx/view.py`**
   - `VIEW_OBJECT = "macro.observation"`（L30）；`ViewError(code: str, message: str)`（L44-L50）。
   - `BatchRef(dataset, batch_id, manifest_sha256)`（L53-L66）、`_manifest_sha(path)`（L69-L70）、`register_batches(batches) -> tuple[BatchRef, ...]`（L73-L85）、`_release_signature(release)`（L88-L98）。
   - `ViewStore.load(batches, *, batch_dirs=None, after_insert=None) -> int`（L124-L176）：显式批次登记、同键载荷冲突拒载（`OBSERVATION_CONFLICT` / `RELEASE_CONFLICT`）、DuckDB 事务内原子替换表。
5. **`src/domains/rmb_fx/monthly.py`**
   - `TZ = timezone(timedelta(hours=8), "UTC+08:00")`（L22）；四态常量 `STATE_VALUE = "value"`、`STATE_WITHDRAWN = "withdrawn"`、`STATE_SUPPRESSED = "suppressed"`、`STATE_MISSING = "missing"`（L25-L28）。
   - `MonthWindow`（L40-L56）与 `month_window(month: date) -> MonthWindow`（L59-L65）：归一化到自然月 `[period_start, period_end]`，默认 `cutoff = 月末 23:59:59.999999+08:00`（含边界）。
6. **`src/domains/rmb_fx/safe_view.py`（参考风格，本轮不修改）**
   - `SafeStore.monthly()`（L191-L250）：无时区 `as_of` 抛 `ViewError("AS_OF_NAIVE", ...)`（L205-L206）；同最新 `available_at` 存在多个不同载荷时抛 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS", ...)`（L229-L237，不同 `release_id` 相同载荷不算歧义）。
   - `SafeStore.monthly_net()`（L253-L314）与 `SafeStore.compute_net_change()`（L316-L404）：统一采用 `strict: bool = False`、`*_status`（`"ok"` / `"blocked"`）、`blocker_code` / `blocker_detail` 风格；`base_start >= curr_start` 与 `AS_OF_NAIVE` 均不受 `strict` 影响立即抛 `ViewError`（L342-L349）；缺省 `as_of=None` 时基期与当期共享 `curr_window.cutoff`（L347-L358）。
7. **`src/domains/rmb_fx/fx_monthly.py`（同类日历参考，本轮不修改）**
   - `FxStore.expected_observation()`（L287-L326）：区间合并判连续覆盖（`start <= merged[-1][1] + timedelta(days=1)`）与 `CODE_CALENDAR_UNCOVERED`、`CODE_OBSERVATION_MISSING`、`CODE_OBSERVATION_WITHDRAWN`、`CODE_OBSERVATION_SUPPRESSED`、`CODE_BASE_OBSERVATION_MISSING`、`CODE_BASE_MONTH_INVALID`（L35-L43）。
8. **`tests/test_rmb_fx_safe_monthly.py`**
   - 合成夹具模式：`_release(rid, at)`（L22-L29）+ `publish_parquet_batch(BatchSpec(..., object_name="core.release"), out)` + 观测批次 `publish_parquet_batch(BatchSpec(...), out, release_batches=[rel.path]).path`（L32-L69），全部落在 `tmp_path` 下离线运行。

---

## 3. 待决项裁决（D-1 / D-2 / D-3）

| 编号 | 待决项 | 定稿值 | 裁决依据 |
|---|---|---|---|
| **D-1** | 默认序列与日历版本常量 | `CN10Y = "yield.cn_10y"`、`CN10Y_CALENDAR_VERSION = "cal-cn-bond-2026"`、`US10Y = "yield.us_10y"`、`US10Y_CALENDAR_VERSION = "cal-us-tsy-2026"` | 采纳 `request.md` 建议默认值。与 `fx_monthly.py` 现有 `<domain>.<series>` + `cal-<market>-<year>` 命名完全对齐；两地债市日历版本解耦（中国银行间债市 vs 美国国债市场），可独立表达中美国庆/春节/感恩节等错峰休市；所有查询方法保留显式关键字参数默认值，支持跨年日历版本演进而不破坏调用契约。 |
| **D-2** | 日频收益率在 `macro.observation` 的行匹配口径 | 严格三等式匹配：`period_start == common_date` **AND** `period_end == common_date` **AND** `observation_date == common_date`（`observation_date IS NULL` 的行一律忽略） | 采纳 `request.md` 建议默认值。`MacroObservation` 同表承载日频与月频序列，`check_macro_observation_row()`（`gates.py` L272-L282）允许月频行携带月末 `observation_date` 或 `observation_date=None`。仅凭 `observation_date == common_date` 会让月均行（如 `period_start=10-01, period_end=10-31, observation_date=10-30`）混入日点位；仅凭 `period_start == period_end == common_date` 会放过未标注观测日的占位行。三等式联合匹配从查询层彻底封死月频混入、错日配对与前日回填。 |
| **D-3** | 利差方向约定 | 固定 `spread_pct = cn_yield_pct - us_yield_pct`、`spread_bp = spread_pct * 100.0`，返回体显式携带 `spread_formula = "cn_10y - us_10y"`、`unit = "bp"`、`spread_source = "computed:macro.observation"` | 采纳 `request.md` 建议默认值。符合人民币汇率与宏观分析领域“中美利差 = 中债 10Y − 美债 10Y”（倒挂为负 bp）的标准口径；固定方向避免调用方传参翻转造成上下游口径冲突；返回体自带公式、单位与派生来源，对齐 `safe_view.py` 与 `fx_monthly.py` 的可溯源契约。 |

---

## 4. 设计

新增独立隔离模块 `src/domains/rmb_fx/yield_spread.py`，提供隔离视图类 `YieldSpreadStore` 及对应常量，消费已发布的 `macro.observation` 与 `ref.trading_calendar` Parquet 批次。

### 4.1 常量与错误码（全部加入模块 `__all__`）

```python
OBS_OBJECT = "macro.observation"
CAL_OBJECT = "ref.trading_calendar"
YIELD_SPREAD_OBJECTS = (OBS_OBJECT, CAL_OBJECT)

CN10Y = "yield.cn_10y"
US10Y = "yield.us_10y"
CN10Y_CALENDAR_VERSION = "cal-cn-bond-2026"
US10Y_CALENDAR_VERSION = "cal-us-tsy-2026"

INPUT_UNIT = Unit.PCT.value                  # "pct"
SPREAD_UNIT = Unit.BP.value                  # "bp"
SPREAD_FORMULA = "cn_10y - us_10y"
SPREAD_SOURCE = "computed:macro.observation"

CODE_CALENDAR_UNCOVERED = "CALENDAR_UNCOVERED"
CODE_OBSERVATION_MISSING = "OBSERVATION_MISSING"
CODE_BASE_OBSERVATION_MISSING = "BASE_OBSERVATION_MISSING"
CODE_OBSERVATION_WITHDRAWN = "OBSERVATION_WITHDRAWN"
CODE_OBSERVATION_SUPPRESSED = "OBSERVATION_SUPPRESSED"
CODE_OBSERVATION_INVALID = "OBSERVATION_INVALID"
CODE_AS_OF_NAIVE = "AS_OF_NAIVE"
CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"
CODE_YIELD_SPREAD_AMBIGUOUS = "YIELD_SPREAD_AMBIGUOUS"
CODE_YIELD_SCOPE_UNSUPPORTED = "YIELD_SCOPE_UNSUPPORTED"
```

- **歧义错误码最终定名裁决**：新增 `CODE_YIELD_SPREAD_AMBIGUOUS = "YIELD_SPREAD_AMBIGUOUS"`，**不复用** `SAFE_AVAILABLE_AT_AMBIGUOUS`。依据：`safe_view.py` 使用 `SAFE_AVAILABLE_AT_AMBIGUOUS`、`fx_monthly.py` 使用 `FX_AVAILABLE_AT_AMBIGUOUS`，均按子域前缀隔离；收益率利差属 `macro.observation` 域，独立命名可避免与外管局 SAFE 模块混淆。
- **统一异常类型**：模块内所有显式抛错均复用 `src.domains.rmb_fx.view.ViewError(code, message)`，与 `SafeStore` / `FxStore` 保持一致。
- **状态常量复用**：复用 `monthly.py` 的 `STATE_VALUE`、`STATE_WITHDRAWN`、`STATE_SUPPRESSED`、`STATE_MISSING`；单侧发生同刻载荷歧义时，该侧状态记为 `"ambiguous"`。

### 4.2 `YieldSpreadStore` 存储结构与加载契约

- `__init__(self, conn: duckdb.DuckDBPyConnection | None = None) -> None`：创建隔离内存 DuckDB 连接（或使用传入连接），初始化三张表：
  - `obs`：`(series_id VARCHAR, period_start DATE, period_end DATE, release_id VARCHAR, status VARCHAR, source_locator VARCHAR, value DOUBLE, observation_date DATE, object_name VARCHAR, batch_id VARCHAR)`
  - `cal`：`(calendar_version VARCHAR, series_id VARCHAR, calendar_date DATE, expected_value BOOLEAN, basis VARCHAR, coverage_start DATE, coverage_end DATE, batch_id VARCHAR)`
  - `release`：`(release_id VARCHAR, source_vintage VARCHAR, availability_basis VARCHAR, available_at_iso VARCHAR, available_at_epoch DOUBLE, published_date DATE, source_timezone VARCHAR, raw_sha256 VARCHAR)`
- 属性：`conn -> duckdb.DuckDBPyConnection`、`registry -> tuple[BatchRef, ...]`；方法 `count() -> dict[str, int]` 返回 `{"obs": ..., "cal": ..., "release": ...}`。
- `load(self, batches: Sequence[str | Path | BatchRef], *, batch_dirs: Sequence[str | Path] | None = None, after_insert: Callable[[], None] | None = None) -> int`：
  1. 空 `batches` 抛 `ViewError("BATCH_SET_EMPTY", ...)`。
  2. `BatchRef` 校验逻辑与 `ViewStore._resolve_dirs()` 完全一致（`BATCH_SET_INVALID`、`REGISTRY_IDENTITY_MISMATCH`、`REGISTRY_MISMATCH`）。
  3. 逐批经 `load_batch(batch_dir)` 校验加载；若 `loaded.object_name not in YIELD_SPREAD_OBJECTS` 抛 `ViewError(CODE_YIELD_SCOPE_UNSUPPORTED, ...)`。
  4. `_merge()` 冲突检查：
     - `release`：同 `release_id` 按 `view._release_signature(release)` 比对，不一致抛 `ViewError("RELEASE_CONFLICT", ...)`。
     - `cal`：键 `(calendar_version, series_id, calendar_date)`，载荷 `(bool(expected_value), basis, coverage_start, coverage_end)`，不一致抛 `ViewError("CALENDAR_CONFLICT", ...)`。
     - `obs`：键 `(series_id, period_start, period_end, release_id)`，载荷 `(str(status), source_locator, _canonical_float(value), observation_date)`，不一致抛 `ViewError("OBSERVATION_CONFLICT", ...)`。
  5. 在 DuckDB 单事务（`BEGIN TRANSACTION` → 建 `obs_new` / `cal_new` / `rel_new` → 写入 → 若提供则调用 `after_insert()` → `DROP` 旧表 → `ALTER RENAME` → `COMMIT`）内原子替换；任一异常执行 `ROLLBACK`，旧表与 `self._registry` 不变。成功返回写入 `obs` 行数。

### 4.3 核心函数签名与返回体完整字段清单

#### (1) `YieldSpreadStore.common_observation_date()`

```python
def common_observation_date(
    self,
    month: date,
    *,
    cn_series: str = CN10Y,
    us_series: str = US10Y,
    cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
    us_calendar_version: str = US10Y_CALENDAR_VERSION,
) -> date:
```

- 语义：返回报告自然月 `month_window(month)` 内两侧同时 `expected_value=True` 的**最后一个**日期（`datetime.date`）。
- 失败行为：任一侧日历版本缺失、同月覆盖存在断档、覆盖区间未完全覆盖 `[period_start, period_end]`、或该月内两侧无任何共同 `expected_value=True` 日期，均直接 `raise ViewError(CODE_CALENDAR_UNCOVERED, detail)`。

#### (2) `YieldSpreadStore.monthly_spread()`

```python
def monthly_spread(
    self,
    month: date,
    *,
    as_of: datetime | None = None,
    strict: bool = False,
    cn_series: str = CN10Y,
    us_series: str = US10Y,
    cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
    us_calendar_version: str = US10Y_CALENDAR_VERSION,
) -> dict:
```

- 参数快速失败（不受 `strict` 影响）：`cutoff = as_of or month_window(month).cutoff`；若 `cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None`，立即 `raise ViewError(CODE_AS_OF_NAIVE, "显式 as_of 必须带时区")`。
- 阻断行为：命中 `CALENDAR_UNCOVERED`、`YIELD_SPREAD_AMBIGUOUS`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`OBSERVATION_INVALID` 任一阻断时：
  - `strict=True`：立即 `raise ViewError(blocker_code, blocker_detail)`；
  - `strict=False`：返回 `spread_status = "blocked"`、`spread_pct = None`、`spread_bp = None`、`spread_source = None` 及非空 `blocker_code`、`blocker_detail`。
- **完整返回体字段清单（25 个键，正常与阻断均保持完整键集合）**：

| 字段 | 类型 | 正常 (`spread_status="ok"`) | 阻断 (`spread_status="blocked"`) |
|---|---|---|---|
| `report_month` | `str` | `window.period_start.isoformat()`（如 `"2026-10-01"`） | 同左 |
| `as_of` | `str` | `cutoff.isoformat()` | 同左 |
| `cutoff_source` | `str` | `"explicit as_of"` 或 `"month_window default"` | 同左 |
| `cn_series` | `str` | `cn_series` | 同左 |
| `us_series` | `str` | `us_series` | 同左 |
| `cn_calendar_version` | `str` | `cn_calendar_version` | 同左 |
| `us_calendar_version` | `str` | `us_calendar_version` | 同左 |
| `common_observation_date` | `str \| None` | `common_date.isoformat()` | `CALENDAR_UNCOVERED` 时为 `None`，其余为 `common_date.isoformat()` |
| `cn_state` | `str \| None` | `"value"` | `CALENDAR_UNCOVERED` 时为 `None`；其余为 `"value"` / `"missing"` / `"withdrawn"` / `"suppressed"` / `"ambiguous"` |
| `us_state` | `str \| None` | `"value"` | `CALENDAR_UNCOVERED` 或 CN 先触发 `"ambiguous"` 时为 `None`；其余同上 |
| `cn_release_id` | `str \| None` | 选中版本 `release_id` | 选中时为 `release_id`，未选中/阻断前置为 `None` |
| `us_release_id` | `str \| None` | 选中版本 `release_id` | 同上 |
| `cn_available_at` | `str \| None` | 选中版本 `available_at`（ISO-8601） | 选中时为 ISO-8601，否则 `None` |
| `us_available_at` | `str \| None` | 选中版本 `available_at`（ISO-8601） | 同上 |
| `cn_yield_pct` | `float \| None` | 中债 10Y 有限数值（`pct`） | 仅该侧有效时为数值，否则 `None` |
| `us_yield_pct` | `float \| None` | 美债 10Y 有限数值（`pct`） | 仅该侧有效时为数值，否则 `None` |
| `input_unit` | `str` | `"pct"`（`INPUT_UNIT`） | `"pct"` |
| `unit` | `str` | `"bp"`（`SPREAD_UNIT`） | `"bp"` |
| `spread_formula` | `str` | `"cn_10y - us_10y"`（`SPREAD_FORMULA`） | `"cn_10y - us_10y"` |
| `spread_pct` | `float \| None` | `cn_yield_pct - us_yield_pct` | `None` |
| `spread_bp` | `float \| None` | `spread_pct * 100.0` | `None` |
| `spread_source` | `str \| None` | `"computed:macro.observation"` | `None` |
| `spread_status` | `str` | `"ok"` | `"blocked"` |
| `blocker_code` | `str \| None` | `None` | 阻断码字符串 |
| `blocker_detail` | `str \| None` | `None` | 含序列、月份、共同日/时点的可定位中文说明 |

#### (3) `YieldSpreadStore.compute_spread_change()`

```python
def compute_spread_change(
    self,
    month: date,
    *,
    base_month: date | None = None,
    as_of: datetime | None = None,
    strict: bool = False,
    cn_series: str = CN10Y,
    us_series: str = US10Y,
    cn_calendar_version: str = CN10Y_CALENDAR_VERSION,
    us_calendar_version: str = US10Y_CALENDAR_VERSION,
) -> dict:
```

- 参数快速失败（不受 `strict` 影响，按固定顺序检查）：
  1. `curr_window = month_window(month)`，`curr_start = curr_window.period_start`。
  2. `base_start = month_window(base_month).period_start if base_month is not None else (curr_start - timedelta(days=1)).replace(day=1)`。
  3. 若 `base_start >= curr_start` → 立即 `raise ViewError(CODE_BASE_MONTH_INVALID, f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")`。
  4. `cutoff = as_of or curr_window.cutoff`；若 `cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None` → 立即 `raise ViewError(CODE_AS_OF_NAIVE, "显式 as_of 必须带时区")`。
- 同截面收敛：基期与当期均以**同一 `cutoff`** 调用 `self.monthly_spread(..., as_of=cutoff, strict=False, ...)`。
- 阻断优先级（先基期，后当期）：
  1. 若 `base["spread_status"] != "ok"`：
     - 若 `base["blocker_code"] == CODE_OBSERVATION_MISSING`，映射为 `CODE_BASE_OBSERVATION_MISSING`；
     - 其余阻断码（`CALENDAR_UNCOVERED` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED` / `OBSERVATION_INVALID` / `YIELD_SPREAD_AMBIGUOUS`）原样沿用；
     - `blocker_detail = f"基期 {base_start.isoformat()}: {base['blocker_detail']}"`。
  2. 否则若 `current["spread_status"] != "ok"`：
     - 沿用 `current["blocker_code"]`；
     - `blocker_detail = f"当期 {curr_start.isoformat()}: {current['blocker_detail']}"`。
  3. 命中阻断时：`strict=True` 抛 `ViewError(blocker_code, blocker_detail)`；`strict=False` 返回 `change_status="blocked"`、`spread_change_bp=None`、`change_source=None`。
- **完整返回体字段清单（21 个键）**：

| 字段 | 类型 | 正常 (`change_status="ok"`) | 阻断 (`change_status="blocked"`) |
|---|---|---|---|
| `report_month` | `str` | `curr_start.isoformat()` | 同左 |
| `base_month` | `str` | `base_start.isoformat()` | 同左 |
| `as_of` | `str` | `cutoff.isoformat()` | 同左 |
| `cutoff_source` | `str` | `"explicit as_of"` 或 `"month_window default"` | 同左 |
| `cn_series` | `str` | `cn_series` | 同左 |
| `us_series` | `str` | `us_series` | 同左 |
| `cn_calendar_version` | `str` | `cn_calendar_version` | 同左 |
| `us_calendar_version` | `str` | `us_calendar_version` | 同左 |
| `unit` | `str` | `"bp"`（`SPREAD_UNIT`） | `"bp"` |
| `spread_formula` | `str` | `"cn_10y - us_10y"` | `"cn_10y - us_10y"` |
| `base_common_observation_date` | `str \| None` | `base["common_observation_date"]` | 同左 |
| `current_common_observation_date` | `str \| None` | `current["common_observation_date"]` | 同左 |
| `base_spread_status` | `str` | `"ok"` | `base["spread_status"]` |
| `current_spread_status` | `str` | `"ok"` | `current["spread_status"]` |
| `base_spread_bp` | `float \| None` | 基期利差（`bp`） | `base["spread_bp"]` |
| `current_spread_bp` | `float \| None` | 当期利差（`bp`） | `current["spread_bp"]` |
| `spread_change_bp` | `float \| None` | `current["spread_bp"] - base["spread_bp"]` | `None` |
| `change_source` | `str \| None` | `"computed:macro.observation"` | `None` |
| `change_status` | `str` | `"ok"` | `"blocked"` |
| `blocker_code` | `str \| None` | `None` | 阻断码字符串 |
| `blocker_detail` | `str \| None` | `None` | 含基期/当期前缀的可定位说明 |

### 4.4 日历连续覆盖算法

对给定自然月 `window = month_window(month)`（`[window.period_start, window.period_end]`，自动处理 28/29/30/31 天及闰年 2 月），按以下顺序执行：

1. **单侧区间合并校验**（先校验 `cn_series/cn_calendar_version`，再校验 `us_series/us_calendar_version`）：
   - 查询 `SELECT DISTINCT coverage_start, coverage_end FROM cal WHERE series_id = ? AND calendar_version = ? ORDER BY coverage_start, coverage_end`。
   - 结果为空 → 抛 `ViewError(CODE_CALENDAR_UNCOVERED, ...)`。
   - 区间合并：
     ```python
     merged: list[list[date]] = []
     for start, end in spans:
         if merged and start <= merged[-1][1] + timedelta(days=1):
             if end > merged[-1][1]:
                 merged[-1][1] = end
         else:
             merged.append([start, end])
     ```
   - **同月断档判定**：若两段为 `[10-01, 10-15]` 与 `[10-17, 10-31]`，因 `10-17 > 10-15 + 1 day` 不合并，无任何合并段满足 `m[0] <= 10-01 and m[1] >= 10-31` → 报 `CALENDAR_UNCOVERED`。首尾相接段 `[10-01, 10-15]` 与 `[10-16, 10-31]` 合并为 `[10-01, 10-31]` → 覆盖通过。
   - **跨月边界判定**：`[09-15, 10-30]` 漏 `10-31`（`m[1] < period_end`）、`[10-02, 11-15]` 漏 `10-01`（`m[0] > period_start`）均报 `CALENDAR_UNCOVERED`；`[09-15, 10-15]` + `[10-16, 11-15]` 合并为 `[09-15, 11-15]`，完全包含 `[10-01, 10-31]` → 覆盖通过。
2. **共同观测日交集求最大日**：
   ```sql
   SELECT max(c.calendar_date)
   FROM cal c
   JOIN cal u ON c.calendar_date = u.calendar_date
   WHERE c.series_id = ? AND c.calendar_version = ? AND c.expected_value = TRUE
     AND u.series_id = ? AND u.calendar_version = ? AND u.expected_value = TRUE
     AND c.calendar_date BETWEEN ? AND ?
   ```
   - 若返回 `None`（包括两侧 `expected_value=True` 日期完全错开、任一侧该月全为 `False`、或该月无任何明细行）→ 抛 `ViewError(CODE_CALENDAR_UNCOVERED, ...)`。

### 4.5 选版与防错配口径

1. **先锁定共同观测日，再按同一 `as_of` 选版**：两侧独立调用内部选版函数 `_select_side(series_id, common_date, cutoff)`。
2. **严格按 D-2 匹配（前日回填禁止、错日配对禁止、月频混入禁止）**：
   - SQL 仅查 `WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ? AND o.observation_date = ?`（四个参数依次为 `series_id, common_date, common_date, common_date`），联结 `release` 取 `r.available_at_iso`。
   - **微秒级精确时刻过滤**：在 Python 层解析 `available_at_dt = datetime.fromisoformat(row["available_at_iso"])`，以精确时区感知比较 `available_at_dt <= cutoff` 过滤可见候选（避免 IEEE 754 `DOUBLE` 表示 `.999999` 截止时刻时的亚微秒舍入误差，并天然支持 CN `UTC+08:00` 与 US `UTC-04:00`/`UTC-05:00` 跨时区比较），按 `(available_at_dt, release_id)` 降序排列。
3. **缺报价判定**：可见候选为空 → 返回 `state = STATE_MISSING`、`blocker_code = CODE_OBSERVATION_MISSING`。即使该序列在 `common_date - 1 day` 有有效报价，或同月存在月频汇总行，均不得借用。
4. **同刻载荷歧义判定**：
   - 取 `latest = visible[0]["available_at_dt"]`，收集全部 `available_at_dt == latest` 的候选 `tied`。
   - 计算去重载荷集合 `{(r["status"], _canonical_float(r["value"]), r["observation_date"]) for r in tied}`（载荷不含 `release_id`；其中 `_canonical_float(v)` 将 `float('nan')` 归一为哨兵 `("nan",)` 避免 `nan != nan` 误判）。
   - 若载荷种类 `> 1` → 抛 `ViewError(CODE_YIELD_SPREAD_AMBIGUOUS, ...)`，消息列出全部冲突 `release_id`（排序后）。
   - 若载荷完全一致（即使跨时区表示同一瞬时、且来自不同 `release_id`）→ 不算歧义，取排序首位继续。
5. **三态与非有限防御**：
   - `status == "withdrawn"` → `state = STATE_WITHDRAWN`、`value = None`、`blocker_code = CODE_OBSERVATION_WITHDRAWN`（绝不复活更早可见版本）。
   - `status == "suppressed"` → `state = STATE_SUPPRESSED`、`value = None`、`blocker_code = CODE_OBSERVATION_SUPPRESSED`。
   - `status == "reported"`：校验 `isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)`；不满足（`None` / `NaN` / `±Inf` / 非数值）→ `state = STATE_VALUE`、`value = None`、`blocker_code = CODE_OBSERVATION_INVALID`（绝不补零）；满足 → `state = STATE_VALUE`、`value = float(v)`、`blocker_code = None`。
   - 其他未知 `status` → `blocker_code = CODE_OBSERVATION_INVALID`。
6. **双侧阻断汇总顺序**：先执行 CN 选版、再执行 US 选版；若任一侧抛 `YIELD_SPREAD_AMBIGUOUS` 则立即按 `strict` 处置；若两侧均未抛歧义异常，按“先检查 CN 阻断、再检查 US 阻断”的确定性顺序返回首个阻断码，并在返回体中如实填报两侧各自的 `*_state` / `*_yield_pct` / `*_release_id` / `*_available_at`。

### 4.6 单位与派生

- 输入收益率单位约定为 `pct`（例如 `2.15` 表示 `2.15%`，对应 `contracts.Unit.PCT`）。
- 单期利差：`spread_pct = cn_yield_pct - us_yield_pct`，`spread_bp = spread_pct * 100.0`，不进行隐式四舍五入（保持原始浮点精度，与 `safe_view.py` / `fx_monthly.py` 一致）。
- 两期利差变动：`spread_change_bp = current_spread_bp - base_spread_bp`，不做百分比计算（避免零基期除零及倒挂/翻正符号失真）。
- 固定溯源字段：`unit = "bp"`、`input_unit = "pct"`、`spread_formula = "cn_10y - us_10y"`、`spread_source = "computed:macro.observation"`（变动接口对应 `change_source = "computed:macro.observation"`）。

---

## 5. 实现步骤

1. **基线核验**：确认当前工作区处于分支 `feat/rmb-fx-yield-spread`、父提交包含 `d414be0` 与本轮 `plan.md`，工作区干净，未挂载任何生产数据目录。
2. **编写测试文件（用于负向对照）**：新建 `tests/test_rmb_fx_yield_spread.py`，编写第 6 节定义的全部 **9** 条测试用例（`YS-01` ~ `YS-09`）。为保证未实现源码前 pytest 能完整收集全部 9 条并逐条报失败（而非在模块导入阶段因单条收集错误中止），测试文件通过共享辅助函数 `_mod()` 延迟导入 `src.domains.rmb_fx.yield_spread`。
3. **执行负向对照**：在**尚未创建** `src/domains/rmb_fx/yield_spread.py` 时，按第 7 节命令在离线隔离容器中运行 `tests/test_rmb_fx_yield_spread.py`，确认 **9 failed**（退出码 `1`），完整保留原始输出写入 `report.md`。
4. **实现核心模块**：新建 `src/domains/rmb_fx/yield_spread.py`，严格按第 4 节实现全部常量、`YieldSpreadStore`（`__init__`、`conn`、`registry`、`load`、`count`、`common_observation_date`、`monthly_spread`、`compute_spread_change` 及内部校验/合并/选版辅助方法）与 `__all__` 导出清单。
5. **运行本地隔离全量验证**：按第 8 节命令依次记录 `local_sha`（40 位）、镜像内 `duckdb` / `pytest` 版本，执行三组回归并确认计数精确命中：`9 passed` / `210 passed` / `235 passed`，且既有 `tests/test_rmb_fx_safe_monthly.py` 维持 `15 passed`。
6. **范围与脱敏自检**：执行 `git status --short` 与 `git diff --name-only d414be0..HEAD`，确认仅包含允许改动路径内的文件；确认无私网 IP、私有绝对路径、个人邮箱或凭据；以脱敏身份 `hermes <hermes@local>` 提交实现。
7. **撰写报告并推送触发云端 CI**：将完整 40 位 `impl_sha`、`local_sha`、依赖版本、负向对照与三组测试原始输出写入 `.ai/tasks/20261213-rmb-fx-yield-spread/round-01/report.md` 并推送分支至远端；在面向 `main` 的 PR 上获取云端 `CI / test` 同 SHA 实测结果（不合并 PR）。

---

## 6. 测试矩阵（新增用例数 `N = 9`）

测试计数自洽表：

| 测试集 | 基线数 | 新增数 `N` | 期望通过数 |
|---|---:|---:|---:|
| 定向 `tests/test_rmb_fx_yield_spread.py` | 0 | 9 | **9 passed** |
| 既有 `tests/test_rmb_fx_safe_monthly.py`（不修改） | 15 | 0 | **15 passed** |
| `tests/test_rmb_fx_*.py` | 201 | 9 | **210 passed** |
| `tests/` 全量 | 226 | 9 | **235 passed** |

逐条用例清单（均使用 `publish_parquet_batch` + `BatchSpec` 在 `tmp_path` 下构造合成 Parquet 批次）：

| 编号 | 测试函数名 | 夹具要点 | 断言要点 | 期望结果 |
|---|---|---|---|---|
| `YS-01` | `test_common_observation_date_picks_last_shared_trading_day` | (1) 10 月 CN `10-28/29/30` 均 `True`，US `10-28/29` `True`、`10-30` `False`；(2) 9 月双侧末日均为 `09-30` `True`；(3) 11 月用两段首尾相接区间 `[11-01..11-15]` + `[11-16..11-30]` 覆盖全月且共同末日 `11-27`。 | `common_observation_date(date(2026, 10, 1)) == date(2026, 10, 29)`；传非月初 `date(2026, 10, 15)` 亦返回 `2026-10-29`；9 月返回 `2026-09-30`；11 月相接区间合并通过并返回 `2026-11-27`。 | PASS |
| `YS-02` | `test_common_observation_date_blocks_calendar_gaps_uncovered_and_no_shared_day` | 构造四组日历夹具：(a) US 缺 `cal-us-tsy-2026`；(b) CN 同月断档 `[10-01..10-15]` 与 `[10-17..10-31]`（缺 `10-16`）；(c) US 跨月覆盖不全 `[09-15..10-30]`（缺 `10-31`）与 `[10-02..11-15]`（缺 `10-01`）；(d) 双侧覆盖全月但 CN 仅 `10-28` `True`、US 仅 `10-29` `True`（无共同日）。 | 四种场景下 `common_observation_date()` 均抛 `ViewError("CALENDAR_UNCOVERED")`；`monthly_spread(..., strict=False)` 返回 `spread_status == "blocked"`、`blocker_code == "CALENDAR_UNCOVERED"`、`common_observation_date is None`、`spread_bp is None`、`spread_source is None`；`strict=True` 抛 `ViewError("CALENDAR_UNCOVERED")`。 | PASS |
| `YS-03` | `test_monthly_spread_positive_and_inverted_negative_bp` | 9 月正利差（CN `3.25`、US `2.75`）；10 月倒挂负利差（CN `2.15`、US `4.28`），且 CN release 用 `UTC+08:00`、US release 用 `UTC-04:00`（同一截止时刻前均可见）。 | 9 月 `spread_pct == pytest.approx(0.50, abs=1e-9)`、`spread_bp == pytest.approx(50.0, abs=1e-9)`；10 月 `spread_pct == pytest.approx(-2.13, abs=1e-9)`、`spread_bp == pytest.approx(-213.0, abs=1e-9)`；核对全部 25 个键、`unit == "bp"`、`input_unit == "pct"`、`spread_formula == "cn_10y - us_10y"`、`spread_source == "computed:macro.observation"`、`spread_status == "ok"`、`blocker_code is None`；核对模块 `__all__` 含全部定稿常量与 `YieldSpreadStore`。 | PASS |
| `YS-04` | `test_monthly_spread_missing_on_common_date_no_backfill_no_mismatch` | 10 月共同日为 `10-30`：(a) CN 在 `10-29`(`2.10`) 与 `10-30`(`2.15`) 有值，US 仅 `10-29`(`4.20`) 有值、`10-30` 无值；(b) US 在 `10-30` 额外提供一条月频行（`period_start=10-01, period_end=10-31, observation_date=10-30, value=4.18`）；(c) US 在 `10-30` 有日频报价但 `available_at` 晚于 `as_of`。 | 三种场景下 `monthly_spread(OCT, strict=False)` 均返回 `spread_status == "blocked"`、`blocker_code == "OBSERVATION_MISSING"`、`common_observation_date == "2026-10-30"`、`cn_state == "value"`、`us_state == "missing"`、`us_yield_pct is None`、`spread_pct is None`、`spread_bp is None`、`spread_source is None`（证实不回填 `10-29`、不错配、不采纳月频行）；`strict=True` 抛 `ViewError("OBSERVATION_MISSING")`。 | PASS |
| `YS-05` | `test_monthly_spread_blocks_withdrawn_suppressed_and_non_finite_values` | 共同日 `10-30`：(a) US 先 `10-30T18:00+08` 报 `4.20`，后 `10-30T20:00+08` 撤回（`WITHDRAWN, value=None`）；(b) CN 为 `SUPPRESSED, value=None`；(c) 经 DuckDB 直接向 `obs` 插入 `status='reported'` 且 `value=float('nan')` / `float('inf')` / `None` 的视图层防御坏行。 | 分别阻断为 `OBSERVATION_WITHDRAWN`（确认不复活 `4.20`）、`OBSERVATION_SUPPRESSED`、`OBSERVATION_INVALID`；`spread_status == "blocked"`、`spread_pct is None`、`spread_bp is None`；`strict=True` 均抛对应 `ViewError`。 | PASS |
| `YS-06` | `test_monthly_spread_same_available_at_ambiguity_vs_identical_payload` | (a) 两个不同 `release_id` 在同一瞬时（`2026-10-30T18:00:00+08:00` 与 `2026-10-30T10:00:00+00:00`）对 US 共同日给出**完全相同载荷**（`4.25`）；(b) 两个不同 `release_id` 在同一瞬时给出**不同载荷**（`4.25` vs `4.30`）。 | (a) 不算歧义，`spread_status == "ok"` 且 `us_yield_pct == 4.25`；(b) `strict=False` 返回 `spread_status == "blocked"`、`blocker_code == "YIELD_SPREAD_AMBIGUOUS"`、`us_state == "ambiguous"`、`blocker_detail` 包含两个冲突 `release_id`；`strict=True` 抛 `ViewError("YIELD_SPREAD_AMBIGUOUS")`。 | PASS |
| `YS-07` | `test_compute_spread_change_sign_flip_zero_base_and_default_cutoff_convergence` | (a) 符号翻转：9 月 `-20.0 bp`（`2.10 - 2.30`）→ 10 月 `+15.0 bp`（`2.45 - 2.30`）；(b) 零基期：9 月 `0.0 bp`（`2.50 - 2.50`）→ 10 月 `-12.0 bp`（`2.38 - 2.50`）；(c) 缺省 `as_of=None` 收敛：9 月数据 `2026-10-15T09:00+08` 才可用、10 月数据 `2026-10-30T20:00+08` 可用；另建一批 9 月数据 `2026-11-01T00:00:00+08:00` 才可用（刚好晚于 10 月末 `.999999` 截止时刻）。 | (a) `spread_change_bp == pytest.approx(35.0, abs=1e-9)`；(b) `spread_change_bp == pytest.approx(-12.0, abs=1e-9)`；(c) 10-15 可用时 `compute_spread_change(OCT)` 不传 `as_of` 得 `change_status == "ok"`、`as_of == "2026-10-31T23:59:59.999999+08:00"`、`cutoff_source == "month_window default"`、`change_source == "computed:macro.observation"`；11-01 零点可用时精确阻断为 `BASE_OBSERVATION_MISSING`（同时验证微秒边界不误穿）。 | PASS |
| `YS-08` | `test_compute_spread_change_blocks_base_current_and_fast_fails_invalid_params` | (a) 基期缺报价、当期缺报价、基期日历未覆盖、基期撤回；(b) 非法参数：同月（`month=date(2026, 10, 15)` 配 `base_month=date(2026, 10, 1)`）、未来基期（`base_month=date(2026, 11, 1)`）、无时区 `as_of`（同时覆盖 `monthly_spread` 与 `compute_spread_change`）。 | (a) 分别返回 `BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`CALENDAR_UNCOVERED`、`OBSERVATION_WITHDRAWN`，`strict=True` 抛对应 `ViewError`；(b) 即使 `strict=False` 仍立即抛 `ViewError("BASE_MONTH_INVALID")` 与 `ViewError("AS_OF_NAIVE")`。 | PASS |
| `YS-09` | `test_store_scope_isolation_conflict_rejection_and_atomic_rollback` | (a) 尝试 `load()` 非目标对象（`safe.crossborder_monthly`）与空列表；(b) 同版本键不同载荷的观测批次与同键不同载荷的日历批次；(c) 通过 `after_insert` 注入 `RuntimeError` 验证事务回滚，并通过 `register_batches()` + 篡改 `manifest.json` 触发 `REGISTRY_MISMATCH`。 | (a) 分别抛 `ViewError("YIELD_SCOPE_UNSUPPORTED")` 与 `ViewError("BATCH_SET_EMPTY")`；(b) 分别抛 `ViewError("OBSERVATION_CONFLICT")` 与 `ViewError("CALENDAR_CONFLICT")`；(c) 回滚后 `store.count()`、`store.registry` 与既有查询结果完全不变；篡改清单抛 `ViewError("REGISTRY_MISMATCH")`。 | PASS |

---

## 7. 负向对照程序

**判定前提**：在 `tests/test_rmb_fx_yield_spread.py` 已落盘、但 `src/domains/rmb_fx/yield_spread.py` **尚未创建**时执行（测试文件使用延迟导入辅助函数 `_mod()`，确保全部 9 条用例均可被 pytest 收集并独立执行失败）。

**确切执行命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_yield_spread.py"
```

**期望输出与通过判据**：
- 退出码必须为 **`1`**（非 `0`，且非收集失败的 `2`）；
- pytest 汇总行必须为 **`9 failed`**（`0 passed`、`0 skipped`、`0 errors`）；
- 每条失败均为 `ModuleNotFoundError: No module named 'src.domains.rmb_fx.yield_spread'`。
- 若任一条用例在未实现前通过或出现 collection error 导致不足 9 条被执行，负向对照判无效，必须修正测试导入方式后重跑。

---

## 8. 验证命令

所有本地验证必须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载源码目录 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的隔离容器中运行，并预先记录工作区完整 40 位 SHA（`git rev-parse HEAD`）。

```bash
# 0. 记录代码快照 SHA 与镜像内依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import duckdb, pytest; print('duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 新增模块定向测试（期望：9 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_yield_spread.py"

# 2. rmb_fx 全量回归（期望：210 passed，退出码 0；含 safe_monthly 15 条不变）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 仓库全量回归（期望：235 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-10）

- **AC-1（路径范围合规）**：`git diff --name-only d414be0..HEAD` 仅包含 `.ai/tasks/20261213-rmb-fx-yield-spread/request.md`、`round-01/plan.md`、`round-01/report.md`、`src/domains/rmb_fx/yield_spread.py` 与 `tests/test_rmb_fx_yield_spread.py`；既有源码、既有测试、依赖与工作流零修改。
- **AC-2（待决项落地一致）**：D-1 序列/日历版本常量、D-2 日频三等式匹配（`period_start == period_end == observation_date == common_date`）、D-3 固定 `cn_10y - us_10y` 与 `spread_formula` / `unit="bp"` / `spread_source` 与第 3、4 节定稿完全一致。
- **AC-3（共同观测日门禁正确）**：双侧独立区间合并覆盖校验通过后方求交集最大日；同月断档、跨月漏边界、版本缺失、无共同交易日均报 `CALENDAR_UNCOVERED`。
- **AC-4（防错配与防回填有效）**：共同观测日任一侧缺可见报价必阻断为 `OBSERVATION_MISSING`（基期映射 `BASE_OBSERVATION_MISSING`），绝不回填前一日、绝不跨日配对、绝不采纳月频汇总行。
- **AC-5（选版与异常防御完备）**：`withdrawn`（不复活旧值）、`suppressed`、非有限/空值（`OBSERVATION_INVALID`，不补零）、同刻不同载荷（`YIELD_SPREAD_AMBIGUOUS`，同刻同载荷不误报）全部按第 4 节口径阻断或抛错；`strict=False` 与 `strict=True` 行为均完整验证。
- **AC-6（两期利差变动与参数快败正确）**：正负翻转与零基期均采用 `current_spread_bp - base_spread_bp`；缺省 `as_of=None` 统一收敛至报告月 `month_window(month).cutoff`；`base_start >= curr_start` 抛 `BASE_MONTH_INVALID`、无时区 `as_of` 抛 `AS_OF_NAIVE`（均不受 `strict` 影响）。
- **AC-7（负向对照有效）**：未创建 `yield_spread.py` 前运行第 7 节命令得到精确 **`9 failed`**（退出码 `1`）。
- **AC-8（三组测试精确全绿）**：本地隔离容器运行第 8 节命令精确得到 `tests/test_rmb_fx_yield_spread.py` **9 passed**、`tests/test_rmb_fx_*.py` **210 passed**、`tests/` **235 passed**（均为 `0 failed`、`0 skipped`、`0 errors`），且记录了完整 40 位 `local_sha` 与 `duckdb`/`pytest` 版本。
- **AC-9（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-10（脱敏与合并规范）**：提交身份为 `hermes <hermes@local>`；代码与报告无私网 IP、私有绝对路径、个人邮箱或凭据；合并至 `main` 时保留 merge commit（禁止 squash merge）。

---

## 10. 风险、回滚与非目标

### 10.1 主要风险与缓解措施

1. **截止时刻微秒边界浮点舍入风险**：`month_window(month).cutoff` 含 `.999999` 微秒，若直接用 DuckDB `DOUBLE` 的 `available_at_epoch <= cutoff.timestamp()` 过滤，可能因 IEEE 754 精度舍入误吞次月 `00:00:00+08:00` 发布的版本。**缓解**：按第 4.5 节规定在 Python 层用时区感知 `datetime.fromisoformat(...) <= cutoff` 精确比较，并在 `YS-07` 中以 `2026-11-01T00:00:00+08:00` 实测边界。
2. **跨时区同瞬时判定风险**：中债 release 通常为 `UTC+08:00`，美债 release 常为 `UTC-04:00`/`UTC-05:00` 或 `UTC`。**缓解**：Python 时区感知 `datetime` 的 `==` / `<=` 自动按 UTC 瞬时比较，并在 `YS-03` 与 `YS-06` 覆盖跨时区场景。
3. **浮点减法表示误差**：例如 `2.15 - 4.28` 在二进制浮点下为 `-2.1300000000000003`。**缓解**：源码保留原始浮点计算不做隐式舍入，测试断言使用 `pytest.approx(..., abs=1e-9)`。
4. **稀疏日历覆盖区间绕过风险**：批次仅写单条日历行但声明 `coverage_start..coverage_end` 覆盖全年时，该月可能无明细行。**缓解**：`common_observation_date()` 覆盖校验后仍需对 `[period_start, period_end]` 内双侧 `expected_value=True` 求交集最大值，空交集同样报 `CALENDAR_UNCOVERED`。

### 10.2 回滚方案

- **合并前**：关闭 PR 或在任务分支 `feat/rmb-fx-yield-spread` 丢弃改动，`main` 零影响。
- **合并后**：通过新 PR 执行 `git revert -m 1 <merge_commit_sha>` 整体撤销新增的 `yield_spread.py` 与 `test_rmb_fx_yield_spread.py`（因本模块与既有模块零耦合，撤销无级联破坏）；禁止 `git reset --hard` 或 force-push 改写 `main` 历史。

### 10.3 非目标与禁区

- 不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`publish.py`、`view.py`、`monthly.py`、`safe_view.py`、`fx_monthly.py`、`__init__.py` 及既有 226 条测试。
- 不修改 `requirements.txt`、`.github/workflows/ci.yml`、`Dockerfile`、`docker-compose.yml`、`.ai/policies/ci-gate.md`、`request.md` 或本 `plan.md`。
- 不实现上游数据源抓取、生产 Parquet 落盘或 `report.snapshot` 报告层拼装（留待后续独立任务）。
- 不挂载或读取生产 `data/` / `warehouse/` 目录，不重建 Docker 镜像，不部署服务，不合并 PR。
