# 人民币汇率与外汇供求月报 · Phase 1a 文件级实施计划

**依据**：《人民币汇率与外汇供求月报：统一实施规范》v1.0
**编制日期**：2026-12-10
**性质**：只读检查后输出的实施计划，不代表数据源或生产链路已验收
**本轮边界**：未修改文件、未安装依赖、未拉取数据

---

## 一、现况核查：能看到的与看不到的

### 1.1 检查方法（全部只读）

```
ls / find / grep / git log / docker ps / import 探测 / 内存内 DDL 试跑
未执行：任何写入、安装、数据抓取、容器变更
```

### 1.2 能看到的对象（附实际路径为证据）

| 项 | 实际路径 / 证据 |
|---|---|
| 唯一仓库 | `<APP_CONFIG>`，git `main`，HEAD `62140fa` |
| Raw 归档 | `data/raw/<provider>/<ticker>/`（`src/raw_archives.py:13`、`src/storage.py:39 archive_raw`） |
| Canonical | `data/canonical/<key>/<dataset>.json`，例：`canonical/META/quarterly_financials.json`、`canonical/SH688981/daily_bars.json` |
| Canonical 版本机制 | `src/storage.py:73 save_canonical` / `:88 load_canonical` / `:95 load_canonical_prev` / `:103 rollback_canonical` —— **仅「当前 + .prev」两档** |
| 质量与元数据 | `src/quality.py:25 stamp_canonical`、`:33 check_schema_version`、`:95 check_duplicate_archive`、`:116 run_quality_report` |
| DuckDB 代码 | `src/warehouse.py:23 WAREHOUSE_PATH=/workspace/warehouse/research.duckdb`；`:38 ensure_schema` 建表 `quarterly_financials` + 视图 `latest_periods`、`financial_ratios`；`:191 query()` 只读保护 |
| DuckDB 实物 | `<APP_CONFIG>`（4.4 MB，2026-12-10 09:15） |
| workspace 结构 | `<APP_CONFIG> audit, exports, warehouse}` |
| 测试入口 | 容器 `finance-data-mcp`（Up 8 days, healthy）内 `pytest 8.4.2`；`tests/` 21 个测试文件；`pytest.ini: addopts = -p no:cacheprovider` |
| 测试夹具 | `tests/fixtures/{cn_financials.json, sec_companyfacts_nvda.json}` |
| domains 目录 | `domains/` 存在，但只有一个**空目录** `short_interest`，无任何代码 |
| 运行时 duckdb | 容器内 `duckdb 1.5.5` |

### 1.3 看不到的对象（明确标记，不猜目录结构）

```
✗ 版本化 Parquet 发布：全仓无 *.parquet 文件；src 内 grep 无 parquet 代码；无批次清单/manifest
✗ 交易日历：grep trading_calendar|holiday|trading_days 于 src/tests/domains 全无命中
✗ 报告生成器：finance-data 内无 reports.py / render 模块
  （cnindex 的 ops/reports.py 属另一项目与镜像，不复用、不计入可见）
✗ rmb_fx 相关任何采集器、CFETS/SAFE 适配器、schema、fixture
✗ report.snapshot 相关任何实现
✗ domains/ 内的 domain 代码模板（short_interest 为空目录）
```

### 1.4 一条必须先说清的架构结论

现有 canonical 的版本机制是 **「当前 + .prev」两档**。规范的 `as_of` 回放需要 **N 个 release 版本同时可读**（v1 初值、v2 修订、v3 撤回）。

两者不兼容，不能靠 `save_canonical` 硬撑 —— 这是 Phase 1a 唯一的架构性改动点。

### 1.5 DuckDB 约束能力实测（含运行时版本复核）

在本机 DuckDB 2.0.1 与**容器实际运行时 1.5.5**（纯内存库）分别验证：

```
复合主键（含 VARCHAR）                  ✅ 生效
CHECK: period_start <= period_end       ✅ 生效
CHECK: reported ↔ value 一致            ✅ 生效
外键 REFERENCES（series / release）      ✅ 在 1.5.5 亦强制生效
report_month 必须为月初（EXTRACT）        ✅ 生效
```

结论：规范要求的“未公布不造行、非 reported 不填数值”可以直接落到约束层，不必只靠代码门禁。

