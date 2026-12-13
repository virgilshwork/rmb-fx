# Parquet 批次发布与按清单读取 — 实施与验收

**日期**：2026-12-10
**源码提交**：`72d697a127727cd9ebdb2e99c5ccb62b458c0ffc`（分支 `feat/rmb-fx-batch2-publish`）→ 本轮新分支 `feat/rmb-fx-parquet-batches`
**本轮提交**：`f2ebd2d`（父 `72d697a`），2 files changed, **+573**
**已验收增量镜像**：`sha256:fd3ee7f2049aaac9d390794247cf23e989b66cb24c7b6f0e04245c2801e3bd2f`
**性质**：只实现 Parquet 发布 + 按清单读取。未接 DuckDB 视图 / reports.py，未改生产目录、旧标签、挂载、镜像（本轮未重建镜像）。

---

## 1. 源码提交 ↔ 增量镜像新增文件（15/15 对应）

镜像内 15 个新增文件与 `HEAD=72d697a` 的 git blob 内容**逐一 SHA-256 相同**（注意：git 的 `hash-object` 是 SHA-1 blob 哈希，不能直接与 sha256 比，须用 `git cat-file blob HEAD:<path> | sha256sum`）：

```
✅ 5d3c18a8494f  src/domains/rmb_fx/__init__.py          ✅ caa20fb3be90  tests/test_rmb_fx_contracts.py
✅ 9d8e22ee8e5e  src/domains/rmb_fx/contracts.py         ✅ 9a54160bddce  tests/test_rmb_fx_gates.py
✅ a3f95229b462  src/domains/rmb_fx/gates.py             ✅ 9c87bd31baf3  tests/test_rmb_fx_gates_strict.py
✅ f701a9521cd4  src/domains/rmb_fx/publish.py           ✅ fe7c0e537465  tests/test_rmb_fx_versioning.py
✅ ddc2f28491f9  src/domains/rmb_fx/versioning.py        ✅ 738f975def47  tests/test_rmb_fx_selection.py
                                                        ✅ 1ad2aa617b25  tests/test_rmb_fx_batch1_fixes.py
                                                        ✅ c6a3c5772942  tests/test_rmb_fx_publish.py
✅ 26486a3f3362  tests/fixtures/rmb_fx/releases.json      ✅ 9a5a6cbfc217  tests/fixtures/rmb_fx/cpi_vintages.json
✅ 1ac2b10c6814  tests/fixtures/rmb_fx/safe_202610.json

一致 15 / 不一致 0
```

即：被验收的镜像确实由这个提交链的代码构成，不是"同名不同源"。

## 2. 本轮增量

```
新增 src/domains/rmb_fx/parquet_batch.py   +306
新增 tests/test_rmb_fx_parquet.py          +267
既有模块（contracts / gates / versioning / publish）：0 改动
依赖：未改动（Parquet 读写用镜像里已有的 duckdb 1.5.5，不引入 pyarrow）
```

## 3. 设计要点

```
publish_parquet_batch(spec, out_dir)
  1 行级校验        复用 ROW_GATES（safe.conversion / safe.crossborder / fx.price / macro.observation）
  2 构造业务键      row.business_key()
  3 唯一性          复用 check_business_key_unique()
  4 写数据文件      写进 .staging-<uuid>/rows.parquet
  5 回读校验        read_parquet 数行数，必须等于输入行数（ROW_COUNT_MISMATCH 否则失败）
  6 计算 SHA-256
  7 写清单          manifest.json（此时才写）
  8 原子改名        os.replace(staging → <dataset>/<batch_id>/)

read_manifest(batch_dir)
  清单缺失                    → MANIFEST_MISSING
  清单 format != parquet      → MANIFEST_FORMAT_MISMATCH（不回退 JSONL）
  data_file 非法/越界         → MANIFEST_INVALID
  数据文件不存在              → DATA_FILE_MISSING
  SHA-256 不符                → DATA_SHA_MISMATCH
  行数与清单不符              → ROW_COUNT_MISMATCH
  通过后才返回清单；read_rows 只按清单里的路径打开，不扫描目录
```

`publish.py`（JSONL）保持原样，仅作为测试候选格式；Parquet 发布**不写 JSONL**，没有双写路径。

## 4. 样例清单（附件 `sample_manifest_batch-202610-conv.json`）

```json
{
  "batch_id": "batch-202610-conv",
  "dataset": "safe.fx_conversion_monthly",
  "object_name": "safe.fx_conversion_monthly",
  "schema_version": "v1",
  "format": "parquet",
  "row_count": 2,
  "data_file": "rows.parquet",
  "data_sha256": "51e7e1875aa208c32016f6223a6d4d79dd02123e43f0a43718aab747580b03a3",
  "published_at": "2026-12-10T13:58:49.642887+00:00",
  "business_keys": [
    "(datetime.date(2026, 10, 1), 'total', 'all', 'all', 'rel_safe_202610')",
    "(datetime.date(2026, 10, 1), 'total', 'customer', 'all', 'rel_safe_202610')"
  ],
  "note": "parquet batch candidate; manifest is the only read entry"
}
```

