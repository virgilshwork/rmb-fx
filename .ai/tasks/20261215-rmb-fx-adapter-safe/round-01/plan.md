# 实现计划：Phase 1b SAFE 离线解析适配器（双表 + 单位换算 + 分项/口径硬勾稽）+ D6a 复审收口（Task D6b）

---

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-safe`（Task D6b，Phase 1b 第二任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `65b03a28cfc6b98795f968e9f07876cad3e8f061`（短 SHA `65b03a28`，PR #17 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-adapter-safe` → `main` |
| Plan 生成时间 | `2026-12-15T15:04:56Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出本计划，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑，镜像内版本标为「未验证」，待执行方按第 11 节现场实测并回填） |

### 1.1 规划阶段实测仓库基线（可复现命令与真实输出）

以下基线全部在规划阶段通过只读命令于基准工作区实测取得，涉及源码签名与行号均为只读实读核实：

1. **Git 状态与基准 SHA**：
   - 命令：`git status -sb && git rev-parse HEAD`
   - 真实输出：`## main...origin/main`、`?? .ai/tasks/20261215-rmb-fx-adapter-safe/`、`65b03a28cfc6b98795f968e9f07876cad3e8f061`。
2. **源码与测试文件计数**：
   - 命令：`ls -1 src/domains/rmb_fx/*.py | wc -l && ls -1 tests/test_*.py | wc -l && ls -1 tests/test_rmb_fx_*.py | wc -l`
   - 真实输出：`16`（Phase 1a 既有 14 个核心模块 + D6a 新增 `adapter_base.py`、`fx_adapter.py`）、`27`（全部既有测试文件，其中 `test_rmb_fx_*.py` 为 `21` 个、非 `rmb_fx` 为 `6` 个）。除本轮允许最小修改的 `tests/test_rmb_fx_fx_adapter.py` 外，其余 **26 个既有测试文件**（含 `tests/test_rmb_fx_spec_traceability.py`）均严禁改动。
3. **测试收集计数基线**：
   - 命令：`PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -m pytest --collect-only -q -p no:cacheprovider ...`
   - 真实输出：`test_rmb_fx_policy_events.py` **7** / `test_rmb_fx_renderer.py` **20** / `test_rmb_fx_report_snapshot.py` **39** / `test_rmb_fx_spec_traceability.py` **12** / `test_rmb_fx_fx_adapter.py` **16**（五文件合计 `94 tests collected`）；既有定向（`fx_monthly` + `monthly` + `parquet`）`71 tests collected`；`tests/test_rmb_fx_*.py` `327 tests collected`；全量 `tests/` `352 tests collected`（非 `rmb_fx` 用例固定 25 条）。
4. **规范与脱敏基线**：
   - 命令：调用 `tests.test_rmb_fx_spec_traceability` 的 `parse_appendix_rows` / `scan_error_codes_ast` / `suggest_appendix_updates` / `check_redaction` 实测 `docs/spec/unified_spec_v1_1.md` 与 `request.md`
   - 真实输出：`SPEC_LINES: 578`、`APPENDIX_ROWS: 307`、`ERRS: []`、`COUNTS: {'模块路径': 16, '枚举与常量': 29, '对象与字段': 24, '错码': 208, '公式与门禁': 30}`、`ADAPTER_BASE_CODES: 13`、`FX_ADAPTER_CODES: 0`、`SUGGESTIONS: []`、`REQUEST_REDACTION: []`。

---

## 2. `task_summary` 与 Scope 声明

### 2.1 `task_summary`

本任务为 Phase 1b 第二任务（Task D6b），在零改动 Phase 1a 既有 14 个核心模块、零改动 `tests/test_rmb_fx_spec_traceability.py` 与零外网抓取的前提下，协同完成三块纯离线能力：

1. **Part A（SAFE 离线解析适配器）**：在 `src/domains/rmb_fx/adapter_base.py` 新增受控错码 `CODE_ADAPTER_RECONCILIATION_MISMATCH`（并删除未用 `import dataclasses`）；平铺新增 `src/domains/rmb_fx/safe_adapter.py`，仅用 Python 标准库与既有契约/门禁实现受控单位换算（`SAFE_UNIT_FACTORS` + `safe_amount_to_mn`）、SAFE 涉外收付款（`safe.crossborder_monthly`）与银行结售汇（`safe.fx_conversion_monthly`）双表 CSV/JSON 离线解析、分项总分硬勾稽（`check_safe_subitem_reconciliation`）、三口径加总硬勾稽（`check_safe_scope_reconciliation`）及标准 Parquet 批次发布封装（`PublishedSafeBatches` + `publish_safe_archive_batches`）。
2. **Part B（首个全真源结构 `official v1` 正式月报端到端闭环）**：新增 `tests/test_rmb_fx_safe_adapter.py`（15 条 `test_d6b_*` 用例，延迟导入、全 `tmp_path` 动态生成归档），覆盖单位换算、双表解析边界、硬勾稽与去重，并串联 `fx_adapter` + `safe_adapter` + `FxStore` + `SafeStore` + `report_snapshot` + `renderer`，以真实 `AvailabilityBasis.VERIFIED_DATE_ONLY`（`2026-11-16` → `2026-11-17T00:00:00+08:00`）打通 11-16 阻断 / 11-17 放行两截面与逐字节确定性闭环。
3. **Part C（D6a 复审建议 1 与建议 2 收口 + 规范 v1.1 同步）**：在 `tests/test_rmb_fx_fx_adapter.py` 收口 D6a 建议 1 并针对建议 2 补充 3 条精简回归测试；在 `src/domains/rmb_fx/fx_adapter.py` 与 `adapter_base.py` 收口 D6a 建议 2；同步更新 `docs/spec/unified_spec_v1_1.md`（§2.2 / §2.3 / §8.3.1 与附录 A `307 → 318` 条及位移行号），确保 `tests/test_rmb_fx_spec_traceability.py` 零改动 12 条全绿且 `suggest_appendix_updates(...) == []`。

### 2.2 Scope 声明（允许 / 禁止路径）

**允许改动路径（仅此 7 处）**：
1. 新增：`src/domains/rmb_fx/safe_adapter.py`
2. 最小修改：`src/domains/rmb_fx/adapter_base.py`（仅新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 与导出、更新模块文档字符串错码数 `13 → 14`、删除未用 `import dataclasses`）
3. 最小修改：`src/domains/rmb_fx/fx_adapter.py`（仅收口 D6a 建议 2：删未用 `PurePath`、`_read_tabular` 改 `enumerate(reader, start=2)`、`parse_fx_bilateral_archive` 与 `parse_trading_calendar_archive` 改逐条检查必填键、`_parse_cfets_text` 多命中同点位子句环比一致性合并校验）
4. 新增：`tests/test_rmb_fx_safe_adapter.py`
5. 最小修改：`tests/test_rmb_fx_fx_adapter.py`（仅收口 D6a 建议 1 与针对建议 2 的 3 条精简回归测试；禁止放宽既有 16 条 `test_d6a_*`）
6. 同步更新：`docs/spec/unified_spec_v1_1.md`（§2.2 / §2.3 / §8.3.1 及附录 A 新增条目与位移行号同步；不改既有 Phase 1a 业务口径）
7. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/`（仅新增 `report.md` 及后续评审产物；禁止回改 `request.md` 与本 `plan.md`）

**禁止触碰路径（硬约束）**：
- **14 个既有 Phase 1a 核心模块全部零改动**：`src/domains/rmb_fx/` 下的 `__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py` 及 `src/` 其他目录严禁任何修改。
- **除 `tests/test_rmb_fx_fx_adapter.py` 外的 26 个既有测试文件全部零改动**：特别强调 **`tests/test_rmb_fx_spec_traceability.py` 严格零改动**，`tests/fixtures/` 零改动。
- **治理与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、`Dockerfile`、`docker-compose.yml`、历史 `.ai/tasks/` 归档目录（含 D6a `report.md`）、生产数据目录与 Docker 镜像严禁触碰；严禁新增第三方依赖；严禁任何外网 HTTP/Socket I/O。

---

## 3. 三项待决项定稿（D6b-1 / D6b-2 / D6b-3）

### 3.1 D6b-1：`SAFE_UNIT_FACTORS` 允许的原始单位别名全集、归一化策略与 `conversion_basis` 模板

1. **受控只读映射结构**：
   - `SAFE_UNIT_FACTORS: Mapping[str, tuple[str, float, str]] = MappingProxyType({...})`
   - 值为三元组 `(expected_currency, factor_to_mn, conversion_basis)`，全程不可原地修改（`TypeError`）。
2. **空白与大小写归一化策略**：
   - `original_unit` 必须为非空 `str`；非 `str` 或 `strip()` 后为空一律抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`。
   - 查表键归一化函数 `_normalize_unit_key(raw: str) -> str`：`re.sub(r"\s+", " ", raw.strip()).lower()`（去除首尾空白、将内部连续空白折叠为单空格、ASCII 转小写；中文字符保持不变）。
   - Canonical 留痕字段 `original_unit` 保留原始可读文本 `raw.strip()`（非空），`conversion_basis` 固定取查表返回的稳定模板字符串。
   - 任何未命中 `SAFE_UNIT_FACTORS` 的单位（如 `"万元"`、`"元"`、`"十亿元"`、`"eur_mn"`、`"billion usd"` 等）一律 Fail-Closed 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`。
3. **允许的原始单位别名全集（4 组、共 14 个受控别名）与稳定 `conversion_basis` 模板**：

| 语义组 | 归一化查表键（全小写） | 币种约束 `expected_currency` | 换算乘数 `factor` | 稳定 `conversion_basis` 模板 |
|---|---|---|---:|---|
| 人民币亿元（4） | `"亿元"`、`"人民币亿元"`、`"yi_cny"`、`"100_mn_cny"` | `"CNY"` | `100.0` | `"1 亿元 = 100 百万 CNY"` |
| 美元亿美元（3） | `"亿美元"`、`"yi_usd"`、`"100_mn_usd"` | `"USD"` | `100.0` | `"1 亿美元 = 100 百万 USD"` |
| 人民币百万元（4） | `"百万元"`、`"人民币百万元"`、`"cny_mn"`、`"million cny"` | `"CNY"` | `1.0` | `"1 百万元 = 1 百万 CNY"` |
| 美元百万美元（3） | `"百万美元"`、`"usd_mn"`、`"million usd"` | `"USD"` | `1.0` | `"1 百万美元 = 1 百万 USD"` |

4. **币种约束与数值门禁**：
   - 行内 `currency` 须为非空 `str`（空串/非 `str` 报 `CODE_ADAPTER_VALUE_INVALID`），经 `currency.strip().upper()` 归一化后必须等于 `expected_currency`；若不一致（如 `original_unit="亿元"` 配 `currency="USD"`，或 `original_unit="亿美元"` 配 `currency="CNY"`，或未登记币种如 `"EUR"`）一律抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`。
   - 换算前/后出现 `bool`、不可解析文本、`NaN`/`Inf`、溢出或负数（`< 0.0`）一律抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；`-0.0` 归零为 `0.0`。
   - 对 `suppressed` / `withdrawn` 行，双金额列必须均为 `None`，但仍必须通过 `original_unit` 与 `currency` 查表与一致性校验并落盘非空 `original_unit` 与 `conversion_basis`，确保 Canonical 留痕无空洞。

