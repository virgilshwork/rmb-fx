# Round-01 实施计划：将「双绿门槛」写入协作约定

## 1. 任务信息

- **任务 ID**：`20261213-rmb-fx-ci-gate-policy`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **输入 commit SHA**：`994ff89`（对应任务请求 `.ai/tasks/20261213-rmb-fx-ci-gate-policy/request.md`）
- **规划方**：`agy`
- **执行方（获批后）**：`Hermes`（仅文档落地）
- **任务分支**：`ai/ci-gate-policy-request`（PR 目标分支 `main`）
- **本计划要解决的评审门槛**：将「双绿门槛」固化为可执行的仓库级协作约定——只有当 **a) 本地隔离运行**（冻结镜像、`--network none`、只读挂载）与 **b) GitHub Actions 对同一代码候选 SHA 的运行** 双双为绿且关键计数一致时，评审才允许判 `PASS`。

### 已核实背景基线（仅引用既有事实，不编造新记录）

任务 `20261213-rmb-fx-minimal-ci` 已消除仓库的 `CI_NOT_CONFIGURED` 状态，以下已核实事实将作为新约定文档的基线锚点与取证范例：

- `main` 合并提交 `e35be4ebc477e662371cd9000be42166f31ca843`（短 SHA `e35be4e`）新增 `.github/workflows/ci.yml` 并在 `requirements.txt` 追加 `duckdb==1.5.5`。
- 工作流触发条件为 `pull_request`（→ `main`）与 `push`（`main`）；推送普通分支**不会**触发 `CI`，必须开启面向 `main` 的 PR。
- 最小权限模型：`permissions: { contents: read }`、`actions/checkout@v4` 显式 `submodules: false`、无 secrets、无写权限、无部署动作。
- 已核实双绿运行证据：
  - PR 侧 GitHub Actions `run 49103771733`（head `33e505e`）= `success`，`test` job `10/10` 步骤成功；
  - `main` push 侧 GitHub Actions `run 49104445535`（head `e35be4e`）= `success`；
  - 云端日志实测：`duckdb 1.5.5`、`pytest 8.4.2`、`196 passed`（`tests/test_rmb_fx_*.py`）、`221 passed`（`tests/`）；
  - 本地隔离（冻结镜像、`--network none`、只读挂载）同数：`196 / 221 passed`。

---

## 2. 目标

在 `.ai/` 协作体系中落地一份结构清晰、条款无歧义、可直接被 Agent 与调度器执行的「双绿评审门槛」约定文档，完整回应 `request.md` 第 2 节全部 8 个要点与第 3 节 4 项待决项：

### 2.1 对 `request.md` 第 2 节 8 个要点的逐条规划

1. **门槛定义（双绿与同 SHA 对账）**
   - **双绿定义**：评审判 `PASS` 必须同时满足：
     - **本地侧为绿**：在冻结镜像、`--network none`、源码只读挂载（`:ro`）、不挂载生产目录的隔离环境中，必跑测试集全部退出码为 `0`（`failed == 0`、`errors == 0`）；
     - **云端侧为绿**：GitHub Actions `CI` 工作流在面向 `main` 的 PR 上完成执行，`status == completed`、`conclusion == success`，且 `test` job 全部步骤成功。
   - **同 SHA 对账表述**：
     - 两侧必须对账到同一**代码候选 SHA（`candidate_sha`）**，在 `review.md` 中须写出完整 40 位 SHA（正文引用可使用 7 位短 SHA，但表头元数据须保留完整 SHA）。
     - **标准口径**：`local_sha == ci_head_sha == pr_head_sha`。
     - **报告单独提交场景（`impl_sha` → `report_sha`）**：若执行方在 `impl_sha` 完成本地隔离测验后，另行提交仅包含 `.ai/tasks/<task_id>/round-XX/report.md` 的 `report_sha` 并推送至 PR，则云端 Actions 必须对最新 `pr_head_sha`（即 `report_sha`）跑绿，且 `review.md` 必须显式核对并写明 `impl_sha..pr_head_sha` 之间仅改动 `.ai/` 报告文档、代码与依赖树零变更，从而证明两侧对应同一代码快照；凡改动任何非 `.ai/` 文件，均须以新 SHA 重跑本地隔离测试。
   - **纯文档 round 口径**：对不改动任何代码、测试、依赖或工作流的纯文档 round（如本轮），须在 `plan.md` 明确文档校验命令替代本地 `pytest`；PR 创建后仍以云端 `CI / test` 绿灯确认未破坏基线，不伪造未执行的本地 `pytest` 记录。

