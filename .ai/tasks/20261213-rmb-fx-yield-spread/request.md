# 规划请求：中美 10Y 利差与双序列共同观测日门禁（任务 B）

- **任务 ID**：`20261213-rmb-fx-yield-spread`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `d414be07dc7bf4319d3642d933a710ee84c8c828`
- **任务分支与 PR 目标**：`feat/rmb-fx-yield-spread` → `main`
- **预期流程**：`agy` 规划（`plan.md`）→ `Hermes` 实现（`report.md`）→ `agy` 评审（`review.md`）→ 负责人保留 merge commit 合并

---

## 1. 背景与已有基线

- 仓库 `contracts.py` 与 `parquet_batch.py` 已完整支持 `macro.observation`（含 `observation_date: DATE`）与 `ref.trading_calendar` 两类 Canonical 批次，且 `Unit` 已定义 `PCT` 与 `BP`（`bp` 仅用于利差派生值）。
- 历史规范《Phase 1a 实施计划》第 3 节 #4 验收项（共同观测日缺报价：日历确定当月最后一个共同观测日，中债 10Y 有值、美债 10Y 该日缺 → 报 `OBSERVATION_MISSING`，不得回填前一日或错日配对；日历不覆盖报 `CALENDAR_UNCOVERED`）尚未落地。

---

## 2. 目标与核心业务要求

新增独立隔离模块 `src/domains/rmb_fx/yield_spread.py`（消费已发布的 `macro.observation` 与 `ref.trading_calendar` Parquet 批次，经 `load_batch()` 校验加载），实现：

1. **双序列共同观测日门禁（`common_observation_date`）**
   - 分别校验两条序列在各自 `calendar_version` 下对该自然月的**连续日历覆盖**（区间合并，同月断档或版本缺失即 `CALENDAR_UNCOVERED`）。
   - 计算该月最后一个**两侧同时 `expected_value=True`** 的日期作为共同观测日；若该月无任何共同应有交易日，亦报 `CALENDAR_UNCOVERED`。
2. **同观测日、同 `as_of` 选版与防错配门禁**
   - 先锁定共同观测日，再按同一截止时刻 `as_of`（缺省 `month_window(month).cutoff`，无时区抛 `AS_OF_NAIVE`）分别对两侧选版。
   - **严格禁止错日配对与前日回填**：仅认该共同观测日的有效报价；任一侧在该日无可见报价 → 阻断 `OBSERVATION_MISSING`（不得借前一交易日，也不得把中国 10-30 配美国 10-29）。
   - 任一侧为 `withdrawn` / `suppressed` / 非有限数值 / 同 `available_at` 载荷歧义 → 按既有口径阻断或抛显式错误，绝不复活旧值、绝不补零。
3. **单期利差派生（`monthly_spread()`）**
   - 两侧输入为 `pct`（例如 `2.15` 表示 `2.15%`），输出 `cn_yield_pct`、`us_yield_pct`、`spread_pct = cn_yield_pct - us_yield_pct`、`spread_bp = spread_pct * 100.0`（`unit = "bp"`、`spread_formula = "cn_10y - us_10y"`、`spread_source = "computed:macro.observation"`）。
   - 支持 `strict=False`（返回结构化 `spread_status="blocked"` + `blocker_code`/`blocker_detail`）与 `strict=True`（抛 `ViewError`）。
4. **两期利差变动派生（`compute_spread_change()`）**
   - 利差本身可正可负或为零，统一用差值 `spread_change_bp = current_spread_bp - base_spread_bp`（不做百分比）。
   - 缺省 `as_of=None` 统一收敛到报告月 `month_window(month).cutoff`；归一化后 `base_start >= curr_start` 立即以参数错误快速失败（不受 `strict` 影响）。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的待决项（附建议默认值）

| 编号 | 待决项 | 建议默认值 |
|---|---|---|
| D-1 | 默认序列与日历版本常量 | `CN10Y = "yield.cn_10y"`（`cal-cn-bond-2026`）、`US10Y = "yield.us_10y"`（`cal-us-tsy-2026`） |
| D-2 | 日频收益率在 `macro.observation` 的行匹配口径 | 严格要求 `period_start == period_end == common_date` 且 `observation_date == common_date`（防止月均行混入日点位） |
| D-3 | 利差方向约定 | 固定 `cn_10y - us_10y`（中美利差，倒挂为负 bp），返回体显式携带 `spread_formula` |

---

## 4. 范围、非目标与验收门槛

- **允许改动路径**：仅新增 `src/domains/rmb_fx/yield_spread.py`、`tests/test_rmb_fx_yield_spread.py` 及本轮 `.ai/tasks/20261213-rmb-fx-yield-spread/round-01/` 交接文档。
- **非目标**：不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`view.py`、`monthly.py`、`safe_view.py`、`fx_monthly.py`、`requirements.txt`、`.github/workflows/ci.yml`；不挂载生产数据、不重建镜像、不部署。
- **验收要点**：
  - 全部使用合成夹具离线可测，含负向对照（未实现前新增用例全失败）；
  - 覆盖：正常共同观测日与利差计算（含倒挂负 bp）、两侧交易日错开时选最后一个共同日、一侧在共同日缺报价不回填不错配、任一侧日历断档或无共同日 `CALENDAR_UNCOVERED`、撤回/屏蔽/同刻歧义阻断、两期利差变动（含符号翻转与缺省 `as_of` 同截面收敛、非法 `base_month` 快速失败）；
  - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。
