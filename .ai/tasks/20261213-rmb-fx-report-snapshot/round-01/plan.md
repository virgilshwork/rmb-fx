# Round-01 实施计划：`report.snapshot` 月报快照总装、冻结落盘与离线回放（任务 A）

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261213-rmb-fx-report-snapshot` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `e82e3fa0740483fa42f9bf47e24a75b59606074f`（短 SHA `e82e3fa`） |
| 规划输入 HEAD | `feat/rmb-fx-report-snapshot` @ `82a6a84bb0378726206aa9c6e981e2be4c725a48`（短 SHA `82a6a84`，含 `request.md`） |
| 任务分支与 PR 目标 | `feat/rmb-fx-report-snapshot` → `main` |
| 规划方 / 执行方 | `agy` / `Hermes` |
| 执行方报告路径 | `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md` |
| 现状测试基线 | `tests/test_rmb_fx_safe_monthly.py`：**15 passed**；`tests/test_rmb_fx_yield_spread.py`：**9 passed**；`tests/test_rmb_fx_*.py`：**210 passed**；`tests/` 全量：**235 passed** |
| 允许改动路径 | 仅新增 `src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_report_snapshot.py` 与本轮 `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/` 交接文档（`plan.md` / `report.md` / `review.md`） |

---

## 2. 现状基线核对

以下签名、字段、错误类型与行号均经直接读取当前仓库源码核实：

1. **`src/domains/rmb_fx/contracts.py`**
   - `Layer`（L23-L27）：`CANONICAL = "canonical"`、`REPORT = "report"`。
   - `ObservationStatus`（L38-L41）：`REPORTED = "reported"`、`SUPPRESSED = "suppressed"`、`WITHDRAWN = "withdrawn"`；`Scope`（L81-L86）：`CUSTOMER` / `BANK_SELF` / `ALL`；`QuoteDirection`（L89-L93）：`USD_PER_CNY` / `CNY_PER_USD`；`InstrumentKind`（L96-L100）：`BILATERAL_RATE` / `INDEX_LEVEL`。
   - `FxPriceMonthEnd`（L172-L212）：`series_id`、`report_month`、`release_id`、`instrument_kind`、`observed_date`、`value`、`status`、`source_locator`、`quote_direction`、`time_basis`、`official_mom_pct`；`layer = Layer.CANONICAL`（L194）、`object_name = "fx.price_month_end"`（L195）。
   - `SafeCrossborderMonthly`（L215-L253）：`period_month`、`item`、`currency`、`scope: str`、`release_id`、`income_mn`、`expenditure_mn`、`status`、`source_locator`、`original_unit`、`conversion_basis`；`layer = Layer.CANONICAL`（L231）、`object_name = "safe.crossborder_monthly"`（L232）。
   - `SafeFxConversionMonthly`（L256-L293）：`period_month`、`item`、`scope: Scope`、`currency`、`release_id`、`settlement_mn`、`sale_mn`、`status`、`source_locator`、`original_unit`、`conversion_basis`；`layer = Layer.CANONICAL`（L272）、`object_name = "safe.fx_conversion_monthly"`（L273）。
   - `MacroObservation`（L334-L362）：`series_id`、`period_start`、`period_end`、`release_id`、`status`、`source_locator`、`value`、`observation_date`；`layer = Layer.CANONICAL`（L347）、`object_name = "macro.observation"`（L348）。
   - `ReportSnapshot`（L365-L389）：冻结 dataclass，字段 `report_month: date`、`report_kind: str`、`report_version: int`、`as_of: datetime`、`generated_at: datetime`、`rules_version: str`、`manifest_uri: str`、`manifest_sha256: str`、`inputs: tuple[str, ...] = field(default_factory=tuple)`；类属性 `layer = Layer.REPORT`（L379）、`object_name = "report.snapshot"`（L380）；`business_key() -> (report_month, report_kind, report_version)`（L382-L383）；`content_signature() -> (as_of, manifest_sha256, rules_version)`（L388-L389，**不含 `generated_at`**）。
   - `OBJECT_LAYERS`（L393-L402）将 `"report.snapshot"` 映射至 `Layer.REPORT`，其余 7 个对象映射至 `Layer.CANONICAL`；`object_layer(obj)`（L412-L417）按 `obj.object_name` 反查层。

2. **`src/domains/rmb_fx/gates.py`**
   - `GateError(code: str, message: str)`（L34-L40）。
   - `_require_aware(value: datetime, field: str) -> datetime`（L50-L55）：非 `datetime` 或无有效时区偏移时抛 `GateError("NAIVE_DATETIME", ...)`。
   - `check_as_of_order(as_of: datetime, generated_at: datetime) -> None`（L131-L134）：先对两参执行 `_require_aware`，再检 `as_of > generated_at` 并抛 `GateError("AS_OF_AFTER_GENERATED", "as_of 不能晚于 generated_at")`。
   - `check_object_layer(obj: object, expected: Layer) -> None`（L328-L337）：未登记对象抛 `GateError("NOT_A_CONTRACT_OBJECT", ...)`，层不符抛 `GateError("LAYER_MISMATCH", ...)`。

3. **`src/domains/rmb_fx/fx_monthly.py`**
   - 序列与错误码常量（L27-L43）：`USDCNY = "fx.usd_cny"`、`USDCNH = "fx.usd_cnh"`、`CFETS = "cfets.rmb_index"`，`CODE_CALENDAR_UNCOVERED` / `CODE_OBSERVATION_MISSING` / `CODE_FX_BASIS_MISMATCH` / `CODE_BASE_OBSERVATION_MISSING` / `CODE_OBSERVATION_WITHDRAWN` / `CODE_OBSERVATION_SUPPRESSED` / `CODE_BASE_VALUE_ZERO` / `CODE_FLASH_BLOCKED` / `CODE_BASE_MONTH_INVALID`。
   - `FxStore.registry`（L147-L149）：返回 `tuple[BatchRef, ...]`。
   - `FxStore.provenance_table(self, series_ids: Sequence[str], months: Sequence[date], *, as_of: datetime | None = None) -> dict[str, list[dict]]`（L442-L493）：按 `classify_provenance()`（L49-L74）分 `"synthetic_fixture"` 与 `"verifiable_source"` 两栏，每条含 `series_id`、`month`、`state`、`calendar_version`、`calendar_basis`、`release_id`、`availability_basis`、`available_at`、`source_url`、`raw_uri`。
   - `FxStore.flash_report(self, series_ids: Sequence[str], month: date, *, base_month: date | None = None, as_of: datetime | None = None, raise_on_block: bool = False) -> dict`（L596-L653）：返回 9 键：`report_month`、`base_month`、`as_of`、`series_ids`、`items`（`sid -> compute_mom dict`，含 `mom_status`、`current_value`、`self_mom_pct`、`official_mom_pct`、`instrument_kind`、`quote_direction`、`time_basis`、`blocker_code`、`blocker_detail`）、`blockers`（`[{"series_id", "code", "detail"}]`）、`provenance`、`flash_status`（`"ready"` / `"blocked"`）、`conclusion`（`None` 或 `sid -> {"level", "level_source", "self_mom_pct", "self_mom_source", "official_mom_pct", "official_mom_source"}`）。空 `series_ids` 抛 `ViewError("FLASH_BLOCKED", ...)`，非法基期抛 `ViewError("BASE_MONTH_INVALID", ...)`，无时区 `as_of` 抛 `ViewError("AS_OF_NAIVE", ...)`。

4. **`src/domains/rmb_fx/safe_view.py`**
   - 常量（L28-L37）：`CROSSBORDER = "safe.crossborder_monthly"`、`CONVERSION = "safe.fx_conversion_monthly"`、`SAFE_OBJECTS = (CROSSBORDER, CONVERSION)`，以及 6 个 `CODE_SAFE_*` 常量。
   - `SafeStore.registry`（L68-L70）：返回 `tuple[BatchRef, ...]`。
   - `SafeStore.monthly()`（L191-L250）：同最新 `available_at` 不同载荷直接抛 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS", ...)`（L233-L237）。
   - `SafeStore.monthly_net(self, object_name: str, month: date, *, item: str, scope: str, currency: str, as_of: datetime | None = None, strict: bool = False) -> dict`（L253-L314）：返回 16 键：`object_name`、`month`、`as_of`、`cutoff_source`、`group`（`{"item", "scope", "currency"}`）、`state`、`release_id`、`available_at`、`income_or_settlement_mn`、`expenditure_or_sale_mn`、`metric_name`、`net_mn`、`net_source`、`net_status`（`"ok"` / `"blocked"`）、`blocker_code`、`blocker_detail`。
   - `SafeStore.compute_net_change(self, object_name: str, month: date, *, item: str, scope: str, currency: str, base_month: date | None = None, as_of: datetime | None = None, strict: bool = False) -> dict`（L316-L404）：返回 16 键：`object_name`、`metric_name`、`report_month`、`base_month`、`as_of`、`cutoff_source`、`group`、`base_state`、`current_state`、`base_net_mn`、`current_net_mn`、`net_change_mn`、`change_source`、`change_status`（`"ok"` / `"blocked"`）、`blocker_code`、`blocker_detail`。

5. **`src/domains/rmb_fx/yield_spread.py`**
   - 常量（L28-L53）：`CN10Y = "yield.cn_10y"`、`US10Y = "yield.us_10y"`、`CN10Y_CALENDAR_VERSION = "cal-cn-bond-2026"`、`US10Y_CALENDAR_VERSION = "cal-us-tsy-2026"`、`INPUT_UNIT = "pct"`、`SPREAD_UNIT = "bp"`、`SPREAD_FORMULA = "cn_10y - us_10y"`、`SPREAD_SOURCE = "computed:macro.observation"` 及全部 `CODE_*`、`STATE_AMBIGUOUS`。
   - `YieldSpreadStore.registry`（L128-L130）：返回 `tuple[BatchRef, ...]`。
   - `YieldSpreadStore.monthly_spread(self, month: date, *, as_of: datetime | None = None, strict: bool = False, cn_series: str = CN10Y, us_series: str = US10Y, cn_calendar_version: str = CN10Y_CALENDAR_VERSION, us_calendar_version: str = US10Y_CALENDAR_VERSION) -> dict`（L432-L537）：返回 25 键，含 `common_observation_date`、`cn_yield_pct`、`us_yield_pct`、`spread_pct`、`spread_bp`、`unit`、`input_unit`、`spread_formula`、`spread_source`、`spread_status`（`"ok"` / `"blocked"`）、`blocker_code`、`blocker_detail`。
   - `YieldSpreadStore.compute_spread_change(self, month: date, *, base_month: date | None = None, as_of: datetime | None = None, strict: bool = False, cn_series: str = CN10Y, us_series: str = US10Y, cn_calendar_version: str = CN10Y_CALENDAR_VERSION, us_calendar_version: str = US10Y_CALENDAR_VERSION) -> dict`（L539-L620）：返回 21 键，含 `base_common_observation_date`、`current_common_observation_date`、`base_spread_bp`、`current_spread_bp`、`spread_change_bp`、`change_source`、`change_status`（`"ok"` / `"blocked"`）、`blocker_code`、`blocker_detail`。

