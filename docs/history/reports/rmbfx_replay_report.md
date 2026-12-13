# 清单结构校验 + core.release 批次引用 + 纯落盘回放

**日期**：2026-12-10
**提交**：`5d61dea`（父 `91c1d8a`）· 4 files, **+1121 / −76**
**分支**：`feat/rmb-fx-parquet-batches`
**被测镜像**：`sha256:fd3ee7f2…bd2f`（未重建，新代码只读挂载）
**范围**：只做本轮锁定的三项。未接 DuckDB 月报视图、未动 reports.py / 生产镜像 / D6 / D7。

---

## 0. 结论

| 边界 | 结果 |
|---|---|
| 清单本身不合法 | ✅ 损坏 JSON / 非对象 / 字段缺失 / 类型错（含 bool 冒充 int）/ SHA 形状错 / 时间无偏移 → 统一 `BatchReadError`，message 带批次路径 |
| 回放只依赖已发布产物 | ✅ `core.release` 版本化批次 + 观测清单引用其批次 ID 与清单哈希；缺引用 / 哈希不匹配 / 同 id 冲突分别拒绝 |
| 时间字段语义 | ✅ 时刻按 ISO-8601 带偏移量文本往返（`2026-11-17T00:00:00+08:00` 原样读回），无偏移记录报 `TIMESTAMP_NO_OFFSET` |
| 判别性验收 | ✅ 批次 `published_at=11-18 09:20` ≠ 源数据 `available_at=11-17 00:00`：11-16 18:00 不可见、11-17 00:00 起可见 |
| 回归 | ✅ Parquet 三组 35 passed · RMB FX 全组 110 passed · 原基线 115 passed |

## 1. 清单结构校验（门禁 A）

先结构、后语义，全部走 `BatchReadError`，`message` 一律以批次路径开头：

| 情形 | 错误码 |
|---|---|
| 清单文件不存在 / 暂存目录 | `MANIFEST_MISSING` / `BATCH_NOT_COMMITTED` |
| JSON 解析失败、读取失败 | `MANIFEST_INVALID` |
| 顶层不是对象（如数组） | `MANIFEST_INVALID`（提示实际类型） |
| 必填字段缺失 | `MANIFEST_INVALID`（点名缺哪个字段） |
| 字段类型不符（`row_count="2"`、`true` 冒充 1） | `MANIFEST_INVALID` |
| `data_sha256` 不是 64 位小写十六进制 | `MANIFEST_INVALID` |
| `row_count` 为负 | `MANIFEST_INVALID` |
| `published_at` 不是 ISO 时间 / 缺偏移 | `MANIFEST_TIMESTAMP_INVALID` |
| `release_batches` 条目结构非法 | `MANIFEST_INVALID` |

必填集合：`batch_id / dataset / object_name / schema_version / format / row_count / data_file / data_sha256 / published_at`。
注意 `int` 校验显式排除 `bool`——Python 里 `True == 1`，不排除就会让 `row_count=true` 混过去。

## 2. core.release 批次与引用（门禁 B）

- 新增 `SCHEMAS["core.release"]["v1"]`，12 列；行级门禁直接复用 `gates.check_release`（`verified_timestamp` 必须 `available_at == published_at` 等既有规则），批次内 `release_id` 唯一。
- 观测批次清单新增字段：

```json
"release_batches": [
  {"dataset": "core.release", "batch_id": "release-20261210",
   "manifest_sha256": "47b78e5c7573e1a21dbc67fa0fdc820db38f5eace642691199d13a1227114d24"}
]
```

- 引用按 **同一发布根** 解析：`<root>/<dataset>/<batch_id>`，`root` 由观测批次的清单位置反推。跨根引用视为缺失（测试里第一版就是因为 release 批次发布在另一个根下而被 `RELEASE_REF_MISSING` 拦下，改成同一发布根才通过）。
- 拒绝规则：无引用或引用目录缺失 → `RELEASE_REF_MISSING`；清单文件哈希与记录不符 → `RELEASE_REF_MISMATCH`；同一 `release_id` 在两份引用批次里内容签名不同 → `RELEASE_CONFLICT`；观测引用了未随批次发布的 `release_id` → `RELEASE_REF_MISSING`。

### 2.1 时间字段为什么不用 TIMESTAMPTZ

实测：本镜像里 `TIMESTAMPTZ` 列读回时 duckdb 需要 `pytz`，镜像未安装（`ModuleNotFoundError: No module named 'pytz'`），而本轮不允许改依赖。
因此时刻字段（`available_at / fetched_at / published_at / first_seen_at`）按 **ISO-8601 带偏移量文本** 存储，写出时由 `_cell()` 显式 `isoformat()`，读回时 `fromisoformat()` 并要求 `tzinfo` 存在。
效果：`available_at` 原样往返为 `2026-11-17T00:00:00+08:00`，偏移量保留；`published_at` 为 `None` 时仍为 `None`（仅日期证据不会伪造时刻）。
裸 `TIMESTAMP` 会把可用时点退化成本地时间，这条路径被显式排除。

## 3. 纯落盘回放与判别性验收

`load_replay(batch_dir)` → `(observations, releases)`，只读已发布批次：

