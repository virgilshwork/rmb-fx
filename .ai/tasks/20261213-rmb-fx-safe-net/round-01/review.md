# Round-01 评审报告：SAFE 月报净额派生与净额变动门禁

- **任务 ID**：`20261213-rmb-fx-safe-net`
- **轮次**：`round-01`（`max_rounds=1`）
- **评审方**：`agy`
- **被评审 `impl_sha`**：`739f37fd3ebc46e54d4342059279fad7e087f1ce`
- **PR head SHA**：`1a655d6b41a7be13c4c053a06db503217bdb3e76`（PR #8，`feat/rmb-fx-safe-net` → `main`）
- **评审时间**：`2026-12-13T14:00:00Z`

---

## 1. 验收标准逐项核验（AC-1 ~ AC-6）

### AC-1：改动范围合规 — **PASS**

- **核验命令与结果**：
  - `git show --stat 739f37f 55ada6e 1a655d6`：
    - `739f37f`（impl）：`src/domains/rmb_fx/safe_view.py | 177 ++++++++++++++++++++++++++-`、`tests/test_rmb_fx_safe_monthly.py | 247 ++++++++++++++++++++++++++++++++++++++`（`2 files changed, 422 insertions(+), 2 deletions(-)`）。
    - `55ada6e`（report）：`.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md | 110 +++++++++++++++++++++`。
    - `1a655d6`（回填云端 CI）：`.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md | 18 ++++++++++++++++--`。
  - `git diff 1b8445a9..HEAD --name-only` 精确输出 3 个允许路径，零越界文件：
    ```text
    .ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md
    src/domains/rmb_fx/safe_view.py
    tests/test_rmb_fx_safe_monthly.py
    ```
  - `git diff 1b8445a9..HEAD -- tests/test_rmb_fx_safe_monthly.py` 仅在文件末尾（第 312 行之后）追加 247 行（0 行删除/改写），既有 10 条 SAFE 用例零改动。
  - `plan.md`、`requirements.txt`、`.github/workflows/ci.yml` 及其他业务模块均零变更。

### AC-2：负向对照有效 — **PASS**

- **独立复现过程**（不改动主工作区，复制至 `/tmp/negctl` 后用 `git show 1b8445a9:src/domains/rmb_fx/safe_view.py` 覆盖源码并保留新测试）：
  - 命令：`python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_monthly.py -k "monthly_net or compute_net_change"`
  - 输出摘要：
    ```text
    FFFFF                                                                    [100%]
    FAILED tests/test_rmb_fx_safe_monthly.py::test_monthly_net_anchor_values_for_conversion_and_crossborder
    FAILED tests/test_rmb_fx_safe_monthly.py::test_monthly_net_blocks_missing_withdrawn_suppressed_and_incomplete_pair
    FAILED tests/test_rmb_fx_safe_monthly.py::test_compute_net_change_handles_sign_flip_zero_base_and_default_cutoff
    FAILED tests/test_rmb_fx_safe_monthly.py::test_compute_net_change_blocks_base_missing_withdrawn_and_cross_group
    FAILED tests/test_rmb_fx_safe_monthly.py::test_compute_net_change_rejects_invalid_base_month_and_naive_as_of
    5 failed, 10 deselected in 3.47s
    EXIT=1
    ```
  - 失败原因均为 `AttributeError: 'SafeStore' object has no attribute 'monthly_net'`（前 2 条）与 `'compute_net_change'`（后 3 条），复现有效；临时目录已清理，主工作区干净。

### AC-3：测试全绿 — **PASS**

- 在评审环境（`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`）独立执行全部三组测试，退出码均为 `0`，`0 failed / 0 skipped`：
  - 定向 `tests/test_rmb_fx_safe_monthly.py`：**15 passed** in 8.24s（原 10 + 新增 5）
  - 域全量 `tests/test_rmb_fx_*.py`：**201 passed** in 50.13s
  - 仓库全量 `tests/`：**226 passed** in 49.63s

### AC-4：语义核对 — **PASS**

