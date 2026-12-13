# 20261211-rmbfx-t2-001

目标：在 `fx_monthly.py` 与 `gates.py` 落地 T2（先定观测日再按时点选版、同刻业务字段比对、序列口径与自算可比性门禁）。

## P1 修正 `FxStore.get()` 候选筛选顺序（先定观测日再按时点选版）
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` 中的 `FxStore.get(self, series_id, month, *, as_of=None, require_observation=False)`（可提取 `_payload_signature(row)` 辅助函数）
- 新增/沿用错误码：沿用既有错误码 `FX_AVAILABLE_AT_AMBIGUOUS`、`OBSERVATION_MISSING`、`CALENDAR_UNCOVERED`
- 动作：
  1. 修正当前 `FxStore.get()` 中“先在全月 `rows` 上取 `rows[0]['available_at_iso']` 做同刻歧义判定、然后再筛 `observed_date == expected`”的倒置顺序：
     - 先调用 `expected = self.expected_observation(series_id, month)` 锁定应有观测日；
     - 从截至 `as_of` 可见的 `rows` 中**先**筛出 `on_date = [r for r in rows if r["observed_date"] == expected]`；若 `not on_date`，立即走 `self._observation_missing(...)`（不再受其他观测日的候选影响）；
     - 再按 `on_date[0]` 的 `available_at_iso` 确定应有观测日上的最新可用时点 `latest`（先定观测日，再按时点选版）；
     - 在选定时点 `latest` 上收集同刻候选 `tied = [r for r in rows if datetime.fromisoformat(r["available_at_iso"]) == latest]`，比对完整业务载荷 `(r["value"], r["status"], r["observed_date"], r["instrument_kind"], r["quote_direction"], r["time_basis"], r["official_mom_pct"])`；若 `len(payloads) > 1`，抛出 `ViewError("FX_AVAILABLE_AT_AMBIGUOUS", ...)`（同时捕获应有观测日上的同刻值/状态/方向/口径冲突，以及“同刻同值但 `observed_date` 不同”的候选冲突，且不被更晚时点的无关非应有观测日记录掩盖）。
- 命令：`python -c "import inspect; from src.domains.rmb_fx.fx_monthly import FxStore; print(inspect.getsource(FxStore.get))"`（在修改 `fx_monthly.py` 后自检选版与歧义检查顺序）
- 期望：
  - 当 `expected = 2026-10-30` 在 `11-02 09:30` 有两条同刻冲突候选、且 `10-29` 在更晚 `11-03 09:30` 有一条单版记录时，`store.get(USDCNY, OCT, as_of=11-10)` 不再被 `11-03` 的 `10-29` 记录掩盖，抛出 `ViewError` 且 `exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"`。
  - 当 `expected = 2026-10-30` 在 `11-02 09:30` 有唯一合法记录、而 `10-29` 在更晚 `11-03 09:30` 存在两条同刻冲突记录时，`store.get(USDCNY, OCT, as_of=11-10)` 正常返回 `10-30` 的记录，不被非应有观测日噪音阻断。
  - “同刻同值但 `observed_date` 不同”与“同刻同值同观测日但 `quote_direction`/`time_basis` 不同”的候选均抛出 `ViewError` 且 `exc.value.code == "FX_AVAILABLE_AT_AMBIGUOUS"`。

## P2 落地单序列口径校验与 `INDEX_LEVEL` 行门禁收紧（保留原始报价语义）
- 修改文件与函数：
  1. `src/domains/rmb_fx/gates.py` → `check_fx_price_row(row: FxPriceMonthEnd)`
  2. `src/domains/rmb_fx/fx_monthly.py` → 新增 `CODE_FX_BASIS_MISMATCH = "FX_BASIS_MISMATCH"` 与 `_validate_series_basis(rule: SeriesRule, row: Mapping[str, Any]) -> None`，并在 `FxStore.get()` 返回前对选中行 `row = on_date[0]` 调用
- 新增/沿用错误码：
  - `fx_monthly.py` 新增 `FX_BASIS_MISMATCH`（沿用 `FX_*` / `*_MISMATCH` 风格）；
  - `gates.py` 沿用既有 `FX_KIND_CONFLICT`。