6. **`src/domains/rmb_fx/monthly.py`**
   - `TZ = timezone(timedelta(hours=8), "UTC+08:00")`（L22）；四态常量 `STATE_VALUE = "value"`、`STATE_WITHDRAWN = "withdrawn"`、`STATE_SUPPRESSED = "suppressed"`、`STATE_MISSING = "missing"`（L25-L28）。
   - `MonthlyError(code: str, message: str)`（L31-L37）。
   - `month_window(month: date) -> MonthWindow`（L59-L65）：归一化为自然月 `[period_start, period_end]`，默认 `cutoff = 月末 23:59:59.999999+08:00`。
   - `MonthlyValue`（L68-L89）：字段 `series_id`、`month`、`as_of`、`state`、`value`、`release_id`、`available_at`、`source`；`to_json()`（L79-L89）输出 8 键（`source` 序列化为 `selection_basis`）。
   - `MonthlyReport.get(self, series_id: str, month: date, *, as_of: datetime | None = None) -> MonthlyValue`（L101-L180）：无时区抛 `MonthlyError("AS_OF_NAIVE", ...)`，同刻多载荷抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)`。

7. **`src/domains/rmb_fx/view.py` 与 `src/domains/rmb_fx/parquet_batch.py`**
   - `ViewError(code: str, message: str)`（`view.py` L44-L50）、`BatchRef(dataset, batch_id, manifest_sha256)` + `to_json()`（L53-L66）、`ViewStore.registry`（L113-L115）。
   - `parquet_batch.py` 既定落盘与回读模式：`STAGING_PREFIX = ".staging-"`（L43）、`_SHA_RE = re.compile(r"^[0-9a-f]{64}$")`（L45）、`_atomic_replace(src, dst)`（L275-L277）、`.staging-<uuid>` 写入 → 回读校验 → 原子 `os.replace` 与 `except BaseException` 清理（L371-L405）、`_load_manifest()` 暂存拒读与字段/类型/SHA/时区校验（L558-L624）、`read_manifest()` 解析路径 containment 检查（`resolved_data.parent != resolved_base`，L663-L671）与 SHA-256 比对（L673-L678）。

8. **`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_safe_monthly.py` 与 `tests/test_rmb_fx_yield_spread.py`**
   - 合成夹具统一通过 `publish_parquet_batch(BatchSpec(...), out, release_batches=[rel.path]).path` 在 `tmp_path` 下离线构造；`test_rmb_fx_yield_spread.py` L29-L33 提供延迟导入辅助函数 `_mod()` 保证负向对照能完整收集全部用例并逐条失败。

---

## 3. 待决项裁决（D-1 ~ D-4）

| 编号 | 待决项 | 最终定稿值 | 裁决依据与可行性说明 |
|---|---|---|---|
| **D-1** | `ReportSnapshot.inputs` 元素编码格式 | 固定格式 `"{dataset}/{batch_id}@{manifest_sha256}"`，先按 `(dataset, batch_id, manifest_sha256)` 去重（同 `(dataset, batch_id)` 出现不同哈希则立即抛 `INPUT_BATCH_CONFLICT`），再按编码字符串字典序升序排序生成 `ReportSnapshot.inputs: tuple[str, ...]`；同时在 `snapshot.json` 的 `input_batches` 字段按相同顺序保留结构化字典列表 `[{"dataset", "batch_id", "manifest_sha256"}, ...]`。 | 采纳 `request.md` 建议默认值。`contracts.ReportSnapshot.inputs` 已固定类型为 `tuple[str, ...]`（不可改动契约）；`dataset` 与 `batch_id` 在 `parquet_batch.py` 中已强制为不含 `/` 与 `\` 的单一路径段，`@` 后接 64 位小写 hex 哈希无歧义且可逆解析；字典序排序消除四大 store 批次加载顺序与跨 store 重复引用对 `manifest_sha256` 的干扰；结构化 `input_batches` 便于未来 `reports.py` 直接消费而无须正则拆串。 |
| **D-2** | 落盘目录布局与不可变冲突码 | 固定路径 `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>/{pointer.json, snapshot.json}`；同版本目录已存在（或为符号链接）拒覆盖并抛 `ViewError("SNAPSHOT_ALREADY_EXISTS", ...)`；读取路径或解析路径含 `.staging-*` 段抛 `ViewError("SNAPSHOT_NOT_COMMITTED", ...)`。 | 采纳 `request.md` 建议默认值。顶级目录名 `report.snapshot` 与 Canonical 批次目录 `<dataset>/<batch_id>` 完全正交，彻底隔离报告层与事实表层；目录键 `(report_kind, YYYY-MM, v<report_version>)` 与 `ReportSnapshot.business_key()`（`(report_month, report_kind, report_version)`）一一对应；暂存目录落在同父目录 `<YYYY-MM>/.staging-<uuid4.hex>` 下，保证与目标目录同挂载点，`os.replace` 具备 POSIX 原子性；冲突码与暂存拒读码语义清晰，对齐 `parquet_batch.py` 的 `BATCH_EXISTS` / `BATCH_NOT_COMMITTED` 风格。 |
| **D-3** | 模块异常类型 | 统一复用 `src.domains.rmb_fx.view.ViewError(code, message)`；本模块内调用 `gates.check_as_of_order` 与 `gates.check_object_layer` 产生的 `GateError` 一律捕获并映射为 `ViewError`（保留 `AS_OF_AFTER_GENERATED` / `LAYER_MISMATCH` / `NOT_A_CONTRACT_OBJECT`，并将 `generated_at` 的 `NAIVE_DATETIME` 映射为 `GENERATED_AT_NAIVE`），不向外泄漏裸 `GateError` 或 `MonthlyError`。 | 采纳 `request.md` 建议默认值。既有的 `ViewStore`、`SafeStore`、`FxStore`、`YieldSpreadStore` 已全部以 `ViewError(code, message)` 作为统一消费层异常契约；将报告层总装、落盘、回放与门禁映射统一收口到 `ViewError`，使下游 `reports.py` 与测试端只需捕获单一异常类型并按稳定的 `exc.code` 判定。 |
| **D-4** | `blocked` 快照落盘默认策略 | `write_report_snapshot(built, out_dir, *, allow_blocked: bool = False, after_write=None)` 默认拒绝落盘阻断快照并抛 `ViewError("SNAPSHOT_BLOCKED", ...)`；仅当调用方显式传入 `allow_blocked=True` 时允许落盘供审计，且 `pointer.json` 与 `snapshot.json` 均保持 `snapshot_status = "blocked"`、`ready_for_render = False`、`summary = None`、`blockers` 非空。 | 采纳 `request.md` 建议默认值。默认 Fail-Closed 防止残缺或被阻断的快照误入正式渲染目录；显式审计开关满足排查与留痕需求；双文件同步携带 `ready_for_render = False` 与 `summary = None` 确保下游 `reports.py` 回放时可一眼识别并禁止渲染。 |

---

## 4. 设计

新增独立报告层模块 `src/domains/rmb_fx/report_snapshot.py`，严格遵守所有权边界：总装阶段只消费调用方已加载的隔离视图实例（`FxStore` / `SafeStore` / `YieldSpreadStore` / 可选 `ViewStore`），不扫描目录、不自动发现批次、不回写 Canonical、不联网、不接渲染器；落盘阶段只写报告层不可变版本目录；回放阶段只读已提交快照目录并完成防篡改校验。

### 4.1 常量与错误码全集（全部加入模块 `__all__`）

#### (1) 对象、路径与状态常量

```python
SNAPSHOT_OBJECT = "report.snapshot"
SNAPSHOT_SCHEMA_VERSION = "v1"
POINTER_NAME = "pointer.json"
SNAPSHOT_NAME = "snapshot.json"
STAGING_PREFIX = ".staging-"

STATUS_READY = "ready"
STATUS_BLOCKED = "blocked"

