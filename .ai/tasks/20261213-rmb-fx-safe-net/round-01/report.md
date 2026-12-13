# Round-01 执行报告：SAFE 月报净额派生与净额变动门禁

- **任务 ID**：`20261213-rmb-fx-safe-net`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-safe-net`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **输入 plan commit SHA**：`1b8445a9c478f1df7a555ddf4068d406fb8bc95b`（父提交 `3b17bdc91fe04a9ce1dd2d62441c5f6ea4e43330`）
- **产出实现 commit SHA（`impl_sha`）**：`739f37fd3ebc46e54d4342059279fad7e087f1ce`
- **本地回归 `local_sha`**：`739f37fd3ebc46e54d4342059279fad7e087f1ce`（三组回归即在此 SHA 的工作区执行）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49117705690`，见第 6 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 输入 commit 类型 | `commit`，存在 |
| 主题 | `docs(ai): add round-01 plan for 20261213-rmb-fx-safe-net` |
| 父提交 | `3b17bdc91fe04a9ce1dd2d62441c5f6ea4e43330`（与 `base_sha` 一致） |
| 工作区起点 | 干净 |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测版本 | `duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/safe_view.py   | 177 ++++++++++++++++++++++++++-
tests/test_rmb_fx_safe_monthly.py | 247 ++++++++++++++++++++++++++++++++++++++
2 files changed, 422 insertions(+), 2 deletions(-)
```

- `src/domains/rmb_fx/safe_view.py`：新增 6 个错误码常量、`_NET_METRIC` 映射、`SafeStore.monthly_net()`、`SafeStore.compute_net_change()`，并扩展 `__all__`
- `tests/test_rmb_fx_safe_monthly.py`：追加 5 条用例（既有 10 条零改动）
- `.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`：本报告

零越界自检：`git status --porcelain` 在 impl commit 后为空；未改动 `plan.md`、`contracts.py`、`gates.py`、`fx_monthly.py`、`monthly.py`、`parquet_batch.py`、`view.py`、`requirements.txt`、`.github/workflows/`。

## 3. 实现要点

1. **错误码**：`CODE_SAFE_OBSERVATION_MISSING/WITHDRAWN/SUPPRESSED`、`CODE_SAFE_PAIR_INCOMPLETE`、`CODE_SAFE_BASE_OBSERVATION_MISSING`、`CODE_SAFE_BASE_MONTH_INVALID`，均加入 `__all__`（导出名为 `CODE_*`，取值为去掉 `CODE_` 前缀的字符串）。
2. **`monthly_net()`**：先调既有 `monthly()`（自动沿用 `SAFE_SCOPE_UNSUPPORTED` / `AS_OF_NAIVE` / `SAFE_AVAILABLE_AT_AMBIGUOUS` 与分组隔离），再按 `object_name` 选 `net_crossborder_mn` / `net_conversion_mn`；`missing` / `withdrawn` / `suppressed` / 单边缺值或非有限 → 阻断；`strict=True` 抛 `ViewError`，否则 `net_status="blocked"`、`net_mn=None`、`net_source=None` 并给出 `blocker_code/detail`。不补零、不借值、不复活撤回值。
3. **`compute_net_change()`**：参数快速失败（`SAFE_SCOPE_UNSUPPORTED` → `SAFE_BASE_MONTH_INVALID` → `AS_OF_NAIVE`）不受 `strict` 影响；`cutoff = as_of or month_window(month).cutoff`，基期与当期用同一 `cutoff` 调用 `monthly_net()`；阻断优先级基期优先，基期 `SAFE_OBSERVATION_MISSING` 映射为 `SAFE_BASE_OBSERVATION_MISSING`；变动一律用差值 `current_net - base_net`，不做百分比。
4. **向后兼容**：`monthly()` 的签名、返回字典与行为零改动；既有 10 条 SAFE 用例全部保留并继续通过。

## 4. 负向对照（未修改 `safe_view.py`，仅追加新测试）

```
$ pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_monthly.py -k "monthly_net or compute_net_change"
FFFFF                                                                    [100%]
E  AttributeError: 'SafeStore' object has no attribute 'monthly_net'
E  AttributeError: 'SafeStore' object has no attribute 'monthly_net'
E  AttributeError: 'SafeStore' object has no attribute 'compute_net_change'
E  AttributeError: 'SafeStore' object has no attribute 'compute_net_change'
E  AttributeError: 'SafeStore' object has no attribute 'compute_net_change'
5 failed, 10 deselected in 3.85s
exit=1
```

判定：新增 5 条用例在未修源码上全部失败（缺失方法），符合计划第 4 节期望。

## 5. 本地隔离回归（`local_sha = 739f37fd3ebc46e54d4342059279fad7e087f1ce`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `tests/test_rmb_fx_safe_monthly.py` | **15 passed** | 7.94s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **201 passed** | 50.79s | 0 |
| ③ | `tests/` | **226 passed** | 50.62s | 0 |

```
...............                                                          [100%]
15 passed in 7.94s

.........................................................                [100%]
201 passed in 50.79s

..........                                                               [100%]
226 passed in 50.62s
```

0 failed / 0 skipped，与计划第 5 节期望的 15 / 201 / 226 逐项一致。

## 6. 云端 `GitHub Actions`（双绿门槛的云端侧）

PR #8（head `55ada6e`）创建后云端自动运行：

```
run 49117705690   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
201 passed   （Run rmb_fx tests）
226 passed   （Run full test suite）
```

说明：工作流只跑 rmb_fx 与仓库全量两组，定向的第 15 计数仅在本地执行（见第 5 节）。本段补记后分支 head 会变更并触发新的 run；评审以 PR 最新 `head` 的 `CI / test` 结论为准。

## 7. 未运行项及原因

- **生产数据 / `data/warehouse` / 镜像重建 / 部署**：本轮非目标，且禁止挂载生产目录。
- **`round-02`**：`max_rounds=1`，未开启。
- **PR 合并**：按协议由负责人执行，执行方不合并。

## 8. 验收标准对照

| 编号 | 验收项 | 结论 |
|---|---|---|
| 1 | 改动范围合规 | 通过：仅 2 个允许文件 + 本报告，零越界 |
| 2 | 负向对照有效 | 通过：5 failed / 10 deselected |
| 3 | 测试全绿 | 通过：15 / 201 / 226 passed，0 failed 0 skipped |
| 4 | 语义核对 | 通过：`monthly()` 零改动；6 个阻断码、首期锚点、逆差/零基期、缺省 `as_of` 同截面、非法 `base_month` 快速失败均有对应用例 |
| 5 | 双绿评审门槛 | 本地侧已绿；云端侧见第 6 节，评审须以 PR 最新 `head` 的 `CI / test` 为准 |
| 6 | 脱敏与合规 | 提交身份 `hermes <hermes@local>`；报告无私网 IP / 私有路径 / 个人邮箱 / 凭据 |

## 9. 遗留问题与阻塞项

无。
