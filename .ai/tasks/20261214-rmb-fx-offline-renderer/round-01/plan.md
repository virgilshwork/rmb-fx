# 实现计划：结构化人工政策事件清单、离线月报渲染器与 2026-10 Phase 1a 端到端验收（Task D4）

---

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-offline-renderer`（Task D4） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `d354475a3141725ecb41cee31d251c56148f7473`（短 SHA `d354475`，PR #13 合并提交） |
| 任务分支与当前起点 | `feat/rmb-fx-offline-renderer`（请求提交 `fa23af2`） → `main` |
| D 系列执行顺序 | `D1 → D2 → D3 → D4 → D5`（本任务为 Phase 1a 收官步 D4） |
| 上一轮复审遗留 | `Must-Fix: 无`、`Suggestions: 无`（D3 `review.md` 零遗留） |
| 授权边界 | 仅离线业务代码与纯合成夹具验收；不接入外网、不改动生产数据目录、不重建镜像、不引入新第三方依赖 |

**起点基线测试计数（六条自洽）**：

| 测试集 | 基线通过数 |
|---|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 34 |
| `tests/test_rmb_fx_monthly.py` | 24 |
| `tests/test_rmb_fx_parquet.py` | 13 |
| `tests/test_rmb_fx_report_snapshot.py` | 34 |
| `tests/test_rmb_fx_*.py`（定向全量） | 267 |
| `tests/`（仓库全量，含 25 条非 `rmb_fx` 用例） | 292 |

---

## 2. 现状基线核对

逐文件实读源码与测试，确认 `request.md` §1 所述的三块缺口均真实存在，并锁定渲染器即将消费的现网快照字段契约。

### 2.1 三块缺口逐条核证

1. **缺口 1：无 `policy_events` 模块**
   - `src/domains/rmb_fx/` 当前仅含 12 个模块：`__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`publish.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py`，不存在 `src/domains/rmb_fx/policy_events.py`。
   - `src/domains/rmb_fx/contracts.py` L393–L402 中 `OBJECT_LAYERS` 仅登记 7 个 Canonical 对象与 `report.snapshot`（本任务禁止修改 `contracts.py`，故 `report.policy_events` 在独立模块 `policy_events.py` 中声明 `layer = Layer.REPORT`，严禁进入 `macro.observation` 或 `publish.ROW_GATES`）。

2. **缺口 2：无 `renderer` 模块**
   - `src/domains/rmb_fx/` 下不存在 `renderer.py`。
   - `src/domains/rmb_fx/report_snapshot.py` L4–L5 明确标注边界：
     ```python
     # - 只消费已加载的隔离视图（FxStore / SafeStore / YieldSpreadStore / ViewStore），
     #   不扫目录、不自动发现批次、不回写 Canonical、不联网、不接渲染器。
     ```
   - 现网仅具备快照总装、落盘、离线回放、更正通告与上游批次复验能力，尚无任何将 `LoadedSnapshot` 渲染为确定性 Markdown 报告与结构化核对清单 `checklist.json` 的实现。

