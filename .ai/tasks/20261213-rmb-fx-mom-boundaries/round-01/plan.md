# Round-01 实施计划：`compute_mom` / `flash_report` 边界门禁补修

- **任务 ID**：`20261213-rmb-fx-mom-boundaries`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支**：`feat/rmb-fx-parquet-batches`
- **输入 commit SHA (`base_sha`)**：`c31888f3d3efab4e884782729df861694c7e824e`
- **任务分支**：`fix/rmb-fx-mom-boundaries`
- **PR 目标分支**：`feat/rmb-fx-parquet-batches`
- **规划方**：`agy`
- **执行方**：`Hermes`
- **执行方产物路径**：`.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/report.md`
- **CI 状态说明**：`CI_NOT_CONFIGURED`（本首轮试运行经负责人显式批准，按隔离离线本地 `pytest` 结果人工核验，不得声称 GitHub Actions 通过）

---

## 1. 目标

修复 `src/domains/rmb_fx/fx_monthly.py` 中 `FxStore.compute_mom()` 与 `FxStore.flash_report()` 的两处边界缺陷：

1. **缺省 `as_of=None` 截面统一**：缺省截止时刻统一收敛为报告月份的月末截止时刻 `month_window(month).cutoff`，确保基期、当期及 `flash_report` 内嵌的 `provenance_table` 在同一时点截面取值，且返回结构中的 `"as_of"` 为具体 ISO-8601 字符串而非 `None`。
2. **非法基期月份拦截（`base_month >= report_month`）**：在归一化为月初后，若 `base_start >= curr_start`（同月或未来月份），统一以参数错误 `ViewError(CODE_BASE_MONTH_INVALID, ...)` 快速失败，禁止产出同月 0% 或倒挂环比。

---

## 2. 范围（仅允许修改以下路径）

- `src/domains/rmb_fx/fx_monthly.py`
- `tests/test_rmb_fx_fx_monthly.py`
- `.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/report.md`（执行报告）

---

## 3. 非目标与禁区

- 不修改 `src/domains/rmb_fx/__init__.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`view.py` 等其他业务模块。
- 不修改 `requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/`、权限配置或分支保护。
- 不修改或放宽既有的 193 条 `rmb_fx` 测试用例及 25 条其他测试。
- 不挂载或读取生产 `data/warehouse/` 目录，不提交任何真实 Parquet / DuckDB / 生产快照，不改写历史 commit，不重建镜像，不部署。
- 不修改本 `plan.md`，不自行开启 `round-02`，不合并 PR。
- 提交记录使用已脱敏身份 `hermes <hermes@local>`，报告中不出现真实私网 IP、本机私有路径或个人邮箱。

---

## 4. 实施步骤

### 步骤 1：核对输入基线
- 确认隔离工作区检出的是本次计划提交（父提交为 `c31888f3d3efab4e884782729df861694c7e824e`），工作区干净，且未挂载生产数据目录。

### 步骤 2：修改 `src/domains/rmb_fx/fx_monthly.py`
1. 新增常量并加入模块末尾 `__all__`：
   - `CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"`
2. 更新 `FxStore.compute_mom()`：
   - 先校验 `rule = RULES.get(series_id)`（未定义抛 `ViewError("UNKNOWN_SERIES", ...)`）。
   - 计算 `curr_window = month_window(month)`、`curr_start = curr_window.period_start`，以及 `base_start = month_window(base_month).period_start if base_month else (curr_start - timedelta(days=1)).replace(day=1)`。
   - **非法基期校验**：若 `base_start >= curr_start`，立即抛出 `ViewError(CODE_BASE_MONTH_INVALID, f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")`（不受 `strict` 影响）。
   - **缺省截止时刻统一**：计算 `cutoff = as_of or curr_window.cutoff`；若 `cutoff.tzinfo is None`，立即抛出 `ViewError("AS_OF_NAIVE", "as_of 必须带时区")`。
   - 返回字典 `result["as_of"]` 设为 `cutoff.isoformat()`。
   - 后续 `self.get(series_id, base_start, as_of=cutoff)` 与 `self.get(series_id, curr_start, as_of=cutoff)` 均显式传入 `cutoff`。
3. 更新 `FxStore.flash_report()`：
   - 保持 `if not series_ids: raise ViewError(CODE_FLASH_BLOCKED, ...)`。
   - 计算 `curr_window = month_window(month)`、`curr_start = curr_window.period_start` 与 `base_start`（同上逻辑）。
   - 若 `base_start >= curr_start`，立即抛出 `ViewError(CODE_BASE_MONTH_INVALID, ...)`（不受 `raise_on_block` 影响）。
   - 计算 `cutoff = as_of or curr_window.cutoff`；若 `cutoff.tzinfo is None`，立即抛出 `ViewError("AS_OF_NAIVE", "as_of 必须带时区")`。
   - 调用 `self.compute_mom(sid, month, base_month=base_start, as_of=cutoff, strict=False)` 与 `self.provenance_table(list(series_ids), [base_start, curr_start], as_of=cutoff)` 均显式传入 `cutoff`。
   - 返回字典 `report["as_of"]` 设为 `cutoff.isoformat()`。

### 步骤 3：补充单元测试（`tests/test_rmb_fx_fx_monthly.py`）
在不改写既有 23 条用例的前提下，新增以下 3 条纯合成夹具测试：