- 动作：
  1. 在 `gates.check_fx_price_row()` 的 `kind is InstrumentKind.INDEX_LEVEL` 分支中，除已有 `quote_direction is not None` 拦截外，新增校验：若 `row.time_basis is not None`，抛出 `GateError("FX_KIND_CONFLICT", "index_level 不得携带双边收盘 time_basis")`。
  2. 在 `fx_monthly._validate_series_basis(rule, row)` 中校验选中行是否符合该序列在 `RULES[series_id]` 中登记的口径：
     - `row["instrument_kind"] == rule.instrument_kind`，否则抛出 `ViewError(CODE_FX_BASIS_MISMATCH, ...)`；
     - 若 `rule.instrument_kind == "bilateral_rate"`：`row["quote_direction"]` 必须为 `"cny_per_usd"` 或 `"usd_per_cny"`，且 `row["time_basis"] == rule.time_basis`（如 `fx.usd_cny` 须为 `"16:30 CST closing"`，`fx.usd_cnh` 须为 `"17:00 HKT closing"`），否则抛出 `ViewError(CODE_FX_BASIS_MISMATCH, ...)`；
     - 若 `rule.instrument_kind == "index_level"`（`cfets.rmb_index`）：`row["quote_direction"] is None` 且 `row["time_basis"] is None`，否则抛出 `ViewError(CODE_FX_BASIS_MISMATCH, ...)`。
  3. 对合法双边报价（包括 `usd_per_cny` 与 `cny_per_usd`）继续原样返回 `value`、`quote_direction`、`time_basis`，绝不倒数、不改写。
- 命令：`python -c "from src.domains.rmb_fx.fx_monthly import CODE_FX_BASIS_MISMATCH, _validate_series_basis; print(CODE_FX_BASIS_MISMATCH)"`（在修改后自检导出常量与校验函数）
- 期望：
  - `check_fx_price_row` 对 `INDEX_LEVEL` 附带 `time_basis` 时抛出 `GateError` 且 `exc.value.code == "FX_KIND_CONFLICT"`。
  - `fx.usd_cny` 携带离岸收盘口径 `"17:00 HKT closing"` 或 `index_level` 时，`FxStore.get()` 抛出 `ViewError` 且 `exc.value.code == "FX_BASIS_MISMATCH"`。
  - `cfets.rmb_index` 若库内行带非空 `quote_direction` 或 `time_basis`，`FxStore.get()` 抛出 `ViewError` 且 `exc.value.code == "FX_BASIS_MISMATCH"`；合法 `CFETS` 维持 `quote_direction is None` 与 `time_basis is None`。
  - `fx.usd_cnh` 带 `usd_per_cny` 与 `1.0 / 7.15` 时原样返回，不做倒数换算。

## P3 落地自算可比性校验门禁（同序列、同取价口径、同报价方向才可自算）
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` → 新增 `check_fx_comparable(base: Mapping[str, Any], target: Mapping[str, Any]) -> None`（并导出到 `__all__`，供后续 T3 自算环比调用）
- 新增/沿用错误码：沿用 P2 新增错误码 `FX_BASIS_MISMATCH`
- 动作：
  1. 实现 `check_fx_comparable(base, target)`，在两期（如基期与当期）进行自算比较/环比前强制校验口径一致：
     - 校验 `base.get("series_id") == target.get("series_id")`（禁止跨序列混算）；
     - 校验 `base.get("instrument_kind") == target.get("instrument_kind")`；
     - 校验 `base.get("calendar_version") == target.get("calendar_version")`；
     - 校验 `base.get("time_basis") == target.get("time_basis")`（禁止不同取价时间口径混算）；
     - 若 `instrument_kind == "bilateral_rate"`：校验两端 `quote_direction` 均非空且 `base.get("quote_direction") == target.get("quote_direction")`（禁止基期 `cny_per_usd` 与当期 `usd_per_cny` 未统一方向直接自算，也不自动倒数）；若 `instrument_kind == "index_level"`：校验两端 `quote_direction` 均为 `None`。
     - 任一项不一致，立即抛出 `ViewError(CODE_FX_BASIS_MISMATCH, ...)`，在消息中明确指出冲突字段与两端取值。
- 命令：`python -c "from src.domains.rmb_fx.fx_monthly import check_fx_comparable; print(check_fx_comparable.__name__)"`
- 期望：
  - 同序列、同 `calendar_version`、同 `time_basis`、同 `quote_direction` 的两期观测调用 `check_fx_comparable(base, target)` 正常通过；`cfets.rmb_index` 两期（`quote_direction=None`、`time_basis=None`）亦正常通过。
  - 跨序列（`fx.usd_cny` vs `fx.usd_cnh`）、跨方向（`cny_per_usd` vs `usd_per_cny`）、跨取价口径（`16:30 CST closing` vs `17:00 HKT closing`）、跨类型（`bilateral_rate` vs `index_level`）调用 `check_fx_comparable(base, target)` 均抛出 `ViewError` 且 `exc.value.code == "FX_BASIS_MISMATCH"`。

## P4 补齐 T2 测试用例、负向对照与隔离全量回归
- 修改文件与函数：
  1. `tests/test_rmb_fx_gates_strict.py` → 在 `test_index_level_row_rules`（或新增 `test_index_level_rejects_time_basis`）中补充 `INDEX_LEVEL` 携带 `time_basis` 被 `FX_KIND_CONFLICT` 拒绝的断言；
  2. `tests/test_rmb_fx_fx_monthly.py` → 新增以下 T2 测试函数（保留既有 13 条用例断言不放宽）：
     - `test_expected_date_selected_before_available_at_ordering`（含：应有观测日冲突不被更晚无关日记录掩盖 + 无关日冲突不阻断应有观测日清晰报价）；
     - `test_same_instant_same_date_different_direction_or_time_basis_rejected`（同刻同值同观测日但 `quote_direction` 或 `time_basis` 不一致 → `FX_AVAILABLE_AT_AMBIGUOUS`）；
     - `test_series_basis_mismatch_is_blocked`（`USDCNY` 混入 `17:00 HKT closing`、以及 `CFETS` 注入 `quote_direction`/`time_basis` → `FX_BASIS_MISMATCH`）；
     - `test_check_fx_comparable_blocks_cross_series_direction_or_time_basis`（验证同口径通过，跨序列/跨方向/跨取价口径/跨类型均抛 `FX_BASIS_MISMATCH`，不自动倒数）。
- 新增/沿用错误码：无
- 命令（隔离容器内运行，沿用 T1 验证过的环境变量与通配符写法）：
  `docker run --rm --network none -v <HOME> -w /workspace -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"`