DEFAULT_FX_SERIES: tuple[str, ...] = (USDCNY, USDCNH, CFETS)
```

#### (2) 错误码常量与异常来源/映射表

模块内所有显式抛错均抛出 `ViewError(code, message)`。全集共 21 个常量（含全部需求核心码与防御码）：

| 常量名 | 错误码值 | 触发条件 | 异常来源 / 映射规则 |
|---|---|---|---|
| `CODE_REPORT_MONTH_INVALID` | `"REPORT_MONTH_INVALID"` | `report_month` 非 `date` 实例，或是 `datetime` 实例 | 本模块直抛 `ViewError`（不受 `strict` 影响） |
| `CODE_BASE_MONTH_INVALID` | `"BASE_MONTH_INVALID"` | `base_month` 非 `date` / 为 `datetime`，或归一化后 `base_start >= curr_start` | 本模块直抛 `ViewError`（不受 `strict` 影响） |
| `CODE_AS_OF_NAIVE` | `"AS_OF_NAIVE"` | `as_of` 非 `datetime` 或无有效时区偏移 | 本模块前置校验直抛 `ViewError`（对齐 `FxStore`/`SafeStore`/`YieldSpreadStore`） |
| `CODE_GENERATED_AT_NAIVE` | `"GENERATED_AT_NAIVE"` | `generated_at` 非 `datetime` 或无有效时区偏移 | 调用 `gates.check_as_of_order` 捕获 `GateError("NAIVE_DATETIME")` 后映射为 `ViewError("GENERATED_AT_NAIVE", ...)` |
| `CODE_AS_OF_AFTER_GENERATED` | `"AS_OF_AFTER_GENERATED"` | `as_of > generated_at`（总装与回放均校验） | 调用 `gates.check_as_of_order` 捕获 `GateError("AS_OF_AFTER_GENERATED")` 后映射为 `ViewError("AS_OF_AFTER_GENERATED", ...)` |
| `CODE_REPORT_KIND_INVALID` | `"REPORT_KIND_INVALID"` | `report_kind` 非 `str`、为空、含首尾空白、或不符合单段安全正则 `^[A-Za-z0-9][A-Za-z0-9._-]*$` | 本模块直抛 `ViewError`（防路径穿越与 `.staging-*` 伪装） |
| `CODE_RULES_VERSION_INVALID` | `"RULES_VERSION_INVALID"` | `rules_version` 非 `str` 或 `not rules_version.strip()` | 本模块直抛 `ViewError` |
| `CODE_REPORT_VERSION_INVALID` | `"REPORT_VERSION_INVALID"` | `report_version` 为 `bool`、非 `int`、或 `< 1` | 本模块直抛 `ViewError` |
| `CODE_SPEC_INVALID` | `"SPEC_INVALID"` | `fx_series` 为空/含非法或未知序列；`safe_specs` 为空/重复 `key`/非法 `object_name` 或空 `item`/`scope`/`currency`；`macro_series` 含非非空字符串，或 `macro_series` 非空而 `macro_store is None` | 本模块直抛 `ViewError` |
| `CODE_INPUT_BATCH_CONFLICT` | `"INPUT_BATCH_CONFLICT"` | 多个 store 的 `.registry` 中同 `(dataset, batch_id)` 出现不同 `manifest_sha256` | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_NON_FINITE` | `"SNAPSHOT_NON_FINITE"` | 确定性序列化规范化阶段检测到 `NaN` 或 `±Inf` | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_BLOCKED` | `"SNAPSHOT_BLOCKED"` | `build_report_snapshot(..., strict=True)` 存在任一阻断项，或 `write_report_snapshot(..., allow_blocked=False)` 尝试落盘 `blocked` 快照 | 本模块直抛 `ViewError` |
| `CODE_LAYER_MISMATCH` | `"LAYER_MISMATCH"` | 对象不属 `Layer.REPORT`（构造/写入校验），或回放 `pointer.json` 中 `layer != "report"` / `object_name != "report.snapshot"` | 捕获 `gates.check_object_layer` 抛出的 `GateError("LAYER_MISMATCH")` 映射为 `ViewError("LAYER_MISMATCH", ...)`；回放阶段前置核对不符亦直抛 `ViewError("LAYER_MISMATCH", ...)` |
| `CODE_SNAPSHOT_ALREADY_EXISTS` | `"SNAPSHOT_ALREADY_EXISTS"` | 目标不可变目录 `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>` 已存在（含符号链接） | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_NOT_COMMITTED` | `"SNAPSHOT_NOT_COMMITTED"` | 回放路径字面段或 `resolve()` 后路径段含 `.staging-*` 前缀 | 本模块直抛 `ViewError` |
| `CODE_SYMLINK_ESCAPE` | `"SYMLINK_ESCAPE"` | 快照目录本身为符号链接、`pointer.json` 或 `snapshot.json` 经符号链接解析到快照目录之外、发生符号链接循环、或 `manifest_uri` 含路径分隔符/`..` | 本模块直抛 `ViewError` |
| `CODE_POINTER_MISSING` | `"POINTER_MISSING"` | 快照目录下 `pointer.json` 不存在或非普通文件 | 本模块直抛 `ViewError` |
| `CODE_POINTER_INVALID` | `"POINTER_INVALID"` | `pointer.json` 读取失败、JSON 损坏、非 dict、缺必填键、类型错误、SHA 格式非 64 位小写 hex、ISO 日期/时间非法或无时区、`report_version < 1`、`ready_for_render` 与 `snapshot_status` 矛盾 | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_FILE_MISSING` | `"SNAPSHOT_FILE_MISSING"` | `snapshot.json` 不存在或非普通文件 | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_INVALID` | `"SNAPSHOT_INVALID"` | `snapshot.json` 读取失败、JSON 损坏、非 dict、或载荷内元信息与 `pointer.json` 不一致 | 本模块直抛 `ViewError` |
| `CODE_SNAPSHOT_HASH_MISMATCH` | `"SNAPSHOT_HASH_MISMATCH"` | 回读 `snapshot.json` 字节流的 SHA-256 与 `pointer.manifest_sha256` 不一致（写后回读或离线回放） | 本模块直抛 `ViewError` |

额外宏观阻断码常量（写入 `blockers[].code`，不抛异常除非 `strict=True` 触发 `SNAPSHOT_BLOCKED`）：
- `CODE_MACRO_OBSERVATION_MISSING = "MACRO_OBSERVATION_MISSING"`
- `CODE_MACRO_OBSERVATION_WITHDRAWN = "MACRO_OBSERVATION_WITHDRAWN"`
- `CODE_MACRO_OBSERVATION_SUPPRESSED = "MACRO_OBSERVATION_SUPPRESSED"`
- `CODE_MACRO_OBSERVATION_INVALID = "MACRO_OBSERVATION_INVALID"`

**补充映射说明**：若 `gates.check_object_layer` 抛出 `GateError("NOT_A_CONTRACT_OBJECT", msg)`，同样捕获并映射为 `ViewError("NOT_A_CONTRACT_OBJECT", msg)`；`SafeStore.monthly()` 在同刻多载荷时抛出的 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS", ...)` 与 `MonthlyReport.get()` 抛出的 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)` 均在总装采集阶段捕获并转化为对应区块的 `blocker` 条目（而非让 `strict=False` 崩溃）。

---

### 4.2 关键数据结构与完整字段清单

#### (1) 输入规格数据结构

```python
@dataclass(frozen=True)
class SafeMetricSpec:
    key: str          # 唯一指标键（非空字符串）
    object_name: str  # safe_view.CONVERSION 或 safe_view.CROSSBORDER
    item: str         # 项目名（非空字符串）
    scope: str        # 统计口径（非空字符串，如 "all" / "customer" / "bank_self"）
    currency: str     # 币种（非空字符串，如 "CNY" / "USD"）

DEFAULT_SAFE_SPECS: tuple[SafeMetricSpec, ...] = (
    SafeMetricSpec(
        key="fx_conversion_all_cny",
        object_name=CONVERSION,     # "safe.fx_conversion_monthly"
        item="total",
        scope="all",
        currency="CNY",
    ),
    SafeMetricSpec(
        key="crossborder_customer_cny",
        object_name=CROSSBORDER,    # "safe.crossborder_monthly"
        item="total",
        scope="customer",
        currency="CNY",
    ),
)

@dataclass(frozen=True)
class YieldSpreadSpec:
    cn_series: str = CN10Y
    us_series: str = US10Y
    cn_calendar_version: str = CN10Y_CALENDAR_VERSION
    us_calendar_version: str = US10Y_CALENDAR_VERSION

DEFAULT_YIELD_SPEC = YieldSpreadSpec()
```

- **FX 序列输入**：`fx_series: Sequence[str] = DEFAULT_FX_SERIES`（默认 `("fx.usd_cny", "fx.usd_cnh", "cfets.rmb_index")`），去重保序后要求非空且全部在 `fx_monthly.RULES` 内。
- **SAFE 指标规格输入**：`safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS`（默认覆盖银行全口径结售汇与银行代客涉外收付），要求非空、`key` 互不重复、`object_name in SAFE_OBJECTS`、`key`/`item`/`scope`/`currency` 均为非空字符串。
- **宏观序列列表输入**：`macro_series: Sequence[str] = ()`，允许为空；非空时要求 `macro_store is not None` 且每项为非空字符串，去重保序。

#### (2) 函数返回体数据结构

```python
@dataclass(frozen=True)
class BuiltSnapshot:
    snapshot: ReportSnapshot              # 已过 Layer.REPORT 核验的契约指针
    payload: dict[str, Any]               # 冻结载荷字典（与 snapshot.json 一致）
    payload_bytes: bytes                  # 确定性 UTF-8 JSON 字节流
    snapshot_status: str                  # "ready" | "blocked"
    ready_for_render: bool                # True iff snapshot_status == "ready"
    blockers: tuple[dict[str, str], ...]  # 顶层阻断四元组元组
    summary: dict[str, Any] | None        # ready 时为完整摘要；blocked 时为 None

@dataclass(frozen=True)
class WrittenSnapshot:
    snapshot: ReportSnapshot
    snapshot_dir: Path                    # <out_dir>/report.snapshot/<kind>/<YYYY-MM>/v<ver>
    pointer_path: Path                    # snapshot_dir / "pointer.json"
    snapshot_path: Path                   # snapshot_dir / "snapshot.json"
    manifest_sha256: str
    snapshot_status: str
    ready_for_render: bool

@dataclass(frozen=True)
class LoadedSnapshot:
    snapshot: ReportSnapshot              # 还原并经全链路校验的契约指针
    payload: dict[str, Any]               # 经 SHA-256 与元信息一致性核验的冻结载荷
    snapshot_dir: Path                    # 实际解析后的快照目录
    pointer_path: Path
    snapshot_path: Path
    snapshot_status: str
    ready_for_render: bool
    blockers: tuple[dict[str, str], ...]
    summary: dict[str, Any] | None
```

#### (3) `snapshot.json` 完整字段清单（15 个顶层键）

| 字段 | 类型 | 取值来源 |
|---|---|---|
| `schema_version` | `str` | 固定 `"v1"`（`SNAPSHOT_SCHEMA_VERSION`） |
| `object_name` | `str` | 固定 `"report.snapshot"`（`SNAPSHOT_OBJECT`） |
| `report_month` | `str` | `curr_start.isoformat()`（自然月月初，如 `"2026-10-01"`） |
| `base_month` | `str` | `base_start.isoformat()`（默认上月月初，如 `"2026-09-01"`） |
| `report_kind` | `str` | 调用方入参 `report_kind` |
| `report_version` | `int` | 调用方入参正整数 `report_version` |
| `as_of` | `str` | `cutoff.isoformat()`（显式 `as_of` 或 `month_window(report_month).cutoff`） |
| `cutoff_source` | `str` | `"explicit as_of"`（入参 `as_of is not None`）或 `"month_window default"` |
| `rules_version` | `str` | 调用方入参 `rules_version` |
| `snapshot_status` | `str` | `"ready"`（`blockers` 为空）或 `"blocked"`（`blockers` 非空） |
| `ready_for_render` | `bool` | `True`（`ready`）或 `False`（`blocked`） |
| `input_batches` | `list[dict[str, str]]` | 参与总装的 store `.registry` 去重并按 D-1 编码字典序排序，每项为 `{"dataset", "batch_id", "manifest_sha256"}` |
| `blockers` | `list[dict[str, str]]` | 顶层阻断列表，每项四元组 `{"section", "key", "code", "detail"}`，按四元组字典序排序；`ready` 时为 `[]` |
| `sections` | `dict[str, Any]` | 四大域明细，固定 4 键：`fx`、`safe`、`yield_spread`、`macro`（结构见下表） |
| `summary` | `dict[str, Any] \| None` | `blocked` 时严格为 `None`；`ready` 时为面向下游渲染的 4 键结构化摘要（见下表） |

