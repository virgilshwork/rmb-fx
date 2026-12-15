# 评审报告：规范追踪自动化 CI 校验与附录 A 深度补齐（Task D5.1）

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-spec-traceability-ci`（Task D5.1） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 评审方 | `agy` |
| 被评审 `impl_sha` | `7094bf3afab71723e5d6363e41f69230b3a69593`（短 SHA `7094bf3a`；注：评审指令笔误写作 `7094bf3f`，仓库实际提交为 `7094bf3a`） |
| 报告提交 / PR #16 head | 报告提交 `2c8a6e41f80c3723d7330c5f332d6d30a9234641`（`2c8a6e4`）；当前分支与 PR #16 实际 HEAD 为 `c292fd034641876f0d8b3a54e6a3ec938d2c2b15`（`c292fd0`，仅在 `report.md` 末尾 append-only 回填 §7.1 AC-8 云端双绿记录） |
| 评审时间 | `2026-12-15T09:01:26Z` |

---

## 1. 独立核验结果表

| # | 核验项 | 状态 | 复现命令与真实输出摘要 |
|---|---|---|---|
| 1 | 范围边界 | **PASS** | `git diff --name-only 7870c9e2..HEAD` 仅 5 个允许文件：`docs/spec/unified_spec_v1_1.md`、`tests/test_rmb_fx_spec_traceability.py` 及 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/{plan,report,request}.md`。拆分清晰：`7870c9e2..7094bf3a` 仅含规范与新测试；`7094bf3a..HEAD` 仅含 `.ai/tasks/20261215-rmb-fx-spec-traceability-ci/round-01/`。`git diff --name-only 7870c9e2..HEAD -- src/ requirements.txt .github/workflows/ci.yml .ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/` 输出为空；`tests/` 除新文件外输出 `(none)`。`git log --stat -- .../request.md .../plan.md` 显示两文件仅在 `2c8a6e4` 一次性入库（91 行 / 450 行），`c292fd0` 未触碰，未被篡改。全部 3 个提交作者均为规范本地标识 `hermes`。 |
| 2 | S-1 / S-2 真实落地 | **PASS** | 执行 `git show 7094bf3a -- docs/spec/unified_spec_v1_1.md` 确认仅改动附录 A（+11/-5 行，正文 8 章零改动）。逐条以 `nl -ba` 实测源码核对：① `MANIFEST_MISSING` → `parquet_batch.py:586`（`raise raise_as("MANIFEST_MISSING", ...)`）；② `MANIFEST_TIMESTAMP_INVALID` → `parquet_batch.py:627-630`（L627 与 L630 两处 `raise_as`）；③ `BASE_OBSERVATION_MISSING` → `monthly.py:569`；④ `OBSERVATION_MISSING` → `monthly.py:581`；⑤ `OBSERVATION_WITHDRAWN` → `monthly.py:570`（当期另见 L582）；⑥ `OBSERVATION_SUPPRESSED` → `monthly.py:571`（当期另见 L583）；⑦ `VERSION_ORDER_UNVERIFIED` → `versioning.py:26`（`code = "VERSION_ORDER_UNVERIFIED"`），注释已改为「异常类属性 `` `code` ``」；⑧ `SCHEMAS["core.release"]["v1"]` → `parquet_batch.py:57-75`（补齐 L73 `first_seen_at` 与 L74-75 闭括号）；⑨ `checklist.json` → `renderer.py:749-766`（完整 16 键字典及闭括号）；⑩ `render_manifest.json` → `renderer.py:74-79`（补齐 L79 闭括号）；⑪ `def check_macro_series_row` → `gates.py:345`，章节改为 `§3.1`（`grep -n check_macro_series_row docs/spec/unified_spec_v1_1.md` 确认正文唯一出现于 L85，位于 `### 3.1`）。 |
| 3 | 附录计数 | **PASS** | 独立 Python 脚本直接按原始表格行统计 `docs/spec/unified_spec_v1_1.md`：`spec total lines: 542`、`appendix start line (1-based): 258`、`appendix data rows: 279`、`category counts: {'模块路径': 14, '枚举与常量': 26, '对象与字段': 22, '错码': 195, '公式与门禁': 22}`、`error codes: 195 CODE_*: 87 non-CODE_*: 108`，与目标 `279 / 195` 及 `14/22/26/195/22` 精确一致。 |
| 4 | 测试质量 | **PASS**（含非阻断建议） | 通读 `tests/test_rmb_fx_spec_traceability.py`（835 行，9 个纯函数 + 12 条 `test_d5_1_*` 用例，纯标准库延迟导入），6 类不变量均真实断言、非空壳：① `check_symbol_hits` 实测覆盖全部 5 类；22 行 `对象与字段` 中 21 行提取 4–16 个真实字段并校验括号配平；9 条 `def` 条目中 6 条在正文出现并真实执行章节归属校验（负向对照已验证 `check_macro_series_row` 标 `§7` 必败）；② `check_duplicates` 通过 `flagged_rows` 避免同行双重计数，同时覆盖 `(类别, 模块, 条目名)` 与错码 `(类别, 模块, 错码值)`，无重复计数亦无漏报；③ `check_redaction` 对规范文档、测试文件、`report.md` 及合规样本（含本地标识、公网 URL、`dataset/batch_id@manifest_sha256`）均返回 `[]`（零误报），但发现 1 处正则双重转义缺陷见下节 S-1；④ 5 条 `self_test` 均基于独立 `tmp_path` 或内存夹具构造真实故障并断言具体检出项与行号提示（`suggested_line=4`），`suggest_appendix_updates` 在当前 HEAD 返回 `[]`。 |
| 5 | 实跑与负向对照 | **PASS** | ① `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py` → `12 passed in 0.61s`（`EXIT=0`）；② `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py -k self_test` → `5 passed, 7 deselected in 0.03s`（`SELF_EXIT=0`）；③ 独立临时目录 `git archive HEAD docs src tests` 解包并用 `git show 7870c9e2...:docs/spec/unified_spec_v1_1.md` 覆盖副本后执行（不改工作区，结束后自动清理）：`2 failed, 10 passed in 0.71s`（`NEGCTL_EXIT=1`，零 collection error、零跳过），`self_test` 子集 `5 passed, 7 deselected in 0.06s`（`NEGCTL_SELF_EXIT=0`）。2 条失败精确指向：`test_d5_1_ast_error_codes_bidirectional_parity` 报缺失的 6 条 S-1 错码（`monthly.py` 4 条 + `parquet_batch.py` 2 条）；`test_d5_1_appendix_a_symbol_and_range_hits` 报 5 条 `[SPEC_TRACE_FAIL]`（`SCHEMAS["core.release"]["v1"]`、`checklist.json`、`render_manifest.json` 括号未闭合，`def check_macro_series_row` 不在 `§7`，`VERSION_ORDER_UNVERIFIED` 未标注类属性语义）。`git status --short` 确认工作区零污染。 |
| 6 | CI 状态 | **PASS（步骤日志计数未验证）** | 通过 GitHub 公共 API 查询 `virgilshwork/rmb-fx`：① `2c8a6e4` 对应 run `49496229071`（job `152374846462` `test`）：`HTTP 200`，`status=completed`，`conclusion=success`，10/10 步骤（含 step 6 `Run rmb_fx tests` 与 step 7 `Run full test suite`）全部 `completed/success`；② PR #16 当前 head `c292fd0` 对应 run `49500551289`（job `152389601740` `test`）：`HTTP 200`，`status=completed`，`conclusion=success`，10/10 步骤全部 `completed/success`；③ 下载两个 job 日志（`GET .../actions/jobs/{id}/logs`）均返回 **HTTP 403**（`Must have admin rights to Repository.`），故云端日志中的具体计数 `311 / 336` **未验证**。本地以 `pytest --collect-only -q` 旁证收集数为 `311 tests collected`（`tests/test_rmb_fx_*.py`）与 `336 tests collected`（`tests/`）。 |
| 7 | 裁量 | **PASS** | 全部 10 项 AC 核心目标均已真实落地且经独立复现验证；存在 3 条非阻断改进建议（不阻塞本轮合入，可在后续 Phase 1b 顺带修复）。 |