---

## 二、文件级计划：新增 / 修改 / 复用

### 2.1 所有权声明

```
finance-data       Canonical 与 Raw 的唯一写入方；产出首版 Parquet 与批次清单
finance-workspace  只读已发布批次，以视图提供查询；不回写、不维护第二份事实源
reports.py         只读冻结清单，离线计算与渲染，不联网、不写 Canonical
```

### 2.2 拟新增

| 文件 | 作用 |
|---|---|
| `src/domains/rmb_fx/__init__.py` | domain 入口，导出契约与门禁 |
| `src/domains/rmb_fx/contracts.py` | 七张逻辑表字段契约（dataclass + 枚举 + 必填/互斥规则）：`core.release`、`ref.trading_calendar`、`fx.price_month_end`、`safe.crossborder_monthly`、`safe.fx_conversion_monthly`、`macro.series/observation`、`report.snapshot`；固定枚举 `status` / `availability_basis` / `measure` / `unit` / `frequency` |
| `src/domains/rmb_fx/releases.py` | **N 版本** append-only 写读：落 `canonical/rmb_fx/<dataset>/<business_key>/<release_id>.json`；`load_as_of(business_key, as_of)` 选版（先 `available_at<=as_of`，再按业务键取最新，再处理 `withdrawn`）；冲突抛 `VERSION_ORDER_UNVERIFIED` |
| `src/domains/rmb_fx/gates.py` | 门禁实现：业务键唯一、引用有效、枚举合法、状态↔数值一致、SAFE 双金额列同空/同非空、`as_of<=generated_at` |
| `src/domains/rmb_fx/parquet_publish.py` | 批次化 Parquet 输出 + `manifest.json`（batch_id、文件列表、sha256、schema_version、published_at、可用性声明） |
| `tests/test_rmb_fx_contracts.py` | 契约与枚举校验 |
| `tests/test_rmb_fx_gates.py` | 门禁用例（含 SAFE 单边缺失、基期缺失） |
| `tests/test_rmb_fx_asof.py` | 选版与回放（边界、修订、撤回、冲突、重抓去重） |
| `tests/fixtures/rmb_fx/` | `fx_2026_09.json`（9 月基期）、`fx_2026_10.json`、`safe_2026_10.json`（含单边缺失样例）、`release_meta.json`（含仅日期可核的 11-16 样例）、`cpi_vintages.json`（v1/v2/withdrawn 三段）、`yields_2026_10.json`（含缺一侧） |

### 2.3 拟修改

| 文件 | 改动 | 理由 |
|---|---|---|
| `src/warehouse.py` | 新增 `ensure_rmb_fx_schema()`，建 `fx / safe / macro / report` schema 与视图 `rmb_fx_monthly`、`macro_observations`；**保留 `query()` 只读保护不动**，写入走新函数 | 现有 `ensure_schema` 仅覆盖 `quarterly_financials` |
| `docs/OPS.md` | 追加 rmb_fx 数据布局与批次清单说明 | 该文件已是 `/data` 数据布局的权威位置 |

**不改**：`storage.py` 现有函数语义、`raw_archives.py`、`quality.py`。
理由：这些服务于 ticker 维度；rmb_fx 走独立模块，避免影响现有 10 标的链路。

### 2.4 拟复用

```
src/storage.py   write_json_atomic(:25) · read_json(:35) · archive_raw(:39)   ← Raw 归档与原子写
src/quality.py   stamp_canonical(:25) · check_schema_version(:33)            ← schema_version / updated_at
运行时           pytest 8.4.2 · duckdb 1.5.5
既有约定         canonical/<key>/<dataset>.json · .prev 备份 · pytest.ini
```

---

## 三、首批验收用例

