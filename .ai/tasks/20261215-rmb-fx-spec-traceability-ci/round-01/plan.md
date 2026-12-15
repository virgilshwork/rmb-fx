# 实现计划：规范追踪自动化 CI 校验与附录 A 深度补齐（Task D5.1）

---

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-spec-traceability-ci`（Task D5.1） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `7870c9e28f7c9436c20348ca3d4c3431f0783b51`（短 SHA `7870c9e2`，PR #15 合并提交） |
| 任务分支与 PR 目标 | `test/rmb-fx-spec-traceability-ci` → `main` |
| Plan 生成时间 | `2026-12-15T07:32:46Z` |
| 规划方 / 执行方 | `agy`（仅产出本计划，不改业务代码/规范文档/测试）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（实测 `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`） |

### 1.1 `task_summary`

本任务承接 D5（PR #15）终审 `review.md` §5.2 留下的三条非阻断治理建议（`S-1` / `S-2` / `S-3`），在 Phase 1a 收官且规范与 14 个模块零漂移的窗口期，一次收口 `docs/spec/unified_spec_v1_1.md` 附录 A 的 6 条深度 AST 错码补齐与 4 处细节行段/章节对齐（含实测顺带发现的 `SCHEMAS["core.release"]["v1"]` 截断行段）。同时新增纯 Python 标准库实现的规范追踪自动化测试 `tests/test_rmb_fx_spec_traceability.py`（12 条 `test_d5_1_*` 用例），覆盖 6 类结构/行号/重复/AST 全量错码/枚举门禁/脱敏不变量及 5 组 `tmp_path` 合成负向自测，并天然接入现有 GitHub Actions 双步骤而零改动 `ci.yml`。全过程对 `src/` 14 个模块与既有 299 / 324 条测试零改动，为 Phase 1b 演进建立防规范漂移的持续 CI 门禁。

### 1.2 Scope 声明与硬约束

**允许改动路径（仅此 3 处）**：
1. 新增：`tests/test_rmb_fx_spec_traceability.py`（按 D5.1-1 锁定命名）
2. 最小改动：`docs/spec/unified_spec_v1_1.md`（仅收口终审 S-1 与 S-2，含实测同类行段截断 1 处；不改动任何已裁决业务口径与正文 8 章结构）
3. 交接目录：`.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/`（仅新增 `report.md` 及后续评审产物；禁止修改 `request.md` 与本 `plan.md`）

**禁止触碰（硬约束）**：
- **不改 `src/`**：`src/domains/rmb_fx/` 下全部 14 个 Python 模块（`__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py`）及 `src/` 其余目录**零改动**。
- **不改既有 `tests/`**：仓库既有全部测试文件（`rmb_fx` 299 条 / 全量 324 条）**零改动、零删改行、零放宽断言**。
- **不改 `.github/workflows/ci.yml`**：工作流定义零改动，不触发 PAT Workflows 权限变更。
- **不改依赖与历史归档**：禁止修改 `requirements.txt`、`Dockerfile`、`docker-compose.yml` 及 `.ai/tasks/20261214-*` 等历史已归档任务文档。
- **不触碰外部与生产环境**：不接外部网络、不触碰生产数据目录、不重建/切换 Docker 镜像、不启定时调度；本任务不构成 Phase 1b 或生产变更授权。

---

## 2. 待决项定稿（D5.1-1、D5.1-2）

### 2.1 D5.1-1：测试文件命名、CI 覆盖方式与各组计数推算

- **唯一锁定文件名**：**`tests/test_rmb_fx_spec_traceability.py`**
- **锁定理由**：
  1. 实读 `.github/workflows/ci.yml`（L39–L49），CI `test` job 固定执行两个 pytest 步骤：
     - Step 6 `Run rmb_fx tests`（L39–L43）：`pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py`
     - Step 7 `Run full test suite`（L45–L49）：`pytest -q -p no:cacheprovider tests/`
  2. 采用 `tests/test_rmb_fx_spec_traceability.py` 可同时命中 `tests/test_rmb_fx_*.py` 与 `tests/` 两个步骤，使规范追踪门禁在域内定向回归与全仓回归中**双重生效**，且无需改动 `.github/workflows/ci.yml`（遵守硬约束并规避 PAT Workflows 权限限制），亦与既有 16 个 `tests/test_rmb_fx_*.py` 文件命名保持完全一致。
  3. 若沿用终审 S-3 随口提及的 `tests/test_spec_traceability.py`，将会漏出 `Run rmb_fx tests` 步骤，使域内快速自测无法覆盖规范一致性，故予以否决。

- **各隔离组期望计数推算（新文件锁定 `N = 12` 条 `test_d5_1_*` 用例）**：

| 组别 | 测试范围 | 起点基线（`7870c9e2`） | 本任务新增 | 期望通过数 | CI 覆盖步骤 |
|---|---|---:|---:|---:|---|
| ① | `tests/test_rmb_fx_policy_events.py` | 7 | +0 | **7** | `Run rmb_fx tests` + `Run full test suite` |
| ② | `tests/test_rmb_fx_renderer.py` | 20 | +0 | **20** | `Run rmb_fx tests` + `Run full test suite` |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 39 | +0 | **39** | `Run rmb_fx tests` + `Run full test suite` |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | +0 | **71** | `Run rmb_fx tests` + `Run full test suite` |
| ⑤ | **新增**：`tests/test_rmb_fx_spec_traceability.py` | 0 | **+12** | **12** | `Run rmb_fx tests` + `Run full test suite` |
| ⑥ | `tests/test_rmb_fx_*.py`（`rmb_fx` 全量） | 299 | **+12** | **311** | Step 6 `Run rmb_fx tests` |
| ⑦ | `tests/`（仓库全量，含 25 条非 `rmb_fx` 用例） | 324 | **+12** | **336** | Step 7 `Run full test suite` |

自洽校验：`299 + 12 = 311`；`324 + 12 = 336`；`336 - 311 = 25`（非 `rmb_fx` 测试数不变）。

### 2.2 D5.1-2：附录 A 行号命中判定口径、报错格式与一键同步策略

针对附录 A 全部 5 类条目（共 279 行），写死如下**抗脆弱但零放水**的命中判定规则（不靠硬编码白名单绕过，也不因中文描述条目退化为只判非空行）：

| 附录 A 类别 | 声明行段 `[start, end]` 命中判定规则 |
|---|---|
| **`模块路径`**（14 行） | 目标 `.py` 文件真实存在；声明为 `start == end == 1`；标识名列路径与出处列文件一致；文件第 1 行非空（含模块 docstring 或代码）；14 行集合与 `src/domains/rmb_fx/*.py` 双向完全一致。 |
| **`错码`**（195 行） | 从「规范口径值」列提取首个反引号错码名 `CODE`（匹配 `^[A-Z][A-Z0-9_]{2,}$`）：① 声明行段 `[start, end]` 内**必须出现该错码的字符串字面量** `"CODE"` 或 `'CODE'`；② 若标识名列为 `CODE_*` 常量，行段内**同时必须出现** `\b<CODE_CONST>\b`；③ 若 AST 扫描确认某错码在对应模块**仅**通过异常类属性 `code = "CODE"` 定义（非抛错调用字面量，如 `versioning.py:26` 的 `VERSION_ORDER_UNVERIFIED`），其「规范口径值」注释**不得**错标为 `字面量抛错`，须标注类属性语义（如含 `类属性` 或 `` `code` ``）。 |
| **`枚举与常量`**（26 行） | 从「标识名」列提取反引号中的 Python 标识符 `SYM`：① 声明行段 `[start, end]` 内**必须出现**词边界匹配 `\bSYM\b`；② 若为多行行段（`start < end`），行段内括号 `()` / `{}` / `[]` 必须左右配平（防漏闭括号）。 |
| **`对象与字段`**（22 行） | 三项同时满足：① **定义锚点命中**——dataclass/类（如 `Release`、`PolicyEvent`）在 `start` 行命中 `class <ClassName>`；`SCHEMAS["<obj>"]["v1"]` 在 `start` 行命中 `"<obj>"`；`REQUIRES_RELEASE` 在 `start` 行命中 `REQUIRES_RELEASE`；JSON 产物字典/键元组（`checklist.json`、`render_manifest.json`、`snapshot.json`、`pointer.json`）在 `start` 行命中赋值定义起始（含 `=` 与 `{` 或 `(`）；② **括号完整闭合**——行段 `[start, end]` 内 `()`、`{}`、`[]` 均须左右配平（剔除字符串字面量/注释干扰或按源码块配平）；③ **正向字段/列/键全命中**——从「规范口径值」列移除括号内否定说明（如 `（**不含** ...）`）与纯文字引用（如 `见该元组字面量`）后，提取全部反引号字段/列/键名，每一项均须在 `[start, end]` 行段内命中。 |
| **`公式与门禁`**（22 行） | 按标识名形态分级判定：① 以 `` `def <fn>` `` 开头（9 行）：`start` 行须匹配 `\bdef\s+<fn>\b`；且若 `<fn>` 在规范正文（`## 附录 A` 之前）被显式提及，则该行「对应章节」列声明的章节（如 `§3.1`、`§7`）正文中**必须包含 `<fn>`**；② `<Class>.<method>` 形式（如 `ViewStore.select_as_of`）：`[start, end]` 内须匹配 `\bdef\s+<method>\b`；③ 纯 Python 标识符（`FORMULA_CNY_PER_USD`、`FORMULA_USD_PER_CNY`、`compute_mom`、`flash_report`）：`[start, end]` 内须匹配 `\b<ident>\b`；④ 语义/公式短语条目（8 行，如 `verifiable_source`、`pp_change = current - base`、`period_label="1–2 月"`、`pending_release`、`mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct`、`(CN - US) * 100`、`SAFE 净额与金额变动...`、`E 频政策利率阶梯...`）：`start` 行非空且非纯注释，若 `start` 行为 `def` 定义行则用 AST 取完整函数体 `[node.lineno, node.end_lineno]` 校验命中对应稳定代码标记（如 `verifiable_source`、`net_change`、`pp_change`、`get_step_rate`、`period_label`、`prior_reference`/`pending_release`），若为表达式行则校验当行命中核心变量/常量标记（`fx_monthly.py:625` 含 `self_mom_pct` 与 `official_mom_pct`；`yield_spread.py:532` 含 `spread_bp` 与 `100`）。 |

- **报错信息统一格式（硬要求）**：
  每条失配诊断必须采用单行结构化格式，至少包含**源码文件名、条目名、声明行段、失败原因与自动定位的候选实际行号**：
  ```text
  [SPEC_TRACE_FAIL] <rel_path>:<start>-<end> | category=<类别> | item=<标识名> | reason=<具体失败原因> | suggested_line=<实际候选行号或NOT_FOUND>
  ```
  - 单行引用可输出 `<rel_path>:<start>`；候选实际行号由 AST/文本扫描在同模块内自动反查（如 `586`、`627-630`、`749-766`），无命中时输出 `NOT_FOUND`。
  - AST 错码双向对账失败时，同样输出缺失/多余错码的模块名、错码名与 AST 实测行号。

- **Phase 1b 改动代码后的「一键同步」操作规程**：
  `tests/test_rmb_fx_spec_traceability.py` 导出纯函数 `suggest_appendix_updates(spec_path, src_dir) -> list[str]`（只读输出建议行清单，**严禁自动静默改写 `docs/spec/unified_spec_v1_1.md`**，以维持规范修改的显式人工复核纪律）。Phase 1b 改动 `src/domains/rmb_fx/*.py` 导致行号漂移或新增错码时：
  1. 执行 `pytest -q tests/test_rmb_fx_spec_traceability.py`，报错输出直接汇总全部失配条目的 `[SPEC_TRACE_FAIL]` 清单及 `suggested_line`；
  2. 或运行只读定位命令一键打印全部待同步行段与待补入的新错码 Markdown 草稿行：
     ```bash
     PYTHONPATH=. python3 -c "from pathlib import Path; from tests.test_rmb_fx_spec_traceability import suggest_appendix_updates; print('\n'.join(suggest_appendix_updates(Path('docs/spec/unified_spec_v1_1.md'), Path('src/domains/rmb_fx'))))"
     ```
  3. 人工复核后同步更新 `docs/spec/unified_spec_v1_1.md` 附录 A 并复跑测试至全绿。

---

## 3. `docs/spec/unified_spec_v1_1.md` 附录 A 精确改动设计（S-1、S-2 与计数更新）

以下全部行号均基于当前 `main @ 7870c9e2` 实读源码与实读 `docs/spec/unified_spec_v1_1.md` 核实确认，不照抄历史估计值。

### 3.1 终审 S-1：补齐 6 条深度 AST 错码 + 修正 `VERSION_ORDER_UNVERIFIED` 注释

#### (a) 源码实测位置清单

| # | 错码 | 源码实测位置 | 定义/抛出形式与实读代码摘要 |
|---|---|---|---|
| 1 | `MANIFEST_MISSING` | `src/domains/rmb_fx/parquet_batch.py:586` | `_load_manifest` 内动态异常类形参抛错：`raise raise_as("MANIFEST_MISSING", f"{path} 不存在")` |
| 2 | `MANIFEST_TIMESTAMP_INVALID` | `src/domains/rmb_fx/parquet_batch.py:627-630` | `_load_manifest` 内两处 `raise_as` 抛错：L627 非 ISO 时间（`ValueError`）与 L629–L632（L630 字面量）`published_at.tzinfo is None` |
| 3 | `BASE_OBSERVATION_MISSING` | `src/domains/rmb_fx/monthly.py:569` | `compute_pp_change` 内 `PpChangeValue.blocker_code` 基期状态字典映射：`STATE_MISSING: "BASE_OBSERVATION_MISSING"` |
| 4 | `OBSERVATION_MISSING` | `src/domains/rmb_fx/monthly.py:581` | `compute_pp_change` 内 `PpChangeValue.blocker_code` 当期状态字典映射：`STATE_MISSING: "OBSERVATION_MISSING"` |
| 5 | `OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/monthly.py:570`（当期另见 `L582`） | `compute_pp_change` 内 `PpChangeValue.blocker_code` 状态字典映射：`STATE_WITHDRAWN: "OBSERVATION_WITHDRAWN"` |
| 6 | `OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/monthly.py:571`（当期另见 `L583`） | `compute_pp_change` 内 `PpChangeValue.blocker_code` 状态字典映射：`STATE_SUPPRESSED: "OBSERVATION_SUPPRESSED"` |
| 7 | `VERSION_ORDER_UNVERIFIED`（仅改注释） | `src/domains/rmb_fx/versioning.py:26` | `class VersionOrderUnverified(Exception)`（L23–L35）类体内属性 `code = "VERSION_ORDER_UNVERIFIED"` |

#### (b) 附录 A 精确新增 6 行（建议追加于附录 A 错码段末尾或紧随对应模块之后，保持零重复）

```markdown
| 错码 | §7 | `MANIFEST_MISSING` | `MANIFEST_MISSING`（`raise_as` 动态异常抛错） | `src/domains/rmb_fx/parquet_batch.py:586` |
| 错码 | §7 | `MANIFEST_TIMESTAMP_INVALID` | `MANIFEST_TIMESTAMP_INVALID`（`raise_as` 动态异常抛错） | `src/domains/rmb_fx/parquet_batch.py:627-630` |
| 错码 | §7 | `BASE_OBSERVATION_MISSING` | `BASE_OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:569` |
| 错码 | §7 | `OBSERVATION_MISSING` | `OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:581` |
| 错码 | §7 | `OBSERVATION_WITHDRAWN` | `OBSERVATION_WITHDRAWN`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:570` |
| 错码 | §7 | `OBSERVATION_SUPPRESSED` | `OBSERVATION_SUPPRESSED`（`PpChangeValue.blocker_code` 字典映射） | `src/domains/rmb_fx/monthly.py:571` |
```

#### (c) `VERSION_ORDER_UNVERIFIED` 注释微调（`docs/spec/unified_spec_v1_1.md` 实测 L531）

- **改前**：
  ```markdown
  | 错码 | §7 | `VERSION_ORDER_UNVERIFIED` | `VERSION_ORDER_UNVERIFIED`（字面量抛错） | `src/domains/rmb_fx/versioning.py:26` |
  ```
- **改后**：
  ```markdown
  | 错码 | §7 | `VERSION_ORDER_UNVERIFIED` | `VERSION_ORDER_UNVERIFIED`（异常类属性 `code`） | `src/domains/rmb_fx/versioning.py:26` |
  ```

### 3.2 终审 S-2 三处细节 + 实测同类截断 1 处（均以实测行号为准）

| 项 | 规范文件实测行号 | 标识名 | 改前 | 改后 | 源码实测依据 |
|---|---|---|---|---|---|
| **S-2a** | `docs/spec/unified_spec_v1_1.md` L304 | `checklist.json`（16 键） | 出处 `src/domains/rmb_fx/renderer.py:749` | 出处 `src/domains/rmb_fx/renderer.py:749-766` | `src/domains/rmb_fx/renderer.py:749` 为 `checklist: dict[str, Any] = {`，L750–L765 为全部 16 顶层键，L766 为闭括号 `}` |
| **S-2b** | `docs/spec/unified_spec_v1_1.md` L305 | `render_manifest.json`（13 键） | 出处 `src/domains/rmb_fx/renderer.py:74-78` | 出处 `src/domains/rmb_fx/renderer.py:74-79` | `src/domains/rmb_fx/renderer.py:74` 为 `_MANIFEST_KEYS = (`，L75–L78 为全部 13 键，L79 为闭括号 `)` |
| **S-2c** | `docs/spec/unified_spec_v1_1.md` L424 | `def check_macro_series_row` | 对应章节 `§7` | 对应章节 `§3.1`（出处保持 `src/domains/rmb_fx/gates.py:345`） | 源码 `src/domains/rmb_fx/gates.py:345-357` 定义 `def check_macro_series_row`；规范正文唯一描述位于 §3.1（`docs/spec/unified_spec_v1_1.md` L85），§7 未提及 |
| **S-2d（实测顺带发现同类截断）** | `docs/spec/unified_spec_v1_1.md` L296 | `SCHEMAS["core.release"]["v1"]`（12 列） | 出处 `src/domains/rmb_fx/parquet_batch.py:57-72` | 出处 `src/domains/rmb_fx/parquet_batch.py:57-75` | 源码 `src/domains/rmb_fx/parquet_batch.py:57-75` 中 L72 为 `"published_at": "VARCHAR",`，**L73 为第 12 列 `"first_seen_at": "VARCHAR",`**，L74–L75 为两层闭括号 `},` 与 `},`；修正后与其余 6 个 `SCHEMAS` 行段（`76-87` / `88-102` / `103-117` / `118-132` / `133-148` / `149-159`）完全对齐，全部 22 行 `对象与字段` 均满足字段全命中与括号闭合 |

### 3.3 附录 A 计数更新与 AST 错码口径取舍说明

- **AST 5 类全量扫描 14 模块实测结果（精确 `195` 条，无额外隐藏错码）**：

| 模块 | 原附录 A（`7870c9e2`） | AST 5 类实测 | 差值（S-1 补齐） | 说明 |
|---|---:|---:|---:|---|
| `__init__.py` | 0 | 0 | 0 | 纯聚合导出 |
| `contracts.py` | 0 | 0 | 0 | 纯 dataclass 与枚举 |
| `fx_monthly.py` | 21 | 21 | 0 | `CODE_*` 10 + 字面量抛错 11 |
| `gates.py` | 26 | 26 | 0 | 字面量抛错 26 |
| `monthly.py` | 6 | **10** | **+4** | 字面量抛错 6 + `blocker_code` 字典映射 4 |
| `parquet_batch.py` | 25 | **27** | **+2** | 字面量/辅助抛错 25 + `raise_as` 动态抛错 2 |
| `policy_events.py` | 11 | 11 | 0 | `CODE_*` 11 |
| `publish.py` | 6 | 6 | 0 | 字面量抛错 6 |
| `renderer.py` | 13 | 13 | 0 | `CODE_*` 13 |
| `report_snapshot.py` | 37 | 37 | 0 | `CODE_*` 37 |
| `safe_view.py` | 15 | 15 | 0 | `CODE_*` 6 + 字面量抛错 9 |
| `versioning.py` | 5 | 5 | 0 | 字面量抛错 4 + 异常类属性 `code` 1 |
| `view.py` | 7 | 7 | 0 | 字面量抛错 7 |
| `yield_spread.py` | 17 | 17 | 0 | `CODE_*` 10 + 字面量抛错 7 |
| **合计** | **189** | **195** | **+6** | **`CODE_*` 87 + 非 `CODE_*` 108 = 195** |

- **AST 口径取舍审计（为何精确为 195 而非更多）**：
  对 14 个模块其余全部 `^[A-Z][A-Z0-9_]{2,}$` 字符串字面量逐条审计确认：
  1. `report_snapshot.py` 中出现的 `CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`OBSERVATION_INVALID`、`AVAILABLE_AT_AMBIGUOUS`、`SAFE_AVAILABLE_AT_AMBIGUOUS`、`NAIVE_DATETIME` 均属 `_YIELD_ADVISORY_CODES` 分类白名单或 `if exc.code == ...` 消费下游模块错码的分支，以及 `_blocker(..., "OBSERVATION_INVALID", ...)` 复用 `yield_spread.py` 错码，并非该模块新定义或新抛出的错码；
  2. 其余大写字面量为 DuckDB SQL 类型名（`VARCHAR`/`DATE`/`DOUBLE`/`BOOLEAN`）、事务关键词（`COMMIT`/`ROLLBACK`）、枚举成员值（`NSA`/`UNKNOWN`/`GLOBAL`/`DATA_WITHDRAWN` 等）与 `__all__` 符号名字符串。
  因此采用 `request.md` §2.2 明确的 **5 类 AST 口径**（① 顶层 `CODE_*` 常量赋值、② `*Error("X", ...)`、③ `_fail("X", ...)`、④ 异常类属性 `code = "X"`、⑤ `raise_as("X", ...)` 及 `blocker_code` 赋值/字典映射）即可无歧义、零白名单硬编码地精确收敛至 **195 条**。

- **附录 A 总行数与正文计数核对**：
  - 附录 A 数据行：**`273 → 279`**（分类分布：`模块路径 14` / `对象与字段 22` / `枚举与常量 26` / `错码 195` / `公式与门禁 22`）；
  - 规范全文总行数：**`536 → 542`**；
  - 实测核查 `docs/spec/unified_spec_v1_1.md` 正文未硬编码 `273` 或 `189` 字样（仅 §2.2 L50 记载 `14 个文件`，保持不变），故正文无需改写任何历史计数文案，亦不在文档引入易漂移的冗余硬编码计数；测试侧采用**AST 与附录 A 双向集合相等**（缺失为 0、多余为 0）而非硬编码 `== 195`，确保后续 Phase 1b 同步新增错码与附录条目时测试保持抗脆弱。

---

## 4. 测试设计（`tests/test_rmb_fx_spec_traceability.py`）

### 4.1 文件结构与依赖边界

- **仅使用 Python 标准库**：`ast`、`dataclasses`、`enum`、`importlib`、`pathlib`、`re`、`types`（以及 `pytest`）；**不新增任何第三方依赖**。
- **零顶层业务导入**：不在文件顶层 `from src.domains.rmb_fx import ...`，仅在 `check_enum_contracts` 内通过 `importlib.import_module` 延迟导入 `contracts`、`policy_events`、`report_snapshot`，防止任何导入期副作用或负向对照 collection error。
- **路径定位**：`REPO_ROOT = Path(__file__).resolve().parents[1]`，`SPEC_PATH = REPO_ROOT / "docs" / "spec" / "unified_spec_v1_1.md"`，`SRC_DIR = REPO_ROOT / "src" / "domains" / "rmb_fx"`；所有校验纯函数均接受显式 `spec_path` / `spec_text` / `src_dir` 参数，既服务现网校验，又直接用于 `tmp_path` 合成负向单测。

### 4.2 可复用纯函数接口设计（9 个）

```python
@dataclass(frozen=True)
class AppendixRow:
    line_no: int        # 在规范文档中的行号（1-based）
    category: str       # 类别：5 枚举之一
    chapter: str        # 对应章节，如 §2 / §3 / §3.1 / §5 / §6 / §7
    item: str           # 标识名原文
    norm_value: str     # 规范口径值原文
    ref_raw: str        # 源码出处原文
    rel_path: str       # 归一化相对路径，如 src/domains/rmb_fx/gates.py
    module: str         # 模块文件名，如 gates.py
    start_line: int     # 起始行（1-based）
    end_line: int       # 结束行（1-based）
```

| # | 函数签名 | 核心职责与返回 |
|---|---|---|
| 1 | `load_spec_text(spec_path: Path) -> str` | 校验文件存在并以严格 `utf-8` 读取全文（失败抛明确异常）。 |
| 2 | `parse_appendix_rows(spec_text: str) -> tuple[list[AppendixRow], list[str]]` | 定位 `## 附录 A` 表格并解析全部数据行；返回 `(rows, format_errors)`，校验 5 列结构、5 类别合法性与 `src/domains/rmb_fx/<mod>.py:<start>[-<end>]` 出处格式。 |
| 3 | `scan_error_codes_ast(src_dir: Path) -> dict[str, dict[str, list[tuple[str, int]]]]` | 遍历 `src_dir/*.py` 解析 AST，提取全部 5 类错码来源：`CODE_CONST`（顶层 `CODE_*` 常量）、`ERROR_CALL`（`*Error("X", ...)`）、`FAIL_HELPER`（`_fail("X", ...)`）、`CLASS_ATTR`（类体内 `code = "X"`）、`RAISE_AS`（`raise_as("X", ...)`）与 `BLOCKER_CODE_MAP`（对 `blocker_code` 的赋值/注解赋值表达式树中所有 `UPPER_SNAKE` 字面量）；返回 `module -> code -> [(kind, lineno), ...]`。 |
| 4 | `check_line_refs(spec_text: str, repo_root: Path, src_dir: Path) -> list[str]` | 扫描全文所有完整路径（`src/domains/rmb_fx/<mod>.py:<s[-e]>`）与短文件名（`<mod>.py:<s[-e]>`）行号引用以及畸形引用（如 `start > end`、`:0`、缺失文件、行号超过文件总行数），返回错误列表。 |
| 5 | `check_duplicates(rows: list[AppendixRow]) -> list[str]` | 检查两层唯一性：① `(category, module, item)` 零重复；② 对 `category == "错码"` 额外检查 `(category, module, extracted_code)` 零重复（防止同模块同一错码同时以 `CODE_X` 与 `X` 登记两次）。 |
| 6 | `check_symbol_hits(spec_text: str, rows: list[AppendixRow], src_dir: Path, ast_codes: dict | None = None) -> list[str]` | 按第 2.2 节 D5.1-2 规则逐行校验全部 5 类条目（含对象字段全覆盖、括号配平、`def <fn>` 章节正文归属一致性、`CLASS_ATTR`-only 错码注释一致性），每条失配按 `[SPEC_TRACE_FAIL] ... | suggested_line=...` 格式化输出。 |
| 7 | `check_enum_contracts(spec_text: str, rows: list[AppendixRow]) -> list[str]` | 延迟导入 `contracts`、`policy_events`、`report_snapshot`，核对：① `contracts.py` 全部 10 个 `Enum` 类名及其全部成员 `.value` 均在规范正文与附录 A 登记；② `ALLOWED_REPORT_KINDS`、`CORRECTION_REASON_CODES`、`CORRECTION_AFFECTED_SECTIONS`、`ALLOWED_ECONOMIES`、`ALLOWED_EVENT_TYPES` 全成员均已登记；③ `RELEASE_GATE_TABLE_V1` 为 `MappingProxyType`、键集与 `ALLOWED_REPORT_KINDS` 一致，且各档 `required_domains`/`optional_domains`/`require_customer_conversion`/`allow_build_snapshot` 契约与 §7 一致。 |
| 8 | `check_redaction(text: str) -> list[str]` | 扫描文本是否命中 5 类禁项：① 私网 IPv4（`10.x` / `172.16-31.x` / `192.168.x`）；② 私有绝对路径（`/[h]ome/`、`/[U]sers/`、`C:\[U]sers\`、`/[r]oot/`、`/[s]rv/`、`/[w]orkspace/agent-loop`）；③ 个人邮箱（排除 `@local`）；④ 凭据/令牌前缀（`[g]hp_`、`[g]ithub_pat_`、`sk-[A-Za-z0-9]{16,}`、`AKIA[0-9A-Z]{16}`）；⑤ 历史废弃路径 `finance-data/domains/rmb_fx/`。 |
| 9 | `suggest_appendix_updates(spec_path: Path, src_dir: Path) -> list[str]` | 组合调用上述只读校验函数，汇总全部行段漂移建议、缺失错码 Markdown 草稿行与悬空条目提示，供 Phase 1b 一键查看同步清单。 |

### 4.3 6 类不变量 → 12 条 `test_d5_1_*` 用例逐条映射表

| 编号 | pytest 用例名 | 对应 `request.md` §2.2 不变量 | 核心断言内容 | 回退 `7870c9e2` 负向对照预期 |
|---|---|---|---|---|
| **T-01** | `test_d5_1_spec_exists_utf8_and_module_paths_exact_match` | 不变量 1（文档结构与路径存在性） | 规范文件存在且 UTF-8 可读；含 `## 1.` ~ `## 8.` 及 `## 附录 A`；`parse_appendix_rows` 零格式错误；附录 A `模块路径` 集合与 `src/domains/rmb_fx/*.py`（14 模块）精确双向一致 | PASS |
| **T-02** | `test_d5_1_all_line_refs_valid_and_in_bounds` | 不变量 2（行号引用格式与零越界） | `check_line_refs` 对全文所有完整与短路径 `file:line[-end]` 引用返回空错误列表（文件存在、`1 <= start <= end <= total_lines`、零非法格式） | PASS |
| **T-03** | `test_d5_1_appendix_a_no_duplicate_entries` | 不变量 3a（附录 A 零重复） | `check_duplicates` 返回空错误列表（`(类别, 模块, 条目名)` 与错码 `(类别, 模块, 错码值)` 均零重复） | PASS |
| **T-04** | `test_d5_1_appendix_a_symbol_and_range_hits` | 不变量 3b（符号/错码行段命中 + 对象完整闭合 + 章节归属） | `check_symbol_hits` 返回空错误列表（含 5 类命中、全部 22 行 `对象与字段` 字段覆盖与括号配平、`def <fn>` 章节正文归属一致、`CLASS_ATTR` 错码注释无误标） | **FAIL**（精准捕获 S-2 三处 + L296 截断 + `VERSION_ORDER_UNVERIFIED` 注释失配） |
| **T-05** | `test_d5_1_ast_error_codes_bidirectional_parity` | 不变量 4（AST 全量 5 类错码双向对账） | `scan_error_codes_ast` 扫描结果与附录 A `错码` 集合按 `(module, code)` 双向一致（`missing == set()`、`extra == set()`），报错信息含模块、错码与 AST 实测行号 | **FAIL**（精准捕获 S-1 缺失的 6 条错码：`parquet_batch.py` 2 条 + `monthly.py` 4 条） |
| **T-06** | `test_d5_1_enums_and_release_gate_table_match_spec` | 不变量 5（关键枚举与门禁契约一致性） | `check_enum_contracts` 返回空错误列表（10 个 `contracts.py` 枚举 + 5 组报告/政策常量 + `RELEASE_GATE_TABLE_V1` 不可变性与三档门禁契约全一致） | PASS |
| **T-07** | `test_d5_1_spec_redaction_and_forbidden_terms_clean` | 不变量 6a（脱敏红线扫描） | `check_redaction(load_spec_text(SPEC_PATH))` 返回空列表（零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌、零废弃旧路径） | PASS |
| **T-08** | `test_d5_1_self_test_catches_line_out_of_bounds` | 不变量 6b（`tmp_path` 负向自测 1：行号越界） | 夹具 1 触发并精准捕获行号超上限、倒置行段、零行号、不存在文件 4 种故障 | **PASS**（独立 `tmp_path`） |
| **T-09** | `test_d5_1_self_test_catches_duplicate_appendix_rows` | 不变量 6b（`tmp_path` 负向自测 2：附录重复行） | 夹具 2 触发并精准捕获同 `(类别, 模块, 条目名)` 重复及同模块 `CODE_X` + `X` 同错码重复 | **PASS**（独立 `tmp_path`） |
| **T-10** | `test_d5_1_self_test_catches_unregistered_source_error_code` | 不变量 6b（`tmp_path` 负向自测 3：源码新增未登记错码） | 夹具 3 覆盖全部 5 类 AST 形式新增错码未登记 + 1 条附录悬空多余错码，双向精准检出 | **PASS**（独立 `tmp_path`） |
| **T-11** | `test_d5_1_self_test_catches_private_ip_and_redaction_leaks` | 不变量 6b（`tmp_path` 负向自测 4：文档泄漏私网 IP 等） | 夹具 4 动态拼接私网 IP / 私有路径 / 个人邮箱 / 伪令牌 / 废弃旧路径，5 类全部命中；干净文本（含 `hermes@local`）零误报 | **PASS**（独立 `tmp_path`） |
| **T-12** | `test_d5_1_self_test_catches_symbol_line_drift` | 不变量 6b 加强（`tmp_path` 负向自测 5：行段漂移与截断） | 夹具 5 构造错码行号飘移至空行、对象字典漏闭括号与字段、函数章节错标，验证 `[SPEC_TRACE_FAIL]` 含文件名/条目名/声明行段与 `suggested_line` | **PASS**（独立 `tmp_path`） |

### 4.4 `tmp_path` 负向单测故障夹具构造要点

1. **夹具 1（行号越界，`T-08`）**：在 `tmp_path / "src" / "domains" / "rmb_fx" / "mock_mod.py"` 写入 5 行代码；在 `tmp_path / "spec.md"` 写入 4 处故障引用：`mock_mod.py:1-99`（超总行数）、`mock_mod.py:6`（单行越界）、`mock_mod.py:4-2`（起止倒置）、`ghost.py:1`（文件缺失），断言 `check_line_refs` 精确返回 4 条诊断且含文件名与行段。
2. **夹具 2（附录重复行，`T-09`）**：构造最小规范片段含 `## 附录 A`，写入两条相同 `(错码, mock_mod.py, DEMO_ERR)` 行，以及一组 `(错码, mock_mod.py, CODE_DUP)` 与 `(错码, mock_mod.py, DUP)` 指向同一错码 `DUP` 的冲突行，断言 `check_duplicates` 检出两处重复并报出重复行号与条目名。
3. **夹具 3（源码新增未登记错码，`T-10`）**：在 `tmp_path / "src" / "domains" / "rmb_fx" / "mock_err.py"` 一次性写入覆盖全部 5 种 AST 形式的源码：
   - `CODE_NEW_CONST = "NEW_CONST_ERR"`
   - `raise DemoError("NEW_RAISE_ERR", "msg")`
   - `_fail("NEW_FAIL_ERR", "msg")`
   - `class CustomExc(Exception): code = "NEW_ATTR_ERR"`
   - `raise raise_as("NEW_DYNAMIC_ERR", "msg")`
   - `blocker_code = {1: "NEW_MAP_ERR"}`
   在模拟附录 A 中仅登记其中 0 条并故意放入 1 条源码不存在的 `GHOST_EXTRA_ERR`；断言 `scan_error_codes_ast` 检出全部 6 条未登记错码（含各自正确行号），且双向对账检出 `missing=6`、`extra=1`。
4. **夹具 4（文档泄漏私网 IP 与脱敏违规，`T-11`）**：**严禁在测试源码中直接字面写出私网 IP、私有路径、个人邮箱或令牌前缀**（避免测试文件自身触发仓库脱敏扫描）；必须以字符串拼接动态构造样本，例如：
   - 私网 IP：`"10." + "20.30.40"`、`"192." + "168.1.99"`、`"172." + "16.0.5"`
   - 私有路径：`"/h" + "ome/alice/proj"`、`"/U" + "sers/bob/repo"`、`"C:\\U" + "sers\\bob"`
   - 个人邮箱：`"alice" + "@example.com"`
   - 凭据令牌：`"gh" + "p_" + "A" * 36`、`"sk-" + "a1b2c3d4e5f6g7h8i9"`
   - 废弃旧路径：`"finance-data/" + "domains/rmb_fx/"`
   同时构造含 `hermes@local` 与公开 `https://www.chinamoney.com.cn/` 的干净文档，断言违规样本全部被 `check_redaction` 捕获、干净样本返回 `[]`。
5. **夹具 5（符号行段漂移与截断，`T-12`）**：在 `tmp_path` 构造 10 行模拟模块（第 1 行为空行，第 4 行为 `raise DemoError("DRIFT_ERR", "x")`，第 6–8 行为 `obj = {"a": 1, "b": 2}`，第 10 行为 `def demo_gate(): pass`），在模拟附录 A 中将 `DRIFT_ERR` 指向第 1 行、`obj` 指向 `6-7`（漏字段 `b` 与闭括号）、`def demo_gate` 章节标 `§7` 而正文仅在 `§3.1` 提及 `demo_gate`；断言 `check_symbol_hits` 检出全部 3 处且每条报错匹配 `[SPEC_TRACE_FAIL]` 格式、`DRIFT_ERR` 给出 `suggested_line=4`。

---

## 5. 负向对照方案（历史回退 `docs/spec/unified_spec_v1_1.md` 至 `7870c9e2`）

严格在独立临时副本 `/tmp/negctl_d5_1` 执行（严禁在主工作区 `git checkout` 覆盖未提交修改），结束后立即清理：

```bash
# 0. 准备独立临时副本，仅将 docs/spec/unified_spec_v1_1.md 回退至 base_sha 7870c9e2
rm -rf /tmp/negctl_d5_1 && cp -a <ISOLATED_CHECKOUT> /tmp/negctl_d5_1
git -C /tmp/negctl_d5_1 checkout 7870c9e28f7c9436c20348ca3d4c3431f0783b51 -- docs/spec/unified_spec_v1_1.md

# A. 全量运行新规范追踪测试文件（期望：2 failed, 10 passed，NEGCTL_EXIT=1，0 errors，0 skipped）
docker run --rm --network none -v /tmp/negctl_d5_1:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"; echo "NEGCTL_EXIT=$?"

# B. 单独核验校验器自身合成夹具单测全部通过（期望：5 passed, 7 deselected，SELF_EXIT=0）
docker run --rm --network none -v /tmp/negctl_d5_1:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py -k self_test"; echo "SELF_EXIT=$?"

# 清理临时副本
rm -rf /tmp/negctl_d5_1
```

- **期望结果判定**：
  - **命令 A**：精确输出 **`2 failed, 10 passed`**（`0 skipped / 0 errors`），退出码 **`NEGCTL_EXIT=1`**，零 collection error；
    - **必败的 2 条用例**：
      1. `test_d5_1_ast_error_codes_bidirectional_parity`：精准报告缺失的 6 条 S-1 错码（`parquet_batch.py`：`MANIFEST_MISSING`、`MANIFEST_TIMESTAMP_INVALID`；`monthly.py`：`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`）；
      2. `test_d5_1_appendix_a_symbol_and_range_hits`：精准报告 S-2 三处细节（`checklist.json` L749 缺键/未闭合、`render_manifest.json` L74–L78 缺闭括号、`def check_macro_series_row` 章节错标 `§7`）+ L296 `SCHEMAS["core.release"]["v1"]` 截断 + L531 `VERSION_ORDER_UNVERIFIED` 误标「字面量抛错」。
    - **应当仍然通过的 10 条用例**：
      - **5 条校验器自身合成夹具单测**（`T-08` ~ `T-12`，`test_d5_1_self_test_*`）：全部基于 `tmp_path` 独立运行，与仓库历史 `unified_spec_v1_1.md` 解耦，命令 B 验证 **`5 passed, 7 deselected`**（`SELF_EXIT=0`）；
      - **5 条在 `7870c9e2` 基线已满足的现网不变量测试**（`T-01`、`T-02`、`T-03`、`T-06`、`T-07`）：`7870c9e2` 版文档本身已具备 14 个模块路径、0 行号越界、0 重复行、枚举/门禁一致与 0 脱敏违规，故在历史对照下如实通过。

---

## 6. 实现步骤（顺序化、含验证点与回滚点）

| 步骤 | 执行内容 | 验证点 | 回滚点 |
|---|---|---|---|
| **Step 1** | 基于 `main @ 7870c9e28f7c9436c20348ca3d4c3431f0783b51` 检出任务分支 `test/rmb-fx-spec-traceability-ci`，确认工作区干净且禁改目录零变动 | `git rev-parse HEAD` 等于 `7870c9e2...`；`git status --short` 仅含本任务 `.ai/tasks/20261215-*` 目录 | 无需回滚 |
| **Step 2** | 按第 3 节精确修订 `docs/spec/unified_spec_v1_1.md` 附录 A：补齐 S-1 的 6 条错码、修正 L531 `VERSION_ORDER_UNVERIFIED` 注释、修正 S-2 三处细节（L304 / L305 / L424）与实测顺带发现的 L296（`SCHEMAS["core.release"]["v1"]`） | `git diff -- docs/spec/unified_spec_v1_1.md` 仅涉及附录 A，正文 8 章零改动；附录 A 总行 `279`、错码 `195`、全文 `542` 行 | `git checkout -- docs/spec/unified_spec_v1_1.md` |
| **Step 3** | 按第 4 节新增 `tests/test_rmb_fx_spec_traceability.py`（9 个可复用纯函数 + 12 条 `test_d5_1_*` 用例，纯标准库、延迟业务导入、合成泄漏样本动态拼接） | 隔离容器内单跑 `tests/test_rmb_fx_spec_traceability.py`，精确 `12 passed`，耗时 ≤ 5s | `rm -f tests/test_rmb_fx_spec_traceability.py` |
| **Step 4** | 按第 5 节在 `/tmp/negctl_d5_1` 独立副本执行历史负向对照（回退 `docs/spec/unified_spec_v1_1.md` 至 `7870c9e2`） | 命令 A 精确 `2 failed, 10 passed`（`NEGCTL_EXIT=1`，0 errors，0 skipped）；命令 B 精确 `5 passed, 7 deselected`（`SELF_EXIT=0`）；清理 `/tmp/negctl_d5_1` | 临时副本操作，主工作区零污染 |
| **Step 5** | 提交实现 commit（`impl_sha`，仅含 `docs/spec/unified_spec_v1_1.md` 与 `tests/test_rmb_fx_spec_traceability.py`），在冻结镜像 + `--network none` + `:ro` + `HOME=/tmp` 下跑完第 7 节全部 7 组 pytest 与禁改/脱敏自检 | 7 组精确 `7 / 20 / 39 / 71 / 12 / 311 / 336 passed`；禁改路径 diff 为空；新文件耗时 ≤ 5s；脱敏扫描 0 命中 | `git reset --soft HEAD~1`（推送前） |
| **Step 6** | 撰写 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/report.md`（严格沿用 `AC-1` ~ `AC-10` 原始编号并含手写四段）并单独提交 `report_sha`，推送分支创建面向 `main` 的 PR，取得云端 GitHub Actions 同 SHA 绿灯后交评审 | `impl_sha..report_sha` 仅改动 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/`；云端 CI `10/10` 全部 `success` 且计数与本地 `311 / 336` 一致 | 未合并关闭 PR；已合并经新 PR `git revert -m 1 <merge_sha>` |

---

## 7. 本地验证命令与期望计数

全部命令在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、源码只读挂载 `:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`（不挂载任何生产目录）下执行：

```bash
# 0. 记录 40 位 SHA、改动路径清单与容器依赖版本
git rev-parse HEAD
git diff --name-only 7870c9e28f7c9436c20348ca3d4c3431f0783b51..HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组：policy_events（期望：7 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py"

# 2. 第 2 组：renderer（期望：20 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py"

# 3. 第 3 组：report_snapshot（期望：39 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 4. 第 4 组：既有定向基线（期望：71 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py"

# 5. 第 5 组：新增规范追踪测试单文件（期望：12 passed，退出码 0，耗时 <= 5s）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider --durations=0 tests/test_rmb_fx_spec_traceability.py"

# 6. 第 6 组：rmb_fx 全量回归（对应 CI Run rmb_fx tests；期望：311 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 7. 第 7 组：仓库全量回归（对应 CI Run full test suite；期望：336 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"

# 8. 禁改边界零改动检查（输出必须全部为空）
git diff --name-only 7870c9e28f7c9436c20348ca3d4c3431f0783b51..HEAD -- \
  src/ requirements.txt .github/workflows/ci.yml .ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/
git diff --name-only 7870c9e28f7c9436c20348ca3d4c3431f0783b51..HEAD -- tests/ \
  | grep -v '^tests/test_rmb_fx_spec_traceability\.py$' || echo "ONLY_NEW_TEST_FILE"

# 9. 附录 A 分类精确计数核验与新改动全量脱敏扫描（须输出 APPENDIX_COUNT_OK 279 err=195 与 REDACTION_CLEAN）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c '
from collections import Counter
from pathlib import Path
from tests.test_rmb_fx_spec_traceability import check_redaction, load_spec_text, parse_appendix_rows

spec_text = load_spec_text(Path("docs/spec/unified_spec_v1_1.md"))
rows, errs = parse_appendix_rows(spec_text)
assert not errs, errs
counts = Counter(r.category for r in rows)
assert len(rows) == 279, counts
assert dict(counts) == {"模块路径": 14, "对象与字段": 22, "枚举与常量": 26, "错码": 195, "公式与门禁": 22}, counts
err_count = counts["错码"]
print(f"APPENDIX_COUNT_OK {len(rows)} err={err_count}")
for target in (Path("docs/spec/unified_spec_v1_1.md"), Path("tests/test_rmb_fx_spec_traceability.py")):
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
print("REDACTION_CLEAN")
'
```

- **新测试耗时上限**：`tests/test_rmb_fx_spec_traceability.py` 为纯静态/AST 与内存导入校验，单文件运行总耗时**不得超过 5 秒**（预期 < 1 秒）。

---

## 8. 验收标准（AC-1 ~ AC-10）

`report.md` 必须严格逐条沿用以下 `AC-1` ~ `AC-10` 原始编号，**严禁合并、删减或重排**，每条须附真实命令与输出证据：

- **AC-1（路径范围与禁改边界）**：`git diff --name-only 7870c9e2..HEAD` 仅包含允许路径（`docs/spec/unified_spec_v1_1.md`、`tests/test_rmb_fx_spec_traceability.py` 及 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/` 下交接文档，且 `request.md` 与 `plan.md` 零改动）；`src/` 全部 14 模块、全部既有 `tests/` 文件、`.github/workflows/ci.yml`、`requirements.txt` 与历史 `.ai/tasks/20261214-*` 全部零改动；不引入第三方依赖。
- **AC-2（终审 S-1 附录 A 深度补齐）**：`docs/spec/unified_spec_v1_1.md` 附录 A 精确补齐 6 条深度 AST 错码（`parquet_batch.py:586` `MANIFEST_MISSING`、`parquet_batch.py:627-630` `MANIFEST_TIMESTAMP_INVALID`、`monthly.py:569` `BASE_OBSERVATION_MISSING`、`monthly.py:581` `OBSERVATION_MISSING`、`monthly.py:570` `OBSERVATION_WITHDRAWN`、`monthly.py:571` `OBSERVATION_SUPPRESSED`），并将 `VERSION_ORDER_UNVERIFIED`（`versioning.py:26`）注释修正为「异常类属性 `code`」；附录 A 总行数 `273 → 279`、错码 `189 → 195`（分类精确为 `14 / 22 / 26 / 195 / 22`），正文 8 章业务口径零改动。
- **AC-3（终审 S-2 细节行段/章节与截断对齐）**：`docs/spec/unified_spec_v1_1.md` 附录 A 中 `checklist.json` 出处更新为 `src/domains/rmb_fx/renderer.py:749-766`、`render_manifest.json` 更新为 `src/domains/rmb_fx/renderer.py:74-79`、`def check_macro_series_row` 章节列修正为 `§3.1`、`SCHEMAS["core.release"]["v1"]` 更新为 `src/domains/rmb_fx/parquet_batch.py:57-75`，全部 22 行 `对象与字段` 均满足字段全命中与括号闭合。
- **AC-4（D5.1-1 测试文件与 9 个可复用纯函数落地）**：新增 `tests/test_rmb_fx_spec_traceability.py`，仅依赖 Python 标准库与 `pytest`，包含 9 个可复用纯函数（`load_spec_text`、`parse_appendix_rows`、`scan_error_codes_ast`、`check_line_refs`、`check_duplicates`、`check_symbol_hits`、`check_enum_contracts`、`check_redaction`、`suggest_appendix_updates`）与 12 条 `test_d5_1_*` 用例，完整覆盖 6 类不变量（文档结构与 14 模块路径、全量行号引用零越界、附录零重复与 D5.1-2 行段命中、AST 5 类全量错码双向对账、枚举与 `RELEASE_GATE_TABLE_V1` 契约一致、脱敏红线与 5 组 `tmp_path` 自测），且失配报错严格遵守 `[SPEC_TRACE_FAIL]` 格式（含文件名、条目名、声明行段与 `suggested_line`）。
- **AC-5（校验器 `tmp_path` 自身负向单测有效）**：5 条合成夹具自测（`T-08` ~ `T-12`，覆盖行号越界、附录重复行、5 类 AST 新增未登记错码与悬空错码、动态拼接的私网 IP/私有路径/邮箱/令牌脱敏泄漏、符号行段漂移与截断）在隔离容器中全部通过，且 `-k self_test` 精确 `5 passed, 7 deselected`。
- **AC-6（历史回退负向对照有效且零 collection error）**：在独立临时副本 `/tmp/negctl_d5_1` 将 `docs/spec/unified_spec_v1_1.md` 回退至 `7870c9e28f7c9436c20348ca3d4c3431f0783b51` 后运行 `tests/test_rmb_fx_spec_traceability.py`，精确产出 **`2 failed, 10 passed`**（`0 skipped / 0 errors`，`NEGCTL_EXIT=1`，零 collection error），精准失败于 `test_d5_1_ast_error_codes_bidirectional_parity` 与 `test_d5_1_appendix_a_symbol_and_range_hits`，而 5 条 `test_d5_1_self_test_*` 合成自测全数通过；执行完毕后 `/tmp/negctl_d5_1` 已清理。
- **AC-7（本地隔离七组测试全绿、精确计数与耗时达标）**：在冻结镜像、`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1` 下七组全绿，退出码 `0`、`0 failed / 0 skipped / 0 errors`，计数精确达标：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / 新增 `test_rmb_fx_spec_traceability.py` **12** / `rmb_fx` 全量 **311** / `tests/` 全量 **336**；新测试文件耗时 **≤ 5 秒**。
- **AC-8（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-9（全量脱敏红线零违规）**：规范文档、新增测试文件、`report.md` 与全部提交 diff 均通过脱敏扫描，零私网 IP、零私有绝对路径、零个人邮箱（规范本地标识 `hermes <hermes@local>` 除外）、零凭据令牌、零废弃旧路径。
- **AC-10（交付物结构、提交拆分与合并纪律）**：实现提交（`impl_sha`）与报告提交（`report_sha`）分离（`impl_sha..report_sha` 仅改动 `.ai/` 交接目录）；`report.md` 严格沿用 `AC-1` ~ `AC-10` 原始编号并包含完整手写四段（`spec_changes` / `tests_added` / `negative_control` / `deviations`），后续如需勘误仅允许 append-only 追加勘误段而不改写既有段落；提交作者统一为 `hermes <hermes@local>`；合并至 `main` 时保留 **merge commit**（禁止 squash merge）。

---

## 9. 交付、提交规范与脱敏红线

### 9.1 提交拆分与评审轮流程

1. **实现提交（`impl_sha`）**：仅暂存并提交 `docs/spec/unified_spec_v1_1.md` 与 `tests/test_rmb_fx_spec_traceability.py`（建议 commit message：`test(rmb_fx): add spec traceability CI checks and close appendix A gaps (Task D5.1)`）。所有本地 7 组隔离测试与负向对照均针对 `impl_sha` 执行并记录完整 40 位 SHA。
2. **报告提交（`report_sha`）**：在 `impl_sha` 之上单独提交 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/report.md`（建议 commit message：`docs(ai): round-01 implementation report for 20261215-rmb-fx-spec-traceability-ci`）。须保证 `git diff --name-only impl_sha..report_sha` 仅含该任务交接目录文件，符合 `.ai/policies/ci-gate.md` §2.3 口径。
3. **PR 与评审轮流程**：推送 `test/rmb-fx-spec-traceability-ci` 并创建面向 `main` 的 PR，等待 GitHub Actions `CI / test` 在最新 `pr_head_sha` 完成且 `Run rmb_fx tests`（311 passed）与 `Run full test suite`（336 passed）均绿灯后，交 `agy` 独立核验；若评审指出需修订，按修订提交重新跑全双绿并记录新 SHA；合并时**保留 merge commit**（禁止 squash merge；若 PR 为 draft，须先以 GraphQL `markPullRequestReadyForReview` 转 ready 再由负责人合并）。

### 9.2 `report.md` 必备手写四段与 Append-Only 勘误纪律

`report.md` 除元信息、完整 40 位 SHA、7 组隔离输出与 `AC-1` ~ `AC-10` 验收对账表外，**必须包含以下 4 个手写具名段落**（不可省略或合并）：
1. **`spec_changes`**：逐条列出 `docs/spec/unified_spec_v1_1.md` 附录 A 的 S-1（6 条新错码 + `VERSION_ORDER_UNVERIFIED` 注释）与 S-2（`checklist.json`、`render_manifest.json`、`check_macro_series_row` 与顺带发现的 `SCHEMAS["core.release"]["v1"]`）实测前后对照及 `273 → 279` / `189 → 195` 计数变化；
2. **`tests_added`**：说明 `tests/test_rmb_fx_spec_traceability.py` 的 9 个纯函数结构、12 条 `test_d5_1_*` 用例与 6 类不变量映射、实测耗时及 7 组计数对账；
3. **`negative_control`**：记录 `/tmp/negctl_d5_1` 回退至 `7870c9e2` 的真实命令、精确失败用例列表（2 failed）、通过用例说明（10 passed，含 5 条 `self_test`）、`NEGCTL_EXIT=1` 与清理确认；
4. **`deviations`**：如实披露实施过程中与本计划的任何偏离、额外发现或边界取舍（无偏离时明确写「无偏离」）。

**Append-Only 勘误原则**：若后续复核或评审发现 `report.md` 存在笔误、SHA 补充或云端 run_id 回填，一律在文末追加新的勘误/补充小节（如 `## 勘误与补充（append-only）`），**严禁回改或删除已发布的既有段落**。

### 9.3 脱敏红线与提交作者规范

- **提交作者**：统一使用 `hermes <hermes@local>`（`git config user.name "hermes"`、`git config user.email "hermes@local"`）。
- **脱敏红线**：所有改动文件、提交说明与 `report.md` 严禁出现私网 IP、私有绝对路径、个人邮箱或凭据令牌；测试文件中的负向脱敏样本一律通过运行时字符串拼接构造，确保静态源码与 `git diff` 零命中。

---

## 10. 明确不做与风险防控

### 10.1 明确不做（Non-Goals）

- 不编写、修改或扩展任何业务口径、公式、门禁条件或 8 章正文叙述；
- 不修改 `src/` 下任意文件（14 个模块零改动）；
- 不修改既有 `tests/` 下任意测试文件与断言；
- 不修改 `.github/workflows/ci.yml`、`requirements.txt`、`Dockerfile` 或历史 `.ai/tasks/20261214-*` 归档文档；
- 不接入外部网络、不新增任何第三方依赖、不触碰生产数据目录/镜像/定时调度。

### 10.2 风险与防控

1. **测试文件内字面写死私网 IP/私有路径触发脱敏误报**：防控——`T-11` 一律使用字符串拆分拼接动态生成测试文本，并在 Step 5 对 `tests/test_rmb_fx_spec_traceability.py` 自身执行 `check_redaction`。
2. **在 `test_d5_1_ast_error_codes_bidirectional_parity` 硬编码总数 `== 195` 导致 Phase 1b 合法扩码时误伤**：防控——CI 断言校验「AST 扫描集合与附录 A 错码集合双向相等（缺失为 0、多余为 0）」，精确计数 `279 / 195` 由第 7 节独立校验命令与 `report.md` 验收核对。
3. **括号配平误受字符串字面量或注释内括号影响**：防控——`check_symbol_hits` 对 `对象与字段` 多行代码块配平前，先剥离 Python `#` 注释与字符串字面量（或利用 `tokenize` 标准库仅统计 `OP` token 中的 `()[]{}`），彻底消除注释/字符串内括号干扰。
4. **负向对照污染主工作区**：防控——强制在 `/tmp/negctl_d5_1` 独立副本操作并在容器命令结束后立即 `rm -rf /tmp/negctl_d5_1`。