Parquet 物理结构（duckdb DESCRIBE）：

```
period_month DATE · item VARCHAR · scope VARCHAR · currency VARCHAR · release_id VARCHAR
settlement_mn DOUBLE · sale_mn DOUBLE · status VARCHAR · source_locator VARCHAR
original_unit VARCHAR · conversion_basis VARCHAR

rows: ('all', 1816200.0, 1446500.0, 'all', 'reported')
      ('customer', 1680000.0, 1500000.0, 'all', 'reported')
count: 2
```

批次目录内容仅两个文件：`manifest.json` + `rows.parquet`（附件 `sample_rows_batch-202610-conv.parquet`）。

## 5. 验收结果

运行方式：用已冻结的增量镜像跑测试，把新代码与新测试只读挂载进去（本轮**不重建镜像**）：

```bash
cd ~/work/rmb_fx_clone
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=64m \
  -v "$PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro" \
  -v "$PWD/tests/test_rmb_fx_parquet.py:/app/tests/test_rmb_fx_parquet.py:ro" \
  -e PYTHONPATH=/app local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  python3 -m pytest tests/test_rmb_fx_parquet.py -q -p no:cacheprovider
```

```
9 passed in 0.60s
```

| # | 验收项 | 测试 | 结果 |
|---|---|---|---|
| 1 | 合法批次往返读写 | `test_legal_batch_round_trip` | ✅ 清单字段齐、行值正确、目录仅 2 文件 |
| 2 | 非法 SAFE scope 无清单 | `test_illegal_scope_leaves_nothing` | ✅ `ENUM_INVALID`，目录为空、无 parquet |
| 3 | 仅有 Parquet 无清单不可读 | `test_parquet_without_manifest_is_unreadable` | ✅ `MANIFEST_MISSING` |
| 4a | 数据文件缺失拒读 | `test_missing_data_file_is_refused` | ✅ `DATA_FILE_MISSING` |
| 4b | 哈希不匹配拒读 | `test_sha_mismatch_is_refused` | ✅ `DATA_SHA_MISMATCH` |
| 4c | 行数与清单不符拒读 | `test_row_count_mismatch_is_refused` | ✅ `ROW_COUNT_MISMATCH` |
| 5 | 写入中断不影响已发布批次 | `test_interrupted_write_keeps_published_batch_intact` | ✅ 中断批次无目录、无 staging；先前批次哈希与行数不变 |
| 6 | 读取端不回退 JSONL | `test_jsonl_manifest_is_not_readable_by_parquet_reader` | ✅ `MANIFEST_FORMAT_MISMATCH`，未生成/未读取 rows.parquet |
| 7 | 初值/修订/撤回经清单读回后选版正确 | `test_vintages_read_back_and_selector_still_correct` | ✅ 2.3 / 2.3 / 2.4 / withdrawn(value=None) |

分组回归（同一镜像、同样挂载方式）：

| 组 | 命令 | 结果 |
|---|---|---|
| RMB FX 全组（8 文件，含新增） | `pytest tests/test_rmb_fx_*.py -q` | **84 passed in 0.84s**（原 75 + 新 9） |
| 原 115 条基线（20 个原始文件显式列出） | 见上轮命令 | **115 passed in 2.68s** |

## 6. 本轮边界

```
镜像          未重建、未新增标签；测试用冻结的 0.3.0-rmbfx-candidate 镜像挂载新代码运行
生产目录      未改动（HEAD 62140fa、工作区条目未变）
生产数据      未挂载；canonical mtime 2026-08-14、research.duckdb 2026-12-10 09:15（未写）
生产容器      未重启（running/healthy、StartedAt 2026-12-02T02:40:20Z、RestartCount=0）
旧标签       0.1.0 / 0.2.0-candidate / 0.3.0-rmbfx-candidate 均未改动
DuckDB 视图 / reports.py   未做
写入位置      仅 pytest tmp_path 与宿主临时目录 ~/candidate/.../parquet_sample
```

## 7. 下一阶段（未执行）

1. 版本化 Parquet 的**批次保留策略**（多批次共存、按 as_of 选批次）——本轮只做单批次往返，未做批次间选择。
2. DuckDB 只读视图读已发布批次、`reports.py` 回放。
3. D6 healthcheck / D7 挂载权限。
4. 上述各自通过后，才把 Parquet 模块并入镜像并重新走一次基线回归。
