# Round-01 实施计划：SAFE 月报净额派生与净额变动门禁

- **任务 ID**：`20261213-rmb-fx-safe-net`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支**：`main`
- **输入 commit SHA (`base_sha`)**：`3b17bdc91fe04a9ce1dd2d62441c5f6ea4e43330`
- **任务分支**：`feat/rmb-fx-safe-net`
- **PR 目标分支**：`main`
- **规划方**：`agy`
- **执行方**：`Hermes`
- **执行方产物路径**：`.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`

---

## 1. 目标

在 `src/domains/rmb_fx/safe_view.py` 现有 `SafeStore.monthly()` 之上，新增 SAFE 两张月表的**净额派生**与**两期净额变动**接口及阻断门禁，为后续 `report.snapshot` 月报聚合提供标准化、不可绕过的 SAFE 派生输出：

1. **单期净额派生（`SafeStore.monthly_net()`）**：
   - `safe.crossborder_monthly`：银行代客涉外净收款 `net_mn = income_mn - expenditure_mn`（`metric_name = "net_crossborder_mn"`）。
   - `safe.fx_conversion_monthly`：银行结售汇净额 `net_mn = settlement_mn - sale_mn`（`metric_name = "net_conversion_mn"`）。
   - 缺失、撤回、屏蔽或任一侧数值缺失/非有限时一律阻断，绝不补零、绝不借值、绝不复活撤回值。
2. **两期净额变动派生（`SafeStore.compute_net_change()`）**：
   - 因流量净额可正可负或为零（顺差/逆差反转），统一采用差值变动 `net_change_mn = current_net_mn - base_net_mn`（不计算易除零或符号失真的百分比环比）。
   - 缺省 `as_of=None` 时统一收敛到报告月份截止时刻 `month_window(month).cutoff`，确保基期与当期在同一时点截面取值；归一化后 `base_start >= curr_start` 立即以参数错误快速失败。

---

## 2. 范围（仅允许修改以下路径）

- `src/domains/rmb_fx/safe_view.py`
- `tests/test_rmb_fx_safe_monthly.py`
- `.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`（执行报告）

---

## 3. 非目标与禁区

- 保持 `SafeStore.monthly()` 现有签名、返回字典结构与行为**完全向后兼容**，不修改既有 10 条 `test_rmb_fx_safe_monthly.py` 用例。
- 不修改 `contracts.py`、`gates.py`、`fx_monthly.py`、`monthly.py`、`parquet_batch.py`、`view.py`、`__init__.py` 等其他业务模块。
- 不修改 `requirements.txt`、`.github/workflows/ci.yml`、`Dockerfile`、`docker-compose.yml`、`.ai/policies/ci-gate.md` 或权限配置。
- 不挂载或读取生产 `data/warehouse/` 目录，不提交真实 Parquet / DuckDB / 生产快照，不重建镜像，不部署。
- 不修改本 `plan.md`，不自行开启 `round-02`，不合并 PR，不改写历史。
- 提交记录使用已脱敏身份 `hermes <hermes@local>`，报告中不得包含私网 IP、私有路径、个人邮箱或凭据。

---

## 4. 实施步骤

### 步骤 1：核对输入基线
- 确认隔离工作区检出本次计划提交（父提交为 `3b17bdc91fe04a9ce1dd2d62441c5f6ea4e43330`），工作区干净，未挂载生产 `data/`、`warehouse/`。

### 步骤 2：扩展 `src/domains/rmb_fx/safe_view.py`
1. 新增以下错误码常量并全部加入模块末尾 `__all__`：
   - `CODE_SAFE_OBSERVATION_MISSING = "SAFE_OBSERVATION_MISSING"`
   - `CODE_SAFE_OBSERVATION_WITHDRAWN = "SAFE_OBSERVATION_WITHDRAWN"`
   - `CODE_SAFE_OBSERVATION_SUPPRESSED = "SAFE_OBSERVATION_SUPPRESSED"`
   - `CODE_SAFE_PAIR_INCOMPLETE = "SAFE_PAIR_INCOMPLETE"`
   - `CODE_SAFE_BASE_OBSERVATION_MISSING = "SAFE_BASE_OBSERVATION_MISSING"`
   - `CODE_SAFE_BASE_MONTH_INVALID = "SAFE_BASE_MONTH_INVALID"`
