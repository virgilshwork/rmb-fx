# Round-01 执行报告：补齐 `duckdb` 依赖并建立最小 GitHub Actions CI

- **任务 ID**：`20261213-rmb-fx-minimal-ci`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`ci/rmb-fx-minimal-pytest`（目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **输入 plan commit SHA**：`6310a14d04f2041e051dc2bebf0ca99f123d4d65`（父提交 `4abbd2e3c6467d641ee4742f62d9f0eee2cd8182`）
- **产出实现 commit SHA**：`2bfed284333cf87a1366a76af9fad968d014715d`
- **本轮状态**：完成（推送已解锁；云端 `CI / test` 实测通过，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 输入 commit 类型 | `commit`，存在 |
| 主题 | `docs(ai): add round-01 plan for 20261213-rmb-fx-minimal-ci` |
| 父提交 | `4abbd2e3c6467d641ee4742f62d9f0eee2cd8182`（与 `base_sha` 一致） |
| 计划文件 | `.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/plan.md`（131 行） |
| 工作区起点 | 干净 |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |

## 2. 改动范围

```
.github/workflows/ci.yml | 49 ++++++++++++++++++++++++++++++++++++++++++++++++
requirements.txt         |  1 +
2 files changed, 50 insertions(+)
```

- `requirements.txt`：末尾追加 `duckdb==1.5.5`，原 3 行未改，UTF-8 / LF
- `.github/workflows/ci.yml`：新增
- `.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/report.md`：本报告

零越界：未改动 `src/`、`tests/`、`Dockerfile`、`docker-compose.yml`、`pytest.ini`、`.gitignore`、`.gitmodules` 与 `plan.md`。

## 3. 实现要点

`requirements.txt`（4 行）：

```text
fastmcp==3.4.4
httpx>=0.27,<1.0
pytest>=8.0,<9.0
duckdb==1.5.5
```

`.github/workflows/ci.yml`：

- `name: CI`；触发 `pull_request` 与 `push`，均限 `branches: [main]`
- `permissions: { contents: read }`（唯一权限）
- `concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }`
- 单作业 `test`，`runs-on: ubuntu-latest`
- 步骤：`actions/checkout@v4`（`submodules: false`）→ `actions/setup-python@v5`（`3.12` + `cache: pip`）→ `pip install -r requirements.txt` → 打印 `duckdb` / `pytest` 版本 → `pytest tests/test_rmb_fx_*.py` → `pytest tests/`，后两步带 `PYTHONPATH=.`、`PYTHONDONTWRITEBYTECODE=1`
- 无 secrets、无写权限、无生产路径、无 Docker 构建、无部署动作、无 self-hosted runner

## 4. 本地隔离验证

### 4.1 依赖版本与工作流校验

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c "<版本+YAML 断言>"
```

原始输出：

```
duckdb= 1.5.5
requirements= ['fastmcp==3.4.4', 'httpx>=0.27,<1.0', 'pytest>=8.0,<9.0', 'duckdb==1.5.5']
yaml_ok jobs= ['test'] | 禁用项命中= 无
```

断言覆盖：`duckdb.__version__` 与 `requirements.txt` 末行精确一致；`permissions == {'contents': 'read'}`；`jobs` 仅 `test` 且 `runs-on == ubuntu-latest`；触发键仅 `pull_request` / `push` 且均为 `[main]`；`submodules: false` 存在；禁用项（secrets 引用、write 权限、镜像构建、生产目录前缀、数据目录、self-hosted）命中数为 0。

### 4.2 离线回归

| 范围 | 结果 | 耗时 | exit |
|---|---|---|---|
| `tests/test_rmb_fx_*.py` | **196 passed** | 46.87s | 0 |
| `tests/` | **221 passed** | 47.21s | 0 |

```
196 passed in 46.87s   exit=0
221 passed in 47.21s   exit=0
```

0 failed / 0 skipped，与计划期望一致。

## 5. 未运行项及原因

- **GitHub-hosted Actions 未实测**：本地 `--network none` 无法模拟 runner 的联网 `pip install`，且本轮推送被拒（见第 7 节），PR 未创建，因此 `CI / test` 尚无云端结果。**评审阶段必须在 PR 上核验该次 Actions 真实结论后才能判 `PASS`**，不得以本地结果代替。
- Docker 构建、部署、生产数据访问：本轮非目标，未执行。

## 6. 合规

- 提交身份 `hermes <hermes@local>`。
- 本报告与改动不含私网 IP、私有路径、个人邮箱、凭据或生产数据。
- 未修改 `plan.md`、未开启 `round-02`、未合并 PR、未改写历史、未修改凭据。

## 7. 推送与云端 CI 结果

首次推送被 GitHub 拒绝（凭据缺 workflow 权限）：

```
 ! [remote rejected] ci/rmb-fx-minimal-pytest -> ci/rmb-fx-minimal-pytest
   (refusing to allow a Personal Access Token to create or update workflow
    `.github/workflows/ci.yml` without `workflow` scope)
```

负责人为该 token 追加 **Workflows** 权限后重推成功，远端与本地一致。为取得云端实测证据，已开 draft PR（`ci/rmb-fx-minimal-pytest` → `main`），**未合并**。

GitHub Actions 实测（event=`pull_request`）：

```
run 49103350900   CI   status=completed   conclusion=success
  job=test  completed  success
    Checkout / Set up Python / Install dependencies / Show resolved versions
    / Run rmb_fx tests / Run full test suite  —— 全部 success
```

**双对账成立**：本地隔离 `196 / 221 passed`，云端 `CI / test` 绿色通过。

云端日志实测（`actions/runs/<id>/logs` 解包，runner 内真实输出）：

```
duckdb 1.5.5 pytest 8.4.2
196 passed   （Run rmb_fx tests）
221 passed   （Run full test suite）
```

即云端安装到的 `duckdb` 版本与 `requirements.txt` 声明一致（1.5.5），且通过数与本地隔离结果逐字相同（196 / 221）。

说明：本报告提交后分支头部会变更，PR 会触发新的 run；**评审以 PR 最新 head 的 `CI / test` 结论为准**。

## 8. 遗留问题与阻塞项

无（原 workflow 权限阻塞已解除）。
