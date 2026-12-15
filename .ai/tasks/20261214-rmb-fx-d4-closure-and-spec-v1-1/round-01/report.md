# Round-01 执行报告：D4 复审 4 项收口 + 统一实施规范 v1.1（Task D5）

- **任务 ID**：`20261214-rmb-fx-d4-closure-and-spec-v1-1`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-d4-closure-and-spec-v1-1`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`15cbccb4d673e80cd15190d0fd43fe1428ce2c56`
- **输入 plan commit SHA**：`4954956fcec9017ee7f31c5e7fc3ea5f6835a1e0`
- **实现 commit SHA（`impl_sha`）**：`5b329600a18938dbcfb5ad685032f4ef374052b4`
- **本地回归 `local_sha`**：`5b329600a18938dbcfb5ad685032f4ef374052b4`（工作区 0 项未提交）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49339893229`，见第 8 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-d4-closure-and-spec-v1-1`，起点 `4954956`（plan），父 `dcdab3d` / `15cbccb` |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测 | `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围（实测，非引用计划）

```
git diff --name-only 15cbccb..HEAD
.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/{request,plan}.md
docs/spec/unified_spec_v1_1.md          （新增）
src/domains/rmb_fx/renderer.py          （U-1 ~ U-4 最小改动）
tests/test_rmb_fx_policy_events.py      （+1 条 D5-11）
tests/test_rmb_fx_renderer.py           （+10 条 D5-01 ~ D5-10）
tests/test_rmb_fx_report_snapshot.py    （+1 条 D5-12）
```

禁改边界实测（`git diff --name-only 15cbccb..HEAD -- <15 个禁改路径>` 输出为空）：

```
contracts.py gates.py versioning.py publish.py parquet_batch.py view.py
fx_monthly.py safe_view.py yield_spread.py monthly.py policy_events.py
report_snapshot.py __init__.py requirements.txt .github/workflows/ci.yml
→ [A_END]（零改动）
```

测试删除行实测：`git diff 15cbccb..HEAD -- <三个测试文件> | grep -E '^-[^-]'` → **`ZERO_DELETED_TEST_LINES`**（既有 D1 ~ D4 用例零删除、零修改）。

## 3. Part A 四处收口（对照 plan §4）

| 编号 | 改动点 | 落地内容 |
|---|---|---|
| **U-1** | `_yield_lines` 状态判定 | `status != STATUS_READY`（`"ready"`）→ `status != "ok"`；正常 `official` 4.1 节不再出现 `**利差状态与原因**` 与空 `- —`；6 类非 `ok` 仍完整输出原因与 `YIELD_NO_STITCH_DISCLAIMER`，`BASE_OBSERVATION_MISSING` 保留当期 `2.4500%` / `2.3000%` / `+15.00 bp` |
| **U-2** | FX 表格列位 | 表 1.1 扩为 **9 列**（`报价方向` 后插入 `取价口径`，实测 `16:30 CST closing` / `17:00 HKT closing`）；表 1.2 收敛为 **6 列**（移除恒 `—` 的 `时间基准`），指数行总列数 6、无空占位；数值与 `checklist` 键集零变化 |
| **U-3** | `_metrics_block` | 新增仅关键字参数 `policy_manifest`；`render_report` 传入解析后的 `effective`，**内嵌与外传（对象/磁盘目录/0 条空清单）四条路径**均填充 `checklist.metrics.policy_events = {manifest_sha256, event_count}`；`effective is None` 时不含该键 |
| **U-4** | `verify_rendered_report` | 阶段 6 `pairs` 扩为 **6 项**（补 `snapshot_generated_at`，仅存于 `pointer.json`）；阶段 5 双文件核对扩为 **9 项**（补 `policy_events_sha256`）；错码归类不变（`RENDER_SNAPSHOT_MISMATCH` / `RENDER_MANIFEST_INVALID`）；`__all__` 零增删 |

`D5-2` 裁决遵守情况：阶段 6 **未**加入 `policy_events_sha256`（避免「仅外传」合法路径被误拒），理由与 plan §3.2 一致。

