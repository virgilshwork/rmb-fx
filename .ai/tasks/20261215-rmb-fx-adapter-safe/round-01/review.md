# 独立评审报告：Phase 1b SAFE 离线解析适配器 + D6a 复审收口（Task D6b）

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-safe`（Task D6b，Phase 1b 第二任务） |
| 轮次 | `round-01` |
| 评审方 | `agy` |
| 被评审 `impl_sha` | `b2ab1b58baa268c6fdf65e7318ebfe4a39f21dd3` |
| PR #18 head SHA | `9462cb0859fbed1386b3bcb383092d830c12a769`（较 `daef1073eb70bd80dda0d230652f17dd1e93377a` 仅 append-only 追加 `report.md` §7.1 共 16 行，实现零改动） |
| 基准 `base_sha` | `65b03a28cfc6b98795f968e9f07876cad3e8f061` |
| 评审时间 | `2026-12-15T16:13:47Z` |

---

## 核验结果表

| # | 核验项 | 结果 | 复现命令与真实输出摘要 |
|---|---|---|---|
| 1 | 范围与禁改边界 | **PASS** | `git diff --name-only 65b03a28..HEAD` 仅 9 处允许路径（6 个实现文件 + `round-01/{request,plan,report}.md`）；`65b03a28..b2ab1b58` 仅 6 实现文件、`b2ab1b58..HEAD` 仅 3 交接文档。14 个 Phase 1a 核心模块、`tests/test_rmb_fx_spec_traceability.py` 及另 25 个既有测试、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 均零改动（`ONLY_ALLOWED_TEST_FILES` / `ONLY_CURRENT_TASK_DIR`）。`grep -rn "socket\|urllib\|requests\|http" src/domains/rmb_fx/safe_adapter.py` 输出空（`NO_NETWORK_MATCH`）。 |
| 2 | D6b-1/2/3 落地 | **PASS** | 实读 `src/domains/rmb_fx/safe_adapter.py`：① `SAFE_UNIT_FACTORS`（`L56-71`）为 `MappingProxyType`，精确含 4 组 14 别名与稳定 `conversion_basis` 模板，`_normalize_unit_key`（`L87-88`）去首尾空白/折叠空白/转小写，币种经 `_normalize_currency` 强校验（冲突报 `CODE_ADAPTER_BASIS_MISMATCH`，空/非串报 `CODE_ADAPTER_VALUE_INVALID`）；② `require_complete=True` 在两勾稽函数（`L531-535`、`L586-590`）均复用 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 且消息含 `group=`、`missing=`、`non_reported=`；③ `ALLOWED_CROSSBORDER_SCOPES`（`L73`）精确等于 `frozenset(member.value for member in Scope)`，空值报 `VALUE_INVALID`、自由文本报 `BASIS_MISMATCH`，`SafeCrossborderMonthly.scope` 存归一化 `str`（`L365`）、`SafeFxConversionMonthly.scope` 存 `Scope` 枚举（`L436`）。 |
| 3 | Part A `safe_adapter.py` | **PASS** | 实读 `safe_adapter.py`（`wc -l` 713 行）：`safe_amount_to_mn`（`L108-143`）完整拒收 `bool`/`None`/空串/文本/`NaN`/`Inf`/负数/换算溢出并将 `-0.0` 归零为 `0.0`；CSV 用 `utf-8-sig` + `reader.line_num` 对齐物理行号（含空行不偏移），JSON 严格 `parse_constant` 拒 `NaN/Infinity` 且 `_require_keys` 逐条检必填键；`_parse_period_month` 支持 `YYYY-MM`/`YYYY-MM-01`、非月初合法日拒报 `DATE_OUT_OF_MONTH`；双表均校验状态一致性、重复逻辑键 `DUPLICATE_RECORD`、11 字段不落盘净额、逐行过 `gates.check_safe_*_row`；两勾稽函数（`L486-607`）含同表断言、参数校验、分组、容差 `<= 0.01`、缺项默认跳过 / `require_complete=True` 阻断；`PublishedSafeBatches` + `publish_safe_archive_batches`（`L612-700`）支持双表/单表、双空拒绝、prefix/tz 校验、按 `business_key()` 排序顺序发布并传 `release_batches=(release_manifest.path,)`、透传 `PublishError`。AST 扫描 `scan_error_codes_ast` 得 `safe_adapter.py: {}`（0 条重复/裸错码）。 |
| 4 | Part C 复审收口 | **PASS** | 实读 `git show b2ab1b58 -- src/domains/rmb_fx/adapter_base.py src/domains/rmb_fx/fx_adapter.py tests/test_rmb_fx_fx_adapter.py`：① `adapter_base.py` 仅更新文档 `13→14`、删未用 `import dataclasses`、新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH`（`L45`）并导出 `__all__`；② `fx_adapter.py` 精确 4 处（删 `PurePath`、`_read_tabular` 用 `reader.line_num`、双边与日历逐条校验必填键、`_parse_cfets_text` 多子句同点位环比一致性合并与冲突报 `AMBIGUOUS_RECORD`），无未预期副作用；③ `tests/test_rmb_fx_fx_adapter.py` 删除 `related`、改为 `parsed_by_file` 逐归档真签名并断言互异、异 `release_id` 重解析 `cfets_oct.html` 触发 `DEDUP_DUPLICATE`、T-15 收紧为 `assert "-0.98%" in markdown`，末尾新增 3 条 `test_d6b_s2_*` 回归，既有 16 条零放宽。 |
| 5 | 规范同步 | **PASS** | 实读 `git show b2ab1b58 -- docs/spec/unified_spec_v1_1.md` 并跑 AST 核对脚本：§2.2（`16→17`，3 适配器）、§2.3、§8.3.1（`Task D6a–D6b`、6 新入口 + 新错码）同步完整；附录 A `parse_appendix_rows` 实测 `TOTAL: 318 ERRS: [] COUNTS: {'模块路径': 17, '枚举与常量': 31, '对象与字段': 25, '错码': 209, '公式与门禁': 36}`，`suggest_appendix_updates(...) == []`；AST 逐条比对 `adapter_base.py`（23 条，含 13 旧错码 `32-44` + 新错码 `45`）、`fx_adapter.py`（6 条，含位移 5 条 `472/563/673/736-743/746`）、`safe_adapter.py`（10 条）全部 `[OK]`；`tests/test_rmb_fx_spec_traceability.py` 零改动且 `12 passed`。 |
| 6 | 本地实跑与负向对照 | **PASS** | 本机环境 `python 3.12.16 duckdb 1.5.5 pytest 8.4.2`：① `pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py` → `15 passed in 5.95s`；② `pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py` → `19 passed in 2.21s`；③ `pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py` → `12 passed in 0.71s`；④ `pytest --collect-only` 复核 `test_rmb_fx_*.py` 共 `345 tests collected`、`tests/` 共 `370 tests collected`；⑤ `check_redaction` 扫描 6 个实现文件、3 份 `round-01` 文档及 `git diff 65b03a28..HEAD` 全部返回 `[]`；⑥ 独立临时副本负向对照（主工作区零改动，结束后已清理 `NO_TMP_LEFT`）：对照 A `15 failed in 0.75s`（`EXIT=1`，0 collection error）；对照 B 全文件 `3 failed, 16 passed in 2.38s`（`EXIT=1`）且 `-k d6b_s2_` 为 `3 failed, 16 deselected in 0.34s`（`EXIT=1`）；对照 C `3 failed, 9 passed in 0.77s`（`EXIT=1`）。 |
| 7 | 端到端闭环与 deviations 实核 | **PASS** | 实读 `tests/test_rmb_fx_safe_adapter.py`（`L787-866`）并实跑 `_official_loop` 检查 payload：① 两截面断言完备且强：2026-11-16T18:00+08:00 下 `flash` 就绪且 `len(prov["verifiable_source"]) == 6`、`synthetic_fixture == []`，`official` 阻断含 `SAFE_OBSERVATION_MISSING`，落盘后 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`；2026-11-17T00:00+08:00 下 `official` 就绪，`verify_snapshot_inputs` 返回 4 条 `BatchRef`，Markdown 断言含 `103.77`/`+0.55%`/`-0.98%`/`+3,697.00 亿元`/`+5,170.00 亿元`、3.1 与 3.2 严格分区隔离、禁止估算未结汇资金声明、无合成夹具警示，两次重跑快照与渲染目录全文件逐字节一致；② `report.md` §4 的 4 条 deviations 均经实测属实（`csv.DictReader` 对含纯空行样本实测 `enumerate` 得 `[(2, 2, '1'), (3, 4, '3')]`，确须用 `reader.line_num`；`SafeFxConversionMonthly.business_key()` 按 `scope` 字典序确为 `all < bank_self < customer`；`_expect` 字符串与 `allow_blocked=True` 均与源码一致）。 |
| 8 | GitHub Actions CI | **PASS**（日志计数未验证） | 查询 GitHub 公共 API（`api.github.com/repos/virgilshwork/rmb-fx/actions/runs` 与 `/jobs`）：① `daef1073eb70bd80dda0d230652f17dd1e93377a` → run `49580316172`（`event=pull_request`，`status=completed`，`conclusion=success`），job `152669590746`（`test`）10/10 steps 全 `success`（含 step 6 `Run rmb_fx tests` 与 step 7 `Run full test suite`）；② 当前 PR #18 HEAD `9462cb0859fbed1386b3bcb383092d830c12a769` → run `49582881361`（`event=pull_request`，`status=completed`，`conclusion=success`），job `152678855638`（`test`）10/10 steps 全 `success`；③ 无令牌访问 `/actions/jobs/{id}/logs` 返回 `HTTP 403`，故云端步骤日志中的 `345 / 370` 精确通过计数**未验证**（本地收集计数已复核为 `345 / 370`）。 |

---

## 问题清单

### 必须修复（Must-Fix）

无

### 建议改进（Suggestion）

1. **`safe_adapter.py` 极端入参防御性微调（非阻塞，可留后续迭代）**：
   - `safe_amount_to_mn`（`src/domains/rmb_fx/safe_adapter.py:133`）对超大 `int`（如 `10**400`）调用 `float(amount)` 会抛原生 `OverflowError`，可捕获并统一转为 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
   - `check_safe_subitem_reconciliation`（`L498-507`）对 `parent_item` 校验了 `strip()` 非空，但比较 `text == parent_item` 与后续查表未做 `parent_item = parent_item.strip()`；两勾稽函数在校验金额非空处（`L545`、`L597`）可并检 `math.isfinite`，避免直接传入未过 `gates` 的含 `NaN` 行时 `diff > tol` 静默为 `False`。
2. **次要文档与测试清理（非阻塞）**：
   - `report.md` §2.2（`L31`）记 `safe_adapter.py` 为「700 行」，实测 `wc -l` 为 `713` 行；
   - `tests/test_rmb_fx_safe_adapter.py:756` 中 `_build_world` 返回字典的 `"safe_specs": None` 键未被使用，可顺手移除。

---

Decision: PASS
