# CI 双绿评审门槛（`ci-gate`）

## 1. 文档元数据

| 项目 | 取值 |
|---|---|
| 文档 ID | `ci-gate` |
| 版本 | `v1.0.0` |
| 生效状态 | `ACTIVE` |
| 生效时间 | 2026-12-13 |
| 适用仓库 | `virgilshwork/rmb-fx` |
| 生效方式 | 本文件合并入 `main` 后，对之后新启动的 round 生效；不追溯已闭环 round |
| 被读取方 | `agy`（规划引用、评审裁决）、`Hermes`（实现取证、报告撰写）、调度器与项目负责人（分派、门禁核验、合并） |
| 上游输入 | `.ai/tasks/20261213-rmb-fx-ci-gate-policy/request.md`、同任务 `round-01/plan.md` |
| 定稿口径 | 采用 `plan.md` 第 9 节四项待决项的建议默认值（D-1 ~ D-4），见第 8 节 |

## 2. 门槛定义

### 2.1 双绿（本地侧 + 云端侧同时为绿）

一个 round 只有在下列两侧**同时为绿**时，评审方可判 `PASS`：

- **本地侧为绿**：在冻结镜像、`--network none`、源码只读挂载（`:ro`）、不挂载任何生产数据目录的隔离环境中，按 `plan.md` 指定的必跑测试集执行，全部退出码为 `0`，且 `failed == 0`、`errors == 0`。
- **云端侧为绿**：`GitHub Actions` 的 `CI` 工作流在面向 `main` 的 pull request 上执行完毕，`status == completed`、`conclusion == success`，且 `test` job 全部步骤成功。

任一侧非绿即不得判 `PASS`，无"单侧豁免"。

### 2.2 同 SHA 对账

两侧必须对账到**同一代码候选 SHA**（下称 `candidate_sha`），标准口径：

```
local_sha == ci_head_sha == pr_head_sha
```

- `review.md` 的表头元数据须写出完整 40 位 SHA；正文引用可用 7 位短 SHA。
- 本地侧须明确记录运行时工作区所在的 commit SHA，禁止"跑了但没记 SHA"。

### 2.3 `impl_sha` → `report_sha` 场景

执行方常在实现提交（`impl_sha`）后，再单独提交仅含 `.ai/tasks/<task_id>/round-XX/report.md` 的报告提交（`report_sha`）。此时：

- 云端 `CI` 必须对**最新** `pr_head_sha`（即 `report_sha` 及其后续纯文档提交）跑绿；
- `review.md` 须显式核对 `impl_sha..pr_head_sha` 之间**仅改动 `.ai/` 下的报告与计划文档**，代码、测试、依赖、工作流零变更，以此证明两侧对应同一代码快照；
- 一旦区间内出现任何非 `.ai/` 文件变更，必须为新 SHA 重跑本地隔离测试，不得沿用旧结果。

### 2.4 纯文档 round 口径

对不改动代码、测试、依赖、工作流的纯文档 round：

- 以 `plan.md` 指定的文档存在性、结构、脱敏校验命令替代本地 `pytest`，并在 `report.md` 中如实声明"本轮未执行本地 `pytest`"及理由，不得虚构测试记录；
- PR 创建后仍须以云端 `CI / test` 绿灯确认未破坏仓库基线，云端侧要求不因"纯文档"而免除。

## 3. 取证要求

### 3.1 独立核验原则

评审方必须基于原始运行记录独立核验（本地执行输出、`GitHub Actions` 的 run 与日志），**禁止只复述 `report.md` 的总结性文字**。执行方自述属待证事实，不属证据。

### 3.2 `review.md` 必填证据表

评审方须在 `review.md` 中填写下表（可直接复制）：

| 字段 | 本地隔离侧 | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `local_sha`（40 位） | `head_sha`（40 位） |
| 运行标识 | 执行命令 + 退出码 | `run_id` + 触发事件（`pull_request` / `push`） |
| 环境 | 冻结镜像名称与标签；`--network none`；只读挂载 `:ro`；无生产数据挂载 | runner 系统与 Python 版本 |
| 依赖版本 | 镜像内实测（如 `duckdb` / `pytest`） | `Show resolved versions` 步骤日志实测 |
| 各测试集计数 | `tests/test_rmb_fx_*.py`、`tests/` 的 passed / failed / skipped | 同左，取自 Actions 原始日志 |
| job 结论 | — | `test` job 结论与步骤通过比（如 `success (10/10)`） |