### 3.2 D6b-2：`require_complete=True` 缺分项 / 缺口径时的受控错码

- **定稿**：统一复用 **`CODE_ADAPTER_RECONCILIATION_MISMATCH`**（`"ADAPTER_RECONCILIATION_MISMATCH"`），不额外新增仅用于缺项的重复错码，避免错码表无谓膨胀。
- **错误详情强制格式**：
  - `check_safe_subitem_reconciliation(..., require_complete=True)` 触发时，错误消息必须明确包含：
    - 分组键（`period_month`、`scope`、`currency`）；
    - 缺失项列表（如 `missing=[...]`，含缺 `parent_item` 或缺部分 `child_items`）；
    - 非 `reported` 项列表（如 `non_reported=[...]`，当某项存在但状态为 `suppressed`/`withdrawn` 时）。
  - `check_safe_scope_reconciliation(..., require_complete=True)` 触发时，错误消息必须明确包含：
    - 分组键（`period_month`、`item`、`currency`）；
    - 缺失口径列表（如 `missing=['bank_self']`）或非 `reported` 口径列表（如 `non_reported=['customer']`）。
- **与参数非法区分**：入参自身不合法（空 `rows`、跨表混入、`child_items` 为空/含重复/含 `parent_item`、`tolerance_mn < 0` 或非有限或 `bool`）仍抛 `CODE_ADAPTER_VALUE_INVALID`；同组内重复项/重复口径抛 `CODE_ADAPTER_DUPLICATE_RECORD`。

### 3.3 D6b-3：`safe.crossborder_monthly` 的 `scope` 允许值集合与非空校验

- **定稿**：定义顶层受控常量 `ALLOWED_CROSSBORDER_SCOPES: frozenset[str] = frozenset({member.value for member in Scope})`（精确等于 `frozenset({"customer", "bank_self", "all"})`），与 `contracts.Scope` 三值严格对齐，拒绝任意自由文本口径。
- **校验顺序与错误码**：
  1. `scope` 非 `str` 或 `strip()` 后为空 → 抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
  2. 归一化 `scope_norm = scope.strip().lower()` 不在 `ALLOWED_CROSSBORDER_SCOPES` 内（例如 `"corporate"`、`"domestic"`、`"代客"` 等自由文本）→ 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；
  3. 落盘时：`SafeCrossborderMonthly.scope` 存归一化字符串 `scope_norm`（满足 `contracts.py:222` `scope: str` 与 `gates.py:253` 非空校验）；`SafeFxConversionMonthly.scope` 存枚举实例 `Scope(scope_norm)`（满足 `contracts.py:262` `scope: Scope` 与 `gates.py:265` `check_enum`）。

---

## 4. Part A 接口契约与 Part C 源码改动点

### 4.1 复用既有契约与门禁的实测清单（`65b03a28` 实读核实）

| 既有模块 | 符号与实测签名 | 实测行号 | 在本任务中的角色 |
|---|---|---|---|
| `contracts.py` | `Scope`（`customer`/`bank_self`/`all`）、`ObservationStatus`（`reported`/`suppressed`/`withdrawn`）、`AvailabilityBasis`、`Release` | `L81-86`, `L38-41`, `L30-35`, `L111-126` | 口径/状态枚举与发布元数据 |
| `contracts.py` | `SafeCrossborderMonthly`（11 字段：`period_month`, `item`, `currency`, `scope`, `release_id`, `income_mn`, `expenditure_mn`, `status`, `source_locator`, `original_unit`, `conversion_basis`） | `L216-229` | `safe.crossborder_monthly` 产出契约（绝不落盘净额；`net_mn()` 为派生方法 `L249-253`） |
| `contracts.py` | `SafeFxConversionMonthly`（11 字段：`period_month`, `item`, `scope`, `currency`, `release_id`, `settlement_mn`, `sale_mn`, `status`, `source_locator`, `original_unit`, `conversion_basis`） | `L257-270` | `safe.fx_conversion_monthly` 产出契约（绝不落盘净额；`net_mn()` 为派生方法 `L289-293`） |
| `gates.py` | `check_safe_crossborder_row(row: SafeCrossborderMonthly) -> SafeCrossborderMonthly` | `L249-260` | `parse_safe_crossborder_archive` 逐行复核 |
| `gates.py` | `check_safe_conversion_row(row: SafeFxConversionMonthly) -> SafeFxConversionMonthly` | `L263-274` | `parse_safe_conversion_archive` 逐行复核 |
| `publish.py` | `BatchSpec(...)`、`PublishError` | `L59-67`, `L38-44` | 批次规格封装与发布异常透传 |
| `parquet_batch.py` | `SCHEMAS["safe.crossborder_monthly"]["v1"]`、`SCHEMAS["safe.fx_conversion_monthly"]["v1"]`、`REQUIRES_RELEASE`、`ParquetManifest`、`publish_parquet_batch(spec: BatchSpec, out_dir: str \| Path, release_batches: Sequence[str \| Path] \| None = None) -> ParquetManifest` | `L88-117`, `L180-187`, `L200-211`, `L310-440` | 标准 Parquet 原子发布唯一入口（两张 SAFE 表均在 `REQUIRES_RELEASE` 内，必须传 `release_batches=(release_manifest.path,)`） |
| `safe_view.py` | `CROSSBORDER`（`"safe.crossborder_monthly"`）、`CONVERSION`（`"safe.fx_conversion_monthly"`）、`SafeStore.load(batches, ...)` | `L28-30`, `L55`, `L73-119`, `L138-145` | 只读视图加载（注：`_load_one` 仅接受两张 SAFE 观测表，拒收 `core.release` 并报 `SAFE_SCOPE_UNSUPPORTED`） |

### 4.2 `src/domains/rmb_fx/adapter_base.py` 最小变更与行号位移分析

- **精确改法（仅 4 处，不改任何既有函数行为）**：
  1. `L5` 模块文档字符串：`13 个 CODE_ADAPTER_*` 更新为 `14 个 CODE_ADAPTER_*`（行号不变）；
  2. 删除 `L14` 未使用的 `import dataclasses`（`-1` 行）；
  3. 在 `CODE_ADAPTER_DUPLICATE_RECORD` 之后紧邻新增：
     ```python
     CODE_ADAPTER_RECONCILIATION_MISMATCH = "ADAPTER_RECONCILIATION_MISMATCH"
     ```
     （`+1` 行，正好抵消 `L14` 的 `-1` 行）；
  4. 在 `__all__` 中导出 `"CODE_ADAPTER_RECONCILIATION_MISMATCH"`。
- **改后行号推算与附录 A 核对清单**：
  - 既有 13 个 `CODE_ADAPTER_*`（原 `L33-45`）整体上移 1 行至预计 **`L32-44`**；
  - 新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 位于预计 **`L45`**；
  - 其余既有登记项因净位移 `(-1 + 1 = 0)` 预计保持不变：`DEDUP_NEW`（`L48`）、`DEDUP_DUPLICATE`（`L49`）、`ALLOWED_DEDUP_DECISIONS`（`L50`）、`RawArtifact`（`L82-89`）、`def read_raw_artifact`（`L108`）、`def build_release_from_artifact`（`L170`）、`def compute_content_signature`（`L274`）、`def dedup_decision`（`L306`）。
  - **强制纪律**：实现定稿后必须按最终源码 AST 实算全部受影响行号并同步更新 `docs/spec/unified_spec_v1_1.md` 附录 A（不得凭估算直接提交），以 `suggest_appendix_updates(...) == []` 为唯一准绳。

### 4.3 `src/domains/rmb_fx/safe_adapter.py` 完整接口契约

仅依赖 Python 标准库（`csv`、`dataclasses`、`datetime`、`io`、`json`、`math`、`pathlib`、`re`、`types`、`typing`）及既有模块（`adapter_base`、`contracts`、`gates`、`parquet_batch`、`publish`、`safe_view`）。严禁网络 I/O；**严禁在 `safe_adapter.py` 内出现任何裸字符串错码字面量**（全部 `raise AdapterError(...)` 必须传入从 `adapter_base` 导入的 `CODE_ADAPTER_*` 常量名，确保 `scan_error_codes_ast` 在 `safe_adapter.py` 检出 **0** 条错码）。

#### (1) 受控常量与单位换算函数

```python
SAFE_UNIT_FACTORS: Mapping[str, tuple[str, float, str]] = MappingProxyType({
    "亿元": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "人民币亿元": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "yi_cny": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "100_mn_cny": ("CNY", 100.0, "1 亿元 = 100 百万 CNY"),
    "亿美元": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "yi_usd": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "100_mn_usd": ("USD", 100.0, "1 亿美元 = 100 百万 USD"),
    "百万元": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "人民币百万元": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "cny_mn": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "million cny": ("CNY", 1.0, "1 百万元 = 1 百万 CNY"),
    "百万美元": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
    "usd_mn": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
    "million usd": ("USD", 1.0, "1 百万美元 = 1 百万 USD"),
})

ALLOWED_CROSSBORDER_SCOPES: frozenset[str] = frozenset(member.value for member in Scope)


def safe_amount_to_mn(
    amount: object,
    *,
    original_unit: str,
    currency: str,
) -> tuple[float, str, str]:
    """将 SAFE 原始单位金额换算为百万单位，返回 (amount_mn, original_unit_clean, conversion_basis)。"""
```

- **Fail-Closed 边界**：
  1. `original_unit` 非 `str` / 去空白为空 / 归一化键未命中 `SAFE_UNIT_FACTORS` → `CODE_ADAPTER_BASIS_MISMATCH`；
  2. `currency` 非 `str` / 去空白为空 → `CODE_ADAPTER_VALUE_INVALID`；`currency.strip().upper() != expected_currency` → `CODE_ADAPTER_BASIS_MISMATCH`；
  3. `amount` 为 `bool`、`None`、空串、不可解析文本、非数值、非有限（`NaN`/`Inf`）或 `< 0` → `CODE_ADAPTER_VALUE_INVALID`；
  4. `converted = float(num) * factor` 出现非有限（溢出为 `inf`）→ `CODE_ADAPTER_VALUE_INVALID`；`-0.0` 归零为 `0.0`；
  5. 返回 `(converted, original_unit.strip(), conversion_basis)`。

