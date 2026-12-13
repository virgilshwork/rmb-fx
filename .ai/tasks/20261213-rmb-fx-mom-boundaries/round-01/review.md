# Round-01 评审结论：`compute_mom` / `flash_report` 边界门禁补修

- **任务 ID**：`20261213-rmb-fx-mom-boundaries`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`fix/rmb-fx-mom-boundaries`
- **基准计划 commit SHA (`plan_sha`)**：`fc484a5fc8518c22fcea10b8e65d1bf222296b93`（父提交 `c31888f3d3efab4e884782729df861694c7e824e`）
- **评审的实现 commit SHA (`impl_sha`)**：`0dd6af3b995368ea6da1646c8459db9aaa637e37`
- **报告 commit SHA (`report_sha`)**：`29070092bcc9d1bf4893ffc48168b5f85c517c98`
- **评审方**：`agy`
- **CI 状态**：`CI_NOT_CONFIGURED`（按负责人批准的首轮试运行流程人工核验隔离离线本地 `pytest` 结果，未声称 GitHub Actions 通过）

Decision: PASS

---

## 1. 验收逐项结论

| 验收项 | 结论 | 核查依据 |
|---|---|---|
| 1. 改动范围合规 | **PASS** | `0dd6af3` 仅改 `src/domains/rmb_fx/fx_monthly.py`（+26/-9）与 `tests/test_rmb_fx_fx_monthly.py`（+90/-0）；`2907009` 仅新增本轮 `report.md`（+125）；`plan.md` blob SHA 仍为 `a94da94a99cdf1cd6c7cb4e8ab9fa264236f5fb5` 未改动，零越界文件。 |
| 2. 负向对照有效 | **PASS** | 未修源码运行新增 3 条用例报 `2 failed, 1 passed`：分别命中 `res["as_of"]` 为 `None` 与 `CODE_BASE_MONTH_INVALID` 未导出；第 3 条（`AS_OF_NAIVE`）基线即通过且报告如实标注为非判别性用例，无粉饰。 |
| 3. 测试全绿（隔离离线） | **PASS** | 冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none` + `:ro` 只读挂载：定向 `26 passed`、`rmb_fx` 全量 `196 passed`、仓库全量 `221 passed`（均 0 failed / 0 skipped，exit 0）。 |
| 4. 实际 diff 语义核对 | **PASS** | 逐行核对 `0dd6af3` 补丁：见第 2 节证据；既有 23 条 `fx_monthly` 用例零删改、语义未放宽。 |
| 5. 合规、脱敏与 CI 口径 | **PASS** | 两次提交作者与提交者均为 `hermes <hermes@local>`；代码与报告无私网 IP、私有路径、个人邮箱或生产数据；明确记录 `CI_NOT_CONFIGURED`。 |

---

## 2. 实际 Diff 与测试证据核查

1. **常量定义与导出（`src/domains/rmb_fx/fx_monthly.py`）**：
   - 第 43 行新增 `CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"`；
   - 第 721 行已加入模块 `__all__`。
2. **`FxStore.compute_mom()`（diff 第 498–535 行）**：
   - 校验顺序准确：`UNKNOWN_SERIES` → `curr_window = month_window(month)` 与 `base_start` 月初归一化 → `if base_start >= curr_start` 直接抛 `ViewError(CODE_BASE_MONTH_INVALID, ...)` → `cutoff = as_of or curr_window.cutoff` → `if cutoff.tzinfo is None` 直接抛 `ViewError("AS_OF_NAIVE", ...)`。
   - 两项参数校验均位于 `try:` 之前，不受 `strict=False` 抑制。
   - 返回字典 `"as_of"` 设为 `cutoff.isoformat()`，且 `base` / `current` 两次 `self.get(...)` 均显式传入同一 `cutoff`。
3. **`FxStore.flash_report()`（diff 第 599–630 行）**：
   - 保持 `not series_ids` 判空后，执行与 `compute_mom` 一致的 `base_start >= curr_start` 与 `cutoff.tzinfo is None` 快速失败校验（不受 `raise_on_block=False` 抑制）。
   - `self.compute_mom(...)` 与 `self.provenance_table(...)` 均显式传入同一 `cutoff`，返回字典 `"as_of"` 设为 `cutoff.isoformat()`。
4. **单元测试（`tests/test_rmb_fx_fx_monthly.py` 第 843–930 行）**：
   - 纯末尾新增 3 条合成夹具测试，覆盖缺省 `as_of` 下 `compute_mom` / `flash_report` / `provenance` 统一截面、基期 `2026-11-01T00:00+08` 严格越界阻断反证、同月非月初（`2026-10-15` 配 `2026-10-01`）与未来基期（`2026-11-01`）拦截、常量导出以及无时区 `as_of` 拒绝。
5. **非阻塞细节注记**：
   - `report.md` 第 3 节第 3 条括号文字写有“（不写 `AS_OF_NAIVE` 判定）”属报告文案笔误；经核对真实提交 `0dd6af3` 第 611–612 行，`flash_report()` 已完整实现 `if cutoff.tzinfo is None: raise ViewError("AS_OF_NAIVE", "as_of 必须带时区")` 并由第 3 条单测验证，不影响功能与验收。

---

## 3. 决策与后续

- **决策**：`PASS`（`READY_FOR_HUMAN`，进入待人工审阅与合并状态；本轮 `max_rounds=1` 闭环，不开启 `round-02`，不自动合并，不部署）。
- **下一轮必须解决的问题**：无。
