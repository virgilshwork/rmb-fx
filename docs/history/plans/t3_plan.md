# 20261211-rmbfx-t3-001

目标：在 `fx_monthly.py` 落地 T3（9 月基期 / 10 月环比 / Flash 阻断门禁、自算与官方分字段分来源、日历与时点来源分级），完成本轮全量验收（不接 `reports.py`）。

## P1 扩展来源元数据存储并落地来源分级（合成夹具 vs 可核对来源）
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` → 扩展 `_REL_COLUMNS` 与 `FxStore._merge()`，新增 `classify_provenance(cal_basis: str | None, release_meta: Mapping[str, Any] | None) -> str` 与 `FxStore.provenance_table(self, series_ids, months, *, as_of=None) -> dict[str, list[dict]]`
- 新增/沿用错误码：不新增错误码
- 动作：
  1. 在 `FxStore` 的 `release` 表（`_REL_COLUMNS` 与 `FxStore._merge()`）补充入库 `source_url VARCHAR, raw_uri VARCHAR`（`Release` 对象已有该两字段，当前 `_merge` 未落入 `FxStore` 表中；需注意隔离库内新建表即可，不影响已有表结构或兼容测试）。
  2. 实现 `classify_provenance(cal_basis, release_meta)`，将每条序列月份的日历与发布时点来源明确划分为两档之一：
     - `"synthetic_fixture"`：日历 `basis` 含 `"synthetic"` / `"fixture"` / 仅通用占位（如 `"official calendar"` 无可核对出处），或 `release` 为合成占位（`source_url` 含 `example/`、`fixture`、`invalid`，或 `raw_uri` 以 `file://fixture/` 开头，或 `availability_basis == "first_seen"` 且无权威域名/校验出处）；
     - `"verifiable_source"`：`availability_basis` 为 `"verified_timestamp"` 或 `"verified_date_only"`，且 `source_url` 指向可核对官方来源（非 `example`/`fixture`/`invalid` 占位）、具备非空 `raw_sha256` 与 `raw_uri`，且日历 `basis` 非合成占位（明确注明真实日历出处）。
  3. 实现 `FxStore.provenance_table(series_ids, months, *, as_of=None)`，按 `"synthetic_fixture"` 与 `"verifiable_source"` 两栏分别汇总每个 `(series_id, month)` 的 `calendar_version`、`calendar_basis`、`release_id`、`availability_basis`、`available_at`、`source_url`、`raw_uri`。
- 命令：`python -c "from src.domains.rmb_fx.fx_monthly import classify_provenance, FxStore; print(classify_provenance.__name__, hasattr(FxStore, 'provenance_table'))"`
- 期望：
  - 合成夹具（如 `https://example/...`、`file://fixture/...`、`basis="official calendar"`）归入 `"synthetic_fixture"` 栏；
  - 带可核对出处（如 `https://www.chinamoney.com.cn/...`、`availability_basis="verified_timestamp"`、`raw_uri` 非 fixture、`basis="CFETS 银行间交易日历公告"`）归入 `"verifiable_source"` 栏；
  - 两栏严格分离、互不混列。