2. **取证要求（`review.md` 结构化证据规范）**
   - 评审方（`agy`）必须基于原始运行记录独立核验，**禁止**只复述 `report.md` 中的总结性文字。
   - `review.md` 必须包含固定的「双绿对账证据表」，至少列出以下字段：
     - **本地隔离侧**：冻结镜像名称与标签、隔离参数（`--network none`、`:ro` 只读挂载、无生产数据挂载）、`local_sha`、执行命令、退出码、各测试集 `passed / failed / skipped` 计数；
     - **云端 Actions 侧**：Workflow 名称（`CI`）、`run_id`、触发事件（`pull_request` / `push`）、`head_sha`、`status`、`conclusion`、`job` 名称与步骤通过比（如 `test: success (10/10)`）、从 Actions 原始日志提取的依赖版本（如 `duckdb`、`pytest`）与各测试集 `passed / failed / skipped` 计数；
     - **对账结论**：`SHA 一致性`、`依赖版本一致性`、`计数一致性`三项逐一标注 `MATCH` / `MISMATCH`。

3. **计数对账（一致性判定与冲突处理）**
   - 必跑测试集（当前为 `tests/test_rmb_fx_*.py` 与 `tests/`）在本地与云端两侧的 `passed`、`failed`、`skipped`、`errors` 与退出码必须逐项精确一致，且 `failed == 0`、`errors == 0`。
   - **冲突判定（双向否决原则）**：两侧具有同等否决权，**不存在“以本地覆盖云端”或“以云端覆盖本地”的默认优先豁免**。只要两侧任一计数不一致（即便两端退出码均为 `0`，例如一侧 `196 passed` 而另一侧 `195 passed` 或 `skipped` 数不等），**严禁判 `PASS`**。
   - **排查与重跑顺序**：先核对 SHA 是否为同一代码快照 → 再核对云端 `Show resolved versions` 日志与冻结镜像的依赖/Python 版本是否漂移 → 再核对 `pytest` 收集范围与跳过条件。属代码、依赖或镜像不一致的判 `FAIL` 并修复；仅在证实为瞬态外部环境异常时才可按第 4 条受控重跑。

4. **失败处理（异常分支矩阵与状态取值）**
   - 约定统一评审裁决枚举：`PASS`、`FAIL`、`BLOCKED`，并按场景明确分支路径：
     - **本地绿 + 云端红（确定性失败）**：判 `FAIL`；禁止以本地绿豁免云端失败，须定位依赖、环境或代码差异并修复后在新提交重跑双测。
     - **本地红 + 云端绿**：判 `FAIL`；禁止以云端绿覆盖本地失败（说明与冻结生产候选镜像存在不兼容或回退）。
     - **云端红但疑似 flaky**：仅限日志明确显示失败发生在外部基础设施/网络阶段（如 runner 失联、PyPI 拉包 5xx）或经核实为非确定性抖动。由评审方 `agy`（存疑升级项目负责人）认定后，允许对同一 `head_sha` **最多重跑 1 次**（同一 SHA 累计最多 2 次云端尝试，对齐既有“连续两轮同一测试失败就停”的止损原则）。第 2 次仍红即停止重跑：代码/测试原因判 `FAIL`，持续外部平台故障判 `BLOCKED` 并升级负责人。
     - **云端排队或运行未完成（`queued` / `in_progress` / `waiting`）**：禁止提前判 `PASS`，亦禁止误判 `FAIL`。默认进入有限等待窗口（建议上限 15 分钟）；若窗口内仍未完成，判 `BLOCKED`（原因码 `CI_PENDING`），交回调度器/负责人待 run 终态后重新评审。
     - **云端超时或取消（`timed_out` / `cancelled` / `action_required`）**：均视为非绿，禁止判 `PASS`。若 `cancelled` 系新推送触发 `concurrency: cancel-in-progress` 造成，应改以最新 `head_sha` 的新 run 为准；若为当前 `head_sha` 的 `timed_out`，按 flaky 上限最多复核重跑 1 次，仍超时则按根因判 `FAIL`（测试挂起/回退）或 `BLOCKED`（runner 故障）。

