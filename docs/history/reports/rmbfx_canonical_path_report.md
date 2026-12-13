# 发布与回放共用规范路径校验

**日期**：2026-12-10
**提交**：`ea08ee2`（父 `2981d32`）
**准确提交统计**：2 files changed, **81 insertions(+), 13 deletions(-)**

```
src/domains/rmb_fx/parquet_batch.py     +38 / -13
tests/test_rmb_fx_parquet_coverage.py   +43 /  -0
```

被测镜像：`sha256:fd3ee7f2…bd2f`（**未重建**，冻结镜像只读挂载源码）。未接 reports.py / 调度，未动生产目录或镜像；D6/D7 仍单列。

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 发布与回放共用同一路径校验 | ✅ 单一 `_canonical_batch_dir()` + `_check_batch_location()`，两端调用 |
| dataset / batch_id 限单一路径段 | ✅ 空值、`.`、`..`、含分隔符一律拒 |
| 核对"就是规范位置"，不只"位于根内/末两段相同" | ✅ 解析后必须等于 `root/dataset/batch_id`，另拒符号链接别名 |
| 同根嵌套负向测试（发布侧） | ✅ `root/archive/core.release/rel-1` → `RELEASE_REF_DIRECTORY_MISMATCH`，无新观测清单 |
| 目录别名负向测试（读取侧） | ✅ 规范位置被换成指向别处的符号链接 → 拒读 |
| 既有断言保留 | ✅ 正常往返、跨根、坏 SAFE 整批拒读、覆盖校验全在 |
| 回归 | ✅ Parquet 四组 **54 passed**（9+12+14+19）· RMB FX 全组 **129 passed** · 原基线 **115 passed** |

## 1. 上一轮漏掉的场景

上一轮只比较目录末两段 `parent.name/name`，再确认"解析后位于发布根内"。这两条同时成立仍可能不是同一目录：

```
发布端接受：root/archive/core.release/rel-1     （末两段是 core.release/rel-1，也在根内）
回放端查找：root/core.release/rel-1             （按清单里的 dataset/batch_id 重建）
→ 发布与回放看的不是同一个批次
```

## 2. 修法：一个规范位置，两端共用

```python
def _canonical_batch_dir(root, dataset, batch_id):
    # dataset / batch_id 必须是单一路径段：非空、非 . / ..、不含分隔符
    return root / dataset / batch_id

def _check_batch_location(root, batch_dir, dataset, batch_id, fail):
    canonical = _canonical_batch_dir(...)
    if Path(batch_dir).is_symlink():          # 别名不算规范目录
        fail("RELEASE_REF_DIRECTORY_MISMATCH", ...)
    if Path(batch_dir).resolve() != canonical.resolve():
        fail("RELEASE_REF_DIRECTORY_MISMATCH", ...)
```

- **发布端**：先判同根（`RELEASE_REF_NOT_SAME_ROOT`），再判规范位置（`RELEASE_REF_DIRECTORY_MISMATCH`），顺序固定。
- **读取端**：核对清单声明身份与引用条目一致后，同样调用 `_check_batch_location`，所以"别处同名批次"不会被当成规范批次。

## 3. 新增 2 条测试

| 测试 | 断言 |
|---|---|
| `test_nested_same_root_release_batch_is_rejected_at_publish` | 同根嵌套 `root/archive/core.release/rel-1`：发布拒绝 `RELEASE_REF_DIRECTORY_MISMATCH`，消息含 `archive`，且 `root/safe.fx_conversion_monthly/obs-1` 不存在 |
| `test_directory_alias_is_not_accepted_as_canonical_batch` | 规范位置换成指向 `archive/` 同名批次的符号链接：`load_batch` 报 `RELEASE_REF_DIRECTORY_MISMATCH` |

顺带修正一处顺序问题：跨根引用此前会被"规范位置"先拦成 `DIRECTORY_MISMATCH`，现在先判同根，跨根仍单独报 `RELEASE_REF_NOT_SAME_ROOT`（原测试不动即通过）。

## 4. 测试口径（展开条数）

```
test_rmb_fx_parquet.py            9
test_rmb_fx_parquet_contract.py  12
test_rmb_fx_parquet_replay.py    14
test_rmb_fx_parquet_coverage.py  19   （参数化两组各 4 条 = 8，独立用例 11 条）
--------------------------------------
合计                              54
```

实跑：

```
四组 Parquet：        54 passed in 7.50s
RMB FX 全组（11 文件）：129 passed in 7.68s
原 115 条基线：       115 passed in 2.82s
```

## 5. 边界

```
镜像       未重建、未加标签
生产       目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
写入       仅 pytest tmp_path
未做       DuckDB 视图、reports.py、调度、生产镜像、D6/D7
```

## 6. 下一关：隔离 DuckDB 视图验收（未执行）

按评审口径准备，不在本轮做：

1. 视图只接收**显式批次集合**，每批通过 `load_batch()` 取行 + 已校验 release 映射；
2. 初值 / 修订 / 撤回拆到**三个观测批次**，同一集合在多个 as_of 下按 `release.available_at` 选版；
3. 撤回批次在最晚 as_of 得到 `withdrawn`、`value=None`，不复活旧值；
4. 集合里混入一个坏 SAFE 批次 → 视图加载**整体失败**，不留部分结果；
5. "按时点选观测版本"与"自动发现 / 筛选批次"继续分开验收。
