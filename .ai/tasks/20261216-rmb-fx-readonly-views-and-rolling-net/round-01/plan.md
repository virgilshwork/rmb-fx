# 实现计划：Phase 1b 只读 DuckDB 分析视图（`macro_observations` / `rmb_fx_monthly`）+ SAFE 滚动三个月净额 + D6d 复审收口（Task D7a）

---

## 1. 任务元信息与基线复核

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261216-rmb-fx-readonly-views-and-rolling-net`（Task D7a，Phase 1b 后半程首任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd`（短 SHA `fcd672f4`，PR #20 Task D6d 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-readonly-views-and-rolling-net` → `main` |
| Plan 生成时间 | `2026-12-16T05:11:54Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出本 `plan.md`，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑，镜像内版本标为「未核实」，待执行方按第 10 节现场实测并回填） |

### 1.1 规划阶段实测仓库基线（只读命令与实际源码核实）

以下全部事实均于规划阶段在 `main @ fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd` 工作区通过只读命令与直读源码核实：

1. **Git 基准与源码/测试规模**：
   - `git rev-parse HEAD`：`fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd`；
   - `src/domains/rmb_fx/*.py`：**19** 个（Phase 1a 14 个核心/视图/报告模块 + Phase 1b 5 个离线适配器）；
   - `tests/test_*.py`：**30** 个（其中 `tests/test_rmb_fx_*.py` 为 **24** 个，非 `rmb_fx` 测试为 **6** 个共 25 条用例）。
2. **测试收集计数基线（实测 `pytest --collect-only -q -p no:cacheprovider`）**：
   - `tests/test_rmb_fx_policy_events.py`：**7**
   - `tests/test_rmb_fx_renderer.py`：**20**
   - `tests/test_rmb_fx_report_snapshot.py`：**39**
   - 既有定向（`test_rmb_fx_fx_monthly.py` + `test_rmb_fx_monthly.py` + `test_rmb_fx_parquet.py`）：**71**
   - `tests/test_rmb_fx_spec_traceability.py`：**12**
   - `tests/test_rmb_fx_fx_adapter.py`：**19**
   - `tests/test_rmb_fx_safe_adapter.py`：**19**
   - `tests/test_rmb_fx_macro_adapter.py`：**18**
   - `tests/test_rmb_fx_onoffshore_adapter.py`：**14**
   - 另核实 `tests/test_rmb_fx_safe_monthly.py`：**15**
   - `tests/test_rmb_fx_*.py`：**381**
   - `tests/` 全量：**406**（`406 - 381 = 25` 条非 `rmb_fx` 用例）
3. **规范正文、附录 A 与 AST 错码基线（实测 `tests/test_rmb_fx_spec_traceability.py`）**：
   - `docs/spec/unified_spec_v1_1.md`：**620** 行；
   - 附录 A：**345** 行，`ERRS: []`，`suggest_appendix_updates`: `0 []`；
   - 分类计数：`{'模块路径': 19, '对象与字段': 30, '枚举与常量': 40, '错码': 209, '公式与门禁': 47}`；
   - AST 错码总数：**209**（`adapter_base.py: 14`, `fx_monthly.py: 21`, `gates.py: 26`, `monthly.py: 10`, `parquet_batch.py: 27`, `policy_events.py: 11`, `publish.py: 6`, `renderer.py: 13`, `report_snapshot.py: 37`, `safe_view.py: 15`, `versioning.py: 5`, `view.py: 7`, `yield_spread.py: 17`；其余 6 个模块为 `0`）。
4. **关键源码锚点实读核实**：
   - `src/domains/rmb_fx/safe_view.py`（共 418 行）：`SAFE_OBJECTS` 在 `L30`；6 个 `CODE_SAFE_*` 常量在 `L32-37`；`monthly()` 在 `L191-250`（`AS_OF_NAIVE` 在 `L206`、`SAFE_AVAILABLE_AT_AMBIGUOUS` 在 `L234`）；`monthly_net()` 在 `L253-314`；`compute_net_change()` 在 `L316-404`；`count()` 在 `L406-410`；`__all__` 在 `L413-418`；
   - `src/domains/rmb_fx/versioning.py`（共 181 行）：`VersionOrderUnverified`（类属性 `code = "VERSION_ORDER_UNVERIFIED"`）在 `L23-35`；`select_as_of(objects, releases, as_of)` 在 `L96-137`（按 `(object_name, obj.logical_key())` 分组、筛 `available_at <= as_of`、同刻多签名抛 `VersionOrderUnverified`、保留 `withdrawn` 态不复活）；
   - `src/domains/rmb_fx/view.py`（共 325 行）：`ViewError` 在 `L44-50`、`BatchRef` 在 `L54-66`、`_manifest_sha` 在 `L69-70`、`_release_signature` 在 `L88-98`；历史遗留 `ViewStore.select_as_of()` 在 `L286-310`（含已废弃的 `ROW_NUMBER() ... release_id DESC`，严禁新代码调用）；
   - `src/domains/rmb_fx/fx_monthly.py`（共 762 行）：`FxStore.get()` 在 `L333-419`（直接抛 `FX_AVAILABLE_AT_AMBIGUOUS`）；`FxStore.compute_mom(..., strict=False)` 在 `L500-626`（**关键实核**：`L538-550` 在 `strict=False` 时会捕获 `ViewError` 包括 `FX_AVAILABLE_AT_AMBIGUOUS` 并写入 `result["blocker_code"]`，且若 `base` 抛 `CALENDAR_UNCOVERED` 则提前返回、未填 `current_value`；因此 `workspace_views.py` 必须显式检查 `FX_AVAILABLE_AT_AMBIGUOUS` 重抛并单独取当月 `get()` 点位）；
   - `src/domains/rmb_fx/yield_spread.py`（共 620 行）：`YieldSpreadStore.monthly_spread(..., strict=False)`（`L432-537`）与 `compute_spread_change(..., strict=False)`（`L539-620`）在 `strict=False` 时会捕获 `_AmbiguousSide` 并写入 `blocker_code == CODE_YIELD_SPREAD_AMBIGUOUS`（`L494-505`），且非有限值写入 `CODE_OBSERVATION_INVALID`；因此 `workspace_views.py` 必须显式识别并重抛 `CODE_YIELD_SPREAD_AMBIGUOUS` 与 `CODE_OBSERVATION_INVALID`；
   - `src/domains/rmb_fx/gates.py`（共 409 行）：`check_fx_intraday_row` 在 `L361-387`，`L377` 为 `if quote_ts.utcoffset() != tz.utcoffset(quote_ts):`；实测 Python `ZoneInfo("America/New_York")` 对 `2026-11-01T01:30:00-05:00` 旧写法返回 `False`（误拒），改为 `quote_ts.astimezone(tz).utcoffset()` 后 `-04:00` 与 `-05:00` 均返回 `True`、非法 `-03:00` 仍返回 `False`；
   - `src/domains/rmb_fx/onoffshore_adapter.py`（共 732 行）：`OnOffshoreSpreadStore.load` 在 `L599-649`（`L644` 二次调用 `load_batch(path)`）；`spread_at` 在 `L696-707`，`spreads_in_window` 在 `L709-717`（均在附录 A 登记）；
   - `src/domains/rmb_fx/parquet_batch.py`（共 993 行）：`L193` 注释仍为 `# 这四类对象是"观测"，提交前必须带有 release 引用，且每行 release_id 都要有记录`；`REQUIRES_RELEASE` 在 `L194-202`（实际含 5 项）；`_canonical_batch_dir` 的 `return` 在 `L512`。

---

## 2. 范围、边界与非目标

### 2.1 允许改动路径（仅此 10 处）

1. **新增源码**：`src/domains/rmb_fx/workspace_views.py`
2. **扩展源码**：`src/domains/rmb_fx/safe_view.py`（仅在 `L404` 之后追加 `SafeStore.rolling_net_3m` 与必要模块内私有辅助，**零改动 `L1-404` 任何既有代码**）
3. **微修源码（D6d Suggestion #2）**：`src/domains/rmb_fx/gates.py`（仅 `L377` 一行 DST 偏移校验修复）
4. **微修源码（D6d Suggestion #3）**：`src/domains/rmb_fx/onoffshore_adapter.py`（仅 `OnOffshoreSpreadStore.load` `L606-649` 消除二次 `load_batch` 并原子交换）
5. **微修源码（D6d Suggestion #4）**：`src/domains/rmb_fx/parquet_batch.py`（仅 `L193` 一行注释同步「四类 → 五类」）
6. **新增测试**：`tests/test_rmb_fx_workspace_views.py`（12 条 `test_d7a_*`，模块顶层延迟导入新模块）
7. **追加测试**：`tests/test_rmb_fx_safe_monthly.py`（仅文件末尾追加 5 条 `test_d7a_*`，既有 15 条零改动零放宽）
8. **追加测试**：`tests/test_rmb_fx_onoffshore_adapter.py`（仅文件末尾追加 2 条 `test_d7a_*`，既有 14 条零改动零放宽）
9. **同步规范**：`docs/spec/unified_spec_v1_1.md`（正文 §2.2 / §2.2.1 / §2.3 / §6 / §8.3.2 与附录 A `345 → 365`）
10. **交接目录**：`.ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/`（执行方仅新增 `report.md`；**禁止回改 `request.md` 与 `plan.md`**）

### 2.2 明确禁止触碰路径（硬约束）

- **15 个既有源码模块严格零改动**：`__init__.py`、`contracts.py`、`versioning.py`、`publish.py`、`view.py`、`fx_monthly.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`report_snapshot.py`、`renderer.py`、`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`macro_adapter.py`。
- **其余 28 个既有测试文件全部零改动**：特别强调 `tests/test_rmb_fx_spec_traceability.py`、`tests/test_rmb_fx_view.py`、`tests/test_rmb_fx_contracts.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_policy_events.py`、`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_monthly.py`、`tests/test_rmb_fx_parquet.py` 及 `tests/fixtures/` 全部零改动。
- **治理与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档、生产数据目录与 Docker 镜像严禁触碰；零新增第三方依赖；零网络 I/O（`socket`/`urllib`/`requests`/`http`/`httpx`/`aiohttp` 零导入零调用）。
- **本轮非目标**：不做 13 个月全量回填与五主线快照/渲染接入（留给 D7b），不做外网抓取与生产调度（留给 D8）。

---

## 3. 决策定稿（D7a-1 ~ D7a-3，含备选与否决理由）

### 3.1 D7a-1：`SafeStore.rolling_net_3m` 窗口缺失时的阻断错码

- **唯一裁决**：**复用既有 `CODE_SAFE_OBSERVATION_*` / `CODE_SAFE_PAIR_INCOMPLETE`**（按时间升序 `[M-2, M-1, M]` 选取首个非 `ok` 月份的精确 `blocker_code`：`CODE_SAFE_OBSERVATION_MISSING` / `CODE_SAFE_OBSERVATION_WITHDRAWN` / `CODE_SAFE_OBSERVATION_SUPPRESSED` / `CODE_SAFE_PAIR_INCOMPLETE`），在 `blocker_detail` 中精确指明首个阻断月份及明细；**不新增** `CODE_SAFE_WINDOW_INCOMPLETE`，`safe_view.py` 错码总数维持 **15** 不变。
- **否决备选与理由**：
  - *备选（新增 `CODE_SAFE_WINDOW_INCOMPLETE`）*：
    1. **丢失机器可读根因区分**：把「冷启动缺基期（`MISSING`）」「版本撤回（`WITHDRAWN`）」「源端屏蔽（`SUPPRESSED`）」「单边残缺（`PAIR_INCOMPLETE`）」压扁为单一错码，调用方无法在不解析中文 `blocker_detail` 的情况下区分正常冷启动与数据撤回/损坏；
    2. **与 `compute_net_change` 风格背离**：实核 `safe_view.py:374-384`，`compute_net_change` 即直接沿用阻断期对应的 `CODE_SAFE_OBSERVATION_*` / `CODE_SAFE_PAIR_INCOMPLETE`；
    3. **避免无谓行号位移**：不新增顶层常量使 `safe_view.py` `L1-404` 全部既有 17 条附录 A 行保持 **0 位移**。

### 3.2 D7a-2：`workspace_views.py` 错误类与 `CODE_WORKSPACE_*` 常量策略

- **唯一裁决**：**复用既有 `ViewError`（导入自 `src.domains.rmb_fx.view`）**，不新建 `WorkspaceViewError` 异常类；在 `workspace_views.py` 顶层定义 **11 个 `CODE_WORKSPACE_*` 受控常量**（严格 1-to-1：`CODE_WORKSPACE_<X> = "WORKSPACE_<X>"`，全部入 `__all__` 并登记附录 A），模块内凡由本模块抛出的 `ViewError` 一律引用常量标识符（严禁裸字符串字面量）。
  - 精确 11 个常量清单：
    1. `CODE_WORKSPACE_BATCH_SET_INVALID = "WORKSPACE_BATCH_SET_INVALID"`（批次集合为空/类型非法/`BatchRef` 与 `batch_dirs` 长度不匹配/非目录路径）
    2. `CODE_WORKSPACE_BATCH_NOT_COMMITTED = "WORKSPACE_BATCH_NOT_COMMITTED"`（路径或解析后路径含 `.staging-*` 段）
    3. `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN = "WORKSPACE_REPORT_LAYER_FORBIDDEN"`（路径指向报告层目录 `report.snapshot`/`report.policy_events`/`report.render`、含报告产物文件或清单声明报告对象）
    4. `CODE_WORKSPACE_REGISTRY_MISMATCH = "WORKSPACE_REGISTRY_MISMATCH"`（`BatchRef` 的 `dataset`/`batch_id` 或 `manifest_sha256` 与磁盘清单不符）
    5. `CODE_WORKSPACE_SCOPE_UNSUPPORTED = "WORKSPACE_SCOPE_UNSUPPORTED"`（合法 Canonical 批次但 `object_name` 不属当前槽位允许集合）
    6. `CODE_WORKSPACE_DATA_CONFLICT = "WORKSPACE_DATA_CONFLICT"`（跨批合并 `core.release`/`macro.series`/`macro.observation` 载荷冲突，或 `require_series_coverage=True` 时序列元数据未覆盖）
    7. `CODE_WORKSPACE_MONTHS_INVALID = "WORKSPACE_MONTHS_INVALID"`（`months` 为空、含非纯 `date`/`datetime`、归一后重复或未严格升序）
    8. `CODE_WORKSPACE_AS_OF_NAIVE = "WORKSPACE_AS_OF_NAIVE"`（显式 `as_of` 非 `datetime` 或无有效时区偏移）
    9. `CODE_WORKSPACE_VIEW_NOT_BUILT = "WORKSPACE_VIEW_NOT_BUILT"`（未构建 `macro_observations` 即调用 `query_macro_observations_as_of`）
    10. `CODE_WORKSPACE_NON_FINITE = "WORKSPACE_NON_FINITE"`（写入 `rmb_fx_monthly` 的数值列出现 `NaN`/`Inf`/`bool`）
    11. `CODE_WORKSPACE_CLOSED = "WORKSPACE_CLOSED"`（实例已 `close()` 后继续访问 `conn` 或调用构建/查询方法）
  - 上游透传异常约定：
    - `query_macro_observations_as_of` 直接复用 `versioning.select_as_of`，同刻异载荷原样透传 **`VersionOrderUnverified`**（`exc.code == "VERSION_ORDER_UNVERIFIED"`）；
    - `build_rmb_fx_monthly` 遇未解决版本冲突原样抛出 **`ViewError`**（精确错码 `"FX_AVAILABLE_AT_AMBIGUOUS"` / `"SAFE_AVAILABLE_AT_AMBIGUOUS"` / `"YIELD_SPREAD_AMBIGUOUS"`）及利差数据损坏 `"OBSERVATION_INVALID"`；
    - 损坏清单、篡改 Parquet、父目录缺 `manifest.json` 原样透传 **`BatchReadError`**。
- **否决备选与理由**：
  - *备选 A（新造 `WorkspaceViewError`）*：与同层 `ViewStore`/`FxStore`/`SafeStore`/`YieldSpreadStore` 全员统一抛 `ViewError` 的契约割裂，增加调用方异常捕获分支而无语义增益；
  - *备选 B（全部用裸字面量抛错）*：难以静态引用、易拼写漂移，且不符合 `adapter_base.py` / `report_snapshot.py` 常量优先的 Phase 1b 工程规范。

### 3.3 D7a-3：`rmb_fx_monthly` 对缺失可选域的处理（`yield_batches=None` 与 `safe_batches=None`）

- **唯一裁决**：
  - 当调用方仅加载 FX + SAFE（未提供 `yield_batches`，即 `yield_batches=None`）时，`build_rmb_fx_monthly` 正常构建 `rmb_fx_monthly`，每行置 **`yield_status = "omitted"`**，6 个利差列（`yield_common_date`、`cn_10y_pct`、`us_10y_pct`、`cn_us_10y_spread_bp`、`cn_us_10y_spread_change_bp`、`yield_blocker_code`）全为 SQL `NULL`；
  - 对称地，当调用方仅加载 FX（未提供 `safe_batches`，即 `safe_batches=None`，对应快报/汇率单域分析）时，正常构建 `rmb_fx_monthly`，每行置 **`safe_status = "omitted"`**，9 个 SAFE 列全为 SQL `NULL`；
  - `fx_batches` 为 `rmb_fx_monthly` 必需域（缺失抛 `ViewError(CODE_WORKSPACE_BATCH_SET_INVALID, ...)`）。
- **否决备选与理由**：
  - *备选（强制要求 `yield_batches` 与 `safe_batches` 均非空）*：与固定 `RELEASE_GATE_TABLE_V1`（`flash` 仅必选 `fx`、`official` 中 `yield_spread` 属可选域）冲突，会阻断仅含 FX+SAFE 或 FX 单域的离线分析场景。

---

## 4. 接口契约与精确实现规格

### 4.1 Part A：`src/domains/rmb_fx/safe_view.py` — `SafeStore.rolling_net_3m`

**插入锚点**：严格保持 `L1-404`（所有既有导入、常量、`__init__`、`load`、`monthly`、`monthly_net`、`compute_net_change`）**一字不改**；在 `L404` 之后、`def count`（现 `L406`）之前插入 `rolling_net_3m`；在 `SafeStore` 类之后、`__all__`（现 `L413`）之前新增私有辅助 `_shift_month(first: date, delta_months: int) -> date` 与 `_normalize_zero(value: float) -> float`。既有 17 条附录 A 行 **0 位移**。

**精确签名与算法**：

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

1. **前置校验**：
   - `if object_name not in SAFE_OBJECTS:` → `raise ViewError("SAFE_SCOPE_UNSUPPORTED", f"object_name={object_name!r} 不在 SAFE 范围")`；
   - `curr_window = month_window(month)`，`m2 = curr_window.period_start`；
   - 跨年自然月窗口：`m0 = _shift_month(m2, -2)`、`m1 = _shift_month(m2, -1)`、`months = (m0, m1, m2)`，其中 `_shift_month(first, delta)` 按 `total = first.year * 12 + (first.month - 1) + delta; year, m_idx = divmod(total, 12); return date(year, m_idx + 1, 1)`（验证：`2026-01-01` → `[2025-11-01, 2025-12-01, 2026-01-01]`）；
   - 统一截面 `cutoff = curr_window.cutoff if as_of is None else as_of`；若 `cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None` → `raise ViewError("AS_OF_NAIVE", "显式 as_of 必须带时区")`；`cutoff_source = "explicit as_of" if as_of is not None else "month_window default"`。
2. **逐月统一截面取值**：
   - 依次对 `m in (m0, m1, m2)` 调用 `self.monthly_net(object_name, m, item=item, scope=scope, currency=currency, as_of=cutoff, strict=False)`；
   - 同刻异载荷在 `self.monthly` 内立即抛出 `ViewError("SAFE_AVAILABLE_AT_AMBIGUOUS", ...)`（无论 `strict` 真假均 Fail-Closed 上抛）；
   - 构造 `window_months = [m.isoformat() for m in months]`、`monthly_states = {m.isoformat(): res["state"] for m, res in zip(months, results)}`、`monthly_nets = {m.isoformat(): (_normalize_zero(float(res["net_mn"])) if res["net_status"] == "ok" and res["net_mn"] is not None and math.isfinite(res["net_mn"]) else None) for m, res in zip(months, results)}`（**成功月份仍保留在其对应键下，失败月份为 `None`，便于审计定位**）。
3. **首个阻断月份选择与 Fail-Closed**：
   - 按升序 `(m0, m1, m2)` 扫描：若任一月 `res["net_status"] != "ok"` 或 `res["net_mn"]` 非有限实数，取**按时间最早的第一个失败月份** `(first_m, first_res)`：
     - `blocker_code = first_res["blocker_code"] or CODE_SAFE_PAIR_INCOMPLETE`；
     - `blocker_detail = f"滚动3月窗口首个阻断月份 {first_m.isoformat()}: {first_res['blocker_detail']}"`；
     - 若 `strict` 为 `True`：`raise ViewError(blocker_code, blocker_detail)`；
     - 否则返回阻断字典（`rolling_net_3m_mn=None`、`rolling_avg_3m_mn=None`、`rolling_source=None`、`rolling_status="blocked"`、`blocker_code`、`blocker_detail`），**绝不输出 1 个月或 2 个月残缺加总**。
4. **三期全 `ok` 聚合**：
   - `total = sum(float(r["net_mn"]) for r in results)`，`avg = total / 3.0`；
   - 若 `not (math.isfinite(total) and math.isfinite(avg))`：按 `CODE_SAFE_PAIR_INCOMPLETE` 阻断（`strict=True` 抛出）；
   - `-0.0 -> 0.0` 归零：`total = _normalize_zero(total)`、`avg = _normalize_zero(avg)`。
5. **精确返回 `dict` 键与顺序（15 键，成功与阻断同形）**：
   `object_name`、`metric_name`、`report_month`、`window_months`、`as_of`、`cutoff_source`、`group`、`monthly_states`、`monthly_nets`、`rolling_net_3m_mn`、`rolling_avg_3m_mn`、`rolling_source`、`rolling_status`、`blocker_code`、`blocker_detail`。

---

### 4.2 Part B：`src/domains/rmb_fx/workspace_views.py` — 只读 DuckDB 分析视图层

#### 4.2.1 依赖白名单与红线

- **仅允许导入**：标准库（`datetime`, `json`, `math`, `pathlib`, `typing`）、`duckdb` 及 8 个既有只读/契约模块（`contracts`, `parquet_batch`, `versioning`, `view`, `fx_monthly`, `safe_view`, `yield_spread`, `monthly`）。
- **严禁导入**：`report_snapshot`、`renderer`、`policy_events`、任何适配器或网络库。
- **严禁调用**：`ViewStore.select_as_of()`；任何 SQL 不得含 `ROW_NUMBER() ... release_id DESC`；严禁对输入批次目录执行任何写/建/删操作。

#### 4.2.2 顶层常量与模式契约（全部入 `__all__`）

```python
VIEW_MACRO_OBSERVATIONS = "macro_observations"
VIEW_RMB_FX_MONTHLY = "rmb_fx_monthly"

# 11 个 CODE_WORKSPACE_* 常量（见 §3.2）

MACRO_OBSERVATIONS_COLUMNS: tuple[tuple[str, str], ...] = (...)  # 精确 26 列
RMB_FX_MONTHLY_COLUMNS: tuple[tuple[str, str], ...] = (...)      # 精确 31 列
```

#### 4.2.3 `WorkspaceViews` 公共 API 与连接生命周期

```python
class WorkspaceViews:
    def __init__(
        self,
        *,
        conn: duckdb.DuckDBPyConnection | None = None,
        macro_batches: Sequence[str | Path | BatchRef] | None = None,
        macro_batch_dirs: Sequence[str | Path] | None = None,
        series_batches: Sequence[str | Path | BatchRef] | None = None,
        series_batch_dirs: Sequence[str | Path] | None = None,
        fx_batches: Sequence[str | Path | BatchRef] | None = None,
        fx_batch_dirs: Sequence[str | Path] | None = None,
        safe_batches: Sequence[str | Path | BatchRef] | None = None,
        safe_batch_dirs: Sequence[str | Path] | None = None,
        yield_batches: Sequence[str | Path | BatchRef] | None = None,
        yield_batch_dirs: Sequence[str | Path] | None = None,
        months: Sequence[date] | None = None,
        as_of: datetime | None = None,
        require_series_coverage: bool = False,
    ) -> None: ...

    @property
    def conn(self) -> duckdb.DuckDBPyConnection: ...
    @property
    def registry(self) -> tuple[BatchRef, ...]: ...
    @property
    def views(self) -> tuple[str, ...]: ...

    def __enter__(self) -> WorkspaceViews: ...
    def __exit__(self, exc_type, exc, tb) -> None: ...
    def close(self) -> None: ...

    def build_macro_observations(
        self,
        macro_batches: Sequence[str | Path | BatchRef],
        *,
        batch_dirs: Sequence[str | Path] | None = None,
        series_batches: Sequence[str | Path | BatchRef] | None = None,
        series_batch_dirs: Sequence[str | Path] | None = None,
        require_series_coverage: bool = False,
    ) -> int: ...

    def query_macro_observations_as_of(
        self,
        as_of: datetime,
        *,
        series_ids: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]: ...

    def build_rmb_fx_monthly(
        self,
        *,
        months: Sequence[date],
        fx_batches: Sequence[str | Path | BatchRef],
        fx_batch_dirs: Sequence[str | Path] | None = None,
        safe_batches: Sequence[str | Path | BatchRef] | None = None,
        safe_batch_dirs: Sequence[str | Path] | None = None,
        yield_batches: Sequence[str | Path | BatchRef] | None = None,
        yield_batch_dirs: Sequence[str | Path] | None = None,
        as_of: datetime | None = None,
    ) -> int: ...
```

- **连接与关闭语义**：
  - `conn=None` 时创建默认内存库 `duckdb.connect()`（`_owns_conn = True`）；外部传入 `conn` 时 `_owns_conn = False`；
  - `close()` 幂等：标记 `_closed = True`，仅在 `_owns_conn` 为真时关闭 `self._conn.close()`（不关闭调用方外部连接）；
  - 若 `__init__` 内自动构建抛错且 `_owns_conn` 为真，先关闭内部连接再重抛；
  - 关闭后访问 `conn` 或调用 `build_*` / `query_*` 一律抛 `ViewError(CODE_WORKSPACE_CLOSED, ...)`；读取 `registry` 仍返回不可变 `tuple[BatchRef, ...]`；
  - `registry` 为不可变 `tuple[BatchRef, ...]`，按当前已注册视图顺序去重汇总（先 `macro_observations` 批次、再 `rmb_fx_monthly` 批次）。
- **构造参数组合校验**：
  - 提供 `series_batches` 但未提供 `macro_batches` → `ViewError(CODE_WORKSPACE_BATCH_SET_INVALID, ...)`；
  - 提供 `months`/`fx_batches`/`safe_batches`/`yield_batches` 任一项但缺少 `months` 或 `fx_batches` → `ViewError(CODE_WORKSPACE_BATCH_SET_INVALID, ...)`。

#### 4.2.4 输入批次硬校验规则（统一入口 `_resolve_batch_dirs`）

1. **序列形状**：`batches` 须为非空 `Sequence` 且非 `str`/`bytes`/`bytearray`；不得混传 `BatchRef` 与路径（否则 `CODE_WORKSPACE_BATCH_SET_INVALID`）。
2. **路径安全前置门禁（`_guard_batch_path(p)`，先于任何 `read_manifest` / `load_batch`）**：
   - **拒 `.staging-*`**：原始路径 `p.parts` 或解析路径 `p.resolve().parts` 任一段以 `STAGING_PREFIX`（`.staging-`）开头 → `ViewError(CODE_WORKSPACE_BATCH_NOT_COMMITTED, ...)`；
   - **拒报告层**：
     - 原始或解析路径任一段属于 `{"report.snapshot", "report.policy_events", "report.render"}` → `ViewError(CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN, ...)`；
     - 若 `p.is_file()`：文件名属 `{"snapshot.json", "pointer.json", "policy_events.json", "render_manifest.json", "checklist.json", "report.md"}` → `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN`；其余普通文件 → `CODE_WORKSPACE_BATCH_SET_INVALID`；
     - 若 `p.is_dir()` 且目录内直接存在上述报告层产物文件 → `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN`；
     - 若 `(p / MANIFEST_NAME).is_file()` 且可解析 JSON 的 `object_name` 属于 `REPORT_OBJECTS` 或以 `"report."` 开头 → `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN`；
   - **绝不扫描父目录**：从不调用 `iterdir()`/`glob()`/`rglob()`；若传入含子目录的父根路径（无直接 `manifest.json`），交由 `read_manifest` 抛 `BatchReadError("MANIFEST_MISSING", ...)`。
3. **`BatchRef` 校验**：
   - `BatchRef` 模式必须同时提供等长非空 `batch_dirs`（非 `str`/`bytes`，否则 `CODE_WORKSPACE_BATCH_SET_INVALID`）；逐条执行 `_guard_batch_path` 后调用 `read_manifest(d)`，核对 `manifest.dataset == ref.dataset`、`manifest.batch_id == ref.batch_id` 及 `_manifest_sha(d) == ref.manifest_sha256`（任一不符抛 `CODE_WORKSPACE_REGISTRY_MISMATCH`）；
   - 路径模式禁止额外提供 `batch_dirs`（否则 `CODE_WORKSPACE_BATCH_SET_INVALID`）。
4. **槽位作用域校验**：
   - `macro_batches`：仅 `{"macro.observation"}`；
   - `series_batches`：仅 `{"macro.series"}`；
   - `fx_batches`：仅 `{"fx.price_month_end", "ref.trading_calendar"}`；
   - `safe_batches`：仅 `{"safe.crossborder_monthly", "safe.fx_conversion_monthly"}`；
   - `yield_batches`：仅 `{"macro.observation", "ref.trading_calendar"}`；
   - 越界对象统一抛 `ViewError(CODE_WORKSPACE_SCOPE_UNSUPPORTED, ...)`。

#### 4.2.5 长视图 `macro_observations` 精确规范

- **精确 26 列清单与 SQL 类型（`MACRO_OBSERVATIONS_COLUMNS`）**：

| # | 列名 | SQL 类型 | 来源与 NULL 规则 |
|---:|---|---|---|
| 1 | `series_id` | `VARCHAR` | `macro.observation.series_id`（非空） |
| 2 | `period_start` | `DATE` | `macro.observation.period_start`（非空；1–2 月合并期 `[Y-01-01, Y-02-28/29]` 原样保留） |
| 3 | `period_end` | `DATE` | `macro.observation.period_end`（非空） |
| 4 | `observation_date` | `DATE` | `macro.observation.observation_date`（可空） |
| 5 | `value` | `DOUBLE` | `macro.observation.value`（`withdrawn`/`suppressed` 恒为 `NULL`） |
| 6 | `status` | `VARCHAR` | `macro.observation.status`（`reported`/`suppressed`/`withdrawn`） |
| 7 | `source_locator` | `VARCHAR` | `macro.observation.source_locator` |
| 8 | `release_id` | `VARCHAR` | `macro.observation.release_id` |
| 9–16 | `label_zh`, `economy`, `theme`, `frequency`, `measure`, `unit`, `seasonal_adjustment`, `provider` | `VARCHAR` | `macro.series` 对应列（无 `series_batches` 或未登记序列时均为 `NULL`） |
| 17 | `tenor` | `VARCHAR` | `macro.series.tenor`（可选字段：即使命中 `macro.series`，非利率序列如 CPI 仍可为 `NULL`） |
| 18 | `available_at` | `VARCHAR` | `core.release.available_at.isoformat()`（带偏移 ISO-8601 `VARCHAR`，避免镜像缺 `pytz` 的 `TIMESTAMPTZ` 坑） |
| 19 | `availability_basis` | `VARCHAR` | `core.release.availability_basis.value` |
| 20 | `published_date` | `DATE` | `core.release.published_date`（可空） |
| 21 | `published_at` | `VARCHAR` | `core.release.published_at.isoformat()`（可空，带偏移 ISO-8601） |
| 22 | `first_seen_at` | `VARCHAR` | `core.release.first_seen_at.isoformat()`（可空，带偏移 ISO-8601） |
| 23 | `source_vintage` | `VARCHAR` | `core.release.source_vintage` |
| 24 | `source_url` | `VARCHAR` | `core.release.source_url` |
| 25 | `raw_uri` | `VARCHAR` | `core.release.raw_uri` |
| 26 | `raw_sha256` | `VARCHAR` | `core.release.raw_sha256` |

- **联结键、基数与冲突处理**：
  - 内部表 `_ws_macro_obs` 主键 `(series_id, period_start, period_end, release_id)`、`_ws_macro_release` 主键 `release_id`（另附内部排序列 `available_at_epoch DOUBLE`，不暴露于视图）、`_ws_macro_series` 主键 `series_id`；
  - 跨批合并冲突（同 `release_id` 不同 `_release_signature`、同 `series_id` 不同元数据载荷、同 `(series_id, period_start, period_end, release_id)` 不同载荷）一律抛 `ViewError(CODE_WORKSPACE_DATA_CONFLICT, ...)`，且事务未提交、旧视图与 `registry` 不受影响；
  - 视图 SQL：`FROM _ws_macro_obs o INNER JOIN _ws_macro_release r ON o.release_id = r.release_id LEFT JOIN _ws_macro_series s ON o.series_id = s.series_id ORDER BY o.series_id ASC, o.period_start ASC, o.period_end ASC, r.available_at_epoch ASC, o.release_id ASC`；
  - **基数保证**：`INNER JOIN` 为严格 N:1（`load_batch` 已验证 100% `release_id` 覆盖），`LEFT JOIN` 为严格 N:0..1，行数精确等于去重后的观测版本行数，绝不倍增、绝不静默丢弃未登记序列、绝不覆盖原值；
  - **缺失 `macro.series` 行为**：`series_batches=None` 时 `_ws_macro_series` 为空表，9 个元数据列恒为 `NULL`；若提供 `series_batches` 且 `require_series_coverage=True`，存在未登记 `series_id` 时抛 `ViewError(CODE_WORKSPACE_DATA_CONFLICT, ...)`；默认 `require_series_coverage=False` 保持左联不丢行。
- **`query_macro_observations_as_of(as_of, *, series_ids=None) -> list[dict[str, Any]]`**：
  1. 校验未关闭（`CODE_WORKSPACE_CLOSED`）、视图已构建（`CODE_WORKSPACE_VIEW_NOT_BUILT`）、`as_of` 为带时区 `datetime`（`CODE_WORKSPACE_AS_OF_NAIVE`）；
  2. 若 `series_ids is not None`：校验为非 `str`/`bytes` 的 `Sequence[str]`（否则 `CODE_WORKSPACE_BATCH_SET_INVALID`），筛出 `o.series_id in set(series_ids)` 的 `MacroObservation` 子集；
  3. **直接调用 `versioning.select_as_of(pool, self._macro_releases, as_of)`**：
     - 同刻异载荷自动抛出 `VersionOrderUnverified`（`.code == "VERSION_ORDER_UNVERIFIED"`），绝不按 `release_id DESC` 择真；
     - 最新可见版本为 `withdrawn` 时保留 `status="withdrawn"` 且 `value=None`（绝不复活旧值）；`suppressed` 保留 `status="suppressed"` 且 `value=None`；
     - 1–2 月合并期 `(series_id, Y-01-01, Y-02-28/29)` 与 2 月单月 `(series_id, Y-02-01, Y-02-28/29)` 逻辑键天然分离，各自独立选版原样返回；
  4. 返回 `list[dict[str, Any]]`，按 `(row["series_id"], row["period_start"], row["period_end"])` 严格升序排列；每条 `dict` 精确包含与 `macro_observations` 相同的 **26 个键**（日期为 `date | None`，时间字段为 ISO-8601 `str | None`）。

#### 4.2.6 月报宽视图 `rmb_fx_monthly` 精确规范

- **`months` 与 `as_of` 校验规则**：
  - `months` 须为非空 `Sequence`（拒 `str`/`bytes`），每个元素须为纯 `date`（拒 `datetime`）；各元素经 `month_window(m).period_start` 归一为自然月月初；归一后必须**严格升序且无重复**（`norm[i] > norm[i-1]`），否则抛 `ViewError(CODE_WORKSPACE_MONTHS_INVALID, ...)`；
  - `as_of is None` 时，每个报告月 `M` 各自使用 `month_window(M).cutoff`（实现无前视历史回放）；`as_of` 非 `None` 时必须带时区（否则 `CODE_WORKSPACE_AS_OF_NAIVE`），且全部月份统一在该截面下求值；
  - 宽表行顺序严格按 `report_month ASC`。
- **内部子视图隔离与调用契约**：
  - 每次 `build_rmb_fx_monthly` 在内存创建临时隔离的 `FxStore()`、可选 `SafeStore()`、可选 `YieldSpreadStore()`，在 `try ... finally` 中关闭临时 Store 的内部连接（绝不与 `self._conn` 表名冲突，且失败时 `self._conn` 零污染）；
  - **FX 域**（`USDCNY`, `USDCNH`, `CFETS`）：
    - 当月点位：调用 `fx_store.get(sid, m, as_of=cutoff)`——若抛 `FX_AVAILABLE_AT_AMBIGUOUS` / `AS_OF_NAIVE` **立即上抛**；若抛 `CALENDAR_UNCOVERED` / `FX_BASIS_MISMATCH` 记当月无点位；取 `state == "value"` 时的 `value` 与 CFETS 的 `official_mom_pct`；
    - 当月环比/升贬值：调用 `fx_store.compute_mom(sid, m, as_of=cutoff, strict=False)`——若 `res["blocker_code"] == "FX_AVAILABLE_AT_AMBIGUOUS"` **立即上抛 `ViewError("FX_AVAILABLE_AT_AMBIGUOUS", res["blocker_detail"])`**；仅当 `res["mom_status"] == "ok"` 时填 `rmb_appreciation_pct`、`self_mom_pct`、`cfets_reconciliation_diff_pp`；
    - `fx_status`：三序列 `compute_mom` 均 `ok` → `"ok"`；否则若至少一序列有当月点位或 `ok` → `"partial"`；否则 → `"blocked"`。
  - **SAFE 域**（本地定义三路固定规格，不导入 `report_snapshot.py`）：
    - 代客结售汇 `(CONVERSION, item="total", scope="customer", currency="CNY")`；
    - 全口径结售汇 `(CONVERSION, item="total", scope="all", currency="CNY")`；
    - 代客涉外收付款 `(CROSSBORDER, item="total", scope="customer", currency="CNY")`；
    - 未传 `safe_batches` → `safe_status = "omitted"`，9 列全 `NULL`；
    - 传入 `safe_batches` → 逐路调用 `monthly_net(..., strict=False)`、`compute_net_change(..., strict=False)`、`rolling_net_3m(..., strict=False)`（`SAFE_AVAILABLE_AT_AMBIGUOUS` 自然上抛 Fail-Closed）；`safe_status`：三路三指标全 `ok` → `"ok"`；至少一路 `monthly_net` 为 `ok` → `"partial"`；否则 → `"blocked"`；**严禁出现「净收款减净结汇」列**。
  - **YIELD 域**（`CN10Y`/`US10Y`）：
    - 未传 `yield_batches` → `yield_status = "omitted"`，6 列全 `NULL`；
    - 传入 `yield_batches` → 调用 `monthly_spread(m, as_of=cutoff, strict=False)` 与 `compute_spread_change(m, as_of=cutoff, strict=False)`；
    - 若两者任一 `blocker_code` 属于 `{CODE_YIELD_SPREAD_AMBIGUOUS, CODE_OBSERVATION_INVALID}` → **立即上抛 `ViewError(code, detail)`**（Fail-Closed）；
    - 若 `spread_status == "ok"`：`yield_common_date = date.fromisoformat(spread["common_observation_date"])`，填 `cn_10y_pct`、`us_10y_pct`、`cn_us_10y_spread_bp`；若 `change_status == "ok"` 填 `cn_us_10y_spread_change_bp` 且 `yield_status = "ok"`、`yield_blocker_code = None`，否则 `cn_us_10y_spread_change_bp = None`、`yield_status = "partial"`、`yield_blocker_code = change["blocker_code"]`；
    - 若 `spread_status != "ok"`（如 `CALENDAR_UNCOVERED` / `OBSERVATION_MISSING` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED`）：4 个数值列全 `NULL`，`yield_common_date` 取 `date.fromisoformat(spread["common_observation_date"])`（日历未覆盖时自然为 `None`），`yield_status = "blocked"`、`yield_blocker_code = spread["blocker_code"]`，绝不跨日拼值。
- **有限性与 `-0.0 -> 0.0` 校验**：所有 `DOUBLE` 列落表前经 `_sanitize_float(val, col)`：非有限浮点（`NaN`/`Inf`）或 `bool` 立即抛 `ViewError(CODE_WORKSPACE_NON_FINITE, ...)`；`val == 0.0` 归一为正零 `0.0`。
- **精确 31 列清单与 SQL 类型（`RMB_FX_MONTHLY_COLUMNS`）**：

| # | 列名 | SQL 类型 | 推导口径 |
|---:|---|---|---|
| 1–3 | `report_month`, `base_month`, `as_of` | `DATE`, `DATE`, `VARCHAR` | 报告月初 `M`、上月初 `M-1`、当月求值截面 ISO-8601 |
| 4–6 | `fx_status`, `safe_status`, `yield_status` | `VARCHAR` ×3 | `ok`/`partial`/`blocked`（SAFE/YIELD 另含 `omitted`） |
| 7–9 | `usd_cny_level`, `usd_cny_rmb_appreciation_pct`, `usd_cny_self_mom_pct` | `DOUBLE` ×3 | `fx.usd_cny` 点位、人民币升贬值（`base/current - 1` ×100）、原始报价环比 |
| 10–12 | `usd_cnh_level`, `usd_cnh_rmb_appreciation_pct`, `usd_cnh_self_mom_pct` | `DOUBLE` ×3 | `fx.usd_cnh` 点位、人民币升贬值、原始报价环比 |
| 13–16 | `cfets_level`, `cfets_official_mom_pct`, `cfets_self_mom_pct`, `cfets_reconciliation_diff_pp` | `DOUBLE` ×4 | `cfets.rmb_index` 点位、官方公告环比、自算环比、有符号勾稽差值 `self - official` |
| 17–19 | `safe_conv_customer_net_mn`, `safe_conv_customer_net_change_mn`, `safe_conv_customer_rolling_3m_mn` | `DOUBLE` ×3 | 代客结售汇：当月净额、较上月变动、连续 3 月滚动净额 |
| 20–22 | `safe_conv_all_net_mn`, `safe_conv_all_net_change_mn`, `safe_conv_all_rolling_3m_mn` | `DOUBLE` ×3 | 全口径结售汇：当月净额、较上月变动、连续 3 月滚动净额 |
| 23–25 | `safe_cb_customer_net_mn`, `safe_cb_customer_net_change_mn`, `safe_cb_customer_rolling_3m_mn` | `DOUBLE` ×3 | 代客涉外收付款：当月净额、较上月变动、连续 3 月滚动净额 |
| 26–31 | `yield_common_date`, `cn_10y_pct`, `us_10y_pct`, `cn_us_10y_spread_bp`, `cn_us_10y_spread_change_bp`, `yield_blocker_code` | `DATE`, `DOUBLE` ×4, `VARCHAR` | 共同观测日、中债 10Y、美债 10Y、利差 `(CN-US)*100`、利差变动、阻断码 |

---

## 5. Part C：D6d PR #20 复审 3 条 Suggestion 收口设计

| 项 | 文件与精确锚点 | 精确改法 | 附录 A 位移与零回归说明 |
|---|---|---|---|
| **Suggestion #2** | `src/domains/rmb_fx/gates.py:377` | `if quote_ts.utcoffset() != tz.utcoffset(quote_ts):` → `if quote_ts.utcoffset() != quote_ts.astimezone(tz).utcoffset():` | **0 行数变化，0 位移**；与 `onoffshore_adapter.py:286` 完全一致；`America/New_York` 秋季回拨 `2026-11-01T01:30:00-05:00` 与 `-04:00` 均通过，非法 `-03:00` 仍抛 `GateError("FIELD_INVALID")`；对既有无 DST 用例零回归。 |
| **Suggestion #3** | `src/domains/rmb_fx/onoffshore_adapter.py:606-649` | 在 `load()` 开头增 `new_registry: list[BatchRef] = []`（+1 行）；首轮 `for path in paths:` 内 `loaded = load_batch(path)` 与作用域校验后直接 `new_registry.append(BatchRef(dataset=loaded.manifest.dataset, batch_id=loaded.manifest.batch_id, manifest_sha256=_manifest_sha(path)))`（6 行）；删除 `L644` 二次 `load_batch(path)`，将 `L639-648` 替换为原子三赋值 `self._rows = rows; self._releases = releases; self._registry = tuple(new_registry)`（-7 行）。 | 净行数变化 **0 行**（`spread_at` 保持 `L696-707`、`spreads_in_window` 保持 `L709-717`，若格式化导致 ±1 行变化须按最终 AST 同步附录 A）；`load_batch` 每批仅调用 1 次；失败不污染旧状态与 `registry`；既有 14 条 `test_d6d_*` 零回归。 |
| **Suggestion #4** | `src/domains/rmb_fx/parquet_batch.py:193` | `# 这四类对象是"观测"...` → `# 这五类对象是"观测"...` | **0 行数变化，0 位移**；纯注释同步，零行为变更。 |

---

## 6. 测试计划与精确计数推算

### 6.1 新增 `tests/test_rmb_fx_workspace_views.py`（12 条 `test_d7a_*`）

**硬约束**：模块顶层**仅**导入标准库、`duckdb` 与 `pytest`；全部 `src.domains.rmb_fx.*` 通过 `_mod(name)`（`importlib.import_module`）在测试体内延迟导入，确保负向对照 A 移除 `workspace_views.py` 时 **0 collection error**。全部合成批次在 `tmp_path` 现场构建，零外网调用、零私有路径字面量。

| # | 用例名 | 核心覆盖与断言要点 |
|---:|---|---|
| 1 | `test_d7a_macro_observations_view_joins_series_and_release_audit_columns` | 校验 `VIEW_MACRO_OBSERVATIONS`、精确 26 列名与 DuckDB SQL 类型（时间字段为 `VARCHAR`、`value` 为 `DOUBLE`）；核对 `macro.series` 元数据（含 `tenor` 有值与 `None`）及 `core.release` 9 审计列 1:1 联结基数；1–2 月合并期与 2 月单月同表原样保留 |
| 2 | `test_d7a_macro_observations_without_series_batches_and_unregistered_series_preserved` | `series_batches=None` 时 9 元数据列为 `NULL` 且全行保留；提供部分 `series_batches` 时未登记序列绝不静默丢弃或覆写原值（元数据列为 `NULL`）；`require_series_coverage=True` 时对未登记序列抛 `CODE_WORKSPACE_DATA_CONFLICT` |
| 3 | `test_d7a_query_macro_observations_as_of_versioning_withdrawn_and_combined_period` | 多版本演进（未发布空 → v1 → v2 修订 → v3 `withdrawn` 保留 `status="withdrawn"` 且 `value=None` 绝不复活旧值）；`suppressed` 保留 `value=None`；1–2 月合并期独立选版；验证 `series_ids` 过滤、升序排序、精确 26 键与 naive `as_of` 抛 `CODE_WORKSPACE_AS_OF_NAIVE` |
| 4 | `test_d7a_query_macro_observations_as_of_same_instant_ambiguous_fail_closed` | 同 `available_at`（含跨时区等价 `+08:00` vs `Z`）异载荷抛 `VersionOrderUnverified`（`code == "VERSION_ORDER_UNVERIFIED"`），绝不按 `release_id DESC` 择真；同 `available_at` 同内容签名不误报冲突 |
| 5 | `test_d7a_rmb_fx_monthly_4month_wide_view_and_sql_contract` | 连续 4 月（`2026-07..2026-10`）合成 FX + SAFE + Yield 批次构建 `rmb_fx_monthly`：校验精确 31 列、按 `report_month ASC`、不含「净收款减净结汇」列；第 1–2 月 `rolling_3m_mn` 为 `NULL`（`safe_status="partial"`），第 3–4 月精准产出 3 月滚动净额（`safe_status="ok"`）；SQL 核对双边人民币升贬值公式、CFETS 官方环比与有符号勾稽差值、三路独立 SAFE、共同观测日利差及 `-0.0` 正零归一；对比默认无前视 `as_of=None` 与显式统一 `as_of` |
| 6 | `test_d7a_rmb_fx_monthly_optional_yield_omitted_and_optional_safe_omitted` | 核验 D7a-3：仅 FX+SAFE（`yield_batches=None`）时 `yield_status == "omitted"` 且 6 利差列全 `NULL`；仅 FX（`safe_batches=None, yield_batches=None`）时 `safe_status == "omitted"` 且 9 SAFE 列全 `NULL` |
| 7 | `test_d7a_rmb_fx_monthly_yield_missing_quote_and_calendar_uncovered_no_cross_date_stitch` | 中美 10Y 错日有报价（共同日缺报价）→ 4 数值列全 `NULL`、`yield_status == "blocked"`、`yield_blocker_code == "OBSERVATION_MISSING"`（绝不跨日拼值）；债市日历未覆盖 → `yield_common_date` 与数值全 `NULL`、`yield_blocker_code == "CALENDAR_UNCOVERED"` |
| 8 | `test_d7a_rmb_fx_monthly_unresolved_version_conflict_fail_closed` | 分别注入 FX / SAFE / Yield 同 `available_at` 异载荷，断言 `build_rmb_fx_monthly` 分别抛 `ViewError`（`FX_AVAILABLE_AT_AMBIGUOUS` / `SAFE_AVAILABLE_AT_AMBIGUOUS` / `YIELD_SPREAD_AMBIGUOUS`），绝不静默降级 |
| 9 | `test_d7a_rmb_fx_monthly_months_and_as_of_validation` | `months` 为空、归一后重复（如 `10-01` 与 `10-15`）、乱序/降序、含 `datetime` 均抛 `CODE_WORKSPACE_MONTHS_INVALID`；合法非月初升序日期正确归一月初；naive `as_of` 抛 `CODE_WORKSPACE_AS_OF_NAIVE` |
| 10 | `test_d7a_workspace_rejects_staging_report_layer_parent_scan_and_wrong_scope` | 拒 `.staging-*`（`CODE_WORKSPACE_BATCH_NOT_COMMITTED`）、拒报告层目录与产物（`CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN`）、传父目录不自动发现（`BatchReadError("MANIFEST_MISSING")`）、越界 Canonical 对象（`CODE_WORKSPACE_SCOPE_UNSUPPORTED`） |
| 11 | `test_d7a_workspace_batch_ref_registry_cross_batch_conflict_and_atomic_rollback` | `BatchRef`+`batch_dirs` 正常登记与不可变 `registry`；篡改清单或身份不符抛 `CODE_WORKSPACE_REGISTRY_MISMATCH`；跨批 `release_id`/`macro.series`/`macro.observation` 冲突抛 `CODE_WORKSPACE_DATA_CONFLICT` 且回滚保持旧视图与 `registry` 不变 |
| 12 | `test_d7a_workspace_zero_write_context_manager_close_and_dependency_boundary` | 前后快照对比全部输入批次目录文件列表与内容哈希（严格零写入）；验证 `with` 上下文自动关闭（关闭后抛 `CODE_WORKSPACE_CLOSED`）及外部 `conn` 不被误关；AST 核验 `workspace_views.py` 零导入报告/渲染/政策/网络库且不引用 `ViewStore.select_as_of` 或 `ROW_NUMBER` |

### 6.2 追加 `tests/test_rmb_fx_safe_monthly.py`（末尾追加 5 条 `test_d7a_*`，既有 15 条零改动）

| # | 用例名 | 核心覆盖与断言要点 |
|---:|---|---|
| 1 | `test_d7a_rolling_net_3m_cross_year_sign_flip_and_zero_normalization` | 跨年窗口 `2025-11..2026-01`（入参 `2026-01-15` 归一）、跨零正负相抵、`0.0` 正零归一（无 `-0.0`）、`rolling_avg_3m_mn = rolling_net_3m_mn / 3.0`、覆盖 `CONVERSION` 与 `CROSSBORDER` 双对象 |
| 2 | `test_d7a_rolling_net_3m_unified_as_of_cutoff_and_revision_isolation` | 同一 `as_of` 截面下三期协同取值：早截面隔离未来修订（无前视偏差），晚截面反映历史修订；缺省 `as_of=None` 统一用 `month_window(M).cutoff` |
| 3 | `test_d7a_rolling_net_3m_blocks_missing_withdrawn_suppressed_and_pair_incomplete` | 任一月 `missing` / `withdrawn`（含先 `reported` 后 `withdrawn` 不复活） / `suppressed` / 单边缺失均阻断（`rolling_status="blocked"`、`rolling_net_3m_mn=None`、`rolling_avg_3m_mn=None`、`rolling_source=None`），绝不输出 1–2 月残缺加总，`monthly_nets` 仍保留成功月净额 |
| 4 | `test_d7a_rolling_net_3m_strict_mode_and_earliest_blocker_selection` | 多月同时阻断时精准选择按时间最早的阻断月份与对应错码；`strict=True` 抛 `ViewError(blocker_code, blocker_detail)` |
| 5 | `test_d7a_rolling_net_3m_same_instant_ambiguous_naive_as_of_and_scope_guard` | 窗口内任一月同刻异载荷抛 `SAFE_AVAILABLE_AT_AMBIGUOUS`（`strict=False` 仍抛）；naive `as_of` 抛 `AS_OF_NAIVE`；非法 `object_name` 抛 `SAFE_SCOPE_UNSUPPORTED` |

### 6.3 追加 `tests/test_rmb_fx_onoffshore_adapter.py`（末尾追加 2 条 `test_d7a_*`，既有 14 条零改动）

| # | 用例名 | 核心覆盖与断言要点 |
|---:|---|---|
| 1 | `test_d7a_check_fx_intraday_row_accepts_dst_fallback_both_offsets_and_rejects_invalid_offset` | `America/New_York` 秋季回拨 `2026-11-01T01:30:00-05:00` 与 `-04:00` 均通过 `gates.check_fx_intraday_row`（并走通归档解析与发布），非法 `-03:00` 仍抛 `GateError("FIELD_INVALID")` |
| 2 | `test_d7a_onoffshore_store_load_reads_each_batch_once_and_swaps_atomically` | `monkeypatch` 计数确认 `OnOffshoreSpreadStore.load([b1, b2])` 仅调用 `load_batch` **2 次**（每批 1 次）；失败加载不污染旧 `_rows`/`_releases`/`registry` |

### 6.4 十一组测试预期计数更新表

| 组别 | 测试范围 | `fcd672f4` 起点 | 本轮新增 | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py`（零改动） | 7 | +0 | **7** |
| ② | `tests/test_rmb_fx_renderer.py`（零改动） | 20 | +0 | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py`（零改动） | 39 | +0 | **39** |
| ④ | 既有定向（`fx_monthly` + `monthly` + `parquet`，零改动） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_spec_traceability.py`（零改动） | 12 | +0 | **12** |
| ⑥ | `tests/test_rmb_fx_fx_adapter.py`（零改动） | 19 | +0 | **19** |
| ⑦ | `tests/test_rmb_fx_safe_adapter.py`（零改动） | 19 | +0 | **19** |
| ⑧ | `tests/test_rmb_fx_macro_adapter.py`（零改动） | 18 | +0 | **18** |
| ⑨ | `tests/test_rmb_fx_onoffshore_adapter.py`（Part C 追加 `+2`） | 14 | **+2** | **16** |
| 专项 A | `tests/test_rmb_fx_safe_monthly.py`（Part A 追加 `+5`） | 15 | **+5** | **20** |
| 专项 B | **新增**：`tests/test_rmb_fx_workspace_views.py`（Part B `+12`） | 0 | **+12** | **12** |
| ⑩ | `tests/test_rmb_fx_*.py`（CI Step 6） | 381 | **+19** | **400** |
| ⑪ | `tests/` 全量（CI Step 7，含 25 条非 `rmb_fx` 用例） | 406 | **+19** | **425** |

自洽校验：`2 + 5 + 12 = 19`；`381 + 19 = 400`；`406 + 19 = 425`；`425 - 400 = 25`。

---

## 7. 负向对照方案（三组独立 `mktemp -d` 副本，保留真实 `$?`）

全部负向对照严禁修改主工作区文件、严禁使用管道掩盖 `pytest` 退出码（不得 `pytest ... | tail` 后取 `$?`），统一采用独立 `mktemp -d` 副本并在结束时 `rm -rf` 清理：

### 7.1 对照 A：删除 `workspace_views.py` + 回退 `safe_view.py` 至 `fcd672f4`

```bash
TMP_A=$(mktemp -d /tmp/negctl_d7a_a.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_A"/
rm -f "$TMP_A/src/domains/rmb_fx/workspace_views.py"
git -C "$TMP_A" checkout fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd -- src/domains/rmb_fx/safe_view.py

docker run --rm --network none -v "$TMP_A":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_workspace_views.py tests/test_rmb_fx_safe_monthly.py"
NEGCTL_A_EXIT=$?
echo "NEGCTL_A_EXIT=$NEGCTL_A_EXIT"
rm -rf "$TMP_A"
```

- **期望输出**：精确 **`17 failed, 15 passed`**（`0 skipped, 0 errors`，**0 collection error**），**`NEGCTL_A_EXIT=1`**——`test_rmb_fx_workspace_views.py` 全部 12 条 `test_d7a_*` 失败，`test_rmb_fx_safe_monthly.py` 既有 15 条全部通过、新增 5 条 `test_d7a_*` 精准失败。

### 7.2 对照 B：回退 `gates.py` 与 `onoffshore_adapter.py` 至 `fcd672f4`

```bash
TMP_B=$(mktemp -d /tmp/negctl_d7a_b.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_B"/
git -C "$TMP_B" checkout fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd -- \
  src/domains/rmb_fx/gates.py src/domains/rmb_fx/onoffshore_adapter.py

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_onoffshore_adapter.py"
NEGCTL_B_EXIT=$?
echo "NEGCTL_B_EXIT=$NEGCTL_B_EXIT"
rm -rf "$TMP_B"
```

- **期望输出**：精确 **`2 failed, 14 passed`**（`0 skipped, 0 errors`），**`NEGCTL_B_EXIT=1`**——既有 14 条 `test_d6d_*` 全部通过，新增 2 条 Part C 收口 `test_d7a_*` 精准失败。

### 7.3 对照 C：回退 `docs/spec/unified_spec_v1_1.md` 至 `fcd672f4`

```bash
TMP_C=$(mktemp -d /tmp/negctl_d7a_c.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_C"/
git -C "$TMP_C" checkout fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd -- docs/spec/unified_spec_v1_1.md

docker run --rm --network none -v "$TMP_C":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"
NEGCTL_C_EXIT=$?
echo "NEGCTL_C_EXIT=$NEGCTL_C_EXIT"
rm -rf "$TMP_C"
```

- **期望输出**：精确 **`2 failed, 10 passed`**（`0 skipped, 0 errors`，**`NEGCTL_C_EXIT=1`**），精准失败于：
  1. `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（捕获缺失新模块 `workspace_views.py`）；
  2. `test_d5_1_ast_error_codes_bidirectional_parity`（捕获 `workspace_views.py` 11 个 `CODE_WORKSPACE_*` 未在附录 A 登记）。
  （若 `onoffshore_adapter.py` `load()` 格式化导致 `spread_at` 向上位移至 `L696` 之前，则 `test_d5_1_appendix_a_symbol_and_range_hits` 亦会失败变为 `3 failed, 9 passed`，同样 `NEGCTL_C_EXIT=1`。）

---

## 8. 规范同步清单（`docs/spec/unified_spec_v1_1.md`）

### 8.1 正文最小同步（不改既有 Phase 1a 业务口径）

1. **§2.2（现 `L47`、`L52`）**：
   - 只读分析/选版层代表模块补充 `workspace_views.py`；
   - 文件总数更新为 `（20 个文件，含 Phase 1b 纯离线归档解析适配器 5 个、只读分析视图层 1 个）`。
2. **§2.2.1（现 `L58-63`）**：
   - `parquet_batch.py:512` 保持不变；补充一句说明：`workspace_views.py` 仅在内存 DuckDB 注册只读 SQL 视图，不写盘、拒 `.staging-*` 与报告层目录。
3. **§2.3（现 `L67`）**：
   - 明确 `workspace_views.py` 属只读分析层，禁止导入 `report_snapshot` / `renderer` / `policy_events` 或网络库，禁止调用已废弃的 `ViewStore.select_as_of()`。
4. **§6（现 `L193-194`）**：
   - 补充 `SafeStore.rolling_net_3m` 统一截面连续 3 月滚动净额（Fail-Closed，缺任一月不拼凑残缺加总）及宽视图三路独立分列合规声明。
5. **新增 §8.3.2（位于 `L266` 之后、`L268` 分隔线之前）**：
   - 标题 `### 8.3.2 Phase 1b 只读 DuckDB 分析视图与 SAFE 滚动三个月净额进展（Task D7a，纯离线）`；
   - 显式记载 `SafeStore.rolling_net_3m`、`workspace_views.py`（`WorkspaceViews`、`VIEW_MACRO_OBSERVATIONS`、`VIEW_RMB_FX_MONTHLY`、`build_macro_observations`、`query_macro_observations_as_of`、`build_rmb_fx_monthly`、26 列长视图 + 31 列宽视图、D7a-1/D7a-2/D7a-3 口径）与 Part C 3 条 D6d 复审收口；维持外网抓取/生产写入/镜像/调度「仍未授权」声明。

### 8.2 附录 A 新增 20 行清单与分类精确计数（`345 → 365`）

**新增 20 行（`<l>` / `<s-e>` 于代码定稿后按最终 AST 精确填入，追加于表末 `L620` 后）**：

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处模板 |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/workspace_views.py` | 面向工作区的纯离线只读 DuckDB 分析视图层（`macro_observations` 长视图与 `rmb_fx_monthly` 宽视图） | `src/domains/rmb_fx/workspace_views.py:1` |
| 对象与字段 | §2 | `MACRO_OBSERVATIONS_COLUMNS`（26 列） | `series_id`:VARCHAR、`period_start`:DATE、`period_end`:DATE、`observation_date`:DATE、`value`:DOUBLE、`status`:VARCHAR、`source_locator`:VARCHAR、`release_id`:VARCHAR、`label_zh`:VARCHAR、`economy`:VARCHAR、`theme`:VARCHAR、`frequency`:VARCHAR、`measure`:VARCHAR、`unit`:VARCHAR、`seasonal_adjustment`:VARCHAR、`provider`:VARCHAR、`tenor`:VARCHAR、`available_at`:VARCHAR、`availability_basis`:VARCHAR、`published_date`:DATE、`published_at`:VARCHAR、`first_seen_at`:VARCHAR、`source_vintage`:VARCHAR、`source_url`:VARCHAR、`raw_uri`:VARCHAR、`raw_sha256`:VARCHAR | `src/domains/rmb_fx/workspace_views.py:<s-e>` |
| 对象与字段 | §2 | `RMB_FX_MONTHLY_COLUMNS`（31 列） | `report_month`:DATE、`base_month`:DATE、`as_of`:VARCHAR、`fx_status`:VARCHAR、`safe_status`:VARCHAR、`yield_status`:VARCHAR、`usd_cny_level`:DOUBLE、`usd_cny_rmb_appreciation_pct`:DOUBLE、`usd_cny_self_mom_pct`:DOUBLE、`usd_cnh_level`:DOUBLE、`usd_cnh_rmb_appreciation_pct`:DOUBLE、`usd_cnh_self_mom_pct`:DOUBLE、`cfets_level`:DOUBLE、`cfets_official_mom_pct`:DOUBLE、`cfets_self_mom_pct`:DOUBLE、`cfets_reconciliation_diff_pp`:DOUBLE、`safe_conv_customer_net_mn`:DOUBLE、`safe_conv_customer_net_change_mn`:DOUBLE、`safe_conv_customer_rolling_3m_mn`:DOUBLE、`safe_conv_all_net_mn`:DOUBLE、`safe_conv_all_net_change_mn`:DOUBLE、`safe_conv_all_rolling_3m_mn`:DOUBLE、`safe_cb_customer_net_mn`:DOUBLE、`safe_cb_customer_net_change_mn`:DOUBLE、`safe_cb_customer_rolling_3m_mn`:DOUBLE、`yield_common_date`:DATE、`cn_10y_pct`:DOUBLE、`us_10y_pct`:DOUBLE、`cn_us_10y_spread_bp`:DOUBLE、`cn_us_10y_spread_change_bp`:DOUBLE、`yield_blocker_code`:VARCHAR | `src/domains/rmb_fx/workspace_views.py:<s-e>` |
| 枚举与常量 | §2 | `VIEW_MACRO_OBSERVATIONS` | `macro_observations`（宏观观测全版本只读长视图名） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 枚举与常量 | §2 | `VIEW_RMB_FX_MONTHLY` | `rmb_fx_monthly`（人民币汇率与供求月报只读宽视图名） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_BATCH_SET_INVALID` | `WORKSPACE_BATCH_SET_INVALID`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_BATCH_NOT_COMMITTED` | `WORKSPACE_BATCH_NOT_COMMITTED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN` | `WORKSPACE_REPORT_LAYER_FORBIDDEN`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_REGISTRY_MISMATCH` | `WORKSPACE_REGISTRY_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_SCOPE_UNSUPPORTED` | `WORKSPACE_SCOPE_UNSUPPORTED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_DATA_CONFLICT` | `WORKSPACE_DATA_CONFLICT`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_MONTHS_INVALID` | `WORKSPACE_MONTHS_INVALID`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_AS_OF_NAIVE` | `WORKSPACE_AS_OF_NAIVE`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_VIEW_NOT_BUILT` | `WORKSPACE_VIEW_NOT_BUILT`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_NON_FINITE` | `WORKSPACE_NON_FINITE`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 错码 | §7 | `CODE_WORKSPACE_CLOSED` | `WORKSPACE_CLOSED`（受控错码常量） | `src/domains/rmb_fx/workspace_views.py:<l>` |
| 公式与门禁 | §6 | `SafeStore.rolling_net_3m` | SAFE 连续 3 个月滚动净额与均值派生（统一 `as_of` 截面、Fail-Closed 绝不拼凑残缺加总） | `src/domains/rmb_fx/safe_view.py:<s-e>` |
| 公式与门禁 | §8 | `WorkspaceViews.build_macro_observations` | 只读加载 `macro.observation`/`core.release`/可选 `macro.series` 并注册 26 列 `macro_observations` 视图 | `src/domains/rmb_fx/workspace_views.py:<s-e>` |
| 公式与门禁 | §8 | `WorkspaceViews.query_macro_observations_as_of` | 复用 `versioning.select_as_of` 按 `as_of` 选版（撤回不复活、同刻异载荷抛 `VERSION_ORDER_UNVERIFIED`） | `src/domains/rmb_fx/workspace_views.py:<s-e>` |
| 公式与门禁 | §8 | `WorkspaceViews.build_rmb_fx_monthly` | 串联 FX/SAFE/YIELD 只读链路注册 31 列 `rmb_fx_monthly` 宽视图（无前视默认截面、同刻冲突 Fail-Closed） | `src/domains/rmb_fx/workspace_views.py:<s-e>` |

**同步后精确分类计数**：

| 类别 | `fcd672f4` 基线 | 本轮新增 | 同步后总数 | 说明 |
|---|---:|---:|---:|---|
| `模块路径` | 19 | **+1** | **20** | 新增 `workspace_views.py` |
| `对象与字段` | 30 | **+2** | **32** | 新增 `MACRO_OBSERVATIONS_COLUMNS`、`RMB_FX_MONTHLY_COLUMNS` |
| `枚举与常量` | 40 | **+2** | **42** | 新增 `VIEW_MACRO_OBSERVATIONS`、`VIEW_RMB_FX_MONTHLY` |
| `错码` | 209 | **+11** | **220** | 新增 `workspace_views.py` 11 个 `CODE_WORKSPACE_*`（`safe_view.py` 维持 15、`gates.py` 维持 26、`parquet_batch.py` 维持 27、`onoffshore_adapter.py` 维持 0） |
| `公式与门禁` | 47 | **+4** | **51** | 新增 `SafeStore.rolling_net_3m` 与 `WorkspaceViews` 3 个主方法 |
| **合计** | **345** | **+20** | **365** | `20 + 32 + 42 + 220 + 51 = 365`，要求 `suggest_appendix_updates(...) == []` |

**既有行号位移核对**：`safe_view.py` 既有 17 行、 `gates.py` 既有 28 行、`parquet_batch.py` 既有 36 行均 **0 位移**；`onoffshore_adapter.py` 按 §5 净 0 行改法保持 **0 位移**（若实现时有 ±1 行变动，须按最终 AST 同步 `spread_at` / `spreads_in_window` 行段）。

---

## 9. 验收标准（AC-1 ~ AC-12，编号冻结）

`report.md` **必须严格逐条沿用 `AC-1` ~ `AC-12` 原始编号**（禁止改号、合并、删减或重排），每条须附真实可复现命令与输出证据：

- **AC-1（路径范围与既有测试零放宽）**：`git diff --name-only fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd..HEAD` 仅落于 §2.1 允许 10 处路径（且 `request.md` / `plan.md` 零改动）；15 个禁改源码模块、28 个未列明既有测试文件（含 `tests/test_rmb_fx_spec_traceability.py`）、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml` 及历史 `.ai/tasks/` 全部零改动；`test_rmb_fx_safe_monthly.py` 既有 15 条与 `test_rmb_fx_onoffshore_adapter.py` 既有 14 条断言零放宽；`workspace_views.py` 零导入 `report_snapshot`/`renderer`/`policy_events`/网络库且不调用 `ViewStore.select_as_of()` 或 `ROW_NUMBER()`。
- **AC-2（三项决策 D7a-1 ~ D7a-3 落地）**：D7a-1 `rolling_net_3m` 复用既有 `CODE_SAFE_OBSERVATION_*`/`CODE_SAFE_PAIR_INCOMPLETE`（`safe_view.py` 维持 15 错码）；D7a-2 `workspace_views.py` 复用 `ViewError` 并定义 11 个 `CODE_WORKSPACE_*` 顶层常量；D7a-3 缺 `yield_batches` 时 `yield_status="omitted"`、利差列全 `NULL`（缺 `safe_batches` 时 `safe_status="omitted"`、SAFE 列全 `NULL`）。
- **AC-3（Part A 滚动净额）**：`SafeStore.rolling_net_3m` 通过全部 5 条 `test_d7a_*` 回归：跨年窗口 `2025-11..2026-01`、跨零相加、`-0.0 → 0.0` 归零、统一 `as_of` 截面隔离未来修订、任一月 `missing`/`withdrawn`/`suppressed`/单边缺失均 Fail-Closed 阻断不拼凑残缺加总、`strict=True` 抛精确 `ViewError`、同刻异载荷抛 `SAFE_AVAILABLE_AT_AMBIGUOUS`、naive `as_of` 抛 `AS_OF_NAIVE`。
- **AC-4（Part B 长视图 `macro_observations`）**：精确 26 列与 SQL 类型（时间字段为带偏移 ISO-8601 `VARCHAR`），正确联结 `macro.series`（含 `tenor`）与 `core.release`（含 `source_vintage` 等 9 审计列），无 `series_batches` 或未登记序列不丢行不覆写原值；`query_macro_observations_as_of` 复用 `versioning.select_as_of`，撤回保留 `withdrawn` 且 `value=None` 绝不复活、同刻异载荷抛 `VersionOrderUnverified`、1–2 月合并期原样保留。
- **AC-5（Part B 宽视图 `rmb_fx_monthly`）**：精确 31 列、按 `report_month ASC`、不含「净收款减净结汇」列；4 月合成回填前 2 月 `rolling_3m_mn` 为 `NULL`、第 3–4 月精准产出 3 月滚动净额；SQL 核对双边人民币升贬值公式、CFETS 官方环比与有符号勾稽差值、三路独立 SAFE、共同观测日利差及缺报价/日历未覆盖 `NULL` 披露（不跨日拼值）；三域未解决版本冲突全部 Fail-Closed 抛出；`months` 空/重复/乱序/非纯 `date` 与 naive `as_of` 均拦截；有限性校验与 `-0.0 → 0.0` 归零生效。
- **AC-6（Part B 只读安全边界与生命周期）**：仅接受显式目录/`BatchRef`，拒 `.staging-*`（`CODE_WORKSPACE_BATCH_NOT_COMMITTED`）、拒报告层目录与产物（`CODE_WORKSPACE_REPORT_LAYER_FORBIDDEN`）、拒父目录自动发现（`MANIFEST_MISSING`）、`BatchRef` 防篡改（`CODE_WORKSPACE_REGISTRY_MISMATCH`）、跨批冲突回滚保旧态（`CODE_WORKSPACE_DATA_CONFLICT`）；对源批次目录严格零写入；上下文管理与 `close()` 行为正确（外部 `conn` 不误关）。
- **AC-7（D6d 复审 3 条收口）**：`gates.py:377` 改为 `quote_ts.astimezone(tz).utcoffset()`，`America/New_York` 回拨 `-05:00` 与 `-04:00` 均通过、非法 `-03:00` 被拒；`onoffshore_adapter.py` `OnOffshoreSpreadStore.load` 经 monkeypatch 证实每批仅调用 `load_batch` 1 次并原子替换状态；`parquet_batch.py:193` 注释更新为「这五类对象」；既有测试零回归。
- **AC-8（负向对照 A / B / C 精准生效）**：在独立 `mktemp -d` 副本执行且不掩盖 `$?`、用后自动清理：对照 A 精确 `17 failed, 15 passed`（`NEGCTL_A_EXIT=1`，0 collection error）；对照 B 精确 `2 failed, 14 passed`（`NEGCTL_B_EXIT=1`）；对照 C 精确 `2 failed, 10 passed`（或 `3 failed, 9 passed`，`NEGCTL_C_EXIT=1`）。
- **AC-9（规范追踪全绿）**：`docs/spec/unified_spec_v1_1.md` 完成正文与附录 A 更新（总行 `345 → 365`，分类 `20 / 32 / 42 / 220 / 51`），`tests/test_rmb_fx_spec_traceability.py` 零改动精确 `12 passed` 且 `suggest_appendix_updates(...) == []`。
- **AC-10（本地十一组隔离全绿）**：在冻结镜像 `--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp` 下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`，精确计数：`7 / 20 / 39 / 71 / 12 / 19 / 19 / 18 / 16` + 专项 `20 / 12` + `tests/test_rmb_fx_*.py` **400** / `tests/` 全量 **425**。
- **AC-11（全量脱敏红线零命中）**：全部新增/修改实现与测试文件、`docs/spec/unified_spec_v1_1.md`、`git diff fcd672f4..impl_sha` 以及本轮 `request.md` / `plan.md` / `report.md` 经 `check_redaction` 扫描均为 `[]`。
- **AC-12（双绿 CI、交付拆分与 append-only 回填）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`impl_sha` 与 `report_sha` 严格分离；`report.md` 严格沿用 `AC-1` ~ `AC-12` 原始编号、含手写四段（`plan_decisions` / `new_modules` / `negative_control` / `deviations`），云端 CI 回填严格采用文末 append-only（禁止原地改写正文表格）；作者 `hermes <hermes@local>`，评审方 `agy <agy@local>`；合并仅在 CI 双绿与独立评审 `PASS` 且获得**用户明确授权**后执行，保留 **merge commit**（禁止 squash merge）。

---

## 10. 本地验证命令与期望输出

全部命令针对 `impl_sha` 在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`（不挂载生产数据目录）下运行：

```bash
# 0. 记录 40 位 impl_sha、改动清单与容器内依赖版本
git rev-parse HEAD
git diff --name-only fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd..HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1~9 + 专项 A/B + 10~11：十一组 + 双专项（均期望退出码 0，0 failed / 0 skipped / 0 errors）
for pair in \
  "policy_events:7:tests/test_rmb_fx_policy_events.py" \
  "renderer:20:tests/test_rmb_fx_renderer.py" \
  "report_snapshot:39:tests/test_rmb_fx_report_snapshot.py" \
  "existing_targeted:71:tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py" \
  "spec_traceability:12:tests/test_rmb_fx_spec_traceability.py" \
  "fx_adapter:19:tests/test_rmb_fx_fx_adapter.py" \
  "safe_adapter:19:tests/test_rmb_fx_safe_adapter.py" \
  "macro_adapter:18:tests/test_rmb_fx_macro_adapter.py" \
  "onoffshore_adapter:16:tests/test_rmb_fx_onoffshore_adapter.py" \
  "safe_monthly:20:tests/test_rmb_fx_safe_monthly.py" \
  "workspace_views:12:tests/test_rmb_fx_workspace_views.py" \
  "rmb_fx_all:400:tests/test_rmb_fx_*.py" \
  "tests_all:425:tests/"; do
  label=${pair%%:*}; rest=${pair#*:}; expect=${rest%%:*}; targets=${rest#*:}
  echo "=== $label (expect $expect passed) ==="
  docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
    -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
    --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
    -c "pytest -q -p no:cacheprovider $targets"
  echo "${label}_EXIT=$?"
done

# 12. 禁改边界、零网络导入与禁止依赖/SQL 写法检查
git diff --name-only fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd..HEAD -- \
  requirements.txt .github/workflows/ci.yml tests/fixtures/ \
  tests/test_rmb_fx_spec_traceability.py tests/test_rmb_fx_view.py \
  tests/test_rmb_fx_contracts.py tests/test_rmb_fx_report_snapshot.py \
  tests/test_rmb_fx_renderer.py tests/test_rmb_fx_policy_events.py \
  src/domains/rmb_fx/__init__.py src/domains/rmb_fx/contracts.py \
  src/domains/rmb_fx/versioning.py src/domains/rmb_fx/publish.py \
  src/domains/rmb_fx/view.py src/domains/rmb_fx/fx_monthly.py \
  src/domains/rmb_fx/yield_spread.py src/domains/rmb_fx/monthly.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/report_snapshot.py \
  src/domains/rmb_fx/renderer.py src/domains/rmb_fx/adapter_base.py \
  src/domains/rmb_fx/fx_adapter.py src/domains/rmb_fx/safe_adapter.py \
  src/domains/rmb_fx/macro_adapter.py
grep -rnE "socket|urllib|requests|httpx|aiohttp|\bhttp\b|report_snapshot|renderer|policy_events|ROW_NUMBER|ViewStore" \
  src/domains/rmb_fx/workspace_views.py || echo "CLEAN_WORKSPACE_DEPS"

# 13. 附录 A 365 行分类核验 + suggest_appendix_updates == [] + 全量脱敏扫描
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
expected = {"模块路径": 20, "对象与字段": 32, "枚举与常量": 42, "错码": 220, "公式与门禁": 51}
assert len(rows) == 365 and dict(counts) == expected, (len(rows), dict(counts))
ast_codes = scan_error_codes_ast(Path("src/domains/rmb_fx"))
assert len(ast_codes.get("workspace_views.py", {})) == 11
assert len(ast_codes.get("safe_view.py", {})) == 15
assert len(ast_codes.get("gates.py", {})) == 26
assert len(ast_codes.get("onoffshore_adapter.py", {})) == 0
assert sum(len(v) for v in ast_codes.values()) == 220
suggestions = suggest_appendix_updates(spec_path, Path("src/domains/rmb_fx"))
assert suggestions == [], suggestions
print("APPENDIX_OK 365 err=220 SUGGESTIONS_EMPTY")

targets = [
    spec_path,
    Path("src/domains/rmb_fx/workspace_views.py"),
    Path("src/domains/rmb_fx/safe_view.py"),
    Path("src/domains/rmb_fx/gates.py"),
    Path("src/domains/rmb_fx/onoffshore_adapter.py"),
    Path("src/domains/rmb_fx/parquet_batch.py"),
    Path("tests/test_rmb_fx_workspace_views.py"),
    Path("tests/test_rmb_fx_safe_monthly.py"),
    Path("tests/test_rmb_fx_onoffshore_adapter.py"),
    Path(".ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/request.md"),
    Path(".ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/plan.md"),
]
report = Path(".ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/report.md")
if report.is_file():
    targets.append(report)
for target in targets:
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
diff_text = subprocess.check_output(
    ["git", "diff", "fcd672f4ed68a9708276f15de0ed4f23e0e8b6fd..HEAD"], text=True
)
assert not check_redaction(diff_text), "REDACTION_HIT_IN_DIFF"
print("REDACTION_CLEAN")
'
```

---

## 11. 交付与治理纪律

1. **提交拆分**：
   - **`impl_sha`**：仅提交 9 个允许源码/测试/规范文件（`workspace_views.py`、`safe_view.py`、`gates.py`、`onoffshore_adapter.py`、`parquet_batch.py`、`test_rmb_fx_workspace_views.py`、`test_rmb_fx_safe_monthly.py`、`test_rmb_fx_onoffshore_adapter.py`、`docs/spec/unified_spec_v1_1.md`）；全部本地隔离测试与负向对照均针对 `impl_sha` 运行并记录完整 40 位 SHA；
   - **`report_sha`**：在 `impl_sha` 上单独提交 `.ai/tasks/20261216-rmb-fx-readonly-views-and-rolling-net/round-01/` 交接文档（新增 `report.md`，禁止回改 `request.md` 与 `plan.md`），保证 `git diff --name-only impl_sha..report_sha` 仅含本任务目录；
   - **CI 回填提交**：云端 Actions 跑绿后，如补充回填 CI 证据，**仅允许在 `report.md` 文末 append-only 追加**，严禁原地修改既有 AC 表格或正文。
2. **`report.md` 必备内容**：
   - 完整 40 位 `base_sha` / `impl_sha` / `report_sha`、实测容器内 `python`/`duckdb`/`pytest` 版本、全组实跑原始输出、负向对照 A/B/C 真实退出码与结果、严格沿用 `AC-1` ~ `AC-12` 的逐条对账表；
   - 必须包含 4 个具名手写段：`plan_decisions`（确认 D7a-1 ~ D7a-3）、`new_modules`（`workspace_views.py` + `safe_view.rolling_net_3m` + Part C 3 项收口 + 附录 A `345 → 365`）、`negative_control`（A/B/C 实测与预期对账）、`deviations`（如实披露任何偏差，无则显式写「无」）。
3. **评审与合并**：
   - 推送 `feat/rmb-fx-readonly-views-and-rolling-net` 并创建面向 `main` 的 PR；
   - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿，计数 `400 passed` / `425 passed` 精确一致），经独立评审方 `agy` 核验并给出 `PASS` 后，**须经用户明确授权方可合并**，合并必须保留 **merge commit**（禁止 squash merge；若为 draft PR 须先经 GraphQL `markPullRequestReadyForReview` 转 ready）。