`sections` 子结构：
- `sections["fx"]`：`fx_store.flash_report(...)` 返回体，其中 `provenance["synthetic_fixture"]` 与 `provenance["verifiable_source"]` 列表均按 `(entry["series_id"], entry["month"])` 升序排列。
- `sections["safe"]`：`{"status": "ok" | "blocked", "metrics": {spec.key: {"spec": {"key", "object_name", "item", "scope", "currency"}, "monthly_net": dict, "net_change": dict}}}`。
- `sections["yield_spread"]`：`{"status": "ok" | "blocked", "spec": {"cn_series", "us_series", "cn_calendar_version", "us_calendar_version"}, "monthly_spread": dict, "spread_change": dict}`。
- `sections["macro"]`：`{"status": "ok" | "blocked", "series_ids": list[str], "items": {sid: dict}}`（每项为 `MonthlyValue.to_json()`，遇 `MonthlyError` 时为 `{"series_id": sid, "month": curr_start.isoformat(), "as_of": cutoff.isoformat(), "state": "ambiguous", "value": None, "release_id": None, "available_at": None, "selection_basis": exc.message}`）。

#### (4) `ready` 时 `summary` 完整字段清单

| 路径 | 字段 | 类型 | 取值来源 |
|---|---|---|---|
| `summary["fx"][sid]` | `level` | `float` | `fx_result["conclusion"][sid]["level"]` |
| `summary["fx"][sid]` | `level_source` | `str` | `fx_result["conclusion"][sid]["level_source"]`（`"fx.price_month_end"`） |
| `summary["fx"][sid]` | `self_mom_pct` | `float` | `fx_result["conclusion"][sid]["self_mom_pct"]` |
| `summary["fx"][sid]` | `self_mom_source` | `str` | `fx_result["conclusion"][sid]["self_mom_source"]`（`"computed:fx.price_month_end"`） |
| `summary["fx"][sid]` | `official_mom_pct` | `float \| None` | `fx_result["conclusion"][sid]["official_mom_pct"]` |
| `summary["fx"][sid]` | `official_mom_source` | `str \| None` | `fx_result["conclusion"][sid]["official_mom_source"]` |
| `summary["fx"][sid]` | `instrument_kind` | `str` | `fx_result["items"][sid]["instrument_kind"]` |
| `summary["fx"][sid]` | `quote_direction` | `str \| None` | `fx_result["items"][sid]["quote_direction"]` |
| `summary["fx"][sid]` | `time_basis` | `str \| None` | `fx_result["items"][sid]["time_basis"]` |
| `summary["safe"][spec.key]` | `object_name` | `str` | `spec.object_name` |
| `summary["safe"][spec.key]` | `metric_name` | `str` | `net_res["metric_name"]`（`"net_conversion_mn"` / `"net_crossborder_mn"`） |
| `summary["safe"][spec.key]` | `group` | `dict[str, str]` | `{"item": spec.item, "scope": spec.scope, "currency": spec.currency}` |
| `summary["safe"][spec.key]` | `net_mn` | `float` | `net_res["net_mn"]` |
| `summary["safe"][spec.key]` | `net_source` | `str` | `net_res["net_source"]` |
| `summary["safe"][spec.key]` | `base_net_mn` | `float` | `change_res["base_net_mn"]` |
| `summary["safe"][spec.key]` | `net_change_mn` | `float` | `change_res["net_change_mn"]` |
| `summary["safe"][spec.key]` | `change_source` | `str` | `change_res["change_source"]` |
| `summary["yield_spread"]` | `common_observation_date` | `str` | `spread_res["common_observation_date"]` |
| `summary["yield_spread"]` | `base_common_observation_date` | `str` | `spread_change_res["base_common_observation_date"]` |
| `summary["yield_spread"]` | `cn_yield_pct` | `float` | `spread_res["cn_yield_pct"]` |
| `summary["yield_spread"]` | `us_yield_pct` | `float` | `spread_res["us_yield_pct"]` |
| `summary["yield_spread"]` | `spread_pct` | `float` | `spread_res["spread_pct"]` |
| `summary["yield_spread"]` | `spread_bp` | `float` | `spread_res["spread_bp"]` |
| `summary["yield_spread"]` | `base_spread_bp` | `float` | `spread_change_res["base_spread_bp"]` |
| `summary["yield_spread"]` | `spread_change_bp` | `float` | `spread_change_res["spread_change_bp"]` |
| `summary["yield_spread"]` | `unit` | `str` | `spread_res["unit"]`（`"bp"`） |
| `summary["yield_spread"]` | `input_unit` | `str` | `spread_res["input_unit"]`（`"pct"`） |
| `summary["yield_spread"]` | `spread_formula` | `str` | `spread_res["spread_formula"]`（`"cn_10y - us_10y"`） |
| `summary["yield_spread"]` | `spread_source` | `str` | `spread_res["spread_source"]`（`"computed:macro.observation"`） |
| `summary["yield_spread"]` | `change_source` | `str` | `spread_change_res["change_source"]`（`"computed:macro.observation"`） |
| `summary["macro"][sid]` | `value` | `float` | `mv.value`（`macro_series` 为空时 `summary["macro"] == {}`） |
| `summary["macro"][sid]` | `release_id` | `str` | `mv.release_id` |
| `summary["macro"][sid]` | `available_at` | `str` | `mv.available_at.isoformat()` |
| `summary["macro"][sid]` | `selection_basis` | `str` | `mv.source` |

#### (5) `pointer.json` 完整字段清单（14 个键）

| 字段 | 类型 | 取值来源 |
|---|---|---|
| `schema_version` | `str` | `"v1"` |
| `object_name` | `str` | `"report.snapshot"` |
| `layer` | `str` | `Layer.REPORT.value`（`"report"`） |
| `report_month` | `str` | `snapshot.report_month.isoformat()` |
| `report_kind` | `str` | `snapshot.report_kind` |
| `report_version` | `int` | `snapshot.report_version` |
| `as_of` | `str` | `snapshot.as_of.isoformat()` |
| `generated_at` | `str` | `snapshot.generated_at.isoformat()` |
| `rules_version` | `str` | `snapshot.rules_version` |
| `manifest_uri` | `str` | `"snapshot.json"` |
| `manifest_sha256` | `str` | 64 位小写 hex SHA-256 |
| `inputs` | `list[str]` | `list(snapshot.inputs)` |
| `snapshot_status` | `str` | `"ready"` 或 `"blocked"` |
| `ready_for_render` | `bool` | `True`（`ready`）或 `False`（`blocked`） |

---

### 4.3 四大域采集函数签名与调用参数

总装主函数签名：

```python
def build_report_snapshot(
    *,
    report_month: date,
    report_kind: str,
    report_version: int,
    rules_version: str,
    fx_store: FxStore,
    safe_store: SafeStore,
    yield_store: YieldSpreadStore,
    macro_store: ViewStore | None = None,
    base_month: date | None = None,
    as_of: datetime | None = None,
    generated_at: datetime | None = None,
    fx_series: Sequence[str] = DEFAULT_FX_SERIES,
    safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS,
    yield_spec: YieldSpreadSpec = DEFAULT_YIELD_SPEC,
    macro_series: Sequence[str] = (),
    strict: bool = False,
) -> BuiltSnapshot:
```

**前置快速失败校验顺序（不受 `strict` 影响）**：
1. `report_month` 须为 `date` 且非 `datetime`（否则 `REPORT_MONTH_INVALID`）；`curr_window = month_window(report_month)`，`curr_start = curr_window.period_start`。
2. `base_month` 若非 `None`，须为 `date` 且非 `datetime`（否则 `BASE_MONTH_INVALID`），`base_start = month_window(base_month).period_start`；若为 `None`，`base_start = (curr_start - timedelta(days=1)).replace(day=1)`；校验 `base_start < curr_start`（否则 `BASE_MONTH_INVALID`）。
3. `cutoff = curr_window.cutoff if as_of is None else as_of`；若非 `datetime` 或无有效时区偏移（`cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None`）→ `AS_OF_NAIVE`。
4. `gen_at = datetime.now(TZ) if generated_at is None else generated_at`；调用 `gates.check_as_of_order(cutoff, gen_at)`，捕获 `GateError`：`NAIVE_DATETIME` → `GENERATED_AT_NAIVE`，`AS_OF_AFTER_GENERATED` → `AS_OF_AFTER_GENERATED`。
5. `report_kind` 校验（非空、无首尾空白、匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$`，否则 `REPORT_KIND_INVALID`）。
6. `rules_version` 校验（非空 `str`，否则 `RULES_VERSION_INVALID`）。
7. `report_version` 校验（`isinstance(v, int) and not isinstance(v, bool) and v >= 1`，否则 `REPORT_VERSION_INVALID`）。
8. 规格校验：`fx_series` 去重保序且非空、每项在 `fx_monthly.RULES`；`safe_specs` 非空、`key` 唯一、`object_name in SAFE_OBJECTS`、文本字段非空；`macro_series` 去重保序且非空时 `macro_store is not None`（违规均抛 `SPEC_INVALID`）。

**四大域内部采集函数与对既有 API 的精确调用**：

1. **FX 域 `_collect_fx(fx_store, fx_series, curr_start, base_start, cutoff)`**：
   - 精确调用：
     ```python
     fx_res = fx_store.flash_report(
         list(fx_series),
         curr_start,
         base_month=base_start,
         as_of=cutoff,
         raise_on_block=False,
     )
     ```
   - 对 `fx_res["provenance"]["synthetic_fixture"]` 与 `fx_res["provenance"]["verifiable_source"]` 分别按 `(entry["series_id"], entry["month"])` 排序。

2. **SAFE 域 `_collect_safe(safe_store, safe_specs, curr_start, base_start, cutoff)`**：
   - 对每个 `spec` 依次精确调用：
     ```python
     net_res = safe_store.monthly_net(
         spec.object_name,
         curr_start,
         item=spec.item,
         scope=spec.scope,
         currency=spec.currency,
         as_of=cutoff,
         strict=False,
     )
     change_res = safe_store.compute_net_change(
         spec.object_name,
         curr_start,
         item=spec.item,
         scope=spec.scope,
         currency=spec.currency,
         base_month=base_start,
         as_of=cutoff,
         strict=False,
     )
     ```
   - 若调用期间 `SafeStore.monthly()` 抛出 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS", msg)`，捕获并构造该指标的 `blocked` 结构（`net_status="blocked"` / `change_status="blocked"`、`blocker_code="SAFE_AVAILABLE_AT_AMBIGUOUS"`、`blocker_detail=msg`）。

