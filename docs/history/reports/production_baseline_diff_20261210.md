# finance-data 生产基线差异记录（Batch 2 前置，暂不处理）

**记录日期**：2026-12-10
**生产仓库**：`<APP_CONFIG>`，分支 `main`，HEAD `62140fa`（未改动）
**容器**：`finance-data-mcp`（`local/finance-data-mcp:0.1.0`），挂载 `config→/app/config`、`data→/data`、`finance-workspace/warehouse→/workspace/warehouse`
**性质**：只读盘点。本记录不含任何处置动作，处置在部署前逐项确认。

## 0. 总量

```
已跟踪但被修改      11 个
已跟踪但被删除       1 个
未跟踪              53 个（.py 34 个 + 其它 19 个，其中 2 个目录）
```

Git 跟踪基线只有 33 个文件，实际运行的系统远大于此——这是全部差异的根源。

## 1. 运行时代码（进镜像、直接决定行为）

### 1.1 已跟踪但被修改（11）

```
src/adapters/cninfo.py
src/adapters/sec_edgar.py
src/mcp_server.py
src/normalizers/cn_financials.py
src/normalizers/market_bars.py
src/normalizers/us_financials.py
src/storage.py
src/validators/financials.py
src/valuation.py
```

### 1.2 未跟踪的运行时模块（21 个 .py）

```
src/alerts.py            src/alert_persist.py     src/governance.py
src/quality.py           src/refresh.py           src/research_notes.py
src/screens.py           src/warehouse.py
src/adapters/eastmoney.py                src/adapters/hk_financials.py
src/adapters/pdf_crosscheck.py           src/adapters/sec_ffo.py
src/adapters/short_interest_marketbeat.py src/adapters/short_interest_nasdaq.py
src/adapters/yahoo_finance.py
src/normalizers/hk_financials.py
src/validators/freshness.py
src/short_interest/（目录，13 个 .py，88K）
```

注：`src/warehouse.py`、`src/quality.py` 正是本批明确不改动的两个文件，它们**不在版本控制内**。

### 1.3 源码探针（不属于产品代码，但混在仓库根）

```
probe_tdxpy.py
config/probe_tdxpy.py
```

## 2. 测试

### 2.1 未跟踪的测试（15）

```
tests/test_alert_persist.py   tests/test_alerts.py        tests/test_freshness.py
tests/test_hk_financials.py   tests/test_pdf_crosscheck.py tests/test_quality_governance.py
tests/test_ratios.py          tests/test_refresh.py       tests/test_refresh_fingerprint.py
tests/test_research_notes.py  tests/test_screens.py       tests/test_sec_ffo.py
tests/test_storage_versioning.py tests/test_valuation.py   tests/test_warehouse.py
```

### 2.2 已跟踪但被删除（1）

```
tests/test_research_package.py
```

后果：隔离 clone 里只有 6 个跟踪测试文件、25 条用例；生产侧实际测试规模远大于此（历史全量跑出过 109 passed）。**因此 Batch 1 的"仓库回归 25 passed"只覆盖跟踪基线，不能当作生产全量回归。**

## 3. 运维与部署物

```
docker-compose.yml               已修改（另存 4 个 .bak：20260811_163314 / 20260814_073417 / .bak.logopts）
requirements.txt                 已修改（另存 1 个 .bak：20260814_073417）
config/short_interest.yaml       未跟踪的活配置（另有 2 个 .bak：pre_token / sev）
docs/                            未跟踪目录（2 个文件，12K）
```

`config/` 是直接挂进容器的活配置目录，`docker-compose.yml` 决定镜像与挂载——两者都不在版本控制内。

## 4. 生成物

```
data/raw/            3.5G        ← 原始归档
data/research-runs/  124M
data/short_seller/    26M
data/bin/             25M
data/canonical/      7.5M        ← 24 个标的目的 canonical（JSON）
data/lpz_med2.jpg    3.2M        ← 疑似误放的个人文件
data/*.parquet       0 个        ← 尚无版本化 Parquet
finance-workspace/warehouse/research.duckdb  4.3M（mtime 2026-12-10 09:15）
```

## 5. 备份目录（非运行物，但会干扰任何"全仓扫描"）

```
src/adapters.bak.20260812_p1/          （5 个文件，4 个 .py，24K）
src/*.py.bak.*（6 个：mcp_server ×5、refresh ×1、storage ×1、warehouse ×1、cninfo ×1）
```

## 6. 后续部署前必须逐项确认的事项（不在本批处理）

1. **归属**：11 个已修改 + 21 个未跟踪运行时模块，哪些是产品代码、哪些是一次性探针（`probe_tdxpy.py`）。
2. **回归基线**：把 15 个未跟踪测试纳入版本控制后，才能定义"生产全量回归"，否则 25 条用例的通过没有意义。
3. **配置外置**：`config/short_interest.yaml`、`docker-compose.yml`、`requirements.txt` 的修改需要决定是提交还是另行管理。
4. **生成物隔离**：`data/`（3.7G）与 `research.duckdb` 不应进入 git；`data/lpz_med2.jpg` 需要确认归属。
5. **备份清理**：`.bak.*` 与 `*.bak.*` 目录会污染 `find`/`grep`/import 扫描，是否保留需决策。
6. **rmb_fx 落位**：Batch 1/2 的代码在 `src/domains/rmb_fx/`，而生产 `src/domains/` 为空 —— 部署即"新增"，不覆盖任何现有代码，但需要先确认 `src/domains/` 是否曾有历史内容。

## 7. 本次记录期间对生产仓库的动作

```
无。仅执行 git status / git ls-files / du / ls / stat / find 等只读命令。
未 checkout、未 merge、未 apply、未 add、未 stash、未 clean。
生产 HEAD 仍 62140fa，工作区 65 个条目保持原状。
```