#### (2) 公共解析基元（CSV 物理行号、JSON 逐条必填键、`period_month` 解析）

- **支持 `media_type`**（取 `;` 前主类型小写）：CSV（`text/csv`、`application/csv`，`utf-8-sig` + `csv.DictReader`）与 JSON（`application/json`、`text/json`，支持顶层 `list`、`{"records": [...]}` 或单 `dict`）；其余抛 `CODE_ADAPTER_FORMAT_UNSUPPORTED`。
- **CSV 物理行号对齐**：严格使用 `for row_no, row in enumerate(reader, start=2):`；若表头缺失或表头含重复列名 → `CODE_ADAPTER_PARSE_FAILED`；全空行（所有列值均为 `None` 或 `""`）跳过且**不递减 `row_no`**；非空行 `source_locator = f"csv:row={row_no}"`；数据行数为 0 抛 `CODE_ADAPTER_PARSE_FAILED`。
- **JSON 严格解析与逐条必填键**：`json.loads(..., parse_constant=...)` 拒绝 `NaN`/`Infinity`/`-Infinity`（抛 `CODE_ADAPTER_VALUE_INVALID`）；非法 JSON、非对象记录或 0 条记录抛 `CODE_ADAPTER_PARSE_FAILED`；**逐条**校验必填键存在性（不得仅检查 `records[0]`），任一条缺任一必填键抛 `CODE_ADAPTER_PARSE_FAILED`；`source_locator = f"json:records[{idx}]"`。
- **`period_month` 解析（`YYYY-MM` / `YYYY-MM-01`）**：
  - 非 `str` 或去空白为空 → `CODE_ADAPTER_VALUE_INVALID`；
  - 匹配 `^(\d{4})-(\d{2})$` → 构造 `date(y, m, 1)`（无效月份如 `2026-13` → `CODE_ADAPTER_VALUE_INVALID`）；
  - 匹配 `^(\d{4})-(\d{2})-(\d{2})$` → 先校验合法日历日（如 `2026-02-30` → `CODE_ADAPTER_VALUE_INVALID`），若合法但 `day != 1`（如 `2026-10-15`）→ 抛 **`CODE_ADAPTER_DATE_OUT_OF_MONTH`**；
  - 其他任意格式 → `CODE_ADAPTER_VALUE_INVALID`。

#### (3) `parse_safe_crossborder_archive`

```python
def parse_safe_crossborder_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeCrossborderMonthly, ...]:
```

- **入参校验**：`artifact` 为 `RawArtifact`、`release_id` 为非空 `str`（否则 `CODE_ADAPTER_VALUE_INVALID`）；`default_original_unit` 若提供则须为非空 `str`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）。
- **逐条必填键**：`("period_month", "item", "currency", "scope", "income", "expenditure")`；可选 `status`（缺省或空串默认 `"reported"`）、`original_unit`（缺省或空串回退 `default_original_unit`，仍缺失报 `CODE_ADAPTER_BASIS_MISMATCH`）。
- **逐条校验**：
  - `period_month` 按上述规则解析；`item` 非空 `str`（`strip()` 后非空，否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `scope` 按 D6b-3 校验（空值 `VALUE_INVALID`，非 `ALLOWED_CROSSBORDER_SCOPES` 报 `BASIS_MISMATCH`）；
  - `status` 须在 `{"reported", "suppressed", "withdrawn"}`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - 双金额列状态一致性：
    - `reported`：`income` 与 `expenditure` 均须非空（`None`/`""` 报 `CODE_ADAPTER_VALUE_INVALID`），各自经 `safe_amount_to_mn` 换算为非负有限 `float`；
    - `suppressed` / `withdrawn`：`income` 与 `expenditure` 均须为空（`None` 或 `""`，任一侧带值报 `CODE_ADAPTER_VALUE_INVALID`）；仍须通过单位+币种一致性校验并落盘非空 `original_unit` / `conversion_basis`；
  - 重复逻辑键 `(period_month, item, currency_norm, scope_norm)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  - **绝不落盘净额**：构造 11 字段 `SafeCrossborderMonthly`（忽略归档中任何衍生净额列），经 `gates.check_safe_crossborder_row(row)`（`gates.py:249-260`）复核（`GateError` 映射 `CODE_ADAPTER_VALUE_INVALID`）；
  - 返回按 `row.business_key()` 排序的 `tuple[SafeCrossborderMonthly, ...]`。

#### (4) `parse_safe_conversion_archive`

```python
def parse_safe_conversion_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    default_original_unit: str | None = None,
) -> tuple[SafeFxConversionMonthly, ...]:
```

- **逐条必填键**：`("period_month", "item", "scope", "currency", "settlement", "sale")`；可选 `status`、`original_unit`。
- **`scope` 映射**：非空校验（空报 `CODE_ADAPTER_VALUE_INVALID`），`strip().lower()` 后严格映射至 `contracts.Scope`（未知口径报 `CODE_ADAPTER_BASIS_MISMATCH`）。
- **其余校验**：与涉外收付款同源（`period_month`、`status` 与双金额列一致性、单位与币种校验、重复逻辑键 `(period_month, item, scope.value, currency_norm)` 报 `CODE_ADAPTER_DUPLICATE_RECORD`、不落盘净额）；逐行经 `gates.check_safe_conversion_row(row)`（`gates.py:263-274`）复核；返回按 `row.business_key()` 排序的 `tuple[SafeFxConversionMonthly, ...]`。

#### (5) `check_safe_subitem_reconciliation` 与 `check_safe_scope_reconciliation`

```python
def check_safe_subitem_reconciliation(
    rows: Sequence[SafeCrossborderMonthly] | Sequence[SafeFxConversionMonthly],
    *,
    parent_item: str = "total",
    child_items: Sequence[str],
    tolerance_mn: float = 0.01,
    require_complete: bool = False,
) -> None:


def check_safe_scope_reconciliation(
    conversion_rows: Sequence[SafeFxConversionMonthly],
    *,
    tolerance_mn: float = 0.01,
    require_complete: bool = False,
) -> None:
```

- **`check_safe_subitem_reconciliation` 契约**：
  1. `rows` 须为非空序列（拒 `str`/`bytes`），且全部元素同属 `SafeCrossborderMonthly` 或全部同属 `SafeFxConversionMonthly`（禁止混表，否则 `CODE_ADAPTER_VALUE_INVALID`）；
  2. `parent_item` 为非空 `str`；`child_items` 为非空非 `str`/`bytes` 字符串序列，所有项非空、无重复且不含 `parent_item`；`tolerance_mn` 为非 `bool` 有限实数且 `>= 0.0`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  3. 按 `(row.period_month, scope_str, row.currency)` 分组；同组内重复 `item` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  4. 当组内 `parent_item` 与全部 `child_items` 均存在且均为 `ObservationStatus.REPORTED`（且双列均非空有限）时，分别核对列 A（`income_mn` / `settlement_mn`）与列 B（`expenditure_mn` / `sale_mn`）满足 `abs(sum(children) - parent) <= tolerance_mn`，任一列超差抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)`；
  5. 当任一必要项缺失或为非 `reported` 时：`require_complete=False` 跳过该组不误报；`require_complete=True` 抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)` 并列出分组键、缺失项与非 `reported` 项（D6b-2）。
- **`check_safe_scope_reconciliation` 契约**：
  1. `conversion_rows` 须为非空 `SafeFxConversionMonthly` 序列、`tolerance_mn` 为非 `bool` 有限实数且 `>= 0.0`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  2. 按 `(row.period_month, row.item, row.currency)` 分组；同组内重复 `scope` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  3. 当 `Scope.CUSTOMER`、`Scope.BANK_SELF`、`Scope.ALL` 三者齐备且均为 `ObservationStatus.REPORTED` 时，硬校验 `abs((cust.settlement_mn + bank.settlement_mn) - all_row.settlement_mn) <= tolerance_mn` 且 `abs((cust.sale_mn + bank.sale_mn) - all_row.sale_mn) <= tolerance_mn`，超差抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)`；
  4. 三口径不齐或含非 `reported` 时：`require_complete=False` 跳过不误报；`require_complete=True` 抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)` 并列出分组键、缺失/非 `reported` 口径（D6b-2）。

#### (6) `PublishedSafeBatches` 与 `publish_safe_archive_batches`

```python
@dataclass(frozen=True)
class PublishedSafeBatches:
    """SAFE 离线归档标准 Parquet 批次发布回执。"""

    release_manifest: ParquetManifest
    crossborder_manifest: ParquetManifest | None
    conversion_manifest: ParquetManifest | None
    batch_dirs: tuple[Path, ...]
    out_dir: Path


def publish_safe_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    crossborder_rows: Sequence[SafeCrossborderMonthly] = (),
    conversion_rows: Sequence[SafeFxConversionMonthly] = (),
    published_at: datetime,
    schema_version: str = "v1",
) -> PublishedSafeBatches:
```

- **前置校验**（与 `fx_adapter.publish_fx_archive_batches` 完全一致）：
  - `batch_prefix` 匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$` 且不以 `.staging-` 开头 → 否则 `CODE_ADAPTER_VALUE_INVALID`；
  - `published_at` 须为带时区 `datetime` → 否则 `CODE_ADAPTER_RELEASE_INVALID`；
  - `releases` 须为非空序列（拒 `str`/`bytes`）→ 否则 `CODE_ADAPTER_VALUE_INVALID`；
  - `crossborder_rows` 与 `conversion_rows` 均须为序列（拒 `str`/`bytes`），且**不得同时为空** → 否则 `CODE_ADAPTER_VALUE_INVALID`。
- **发布顺序与目录布局**（完全复用 `parquet_batch.publish_parquet_batch`）：
  1. `core.release`：`dataset="core.release"`、`object_name="core.release"`、`batch_id=f"{batch_prefix}-release"`（按 `business_key()` 排序）；
  2. 若 `crossborder_rows` 非空：`dataset="safe.crossborder_monthly"`、`object_name="safe.crossborder_monthly"`、`batch_id=f"{batch_prefix}-crossborder"`、`release_batches=(release_manifest.path,)`（按 `business_key()` 排序）；
  3. 若 `conversion_rows` 非空：`dataset="safe.fx_conversion_monthly"`、`object_name="safe.fx_conversion_monthly"`、`batch_id=f"{batch_prefix}-conversion"`、`release_batches=(release_manifest.path,)`（按 `business_key()` 排序）；
  4. `batch_dirs` 仅包含实际发布的批次目录（固定顺序：`release`、可选 `crossborder`、可选 `conversion`）；`PublishError` 与 `GateError` 一律原样透传。