```
观测批次清单 → release_batches[] → 校验清单哈希 → 读 release 批次 → 还原 Release
select_as_of(observations, releases, as_of)   # 用 release.available_at，不用批次 published_at
```

**判别性用例**（`test_date_only_evidence_uses_available_at_not_batch_published_at`）：

```
素材：rel_safe_202610  仅日期证据 published_date=2026-11-16，available_at=2026-11-17T00:00+08:00
      观测批次      published_at=2026-11-18T09:20+08:00（故意晚于源数据可用时点）

as_of 2026-11-16T18:00+08:00 → 可见版本 0    （次日零点前不可见）
as_of 2026-11-17T00:00+08:00 → 可见版本 1    （次日零点起可见）
as_of 2026-11-17T12:00+08:00 → 可见版本 1    （若误用批次 published_at 会变成 0）
```

修订 / 撤回（同一批次内三个 observation，全部引用同一个 release 批次，批次 `published_at=2027-02-01`）：

```
2026-11-10 → 2.3（rel_cpi_v1, available 2026-11-09T09:30+08:00）
2026-12-10 → 2.4（rel_cpi_v2_revised, available 2026-12-09T10:00+08:00）
2027-01-20 → withdrawn，value=None（撤回不复活旧值）
```

## 4. 测试命令与结果

```bash
cd ~/work/rmb_fx_clone
IMG=local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210
M="-v $PWD/src/domains/rmb_fx:/app/src/domains/rmb_fx:ro"
for t in test_rmb_fx_parquet.py test_rmb_fx_parquet_contract.py test_rmb_fx_parquet_replay.py; do
  M="$M -v $PWD/tests/$t:/app/tests/$t:ro"; done
docker run --rm --network none --read-only --tmpfs /tmp:rw,size=128m $M -e PYTHONPATH=/app \
  $IMG python3 -m pytest tests/test_rmb_fx_parquet.py tests/test_rmb_fx_parquet_contract.py \
  tests/test_rmb_fx_parquet_replay.py -q -p no:cacheprovider
```

```
Parquet 三组：        35 passed in 2.81s     （9 + 12 + 14）
RMB FX 全组（10 文件）：110 passed in 3.10s
原 115 条基线：       115 passed in 2.91s
```

新增 14 条（`tests/test_rmb_fx_parquet_replay.py`）：清单结构 7 条（损坏 JSON、非对象、缺字段、类型错、bool 冒充 int、SHA 形状、无偏移时间）+ 引用与回放 6 条（偏移往返、无测试 JSON 回放、缺引用、引用哈希不符、同 id 冲突、数据内无偏移时刻）+ 判别性 1 条。

### 4.1 一处被测契约变更（如实记录）

结构校验提前到 format 检查之前，因此 `publish.py` 的 JSONL 清单（没有 `format` 字段）现在先报 `MANIFEST_INVALID`，不再是 `MANIFEST_FORMAT_MISMATCH`。原测试断言已放宽为“两者之一”，并保留“不回退读 JSONL”的断言。行为上仍然是拒读，没有放宽。

## 5. 样例产物（附件）

`sample_release_manifest.json`：

```json
{"batch_id":"release-20261210","dataset":"core.release","object_name":"core.release",
 "schema_version":"v1","format":"parquet","row_count":2,
 "data_sha256":"7ae5158c9a7d2449d52eb2f6acf4c925001c57764790909e6d57d0182134519b",
 "published_at":"2026-12-10T09:00:00+08:00","release_batches":[],"business_keys":["'rel_cpi_v1'","'rel_cpi_v2_revised'"]}
```

`sample_observation_manifest.json`：

```json
{"batch_id":"obs-20261210","dataset":"macro.observation","object_name":"macro.observation",
 "schema_version":"v1","format":"parquet","row_count":2,
 "data_sha256":"39544bb3c6b8fbd70a3030fa0abbc515f97923b51dab3c6b065e11fbc47ff866",
 "published_at":"2026-12-10T09:05:00+08:00",
 "release_batches":[{"dataset":"core.release","batch_id":"release-20261210",
                     "manifest_sha256":"47b78e5c7573e1a21dbc67fa0fdc820db38f5eace642691199d13a1227114d24"}]}
```

实跑回放（同一批产物，不读任何测试 JSON）：

```
as_of 2026-11-10 → 2.3  rel_cpi_v1         available_at 2026-11-09T09:30:00+08:00
as_of 2026-12-10 → 2.4  rel_cpi_v2_revised available_at 2026-12-09T10:00:00+08:00
```

## 6. 边界

```
镜像      未重建、未加标签；代码只读挂载进冻结镜像
生产      目录/数据/容器未动（HEAD 62140fa、canonical mtime 2026-08-14、duckdb 2026-12-10 09:15、RestartCount=0）
写入      仅 pytest tmp_path 与宿主临时目录 ~/candidate/.../replay_sample
未做      DuckDB 月报视图、reports.py、生产镜像重建、D6 健康检查、D7 挂载权限
```

## 7. 下一阶段

按评审锁定：先接 DuckDB 月报视图（只读已发布批次，不碰文件系统直读），再谈 reports.py 与部署。多批次共存与"按 as_of 选批次"仍不在本轮范围——本轮只做到"观测批次引用 release 批次"这一层。