5. **例外与降级（`CI_NOT_CONFIGURED` 与防永久例外）**
   - 仅当目标仓库基准分支确实不存在可用 CI 工作流时，才允许进入 `CI_NOT_CONFIGURED` 降级通道；自 `main` 提交 `e35be4e` 合入 `.github/workflows/ci.yml` 起，本仓库**默认禁止**再使用 `CI_NOT_CONFIGURED` 豁免。
   - 启用降级必须同时满足四项硬约束，防止“永久例外”：
     1. **显式特批**：须由项目负责人在 `request.md` 或 `plan.md` 中书面批准；
     2. **单轮时效**：特批仅对单个 `task_id + round` 生效，不得跨任务继承或设为永久豁免；
     3. **如实标注**：`review.md` 必须显式标注 `CI 状态: CI_NOT_CONFIGURED（负责人单轮特批）`，严禁宣称 Actions 通过；
     4. **偿债跟踪**：必须在 `review.md` 遗留项记录补齐 CI 的跟踪条目；若连续两轮依赖降级，须先完成 CI 补齐或由负责人书面拍板后方可继续。

6. **范围边界（与已知工程约束）**
   - 本条款**仅约束协作流程与评审裁决标准**，不改 `.github/workflows/`、不改 `src/`、`tests/`、`requirements.txt`、不引入新依赖、不要求注册 self-hosted runner（延续 GitHub-hosted `ubuntu-latest` 与本地隔离容器双轨），也不赋予 Agent 自动合并 PR 权限。
   - 将仓库已验证的 4 条操作约束写入约定文档的「操作与合入约束」章节，避免后续计划出现不可执行步骤：
     1. **Workflow 权限约束**：推送修改 `.github/workflows/` 的提交需 PAT 具备 **Workflows** 权限（否则触发 `refusing to allow a Personal Access Token to create or update workflow`）；本轮不触碰工作流文件，未来若特批修改须提前核验权限，遇 403 立即停机报 `BLOCKED`。
     2. **Draft PR 解除约束**：draft PR 不能合并（`405 Pull Request is still a draft`），且 REST `PATCH {"draft": false}` 无效（`draft` 字段只读）；必须使用 GraphQL `markPullRequestReadyForReview` 转为 ready 后再合并。
     3. **合并策略约束**：合并 PR 必须保留 **merge commit**，禁止 squash merge，以免重写提交哈希导致 `report.md` / `review.md` 中引用的实现 commit SHA 与双绿对账链路失效。
     4. **CI 触发路径约束**：推普通分支不触发 `CI`，必须通过面向 `main` 的 PR 触发并获取云端实测 run。

7. **文档落点、被读取方与取舍理由**
   - **选定落点**：新建全局权威约定文档 **`.ai/policies/ci-gate.md`**，同时规定后续每轮 `plan.md` 在验收标准中保留一行显式引用（如“遵循 `.ai/policies/ci-gate.md` 双绿评审门槛”）。
   - **取舍理由**：
     - 仅靠每轮在 `plan.md` 全文复述，会导致多轮文案漂移、条款细节漏写，且修订或撤销时难以统一口径；
     - 仅写全局文档而不在 `plan.md` 显式引用，在调度器尚未自动注入 `.ai/policies/` 之前存在被漏读的风险；
     - 采用「全局权威文档 `.ai/policies/ci-gate.md`（SSOT）+ 每轮 `plan.md` 轻引用」组合，既保证规则唯一来源、便于版本管理与一键回滚，又确保每轮规划与评审必达。
   - **明确被读取方**：
     - `agy`：规划阶段在 `plan.md` 引用门槛；评审阶段按条款取证、对账并产出 `review.md` 裁决；
     - `Hermes`：实现阶段按取证要求在 `report.md` 输出本地隔离证据与对账 SHA，并按触发约束经 PR 获取云端 CI；
     - 调度器与项目负责人：在任务分发、检查 PR 状态（含 ready-for-review 与 merge commit 约束）及最终合入前核验门禁状态。

