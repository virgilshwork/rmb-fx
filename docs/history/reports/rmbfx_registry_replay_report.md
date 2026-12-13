# 冻结登记复放 + 观测版本键冲突门禁

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `212941a`
**本轮提交**：`c22507d` · **2 files changed, 115 insertions(+), 0 deletions(-)**

```
src/domains/rmb_fx/view.py     +28 / -0
tests/test_rmb_fx_view.py      +87 / -0
```

**冻结镜像**：`sha256:fd3ee7f2…bd2f`（未重建，只读挂载源码）

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 样例登记 JSON 重建 BatchRef | ✅ 从落盘 JSON 读 `batches[]` → `BatchRef(**entry)`，不用路径自动登记替代冻结输入 |
| 新建 ViewStore 复放同一组三批次 | ✅ 实跑 `loaded_rows 3 / counts {obs:3, release:3}`，2.3 → 2.4 → withdrawn/NULL |
| 错身份 | ✅ `REGISTRY_IDENTITY_MISMATCH`（先于哈希比较；互换 batch_id 也会被拦） |
| 同版本不同载荷（正反序） | ✅ `OBSERVATION_CONFLICT`，两种顺序都拒绝，库保持空 |
| 保留断言 | ✅ available_at 判别用例、写后回滚（旧结果不变 + 无临时表） |
| 回归 | ✅ view 14 · Parquet 四组 55 · RMB FX 全组 144 · 原基线 115 |

## 1. 登记身份与提交一致性

```python
# load(BatchRef...) 逐条：
manifest = read_manifest(dir)
if manifest.dataset != ref.dataset or manifest.batch_id != ref.batch_id:
    raise ViewError("REGISTRY_IDENTITY_MISMATCH", ...)   # 身份优先
if ref.manifest_sha256 != sha256(manifest.json):
    raise ViewError("REGISTRY_MISMATCH", ...)            # 再比哈希
```

身份先于哈希：否则两个批次互换 `batch_id` 时，哈希各自仍自洽，错身份会被掩盖。

## 2. 观测版本键冲突

`_merge` 增加版本键 `(series_id, period_start, period_end, release_id)` → 载荷 `(status, source_locator, value, observation_date)` 的映射；同键不同载荷即 `OBSERVATION_CONFLICT`，整次加载拒绝。同键同载荷按全字段去重（保留上一轮行为）。

## 3. 实跑（冻结登记 JSON 复放）

```
frozen_registry: ['obs-initial', 'obs-revised', 'obs-withdrawn']
loaded_rows: 3   counts: {'obs': 3, 'release': 3}
2026-11-01T00:00+08:00 → 无版本
2026-11-10T00:00+08:00 → ('rel_v1', 'reported', 2.3)
2026-12-10T00:00+08:00 → ('rel_v2', 'reported', 2.4)
2027-01-20T00:00+08:00 → ('rel_v3', 'withdrawn', None)
```

命令（只读挂载样例批次目录与登记 JSON）：

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=64m \
  -v "$PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro" \
  -v <HOME> \
  -v /tmp/sample_batch_registry.json:/probe/reg.json:ro -e PYTHONPATH=/app $IMG \
  python3 -c "...BatchRef(**b) ... store.load(refs, batch_dirs=dirs)..."
```

## 4. 新增 3 条测试

| 测试 | 断言 |
|---|---|
| `test_frozen_registry_json_replays_same_result` | 登记 JSON 落盘→重读→重建 BatchRef→新 ViewStore 复放；与路径加载逐档 `select_as_of` 相同，并断言 2.3/2.4/withdrawn-NULL |
| `test_registry_identity_mismatch_is_rejected` | 互换两个 BatchRef 的 `batch_id`（哈希不变）→ `REGISTRY_IDENTITY_MISMATCH`，库空 |
| `test_same_version_key_different_payload_rejected_in_both_orders` | 同 release_id 同期间、值 2.3 vs 9.9，正序与反序均 `OBSERVATION_CONFLICT`，库空 |

## 5. 分项结果

| 组 | 结果 |
|---|---|
| `test_rmb_fx_view.py` | **14 passed in 12.12s** |
| Parquet 四组（9+12+14+20） | 55 passed in 7.19s |
| RMB FX 全组（12 文件） | **144 passed in 19.41s** |
| 原 115 条基线 | 115 passed in 2.74s |

## 6. 边界

```
镜像未重建；生产目录/数据/容器未动；写入仅 pytest tmp_path 与宿主 view_sample
未接 reports.py、调度、部署；D6/D7 单列
```

## 7. 下一关（未执行）

月报数据契约：明确月末 as_of，按 `release.available_at` 取可见值，缺数与撤回不回退；仍不接 reports.py 与调度。
