# 20261211-rmbfx-t1-001

目标：在 `fx_monthly.py` 落地 T1 日历覆盖门禁，将 `CALENDAR_UNCOVERED` 与 `OBSERVATION_MISSING` 严格分离并补齐隔离测试与回归验证。

## P1 加固序列级日历覆盖连续性与版本隔离检查
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` 中的 `FxStore.expected_observation(self, series_id, month)`
- 新增/沿用错误码：不新增自造错误码，沿用已登记错误码 `CALENDAR_UNCOVERED`（以及 `UNKNOWN_SERIES`）
- 动作：
  1. 将 `FxStore.expected_observation()` 当前仅取 `SELECT min(coverage_start), max(coverage_end) FROM cal WHERE series_id = ? AND calendar_version = ?` 的范围判断，改为拉取该 `(series_id, rule.calendar_version)` 全部去重的 `(coverage_start, coverage_end)` 区间，按起止排序并合并重叠或首尾相接区间（`next_start <= cur_end + timedelta(days=1)`）；仅当存在某个合并后的连续区间完整包含 `[window.period_start, window.period_end]` 时才放行，否则抛出 `ViewError("CALENDAR_UNCOVERED", ...)`（消除两段不连续批次在中间月份留下空洞却被 `min..max` 放行的缺陷）。
  2. 保持仅按当前序列自身的 `rule.calendar_version` 查询 `expected_value=True` 的月末最后交易日，确保不同序列（如 `fx.usd_cny` 的 `cal-cny-2026` 与 `fx.usd_cnh` 的 `cal-cnh-2026`）不共享日历也不共享月末日期。
- 命令：`python -c "import inspect; from src.domains.rmb_fx.fx_monthly import FxStore; print(inspect.getsource(FxStore.expected_observation))"`（在按上述逻辑修改 `src/domains/rmb_fx/fx_monthly.py` 后自检函数实现）
- 期望：
  - 日历仅覆盖 `2026-01-01..2026-06-30` 与 `2026-11-01..2026-12-31` 时，查询 `2026-09` 抛出 `ViewError` 且 `exc.value.code == "CALENDAR_UNCOVERED"`。
  - 仅加载 `fx.usd_cny` 或错误 `calendar_version`（如 `cal-cnh-2025`）的日历时，查询 `fx.usd_cnh` 抛出 `ViewError` 且 `exc.value.code == "CALENDAR_UNCOVERED"`。
  - 同一报告月 `2026-10` 下，`expected_observation("fx.usd_cny", date(2026, 10, 1)) == date(2026, 10, 30)`，而 `expected_observation("fx.usd_cnh", date(2026, 10, 1)) == date(2026, 10, 29)`，断言至少两个序列的应有观测日不同（`cny != cnh`）。

## P2 落地 `OBSERVATION_MISSING` 编码并与 `CALENDAR_UNCOVERED` 分离
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` 中的 `FxStore.get(self, series_id, month, *, as_of=None, require_observation=False)`（并可在模块顶层定义常量 `CODE_CALENDAR_UNCOVERED = "CALENDAR_UNCOVERED"`、`CODE_OBSERVATION_MISSING = "OBSERVATION_MISSING"`）
- 新增/沿用错误码：在运行路径正式落地已登记错误码 `OBSERVATION_MISSING`（当前仅存在于模块 docstring 与 `HANDOFF.md`，代码中尚未实际发出），与 `CALENDAR_UNCOVERED` 严格分离
- 动作：
  1. 在 `FxStore.get()` 中先调用 `self.expected_observation(series_id, month)`；日历不覆盖时仍立即抛出 `ViewError("CALENDAR_UNCOVERED", ...)`。
  2. 当日历覆盖且存在应有观测日 `expected`，但截至 `as_of` 无可见记录（`not rows`）或仅有非 `expected` 交易日的报价（`not on_date`）时：
     - 默认（`require_observation=False`）保持向后兼容，返回 `state == "missing"`、`value is None`、`observed_date is None`、`expected_observed_date == expected.isoformat()`，并显式附带 `"error_code": "OBSERVATION_MISSING"` 及不回填原因说明；
     - 当传入 `require_observation=True` 时，直接抛出 `ViewError("OBSERVATION_MISSING", ...)`（错误消息包含 `series_id`、应有观测日 `expected` 及"不回填/不借用"说明）。
  3. 当 `on_date[0]["status"] == "withdrawn"` 时保持返回 `state == "withdrawn"`、`value is None`、`error_code: None`（`require_observation=True` 也不得将其混报为 `OBSERVATION_MISSING` 或复活旧值）。
