# Round-01 执行报告：宏观特例规则 + `macro.series` 契约 + D2 S-1/S-2 收口（Task D3）

- **任务 ID**：`20261214-rmb-fx-macro-special-rules`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-macro-special-rules`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`22318ffaeea14267fcdf1331fbb09bed655e0317`
- **输入 plan commit SHA**：`1c2ebbf115c0ebeda1c5256dcb6c3c1c24b961bb`
- **实现 commit SHA（`impl_sha`）**：`f7f6715e4c1fc7bb452933ed800e25bc2a1c561c`
- **本地回归 `local_sha`**：`f7f6715e4c1fc7bb452933ed800e25bc2a1c561c`（工作区 0 项未提交）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49241233051`，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-macro-special-rules`，起点 `1c2ebbf`（plan），父 `784afa4` / `22318ff` |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测 | `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/monthly.py         | 513 +++++++++++++++++++++++++++++++
src/domains/rmb_fx/parquet_batch.py   |  49 ++++
src/domains/rmb_fx/publish.py         |   2 +
src/domains/rmb_fx/report_snapshot.py |  55 ++--
src/domains/rmb_fx/gates.py           |  (新增 check_macro_series_row 与导出)
tests/test_rmb_fx_monthly.py          | 504 +++++++++++++++++++++++++++++++
tests/test_rmb_fx_parquet.py          | 182 ++++++++++++
tests/test_rmb_fx_report_snapshot.py  | 171 +++++++++++-
8 files changed, 1472 insertions(+), 25 deletions(-)
```

`contracts.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`view.py`、`requirements.txt`、`ci.yml` 零改动。`MonthlyValue` 与 `MonthlyReport.get()` 签名/`to_json()` 8 键格式零漂移。

## 3. 口径落地（对照 plan 第 3~4 节）

**D3-1（旧断言同步）**：全仓受影响既有断言仅 `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none` 两行占位断言，已按四态精确替换（`reported` / `pending_release` + 7 键 `prior_reference` / `withdrawn` / `suppressed`），并保留原 `value is None` 与 `49.5 not in [...]` 断言；函数名未改，节点 ID 连续。

**D3-2（返回结构）**：新增 4 个只读 dataclass（`StepRateValue` 9 键、`CombinedPeriodValue` 12 键、`PpChangeValue` 16 键、`MacroWithPriorValue` 10 键），全部带 `to_json()`；`MonthlyValue` 未触碰。

**D3-3**：回看月份遇 `AVAILABLE_AT_AMBIGUOUS` 立即上抛，不跳过；上期数值非有限抛 `OBSERVATION_INVALID`，绝不写入 `prior_reference`。

**D3-4**：`view.py` 零改动，`macro.series` 批次传 `ViewStore.load()` 仍抛 `VIEW_SCOPE_UNSUPPORTED`（D3-19 固化）。

**`E` 频两段式**：`get_step_rate` 严格 `period_start == period_end` 过滤（整月区间行与合并期行天然排除），Python 侧带时区微秒比较 `available_at <= cutoff`（规避 DuckDB double epoch 在 `.999999` 的舍入），第一段按生效日分组选版并整点剔除 `withdrawn`，第二段取最大生效日；`suppressed` 保留状态不回退。

**1–2 月合并期**：`get_jan_feb_combined` 只接受 2 月、精确匹配 `[year-01-01, 02-28/29]`，四态均带 `period_label="1–2 月"`、`is_combined_period=True`；既有 2 月单月 `get()` 在平年与闰年下均不误读合并期行（D3-06 双场景固化）。