8. **回滚/撤销方式**
   - 详见第 8 节：通过标准 `git revert`（保留历史与审计链）或独立撤销 PR 撤回/标记弃用 `.ai/policies/ci-gate.md`，仅影响后续新 round，不篡改已闭环历史任务文档；紧急情况下可由项目负责人按第 5 条单轮特批机制即时止损。

---

## 3. 范围（允许新增/修改的文件路径）

本轮严格限定为 `.ai/` 目录下的纯文档变更：

| 阶段 | 责任方 | 允许路径 | 操作类型 |
|---|---|---|---|
| 规划阶段 | `agy` | `.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/plan.md` | 新增（本文件；后续实现阶段只读） |
| 实现阶段（获批后） | `Hermes` | `.ai/policies/ci-gate.md` | 新增（全局双绿门槛协作约定） |
| 实现阶段（获批后） | `Hermes` | `.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/report.md` | 新增（本轮执行报告） |
| 评审阶段（后续） | `agy` | `.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/review.md` | 新增（本轮评审结论） |

除上表所列路径外，**禁止**新增、修改或删除任何其他文件。

---

## 4. 非目标

- **不修改任何代码与测试**：严禁触碰 `src/`、`tests/`。
- **不修改工作流与依赖**：严禁触碰 `.github/workflows/`、`requirements.txt`、`Dockerfile`、`docker-compose.yml`、`pytest.ini`、`.gitignore`、`.gitmodules`（同时规避 PAT 缺少 Workflows 权限导致推送被拒的风险）。
- **不引入新依赖或外部工具**：不引入新的 Python 包、lint 工具或 self-hosted runner。
- **不篡改输入与历史文档**：严禁修改 `.ai/tasks/20261213-rmb-fx-ci-gate-policy/request.md`、本 `plan.md`，以及历史已闭环任务的 `.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/review.md`（见第 9 节默认值）。
- **不越权操作流程**：不自行开启 `round-02`，不合并 PR，不执行 `git push --force` 或改写历史；评审与合并均由项目负责人决定。
- **严格脱敏**：任何产出文档不得包含私网 IP、私有绝对路径、个人邮箱、Token/凭据或生产数据。

---

## 5. 实施步骤（`P1..P4`，供获批后 `Hermes` 执行）

### P1：核对输入基线与路径约束
- 核对输入文件 `.ai/tasks/20261213-rmb-fx-ci-gate-policy/request.md` 与本 `plan.md` 存在且未修改，确认 `.ai/policies/ci-gate.md` 尚未存在，确认当前工作区起点干净。
- **可验证标志**：在 `report.md` 中记录输入 plan commit SHA、工作区起点状态及计划文件哈希/行数。

### P2：编写全局协作约定 `.ai/policies/ci-gate.md`
- 创建 `.ai/policies/ci-gate.md`（UTF-8 编码、LF 换行），包含以下必备章节并逐条落实本计划第 2.1 节与第 9 节定稿口径：
  1. 文档元数据（版本号、生效状态、适用仓库、生效方式、被读取方：`agy` / `Hermes` / 调度器与负责人）
  2. 门槛定义（双绿条件、同 SHA 对账规范、含 `impl_sha` → `report_sha` 场景与纯文档 round 口径）
  3. 取证要求（独立核验原则、`review.md` 必填双绿对账证据表模板、引用已核实基线 `e35be4e` / `run 49103771733` / `run 49104445535` / `duckdb 1.5.5` / `196 & 221 passed` 作为范例）
  4. 计数对账规则（全指标一致要求、双向否决权、冲突排查顺序）
  5. 失败、flaky、排队与超时处理矩阵（明确 `PASS` / `FAIL` / `BLOCKED` 取值、flaky 判定权归属、单 SHA 最多重跑 1 次上限、15 分钟排队等待与 `CI_PENDING` 处理）
  6. 例外与降级流程（`CI_NOT_CONFIGURED` 四道防线与防永久例外机制）
  7. 范围边界与已知操作约束（仅管评审裁决、不改 CI/代码/测试/依赖/runner；显式写入 Workflows PAT 权限、draft PR 须 GraphQL `markPullRequestReadyForReview`、merge commit 禁 squash、必须经 PR 触发 CI 四项约束）
  8. 落点引用约定与回滚/撤销流程（每轮 `plan.md` 一行引用模板、标准 `git revert` / 弃用 PR 撤销路径与不追溯历史规则）
