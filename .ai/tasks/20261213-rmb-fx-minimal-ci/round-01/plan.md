# Round-01 实施计划：补齐 `duckdb` 依赖并建立最小 GitHub Actions CI

- **任务 ID**：`20261213-rmb-fx-minimal-ci`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支**：`main`
- **输入 commit SHA (`base_sha`)**：`4abbd2e3c6467d641ee4742f62d9f0eee2cd8182`
- **任务分支**：`ci/rmb-fx-minimal-pytest`
- **PR 目标分支**：`main`
- **规划方**：`agy`
- **执行方**：`Hermes`
- **执行方产物路径**：`.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/report.md`
- **特批说明**：本任务已获项目负责人显式批准修改 `.github/workflows/ci.yml` 与 `requirements.txt`（走方案 A：由 Hermes 实施并按授权路径提交推送）。

---

## 1. 目标

消除当前仓库的 `CI_NOT_CONFIGURED` 状态，使后续所有 PR 能够按协议第 4 节实现**本地隔离测试 + GitHub-hosted Actions 双对账**：

1. 在 `requirements.txt` 中补齐缺失的 `duckdb==1.5.5`（与冻结候选镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 实装版本精确对齐）。
2. 新增最小、只读、无生产依赖的 GitHub Actions 工作流 `.github/workflows/ci.yml`，在 `pull_request`（目标 `main`）和 `push`（`main`）时运行合成夹具单元测试。

---

## 2. 范围（仅允许修改以下路径）

- `requirements.txt`
- `.github/workflows/ci.yml`（新增）
- `.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/report.md`（执行报告）

---

## 3. 非目标与禁区

- 不修改任何 `src/` 或 `tests/` 代码文件。
- 不修改 `Dockerfile`、`docker-compose.yml`、`pytest.ini`、`.gitignore`、`.gitmodules` 或其他配置。
- 不在 NAS 注册 self-hosted runner；仅使用 GitHub-hosted `ubuntu-latest`。
- 工作流内**不得**使用任何 secrets、写权限、生产路径、真实数据下载、Docker 构建或部署动作。
- 工作流内**不得**拉取外部 git submodule（`actions/checkout@v4` 显式设 `submodules: false`）。
- 不修改本 `plan.md`，不自行开启 `round-02`，不合并 PR，不改写历史。
- 提交记录使用已脱敏身份 `hermes <hermes@local>`，报告中不得包含私网 IP、私有路径、个人邮箱或凭据。

---

## 4. 实施步骤

### 步骤 1：核对输入基线
- 确认隔离工作区检出的是本次计划提交（父提交为 `4abbd2e3c6467d641ee4742f62d9f0eee2cd8182`），工作区干净，未挂载生产 `data/`、`warehouse/`。

### 步骤 2：更新 `requirements.txt`
- 保留原有 3 行不变，仅在末尾追加一行 `duckdb==1.5.5`（UTF-8，LF 换行）：

```text
fastmcp==3.4.4
httpx>=0.27,<1.0
pytest>=8.0,<9.0
duckdb==1.5.5
```

### 步骤 3：新增 `.github/workflows/ci.yml`
- 创建最小只读 CI 工作流，核心配置要求如下：
  - `name: CI`
  - 触发条件：`pull_request`（`branches: [main]`）与 `push`（`branches: [main]`）
  - 最小权限：`permissions: { contents: read }`
  - 并发去重：`concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }`
  - 单作业 `test`（`runs-on: ubuntu-latest`）：
    1. `actions/checkout@v4`（`with: { submodules: false }`）
    2. `actions/setup-python@v5`（`with: { python-version: "3.12", cache: "pip" }`）
    3. 安装依赖：`python -m pip install --upgrade pip && pip install -r requirements.txt`
    4. 核对已装版本：`python -c "import duckdb, pytest; print('duckdb', duckdb.__version__, 'pytest', pytest.__version__)"`
    5. 运行 `rmb_fx` 测试（`PYTHONPATH=.`、`PYTHONDONTWRITEBYTECODE=1`）：
       `pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py`
    6. 运行全量测试（`PYTHONPATH=.`、`PYTHONDONTWRITEBYTECODE=1`）：
       `pytest -q -p no:cacheprovider tests/`

