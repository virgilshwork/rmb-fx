# Round-01 独立评审报告：D4 复审 4 项收口 + 落地统一实施规范 v1.1（Task D5）

## 评审元信息

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-d4-closure-and-spec-v1-1` |
| 轮次 | `round-01` |
| 评审方 | `agy` |
| 仓库与分支 | `virgilshwork/rmb-fx` / `feat/rmb-fx-d4-closure-and-spec-v1-1`（PR #15 → `main`） |
| 基准 `base_sha` | `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`（短 SHA `15cbccb`） |
| 输入 `plan_sha` | `4954956fcec9017ee7f31c5e7fc3ea5f6835a1e0`（短 SHA `4954956`） |
| 被评审 `impl_sha` | `5b329600a18938dbcfb5ad685032f4ef374052b4`（短 SHA `5b32960`） |
| PR head SHA | `c93522e0653f6f676cb78c30875631e12fc10488`（短 SHA `c93522e`） |
| 评审时间 | `2026-12-14T21:41:00Z` |

> **可信度与环境诚实声明**：
> 1. 评审沙盒内无 `docker` 二进制与 Docker socket（`which docker` 无命令），故未能直接执行 `docker run --network none` 冻结镜像封装；本地测试在容器内同版本运行环境（实测 `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`）下，对只读权限保护副本（`chmod -R a-w /tmp/rev15_copy`）及独立负向副本（`/tmp/negctl15`）完成全部六组回归、负向对照与自建探针。
> 2. GitHub 公共 API 无认证令牌，查询 PR #15 与 Actions run/jobs 状态成功（`run 49341816243`，`test` job `10/10` 步骤成功），但拉取原始日志 `/logs` 返回 HTTP `403`；云端原始日志内依赖版本与测试计数标记为**未验证**，未做任何编造。

---

## 1. 验收标准逐项结论（AC-1 ~ AC-11，严格沿用 plan 原编号）

| 编号 | 验收项 | 结论 | 独立核验证据 |
|---|---|---|---|
| **AC-1** | 路径范围与禁止触碰边界 | **PASS** | `git diff --name-only 15cbccb..HEAD` 仅 8 文件（`renderer.py`、3 个测试文件、`docs/spec/unified_spec_v1_1.md`、`.ai/.../{request,plan,report}.md`）；15 个禁改路径输出为空；`git diff 15cbccb..HEAD -- tests/ \| grep -E '^-[^-]'` 输出为空（既有用例零删除、零改行）；`impl_sha..HEAD` 仅改 `report.md`。 |
| **AC-2** | 负向对照有效且零 collection error | **PASS** | 独立副本 `/tmp/negctl15` 仅将 `renderer.py` 换回 `15cbccb` 后：`-k test_d5_u` 实测 `5 failed, 15 deselected`（`exit=1`，0 passed / 0 errors），5 条均为真实断言或未抛 `RenderError` 失败；3 文件 `-k test_d5_` 实测 `5 failed, 7 passed, 54 deselected`（`exit=1`，0 errors）。 |
| **AC-3** | U-1 修复与利差全态保持 | **PASS** | `renderer.py:477` 改为 `status != "ok"`；遍历 `report_snapshot.py` 确认 `sections["yield_spread"]["status"]` 全集仅 `{ok, advisory, blocked, omitted, skipped}`，`"ok"` 为唯一正常态；自建探针 5a 实证正常态无空原因块，6 类非 `ok` 态原因块与免责声明完整，`BASE_OBSERVATION_MISSING` 保留当期 `+15.00 bp`。 |
| **AC-4** | U-2 修复与 D5-1 表结构落地 | **PASS** | `gates.py:223-225` 与 `fx_monthly.py:117,718-722` 确认指数 `time_basis` 恒 `None`；自建探针 5b 程序化解析表 1.1（4 行全 9 列，含 `取价口径` 实值）与表 1.2（3 行全 6 列，已移 `时间基准`），对比 `15cbccb` 同夹具渲染数值单元格 100% 一致。 |
| **AC-5** | U-3 修复：外传与内嵌双路径统计闭合 | **PASS** | 自建探针 5c 实证 4 条有政策路径（内嵌/外传对象/外传目录/0 条空清单）均精确填充 `checklist.metrics.policy_events`，不传时不含该键；隔离 U-3 比对内嵌快照下 `_metrics_block` 与去 `markdown_sha256` 后的 `checklist` 均逐字节一致，U-3 本身零哈希漂移（整体 `render_sha256` 变化完全来自 U-1/U-2 预期 Markdown 修复）。 |
| **AC-6** | U-4 与 D5-2 防篡改联检闭合 | **PASS** | 源码核实阶段 5 为 9 项（补 `policy_events_sha256`，`renderer.py:985-988`）、阶段 6 为 6 项（补 `snapshot_generated_at` 且不加 `policy_events_sha256`，`renderer.py:1001-1008`）；自建探针 5d 实证篡改 `snapshot_generated_at` 重算哈希带 `snapshot_dir` 抛 `RENDER_SNAPSHOT_MISMATCH`，外传政策事件带 `snapshot_dir` 正常通过不被误拒，单改 `checklist.policy_events_sha256` 抛 `RENDER_MANIFEST_INVALID`。 |
| **AC-7** | S-4 缺失测试断言与回归用例全补齐 | **PASS** | D5-06 ~ D5-12 全部落地并通过；覆盖平盘 `-0.0`、利差 6 态、SAFE 负净额/`bank_self`/非 CNY、双栏溯源、`after_write` 清理、`VERIFIED_DATE_ONLY` 11-16/11-17 真实门禁、政策绑定快照上更正通告（仅 `test_rmb_fx_policy_events.py:304` 有一行无害冗余 `or True`，列 Suggestion）。 |
| **AC-8** | Part B 规范完整、源码核对一致与脱敏合规 | **FAIL** | 8 章齐全、三红线（旧路径 0 命中、`ROW_NUMBER` 仅废弃语境、未宣称 Phase 1a 已授权生产）与 `SPEC_CHECK_OK refs=167` 通过；但独立深核发现 **3 项 Must-Fix**（M-1：`versioning.py` 错划进 Canonical 写入层且职责错写成“批次版本与清单工具”；M-2：遗漏 `view.py:286-310` 仍含 `ROW_NUMBER` 历史方法说明且 §8.1 S-4 指向附录 A 中不存在的条目；M-3：附录 A「错码」仅覆盖 6/12 个模块，漏掉 6 个核心模块 73 个错码，且与 `report.md` §4 自称“跨 12 个含错码模块全量提取”矛盾），另有 `__init__.py` 职责写反与若干行号/章节精度缺陷。 |
| **AC-9** | 六组隔离测试全绿与精确计数 | **PASS（无 docker 注记）** | 评审方在只读副本 `/tmp/rev15_copy`（`Python 3.12.16` / `duckdb 1.5.5` / `pytest 8.4.2`）实跑六组：`7 / 20 / 39 / 71 / 299 / 324 passed`，`0 failed / 0 skipped / 0 errors`，退出码全 `0`（注：冻结镜像 `--network none` 封装因评审环境无 `docker` 未独立复现）。 |
| **AC-10** | 双绿评审门槛（`ci-gate.md`） | **PARTIAL（云端日志 403 未验证）** | PR #15 head `c93522e0` 云端 `run 49341816243` 为 `completed / success`，`test` job `10/10` 成功；`impl_sha..pr_head_sha` 仅改 `report.md`；但无令牌拉 `/logs` 得 `403`，云端日志中的依赖版本与 `299/324` 计数为**未验证**。 |
| **AC-11** | 交付规范、脱敏与合并策略 | **FAIL（report 数据失实）** | `report.md` 严格沿用 AC-1..AC-11、新增 diff 脱敏扫描 0 命中、提交作者均为规范本地标识；但 `report.md` §4 L71 声称附录 A 错码“跨 12 个含错码模块全量提取”与实测 6 个模块不符，须随 Part B 修订一并纠正。 |

---

## 2. 六组计数与双绿对账表（`.ai/policies/ci-gate.md` §3.2）

### 2.1 六组本地实跑计数对账

| 组别 | 测试集 | 期望数 | 本地实测（`c93522e` / 与 `5b32960` 代码一致） | 耗时 | 退出码 | 对账 |
|---|---|---:|---|---:|---:|---|
| ① | `tests/test_rmb_fx_policy_events.py` | 7 | `7 passed`（0 failed / 0 skipped / 0 errors） | 0.16s | 0 | `MATCH` |
| ② | `tests/test_rmb_fx_renderer.py` | 20 | `20 passed`（0 failed / 0 skipped / 0 errors） | 94.69s | 0 | `MATCH` |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 39 | `39 passed`（0 failed / 0 skipped / 0 errors） | 193.15s | 0 | `MATCH` |
| ④ | `test_rmb_fx_fx_monthly.py` + `monthly.py` + `parquet.py` | 71 | `71 passed`（0 failed / 0 skipped / 0 errors） | 54.24s | 0 | `MATCH` |
| ⑤ | `tests/test_rmb_fx_*.py` | 299 | `299 passed`（0 failed / 0 skipped / 0 errors） | 391.05s | 0 | `MATCH` |
| ⑥ | `tests/` | 324 | `324 passed`（0 failed / 0 skipped / 0 errors） | 388.65s | 0 | `MATCH` |

### 2.2 双绿证据表（`ci-gate.md` §3.2 标准表）

| 字段 | 本地评审实测侧 | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `c93522e0653f6f676cb78c30875631e12fc10488`（`impl_sha` `5b329600a18938dbcfb5ad685032f4ef374052b4` 到 `HEAD` 经 `git diff --name-only` 核实仅改 `report.md` 1 文件，代码/测试/规范零变更） | `c93522e0653f6f676cb78c30875631e12fc10488`（PR #15 `open`, `draft=False`, base `main`） |
| 运行标识 | 独立只读副本 `/tmp/rev15_copy` 执行 6 组 `pytest -q -p no:cacheprovider`，退出码全 `0` | `run 49341816243`，`event=pull_request`，`status=completed`，`conclusion=success`（另核 `report.md` 所引 `run 49339893229` 对应旧 head `52b936f3`，`success`） |
| 环境 | 容器沙盒 Debian 13、`chmod -R a-w` 只读源码副本、`PYTHONPATH=/tmp/rev15_copy`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`（无 `docker` 命令，`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` + `--network none` 容器封装**未验证**） | `ubuntu-latest`，Python 3.12（见 `.github/workflows/ci.yml`） |
| 依赖版本 | 实测 `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` | **未验证**（公开 API 请求 `/actions/runs/49341816243/logs` 返回 HTTP `403`） |
| 各测试集计数 | `tests/test_rmb_fx_*.py`: `299 passed`；`tests/`: `324 passed`（其余四组 `7 / 20 / 39 / 71 passed`） | **未验证**（日志 HTTP `403`；但 `Run rmb_fx tests` 与 `Run full test suite` 步骤结论均为 `success`） |
| job 结论 | — | `test` job（id `151838898874`）：`success (10/10)`（10 个步骤全 `completed / success`） |

