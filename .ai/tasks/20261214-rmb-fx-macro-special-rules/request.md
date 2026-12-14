# 规划请求：宏观特例规则（`E` 频两段选版 / 1–2 月合并期 / 同比百分点与上期参考 / `macro.series` 登记）+ D2 复审 S-1/S-2 收口（Task D3）

- **任务 ID**：`20261214-rmb-fx-macro-special-rules`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `22318ffaeea14267fcdf1331fbb09bed655e0317`
- **任务分支与 PR 目标**：`feat/rmb-fx-macro-special-rules` → `main`
- **测试基线**：`tests/test_rmb_fx_fx_monthly.py` 34 / `tests/test_rmb_fx_report_snapshot.py` 30 / `tests/test_rmb_fx_*.py` 248 / `tests/` 273 passed
- **裁决边界**：仅用于离线代码与合成夹具测试，不构成生产变更授权；按 `D1 → D2 → D3 → D4 → D5` 顺序推进。

---

## 1. 背景与规范依据

对照《人民币汇率与外汇供求月报：统一实施规范》v1.0 §2、§4、§5、§6，目前宏观侧有 4 项规范能力尚未落地，同时 D2 复审（PR #12）留有 2 项非阻塞建议（S-1 / S-2），本轮一并收口：

1. **政策利率 `E` 频阶梯两段式选版**（规范 §2）：政策利率上下限以生效日建 `E` 频阶梯序列（`period_start = period_end = 生效日`），月末须采用两段式选版。
2. **1–2 月合并期隔离与显式展示**（规范 §2、§6）：合并值存 `[01-01, 02-28/29]` 完整区间，2 月单月位绝不混入合并期；仅在配置明确时展示对应累计序列并标注「1–2 月」。
3. **同比百分点变动与“未公布附带非本月上期参考”**（规范 §4、§5）：同比变化用百分点（`pp`）；`official` 宏观未公布时标待公布，可选附带注明“非本月值”的上期参考值且不参与当月归因（对接 D2 在 `report_snapshot.py` L758–760 预留的 `display_status` / `prior_reference` 槽位）。
4. **`macro.series` 元数据批次契约补齐**（规范 §2）：`contracts.py` 已定义 `MacroSeries`，但 `parquet_batch.py` 的 `SCHEMAS` 与 `publish.py` 的 `ROW_GATES` 尚未登记 `macro.series`。
5. **D2 复审遗留 S-1 / S-2 收口**：
   - **S-1**：`report_snapshot.py` `_collect_yield`（L566–606）在“当期 `spread_status == 'ok'` 含非有限浮点 + 基期 `change_status == 'blocked'` 为 `BASE_OBSERVATION_MISSING`（advisory）”时仍可能漏报 `OBSERVATION_INVALID` 阻断；
   - **S-2**：`report_snapshot.py` L921–922 的 `if not need_macro: macro_list = ()` 为冗余死代码。

---

## 2. 核心目标与业务要求

