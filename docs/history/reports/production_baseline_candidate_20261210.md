# 生产基线重建候选清单（不含 RMB FX）

**编制日期**：2026-12-10
**性质**：清单与计划，不构建、不提交、不部署、不重启
**生产仓库**：`<APP_CONFIG>`，HEAD `62140fa`（本轮只读）
**现网镜像**：`local/finance-data-mcp:0.1.0`（`sha256:a15773e9…`，构建于 2026-08-30 06:26）
**排他声明**：候选基线**不含** `src/domains/rmb_fx/`；隔离验收**不挂**生产 `data/`、`warehouse/`、真实 `config/`

---

## 1. 计数关系：21 / 13 / 34 / 44

先纠正上一版报告的表述：**21 不是"21 个独立运行时模块"**，其中 4 个是 `src/adapters.bak.20260812_p1/` 里的备份副本。按路径逐条清点后的准确构成：

| 口径 | 值 | 构成 |
|---|---:|---|
| ① src 未跟踪 `.py`，不含短空头域 | **17** | `src/{alerts,alert_persist,governance,quality,refresh,research_notes,screens,warehouse}.py`、`src/adapters/{eastmoney,hk_financials,pdf_crosscheck,sec_ffo,short_interest_marketbeat,short_interest_nasdaq,yahoo_finance}.py`、`src/normalizers/hk_financials.py`、`src/validators/freshness.py` |
| ② `src/adapters.bak.20260812_p1/*.py` | **4** | `a_stock_data.py`、`cninfo.py`、`sec_edgar.py`、`yahoo_finance.py`（备份目录内副本） |
| ③ `src/short_interest/*.py` | **13** | `__init__ / alerts / marketbeat_provider / mcp_tools / metrics / models / nasdaq_provider / normalize / notify / openbb_provider / service / validate / warehouse_ingest` |
| **21** | 21 | = ① 17 + ② 4（src 内非短空头域的未跟踪 `.py`） |
| **13** | 13 | = ③ |
| **34** | 34 | = 21 + 13（src 未跟踪 `.py` 合计） |
| **44** | 44 | = 34 + 10（src 内 `*.bak.*` 文件）= 17 + 4 + 13 + 10 |

计数已用文件系统遍历复核（`/tmp/inventory.csv`，逐路径含 sha256），三个数字均自洽：

```
src 未跟踪 .py            34   ✓
src 未跟踪文件合计        44   ✓
src 未跟踪 .py 中非短空头  21   ✓
```

## 2. 四类来源的路径级对账

宿主现有 102 个文件（不含 `data/`、`vendor/`、`.git/`、`__pycache__`）；加上 `vendor/` 36 个即此前的 138。

| 类别 | Git 跟踪 | 未跟踪 | 合计 | 进镜像 |
|---|---:|---:|---:|---|
| `src:code`（含 `a_stock_data.py`） | 16 | 17 | 33 | 是 |
| `src:short_interest` | 0 | 13 | 13 | 是 |
| `src` 备份类（`*.bak.*` + `adapters.bak*/`） | 0 | 14 | 14 | **是（应排除）** |
| `tests`（20 个 `.py` + 2 个 fixture） | 7 | 15 | 22 | 是 |
| `config`（RO 挂载，非镜像内容） | 2 | 4 | 6 | 不算镜像 |
| `docs` | 0 | 2 | 2 | 否 |
| 根目录 | 6 | 6 | 12 | 部分 |
| **合计** | **31** | **71** | **102** | — |

根目录 12 个：跟踪 6（`Dockerfile`、`docker-compose.yml`、`pytest.ini`、`requirements.txt`、`.gitignore`、`.gitmodules`）+ 未跟踪 6（`.env`、`probe_tdxpy.py`、`requirements.txt.bak.*`、`docker-compose.yml.bak.*` ×3）。

Git 侧：跟踪 33 = 31 存在 + 1 工作区删除（`tests/test_research_package.py`）+ 1 子模块引用（`vendor/a-stock-data`）。

**13 个宿主文件不进镜像**（Dockerfile 只 COPY `requirements.txt`、`src`、`tests`）：

```
Dockerfile                     docker-compose.yml           docker-compose.yml.bak ×3
pytest.ini                     requirements.txt.bak.*       .env
.gitignore                     .gitmodules                  probe_tdxpy.py
docs/OPS.md                    docs/PRODUCTION_ACCEPTANCE.md
```

---

## 3. 候选源码清单

### 3.1 纳入（71 个文件）

| 分组 | 数量 | 内容 |
|---|---:|---|
| 运行时代码 | 46 | `src/` 下 33 个 `src:code` `.py` + 13 个 `short_interest` `.py`（含 `a_stock_data.py`；`mcp_server` 直接 `from src.adapters.a_stock_data import …`，该文件必须在内） |
| 测试 | 22 | 20 个 `tests/*.py` + `tests/fixtures/{cn_financials.json, sec_companyfacts_nvda.json}` |
| 构建/测试输入 | 3 | `requirements.txt`、`Dockerfile`、`pytest.ini` |

