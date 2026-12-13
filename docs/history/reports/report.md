# 任务 20261211-rmbfx-t1-001

plan_sha256: 8eeb74ca17df3aa3d603b559b197ce942f61a2e8621af52d11c6639b478f183a
执行实例: operator@<LAN_HOST> ｜ 隔离 clone: <HOME> @ dbb95eb）
测试镜像: local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210（冻结，未重建）

## P1 日历覆盖连续性（区间合并而非 min..max）✅
- 修改：`FxStore.expected_observation()` 改为拉取该 `(series_id, calendar_version)` 的全部去重 `(coverage_start, coverage_end)`，按起点排序后合并重叠或首尾相接区间（`next_start <= cur_end + 1d`），仅当存在单一连续区间完整包含整月才放行。
- 实测：两段覆盖 `2026-01-01..10-15` 与 `2026-10-20..12-31`，10 月查询抛 `CALENDAR_UNCOVERED`，消息含 `2026-10-15`、`2026-10-20`；9 月（完整落在第一段内）返回 `2026-09-30`。
- 实测：序列只带 `cal-cnh-2025`（规则要 `cal-cnh-2026`）→ `CALENDAR_UNCOVERED`，消息含 `cal-cnh-2026`。
- 证据：`artifacts/pytest_full.txt`、`artifacts/t1_changes.patch`

## P2 OBSERVATION_MISSING 落地并与 CALENDAR_UNCOVERED 分开 ✅
- 新增常量 `CODE_CALENDAR_UNCOVERED` / `CODE_OBSERVATION_MISSING`；`FxStore.get(..., require_observation: bool = False)`。
- 缺可见记录、或有记录但 `observed_date != expected`：默认返回 `state=missing`、`error_code=OBSERVATION_MISSING`、`value/observed_date=None`、`reason` 含 no backfill；`require_observation=True` 时抛 `ViewError(OBSERVATION_MISSING)`。
- 撤回路径保持 `state=withdrawn`、`error_code=None`，`require_observation=True` 也不混报为缺报价。
- 实测：缺报价用例（CNY 只有 10-29 报价、CFETS 10-30 有报价、CNH 10-29 有值）→ CNY `missing + OBSERVATION_MISSING`，CNH 有值、CFETS `103.77` 不被借用；`require_observation=True` 抛 `OBSERVATION_MISSING`；同序列未覆盖月份 `2027-03` 抛 `CALENDAR_UNCOVERED`，两者 code 不同。

## P3 测试新增与强化 ✅
- 文件：`tests/test_rmb_fx_fx_monthly.py`，10 → 13 条。
- 新增：`test_calendar_coverage_gap_and_version_isolation_uncovered`、`test_calendar_uncovered_vs_observation_missing_separated`、`test_withdrawn_does_not_resurrect_or_backfill_prior_day`。
- 强化：`test_missing_quote_does_not_backfill_or_borrow`（加入 CFETS 10-30 报价 + `error_code`/`observed_date`/`require_observation` 断言）。
- 既有断言未放宽：本轮删除的 4 行均为该强化用例内被更强写法替换（多批次 load、`at` 复用、CNH 断言保留）。

## P4 回归与负向对照 ✅
- 全量：**182 passed in 36.30s**（15 个 rmb_fx 测试文件）
- 基线（dbb95eb，不含本轮新增用例）：**179 passed in 34.30s**
- 负向对照（基线源码 + 新测试）：**4 failed, 9 passed**
  - `test_missing_quote_does_not_backfill_or_borrow`（KeyError: 'error_code'）
  - `test_calendar_uncovered_vs_observation_missing_separated`（缺 `require_observation`）
  - `test_calendar_coverage_gap_and_version_isolation_uncovered`（旧 min..max 放行，DID NOT RAISE）
  - `test_withdrawn_does_not_resurrect_or_backfill_prior_day`（KeyError: 'error_code'）

## 分项计数（per file）

```
11 + 6 + 13 + 18 + 15 + 13 + 9 + 12 + 20 + 14 + 11 + 10 + 6 + 8 + 16 = 182
batch1_fixes 11 · contracts 6 · fx_monthly 13 · gates 18 · gates_strict 15 ·
monthly 13 · parquet 9 · parquet_contract 12 · parquet_coverage 20 ·
parquet_replay 14 · publish 11 · safe_monthly 10 · selection 6 ·
versioning 8 · view 16
```

## 增量 diff

```
 src/domains/rmb_fx/fx_monthly.py | 62 ++++++++++++++++++++-------   (+62/−21)
 tests/test_rmb_fx_fx_monthly.py  | 118 ++++++++++++++++++++++++++++--  (+118/−4)
 2 files changed, 180 insertions(+), 25 deletions(-)
```

工作区仅这两个文件（`artifacts/git_status.txt`）；未提交、未动生产、未重建镜像、未接 reports.py/调度。

## 执行命令（原样）

```bash
docker run --rm --network none -v <HOME> -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"
```

## 执行方备注（两个环境要点，供后续轮次参考）

1. 镜像内 `PYTHONPATH=/app`，会把 `src` 解析到镜像自带副本；挂载 clone 测试时必须显式 `-e PYTHONPATH=/workspace`，否则报 `No module named 'src.domains.rmb_fx.fx_monthly'`。
2. 用 `sh -c "pytest ... tests/test_rmb_fx_*.py"` 让通配符在容器内展开；外层传入会在宿主 shell 展开失败（本轮首跑踩到，已重跑）。

## 未覆盖

T2（候选筛选顺序 + 序列口径校验）、T3（9 月基期 / 10 月环比 / Flash）按 plan 未执行。
