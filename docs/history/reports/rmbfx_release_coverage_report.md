# 观测批次提交前的 release 引用与逐行覆盖门禁

**日期**：2026-12-10
**提交**：`d72adfd`（父 `5d61dea`）
**准确提交统计**：5 files changed, **526 insertions(+), 134 deletions(-)**

```
src/domains/rmb_fx/parquet_batch.py     +75 / -21
tests/test_rmb_fx_parquet.py           +108 / -71
tests/test_rmb_fx_parquet_contract.py   +69 / -37
tests/test_rmb_fx_parquet_coverage.py  +245 /  -0   （新文件）
tests/test_rmb_fx_parquet_replay.py     +29 /  -5
```

被测镜像：`sha256:fd3ee7f2…bd2f`（未重建，代码只读挂载跑测试）。未接 DuckDB 视图、未动生产目录、未接 reports.py 或调度。

---

## 0. 结论

| 要求 | 结果 |
|---|---|
| 观测提交前验证同根 release 批次身份/清单/数据校验 | ✅ 引用走 `read_manifest` 全量校验；身份非 `core.release` → `RELEASE_REF_MISMATCH`；跨根 → `RELEASE_REF_NOT_SAME_ROOT`；数据被篡改 → `DATA_SHA_MISMATCH` |
| 全部行 release_id 有对应记录，失败不留已提交清单 | ✅ 无引用 `RELEASE_REF_MISSING`；引用存在但缺 id `RELEASE_COVERAGE_MISSING`；两种情况目录都不存在 |
| 覆盖校验应用到 FX / 两张 SAFE / 宏观 | ✅ `REQUIRES_RELEASE` 四对象，发布与读取两侧都校验 |
| 「引用批次存在但 release_id 不存在」发布拒绝 + 读取坏批次拒绝 | ✅ 四条对象参数化发布侧 + SAFE 读取侧各一条 |
| 判别性测试保留 | ✅ `available_at=11-17 00:00` vs 批次 `published_at=11-18 09:20` 仍通过 |
| 修订/撤回复跑 | ✅ 2.3 / 2.4 / withdrawn(value=None) |
| 基线回归 | ✅ 原 115 条 115 passed |

## 1. 提交前门禁（发布端）

顺序不变，覆盖校验插在第 4 步（写盘）之前：

```
0 声明列契约
1 行级门禁
2 业务键
3 业务键唯一性
3.5 行契约一致
3.6 release 引用：read_manifest 全量校验 + 同根 + 身份 core.release + 逐行覆盖   ← 本轮新增
4 写 Parquet → 回读 → 哈希 → 清单 → 原子改名
```

`_collect_release_refs(out, dirs)` 现在对每个引用批次做与读取端**同一套**校验（清单结构、列契约、SHA-256、行数、暂存目录），并额外要求：

- `object_name == core.release`，否则 `RELEASE_REF_MISMATCH`
- 引用批次必须位于同一发布根下，否则 `RELEASE_REF_NOT_SAME_ROOT`
- 多个引用里同一 `release_id` 内容签名不同 → `RELEASE_CONFLICT`

随后 `_require_release_coverage()`：

```
releases 为空                        → RELEASE_REF_MISSING
某行 release_id 不在 releases 中      → RELEASE_COVERAGE_MISSING（消息列出缺的 id）
```

两类失败都发生在写盘之前，因此**不会留下已提交目录，也不会留下 parquet**（测试逐个断言目录不存在）。

## 2. 覆盖范围

```python
REQUIRES_RELEASE = {
    "macro.observation",
    "safe.fx_conversion_monthly",
    "safe.crossborder_monthly",
    "fx.price_month_end",
}
```

发布端与读取端共用这个集合：`load_releases()` 读回批次行后同样核对 `release_id` 覆盖，缺记录报 `RELEASE_COVERAGE_MISSING`。

### 2.1 契约收紧的副作用（如实说明）