3. **中美 10Y 利差域 `_collect_yield_spread(yield_store, yield_spec, curr_start, base_start, cutoff)`**：
   - 精确调用：
     ```python
     kw = {
         "cn_series": yield_spec.cn_series,
         "us_series": yield_spec.us_series,
         "cn_calendar_version": yield_spec.cn_calendar_version,
         "us_calendar_version": yield_spec.us_calendar_version,
     }
     spread_res = yield_store.monthly_spread(
         curr_start,
         as_of=cutoff,
         strict=False,
         **kw,
     )
     change_res = yield_store.compute_spread_change(
         curr_start,
         base_month=base_start,
         as_of=cutoff,
         strict=False,
         **kw,
     )
     ```

4. **宏观域 `_collect_macro(macro_store, macro_series, curr_start, cutoff)`**：
   - 当 `macro_series` 为空时，不访问 `macro_store`，直接返回 `{"status": "ok", "series_ids": [], "items": {}}` 与空阻断列表。
   - 当 `macro_series` 非空时，构造 `report = MonthlyReport(macro_store)`，逐个 `sid` 精确调用：
     ```python
     mv = report.get(sid, curr_start, as_of=cutoff)
     ```
   - 若抛出 `MonthlyError`（如 `AVAILABLE_AT_AMBIGUOUS`），捕获并记录为该 `sid` 的阻断项（`state="ambiguous"`、`code=exc.code`、`detail=exc.message`）。

5. **输入批次清单聚合 `_collect_input_batches(...)`**：
   - 参与聚合的 store 固定为 `[fx_store, safe_store, yield_store]`；当且仅当 `macro_series` 非空时追加 `macro_store`。
   - 收集全部 `BatchRef`：校验同 `(dataset, batch_id)` 下 `manifest_sha256` 一致（冲突抛 `INPUT_BATCH_CONFLICT`），去重后按 `f"{ref.dataset}/{ref.batch_id}@{ref.manifest_sha256}"` 字符串字典序排序，产出 `inputs: tuple[str, ...]` 与 `input_batches: list[dict[str, str]]`。

---

### 4.4 阻断汇总模型（Fail-Closed）

1. **阻断四元组**：所有区块阻断统一归一化为精确 4 键字典：
   ```python
   {"section": str, "key": str, "code": str, "detail": str}
   ```
   其中 `section ∈ {"fx", "safe", "yield_spread", "macro"}`。最终顶层 `blockers` 按 `(b["section"], b["key"], b["code"], b["detail"])` 升序排列。

2. **各域通过条件与阻断提取规则**：
   - **FX 域**：通过条件为 `fx_res["flash_status"] == "ready"` 且全部 `fx_res["items"][sid]["mom_status"] == "ok"`。阻断时逐条提取 `fx_res["blockers"]` 映射为 `section="fx"`, `key=b["series_id"]`, `code=b["code"]`, `detail=b["detail"]`（若 `flash_status != "ready"` 但 `blockers` 为空则兜底补 `key="fx"`, `code="FLASH_BLOCKED"`）。
   - **SAFE 域**：每项 `spec` 通过条件为 `net_res["net_status"] == "ok"` **AND** `change_res["change_status"] == "ok"`。阻断提取：
     - 若 `net_res["net_status"] != "ok"`，记 `section="safe"`, `key=spec.key`, `code=net_res["blocker_code"]`, `detail=net_res["blocker_detail"]`；
     - 若 `change_res["change_status"] != "ok"`，且（`net_res["net_status"] == "ok"` 或 `change_res["blocker_code"] != net_res["blocker_code"]`），记 `section="safe"`, `key=spec.key`, `code=change_res["blocker_code"]`, `detail=change_res["blocker_detail"]`（既避免当期缺失重复报同一码，又不遗漏基期与当期不同码的复合故障）。
   - **利差域**：通过条件为 `spread_res["spread_status"] == "ok"` **AND** `change_res["change_status"] == "ok"`。阻断提取（`key="cn_us_10y"`）：
     - 若 `spread_res["spread_status"] != "ok"`，记 `section="yield_spread"`, `key="cn_us_10y"`, `code=spread_res["blocker_code"]`, `detail=spread_res["blocker_detail"]`；
     - 若 `change_res["change_status"] != "ok"`，且（`spread_res["spread_status"] == "ok"` 或 `change_res["blocker_code"] != spread_res["blocker_code"]`），记 `section="yield_spread"`, `key="cn_us_10y"`, `code=change_res["blocker_code"]`, `detail=change_res["blocker_detail"]`。
   - **宏观域**：`macro_series` 为空时直接通过；非空时每个 `sid` 通过条件为 `mv.state == STATE_VALUE` 且 `mv.value` 为有限实数（非 `bool`）。否则按状态映射：
     - `STATE_MISSING` → `CODE_MACRO_OBSERVATION_MISSING`
     - `STATE_WITHDRAWN` → `CODE_MACRO_OBSERVATION_WITHDRAWN`
     - `STATE_SUPPRESSED` → `CODE_MACRO_OBSERVATION_SUPPRESSED`
     - `STATE_VALUE` 但 `value` 非有限/空 → `CODE_MACRO_OBSERVATION_INVALID`
     - `MonthlyError` → `exc.code`（如 `AVAILABLE_AT_AMBIGUOUS`）

3. **整份快照门禁裁决**：
   - `blockers` 非空 → `snapshot_status = "blocked"`、`ready_for_render = False`、`summary = None`（绝不输出部分摘要或替代值）。若 `strict=True`，立即抛 `ViewError(CODE_SNAPSHOT_BLOCKED, ...)`（消息列出全部 `section/key=code`）；若 `strict=False`，仍计算确定性 `manifest_sha256` 并返回完整 `BuiltSnapshot` 供排障与可选审计落盘。
   - `blockers` 为空 → `snapshot_status = "ready"`、`ready_for_render = True`、`blockers = []`，构造完整的四域 `summary`。

---

### 4.5 确定性序列化与 `manifest_sha256` 计算口径

为满足「同一输入反复总装得到的 `manifest_sha256` 完全一致」，必须系统性消除四类非确定性来源：

1. **时间戳去非确定性**：
   - 墙钟时刻 `generated_at` **严禁写入 `snapshot.json`**，仅写入 `ReportSnapshot.generated_at` 与 `pointer.json`（与 `contracts.ReportSnapshot.content_signature()` 仅绑定 `(as_of, manifest_sha256, rules_version)` 的设计一致）。同一数据与同一 `as_of` 在不同物理时刻反复总装，`snapshot.json` 字节流与 `manifest_sha256` 严格逐字节相同。
   - `as_of` 缺省时由 `month_window(report_month).cutoff` 确定性生成；所有 `available_at` 均源自不可变 Canonical `release` 批次。
2. **字典与列表顺序去非确定性**：
   - 序列化固定参数：`json.dumps(normalized_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")`。
   - `blockers` 按 `(section, key, code, detail)` 升序排序；`sections["fx"]["provenance"]` 两栏分别按 `(series_id, month)` 升序排序；所有嵌套字典键由 `sort_keys=True` 递归按 Unicode 码点排序。
3. **浮点表示去非确定性**：
   - 序列化前通过 `_normalize_json_value(obj)` 递归规范化：
     - `bool` 保持 `bool`；`int` 保持 `int`；
     - `float` 先检查 `math.isfinite(v)`（否则立即抛 `ViewError(CODE_SNAPSHOT_NON_FINITE, ...)`），再将 `-0.0` 归零为 `0.0`（`0.0 if v == 0.0 else float(v)`），杜绝 `-0.0` 与 `0.0` 产生不同字节；
     - 保留原始 IEEE 754 双精度值不做隐式四舍五入，依赖 Python 3 `json.dumps` 最短可往返十进制表示与 `allow_nan=False` 保证跨运行一致。
4. **Store `registry` 顺序去非确定性**：
   - 无论四大 store 以何种顺序加载批次、或同一批次被多少个 store 重复注册，聚合阶段均按 `(dataset, batch_id, manifest_sha256)` 去重并按 `"{dataset}/{batch_id}@{manifest_sha256}"` 字典序升序排序后写入 `input_batches` 与 `ReportSnapshot.inputs`，彻底屏蔽加载顺序差异。
5. **哈希口径**：
   - `payload_bytes = canonical_json_bytes(payload)`（UTF-8 无 BOM、无尾随换行）
   - `manifest_sha256 = hashlib.sha256(payload_bytes).hexdigest()`（64 位小写 hex）。

---

### 4.6 `ReportSnapshot` 指针构造与 Layer 核验

1. **指针构造**：
   ```python
   snapshot_ptr = ReportSnapshot(
       report_month=curr_start,
       report_kind=report_kind,
       report_version=report_version,
       as_of=cutoff,
       generated_at=gen_at,
       rules_version=rules_version,
       manifest_uri=SNAPSHOT_NAME,       # 固定单段相对文件名 "snapshot.json"，不含任何宿主机绝对路径
       manifest_sha256=manifest_sha256,
       inputs=inputs_tuple,
   )
   ```
2. **Layer 核验辅助函数 `verify_report_layer(obj: object) -> None`**：
   - 调用 `gates.check_object_layer(obj, Layer.REPORT)`；
   - 捕获 `GateError` 并映射为 `ViewError(exc.code, exc.message) from exc`（Canonical 对象如 `FxPriceMonthEnd` / `MacroObservation` 必触发 `ViewError("LAYER_MISMATCH", ...)`）。
3. 在 `build_report_snapshot`、`write_report_snapshot` 与 `load_report_snapshot` 三处入口均执行 `verify_report_layer(snapshot_ptr)`，确保报告层与 Canonical 层边界不可绕过。

---

### 4.7 落盘布局与原子性（`write_report_snapshot`）

```python
def write_report_snapshot(
    built: BuiltSnapshot,
    out_dir: str | Path,
    *,
    allow_blocked: bool = False,
    after_write: Callable[[Path], None] | None = None,
) -> WrittenSnapshot:
```

1. **目标不可变路径**：
   `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>/{pointer.json, snapshot.json}`
   其中 `<YYYY-MM>` 为 `f"{built.snapshot.report_month:%Y-%m}"`，`v<report_version>` 为 `f"v{built.snapshot.report_version}"`。