**三项对账结论**：
1. **SHA 一致性**：`MATCH`（`local_sha == ci_head_sha == pr_head_sha == c93522e0653f6f676cb78c30875631e12fc10488`，且 `5b329600..c93522e0` 仅改 `report.md`）。
2. **依赖版本一致性**：**未验证**（云端原始日志 HTTP `403`）。
3. **计数一致性**：**未验证**（云端原始日志 HTTP `403`；本地六组与 `plan.md` 期望 `7/20/39/71/299/324` 全部 `MATCH`）。

---

## 3. 实跑测试、负向对照与独立探针输出摘要

### 3.1 Git 范围、禁改路径与测试零删除检查

```bash
$ git diff --name-only 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD
.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/plan.md
.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/report.md
.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/request.md
docs/spec/unified_spec_v1_1.md
src/domains/rmb_fx/renderer.py
tests/test_rmb_fx_policy_events.py
tests/test_rmb_fx_renderer.py
tests/test_rmb_fx_report_snapshot.py

$ git diff --name-only 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD -- <15 个禁改路径>
（无输出，15 个禁改路径零改动）

$ git diff 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD -- tests/ | grep -E '^-[^-]' || echo "ZERO_DELETED_TEST_LINES"
ZERO_DELETED_TEST_LINES

$ git diff --name-only 5b329600a18938dbcfb5ad685032f4ef374052b4..HEAD
.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/report.md
```