### 4.4 Part C 的 `src/domains/rmb_fx/fx_adapter.py` 修改点与附录位移清单

仅针对 D6a 复审建议 2 做 4 处精准收口：

| 修改点 | 当前位置（`65b03a28`） | 精确改法 |
|---|---|---|
| 1. 删未用导入 | `L17` | `from pathlib import Path, PurePath` → `from pathlib import Path` |
| 2. CSV 物理行号对齐 | `_read_tabular` `L499-512` | 改为 `for row_no, row in enumerate(reader, start=2):`，空行跳过但行号不减，同步向 `locators` 追加 `{"kind": "csv", "row": row_no}` |
| 3. JSON 逐条必填键校验 | `parse_fx_bilateral_archive` `L560-568`、`parse_trading_calendar_archive` `L666-669` | 将仅校验 `records[0]` 改为遍历全部 `records` 逐条校验必填列（`_BILATERAL_COLUMNS` / `_CALENDAR_COLUMNS`），任何后续记录缺键统一报 `CODE_ADAPTER_PARSE_FAILED`（且双边 CSV 先完成必填列校验再执行 `_csv_number`） |
| 4. 多子句同点位环比一致性合并 | `_parse_cfets_text` `L334-343` | 对 `hits` 内全部命中子句逐一调用 `_parse_percent_block(hit_clause)` 收集环比值；去重（`round(v, 6)`）后唯一则采用（`-0.0 → 0.0`），若出现多个冲突环比值（如 `up 0.55%` vs `up 0.80%` 或 `down 0.55%`）抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`；任一子句出现非零无方向百分比继续由 `_parse_percent_block` 抛 `CODE_ADAPTER_PARSE_FAILED` |

- **附录 A 位移影响清单（5 条既有条目，实现后必须按实测行号更新）**：
  - `def parse_cfets_index_announcement`（原 `fx_adapter.py:461`）
  - `def parse_fx_bilateral_archive`（原 `fx_adapter.py:546`）
  - `def parse_trading_calendar_archive`（原 `fx_adapter.py:655`）
  - `FxPublishedBatches`（原 `fx_adapter.py:717-724`）
  - `def publish_fx_archive_batches`（原 `fx_adapter.py:727`）

---

## 5. Part C：`tests/test_rmb_fx_fx_adapter.py` 收口与新增回归断言

**硬约束**：禁止修改 `tests/test_rmb_fx_spec_traceability.py`；禁止放宽 `tests/test_rmb_fx_fx_adapter.py` 既有 16 条 `test_d6a_*` 断言。

### 5.1 D6a 建议 1 收口（原文件内两处微调，不增减既有 16 条）

1. **`_archive_world`（`L665-672`）与 `_run_closed_loop`（`L680-693`）**：
   - `_archive_world` 补充返回 `"fx_sep": fx_sep`、`"fx_oct": fx_oct`；
   - 删除 `_run_closed_loop` 中未使用的 `related` 变量（原 `L684`）；
   - 按各归档实际解析记录构造映射 `parsed_by_file = {"cfets_sep.txt": [world["cfets_sep"]], "cfets_oct.html": [world["cfets_oct"]], "fx_sep.csv": world["fx_sep"], "fx_oct.csv": world["fx_oct"], "cal.csv": world["calendars"]}`，逐文件计算真实 `compute_content_signature(...)` 并经 `dedup_decision` 断言首次全为 `DEDUP_NEW`；
   - 以**不同 `release_id`**（如 `"d6a-cfets-2026-10-refetch"`）重解析 `world["artifacts"]["cfets_oct.html"]`，对重解析产物重新计算 `compute_content_signature([reparsed])`，断言 `dedup_decision(existing, art.raw_sha256, sig_again) == ab.DEDUP_DUPLICATE`。
2. **`test_d6a_e2e_verifiable_source_flash_v1_closed_loop`（T-15，原 `L791`）**：
   - 将 `assert "-0.98%" in markdown or "0.98%" in markdown` 收紧为 `assert "-0.98%" in markdown`。

### 5.2 D6a 建议 2 精简回归测试（在 `tests/test_rmb_fx_fx_adapter.py` 末尾新增 3 条，统一前缀 `test_d6b_s2_`）

| # | 新增用例名 | 核心断言要点 |
|---|---|---|
| 17 | `test_d6b_s2_csv_blank_line_preserves_physical_row_locator` | 构造第 2 行为 `fx.usd_cny`、第 3 行为空行（纯换行及纯逗号空行）、第 4 行为 `fx.usd_cnh` 的双边 CSV，断言解析结果 `source_locator` 严格为 `csv:row=2` 与 `csv:row=4`（而非偏移后的 `csv:row=3`） |
| 18 | `test_d6b_s2_json_subsequent_record_missing_required_key_parse_failed` | 构造双边 JSON（第 0 条完整、第 1 条缺 `time_basis`）与交易日历 JSON（第 0 条完整、第 1 条缺 `basis`），断言两者均精准抛出 `AdapterError(CODE_ADAPTER_PARSE_FAILED)` |
| 19 | `test_d6b_s2_cfets_multi_clause_same_level_mom_reconciliation` | 构造含两条同点位（`103.77`）CFETS 子句的公告：① 两子句环比冲突（`up 0.55%` vs `up 0.80%` 或 `down 0.55%`）→ 抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`；② 首句无环比、次句 `up 0.55%` → 正确提取 `official_mom_pct == 0.55`；③ 两子句同为 `up 0.55%` → 合并通过返回 `0.55` |

---

## 6. Part B 端到端测试设计（`tests/test_rmb_fx_safe_adapter.py`）

### 6.1 模块结构、延迟导入与脱敏约束

- **顶层导入硬约束**：文件顶层**仅**导入 Python 标准库与 `pytest`；业务模块一律在测试体/辅助函数内通过 `_mod(name)`（`importlib.import_module("src.domains.rmb_fx." + name)`）延迟导入，确保负向对照 A 删除 `safe_adapter.py` 后 pytest 收集阶段零 error、15 条 `test_d6b_*` 逐条精准 `failed`。
- **归档样本来源**：所有 CSV/JSON/HTML/TXT 归档样本全部经 `tmp_path` 现场生成，不向仓库提交静态外部归档文件。

### 6.2 `official v1` 闭环数据锚点与自洽拆分表

1. **FX 归档（复用 `fx_adapter`，`VERIFIED_TIMESTAMP`，公开来源 `https://www.chinamoney.com.cn/...`，非占位日历 `basis="CFETS 官方交易日历 2026 银行间市场公告版"`）**：
   - 2026-09 基期（`published_at=2026-09-30T18:00:00+08:00`，归档格式验证样本）：`cfets.rmb_index` `2026-09-30` 点位 `103.20`（`+0.40%`）；`fx.usd_cny` `2026-09-30` `7.0500`（`16:30 CST closing`）；`fx.usd_cnh` `2026-09-29` `7.0600`（`17:00 HKT closing`）。
   - 2026-10 当期（`published_at=2026-10-30T18:00:00+08:00`）：`cfets.rmb_index` `2026-10-30` 点位 **`103.77`**、官方环比 **`+0.55%`**；`fx.usd_cny` `2026-10-30` `7.1200`（人民币升贬值 `-0.98%`）；`fx.usd_cnh` `2026-10-29` `7.1350`（`2026-10-30` 日历 `expected_value=false`）。
2. **SAFE 归档（`safe_adapter` 离线解析，原始单位 `亿元`，`currency="CNY"`，公开来源 `https://www.safe.gov.cn/...`，逻辑 `archive://rmb-fx/...`，`source_timezone="Asia/Shanghai"`，`AvailabilityBasis.VERIFIED_DATE_ONLY`）**：
   - **发布日期与可用时点**：
     - 2026-09 基期：`published_date=date(2026, 10, 16)`、`fetched_at=2026-10-17T09:00:00+08:00` → `build_release_from_artifact` 换算 `available_at = 2026-10-17T00:00:00+08:00`；
     - 2026-10 当期：`published_date=date(2026, 11, 16)`、`fetched_at=2026-11-17T09:00:00+08:00` → `build_release_from_artifact` 换算 `available_at = 2026-11-17T00:00:00+08:00`。
   - **银行结售汇（`safe.fx_conversion_monthly`，`item="total"`，单位 `亿元`）——精确满足 `customer + bank_self == all`**：

| 月份 | 口径 `scope` | 结汇（亿元 / mn） | 售汇（亿元 / mn） | 派生净结汇（亿元 / mn） | 备注 |
|---|---|---:|---:|---:|---|
| 2026-09 | `customer` | `12000` / `1,200,000.00` | `12500` / `1,250,000.00` | `-500.00` / `-50,000.00` | 基期自洽拆分样本 |
| 2026-09 | `bank_self` | `3000` / `300,000.00` | `3500` / `350,000.00` | `-500.00` / `-50,000.00` | 基期自洽拆分样本 |
| 2026-09 | `all` | `15000` / `1,500,000.00` | `16000` / `1,600,000.00` | `-1,000.00` / `-100,000.00` | `12000+3000=15000`、`12500+3500=16000` |
| 2026-10 | `customer` | `14500` / `1,450,000.00` | `11500` / `1,150,000.00` | `+3,000.00` / `+300,000.00` | 主体（3.1），变动 `+3,500.00 亿元` |
| 2026-10 | `bank_self` | `3662` / `366,200.00` | `2965` / `296,500.00` | `+697.00` / `+69,700.00` | 对照（3.2），变动 `+1,197.00 亿元` |
| 2026-10 | `all` | **`18162`** / `1,816,200.00` | **`14465`** / `1,446,500.00` | **`+3,697.00`** / **`+369,700.00`** | **当期锚点**；`14500+3662=18162`、`11500+2965=14465` |

   - **代客涉外收付款（`safe.crossborder_monthly`，`scope="customer"`，单位 `亿元`）——精确满足 4 分项合计等于 `total`**：

