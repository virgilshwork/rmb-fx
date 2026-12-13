# 规范路径门禁收敛 + 隔离 DuckDB 视图验收

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父提交 `ea08ee2`
**本轮提交**：`58ec3e7` · **4 files changed, 430 insertions(+), 28 deletions(-)**

```
src/domains/rmb_fx/parquet_batch.py       +59 / -28
src/domains/rmb_fx/view.py               +144 /  -0    （新文件）
tests/test_rmb_fx_parquet_coverage.py     +22 /  -0
tests/test_rmb_fx_view.py                +205 /  -0    （新文件）
```

**冻结镜像 ID**：`sha256:fd3ee7f2049aaac9d390794247cf23e989b66cb24c7b6f0e04245c2801e3bd2f`（未重建，只读挂载源码）

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 路径门禁：规范位置唯一判据 | ✅ 由解析后的发布根直接拼 `root/<dataset>/<batch_id>`；**不对规范位置再 resolve()** |
| 打开引用清单前校验段合法性 | ✅ dataset / batch_id 单一路径段先校验，再比较解析后的实际位置 |
| dataset 父目录为符号链接的负向用例 | ✅ `RELEASE_REF_DIRECTORY_MISMATCH`，不留下新观测清单 |
| 既有断言保留 | ✅ 正常往返、同根嵌套、末级别名、跨根错误码、坏 SAFE 拒读全在 |
| 隔离 DuckDB 视图 | ✅ 显式批次集合 + `load_batch()`；按 `release.available_at` 选版；撤回 `value=NULL` |
| 失败不暴露部分结果 | ✅ 混合坏批次整次失败，计数与查询结果不变（SQL 复核 0 行泄漏） |
| 回归 | ✅ Parquet 四组 55 · RMB FX 全组 134 · 原基线 115 |

## 1. 路径门禁改动

```python
def _check_batch_location(root_resolved, batch_dir, fail):
    dataset   = Path(batch_dir).parent.name      # 打开清单前先校验段合法性
    batch_id  = Path(batch_dir).name
    _single_segment(dataset, ...) ; _single_segment(batch_id, ...)
    canonical = root_resolved / dataset / batch_id     # 直接拼接，不再 resolve()
    if Path(batch_dir).resolve() != canonical: fail("RELEASE_REF_DIRECTORY_MISMATCH", ...)
```

- `root_resolved` = `Path(out).resolve()`（发布根）。
- 同根判定改为**字面绝对路径**（`os.path.abspath`，不跟随符号链接），因此"dataset 目录被换成指向外部的符号链接"会先通过同根判定、再被规范位置拦下，错误码是 `RELEASE_REF_DIRECTORY_MISMATCH`；真正的跨根引用仍独享 `RELEASE_REF_NOT_SAME_ROOT`。
- 顺序：同根 → 段合法性 → 规范位置 → 打开清单 → 清单身份与目录身份一致。
- 读取端 `load_releases()` 走同一函数，`root` 用 `manifest.path.parent.parent.resolve()`。

## 2. 隔离 DuckDB 视图

`src/domains/rmb_fx/view.py`：

```python
store = ViewStore()
store.load([batch1, batch2, batch3])     # 逐批 load_batch()，任一批失败 → 整次失败
store.select_as_of(as_of)                # SQL：按 release.available_at(epoch) 选版
```

- 不扫 Parquet、不自动发现/筛选批次——输入就是调用方给的显式集合。
- 全部批次先校验，通过后才在一个事务里重建 `obs` / `release` 表；异常 `ROLLBACK`，旧表原样保留。
- `select_as_of` 用 `ROW_NUMBER() OVER (PARTITION BY series_id, period_start, period_end, object_name ORDER BY available_at_epoch DESC, release_id DESC)`，`WHERE available_at_epoch <= ?`；撤回行 `value` 由 SQL 强制为 `NULL`。

## 3. 实跑结果（视图）

三个独立观测批次，初值批次 `published_at=2026-11-18T09:20` 故意晚于其 `available_at=2026-11-09T09:30`：

```
loaded_rows: 3   counts: {'obs': 3, 'release': 3}

as_of 2026-11-01T00:00+08:00 → 无版本
as_of 2026-11-10T00:00+08:00 → rel_v1  reported   2.3  available_at 2026-11-09T09:30:00+08:00
as_of 2026-12-10T00:00+08:00 → rel_v2  reported   2.4  available_at 2026-12-09T10:00:00+08:00
as_of 2027-01-20T00:00+08:00 → rel_v3  withdrawn  None available_at 2027-01-10T10:00:00+08:00
```

若误用批次 `published_at`，11-10 这一档就不会有版本——这一条同时证明了选版依据。

**失败加载（合法批次 + 坏 SAFE 批次混入）**

```
bad_load: raised=True  code=RELEASE_COVERAGE_MISSING
counts_before={'obs': 3, 'release': 3}   counts_after={'obs': 3, 'release': 3}
as_of_rows_unchanged=True
SQL 复查：object_name='safe.fx_conversion_monthly' → 0 行
          batch_id='safe-batch'                      → 0 行
          obs 总数                                    → 3
```

## 4. 实际执行命令与分组结果

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
M="-v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro"
for t in test_rmb_fx_parquet.py test_rmb_fx_parquet_contract.py \
         test_rmb_fx_parquet_replay.py test_rmb_fx_parquet_coverage.py test_rmb_fx_view.py; do
  M="$M -v $PWD/tests/$t:/app/tests/$t:ro"; done
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m $M -e PYTHONPATH=/app $IMG \
  python3 -m pytest <分组文件> -q -p no:cacheprovider
```

| 组 | 收集/通过 |
|---|---|
| `test_rmb_fx_parquet.py` | 9 |
| `test_rmb_fx_parquet_contract.py` | 12 |
| `test_rmb_fx_parquet_replay.py` | 14 |
| `test_rmb_fx_parquet_coverage.py` | **20**（上轮 19 + 符号链接父目录 1） |
| `test_rmb_fx_view.py` | **4**（新） |
| **Parquet 四组** | **55 passed in 7.52s** |
| **RMB FX 全组（12 文件）** | **134 passed in 10.48s** |
| **原 115 条基线** | **115 passed in 2.78s** |

## 5. 门禁失败记录

本轮开发过程中出现过两次真实失败，均已修正且未放宽断言：

1. `test_dataset_parent_symlink_is_rejected` 首版返回 `RELEASE_REF_NOT_SAME_ROOT`——因为同根判定用了 `resolve()`。改为字面绝对路径比较后，符号链接父目录落到 `RELEASE_REF_DIRECTORY_MISMATCH`，跨根错误码保持不变。
2. 视图夹具用 `verified_date_only` 但 `published_date` 取错（`available_at.date()`），被既有门禁 `AVAILABLE_AT_MISMATCH` 拦下——说明门禁本身有效，改为 `verified_timestamp` 后通过。

## 6. 边界

```
镜像        未重建、未加标签
生产        目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
写入        仅 pytest tmp_path 与宿主临时目录 ~/candidate/.../view_sample
未做        reports.py、调度、生产部署、D6/D7；未调用现网工具、未挂生产数据
```

## 7. 下一阶段

视图这一层已可验收。后续按顺序：批次集合的显式登记（不引入自动发现）→ 月报视图查询 → 与 reports.py 对接（仍未授权）→ D6/D7 部署门禁 → 部署验收。四者不合并成单一 PASS。