- 命令：`python -c "import inspect; from src.domains.rmb_fx.fx_monthly import FxStore; print(inspect.getsource(FxStore.get))"`（在按上述逻辑修改 `src/domains/rmb_fx/fx_monthly.py` 后自检函数签名与分支）
- 期望：
  - 日历未覆盖时，`store.get(...)`（无论 `require_observation` 为 `False` 或 `True`）均抛出 `ViewError` 且 `exc.value.code == "CALENDAR_UNCOVERED"`。
  - 日历覆盖但缺 `expected_observed_date` 报价时：`store.get(..., require_observation=False)` 断言 `got["state"] == "missing"`、`got["error_code"] == "OBSERVATION_MISSING"`、`got["value"] is None`；`store.get(..., require_observation=True)` 断言抛出 `ViewError` 且 `exc.value.code == "OBSERVATION_MISSING"`。
  - 有值、撤回（`withdrawn`）、屏蔽（`suppressed`）时 `got.get("error_code") is None`。

## P3 新增并强化 T1 日历覆盖与缺报价隔离测试
- 修改文件与函数：`tests/test_rmb_fx_fx_monthly.py` 中的 `test_missing_quote_does_not_backfill_or_borrow`（扩展）以及新增 `test_calendar_coverage_gap_and_version_isolation_uncovered`、`test_calendar_uncovered_vs_observation_missing_separated`、`test_withdrawn_does_not_resurrect_or_backfill_prior_day`
- 新增/沿用错误码：无新增错误码，测试直接断言 `CALENDAR_UNCOVERED` 与 `OBSERVATION_MISSING`
- 动作：
  1. 在 `test_expected_observation_dates_are_per_series` 基础上保持断言 `fx.usd_cny`（`2026-10-30`）与 `fx.usd_cnh`（`2026-10-29`）应有观测日不同，且各自 `calendar_version` 不同。
  2. 新增 `test_calendar_coverage_gap_and_version_isolation_uncovered`：构造 `2026-01-01..2026-06-30` 与 `2026-11-01..2026-12-31` 两段不连续日历，以及仅含 `cal-cnh-2025`（非 `cal-cnh-2026`）的日历，分别断言抛出 `ViewError` 且 `exc.value.code == "CALENDAR_UNCOVERED"`。
  3. 强化 `test_missing_quote_does_not_backfill_or_borrow` 与新增 `test_calendar_uncovered_vs_observation_missing_separated`：
     - 在缺报价夹具中明确放入 `fx.usd_cny` **前一交易日 `2026-10-29` 的有效报价**（`7.1000`，`reported`），同时放入另一市场 `cfets.rmb_index` 在 `2026-10-30` 的有效报价（`103.77`）及 `fx.usd_cnh` 在 `2026-10-29` 的有效报价（`7.1500`）；
     - 断言 `store.get(USDCNY, OCT, as_of=...)` 返回 `state == "missing"`、`error_code == "OBSERVATION_MISSING"`、`value is None`、`observed_date is None`、`"no backfill" in got["reason"]`（证明未回填 `7.1000`，也未借 `103.77`/`7.1500`）；
     - 断言 `store.get(USDCNY, OCT, as_of=..., require_observation=True)` 抛出 `ViewError` 且 `exc.value.code == "OBSERVATION_MISSING"`，并与未覆盖月份 `date(2027, 3, 1)` 抛出的 `CALENDAR_UNCOVERED` 明确区分。
  4. 新增 `test_withdrawn_does_not_resurrect_or_backfill_prior_day`：在包含 `2026-10-29` 有效报价、`2026-10-30` 初版报价与更晚 `2026-10-30` 撤回记录的夹具上，断言返回 `state == "withdrawn"`、`value is None`、`release_id == "rel_cny_wd"`（既不复活初版报价也不回填前一交易日）。