3. **缺口 3：`build_report_snapshot` 无 `policy_events` 参数，`load_report_snapshot` 无内嵌政策事件校核**
   - `src/domains/rmb_fx/report_snapshot.py` L852–L870 函数签名：
     ```python
     def build_report_snapshot(
         *,
         report_month: date,
         report_kind: str,
         report_version: int,
         rules_version: str,
         fx_store: FxStore,
         safe_store: SafeStore | None = None,
         yield_store: YieldSpreadStore | None = None,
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
   - L1009–L1012 中 `payload["sections"]` 仅含 4 键：
     ```python
     "sections": {
         "fx": fx_section, "safe": safe_section,
         "yield_spread": yield_section, "macro": macro_section,
     },
     ```
   - L1231–L1431 `load_report_snapshot()` 未对 `sections["policy_events"]` 做结构、月份与哈希复核。

### 2.2 现网 `LoadedSnapshot`、`payload`、`sections` 与 `summary` 真实键名契约

以下全部键名均核自源码实读，为 `renderer.py` 的唯一消费契约：

- **`LoadedSnapshot`（`report_snapshot.py` L268–L279）**：
  - `snapshot: ReportSnapshot`（`contracts.py` L366–L380：`report_month`, `report_kind`, `report_version`, `as_of`, `generated_at`, `rules_version`, `manifest_uri`, `manifest_sha256`, `inputs`, 类属性 `layer=Layer.REPORT`, `object_name="report.snapshot"`）
  - `payload: dict[str, Any]`、`snapshot_dir: Path`、`pointer_path: Path`、`snapshot_path: Path`、`snapshot_status: str`、`ready_for_render: bool`、`blockers: tuple[dict[str, str], ...]`、`summary: dict[str, Any] | None`、`advisories: tuple[dict[str, str], ...]`。
- **`payload` 顶层键**：
  - `flash` / `official`（`report_snapshot.py` L994–L1014，精确 **16 键**）：`schema_version`, `object_name`, `report_month`, `base_month`, `report_kind`, `report_version`, `as_of`, `cutoff_source`, `rules_version`, `snapshot_status`, `ready_for_render`, `input_batches`, `blockers`, `advisories`, `sections`, `summary`。
  - `correction_notice`（`report_snapshot.py` L1515–L1531，精确 **15 键**）：上述去掉 `base_month` 与 `sections`，新增 `correction`（7 键：`target_report_month`, `target_report_kind`, `target_report_version`, `target_manifest_sha256`, `reason_code`, `reason_detail`, `affected_sections`），且 `summary == correction`。
  - `pointer.json`（`report_snapshot.py` L90–L94, L1052–L1069，精确 **14 键**）：含 `generated_at`（唯一存放快照生成墙钟处）。
- **`sections["fx"]`（`fx_monthly.py` L518–L688 + `report_snapshot.py` L460–L493, L694–L712）**：
  - 顶层 9 键：`report_month`, `base_month`, `as_of`, `series_ids`, `items`, `blockers`, `provenance`, `flash_status`, `conclusion`。
  - `provenance`：2 键 `synthetic_fixture`、`verifiable_source`（每项含 `series_id`, `month`, `state`, `calendar_version`, `calendar_basis`, `release_id`, `availability_basis`, `available_at`, `source_url`, `raw_uri`，已按 `(series_id, month)` 排序）。
  - `items[sid]`（22 键）：`series_id`, `report_month`, `base_month`, `as_of`, `instrument_kind`, `calendar_version`, `time_basis`, `self_mom_pct`, `self_mom_source`, `official_mom_pct`, `official_mom_source`, `rmb_appreciation_pct`, `rmb_appreciation_formula`, `mom_reconciliation_diff_pp`, `mom_status`, `blocker_code`, `blocker_detail`, `base_state`, `current_state`, `base_value`, `current_value`, `quote_direction`。
  - `summary["fx"][sid]`（12 键）：`level`, `level_source`, `self_mom_pct`, `self_mom_source`, `official_mom_pct`, `official_mom_source`, `instrument_kind`, `quote_direction`, `time_basis`, `rmb_appreciation_pct`, `rmb_appreciation_formula`, `mom_reconciliation_diff_pp`。
  - 注意：`base_value` 仅存在于 `sections["fx"]["items"][sid]["base_value"]`，不在 `summary["fx"][sid]` 中。
- **`sections["safe"]`（`safe_view.py` L219–L404 + `report_snapshot.py` L496–L547, L714–L734, L946）**：
  - `flash`：`{"status": "skipped", "metrics": {}}`，`summary["safe"] is None`。
  - `official`：`{"status": "ok"|"blocked", "metrics": {key: {"spec", "monthly_net", "net_change"}}}`。
    - `spec`（5 键）：`key`, `object_name`, `item`, `scope`, `currency`。
    - `monthly_net`（16 键）：`object_name`, `month`, `as_of`, `cutoff_source`, `group`（`item`, `scope`, `currency`）, `state`, `release_id`, `available_at`, `income_or_settlement_mn`, `expenditure_or_sale_mn`, `metric_name`, `net_mn`, `net_source`, `net_status`, `blocker_code`, `blocker_detail`。
    - `net_change`（16 键）：`object_name`, `metric_name`, `report_month`, `base_month`, `as_of`, `cutoff_source`, `group`, `base_state`, `current_state`, `base_net_mn`, `current_net_mn`, `net_change_mn`, `change_source`, `change_status`, `blocker_code`, `blocker_detail`。
    - `summary["safe"][key]`（8 键）：`object_name`, `metric_name`, `group`, `net_mn`, `net_source`, `base_net_mn`, `net_change_mn`, `change_source`。
  - **关键契约发现**：收入/支出（`income_or_settlement_mn`、`expenditure_or_sale_mn`）与结汇/售汇原始分项仅存在于 `sections["safe"]["metrics"][key]["monthly_net"]`，不存在于 `summary["safe"][key]`，渲染器必须从此路径提取。
- **`sections["yield_spread"]`（`yield_spread.py` L445–L620 + `report_snapshot.py` L550–L616, L736–L757, L948–L970）**：
  - `flash`：`{"status": "skipped", "spec": None, "monthly_spread": None, "spread_change": None}`，`summary["yield_spread"] is None`。
  - `official` 且未传 `yield_store`：`{"status": "omitted", "spec": None, "monthly_spread": None, "spread_change": None, "reason_code": "YIELD_STORE_OMITTED", "reason_detail": ...}`。
  - `official` 且传入 `yield_store`：`{"status": "ok"|"advisory"|"blocked", "spec": {...}, "monthly_spread": {...}, "spread_change": {...}}`。
    - `monthly_spread`（25 键）：含 `common_observation_date`, `cn_state`, `us_state`, `cn_release_id`, `us_release_id`, `cn_available_at`, `us_available_at`, `cn_yield_pct`, `us_yield_pct`, `input_unit`, `unit`, `spread_formula`, `spread_pct`, `spread_bp`, `spread_source`, `spread_status`, `blocker_code`, `blocker_detail`。
    - `spread_change`（21 键）：含 `base_common_observation_date`, `current_common_observation_date`, `base_spread_status`, `current_spread_status`, `base_spread_bp`, `current_spread_bp`, `spread_change_bp`, `change_source`, `change_status`, `blocker_code`, `blocker_detail`。
    - `summary["yield_spread"]`（14 键）：`common_observation_date`, `base_common_observation_date`, `cn_yield_pct`, `us_yield_pct`, `spread_pct`, `spread_bp`, `base_spread_bp`, `spread_change_bp`, `unit`, `input_unit`, `spread_formula`, `spread_source`, `change_source`, `status`。
  - **关键契约发现**：基期缺报价（`BASE_OBSERVATION_MISSING`）时 `sections["yield_spread"]["status"] == "advisory"`，但 `monthly_spread["spread_status"] == "ok"`（当期有值）而 `spread_change["change_status"] == "blocked"`（`spread_change_bp is None`）；渲染器须分别按 `spread_status` 与 `change_status` 精确展示，不可因整体 `advisory` 丢弃已成立的当期利差。
- **`sections["macro"]`（`monthly.py` L26–L43, L238–L267, L626–L681 + `report_snapshot.py` L619–L686, L759–L773, L981）**：
  - `flash`：`{"status": "skipped", "series_ids": [], "items": {}}`，`summary["macro"] is None`。
  - `official`：`{"status": "ok"|"advisory"|"blocked", "series_ids": [...], "items": {sid: {...}}}`。
    - `items[sid]`（10 键）：`series_id`, `month`, `as_of`, `state`（`value`/`withdrawn`/`suppressed`/`missing`）, `value`, `release_id`, `available_at`, `selection_basis`, `display_status`（`reported`/`pending_release`/`withdrawn`/`suppressed`/`invalid`）, `prior_reference`（`None` 或 7 键 `period_month`, `value`, `release_id`, `available_at`, `is_current_month`, `excluded_from_attribution`, `label`）。
    - `summary["macro"][sid]`（7 键）：`value`, `state`, `release_id`, `available_at`, `selection_basis`, `display_status`, `prior_reference`。

### 2.3 既有 `publish.py` 原子落盘范式与测试夹具复用评估

- **`publish.py` L142–L174 原子落盘范式**：校验全部通过后检查目标已存在拒绝覆盖 → 创建 `.staging-{uuid.uuid4().hex}` 临时目录 → 写入内容并计算/校验 SHA-256 → `final_dir.parent.mkdir(parents=True, exist_ok=True)` → `os.replace(staging, final_dir)` → `except BaseException: shutil.rmtree(staging, ignore_errors=True); raise`。`report_snapshot.py` L1107–L1136 在此基础上强化了写后回读校验与 `after_write` 故障注入钩子；`policy_events.py` 与 `renderer.py` 统一采用该强化范式。
- **`tests/test_rmb_fx_report_snapshot.py` 夹具复用评估（L42–L290）**：
  - `publish_calendar`、`publish_fx`、`publish_safe`、`publish_yield_obs`、`publish_macro`、`fx_fixture`、`safe_fixture`、`yield_fixture`、`macro_fixture`、`world`、`build` 均为模块级函数，`tests/test_rmb_fx_renderer.py` 可直接导入复用以构造通用单测；
  - 对于 `request.md` §2.4 的 2026-10 端到端场景（CFETS 月末点位 `103.77`、SAFE `verified_date_only` 11-16/11-17 边界、CPI + 社融存量同比），在 `tests/test_rmb_fx_renderer.py` 内部基于 `_publish` / `publish_parquet_batch` 构建专属 2026-10 夹具，**零修改** `tests/test_rmb_fx_report_snapshot.py` 的既有夹具与既有 34 条用例。

---

## 3. 待决项定稿（D4-1 ~ D4-4）

### D4-1：政策事件清单与 `report.snapshot` 的绑定方式

- **裁决（唯一方案）**：采用 **可选内嵌 `sections["policy_events"]` + 渲染器双源哈希一致核验**。
- **依据**：
  1. 若仅外置不嵌入，冻结后的 `snapshot.json` 及其 `manifest_sha256` 无法密码学锁定某版 `official` 月报对应的人工政策事件清单，离线回放单一 `snapshot_dir` 时也无法自包含还原已审定政策事件；
  2. 若加为 `snapshot.json` 顶层新键，会破坏现网 `flash`/`official` 顶层精确 16 键契约（`test_d2_snapshot_top_level_keys_and_all_new_exports` L1529–L1531）；
  3. 仅当 `report_kind == "official"` 且显式传入 `policy_events` 时写入 `payload["sections"]["policy_events"]`，默认 `policy_events=None` 时 `sections` 维持原 4 键，与 D3 逐字节完全一致；同时渲染器支持从快照内嵌读取、从外部显式传入，并在两者并存时强制校核 `manifest_sha256` 相等。
- **精确错码清单**：
  - `POLICY_EVENTS_INVALID`：`build_report_snapshot`（`official`）收到非 `PolicyEventsManifest` 对象、`render_report`（`official`）收到非 `PolicyEventsManifest | str | Path` 或损坏外传清单、或 `load_report_snapshot` 遇到缺键/字段非法的内嵌节；
  - `POLICY_EVENTS_MONTH_MISMATCH`：`policy_events.report_month != curr_start`（总装阶段）或 `policy_events.report_month != snapshot.report_month`（回放与渲染阶段）；
  - `POLICY_EVENTS_HASH_MISMATCH`：`load_policy_events_manifest` 或 `load_report_snapshot` 重算政策事件清单 4 键规范化哈希与记录的 `manifest_sha256` 不一致；
  - `POLICY_EVENTS_MISMATCH`：`render_report` 中快照内嵌 `sections["policy_events"]["manifest_sha256"]` 与调用方外传 `policy_events.manifest_sha256` 不一致；
  - `SNAPSHOT_INVALID`：`flash` 快照被人工注入 `sections["policy_events"]` 时由 `load_report_snapshot` 拒绝。

### D4-2：`checklist.json` 与 `markdown` 对 `generated_at` 的处理

- **裁决**：
  1. **`report.md`（Markdown 正文）**：严格**禁止**输出 `generated_at` 或任何渲染期墙钟时间，正文元信息区只输出业务截面时刻 `as_of`（来源：`loaded.snapshot.as_of.isoformat()`）。
  2. **`checklist.json`（结构化核对清单）**：不输出渲染器墙钟 `rendered_at`，精确保留字段名 **`snapshot_generated_at`**（类型 `str`，ISO-8601 带时区），唯一来源为冻结指针 `loaded.snapshot.generated_at.isoformat()`（即 `pointer.json["generated_at"]`）。
  3. **`render_manifest.json`**：同上，精确保留 **`snapshot_generated_at`**，不含渲染器墙钟。
- **依据**：`snapshot_generated_at` 已被冻结在不可变 `pointer.json` 中，同一 `snapshot_dir` 在任意时刻反复离线渲染，`report.md`、`checklist.json`、`render_manifest.json` 与 `render_sha256` 均逐字节恒等，同时满足审计追溯完整快照生成时点的需求。

### D4-3：展示精度、单位折算与 `-0.0` 处理

- **裁决**：
  1. **`-0.0` 归零**：所有有限浮点入 `checklist.json` 前按 `0.0 if v == 0.0 else float(v)` 归一化；Markdown 格式化前对舍入至目标小数位的值再次执行负零消除（若 `round(v, digits) == 0.0` 按 `0.0` 渲染，严禁出现 `-0.00%` / `-0.00` / `-0.00 bp` / `-0.0000 pp`）。
  2. **Markdown 展示精度与单位固定表**：
     - 双边汇率点位（`USD/CNY`、`USD/CNH` 的 `base_value` / `level`）：**4 位小数**（如 `7.1200`）；
     - 指数点位（`CFETS` 的 `base_value` / `level`）：**2 位小数**（如 `103.77`）；
     - 百分比（`rmb_appreciation_pct`、`self_mom_pct`、`official_mom_pct`）：**2 位小数 + 显式符号 + `%`**（正 `+0.55%`、负 `-0.98%`、零 `0.00%`）；
     - 双边汇率方向标签：`rmb_appreciation_pct > 0` 为 `升值`、`< 0` 为 `贬值`、`== 0` 为 `平盘`；
     - CFETS 勾稽差值（`mom_reconciliation_diff_pp`）：**4 位小数 + 显式符号 + `pp`**（如 `+0.0023 pp`、`0.0000 pp`）；
     - SAFE 金额（`income_or_settlement_mn`、`expenditure_or_sale_mn`、`net_mn`、`base_net_mn`、`net_change_mn`）：
       - `currency == "CNY"` 时，**亿元与 `mn` 双单位并行展示**，折算公式固定为 `value_yi = value_mn / 100.0`（`1 亿元 = 100 mn`），均采用千分位 + **2 位小数**；收入/支出/结汇/售汇无正号（如 `51,330.00 亿元 (5,133,000.00 mn)`），净额/上期净额/净额变动带显式正负号（如 `+5,170.00 亿元 (+517,000.00 mn)`、`-500.00 亿元 (-50,000.00 mn)`、`0.00 亿元 (0.00 mn)`）；
       - `currency != "CNY"` 时，不做亿元折算，仅展示原币种百万单位（如 `+120.50 USD mn`）；
     - 中美 10Y 收益率（`cn_yield_pct`、`us_yield_pct`）：**4 位小数 + `%`**（如 `2.4500%`）；
     - 利差与变动（`spread_bp`、`base_spread_bp`、`spread_change_bp`）：**2 位小数 + 显式符号 + `bp`**（如 `+15.00 bp`、`-20.00 bp`、`0.00 bp`）；
     - 宏观指标值（`value`、`prior_reference["value"]`）：**2 位小数**（如 `0.40`、`49.50`）；
     - 缺失值（`None`）：统一渲染为 `—`（U+2014），严禁以 `0` 或 `0.00` 替代。
  3. **`checklist.json` 未舍入值保留规则**：`checklist["metrics"]` 中全部数值直接透传 `snapshot.json` 原始有限浮点（仅做 `-0.0 → 0.0` 归零，零舍入），字段键名与 `snapshot.json` 保持一对一对应（含 `fx[sid].rmb_appreciation_pct`、`fx[sid].self_mom_pct`、`fx[sid].official_mom_pct`、`fx[sid].mom_reconciliation_diff_pp`、`safe[key].income_or_settlement_mn`、`safe[key].expenditure_or_sale_mn`、`safe[key].net_mn`、`safe[key].base_net_mn`、`safe[key].net_change_mn`、`yield_spread.cn_yield_pct`、`yield_spread.us_yield_pct`、`yield_spread.spread_pct`、`yield_spread.spread_bp`、`yield_spread.base_spread_bp`、`yield_spread.spread_change_bp`、`macro[sid].value`、`macro[sid].prior_reference.value`）。

### D4-4：`policy_events` 受控 `event_type` 枚举与日期顺序规则

- **裁决**：
  1. **`ALLOWED_ECONOMIES`**：`("CN", "US", "GLOBAL")`（精确 3 项，区分大小写）。
  2. **`ALLOWED_EVENT_TYPES`**：`("policy_rate", "rrr", "fx_policy", "fiscal", "trade", "forward_guidance", "other")`（精确 7 项，固化常量并导出）。
  3. **`effective_date` 与 `announced_date` 顺序**：**允许 `effective_date < announced_date`**（追溯生效场景，如财政/税费/监管追溯条款），同时允许 `==`、`>` 与 `None`；但两者必须为纯 `datetime.date`（严格拒收 `datetime` 实例，错码 `POLICY_EVENT_DATE_INVALID`）。
  4. **去重规则**：清单内按 `event_id` 精确字符串查重，重复即抛 `PolicyEventsError("POLICY_EVENT_DUPLICATE_ID", ...)`，绝不静默覆盖或丢弃；`event_id` 禁止空串、纯空白及首尾空白。
  5. **排序键**：构建时固定按 `(event.announced_date, event.economy, event.event_id)` 升序固化为 `tuple[PolicyEvent, ...]`；离线加载时校验磁盘列表严格遵循该升序，乱序抛 `PolicyEventsError("POLICY_EVENTS_INVALID", ...)`。

---

## 4. 详细设计

### 4.1 `src/domains/rmb_fx/policy_events.py`

#### 依赖边界
仅使用 Python 标准库（`dataclasses`, `datetime`, `hashlib`, `json`, `os`, `re`, `shutil`, `uuid`, `pathlib`, `typing`）与 `src.domains.rmb_fx.contracts.Layer`。严禁导入 `report_snapshot`、`duckdb`、任何 Store 或 Canonical 发布模块。

#### 公开常量与异常（全部纳入 `__all__`）
- 契约常量：
  - `POLICY_EVENTS_OBJECT = "report.policy_events"`
  - `POLICY_EVENTS_SCHEMA_VERSION = "v1"`
  - `POLICY_EVENTS_FILENAME = "policy_events.json"`
  - `STAGING_PREFIX = ".staging-"`
  - `ALLOWED_ECONOMIES: tuple[str, ...] = ("CN", "US", "GLOBAL")`
  - `ALLOWED_EVENT_TYPES: tuple[str, ...] = ("policy_rate", "rrr", "fx_policy", "fiscal", "trade", "forward_guidance", "other")`
- 错码常量：
  - `CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"`
  - `CODE_POLICY_EVENTS_MONTH_INVALID = "POLICY_EVENTS_MONTH_INVALID"`
  - `CODE_POLICY_EVENT_FIELD_INVALID = "POLICY_EVENT_FIELD_INVALID"`
  - `CODE_POLICY_EVENT_ENUM_INVALID = "POLICY_EVENT_ENUM_INVALID"`
  - `CODE_POLICY_EVENT_DATE_INVALID = "POLICY_EVENT_DATE_INVALID"`
  - `CODE_POLICY_EVENT_DUPLICATE_ID = "POLICY_EVENT_DUPLICATE_ID"`
  - `CODE_POLICY_EVENTS_ALREADY_EXISTS = "POLICY_EVENTS_ALREADY_EXISTS"`
  - `CODE_POLICY_EVENTS_NOT_COMMITTED = "POLICY_EVENTS_NOT_COMMITTED"`
  - `CODE_SYMLINK_ESCAPE = "SYMLINK_ESCAPE"`
  - `CODE_POLICY_EVENTS_FILE_MISSING = "POLICY_EVENTS_FILE_MISSING"`
  - `CODE_POLICY_EVENTS_HASH_MISMATCH = "POLICY_EVENTS_HASH_MISMATCH"`
