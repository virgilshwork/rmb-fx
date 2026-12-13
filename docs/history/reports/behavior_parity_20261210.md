# 行为对照报告：旧版镜像 vs 无 RMB FX 候选（隔离环境）

**日期**：2026-12-10
**旧版镜像（现网同版）**：`sha256:a15773e9aba9c840891b035806cb176f5565c1ae9424f8e3a67ceb7edf34c915`（tag `local/finance-data-mcp:0.1.0`）
**候选镜像（冻结）**：`sha256:cf11d9d9318c47bd3d0debe140058727651a3359028ee848881f8b32ad007c24`（tag `local/finance-data-mcp:0.2.0-candidate-20261210`）
**性质**：只做行为对照。未调用现网业务工具、未合 RMB FX、未部署、未重建、未改标签。

---

## 0. 结论

| 对照面 | 旧版 | 候选 | 结果 |
|---|---|---|---|
| MCP 工具数量 | 32 | 32 | 一致 |
| 32 工具 `inputSchema` | — | — | **逐工具 JSON 比较，0 差异** |
| 32 工具 `description` | — | — | **0 差异** |
| 3 工具 × 10 用例 | — | — | **10/10 返回体哈希完全一致** |

一例差异都没有。候选在"不加 RMB FX"的前提下，行为与现网同版镜像不可区分。

---

## 1. 两份清单（已分开保存）

| 清单 | 范围 | 文件数 | 附件 |
|---|---|---|---|
| **构建输入清单** | 实际喂给 `docker build` 的上下文（`build-ctx/`） | **72** | `build_inputs_72.txt` |
| **镜像载荷清单** | 镜像内 `/app` 的最终文件 | **70** | `build_manifest_70.txt` |

构成差异只有两个文件，符合设计：

```
仅在构建输入、不进镜像：.dockerignore · Dockerfile
仅在镜像、无构建输入：   （无）
```

构建输入 72 = `src/` 46 个 `.py` + `tests/` 20 个 `.py` + 2 个夹具 + `requirements.txt` + `requirements.lock.txt` + `Dockerfile` + `.dockerignore`。
镜像载荷 70 = 前 68 个 + 两个 requirements 文件。

逐文件 sha256 均已记录（两附件均为 `hash  path` 格式）。构建输入与镜像载荷的 68 个重叠文件哈希此前已比对过：**差异 0 行**。

## 2. 两个隔离实例

| 项 | 旧版实例 | 候选实例 |
|---|---|---|
| 容器名 | `finance-data-mcp-oldcand` | `finance-data-mcp-cand` |
| 镜像 ID | `sha256:a15773e9…4915` | `sha256:cf11d9d9…7c24` |
| 端口（仅回环） | `127.0.0.1:18794 → 8793` | `127.0.0.1:18793 → 8793` |
| 启动时刻 | 2026-12-10T13:47:53Z | 2026-12-10T13:47:53Z |
| 容器内地址 | `http://127.0.0.1:8793/mcp` | 同 |
| 启动参数 | `--read-only`、tmpfs `/tmp` 64m、`cap_drop ALL`、`no-new-privileges`、`FINANCE_CONFIG_ROOT=/app/config` | 同 |
| 配置 | 合成 `short_interest.yaml`（空凭据、`telegram.enabled=false`）+ `validation_rules.yaml` / `vendors.lock.yaml`（无凭据静态规则） | 同 |
| 数据 | `<HOME>`（临时目录，777） | 同 |
| Warehouse | `<HOME>`（临时，777） | `…/run/wh_cand` |
| 生产挂载 | **无**（未挂 `<APP_CONFIG>`、`config`、`research.duckdb`） | **无** |

状态：两个实例均已停止（`Exited (0)`），容器与临时目录保留供复核，未删除。

**过程中的一处真实障碍（记录）**：最初用命名卷挂 `/workspace/warehouse`，卷目录属 root 且容器 `cap_drop ALL` 下 `chown` 返回 `Operation not permitted`，导致 duckdb 无法创建。改为宿主临时目录 + `chmod 777` 后通过。这正说明"bind mount 权限"仍未验收（见 §6）。

## 3. 32 个工具的输入 schema 对比

```
旧版：32 个工具，32 个带 inputSchema
候选：32 个工具，32 个带 inputSchema
仅旧版 / 仅候选：无
inputSchema 不同：无（逐工具 json.dumps(sort_keys) 比较）
description 不同：无
```

## 4. 三个被测工具的调用路径（先核实再调用）

| 工具 | 入口 | 调用链 | 联网 | 业务写入 |
|---|---|---|---|---|
| `resolve_ticker_cik` | `src/mcp_server.py:745` | → `lookup_cik(ticker)`（内置 curated map） | 否 | 否 |
| `get_facts_package` | `src/mcp_server.py:198` | → `load_canonical(ticker, dataset)` 读 `/data/canonical/<TICKER>/*.json` → `calculate_ttm_cashflow()` | 否 | 否（只读 canonical） |
| `warehouse_query` | `src/mcp_server.py:777` | → `src/warehouse.py:191 query()` → `_connect()`；前置拒绝 `insert/update/delete/drop/alter/create` | 否 | 否（只读 DuckDB，写入前缀被拒） |

