# 两道门禁：清单约束 schema + 只读已提交批次

**日期**：2026-12-10
**分支**：`feat/rmb-fx-parquet-batches`
**提交**：`91c1d8a`（父 `f2ebd2d`，即"Parquet 发布原型"）· 2 files, **+416 / −29**
**被测镜像**：`sha256:fd3ee7f2…bd2f`（冻结的增量核，本轮未重建，新代码只读挂载）
**性质**：只做前两项门禁。第三项（发布元数据随清单回放）按评审意见留到下一轮。

---

## 0. 结论

| 门禁 | 结果 |
|---|---|
| 1 · 清单声明约束实际 schema | ✅ 发布端 3 个错误码、读取端 4 个错误码；**哈希与行数都对也照拒** |
| 2 · 只让下游读到已提交批次 | ✅ 拒绝暂存目录、拒绝符号链接外逃、改名失败时新批次不可见且旧批次不变 |
| 回归 | ✅ RMB FX 组 96 passed（75+9+12）· 原基线 115 passed |
| 3 · 发布元数据回放 | ⏸ **未做**，留作下一轮首条验收（见 §5） |

`f2ebd2d` 的定性维持评审结论：**样例直读通过、Parquet 发布原型通过、Canonical 读契约待补**。

## 1. 门禁 1：清单必须约束实际 schema

新增白名单 `SCHEMAS`：`object_name → schema_version → {列名: SQL 类型}`，覆盖 `macro.observation` / `safe.crossborder_monthly` / `safe.fx_conversion_monthly` / `fx.price_month_end` 各 `v1`。

**发布端**（写盘前就拦，不产生任何文件）

| 情形 | 错误码 |
|---|---|
| 对象不在白名单 | `UNSUPPORTED_OBJECT` |
| 对象在，但 schema_version 未登记 | `UNKNOWN_SCHEMA_VERSION` |
| 行的实际列名/类型 ≠ 声明契约 | `SCHEMA_MISMATCH` |

**读取端**（按顺序，前一关不过就不读文件）

| 情形 | 错误码 |
|---|---|
| 清单 object_name 不在白名单 | `UNSUPPORTED_OBJECT` |
| schema_version 未登记 | `UNKNOWN_SCHEMA_VERSION` |
| 数据文件列名与契约不一致 | `SCHEMA_COLUMN_MISMATCH` |
| 列名一致但类型不一致 | `SCHEMA_TYPE_MISMATCH` |
| `read_macro_observations()` 拿到非宏观批次 | `OBJECT_MISMATCH` |

列级核对用 `DESCRIBE SELECT * FROM read_parquet(...)` 取实际 `column_name/column_type`，与白名单逐项比对（类型统一大写，`VARCHAR/DATE/DOUBLE/TIMESTAMP/BIGINT/BOOLEAN`）。

## 2. 门禁 2：只让下游读到已提交批次

- 正式入口拒绝任何路径段以 `.staging-` 开头的目录 → `BATCH_NOT_COMMITTED`（先于读清单）。
- 数据文件位置按 **`Path.resolve()` 之后的真实路径** 核对：解析后父目录必须等于批次目录，否则 `MANIFEST_INVALID`。因此 `rows.parquet → /tmp/outside.parquet` 这种符号链接外逃会被拦。
- 提交动作抽成 `_atomic_replace(staging, final_dir)`，故障注入点明确：注入改名失败后，暂存目录被清除，新批次在正式入口不可见，旧批次哈希与行数不变。

## 3. 新增负向测试（12 条，附件补丁内）