## 4. Part B 规范文档（`docs/spec/unified_spec_v1_1.md`）

- **正文 412 行 / 8 章 + 附录 A**：第 1 章治理边界（Phase 1a 收官 ≠ 生产授权，列 4 项待单独授权事项）、第 2 章三层物理分离与 14 个模块映射、第 3 章 7 Canonical + 3 报告对象与枚举清单、第 4 章 `DOUBLE` 冻结裁决与精度/单位规则、第 5 章时点与选版（含明文废弃 `ROW_NUMBER` 字典序择真）、第 6 章方向公式与单位表、第 7 章固定 `v1` 门禁表、第 8 章 S-1 ~ S-7 裁决与 Phase 1a/1b 边界。
- **附录 A 条数与分布（实测）**：

```
总计 273 条（第二轮复审修订后；初版 167 条）
模块路径      14   （src/domains/rmb_fx/ 全部 14 个 .py）
对象与字段    22   （7 Canonical + 7 SCHEMAS + REQUIRES_RELEASE + 报告层各对象键集 + PolicyEvent/PolicyEventsManifest）
枚举与常量    26   （10 个枚举 + 报告层/政策事件/渲染层常量）
错码         189   （12 个含错码模块全量：CODE_* 常量 87 条 + 字面量抛错（Error("X") / _fail("X") / 类属性 code = "X"）102 条，按 (模块, 错码) 去重）
公式与门禁    22
```

> 初版仅提取了 `CODE_*` 常量形式（6 个模块 87 条），漏掉以 `GateError("X")` 等字符串字面量抛错的另外 6 个模块；复审 M-3 后补齐，见第 11 节。

- **生成与校验方式（如实说明）**：附录由一次性脚本按 **AST + 正则** 从源码逐文件提取（dataclass 字段、Enum 成员、`CODE_*` 赋值行、`SCHEMAS` 列定义、关键函数/公式行），行号为提取时点实测值；**该脚本未入库**（本任务路径范围不含脚本目录），算法与类别下限见上表。随后用独立校验脚本逐条比对：
  - 所有 `file:line` 均存在于对应文件且 `1 ≤ start ≤ end ≤ 文件行数`（0 条越界）；
  - 87 条 `CODE_*` 行逐条核对「该行确实含该常量名」（0 条不符）。
- **自检输出（plan §9.2 C）**：`SPEC_CHECK_OK refs=167`（禁止旧目录前缀 0 次、零私网 IP、零私有路径、零个人邮箱、零凭据令牌、12 个关键词齐备）。

## 5. 负向对照（独立副本，`renderer.py` 回退至 `15cbccb`）

```
$ git show 15cbccb:src/domains/rmb_fx/renderer.py > <copy>/src/domains/rmb_fx/renderer.py
$ pytest -q tests/test_rmb_fx_renderer.py -k test_d5_u
5 failed, 15 deselected in 20.77s
NEGCTL_U_EXIT=1                        # 0 passed / 0 skipped / 0 errors

$ pytest -q tests/{test_rmb_fx_renderer,test_rmb_fx_policy_events,test_rmb_fx_report_snapshot}.py -k test_d5_
5 failed, 7 passed, 54 deselected in 49.96s
NEGCTL_EXIT=1
```

5 条失败原因逐条核对（非 `AttributeError` 之类夹具错）：U-1 断言 `**利差状态与原因** not in md`、U-2 表头断言、U-3 `KeyError: 'policy_events'`（`metrics` 缺键）、U-4 两条 `DID NOT RAISE RenderError`。

7 条 `test_d5_s4_*` 在未修 `renderer.py` 上通过属客观真实：它们验证的是 D4 已实现且本任务禁改的行为（平盘归零、利差 6 态、SAFE 负净额/`bank_self`、双栏溯源、政策事件 `after_write` 清理、`VERIFIED_DATE_ONLY` 真实门禁、政策事件绑定快照上的更正通告）。