## P2 实现 `FxStore.compute_mom()`（9 月基期 / 10 月环比、分字段分来源与阻断）
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` → 新增常量 `CODE_BASE_OBSERVATION_MISSING = "BASE_OBSERVATION_MISSING"`、`CODE_OBSERVATION_WITHDRAWN = "OBSERVATION_WITHDRAWN"`、`CODE_OBSERVATION_SUPPRESSED = "OBSERVATION_SUPPRESSED"`、`CODE_BASE_VALUE_ZERO = "BASE_VALUE_ZERO"`，以及 `FxStore.compute_mom(self, series_id: str, month: date, *, base_month: date | None = None, as_of: datetime | None = None, strict: bool = False) -> dict`
- 新增/沿用错误码：
  - 新增 `BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`BASE_VALUE_ZERO`（沿用既有 `*_MISSING` / `*_WITHDRAWN` / `FX_*` 风格）；
  - 复用 T1/T2 的 `CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`FX_BASIS_MISMATCH`、`FX_AVAILABLE_AT_AMBIGUOUS`、`AS_OF_NAIVE`、`UNKNOWN_SERIES`。
- 动作：
  1. `base_month` 默认取 `month` 的上一自然月（如 `2026-10-01` → `2026-09-01`）。
  2. 先对 `base_month` 与 `month` 分别调用 `self.get(series_id, ..., as_of=as_of)`，自动前置执行 T1 日历覆盖门禁与 T2 候选筛选顺序及单序列口径校验。
     - 若任一端抛出 `AS_OF_NAIVE` 或 `UNKNOWN_SERIES` 直接向上抛出；若抛出 `CALENDAR_UNCOVERED` / `FX_BASIS_MISMATCH` / `FX_AVAILABLE_AT_AMBIGUOUS`：当 `strict=True` 时原样抛出，当 `strict=False` 时返回 `mom_status="blocked"`、`blocker_code=exc.code`、`self_mom_pct=None`、`self_mom_source=None`。
  3. 对已取到的 `base` 与 `current` 严格执行自算资格判定：
     - **分字段、分来源返回**：
       - `official_mom_pct` 与 `official_mom_source`（仅当 `current["state"] == "value"` 且 `instrument_kind == "index_level"` 且 `current["official_mom_pct"] is not None` 时填 `current["official_mom_pct"]` 与 `"official:cfets.announcement"`，否则均 `None`）；
       - `self_mom_pct` 与 `self_mom_source`（仅当允许自算时填 `((current["value"] - base["value"]) / base["value"]) * 100.0` 与 `"computed:fx.price_month_end"`，否则均 `None`）。
     - **阻断条件（不补零、不借值、不冒充）**：
       - 若 `base["state"] == "missing"`（含基期缺数或截至 `as_of` 尚不可见）→ `blocker_code = CODE_BASE_OBSERVATION_MISSING`；
       - 若 `current["state"] == "missing"` → `blocker_code = CODE_OBSERVATION_MISSING`；
       - 若任一端 `state == "withdrawn"` → `blocker_code = CODE_OBSERVATION_WITHDRAWN`；
       - 若任一端 `state == "suppressed"` → `blocker_code = CODE_OBSERVATION_SUPPRESSED`；
       - 两端均为 `"value"` 后，调用 T2 的 `check_fx_comparable(base, current)`（若不匹配 → `CODE_FX_BASIS_MISMATCH`，不倒数）；
       - 校验 `base["value"]` 与 `current["value"]` 均有限且 `base["value"] != 0.0`（若 `base["value"] == 0.0` → `blocker_code = CODE_BASE_VALUE_ZERO`，不补零、不除零）。
     - 任一阻断命中时：`self_mom_pct = None`、`self_mom_source = None`、`mom_status = "blocked"`；若 `strict=True` 则抛出 `ViewError(blocker_code, detail)`。
- 命令：`python -c "import inspect; from src.domains.rmb_fx.fx_monthly import FxStore; print(inspect.getsource(FxStore.compute_mom))"`
- 期望：
  - 9 月与 10 月同序列、同取价口径、同报价方向且基期非零时，`self_mom_pct == ((oct_val - sep_val) / sep_val) * 100.0`、`self_mom_source == "computed:fx.price_month_end"`、`mom_status == "ok"`；若为 `CFETS` 则同时保留官方 `official_mom_pct` 与 `official_mom_source` 分字段返回。
  - **官方环比存在但自算基期缺失**：`CFETS` 9 月缺失、10 月有值且 `official_mom_pct=0.55` 时，返回 `official_mom_pct == 0.55`、`official_mom_source == "official:cfets.announcement"`，同时 `self_mom_pct is None`、`self_mom_source is None`、`mom_status == "blocked"`、`blocker_code == "BASE_OBSERVATION_MISSING"`（官方值绝不冒充自算）。
  - 基期在 `as_of` 不可见、已撤回、零值、或口径/报价方向不匹配时，均返回 `self_mom_pct is None`、`mom_status == "blocked"`（`strict=True` 抛对应 `ViewError`）。

## P3 实现 `FxStore.flash_report()`（依赖环比被阻断即阻断 Flash 结论）
- 修改文件与函数：`src/domains/rmb_fx/fx_monthly.py` → 新增常量 `CODE_FLASH_BLOCKED = "FLASH_BLOCKED"` 及 `FxStore.flash_report(self, series_ids: Sequence[str], month: date, *, base_month: date | None = None, as_of: datetime | None = None, raise_on_block: bool = False) -> dict`，并更新 `__all__`
- 新增/沿用错误码：新增 `FLASH_BLOCKED`（沿用 `*_BLOCKED` 门禁命名风格）
- 动作：
  1. 校验 `series_ids` 非空，逐个调用 `self.compute_mom(sid, month, base_month=base_month, as_of=as_of, strict=False)`。
  2. 收集 `items = {sid: mom_res, ...}` 与 `blockers = [{"series_id": sid, "code": res["blocker_code"], "detail": res["blocker_detail"]} for sid, res in items.items() if res["mom_status"] != "ok"]`。
  3. 调用 `self.provenance_table(series_ids, [prev_month, curr_month], as_of=as_of)` 生成分栏来源明细 `"provenance": {"synthetic_fixture": [...], "verifiable_source": [...]}`。
  4. 若 `blockers` 非空：
     - `flash_status = "blocked"`、`conclusion = None`（**严禁输出任何依赖缺失/阻断环比的 Flash 结论，也不补零或用官方值顶替**）；
     - 若 `raise_on_block=True`，抛出 `ViewError(CODE_FLASH_BLOCKED, ...)`（消息包含阻断序列与对应 `blocker_code`）。
  5. 若全部 `series_ids` 的 `mom_status == "ok"`：
     - `flash_status = "ready"`、`conclusion` 包含各序列的 `level`（原值）、`self_mom_pct`（自算环比）与独立的 `official_mom_pct`（如有），各字段明确标注来源，绝不混用。
- 命令：`python -c "from src.domains.rmb_fx.fx_monthly import CODE_FLASH_BLOCKED, FxStore; print(CODE_FLASH_BLOCKED, hasattr(FxStore, 'flash_report'))"`
- 期望：
  - 任一依赖序列出现基期缺失/不可见/撤回/零值/口径不匹配/日历未覆盖时，`flash_report` 返回 `flash_status == "blocked"`、`conclusion is None`、`blockers` 含精确错误码；`raise_on_block=True` 抛出 `ViewError` 且 `exc.value.code == "FLASH_BLOCKED"`。
  - 保留“CFETS 官方环比存在（`0.55`）但 9 月基期缺失”场景：`flash_report([CFETS], OCT, ...)` 仍为 `flash_status == "blocked"`、`conclusion is None`，证明官方环比不能绕过自算基期门禁放行 Flash。
  - 当 9 月基期与 10 月均合法且同口径同方向时（如随着 `as_of` 推移基期变为可见），`flash_status == "ready"`、`conclusion` 正常产出且与 `provenance` 两栏同时返回。

## P4 补齐 T3 测试、负向对照与隔离全量回归（报告分栏注明来源）
- 修改文件与函数：`tests/test_rmb_fx_fx_monthly.py` → 新增以下 T3 测试函数（同时覆盖 9 月基期 + 10 月环比 + Flash + 来源分级，不放宽任何既有 17 条用例）：
  1. `test_sep_base_oct_mom_computed_and_official_separated`：9 月与 10 月 `USDCNY`、`USDCNH`（保持 `usd_per_cny` 同方向与 `17:00 HKT closing`）、`CFETS` 同口径同方向正常自算环比，断言 `self_mom_pct` 与 `official_mom_pct` 分字段、分来源，且 `flash_report` 返回 `flash_status == "ready"` 与正确数值。
  2. `test_official_mom_present_but_self_base_missing_blocks_flash`：保留并验证“CFETS `official_mom_pct=0.55` 存在、但 9 月基期缺失”用例——`official_mom_pct == 0.55` 保留、`self_mom_pct is None`、`self_mom_source is None`、`blocker_code == "BASE_OBSERVATION_MISSING"`、`flash_status == "blocked"`、`conclusion is None`、`raise_on_block=True` 抛 `FLASH_BLOCKED`。
  3. `test_base_invisible_withdrawn_zero_or_basis_mismatch_blocks_mom_and_flash`：覆盖四种阻断场景（9 月基期在 `as_of` 尚不可见，推后 `as_of` 后才就绪；9 月基期已撤回；9 月基期值为 `0.0`；9 月 `cny_per_usd` vs 10 月 `usd_per_cny` 口径/方向不匹配），分别断言 `BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`BASE_VALUE_ZERO`、`FX_BASIS_MISMATCH`，均不补零不倒数且阻断 Flash。
  4. `test_provenance_table_splits_synthetic_and_verifiable_sources`：在同一测试中分别构造“合成夹具”批次（`example/` + `file://fixture/` + `basis="official calendar"`）与“可核对来源”批次（官方域名 + `verified_timestamp` + 非 fixture `raw_uri` + 明确日历公告出处），断言 `provenance` 中 `"synthetic_fixture"` 与 `"verifiable_source"` 两栏严格分列且字段完整。