2. 新增 `SafeStore.monthly_net()`：
   ```python
   def monthly_net(
       self,
       object_name: str,
       month: date,
       *,
       item: str,
       scope: str,
       currency: str,
       as_of: datetime | None = None,
       strict: bool = False,
   ) -> dict:
   ```
   - 调用 `got = self.monthly(object_name, month, item=item, scope=scope, currency=currency, as_of=as_of)`（自动沿用 `SAFE_SCOPE_UNSUPPORTED`、`AS_OF_NAIVE`、`SAFE_AVAILABLE_AT_AMBIGUOUS` 门禁与月报分组隔离）。
   - `metric_name`：`CROSSBORDER` → `"net_crossborder_mn"`；`CONVERSION` → `"net_conversion_mn"`。
   - 阻断判定：
     - `got["state"] == STATE_MISSING` → `CODE_SAFE_OBSERVATION_MISSING`
     - `got["state"] == STATE_WITHDRAWN` → `CODE_SAFE_OBSERVATION_WITHDRAWN`
     - `got["state"] == STATE_SUPPRESSED` → `CODE_SAFE_OBSERVATION_SUPPRESSED`
     - `got["state"] == STATE_VALUE` 且任一侧金额 `a = got["income_or_settlement_mn"]`、`b = got["expenditure_or_sale_mn"]` 为 `None` 或 `not (math.isfinite(a) and math.isfinite(b))` → `CODE_SAFE_PAIR_INCOMPLETE`
   - 若命中阻断：
     - `strict=True` → 立即 `raise ViewError(blocker_code, blocker_detail)`；
     - `strict=False` → 返回包含 `**got` 以及 `"metric_name": metric_name`、`"net_mn": None`、`"net_source": None`、`"net_status": "blocked"`、`"blocker_code": blocker_code`、`"blocker_detail": blocker_detail` 的字典。
   - 正常通过：返回包含 `**got` 以及 `"metric_name": metric_name`、`"net_mn": a - b`、`"net_source": f"computed:{object_name}"`、`"net_status": "ok"`、`"blocker_code": None`、`"blocker_detail": None` 的字典。
3. 新增 `SafeStore.compute_net_change()`：
   ```python
   def compute_net_change(
       self,
       object_name: str,
       month: date,
       *,
       item: str,
       scope: str,
       currency: str,
       base_month: date | None = None,
       as_of: datetime | None = None,
       strict: bool = False,
   ) -> dict:
   ```
   - 参数快速失败校验（不受 `strict` 影响）：
     1. `object_name not in SAFE_OBJECTS` → `raise ViewError("SAFE_SCOPE_UNSUPPORTED", ...)`
     2. `curr_window = month_window(month)`，`curr_start = curr_window.period_start`
     3. `base_start = month_window(base_month).period_start if base_month else (curr_start - timedelta(days=1)).replace(day=1)`
     4. 若 `base_start >= curr_start` → `raise ViewError(CODE_SAFE_BASE_MONTH_INVALID, f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")`
     5. `cutoff = as_of or curr_window.cutoff`；若 `cutoff.tzinfo is None` → `raise ViewError("AS_OF_NAIVE", "显式 as_of 必须带时区")`
   - 基期与当期均以同一 `cutoff` 与同一分组键调用：
     - `base = self.monthly_net(object_name, base_start, item=item, scope=scope, currency=currency, as_of=cutoff, strict=False)`
     - `current = self.monthly_net(object_name, curr_start, item=item, scope=scope, currency=currency, as_of=cutoff, strict=False)`
   - 阻断优先级（先基期后当期）：
     - 若 `base["net_status"] != "ok"`：
       - 若 `base["blocker_code"] == CODE_SAFE_OBSERVATION_MISSING`，映射为 `CODE_SAFE_BASE_OBSERVATION_MISSING`；否则沿用 `base["blocker_code"]`。
     - 否则若 `current["net_status"] != "ok"`：沿用 `current["blocker_code"]`。
   - 返回字典字段：
     - `"object_name"`, `"metric_name"`, `"report_month": curr_start.isoformat()`, `"base_month": base_start.isoformat()`, `"as_of": cutoff.isoformat()`, `"cutoff_source": "explicit as_of" if as_of is not None else "month_window default"`, `"group": {"item": item, "scope": scope, "currency": currency}`
     - `"base_state": base["state"]`, `"current_state": current["state"]`, `"base_net_mn": base["net_mn"]`, `"current_net_mn": current["net_mn"]`
     - 若阻断：`strict=True` 抛 `ViewError(blocker_code, blocker_detail)`；否则 `"net_change_mn": None`, `"change_source": None`, `"change_status": "blocked"`, `"blocker_code"`, `"blocker_detail"`。
     - 若通过：`"net_change_mn": current["net_mn"] - base["net_mn"]`, `"change_source": f"computed:{object_name}"`, `"change_status": "ok"`, `"blocker_code": None`, `"blocker_detail": None`。

