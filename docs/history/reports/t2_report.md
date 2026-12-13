# 任务 20261211-rmbfx-t2-001

plan_sha256: b1466d754b07bf02ee8fe01242231e0e907cfc70f8995aac1fd1a4b3a53fc588
执行实例: operator@<LAN_HOST> ｜ 隔离 clone: <HOME> @ dbb95eb + T1 未提交改动）
测试镜像: local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210（冻结，未重建）

## P1 候选筛选顺序：先定观测日，再按时点选版 ✅
- `FxStore.get()` 改为：先 `expected_observation()` 锁定应有观测日 → 先筛 `observed_date == expected` 的 `on_date`（空则走 `OBSERVATION_MISSING`）→ 以 `on_date[0]` 的时点取同刻候选 `tied` → 比对完整载荷
- 载荷比较字段扩为 `(value, status, observed_date, instrument_kind, quote_direction, time_basis, official_mom_pct)`；SELECT 相应补 `series_id, instrument_kind`
- 实测：
  - 应有观测日 10-30 在 11-02 09:30 两条同刻异值候选（7.1234 / 7.9999），10-29 在更晚 11-03 09:30 有一条记录 → `FX_AVAILABLE_AT_AMBIGUOUS`（旧实现被 11-03 掩盖，返回了 10-29）
  - 反向：10-30 唯一 11-02 记录 + 10-29 在 11-03 两条同刻冲突 → 正常返回 `7.1234 / 2026-10-30`，不被噪音阻断

## P2 单序列口径校验 + 行级门禁收紧 ✅
- `gates.check_fx_price_row()`：`INDEX_LEVEL` 分支新增 `time_basis is not None` → `FX_KIND_CONFLICT`
- `fx_monthly`：新增 `CODE_FX_BASIS_MISMATCH` 与 `_validate_series_basis(rule, row)`，选中行返回前校验
  - 类型不符 / 双边方向非法 / 取价口径与登记不符 / 指数带方向或口径 → `FX_BASIS_MISMATCH`
- 实测：`fx.usd_cny` 的行带 `17:00 HKT closing` → `FX_BASIS_MISMATCH`，消息含该口径原值；指数行带 `quote_direction` → 行级门禁在发布阶段即 `FX_KIND_CONFLICT`
- 原始报价语义保留：`value`、`quote_direction`、`time_basis` 原样返回（既有 `test_quote_direction_and_time_basis_are_preserved` 仍绿）

## P3 自算可比性门禁 ✅
- 新增 `check_fx_comparable(base, target)` 并导出：同序列 / 同类型 / 同日历版本 / 同取价口径；双边还须方向非空且一致；指数两端方向须为 None
- 任一不一致 → `FX_BASIS_MISMATCH`，消息点名冲突字段与两端取值，**不自动倒数**
- 实测：同口径通过（含 CFETS 两期）；跨序列、跨方向（`cny_per_usd` vs `usd_per_cny`）、跨取价口径、跨类型全部被拒

## P4 测试、负向对照与回归 ✅
- 新增用例 5 条：`test_expected_date_selected_before_available_at_ordering`、`test_same_instant_same_date_different_direction_or_time_basis_rejected`、`test_series_basis_mismatch_is_blocked`、`test_check_fx_comparable_blocks_cross_series_direction_or_time_basis`、`test_index_level_rejects_time_basis`
- 定向两文件：**33 passed in 9.21s**
- 全量：**187 passed in 39.36s**（T1 的 182 + 本轮 5）
- 负向对照（T1 源码 + T2 新测试）：**4 failed, 29 passed**
  - `test_expected_date_selected_before_available_at_ordering` → DID NOT RAISE（旧顺序被掩盖）
  - `test_series_basis_mismatch_is_blocked` → DID NOT RAISE
  - `test_check_fx_comparable_blocks_cross_series_direction_or_time_basis` → ImportError（函数不存在）
  - `test_index_level_rejects_time_basis` → DID NOT RAISE（旧门禁放行）

### 如实记录两处非判别性
1. `test_same_instant_same_date_different_direction_or_time_basis_rejected` 在 T1 基线上**已通过**：旧实现已比较方向/口径，该用例是保留性断言，不构成 T2 判别证据。
2. `CFETS` 行带 `quote_direction` 无法通过发布（行级门禁先拒 `FX_KIND_CONFLICT`），因此视图层 `_validate_series_basis` 的指数分支用**直接函数调用**验证，而非端到端入库构造。

## 增量 diff

T2 相对 T1 状态：

```
src/domains/rmb_fx/fx_monthly.py        +63 行（404 → 467）
src/domains/rmb_fx/gates.py             +4 行（353 → 357）
tests/test_rmb_fx_fx_monthly.py         +138 行（13 → 17 条用例）
tests/test_rmb_fx_gates_strict.py       +19 行（15 → 16 条用例）
```

累计相对 `dbb95eb`（含 T1）：`4 files changed, 418 insertions(+), 37 deletions(-)`；工作区仅这 4 个文件，未提交。

## 分项计数（per file）

```
11 + 6 + 17 + 18 + 16 + 13 + 9 + 12 + 20 + 14 + 11 + 10 + 6 + 8 + 16 = 187
batch1_fixes 11 · contracts 6 · fx_monthly 17 · gates 18 · gates_strict 16 ·
monthly 13 · parquet 9 · parquet_contract 12 · parquet_coverage 20 ·
parquet_replay 14 · publish 11 · safe_monthly 10 · selection 6 ·
versioning 8 · view 16
```

## 执行命令（原样）

```bash
docker run --rm --network none -v <HOME> -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"
```

## 未覆盖

T3（9 月基期 / 10 月环比 / Flash 阻断）按 plan 未执行。既有 13 条 T1 用例断言未放宽（`test_missing_quote_does_not_backfill_or_borrow` 等全部保留）。
