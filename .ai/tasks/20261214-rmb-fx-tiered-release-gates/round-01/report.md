# Round-01 执行报告：`report.snapshot` 分级发布门禁 + D1 遗留加固（Task D2）

- **任务 ID**：`20261214-rmb-fx-tiered-release-gates`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-tiered-release-gates`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`11505ea772a140401a9ba65b497df1443cf74ea9`
- **输入 plan commit SHA**：`4768ebbde6a9afc830b6b19c91e635c3757e0c25`
- **实现 commit SHA（`impl_sha`）**：`6a0ad436b424c7a3397922ccf7181dca309a42cf`
- **本地回归 `local_sha`**：`6a0ad436b424c7a3397922ccf7181dca309a42cf`（工作区 0 项未提交）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49218870501`，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-tiered-release-gates`，起点 `4768ebb`（plan），父 `69e1054` / `11505ea` |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测 | `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/fx_monthly.py      |   2 +-
src/domains/rmb_fx/report_snapshot.py | 836 ++++++++++++++++++++++++----
tests/test_rmb_fx_fx_monthly.py       |  35 ++
tests/test_rmb_fx_report_snapshot.py  | 760 +++++++++++++++++++++++-
4 files changed, 1519 insertions(+), 114 deletions(-)
```

`git diff --name-only 11505ea..HEAD` 仅命中允许的 4 个代码/测试文件与 `.ai/` 交接文档。`contracts.py`、`gates.py`、`parquet_batch.py`、`view.py`、`monthly.py`、`safe_view.py`、`yield_spread.py`、`requirements.txt`、`ci.yml` 零修改。

## 3. 口径落地（对照 plan 第 3~4 节）

**D2-1 `report_kind` 白名单**：`KIND_FLASH/KIND_OFFICIAL/KIND_CORRECTION_NOTICE` + `ALLOWED_REPORT_KINDS`；`build_report_snapshot` 与 `write_report_snapshot` 抛 `REPORT_KIND_INVALID`，`_parse_pointer` 抛 `POINTER_INVALID`。旧自由字符串 `"rmb_fx_monthly"` 已同步退出全部调用点。

**D2-2 `advisories`**：`snapshot.json` 新增顶层列表，`_sort_blockers` 同一四元组键序保证确定性；`blockers` 只放导致 `snapshot_status="blocked"` 的条目。`pointer.json` 仍为 14 键、不含 `advisories`。

**D2-3 `build_correction_notice`**：签名与 plan 完全一致；前置校验顺序 = `as_of` 时区 → `as_of<=generated_at` → 版本/规则 → `reason_code` 白名单 → `reason_detail` 非空 → `affected_sections` 去重升序 → 目标 SHA 格式 → 目标 6 阶段离线校验 → 目标 kind/状态 → SHA 匹配 → `as_of` 不早于目标截面。复用 `write_report_snapshot`/`load_report_snapshot`，不新开写入路径。

**D2-4 逐码归属**：`classify_domain_issue` 严格按 plan 表实现——必选域一律 `blocker`；`yield_spread` 仅 `YIELD_STORE_OMITTED/CALENDAR_UNCOVERED/OBSERVATION_MISSING/BASE_OBSERVATION_MISSING/OBSERVATION_WITHDRAWN/OBSERVATION_SUPPRESSED` 与 `macro` 仅 `MACRO_OBSERVATION_{MISSING,WITHDRAWN,SUPPRESSED}` 进 `advisories`，**其余一切（含 `YIELD_SPREAD_AMBIGUOUS`、`AVAILABLE_AT_AMBIGUOUS`、`OBSERVATION_INVALID`、`MACRO_OBSERVATION_INVALID`、未知码）恒进 `blockers`**。

**D3 预留槽位**：`summary["macro"][sid]` 增 `state`、`display_status=None`、`prior_reference=None`；用例 D2-08 对全部 4 个序列显式断言两槽位为 `None`。

**实现期追加的纵深防御（超出 plan 字面、不放宽任何门禁）**：`_finite_or_none()` 把任何非有限浮点降为 `None`，宏观 `items[sid]["value"]` 与利差 `monthly_spread/spread_change` 结果逐字段清洗。原因：非有限值进入载荷会触发 `canonical_json_bytes` 的 `SNAPSHOT_NON_FINITE`，使"应当 blocked 并带 blocker 明细"退化为直接抛错，遮蔽真实阻断原因。

## 4. 测试同步（plan 第 3 节 D2-1 清单，逐条落实）

| 位置 | 改动 | 是否放宽门禁 |
|---|---|---|
| `safe_fixture()` | 增补代客结售汇 9/10 月批次（1200000/1250000、1450000/1150000） | 否，收紧 |
| `build()` | 默认 `report_kind` 改为 `official` | 否，走最严门禁 |
| `RS-04` 歧义子组 | 补代客结售汇正常批次，隔离 `SAFE_AVAILABLE_AT_AMBIGUOUS` | 否 |
| `RS-05` | 按分级口径重写：利差缺数/断档与宏观 missing/withdrawn/suppressed → `ready` + `advisories`；宏观 `AVAILABLE_AT_AMBIGUOUS` 与 `strict=True` 保持 `blocked` | 否，阻断面零删减 |
| `RS-07` | 两处路径段 `rmb_fx_monthly` → `official` | 否 |
| `D1-03` | 补 `rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp is None` | 否 |
| `D1-10` | 追加 `7.00 → 7.00` 平盘子组（`-0.0` 归零 + 落盘回放） | 否 |

其余 242 条测试零改动。

## 5. 负向对照（未修源码，仅追加新用例）

```
$ pytest -q tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d2_
FFFFFFFFFFFFFF                                                           [100%]
14 failed, 48 deselected in 28.56s
EXIT=1
```

14 条新增用例逐条在实现前失败（缺导出 / 参数仍必填 / 缺数仍阻断 / 无更正通告入口 / 无批次复验入口 / CFETS 非有限值污染 diff），与 plan 第 7 节预期一致。

## 6. 三组隔离回归（`local_sha = 6a0ad436b424c7a3397922ccf7181dca309a42cf`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `test_rmb_fx_fx_monthly.py` | **34 passed**（33+1） | 29.26s | 0 |
| ① | `test_rmb_fx_report_snapshot.py` | **28 passed**（15+13） | 152.87s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **246 passed**（232+14） | 241.39s | 0 |
| ③ | `tests/` | **271 passed**（257+14） | 243.22s | 0 |

全部 `0 failed / 0 skipped / 0 errors`，与 plan 第 6 节 `34 / 28 / 246 / 271` 逐项一致。

## 7. 云端 GitHub Actions（双绿门槛云端侧）

PR #12（head `a1e018d6`）创建后云端自动运行：

```
run 49218870501   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
246 passed   （Run rmb_fx tests，173.06s）
271 passed   （Run full test suite，168.86s）
```

说明：工作流只跑 rmb_fx 与仓库全量两组；定向 34 / 28 只在本地执行（第 6 节）。本段补记后 head 变更会触发新的 run，评审以 PR 最新 `head` 为准。

## 8. 用例覆盖（D2-01 ~ D2-14）

| 编号 | 覆盖点 | 结果 |
|---|---|---|
| D2-01 | CFETS 官方环比 `NaN`/`+Inf`/`-Inf` 注入后 `mom_status=ok`、`self_mom_pct` 仍精确、`mom_reconciliation_diff_pp is None` | PASS |
| D2-02 | `ALLOWED_REPORT_KINDS`/`RELEASE_GATE_TABLE_V1` 内容与冻结性（赋值抛 `TypeError`）；6 种非法 kind + `correction_notice` 误入 `build` 均 `REPORT_KIND_INVALID`；篡改 pointer 的 kind → `POINTER_INVALID` | PASS |
| D2-03 | 无 safe/yield/macro 的 `flash`：`ready`、三域 `skipped`、`summary` 对应 `None`、`inputs` 无 SAFE；落盘 `flash/2026-10/v1` 与同月 `official/2026-10/v1` 独立；删源后离线回放载荷全等 | PASS |
| D2-04 | 缺 9 月 CFETS 的 `flash` → `blocked` + `BASE_OBSERVATION_MISSING`，`strict=True` 抛 `SNAPSHOT_BLOCKED`；合格 FX + 撤回 SAFE + 缺报价利差 → 仍 `ready`，`inputs` 仅 FX 两数据集 | PASS |
| D2-05 | `DEFAULT_SAFE_SPECS` 三条且首条为 `CONVERSION/customer/CNY`；`official` 缺 `safe_store` → `SPEC_INVALID`；两元组 `safe_specs` 在 `strict=False/True` 均抛 `SAFE_CUSTOMER_CONVERSION_REQUIRED` | PASS |
| D2-06 | 只有全口径结售汇数据 + 默认三规格 → `blocked`、`summary is None`、`("safe","fx_conversion_customer_cny","SAFE_OBSERVATION_MISSING")`；`strict=True` 与默认 `write` 均抛 `SNAPSHOT_BLOCKED` | PASS |
| D2-07 | 利差 `OBSERVATION_MISSING` / `CALENDAR_UNCOVERED` / `YIELD_STORE_OMITTED` 三组：均 `ready`、`blockers==()`、`strict=True` 不抛、`spread_bp/spread_pct is None`、`sections.yield_spread.status` 为 `advisory/advisory/omitted`、detail 无绝对路径；落盘回放全等 | PASS |
| D2-08 | 宏观 `pending_release`/`withdrawn`/`suppressed` + 一个正常序列：`ready`、`sections.macro.status=="advisory"`、正常值 0.40、其余三序列 `value is None`（未借用 9 月 49.5）、4 序列 `display_status/prior_reference` 均 `None`、detail 含 `pending_release` 且升序 | PASS |
| D2-09 | `YIELD_SPREAD_AMBIGUOUS` 与 `AVAILABLE_AT_AMBIGUOUS` 均 `blocked` 且只进 `blockers`，`strict=True` 抛 `SNAPSHOT_BLOCKED`；不同 `generated_at` 两次总装 `payload_bytes`/`manifest_sha256` 逐字节相等，`advisories` 四元组升序，`pointer.json` 14 键 | PASS |
| D2-10 | 更正通告 v1/v2 独立目录；`affected_sections` 乱序重复输入归一为 `["safe","summary"]`；`reason_detail` 去首尾空白；`summary == correction`；原快照与 pointer 字节及 SHA-256 零修改；`load` 自动定位与显式 `target_snapshot_dir` 两种回放一致；同版本复写抛 `SNAPSHOT_ALREADY_EXISTS` | PASS |
| D2-11 | 前置拒收逐项：不存在目标 `POINTER_MISSING`、错误 SHA `CORRECTION_TARGET_MISMATCH`、目标为 blocked / correction_notice `CORRECTION_TARGET_INVALID`、非法 `reason_code`/空 detail/空或非法 sections/裸字符串 `CORRECTION_INVALID`、`report_version=0` `REPORT_VERSION_INVALID`、空 `rules_version` `RULES_VERSION_INVALID`、`as_of` 早于目标 `CORRECTION_INVALID`；篡改原快照 1 字节后回放拒读（`SNAPSHOT_HASH_MISMATCH`/`CORRECTION_TARGET_MISMATCH`） | PASS |
| D2-12 | `LoadedSnapshot`/`BuiltSnapshot`/`ReportSnapshot` × `Sequence`/`Mapping` 六组正向通过且与 `snapshot.inputs` 逐条匹配；缺批次 `INPUT_BATCH_MISSING`、改 `manifest.json` `INPUT_BATCH_HASH_MISMATCH`、改 `rows.parquet` `INPUT_BATCH_INVALID`、`.staging-*` `INPUT_BATCH_INVALID`、裸 `dict` `SNAPSHOT_INVALID`、单路径 `INPUT_BATCH_INVALID` | PASS |
| D2-13 | `flash`/`official` 顶层精确 16 键（含 `advisories`）、`correction_notice` 精确 15 键（14 公共 + `correction`）；24 个新增公开名全部在 `__all__` 且可访问 | PASS |
| D2-14 | 利差基期缺报价 → `ready`、`spread_bp≈15.0`、`spread_change_bp is None`、advisory `BASE_OBSERVATION_MISSING`；当期 `withdrawn`/`suppressed` → `ready` + 对应 advisory；`NaN` → `blocked` + `OBSERVATION_INVALID` 只进 blockers；宏观 `NaN` → `blocked` + `MACRO_OBSERVATION_INVALID` 只进 blockers | PASS |

## 9. 验收标准对照（严格沿用 plan 原始编号）

| 编号 | 验收项 | 结论 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围、固定门禁白名单与既有覆盖保真 | PASS | 第 2 节 diffstat；第 3 节白名单；第 4 节同步清单（无放宽、无删减）；其余 242 条零改动（271−14−15 快照项） |
| AC-2 | 负向对照有效 | PASS | 第 5 节 `14 failed` / `EXIT=1` |
| AC-3 | `flash` 独立冻结、落盘与离线回放 | PASS | D2-03 / D2-04 / D2-13 |
| AC-4 | `DEFAULT_SAFE_SPECS` 三元组与 `official` 代客结售汇硬门禁 | PASS | D2-05 / D2-06 |
| AC-5 | `official` 利差与宏观缺口走 `advisories` + D3 槽位 | PASS | D2-07 / D2-08 / D2-09 / D2-14 |
| AC-6 | 版本冲突与硬必选域严格 Fail-Closed | PASS | D2-09 / D2-14（含 FX/SAFE 阻断由 RS-03/RS-04 覆盖） |
| AC-7 | `correction_notice` 不可变落盘、回放与原快照零修改 | PASS | D2-10 / D2-11 |
| AC-8 | `verify_snapshot_inputs()` 上游批次复验 | PASS | D2-12 |
| AC-9 | D1 两项小加固 + 平盘 `-0.0` | PASS | D2-01（fx 测试）、D1-03 断言补强、D1-10 平盘子组 |
| AC-10 | 本地三组全绿与双绿门槛 | 本地 PASS（34 / 28 / 246 / 271）；云端见第 7 节 | 第 6 节 |
| AC-11 | 报告编号与脱敏规范 | PASS | 本节严格 AC-1~AC-11；`hermes <hermes@local>`；私网 IP/私有路径/邮箱/凭据扫描为空 |

## 10. 未运行项与阻塞项

- 未运行：D3~D5（政策利率 E 频两段选版、1–2 月合并期取值等，仅预留槽位）、渲染器、真实数据接入、生产镜像。
- 未合并 PR、未开 round-02。
- 阻塞项：无。
- 说明：`_finite_or_none` 清洗属实现期纵深防御，未改任何门禁口径；若评审认为应把非有限值作为显式阻断码（而非降 None），请在下轮明确。

---

## 11. round-01 评审 REVISE 处置（复审轮前置修复）

首轮评审 `Decision: REVISE`，提出 1 项必须修复 + 1 项建议改进。两项均已修复，修复提交 `180d39c575b150588619ece807265bc2c2683b0f`。

### 11.1 MF-1（必须修复）：`flash` 因 `macro_series` 非空被误阻断

- **现象**：`build_report_snapshot(report_kind="flash", ..., macro_series=("cn_cpi_yoy",))` 抛 `ViewError("SPEC_INVALID")`；`macro_series=("",)` 同样抛错。
- **根因**：`_validate_specs()` 只接收了 `validate_safe`，未接收 `validate_macro`，而 `if not need_macro: macro_list = ()` 写在 `_validate_specs` 之后——校验先于裁剪执行。
- **修复**：`_validate_specs` 增加 `validate_macro: bool = True`（为 `False` 时清空 `macro_series` 并跳过「非空必须提供 store」校验，与 `validate_safe` 对称）；`build_report_snapshot` 传 `validate_macro=need_macro`。
- **回归用例**：`test_d2_flash_ignores_macro_series_and_macro_store`，三种组合（`("cn_cpi_yoy",)` / `("",)` / `("cn_pmi","cn_cpi_yoy")+macro_store=None`）均断言 `ready`、`blockers==()`、`macro.status=="skipped"`、`input_batches` 仅含 FX 两数据集。

### 11.2 建议项：`_collect_yield` 在 `ok` 路径静默清洗非有限浮点

- **现象（评审探针 5h(3) 实证）**：若上游异常返回 `spread_status="ok"` 且 `spread_bp=nan`，旧实现只把 `nan` 置 `None`，快照仍 `ready`、`blockers==()`、`advisories==()`——静默抹空绕过 `SNAPSHOT_NON_FINITE` 最后防线。
- **修复**：保留清洗（保证载荷可确定性序列化），但检测到非有限浮点时若 `spread_status`/`change_status` 均为 `ok`，显式追加 `("yield_spread", "cn_us_10y", "OBSERVATION_INVALID")` 到 `blockers`，使快照 Fail-Closed 且原因可见。
- **回归用例**：`test_d2_official_blocks_when_yield_ok_payload_contains_non_finite`（monkeypatch 注入 `ok + NaN/Inf`），断言 `blocked`、`summary is None`、码只在 `blockers`、载荷中三数值均为 `None` 且仍可序列化。
- **宏观侧**：`_collect_macro` 的 `_finite_or_none` 保留不动（评审独立裁定为「必要且正确的纵深防御」）；非有限用例由单值 `NaN` 扩展为 `nan / inf / -inf` 三值。

### 11.3 修复后计数（`local_sha = 180d39c575b150588619ece807265bc2c2683b0f`）

| 范围 | 首轮 | 修复后 | 期望来源 |
|---|---|---|---|
| `test_rmb_fx_fx_monthly.py` | 34 | **34 passed** | plan 表 33+1 |
| `test_rmb_fx_report_snapshot.py` | 28 | **30 passed** | plan 表 15+13，本轮 +2 条评审回归 |
| `tests/test_rmb_fx_*.py` | 246 | **248 passed** | 232+16 |
| `tests/` | 271 | **273 passed** | 257+16 |

全部 `exit=0`、`0 failed / 0 skipped / 0 errors`。与 plan AC-10 的 `34 / 28 / 246 / 271` 差 2 条，差额即 11.1、11.2 两处评审回归用例。

**负向对照（修复后重跑）**：副本内把 `report_snapshot.py` 与 `fx_monthly.py` 回退到 `11505ea`（D2 之前），`-k test_d2_` 得 **`16 failed`、`NEGCTL_EXIT=1`**（原 14 条 + 本轮新增 2 条）。

### 11.4 AC 复核增量

- AC-3（`flash` 隔离性）：原 PASS 判定依据不足（未覆盖传入 `macro_series` 的场景），现由 11.1 用例补齐，判定维持 PASS 且证据加强。
- AC-6 / AC-5（Fail-Closed 边界）：由 11.2 用例补上「ok 状态却含非有限值」这一旁路，判定维持 PASS 且证据加强。
- 其余 AC 无变化。
