# 任务 20261211-rmbfx-t3-001

plan_sha256: 2d88d66a975572f9996bf2c7902ee0980ba0971bd3e7757ec10c0bf3d1c1ff87
执行实例: operator@<LAN_HOST> ｜ 隔离 clone: <HOME> dbb95eb + T1/T2 未提交改动）
测试镜像: local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210（冻结，未重建）

## P1 来源元数据入库 + 来源分级 ✅
- `_REL_COLUMNS` 增加 `source_url`、`raw_uri`；`_merge()` 落这两列；`load()` 的 `rel_new` 占位符由固定 8 改为按实际列数（新增列后仍安全）
- 新增 `classify_provenance(cal_basis, release_meta)`：日历口径为空/`official calendar`/含 synthetic|fixture，或 release 缺失、`source_url` 含 example/fixture/invalid、`raw_uri` 为 `file://fixture/` → `synthetic_fixture`；`verified_timestamp|verified_date_only` + 非占位 `source_url` + 非 fixture `raw_uri` + 非空 `raw_sha256` + 写明出处的日历口径 → `verifiable_source`
- 新增 `FxStore.provenance_table(series_ids, months, as_of=)`，两栏各自给出 `calendar_version / calendar_basis / release_id / availability_basis / available_at / source_url / raw_uri / state`

## P2 compute_mom（9 月基期 / 10 月环比）✅
- 新增 `BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`BASE_VALUE_ZERO`
- `self_mom_pct = (current - base)/base*100`，来源固定 `computed:fx.price_month_end`；`official_mom_pct` 仅在指数口径且当期有值时填，来源 `official:cfets.announcement` —— 两者分字段、分来源，官方值绝不填进自算字段
- 阻断优先级：基期 missing → 当期 missing → withdrawn → suppressed → `check_fx_comparable`（口径/方向）→ 非有限 → 基期 0
- 实测：USDCNY `(7.0700-7.0000)/7.0000*100`；CFETS 自算 `(103.77-103.20)/103.20*100` 与官方 `0.55` 并存

## P3 flash_report（环比被阻断即阻断 Flash）✅
- 新增 `FLASH_BLOCKED`；逐序列 `compute_mom(strict=False)`，任一 `mom_status != ok` → `flash_status=blocked`、`conclusion=None`、`blockers` 带精确码；`raise_on_block=True` 抛 `FLASH_BLOCKED`
- 全绿时 `conclusion` 每序列分列 `level / self_mom_pct / self_mom_source / official_mom_pct / official_mom_source`，并同时返回 `provenance` 两栏

## P4 测试、负向对照与回归 ✅
- 新增 4 条：`test_sep_base_oct_mom_computed_and_official_separated`、`test_official_mom_present_but_self_base_missing_blocks_flash`、`test_base_invisible_withdrawn_zero_or_basis_mismatch_blocks_mom_and_flash`、`test_provenance_table_splits_synthetic_and_verifiable_sources`
- 定向 `tests/test_rmb_fx_fx_monthly.py`：**21 passed in 13.68s**（17 → 21）
- 全量：**191 passed in 44.66s**
- 负向对照（T2 源码 + T3 测试）：**4 failed, 17 passed**，失败原因均为 `AttributeError: 'FxStore' object has no attribute 'compute_mom'/'provenance_table'/'flash_report'`

## 来源分级分栏表（合成夹具 vs 可核对来源）

| 轮次 | 日历来源 | 发布时点来源 | 归类 | 说明 |
|---|---|---|---|---|
| T1/T2/T3 全部运行夹具 | `official calendar`（通用占位） | `https://example/...` + `file://fixture/...` | **synthetic_fixture** | 实际驱动测试的日历与 release 全部是合成构造 |
| T3 来源分级用例（可核对栏） | `CFETS 银行间交易日历公告（2026 年版）` | `https://www.chinamoney.com.cn/...` + `verified_timestamp` + 非空 sha256 | **verifiable_source** | **夹具伪造了官方域名与时间戳格式**，仅验证分类逻辑，不代表真实取到 CFETS 数据 |
| T3 来源分级用例（缺发布时点的月份） | 同上（可核对口径） | 无 release | **synthetic_fixture**（保守） | 没有可核对的发布来源即不列入可核对栏 |

**明确结论**：本轮没有任何一条真实 CFETS/外汇交易中心数据；`verifiable_source` 一栏只证明"满足条件的元数据会被正确归类"，不构成数据来源可信的证明。真实数据接入属于生产侧工作，不在本轮范围。

## 增量 diff

T3 相对 T2 状态：

```
src/domains/rmb_fx/fx_monthly.py        +236 行（467 → 703）
tests/test_rmb_fx_fx_monthly.py         +201 行（17 → 21 条用例）
```

累计相对 `dbb95eb`（T1+T2+T3）：`4 files changed, 906 insertions(+), 42 deletions(-)`
工作区仅 `fx_monthly.py`、`gates.py`、`test_rmb_fx_fx_monthly.py`、`test_rmb_fx_gates_strict.py`（`artifacts/git_status.txt`）；未提交、未碰生产、未重建镜像、未接 reports.py/调度。

## 分项计数（per file）

```
11 + 6 + 21 + 18 + 16 + 13 + 9 + 12 + 20 + 14 + 11 + 10 + 6 + 8 + 16 = 191
batch1_fixes 11 · contracts 6 · fx_monthly 21 · gates 18 · gates_strict 16 ·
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

## 执行过程中的一处修正（如实记录）

首跑 `test_provenance_table_splits_synthetic_and_verifiable_sources` 失败：我原断言"可核对栏 2 条、合成栏 0 条"，实际 9 月有日历但**没有 release**，按保守规则归入合成栏。判定为**测试断言写错、实现行为正确**，改断言为"9 月归合成栏（release_id is None）、10 月归可核对栏"，未放宽任何口径门槛。

## 未覆盖

D6/D7 按 plan 单列；`reports.py`、调度、生产数据、真实 CFETS 接入均未触碰。T1/T2 既有 17 条用例断言未放宽。
