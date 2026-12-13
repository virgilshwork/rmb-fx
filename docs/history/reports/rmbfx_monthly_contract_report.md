# 月报数据契约（隔离验收）

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `c76d184`
**本轮提交**：`9a20d5e` · **2 files changed, 352 insertions(+), 0 deletions(-)**

```
src/domains/rmb_fx/monthly.py     +146 / -0
tests/test_rmb_fx_monthly.py      +206 / -0
```

**冻结镜像**：`sha256:fd3ee7f2…bd2f`（未重建，只读挂载源码）
**验收范围**：仅 `macro.observation`。SAFE / FX 的月报查询**不计入**本轮通过范围。

---

## 0. 口径（先说清，再谈结果）

| 项 | 取值 |
|---|---|
| 报告月份 | `month` 的自然月：`period_start` = 月初，`period_end` = 月末 |
| 截止时刻 `as_of` | 月末最后一天 **23:59:59.999999** |
| 时区 | **UTC+08:00**（Asia/Shanghai 无夏令时，固定偏移，不依赖镜像内 tzdata） |
| 边界 | **包含**：`release.available_at <= as_of` 才可见（`cutoff_inclusive=True`） |
| 选版依据 | `release.available_at`；批次 `published_at` 不参与 |
| 结果三态 | `value` / `withdrawn` / `missing`，**分开报**，不合并成一个空值 |

```python
month_window(date(2026,10,1))
→ period_start 2026-10-01, period_end 2026-10-31,
  as_of 2026-10-31T23:59:59.999999+08:00, cutoff_inclusive=True
```

## 1. 实跑（冻结登记 + 只读批次集合）

样例冻结登记：`sample_monthly_registry.json`（6 批次，`macro.observation`）。
视图加载：`counts {obs: 6, release: 6}`，登记 6 条。

| 场景 | 报告月份 | 显式 as_of | 预期 | 实际 | 选中版本 |
|---|---|---|---|---|---|
| 截止前已有值 | 2026-10 | 2026-10-31T23:59:59.999999+08:00 | value 2.3 | `value 2.3` | `rel_oct_v1`（avail 10-20 10:00） |
| 截止时刻恰好可用 | 2026-07 | 2026-07-31T23:59:59.999999+08:00 | value 1.7 | `value 1.7` | `rel_jul_edge`（avail = 07-31 23:59:59.999999） |
| 截止后才可用的修订 | 2026-10 | 2026-10-31T23:59:59.999999+08:00 | 仍是 2.3，不被 11-05 的 2.4 覆盖 | `value 2.3 / rel_oct_v1` | `rel_oct_v2` 在库但不可见 |
| 最新可见版本已撤回 | 2026-09 | 2026-09-30T23:59:59.999999+08:00 | withdrawn / NULL | `withdrawn / value=None` | `rel_sep_wd`（avail 09-25 09:00） |
| 目标期间仅有截止后版本 | 2026-11 | 2026-11-30T23:59:59.999999+08:00 | missing，不借他期 | `missing / None / release=None` | — |
| 目标期间无任何记录 | 2026-08 | 2026-08-31T23:59:59.999999+08:00 | missing | `missing / None / release=None` | — |

补充：10 月批次的**批次发布时刻**故意设为 2026-12-01（晚于截止时刻），结果不受影响——批次发布时间没有冒充源数据可用时点。

## 2. 测试清单（8 条，分项）

| 测试 | 断言 |
|---|---|
| `test_month_window_declares_cutoff_timezone_and_inclusiveness` | 期间边界、as_of、UTC+08:00、`cutoff_inclusive=True` |
| `test_value_available_before_cutoff` | 截止前可用 → value 2.3；批次发布时刻晚于截止不影响 |
| `test_value_available_exactly_at_cutoff_is_visible` | `available_at == as_of` → 可见（边界包含） |
| `test_revision_available_after_cutoff_does_not_override` | 截止后修订不覆盖；两版本都在库，更晚 as_of 能看到 2.4 |
| `test_month_with_only_post_cutoff_release_is_missing` | 仅截止后版本 → missing |
| `test_withdrawn_returns_null_without_resurrection` | withdrawn / NULL，旧值 2.3 不复活 |
| `test_withdraw_available_after_cutoff_is_not_yet_visible` | 截止后才生效的撤回 → 当时仍是 2.3 |
| `test_missing_month_does_not_borrow_other_period` | 9 月缺数不借 10 月的值 |

保留：现有三批次回放（`test_rmb_fx_view.py` 16 条）与写后回滚断言。

## 3. 实跑命令

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m \
  -v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro \
  -v $PWD/tests/test_rmb_fx_monthly.py:/app/tests/test_rmb_fx_monthly.py:ro \
  -e PYTHONPATH=/app $IMG python3 -m pytest tests/test_rmb_fx_monthly.py -q -p no:cacheprovider

# 场景实跑（写权限仅限宿主 ~/candidate/.../monthly_sample）
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=64m \
  -v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro \
  -v /tmp/demo_monthly.py:/probe/demo_monthly.py:ro \
  -v $BASE/monthly_sample:/monthly_sample:rw -e PYTHONPATH=/app $IMG python3 /probe/demo_monthly.py
```

## 4. 分项结果

| 组 | 结果 |
|---|---|
| `test_rmb_fx_monthly.py` | **8 passed in 2.99s** |
| `test_rmb_fx_view.py` | 16 passed in 13.52s |
| Parquet 四组（9+12+14+20） | 55 passed in 7.24s |
| RMB FX 全组（13 文件） | **154 passed in 23.68s** |
| 原 115 条基线 | 115 passed in 2.81s |

## 5. 边界

```
镜像      未重建；未加标签
生产      目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb mtime 未变、RestartCount=0）
写入      仅 pytest tmp_path 与宿主 ~/candidate/.../monthly_sample
未做      reports.py、调度、部署；未调现网工具、未挂生产数据；D6/D7 单列
未计入    SAFE / FX 的月报查询（本轮范围外，需另轮验收）
```

## 6. 下一关（未执行）

SAFE / FX 的月报数据契约（同一套口径换对象：`safe.crossborder_monthly`、`safe.fx_conversion_monthly`、`fx.price_month_end`），或先做报告层接口评估——两者都不接 reports.py 与调度，需单独授权。
