# 实现报告：规范追踪自动化 CI 校验与附录 A 深度补齐（Task D5.1）

- **任务 ID**：`20261215-rmb-fx-spec-traceability-ci`（round-01，`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准 `base_sha`**：`7870c9e28f7c9436c20348ca3d4c3431f0783b51`（main，PR #15 合并提交）
- **任务分支**：`test/rmb-fx-spec-traceability-ci` → `main`
- **实现提交 `impl_sha`**：`7094bf3afab71723e5d6363e41f69230b3a69593`
- **执行方**：Hermes（按 `plan.md` 实施）；规划方：agy
- **隔离镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`）
- **依赖版本**：`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. `spec_changes`（手写段）

`docs/spec/unified_spec_v1_1.md` 仅改动附录 A（正文 8 章零改动；全文 536 → 542 行）。

### 1.1 终审 S-1

| # | 错码 | 出处 | 规范口径值列 | 依据 |
|---|---|---|---|---|
| 1 | `MANIFEST_MISSING` | `src/domains/rmb_fx/parquet_batch.py:586` | `MANIFEST_MISSING`（`raise_as` 动态异常抛错） | `raise raise_as("MANIFEST_MISSING", ...)` |
| 2 | `MANIFEST_TIMESTAMP_INVALID` | `src/domains/rmb_fx/parquet_batch.py:627-630` | `MANIFEST_TIMESTAMP_INVALID`（`raise_as` 动态异常抛错） | 两处 `raise_as`（非 ISO 时间 / 缺时区偏移） |
| 3 | `BASE_OBSERVATION_MISSING` | `src/domains/rmb_fx/monthly.py:569` | `BASE_OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | `blocker_code = {STATE_MISSING: ...}` |
| 4 | `OBSERVATION_MISSING` | `src/domains/rmb_fx/monthly.py:581` | `OBSERVATION_MISSING`（`PpChangeValue.blocker_code` 字典映射） | 当期状态字典映射 |
| 5 | `OBSERVATION_WITHDRAWN` | `src/domains/rmb_fx/monthly.py:570` | `OBSERVATION_WITHDRAWN`（`PpChangeValue.blocker_code` 字典映射） | 基期/当期字典映射 |
| 6 | `OBSERVATION_SUPPRESSED` | `src/domains/rmb_fx/monthly.py:571` | `OBSERVATION_SUPPRESSED`（`PpChangeValue.blocker_code` 字典映射） | 基期/当期字典映射 |
| 7 | `VERSION_ORDER_UNVERIFIED` | `src/domains/rmb_fx/versioning.py:26` | 注释由「字面量抛错」改为「异常类属性 `code`」 | `class VersionOrderUnverified: code = "VERSION_ORDER_UNVERIFIED"` |

### 1.2 终审 S-2 + 实测同类截断 1 处

| 项 | 标识名 | 改前 | 改后 |
|---|---|---|---|
| S-2a | `checklist.json`（16 键） | `renderer.py:749` | `renderer.py:749-766` |
| S-2b | `render_manifest.json`（13 键） | `renderer.py:74-78` | `renderer.py:74-79` |
| S-2c | `def check_macro_series_row` | 章节 `§7` | 章节 `§3.1`（出处仍为 `gates.py:345`） |
| S-2d（顺带发现） | `SCHEMAS["core.release"]["v1"]`（12 列） | `parquet_batch.py:57-72`（缺第 12 列与闭括号） | `parquet_batch.py:57-75` |

### 1.3 计数变化

- 附录 A 数据行：`273 → 279`（`模块路径 14` / `对象与字段 22` / `枚举与常量 26` / `错码 195` / `公式与门禁 22`）
- 错码：`189 → 195`（`CODE_*` 常量 87 + 非 `CODE_*` 108）
- 全文：`536 → 542` 行；正文 8 章零改动

---

## 2. `tests_added`（手写段）

新增 `tests/test_rmb_fx_spec_traceability.py`（纯标准库，延迟 `importlib` 导入业务模块；冻结镜像下 12 条用例 **0.97s**）。

### 2.1 9 个可复用纯函数

`load_spec_text`、`parse_appendix_rows`、`scan_error_codes_ast`、`check_line_refs`、`check_duplicates`、`check_symbol_hits`、`check_enum_contracts`、`check_redaction`、`suggest_appendix_updates`。

### 2.2 12 条 `test_d5_1_*` 用例与 6 类不变量映射