### 步骤 4：本地隔离验证（冻结镜像 `--network none`）
1. 核对冻结镜像内实际 `duckdb.__version__` 与 `requirements.txt` 中的 `1.5.5` 一致。
2. 校验 `.github/workflows/ci.yml` YAML 可解析，且包含 `on`、`permissions.contents == "read"`、`jobs.test`，无 secrets/写权限/部署命令。
3. 运行本地离线回归：
   - `pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py`（期望 `196 passed`）
   - `pytest -q -p no:cacheprovider tests/`（期望 `221 passed`）
4. 如在推送 `.github/workflows/ci.yml` 时遇到 GitHub PAT 缺少 `workflow` scope（403）导致无法推送，**立即停止并在报告中明确标注 `BLOCKED` 与原样报错**，交由负责人处理权限或代推，不自行修改凭据。

### 步骤 5：撰写执行报告
将完整结果写入 `.ai/tasks/20261213-rmb-fx-minimal-ci/round-01/report.md`，须包含：
- 任务 ID、轮次、输入 plan commit SHA、产出实现 commit SHA
- 实际改动文件列表与 `git diff --stat`
- 依赖版本核对、YAML 校验、本地离线回归命令与原始输出（含通过数与退出码）
- 未运行项及原因（本地 `--network none` 无法模拟 GitHub-hosted runner 联网 `pip install`，明确说明 GitHub Actions 在 PR 创建后由云端 runner 实测，评审阶段须核验该次 Actions 真实结果）
- 遗留问题或阻塞项（无则写“无”）

---

## 5. 验收标准

1. **改动范围合规**：仅改动 `requirements.txt`、新增 `.github/workflows/ci.yml` 及本轮 `report.md`，零越界文件，未修改 `plan.md` 与任何 `src/`、`tests/` 文件。
2. **依赖对齐**：`requirements.txt` 仅追加 `duckdb==1.5.5`，与冻结镜像实装版本一致。
3. **工作流安全与最小化**：
   - `permissions` 仅为 `contents: read`；
   - `actions/checkout@v4` 显式 `submodules: false`；
   - 使用 `ubuntu-latest` + Python `3.12`，无 self-hosted runner、无 secrets、无生产路径/部署动作。
4. **本地离线验证通过**：YAML 校验通过；隔离镜像内 `tests/test_rmb_fx_*.py` **196 passed**、`tests/` **221 passed**（0 failed / 0 skipped）。
5. **云端 Actions 实测通过（双对账）**：提交并开 PR（`ci/rmb-fx-minimal-pytest` → `main`）后，PR 对应同一代码候选 SHA 的 GitHub Actions `CI / test` 实测 **绿色通过**（若 Actions 失败则评审不得给 `PASS`）。
6. **脱敏与合规**：提交身份 `hermes <hermes@local>`，无私网 IP / 私有路径 / 个人邮箱 / 凭据泄露。

---

## 6. 测试命令（隔离离线容器执行）

在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载源码目录（`HOME=/tmp`）环境中执行：

```bash
# 1. 核对镜像内 duckdb 版本与 YAML 合法性
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "python3 -c \"import duckdb, yaml, pathlib; print('duckdb=', duckdb.__version__); doc=yaml.safe_load(pathlib.Path('.github/workflows/ci.yml').read_text(encoding='utf-8')); assert doc['permissions']=={'contents':'read'}; print('yaml_ok jobs=', list(doc['jobs'].keys()))\""

# 2. rmb_fx 全量回归（期望 196 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 仓库全量回归（期望 221 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```
