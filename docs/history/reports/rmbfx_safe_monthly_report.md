# 月报三项前置门禁 + SAFE 两张表隔离取值

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `9a20d5e`
**本轮提交**：`a314c79` · **4 files changed, 574 insertions(+), 13 deletions(-)**

```
src/domains/rmb_fx/monthly.py              +60 / -12
src/domains/rmb_fx/safe_view.py           +233 /  -0   （新文件）
tests/test_rmb_fx_monthly.py               +62 /  -1
tests/test_rmb_fx_safe_monthly.py         +219 /  -0   （新文件）
```

**冻结镜像**：`sha256:fd3ee7f2…bd2f`（未重建，只读挂载源码）
**范围**：`macro.observation` 前置门禁 + `safe.crossborder_monthly` / `safe.fx_conversion_monthly`。**FX（fx.price_month_end）本轮不验收**——各市场月末观测口径与应有报价缺失另轮，不套用 SAFE 的自然月资金流口径。

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 同 available_at 冲突 | ✅ 同一时点不同载荷 → `AVAILABLE_AT_AMBIGUOUS`；同一时点同载荷不发散（正反两种夹具） |
| 源端显式缺数 | ✅ `status=suppressed` → `state=suppressed`，与 `missing` 分开报 |
| 次月零点边界 | ✅ `2026-11-01T00:00+08` 严格晚于 10 月末截止，当月不可见；显式 as_of 推到该时刻即可见 |
| 既有 8 条断言 | ✅ 全部保留（12 条 = 8 + 4） |
| SAFE 月末不可见 / 发布后可见 | ✅ 用同一报告月份 + 显式 as_of 区分，不靠换月份 |
| item / scope / currency 不串组 | ✅ 四组交叉 + 不存在组合 → `missing` |
| 两表不互相取值 | ✅ 同名 item/scope/currency 在 CB 与 FX 各取各值 |
| 对象范围双向隔离 | ✅ SAFE 进 macro 视图 → `VIEW_SCOPE_UNSUPPORTED`；macro 进 SAFE → `SAFE_SCOPE_UNSUPPORTED` |
| 回归 | ✅ monthly 12 · safe 6 · view 16 · Parquet 四组 55 · RMB FX 全组 164 · 原基线 115 |

## 1. 前置门禁改动

```python
# 同一时点多个载荷：不靠 ROW_NUMBER 顺序决定
tied = [r for r in rows if iso(r["available_at_iso"]) == latest]
if len({(r["status"], r["value"], r["release_id"]) for r in tied}) > 1:
    raise MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)

# 源端显式缺数
if row["status"] == "suppressed":  → state="suppressed", value=None
```

`MonthlyReport.get(series, month, *, as_of=None)`：报告月份与截面时刻分离，缺省用月末截止时刻 `23:59:59.999999+08:00`。

## 2. SAFE 取值

```python
store = SafeStore(); store.load(refs, batch_dirs=dirs)      # 登记输入，快照写前绑定
store.monthly(object_name, month, item=..., scope=..., currency=...,
              as_of=... )                                   # 缺省月末截止时刻
```

分组键严格照 `business_key`：`(period_month, item, scope, currency)`；`income/expenditure` 与 `settlement/sale` 分别映射到 a/b 列，不混表。

## 3. 实跑（冻结登记 `sample_safe_registry.json`，2 批次）

```
counts {'safe_obs': 5, 'release': 2} · registered 2 · macro 视图拒收 SAFE → VIEW_SCOPE_UNSUPPORTED
```

| 场景 | as_of | 预期 | 实际 |
|---|---|---|---|
| CB 月末截面不可见（月底后 11-05 才可用） | 2026-10-31T23:59:59.999999+08:00 | missing | `missing / None / None` |
| CB 发布后可见 | 2026-11-05T09:00:00+08:00（显式） | value 1816200 / 1446500 | `value, 1816200.0 / 1446500.0, rel_cb` |
| CB goods/all/USD | 同上 | 5133000 / 4616000 | `5133000.0 / 4616000.0` |
| CB services/customer/USD | 同上 | 900000 / 800000 | `900000.0 / 800000.0` |
| CB services/all/EUR（不存在组合） | 同上 | missing（不借组） | `missing / None / None` |
| FX customer/CNY | 2026-10-31T23:59:59.999999+08:00（默认） | 369700 / 180000 | `369700.0 / 180000.0, rel_fx` |
| FX bank_self/CNY | 同上 | 120000 / 90000 | `120000.0 / 90000.0, rel_fx` |

注意第 1 行与第 2 行是**同一报告月份**（2026-10），只有 `as_of` 不同——月末不可见与发布后可见是截面差别，不是换月份。

## 4. 测试分项

| 文件 | 数量 | 新增 |
|---|---|---|
| `tests/test_rmb_fx_monthly.py` | **12** | 同 available_at 冲突、同载荷不发散、suppressed 与 missing 分开、次月零点边界 |
| `tests/test_rmb_fx_safe_monthly.py` | **6** | 月末不可见/发布后可见、显式 as_of 边界、CB×FX 不混、item·scope·currency 不串组、conversion scope 区分、对象双向隔离 |
| `tests/test_rmb_fx_view.py` | 16 | — |
| Parquet 四组（9+12+14+20） | 55 | — |

## 5. 实跑命令

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m \
  -v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro \
  -v $PWD/tests/test_rmb_fx_monthly.py:/app/tests/test_rmb_fx_monthly.py:ro \
  -v $PWD/tests/test_rmb_fx_safe_monthly.py:/app/tests/test_rmb_fx_safe_monthly.py:ro \
  -e PYTHONPATH=/app $IMG python3 -m pytest tests/test_rmb_fx_monthly.py tests/test_rmb_fx_safe_monthly.py \
  -q -p no:cacheprovider
```

## 6. 分项结果

| 组 | 结果 |
|---|---|
| monthly | **12 passed in 4.39s** |
| safe | **6 passed in 2.04s** |
| view | 16 passed in 13.50s |
| Parquet 四组 | 55 passed in 7.27s |
| RMB FX 全组（15 文件） | **164 passed in 27.53s** |
| 原 115 条基线 | 115 passed in 2.97s |

## 7. 过程中的失败与处理（未放宽断言）

1. 次月零点用例最初改用"11 月报告月份"验证可见性 → 失败：报告月份是**数据期间**，11 月窗口里没有 10 月那行。改为同一报告月份 + 显式 `as_of` 断言，语义更准确。
2. SAFE "发布后可见" 同因失败 → 同样改为显式 `as_of=2026-11-05T09:00+08:00`。
3. 建表时 `amount_b` 误写 VARCHAR → 改为 DOUBLE（否则金额被转字符串，比较会失真）。

## 8. 边界

```
镜像未重建；生产目录/数据/容器未动；写入仅 pytest tmp_path 与宿主 ~/candidate/.../safe_sample
未接 reports.py、调度、部署；未调现网工具、未挂生产数据；D6/D7 单列
未计入 FX 月报（fx.price_month_end）——另轮验收
```

## 9. 下一关（未执行）

FX `fx.price_month_end` 的月末观测口径：各市场（CNY/USD 等）月末观测日、应有报价缺失与报价方向不得改写；不复用 SAFE 的自然月资金流口径。
