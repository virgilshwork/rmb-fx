# 生产基线候选构建与验收记录（无 RMB FX）

**执行日期**：2026-12-10
**候选目录**：`<HOME>`（隔离目录，非生产路径）
**候选镜像**：`local/finance-data-mcp:0.2.0-candidate-20261210`
**镜像 ID**：`sha256:cf11d9d9318c47bd3d0debe140058727651a3359028ee848881f8b32ad007c24`
**构建次数**：1 次。未覆盖 `0.1.0` 标签、未 push、未重启现网、未合入 RMB FX。

---

## 0. 结论

候选基线在**不加 RMB FX** 的前提下，重现了现网基线的三项关键契约：

| 契约 | 现网 | 候选 | 结果 |
|---|---|---|---|
| MCP `tools/list` | 32 个工具 | 32 个工具 | **名称逐一致，差异 0 行** |
| Python 依赖集合 | 73 包 | 73 包 | **完全一致，差异 0 行** |
| 测试套件 | 20 个文件（未在现网重跑） | 20 个文件 | 收集 115、通过 115 |

同时记录到 6 项**已知差异**（§7），均属基线重建的预期结果或需在下一关确认的项，没有静默放宽任何验收项。

---

## 1. 上一版清单的四处修正

### 1.1 镜像大小字段（两个数字口径不同，此前并列未说明）

| 口径 | 现网 `0.1.0` | 候选 |
|---|---|---|
| `docker image inspect .Size`（镜像层解压后字节数） | 121,320,064 B | 121,102,793 B |
| `docker images` 显示（含共享底层的磁盘占用估算） | 494 MB | 493 MB |

两者不是同一测量，不能互相校验。**新构建比现网小 217,271 B**，与"去掉 37 个 `.pyc` + 14 个 `.bak`"相抵后仍基本持平（差异来自基础镜像层版本不同）。

### 1.2 挂载字段完整化

**现网**（`docker inspect .Mounts`）：

```
bind  <APP_CONFIG>          → /app/config          rw=false
bind  <APP_CONFIG>            → /data                rw=true
bind  <APP_CONFIG>  → /workspace/warehouse rw=true
rootfs read_only=true，tmpfs /tmp 64m，cap_drop ALL，no-new-privileges
```

**候选**（本轮启动参数，全部指向隔离资源）：

```
bind    <HOME> → /app/config           rw=false
volume  fdc-cand-20261210-data               → /data                  rw=true
volume  fdc-cand-20261210-warehouse          → /workspace/warehouse   rw=true
bind    <HOME>      → /probe                 rw=false   （仅测试脚本）
rootfs read_only=true，tmpfs /tmp 64m，cap_drop ALL，no-new-privileges
端口    8793/tcp → 127.0.0.1:18793（仅回环，未对外发布）
```

**属主差异（新发现）**：现网 `/data` 属主为宿主 uid 1000、`canonical` 为 777；候选用命名卷，继承镜像内 `app(100)` 属主。同一份代码在两种属主策略下都可写，但若将来部署，需明确沿用哪一种。

### 1.3 回滚定义（此前写错）

上一版写"回滚=切标签+重启现网容器"，把候选当成了部署，定义错误。正确表述：

- **本轮零生产变更**：`0.1.0` 从未被替换，现网容器未重启 → **不存在需要回滚的生产对象**。
- **候选侧回滚** = `docker rm -f finance-data-mcp-cand` + `docker volume rm fdc-cand-20261210-data fdc-cand-20261210-warehouse` + `docker rmi local/finance-data-mcp:0.2.0-candidate-20261210`。
- 真正的"生产回滚"要到部署轮才成立（保留 `0.1.0` 镜像 → 改回 compose 标签 → 重建容器）。

### 1.4 启动与 MCP 测试路径（明确到命令）

