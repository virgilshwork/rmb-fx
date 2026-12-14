# 规划请求：修复 FX 人民币升幅方向口径与 CFETS 勾稽差值留痕（Task D1）

- **任务 ID**：`20261214-rmb-fx-appreciation-formula`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `f240e98611cf22c0f411746daaf9e2498cba6470`
- **任务分支与 PR 目标**：`fix/rmb-fx-appreciation-formula` → `main`
- **裁决边界**：仅用于离线代码与合成夹具测试，不构成生产变更授权；总体推进顺序为 `D1 → D2 → D3 → D4 → D5`。

## 1. 背景与偏差依据

《人民币汇率与外汇供求月报：统一实施规范》v1.0 §4 明确规定：
1. USD/CNY、USD/CNH 对应的人民币升幅为「上月末报价 ÷ 本月末报价 − 1」（报表展示“人民币升值为正”，如 `6.70 → 6.65` 对应升值 `+0.75%`）。
2. CFETS 正文以 `official_mom_pct` 为主口径，另存月末点位重算值用于勾稽，没有可核对样本阈值前不做硬阻断，也不把指数环比标成双边人民币升幅。
3. 现网 `src/domains/rmb_fx/fx_monthly.py` L583 仅计算 `(current - base) / base * 100.0`，对 `cny_per_usd` 双边汇率算的是美元升幅（人民币贬幅），与规范方向相反，且未校验 `current == 0.0` 除零风险。

## 2. 目标与要求

1. **保留向后兼容**：
   - `compute_mom()` 保留既有 `self_mom_pct` 字段及其原计算逻辑，明确其在双边汇率中代表**原始报价变动率**，不破坏既有 247 条测试。
2. **双边汇率新增规范人民币升幅字段 `rmb_appreciation_pct` 与 `rmb_appreciation_formula`**：
   - `instrument_kind == "bilateral_rate"` 且 `quote_direction == "cny_per_usd"`：
     - 先校验 `current["value"] == 0.0` → 阻断 `CODE_CURRENT_VALUE_ZERO`（`"CURRENT_VALUE_ZERO"`，导出进 `__all__`），禁止除零；
     - 正常计算 `(base / current - 1.0) * 100.0`，`rmb_appreciation_formula = "base / current - 1"`。
   - `instrument_kind == "bilateral_rate"` 且 `quote_direction == "usd_per_cny"`：
     - 正常计算 `(current / base - 1.0) * 100.0`，`rmb_appreciation_formula = "current / base - 1"`。
   - `instrument_kind == "index_level"`（CFETS）：
     - **不标成双边人民币升幅**：`rmb_appreciation_pct = None`、`rmb_appreciation_formula = None`。
   - 任何阻断状态下 `rmb_appreciation_pct = None`、`rmb_appreciation_formula = None`。
3. **CFETS 勾稽差值留痕（不做硬阻断）**：
   - 当 `instrument_kind == "index_level"` 且 `self_mom_pct` 与 `official_mom_pct` 均非空时，输出 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct`（其余情况为 `None`）；仅作核对留痕，不设固定阈值阻断。
4. **同步透出到 `flash_report()` 与 `report_snapshot.py`**：
   - `flash_report()["conclusion"][sid]` 与 `report_snapshot._build_summary()` 的 `fx` 摘要透出 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`；
   - 双边汇率的摘要和 Flash 结论以 `rmb_appreciation_pct` 表达人民币升贬值，CFETS 保持 `official_mom_pct` 为正文主口径；不破坏 `snapshot.json` 确定性序列化与既有字段。

## 3. 范围与门禁

- **允许改动路径**：`src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_report_snapshot.py` 及本轮 `.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/` 交接文档。
- **非目标**：不修改其他业务模块、不修改 `requirements.txt` 与 `.github/workflows/ci.yml`、不碰生产目录与镜像。
- **验收要点**：
  - 含负向对照（未修源码前新增用例失败，退出码 `1`）；
  - 双边 `cny_per_usd` 锚点验证：`6.70 → 6.65` 对应 `+0.7463%`（精确 `pytest.approx((6.70/6.65 - 1)*100)`）、`7.00 → 7.07` 对应 `-0.9901%`（精确 `pytest.approx((7.00/7.07 - 1)*100)`）；
  - 反向报价 `usd_per_cny` 同向计算用例与 `current == 0.0` 阻断 `CURRENT_VALUE_ZERO` 用例；
  - CFETS 验证：`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp == pytest.approx(self_mom_pct - official_mom_pct)` 且不阻断；
  - `flash_report` 与 `report_snapshot` 摘要透出及确定性哈希复现通过；
  - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。