| 月份 | 项目 `item` | 收入（亿元 / mn） | 支出（亿元 / mn） | 派生净收款（亿元 / mn） | 勾稽核验 |
|---|---|---:|---:|---:|---|
| 2026-09 | `goods` | `22500` / `2,250,000.00` | `19200` / `1,920,000.00` | `+3,300.00` / `+330,000.00` | 基期分项 |
| 2026-09 | `services` | `3000` / `300,000.00` | `3800` / `380,000.00` | `-800.00` / `-80,000.00` | 基期分项 |
| 2026-09 | `direct_investment` | `7660` / `766,000.00` | `7000` / `700,000.00` | `+660.00` / `+66,000.00` | 基期分项 |
| 2026-09 | `portfolio_investment` | `13000` / `1,300,000.00` | `13000` / `1,300,000.00` | `0.00` / `0.00` | 基期分项 |
| 2026-09 | `total` | `46160` / `4,616,000.00` | `43000` / `4,300,000.00` | `+3,160.00` / `+316,000.00` | 收入 `22500+3000+7660+13000=46160`；支出 `19200+3800+7000+13000=43000` |
| 2026-10 | `goods` | `25000` / `2,500,000.00` | `20500` / `2,050,000.00` | `+4,500.00` / `+450,000.00` | 当期分项 |
| 2026-10 | `services` | `3200` / `320,000.00` | `4100` / `410,000.00` | `-900.00` / `-90,000.00` | 当期分项 |
| 2026-10 | `direct_investment` | `8130` / `813,000.00` | `7560` / `756,000.00` | `+570.00` / `+57,000.00` | 当期分项 |
| 2026-10 | `portfolio_investment` | `15000` / `1,500,000.00` | `14000` / `1,400,000.00` | `+1,000.00` / `+100,000.00` | 当期分项 |
| 2026-10 | `total` | **`51330`** / `5,133,000.00` | **`46160`** / `4,616,000.00` | **`+5,170.00`** / **`+517,000.00`** | **当期锚点**；收入 `25000+3200+8130+15000=51330`；支出 `20500+4100+7560+14000=46160`；净变动 `+2,010.00 亿元` |

### 6.3 闭环 API 真实签名与 `SafeStore` 加载方式（实测 `inspect.signature` 核实）

- **`FxStore.load`**（`fx_monthly.py:157`）：传入 `[fx_pub.calendar_manifest.path, fx_pub.fx_manifest.path]`（仅接收 `ref.trading_calendar` 与 `fx.price_month_end`）。
- **`SafeStore.load`**（`safe_view.py:73-119`，`SafeStore.__init__` 在 `safe_view.py:58`）：传入 `[safe_pub.crossborder_manifest.path, safe_pub.conversion_manifest.path]`（`SafeStore._load_one` 位于 `safe_view.py:138-145`，只接受 `safe.crossborder_monthly` 与 `safe.fx_conversion_monthly`；`core.release` 由观测批次清单的 `release_batches` 间接加载验证）。
- **`build_report_snapshot`**（`report_snapshot.py:875-894`）：
  ```python
  build_report_snapshot(
      *, report_month: date, report_kind: str, report_version: int, rules_version: str,
      fx_store: FxStore, safe_store: SafeStore | None = None,
      yield_store: YieldSpreadStore | None = None, macro_store: ViewStore | None = None,
      base_month: date | None = None, as_of: datetime | None = None,
      generated_at: datetime | None = None,
      fx_series: Sequence[str] = DEFAULT_FX_SERIES,
      safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS,
      yield_spec: YieldSpreadSpec = DEFAULT_YIELD_SPEC,
      macro_series: Sequence[str] = (),
      policy_events: PolicyEventsManifest | None = None,
      strict: bool = False,
  ) -> BuiltSnapshot
  ```
  本闭环 `official v1` 传入 `safe_specs = (*rs.DEFAULT_SAFE_SPECS, rs.SafeMetricSpec(key="fx_conversion_bank_self_cny", object_name="safe.fx_conversion_monthly", item="total", scope="bank_self", currency="CNY"))`，使 3.1 呈现代客主体、3.2 同时呈现全口径与银行自身对照；`yield_store=None` 与 `macro_store=None` / `macro_series=()` 在 `RELEASE_GATE_TABLE_V1["official"]` 下属可选域（仅记录 `YIELD_STORE_OMITTED` advisory，不阻断 `official` 就绪）。
- **`write_report_snapshot`**（`report_snapshot.py:1117`）：`write_report_snapshot(built: BuiltSnapshot, out_dir: str | Path, *, allow_blocked: bool = False, after_write: Callable[[Path], None] | None = None) -> WrittenSnapshot`
- **`verify_snapshot_inputs`**（`report_snapshot.py:1657`）：`verify_snapshot_inputs(loaded_or_snapshot: LoadedSnapshot | BuiltSnapshot | ReportSnapshot, batch_dirs: Sequence[str | Path] | Mapping[tuple[str, str], str | Path]) -> tuple[BatchRef, ...]`（`official` 闭环返回精确 **4** 条 `BatchRef`：`fx.price_month_end`、`ref.trading_calendar`、`safe.crossborder_monthly`、`safe.fx_conversion_monthly`）。
- **`render_report`**（`renderer.py:674`）：`render_report(snapshot_or_dir: LoadedSnapshot | str | Path, *, policy_events: PolicyEventsManifest | str | Path | None = None, target_snapshot_dir: str | Path | None = None) -> RenderedReport`
- **`write_rendered_report`**（`renderer.py:831`）：`write_rendered_report(rendered: RenderedReport, out_dir: str | Path, *, after_write: Callable[[Path], None] | None = None) -> WrittenRenderedReport`
- **`verify_rendered_report`**（`renderer.py:946`）：`verify_rendered_report(render_dir: str | Path, *, snapshot_dir: str | Path | None = None, target_snapshot_dir: str | Path | None = None) -> VerifiedRenderedReport`

### 6.4 15 条 `test_d6b_*` 用例清单（`tests/test_rmb_fx_safe_adapter.py`）