2. **前置校验**：
   - 校验 `built.snapshot` 满足 `verify_report_layer`、`check_as_of_order` 与安全单段 `report_kind`；
   - 若 `not built.ready_for_render and not allow_blocked` → 抛 `ViewError(CODE_SNAPSHOT_BLOCKED, ...)`；
   - 核验 `hashlib.sha256(built.payload_bytes).hexdigest() == built.snapshot.manifest_sha256`（否则 `SNAPSHOT_HASH_MISMATCH`）；
   - 若 `final_dir.exists() or final_dir.is_symlink()` → 抛 `ViewError(CODE_SNAPSHOT_ALREADY_EXISTS, ...)`（绝不覆盖已有版本）。
3. **原子落盘流程**：
   - 确保父目录 `final_dir.parent.mkdir(parents=True, exist_ok=True)`；
   - 在 `final_dir.parent` 下创建同挂载点暂存目录 `staging = final_dir.parent / f"{STAGING_PREFIX}{uuid.uuid4().hex}"`（`staging.mkdir()`）；
   - `try:`
     1. 写入 `staging / SNAPSHOT_NAME`（`write_bytes(built.payload_bytes)`）；
     2. 回读 `(staging / SNAPSHOT_NAME).read_bytes()` 重算 SHA-256，不等于 `built.snapshot.manifest_sha256` 则抛 `SNAPSHOT_HASH_MISMATCH`；
     3. 构造 `pointer.json` 字典并用 `canonical_json_bytes` 写入 `staging / POINTER_NAME`，回读并核对 `manifest_sha256`；
     4. 若传入 `after_write`，执行 `after_write(staging)`（供测试注入写后故障，验证暂存清理）；
     5. 再次检查 `final_dir.exists() or final_dir.is_symlink()`（存在则抛 `SNAPSHOT_ALREADY_EXISTS`）；
     6. 调用 `_atomic_replace(staging, final_dir)`（封装 `os.replace(src, dst)`；若遇目标已存在导致的 `OSError` 且 `final_dir.exists()`，映射为 `SNAPSHOT_ALREADY_EXISTS`）。
   - `except BaseException:` 执行 `shutil.rmtree(staging, ignore_errors=True)` 彻底清理暂存目录，并原样重新抛出异常，既有已冻结版本不受任何影响。

---

### 4.8 离线回放校验顺序与错误码（`load_report_snapshot`）

```python
def load_report_snapshot(snapshot_dir: str | Path) -> LoadedSnapshot:
```

严格按以下 **6 阶段顺序** 执行（每阶段失败即刻拒读并抛对应 `ViewError`，绝不跳过）：

1. **阶段 1 · Staging 拒读（`SNAPSHOT_NOT_COMMITTED`）**
   - 检查字面路径 `base = Path(snapshot_dir)` 任一段是否以 `STAGING_PREFIX`（`".staging-"`）开头；
   - 解析 `resolved_dir = base.resolve()`（若遇符号链接循环抛 `SYMLINK_ESCAPE`），再检查 `resolved_dir.parts` 任一段是否以 `STAGING_PREFIX` 开头。任一命中立即抛 `ViewError(CODE_SNAPSHOT_NOT_COMMITTED, ...)`。
2. **阶段 2 · 符号链接外逃检查（`SYMLINK_ESCAPE`）**
   - 若 `base.is_symlink()` → 抛 `ViewError(CODE_SYMLINK_ESCAPE, ...)`（已提交版本目录自身不得为符号链接）；
   - 若 `not resolved_dir.is_dir()` → 抛 `ViewError(CODE_POINTER_MISSING, ...)`；
   - 检查 `pointer_path = base / POINTER_NAME`：若 `pointer_path.is_symlink()`，解析 `pointer_path.resolve()`，若 `resolved_pointer.parent != resolved_dir` → 抛 `ViewError(CODE_SYMLINK_ESCAPE, ...)`；同理对 `base / SNAPSHOT_NAME` 若为符号链接且解析父目录 `!= resolved_dir` → 立即抛 `ViewError(CODE_SYMLINK_ESCAPE, ...)`；
   - 确认 `pointer_path` 存在且为普通文件，否则抛 `ViewError(CODE_POINTER_MISSING, ...)`。