## 6. 六组隔离回归（`local_sha = 5b329600a18938dbcfb5ad685032f4ef374052b4`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `test_rmb_fx_policy_events.py` | **7 passed**（6+1） | 0.18s | 0 |
| ② | `test_rmb_fx_renderer.py` | **20 passed**（10+10） | 88.41s | 0 |
| ③ | `test_rmb_fx_report_snapshot.py` | **39 passed**（38+1） | 194.88s | 0 |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | **71 passed** | 54.16s | 0 |
| ⑤ | `tests/test_rmb_fx_*.py` | **299 passed**（287+12） | 393.70s | 0 |
| ⑥ | `tests/` | **324 passed**（312+12） | 394.29s | 0 |

全部 `0 failed / 0 skipped / 0 errors`，与 plan §7.2 期望 `7 / 20 / 39 / 71 / 299 / 324` 逐项一致。

## 7. 执行过程中的偏差与自我纠正（如实披露）

1. **测试夹具自建期三轮修正**（均在提交前完成，最终结果不受影响）：
   - 平盘与溯源夹具初版漏发 `CFETS` 序列 → `flash` 被 `FX` 必选域阻断；已补 `CFETS` 日历与两期点位。
   - `VERIFIED_DATE_ONLY` 用例初版把 release 批次与观测批次发布到不同根目录 → `RELEASE_REF_NOT_SAME_ROOT`；已改为同发布根。
   - `D5-03` 初版误用 `official_snapshot(with_policy=False)` 返回的 `manifest=None`，导致负向对照里该用例以 `AttributeError` 失败（属夹具错误而非「U-3 未修」）；修正后失败原因变为预期的 `KeyError: 'policy_events'`，并据此重跑负向对照。
2. **U-2 对既有断言的冲击**：实测 0 条（plan §2.2 判断成立）；D4 的 8 处表格断言只校验节标题、首列序列名与单元格数值，不校验列数/列名。
3. **规范文档生成脚本未入库**：受路径范围限制，脚本未提交；附录可复核性依赖「行号 + 类别 + 口径值」三列本身与第 4 节的独立校验输出。

## 8. 云端 GitHub Actions（双绿门槛云端侧）

PR #15（head `52b936f3`）创建后云端自动运行：

```
run 49339893229   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
299 passed   （Run rmb_fx tests，199.84s）
324 passed   （Run full test suite，202.27s）
```

说明：工作流只跑 rmb_fx 与仓库全量两组；其余四组（7 / 20 / 39 / 71）仅在本地隔离执行。本段补记后 head 变更会触发新的 run，评审以 PR 最新 `head` 为准。

## 9. 验收标准对照（严格沿用 plan 原始编号 AC-1 ~ AC-11）

| 编号 | 验收项 | 结论 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁止触碰边界 | PASS | 第 2 节：允许路径 7 项；15 个禁改路径输出为空；`ZERO_DELETED_TEST_LINES` |
| AC-2 | 负向对照有效且零 collection error | PASS | 第 5 节：`5 failed, 15 deselected`（`NEGCTL_U_EXIT=1`）、`5 failed, 7 passed, 54 deselected`（`NEGCTL_EXIT=1`） |
| AC-3 | U-1 修复与利差全态保持 | PASS | D5-01（正常态无空块）+ D5-07（6 类非 `ok` 全态、`BASE_OBSERVATION_MISSING` 保留当期利差） |
| AC-4 | U-2 修复与 D5-1 表结构落地 | PASS | D5-02（两档 9 列/6 列表头精确断言、`取价口径` 实测值、指数行 6 列无 `—`） |
| AC-5 | U-3 修复：外传与内嵌双路径统计闭合 | PASS | D5-03（内嵌/外传对象/外传目录/0 条空清单四路径 + 不传时不含键） |
| AC-6 | U-4 与 D5-2 防篡改联检闭合 | PASS | D5-04（篡改 `snapshot_generated_at` 并重算哈希 → `RENDER_SNAPSHOT_MISMATCH`）、D5-05（`checklist.policy_events_sha256` 单侧篡改 → `RENDER_MANIFEST_INVALID`） |
| AC-7 | S-4 缺失断言与回归用例全补齐 | PASS | D5-06 ~ D5-12 全部实现并通过（平盘 `-0.0`、利差 6 态、SAFE 负净额与 `bank_self`/非 CNY、双栏溯源、`after_write` 清理、`VERIFIED_DATE_ONLY` 真门禁、政策事件绑定快照上的更正通告） |
| AC-8 | Part B 规范完整、源码核对一致与脱敏合规 | PASS（两轮修订后） | 第 4 节与第 11 节：8 章齐全、附录 273 条、行号 0 越界、189 条错码逐条命中、`SPEC_CHECK_OK refs=274` |
| AC-9 | 六组隔离测试全绿与精确计数 | PASS | 第 6 节 `7 / 20 / 39 / 71 / 299 / 324` |
| AC-10 | 双绿评审门槛 | 本地 PASS；云端见第 8 节 | 第 5/6 节 + 第 8 节 |
| AC-11 | 交付规范、脱敏与合并策略 | PASS（合并策略待执行轮） | 本节 AC-1~AC-11 原样沿用；`hermes <hermes@local>`；私网 IP/私有路径/邮箱/凭据扫描为空；合并时保留 merge commit |