### 3.2 独立负向对照（`/tmp/negctl15` 仅将 `renderer.py` 换回 `15cbccb`）

```bash
$ git -C /tmp/negctl15 show 15cbccb4d673e80cd15190d0fd43fe1428ce2c56:src/domains/rmb_fx/renderer.py > /tmp/negctl15/src/domains/rmb_fx/renderer.py
$ PYTHONPATH=/tmp/negctl15 HOME=/tmp PYTHONUSERBASE=$USER_BASE PYTHONDONTWRITEBYTECODE=1 \
  pytest -q -p no:cacheprovider --tb=short tests/test_rmb_fx_renderer.py -k test_d5_u
5 failed, 15 deselected in 22.29s
NEGCTL_U_EXIT=1

$ PYTHONPATH=/tmp/negctl15 HOME=/tmp PYTHONUSERBASE=$USER_BASE PYTHONDONTWRITEBYTECODE=1 \
  pytest -q -p no:cacheprovider --tb=line tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_renderer.py tests/test_rmb_fx_report_snapshot.py -k test_d5_
5 failed, 7 passed, 54 deselected in 54.02s
NEGCTL_EXIT=1
```

逐条核对 5 条失败原因（全部为真实断言/未抛错失败，0 夹具错、0 导入错）：
1. `test_d5_u1_yield_ok_omits_empty_status_block`：`AssertionError: assert '**利差状态与原因**' not in ...`
2. `test_d5_u2_fx_tables_move_time_basis_to_bilateral_and_drop_index_col`：`AssertionError: flash`（`header_11 in md` 失败）
3. `test_d5_u3_external_policy_events_populates_checklist_metrics`：`KeyError: 'policy_events'`（`by_object.checklist["metrics"]["policy_events"]` 缺键）
4. `test_d5_u4_verify_rejects_tampered_snapshot_generated_at`：`Failed: DID NOT RAISE <class 'src.domains.rmb_fx.renderer.RenderError'>`
5. `test_d5_u4_verify_rejects_checklist_policy_events_sha_mismatch`：`Failed: DID NOT RAISE <class 'src.domains.rmb_fx.renderer.RenderError'>`