3. **阶段 3 · `pointer.json` 结构与类型校验（`POINTER_INVALID` / `SYMLINK_ESCAPE`）**
   - UTF-8 读取并 `json.loads`，非 `dict` 或 JSON 损坏 → `POINTER_INVALID`；
   - 逐项校验全部 14 个必填键存在及精确类型：
     - `schema_version == "v1"`；
     - `object_name` / `layer` 为非空 `str`（取值留待阶段 5 报 `LAYER_MISMATCH`）；
     - `report_month` 为合法 ISO 日期且 `day == 1`；
     - `report_kind` 满足安全单段正则；
     - `report_version` 为正整数且非 `bool`；
     - `as_of` / `generated_at` 为合法 ISO-8601 且均带有效时区偏移（否则 `POINTER_INVALID`）；
     - `rules_version` 为非空 `str`；
     - `manifest_uri` 为 `str`：若含 `/`、`\` 或为 `.`/`..` 或 `Path(manifest_uri).name != manifest_uri` → 抛 `ViewError(CODE_SYMLINK_ESCAPE, ...)`；若不等于 `"snapshot.json"` → 抛 `ViewError(CODE_POINTER_INVALID, ...)`；
     - `manifest_sha256` 匹配 `^[0-9a-f]{64}$`；
     - `inputs` 为 `list[str]` 且每项非空；
     - `snapshot_status in {"ready", "blocked"}`、`ready_for_render` 为 `bool` 且 `ready_for_render == (snapshot_status == "ready")`。
4. **阶段 4 · `as_of <= generated_at` 校验（`AS_OF_AFTER_GENERATED`）**
   - 调用 `gates.check_as_of_order(as_of_dt, generated_at_dt)`，捕获 `GateError` 映射为 `ViewError(exc.code, exc.message)`。
5. **阶段 5 · `Layer.REPORT` 核验（`LAYER_MISMATCH`）**
   - 校验 `pointer["layer"] == Layer.REPORT.value` 且 `pointer["object_name"] == SNAPSHOT_OBJECT`，不符即抛 `ViewError(CODE_LAYER_MISMATCH, ...)`；
   - 构造 `contracts.ReportSnapshot(...)` 并调用 `verify_report_layer(snapshot_ptr)`。
6. **阶段 6 · `snapshot.json` SHA-256 比对与载荷一致性校验（`SYMLINK_ESCAPE` / `SNAPSHOT_FILE_MISSING` / `SNAPSHOT_HASH_MISMATCH` / `SNAPSHOT_INVALID`）**
   - `snapshot_path = base / snapshot_ptr.manifest_uri`；
   - 再次校验存在性与 `snapshot_path.resolve().parent == resolved_dir`（外逃抛 `SYMLINK_ESCAPE`，缺失抛 `SNAPSHOT_FILE_MISSING`）；
   - 读取原始字节流 `raw_bytes = resolved_snapshot.read_bytes()`，计算 `actual_sha = hashlib.sha256(raw_bytes).hexdigest()`；
   - 若 `actual_sha != snapshot_ptr.manifest_sha256` → 抛 `ViewError(CODE_SNAPSHOT_HASH_MISMATCH, ...)`；
   - UTF-8 解码并 `json.loads`，校验顶层为 `dict` 且与 `pointer.json` 的核心身份/状态/输入清单（`object_name`、`schema_version`、`report_month`、`report_kind`、`report_version`、`as_of`、`rules_version`、`snapshot_status`、`ready_for_render`、`input_batches` 映射回 `inputs`、`blocked` 时 `summary is None`、`ready` 时 `summary` 为 `dict` 且 `blockers == []`）完全一致，不符抛 `ViewError(CODE_SNAPSHOT_INVALID, ...)`；
   - 返回 `LoadedSnapshot(...)`。

---

## 5. 实现步骤

1. **基线核验**：确认工作区位于分支 `feat/rmb-fx-report-snapshot`、包含 `base_sha` `e82e3fa` 与本轮 `plan.md`、工作区干净且未挂载生产数据目录。
2. **编写测试文件（用于负向对照）**：新建 `tests/test_rmb_fx_report_snapshot.py`，完整实现第 6 节定义的 **12** 条测试用例（`RS-01` ~ `RS-12`）。测试文件通过共享延迟导入辅助函数 `_mod()` 导入 `src.domains.rmb_fx.report_snapshot`，确保源码尚未创建时 pytest 能收集全部 12 条并逐条报失败。
3. **执行负向对照**：在**尚未创建** `src/domains/rmb_fx/report_snapshot.py` 时，按第 7 节命令在离线隔离容器中运行 `tests/test_rmb_fx_report_snapshot.py`，确认精确得到 **12 failed**、退出码 `1`，完整保留原始输出写入 `report.md`。
4. **实现报告层核心模块**：新建 `src/domains/rmb_fx/report_snapshot.py`，严格按第 4 节实现：
   - 全部常量、错误码与 `__all__`；
   - `SafeMetricSpec`、`DEFAULT_SAFE_SPECS`、`YieldSpreadSpec`、`DEFAULT_YIELD_SPEC`、`BuiltSnapshot`、`WrittenSnapshot`、`LoadedSnapshot`；
   - 前置参数校验、`verify_report_layer`、确定性规范化与 `canonical_json_bytes`；
   - 四大域采集函数、输入批次去重排序聚合、Fail-Closed 阻断汇总与 `summary` 构造、`build_report_snapshot`；
   - 原子落盘 `write_report_snapshot` 与 6 阶段离线回放 `load_report_snapshot`。
5. **运行本地隔离三组回归**：按第 8 节命令记录 40 位 `local_sha` 与镜像内 `duckdb` / `pytest` 版本，运行三组 pytest 并核对精确计数：`12 passed` / `222 passed` / `247 passed`（既有 `safe_monthly` 15 条、`yield_spread` 9 条保持不变）。
6. **范围与脱敏自检**：运行 `git status --short` 与 `git diff --name-only e82e3fa..HEAD`，确认仅包含允许改动路径；确认代码、测试与报告无私网 IP、私有绝对路径、个人邮箱或凭据；以脱敏身份 `hermes <hermes@local>` 提交实现。
7. **撰写报告并触发云端 CI**：将完整 40 位 `impl_sha`、`local_sha`、依赖版本、负向对照与三组测试原始输出写入 `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md` 并推送分支，创建/更新面向 `main` 的 PR 获取云端 `CI / test` 同 SHA 实测结果（Agent 不合并 PR）。

---

## 6. 测试矩阵（新增用例数 `N = 12`）

测试计数自洽表：

| 测试集 | 基线数 | 新增数 `N` | 期望通过数 |
|---|---:|---:|---:|
| 定向 `tests/test_rmb_fx_report_snapshot.py` | 0 | 12 | **12 passed** |
| 既有 `tests/test_rmb_fx_safe_monthly.py`（不修改） | 15 | 0 | **15 passed** |
| 既有 `tests/test_rmb_fx_yield_spread.py`（不修改） | 9 | 0 | **9 passed** |
| `tests/test_rmb_fx_*.py` | 210 | 12 | **222 passed** |
| `tests/` 全量 | 235 | 12 | **247 passed** |
| 负向对照（创建源码前跑定向测试） | — | 12 | **12 failed（退出码 1）** |

逐条用例清单（全部在 `tmp_path` 下通过 `publish_parquet_batch` + `BatchSpec` 离线构造合成 Parquet 批次）：

| 编号 | 测试函数名 | 夹具要点 | 断言要点 | 期望结果 |
|---|---|---|---|---|
| `RS-01` | `test_build_ready_snapshot_all_four_domains_and_complete_summary` | 构造全绿四大域合成夹具：FX（`USDCNY`/`USDCNH`/`CFETS` 9 月与 10 月，含 `CFETS` 官方环比 `0.55` 及可核对/合成两类来源）；SAFE（银行全口径结售汇 + 银行代客涉外收付 9 月与 10 月）；利差（`CN10Y`/`US10Y` 9 月与 10 月日历与日频报价，含 `UTC+08:00` 与 `UTC-04:00` 跨时区 release）；宏观（`cn_cpi_yoy` 10 月）。 | `snapshot_status == "ready"`、`ready_for_render is True`、`blockers == []`；逐项校验 `summary["fx"]`（水平/自算环比/官方环比/来源）、`summary["safe"]`（净额与两期净额变动）、`summary["yield_spread"]`（`spread_bp` 与 `spread_change_bp`、`unit == "bp"`）、`summary["macro"]["cn_cpi_yoy"]["value"]`；校验 `ReportSnapshot` 指针 `layer is Layer.REPORT`、`object_name == "report.snapshot"`、`manifest_uri == "snapshot.json"`、`inputs` 严格满足 `"{dataset}/{batch_id}@{sha}"` 且有序、`input_batches` 与 `inputs` 一一对应；核对模块 `__all__` 含全部定稿常量与 API。 | PASS |
| `RS-02` | `test_build_deterministic_manifest_sha256_across_rebuilds_registry_order_and_generated_at` | 基于同一批合成 Parquet 目录，构造三组总装：(a) 不同 `generated_at`（显式两时刻 + 省略 `generated_at=None`）；(b) 四个 store 以反转顺序调用 `load([...])` 加载同一批次集合，且共享日历批次同时注册在多个 store；(c) 空 `macro_series=()` 且 `macro_store=None` 场景，以及含 `-0.0` 净额变动场景（基期与当期净额相等）。 | (a) 与 (b) 多次总装得到的 `manifest_sha256` 与 `payload_bytes` 逐字节完全一致，`payload_bytes` 不含 `generated_at` 且为紧凑排序 UTF-8 JSON；(c) `macro_series=()` + `macro_store=None` 正常出 `ready` 且 `summary["macro"] == {}`；`-0.0` 归一为 `0.0`（字节流不含 `"-0.0"`）。 | PASS |
| `RS-03` | `test_fx_domain_blocker_blocks_snapshot_and_clears_summary` | SAFE、利差、宏观全绿；FX 域中 `CFETS` 有 10 月官方环比 `0.55` 但缺少 9 月基期观测。 | `strict=False` 返回 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`、`blockers` 含 `{"section": "fx", "key": "cfets.rmb_index", "code": "BASE_OBSERVATION_MISSING", ...}` 且 `sections["fx"]["conclusion"] is None`；`strict=True` 抛 `ViewError("SNAPSHOT_BLOCKED")`。 | PASS |
| `RS-04` | `test_safe_domain_blocker_blocks_snapshot_and_clears_summary` | FX、利差、宏观全绿；SAFE 域分别构造三组阻断：(a) 当期 `WITHDRAWN`（不复活旧值）；(b) 基期缺失、当期正常；(c) 同一 `available_at` 不同载荷触发 `SAFE_AVAILABLE_AT_AMBIGUOUS`。 | 三组在 `strict=False` 下均返回 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`，`blockers` 分别命中 `section="safe"` 的 `SAFE_OBSERVATION_WITHDRAWN`、`SAFE_BASE_OBSERVATION_MISSING`、`SAFE_AVAILABLE_AT_AMBIGUOUS`；`strict=True` 均抛 `ViewError("SNAPSHOT_BLOCKED")`。 | PASS |
| `RS-05` | `test_yield_spread_and_macro_blockers_block_snapshot_and_clear_summary` | (a) FX、SAFE、宏观全绿，利差域缺共同观测日报价（或日历断档）；(b) FX、SAFE、利差全绿，宏观域 `macro_series` 分别测 `missing`、`withdrawn`、`suppressed` 与同刻不同载荷 `AVAILABLE_AT_AMBIGUOUS`。 | (a) 整份快照 `blocked`、`summary is None`，`blockers` 含 `section="yield_spread"`, `key="cn_us_10y"`, `code="OBSERVATION_MISSING"` / `"CALENDAR_UNCOVERED"`；(b) 整份快照 `blocked`、`summary is None`，`blockers` 分别命中 `section="macro"` 的 `MACRO_OBSERVATION_MISSING`、`MACRO_OBSERVATION_WITHDRAWN`、`MACRO_OBSERVATION_SUPPRESSED`、`AVAILABLE_AT_AMBIGUOUS`；`strict=True` 均抛 `ViewError("SNAPSHOT_BLOCKED")`。 | PASS |
| `RS-06` | `test_parameter_fast_fail_validation_unaffected_by_strict` | 使用有效 store，在 `strict=False` 下逐一传入非法参数：`report_month=datetime(...)`、`base_month=date(2026, 10, 15)` / `date(2026, 11, 1)`、无时区 `as_of`、无时区 `generated_at`、`as_of > generated_at`、非法 `report_kind`（`""` / `"  "` / `"../x"` / `".staging-a"`）、空 `rules_version`、非法 `report_version`（`0` / `-1` / `True` / `False` / `"1"`）、空 `fx_series`、空 `safe_specs`、`macro_series=["cn_cpi_yoy"]` 而 `macro_store=None`。 | 即使 `strict=False`，全部立即抛出 `ViewError` 且精确命中对应错误码：`REPORT_MONTH_INVALID`、`BASE_MONTH_INVALID`、`AS_OF_NAIVE`、`GENERATED_AT_NAIVE`、`AS_OF_AFTER_GENERATED`、`REPORT_KIND_INVALID`、`RULES_VERSION_INVALID`、`REPORT_VERSION_INVALID`、`SPEC_INVALID`。 | PASS |
| `RS-07` | `test_atomic_write_layout_immutability_and_staging_cleanup_on_failure` | 使用 `ready` 快照落盘至 `tmp_path / "reports"`：(a) 首次写入 `v1`；(b) 重复写入同 `v1`；(c) 写入 `v2`；(d) 写入 `v3` 时通过 `after_write` 回调注入 `RuntimeError`。 | (a) 精确落盘在 `<out_dir>/report.snapshot/<kind>/2026-10/v1/{pointer.json, snapshot.json}` 且父目录无 `.staging-*` 残留；(b) 重复写 `v1` 抛 `ViewError("SNAPSHOT_ALREADY_EXISTS")` 且原文件字节与内容未变；(c) `v2` 独立写入成功；(d) `v3` 失败后 `v3` 目录不存在、无 `.staging-*` 残留、`v1`/`v2` 完好无损。 | PASS |
| `RS-08` | `test_write_blocked_snapshot_default_rejected_and_allow_blocked_audit_path` | 构造一份 `blocked` 快照：(a) 默认调用 `write_report_snapshot(blocked, out_dir)`；(b) 显式调用 `write_report_snapshot(blocked, out_dir, allow_blocked=True)` 并回放。 | (a) 抛 `ViewError("SNAPSHOT_BLOCKED")`，目标目录与 `.staging-*` 均未创建；(b) 写入成功，经 `load_report_snapshot` 回放后确认 `pointer.json` 与 `snapshot.json` 均保持 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None` 且 `blockers` 非空。 | PASS |
| `RS-09` | `test_load_report_snapshot_offline_replay_and_pointer_equality` | 将 `RS-01` 风格 `ready` 快照落盘后，独立调用 `load_report_snapshot(written.snapshot_dir)`（不传任何 store，且将原始 Parquet 批次目录删除以证明纯离线回放）。 | 回放成功，断言 `loaded.snapshot == built.snapshot`、`loaded.payload == built.payload`、`loaded.summary == built.summary`、`loaded.ready_for_render is True`、`loaded.blockers == ()`、`loaded.snapshot.layer is Layer.REPORT`、`loaded.snapshot.inputs == built.snapshot.inputs`。 | PASS |
| `RS-10` | `test_load_rejects_staging_dir_and_symlink_escape` | 构造五种异常路径夹具：(a) 合法文件放在 `.staging-abc123` 目录；(b) 指向合法快照目录的符号链接目录 `v99_link`；(c) 快照目录内 `snapshot.json` 改为指向目录外文件的符号链接；(d) 快照目录内 `pointer.json` 改为指向目录外文件的符号链接；(e) `pointer.json` 中 `manifest_uri` 篡改为 `"../outside.json"`。 | (a) 抛 `ViewError("SNAPSHOT_NOT_COMMITTED")`；(b)(c)(d)(e) 全部抛 `ViewError("SYMLINK_ESCAPE")`。 | PASS |
| `RS-11` | `test_load_rejects_tampered_snapshot_json_hash_mismatch` | 先正常落盘一份 `ready` 快照，分别制造：(a) 仅篡改 `snapshot.json` 单个字节（修改数值末位或追加空格）；(b) 删除 `snapshot.json`；(c) 删除 `pointer.json`。 | (a) 抛 `ViewError("SNAPSHOT_HASH_MISMATCH")`；(b) 抛 `ViewError("SNAPSHOT_FILE_MISSING")`；(c) 抛 `ViewError("POINTER_MISSING")`。 | PASS |
| `RS-12` | `test_load_rejects_invalid_pointer_as_of_order_and_layer_mismatch` | 在独立已落盘快照副本上分别篡改 `pointer.json`：(a) JSON 损坏 / 缺必填键 / `report_version: true` / 非 64 位 hex SHA / 无时区 `as_of`；(b) `as_of > generated_at`；(c) `layer: "canonical"` 与 `object_name: "fx.price_month_end"`；(d) 调用 `verify_report_layer(FxPriceMonthEnd(...))` 核验 Canonical 对象；(e) 重算 SHA 使哈希通过但令 `pointer.report_version != payload.report_version`。 | (a) 均抛 `ViewError("POINTER_INVALID")`；(b) 抛 `ViewError("AS_OF_AFTER_GENERATED")`；(c) 与 (d) 均抛 `ViewError("LAYER_MISMATCH")`；(e) 抛 `ViewError("SNAPSHOT_INVALID")`。 | PASS |

