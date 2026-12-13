# 引用目录身份锁定 + 视图入口收敛

**日期**：2026-12-10
**提交**：`2981d32`（父 `d72adfd`）
**准确提交统计**：2 files changed, **139 insertions(+), 8 deletions(-)**

```
src/domains/rmb_fx/parquet_batch.py     +50 /  -0
tests/test_rmb_fx_parquet_coverage.py   +89 /  -8
```

被测镜像：`sha256:fd3ee7f2…bd2f`（**未重建**，仍是冻结镜像只读挂载源码跑测试）。未接 DuckDB 视图、未动生产目录、未接 reports.py 或调度。

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 发布端锁定引用身份 | ✅ 真实目录 `parent.name/name` 必须等于清单声明的 `dataset/batch_id`，否则 `RELEASE_REF_DIRECTORY_MISMATCH` |
| 读取端核对引用条目与目标清单身份 | ✅ 双向核对，不符即 `RELEASE_REF_DIRECTORY_MISMATCH` |
| 「同根、文件与清单都有效，但目录不匹配」负向测试 | ✅ 发布拒绝 + 不留下新观测批次清单；另补读取侧同类用例 |
| 视图入口单一口径 | ✅ 新增 `load_batch()`：一次返回行数据 + 已校验 release 映射；`read_rows()` 对观测对象也走它 |
| 坏 SAFE 批次交给视图入口 | ✅ `load_batch` / `read_rows` 均整次失败（`RELEASE_COVERAGE_MISSING`），不返回部分行 |
| 回归 | ✅ Parquet 四组 **52 passed**（9+12+14+17）· RMB FX 全组 **127 passed** · 原基线 **115 passed** |

## 1. 目录身份

上一轮的缺口：`_collect_release_refs()` 校验调用方传入的目录，但写进清单的是**被引用清单里**的 `dataset/batch_id`，回放再按 `<root>/<dataset>/<batch_id>` 重建路径。同根不等于同一目录——批次被挪个目录名，发布端照收，回放却查不到。

修法（发布端）：

```python
if base.name != ref_manifest.batch_id or base.parent.name != ref_manifest.dataset:
    raise PublishError("RELEASE_REF_DIRECTORY_MISMATCH", ...)
```

读取端同样双向核对：

```python
if ref_manifest.batch_id != ref["batch_id"] or ref_manifest.dataset != ref["dataset"]:
    raise BatchReadError("RELEASE_REF_DIRECTORY_MISMATCH", ...)
if Path(ref_dir).name != ref_manifest.batch_id or Path(ref_dir).parent.name != ref_manifest.dataset:
    raise BatchReadError("RELEASE_REF_DIRECTORY_MISMATCH", ...)
```

## 2. 视图入口

```python
@dataclass(frozen=True)
class LoadedBatch:
    object_name: str
    manifest: ParquetManifest
    rows: list[dict]
    releases: dict[str, Release]

def load_batch(batch_dir) -> LoadedBatch:
    manifest = read_manifest(batch_dir)
    rows = _read_parquet_rows(...)
    releases = load_releases(batch_dir) if manifest.object_name in REQUIRES_RELEASE else {}
    return LoadedBatch(...)

def read_rows(batch_dir):
    # 观测对象先走 load_batch，单独读行也绕不过引用校验
```

这样视图只能拿到"已校验"的批次：拿不到只带行数据、没有 release 映射的半成品。

## 3. 新增 4 条测试

| 测试 | 断言 |
|---|---|
| `test_directory_identity_mismatch_rejected_at_publish` | 同根、文件与清单都有效，仅目录改名 → `RELEASE_REF_DIRECTORY_MISMATCH`，消息含新目录名，且新观测批次目录不存在 |
| `test_directory_identity_mismatch_rejected_at_read` | 清单 `batch_id` 与目录不一致（同步更新引用哈希后）→ `load_batch` 报 `RELEASE_REF_DIRECTORY_MISMATCH` |
| `test_view_entry_fails_whole_load_on_bad_safe_batch` | 坏 SAFE 批次：`load_batch` 与单独 `read_rows` 都整次失败，`RELEASE_COVERAGE_MISSING` |
| `test_view_entry_returns_rows_and_validated_releases` | 正向：`load_batch` 同时给出 1 行数据 + `{"rel_safe_202610"}` |

## 4. 测试口径（按评审要求写清展开条数）

```
test_rmb_fx_parquet.py            9
test_rmb_fx_parquet_contract.py   12
test_rmb_fx_parquet_replay.py     14
test_rmb_fx_parquet_coverage.py   17   （两组各 4 条参数化 = 8，加 9 条独立用例）
------------------------------------------
合计                              52
```

上一轮归档写的是 9 + 12 + 14 + 13 = 48；本轮新增 4 条后为 9 + 12 + 14 + 17 = 52。

实跑：

```
四组 Parquet：        52 passed in 7.40s
RMB FX 全组（11 文件）：127 passed in 7.49s
原 115 条基线：       115 passed in 4.51s
```

## 5. 边界

```
镜像       未重建、未加标签；仍是冻结镜像只读挂载源码测试
生产       目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
写入       仅 pytest tmp_path
未做       DuckDB 视图、reports.py、调度、生产镜像重建、D6/D7
```

## 6. 下一关（未执行）

隔离 DuckDB 视图验收，约束照评审意见：

1. 初值 / 修订 / 撤回**拆到不同观测批次**，先给定一份显式、已校验的批次集合；
2. 按 `release.available_at` 选版，**不把"按时点选版本"和"自动发现/筛选批次"混在一起**；
3. 视图只消费 `load_batch()` 交付的已校验批次，坏批次整次失败；
4. 不接 reports.py、不接调度、不动生产目录与镜像。
