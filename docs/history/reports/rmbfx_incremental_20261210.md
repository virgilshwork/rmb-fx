# RMB FX 增量候选验收报告

**日期**：2026-12-10
**冻结核（基线）**：`sha256:cf11d9d9318c47bd3d0debe140058727651a3359028ee848881f8b32ad007c24`（无 RMB FX）
**增量核（本轮）**：`sha256:fd3ee7f2049aaac9d390794247cf23e989b66cb24c7b6f0e04245c2801e3bd2f`
**增量标签**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`
**性质**：隔离构建 + 隔离验收。未调用现网业务工具、未挂生产数据、未改旧标签、未部署。

---

## 0. 结论（分项，不合并成单一 PASS）

| 验收面 | 结果 |
|---|---|
| 构建差异只含允许路径 | ✅ 85 = 70 + **15 个新增**，0 修改、0 删除 |
| 原 115 条基线测试 | ✅ **115 passed**（与冻结核完全同数同结果） |
| 32 工具名称/输入 schema/描述 | ✅ 32 = 32，schema 与 description **0 差异** |
| 10 条行为用例（同一合成夹具） | ✅ **10/10 SAME**（返回体哈希一致） |
| RMB FX 测试（7 个文件） | ✅ **75 passed** |
| 合法批次可读取 | ✅ manifest 可读，row_count=2，sha 一致 |
| 非法 SAFE scope | ✅ **ENUM_INVALID**，磁盘 0 残留，清单不可读（MANIFEST_MISSING） |
| 依赖变化 | ✅ 73 → 73 包，0 差异 |
| **Parquet Canonical 验收** | ❌ **未做**（本轮发布的是 JSONL 批次候选，不等于正式 Parquet Canonical） |
| D6 健康检查 / D7 挂载权限 | ❌ **仍为部署前待验收** |

---

## 1. 增量镜像与构建差异

```
增量镜像 ID  sha256:fd3ee7f2049aaac9d390794247cf23e989b66cb24c7b6f0e04245c2801e3bd2f
创建         2026-12-10 21:52:10 +08
体积         inspect 121,157,903 B（冻结核 121,102,793 B，+55,110 B）
基础镜像     与冻结核同一 digest：python:3.12-slim@sha256:5b5fe805…
构建输入     87 个文件 = 冻结的 72 + 15 新增
镜像载荷     85 个文件 = 冻结的 70 + 15 新增
```

### 1.1 构建输入差异

```
修改/删除的既有构建输入：0
新增：15（见 1.2）
```

### 1.2 镜像载荷新增路径（全部在允许范围内）

```
src/domains/rmb_fx/__init__.py
src/domains/rmb_fx/contracts.py
src/domains/rmb_fx/gates.py
src/domains/rmb_fx/publish.py
src/domains/rmb_fx/versioning.py
tests/fixtures/rmb_fx/cpi_vintages.json
tests/fixtures/rmb_fx/releases.json
tests/fixtures/rmb_fx/safe_202610.json
tests/test_rmb_fx_batch1_fixes.py
tests/test_rmb_fx_contracts.py
tests/test_rmb_fx_gates.py
tests/test_rmb_fx_gates_strict.py
tests/test_rmb_fx_publish.py
tests/test_rmb_fx_selection.py
tests/test_rmb_fx_versioning.py
```

既有 70 个文件内容改动：**0**（逐文件 sha256 比对）。消失路径：**0**。
未改 `Dockerfile`、`requirements.lock.txt`、`.dockerignore`，未改既有 `src/*.py`。

## 2. 基线回归（三项分别报告）

实例：`finance-data-mcp-rmbfx`，`--read-only` + tmpfs + `cap_drop ALL` + `no-new-privileges`，端口 `127.0.0.1:18795→8793`，合成配置、临时 data/warehouse，无生产挂载。

### 2.1 原 115 条基线测试（20 个原始测试文件）

```bash
docker exec finance-data-mcp-rmbfx python3 -m pytest \
  tests/test_alert_persist.py tests/test_alerts.py tests/test_financials.py tests/test_freshness.py \
  tests/test_hk_financials.py tests/test_pdf_crosscheck.py tests/test_quality_governance.py tests/test_ratios.py \
  tests/test_raw_archives.py tests/test_refresh.py tests/test_refresh_fingerprint.py tests/test_research_notes.py \
  tests/test_research_validation.py tests/test_screens.py tests/test_sec_ffo.py tests/test_storage_versioning.py \
  tests/test_ttm_cashflow.py tests/test_us_financials.py tests/test_valuation.py tests/test_warehouse.py \
  -q -p no:cacheprovider
```

```
115 passed in 2.76s
```

与冻结核（115 passed / 2.64s）同数同结果。

### 2.2 32 个工具名称 / 输入 schema / 描述

```
冻结核 32 ⊃ ≡ 增量核 32（仅冻结：无；仅增量：无）
inputSchema 不同：无
description 不同：无
```

### 2.3 10 条行为用例（同一合成夹具）

夹具两侧完全一致：`/data/canonical/TESTX/{quarterly_financials,daily_bars}.json`、`/workspace/warehouse/research.duckdb`（表 `demo` 2 行）。

```
A1_normal / A2_empty / A3_invalid（resolve_ticker_cik）      SAME
B1_normal / B2_empty / B3_invalid（get_facts_package）        SAME
C1_normal / C2_empty / C3_invalid / C4_invalid_write（warehouse_query） SAME
差异条数：0
```

判定口径同上一轮：`isError` + 正文 sha256 + `structuredContent` sha256 + 异常文本四项全等。

## 3. RMB FX 新入口

### 3.1 单元/集成测试

```bash
docker exec finance-data-mcp-rmbfx python3 -m pytest \
  tests/test_rmb_fx_contracts.py tests/test_rmb_fx_gates.py tests/test_rmb_fx_gates_strict.py \
  tests/test_rmb_fx_versioning.py tests/test_rmb_fx_selection.py tests/test_rmb_fx_batch1_fixes.py \
  tests/test_rmb_fx_publish.py -q -p no:cacheprovider
```

```
75 passed in 0.28s
```

容器内全量（基线 + RMB FX）：

```
190 passed in 2.89s     （115 + 75）
```

### 3.2 发布入口实机验收（Batch 2 两项要求）

在容器内直接调用 `publish_batch()`，写临时卷 `/data/rmbfx_accept`：

**合法批次**

```json
{"legal": {"publish_ok": true, "manifest_readable": true, "row_count": 2,
           "batch_id": "batch-ok", "data_sha256_matches": true, "business_keys": 2}}
```

**非法 SAFE scope（`scope="bogus"`，与合法行同批）**

```json
{"illegal": {"raised": true, "code": "ENUM_INVALID", "files_left": [],
             "manifest_readable": false, "read_error": "MANIFEST_MISSING"}}
```

磁盘实查：

```
/data/rmbfx_accept/legal/safe.fx_conversion_monthly/batch-ok    ← 仅合法批次存在
manifest.json 计数：1（只有合法批次）
非法批次目录：不存在（files_left 为空）
```

即：顺序（行级校验 → 业务键 → 唯一性 → 发布）被强制执行，非法行在构造业务键之前就被拦下，且不留下任何下游可读清单。

### 3.3 明确不计入的项

**JSONL 批次候选发布 ≠ 正式 Parquet Canonical 验收。** 本轮产物是 `rows.jsonl` + `manifest.json`；版本化 Parquet、批次哈希清单、DuckDB 视图与 `reports.py` 回放均未实现，不在本轮通过范围。

## 4. 依赖与配置

```
pip freeze：冻结核 73 包 / 增量核 73 包 / 差异 0
Dockerfile / requirements.lock.txt / .dockerignore：与冻结核逐字节相同
```

## 5. 差异与未验收项

| # | 项 | 状态 |
|---|---|---|
| — | 本轮基线与增量核之间 | **0 项差异** |
| D1 | Python 3.12.16（候选系）vs 3.12.14（现网） | 仍未验收；本轮基线测试未暴露差异 |
| D6 | healthcheck 归属（镜像无 HEALTHCHECK，现网靠 compose） | **部署前待验收** |
| D7 | bind mount 权限（本轮仍用 777 临时目录；命名卷 + cap_drop ALL 无法 chown 已实测） | **部署前待验收** |
| — | Parquet 回放 / DuckDB 视图 / reports.py | 未做，下一阶段 |

## 6. 本轮边界

```
现网业务工具      未调用（仅 initialize + tools/list 历史轮次做过；本轮未对现网做任何调用）
生产数据          未挂载；canonical mtime 2026-08-14、research.duckdb mtime 2026-12-10 09:15（未写）
生产容器          running/healthy、StartedAt 2026-12-02T02:40:20Z、RestartCount=0（未重启）
标签              0.1.0=a15773e9…、0.2.0-candidate=cf11d9d9…（均未改动）；新增 0.3.0-rmbfx-candidate=fd3ee7f2…
部署/推送          未做
隔离实例          旧版 / 冻结候选 / 增量候选 三个容器均已停止（Exited 0），容器与临时目录保留供复核
```

## 7. 下一阶段（未执行）

Parquet 回放与部署验收，二者分开推进：

1. **Parquet 批次发布**：版本化 Parquet + 批次清单（sha256/schema_version），以已发布清单为唯一读取入口；用同一批夹具验证"清单缺失即不可读"。
2. **DuckDB 视图与 reports.py 回放**：只读已发布批次，`as_of` 回放走冻结清单。
3. **D6/D7 关闭**：healthcheck 写进镜像或 compose；挂载权限策略定稿（1000 属主 vs app(100)）。
4. 上述各自通过后，才谈部署验收。