---

## 7. 负向对照程序

**判定前提**：在 `tests/test_rmb_fx_report_snapshot.py` 已编写落盘、但 `src/domains/rmb_fx/report_snapshot.py` **尚未创建**时执行（测试文件使用 `_mod()` 延迟导入，确保 pytest 收集并独立执行全部 12 条用例）。

**确切执行命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"
```

**期望输出与判定标准**：
- 退出码必须为 **`1`**（非 `0`，且非 collection error 对应的 `2`）；
- pytest 汇总行必须为 **`12 failed`**（`0 passed`、`0 skipped`、`0 errors`）；
- 每条失败均为 `ModuleNotFoundError: No module named 'src.domains.rmb_fx.report_snapshot'`。
- 若任一条用例在源码未创建前通过或发生收集错误导致不足 12 条执行，负向对照判无效，必须修正导入方式后重跑。

---

## 8. 验证命令

所有本地验证必须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载源码目录 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的隔离容器中执行，并预先记录完整 40 位 SHA（`git rev-parse HEAD`）与依赖版本。

```bash
# 0. 记录代码快照 40 位 SHA 与镜像内依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 新增模块定向测试（期望：12 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 2. rmb_fx 全量回归（期望：222 passed，退出码 0；含 safe_monthly 15 条、yield_spread 9 条不变）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 仓库全量回归（期望：247 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-12）

- **AC-1（路径范围合规）**：`git diff --name-only e82e3fa..HEAD` 仅包含 `.ai/tasks/20261213-rmb-fx-report-snapshot/request.md`、`round-01/plan.md`、`round-01/report.md`、`src/domains/rmb_fx/report_snapshot.py` 与 `tests/test_rmb_fx_report_snapshot.py`；既有源码、既有 235 条测试、依赖与工作流零修改。
- **AC-2（待决项 D-1 ~ D-4 精确落地）**：`ReportSnapshot.inputs` 按 `"{dataset}/{batch_id}@{manifest_sha256}"` 去重字典序排序且与 `snapshot.json["input_batches"]` 一致；落盘目录严格为 `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>/{pointer.json, snapshot.json}`；统一使用 `ViewError` 并完成 `GateError` 映射；`allow_blocked` 默认 `False` 拒落盘、`True` 允许审计落盘且双文件维持 `ready_for_render=False` 与 `summary=None`。
- **AC-3（参数快速失败完备）**：在 `strict=False` 下，非法 `report_month`、非法 `base_month`（`base_start >= curr_start`）、无时区 `as_of`、无时区 `generated_at`、`as_of > generated_at`、非法 `report_kind`、空 `rules_version`、非正整数或 `bool` 的 `report_version`、非法输入规格均立即抛对应 `ViewError`。
- **AC-4（四大域全绿总装与摘要完整）**：四大域全绿时总装产出 `snapshot_status="ready"`、`ready_for_render=True`、`blockers=[]` 与包含 FX / SAFE / 利差 / 宏观完整字段的 `summary`；`macro_series=()` 且 `macro_store=None` 不触发阻断且 `summary["macro"] == {}`。
- **AC-5（Fail-Closed 阻断门禁有效）**：任一域（FX / SAFE / 利差 / 宏观）存在缺失、撤回、屏蔽、日历未覆盖、基期缺失或同刻载荷歧义时，整份快照必为 `snapshot_status="blocked"`、`ready_for_render=False`、`summary=None`，顶层 `blockers` 完整记录 `(section, key, code, detail)`；`strict=True` 抛 `ViewError("SNAPSHOT_BLOCKED")`。
- **AC-6（确定性哈希复现）**：同一逻辑输入在不同 `generated_at`（含省略）、不同 store 批次加载顺序与跨 store 重复注册下反复总装，生成的 `payload_bytes` 与 64 位小写 hex `manifest_sha256` 逐字节完全一致，且 `-0.0` 归一为 `0.0`、`NaN`/`±Inf` 被拒绝。
- **AC-7（原子落盘与不可变性）**：落盘严格经 `.staging-*` 写入 → 回读校验 SHA-256 → 原子改名；同版本再次写入必抛 `SNAPSHOT_ALREADY_EXISTS` 且不覆盖既有文件；写入阶段故障必清理暂存目录且不影响既有版本。
- **AC-8（离线回放 6 阶段防篡改校验）**：不依赖任何 store 或 Parquet 目录即可通过 `load_report_snapshot` 还原完全相等的 `ReportSnapshot` 与冻结载荷；`.staging-*` 必抛 `SNAPSHOT_NOT_COMMITTED`；目录/文件符号链接外逃与 `manifest_uri` 路径穿越必抛 `SYMLINK_ESCAPE`；`pointer.json` 损坏/类型错必抛 `POINTER_INVALID`；`as_of > generated_at` 必抛 `AS_OF_AFTER_GENERATED`；非 `Layer.REPORT` 必抛 `LAYER_MISMATCH`；`snapshot.json` 任一字节篡改必抛 `SNAPSHOT_HASH_MISMATCH`。
- **AC-9（负向对照有效）**：创建 `report_snapshot.py` 前执行第 7 节命令精确得到 **`12 failed`**（退出码 `1`）。
- **AC-10（三组本地隔离测试全绿）**：执行第 8 节命令精确得到定向 **12 passed**、`tests/test_rmb_fx_*.py` **222 passed**、`tests/` **247 passed**（全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`），并如实记录 40 位 `local_sha` 与依赖版本。
- **AC-11（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-12（脱敏与合并规范）**：提交身份为 `hermes <hermes@local>`；代码、测试与报告无私网 IP、私有绝对路径、个人邮箱或凭据；合并至 `main` 保留 merge commit（禁止 squash merge）。

---

## 10. 风险、回滚、非目标与「不建议做的事」

### 10.1 主要风险与缓解措施

1. **`generated_at` 污染 `manifest_sha256` 导致同输入哈希漂移**：若将 `generated_at` 写入 `snapshot.json`，同输入不同时刻总装必产生不同哈希。**缓解**：按第 4.5 节将 `generated_at` 严格限定在 `ReportSnapshot` 与 `pointer.json`，并在 `RS-02` 以显式不同时刻与省略默认值实测哈希逐字节一致。
2. **符号链接外逃漏检（目录级、文件级与 `manifest_uri` 穿越）**：仅校验 `snapshot.json` 而漏检快照目录自身或 `pointer.json` 符号链接，可能使回放读取目录外文件。**缓解**：第 4.8 节对目录、`pointer.json`、`snapshot.json` 与 `manifest_uri` 四处全覆盖校验，并在 `RS-10` 逐项验证。
3. **子域同刻多载荷异常击穿 `strict=False`**：`SafeStore.monthly()` 与 `MonthlyReport.get()` 在同刻不同载荷时直接抛异常（与 `FxStore.flash_report` / `YieldSpreadStore.monthly_spread` 的内置阻断返回不同）。**缓解**：第 4.3 节显式捕获 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS")` 与 `MonthlyError("AVAILABLE_AT_AMBIGUOUS")` 并转化为对应区块 `blocker`，在 `RS-04` 与 `RS-05` 实测覆盖。
4. **IEEE 754 负零（`-0.0`）破坏哈希一致性**：净额或利差变动减法在特定边界可能产出 `-0.0`。**缓解**：确定性规范化函数 `_normalize_json_value` 统一将 `-0.0` 归零为 `0.0`，并在 `RS-02` 实测验证。

### 10.2 回滚方案

- **合并前**：关闭 PR 或在任务分支 `feat/rmb-fx-report-snapshot` 丢弃改动，`main` 零影响。
- **合并后**：通过新 PR 执行 `git revert -m 1 <merge_commit_sha>` 整体撤销新增的 `report_snapshot.py` 与 `test_rmb_fx_report_snapshot.py`（本模块为独立报告层，与既有 Canonical 模块零反向依赖，撤销无级联影响）；严禁 `git reset --hard` 或 force-push 改写 `main` 历史。

### 10.3 非目标

- 不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`publish.py`、`view.py`、`monthly.py`、`safe_view.py`、`fx_monthly.py`、`yield_spread.py`、`requirements.txt`、`.github/workflows/ci.yml` 及既有 235 条测试；
- 不接入 `reports.py`、HTML/PDF 渲染器或外部排版模板；
- 不挂载生产数据目录、不访问网络、不重建 Docker 镜像、不部署服务。

### 10.4 不建议做的事

1. **禁止自动扫描目录或隐式发现批次**：`build_report_snapshot` 必须且只能消费调用方显式传入的已加载 store，严禁在模块内读取 Canonical 目录路径或调用 `load_batch()`。
2. **禁止在 `pointer.json` 或 `snapshot.json` 中写入宿主机绝对路径**：`manifest_uri` 固定为相对单段文件名 `"snapshot.json"`，确保离线只读挂载与跨环境回放可移植，同时杜绝私有路径泄漏。
3. **禁止在 `blocked` 快照中输出部分可用域的 `summary`**：任一必选区块阻断必须整份快照 `summary = None`，严禁为已通过的其余区块输出局部结论以防下游误渲染。
4. **禁止用 `allow_overwrite` 或删除重建绕过不可变版本约束**：同 `(report_kind, report_month, report_version)` 已存在必须硬失败 `SNAPSHOT_ALREADY_EXISTS`，修订只能递增 `report_version`（如 `v2`）。
5. **禁止对数值做隐式四舍五入或把缺失/非有限值补零**：保持原始双精度语义与 Fail-Closed 阻断口径，避免与四大上游消费域产生口径漂移。