对账结论须逐项标注 `MATCH` / `MISMATCH`：

1. **SHA 一致性**
2. **依赖版本一致性**
3. **计数一致性**

### 3.3 已核实基线（范例，非虚构）

| 事实 | 取值 |
|---|---|
| `main` 首个含 CI 的提交 | `e35be4ebc477e662371cd9000be42166f31ca843` |
| `main` push 侧 CI | `run 49104445535`，`success`，`test` job 10/10 步骤成功 |
| PR 侧 CI（分支 head `33e505e`） | `run 49103771733`，`success`，10/10 步骤成功 |
| 云端依赖实测 | `duckdb 1.5.5`、`pytest 8.4.2` |
| 计数 | 本地隔离与云端均为 `196 passed`（`rmb_fx` 定向）、`221 passed`（`tests/` 全量） |

## 4. 计数对账规则

- 两侧的 `passed`、`failed`、`skipped`、`errors` 与退出码须逐项精确一致，且 `failed == 0`、`errors == 0`。
- **双向否决**：两侧具有同等否决权，不存在"以本地覆盖云端"或"以云端覆盖本地"的默认优先。任一侧计数不一致（即便两端退出码均为 `0`，例如一侧 `196 passed` 而另一侧 `195 passed`，或 `skipped` 数不等），**严禁判 `PASS`**。
- **冲突排查顺序**：
  1. 核对两侧是否为同一代码快照（SHA 一致性、区间内是否仅文档变更）；
  2. 核对云端 `Show resolved versions` 与冻结镜像的依赖、Python 版本是否漂移；
  3. 核对 `pytest` 收集范围与跳过条件差异。
- 属代码、依赖或镜像不一致的，判 `FAIL` 并修复；仅在证实为瞬态外部环境异常时，才按第 5 条受控重跑。

## 5. 失败、flaky、排队与超时处理矩阵

评审裁决枚举固定为 `PASS`、`FAIL`、`BLOCKED`。

| 场景 | 裁决 | 处置 |
|---|---|---|
| 本地绿 + 云端绿，三项对账 `MATCH` | `PASS` | 交负责人审阅合并（Agent 不合并 PR） |
| 本地绿 + 云端红（确定性失败） | `FAIL` | 禁止以本地绿豁免云端失败；定位依赖/环境/代码差异，修复后在新提交重跑双测 |
| 本地红 + 云端绿 | `FAIL` | 禁止以云端绿覆盖本地失败；说明与冻结候选镜像的不兼容或回退 |
| 云端红且确证外部基础设施异常（runner 失联、包源 5xx 等） | 允许受控重跑 | flaky 判定权归评审方 `agy`（存疑或需豁免时升级项目负责人）；执行方仅可提报日志证据 |
| 重跑上限 | — | **同一 `head_sha` 最多重跑 1 次**（同一 SHA 累计最多 2 次云端尝试），第 2 次仍红即停止重跑 |
| 第 2 次仍红 | `FAIL`（代码/测试原因）或 `BLOCKED`（持续平台故障） | 停止重试，升级负责人 |
| 云端 `queued` / `in_progress` / `waiting` | 不判 `PASS` 亦不判 `FAIL` | 进入有限等待，默认上限 **15 分钟**；超时判 `BLOCKED`，原因码 `CI_PENDING` |
| `timed_out`（当前 `head_sha`） | 非绿 | 按 flaky 上限复核最多 1 次；仍超时按根因判 `FAIL`（测试挂起/回退）或 `BLOCKED`（runner 故障） |
| `cancelled`（由新推送触发 `concurrency: cancel-in-progress`） | 非绿但可续 | 以最新 `head_sha` 的新 run 为准，不视为失败 |
| `action_required` | 非绿 | 视为待人工介入，判 `BLOCKED` |

## 6. 例外与降级流程（`CI_NOT_CONFIGURED`）