- **可验证标志**：`.ai/policies/ci-gate.md` 存在且通过第 7 节结构与脱敏校验脚本，全部 8 个核心条款无缺漏、无占位符、无编造的运行记录。

### P3：执行文档存在性、结构与合规校验
- 运行第 7 节列出的全部离线文档校验命令，确认：
  - 必填文件存在且为 UTF-8/LF；
  - `.ai/policies/ci-gate.md` 包含所有必备章节标题、状态取值与已核实基线引用；
  - 敏感信息扫描（私网 IP、私有绝对路径、个人邮箱、凭据关键字）零命中；
  - 改动范围仅限允许路径，`plan.md` 与历史 `review.md` 零改动。
- **可验证标志**：全部校验命令退出码为 `0`，原始输出可直接贴入 `report.md`。

### P4：撰写执行报告 `.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/report.md`
- 按仓库既有格式编写 `report.md`，必须包含：
  - 任务 ID、轮次、输入 plan commit SHA、产出实现 commit SHA；
  - 实际改动文件清单与路径越界自检结论；
  - 第 7 节校验命令与完整原始输出；
  - 明确说明「本轮为纯文档变更，未执行本地 `pytest`」及其理由（不虚构测试记录）；
  - 明确列出本轮采用的默认值（对照第 9 节）及遗留问题/阻塞项（无则写“无”）。
- **可验证标志**：`report.md` 存在、通过第 7 节脱敏校验，且无越界文件改动。

---

## 6. 验收标准（逐条可判定）

| 编号 | 验收项 | 判定条件（PASS 要求） |
|---|---|---|
| AC-1 | 改动路径零越界 | 实现提交仅新增 `.ai/policies/ci-gate.md` 与 `.ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/report.md`；未修改 `src/`、`tests/`、`.github/workflows/`、`requirements.txt`、`request.md`、`plan.md` 及历史 `review.md`。 |
| AC-2 | 8 项核心要点全覆盖 | `.ai/policies/ci-gate.md` 逐条、无歧义地覆盖 `request.md` 第 2 节全部 8 个要点（门槛定义、取证要求、计数对账、失败处理、例外降级、范围边界、落点与读取方、回滚撤销），并附可直接复制使用的 `review.md` 双绿证据表模板。 |
| AC-3 | 4 项待决项定稿落地 | `.ai/policies/ci-gate.md` 与 `report.md` 明确体现第 9 节 4 项待决项的最终取值（采用建议默认值或负责人批复变更值），不存在“待定/TBD/TODO”占位符。 |
| AC-4 | 事实准确且零编造 | 文中引用的历史事实与 `request.md` 一致（`e35be4e`、PR `run 49103771733`/`33e505e`、`main` `run 49104445535`/`e35be4e`、云端 `duckdb 1.5.5` + `pytest 8.4.2` + `196 / 221 passed`、本地隔离 `196 / 221 passed`），无编造的新运行记录。 |
| AC-5 | 4 项已知坑写入约束 | `.ai/policies/ci-gate.md` 显式写明：workflow 推送需 Workflows PAT 权限；draft PR 不可合并且 REST 改 draft 无效须用 GraphQL `markPullRequestReadyForReview`；合并保留 merge commit 禁 squash；普通分支不触发 CI 须经 PR。 |
| AC-6 | 离线文档校验全绿 | 第 7 节全部存在性、结构完整性、编码与脱敏校验命令退出码均为 `0`，原始输出如实附于 `report.md`；明确声明本轮不跑本地 `pytest`。 |
| AC-7 | PR 云端基线确认与脱敏合规 | 文档无私网 IP、私有绝对路径、个人邮箱或凭据；面向 `main` 开启 PR 后，自动触发的 `CI / test` 在最终 PR `head_sha` 上结论为 `success`（确认本纯文档 PR 未破坏仓库基线）。 |