### 3.3 独立自建探针结果（5a ~ 5d、5f）

所有探针均自建独立 Parquet 批次与 Store，不复用我方测试辅助函数，且通过 `importlib.util` 并行加载 `15cbccb` 旧版 `renderer.py` 与当前新版 `renderer.py` 逐单元格/逐哈希比对：

- **探针 5a（U-1 风险面）**：
  - `report_snapshot.py` 全量 grep 确认 `sections["yield_spread"]["status"]` 全部赋值点仅 L587（`"ok"`）、L624（`"blocked"`）、L626（`"advisory"`）、L1000（`"omitted"`）、L1015（`"skipped"`），无其他正常态取值，`!= "ok"` 不存在漏印风险。
  - 7 态独立实测输出：
    ```text
    mode=ok                        section.status=ok       reason_hdr=False empty_dash=False code_in_41=True  curr_15bp=True  disc=True
    mode=omitted                   section.status=omitted  reason_hdr=False empty_dash=False code_in_41=True  curr_15bp=False disc=True
    mode=CALENDAR_UNCOVERED        section.status=advisory reason_hdr=True  empty_dash=False code_in_41=True  curr_15bp=False disc=True
    mode=OBSERVATION_MISSING       section.status=advisory reason_hdr=True  empty_dash=False code_in_41=True  curr_15bp=False disc=True
    mode=BASE_OBSERVATION_MISSING  section.status=advisory reason_hdr=True  empty_dash=False code_in_41=True  curr_15bp=True  disc=True
    mode=WITHDRAWN                 section.status=advisory reason_hdr=True  empty_dash=False code_in_41=True  curr_15bp=False disc=True
    mode=SUPPRESSED                section.status=advisory reason_hdr=True  empty_dash=False code_in_41=True  curr_15bp=False disc=True
    ```
- **探针 5b（U-2 表格结构与数值不变性）**：
  - `fx_monthly.py:117,718-722` 与 `gates.py:223-225` 确认 `index_level` 严禁携带 `time_basis`（恒 `None`）。
  - 程序化解析 Markdown 表格实测：
    ```text
    Table 1.1 new row col counts: [9, 9, 9, 9]
    Table 1.2 new row col counts: [6, 6, 6]
    1.1 fx.usd_cny numeric_cells_identical=True time_basis='16:30 CST closing'
    1.1 fx.usd_cnh numeric_cells_identical=True time_basis='17:00 HKT closing'
    1.2 cfets.rmb_index numeric_cells_identical=True old_dropped_col='—'
    ```
- **探针 5c（U-3 五路径实测 + 既有产物哈希漂移专项评估）**：
  - 五路径实测：
    ```text
    [No policy]   policy_events_sha256: None         metrics.policy_events: <ABSENT>
    [Embedded]    metrics.policy_events: {'manifest_sha256': '2c45923a...', 'event_count': 1}
    [Ext obj]     policy_events_sha256: 2c45923a1561 metrics.policy_events: {'manifest_sha256': '2c45923a...', 'event_count': 1}
    [Ext dir]     policy_events_sha256: 2c45923a1561 same_render_sha: True
    [Ext empty 0] policy_events_sha256: 9cdb4e410e00 metrics.policy_events: {'manifest_sha256': '9cdb4e41...', 'event_count': 0}
    ```
  - **15cbccb vs HEAD 哈希漂移拆解（重点核查）**：
    ```text
    [Embedded] metrics dict identical (new vs old): True
    [Embedded] canonical_json_bytes(metrics) identical: True
    [Embedded] _metrics_block direct byte-identical (U-3 isolated): True
    [Embedded] checklist (excl markdown_sha256) identical: True
    [Embedded] markdown_sha256 identical: False  (由 U-1/U-2 预期 Markdown 修复导致)
    [Embedded] checklist_sha256 identical: False (因 checklist 内嵌 markdown_sha256)
    [Embedded] render_sha256 identical: False    (因 render_manifest 内嵌 markdown_sha256 与 checklist_sha256)
    ```
    **评估结论**：**U-3 本身对内嵌政策事件（与无政策事件）场景引入 0 字节漂移**；整体 `checklist_sha256` / `render_sha256` 相对 `15cbccb` 变化仅因 U-1/U-2 预期修改了 `report.md`，属本次任务明文授权的渲染修复，不构成非预期哈希回归。