| # | 用例名 | 覆盖范围与核心断言要点 |
|---|---|---|
| 1 | `test_d6b_unit_factors_readonly_and_conversion_all_aliases` | 断言 `SAFE_UNIT_FACTORS` 为 `MappingProxyType` 不可写；遍历全部 14 个别名（含大写/多余空白归一化）验换算乘数（`18162 亿元 → 1816200.0`、`100 亿美元 → 10000.0`、`cny_mn`/`usd_mn` `×1`）、`-0.0 → 0.0`、`original_unit` 留痕与 `conversion_basis` 模板 |
| 2 | `test_d6b_unit_conversion_fail_closed_unknown_currency_and_invalid_values` | 未登记单位（`万元`/`eur_mn`/空串）与币种冲突（`亿元`+`USD`、`亿美元`+`CNY`）→ `CODE_ADAPTER_BASIS_MISMATCH`；负数发生额、`NaN`/`Inf`、`bool`、不可解析文本、溢出 `1e308` → `CODE_ADAPTER_VALUE_INVALID` |
| 3 | `test_d6b_parse_crossborder_csv_and_json_roundtrip_and_no_net_stored` | CSV 与 JSON（`list` 与 `{records:[...]}`）解析涉外收付款，覆盖 `YYYY-MM` 与 `YYYY-MM-01`、`default_original_unit` 缺省与行级覆盖、额外 `net` 列被忽略且 Canonical 仅含 11 字段不落盘净额，校验 `source_locator`、`original_unit`/`conversion_basis` 与 `gates.check_safe_crossborder_row` |
| 4 | `test_d6b_parse_crossborder_csv_blank_lines_and_json_missing_keys` | CSV 中间含空行时 `csv:row=N` 严格对齐物理行号（第 2 行、空行、第 4 行 → `csv:row=2`、`csv:row=4`）；JSON 后续记录缺必填键、重复表头、空数据、非法 JSON → `CODE_ADAPTER_PARSE_FAILED`；不支持 `media_type` → `CODE_ADAPTER_FORMAT_UNSUPPORTED` |
| 5 | `test_d6b_parse_crossborder_fail_closed_scope_date_status_and_duplicates` | 自由文本 `scope`（`"corporate"`）→ `BASIS_MISMATCH`、空 `scope` → `VALUE_INVALID`；非月初日期（`2026-10-15`）→ `DATE_OUT_OF_MONTH`、无效日历日（`2026-02-30`）→ `VALUE_INVALID`；`suppressed`/`withdrawn` 双空通过但单边缺失或带值 → `VALUE_INVALID`；重复 `(period_month, item, currency, scope)` → `DUPLICATE_RECORD` |
| 6 | `test_d6b_parse_conversion_csv_and_json_roundtrip_and_scope_enum` | CSV 与 JSON 解析银行结售汇，断言 `customer`/`bank_self`/`all` 严格映射至 `contracts.Scope` 枚举（含大小写空白归一化）、四组单位换算与 `gates.check_safe_conversion_row` 通过 |
| 7 | `test_d6b_parse_conversion_fail_closed_scope_date_status_and_duplicates` | 未知 `scope` → `BASIS_MISMATCH`；非月初日期 → `DATE_OUT_OF_MONTH`；`reported` 缺单边或负数、`suppressed`/`withdrawn` 带值 → `VALUE_INVALID`；重复 `(period_month, item, scope, currency)` → `DUPLICATE_RECORD`；JSON 后续记录缺必填键 → `PARSE_FAILED` |
| 8 | `test_d6b_subitem_reconciliation_pass_and_mismatch_both_tables` | 对涉外收付款与银行结售汇分别验证：4 分项与 `total` 相等或容差内（`<= 0.01 mn`）通过；任一金额列超差触发 `CODE_ADAPTER_RECONCILIATION_MISMATCH`（消息含分组键与差额）；两表混传或非法 `tolerance_mn`/`child_items` 抛 `CODE_ADAPTER_VALUE_INVALID` |
| 9 | `test_d6b_subitem_reconciliation_incomplete_default_skip_vs_require_complete` | 缺分项、缺 `parent_item` 或含 `suppressed`/`withdrawn` 行时：`require_complete=False` 默认跳过不误报；`require_complete=True` 抛 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 且错误详情含分组键与缺失/非 `reported` 项（验证 D6b-2） |
| 10 | `test_d6b_scope_reconciliation_pass_mismatch_and_require_complete` | `customer + bank_self == all` 结汇/售汇双列一致通过；任一列超差触发 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；缺 `bank_self` 或含 `withdrawn` 时默认跳过不误报、`require_complete=True` 抛 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 且消息含缺失口径信息 |
| 11 | `test_d6b_safe_dedup_new_duplicate_and_same_hash_conflict` | 结合 `compute_content_signature` + `dedup_decision`：首次 SAFE 归档返回 `DEDUP_NEW`；以不同 `release_id` 重解析同归档返回 `DEDUP_DUPLICATE`；同 `raw_sha256` 异载荷抛 `CODE_ADAPTER_AMBIGUOUS_RECORD` 且不修改 `existing` |
| 12 | `test_d6b_publish_safe_archive_batches_dual_and_single_table` | 双表发布（`len(batch_dirs)==3`、`release_batches` 引用同根 `core.release`）、单表发布（仅涉外或仅结售汇，`len(batch_dirs)==2` 且另一 manifest 为 `None`）、`SafeStore.load` 成功回读；双空/非法 `batch_prefix` → `VALUE_INVALID`；naive `published_at` → `RELEASE_INVALID`；重复发布同前缀透传 `PublishError("BATCH_EXISTS")` |
| 13 | `test_d6b_e2e_verified_date_only_boundary_2026_11_16_vs_11_17` | 串联 `fx_adapter` + `safe_adapter`，SAFE 2026-10 经 `VERIFIED_DATE_ONLY`（`published_date=2026-11-16`, `Asia/Shanghai` → `available_at=2026-11-17T00:00:00+08:00`）：截面 `2026-11-16T18:00:00+08:00` 时 `flash v1` 就绪且 6/6 `verifiable_source`、`official v1` 阻断（`SAFE_OBSERVATION_MISSING`，落盘后 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`）；截面 `2026-11-17T00:00:00+08:00` 时 `official v1` 放行就绪 |
| 14 | `test_d6b_e2e_verifiable_source_official_v1_closed_loop` | 截面 `2026-11-17T00:00:00+08:00` 完整走通 `build_report_snapshot("official")` → `write_report_snapshot` → `verify_snapshot_inputs`（精确 4 条 `BatchRef`）→ `render_report` → `write_rendered_report` → `verify_rendered_report`；断言 6/6 `verifiable_source`、`synthetic_fixture == []`、Markdown 含 `103.77`/`+0.55%`/`-0.98%`/`3,697.00 亿元`/`5,170.00 亿元`、3.1 代客主体与 3.2 全口径/银行自身对照严格分离、含 `涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。`、无合成夹具警示 |
| 15 | `test_d6b_e2e_verifiable_source_official_v1_byte_for_byte_determinism` | 两独立 `tmp_path` 以相同离线归档与固定时点重跑完整 `official v1` 闭环，断言 `snapshot_dir` 与 `render_dir` 全部落盘文件逐字节一致，`manifest_sha256`、`markdown_bytes`、`render_sha256` 完全相等 |

---

## 7. 新测试计数精确推算

| 组别 | 测试范围 | `65b03a28` 基线 | 本任务新增 | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py` | 7 | +0 | **7** |
| ② | `tests/test_rmb_fx_renderer.py` | 20 | +0 | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 39 | +0 | **39** |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_spec_traceability.py`（零改动） | 12 | +0 | **12** |
| ⑥ | `tests/test_rmb_fx_fx_adapter.py`（Part C 建议 1 + 建议 2 回归） | 16 | **+3** | **19** |
| ⑦ | **新增**：`tests/test_rmb_fx_safe_adapter.py`（15 条 `test_d6b_*`） | 0 | **+15** | **15** |
| ⑧ | `tests/test_rmb_fx_*.py`（CI Step 6） | 327 | **+18** | **345** |
| ⑨ | `tests/` 全量（CI Step 7，含 25 条非 `rmb_fx` 用例） | 352 | **+18** | **370** |

自洽校验：`16 + 3 = 19`；`3 + 15 = 18`；`327 + 18 = 345`；`352 + 18 = 370`；`370 - 345 = 25`。

---

## 8. 规范同步清单（`docs/spec/unified_spec_v1_1.md`）

因本任务**禁止修改 `tests/test_rmb_fx_spec_traceability.py`**，所有正文与附录 A 更新必须严格遵守其既有校验规则（模块双向精确一致、全文 `*.py:line` 有效且不越界、附录零重复、符号/字段/错码在声明行段命中、`def <fn>` 在对应 `§` 正文章节命中、`suggest_appendix_updates(...) == []`、`check_redaction == []`）。

### 8.1 正文最小同步（不改既有 Phase 1a 业务口径）

1. **§2.2（现 `L50-52`）**：
   - 将 Phase 1b 离线解析适配器列表补充为：`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`（明确均为纯离线归档解析，不含外网抓取）；
   - 将文件总数更新为：`（17 个文件，含 Phase 1b 纯离线归档解析适配器 3 个）`。
2. **§2.3（现 `L70`）**：
   - 依赖方向约束更新为：`adapter_base.py`、`fx_adapter.py` 与 `safe_adapter.py` 只依赖标准库与 Canonical 发布 / 只读口径契约，不导入报告层或渲染层，不执行任何外网 I/O。
3. **§8.3.1（现 `L259-263`）**：
   - 标题扩展为 `### 8.3.1 Phase 1b 离线解析适配器进展（Task D6a–D6b，纯离线）`；
   - 补充 D6b 落地说明，**显式写出全部 6 个新入口函数名**（满足 `check_symbol_hits` 对 `§8` 章节归属的校验）：`safe_adapter.py`（`safe_amount_to_mn`、`parse_safe_crossborder_archive`、`parse_safe_conversion_archive`、`check_safe_subitem_reconciliation`、`check_safe_scope_reconciliation`、`publish_safe_archive_batches`）及 `adapter_base.py` 新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；
   - 将「仍未授权」清单更新为：外网抓取 / 重试 / 调度、宏观与 10Y 利差适配器（D6c）、同刻在岸 / 离岸价差（D6d）、生产目录写入、镜像构建与定时任务。

### 8.2 附录 A 新增行清单（+11 行）与位移更新清单

**新增 11 行（`<l>` / `<s-e>` 须于代码定稿后按最终源码 AST 实算精确填入）**：

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处模板 |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/safe_adapter.py` | SAFE 涉外收付款与银行结售汇纯离线归档解析、单位换算、分项/口径硬勾稽及标准 Parquet 批次发布 | `src/domains/rmb_fx/safe_adapter.py:1` |
| 对象与字段 | §3 | `PublishedSafeBatches`（5 字段） | `release_manifest`、`crossborder_manifest`、`conversion_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/safe_adapter.py:<s-e>` |
| 枚举与常量 | §4 | `SAFE_UNIT_FACTORS` | SAFE 受控原始单位换算表（`MappingProxyType`，亿元/亿美元/百万元/百万美元 14 别名 → 百万单位） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 枚举与常量 | §3 | `ALLOWED_CROSSBORDER_SCOPES` | `customer`、`bank_self`、`all`（涉外收付款受控口径集合，与 `Scope` 对齐） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RECONCILIATION_MISMATCH` | `ADAPTER_RECONCILIATION_MISMATCH`（受控错码常量） | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def safe_amount_to_mn` | SAFE 原始单位受控换算至百万单位（币种一致性、非负有限性、`-0.0` 归零与 `conversion_basis` 留痕） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_safe_crossborder_archive` | SAFE 涉外收付款离线归档解析（CSV 物理行号/JSON 逐条必填键、不落盘净额、经 `gates.check_safe_crossborder_row` 复核） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_safe_conversion_archive` | SAFE 银行结售汇离线归档解析（`Scope` 枚举映射、双金额状态一致性、经 `gates.check_safe_conversion_row` 复核） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 公式与门禁 | §8 | `def check_safe_subitem_reconciliation` | SAFE 分项总分硬勾稽（按 `(period_month, scope, currency)` 分组；齐备全 `reported` 硬校验，缺项默认跳过、`require_complete=True` 阻断） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 公式与门禁 | §8 | `def check_safe_scope_reconciliation` | SAFE 银行结售汇三口径加总硬勾稽（`customer + bank_self == all` 双列校验；缺口径默认跳过、`require_complete=True` 阻断） | `src/domains/rmb_fx/safe_adapter.py:<l>` |
| 公式与门禁 | §8 | `def publish_safe_archive_batches` | 串联 `publish_parquet_batch` 发布 `core.release` 及非空 `safe.crossborder_monthly` / `safe.fx_conversion_monthly` 批次 | `src/domains/rmb_fx/safe_adapter.py:<l>` |

**因 Part C 修改须同步重算的既有附录 A 行（全部以最终源码 AST 实算为准）**：
- `adapter_base.py`：既有 13 条 `CODE_ADAPTER_*`（原 `:33`..`:45` → 预计 `:32`..`:44`）；并复核 `DEDUP_*` / `RawArtifact` / 4 个 `def` 行号；
- `fx_adapter.py`：既有 5 条（`def parse_cfets_index_announcement` 原 `:461`、`def parse_fx_bilateral_archive` 原 `:546`、`def parse_trading_calendar_archive` 原 `:655`、`FxPublishedBatches` 原 `:717-724`、`def publish_fx_archive_batches` 原 `:727`）。

### 8.3 附录 A 同步后精确分类计数

| 类别 | `65b03a28` 基线 | 本任务新增 | 同步后精确总数 | 说明 |
|---|---:|---:|---:|---|
| `模块路径` | 16 | **+1** | **17** | 新增 `safe_adapter.py` |
| `对象与字段` | 24 | **+1** | **25** | 新增 `PublishedSafeBatches` |
| `枚举与常量` | 29 | **+2** | **31** | 新增 `SAFE_UNIT_FACTORS`、`ALLOWED_CROSSBORDER_SCOPES` |
| `错码` | 208 | **+1** | **209** | `adapter_base.py` 新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH`（`CODE_*` `100 → 101`，非 `CODE_*` 维持 `108`） |
| `公式与门禁` | 30 | **+6** | **36** | `safe_adapter.py` 新增 6 个 `def <fn>` 入口 |
| **合计** | **307** | **+11** | **318** | `17 + 25 + 31 + 209 + 36 = 318` |

---

## 9. 负向对照方案（三组独立 `mktemp -d` 副本，零主工作区污染）

所有负向对照**严禁**在主工作区修改任何文件，必须在独立 `mktemp -d` 副本与冻结隔离镜像中执行并在结束后立即 `rm -rf` 清理：

### 9.1 对照 A：删 `safe_adapter.py` + `adapter_base.py` 回退 `65b03a28` → `test_rmb_fx_safe_adapter.py` 全部精准 `failed`（零 collection error）

```bash
TMP_A=$(mktemp -d /tmp/negctl_d6b_a.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_A"/
rm -f "$TMP_A/src/domains/rmb_fx/safe_adapter.py"
git -C "$TMP_A" checkout 65b03a28cfc6b98795f968e9f07876cad3e8f061 -- src/domains/rmb_fx/adapter_base.py

docker run --rm --network none -v "$TMP_A":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py"; echo "NEGCTL_A_EXIT=$?"

rm -rf "$TMP_A"
```