## 10. 未运行项与阻塞项

- 未运行：Phase 1b 真源适配器、生产目录/镜像/调度、任何对外发送。
- 未合并 PR、未开 round-02。
- 阻塞项：无。
- 已知非阻断：D4 遗留的 4 条 Suggestion 中，U-1 ~ U-4 已在本轮收口；`S-4` 补测已完成。D4 `review.md` §6 另列的 U-5 类「文案/夹具轻量偏差」（`_policy_lines` 6 列、`_safe_block` 省略 `item` 列、声明位置）本轮未改动，因其不影响数值与合规声明内容，仍按建议项保留。


## 11. 复审（agy）REVISE 修订记录

首轮评审 `review.md`（sha256 `85758724831487aa2bc8d6117490ba7969272b95914e58ea5d2863e008292e9e`）裁决 **REVISE**：
Part A（`renderer.py` + 12 条 `test_d5_*`）独立实跑六组（7/20/39/71/299/324）、负向对照（5 failed, 15 deselected / 5 failed, 7 passed）与四组自建探针**零缺陷**；
Must-Fix 全部落在 Part B 规范与报告的源码事实偏差。

| 编号 | 评审意见 | 处置 |
|---|---|---|
| **M-1** | `versioning.py` 被划入 Canonical 写入层且描述成「批次版本与清单工具」；`__init__.py` 描述为「仅暴露包路径」 | 已改：`versioning.py` 归回 §2.2「只读分析 / 选版层」并如实描述「共享选版内核：纯内存实现，不做任何持久化读写」；`__init__.py` 改为「聚合导出公开符号（纯 re-export，无业务逻辑）」 |
| **M-2** | 规范未写明 `view.py:286-310` 的 `ViewStore.select_as_of()` 仍含 `ROW_NUMBER()` 字典序择真且属历史方法；§8.1 S-4 引用悬空 | 已改：§5.2 新增「历史遗留陷阱」段（点明 `view.py:286-310`、`ROW_NUMBER() ... ORDER BY available_at_epoch DESC, release_id DESC`、严禁正式链路调用）；§8.1 S-4 依据改为指向附录 A 的具体行（`AVAILABLE_AT_AMBIGUOUS` / `VERSION_ORDER_UNVERIFIED` / `ViewStore.select_as_of`） |
| **M-3** | 附录 A 错码只覆盖 6/12 模块（漏 `gates`/`parquet_batch`/`view`/`monthly`/`publish`/`versioning` 共 73 个错码），而报告 §4 自称 12 模块全量 | 已改：附录提取扩展为 `CODE_*` 常量 + 字符串字面量抛错（按 (模块, 错码) 去重），错码 87 → 187 条覆盖 12 个模块；本报告 §4 数字同步更正为 272 条实测值 |
| **S-1** | 补落盘路径模板、表 1.1/1.2 精确表头、`CORRECTION_AFFECTED_SECTIONS` 值、报告层键集与 `PolicyEvent`/`PolicyEventsManifest` 字段 | 已补：§2.2.1 四组路径模板、§3.3 枚举值、§3.2 键集说明、§4.2 精确表头与无墙钟约束；附录新增对应行 |
| **S-2** | 附录行号/章节号偏差（`mom_reconciliation_diff_pp` 出处、`def` 行章节误标、若干起止行段） | 已改：公式出处改指实际计算行；`def` 类条目按内容归 §5/§6/§7；`checklist.json` 等改起止行段 |
| **S-3** | `test_rmb_fx_policy_events.py` 存在恒真断言 | 已删除该行（真实断言保留） |
| **S-4** | 规范无自动校验，存在漂移风险 | 未做：需另开任务新增 `tests/test_spec_traceability.py`（本轮路径范围外） |
| **S-5** | 修订后留存新 head 云端日志摘要 | 已回填：修订 head `443e6732` 的云端 `run 49401291935`（pull_request）conclusion=success，见 §8 补记 |