- **`monthly()` 向后兼容**：`git diff 1b8445a9..HEAD -- src/domains/rmb_fx/safe_view.py` 仅新增 `import math`、`timedelta`、6 个 `CODE_SAFE_*` 常量、`_NET_METRIC`、`monthly_net()`、`compute_net_change()` 并扩展 `__all__`；既有 `SafeStore.monthly()`（第 191–250 行）签名与函数体零改动。
- **错误码导出**：`CODE_SAFE_OBSERVATION_MISSING`、`CODE_SAFE_OBSERVATION_WITHDRAWN`、`CODE_SAFE_OBSERVATION_SUPPRESSED`、`CODE_SAFE_PAIR_INCOMPLETE`、`CODE_SAFE_BASE_OBSERVATION_MISSING`、`CODE_SAFE_BASE_MONTH_INVALID` 全部定义（第 32–37 行）且列入 `__all__`（第 413–418 行），取值与计划一致。
- **`monthly_net()`（第 253–314 行）**：
  - 委托 `self.monthly(...)` 沿用 `SAFE_SCOPE_UNSUPPORTED` / `AS_OF_NAIVE` / `SAFE_AVAILABLE_AT_AMBIGUOUS` 与 `(item, scope, currency)` 隔离。
  - `_NET_METRIC` 映射：`CROSSBORDER` → `"net_crossborder_mn"`、`CONVERSION` → `"net_conversion_mn"`；净额 `a - b`，`net_source = f"computed:{object_name}"`。
  - 阻断分支覆盖 `STATE_MISSING` → `SAFE_OBSERVATION_MISSING`、`STATE_WITHDRAWN` → `SAFE_OBSERVATION_WITHDRAWN`、`STATE_SUPPRESSED` → `SAFE_OBSERVATION_SUPPRESSED`，以及任一侧缺失或非有限（含 `None`/`NaN`/`inf`）→ `SAFE_PAIR_INCOMPLETE`；`strict=True` 抛 `ViewError`，`strict=False` 返回 `net_mn=None`、`net_source=None`、`net_status="blocked"`，不补零、不借值、不复活撤回值。
- **`compute_net_change()`（第 316–404 行）**：
  - 参数快速失败校验不受 `strict` 影响：`object_name not in SAFE_OBJECTS` → `SAFE_SCOPE_UNSUPPORTED`；归一化后 `base_start >= curr_start` → `SAFE_BASE_MONTH_INVALID`；无时区 `as_of` → `AS_OF_NAIVE`。
  - 缺省 `as_of=None` 时统一取 `cutoff = as_of or curr_window.cutoff`，基期与当期均以同一 `cutoff` 调用 `monthly_net(..., as_of=cutoff, strict=False)`，保证同截面取值。
  - 采用差值 `current["net_mn"] - base["net_mn"]`（不做百分比），逆差转顺差（`-50000.0 → +30000.0`，差值 `+80000.0`）与零基期（`0.0 → 12000.0`，差值 `12000.0`）无除零与符号失真。
  - 阻断优先级先基期后当期，基期 `SAFE_OBSERVATION_MISSING` 正确映射为 `SAFE_BASE_OBSERVATION_MISSING`，其余基期/当期阻断码透传。
  - 独立探针补充验证：跨年缺省基期（`2026-01-15` → `base_month="2025-12-01"`）与 `float("nan")` 单边坏值阻断（`SAFE_PAIR_INCOMPLETE`）均符合预期。

### AC-5：双绿评审门槛（遵循 `.ai/policies/ci-gate.md`） — **PASS**

- **同快照核对（`ci-gate.md` §2.3）**：`git diff 739f37fd3ebc46e54d4342059279fad7e087f1ce..1a655d6b41a7be13c4c053a06db503217bdb3e76 --name-only` 仅含 `.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`，代码、测试、依赖、工作流零变更，两侧对应同一代码快照。
- **云端公共 API 核验（无令牌）**：
  - `GET /repos/virgilshwork/rmb-fx/pulls/8` → `200 OK`：`state=open`、`draft=False`、`base=main`、`head.sha=1a655d6b41a7be13c4c053a06db503217bdb3e76`。
  - `GET /repos/virgilshwork/rmb-fx/actions/runs?branch=feat/rmb-fx-safe-net&per_page=10` → `200 OK`：最新 head `1a655d6b41a7be13c4c053a06db503217bdb3e76` 对应 `run_id=49117926936`（`event=pull_request`，`status=completed`，`conclusion=success`）；前序 `55ada6e` 对应 `run_id=49117705690`（`conclusion=success`）。
  - `GET /repos/virgilshwork/rmb-fx/actions/runs/49117926936/jobs` → `200 OK`：`job_id=151092373273`（`name=test`，`ubuntu-latest`），`status=completed`，`conclusion=success`，`10/10` 步骤全绿（含 `Set up Python`、`Install dependencies`、`Show resolved versions`、`Run rmb_fx tests`、`Run full test suite`）。
  - `GET /repos/virgilshwork/rmb-fx/actions/jobs/151092373273/logs`（及 `151091680956/logs`）→ `HTTP 403 Forbidden`，**日志正文未独立拉取**（已在下表与问题清单如实标明，不假装已读取日志正文）。
- 详见第 2 节「双绿对账证据表」。

### AC-6：脱敏与合规 — **PASS**

- 提交身份核对：`739f37f`、`55ada6e`、`1a655d6` 作者均为 `hermes <hermes@local>`。
- 脱敏扫描：`git grep` 扫描 `src/domains/rmb_fx/safe_view.py`、`tests/test_rmb_fx_safe_monthly.py` 与 `.ai/tasks/20261213-rmb-fx-safe-net/`，未发现私网 IP、私有绝对路径、个人邮箱或凭据（`CLEAN`）。
- PR #8 当前仍为 `open`，未越权合并；提醒合并时保留 merge commit（禁止 squash merge）。