### 2.1 `E` 频政策利率阶梯两段式月末选版（`src/domains/rmb_fx/monthly.py`）
在 `MonthlyReport` 新增 `get_step_rate(self, series_id: str, month: date, *, as_of: datetime | None = None)`：
- `window = month_window(month)`，`cutoff = as_of or window.cutoff`（无时区抛 `MonthlyError("AS_OF_NAIVE", ...)`，采用 Python 侧带时区微秒精确比较 `available <= cutoff`）。
- 仅筛选 `period_start == period_end` 且 `period_start <= window.period_end` 的阶梯观测行（拒绝把整月区间行混入阶梯选版）。
- **第一段（按生效日选版并剔除撤回）**：按 `(series_id, period_start, period_end)` 分组，在每组内筛 `available_at <= cutoff`，检查最新 `available_at` 上多候选载荷一致性（不一致抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)`）；若该生效日最新可见版本状态为 `withdrawn`，则整点剔除该生效日（绝不复活同生效日旧值）。
- **第二段（取月末前最新生效记录）**：从第一段剩余节点中取 `period_start` 最大者（`<= window.period_end`）：
  - 若无剩余节点 → 返回 `STATE_MISSING`（`value=None`、`effective_date=None`）；
  - 若最新生效节点状态为 `suppressed` → **保留 `STATE_SUPPRESSED`，绝不回退到更早生效日**；
  - 若为 `reported` → 校验数值有限后返回 `STATE_VALUE` 及 `effective_date = period_start`。

### 2.2 1–2 月合并期隔离与显式读取（`src/domains/rmb_fx/monthly.py`）
- **单月位隔离保障**：既有 `MonthlyReport.get(series_id, date(year, 2, 1))` 保持只查 `[02-01, 02-28/29]`，新增专门边界用例验证 `01-01..02-28(29)` 合并期行绝不进入 2 月单月位。
- **显式合并期读取**：在 `MonthlyReport` 新增 `get_jan_feb_combined(self, series_id: str, month: date, *, as_of: datetime | None = None)`：
  - 仅接受 2 月入参（`month.month != 2` 抛 `MonthlyError("INVALID_COMBINED_MONTH", ...)`）；
  - 精确匹配 `period_start == date(year, 1, 1)` 且 `period_end == month_window(month).period_end`（自动适配平年 `02-28` 与闰年 `02-29`）；
  - 沿用 `available_at <= cutoff` 选版、`AVAILABLE_AT_AMBIGUOUS` 冲突检测与 `withdrawn`/`suppressed`/`missing` 三态规则，结果显式携带 `period_label = "1–2 月"`、`is_combined_period = True`、`period_start`、`period_end`。

### 2.3 同比百分点变化与未公布上期参考（`monthly.py` + `report_snapshot.py` 槽位激活）
1. **`MonthlyReport.compute_pp_change(series_id, month, *, base_month=None, as_of=None)`**：
   - 计算同比类宏观指标的两期百分点变化 `pp_change = current_value - base_value`（`unit = "pp"`，例如 `1.5% → 2.3%` 得 `+0.8 pp`）；
   - 缺省 `as_of=None` 统一收敛到 `month_window(month).cutoff`，`base_start >= curr_start` 快速失败（`BASE_MONTH_INVALID`），无时区抛 `AS_OF_NAIVE`；任一期缺失/撤回/屏蔽/非有限一律阻断，不补零不借值。
2. **`MonthlyReport.get_with_prior_reference(series_id, month, *, as_of=None, max_lookback_months=1)`**：
   - 在**同一 `cutoff`** 下先取当月值：
     - `STATE_VALUE` → `display_status = "reported"`、`prior_reference = None`；
     - `STATE_MISSING` → `display_status = "pending_release"`，向前最多回看 `max_lookback_months`（默认 1 个月）查找同 `cutoff` 下最近一期 `STATE_VALUE`；若找到则填入 `prior_reference = {"period_month": ..., "value": ..., "release_id": ..., "available_at": ..., "is_current_month": False, "excluded_from_attribution": True, "label": "非本月值"}`，否则 `prior_reference = None`；
     - `STATE_WITHDRAWN` / `STATE_SUPPRESSED` → `display_status` 分别记 `"withdrawn"` / `"suppressed"`，**`prior_reference` 恒为 `None`**（绝不用上期旧值掩盖撤回或屏蔽）。
3. **激活 `report_snapshot.py` 的 D3 预留槽位**：
   - 在 `_collect_macro()` 与 `_build_summary()` 中正式填充 `display_status` 与 `prior_reference`（仅 `official` 启用宏观时填充；`flash` 仍保持 `skipped`、`macro=None`）；
   - `official` 宏观缺当月值时仍走 `advisories` 不阻断发刊，但 `summary["macro"][sid]` 清晰给出 `display_status="pending_release"` 与带 `is_current_month=False`、`excluded_from_attribution=True` 标记的 `prior_reference`（若上月有可见值）。

### 2.4 `macro.series` 元数据列契约与行级门禁（`gates.py` / `publish.py` / `parquet_batch.py`）
- `gates.py` 新增 `check_macro_series_row(row: MacroSeries)`（校验必填文本字段非空，校验 `frequency`/`measure`/`unit`/`seasonal_adjustment` 枚举合法，支持 `Frequency.E`、`Measure.YTD_YOY_PCT`/`BALANCE`、`Unit.BP`）；
- `publish.py` `ROW_GATES` 登记 `"macro.series": check_macro_series_row`；
- `parquet_batch.py` `SCHEMAS` 补入 `"macro.series": {"v1": {...}}`（12 列精确对齐 `MacroSeries`；与 `ref.trading_calendar` 一致，不列入 `REQUIRES_RELEASE`，支持 `publish_parquet_batch` 与 `load_batch` 完整往返与列契约校验）。

### 2.5 D2 复审 S-1 / S-2 收口（`src/domains/rmb_fx/report_snapshot.py`）
- **S-1**：重构 `_collect_yield`（L566–606）的非有限浮点判定，将判定挪到 `candidates` 分类之后，按 `spread_res` 与 `change_res` 各自是否处于 `status == "ok"` 独立触发（只要任一 `ok` 侧含非有限浮点且 `blockers` 尚未含 `OBSERVATION_INVALID`，即强制追加 `OBSERVATION_INVALID` 进 `blockers` 阻断，同时保持载荷清洗为 `None`）；补一条「当期 `ok + NaN`、基期 `BASE_OBSERVATION_MISSING`」回归用例验证整份快照必须 `blocked`。
- **S-2**：删除 `report_snapshot.py` L921–922 冗余死代码 `if not need_macro: macro_list = ()`。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的待决项（附建议默认值）

| 编号 | 待决项 | 建议默认值 |
|---|---|---|
| D3-1 | D2 既有 `test_rmb_fx_report_snapshot.py` 中对 `display_status is None` / `prior_reference is None` 的旧占位断言衔接 | 在 `plan.md` 中先逐行检索受影响的 D2 占位断言并明确最小同步更新（例如原 `missing` 场景下 `display_status` 由占位 `None` 转为 `"pending_release"`），**严禁放宽任何门禁或删减既有断言覆盖面** |
| D3-2 | `get_step_rate` 与 `get_jan_feb_combined` 的返回结构 | 建议新增或扩展只读 dataclass（如 `StepRateValue` / `CombinedPeriodValue`，含 `to_json()`），不改变既有 `MonthlyValue` 与 `MonthlyReport.get()` 的签名和返回格式 |
| D3-3 | `get_with_prior_reference` 查找上期时遇到上期为 `AVAILABLE_AT_AMBIGUOUS` 的处理 | 仍抛出 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)` 并阻断 `official`（遵守规范 §5“报告选用输入无未解决版本冲突”），不静默跳过冲突版本 |
| D3-4 | `ViewStore` 对象范围 | 保持 `ViewStore` 只消费 `macro.observation` 的单职责隔离不变，本轮不把 `macro.series` 塞进 `ViewStore` |