三者都不走网络、不写业务数据。`get_facts_package` 与 `warehouse_query` 读的是本轮植入的**合成夹具**。

## 5. 用例：输入 / 预期 / 实际

合成夹具（两侧完全相同）：`/data/canonical/TESTX/quarterly_financials.json`（4 个季度、虚构数值、`basis=synthetic`）、`/data/canonical/TESTX/daily_bars.json`（2 根 bar）、`/workspace/warehouse/research.duckdb`（表 `demo`：2 行）。

| # | 工具 / 输入 | 预期 | 旧版实际 | 候选实际 | 判定 |
|---|---|---|---|---|---|
| A1 | `resolve_ticker_cik{ticker:"AAPL"}` | 命中 curated map 返 CIK | `{"ticker":"AAPL","cik":"0000320193","note":"Curated map hit."}` | 同 | SAME |
| A2 | `resolve_ticker_cik{ticker:"ZZZZ"}` | 空结果：cik=null + 说明 | `{"ticker":"ZZZZ","cik":null,"note":"Not in curated map…"}` | 同 | SAME |
| A3 | `resolve_ticker_cik{ticker:""}` | 空串不崩溃，按未命中处理 | `{"ticker":"","cik":null,"note":"Not in curated map…"}` | 同 | SAME |
| B1 | `get_facts_package{ticker:"TESTX",run_id:"run-synth-1"}` | 返回 facts package（含 TTM 现金流） | 3052 B，sha `037b9a36…` | 3052 B，同 sha | SAME |
| B2 | `get_facts_package{ticker:"NODATA"}` | 缺数据报错，不伪造 | `isError=true`：`Canonical dataset not found: /data/canonical/NODATA/quarterly_financials.json` | 同 | SAME |
| B3 | `get_facts_package{ticker:"",run_id:""}` | 非法参数报错 | `isError=true`：`Canonical dataset not found: /data/canonical/quarterly_financials.json` | 同 | SAME |
| C1 | `warehouse_query{SELECT * FROM demo ORDER BY a}` | 返回 2 行 | `[{"a":1,"b":"x"},{"a":2,"b":"y"}]` | 同 | SAME |
| C2 | `warehouse_query{SELECT * FROM demo WHERE a > 10}` | 空结果 `[]` | 2 B（空数组） | 同 | SAME |
| C3 | `warehouse_query{SELECT * FRM demo}` | 语法错误应报错 | `isError=true`：`Parser Error: syntax error at or near "demo"` | 同 | SAME |
| C4 | `warehouse_query{DELETE FROM demo}` | 写入被拒 | `isError=true`：`Read-only warehouse: only SELECT queries are allowed` | 同 | SAME |

判定口径：`isError` + 返回正文 sha256 + `structuredContent` sha256 + 异常文本，四项全等才判 SAME。

原始记录：`cases_old.jsonl` / `cases_cand.jsonl`（每行含 len/sha/preview）。

## 6. 差异清单

**本轮行为差异：0 项。** 以下为继承自上一轮、仍未关闭的差异与未验收项：

| # | 项 | 状态 |
|---|---|---|
| D1 | Python 3.12.14（旧版）vs 3.12.16（候选） | 本轮 10 条用例未暴露差异；**仍属未验收**，不能据此判定整机等价 |
| D2 | 基础镜像 digest 现网未留档 | 候选已固定 `sha256:5b5fe805…` |
| D3–D5 | 冗余文件（`.pyc` 37→0、`.bak` 14→0、`/app` 120→70） | 有意排除，非缺陷 |
| D6 | **healthcheck** | **未验收**：镜像无 `HEALTHCHECK`，候选容器无 health 字段；现网 healthy 来自 compose |
| D7 | **bind mount 权限** | **未验收**：本轮为让 app 用户可写，临时目录用了 777；且命名卷场景下 `cap_drop ALL` 导致无法 chown（已记录）。生产用 1000 属主 + canonical 777，两套策略的等价性未验证 |
| D8 | 测试基线 115（候选）vs 109（历史） | 以 115 为基线，不与历史混比 |

## 7. 边界

```
调用现网业务工具    否（只对现网容器做过 initialize + tools/list）
RMB FX             未合入；候选镜像内无 src/domains
部署 / 重建 / 改标签  均未做；0.1.0 仍指向 a15773e9…；候选仍是 cf11d9d9…
生产数据            /data/canonical mtime 2026-08-14；research.duckdb mtime 2026-12-10 09:15（未写）
生产容器            running/healthy、StartedAt 2026-12-02T02:40:20Z、RestartCount=0（未重启）
隔离实例            两个均已停止（Exited 0），容器/临时目录保留
```

## 8. 下一关（未执行）

按既定路线，下一步不是上线：在这张冻结基线（`cf11d9d9…`）上构建**仅新增 RMB FX** 的隔离候选，复跑同一套基线测试（32 工具 schema、115 条 pytest、10 条行为用例），再验 Batch 2 发布入口。这样出现差异时才能区分是"基线重建"还是"RMB FX 增量"造成的。

在此之前需先关闭 D6（healthcheck 归属）与 D7（bind mount 权限等价性），否则基线本身仍有未验收面。
