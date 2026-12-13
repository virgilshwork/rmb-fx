# Round-01 执行报告：中美 10Y 利差与双序列共同观测日门禁

- **任务 ID**：`20261213-rmb-fx-yield-spread`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-yield-spread`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`d414be07dc7bf4319d3642d933a710ee84c8c828`
- **输入 plan commit SHA**：`9713ea8b6f2a72626498f2b9a5ddfc54d588fbde`
- **实现 commit SHA（`impl_sha`）**：初版 `60a21c8e2a4c5b40cbc183b044144e5344f00353`；评审修订版 `6610ec5294d5167fb5f0b912feb61d7d450ef915`（以修订版为被评审对象）
- **本地回归 `local_sha`**：`6610ec5294d5167fb5f0b912feb61d7d450ef915`（修订版，工作区 0 项未提交时执行）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49122736695`，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-yield-spread`，起点 `9713ea8`（plan 提交，父 `d414be0`） |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测版本 | `duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/yield_spread.py        | 新增 617 行
tests/test_rmb_fx_yield_spread.py         | 新增 672 行
```

`git diff --name-only d414be0..HEAD` 仅命中 `request.md`、`plan.md`、`yield_spread.py`、`test_rmb_fx_yield_spread.py` 与本报告。既有源码、既有 226 条测试、`requirements.txt`、`.github/workflows/ci.yml` 零修改；`tests/test_rmb_fx_safe_monthly.py` 仍为 `15 passed`。

## 3. 待决项落地（对照 plan 第 3 节）

- **D-1**：`CN10Y = "yield.cn_10y"` / `CN10Y_CALENDAR_VERSION = "cal-cn-bond-2026"`；`US10Y = "yield.us_10y"` / `US10Y_CALENDAR_VERSION = "cal-us-tsy-2026"`，全部作为关键字参数默认值，可跨版本覆盖。
- **D-2**：日频行四参数匹配 `series_id` + `period_start == period_end == observation_date == common_date`，月均行（`period_end` 为月末）与前一交易日都不进入候选集。
- **D-3**：`spread_pct = cn_yield_pct - us_yield_pct`、`spread_bp = spread_pct * 100.0`，返回体固定携带 `spread_formula = "cn_10y - us_10y"`、`unit = "bp"`、`input_unit = "pct"`、`spread_source = "computed:macro.observation"`。

## 4. 负向对照（模块未创建，最终版测试文件）

```
$ pytest -q -p no:cacheprovider tests/test_rmb_fx_yield_spread.py
FFFFF....（略）
9 failed in 3.20s
EXIT=1
9 × ImportError: cannot import name 'yield_spread' from 'src.domains.rmb_fx'
```

判定：`9 failed`、退出码 `1`，无不通过集合中断，符合 AC-7。

**与计划的措辞差异（如实记录）**：plan 第 7 节预期失败原因为 `ModuleNotFoundError`，实际为 `ImportError: cannot import name 'yield_spread' from 'src.domains.rmb_fx'`（延迟导入走的是 `from ... import` 形式）。失败条数与退出码完全符合判定，不存在「收集阶段中止」或「用例被跳过」的情况。

## 5. 三组隔离回归（`local_sha = 60a21c8e2a4c5b40cbc183b044144e5344f00353`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `tests/test_rmb_fx_yield_spread.py` | **9 passed** | 26.57s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **210 passed** | 77.00s | 0 |
| ③ | `tests/` | **235 passed** | 78.08s | 0 |
| 附 | `tests/test_rmb_fx_safe_monthly.py`（既有，未改） | **15 passed** | 7.96s | 0 |

`0 failed / 0 skipped / 0 errors`，与 plan 第 6 节自洽表 `9 / 210 / 235` 逐项一致。

## 6. 用例覆盖（对照 plan 第 6 节 YS-01 ~ YS-09）

| 编号 | 覆盖点 | 结果 |
|---|---|---|
| YS-01 | 共同观测日取最后共同交易日；非月初入参归一；首尾相接区间合并 | PASS |
| YS-02 | 版本缺失、同月断档（缺 10-16）、跨月漏边界（漏 10-31 / 漏 10-01）、无共同日 → 全部 `CALENDAR_UNCOVERED`；`strict` 双路径 | PASS |
| YS-03 | 正利差 50bp、倒挂 −213bp；跨时区（`+08:00` 与 `-04:00`）同时可见；25 键完整性与常量导出 | PASS |
| YS-04 | 共同日缺报价不回填 10-29、不采纳 `observation_date=10-30` 的月频行、不采纳晚于 `as_of` 的报价 | PASS |
| YS-05 | 撤回不复活旧值、屏蔽、`NaN`/`inf`/`None` 坏值 → `OBSERVATION_INVALID` 且不补零 | PASS |
| YS-06 | 同刻同载荷不算歧义；同刻异载荷 → `YIELD_SPREAD_AMBIGUOUS`，`us_state="ambiguous"` | PASS |
| YS-07 | 符号翻转 +35bp、零基期 −12bp、缺省 `as_of` 收敛到 `2026-10-31T23:59:59.999999+08:00`、次月 00:00 发布精确阻断 | PASS |
| YS-08 | 基期缺报价 / 当期缺报价 / 基期日历未覆盖 / 基期撤回；`BASE_MONTH_INVALID` 与 `AS_OF_NAIVE` 不受 `strict` 影响 | PASS |
| YS-09 | 空批次、非目标对象、观测冲突、日历冲突、`after_insert` 注入异常后事务回滚、清单篡改 `REGISTRY_MISMATCH` | PASS |

## 7. 云端 `GitHub Actions`（双绿门槛云端侧）

PR #9（head `1dbb48d4`）创建后云端自动运行：

```
run 49122736695   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
210 passed   （Run rmb_fx tests）
235 passed   （Run full test suite）
```

说明：工作流只跑 rmb_fx 与仓库全量两组，定向的 9 计数只在本地执行（第 5 节）。本段补记后分支 head 变更会触发新的 run；评审以 PR 最新 `head` 的 `CI / test` 结论为准。

## 8. 实现过程备注（供评审参考）

1. 夹具层两处修正，均在**提交前**完成，不涉及生产代码：`core.release` 批次必须与被引用的观测批次同发布根（否则发布期即 `RELEASE_REF_NOT_SAME_ROOT`）；「同一瞬时」跨时区构造需换算，`18:00+08:00` 对应 `06:00-04:00`（初版写成 `10:00-04:00`，实际相差 4 小时，已修正为真同刻）。
2. 微秒边界按 plan 4.5 节在 Python 层用带时区 `datetime` 比较，`YS-07` 用 `2026-11-01T00:00:00+08:00` 实测不误穿。
3. 同刻歧义实现为内部信号 `_AmbiguousSide`：`strict=True` 抛 `ViewError`，`strict=False` 记为 `blocked` 且该侧 `state="ambiguous"`，与 plan 4.5.6 一致。

## 9. 验收标准对照

| 编号 | 验收项 | 结论 |
|---|---|---|
| AC-1 | 路径范围合规 | PASS（仅 2 个新文件 + `.ai/` 交接文档） |
| AC-2 | D-1/D-2/D-3 落地一致 | PASS（见第 3 节） |
| AC-3 | 共同观测日门禁正确 | PASS（YS-01/YS-02） |
| AC-4 | 防错配与防回填有效 | PASS（YS-04） |
| AC-5 | 选版与异常防御完备 | PASS（YS-05/YS-06） |
| AC-6 | 两期变动与参数快败正确 | PASS（YS-07/YS-08） |
| AC-7 | 负向对照有效 | PASS（9 failed / exit 1，失败原因措辞差异已记录） |
| AC-8 | 三组测试精确全绿 | PASS（9 / 210 / 235，含版本与 40 位 `local_sha`） |
| AC-9 | 双绿评审门槛 | 本地侧已绿；云端侧见第 7 节，评审以 PR 最新 `head` 为准 |
| AC-10 | 脱敏与合并规范 | PASS（提交身份 `hermes <hermes@local>`；报告无私网 IP / 私有路径 / 个人邮箱 / 凭据；未合并 PR） |

## 10. 评审意见修订记录（round-01 内 REVISE）

评审方（agy）首轮裁决 `REVISE`，列出 1 项必须修复与 4 项建议。处理如下：

**必须修复（已修，commit `6610ec5`）**

评审指出 `YieldSpreadStore._merge()` 的观测载荷比较有两处叠加错误：① `seen[5:9]` 切片右移一位，取到的是 `(source_locator, value, observation_date, object_name)`，漏掉 `status` 又混入 `object_name`；② `seen[6]` 存原始 `value`，而 `payload[2]` 是 `_canonical_float(value)`，形态不同永不相等。后果是两个批次只要出现相同观测键（即使载荷 100% 一致，甚至同一批次重复传入）必然误抛 `OBSERVATION_CONFLICT`，违反 plan §4.2 的合并契约。

修订内容：
- 参照 `ViewStore` / `SafeStore`，新增独立映射 `obs_payloads` 存放规范化载荷，仅比较 `payload`；
- `YS-09` 增加幂等去重断言：同一批次重复传入、以及跨批次同键同载荷，`load()` 均须成功且 `obs` 行数为 1；
- `YS-08` 补齐 `strict=True` 断言（`BASE_OBSERVATION_MISSING` / `OBSERVATION_MISSING` / `CALENDAR_UNCOVERED` / `OBSERVATION_WITHDRAWN`），与 plan 第 6 节断言要点对齐；
- `CALENDAR_UNCOVERED` 的 `blocker_detail` 改用 `exc.message`，去掉与 `blocker_code` 重复的错误码前缀。

**建议项处理**

| 建议 | 处理 |
|---|---|
| 补 `strict=True` 断言 | 已采纳（见上） |
| `blocker_detail` 去重前缀 | 已采纳（见上） |
| 延迟导入改 `importlib` 以对上 plan 的 `ModuleNotFoundError` | 未采纳。agy 已裁定该差异**不构成缺陷**（`ModuleNotFoundError` 是 `ImportError` 子类，`from ... import` 形式必然抛 `ImportError`），负向对照的条数与退出码均已达标，改动只会引入无意义的测试扰动 |
| 云端日志需带凭据抽查 | 属负责人动作，见第 7 节与第 12 节 |

**修订后复测**（`local_sha = 6610ec5294d5167fb5f0b912feb61d7d450ef915`）

| 范围 | 结果 | exit |
|---|---|---|
| 定向 `tests/test_rmb_fx_yield_spread.py` | **9 passed** | 0 |
| `tests/test_rmb_fx_*.py` | **210 passed** | 0 |
| `tests/` | **235 passed** | 0 |
| 负向对照（模块移除） | **9 failed** | 1 |

## 11. 未运行项与阻塞项

- 未运行：生产数据装载、镜像重建、部署、上游抓取、`report.snapshot` 拼装（均为非目标）。
- 未开启 `round-02`；未合并 PR。
- 阻塞项：无（评审必须修复项已在本轮内闭环，待复审）。
