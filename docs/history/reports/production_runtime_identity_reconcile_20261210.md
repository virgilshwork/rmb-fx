# finance-data 生产运行身份与文件清单对账（只读）

**对账日期**：2026-12-10
**范围**：`finance-data-mcp` 容器 / 镜像 `local/finance-data-mcp:0.1.0` / 宿主 `<APP_CONFIG>` / Git
**性质**：只读。未提交、未构建、未重启、未清理。

## 0. 结论摘要

1. **现网运行代码 = 宿主磁盘现状**：镜像内 `src/` 50 个 `.py` 与宿主逐字节一致（83 个同路径文件 0 不一致），但这批代码**不是 Git HEAD 62140fa 的内容**（Git 落后 11 改 + 1 删 + 34 未入库）。
2. **`/app/src` 只读**（compose `read_only: true`），镜像一旦构建，改宿主 `src/*.py` 不会影响运行中的服务——**部署必须重建镜像**。
3. **Batch 1/2 的 `src/domains/rmb_fx/` 不在镜像内**（镜像构建于 2026-08-30，早于本工作），因此现网行为与本批代码无任何关系。

## 1. 运行身份

| 项 | 值 |
|---|---|
| 容器 | `finance-data-mcp`，ID `368b1539…a073` |
| 状态 | `running`，health `healthy`，`RestartCount=0` |
| 容器创建 | 2026-11-03 18:37:04 +08 |
| 启动时刻 | 2026-12-02 10:40:20 +08（宿主 boot 10:40:02，PID1 在 boot 后 18.6 s 拉起） |
| 镜像 | `local/finance-data-mcp:0.1.0`，ID `sha256:a15773e9…4915` |
| 镜像构建 | 2026-08-30 06:26:53 +08（`Size` inspect 121,320,064 B；`docker images` 显示 494 MB） |
| 镜像数量 | 仅此一个，无 dangling / 无更新的未部署镜像 |
| 进程 | PID1 `python -m src.mcp_server`，工作目录 `/app`，用户 `app`（非 root） |
| Python | 3.12.14，`PYTHONPATH=/app`，`PYTHONDONTWRITEBYTECODE=1` |
| 根文件系统 | `read_only: true`；`tmpfs /tmp` 64 MB `rw,noexec,nosuid`；`security_opt: no-new-privileges`；`cap_drop: ALL`；网络 `shared-net`，`expose 8793` |
| 挂载 | `config → /app/config` **RO** · `data → /data` RW · `finance-workspace/warehouse → /workspace/warehouse` RW |

可写面只有三处：`/data`、`/workspace/warehouse`、`/tmp`（含 `/dev/shm` 64 MB 的 tmpfs）。

## 2. 镜像 ↔ 宿主 一致

全量哈希比对（镜像 `/app` 非 `.pyc` 文件 89 个 vs 宿主同集合）：

```
同名文件        83
哈希一致        83
哈希不一致       0
仅镜像           6  ← 全部是 config 挂载文件（非镜像内容）
仅宿主          11  ← 见 §4 的“仅宿主”清单
```

8 个关键模块逐一核对（sha256 前 12 位）：

| 模块 | 状态 | hash 前缀 |
|---|---|---|
| `src/mcp_server.py` | 一致 | 277a056df453 |
| `src/storage.py` | 一致 | 7cb863c5dfff |
| `src/warehouse.py` | 一致 | 7b55b27e400e |
| `src/alerts.py` | 一致 | 43eda914a16a |
| `src/quality.py` | 一致 | 3e3beaeec9ce |
| `src/refresh.py` | 一致 | e677e0180277 |
| `src/models.py` | 一致 | da3186ec1bcb |
| `src/raw_archives.py` | 一致 | 305c35ab3137 |

分类明细：`src/*.py` 50 个一致、`tests/*.py` 20 个一致、`src/*.bak.*` 10 个一致、`requirements.txt` 一致。

**镜像独有的 37 个文件全部是 `.pyc`**（宿主侧同样有 37 个，最长 mtime 2026-08-30 06:21）——构建时 `COPY src` 把宿主 `__pycache__` 一并带入；`/app/src` 只读，运行时不会再生成新字节码。

## 3. 三方清单（Git / 宿主 / 镜像）

```
Git 跟踪文件        33
宿主文件           138   （不含 data/、.git/、__pycache__）
容器 /app 文件     126   = 镜像内容 120（83 普通 + 37 pyc）+ config 挂载 6
```

### 3.1 Git 跟踪 33 → 现状

| 分类 | 数量 | 说明 |
|---|---|---|
| 跟踪且存在且内容未变 | 20 | 见下 |
| 跟踪但被修改 | 11 | `docker-compose.yml`、`requirements.txt`、`src/{adapters/cninfo.py, adapters/sec_edgar.py, mcp_server.py, normalizers/×3, storage.py, validators/financials.py, valuation.py}` |
| 跟踪但工作区删除 | 1 | `tests/test_research_package.py` |
| 跟踪但为子模块引用 | 1 | `vendor/a-stock-data`（gitlink，非文件） |