### 步骤 3：补充单元测试（`tests/test_rmb_fx_safe_monthly.py`）
在不改写既有 10 条用例的前提下，在文件末尾新增 5 条合成夹具测试：

1. `test_monthly_net_anchor_values_for_conversion_and_crossborder`：
   - 验证首期锚点：
     - 银行全口径净结汇（`CONVERSION`, `item="total"`, `scope="all"`, `currency="CNY"`）：`1816200.0 - 1446500.0 == 369700.0`（`metric_name == "net_conversion_mn"`、`net_source == "computed:safe.fx_conversion_monthly"`、`net_status == "ok"`）。
     - 银行代客涉外净收款（`CROSSBORDER`, `item="total"`, `scope="customer"`, `currency="CNY"`）：`5133000.0 - 4616000.0 == 517000.0`（`metric_name == "net_crossborder_mn"`、`net_source == "computed:safe.crossborder_monthly"`、`net_status == "ok"`）。
   - 同时断言 `__all__` 包含 6 个新增 `CODE_SAFE_*` 常量。
2. `test_monthly_net_blocks_missing_withdrawn_suppressed_and_incomplete_pair`：
   - 分别验证 `missing` → `SAFE_OBSERVATION_MISSING`、`withdrawn`（先有值后撤回，确认不复活）→ `SAFE_OBSERVATION_WITHDRAWN`、`suppressed` → `SAFE_OBSERVATION_SUPPRESSED`；
   - 构造一条直接写入 DuckDB `safe_obs` 的单边缺失坏行（`status='reported'`, `amount_a=100.0`, `amount_b=None`），验证视图层防御仍返回 `SAFE_PAIR_INCOMPLETE`、`net_mn is None`（且 `strict=True` 抛对应 `ViewError`）。
3. `test_compute_net_change_handles_sign_flip_zero_base_and_default_cutoff`：
   - 验证基期为负（逆差 `-50000.0`）→ 当期为正（顺差 `+30000.0`）时 `net_change_mn == 80000.0`，以及基期净额为 `0.0` → 当期 `12000.0` 时 `net_change_mn == 12000.0`（均不除零、不报错）。
   - 验证缺省 `as_of=None` 时，9 月数据于 `2026-10-15` 发布、10 月数据于 `2026-10-30` 发布：调用 `compute_net_change(..., OCT)`（不传 `as_of`）统一按 `2026-10-31T23:59:59.999999+08:00` 取值并 `change_status == "ok"`；若 9 月发布晚于 10 月末（`2026-11-01T00:00+08`）则阻断为 `SAFE_BASE_OBSERVATION_MISSING`。