- 期望：
  - 先跑负向对照：在仅应用 T2 测试（未改 T2 源码）的 T1 克隆状态下运行新测试，上述新增用例按预期失败（如筛选顺序倒置漏报冲突、缺少 `FX_BASIS_MISMATCH`/`check_fx_comparable`、`INDEX_LEVEL` 未拒 `time_basis`）；
  - 合入 P1–P3 源码改动后，全量 15 个测试文件（T1 的 182 条 + T2 新增用例）全部通过（0 failed、0 skipped），并在 `report.md` 按文件分项给出精确计数汇总。

## 验收
以下验收判据均**由执行方（Hermes）在隔离测试环境实测并贴出原样输出**，方案方不做任何通过假设：
1. `git status` 显示工作区仅修改 `src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/gates.py`、`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_gates_strict.py`（均在隔离 clone 内），未触及生产目录与无关文件。
2. 实测 `pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_gates_strict.py` 全部通过（0 failed、0 skipped），且实测证明：
   - 先定观测日再按时点选版：应有观测日上的同刻冲突不被更晚非应有观测日记录掩盖，无关观测日冲突也不阻断应有观测日清晰报价；
   - 同 `available_at` 候选比对覆盖 `observed_date`、`quote_direction`、`time_basis` 等业务字段，且“同刻同值但观测日不同”保持拒绝（`FX_AVAILABLE_AT_AMBIGUOUS`）；
   - 原始报价语义原样保留（`quote_direction`、`time_basis`、原值不倒数不改写；`CFETS` 无 `quote_direction` 且无 `time_basis`）；
   - 序列口径不匹配与跨序列/跨方向/跨取价口径自算均被 `FX_BASIS_MISMATCH`（及行级 `FX_KIND_CONFLICT`）阻断。
3. 实测负向对照：T2 新增用例在未合入 P1–P3 代码变更的 T1 基线上确实失败，合入后全部转绿。
4. 实测全量 `pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py` 全部通过，按 15 个文件分项计数汇总零失败、零跳过，且 `git diff` 未放宽任何既有测试断言。

## 禁区
- 严禁修改、checkout、merge、apply、add、stash 或清理生产目录 `<APP_CONFIG>`，保持其 44 个未跟踪文件原状。
- 严禁重建 Docker 镜像或修改 `requirements.txt`（不得引入 pytz、pyarrow 等新依赖）。
- 严禁接入 `reports.py`、调度逻辑或挂接任何生产数据（测试只能使用合成夹具）。
- 严禁将 D6/D7 或后续 T3（9 月基期 / 10 月环比 / Flash 阻断报告）混入本任务。
- 严禁回写 `plan.md` / `feedback.md` 以外的任务协调文件；PC 端不写 `state.json`、`report.md`、`artifacts/`。

## 失败处理
- 任一 P 步骤失败立即停止，保持隔离现场，将原样命令输出与错误堆栈写入 `report.md` 并标记 `blocked` 或失败状态。
- 严禁通过放宽测试断言、删除既有用例或跳过失败测试来凑通过。
- 若 P1–P3 修改导致既有 182 条测试出现回归，立即停止并保留现场 diff 供 `feedback.md` 复审，不自动回滚或擅自改用替代方案。

## 依赖
- 需要 T1 已完成的隔离测试仓库 clone（`<HOME>`）及只读挂载环境。
- 需要冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（启动时须传 `-e PYTHONPATH=/workspace`）。
- 无需外部网络，无需任何凭据或生产配置。