- T-01 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match` — 文档结构 + 14 模块路径双向一致
- T-02 `test_d5_1_all_line_refs_valid_and_in_bounds` — 全量行号引用零越界
- T-03 `test_d5_1_appendix_a_no_duplicate_entries` — 附录零重复（含错码值维度）
- T-04 `test_d5_1_appendix_a_symbol_and_range_hits` — 五类行段命中 + 对象字段全覆盖 + 括号配平 + `def <fn>` 章节归属 + 异常类属性注释一致性
- T-05 `test_d5_1_ast_error_codes_bidirectional_parity` — AST 5 类（+ `blocker_code` 映射）错码与附录双向相等
- T-06 `test_d5_1_enums_and_release_gate_table_match_spec` — 枚举/常量/`RELEASE_GATE_TABLE_V1` 契约（`MappingProxyType`、键集、三档 required/optional/build 约束）
- T-07 `test_d5_1_spec_redaction_and_forbidden_terms_clean` — 脱敏红线
- T-08 ~ T-12 `test_d5_1_self_test_*` — `tmp_path` 合成夹具：行号越界、附录重复行、5 类 AST 未登记错码 + 悬空错码、脱敏泄漏（动态拼接）、符号行段漂移与截断（`[SPEC_TRACE_FAIL]` 含 `suggested_line=4`）

### 2.3 本地隔离七组（`impl_sha` 7094bf3a）

| 组 | 命令 | 结果 |
|---|---|---|
| 1 | `pytest tests/test_rmb_fx_policy_events.py` | `7 passed in 0.18s` |
| 2 | `pytest tests/test_rmb_fx_renderer.py` | `20 passed in 91.32s` |
| 3 | `pytest tests/test_rmb_fx_report_snapshot.py` | `39 passed in 197.05s` |
| 4 | `pytest tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py` | `71 passed in 54.33s` |
| 5 | `pytest --durations=0 tests/test_rmb_fx_spec_traceability.py` | `12 passed in 0.97s`（≤5s） |
| 6 | `pytest tests/test_rmb_fx_*.py` | `311 passed in 396.79s` |
| 7 | `pytest tests/` | `336 passed in 396.59s` |

附录 / 脱敏自检（container python3）：`APPENDIX_COUNT_OK 279 err=195`、`REDACTION_CLEAN`。

---

## 3. `negative_control`（手写段）

独立副本 `mktemp -d /tmp/negctl_d51.XXXXXX`，仅 `git checkout 7870c9e2 -- docs/spec/unified_spec_v1_1.md` 回退规范：

```
A) pytest tests/test_rmb_fx_spec_traceability.py
   → 2 failed, 10 passed in 0.71s   NEGCTL_EXIT=1   （0 skipped / 0 errors / 零 collection error）
B) pytest tests/test_rmb_fx_spec_traceability.py -k self_test
   → 5 passed, 7 deselected in 0.06s   SELF_EXIT=0