```bash
# 启动（隔离资源，仅回环端口）
docker run -d --name finance-data-mcp-cand \
  --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --security-opt no-new-privileges:true --cap-drop ALL \
  -e FINANCE_CONFIG_ROOT=/app/config \
  -v <候选run/config>:/app/config:ro \
  -v fdc-cand-20261210-data:/data \
  -v fdc-cand-20261210-warehouse:/workspace/warehouse \
  -v <候选probe>:/probe:ro \
  -p 127.0.0.1:18793:8793 \
  local/finance-data-mcp:0.2.0-candidate-20261210

# MCP 探活（容器内，走 mcp 1.29.1 客户端）
docker exec finance-data-mcp-cand python3 /probe/mcp_probe.py http://127.0.0.1:8793/mcp
```

`/probe/mcp_probe.py` 只做 `initialize` + `tools/list`，不调用任何业务工具。

---

## 2. 候选镜像身份

```
镜像 ID      sha256:cf11d9d9318c47bd3d0debe140058727651a3359028ee848881f8b32ad007c24
标签         local/finance-data-mcp:0.2.0-candidate-20261210
创建         2026-12-10 21:33:50 +08
体积         inspect 121,102,793 B / images 493 MB
基础镜像     python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
基础镜像创建 2026-11-24 13:02 +08（43,272,757 B / 179 MB）
候选内 Python 3.12.16
容器内身份   uid=100(app) gid=101(app)，PID1 = python -m src.mcp_server
```

基础镜像 digest 已在 Dockerfile 中固定（`FROM python:3.12-slim@sha256:5b5fe805…`），重建不再漂移。

## 3. 原始清单与构建清单

| 清单 | 范围 | 文件数 |
|---|---|---|
| 原始清单（构建上下文，来自宿主源码） | `src/` 46 个 `.py` + `tests/` 20 个 `.py` + 2 个夹具 + `requirements.txt` + `requirements.lock.txt` | 70 |
| 构建清单（镜像内 `/app`） | 同上 | 70 |

逐文件 sha256 比对：**差异 0 行**（附件 `original_manifest_70.txt` / `build_manifest_70.txt`）。

冗余核查（镜像内）：

```
.pyc            0     （现网 37）
*.bak.*         0     （现网 14）
src/domains    不存在  （确认不含 RMB FX）
rmb_fx         不存在
data/ vendor/ docs/  不存在
```

## 4. freeze 对比

```
现网容器 pip freeze   73 包
候选镜像 pip freeze   73 包
差异行数              0
```

关键版本对齐：`fastmcp 3.4.4`、`mcp 1.29.1`、`httpx 0.28.1`、`duckdb 1.5.5`、`pymupdf 1.28.2`、`pytest 8.4.2`、`pydantic 2.13.5`、`starlette 1.6.0`、`uvicorn 0.52.4`。

实现方式：候选 Dockerfile 安装的是 `requirements.lock.txt`（现网 freeze 的 73 行），原 `requirements.txt` 仅作来源记录一并 COPY 进镜像。

## 5. pytest 实际配置与结果

```
镜像内无 pytest.ini（现网镜像同样没有：Dockerfile 只 COPY src 与 tests）
运行参数 -p no:cacheprovider      （/app 只读，禁用缓存写入）
PYTHONPATH=/app，PYTHONDONTWRITEBYTECODE=1
```

| 步骤 | 命令 | 结果 |
|---|---|---|
| 收集 | `docker exec finance-data-mcp-cand python3 -m pytest tests --collect-only -q -p no:cacheprovider` | **115 tests collected in 0.42s** |
| 全量 | `docker exec finance-data-mcp-cand python3 -m pytest tests -q -p no:cacheprovider` | **115 passed in 2.64s** |

**未在现网容器里跑测试**（会写 `/data` 与 `/workspace/warehouse`，属生产数据）。因此"现网 115 条"这个对照值本轮没有现场取得；历史审计记录是 109 passed（2026-08-12，此后新增测试），**两者不可直接比较**。今后以候选的 115 作为基线值。

## 6. MCP 启动与 tools/list