| 测试 | 断言 |
|---|---|
| `test_unknown_schema_version_rejected_on_publish` | `UNKNOWN_SCHEMA_VERSION`，且磁盘无 parquet |
| `test_unknown_object_rejected_on_publish` | `UNSUPPORTED_OBJECT` |
| `test_unknown_schema_version_rejected_on_read` | 改清单版本为 `v9` → `UNKNOWN_SCHEMA_VERSION` |
| `test_object_mismatch_rejected_on_read` | 把 SAFE 清单改成 `macro.observation` → `SCHEMA_COLUMN_MISMATCH`（列契约不符） |
| `test_missing_column_rejected_even_if_hash_and_rows_match` | 删掉 `conversion_basis` 并**同步改 sha 与 row_count** → `SCHEMA_COLUMN_MISMATCH` |
| `test_wrong_column_type_rejected_even_if_hash_and_rows_match` | `settlement_mn` 改成 VARCHAR 并同步改 sha → `SCHEMA_TYPE_MISMATCH` |
| `test_read_macro_observations_requires_macro_batch` | SAFE 批次 → `OBJECT_MISMATCH` |
| `test_macro_batch_still_reads_after_contract_gate` | 正向：宏观批次仍能读回契约对象 |
| `test_staging_dir_is_rejected_by_formal_entry` | 手工造 `.staging-deadbeef`（清单+数据齐全）→ `BATCH_NOT_COMMITTED` |
| `test_symlinked_data_file_escaping_batch_dir_is_rejected` | 数据文件换成外逃符号链接 → `MANIFEST_INVALID` |
| `test_rename_failure_keeps_old_batch_and_hides_new_one` | 改名失败：新批次无目录、无暂存残留；旧批次 sha 与行数不变 |
| `test_committed_batch_survives_failed_sibling_batch` | 重复 batch_id 被拒后，已提交批次仍可读 |

关键点：第 5、6 条同时把 `data_sha256` 与 `row_count` 改成与新文件一致——即**哈希与行数都通过**，仍然被列契约拦下。这正是评审指出的缺口。

## 4. 测试命令与结果

```bash
cd ~/work/rmb_fx_clone
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=64m \
  -v "$PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro" \
  -v "$PWD/tests/test_rmb_fx_parquet.py:/app/tests/test_rmb_fx_parquet.py:ro" \
  -v "$PWD/tests/test_rmb_fx_parquet_contract.py:/app/tests/test_rmb_fx_parquet_contract.py:ro" \
  -e PYTHONPATH=/app $IMG python3 -m pytest \
  tests/test_rmb_fx_parquet.py tests/test_rmb_fx_parquet_contract.py -q -p no:cacheprovider
```

```
21 passed in 1.52s          （原 9 + 新 12）
```

分组回归：

```
RMB FX 全组（9 个文件）   96 passed in 1.69s      （75 + 9 + 12）
原 115 条基线            115 passed in 2.90s
```

## 5. 第三项：发布元数据随清单回放（留到下一轮）

现状：CPI 观测来自 Parquet，`Release` 仍由测试 JSON 注入。已证明"观测往返后选版正确"，但**没证明一次回放只靠已发布批次就能还原 `available_at` 与关联关系**。

下一轮的首条验收（按评审口径）：

1. 发布元数据纳入清单引用：批次清单里记录所引用的 `release_id` 及其 `available_at` 来源（或发布一个 `release` 批次并在清单中引用其批次 ID + sha）。
2. 从落盘输入还原观测与 release：只读已发布批次，不读测试 JSON。
3. 缺引用时报错（如 `RELEASE_REF_MISSING`），不静默假设可用时点。
4. 重跑发布时间边界、修订与撤回三类用例。
5. 选版用 `release.available_at`，**不得用批次的 `published_at` 代替源数据可用时点**。

## 6. 本轮边界

```
镜像        未重建、未加标签；新代码只读挂载进冻结镜像跑测试
生产       目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
写入位置   仅 pytest tmp_path（/tmp 下）
未做       DuckDB 视图、reports.py、多批次共存与按 as_of 选批次、发布元数据回放
D6/D7      healthcheck 与挂载权限继续单列为部署前待验收
```

## 7. 一句提醒

`test_rename_failure_*` 是**注入式故障模拟**，只验证"清理 + 可见性"，不代表断电或掉电后的恢复能力，报障口径不要写成"已验证断电恢复"。