---

## 7. 测试命令

### 7.1 本轮是否需要跑 `pytest`

**明确结论：本轮实现阶段不需要在本地运行 `pytest`。**

- **理由**：本轮为纯协作文档任务，严格禁止改动 `src/`、`tests/`、`requirements.txt` 与 `.github/workflows/`；执行本地 `pytest` 不能校验 Markdown 政策条款的完整性与合规性。本轮在实现阶段仅运行下述**文档存在性、结构完整性、编码与脱敏校验命令**。
- **云端基线说明**：由于 `.github/workflows/ci.yml` 监听所有面向 `main` 的 `pull_request`，本任务提交并开 PR 后云端 `CI / test` 会自动运行，评审时直接核验该次 PR `head_sha` 的 `CI / test` 为绿即可（不伪造未执行的本地 `pytest`）。

### 7.2 文档存在性与结构/脱敏校验命令（供获批后 `Hermes` 执行）

在隔离工作区根目录执行以下离线校验（不依赖网络与外部第三方工具）：

```bash
# 1. 文件存在性、非空与 UTF-8 / LF 换行校验
python3 - <<'PY'
from pathlib import Path

required = [
    Path(".ai/tasks/20261213-rmb-fx-ci-gate-policy/request.md"),
    Path(".ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/plan.md"),
    Path(".ai/policies/ci-gate.md"),
    Path(".ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/report.md"),
]
for p in required:
    assert p.is_file(), f"MISSING: {p}"
    raw = p.read_bytes()
    assert len(raw) > 0, f"EMPTY: {p}"
    assert b"\r\n" not in raw, f"CRLF_FOUND: {p}"
    raw.decode("utf-8")
    print(f"OK file={p} bytes={len(raw)}")
PY

# 2. .ai/policies/ci-gate.md 必填条款、状态取值、已核实事实与已知坑结构校验
python3 - <<'PY'
from pathlib import Path

policy = Path(".ai/policies/ci-gate.md").read_text(encoding="utf-8")
must_contain = [
    "--network none",
    "只读挂载",
    "GitHub Actions",
    "PASS",
    "FAIL",
    "BLOCKED",
    "CI_NOT_CONFIGURED",
    "flaky",
    "run_id",
    "head_sha",
    "e35be4e",
    "49104445535",
    "1.5.5",
    "196",
    "221",
    "Workflows",
    "markPullRequestReadyForReview",
    "merge commit",
    "agy",
    "Hermes",
]
missing = [k for k in must_contain if k not in policy]
assert not missing, f"MISSING_KEYWORDS: {missing}"
for bad in ("TBD", "TODO", "FIXME"):
    assert bad not in policy, f"PLACEHOLDER_FOUND: {bad}"
print(f"STRUCTURE_OK chars={len(policy)} checked={len(must_contain)}")
PY

# 3. 脱敏与敏感信息扫描（私网 IP、私有绝对路径、个人邮箱、凭据特征）
python3 - <<'PY'
import ipaddress
import re
from pathlib import Path

targets = [
    Path(".ai/policies/ci-gate.md"),
    Path(".ai/tasks/20261213-rmb-fx-ci-gate-policy/round-01/report.md"),
]
ipv4_re = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
abs_prefixes = tuple("/" + seg + "/" for seg in ("home", "Users", "root", "mnt", "volume1"))
token_prefixes = ("gh" + "p_", "github_" + "pat_", "s" + "k-", "AK" + "IA")

hits = []
for p in targets:
    text = p.read_text(encoding="utf-8")
    for m in ipv4_re.findall(text):
        try:
            ip = ipaddress.ip_address(m)
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                hits.append((str(p), "PRIVATE_IP", m))
        except ValueError:
            pass
    for m in email_re.findall(text):
        hits.append((str(p), "EMAIL", m))
    for prefix in abs_prefixes:
        if prefix in text:
            hits.append((str(p), "ABS_PATH", prefix))
    for prefix in token_prefixes:
        if prefix in text:
            hits.append((str(p), "SECRET", prefix))

assert not hits, f"SENSITIVE_HITS: {hits}"
print("SANITIZE_OK hits=0")
PY
```