- **期望输出**：精确 **`15 failed`**（`0 passed, 0 skipped, 0 errors`），退出码 **`NEGCTL_A_EXIT=1`**，**零 collection error**。

### 9.2 对照 B：`fx_adapter.py` 回退 `65b03a28` → D6a 建议 2 新增回归用例精准 `failed`

```bash
TMP_B=$(mktemp -d /tmp/negctl_d6b_b.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_B"/
git -C "$TMP_B" checkout 65b03a28cfc6b98795f968e9f07876cad3e8f061 -- src/domains/rmb_fx/fx_adapter.py

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py"; echo "NEGCTL_B_ALL_EXIT=$?"

docker run --rm --network none -v "$TMP_B":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py -k d6b_s2_"; echo "NEGCTL_B_SUB_EXIT=$?"

rm -rf "$TMP_B"
```

- **期望输出与影响说明**：
  - 全文件 `test_rmb_fx_fx_adapter.py`：精确 **`3 failed, 16 passed`**（`0 skipped, 0 errors`，`NEGCTL_B_ALL_EXIT=1`），精准失败于新增的 3 条 `test_d6b_s2_*` 回归用例；既有 16 条 `test_d6a_*`（含建议 1 收紧断言后）不受 `fx_adapter.py` 回退影响，仍全部通过；
  - 定向 `-k d6b_s2_`：精确 **`3 failed, 16 deselected`**（`0 errors`，`NEGCTL_B_SUB_EXIT=1`）；
  - 其他测试文件（含 `test_rmb_fx_safe_adapter.py` 内的 `official v1` 闭环）因使用规范无空行 CSV 与单子句 CFETS 公告，不受此次回退影响。

### 9.3 对照 C：`docs/spec/unified_spec_v1_1.md` 回退 `65b03a28` → `test_rmb_fx_spec_traceability.py` 精确失败

```bash
TMP_C=$(mktemp -d /tmp/negctl_d6b_c.XXXXXX)
cp -a <ISOLATED_CHECKOUT>/. "$TMP_C"/
git -C "$TMP_C" checkout 65b03a28cfc6b98795f968e9f07876cad3e8f061 -- docs/spec/unified_spec_v1_1.md

docker run --rm --network none -v "$TMP_C":/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"; echo "NEGCTL_C_EXIT=$?"

rm -rf "$TMP_C"
```

- **期望输出**：精确 **`3 failed, 9 passed`**（`0 skipped, 0 errors`，`NEGCTL_C_EXIT=1`），精准失败于：
  1. `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（捕获附录 A 缺失新模块 `safe_adapter.py`）；
  2. `test_d5_1_appendix_a_symbol_and_range_hits`（捕获 Part C 修改导致 `adapter_base.py` / `fx_adapter.py` 既有行号漂移）；
  3. `test_d5_1_ast_error_codes_bidirectional_parity`（捕获附录 A 缺失新错码 `CODE_ADAPTER_RECONCILIATION_MISMATCH`）。

---

## 10. 验收标准（AC-1 ~ AC-13）

`report.md` 必须严格逐条沿用 `AC-1` ~ `AC-13` 原始编号，**严禁合并、删减或重排**，每条须附真实可复现命令与输出证据：

- **AC-1（路径范围与禁改边界）**：`git diff --name-only 65b03a28cfc6b98795f968e9f07876cad3e8f061..HEAD` 仅落于允许 7 处路径（且 `request.md` 与 `plan.md` 零改动）；14 个既有 Phase 1a 核心模块零改动；除 `tests/test_rmb_fx_fx_adapter.py` 外的 26 个既有测试文件（**含 `tests/test_rmb_fx_spec_traceability.py`**）与 `tests/fixtures/` 零改动；`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 零改动；无新增第三方依赖、无网络 I/O（`grep` 零命中）。
- **AC-2（三项决策 D6b-1 / D6b-2 / D6b-3 定稿落地）**：`SAFE_UNIT_FACTORS` 包含全部 14 个受控别名与稳定 `conversion_basis` 模板且币种强校验；`require_complete=True` 复用 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 且错误消息含分组键及缺失/非 `reported` 项信息；`ALLOWED_CROSSBORDER_SCOPES` 精确等于 `{"customer", "bank_self", "all"}` 并拒绝空值与自由文本口径。
- **AC-3（`adapter_base.py` 最小变更与 `safe_adapter.py` 单位换算完备性）**：`adapter_base.py` 新增并导出 `CODE_ADAPTER_RECONCILIATION_MISMATCH`、删除未用 `import dataclasses`；`safe_adapter.py` 中 `SAFE_UNIT_FACTORS` 为 `MappingProxyType`、`safe_amount_to_mn` 覆盖非负有限校验、`-0.0 → 0.0` 及全部 Fail-Closed 边界；AST 扫描 `safe_adapter.py` 检出 **0** 条重复/裸错码。
- **AC-4（双表离线解析与 Fail-Closed 边界）**：`parse_safe_crossborder_archive` 与 `parse_safe_conversion_archive` 完整支持 CSV（`enumerate(reader, start=2)` 空行不偏移物理行号）与 JSON（逐条必填键），`period_month` 支持 `YYYY-MM`/`YYYY-MM-01` 并拒非月初（`DATE_OUT_OF_MONTH`），双金额列状态一致性与重复逻辑键（`DUPLICATE_RECORD`）完备，逐行过 `gates.check_safe_crossborder_row` / `check_safe_conversion_row`，Canonical 绝不落盘净额。
- **AC-5（分项总分与三口径硬勾稽完备性）**：`check_safe_subitem_reconciliation`（支持双表且禁止混表）与 `check_safe_scope_reconciliation`（`customer + bank_self == all` 双列校验）齐备全 `reported` 时超容差抛 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；不完整或含非 `reported` 时默认跳过不误报、`require_complete=True` 明确阻断。
- **AC-6（标准 Parquet 批次发布封装完备性）**：`PublishedSafeBatches` + `publish_safe_archive_batches` 支持双表与单表发布、双空拒绝（`VALUE_INVALID`）、校验 `batch_prefix` 与带时区 `published_at`、按 `business_key()` 排序经 `publish_parquet_batch` 发布 `core.release` 及观测批次并正确传 `release_batches=(release_manifest.path,)`、`PublishError` 原样透传。
- **AC-7（Part C D6a 建议 1 与建议 2 收口）**：`tests/test_rmb_fx_fx_adapter.py` 删除未用 `related`、改为逐归档真实签名并以异 `release_id` 重解析 `cfets_oct.html` 触发 `DEDUP_DUPLICATE`、T-15 收紧为 `assert "-0.98%" in markdown`；`fx_adapter.py` 删未用 `PurePath`、`_read_tabular` 改 `enumerate(reader, start=2)`、JSON 逐条检查必填键、`_parse_cfets_text` 多子句同点位环比一致性合并校验；新增 3 条 `test_d6b_s2_*` 精简回归测试通过且既有 16 条零放宽。
- **AC-8（首个全真源结构 `official v1` 两截面闭环与确定性）**：`tests/test_rmb_fx_safe_adapter.py` 15 条 `test_d6b_*`（延迟导入、全 `tmp_path` 生成）全绿；真实 `VERIFIED_DATE_ONLY`（`published_date=2026-11-16`、`Asia/Shanghai` → `available_at=2026-11-17T00:00:00+08:00`）两截面：`2026-11-16T18:00+08:00` 下 `flash v1` 就绪（6/6 `verifiable_source`）而 `official v1` 阻断；`2026-11-17T00:00+08:00` 下 `official v1` 就绪，write → `verify_snapshot_inputs`（4 条 `BatchRef`）→ render → write → `verify_rendered_report` 全过；Markdown 含 `3,697.00 亿元`、`5,170.00 亿元`、3.1 代客主体与 3.2 全口径/银行自身对照严格分离、禁止估算未结汇资金声明、零合成夹具警示，且两次独立离线重跑逐字节一致。
- **AC-9（负向对照 A / B / C 全部精准生效）**：在独立 `mktemp -d` 副本执行并清理：对照 A 精确 `15 failed`（`NEGCTL_A_EXIT=1`，0 collection error）；对照 B 全文件精确 `3 failed, 16 passed` 且 `-k d6b_s2_` 精确 `3 failed, 16 deselected`；对照 C 精确 `3 failed, 9 passed`（`NEGCTL_C_EXIT=1`）；临时副本零残留，主工作区零污染。
- **AC-10（本地隔离九组测试全绿与精确计数）**：在冻结镜像、`--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp` 下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`，精确计数：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / `spec_traceability` **12** / `fx_adapter` **19** / 新增 `safe_adapter` **15** / `tests/test_rmb_fx_*.py` **345** / `tests/` 全量 **370**。
- **AC-11（规范 v1.1 同步与追踪 CI 全绿）**：`docs/spec/unified_spec_v1_1.md` 完成 §2.2 / §2.3 / §8.3.1 与附录 A 更新（总行 `307 → 318`，分类精确为 `模块路径 17 / 对象与字段 25 / 枚举与常量 31 / 错码 209 / 公式与门禁 36`），`tests/test_rmb_fx_spec_traceability.py` 零改动精确 `12 passed` 且 `suggest_appendix_updates(...) == []`。
- **AC-12（全量脱敏红线零命中）**：全部新增/修改实现文件、`git diff 65b03a28..impl_sha` 以及本轮 `request.md`、`plan.md`、`report.md` 经 `check_redaction` 扫描均为 `[]`（零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌、零废弃旧路径）。
- **AC-13（双绿 CI 门槛、交付拆分与合并纪律）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`impl_sha` 与 `report_sha` 严格分离（`impl_sha..report_sha` 仅改动 `.ai/tasks/20261215-rmb-fx-adapter-safe/`）；`report.md` 严格沿用 `AC-1` ~ `AC-13` 原始编号、含手写四段（`plan_decisions` / `new_modules` / `negative_control` / `deviations`）并遵守 append-only 勘误纪律；提交作者 `hermes <hermes@local>`，评审方 `agy <agy@local>`；合并至 `main` 保留 **merge commit**（禁止 squash merge）。

---

## 11. 本地验证命令与期望输出

全部命令在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`（不挂载生产数据目录）下针对 `impl_sha` 执行：