- **探针 5d（U-4 联检 + D5-2 外传路径不误拒）**：
  - 阶段 5 核对字段实测 9 项（含 `policy_events_sha256`），阶段 6 `pairs` 实测 6 项（含 `snapshot_generated_at`，不含 `policy_events_sha256`）。
  - 独立实测输出：
    ```text
    1. Normal embedded + snapshot_dir -> PASS, render_sha256: 303e04d381ac
    2. External policy_events + snapshot_dir (D5-2) -> PASS, policy_events_sha256: 2c45923a1561
    3a. Tampered snapshot_generated_at WITHOUT snapshot_dir -> self-consistent PASS
    3b. Tampered snapshot_generated_at WITH snapshot_dir -> RAISED RENDER_SNAPSHOT_MISMATCH: snapshot_generated_at 与源快照不一致（清单 '2026-11-01T12:00:00+08:00' vs 快照 '2026-11-01T10:00:00+08:00'）
    4. Tampered checklist.policy_events_sha256 -> RAISED RENDER_MANIFEST_INVALID: checklist.policy_events_sha256='0000...0000' 与清单 '2c45923a...' 不一致
    ```
- **探针 5f（规范 CI 校验覆盖）**：全量扫描 `.github/` 与 `tests/`，**无任何 CI 步骤或测试校验 `docs/spec/unified_spec_v1_1.md`**（见 Suggestion S-4）。

---

## 4. 规范文档（`docs/spec/unified_spec_v1_1.md`）独立核查与抽检结果表

### 4.1 宏观结构、红线与数量核对

- **8 章结构**：第 1–8 章 + 附录 A 均存在。
- **三条红线**：
  1. 旧域目录前缀出现次数：`0`（合规）；
  2. `ROW_NUMBER` 出现 2 处（L141、L214），均在「已废弃」语境（合规，但遗漏 `view.py:286-310` 现状说明，见 M-2）；
  3. Phase 1a / 生产授权表述（L5, L20-25, L219-235）：明确声明「Phase 1a 收官 ≠ 生产授权」（合规）。
- **plan §9.2 C 扫描脚本复跑**：输出 `SPEC_CHECK_OK refs=167`。
- **附录 A 条数与分类下限实测**：总计 **167 条**——`模块路径` 14（≥13）、`对象与字段` 19（≥12）、`枚举与常量` 26（≥15）、`错码` 87（≥28，**但仅覆盖 6/12 个含错码模块，见 M-3**）、`公式与门禁` 21（≥12）。
- **核心口径核对**：顶层键数 `16 / 15 / 14 / 16 / 13`（AST 实测全对）、`REQUIRES_RELEASE` 4 对象（全对）、`macro.series` 12 列全 `VARCHAR`（对）、`E` 频两段式（对）、`COMBINED_PERIOD_LABEL = "1–2 月"` U+2013（对）、`RELEASE_GATE_TABLE_V1` 三行核心边界（对）。

### 4.2 附录 A 20 条跨五类抽检结果表（实读对应 `file:line`）