- 新增/沿用错误码：无
- 命令（隔离容器内运行）：
  `docker run --rm --network none -v <HOME> -w /workspace -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"`
- 期望：
  - 先做负向对照：在 T2 源码（无 T3 源码）上跑上述 4 条新增 T3 测试全部失败（`ImportError` / `AttributeError`）；
  - 合入 P1–P3 实现后，全量 15 个测试文件（T2 的 187 条 + T3 新增 4 条 = 191 条或按实际参数化计数）全部通过（0 failed、0 skipped）；
  - 执行方在 `report.md` 中新增**「来源分级分栏表（合成夹具 vs 可核对来源）」**，明确注明本轮（T1/T2/T3）测试中哪些日历和发布时点属于合成夹具、哪些具备可核对来源格式（或明确说明所有运行夹具均为合成构造、仅结构验证可核对来源分类逻辑）。

## 验收
以下验收判据均**由执行方（Hermes）在隔离测试环境实测并贴出原样输出**，方案方不做任何通过假设：
1. `git status` 显示工作区仅修改隔离 clone 内的 `src/domains/rmb_fx/fx_monthly.py` 与 `tests/test_rmb_fx_fx_monthly.py`（累计相对 `dbb95eb` 仅 `fx_monthly.py`、`gates.py`、`test_rmb_fx_fx_monthly.py`、`test_rmb_fx_gates_strict.py`），未碰 `reports.py`、未碰 `<APP_CONFIG>`、未重建镜像。
2. 实测 `pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py` 全部通过（0 failed、0 skipped），且原样证据覆盖：
   - 9 月基期 + 10 月环比：仅同序列、同取价口径、同报价方向且基期非零时算出 `self_mom_pct`，并与 `official_mom_pct` 分字段、分来源；
   - 保留“官方环比存在、但自算基期缺失”用例，实测官方值不冒充自算且阻断 Flash；
   - 基期缺失、截面前不可见、已撤回、零值、方向/口径不匹配均不补零、不借值、不倒数，并阻断 Flash（`flash_status == "blocked"`、`conclusion is None`、`FLASH_BLOCKED`）；
   - `provenance` 输出明确将 `"synthetic_fixture"` 与 `"verifiable_source"` 分栏隔离。