```

失败两条精确对应：

- `test_d5_1_ast_error_codes_bidirectional_parity` → missing 6：`monthly.py::BASE_OBSERVATION_MISSING(569)`、`OBSERVATION_MISSING(581)`、`OBSERVATION_SUPPRESSED(571)`、`OBSERVATION_WITHDRAWN(570)`、`parquet_batch.py::MANIFEST_MISSING(586)`、`MANIFEST_TIMESTAMP_INVALID(629)`
- `test_d5_1_appendix_a_symbol_and_range_hits` → 5 条 `[SPEC_TRACE_FAIL]`：`SCHEMAS["core.release"]["v1"]` 行段截断、`checklist.json` 括号未闭合、`render_manifest.json` 括号未闭合、`def check_macro_series_row` 章节归属不符（不在 §7）、`VERSION_ORDER_UNVERIFIED` 仅异常类属性定义但未标注类属性语义

副本已 `rm -rf` 清理（`ls` 确认不存在）。

---

## 4. `deviations`（手写段）

1. **无方案偏离**；D5.1-1 锁定 `tests/test_rmb_fx_spec_traceability.py`，D5.1-2 命中口径按 plan §2.2 实现。
2. 实现细节两处按实际语义收口，不影响验收口径：
   - `check_duplicates` 对同一行既命中「条目重复」又命中「错码值重复」时只报一条，避免同根因重复计数（仍精确检出 2 处重复：`DEMO_ERR` 与 `DUP`）；
   - `check_symbol_hits` 对语义短语行使用 `SEMANTIC_MARKERS` 稳定标记表（plan §2.2 已列明这些标记：`self_mom_pct`/`official_mom_pct`、`spread_bp`、`pp_change`、`get_step_rate`、`period_label`、`pending_release`、`verifiable_source`、`SAFE`）。
3. 负向对照副本目录名用 `mktemp -d`（随机后缀）而非固定 `/tmp/negctl_d5_1`，确保并发安全；清理同样执行。

---

## 5. 验收对账（严格沿用 plan `AC-1` ~ `AC-10` 编号）

| AC | 验收项 | 状态 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁改边界 | PASS | `git diff --name-only 7870c9e2..HEAD` 仅 `docs/spec/unified_spec_v1_1.md` + `tests/test_rmb_fx_spec_traceability.py`；禁改路径（`src/`、`requirements.txt`、`.github/workflows/ci.yml`、`.ai/tasks/20261214-*`）diff 行数 **0**；`tests/` 除新增文件外 diff 行数 **0** |
| AC-2 | 终审 S-1 附录 A 深度补齐 | PASS | 6 条错码 + `VERSION_ORDER_UNVERIFIED` 注释已补（见 §1.1）；`APPENDIX_COUNT_OK 279 err=195`，分类 `14/22/26/195/22` |
| AC-3 | 终审 S-2 细节行段/章节与截断对齐 | PASS | `checklist.json:749-766`、`render_manifest.json:74-79`、`check_macro_series_row §3.1`、`SCHEMAS["core.release"]["v1"]:57-75`；T-04 全绿（22 行 `对象与字段` 字段全覆盖 + 括号配平） |
| AC-4 | 测试文件与 9 可复用纯函数落地 | PASS | 9 函数 + 12 条 `test_d5_1_*`，仅标准库 + pytest；`[SPEC_TRACE_FAIL]` 格式含文件名/条目/行段/`suggested_line` |
| AC-5 | 校验器 `tmp_path` 自测有效 | PASS | `-k self_test` → `5 passed, 7 deselected in 0.06s`（`SELF_EXIT=0`） |
| AC-6 | 历史回退负向对照有效且零 collection error | PASS | `2 failed, 10 passed`，`NEGCTL_EXIT=1`，0 errors/0 skipped；失败精确落在 T-04 与 T-05 |
| AC-7 | 本地隔离七组全绿、精确计数、耗时达标 | PASS | `7 / 20 / 39 / 71 / 12 / 311 / 336`；新文件 `0.97s`（≤5s） |
| AC-8 | 双绿评审门槛 | PENDING | 本地已绿（本报告 §2.3）；GitHub Actions 同 SHA 待本报告推送后确认并回填 |
| AC-9 | 全量脱敏红线零违规 | PASS | `REDACTION_CLEAN`（规范 + 新测试文件）；提交 diff 零命中 |
| AC-10 | 交付物结构、提交拆分与合并纪律 | PASS | `impl_sha` 7094bf3a 仅含规范 + 新测试；`report_sha` 仅 `.ai/tasks/20261215-*` 交接目录；作者 `hermes <hermes@local>`；合并保留 merge commit |

### 5.1 待回填

- AC-8：推送分支与 PR 后，确认 GitHub Actions 同 SHA `success` 并在此行回填 run_id（append-only）。

---

## 6. 附：规范摘要与风险

- 新门禁并随 CI 双步骤运行（`Run rmb_fx tests` 与 `Run full test suite`），Phase 1b 改动源码导致行号漂移或新增错码时 CI 直接失败，并给出 `[SPEC_TRACE_FAIL]` 与 `suggested_line`。
- 只读同步工具：`suggest_appendix_updates(SPEC_PATH, SRC_DIR)` 输出待同步条目与缺失错码 Markdown 草稿行（不自动改写规范）。

---

## 7. 勘误与补充（append-only）

### 7.1 AC-8 云端双绿回填

PR #16（head `2c8a6e41f80c3723d7330c5f332d6d30a9234641`）：

```
run 49496229071   event=pull_request   conclusion=success   job test 10/10 success
step 6 Run rmb_fx tests      → 311 passed in 213.52s
step 7 Run full test suite   → 336 passed in 205.92s
```

云端计数与本地隔离组（`311 / 336`）一致，AC-8 闭合。