自 `main` 提交 `e35be4e` 合入 `.github/workflows/ci.yml` 起，本仓库**默认禁止**再使用 `CI_NOT_CONFIGURED` 豁免。仅当目标仓库基准分支确实不存在可用 CI 工作流时，方可进入降级通道，且须同时满足四道防线：

1. **显式特批**：由项目负责人在 `request.md` 或 `plan.md` 中书面批准；
2. **单轮时效**：仅对单个 `task_id + round` 生效，不得跨任务继承或设为永久豁免；
3. **如实标注**：`review.md` 须显式写明 `CI 状态: CI_NOT_CONFIGURED（负责人单轮特批）`，严禁宣称 Actions 通过；
4. **偿债跟踪**：`review.md` 遗留项须记录补齐 CI 的跟踪条目；连续两轮依赖降级时，须先完成 CI 补齐或由负责人书面拍板后方可继续。

## 7. 范围边界与已知操作约束

### 7.1 范围边界

本文件**只约束协作流程与评审裁决标准**：

- 不改 `.github/workflows/`、不改 `src/`、`tests/`、`requirements.txt`、`Dockerfile`、`docker-compose.yml`；
- 不引入新依赖或外部工具，不要求注册 self-hosted runner；
- 不赋予 Agent 自动合并 PR 的权限；评审与合并由项目负责人决定。

### 7.2 已知操作约束（四项，必须遵守）

1. **Workflows 权限**：推送涉及 `.github/workflows/` 的提交，需凭据具备 **Workflows** 权限，否则被拒（`refusing to allow a Personal Access Token to create or update workflow`）。遇此情形立即停机报 `BLOCKED`，不得绕道或换用其他凭据。
2. **draft PR 解除**：draft PR 不能合并（`405 Pull Request is still a draft`），且 REST `PATCH {"draft": false}` **无效**（`draft` 字段只读）；必须用 GraphQL `markPullRequestReadyForReview` 转为 ready 后再合并。
3. **合并策略**：合并须保留 **merge commit**，禁止 squash merge——重写提交哈希会使 `report.md` / `review.md` 引用的实现 SHA 与双绿对账链路失效。
4. **CI 触发路径**：推普通分支不触发 `CI`，必须通过面向 `main` 的 pull request 触发并取得云端实测 run。

## 8. 落点引用约定与回滚/撤销

### 8.1 引用约定

本文件为唯一权威来源（SSOT）。每轮 `plan.md` 的验收标准中须保留一行轻引用：

```
评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
```

`plan.md` 无须复述全文，避免多轮文案漂移。

### 8.2 已定稿的待决项（D-1 ~ D-4）

| 编号 | 事项 | 定稿取值 |
|---|---|---|
| D-1 | 门槛落点 | 全局文档 `.ai/policies/ci-gate.md`（SSOT）+ 每轮 `plan.md` 一行轻引用 |
| D-2 | 云端未跑完时 | 有限等待上限 15 分钟，超时判 `BLOCKED`（`CI_PENDING`）；不得提前 `PASS`，也不得误判 `FAIL` |
| D-3 | flaky 判定权与重跑 | 判定权归评审方 `agy`（存疑升级负责人）；同一 `head_sha` 最多重跑 1 次（累计 2 次） |
| D-4 | 历史 review 处理 | 仅对新启动 round 生效，不修改已闭环 round 的 `review.md` |

### 8.3 撤销与修订

1. **未合并**：关闭 PR 或在分支丢弃改动即可，`main` 不受影响。
2. **已合并需撤销**：通过新 PR 执行标准 `git revert -m 1 <merge_commit_sha>`，禁止 `git reset --hard` 或 force-push 改写 `main` 历史。
3. **条款演进**：开新任务 PR 更新本文件；若整体废止，将本文件顶部状态改为 `SUPERSEDED` 并指向新文档。
4. **紧急单轮止损**：撤销生效前，负责人可对特定任务书面签发单轮特批，覆写门禁但不破坏历史一致性。
5. **生效范围**：撤销或修订仅对之后新启动的 round 生效，不追溯修改历史已闭环任务的 `review.md`。