```bash
# 0. 记录 40 位 impl_sha、改动文件列表与容器依赖版本
git rev-parse HEAD
git diff --name-only 65b03a28cfc6b98795f968e9f07876cad3e8f061..HEAD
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

# 6. CFETS/FX 适配器测试（Part C 收口 + 3 条建议 2 回归；期望：19 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py"

# 7. 新增 SAFE 适配器与 official v1 闭环测试（期望：15 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py"

# 8. rmb_fx 全量回归（对应 CI Run rmb_fx tests；期望：345 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 9. 仓库全量回归（对应 CI Run full test suite；期望：370 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"

# 10. 禁改边界零改动检查 + 零网络导入检查
git diff --name-only 65b03a28cfc6b98795f968e9f07876cad3e8f061..HEAD -- \
  requirements.txt .github/workflows/ci.yml tests/fixtures/ tests/test_rmb_fx_spec_traceability.py \
  src/domains/rmb_fx/__init__.py src/domains/rmb_fx/contracts.py src/domains/rmb_fx/fx_monthly.py \
  src/domains/rmb_fx/gates.py src/domains/rmb_fx/monthly.py src/domains/rmb_fx/parquet_batch.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/publish.py src/domains/rmb_fx/renderer.py \
  src/domains/rmb_fx/report_snapshot.py src/domains/rmb_fx/safe_view.py src/domains/rmb_fx/versioning.py \
  src/domains/rmb_fx/view.py src/domains/rmb_fx/yield_spread.py
git diff --name-only 65b03a28cfc6b98795f968e9f07876cad3e8f061..HEAD -- tests/ \
  | grep -Ev '^tests/(test_rmb_fx_safe_adapter|test_rmb_fx_fx_adapter)\.py$' || echo "ONLY_ALLOWED_TEST_FILES"
grep -rnE "socket|urllib|requests|httpx|aiohttp" \
  src/domains/rmb_fx/adapter_base.py src/domains/rmb_fx/fx_adapter.py src/domains/rmb_fx/safe_adapter.py \
  || echo "NO_NET_MATCH"

# 11. 附录 A 分类计数核验 + suggest_appendix_updates 为空 + 全量脱敏扫描（含 diff 与 .ai 文档）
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
expected = {"模块路径": 17, "对象与字段": 25, "枚举与常量": 31, "错码": 209, "公式与门禁": 36}
assert len(rows) == 318 and dict(counts) == expected, (len(rows), dict(counts))
ast_codes = scan_error_codes_ast(Path("src/domains/rmb_fx"))
assert len(ast_codes.get("adapter_base.py", {})) == 14
assert len(ast_codes.get("fx_adapter.py", {})) == 0
assert len(ast_codes.get("safe_adapter.py", {})) == 0
suggestions = suggest_appendix_updates(spec_path, Path("src/domains/rmb_fx"))
assert suggestions == [], suggestions
print("APPENDIX_COUNT_OK 318 err=209 SUGGESTIONS_EMPTY")

targets = [
    spec_path,
    Path("src/domains/rmb_fx/adapter_base.py"),
    Path("src/domains/rmb_fx/fx_adapter.py"),
    Path("src/domains/rmb_fx/safe_adapter.py"),
    Path("tests/test_rmb_fx_fx_adapter.py"),
    Path("tests/test_rmb_fx_safe_adapter.py"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-safe/round-01/request.md"),
    Path(".ai/tasks/20261215-rmb-fx-adapter-safe/round-01/plan.md"),
]
report = Path(".ai/tasks/20261215-rmb-fx-adapter-safe/round-01/report.md")
if report.is_file():
    targets.append(report)
for target in targets:
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
diff_text = subprocess.check_output(
    ["git", "diff", "65b03a28cfc6b98795f968e9f07876cad3e8f061..HEAD"], text=True
)
diff_hits = check_redaction(diff_text)
assert not diff_hits, f"impl_diff: {diff_hits}"
print("REDACTION_CLEAN")
'
```

---

## 12. 交付与提交规范

### 12.1 提交拆分与 PR 流程

1. **实现提交（`impl_sha`）**：仅包含 6 个允许实现文件：
   - `src/domains/rmb_fx/adapter_base.py`
   - `src/domains/rmb_fx/fx_adapter.py`
   - `src/domains/rmb_fx/safe_adapter.py`
   - `tests/test_rmb_fx_fx_adapter.py`
   - `tests/test_rmb_fx_safe_adapter.py`
   - `docs/spec/unified_spec_v1_1.md`
   （建议提交信息：`feat(rmb_fx): add SAFE offline archive adapter, official v1 closed loop and close D6a review items (Task D6b)`）。第 9 节全部负向对照与第 11 节全部本地隔离测试均针对 `impl_sha` 执行并记录完整 40 位 SHA。
2. **报告提交（`report_sha`）**：在 `impl_sha` 之上单独提交 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/` 交接产物（含 `report.md`，**严禁**回改 `request.md` 与 `plan.md`；建议提交信息：`docs(ai): round-01 implementation report for 20261215-rmb-fx-adapter-safe`）。须确保 `git diff --name-only impl_sha..report_sha` 仅含该任务目录文件，符合 `.ai/policies/ci-gate.md` §2.3。
3. **PR 与合并纪律**：推送 `feat/rmb-fx-adapter-safe` 并创建面向 `main` 的 PR；待 GitHub Actions `CI / test` 在最新 `pr_head_sha` 双步骤跑绿（`345 passed` / `370 passed`）后交 `agy` 独立评审；合并至 `main` 时**保留 merge commit**（禁止 squash merge；若为 draft PR，须经 GraphQL `markPullRequestReadyForReview` 转 ready 再由负责人合并）。

### 12.2 `report.md` 必备手写四段与 Append-Only 勘误原则

`report.md` 除元信息、完整 40 位 SHA、隔离测试原始输出与 `AC-1` ~ `AC-13` 逐条对账表外，必须包含以下 4 个手写具名段落（不可省略或合并）：
1. **`plan_decisions`**：逐条确认 D6b-1（`SAFE_UNIT_FACTORS` 14 别名与 `conversion_basis` 模板）、D6b-2（`require_complete=True` 错码与缺失项详情）、D6b-3（`ALLOWED_CROSSBORDER_SCOPES` 口径白名单）的最终落地签名与行为；
2. **`new_modules`**：概述 `safe_adapter.py` 导出接口、`adapter_base.py` 新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH`、`fx_adapter.py` 与 `test_rmb_fx_fx_adapter.py` 对 D6a 建议 1/2 的收口明细，以及附录 A `307 → 318`（错码 `208 → 209`）实测计数与行号同步结果；
3. **`negative_control`**：记录对照 A、B、C 在独立 `mktemp -d` 副本的真实命令、退出码、精准失败用例清单与清理确认；
4. **`deviations`**：如实披露实施过程中与本计划的任何偏离或微调（无偏离时明确写「无偏离」）。

**Append-Only 勘误纪律**：`report.md` 提交后如需回填云端 `run_id` 或勘正笔误，一律在文末追加新勘误小节（如 `## 勘误与补充（append-only）`），**严禁回改或删除既有已发布段落**。

### 12.3 提交作者与脱敏红线

- **提交作者 / 评审标识**：实现与报告提交作者统一使用 `hermes <hermes@local>`；评审使用 `agy <agy@local>`。
- **全量脱敏红线（本轮升级）**：所有实现文件、`impl_diff` 以及本轮 `.ai/tasks/20261215-rmb-fx-adapter-safe/round-01/` 下的 `request.md`、`plan.md`、`report.md` **全部必须通过 `check_redaction` 零命中自检**；文档中提及任何示例路径均须转写或拆分描述，严禁出现连续私网 IP、私有绝对路径前缀、个人邮箱、凭据令牌或废弃旧路径。

---

## 13. 明确不做与风险防控

### 13.1 明确不做（Non-Goals）

- **绝不修改 14 个既有 Phase 1a 核心模块**：若实施中发现任何需求看似必须改动 14 个核心模块方可实现，**立即停机、不予改动**，并在 `deviations` 中明确标注「不建议做」及纯适配器侧替代方案（例如：利用既有 `BatchSpec` + `publish_parquet_batch` 串联发布、利用 `SafeStore.load(obs_batch_dirs)` 仅加载两张观测表，绝不修改 `parquet_batch.py`、`safe_view.py`、`report_snapshot.py`、`renderer.py` 或 `__init__.py`）。
- **绝不修改 `tests/test_rmb_fx_spec_traceability.py`** 及其他 25 个既有测试文件与 `tests/fixtures/`。
- **绝不执行**任何外网抓取/HTTP/Socket I/O、不触碰生产数据目录、不修改 `requirements.txt` / `.github/workflows/ci.yml` / Docker 镜像、不回改历史 `.ai/tasks/` 文档。
- 本轮**不含**宏观与 10Y 利差离线适配器（留 D6c）、同刻在岸/离岸价差（留 D6d）。

### 13.2 风险与防控清单

1. **在 `safe_adapter.py` 书写裸字符串错码导致 AST 重复计数或漏登记**：防控——所有 `raise AdapterError(...)` 一律传入从 `adapter_base` 导入的 `CODE_ADAPTER_*` 常量标识符，第 11 节第 11 项脚本强制断言 `len(ast_codes.get("safe_adapter.py", {})) == 0`。
2. **`SafeStore.load` 误传 `core.release` 批次导致 `SAFE_SCOPE_UNSUPPORTED`**：防控——`SafeStore._load_one`（`safe_view.py:138-145`）仅接收 `safe.crossborder_monthly` 与 `safe.fx_conversion_monthly`，调用方固定传 `[m.path for m in (pub.crossborder_manifest, pub.conversion_manifest) if m is not None]`（`core.release` 由观测批次清单的 `release_batches` 自动加载）。
3. **Part C 改 `adapter_base.py` / `fx_adapter.py` 引起既有附录 A 行号漂移**：防控——实现定稿后按源码实际行号重算并更新附录 A，强制通过 `pytest tests/test_rmb_fx_spec_traceability.py` 与 `suggest_appendix_updates(...) == []` 双重核对。
4. **`VERIFIED_DATE_ONLY` 与 `official v1` 两截面混用同一 `published_date` 导致基期也被 11-16 阻断**：防控——2026-09 基期 SAFE 归档明确使用 `published_date=date(2026, 10, 16)`（`available_at=2026-10-17T00:00:00+08:00`），仅 2026-10 当期 SAFE 归档使用 `published_date=date(2026, 11, 16)`（`available_at=2026-11-17T00:00:00+08:00`），从而精准隔离 11-16 18:00（阻断当期）与 11-17 00:00（放行当期）。
5. **交接文档与测试样例自触 `check_redaction`**：防控——所有路径示例转写描述，测试负向私有路径样本采用运行时拼接，交付前对全部实现文件、`impl_diff` 与 `.ai/tasks/` 文档逐一运行 `check_redaction` 确认零命中。
6. **负向对照污染主工作区**：防控——三组对照全部在独立 `mktemp -d` 副本执行并在命令末尾立即 `rm -rf` 清理。
