# 任务请求（规划输入）：把「双绿」写入评审 PASS 门槛

- **任务 ID**：`20261213-rmb-fx-ci-gate-policy`（建议，可改）
- **请求方**：项目负责人
- **受理方**：`agy`（规划起草）→ 后续 `Hermes`（实现，仅文档）
- **状态**：待规划。本文件是输入，不是计划；`plan.md` 由 agy 写。
- **仓库**：`virgilshwork/rmb-fx`

## 1. 背景（已核实的事实，可直接引用）

仓库此前长期处于 `CI_NOT_CONFIGURED`（无 `.github/workflows`），所有"通过"只能靠本地隔离跑测。任务 `20261213-rmb-fx-minimal-ci` 已消除该状态：

- 合并提交 `e35be4ebc477e662371cd9000be42166f31ca843`（PR 合并入 `main`），新增 `.github/workflows/ci.yml`，`requirements.txt` 追加 `duckdb==1.5.5`
- 工作流触发：`pull_request`（→ `main`）与 `push`（`main`）；推普通分支**不**触发，必须经 PR
- 权限：`contents: read`；`checkout` 显式 `submodules: false`；无 secrets、无写权限、无部署动作
- 实测证据：
  - PR 侧 `run 49103771733`（head `33e505e`）= `success`，`test` job 10/10 步骤成功
  - `main` push 侧 `run 49104445535`（head `e35be4e`）= `success`
  - 云端日志实测：`duckdb 1.5.5`、`pytest 8.4.2`、`196 passed`、`221 passed`
  - 本地隔离（冻结镜像、`--network none`、只读挂载）同数：`196 / 221 passed`
- 已完成任务的产物形态可参考：`.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/{plan.md,report.md}`、`.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/{plan.md,report.md,review.md}`

## 2. 要起草的东西

在协作约定层面新增一条**评审 PASS 硬门槛**，大意是：一个 round 只有在「本地隔离结果」与「云端 Actions 同一代码候选 SHA 的结果」双双为绿时才允许判 `PASS`。

请 agy 起草成可执行的条款，至少覆盖：

1. **门槛定义**：什么算"双绿"；两侧必须对账到同一个 SHA 的表述方式
2. **取证要求**：`review.md` 里怎么写证据（run id、head SHA、job 结论、关键计数），避免只复述报告
3. **计数对账**：两侧通过数必须一致；不一致时如何判定（哪一侧优先、是否需要重跑）
4. **失败处理**：本地绿/云端红、云端红但属 flaky、云端排队未完成、超时的分支路径与状态取值
5. **例外**：仓库无 workflow（`CI_NOT_CONFIGURED`）时的降级流程；如何避免"永久例外"
6. **范围边界**：明确本条款只管评审裁决，不改工作流、不改测试、不引入新依赖、不要求 self-hosted runner
7. **落点**：这条应写进哪个文件才最可能被两个 Agent 和调度器读到（现有 `.ai/` 下只有 `tasks/`，是否需要新增一份约定文档，还是嵌进每轮 `plan.md` 的验收标准里由 agy 每次复述）
8. **回滚/撤销**：条款本身出问题时怎么撤回

## 3. 需要 agy 决策的点（本请求不预设答案）

- 门槛是写死一份全局文档，还是每轮由 agy 在 `plan.md` 验收标准中显式复述
- 云端未跑完（`in_progress`/`queued`）时，评审应等还是判 `BLOCKED`
- flaky 的判定权归谁、允许重跑几次（现有协议已有"连续两轮同一测试失败就停"）
- 是否需要同步更新已有的 `review.md`（`20261213-rmb-fx-mom-boundaries`）以符合新门槛，还是只对新 round 生效

## 4. 约束

- 本轮仅改文档：允许路径为 `.ai/` 下的约定/计划文件
- 不得修改 `.github/workflows/`、`src/`、`tests/`、`requirements.txt`、`plan.md`
- 不开新一轮、不合并 PR；评审与合并由负责人决定
- 文档内不写私网地址、私有路径、个人邮箱、凭据

## 5. 验收标准（供 agy 写进 `plan.md`）

- `plan.md` 必备段落：目标、范围、非目标、实施步骤、验收标准、测试命令、回滚
- 计划须明确"本轮不跑测试"或"本轮只跑文档 lint/存在性校验"，并给出对应命令
- 计划须逐条回应第 2 节的 8 个要点与第 3 节的待决项（可给出建议默认值）
- 计划须说明产出文件路径与其被读取方

## 6. 已知的坑（供 agy 参考，避免计划里提出不可执行的步骤）

- 工作流文件推送需要 PAT 具备 **Workflows** 权限，否则 `refusing to allow a Personal Access Token to create or update workflow`
- draft PR 不能合并（`405 Pull Request is still a draft`）；REST `PATCH {"draft": false}` **无效**（`draft` 只读），须 GraphQL `markPullRequestReadyForReview`
- 合并方式应保持 merge commit：squash 会使报告里引用的实现 commit SHA 失效
- 推普通分支不触发 `CI`；要拿云端结果必须开 PR

## 7. 交付路径

- agy 产出：`.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/plan.md`
- 后续 Hermes 产出（获批后）：同目录 `report.md`，以及按计划落地的约定文档