修订后机器校验：`python3 /tmp/spec_check.py` → `SPEC_CHECK_OK refs=273`；自查行数 272、行号 0 越界、187 条错码 0 未命中。

### 11.2 修订头云端 CI 补记

```
run 49401291935   head 443e673263cfd5c4908f61eb7e2959172f390674   event=pull_request   conclusion=success
```

工作流只跑 `tests/test_rmb_fx_*.py` 与 `tests/` 两组；SPEC_CHECK 与附录行号自查在本地执行（`SPEC_CHECK_OK refs=273`、272 行 0 越界、187 条错码 0 未命中）。


### 11.3 第二轮复审（REVISE）修订记录

第二轮评审覆盖 `review.md`（18,890 字符）裁决仍为 REVISE：Part A 继续零缺陷零回归；遗留 M-2 未闭环，并指出本轮新增的 2 处规范事实错误（N-1、N-2）。

| 编号 | 评审意见 | 处置 |
|---|---|---|
| **M-2 补** | 附录 A 仍缺 `VERSION_ORDER_UNVERIFIED`（`versioning.py:26` 类属性 `code = "VERSION_ORDER_UNVERIFIED"`，正则未覆盖该形式），另漏 `RELEASE_REF_NOT_SAME_ROOT`（`parquet_batch.py:519` 的 `_fail(...)`） | 已改：错码提取新增「类属性 `code = "X"`」与「`_fail("X")`」两种形式，`VERSION_ORDER_UNVERIFIED`、`RELEASE_REF_NOT_SAME_ROOT` 均入表（错码 187 → 189），§8.1 S-4 引用闭合 |
| **N-1** | §4.2 写「`取价口径` 读 `sections["fx"]["summary"][series]["time_basis"]`」，但 `sections["fx"]` 无 `summary` 键；实际读快照顶层 `summary["fx"][series]["time_basis"]` | 已改：§4.2 改为 `summary["fx"][series]["time_basis"]`（源于 `sections["fx"]["items"][series]["time_basis"]`，`report_snapshot.py:707-719`） |
| **N-2** | 附录 A 新增 5 行中 4 行行段错位（`PolicyEvent` 71-73、`PolicyEventsManifest` 99-103、`snapshot.json` 1041-1057、`pointer.json` 99-106）与 1 行重复（`CORRECTION_AFFECTED_SECTIONS`） | 已改：起止行改为由 AST/括号配对扫描生成——`PolicyEvent` 71-80、`PolicyEventsManifest` 99-106、`snapshot.json` 1041-1059、`pointer.json` 99-103、`CORRECTION_AFFECTED_SECTIONS` 合并为单行 137-143 |
| 统计 | 附录 272 条 / 错码 187 条 / 枚举 27 条的数字需同步 | 已改：附录 273 条（模块 14 / 对象 22 / 枚举 26 / 错码 189 / 公式门禁 22），本报告 §4 同步更正 |

修订后机器校验：`SPEC_CHECK_OK refs=274`；行数 273、行号 0 越界、189 条错码 0 未命中；复核对审 N-2 的 5 处行段与 2 条新错码逐项命中。