1. `test_compute_mom_and_flash_default_as_of_uses_report_month_cutoff`：
   - 构造 9 月报价（`available_at = 2026-10-02T09:30+08:00`，晚于 9 月末、早于 10 月末）与 10 月报价（`available_at = 2026-10-30T17:00+08:00`）。
   - 不传 `as_of` 调用 `store.compute_mom(USDCNY, OCT)`：断言 `as_of == "2026-10-31T23:59:59.999999+08:00"`、`mom_status == "ok"`、`base_state == "value"`、`base_value == 7.0000`、`self_mom_pct` 正确。
   - 不传 `as_of` 调用 `store.flash_report([USDCNY], OCT)`：断言 `as_of == "2026-10-31T23:59:59.999999+08:00"`、`flash_status == "ready"`，且 `provenance` 中 9 月条目的 `state == "value"`、`release_id` 非空（证明来源汇总同样采用 10 月末 cutoff）。
   - 边界反证：若 9 月报价 `available_at = 2026-11-01T00:00:00+08:00`（严格晚于 10 月末截止），缺省 `as_of=None` 时 `compute_mom(USDCNY, OCT)` 必须返回 `mom_status == "blocked"`、`blocker_code == "BASE_OBSERVATION_MISSING"`。
2. `test_compute_mom_and_flash_reject_invalid_base_month`：
   - 断言 `CODE_BASE_MONTH_INVALID` 已导出在 `fx_monthly.__all__` 且等于 `"BASE_MONTH_INVALID"`。
   - 断言同月（含非月初同月日期，如 `month=date(2026, 10, 15)` 配 `base_month=date(2026, 10, 1)`）与未来月份（如 `base_month=date(2026, 11, 1)`），在 `compute_mom(..., strict=False)` 与 `flash_report(..., raise_on_block=False)` 下均直接抛出 `ViewError`，且 `exc.value.code == "BASE_MONTH_INVALID"`。
3. `test_compute_mom_and_flash_reject_naive_as_of`：
   - 传入无时区 `datetime(2026, 11, 10, 9, 0)`，断言 `compute_mom` 与 `flash_report` 均抛出 `ViewError` 且 `exc.value.code == "AS_OF_NAIVE"`。

### 步骤 4：负向对照与全量回归
1. **负向对照**：先在未修改 `src/domains/rmb_fx/fx_monthly.py` 的基线上仅运行新增的 3 条用例，确认至少前 2 条（缺省 `as_of` 截面分裂、非法 `base_month` 校验及导出）明确失败，并记录原始失败摘要。
2. **全量回归**：应用 `src/domains/rmb_fx/fx_monthly.py` 修改后，运行全部允许的测试命令，确认 0 failed、0 skipped。

### 步骤 5：撰写执行报告
将完整结果写入 `.ai/tasks/20261213-rmb-fx-mom-boundaries/round-01/report.md`，须包含：
- 任务 ID、轮次、输入 plan commit SHA、产出实现 commit SHA（或提交前 diff 摘要）
- 实际改动文件列表与 `git diff --stat`
- 负向对照命令与原始结果摘要
- 定向与全量测试命令、原始结果（含通过总数与退出码）
- 未运行项及原因（明确标注 `CI_NOT_CONFIGURED`，未跑 GitHub Actions）
- 遗留问题或阻塞项（无则写“无”）

---

## 5. 验收标准

1. **改动范围合规**：仅改动 `src/domains/rmb_fx/fx_monthly.py`、`tests/test_rmb_fx_fx_monthly.py` 与本轮 `report.md`，零越界文件。
2. **负向对照有效**：新增测试在未修源码上能明确复现对应缺陷（至少 2 条失败）。
3. **测试全绿**：
   - `tests/test_rmb_fx_fx_monthly.py`：**26 passed**（原 23 + 新增 3），0 failed，0 skipped。
   - `tests/test_rmb_fx_*.py`：**196 passed**（原 193 + 新增 3），0 failed，0 skipped。
   - `tests/`：**221 passed**（原 218 + 新增 3），0 failed，0 skipped。
4. **语义核对**：
   - `compute_mom` 与 `flash_report` 缺省 `as_of=None` 时均使用 `month_window(month).cutoff`，返回非空 ISO-8601 `as_of`，且 `base`、`current`、`provenance_table` 三者截面一致。
   - `base_month >= report_month`（按月初归一化后比较）统一抛出 `ViewError("BASE_MONTH_INVALID", ...)`，常量写入 `__all__`。
   - 既有 193 条 `rmb_fx` 测试语义未放宽。
5. **合规与记录完整**：`report.md` 必填项齐全，显式记 `CI_NOT_CONFIGURED`，无敏感路径/IP/邮箱泄露。

---

## 6. 测试命令（隔离离线容器执行）

在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载源码目录（或仅允许写入 `/tmp`）环境中执行：

```bash
# 1. 负向对照（仅保留新测试、未改源码时）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py -k 'default_as_of_uses_report_month_cutoff or reject_invalid_base_month or reject_naive_as_of'"

# 2. 定向回归（期望 26 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py"

# 3. rmb_fx 全量回归（期望 196 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 4. 仓库全量回归（期望 221 passed）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```