- 异常类：`PolicyEventsError(Exception)`（携带 `.code: str` 与 `.message: str`）。

#### 两个只读 `dataclass(frozen=True)` 及写入回执
1. `PolicyEvent`（7 字段，纯数据容器；类属性 `layer = Layer.REPORT`、`object_name = POLICY_EVENTS_OBJECT`）：
   - `event_id: str`
   - `economy: str`
   - `event_type: str`
   - `announced_date: date`
   - `effective_date: date | None`
   - `summary: str`
   - `raw_source: str`
   - 方法：`to_dict(self) -> dict[str, Any]`（日期转 ISO 字符串或 `None`）。
2. `PolicyEventsManifest`（5 字段；类属性 `layer = Layer.REPORT`、`object_name = POLICY_EVENTS_OBJECT`）：
   - `report_month: date`
   - `events: tuple[PolicyEvent, ...]`
   - `manifest_sha256: str`
   - `schema_version: str = POLICY_EVENTS_SCHEMA_VERSION`
   - `object_name: str = POLICY_EVENTS_OBJECT`
   - 方法：`to_dict(self) -> dict[str, Any]`（返回精确 5 键 `schema_version`, `object_name`, `report_month`, `events`, `manifest_sha256`）。
3. `WrittenPolicyEvents`（`dataclass(frozen=True)`）：
   - `manifest: PolicyEventsManifest`
   - `manifest_dir: Path`
   - `manifest_path: Path`
   - `manifest_sha256: str`

#### 确定性 JSON 规范化与哈希口径（不复用 `report_snapshot.canonical_json_bytes` 的原因）
- **独立局部实现 `_canonical_json_bytes(payload: Any) -> bytes`**：`json.dumps(..., sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")`。
- **不直接导入 `report_snapshot.canonical_json_bytes` 的原因**：
  1. `report_snapshot.py` 需导入 `policy_events.py` 的类型与解析校验器，反向导入会形成模块级循环依赖；
  2. `report_snapshot.canonical_json_bytes` 抛 `ViewError(SNAPSHOT_*)`，与本模块异常契约 `PolicyEventsError(POLICY_EVENTS_*)` 域隔离；
  3. 两者采用完全相同的 UTF-8 紧凑键排序 JSON 规范，字节流完全等价。
- **哈希原像（精确 4 键，不含墙钟、不含路径）**：
  ```python
  {
      "schema_version": schema_version,
      "object_name": object_name,
      "report_month": report_month.isoformat(),
      "events": [ev.to_dict() for ev in sorted_events],
  }
  ```
  `manifest_sha256 = hashlib.sha256(_canonical_json_bytes(preimage)).hexdigest()`（64 位小写 hex）。

#### 单条事件校验顺序（`validate_policy_event(event)`，固定 8 步）
1. `isinstance(event, PolicyEvent)` → 否抛 `POLICY_EVENT_FIELD_INVALID`；
2. `event_id`：必须为 `str`、非空非纯空白、且 `event_id == event_id.strip()` → 否抛 `POLICY_EVENT_FIELD_INVALID`；
3. `economy`：必须为 `str` 且 `in ALLOWED_ECONOMIES` → 否抛 `POLICY_EVENT_ENUM_INVALID`；
4. `event_type`：必须为 `str` 且 `in ALLOWED_EVENT_TYPES` → 否抛 `POLICY_EVENT_ENUM_INVALID`；
5. `announced_date`：`isinstance(v, date) and not isinstance(v, datetime)` → 否抛 `POLICY_EVENT_DATE_INVALID`；
6. `effective_date`：`v is None or (isinstance(v, date) and not isinstance(v, datetime))` → 否抛 `POLICY_EVENT_DATE_INVALID`（允许 `<`/`==`/`>` `announced_date`）；
7. `summary`：必须为 `str`、非空非纯空白、且 `summary == summary.strip()` → 否抛 `POLICY_EVENT_FIELD_INVALID`；
8. `raw_source`：必须为 `str`、非空非纯空白、且 `raw_source == raw_source.strip()` → 否抛 `POLICY_EVENT_FIELD_INVALID`。

#### 三道门禁与字典解析器
1. **`build_policy_events_manifest(report_month: date, events: Sequence[PolicyEvent]) -> PolicyEventsManifest`**：
   - 校验 `report_month` 为纯 `date`（拒 `datetime`）且 `report_month.day == 1`（否抛 `POLICY_EVENTS_MONTH_INVALID`）；
   - 校验 `events` 为非 `str`/`bytes` 的 `Sequence`（否抛 `POLICY_EVENTS_INVALID`）；
   - 逐条过 `validate_policy_event`，以 `seen_ids` 查重（重复抛 `POLICY_EVENT_DUPLICATE_ID`）；
   - 按 `(e.announced_date, e.economy, e.event_id)` 升序固化为 `tuple`，计算 `manifest_sha256` 并返回。
2. **`write_policy_events_manifest(manifest: PolicyEventsManifest, out_dir: str | Path, *, after_write: Callable[[Path], None] | None = None) -> WrittenPolicyEvents`**：
   - 校验 `isinstance(manifest, PolicyEventsManifest)` 并调用 `parse_policy_events_dict(manifest.to_dict())` 核验字段、排序与 `manifest_sha256` 自洽；
   - 目标路径：`final_dir = Path(out_dir) / POLICY_EVENTS_OBJECT / f"{manifest.report_month:%Y-%m}"`，文件 `final_dir / "policy_events.json"`；
   - 不可变检查：`final_dir.exists() or final_dir.is_symlink()` → 抛 `POLICY_EVENTS_ALREADY_EXISTS`；
   - 创建 `staging = final_dir.parent / f".staging-{uuid.uuid4().hex}"` → 写入规范化 JSON 字节 → 回读校验 `manifest_sha256`（不一致抛 `POLICY_EVENTS_HASH_MISMATCH`）→ 调用 `after_write(staging)`（若非 `None`）→ 二次存在性检查 → `os.replace(staging, final_dir)`；任一异常在 `except BaseException` 中 `shutil.rmtree(staging, ignore_errors=True)` 清理后重抛。
3. **`load_policy_events_manifest(manifest_dir_or_file: str | Path) -> PolicyEventsManifest`**（5 阶段）：
   - **阶段 1（staging 拒读）**：原始路径与 `resolve()` 后路径任一段以 `.staging-` 开头 → `POLICY_EVENTS_NOT_COMMITTED`；`resolve()` 循环失败 → `SYMLINK_ESCAPE`；
   - **阶段 2（符号链接外逃与存在性）**：入参本身 `is_symlink()` → `SYMLINK_ESCAPE`；路径不存在 → `POLICY_EVENTS_FILE_MISSING`；若为目录则定位 `raw / "policy_events.json"` 并校验非外逃符号链接（`target.parent != resolved_dir` → `SYMLINK_ESCAPE`）且为普通文件（否抛 `POLICY_EVENTS_FILE_MISSING`）；
   - **阶段 3–5（委托 `parse_policy_events_dict(raw_obj)`）**：
     - 顶层必须是精确 5 键 `dict`（缺/多余键 → `POLICY_EVENTS_INVALID`），核验 `schema_version == "v1"`、`object_name == "report.policy_events"`、`report_month` 为严格 `YYYY-MM-DD` 且 `day == 1`、`manifest_sha256` 匹配 `^[0-9a-f]{64}$`、`events` 为 `list`；
     - 逐条校验精确 7 键 `dict`、日期严格 `YYYY-MM-DD`（拒绝含 `T` 的 datetime 字符串）、过 `validate_policy_event`、查重 `event_id`（`POLICY_EVENT_DUPLICATE_ID`）、核验列表严格按 `(announced_date, economy, event_id)` 升序（乱序 → `POLICY_EVENTS_INVALID`）；
     - 重算 4 键哈希与记录 `manifest_sha256` 比对（不等 → `POLICY_EVENTS_HASH_MISMATCH`）。

---

### 4.2 与 `src/domains/rmb_fx/report_snapshot.py` 的绑定