4. `test_compute_net_change_blocks_base_missing_withdrawn_and_cross_group`：
   - 验证基期缺失 → `SAFE_BASE_OBSERVATION_MISSING`（不借相邻 `scope`/`currency` 的基期）；
   - 基期撤回 → `SAFE_OBSERVATION_WITHDRAWN`；
   - 当期缺失 → `SAFE_OBSERVATION_MISSING`；
   - `strict=True` 时抛对应 `ViewError`。
5. `test_compute_net_change_rejects_invalid_base_month_and_naive_as_of`：
   - 同月（含非月初日期如 `month=date(2026, 10, 15)` 配 `base_month=date(2026, 10, 1)`）与未来基期（`date(2026, 11, 1)`）均直接抛 `ViewError("SAFE_BASE_MONTH_INVALID", ...)`（即使 `strict=False`）；
   - 无时区 `as_of` 直接抛 `ViewError("AS_OF_NAIVE", ...)`；
   - 非 SAFE 对象名直接抛 `ViewError("SAFE_SCOPE_UNSUPPORTED", ...)`。

### 步骤 4：负向对照与本地隔离全量回归
1. **负向对照**：未修改 `src/domains/rmb_fx/safe_view.py` 时仅运行新增 5 条用例，确认 5 条全部失败（`AttributeError` / 缺导出），记录原始失败摘要。
2. **本地隔离回归**：在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro` 只读挂载、`HOME=/tmp`）中运行全部测试并记录：
   - 本地运行时的完整 40 位 `local_sha`
   - 镜像内实测 `duckdb.__version__` 与 `pytest.__version__`
   - 定向 `tests/test_rmb_fx_safe_monthly.py`：**15 passed**（原 10 + 新增 5）
   - `tests/test_rmb_fx_*.py`：**201 passed**（原 196 + 新增 5）
   - `tests/`：**226 passed**（原 221 + 新增 5）

### 步骤 5：撰写执行报告并推送
- 报告写入 `.ai/tasks/20261213-rmb-fx-safe-net/round-01/report.md`，记录完整 40 位 `impl_sha`、`local_sha`、依赖版本、负向对照与三组测试原始输出、未运行项说明（如有）。
- 推送 `feat/rmb-fx-safe-net` 至远端（若需触发云端 `CI / test`，可由负责人或按流程开面向 `main` 的 Draft PR，但**不得合并 PR**）。

---

## 5. 验收标准

1. **改动范围合规**：仅改动 `src/domains/rmb_fx/safe_view.py`、`tests/test_rmb_fx_safe_monthly.py` 与本轮 `report.md`，零越界文件，未改 `plan.md` 与既有 10 条 SAFE 用例。
2. **负向对照有效**：新增 5 条用例在未修源码上全部失败。
3. **测试全绿**：
   - `tests/test_rmb_fx_safe_monthly.py`：**15 passed**（0 failed / 0 skipped）
   - `tests/test_rmb_fx_*.py`：**201 passed**（0 failed / 0 skipped）
   - `tests/`：**226 passed**（0 failed / 0 skipped）
4. **语义核对**：`monthly()` 向后兼容；`monthly_net()` 与 `compute_net_change()` 覆盖全部阻断码、首期锚点、逆差/零基期、缺省 `as_of` 同截面收敛与非法 `base_month` 快速失败。
5. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
6. **脱敏与合规**：提交身份 `hermes <hermes@local>`，无私网 IP / 私有路径 / 个人邮箱 / 凭据泄露；合并时须保留 merge commit（禁止 squash merge）。

---

## 6. 测试命令（隔离离线容器执行）

在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载源码目录（`HOME=/tmp`）环境中执行：

```bash
# 0. 打印依赖版本
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import duckdb, pytest; print('duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 负向对照（未修 safe_view.py、仅新增测试时，期望 5 failed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_monthly.py -k 'monthly_net or compute_net_change'"

# 2. 定向回归（期望 15 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_monthly.py"

# 3. rmb_fx 全量回归（期望 201 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 4. 仓库全量回归（期望 226 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```
