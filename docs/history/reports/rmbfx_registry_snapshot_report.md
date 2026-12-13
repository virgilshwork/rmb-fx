# 登记快照写前绑定 + 提交后只赋值

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`，父 `c22507d`
**本轮提交**：`c76d184` · **2 files changed, 97 insertions(+), 7 deletions(-)**

```
src/domains/rmb_fx/view.py     +10 / -7
tests/test_rmb_fx_view.py      +87 / -0
```

**冻结镜像**：`sha256:fd3ee7f2…bd2f`（未重建，只读挂载源码）

---

## 0. 结论

| 项 | 结果 |
|---|---|
| 登记快照在写库前绑定实际加载输入 | ✅ 加载校验完成后、`BEGIN` 之前构造 `snapshot` |
| COMMIT 成功后只赋值、不再读清单/算哈希 | ✅ `self._registry = snapshot`；删除提交后再读清单的 `_registry_for()` |
| 错身份 → 旧查询结果/表/登记均不变 | ✅ `registry`、`count()`、`table_names()`、`select_as_of()` 四项断言 |
| 写后失败 → 同样不变 | ✅ 同上四项，另加无临时表残留 |
| 成功路径提交阶段不访问清单 | ✅ 负向对照：同一条测试在旧版 `view.py`（HEAD=c22507d）**失败**，新版通过 |
| 保留断言 | ✅ 冻结登记复放、正反序版本冲突、available_at 判别、写后回滚 |
| 回归 | ✅ view 16 · Parquet 四组 55 · RMB FX 全组 146 · 原基线 115 |

## 1. 改动

```python
# 旧：COMMIT 之后再读清单、重算哈希 —— 这里失败则表已提交、登记仍是旧值
self._registry = tuple(self._registry_for(dirs))

# 新：校验完成 → 构造 snapshot → 事务 → COMMIT → 只赋值
loaded = [self._load_one(d) for d in dirs]
obs_values, rel_values = self._merge(loaded)
if isinstance(batches[0], BatchRef):
    snapshot = tuple(batches)                       # 已校验的登记输入照抄
else:
    snapshot = tuple(BatchRef(lb.manifest.dataset, lb.manifest.batch_id, _manifest_sha(Path(d)))
                     for d, lb in zip(dirs, loaded))  # 身份来自已加载清单，哈希取当时清单字节
...
self._conn.execute("COMMIT")
self._registry = snapshot
```

`_registry_for()` 已删除，提交后再读清单的入口不复存在。

## 2. 新增 2 条测试

| 测试 | 断言 |
|---|---|
| `test_registry_and_tables_unchanged_after_error_paths` | 已有数据 + 已有登记的 store：互换 batch_id（`REGISTRY_IDENTITY_MISMATCH`）与 `after_insert` 抛错两种情况后，`registry` / `count()` / `table_names()` / `select_as_of()` 全部与失败前逐项相等 |
| `test_success_path_does_not_read_manifests_after_writes` | monkeypatch `view.read_manifest` / `view._manifest_sha` 记录调用时刻；`after_insert` 在"两表已写入"处置位；断言置位后的清单访问为 0（路径输入与登记输入两趟），提交后查询也不触发 |

## 3. 负向对照（证明这条测试真能抓住旧行为）

```
旧版 view.py（HEAD=c22507d）跑同一条测试：
FAILED tests/test_rmb_fx_view.py::test_success_path_does_not_read_manifests_after_writes
1 failed in 1.04s

新版（c76d184）：16 passed
```

旧版在 COMMIT 之后调用 `_registry_for()` 重读清单，正好落在"两表已写入"之后，因此被这条测试判失败。

## 4. 实跑命令

```bash
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
M="-v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro -v $PWD/tests/test_rmb_fx_view.py:/app/tests/test_rmb_fx_view.py:ro"
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m $M -e PYTHONPATH=/app $IMG \
  python3 -m pytest tests/test_rmb_fx_view.py -q -p no:cacheprovider
```

负向对照仅额外挂载 `git show HEAD:src/domains/rmb_fx/view.py > /tmp/old_view.py` 到 `/app/src/domains/rmb_fx/view.py:ro`。

## 5. 分项结果

| 组 | 结果 |
|---|---|
| `test_rmb_fx_view.py` | **16 passed in 13.65s** |
| Parquet 四组（9+12+14+20） | 55 passed in 7.18s |
| RMB FX 全组（12 文件） | **146 passed in 20.75s** |
| 原 115 条基线 | 115 passed in 2.72s |

视图 16 条 = 之前 14 条（含冻结复放、错身份、正反序冲突、写后回滚）+ 本轮 2 条（错误路径登记不变、提交后不访问清单）。

## 6. 边界

```
镜像未重建；生产目录/数据/容器未动；写入仅 pytest tmp_path
未接 reports.py、调度、部署；D6/D7 单列
```

## 7. 下一关（未执行）

月报数据契约：明确月末 `as_of`，按 `release.available_at` 取可见值，缺数与撤回不回退。