- **最小改动清单**：
  1. 导入 `PolicyEventsError`, `PolicyEventsManifest`, `CODE_POLICY_EVENTS_HASH_MISMATCH`, `parse_policy_events_dict`（来自 `src.domains.rmb_fx.policy_events`）；
  2. 新增并导出 3 个错码常量（加入 `__all__`）：
     - `CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"`
     - `CODE_POLICY_EVENTS_MONTH_MISMATCH = "POLICY_EVENTS_MONTH_MISMATCH"`
     - `CODE_POLICY_EVENTS_HASH_MISMATCH = "POLICY_EVENTS_HASH_MISMATCH"`
  3. **`build_report_snapshot` 参数位置**：在 `macro_series: Sequence[str] = (),` 之后、`strict: bool = False,` 之前新增 keyword-only 参数：
     ```python
     policy_events: PolicyEventsManifest | None = None,
     ```
  4. **默认 `policy_events=None` 零变更保证**：`policy_events is None` 时，不执行任何政策事件分支，`sections` 保持精确 4 键（`fx`, `safe`, `yield_spread`, `macro`），`payload` 保持精确 16 键，`pointer.json` 保持精确 14 键，`summary` 保持精确 4 键，`payload_bytes` 与 `manifest_sha256` 与 D3 逐字节一致。
  5. **`flash` 跳过规则**：当 `report_kind == KIND_FLASH` 时，按固定 `v1` 分级门禁直接跳过 `policy_events`（不校验类型或月份、不阻断、不写入 `sections["policy_events"]`），行为与 `macro_series` 完全一致；且严禁引入 `"if not need_macro:"` 或 `"macro_list = ()"` 字符串以保持 D3-15 源码检查通过。
  6. **`official` 校验顺序（快速失败，不受 `strict` 影响）**：在 `_validate_specs(...)` 之后、四域采集之前：
     - Step 1：若 `not isinstance(policy_events, PolicyEventsManifest)` → 抛 `ViewError(CODE_POLICY_EVENTS_INVALID, ...)`；
     - Step 2：调用 `parse_policy_events_dict(policy_events.to_dict())` 校验完整字段、排序、去重与哈希自洽；捕获 `PolicyEventsError` 时若 `exc.code == CODE_POLICY_EVENTS_HASH_MISMATCH` 抛 `ViewError(CODE_POLICY_EVENTS_HASH_MISMATCH, exc.message)`，否则抛 `ViewError(CODE_POLICY_EVENTS_INVALID, exc.message)`；
     - Step 3：校验 `validated.report_month == curr_start` → 不符抛 `ViewError(CODE_POLICY_EVENTS_MONTH_MISMATCH, ...)`；
     - 构造 `sections` 时写入 `sections["policy_events"] = validated.to_dict()`；`summary` 与 `input_batches` 保持不变。
  7. **`load_report_snapshot()` 校核内嵌 `policy_events`**：在阶段 6 校验完基础载荷后：
     - 若 `pointer["report_kind"] == KIND_FLASH` 且 `"policy_events" in (payload.get("sections") or {})` → 抛 `ViewError(CODE_SNAPSHOT_INVALID, "flash 快照不得包含 sections.policy_events")`；
     - 若 `pointer["report_kind"] == KIND_OFFICIAL` 且 `"policy_events" in (payload.get("sections") or {})`：
       - 调 `parse_policy_events_dict(payload["sections"]["policy_events"])`（映射 `POLICY_EVENTS_HASH_MISMATCH` / `POLICY_EVENTS_INVALID`）；
       - 校验 `parsed.report_month == snapshot_ptr.report_month`（不符抛 `ViewError(CODE_POLICY_EVENTS_MONTH_MISMATCH, ...)`）。
  8. **`correction_notice` 处理**：`build_correction_notice()` 签名与 15 键载荷结构零改动，`CORRECTION_AFFECTED_SECTIONS` 保持原 5 元组不变；原冻结 `official` 快照无论是否内嵌 `policy_events`，追加更正通告均不修改原快照一个字节。

---

### 4.3 `src/domains/rmb_fx/renderer.py`

#### 公开符号清单（`__all__`）
- 常量：`RENDER_OBJECT`（`"report.render"`）、`RENDER_SCHEMA_VERSION`（`"v1"`）、`REPORT_MD_NAME`（`"report.md"`）、`CHECKLIST_NAME`（`"checklist.json"`）、`RENDER_MANIFEST_NAME`（`"render_manifest.json"`）、`STAGING_PREFIX`（`".staging-"`）、`SAFE_NON_ESTIMATION_DISCLAIMER`、`OFFLINE_DRAFT_DISCLAIMER`、`CORRECTION_IMMUTABLE_DISCLAIMER`、`YIELD_NO_STITCH_DISCLAIMER`；
- 错码常量（13 项）：
  - `CODE_RENDER_INVALID_INPUT = "RENDER_INVALID_INPUT"`
  - `CODE_RENDER_BLOCKED_SNAPSHOT = "RENDER_BLOCKED_SNAPSHOT"`
  - `CODE_RENDER_SNAPSHOT_LOAD_FAILED = "RENDER_SNAPSHOT_LOAD_FAILED"`
  - `CODE_POLICY_EVENTS_INVALID = "POLICY_EVENTS_INVALID"`
  - `CODE_POLICY_EVENTS_MONTH_MISMATCH = "POLICY_EVENTS_MONTH_MISMATCH"`
  - `CODE_POLICY_EVENTS_MISMATCH = "POLICY_EVENTS_MISMATCH"`
  - `CODE_RENDER_ALREADY_EXISTS = "RENDER_ALREADY_EXISTS"`
  - `CODE_RENDER_NOT_COMMITTED = "RENDER_NOT_COMMITTED"`
  - `CODE_SYMLINK_ESCAPE = "SYMLINK_ESCAPE"`
  - `CODE_RENDER_FILE_MISSING = "RENDER_FILE_MISSING"`
  - `CODE_RENDER_MANIFEST_INVALID = "RENDER_MANIFEST_INVALID"`
  - `CODE_RENDER_HASH_MISMATCH = "RENDER_HASH_MISMATCH"`
  - `CODE_RENDER_SNAPSHOT_MISMATCH = "RENDER_SNAPSHOT_MISMATCH"`
- 异常类：`RenderError(Exception)`（`.code: str`、`.message: str`）；
- 数据类（均 `@dataclass(frozen=True)`）：
  - `RenderedReport(schema_version, object_name, report_month, report_kind, report_version, as_of, snapshot_generated_at, rules_version, snapshot_manifest_sha256, policy_events_sha256, markdown, markdown_bytes, markdown_sha256, checklist, checklist_bytes, checklist_sha256, render_sha256)`
  - `WrittenRenderedReport(rendered, render_dir, report_md_path, checklist_path, render_manifest_path, render_sha256)`
  - `VerifiedRenderedReport(render_dir, report_kind, report_month, report_version, snapshot_manifest_sha256, markdown_sha256, checklist_sha256, render_sha256, render_manifest, checklist)`
- 函数：
  - `render_report(snapshot_or_dir: LoadedSnapshot | str | Path, *, policy_events: PolicyEventsManifest | str | Path | None = None, target_snapshot_dir: str | Path | None = None) -> RenderedReport`
  - `write_rendered_report(rendered: RenderedReport, out_dir: str | Path, *, after_write: Callable[[Path], None] | None = None) -> WrittenRenderedReport`
  - `verify_rendered_report(render_dir: str | Path, *, snapshot_dir: str | Path | None = None, target_snapshot_dir: str | Path | None = None) -> VerifiedRenderedReport`

#### 入口类型拒绝与前置校验顺序（`render_report`）
1. **入参白名单类型检查**：仅允许 `isinstance(snapshot_or_dir, (LoadedSnapshot, str, Path))`；凡传入 `FxStore` / `SafeStore` / `YieldSpreadStore` / `ViewStore` / `MonthlyReport` / `BuiltSnapshot` / `ReportSnapshot` / `dict` / 其他对象，立即抛 `RenderError(CODE_RENDER_INVALID_INPUT, ...)`（模块本身零导入任何 Store 与 `duckdb`）；
2. **目录加载**：若为 `str | Path`，仅调用 `load_report_snapshot(snapshot_or_dir, target_snapshot_dir=target_snapshot_dir)`，将 `ViewError` 包装为 `RenderError(CODE_RENDER_SNAPSHOT_LOAD_FAILED, f"{exc.code}: {exc.message}")`；
3. **就绪门禁**：若 `loaded.snapshot_status != STATUS_READY` 或 `loaded.ready_for_render is not True` 或 `loaded.summary is None` 或 `not isinstance(loaded.summary, dict)`，立即抛 `RenderError(CODE_RENDER_BLOCKED_SNAPSHOT, ...)`；
4. **档位检查**：`loaded.snapshot.report_kind` 必须属于 `("flash", "official", "correction_notice")`，否抛 `RenderError(CODE_RENDER_INVALID_INPUT, ...)`；
5. **政策事件核验（仅 `official`）**：
   - 解析内嵌 `sections.get("policy_events")`（若存在）；
   - 若外传 `policy_events is not None`：仅接受 `PolicyEventsManifest | str | Path`（否抛 `CODE_POLICY_EVENTS_INVALID`），加载/校验自洽（异常转 `CODE_POLICY_EVENTS_INVALID`），核对 `external.report_month == loaded.snapshot.report_month`（不符抛 `CODE_POLICY_EVENTS_MONTH_MISMATCH`）；
   - 若内嵌与外传同时存在：核对 `embedded.manifest_sha256 == external.manifest_sha256`，不等抛 `RenderError(CODE_POLICY_EVENTS_MISMATCH, ...)`；
   - 均不存在时 `effective_policy_events = None`，不阻断 `official` 渲染。
   - `flash` 与 `correction_notice` 跳过政策事件，`effective_policy_events = None`。

#### 三档渲染章节结构与逐字段数据来源映射