```
启动日志：Starting MCP server 'finance-data' with transport 'http' (stateless) on http://0.0.0.0:8793/mcp
         Application startup complete / Uvicorn running on http://0.0.0.0:8793
候选探活：initialize_ok {"name": "finance-data", "version": "3.4.4"} · tool_count 32
现网探活：initialize_ok {"name": "finance-data", "version": "3.4.4"} · tool_count 32
```
工具名逐条比对：**差异 0 行**（32/32）。现网探活对现网容器只执行 `initialize` + `tools/list`，无副作用。

**注意**：候选容器**没有 health 状态**——镜像本身无 `HEALTHCHECK`，现网 `healthy` 来自 compose 的 healthcheck 定义。候选的存活判据是 MCP 探活成功，不是 docker health。这是判定口径差异，已在 §7 记录。

## 7. 发现的差异（记录，未放宽验收）

| # | 差异 | 现网 | 候选 | 处置 |
|---|---|---|---|---|
| D1 | Python 版本 | 3.12.14 | **3.12.16** | 现网基础镜像 digest 未留档，无法用旧 digest 重建；候选固定在 2026-11-24 的 `python:3.12-slim`。下一关需确认 3.12.16 对关键行为无影响 |
| D2 | 基础镜像 digest | 未知（构建于 2026-08-30，未记录） | `sha256:5b5fe805…` | 已固定，后续可复现 |
| D3 | 镜像内 `.pyc` | 37 | 0 | 有意排除（`.dockerignore`） |
| D4 | 镜像内 `*.bak.*` | 14 | 0 | 有意排除 |
| D5 | `/app` 文件数 | 120 | 70 | 由 D3/D4 及"不复制 data/vendor/docs"共同决定 |
| D6 | 容器 health 口径 | compose healthcheck → `healthy` | 镜像无 HEALTHCHECK → 无 health 字段 | 候选以 MCP 探活为准；部署前需决定是否把 healthcheck 写进镜像或 compose |
| D7 | `/data` 属主策略 | 宿主 uid 1000 + canonical 777 | 命名卷内 `app(100)` | 两种都可写；部署前需统一 |
| D8 | 测试基线值 | 未现场取得（历史 109，已失效） | 115 passed | 以 115 为新基线；不宣称"与现网一致" |

## 8. 本轮边界

```
构建               1 次（BuildKit），仅隔离目录
标签               新增 0.2.0-candidate-20261210；0.1.0 未改动（仍 sha256:a15773e9…）
推送               未 push
现网容器           未重启（StartedAt 2026-12-02T02:40:20Z、RestartCount=0、healthy）
生产仓库           HEAD 62140fa；未 checkout/merge/apply/add/stash/clean
生产数据           /data/canonical mtime 仍 2026-08-14 15:57；research.duckdb 仍 2026-12-10 09:15
RMB FX             未合入；镜像内 src/domains 不存在
候选容器           已停止（Exited 0），保留供复核，未删除
候选卷             fdc-cand-20261210-data / fdc-cand-20261210-warehouse 保留
```

## 9. 下一关（未执行）

要证明的是：**不加 RMB FX 时，候选能重现现网基线的关键行为**。本轮已覆盖 MCP 契约（32 工具）、依赖集合（73 包）、测试集合（115 条）。尚未覆盖、需要下一关补的：

1. **典型工具行为对照**：选 3–5 个只读工具（如 `warehouse_query`、`financial_ratios`、`resolve_ticker_cik`），在候选容器与现网容器上跑同一输入，比对返回结构与关键字段。
2. **数据面只读对照**：候选用合成/临时数据，现网用真实只读查询；比对"字段名、单位、空值语义"而非数值。
3. **失败路径对照**：缺数、非法参数在两侧应返回同类错误码。
4. D1（12.16 vs 12.14）与 D6（healthcheck 口径）必须有明确结论，不能默认无害。

这四项通过后，才用同一候选基线 + RMB FX 做增量对照。
