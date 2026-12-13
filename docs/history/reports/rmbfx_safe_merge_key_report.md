# 窄补丁：SAFE 合并键含 object_name + 同刻载荷剔除 release_id

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `a314c79`
**提交**：`ca6569c` · **4 files changed, 125 insertions(+), 5 deletions(-)**

```
src/domains/rmb_fx/monthly.py              +2 / -1
src/domains/rmb_fx/safe_view.py           +16 / -4
tests/test_rmb_fx_monthly.py              +15 / -0
tests/test_rmb_fx_safe_monthly.py         +92 / -0
```

冻结镜像 `sha256:fd3ee7f2…bd2f`（未重建）。

---

## 1. 第一项：SAFE 合并键加 object_name

**问题**：`SafeStore._merge` 的键是 `(period_month, item, scope, currency, release_id)`，没有 `object_name`。同一个 release 在 CB 与 FX 两表出现同名 `goods/customer/USD` 时，后写覆盖先写——两表取到同一份数字。

**改动**：

```python
key = (batch.object_name, row["period_month"], row["item"],
       str(row["scope"]), row["currency"], row["release_id"])
payload = (str(row["status"]), amount_a, amount_b)
if seen is not None and seen != payload:
    raise ViewError("SAFE_OBSERVATION_CONFLICT", ...)   # 同表同版本键不同载荷 → 整次拒绝
```

**真实双候选夹具结果**：

| 用例 | 夹具 | 预期 | 实际 |
|---|---|---|---|
| 同 release 跨表不覆盖 | 同一 `rel_dual` 写 CB `goods/customer/USD = 1000/500` 与 FX 同名组 `7000/3000` | 两表各 2 行、各取各值 | `safe_obs 2`；CB `1000/500`、FX `7000/3000` |
| 同表冲突（正序） | 同一 `rel_shared` 两个批次，同键载荷 200/60 vs 300/60 | 整次拒绝 | `SAFE_OBSERVATION_CONFLICT` |
| 同表冲突（反序） | 同上，批次顺序颠倒 | 同样拒绝 | `SAFE_OBSERVATION_CONFLICT` |
| 冲突后状态 | 冲突前 store 已加载 base 批次并登记 | 数据/登记/查询均不变 | 计数、`registry`、`monthly()` 结果逐项相等 |

## 2. 第二项：同刻比较不把 release_id 当业务载荷

**问题**：同 `available_at` 的歧义判定把 `release_id` 计入载荷，导致"两个 release 同一时刻给出相同数值"被误报为歧义。

**改动**：

```python
# monthly.py
payloads = {(r["status"], r["value"]) for r in tied}
# safe_view.py
if len({(r["status"], r["amount_a"], r["amount_b"]) for r in tied}) > 1: ...
```

**结果**：

| 用例 | 夹具 | 预期 | 实际 |
|---|---|---|---|
| 不同 release 同刻同载荷不误报（宏观） | `rel_dup_a`/`rel_dup_b`，同 10-20 10:00，同值 2.3 | 正常取值 | `value 2.3`，`release_id ∈ {a,b}` |
| 不同 release 同刻同载荷不误报（SAFE） | `rel_tie_a`/`rel_tie_b`，同刻，同 500/400 | 正常取值 | `value 500/400` |
| 同刻不同载荷仍报歧义（宏观） | 同刻 2.3 vs 2.5 | `AVAILABLE_AT_AMBIGUOUS` | 报错，消息列出两个 release |
| 同刻不同载荷仍报歧义（SAFE） | 同刻 500/400 vs 900/400 | `SAFE_AVAILABLE_AT_AMBIGUOUS` | 报错，消息列出两个 release |

## 3. 负向对照（证明用例能抓住旧行为）

```
旧 safe_view.py（HEAD=a314c79）→ 4 failed, 6 passed
  FAILED test_same_release_across_tables_does_not_overwrite
  FAILED test_same_table_conflict_rejected_in_both_orders
  FAILED test_different_release_same_instant_same_payload_is_not_ambiguous
  FAILED test_same_instant_different_payload_is_ambiguous

旧 monthly.py（HEAD=a314c79）→ 1 failed, 12 passed
  FAILED test_different_release_same_instant_same_value_is_not_ambiguous
  （旧逻辑直接抛 AVAILABLE_AT_AMBIGUOUS: ... [rel_dup_a, rel_dup_b]）
```

## 4. 实跑命令与分项计数

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
M="-v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro"
for t in test_rmb_fx_view.py test_rmb_fx_monthly.py test_rmb_fx_safe_monthly.py \
         test_rmb_fx_parquet.py test_rmb_fx_parquet_contract.py \
         test_rmb_fx_parquet_replay.py test_rmb_fx_parquet_coverage.py; do
  M="$M -v $PWD/tests/$t:/app/tests/$t:ro"; done
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m $M -e PYTHONPATH=/app $IMG \
  python3 -m pytest <分组> -q -p no:cacheprovider
```

| 组 | 结果 |
|---|---|
| `test_rmb_fx_monthly.py` | **13 passed in 4.92s**（上轮 12 + 1） |
| `test_rmb_fx_safe_monthly.py` | **10 passed in 4.27s**（上轮 6 + 4） |
| `test_rmb_fx_view.py` | 16 passed in 13.60s |
| Parquet 四组（9+12+14+20） | 55 passed in 7.12s |
| RMB FX 全组（15 文件） | **169 passed in 29.89s** |
| 原 115 条基线 | 115 passed in 2.78s |

## 5. 边界

```
镜像未重建；生产目录/数据/容器未动；写入仅 pytest tmp_path
未接 reports.py、调度、部署；未调现网工具、未挂生产数据；D6/D7 单列
fx.price_month_end 未计入本轮
```

## 6. 下一关（未执行）

`fx.price_month_end`：分别验收 USD/CNY、USD/CNH 与 CFETS 的观测日口径、应有报价缺失、双边汇率报价方向（不得改写原始报价方向），不沿用 SAFE 的自然月资金流口径。