| # | 文档行 | 类别 | 标识名 | 引用 `file:line` | 实读源码核对结果 | 判定 |
|---:|---:|---|---|---|---|---|
| 1 | L245 | 模块路径 | `src/domains/rmb_fx/__init__.py` | `__init__.py:1` | 文档称「仅暴露包路径」，但源码 L11–L113 在 `__all__` 聚合导出了 **46 个公开符号**（`contracts`/`gates`/`publish`/`versioning`） | **错（不实）** |
| 2 | L251 | 模块路径 | `src/domains/rmb_fx/policy_events.py` | `policy_events.py:1` | 源码 docstring 与职责吻合 | **对** |
| 3 | L256 | 模块路径 | `src/domains/rmb_fx/versioning.py` | `versioning.py:1` | 文档称「批次版本与清单工具（只读辅助）」且 §2.2 L46 划入 Canonical 写入层；实读源码 L1 为「**共享选版内核：纯内存实现，不做任何持久化读写**」 | **错（严重不实，M-1）** |
| 4 | L258 | 模块路径 | `src/domains/rmb_fx/yield_spread.py` | `yield_spread.py:1` | 源码 docstring 与职责吻合 | **对** |
| 5 | L269 | 对象与字段 | `Release`（12 字段） | `contracts.py:111-126` | 12 字段名称与顺序逐一吻合（含 `first_seen_at`） | **对** |
| 6 | L282 | 对象与字段 | `SCHEMAS["macro.series"]["v1"]` | `parquet_batch.py:133-148` | 12 列名及全 `VARCHAR` 逐一吻合 | **对** |
| 7 | L284 | 对象与字段 | `REQUIRES_RELEASE` | `parquet_batch.py:180-187` | 4 观测对象集合与注释精确吻合 | **对** |
| 8 | L286 | 对象与字段 | `checklist.json`（16 键） | `renderer.py:749` | `checklist: dict[str, Any] = {` 位于 L749，16 键逐一吻合（建议标行段 `749-766`） | **对** |
| 9 | L260 | 枚举与常量 | `AvailabilityBasis` | `contracts.py:30` | `verified_timestamp` / `verified_date_only` / `first_seen` 精确吻合 | **对** |
| 10 | L263 | 枚举与常量 | `Measure` | `contracts.py:53` | 6 个成员精确吻合 | **对** |
| 11 | L289 | 枚举与常量 | `CORRECTION_REASON_CODES` | `report_snapshot.py:129` | 5 个成员精确吻合 | **对** |
| 12 | L298 | 枚举与常量 | `COMBINED_PERIOD_LABEL` | `monthly.py:32` | `COMBINED_PERIOD_LABEL = "1–2 月"`（`0x2013`）精确吻合 | **对** |
| 13 | L311 | 错码 | `CODE_CURRENT_VALUE_ZERO` | `fx_monthly.py:42` | 常量名、值与行号精确吻合 | **对** |
| 14 | L322 | 错码 | `CODE_SYMLINK_ESCAPE` | `policy_events.py:46` | 常量名、值与行号精确吻合 | **对** |
| 15 | L337 | 错码 | `CODE_RENDER_SNAPSHOT_MISMATCH` | `renderer.py:72` | 常量名、值与行号精确吻合 | **对** |
| 16 | L366 | 错码 | `CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED` | `report_snapshot.py:117` | 常量名、值与行号精确吻合 | **对** |
| 17 | L391 | 公式与门禁 | `FORMULA_CNY_PER_USD` | `fx_monthly.py:45` | `FORMULA_CNY_PER_USD = "base / current - 1"` 精确吻合 | **对** |
| 18 | L394 | 公式与门禁 | `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` | `fx_monthly.py:532` | L532 实际是初始化空值 `"mom_reconciliation_diff_pp": None,`；真正公式计算在 `fx_monthly.py:624-625` | **错（行号失准）** |
| 19 | L400 | 公式与门禁 | `E 频政策利率阶梯两段式月末选版` | `monthly.py:364` | `def get_step_rate` 位于 L364，两段式逻辑吻合 | **对** |
| 20 | L409 | 公式与门禁 | `def verify_rendered_report` | `renderer.py:946` | 函数定义位于 L946 吻合，但「对应章节」误标为 `§6`（应为 `§7`） | **半错（章节标错）** |

抽检统计（20 条）：**16 条完全正确、3 条事实/行号错误（#1、#3、#18）、1 条章节索引错误（#20，且同类错标遍及 L403–L411 共 9 行）**。

---

## 5. 未披露偏差（plan 与实现/report 之间未在 `report.md` §7 披露的项）

1. **附录 A「错码」实际仅覆盖 6 个模块，而非 `plan.md` §5.2 要求的 12 个模块，且 `report.md` §4 L71 误报为 12 个模块**：
   - 实测分布：`fx_monthly.py`（10）、`policy_events.py`（11）、`renderer.py`（13）、`report_snapshot.py`（37）、`safe_view.py`（6）、`yield_spread.py`（10）= 87 条（仅 6 个模块）。
   - 其余 6 个含错码模块（因以字符串字面量传参 `GateError("...")` / `MonthlyError("...")` / `PublishError("...")` / `BatchReadError("...")` / `ViewError("...")` / `VersionOrderUnverified` 而非 `CODE_*` 常量）在附录 A「错码」类别中全部缺失（`gates.py` 26、`parquet_batch.py` 24、`view.py` 7、`monthly.py` 6、`publish.py` 6、`versioning.py` 4，合计 73 个错码）。
   - `report.md` §7 未披露此截断，反而在 §4 L71 误称「跨 12 个含错码模块全量提取」。
