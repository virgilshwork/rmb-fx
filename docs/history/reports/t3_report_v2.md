# 任务 20261211-rmbfx-t3-001（含复审补修）

plan_sha256: 2d88d66a975572f9996bf2c7902ee0980ba0971bd3e7757ec10c0bf3d1c1ff87
feedback_sha256: f73deaab1760d3ab4ce9c5db9c80677c5a164f31a43011bb0ef9cba21bf67149
执行实例: operator@<LAN_HOST> ｜ 隔离 clone: <HOME>
测试镜像: local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210（冻结，未重建）

## 一、P1–P4 原始实现（已在前一版报告签收）

- P1 来源元数据入库（release 表加 `source_url`/`raw_uri`）+ `classify_provenance` + `provenance_table`
- P2 `compute_mom`（9 月基期 / 10 月环比，自算与官方分字段分来源）
- P3 `flash_report`（任一依赖序列环比被阻断即整份阻断）
- P4 4 条 T3 用例 + 负向对照 + 全量回归

## 二、复审补修（本轮新增）

### 1. `provenance_table()` 不再因数据类阻断崩溃
- 位置：`FxStore.provenance_table()`
- 改法：仅 `AS_OF_NAIVE`、`UNKNOWN_SERIES`（参数/配置错误）继续 `raise`；`CALENDAR_UNCOVERED` 记 `state="uncovered"`，其他数据/口径阻断记 `state="blocked:<code>"`，`release_id=None`、`meta=None`，保守归入 `synthetic_fixture`
- 效果：单行 `FX_BASIS_MISMATCH` 或 `FX_AVAILABLE_AT_AMBIGUOUS` 时，`flash_report(raise_on_block=False)` 正常返回 `{flash_status: blocked, conclusion: None, blockers: [...], provenance: {...}}`

### 2. `__all__` 导出补全
`classify_provenance` + 5 个 T3 常量（`CODE_BASE_OBSERVATION_MISSING`、`CODE_OBSERVATION_WITHDRAWN`、`CODE_OBSERVATION_SUPPRESSED`、`CODE_BASE_VALUE_ZERO`、`CODE_FLASH_BLOCKED`）已入 `__all__`，现有 10 个导出项全部可断言命中。

### 3. `base_month` 非月初入参归一化
`compute_mom()` 与 `flash_report()` 均改为 `month_window(base_month).period_start if base_month else 上月`；传入 `date(2026,9,20)` 返回 `base_month="2026-09-01"`。

### 补修新增 2 条用例
- `test_flash_report_blocks_cleanly_on_single_row_basis_mismatch_and_ambiguous`：（a）10 月行带 `17:00 HKT closing` → `FX_BASIS_MISMATCH`，flash 不抛异常、`blockers[0].code` 精确、`provenance.synthetic_fixture` 仍给出 2 条；（b）同刻冲突 → `FX_AVAILABLE_AT_AMBIGUOUS` 同样正常返回 blocked
- `test_exports_and_non_first_day_base_month_normalized`：`__all__` 含 10 个符号；`compute_mom(USDCNY, 2026-10-15, base_month=2026-09-20)` → `report_month=2026-10-01`、`base_month=2026-09-01`、`mom_status=ok`；`flash_report` 同断言

## 三、负向对照（补修前源码 + 新 2 条用例）

```
2 failed, 21 deselected in 0.68s
FAILED test_flash_report_blocks_cleanly_on_single_row_basis_mismatch_and_ambiguous
FAILED test_exports_and_non_first_day_base_month_normalized
  → AssertionError: classify_provenance 未导出
```

第一条在补修前是因 `provenance_table` 重抛 `FX_BASIS_MISMATCH` 导致 `flash_report` 抛异常；第二条命中 `__all__` 缺导出与 `base_month` 未归一化。

## 四、补修后回归

- 定向 `tests/test_rmb_fx_fx_monthly.py`：**23 passed in 15.16s**（21 → 23）
- 全量：**193 passed in 46.08s**（0 failed、0 skipped）

```
11 + 6 + 23 + 18 + 16 + 13 + 9 + 12 + 20 + 14 + 11 + 10 + 6 + 8 + 16 = 193
batch1_fixes 11 · contracts 6 · fx_monthly 23 · gates 18 · gates_strict 16 ·
monthly 13 · parquet 9 · parquet_contract 12 · parquet_coverage 20 ·
parquet_replay 14 · publish 11 · safe_monthly 10 · selection 6 ·
versioning 8 · view 16
```

## 五、来源分级分栏表（合成夹具 vs 可核对来源）

| 轮次 | 日历来源 | 发布时点来源 | 归类 | 说明 |
|---|---|---|---|---|
| 全部运行夹具 | `official calendar`（通用占位） | `https://example/...` + `file://fixture/...` | **synthetic_fixture** | 驱动测试的日历与 release 全是合成构造 |
| 来源分级用例（可核对栏） | `CFETS 银行间交易日历公告（2026 年版）` | `https://www.chinamoney.com.cn/...` + `verified_timestamp` + 非空 sha256 | **verifiable_source** | **夹具伪造官方域名与时间戳格式**，仅验证分类逻辑 |
| 缺发布时点的月份 | 同上（可核对口径） | 无 release | **synthetic_fixture**（保守） | 没有可核对发布来源即不列入可核对栏 |
| 单行阻断（补修后） | 同上 | 阻断行无有效 release 元数据 | **synthetic_fixture**（保守） | `state="blocked:CODE"`，不中断汇总 |

**结论不变**：本轮没有任何真实 CFETS/外汇交易中心数据，`verifiable_source` 只证明分类逻辑正确，不构成数据来源可信证明。

## 六、隔离提交

```
commit 1137b85  feat(rmb_fx): T1 日历覆盖门禁 + T2 选版顺序与口径校验 + T3 基期/环比/Flash 与来源分级
parent dbb95eb
4 files changed, 985 insertions(+), 42 deletions(-)
  src/domains/rmb_fx/fx_monthly.py   | 417 +++++++++++++++---
  src/domains/rmb_fx/gates.py        |   4 +
  tests/test_rmb_fx_fx_monthly.py    | 587 +++++++++++++++++-
  tests/test_rmb_fx_gates_strict.py  |  19 +
```

`git status -sb`：`## feat/rmb-fx-parquet-batches`（干净，无未跟踪改动）

未做：不 merge、不 push、不重建镜像、不碰 `<APP_CONFIG>`、不接 `reports.py`/调度。

## 七、执行命令（原样）

```bash
docker run --rm --network none -v <HOME> -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"
```

## 八、未覆盖

D6/D7 单列；真实 CFETS 数据接入、报告层与调度均不在本轮范围。