---

## 2. 问题清单

### 2.1 必须修复（Must-Fix）

无

### 2.2 建议改进（Suggestion）

1. **S-1（`check_redaction` Windows 路径正则双重转义漏检）**
   - **现象**：`tests/test_rmb_fx_spec_traceability.py:575` 在原始字符串 `r"..."` 中对 Windows 用户目录前缀写了 4 个反斜杠，实际正则匹配的是连续两个字面反斜杠而非标准单反斜杠 Windows 路径；实测对单反斜杠样本调用 `check_redaction` 返回 `[]`。同期自测 `T-11`（`L783`）因在普通字符串中同样写了 4 个反斜杠（求值为双反斜杠）而掩盖了该漏检。经排查，当前规范、新测试与报告均不含 Windows 路径，不构成当前泄漏风险。
   - **最小修复点**：将 `L575` 原始字符串中的 4 个反斜杠减为 2 个（匹配单个字面反斜杠），并将 `L783` 自测拼接改为单反斜杠（2 个转义反斜杠）。
2. **S-2（`check_enum_contracts` 少量契约项待补齐）**
   - **现象**：`tests/test_rmb_fx_spec_traceability.py:520-521` 跳过了 `CORRECTION_AFFECTED_SECTIONS` 5 个成员值（`fx`/`safe`/`yield_spread`/`macro`/`summary`）的规范存在性校验（实测 5 项均已存在于规范全文），且 `L533-561` 未显式断言 `RELEASE_GATE_TABLE_V1` 各档的 `require_customer_conversion` 字段（与 `plan.md` §4.2 #7 描述略有小差）。
   - **最小修复点**：删除 `L520-521` 跳过分支，并在 `flash`/`official` 校验处补充 `require_customer_conversion` 布尔断言。
3. **S-3（静态校验器抗脆弱细节打磨）**
   - **现象**：① `_balanced_brackets`（`L277-294`）定义了 `pairs`/`closing` 映射但仅维护整数 `depth`，未用栈校验括号配型；② `_split_sections`（`L297-310`）将 `## N.` 与 `### N.M` 切为独立键，若后续 Phase 1b 在 `§7` 下新增 `### 7.x` 子节，声明章节为 `§7` 的 `def` 条目会误报不在 `§7`；③ `SEMANTIC_MARKERS` 中的 `verifiable_source` 与 `pending_release` 已被 `L475` 标识符分支提前截获成为死键，且 `L486` 兜底 `(first_line.strip(),)` 对未来未登记纯中文短语会退化为恒真；④ `L575` 的 Unix 绝对路径段正则未限制前导边界，公网 URL 若含同名路径段会触发误报（实测 `https://example.org/...` 含对应段时命中）。
   - **最小修复点**：① `_balanced_brackets` 改为栈匹配；② `_split_sections` 将 `### N.M` 内容同时累加到父章节 `§N`；③ 清理 `SEMANTIC_MARKERS` 两个死键并将 `L486` 无标记回退改为显式失败；④ Unix 绝对路径段正则增加前导空白/标点边界（排除 `://` 后的 URL 路径）。

---

Decision: PASS
