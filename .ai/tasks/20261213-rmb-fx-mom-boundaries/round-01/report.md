# Round-01 执行报告：`compute_mom` / `flash_report` 边界门禁补修

- **任务 ID**：`20261213-rmb-fx-mom-boundaries`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`fix/rmb-fx-mom-boundaries`
- **PR 目标分支**：`feat/rmb-fx-parquet-batches`
- **规划方**：`agy`　**执行方**：`Hermes`
- **输入 plan commit SHA**：`fc484a5fc8518c22fcea10b8e65d1bf222296b93`（父提交 `c31888f3d3efab4e884782729df861694c7e824e`）
- **产出实现 commit SHA**：`0dd6af3b995368ea6da1646c8459db9aaa637e37`（代码与测试）；本报告单独提交，见其父提交
- **CI 状态**：`CI_NOT_CONFIGURED`

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 输入 commit 类型 | `commit`，存在 |
| 输入 commit 主题 | `docs(ai): add round-01 plan for 20261213-rmb-fx-mom-boundaries` |
| 父提交 | `c31888f3d3efab4e884782729df861694c7e824e`（与 `base_sha` 一致） |
| 计划文件 | `.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/plan.md`（141 行） |
| 工作区起点 | 干净（0 项改动） |
| 执行目录 | 独立隔离 checkout，宿主普通目录，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `docker run --network none`，源码目录只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（pytest 8.4.2） |

## 2. 改动范围

```
src/domains/rmb_fx/fx_monthly.py | 35 ++++++++++++----
 tests/test_rmb_fx_fx_monthly.py  | 90 ++++++++++++++++++++++++++++++++++++++++
 2 files changed, 116 insertions(+), 9 deletions(-)
```

改动文件（仅 2 个源码/测试文件，本报告为第 3 个允许路径）：

- `src/domains/rmb_fx/fx_monthly.py`
- `tests/test_rmb_fx_fx_monthly.py`
- `.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/report.md`

零越界：未触碰 `gates.py`、`monthly.py`、`parquet_batch.py`、`view.py`、`contracts.py`、`requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/`、`plan.md`。

## 3. 实现要点

1. **新增常量** `CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"`，并加入模块 `__all__`。
2. **`FxStore.compute_mom()`**
   - 归一化后比较 `base_start >= curr_start` → 立即 `ViewError(CODE_BASE_MONTH_INVALID, ...)`，不受 `strict` 影响；
   - 缺省截止时刻统一为 `cutoff = as_of or month_window(month).cutoff`；`cutoff.tzinfo is None` → `ViewError("AS_OF_NAIVE", ...)`；
   - 返回结构 `as_of` 恒为 ISO-8601 字符串；基期与当期 `get()` 均显式传入同一个 `cutoff`。
3. **`FxStore.flash_report()`**
   - 同一套 `base_month` 校验与 `cutoff` 归一（不写 `AS_OF_NAIVE` 判定）在组件调用前完成；
   - `compute_mom(...)` 与 `provenance_table(...)` 均传入同一个 `cutoff`；`report["as_of"]` 为 ISO-8601 字符串。
4. **新增 3 条用例**（不改写既有 23 条）：缺省 `as_of` 截面统一（含基期晚于月末截止的反证）、非法基期（同月/未来）、无时区 `as_of`。

## 4. 负向对照（未修改源码，仅应用新测试）

命令：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py \
      -k 'default_as_of_uses_report_month_cutoff or reject_invalid_base_month or reject_naive_as_of'"
```

原始结果摘要：

```
FAILED ...::test_compute_mom_and_flash_default_as_of_uses_report_month_cutoff
  assert res["as_of"] == cutoff_iso
  AssertionError: 缺省 as_of 必须收敛为报告月份月末截止时刻
  assert None == '2026-10-31T23:59:59.999999+08:00'

FAILED ...::test_compute_mom_and_flash_reject_invalid_base_month
  assert "CODE_BASE_MONTH_INVALID" in mod.__all__, "常量未导出"
  AssertionError: 常量未导出

2 failed, 1 passed, 23 deselected in 1.24s
```

判定：两条缺陷（缺省 `as_of=None` 截面分裂、非法基期未拦截/常量未导出）在未修源码上均可复现；第三条（无时区 `as_of`）基线即通过——因为旧实现把 `as_of` 直接下传到 `get()`，异常类型一致，属**非判别性用例**，如实记录，未做调整。

## 5. 定向与全量回归（源码已修）

| # | 命令范围 | 结果 | 耗时 | 退出码 |
|---|---|---|---|---|
| ① | `tests/test_rmb_fx_fx_monthly.py` | **26 passed** | 16.74s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **196 passed** | 47.07s | 0 |
| ③ | `tests/` | **221 passed** | 47.64s | 0 |

原始输出片段：

```
① ..........................                                               [100%]
   26 passed in 16.74s
② ........................................................................ [ 36%]
   ........................................................................ [ 73%]
   ....................................................                     [100%]
   196 passed in 47.07s
③ ........................................................................ [ 32%]
   ........................................................................ [ 65%]
   ........................................................................ [ 97%]
   .....                                                                    [100%]
   221 passed in 47.64s
```

与计划验收标准逐项对照：26 / 196 / 221 全部命中，0 failed，0 skipped。

## 6. 未运行项及原因

- **GitHub Actions：未运行**。仓库尚无 `.github/workflows`，本轮状态记为 `CI_NOT_CONFIGURED`；本次结论完全基于上述隔离离线本地 `pytest` 结果，不声称任何 Actions 通过。
- **生产环境、真实数据、镜像重建、部署：未运行**，属本轮非目标。
- **既有 193 条 `rmb_fx` 用例与 25 条其他用例：未改写**，仅新增 3 条。

## 7. 遗留问题与阻塞项

无。

## 8. 合规声明

- 提交身份 `hermes <hermes@local>`，不含内网地址或个人邮箱。
- 本报告与改动不含私网 IP、私有路径、凭据或生产数据。
- 未启动其他 Agent、未开启 round-02、未合并 PR、未改写历史。
