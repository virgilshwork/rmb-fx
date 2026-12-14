# Round-01 执行报告：FX 人民币升幅方向口径与 CFETS 勾稽差值留痕（Task D1）

- **任务 ID**：`20261214-rmb-fx-appreciation-formula`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`fix/rmb-fx-appreciation-formula`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`f240e98611cf22c0f411746daaf9e2498cba6470`
- **输入 plan commit SHA**：`9b244d2a78186c3103a260bd3370a6d6a8aaadb1`
- **实现 commit SHA（`impl_sha`）**：`b2147a7d6aeb8c1413c45ae0512d1308fc275462`
- **本地回归 `local_sha`**：`b2147a7d6aeb8c1413c45ae0512d1308fc275462`（工作区 0 项未提交时执行）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49209552430`，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `fix/rmb-fx-appreciation-formula`，起点 `9b244d2`（plan 提交，父 `f240e986`） |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测版本 | `duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/fx_monthly.py      |  41 ++++-
src/domains/rmb_fx/report_snapshot.py |   3 +
tests/test_rmb_fx_fx_monthly.py       | 331 ++++++++++++++++++++++++++++++++++
tests/test_rmb_fx_report_snapshot.py  | 119 ++++++++++++
4 files changed, 492 insertions(+), 2 deletions(-)
```

`git diff --name-only f240e986..HEAD` 仅命中上述 4 个允许文件 + `.ai/` 交接文档（request/plan/report）。`requirements.txt`、`.github/workflows/ci.yml`、其他业务模块零修改。

## 3. 锚点勘误（plan 第 3 节附）

`request.md` 正文写「`6.70 → 6.65` 对应 `+0.7463%`」，但同句括号给的权威表达式是 `(6.70/6.65 - 1)*100`。实算：

```
(6.70 / 6.65 - 1.0) * 100.0 = +0.7518796992481258 %
(6.65 - 6.70) / 6.70 * 100.0 = -0.7462686567164152 %   ← 0.7463% 其实是既有 self_mom_pct 的绝对值
```

实现与断言一律以 `(base/current - 1)*100` 为准，同时显式断言 `self_mom_pct == (6.65-6.70)/6.70*100`，防止把新字段写成 `-(current-base)/base*100` 的绝对值翻版。

## 4. 口径落地（对照 plan 第 3 节 a~f）

- **a 字段层级**：`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp` 全部为 `compute_mom()` 返回体**顶层**键，在 `result` 初始化时即置 `None`，因此成功/阻断/`self.get()` 抛异常的提前返回三条路径键集合一致。
- **b 公式常量**：`FORMULA_CNY_PER_USD = "base / current - 1"`、`FORMULA_USD_PER_CNY = "current / base - 1"`，均导出至 `__all__`。
- **c 除零**：`base == 0.0` → `BASE_VALUE_ZERO`（全类型全方向，沿用现网）；`current == 0.0` → **新增** `CURRENT_VALUE_ZERO`，仅在 `bilateral_rate` + `cny_per_usd` 生效。判定顺序：非有限值（`FX_BASIS_MISMATCH`）→ base 零 → current 零。
- **d CFETS**：`index_level` 无论 ok 或 blocked，两个升幅字段恒 `None`；任一侧阻断时三个新字段全 `None`（含 CFETS 基期缺失却仍保留 `official_mom_pct` 的情形）。
- **e 勾稽差值**：`mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct`，仅 `index_level` 且两者均非空时给值，不设阈值、不做硬阻断。
- **f 透出**：`flash_report()["conclusion"][sid]` 与 `report_snapshot._build_summary()` 的 `summary["fx"][sid]` 三字段名完全一致，并与同函数 `items[sid]` 逐项相等。
- **向后兼容**：`self_mom_pct` 的赋值表达式与原义零改动（仍为原始报价/点位变动率），既有 247 条测试全绿。

## 5. 负向对照（未修源码，仅追加新用例）

```
$ pytest -q tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d1_
FFFFFFFFFF                                                               [100%]
10 failed, 38 deselected in 18.40s
EXIT=1
```

判定：10 条新增用例在未修源码上全部失败（缺少新字段/新常量），符合 plan 第 7 节。

## 6. 三组隔离回归（`local_sha = b2147a7d6aeb8c1413c45ae0512d1308fc275462`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `test_rmb_fx_fx_monthly.py` + `test_rmb_fx_report_snapshot.py` | **48 passed**（33 + 15） | 92.67s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **232 passed**（222 + 10） | 155.60s | 0 |
| ③ | `tests/` | **257 passed**（247 + 10） | 155.77s | 0 |

`0 failed / 0 skipped / 0 errors`，与 plan 第 6 节自洽表 `33 / 15 / 232 / 257` 逐项一致。

## 7. 云端 `GitHub Actions`（双绿门槛云端侧）

PR #11（head `07225219`）创建后云端自动运行：

```
run 49209552430   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
232 passed   （Run rmb_fx tests）
257 passed   （Run full test suite）
```

说明：工作流只跑 rmb_fx 与仓库全量两组；定向的 48（33+15）只在本地执行（第 6 节）。本段补记后 head 变更会触发新的 run，评审以 PR 最新 `head` 为准。

## 8. 用例覆盖（D1-01 ~ D1-10）

| 编号 | 覆盖点 | 结果 |
|---|---|---|
| D1-01 | `cny_per_usd` 升值 `6.70→6.65` = `+0.7519%`（>0）、贬值 `7.00→7.07` = `-0.9901%`（<0）；USDCNY 与 USDCNH 各自口径；`self_mom_pct` 保持原义（-0.7463% / +1.0%） | PASS |
| D1-02 | `usd_per_cny` 用 `current/base-1`，经济等价：与 `cny_per_usd` 同组换算得同一升幅，且等于 `self_mom_pct` | PASS |
| D1-03 | `cny_per_usd` 当期为零 → `CURRENT_VALUE_ZERO`（strict 抛错、flash 阻断、`conclusion is None`）；base 与 current 同为零 → 报 `BASE_VALUE_ZERO`；`usd_per_cny` 当期为零不算除零（得 `-100%`）；三常量导出校验 | PASS |
| D1-04 | CFETS 四组（正常、正大差值、负大差值、无官方值）：两升幅字段恒 `None`，`diff == self - official` 且大差值不阻断 | PASS |
| D1-05 | 7 类阻断（`CALENDAR_UNCOVERED`/`BASE_OBSERVATION_MISSING`/`OBSERVATION_MISSING`/`WITHDRAWN`/`SUPPRESSED`/`FX_BASIS_MISMATCH`/base 零）下三新字段全 `None`；CFETS 基期缺失仍保留 `official_mom_pct` 但 diff 为 `None` | PASS |
| D1-06 | `flash_report.conclusion` 三序列透出三字段，与 `items[sid]` 逐项相等；CFETS 仍以 `official_mom_pct` 为主口径 | PASS |
| D1-07 | 非有限值（`Inf` / `NaN`）+ 零值叠加时**先**命中 `FX_BASIS_MISMATCH`，不落入零值码 | PASS |
| D1-08 | `report.snapshot` 摘要 `summary["fx"]` 透出三字段，与 `payload.sections.fx.conclusion` 完全一致 | PASS |
| D1-09 | 当期为零使整份快照 Fail-Closed：`blocked`、`summary is None`、`conclusion is None`、`blockers` 含 `("fx", "fx.usd_cny", "CURRENT_VALUE_ZERO")`；`strict=True` 抛 `SNAPSHOT_BLOCKED` | PASS |
| D1-10 | 多次总装（不同 `generated_at` + 独立重建 store）`payload_bytes` 与 `manifest_sha256` 逐字节一致；载荷含三新字段、不含 `generated_at` 与 `-0.0`；删源目录后离线回放 `summary`/`payload` 相等且数值精确 | PASS |

## 9. 验收标准对照

| 编号 | 验收项 | 结论 |
|---|---|---|
| AC-1 | 路径范围合规 | PASS（4 个允许文件 + `.ai/` 文档） |
| AC-2 | `rmb_appreciation_pct` / `_formula` 按方向落地，CFETS 与阻断态为 `None` | PASS（D1-01/02/04/05） |
| AC-3 | `CURRENT_VALUE_ZERO` 仅 `cny_per_usd` 生效并导出 | PASS（D1-03） |
| AC-4 | CFETS 勾稽差值留痕、不硬阻断 | PASS（D1-04） |
| AC-5 | `flash_report` / `report_snapshot` 双处透出且一致 | PASS（D1-06/08） |
| AC-6 | 锚点精度（含勘误裁定） | PASS（D1-01，`pytest.approx` 对公式实值） |
| AC-7 | 向后兼容：既有 247 条零改动全绿 | PASS（232 = 222+10，257 = 247+10） |
| AC-8 | 负向对照有效 | PASS（10 failed / exit 1） |
| AC-9 | 确定性序列化与离线回放不受新增字段破坏 | PASS（D1-10） |
| AC-10 | 双绿评审门槛 | 本地侧已绿；云端侧见第 7 节 |
| AC-11 | 脱敏与合并规范 | PASS（`hermes <hermes@local>`；无私网 IP / 私有路径 / 邮箱 / 凭据；未合并 PR） |

## 10. 未运行项与阻塞项

- 未运行：D2~D5 后续任务、真实数据接入、渲染/调度/部署（均为非目标）。
- 未开启 `round-02`；未合并 PR。
- 阻塞项：无。