| # | 用例 | 输入 | 预期结果 | 测试入口 |
|---|---|---|---|---|
| 1 | as_of 发布边界 | SAFE 10 月数据仅核实**日期** 2026-11-16（`availability_basis=verified_date_only`，`Asia/Shanghai`）→ `available_at=2026-11-17T00:00+08` | `as_of=2026-11-16T18:00+08` **取不到**（`OBSERVATION_MISSING`）；`as_of=2026-11-17T00:00+08` 取到 `reported` | `test_rmb_fx_asof.py::test_safe_date_only_boundary` |
| 2 | 撤回不复活旧版本 | 同业务键三版本：v1 `2.3 reported`（11-09）、v2 `2.4 reported`（12-09）、v3 `withdrawn`（次年 1-10） | `as_of=11-16` → 2.3；`as_of=12-15` → 2.4；`as_of=次年 1-20` → 状态 `withdrawn`、值 NULL，**不回退 2.4** | `test_rmb_fx_asof.py::test_withdrawn_not_resurrected` |
| 3 | SAFE 单边金额缺失 | `crossborder`：`income=51330`、`expenditure=NULL`、`status=reported`；另一条双边均 NULL 且 `status=suppressed` | 第一条**拒绝入库**（`INCONSISTENT_PAIR`）；第二条通过 | `test_rmb_fx_gates.py::test_safe_single_side_missing` |
| 4 | 共同观测日缺报价 | 日历确定当月最后一个预期共同观测日为 2026-10-30；中国 10Y 有值、美国 10Y 该日缺 | 报 `OBSERVATION_MISSING`，**不得换到 10-29 / 10-31**；日历无覆盖则报 `CALENDAR_UNCOVERED` | `test_rmb_fx_asof.py::test_common_observation_day_missing_quote` |
| 5 | 9 月基期缺失 | 仅有 `fx_2026_10.json`（CFETS 103.77），缺 9 月点位 | 月变动**拒绝出数**（`BASELINE_MISSING`），不得填 0 或回退；`flash` 门禁不通过 | `test_rmb_fx_gates.py::test_missing_baseline_blocks_mom` |

DuckDB 层等价断言（同一批 fixture，Phase 1a 第二步执行）：在 `research.duckdb` 内以 `SELECT` 复核上述五种情形，期望与表内一致。

### 首期锚点（回归用，已实取核对）

```
CFETS 月末            103.77，公告环比 +0.55%，观测日 2026-10-30，发布 2026-11-02   ✅ 与官方公告一致
银行全口径净结汇      18,162 − 14,465 = 3,697 亿元                                   ✅
银行代客涉外净收款    51,330 − 46,160 = 5,170 亿元                                   ✅
```

---

## 四、首个变更的边界

### 4.1 只做

```
contracts.py + gates.py + 三个测试文件 + tests/fixtures/rmb_fx/
通过判据：三个测试文件全绿，且不触达 data/canonical 与 research.duckdb
```

### 4.2 不做（本变更显式排除）

```
✗ 建 DuckDB 表与视图（排到第二个变更）
✗ Parquet 批次发布（第三个变更）
✗ 任何真实数据抓取、任何写入 data/canonical 或 data/raw
✗ 接调度、接 MCP 工具、发送报告
✗ 修改 storage.py / warehouse.py（等契约稳定后再动）
```

### 4.3 验收命令（待实跑确认工作目录）

```bash
docker exec finance-data-mcp python3 -m pytest \
  tests/test_rmb_fx_contracts.py tests/test_rmb_fx_gates.py tests/test_rmb_fx_asof.py -q
```

---

## 五、需要确认的三点

1. **N 版本存放位置**
   倾向 `canonical/rmb_fx/<dataset>/<business_key>/<release_id>.json`（append-only，不覆盖），而非扩 `storage.py` 的 `.prev` 语义 —— 后者改动面大且影响现有链路。

2. **domains 目录约定**
   当前 `domains/` 为空（`short_interest` 空目录），无模板。rmb_fx 将是第一份 domain 代码。本计划按 `src/domains/rmb_fx/` 放置（便于 import 管理）；若规范本意是仓库顶层 `domains/rmb_fx/`，现在确定比后续迁移成本低。

3. **pytest 工作目录**
   容器内实际工作目录需实跑一次确认，否则验收命令可能不正确。

---

## 六、附：本轮检查的只读证据摘要

```
finance-data  HEAD 62140fa (main)
容器          finance-data-mcp  Up 8 days (healthy)
pytest        8.4.2         duckdb 1.5.5
duckdb 实物   <APP_CONFIG>  4.4 MB
现行视图      quarterly_financials · latest_periods · financial_ratios
缺失项        版本化 Parquet / 交易日历 / 报告生成器 / rmb_fx 任何代码 / report.snapshot
```