### 3.2 宿主未跟踪 107

```
src       44   21 个运行时模块 + 13 个 src/short_interest/*.py + 10 个 *.bak.*
vendor    36   第三方 submodule 内容
tests     15   测试文件
config     4   short_interest.yaml + 2 个 .bak + probe_tdxpy.py
docs       2   OPS.md / PRODUCTION_ACCEPTANCE.md
根目录     6   .env、probe_tdxpy.py、requirements.txt.bak、docker-compose.yml.bak ×3
```

### 3.3 仅宿主、不进镜像的 11 个（Dockerfile 未 COPY）

```
Dockerfile              docker-compose.yml        docker-compose.yml.bak ×3
pytest.ini              requirements.txt.bak        .env
.gitignore              .gitmodules                probe_tdxpy.py
```

`config/*`（6 个）通过 RO bind 挂载进入容器，不是镜像内容。

## 4. 现网关键差异逐项解释

| # | 差异 | 解释 | 证据 |
|---|---|---|---|
| D1 | Git HEAD 62140fa 与运行代码不符（11 改 / 1 删 / 34 未入库） | 镜像构建时 `COPY src` 复制的是**磁盘现状**（2026-08-30 06:21），不是 git 提交。这些改动在构建前就已落盘，全部烘进了镜像 | 50 个 `.py` 逐字节一致；镜像 mtime 08-30 |
| D2 | 镜像里有 37 个 `.pyc`、`.bak`、`src/short_interest/` | `COPY src /app/src` 无筛选，把备份文件与字节码一起收进镜像 | 镜像清单含 `*.bak.*`、`__pycache__` |
| D3 | `/app/src` 不可写 | compose `read_only: true`，仅 `/data`、`/workspace/warehouse` 与 `/tmp` 可写 | 写探测被 `Read-only file system` 拒绝 |
| D4 | 容器里能看到 `config/probe_tdxpy.py`、两个 `.bak` | `config` 是 RO bind 挂载，容器看到的就是宿主目录 | 6 个 config 文件哈希两侧同为挂载源 |
| D5 | `docs/`、`vendor/`、`Dockerfile`、`pytest.ini` 不在容器里 | Dockerfile 只 `COPY requirements.txt`、`COPY src`、`COPY tests` | Dockerfile 内容 |
| D6 | 镜像 08-30 构建，容器 12-02 才启动 | 宿主 12-02 10:40 重启，容器随 boot 拉起（+18.6 s），此后未重启 | `StartedAt`、`RestartCount=0`、`btime` |
| D7 | 现网测试集与 Git 不一致 | 宿主 20 个测试文件 = 5 个跟踪（1 个被删后剩 5）+ 15 个未跟踪；镜像里是同样的 20 个 | tests 20 个哈希全一致；`git status` |
| D8 | 根目录 `.env` 未跟踪、不在镜像 | 70 B / 1 行，属宿主环境变量文件，未纳入版本控制；本对账未读内容 | `ls -l` 仅取属主与大小 |
| D9 | `domains/` 空目录不被复制，`src/domains/` 不存在于镜像 | `domains/` 在仓库根，不在 `COPY` 列表；`src/domains` 尚未进入任何镜像 | 容器内 `ls /app/src/domains` → NOT_PRESENT |
| D10 | 镜像内 `src/short_interest/` 有 13 个文件 | 同上，`COPY src` 全量复制 | 容器内计数 13 |

**没有无法解释的差异**：83 个同路径文件 0 不一致，其余差异全部由「COPY 列表 + 只读根 + 三个挂载 + 构建时间早于部署」四项事实覆盖。

## 5. 由此确定的部署前提（本次不执行）

1. **部署 RMB FX 必须是重建镜像**，不是重启容器：`/app/src` 只读，且现镜像内不存在 `src/domains`。
2. **重建镜像会把磁盘现状全部带走**，包括 34 个未入库运行时模块、15 个未跟踪测试、10 个 `.bak`、37 个 `.pyc`。因此“重建基线”必须先决定这些文件是否入库，否则新镜像仍是一份无法追溯的产物。
3. **`config` 是运行期热路径**：RO 挂载意味着改 `config/*.yaml` 立即对容器可见，无需重建——但这部分同样未入库。
4. **回归基线不成立**：Git 跟踪的 6 个测试文件（25 条用例）≠ 现网 20 个测试文件。部署前需先把 15 个未跟踪测试纳入，才能谈“回归通过”。

## 6. 本轮动作声明

```
只读命令            docker inspect / docker exec（find, sha256sum, ls, stat, cat Dockerfile）
                     git ls-files / git status / find / du / sha256sum
写操作              无成功写操作。一次写探测 touch /app/src/.probe_write 被只读文件系统拒绝，未产生任何文件
提交/构建/重启/清理  均未执行
生产 HEAD           仍 62140fa（未变）
容器                StartedAt 2026-12-02T02:40:20Z、RestartCount=0、healthy（未变）
数据                /data、/workspace/warehouse 未写入
```