2. **S-4 与 §5.2 遗漏 `view.py:286-310` 现状说明且 §8.1 L214 出现悬空引用**：
   - `plan.md` §5.1.5、§5.3.2、§5.4 S-4 明确要求规范如实注明 `view.py:286-310` 的 `ViewStore.select_as_of()` 为历史底层辅助方法、不被正式月报/快照链路调用；规范正文未写出，`§8.1` L214 称「见附录 A 选版 `MonthlyError("AVAILABLE_AT_AMBIGUOUS")` 与 `view.py` 现状」，但附录 A 中两者均不存在。
3. **`versioning.py` 被错误移入 Canonical 写入层且职责描述与源码相反**：`plan.md` §5.1.2 与 `request.md` §3.2 均将其归入只读分析/选版层；规范 §2.2 L46 与附录 A L256 偏离计划且与源码矛盾，未在 `report.md` 披露。
4. **plan §5.1 必覆盖项缺失（未披露）**：
   - §2 未列出 4 组落盘物理路径格式（`plan.md` §5.1.2）；
   - §4.2 未列出 D5 U-2 收口后的表 1.1（9 列）/ 表 1.2（6 列）精确表头与「`report.md` 不输出墙钟 `generated_at`」（`plan.md` §5.1.4）；
   - §3.3 未列出 `CORRECTION_AFFECTED_SECTIONS` 具体值，附录 A 未列出 `pointer.json`（14 键）、`correction_notice`（15 键）、`PolicyEvent`（7 字段）、`PolicyEventsManifest`（5 键）及 `snapshot.json` 键名清单（`plan.md` §5.2 item 2）。

---

## 6. 问题清单（必须修复 / 建议改进）

> **分级准绳**：Part A（`renderer.py` + 12 条新测试）全部通过独立实测与负向对照，**不会导致 official 月报发错数，零 Must-Fix**。以下 Must-Fix 均落在「仓库唯一权威规范（SSOT）与源码事实相悖、会直接误导 Phase 1b 实现」及「报告事实失实」红线上；修订仅涉及 `docs/spec/unified_spec_v1_1.md` 与 `report.md`，零代码改动风险。

### 6.1 必须修复（Must-Fix，阻断合并）

- **M-1（规范误导架构与模块职责：`versioning.py` 归属与描述错误 + `__init__.py` 描述失实）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` §2.2 L46、附录 A L245 & L256。
  - **事实**：`versioning.py` 实为「纯内存共享 `as_of` 选版内核，不做任何持久化读写」，规范却将其列入 Canonical 发布层（唯一写入方）并写成「批次版本与清单工具（只读辅助）」；`__init__.py` 实为聚合导出 46 个公开符号，却写成「仅暴露包路径」。
  - **裁量理由**：SSOT 写错核心模块所属读写层与职责，会直接误导后续 Phase 1b 开发者破坏三层物理分离。
  - **修复要求**：将 `versioning.py` 归位至 §2.2「只读分析 / 选版层」并按 `versioning.py:1` 如实描述其共享选版内核职责；按 `__init__.py:11-113` 修正附录 A L245 描述。

- **M-2（规范隐匿现存 `ROW_NUMBER` 历史方法陷阱 + §8.1 S-4 悬空引用）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` §5.2 L141、§8.1 L214、附录 A。
  - **事实**：`src/domains/rmb_fx/view.py:286-310` 的 `ViewStore.select_as_of()` 现网代码中仍含 `ROW_NUMBER() OVER (... ORDER BY r.available_at_epoch DESC, o.release_id DESC)`。规范 §5.2 未按 plan 要求明示该历史底层方法不被正式月报/快照链路调用；§8.1 S-4 指向附录 A 的 `MonthlyError("AVAILABLE_AT_AMBIGUOUS")` 与 `view.py` 现状，但附录 A 中并无对应行。
  - **裁量理由**：Phase 1b 开发者若依 SSOT 误以为现网所有 `select_as_of` 方法皆已 Fail-Closed 而调用 `ViewStore.select_as_of()`，会在同刻多版本冲突时静默按 `release_id` 字典序择真，直接引发 official 月报静默错数。
  - **修复要求**：在 §5.2 与 §8.1 S-4 明确注明 `src/domains/rmb_fx/view.py:286-310` 的 `ViewStore.select_as_of()` 为历史底层辅助方法、严禁正式月报/快照链路调用；在附录 A 补齐 `AVAILABLE_AT_AMBIGUOUS`、`VERSION_ORDER_UNVERIFIED` 等错码与 `view.py:286-310` 对应出处，消除悬空引用。