| 档位 | 章节 | 精确字段来源（均取自 `LoadedSnapshot`） |
|---|---|---|
| `flash` | 头部元信息 | `snapshot.report_month[:7]`、`payload["base_month"][:7]`、`snapshot.report_kind`、`snapshot.report_version`、`snapshot.as_of`、`snapshot.rules_version`、`snapshot.manifest_sha256`（不含 `generated_at`） |
| `flash` | 一、汇率结果（表 1A 双边 + 表 1B 指数） | 行序 `sections["fx"]["series_ids"]`；`base_value` 取 `sections["fx"]["items"][sid]["base_value"]`；`level`/`quote_direction`/`time_basis`/`rmb_appreciation_pct`/`rmb_appreciation_formula`/`self_mom_pct`/`official_mom_pct`/`mom_reconciliation_diff_pp` 取 `summary["fx"][sid]` |
| `flash` | 二、溯源披露 | `sections["fx"]["provenance"]["verifiable_source"]` 与 `sections["fx"]["provenance"]["synthetic_fixture"]` 分开渲染；后者非空时首行加合成夹具警示 |
| `flash` | 三、合规声明与核对清单 | `snapshot.manifest_sha256`、`advisories`、`snapshot.inputs`、固定声明 `OFFLINE_DRAFT_DISCLAIMER` |
| `official` | 头部元信息 | 同 `flash`，增列 `policy_events_sha256`（无则填 `无`） |
| `official` | 一、汇率结果 | 同 `flash` |
| `official` | 二、跨境资金流（SAFE 涉外收付款） | 筛选 `sections["safe"]["metrics"]` 中 `spec["object_name"] == "safe.crossborder_monthly"`，按 `(spec["scope"] != "customer", spec["key"])` 排序；收入/支出取 `monthly_net["income_or_settlement_mn"]` / `["expenditure_or_sale_mn"]`，净额/上期净额/变动取 `summary["safe"][key]["net_mn"]` / `["base_net_mn"]` / `["net_change_mn"]` |
| `official` | 三、实际换汇（SAFE 结售汇） | 筛选 `spec["object_name"] == "safe.fx_conversion_monthly"`：3.1 子节仅放 `spec["scope"] == "customer"`（主体），3.2 子节放 `spec["scope"] != "customer"`（`all`/`bank_self` 对照），字段来源同上；节末必含固定声明 `SAFE_NON_ESTIMATION_DISCLAIMER` |
| `official` | 四、4.1 中美 10Y 利差 | `sections["yield_spread"]["status"]`、`monthly_spread["spread_status"]`、`spread_change["change_status"]`、`summary["yield_spread"]`（`common_observation_date`/`cn_yield_pct`/`us_yield_pct`/`spread_bp`/`base_common_observation_date`/`base_spread_bp`/`spread_change_bp`）及 `advisories`（`section == "yield_spread"`）；非全 `ok` 时逐码披露原因并附 `YIELD_NO_STITCH_DISCLAIMER` |
| `official` | 四、4.2 宏观基本面指标 | 行序 `sections["macro"]["series_ids"]`；取 `summary["macro"][sid]` 的 `display_status`、`value`、`release_id`、`available_at`、`prior_reference`（`period_month`, `value`, `release_id`, `label`），按 `reported`/`pending_release`/`withdrawn`/`suppressed` 四态精确渲染 |
| `official` | 四、4.3 政策事件清单 | 取已核验的 `effective_policy_events`（按 `(announced_date, economy, event_id)` 升序）；逐条输出 7 列，无事件或未绑定时显式注明 0 条 |
| `official` | 五、合规声明与核对清单 | 5.1 `advisories`、5.2 FX `provenance`（双栏）、5.3 `snapshot.inputs`、5.4 `snapshot.manifest_sha256` + `policy_events_sha256` + `OFFLINE_DRAFT_DISCLAIMER` |
| `correction_notice` | 顶部不可变声明 + 一、通告元信息 + 二、受影响目标与更正内容 + 三、合规声明 | 顶部固定 `CORRECTION_IMMUTABLE_DISCLAIMER`；元信息取 `snapshot.*`（不含 `generated_at`）；主体取 `payload["correction"]` 全部 7 键；严禁渲染 1–4 节数据表 |

#### Markdown 真实示例输出片段

**示例 A：`flash` 渲染片段（2026-10）**

```markdown
# 人民币汇率月度速览（2026-10）

- 报告月份：2026-10（基期：2026-09）
- 报告档位：flash（v1）
- 截止时刻 (as_of)：2026-11-16T18:00:00+08:00
- 规则版本：rules-v1
- 快照哈希 (snapshot_manifest_sha256)：`<64-hex>`

## 一、汇率结果

### 1.1 双边汇率（主口径：人民币升贬值幅度）

| 序列 | 报价方向 | 取价口径 | 基期点位 | 当期点位 | 人民币升贬值 | 方向 | 升贬公式 | 原始报价变动率 |
|---|---|---|---|---|---|---|---|---|
| fx.usd_cny | cny_per_usd | 16:30 CST closing | 7.0500 | 7.1200 | -0.98% | 贬值 | base / current - 1 | +0.99% |
| fx.usd_cnh | cny_per_usd | 17:00 HKT closing | 7.0600 | 7.1350 | -1.05% | 贬值 | base / current - 1 | +1.06% |

### 1.2 人民币汇率指数（主口径：官方公告环比）

| 序列 | 基期点位 | 月末点位 | 官方公告环比（主口径） | 点位重算环比 | 勾稽差值 (pp) | 说明 |
|---|---|---|---|---|---|---|
| cfets.rmb_index | 103.20 | 103.77 | +0.55% | +0.55% | +0.0023 pp | 篮子指数主口径取官方公告环比，不标双边人民币升幅，勾稽差值留痕不阻断 |
```

**示例 B：`official` 二、三、四节核心渲染片段（2026-10）**

```markdown
## 二、跨境资金流（SAFE 涉外收付款）

| 指标键 | 项目 | 口径 | 币种 | 收入 | 支出 | 当期净收款 | 上期净收款 | 较上期金额变动 |
|---|---|---|---|---|---|---|---|---|
| crossborder_customer_cny | total | customer | CNY | 51,330.00 亿元 (5,133,000.00 mn) | 46,160.00 亿元 (4,616,000.00 mn) | +5,170.00 亿元 (+517,000.00 mn) | +3,160.00 亿元 (+316,000.00 mn) | +2,010.00 亿元 (+201,000.00 mn) |

## 三、实际换汇（SAFE 结售汇）

### 3.1 银行代客结售汇（主体，scope="customer"）

| 指标键 | 项目 | 口径 | 币种 | 结汇 | 售汇 | 当期净结汇 | 上期净结汇 | 较上期金额变动 |
|---|---|---|---|---|---|---|---|---|
| fx_conversion_customer_cny | total | customer | CNY | 14,500.00 亿元 (1,450,000.00 mn) | 11,500.00 亿元 (1,150,000.00 mn) | +3,000.00 亿元 (+300,000.00 mn) | -500.00 亿元 (-50,000.00 mn) | +3,500.00 亿元 (+350,000.00 mn) |

### 3.2 全口径与银行自身结售汇（对照，不得替代代客口径）

| 指标键 | 项目 | 口径 | 币种 | 结汇 | 售汇 | 当期净结汇 | 上期净结汇 | 较上期金额变动 |
|---|---|---|---|---|---|---|---|---|
| fx_conversion_all_cny | total | all | CNY | 18,162.00 亿元 (1,816,200.00 mn) | 14,465.00 亿元 (1,446,500.00 mn) | +3,697.00 亿元 (+369,700.00 mn) | -1,000.00 亿元 (-100,000.00 mn) | +4,697.00 亿元 (+469,700.00 mn) |

> 合规声明：涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。

## 四、宏观基本面与中美 10Y 利差

### 4.2 宏观基本面指标

| 序列 | 展示状态 | 当期值 | 发布版本 (release_id) | 可见时刻 (available_at) | 上期参考 / 披露说明 |
|---|---|---|---|---|---|
| cn_cpi_yoy | 已公布 (reported) | 0.40 | macro-oct | 2026-11-10T09:30:00+08:00 | — |
| cn_tsf_stock_yoy | **待公布** (pending_release) | — | — | — | 上期参考（2026-09）：8.00（非本月值，不参与当月归因；release=macro-sep） |
```

---

### 4.4 确定性与 `render_sha256` 计算口径

1. **不含墙钟**：`renderer.py` 禁止调用 `datetime.now()` / `time.time()`；`report.md` 仅输出冻结的 `as_of`，`checklist.json` 与 `render_manifest.json` 仅保留冻结指针的 `snapshot_generated_at`。
2. **排序与编码确定性**：
   - 行序确定：FX 按 `series_ids`；SAFE 按 `(scope != "customer", scope, key)`；宏观按 `series_ids`；政策事件按 `(announced_date, economy, event_id)`；`inputs`/`advisories`/`provenance` 沿用快照有序列表；
   - 文本统一 LF（`\n`）换行、UTF-8 无 BOM 编码；
   - 浮点先做 `-0.0 → 0.0` 归零，Markdown 格式化后再次消负零，`checklist.json` 经 `report_snapshot.canonical_json_bytes` 序列化（`sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False`）。
3. **`render_sha256` 精确计算口径**：
   - 对精确 12 键的核心清单字典 `render_manifest_core`（`schema_version`, `object_name`, `report_month`, `report_kind`, `report_version`, `as_of`, `snapshot_generated_at`, `rules_version`, `snapshot_manifest_sha256`, `policy_events_sha256`, `markdown_sha256`, `checklist_sha256`）计算：
     ```python
     render_sha256 = hashlib.sha256(canonical_json_bytes(render_manifest_core)).hexdigest()
     ```
   - `render_manifest.json` 的磁盘字节为 `canonical_json_bytes({**render_manifest_core, "render_sha256": render_sha256})`。

---

### 4.5 落盘与离线防篡改校验

- **目录结构**：`out_dir / "report.render" / {report_kind} / {YYYY-MM} / v{report_version}/`
- **三文件**：
  1. `report.md`（`rendered.markdown_bytes`）
  2. `checklist.json`（`rendered.checklist_bytes`）
  3. `render_manifest.json`（13 键规范化 JSON）
- **原子落盘（`write_rendered_report`）**：
  - 校验入参为 `RenderedReport`（否抛 `RENDER_INVALID_INPUT`）且内部三哈希自洽（否抛 `RENDER_HASH_MISMATCH`）；
  - 目标目录存在或为符号链接 → 抛 `RenderError(CODE_RENDER_ALREADY_EXISTS)`；
  - 创建同父目录暂存 `.staging-{uuid.uuid4().hex}` → 写三文件 → 逐文件回读重算并校验 `markdown_sha256` / `checklist_sha256` / `render_sha256` → 调用 `after_write(staging)`（如提供）→ 二次存在性检查 → `os.replace(staging, final_dir)`；任一异常清除 `.staging-*` 后重抛。
- **离线校验（`verify_rendered_report(render_dir, *, snapshot_dir=None, target_snapshot_dir=None)`）7 阶段顺序**：
  1. staging 拒读：原始或 `resolve()` 后路径任一段以 `.staging-` 开头 → `RENDER_NOT_COMMITTED`；`resolve()` 失败 → `SYMLINK_ESCAPE`；
  2. 符号链接外逃与存在性：目录本身为符号链接 → `SYMLINK_ESCAPE`；目录不存在 → `RENDER_FILE_MISSING`；三文件任一为指向目录外符号链接 → `SYMLINK_ESCAPE`；任一缺失或非普通文件 → `RENDER_FILE_MISSING`；
  3. `render_manifest.json` 结构与类型校验：精确 13 键齐备、枚举/日期/时区/`as_of <= snapshot_generated_at`/4 组 64-hex 合法 → 任一不符抛 `RENDER_MANIFEST_INVALID`；
  4. 三重哈希校验：分别重算 `report.md`、`checklist.json` 及 12 键 `render_sha256` → 任一不等抛 `RENDER_HASH_MISMATCH`；
  5. `checklist.json` 一致性校验：核对 `report_month`、`report_kind`、`report_version`、`as_of`、`snapshot_generated_at`、`rules_version`、`snapshot_manifest_sha256`、`markdown_sha256` 与 `render_manifest.json` 一致 → 不符抛 `RENDER_MANIFEST_INVALID`；
  6. 源快照联检（当 `snapshot_dir is not None`）：调用 `load_report_snapshot(snapshot_dir, target_snapshot_dir=target_snapshot_dir)`（`ViewError` 转 `RENDER_SNAPSHOT_LOAD_FAILED`），核对 `manifest_sha256` 与 5 项快照身份字段全等 → 不符抛 `RENDER_SNAPSHOT_MISMATCH`；
  7. 返回 `VerifiedRenderedReport`。