### 3.2 排除（含排除理由）

| 排除对象 | 数量 | 理由 |
|---|---:|---|
| `src/*.bak.*` 与 `src/adapters.bak.20260812_p1/` | 14 | 手工备份，非运行代码；但现有镜像**已经把它们打进去了**，属于冗余，候选基线应清掉 |
| `__pycache__/*.pyc` | 37 | 构建时被 `COPY src` 带入（宿主同样 37 个，mtime 2026-08-30 06:21）；候选基线用 `.dockerignore` 排除 |
| `.env` | 1 | 70 B / 1 行宿主环境变量文件，未读内容；不进基线 |
| `data/` | — | 3.7 GB 生成物（raw 3.5 G、research-runs 124 M、canonical 7.5 M）；零 Parquet |
| `vendor/` | 36 | `a-stock-data` 技能仓库 submodule，`a_stock_data.py` 已在 `src/adapters/`，运行时不依赖 vendor |
| `docs/` | 2 | Dockerfile 不 COPY，且内容属文档 |
| `probe_tdxpy.py`（根目录 + `config/`） | 2 | 一次性探针脚本 |
| `docker-compose.yml.bak.*`、`requirements.txt.bak.*` | 4 | 部署备份 |
| `src/domains/rmb_fx/` | — | **本候选基线不含 RMB FX**，两批代码留在隔离 clone 内 |

### 3.3 构建输入需要新增的规则文件

现有仓库**没有 `.dockerignore`**，这正是 37 个 `.pyc`、14 个 `.bak` 进入现网镜像的直接原因。候选基线需新增：

```
__pycache__/        *.pyc        *.bak.*
data/               docs/        vendor/
.env                probe_tdxpy.py       .git/
```

### 3.4 哈希记录

逐路径哈希清单见附件 `inventory.csv`（102 行，字段：`path, class, tracked, in_image, sha256`）。8 个关键运行时模块的哈希前缀已在前一轮对账中核对，**镜像与宿主同值**：

```
mcp_server 277a056df453   storage 7cb863c5dfff   warehouse 7b55b27e400e
alerts     43eda914a16a   quality 3e3beaeec9ce   refresh   e677e0180277
models     da3186ec1bcb   raw_archives 305c35ab3137
```

---

## 4. 构建输入与镜像实际依赖版本

### 4.1 `requirements.txt`（现状：范围约束，非锁定）

```
fastmcp==3.4.4
httpx>=0.27,<1.0
pytest>=8.0,<9.0
pymupdf>=1.24,<2.0
duckdb>=1.0
```

### 4.2 镜像内实际安装（73 个包，完整清单见附件 `pip_freeze_image.txt`）

```
python         3.12.14        fastmcp    3.4.4        mcp        1.29.1
httpx          0.28.1         duckdb     1.5.5        pymupdf    1.28.2
pytest         8.4.2          pydantic   2.13.5       starlette  1.6.0
uvicorn        0.52.4
```

**风险**：`requirements.txt` 里 4 个依赖是范围约束。按现有文件重建镜像，`httpx/pytest/pymupdf/duckdb` 会装到当天的最新符合版本——**重建即漂移**。候选基线必须把 73 包 freeze 固化（或至少把这 4 个改成 `==`），否则"重建基线"名不副实。

**基础镜像未固定**：Dockerfile 用 `FROM python:3.12-slim`（tag，不是 digest）。宿主机上没有该基础镜像的原始 digest 记录，重建会拉取当时的 `3.12-slim`。候选基线应固定到 `python:3.12-slim@sha256:…`。

---

## 5. 锁定回归测试集合

### 5.1 集合（20 个测试文件 + 2 个夹具）

**当前有 Git 跟踪的 5 个**：`test_financials.py`、`test_raw_archives.py`、`test_research_validation.py`、`test_ttm_cashflow.py`、`test_us_financials.py`

**未入库、必须纳入候选的 15 个**：

```
test_alert_persist.py   test_alerts.py           test_freshness.py
test_hk_financials.py   test_pdf_crosscheck.py   test_quality_governance.py
test_ratios.py          test_refresh.py          test_refresh_fingerprint.py
test_research_notes.py  test_screens.py          test_sec_ffo.py
test_storage_versioning.py  test_valuation.py    test_warehouse.py
```

**夹具**：`tests/fixtures/cn_financials.json`、`tests/fixtures/sec_companyfacts_nvda.json`

这 20 个文件与现网镜像内的测试集**逐一哈希一致**（20/20），所以该集合就是"现网实际跑的测试"，不是新建的集合。

### 5.2 用例条数