**pp 变动**：`pp_change = current - base`、`unit="pp"`；缺省 `as_of` 两期同截面；阻断码按「先基期后当期」精确取 `BASE_OBSERVATION_MISSING` / `OBSERVATION_MISSING` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED` / `OBSERVATION_INVALID`；平盘归一为 `0.0`（无 `-0.0`）。

**上期参考**：`display_status` 五态；仅 `pending_release` 回看（`max_lookback_months` 默认 1，`0` 合法但不回看，负/布尔/浮点抛 `LOOKBACK_INVALID`）；命中值给 7 键 `prior_reference`，撤回/屏蔽恒 `None`。

**`macro.series`**：12 列全 `VARCHAR`，`SCHEMAS`/`ROW_GATES` 登记，**不进 `REQUIRES_RELEASE`**，新增 `read_macro_series()` 回读；`publish_parquet_batch` 与 `load_batch` 往返正常（`releases == {}`）。

**S-1**：非有限判定移到 `candidates` 分类之后，按 `spread_res` / `change_res` 各自是否 `ok` 独立触发，且与 `blockers` 中已有 `OBSERVATION_INVALID` 去重。
**S-2**：`build_report_snapshot` 中 `if not need_macro: macro_list = ()` 两行已删除（D3-15 用 `inspect.getsource` 固化）。

## 4. 测试同步（仅 1 处，零放宽）

| 位置 | 改动 | 是否放宽 |
|---|---|---|
| `tests/test_rmb_fx_report_snapshot.py` `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none` | 2 行占位断言 → 四态精确断言（含 7 键 `prior_reference` 全等） | 否，覆盖更严 |

其余 247 条既有 `rmb_fx` 测试零改动。

## 5. 负向对照（未改 `src/`，仅新增用例）

```
$ pytest -q tests/ -k test_d3_
FFFFFFFFFFFFFFFFFF                                                      [100%]
19 failed, 273 deselected in 19.96s
NEGCTL_EXIT=1
```

19 条新增用例逐条在实现前失败（缺 4 个方法与 4 个 dataclass、缺 `macro.series` SCHEMAS/ROW_GATES/`read_macro_series`、`display_status` 仍为占位 `None`、S-1 旁路仍存在、S-2 死代码仍在）。

## 6. 四组隔离回归（`local_sha = f7f6715e4c1fc7bb452933ed800e25bc2a1c561c`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `test_rmb_fx_fx_monthly.py` | **34 passed** | 29.25s | 0 |
| ① | `test_rmb_fx_monthly.py` | **24 passed**（13+11） | 23.30s | 0 |
| ① | `test_rmb_fx_report_snapshot.py` | **34 passed**（30+4） | 178.75s | 0 |
| ① | `test_rmb_fx_parquet.py` | **13 passed**（9+4） | 1.98s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **267 passed**（248+19） | 290.75s | 0 |
| ③ | `tests/` | **292 passed**（273+19） | 287.63s | 0 |

全部 `0 failed / 0 skipped / 0 errors`，与 plan 第 6 节 `34 / 24 / 34 / 13 → 267 / 292` 逐项一致。

## 7. 云端 GitHub Actions（双绿门槛云端侧）

PR #13（head `89eb53cd`）创建后云端自动运行：

```
run 49241233051   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
267 passed   （Run rmb_fx tests，193.36s）
292 passed   （Run full test suite，167.97s）
```

说明：工作流只跑 rmb_fx 与仓库全量两组；定向 34 / 24 / 34 / 13 只在本地执行（第 6 节）。本段补记后 head 变更会触发新的 run，评审以 PR 最新 `head` 为准。

## 8. 用例覆盖（D3-01 ~ D3-19）

| 编号 | 覆盖点 | 结果 |
|---|---|---|
| D3-01 | 月末取最新生效日（1.65）、次月生效行不取、截止后修订仅在更晚 `as_of` 可见（1.60）、微秒边界包含、`to_json()` 9 键 | PASS |
| D3-02 | 同生效日 `withdrawn` 整点剔除并回退到 09-15 的 1.80（不复活 1.70）；仅撤回节点与空序列均 `STATE_MISSING` | PASS |
| D3-03 | `suppressed` 保留状态不回退（`effective_date` 仍为 10-10）；整月区间行 `[10-01, 10-31]` 被排除 | PASS |
| D3-04 | 同刻跨时区（`+08:00` 与 UTC）不同载荷 → `AVAILABLE_AT_AMBIGUOUS`（消息含两 release）；同载荷不算歧义；无时区 `as_of` → `AS_OF_NAIVE`；`NaN` → `OBSERVATION_INVALID` | PASS |
| D3-05 | 平年 `02-28` / 闰年 `02-29` 合并期正确读取并带 `1–2 月` 标签、12 键 `to_json()`；非 2 月 → `INVALID_COMBINED_MONTH`；`withdrawn`/`suppressed`/`missing`/歧义/无时区各态正确 | PASS |
| D3-06 | 仅有合并期行时 2 月单月 `get()` 为 `STATE_MISSING`；合并期与单月并存时二者互不串读（4.1 vs 5.2）；闰年同验 | PASS |
| D3-07 | 显式 `as_of=10-01` 只见 9 月 1.5；缺省同截面见 1.6（不见 11-05 的 1.9）；仅 1.5 的库得 `pp_change == 0.8`、同截面库得 0.7；平盘 `0.0` 无 `-0.0`；`BASE_MONTH_INVALID` / `AS_OF_NAIVE` 快速失败 | PASS |
| D3-08 | 基期缺、当期缺、撤回、屏蔽、`NaN`、`Inf`、同刻歧义 7 类：`blocked` + 精确码；`strict=True` 抛对应 `MonthlyError`；歧义直接抛 | PASS |
| D3-09 | 5 序列 `display_status` 精确；仅「当月缺+上月有值」给 7 键 `prior_reference`（含 `is_current_month=False`、`excluded_from_attribution=True`、`label="非本月值"`）；录回/屏蔽恒 `None` | PASS |
| D3-10 | `max_lookback_months=0` 不回看；`=2` 跨年回看至 `2025-11-01`；负/`True`/浮点 → `LOOKBACK_INVALID`；上期歧义 → `AVAILABLE_AT_AMBIGUOUS`；上期 `NaN` → `OBSERVATION_INVALID` | PASS |
| D3-11 | `monthly.__all__` 覆盖既有 11 项 + 新增 12 项；`get()` 仍返 `MonthlyValue` 且 `to_json()` 8 键 | PASS |
| D3-12 | `official` 5 序列：`reported` / `pending_release`+参考 / `pending_release` 无参考 / `withdrawn` / `suppressed`；`ready`、4 条 advisories、跨 `generated_at` 哈希一致、落盘回放全等；`flash` 仍 `skipped` 且 `summary["macro"] is None` | PASS |
| D3-13 | 9 月 `cn_pmi` 同刻双载荷 → `official` `blocked`、码只在 `blockers`、`strict=True` 抛 `SNAPSHOT_BLOCKED` | PASS |
| D3-14 | S-1 两方向（当期 `ok+NaN` / 基期 `ok+Inf`）：均 `blocked`，`OBSERVATION_INVALID` 精确 1 条且不进 `advisories`，非有限字段清洗为 `None`，`payload_bytes` 可 JSON 解析 | PASS |
| D3-15 | `inspect.getsource` 确认无 `if not need_macro:`；`flash` + `macro_series` 仍 `ready`、`skipped` | PASS |
| D3-16 | `SCHEMAS["macro.series"]["v1"]` 与 `MacroSeries` 字段集完全一致（12 列）、不在 `REQUIRES_RELEASE`、在 `ROW_GATES`；`read_manifest`/`load_batch`（`releases == {}`）/`read_rows`/`read_macro_series` 往返全等；`publish_batch` 成功 | PASS |
| D3-17 | 8 类空/空白文本 → `FIELD_INVALID`；4 类裸字符串枚举 → `ENUM_INVALID`；重复主键 → `DUPLICATE_BUSINESS_KEY`；失败后无 `manifest.json`、无 `.staging-*` 残留 | PASS |
| D3-18 | 删列 → `SCHEMA_COLUMN_MISMATCH`；改类型 → `SCHEMA_TYPE_MISMATCH`；对 `macro.observation` 调用 → `OBJECT_MISMATCH` | PASS |
| D3-19 | `macro.series` 批次传 `ViewStore.load()` → `VIEW_SCOPE_UNSUPPORTED`，`store.count()` 为 `{"obs": 0, "release": 0}` | PASS |

## 9. 验收标准对照（严格沿用 plan 原始编号）

| 编号 | 验收项 | 结论 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围、契约隔离与既有覆盖保真 | PASS | 第 2 节 diffstat；第 4 节仅 1 处同步；D3-11 / D3-19 |
| AC-2 | 负向对照有效 | PASS | 第 5 节 `19 failed` / `NEGCTL_EXIT=1` |
| AC-3 | `E` 频政策利率阶梯两段式选版 | PASS | D3-01 ~ D3-04 |
| AC-4 | 1–2 月合并期隔离与显式读取 | PASS | D3-05 / D3-06 |
| AC-5 | 同比百分点变动 | PASS | D3-07 / D3-08 |
| AC-6 | `get_with_prior_reference` 与槽位激活 | PASS | D3-09 / D3-10 / D3-12 / D3-13 |
| AC-7 | `macro.series` 契约与行级门禁 | PASS | D3-16 / D3-17 / D3-18 |
| AC-8 | S-1 回归与 S-2 清理 | PASS | D3-14 / D3-15 |
| AC-9 | 四组计数精确达标 | PASS | 第 6 节 `34 / 24 / 34 / 13 → 267 / 292` |
| AC-10 | 双绿门槛与合并策略 | 本地 PASS；云端见第 7 节 | 第 6 节 |
| AC-11 | 报告编号与脱敏规范 | PASS | 本节 AC-1~AC-11；`hermes <hermes@local>`；私网 IP/私有路径/邮箱/凭据扫描为空 |

## 10. 未运行项与阻塞项

- 未运行：D4 离线渲染器与人工政策事件清单、D5 后续任务、真实数据接入、生产镜像。
- 未合并 PR、未开 round-02。
- 阻塞项：无。
- 说明：`macro.series` 的 `REQUIRES_RELEASE` 排除属 plan 明示裁决（与 `ref.trading_calendar` 同为无 `release_id` 的元数据对象），若后续校验需要 release 覆盖，应另建对象而非改本表。