---

### 4.6 兼容性影响清单

- **既有 34 条 `tests/test_rmb_fx_report_snapshot.py` 用例零改动核查**：
  - `RS-01` ~ `RS-12`（12 条）：均未传 `policy_events`（走默认 `None`），`sections` 4 键与 `payload_bytes`/`manifest_sha256` 零变化；`RS-01` 对 `__all__` 做子集断言，追加 3 个错码零影响；
  - `D1`（3 条）：默认 `policy_events=None`，`payload_bytes` 与 `summary["fx"]` 零变化；
  - `D2`（15 条）：`test_d2_snapshot_top_level_keys_and_all_new_exports` 断言 `flash`/`official` 顶层 16 键、`correction_notice` 顶层 15 键及 24 个 D2 导出存在，D4 不改顶层键数且仅追加导出，零影响；`flash` 跳过 `policy_events` 与 D2 分级门禁完全一致；
  - `D3`（4 条）：`test_d3_s2_redundant_need_macro_dead_code_removed` 仅断言 `build_report_snapshot` 源码不含 `"if not need_macro:"` 与 `"macro_list = ()"`，D4 不引入相关死代码，零影响。
- **`snapshot.json` 顶层 16 键（`flash`/`official`）、15 键（`correction_notice`）与 `pointer.json` 14 键**：全部保持不变。
- **既有 267 条 `rmb_fx` 与 292 条仓库全量测试**：**100% 零改动直接通过**。

---

## 5. 实现步骤

执行方按以下严格顺序推进，每步均设验证点与回滚点：

1. **步骤 1（工作区与基线核对）**
   - 动作：确认处于 `feat/rmb-fx-offline-renderer` 分支、工作区干净、包含本 `plan.md`、未挂载任何生产数据目录。
   - 验证点：`git status --short` 为空；`git log -n 2 --oneline` 含 `d354475` 祖先与 `plan.md`。
   - 回滚点：无改动，无需回滚。
2. **步骤 2（先编写 20 条新增 `test_d4_*` 测试用例，不改 `src/` 也不改既有测试）**
   - 动作：
     - 新增 `tests/test_rmb_fx_policy_events.py`（`D4-01` ~ `D4-06`，6 条，函数体内延迟导入 `policy_events`）；
     - 在 `tests/test_rmb_fx_report_snapshot.py` 末尾追加 `D4-07` ~ `D4-10`（4 条，复用 `_mod()` 且函数体内延迟导入 `policy_events`，禁止修改既有 34 条与既有夹具）；
     - 新增 `tests/test_rmb_fx_renderer.py`（`D4-11` ~ `D4-20`，10 条，函数体内延迟导入 `policy_events` 与 `renderer`）。
   - 验证点：`pytest --collect-only -q -k test_d4_` 精确收集 20 条用例且 0 collection error。
   - 回滚点：删除两新测试文件并 `git checkout -- tests/test_rmb_fx_report_snapshot.py`。
3. **步骤 3（执行负向对照并留存原始证据）**
   - 动作：在 `src/` 零修改状态下执行第 7 节容器负向对照命令。
   - 验证点：精确产出 **`20 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**；留存完整输出供 `report.md` 引用。
   - 回滚点：无新增改动。
4. **步骤 4（实现 `src/domains/rmb_fx/policy_events.py`）**
   - 动作：按 §4.1 实现常量、`PolicyEventsError`、`PolicyEvent`、`PolicyEventsManifest`、`WrittenPolicyEvents`、`validate_policy_event`、`parse_policy_events_dict`、`build_policy_events_manifest`、`write_policy_events_manifest`、`load_policy_events_manifest` 及 `__all__`。
   - 验证点：离线隔离运行 `pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py` → **`6 passed`**。
   - 回滚点：删除 `src/domains/rmb_fx/policy_events.py`。
5. **步骤 5（最小改动 `src/domains/rmb_fx/report_snapshot.py`）**
   - 动作：按 §4.2 新增 `policy_events` 可选参数、3 个错码常量导出、`official` 校验与内嵌、`flash` 跳过、`load_report_snapshot` 内嵌校核。
   - 验证点：离线隔离运行 `pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py` → **`38 passed`**（34 既有 + 4 新增）。
   - 回滚点：`git checkout -- src/domains/rmb_fx/report_snapshot.py`。
6. **步骤 6（实现 `src/domains/rmb_fx/renderer.py`）**
   - 动作：按 §4.3–§4.5 实现三档渲染、未舍入 `checklist.json`、确定性格式化与消负零、`render_sha256`、原子落盘 `write_rendered_report`、7 阶段离线校验 `verify_rendered_report` 及全部公开符号；自检 `renderer.py` 零导入 Store 与 `duckdb`、零墙钟调用。
   - 验证点：离线隔离运行 `pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py` → **`10 passed`**。
   - 回滚点：删除 `src/domains/rmb_fx/renderer.py`。
7. **步骤 7（执行六组离线隔离验证与范围审计）**
   - 动作：按第 8 节记录 40 位 `local_sha`、镜像 Python/`duckdb`/`pytest` 版本并依次执行六组 pytest；核对 `git diff --name-only d354475..HEAD` 严格落在允许路径内。
   - 验证点：六组测试全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`，计数精确匹配第 6.1 节；禁止路径零 diff。
   - 回滚点：按单文件回退对应改动或整体重置分支。
8. **步骤 8（撰写 `report.md` 与脱敏自检）**
   - 动作：产出 `.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/report.md`，严格沿用 `AC-1` ~ `AC-12` 原始编号，附实现 SHA、负向对照原始输出、依赖版本与六组测试原始输出；脱敏检查零私网 IP、零私有绝对路径、零个人邮箱、零凭据。
   - 验证点：文档完整脱敏，提交并推 PR 获取云端 CI 绿灯。

---

## 6. 测试矩阵

### 6.1 新增用例分配与六组期望计数（严格自洽）

本轮新增 **`N = 20`** 条纯合成离线用例：
- `tests/test_rmb_fx_policy_events.py`：新增 **`6`** 条（`D4-01` ~ `D4-06`）
- `tests/test_rmb_fx_report_snapshot.py`：追加 **`4`** 条（`D4-07` ~ `D4-10`，既有 34 条零改动）
- `tests/test_rmb_fx_renderer.py`：新增 **`10`** 条（`D4-11` ~ `D4-20`）
- 自洽核验：`6 + 4 + 10 = 20`；`267 + 20 = 287`；`292 + 20 = 312`；非 `rmb_fx` 差值恒为 `312 - 287 = 25`。

| 验证组 | 覆盖测试集 | 基线数 | 新增数 | 期望通过数 | 退出码 |
|---|---|---:|---:|---:|---:|
| 第 1 组 | `tests/test_rmb_fx_policy_events.py` | 0 | `+6` | **6 passed** | `0` |
| 第 2 组 | `tests/test_rmb_fx_renderer.py` | 0 | `+10` | **10 passed** | `0` |
| 第 3 组 | `tests/test_rmb_fx_report_snapshot.py` | 34 | `+4` | **38 passed** | `0` |
| 第 4 组 | 既有定向回归（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | `+0` | **71 passed** | `0` |
| 第 5 组 | `tests/test_rmb_fx_*.py`（`rmb_fx` 全量） | 267 | `+20` | **287 passed** | `0` |
| 第 6 组 | `tests/`（仓库全量） | 292 | `+20` | **312 passed** | `0` |
| 负向对照 | `tests/test_rmb_fx_{policy_events,report_snapshot,renderer}.py -k test_d4_`（未改 `src/`） | — | `20` | **20 failed**（`0 passed`, `0 skipped`, `0 errors`） | `1` |

### 6.2 逐条用例清单（`D4-01` ~ `D4-20`）