本轮**未收集条数**：收集需要执行测试模块导入，为避免再次在生产副本上跑探针，条数留到隔离构建验收阶段与全量回归一并记录（预期命令与记录字段已在 §6 固定）。

### 5.3 已删除的 `tests/test_research_package.py` 处置

| 项 | 值 |
|---|---|
| Git blob | `9a55554d3bc3e82be33334813f4c7464f02efc7f` |
| 最后修改提交 | `1d24a0c feat(research): gate valuation on complete TTM cash flow` |
| 工作区状态 | 已删除（`git status: D`） |
| 镜像内是否存在 | **不存在**（镜像测试集 20 个，无此文件） |

**处置建议：不纳入候选基线，保留 blob 可追溯，不恢复。**

理由：删除发生在现网镜像构建（2026-08-30）之前，现网这 20 个测试文件里从来没有它；把它纳回候选，等于在"重建基线"里塞入一份现网未验证、且已被有意删除的测试。若确实需要，应按独立变更恢复（从 `9a55554d…` 取回）并单独跑通，而不是混在基线重建里。

---

## 6. 隔离构建与启动验收计划（本轮不执行）

### 6.1 步骤

```
S1 组装候选目录   /opt/candidate/finance-data-<date>/（新目录，非生产路径）
                 按 §3.1 纳入 71 个文件 + 新增 .dockerignore + 固化 requirements
S2 静态核对       逐文件 sha256 与 inventory.csv 对齐；确认无 .pyc/.bak/.env/data/vendor
                 确认 src/domains 不存在（候选不含 RMB FX）
S3 构建           docker build -t local/finance-data-mcp:0.2.0-candidate-<date> .
                 不覆盖 0.1.0、不打 latest、不 push
S4 静态镜像核对   docker run --rm <cand> find /app -type f | 比对清单
                 校验 .pyc 数量为 0、.bak 数量为 0
S5 隔离启动       容器名 finance-data-mcp-cand
                 挂载：合成 config（copied validation_rules/vendors.lock + 假 short_interest）
                       空 data 目录（tmpfs 或空 bind）
                       独立 warehouse 目录（不指向生产 research.duckdb）
                 端口只绑 127.0.0.1::8793，或完全不发布；--network none 验证纯启动
                 read_only: true、cap_drop: ALL、no-new-privileges 与现网一致
S6 回归           容器内 pytest tests --collect-only（记录条数）
                 容器内 pytest tests -q（记录通过/失败）
                 MCP 健康：127.0.0.1 上 tools/list 抽样
S7 门槛           按下表判定，任一项失败即不进入部署评估
```

### 6.2 验收门槛

| # | 门槛 | 判据 |
|---|---|---|
| G1 | 文件集合一致 | 候选 71 文件与 inventory.csv 哈希 100% 对齐 |
| G2 | 镜像无冗余 | `/app` 内 `.pyc`=0、`*.bak.*`=0、`data/`、`vendor/`、`docs/` 均不存在 |
| G3 | 依赖可复现 | 镜像 `pip freeze` 与 `pip_freeze_image.txt` 完全一致 |
| G4 | 启动正常 | 容器 healthy，PID1 为 `python -m src.mcp_server`，rootfs 只读 |
| G5 | 回归通过 | 20 个测试文件全量跑，失败数 0（条数与明细随报告给出） |
| G6 | 无生产依赖 | 容器内无任何路径指向 `<APP_CONFIG>` 的真实数据或配置 |
| G7 | RMB FX 不混入 | 镜像内 `src/domains` 不存在；候选 diff 不含 rmb_fx 任何文件 |
| G8 | 可回滚 | 候选镜像与 0.1.0 并存，回滚=切标签+重启现网容器（不在本轮执行） |

### 6.3 明确不做

```
不覆盖 0.1.0 标签   不 push 仓库   不写生产 data/ 或 research.duckdb
不改 compose        不重启现网容器   不做任何写探测
```

---

## 7. 本轮动作声明

```
只读：git ls-files / git status / git rev-parse / find / du / sha256sum
      docker inspect / docker exec（find、sha256sum、pip freeze、ls、stat）
      python3 只读清点脚本（仅写 /tmp/inventory.csv）
未执行：git checkout / merge / apply / add / stash / clean · docker build ·
        镜像标签变更 · 容器重启 · 写探测 · 生产数据写入
中间错误：一次尝试用 rm -rf 清理 /tmp 探针目录被审批拦截，命令未执行，随即放弃该探针（未重试）
生产 HEAD 62140fa 未变 · 容器 StartedAt 2026-12-02T02:40:20Z、RestartCount=0、healthy 未变
```

**附件**

- `inventory.csv` — 102 行逐路径清单（class / tracked / in_image / sha256）
- `pip_freeze_image.txt` — 现网镜像 73 个依赖的实际版本