---

## 2. 双绿对账证据表（`ci-gate.md` §3.2）

| 字段 | 本地隔离侧 | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `local_sha`: `739f37fd3ebc46e54d4342059279fad7e087f1ce`（执行方隔离容器）；评审方于 `1a655d6b41a7be13c4c053a06db503217bdb3e76` 独立复测（`impl_sha..pr_head_sha` 仅改动 `round-01/report.md`） | `head_sha`: `1a655d6b41a7be13c4c053a06db503217bdb3e76`（前序 `55ada6ec968f61c5bc1c9602cc8f38c48e863f26` 亦为绿） |
| 运行标识 | `python3 -m pytest -q -p no:cacheprovider` 三组实跑均 `exit=0`；执行方隔离容器三组均 `exit=0` | `run_id=49117926936`、`event=pull_request`（`job_id=151092373273`）；前序 `run_id=49117705690` |
| 环境 | 评审环境 `Python 3.12.16`；执行方冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、无生产数据挂载 | `ubuntu-latest`，`ci.yml` 指定 `Python 3.12` |
| 依赖版本 | 实测 `duckdb 1.5.5`、`pytest 8.4.2`（与执行方镜像实测一致） | `Show resolved versions` 步骤 `success`；**日志正文未独立拉取**（无令牌日志接口返回 `403 Forbidden`）；`requirements.txt` 锁定 `duckdb==1.5.5`、`pytest>=8.0,<9.0` 且未改动（`report.md` §6 记录 `run 49117705690` 为 `duckdb 1.5.5` / `pytest 8.4.2`） |
| 各测试集计数 | 定向 `15 passed`、`tests/test_rmb_fx_*.py` `201 passed`、`tests/` `226 passed`（均 `0 failed / 0 skipped`） | `Run rmb_fx tests` 与 `Run full test suite` 步骤均 `success`；**日志正文未独立拉取**（`403 Forbidden`）；`ci.yml` 未改动（`report.md` §6 记录 `run 49117705690` 为 `201 passed` / `226 passed`） |
| job 结论 | — | `test` job `success (10/10)` |

**对账结论**：

1. **SHA 一致性**：`MATCH`（按 `ci-gate.md` §2.3，`739f37f..1a655d6` 仅改动 `.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`，代码/测试/依赖/工作流零变更，且评审方已在 `1a655d6` 实跑复验）
2. **依赖版本一致性**：`MATCH`（本地实测 `duckdb 1.5.5` / `pytest 8.4.2`，云端 `run 49117926936` 的 `Show resolved versions` 步骤 `success` 且 `requirements.txt` 锁定 `duckdb==1.5.5` 未改动；注：云端**日志正文未独立拉取**，因公共 API 无令牌访问日志返回 `403 Forbidden`）
3. **计数一致性**：`MATCH`（本地独立实跑 `15 / 201 / 226 passed`、`0 failed / 0 skipped`，与执行方隔离计数及云端 `run 49117926936` 两测试步骤全绿一致；注：云端**日志正文未独立拉取**，原因同上）

---

## 3. 评审方实跑测试输出摘要

```text
# 依赖版本
python 3.12.16 duckdb 1.5.5 pytest 8.4.2

# 1. 定向（tests/test_rmb_fx_safe_monthly.py）
...............                                                          [100%]
15 passed in 8.24s

# 2. rmb_fx（tests/test_rmb_fx_*.py）
........................................................................ [ 35%]
........................................................................ [ 71%]
.........................................................                [100%]
201 passed in 50.13s

# 3. 全量（tests/）
........................................................................ [ 31%]
........................................................................ [ 63%]
........................................................................ [ 95%]
..........                                                               [100%]
226 passed in 49.63s

# 4. 负向对照（/tmp/negctl 副本还原 1b8445a9:safe_view.py，保留新测试）
FFFFF                                                                    [100%]
5 failed, 10 deselected in 3.47s
EXIT=1
```

---

## 4. 问题清单

### 必须修复

无。

### 建议改进

1. 本次无令牌访问 GitHub Actions 日志接口返回 `403 Forbidden`，**日志正文未独立拉取**；建议具备凭据的项目负责人在合并前快速抽查 `run 49117926936` 的日志原文（`Show resolved versions` 与 `201 / 226 passed` 计数）以闭合最后一项人工目视核验。
2. 合并 PR #8 时须遵循 `plan.md` 与 `ci-gate.md` §7.2，保留 **merge commit**（禁止 squash merge），以保持 `impl_sha` 与双绿对账链路可追溯。

---

Decision: PASS