---

## 8. 回滚方式

本轮仅涉及 `.ai/` 下的 Markdown 协作约定文档，无运行时代码、依赖或 CI 工作流变更，回滚零副作用：

1. **尚未合并 PR 时**：直接关闭 PR 或在分支上丢弃未合入文档改动，无需影响 `main`。
2. **已合并至 `main` 后需要撤销条款**：
   - **标准撤销（首选）**：通过新 PR 对合并提交执行标准 `git revert -m 1 <merge_commit_sha>`（严禁 `git reset --hard` 或 force-push 改写 `main` 历史），保留完整审计轨迹；
   - **替代/演进修订**：若非彻底废止而是条款调整，开新任务 PR 更新 `.ai/policies/ci-gate.md`（或将其顶部状态改为 `SUPERSEDED` 并指向新约定文档）。
3. **紧急单轮止损**：在撤销 PR 合并前，项目负责人可针对特定任务在 `request.md` / `plan.md` 中书面签发单轮特批，即时覆写门禁而不破坏历史一致性。
4. **回滚生效范围**：撤销或修订仅对后续新启动的 round 生效，不追溯修改历史已闭环任务的 `review.md`。

---

## 9. 待决项与建议默认值

逐条回应 `request.md` 第 3 节全部 4 个待决项；如项目负责人在批准本计划时未提出异议，后续 `Hermes` 按下表「建议默认值」直接写入 `.ai/policies/ci-gate.md`：

| 编号 | 待决项（来自 `request.md` 第 3 节） | 建议默认值 | 备选方案与取舍理由 |
|---|---|---|---|
| D-1 | 门槛是写死一份全局文档，还是每轮由 `agy` 在 `plan.md` 验收标准中显式复述？ | **全局文档为主 + `plan.md` 一行轻引用**：将完整条款写入 `.ai/policies/ci-gate.md`（单一权威来源），每轮 `plan.md` 验收标准中加一行引用该文件。 | 纯全局文档在调度器未自动注入前易漏读；每轮全文复述易漂移且撤销成本高。混合方案兼顾 SSOT 与零漏读。 |
| D-2 | 云端未跑完（`in_progress` / `queued`）时，评审应等还是判 `BLOCKED`？ | **有限等待（默认上限 15 分钟）→ 超时判 `BLOCKED`（原因码 `CI_PENDING`）**；禁止提前判 `PASS`，亦禁止误判 `FAIL`。 | 无上限干等会阻塞调度器，立即判 `BLOCKED` 则在正常 1–2 分钟跑测期间产生无意义重试；15 分钟阈值贴合当前约 1 分钟级 CI 耗时并留出排队余量。 |
| D-3 | flaky 的判定权归谁、允许重跑几次？（对齐“连续两轮同一测试失败就停”） | **判定权归评审方 `agy`（存疑或需豁免时升级项目负责人）**，执行方仅可提报日志证据；**同一 `head_sha` 最多受控重跑 1 次**（累计最多 2 次云端尝试），第 2 次仍红即停止重跑并判 `FAIL` 或升级 `BLOCKED`。 | 防止执行方将真实回归误判为 flaky 而绕过门禁；最多 2 次尝试与现有协议“连续两轮同一测试失败就停”保持严格一致。 |
| D-4 | 是否需要同步更新已有的 `review.md`（`20261213-rmb-fx-mom-boundaries`）以符合新门槛，还是只对新 round 生效？ | **仅对新启动的 round 生效，不修改历史已闭环的 `review.md`**。 | `20261213-rmb-fx-mom-boundaries/round-01/review.md` 产出时仓库真实处于 `CI_NOT_CONFIGURED` 且已如实披露；历史评审记录应保持不可篡改，避免破坏审计真实性。 |