3. 实测负向对照：T3 新增用例在 T2 基线上确实失败，合入 T3 实现后全部通过。
4. 实测全量 `pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py` 全部通过，按 15 个文件分项计数汇总零失败、零跳过，且 `git diff` 未放宽任何 T1/T2 既有测试断言。
5. `report.md` 包含**「日历与时点来源分级（合成夹具 vs 可核对来源）」**分栏说明。

## 禁区
- 严禁修改、checkout、merge、apply、add、stash 或清理生产目录 `<APP_CONFIG>`，保持其 44 个未跟踪文件原状。
- 严禁重建 Docker 镜像或修改 `requirements.txt`（不得引入 pytz、pyarrow 等新依赖）。
- 严禁接入 `reports.py`、调度逻辑或挂接任何生产数据（测试只能使用合成夹具）。
- 严禁将 D6/D7 混入本轮验收。
- 严禁回写 `plan.md` / `feedback.md` 以外的任务协调文件；PC 端不写 `state.json`、`report.md`、`artifacts/`。

## 失败处理
- 任一 P 步骤失败立即停止，保持隔离现场，将原样命令输出与错误堆栈写入 `report.md` 并标记 `blocked` 或失败状态。
- 严禁通过放宽测试断言、删除既有用例或跳过失败测试来凑通过。
- 若 P1–P3 修改导致既有 187 条测试出现回归，立即停止并保留现场 diff 供 `feedback.md` 复审，不自动回滚或擅自改用替代方案。

## 依赖
- 需要 T2 已完成的隔离测试仓库 clone（`<HOME>`）及只读挂载环境。
- 需要冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（启动时须传 `-e PYTHONPATH=/workspace`）。
- 无需外部网络，无需任何凭据或生产配置。