- 命令：`pytest -q tests/test_rmb_fx_fx_monthly.py`
- 期望：
  - `tests/test_rmb_fx_fx_monthly.py` 原有全部用例与上述新增/强化用例全部通过（0 failed、0 skipped），无任何断言被放宽。

## P4 隔离全量回归与负向对照验证
- 修改文件与函数：只读运行，不修改业务代码
- 新增/沿用错误码：无
- 动作：
  1. 在隔离 clone 上对全套 `rmb_fx` 测试执行回归，确认本次改动未破坏已有 173 条测试。
  2. 记录负向对照证据：确认在未合入 P1/P2 改动前的基线（`dbb95eb`）上，断档日历测试与 `OBSERVATION_MISSING` 断言会按预期失败，合入后全部转绿。
- 命令：`pytest -v tests/test_rmb_fx_*.py`
- 期望：15 个测试文件（原有 173 条用例 + 本任务新增用例）全部通过，并在 `report.md` 中按文件分项给出精确计数（例如 `a+b+...=total` 形式）。

## 验收
以下验收判据均**由执行方（Hermes）在隔离测试环境实测并贴出原样输出**，方案方不做任何通过假设：
1. `git status` 显示工作区仅修改 `src/domains/rmb_fx/fx_monthly.py` 与 `tests/test_rmb_fx_fx_monthly.py`（隔离 clone 内），未触及生产目录与无关文件。
2. 实测 `pytest -q tests/test_rmb_fx_fx_monthly.py` 全部通过（0 failed、0 skipped），输出中明确包含：
   - 至少两个序列（`fx.usd_cny` vs `fx.usd_cnh`）的应有观测日不同（`2026-10-30` vs `2026-10-29`）；
   - `CALENDAR_UNCOVERED` 与 `OBSERVATION_MISSING` 错误码严格分开（含日历断档/版本隔离用例）；
   - 缺报价用例含前一交易日有效报价及另一市场报价，实测不回填、不借值；
   - 撤回用例含前一交易日与初版报价，实测不复活、不回填。
3. 实测负向对照：针对 P1 断档覆盖与 P2 `OBSERVATION_MISSING` 的新增测试在 `dbb95eb` 基线上确实失败，合入 P1/P2 实现后全部通过。
4. 实测全量 `pytest -v tests/test_rmb_fx_*.py` 全部通过，按 15 个文件分项计数汇总零失败、零跳过，且 `git diff` 未放宽任何既有测试断言。

## 禁区
- 严禁修改、checkout、merge、apply、add、stash 或清理生产目录 `<APP_CONFIG>`，保持其 44 个未跟踪文件原状。
- 严禁重建 Docker 镜像或修改 `requirements.txt`（不得引入 pytz、pyarrow 等新依赖）。
- 严禁接入 `reports.py`、调度逻辑或挂接任何生产数据（测试只能使用合成夹具）。
- 严禁将 D6/D7 或后续 T2（候选筛选顺序与序列口径校验）、T3（基期/环比/Flash）混入本任务。
- 严禁回写 `plan.md` / `feedback.md` 以外的任务协调文件；PC 端不写 `state.json`、`report.md`、`artifacts/`。

## 失败处理
- 任一 P 步骤失败立即停止，保持隔离现场，将原样命令输出与错误堆栈写入 `report.md` 并标记 `blocked` 或失败状态。
- 严禁通过放宽测试断言、删除既有用例或跳过失败测试来凑通过。
- 若 P1/P2 修改导致原有 173 条测试出现回归，立即停止并保留现场 diff 供 `feedback.md` 复审，不自动回滚或擅自改用替代方案。

## 依赖
- 需要隔离测试仓库 clone（基线 `feat/rmb-fx-parquet-batches` @ `dbb95eb`）及只读依赖挂载。
- 需要容器内既有 Python 运行环境（`pytest`、`duckdb 1.5.5`）。
- 无需外部网络，无需任何凭据或生产配置。