| 编号 | 文件与函数名 | 夹具要点 | 断言要点 | 对应 AC |
|---|---|---|---|---|
| `D4-01` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_build_sorting_dedup_and_retroactive_effective_date` | 构造乱序 CN/US/GLOBAL 事件（含追溯生效 `effective_date < announced_date` 与 `effective_date=None`）及空事件列表 | 构建按 `(announced_date, economy, event_id)` 升序；重复构建 `manifest_sha256` 逐字节相等且不含墙钟；空清单有效；`layer is Layer.REPORT`；全部常量/类型在 `__all__` 中 | `AC-3` |
| `D4-02` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_rejects_invalid_enums_dates_blank_fields_and_duplicate_id` | 逐项注入非法 `economy`/`event_type`、`datetime` 充当日期、非月初 `report_month`、空/空白/含首尾空格的 `event_id`/`summary`/`raw_source`、重复 `event_id` | 分别精确抛 `PolicyEventsError`：`POLICY_EVENT_ENUM_INVALID`、`POLICY_EVENT_DATE_INVALID`、`POLICY_EVENTS_MONTH_INVALID`、`POLICY_EVENT_FIELD_INVALID`、`POLICY_EVENT_DUPLICATE_ID` | `AC-3` |
| `D4-03` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_atomic_write_no_overwrite_and_staging_cleanup` | 原子写入 `tmp_path`；同月二次写入；通过 `after_write` 注入异常 | 路径为 `out/report.policy_events/2026-10/policy_events.json` 且无 `.staging-*`；二次写入抛 `POLICY_EVENTS_ALREADY_EXISTS` 且原字节未变；注入失败后 `.staging-*` 与目标目录均不存在 | `AC-3` |
| `D4-04` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_load_offline_replay_and_rejects_staging_symlink_tamper` | 正常目录与文件路径回读；复制至 `.staging-x`；目录/文件符号链接外逃；删文件；篡改摘要文本；打乱 `events` 顺序 | 正常双入口回放与原对象全等；其余分别精确抛 `POLICY_EVENTS_NOT_COMMITTED`、`SYMLINK_ESCAPE`、`POLICY_EVENTS_FILE_MISSING`、`POLICY_EVENTS_HASH_MISMATCH`、`POLICY_EVENTS_INVALID` | `AC-3` |
| `D4-05` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_layer_isolation_rejected_by_canonical_publish_and_views` | 将 `PolicyEvent` / `PolicyEventsManifest` 传入 `publish_batch` 与 `publish_parquet_batch`（声明 `report.policy_events` 或伪装 `macro.observation`） | 均被 Canonical 发布门禁拒绝（`UNSUPPORTED_OBJECT` / `OBJECT_MISMATCH`），证明报告层人工清单绝不进入 `macro.observation` 或任何 Canonical 表 | `AC-3` |
| `D4-06` | `tests/test_rmb_fx_policy_events.py` :: `test_d4_policy_events_all_seven_event_types_and_three_economies_round_trip` | 构造覆盖全部 7 种 `ALLOWED_EVENT_TYPES` 与 3 种 `ALLOWED_ECONOMIES` 的清单并写盘回放 | 构建、落盘、离线加载全等且 `manifest_sha256` 稳定一致 | `AC-3` |
| `D4-07` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d4_snapshot_policy_events_default_none_zero_diff_and_official_embedding` | 复用 `world` 夹具分别以 `policy_events=None` 与合法 2026-10 清单构建 `official` 并落盘回放 | `None` 时 `payload` 16 键、`sections` 4 键；绑定时 `payload` 仍 16 键、`pointer` 仍 14 键、`sections["policy_events"]` 含清单与 `manifest_sha256`、快照哈希变化并锁定事件版本、离线回放一致 | `AC-4` |
| `D4-08` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d4_snapshot_policy_events_type_month_mismatch_and_flash_skip` | `official` 传入裸 `dict` 与 `2026-09` 清单；`flash` 传入合法与跨月清单 | `official` 分别抛 `ViewError("POLICY_EVENTS_INVALID")` 与 `ViewError("POLICY_EVENTS_MONTH_MISMATCH")`；`flash` 均跳过返回 `ready` 且 `sections` 不含 `"policy_events"` | `AC-4` |
| `D4-09` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d4_snapshot_load_verifies_embedded_policy_events_hash_and_rejects_flash_injection` | (a) 修改内嵌 `summary` 并重签 `pointer.json`；(b) 修改内嵌 `report_month` 并重算内嵌与外层哈希；(c) 向 `flash` 注入 `sections["policy_events"]` 并重签 `pointer.json` | `load_report_snapshot` 分别精确抛 `POLICY_EVENTS_HASH_MISMATCH`、`POLICY_EVENTS_MONTH_MISMATCH`、`SNAPSHOT_INVALID` | `AC-4` |
| `D4-10` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d4_snapshot_policy_events_exports_and_correction_notice_unaffected` | 核对 `report_snapshot.__all__`；对含 `policy_events` 的 `official v1` 生成 `correction_notice v1` | 3 个新错码全部导出且既有导出零缺失；`correction_notice` 保持 15 键、不含 `sections`、原 `official` 快照字节零变化 | `AC-4` |
| `D4-11` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_rejects_stores_invalid_inputs_and_blocked_snapshots` | 传入 4 类 Store、`MonthlyReport`、`BuiltSnapshot`、`dict`；传入 `blocked` 快照（内存对象及 `allow_blocked=True` 落盘目录）；静态检查 `renderer.py` 源码 | 非法入参抛 `RenderError("RENDER_INVALID_INPUT")`；阻断快照抛 `RenderError("RENDER_BLOCKED_SNAPSHOT")`；源码零导入 Store 与 `duckdb`、零 `datetime.now` | `AC-5` |
| `D4-12` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_flash_markdown_checklist_fx_direction_cfets_and_provenance` | 构造含升值/贬值/平盘双边汇率（覆盖 `-0.0`）+ CFETS + 双栏溯源的 `flash v1` 快照 | Markdown 含 `as_of` 不含 `generated_at`、双边主列 `rmb_appreciation_pct` 与升/贬/平盘及公式、CFETS 主列 `official_mom_pct` 与 `mom_reconciliation_diff_pp`、无 `-0.00%`、双栏溯源显式分列；`checklist` 含 `snapshot_generated_at` 与未舍入浮点 | `AC-6` |
| `D4-13` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_official_safe_isolation_disclaimer_and_dual_units` | 构造 `official v1` 含代客结售汇、全口径结售汇、代客涉外收付款及跨零净额变动 | 正文 3.1 代客与 3.2 全口径严格分节；亿元与 `mn` 双单位展示一致；逐字含合规声明「涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金」；`checklist` 保留原始未舍入分项与净额 | `AC-6` |
| `D4-14` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_official_yield_advisories_and_macro_display_states` | 分别构造利差 6 类异常/缺省场景（`CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`YIELD_STORE_OMITTED`）及宏观 4 态（`reported`、`pending_release` 有/无 `prior_reference`、`withdrawn`、`suppressed`） | 利差准确区分各原因码并声明「不跨日拼值、不借旧值」（基期缺失仍展示当期值）；宏观 4 态标签准确、`pending_release` 附带上期参考标「非本月值 / 不参与当月归因」、撤回不复活、屏蔽不补零 | `AC-6` |
| `D4-15` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_policy_events_embedded_external_match_mismatch_and_absent` | 构造 `official` 五组子场景：仅内嵌、仅外传（对象/文件）、内嵌+同哈希外传、内嵌+异哈希外传、无清单；另测外传跨月与非法类型 | 前三组正常渲染政策事件表；异哈希抛 `POLICY_EVENTS_MISMATCH`、跨月抛 `POLICY_EVENTS_MONTH_MISMATCH`、非法类型抛 `POLICY_EVENTS_INVALID`；无清单不阻断并注明 0 条 | `AC-5`, `AC-6` |
| `D4-16` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_correction_notice_renders_target_without_pseudo_full_tables` | 基于冻结 `official v1` 构建并落盘 `correction_notice v1` 后渲染 | 正文含目标 4 项标识、`reason_code`、`reason_detail`、`affected_sections` 及「独立不可变通告，未原地修改原冻结快照，不构成新的完整月报」；不含「汇率结果」「跨境资金流」「实际换汇」「宏观基本面」 | `AC-6` |
| `D4-17` | `tests/test_rmb_fx_renderer.py` :: `test_d4_renderer_atomic_write_immutability_staging_cleanup_and_verify_tamper` | 原子写盘、同版本重写、`after_write` 注入失败；分别构造 `.staging-*`、符号链接外逃、缺文件、篡改 `report.md`/`checklist.json`/`render_manifest.json`、联检被篡改或异版本 `snapshot_dir` | 正常写盘三文件完整无 `.staging-*`；覆盖抛 `RENDER_ALREADY_EXISTS`；注入异常清理暂存；`verify_rendered_report` 逐一精准抛 `RENDER_NOT_COMMITTED`、`SYMLINK_ESCAPE`、`RENDER_FILE_MISSING`、`RENDER_HASH_MISMATCH`、`RENDER_MANIFEST_INVALID`、`RENDER_SNAPSHOT_LOAD_FAILED`、`RENDER_SNAPSHOT_MISMATCH` | `AC-7` |
| `D4-18` | `tests/test_rmb_fx_renderer.py` :: `test_d4_e2e_2026_10_phase1a_full_anchors_and_offline_replay` | **request §2.4 场景 1**：2026-10 首期（CFETS `103.77`/`+0.55%`、全口径净结汇 `18,162 − 14,465 = 3,697` 亿、代客涉外净收款 `51,330 − 46,160 = 5,170` 亿、独立代客结售汇、CPI 已公布 + 社融待公布带 9 月 `prior_reference`、中美 10Y 利差正常 + advisory 副样本、CN/US 政策事件清单）全链路发布→冻结→复验→删 Store 与上游→离线渲染→校验 | `verify_snapshot_inputs()` 与 `verify_rendered_report(render_dir, snapshot_dir=...)` 全通过；全部锚点数值、双单位折算、代客隔离、声明、`prior_reference`「非本月值」、政策事件及 `synthetic_fixture` 溯源标注逐条核实 | `AC-8` |
| `D4-19` | `tests/test_rmb_fx_renderer.py` :: `test_d4_e2e_safe_verified_date_only_2026_11_16_17_boundary` | **request §2.4 场景 2**：SAFE `published_date=2026-11-16`（`Asia/Shanghai`、`verified_date_only` → `available_at=2026-11-17T00:00:00+08:00`），分别在 `2026-11-16T18:00:00+08:00` 与 `2026-11-17T00:00:00+08:00` 冻结并渲染 | `11-16 18:00`：`flash v1` 就绪且渲染+校验通过，`official v1` 阻断且渲染器抛 `RENDER_BLOCKED_SNAPSHOT`；`11-17 00:00`：`official v1` 就绪、`verify_snapshot_inputs()` 通过、渲染+`verify_rendered_report()` 通过 | `AC-8` |
| `D4-20` | `tests/test_rmb_fx_renderer.py` :: `test_d4_e2e_three_tiers_coexist_byte_determinism_and_tamper_detection` | **request §2.4 场景 3**：2026-10 同月共存 `flash v1`、`official v1`、`correction_notice v1`；销毁 Store 后反复离线渲染；分别篡改 `report.md`、`checklist.json`、`snapshot.json` | 三档目录独立互不覆盖、原快照零修改；多次离线渲染 `markdown_bytes`/`checklist_bytes`/`render_sha256` 逐字节完全一致且正文无 `generated_at`；三类篡改均精确触发防篡改错误码 | `AC-7`, `AC-8` |

---

## 7. 负向对照程序

**执行时机**：步骤 2 完成（`D4-01` ~ `D4-20` 已写入测试文件，`src/` 保持 `d354475` 零修改——或将新增 `policy_events.py` / `renderer.py` 移走并回退 `report_snapshot.py`）后立即执行。

**确切命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_report_snapshot.py tests/test_rmb_fx_renderer.py -k test_d4_"
```

**期望输出与判定标准**：
- 退出码必须精确为 **`1`**（严禁为 `0`，严禁为 collection error 对应的 `2`）；
- pytest 汇总行必须精确为 **`20 failed`**（`0 passed`、`0 skipped`、`0 errors`）；
- **零 collection error 保障**：三个测试文件顶层绝不直接导入 `policy_events` 或 `renderer`，所有新模块均在 `test_d4_*` 函数体内经 `importlib.import_module` 延迟导入。
- **回退 `src/` 后每条必然失败原因**：
  - `D4-01` ~ `D4-06`（6 条）：函数体内 `importlib.import_module("src.domains.rmb_fx.policy_events")` 抛 `ModuleNotFoundError`；
  - `D4-07` ~ `D4-09`（3 条）：函数体内延迟导入 `policy_events` 抛 `ModuleNotFoundError`（且 `d354475` 的 `build_report_snapshot` 无 `policy_events` 参数）；
  - `D4-10`（1 条）：`report_snapshot.__all__` 不含 `CODE_POLICY_EVENTS_INVALID` 等 3 个新错码（`AssertionError` / 延迟导入 `ModuleNotFoundError`）；
  - `D4-11` ~ `D4-20`（10 条）：函数体内 `importlib.import_module("src.domains.rmb_fx.renderer")` 抛 `ModuleNotFoundError`。

---

## 8. 验证命令

所有本地隔离验证均须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的容器中执行，并预先记录完整 40 位 SHA 与依赖版本：

```bash
# 0. 记录当前代码快照 40 位 SHA 与镜像 Python/依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组 pytest：policy_events 单测（期望：6 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py"