---

## 4. 范围、非目标与验收门槛

- **允许改动路径**：
  - `src/domains/rmb_fx/monthly.py`
  - `src/domains/rmb_fx/gates.py`（仅新增 `check_macro_series_row` 及导出）
  - `src/domains/rmb_fx/publish.py`（仅 `ROW_GATES` 登记 `macro.series`）
  - `src/domains/rmb_fx/parquet_batch.py`（仅 `SCHEMAS` 与读写支持 `macro.series`）
  - `src/domains/rmb_fx/report_snapshot.py`（激活宏观 `display_status`/`prior_reference` 槽位 + S-1 修复 + S-2 删死代码）
  - `tests/test_rmb_fx_monthly.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_parquet.py`（或新增 `tests/test_rmb_fx_macro_rules.py`）
  - `.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/` 交接文档
- **非目标**：不修改 `contracts.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`view.py`、`requirements.txt`、`.github/workflows/ci.yml`；不实现 D4 离线渲染器与人工政策事件清单；不碰生产数据与镜像。
- **验收要点**：
  1. 含负向对照（未修源码前新增用例全失败，退出码 `1`）；
  2. `E` 频政策利率覆盖：正常月末取最新生效日、同生效日修订、最新生效日 `withdrawn` 剔除（不复活同日旧值并回退至上一有效生效日）、最新生效日 `suppressed` 保留状态不回退、整月区间行不混入、`AVAILABLE_AT_AMBIGUOUS` 报错；
  3. 1–2 月合并期覆盖：平年（`02-28`）与闰年（`02-29`）合并期正确读取并标「1–2 月」、非 2 月调用拒绝、**既有 2 月单月 `get()` 绝不误读合并期行**；
  4. 同比百分点变化验证 `1.5 → 2.3 = +0.8 pp`、缺省 `as_of` 同截面收敛、非法 `base_month` 快速失败、缺数/撤回/屏蔽阻断；
  5. `report_snapshot` 激活 `display_status` 与 `prior_reference`：当月未公布但上月有值时 `official` 仍 `ready` 且 `prior_reference` 带 `is_current_month=False`、`excluded_from_attribution=True`；撤回/屏蔽时 `prior_reference is None`；
  6. `macro.series` 完成 Parquet 发布/回读往返测试与非法枚举/空字段拒发测试；
  7. **S-1 回归验证**：「利差当期 `ok + NaN` + 基期 `BASE_OBSERVATION_MISSING`」整份快照必须 `blocked` 且带 `OBSERVATION_INVALID`；**S-2 核查**冗余死代码已移除；
  8. 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit；
  9. **执行报告规范**：`report.md` 的验收对照表必须严格逐条沿用 `plan.md` 原始 AC 编号，不得自行合并或重排编号。