观测批次现在**必须**带 release 引用才能发布，因此既有测试里所有 SAFE / FX / 宏观发布调用都补上了 `release_batches`。这不是放宽，而是把"来源必须可追溯"变成结构约束；`test_jsonl_manifest_is_not_readable_by_parquet_reader` 一类仍按原意图断言"不回退"。

## 3. 新增测试（`test_rmb_fx_parquet_coverage.py`，12 条）

| 测试 | 断言 |
|---|---|
| `test_observation_without_release_ref_is_rejected[4 对象]` | `RELEASE_REF_MISSING`，无目录、无清单 |
| `test_release_batch_without_the_needed_id_is_rejected[4 对象]` | 引用批次合法但缺该 id → `RELEASE_COVERAGE_MISSING`，消息含缺失 id |
| `test_cross_root_release_ref_is_rejected` | 跨根 → `RELEASE_REF_NOT_SAME_ROOT` |
| `test_corrupted_release_batch_data_is_rejected_at_publish` | release 数据篡改 → `DATA_SHA_MISMATCH`，观测批次不落地 |
| `test_release_data_identity_must_be_core_release` | 拿观测批次冒充 release → `RELEASE_REF_MISMATCH` |
| `test_reading_existing_bad_safe_batch_is_rejected` | 已发布 SAFE 批次被追加一行引用未发布 release_id（同步改哈希与行数）→ 读取端 `RELEASE_COVERAGE_MISSING` |
| `test_covered_safe_batch_still_reads` | 正向：覆盖完整时 SAFE 批次可读且清单引用可查 |

## 4. 判别性测试（保留）

```
素材 rel_safe_202610：仅日期证据 published_date=2026-11-16，available_at=2026-11-17T00:00+08:00
观测批次 published_at=2026-11-18T09:20+08:00（故意晚于可用时点）

as_of 2026-11-16T18:00 → 可见 0
as_of 2026-11-17T00:00 → 可见 1
as_of 2026-11-17T12:00 → 可见 1   ← 误用批次 published_at 会得到 0
```

修订/撤回（同一批次三条观测，批次 `published_at=2027-02-01`）：11-10 → 2.3、12-10 → 2.4、2027-01-20 → withdrawn / value=None。

## 5. 实跑结果

```bash
cd ~/work/rmb_fx_clone
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
M="-v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro"
for t in test_rmb_fx_parquet.py test_rmb_fx_parquet_contract.py \
         test_rmb_fx_parquet_replay.py test_rmb_fx_parquet_coverage.py; do
  M="$M -v $PWD/tests/$t:/app/tests/$t:ro"; done
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m $M -e PYTHONPATH=/app \
  $IMG python3 -m pytest tests/test_rmb_fx_parquet.py tests/test_rmb_fx_parquet_contract.py \
  tests/test_rmb_fx_parquet_replay.py tests/test_rmb_fx_parquet_coverage.py -q -p no:cacheprovider
```

```
四组 Parquet：        48 passed in 5.79s     （9 + 12 + 14 + 12 + 覆盖参数化展开）
RMB FX 全组（11 文件）：123 passed in 6.09s
原 115 条基线：       115 passed in 2.84s
```

实跑回放（同一批落盘产物，不读测试 JSON）：

```
as_of 2026-11-10 → 2.3  rel_cpi_v1          available_at 2026-11-09T09:30:00+08:00
as_of 2026-12-10 → 2.4  rel_cpi_v2_revised  available_at 2026-12-09T10:00:00+08:00
观测清单引用：{"dataset":"core.release","batch_id":"release-20261210",
               "manifest_sha256":"47b78e5c7573e1a21dbc67fa0fdc820db38f5eace642691199d13a1227114d24"}
```

## 6. 边界

```
生产       目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
镜像       未重建、未加标签
写入       仅 pytest tmp_path 与宿主临时目录 ~/candidate/.../replay_sample2
未做       DuckDB 月报视图、reports.py、调度、生产镜像、D6/D7
```

## 7. 下一阶段

按锁定范围：DuckDB 月报视图（只读已发布批次，不直读文件系统）。多批次共存与「按 as_of 选批次」仍未做。
