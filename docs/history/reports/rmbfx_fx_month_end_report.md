# fx.price_month_end 隔离取值（USD/CNY · USD/CNH · CFETS）

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `ca6569c`
**提交**：`dbb95eb` · **5 files changed, 660 insertions(+)**

```
src/domains/rmb_fx/fx_monthly.py          +363 / -0（新）
src/domains/rmb_fx/gates.py                +19 / -0（check_calendar_row）
src/domains/rmb_fx/parquet_batch.py        +11 / -0（ref.trading_calendar 列契约）
src/domains/rmb_fx/publish.py               +2 / -0（ROW_GATES）
tests/test_rmb_fx_fx_monthly.py           +265 / -0（新）
```

冻结镜像 `sha256:fd3ee7f2…bd2f`（未重建）。
**未计入本轮**：9 月基期、环比派生值、Flash 快评。

---

## 1. 各序列规则与日历版本

| 序列 | 类型 | 日历版本 | 收盘 / 观测口径 | time_basis |
|---|---|---|---|---|
| `fx.usd_cny` | bilateral_rate | `cal-cny-2026` | CFETS 银行间 **16:30 Asia/Shanghai** 收盘价 | `16:30 CST closing` |
| `fx.usd_cnh` | bilateral_rate | `cal-cnh-2026` | 香港离岸 **17:00 Asia/Hong_Kong** 收盘价 | `17:00 HKT closing` |
| `cfets.rmb_index` | index_level | `cal-cfets-2026` | 官方 CFETS 人民币汇率指数；`observed_date` 与 `release.available_at` 单列 | 无（指数非双边报价） |

应有观测日 = **该序列自己版本的日历**里，该月最后一个 `expected_value=True` 的日期（不是共享的月末日）。

## 2. 冻结登记（`sample_fx_registry.json`）

```json
{"batch_set":"sample_fx_month_end_20261210",
 "batches":[{"dataset":"ref.trading_calendar","batch_id":"cal-batch","manifest_sha256":"…"},
            {"dataset":"fx.price_month_end","batch_id":"fx-rel_oct_all","manifest_sha256":"…"}]}
```

冻结输入下 `counts {'fx_obs': 3, 'cal': 5, 'release': 1}`，登记 2 条。

## 3. 逐场景：as_of 与预期/实际

| 场景 | as_of | 预期 | 实际 |
|---|---|---|---|
| USD/CNY 月末截面（公布前） | 2026-10-31T23:59:59.999999+08:00 | missing（应有观测日 10-30） | `missing / value=None / exp=2026-10-30 / obs=None` |
| USD/CNH 月末截面（公布前） | 同上 | missing（应有观测日 **10-29**） | `missing / exp=2026-10-29 / obs=None` |
| CFETS 月末截面（公布前） | 同上 | missing（应有观测日 10-30） | `missing / exp=2026-10-30 / obs=None` |
| USD/CNY 公布后可见 | 2026-11-02T09:30:00+08:00 | 7.1234，方向 `cny_per_usd`，口径 16:30 CST | `value / 7.1234 / cny_per_usd / 16:30 CST closing` |
| USD/CNH 公布后可见 | 同上 | 7.15，方向 `cny_per_usd`，口径 17:00 HKT | `value / 7.15 / cny_per_usd / 17:00 HKT closing` |
| CFETS 公布后可见 | 同上 | 103.77，`quote_direction=None`，官方环比 0.55 | `value / 103.77 / dir=None / mom=0.55` |
| 日历不覆盖 2027-03 | 任意 | `CALENDAR_UNCOVERED` | `CALENDAR_UNCOVERED`（消息带覆盖窗口 2026-12-31） |
| 缺报价（CNY 仅有 10-29 的有效报价） | 2026-11-10T00:00+08:00 | `OBSERVATION_MISSING`，不回填、不借市场 | `missing / value=None / obs=None`，reason 明确 no backfill |

三个序列的应有观测日并不共享：10-30 / **10-29** / 10-30（至少两个不同，CNH 的 10-30 在它自己的日历里 `expected_value=False`）。

## 4. 测试清单（10 条）

| 测试 | 断言 |
|---|---|
| `test_expected_observation_dates_are_per_series` | CNY 10-30、CNH 10-29、CFETS 10-30；`len(set)>1`；两套日历版本/口径不同；CFETS 无 time_basis |
| `test_bilateral_invisible_before_publication_then_visible` | 月末缺失 → 可用时点后 7.1234、obs 10-30 |
| `test_cnh_uses_its_own_expected_date` | CNH 期望与观测均为 10-29，日历版本 `cal-cnh-2026` |
| `test_calendar_uncovered_month_is_reported_separately` | 2027-03 → `CALENDAR_UNCOVERED` |
| `test_missing_quote_does_not_backfill_or_borrow` | 仅 10-29 有报价 → CNY 仍 `missing`；同月 CNH 有值证明不是整月无数据 |
| `test_withdrawn_does_not_resurrect` | 撤回后 `withdrawn / None`，release 为撤回版本 |
| `test_quote_direction_and_time_basis_are_preserved` | 7.1234 不倒数；`usd_per_cny` 行仍按原方向存值 |
| `test_cfets_index_has_observed_date_and_official_mom_without_quote_direction` | 103.77、obs 10-30、kind index_level、dir=None、mom=0.55 |
| `test_same_instant_same_value_but_different_observed_date_is_rejected` | 同刻同值 7.1234、观测日 10-30 vs 10-29 → `FX_AVAILABLE_AT_AMBIGUOUS` |
| `test_same_instant_identical_payload_is_not_ambiguous` | 同刻同载荷 → 正常取值 |

## 5. 配套改动（必要，不含放宽）

- `ref.trading_calendar` 原先不在列契约白名单里，日历批次无法发布 → 新增 `v1` 列契约（7 列）。
- 新增 `check_calendar_row`：文本口径齐全 + 日期必须落在 `coverage_start..coverage_end`，否则 `CALENDAR_OUT_OF_COVERAGE`。

## 6. 实跑命令与分项计数

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m \
  -v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro \
  -v $PWD/tests/test_rmb_fx_fx_monthly.py:/app/tests/test_rmb_fx_fx_monthly.py:ro \
  -e PYTHONPATH=/app $IMG python3 -m pytest tests/test_rmb_fx_fx_monthly.py -q -p no:cacheprovider
```

| 组 | 结果 |
|---|---|
| `test_rmb_fx_fx_monthly.py` | **10 passed in 4.10s** |
| Parquet 四组（9+12+14+20） | 55 passed in 7.19s |
| RMB FX 全组（16 文件） | **179 passed in 33.92s** |
| 原 115 条基线 | 115 passed in 2.86s |

## 7. 过程中遇到的阻塞（未放宽）

`publish_parquet_batch` 拒绝 `ref.trading_calendar`（`UNSUPPORTED_OBJECT`）——这是列契约门禁在正常工作，不是要绕过的障碍；按要求补列契约与行门禁后才继续，未用临时写盘或私有格式规避。

## 8. 边界

```
镜像未重建；生产目录/数据/容器未动；写入仅 pytest tmp_path 与宿主 ~/candidate/.../fx_sample
未接 reports.py、调度、部署；未调现网工具、未挂生产数据；D6/D7 单列
9 月基期、环比派生、Flash 未计入本轮
```

## 9. 下一关（未执行）

9 月基期 / 环比派生值（自算 vs 官方 `official_mom_pct` 分离）/ Flash 快评口径——需单独验收，仍不接 reports.py 与调度。
