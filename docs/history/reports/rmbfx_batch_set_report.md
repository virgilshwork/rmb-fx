# 显式批次集合登记 + 范围与合并校验

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父提交 `58ec3e7`
**本轮提交**：`212941a` · **2 files changed, 365 insertions(+), 49 deletions(-)**

```
src/domains/rmb_fx/view.py          +196 / -46
tests/test_rmb_fx_view.py           +169 /  -3
```

**冻结镜像**：`sha256:fd3ee7f2…bd2f`（未重建，只读挂载源码）

签收范围：上一轮 `58ec3e7` = **隔离宏观观测多批次回放通过**；本轮把视图入口收紧为"显式集合 + 登记 + 范围 + 合并"，仍**不是**全对象月报视图通过。

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 显式登记批次身份与清单哈希 | ✅ `BatchRef(dataset, batch_id, manifest_sha256)` + `register_batches()`；`load()` 逐条比对，被改即 `REGISTRY_MISMATCH` |
| 逐批走 `load_batch()`、不自动发现 | ✅ 输入就是调用方给的集合；未引入目录扫描或筛选 |
| 视图只接受 `macro.observation` | ✅ 合法的 SAFE/FX 批次 → `VIEW_SCOPE_UNSUPPORTED`，不静默丢弃 |
| 同 release_id 一致才去重、冲突整次拒绝 | ✅ 一致 → 去重；不一致 → `RELEASE_CONFLICT`，库不动 |
| 三类新增测试 | ✅ 顺序互换、合法非宏观对象、跨批次 release 冲突（另补登记篡改、去重、写后回滚） |
| 事务内回滚（写后失败） | ✅ SQL 验证旧结果不变、无 `obs_new`/`release_new` 残留、旧表结构完好 |
| 保留既有断言 | ✅ available_at 判别用例（11-10→2.3 / 12-10→2.4 / 2027→withdrawn NULL）、坏 SAFE 零泄漏 |
| 回归 | ✅ Parquet 四组 55 · view 11 · RMB FX 全组 141 · 原基线 115 |

## 1. 登记

```python
class BatchRef:  dataset, batch_id, manifest_sha256   # to_json() 可落盘
register_batches(paths) -> tuple[BatchRef, ...]        # 读清单取身份与哈希（全套校验）

store.load(refs, batch_dirs=dirs)                      # 逐条比对清单哈希
  → 不一致：ViewError("REGISTRY_MISMATCH")
  → 成功：store.registry = 本批次集合
```

样例集合登记（三批次初值/修订/撤回）：

```json
{"batch_set": "sample_three_vintages_20261210",
 "object_name": "macro.observation",
 "batches": [
   {"dataset": "macro.observation", "batch_id": "obs-initial",   "manifest_sha256": "7abf69cb1fc9b17a…4127"},
   {"dataset": "macro.observation", "batch_id": "obs-revised",   "manifest_sha256": "4092cfe659c51925…72e1"},
   {"dataset": "macro.observation", "batch_id": "obs-withdrawn", "manifest_sha256": "35c2124e73f1495c…a65c"}]}
```

完整文件：`sample_batch_registry.json`。

## 2. 范围与合并

```python
def _load_one(dir):
    loaded = load_batch(dir)                       # 身份/清单/数据/引用覆盖
    if loaded.object_name != "macro.observation":
        raise ViewError("VIEW_SCOPE_UNSUPPORTED", ...)
    return loaded

def _merge(loaded):
    # release：同 id 比对签名（source_url/vintage/tz/basis/available_at/published_date/raw_*）
    #   一致 → 去重；不一致 → ViewError("RELEASE_CONFLICT")
    # obs：按全字段去重，避免同批重复行被计两次
```

顺序：登记校验 → 逐批 `load_batch()` → 范围 → 合并 → 事务写库。任一步失败，`obs`/`release` 保持原状。

## 3. 事务内回滚的实证（不靠断言推断）

`load(..., after_insert=boom)` 在**事务已开始、两表都已写入**之后抛异常：

```
注入 RuntimeError → pytest.raises(RuntimeError)
rollback 之后：
  count()          与加载前一致
  select_as_of()   与加载前逐行相同
  table_names()    == ['obs', 'release']      （无 obs_new / release_new 残留）
  obs.batch_id='obs-withdrawn' → 0 行         （新批次未漏入）
  再次 load(dirs)  → 3 行，表结构仍为两张
```

## 4. 测试分项

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m \
  -v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro \
  -v $PWD/tests/test_rmb_fx_view.py:/app/tests/test_rmb_fx_view.py:ro \
  -e PYTHONPATH=/app $IMG python3 -m pytest <文件> -q -p no:cacheprovider
```

| 组 | 数量 |
|---|---|
| `test_rmb_fx_parquet.py` | 9 |
| `test_rmb_fx_parquet_contract.py` | 12 |
| `test_rmb_fx_parquet_replay.py` | 14 |
| `test_rmb_fx_parquet_coverage.py` | 20 |
| `test_rmb_fx_view.py` | **11**（上轮 4 + 7） |
| **Parquet 四组** | **55 passed in 7.18s** |
| **RMB FX 全组（12 文件）** | **141 passed in 16.98s** |
| **原 115 条基线** | **115 passed in 3.29s** |

视图组 11 条：

1. `test_view_selects_by_available_at_across_three_batches`（保留）
2. `test_view_rejects_naive_as_of`（保留）
3. `test_failed_load_leaves_existing_view_untouched`（坏 SAFE 零泄漏，保留）
4. `test_failed_load_on_empty_view_keeps_it_empty`（保留）
5. `test_registry_records_identity_and_manifest_sha`（新）
6. `test_tampered_manifest_after_registration_is_rejected`（新）
7. `test_batch_order_does_not_change_result`（新，顺序互换）
8. `test_legal_safe_batch_is_rejected_with_scope_error`（新，合法非宏观对象）
9. `test_release_conflict_across_batches_rejects_whole_load`（新，跨批次冲突）
10. `test_identical_release_across_batches_is_deduped`（新）
11. `test_failure_after_writes_rolls_back_without_temp_tables`（新，写后回滚）

## 5. 边界

```
镜像      未重建；生产目录/数据/容器未动（RestartCount=0、duckdb mtime 未变）
写入      仅 pytest tmp_path 与宿主 ~/candidate/.../view_sample
未做      reports.py、调度、部署、D6/D7；未调现网工具、未挂生产数据
```

## 6. 下一关（未执行）

视图已限定为宏观观测。下一步是月报数据契约（按 `available_at` 取月末可见值、缺数不回退）与报表层对接评估——仍不动 reports.py 与调度，D6/D7 继续单列。