# 2. 第 2 组 pytest：renderer 与 2026-10 端到端验收（期望：10 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py"

# 3. 第 3 组 pytest：report_snapshot 回归与绑定（期望：38 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 4. 第 4 组 pytest：既有核心基线回归（期望：fx_monthly 34 + monthly 24 + parquet 13 = 71 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_parquet.py"

# 5. 第 5 组 pytest：rmb_fx 全量回归（期望：287 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 6. 第 6 组 pytest：仓库全量回归（期望：312 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-12）

以下编号由 `report.md` 逐条原样沿用，严禁合并或重排：

- **AC-1（路径范围与禁止触碰边界）**：`git diff --name-only d354475..HEAD` 仅包含允许路径（`src/domains/rmb_fx/policy_events.py`、`src/domains/rmb_fx/renderer.py`、`src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_policy_events.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_report_snapshot.py` 及 `.ai/tasks/20261214-rmb-fx-offline-renderer/` 文档）；`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` 全部零改动；既有 34 条 `report_snapshot` 测试与既有 267 条 `rmb_fx` 测试零修改、零放宽断言。
- **AC-2（负向对照有效且零 collection error）**：在 `src/` 处于 `d354475` 未改状态下执行第 7 节命令，精确产出 **`20 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**。
- **AC-3（`policy_events.py` 契约、门禁、层隔离与原子落盘回放）**：`PolicyEvent`（7 字段）与 `PolicyEventsManifest`（5 字段、`layer is Layer.REPORT`）不可变；`ALLOWED_ECONOMIES`（3 项）与 `ALLOWED_EVENT_TYPES`（7 项）常量固化导出；支持追溯生效（`effective_date < announced_date`）与空清单；拒收 `datetime`、非月初、首尾空格、非法枚举与重复 `event_id`；按 `(announced_date, economy, event_id)` 确定性排序并算得不含墙钟的 `manifest_sha256`；原子写盘（`.staging-*` → 回读校验 → `os.replace`、拒覆盖、异常清理）与离线回放（拒 `.staging-*`、拒符号链接外逃、重算防篡改）全部通过；证实无法进入 Canonical 发布入口。
- **AC-4（`report_snapshot.py` 可选绑定与零回归）**：`build_report_snapshot(..., policy_events=None)` 默认路径与 D3 逐字节一致（`snapshot.json` 16 键、`sections` 4 键、`pointer.json` 14 键）；`official` 绑定时校验类型与 `report_month == curr_start`（错码 `POLICY_EVENTS_INVALID` / `POLICY_EVENTS_MONTH_MISMATCH`）并嵌入 `sections["policy_events"]`（不改顶层 16 键）；`flash` 跳过不写入不阻断；`load_report_snapshot()` 重算并校核内嵌 `manifest_sha256` 与月份（错码 `POLICY_EVENTS_HASH_MISMATCH` / `POLICY_EVENTS_MONTH_MISMATCH`）且拒绝 `flash` 注入；`correction_notice` 15 键结构不受影响。
- **AC-5（`renderer.py` 只读与 Fail-Closed 红线）**：`render_report()` 仅接受 `LoadedSnapshot | str | Path`，拒绝全部 Store、`MonthlyReport`、`BuiltSnapshot` 与非预期类型（`RENDER_INVALID_INPUT`）；`renderer.py` 零导入任何 Store 与 `duckdb`、零墙钟调用、不联网、不扫父目录、不写回 `snapshot_dir`；阻断快照一律抛 `RenderError("RENDER_BLOCKED_SNAPSHOT")`；内嵌与外传政策事件哈希不一致抛 `RenderError("POLICY_EVENTS_MISMATCH")`，无政策事件不阻断 `official`。
- **AC-6（三档渲染契约、精度单位与合规声明）**：
  - `flash`：双边主列 `rmb_appreciation_pct`（升/贬/平盘+公式）并另列 `self_mom_pct`；CFETS 主列 `official_mom_pct` 并列月末点位、`self_mom_pct`、`mom_reconciliation_diff_pp`；分列 `verifiable_source` 与 `synthetic_fixture`；
  - `official`：涉外收付款与结售汇按 `CNY` 双单位（`亿元 = mn / 100` 与 `mn`）呈现且标明金额差值；代客结售汇（`scope="customer"`）与全口径/银行自身严格分节且逐字含声明「涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金」；利差区分 `ok`/`omitted` 及 5 类 advisory 原因并声明「不跨日拼值、不借旧值」；宏观 4 态（`reported`/`pending_release`+`prior_reference` 标「非本月值、不参与当月归因」/`withdrawn`/`suppressed`）精确渲染；政策事件表与无事件说明完整；
  - `correction_notice`：完整渲染目标 4 项标识与更正明细，含不可变声明且绝不输出伪完整 1–4 节数据表；
  - 精度与 `-0.0`：Markdown 无 `-0.00%`/`-0.00`/`generated_at`；`checklist.json` 保留 `snapshot_generated_at` 与未舍入原始有限浮点（`-0.0` 归零）。
- **AC-7（确定性、原子落盘与防篡改校验）**：同一冻结 `snapshot_dir` 在销毁内存 Store 后反复离线渲染，`markdown_bytes`、`checklist_bytes`、`render_sha256` 逐字节完全一致；`write_rendered_report()` 原子落盘至 `out_dir/report.render/{kind}/{YYYY-MM}/v{N}` 三文件、拒同版本覆盖（`RENDER_ALREADY_EXISTS`）、失败清理 `.staging-*`；`verify_rendered_report()` 完整执行 7 阶段校验，精准拦截 `.staging-*`、符号链接外逃、缺文件、内容篡改及源快照篡改/失配。
- **AC-8（2026-10 Phase 1a 三大端到端合成验收）**：`D4-18`（2026-10 首期三大锚点 + 代客隔离 + CPI/社融 `prior_reference` + 利差 + 政策事件 + `synthetic_fixture` 标注）、`D4-19`（SAFE `verified_date_only` 11-16 阻断/11-17 放行边界）、`D4-20`（三档并存 + 离线重跑逐字节确定性 + 防篡改）全部端到端跑通。
- **AC-9（六组隔离测试与计数精确达标）**：在冻结镜像、`--network none`、`:ro`、`HOME=/tmp` 下六组全部通过，退出码 `0`、`0 failed`、`0 skipped`、`0 errors`，计数精确为：`policy_events` **6** / `renderer` **10** / `report_snapshot` **38** / 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13）**71** / `rmb_fx` 全量 **287** / `tests/` 全量 **312**。
- **AC-10（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-11（合并策略）**：合并至 `main` 时保留 merge commit，禁止 squash merge。
- **AC-12（交付报告与脱敏规范）**：`report.md` 验收表严格逐条沿用本计划 `AC-1` ~ `AC-12` 原始编号，不合并、不重排；全部提交与交接文档零私网 IP、零私有绝对路径、零个人邮箱、零凭据。

---

## 10. 风险、回滚、非目标与「不建议做的事」

### 10.1 主要风险与防控

1. **负向对照触发 collection error（退出码 `2`）**：新增 `policy_events.py` / `renderer.py` 在回退 `src/` 时不存在，若在测试文件顶层 `import` 会直接导致收集崩溃。防控：全部 `test_d4_*` 均在函数体内经 `importlib.import_module` 延迟加载新模块。
2. **舍入负零（`-0.00%` / `-0.00 bp`）破坏展示与跨平台确定性**：极小负数（如 `-1e-6`）经 `f"{v:.2f}"` 格式化会产出 `-0.00`。防控：统一通过专用格式化助手，先对舍入值判定 `if round(v, digits) == 0.0: v = 0.0`，再输出无负号零值。
3. **SAFE 分项字段误取自 `summary["safe"]` 导致缺失**：`summary["safe"][key]` 仅含 `net_mn` / `base_net_mn` / `net_change_mn`，不含收入/支出/结汇/售汇分项。防控：显式从 `sections["safe"]["metrics"][key]["monthly_net"]` 读取 `income_or_settlement_mn` 与 `expenditure_or_sale_mn`，并与 `summary["safe"][key]` 核对一致性。
4. **利差基期缺失（`BASE_OBSERVATION_MISSING`）误整节隐藏当期利差**：该场景下 `sections["yield_spread"]["status"] == "advisory"`，但 `monthly_spread["spread_status"] == "ok"`。防控：渲染器按 `monthly_spread["spread_status"]` 与 `spread_change["change_status"]` 分别判定展示内容，不因基期缺失抹去当期有效值。
5. **循环导入风险**：`report_snapshot.py` 依赖 `policy_events.py`，`renderer.py` 依赖二者。防控：保持严格单向依赖 DAG：`contracts.py` → `policy_events.py` → `report_snapshot.py` → `renderer.py`。

### 10.2 回滚方案

- **未合并 PR**：关闭 PR 或在 `feat/rmb-fx-offline-renderer` 分支重置至 `d354475a3141725ecb41cee31d251c56148f7473`，`main` 零影响。
- **已合并 PR**：通过新 PR 执行标准 `git revert -m 1 <merge_commit_sha>`，禁止 `git reset --hard` 或 force-push 改写 `main` 历史（遵循 `.ai/policies/ci-gate.md` §8.3）。

### 10.3 明确非目标

- 禁止修改 `contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml`；
- 不将 `E` 频阶梯利率或 1–2 月合并期强行接入 `report_snapshot.py`（留待 Phase 1b 统一配置）；
- 不接入外网抓取、不输出 HTML/PDF、不接入邮件/IM 自动发送、不修改生产数据目录或 Docker 镜像。

### 10.4 不建议做的事

1. **不得让 `renderer.py` 依赖任何 Store（`FxStore` / `SafeStore` / `YieldSpreadStore` / `ViewStore` / `MonthlyReport`）或 `duckdb`**：渲染层必须保持纯只读离线消费冻结快照的单向边界，任何 Store 依赖都会破坏离线可复现与层隔离。
2. **不得在 Markdown 正文输出墙钟时间（包括 `generated_at` 与 `datetime.now()`）**：正文只输出业务截面 `as_of`，`snapshot_generated_at` 仅留存在 `checklist.json` 与 `render_manifest.json` 中。
3. **不得因人工政策事件清单缺失而阻断 `official` 总装或渲染**：政策事件属报告层可选人工输入，无清单时正常出稿并显式标注 0 条。
4. **不得把 `policy_events` 塞入 `macro.observation`、Canonical 表或 `snapshot.json` 顶层新键**：前者污染数值事实层，后者破坏 16 键向后兼容契约。
5. **不得修改既有 34 条 `report_snapshot` 用例或其既有断言与夹具**：新增绑定用例仅追加在文件末尾，保持零回归验证的真实性。
6. **不得在 `correction_notice` 渲染结果中输出伪完整的 1–4 节数据表**：更正通告仅声明受影响目标与更正内容，绝不冒充完整月报。