- **M-3（附录 A 错码漏掉 6/12 个模块且 `report.md` §4 数据失实）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` 附录 A L304–L390；`report.md` §4 L71。
  - **事实**：附录 A「错码」仅覆盖 6 个使用 `CODE_*` 常量的模块，遗漏 `gates.py`、`parquet_batch.py`、`view.py`、`monthly.py`、`publish.py`、`versioning.py` 全部 6 个核心模块（含 `AVAILABLE_AT_MISMATCH`、`FX_KIND_CONFLICT`、`VERSION_ORDER_UNVERIFIED`、`AVAILABLE_AT_AMBIGUOUS`、`INVALID_COMBINED_MONTH`、`OBSERVATION_INVALID` 等关键错码）；而 `report.md` §4 L71 误称「跨 12 个含错码模块全量提取」。
  - **裁量理由**：错码契约缺半使规范无法作为 Phase 1b 适配器与上游门禁实现的权威索引，且报告陈述与事实直接冲突。
  - **修复要求**：在附录 A 补齐上述 6 个模块的代表性/全量核心错码及精确 `file:line`（满足 `plan.md` §5.2 第 4 条「覆盖全部 12 个含错码模块」），并同步更正 `report.md` §4 的实际模块数与条数统计。

### 6.2 建议改进（Suggestion，非阻断，建议本轮修规范时一并补齐）

- **S-1（补齐 plan §5.1 / §5.2 正文细节）**：
  - §2 补全 4 组落盘物理路径模板（Canonical Parquet 批次、`report.snapshot`、`report.policy_events`、`report.render`）；
  - §4.2 补全 D5 U-2 收口后的表 1.1（9 列）与表 1.2（6 列）精确表头，并明文注明 `report.md` 不输出墙钟 `generated_at`；
  - §3.3 补出 `CORRECTION_AFFECTED_SECTIONS` 五个枚举值（`fx`/`safe`/`yield_spread`/`macro`/`summary`），附录 A 补齐 `pointer.json`（14 键）、`correction_notice`（15 键）、`PolicyEvent`（7 字段）、`PolicyEventsManifest`（5 键）及 `snapshot.json` 顶层键清单。
- **S-2（修正附录 A 少量行号与章节号偏差）**：
  - L394 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` 出处由 `fx_monthly.py:532`（`None` 初始化行）修正为 `fx_monthly.py:624-625`；
  - L403–L411 对应章节由误标的 `§6` 分别修正为 `§7` / `§3`；L285/L286 改为起止行段（`1041-1059` / `749-766`）。
- **S-3（测试微瑕清理）**：`tests/test_rmb_fx_policy_events.py:304` 的 `assert list(staging.glob(".staging-*")) == [] or True` 为恒真无操作语句（紧随其后的真实断言已保证测试有效），后续可顺手移除。
- **S-4（规范防漂移机制，对应 5f 评估）**：当前 `.github/workflows/ci.yml` 与 `tests/` 均不校验 `docs/spec/unified_spec_v1_1.md`，且生成脚本未入库。附录 A 包含 167+ 条精确 `file:line`，Phase 1b 改动代码行号后极易静默漂移。建议后续另开小任务在 `tests/` 新增轻量 `test_spec_traceability.py`，自动校验附录 A 全部 `file:line` 存在性、标识符命中与红线词零命中，自然纳入现有 CI `pytest tests/` 门禁（无需改动 `ci.yml`）。
- **S-5（云端 CI 日志复核）**：`REVISE` 修订提交推送到 PR #15 并跑绿后，建议执行方或负责人在有令牌环境下留存最新 `head_sha` 的云端 `Show resolved versions`、`299 passed`、`324 passed` 原始日志摘要，以闭合 `.ai/policies/ci-gate.md` §3.2 三项 `MATCH` 对账。

---

## 7. 最终裁决

Part A（`src/domains/rmb_fx/renderer.py` 四项修复 U-1 ~ U-4 与 12 条 `test_d5_*` 回归/补测）经独立全量六组测试、负向对照与四组自建探针验证，质量扎实、零缺陷、**无需修改代码与测试**；但 Part B（`docs/spec/unified_spec_v1_1.md`）作为仓库唯一 SSOT 存在 3 项会直接误导实现的源码不实/遗漏（M-1 ~ M-3），且 `report.md` §4 存在统计失实。请按 M-1 ~ M-3（并建议顺手收口 S-1、S-2）修订规范与报告，保留 merge commit 策略，待新 head 云端 CI 跑绿后复审。

Decision: REVISE
