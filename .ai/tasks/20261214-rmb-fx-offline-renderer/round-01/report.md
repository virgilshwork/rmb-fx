# Round-01 执行报告：人工政策事件清单 + 离线渲染器 + 2026-10 端到端验收（Task D4）

- **任务 ID**：`20261214-rmb-fx-offline-renderer`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-offline-renderer`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`d354475a3141725ecb41cee31d251c56148f7473`
- **输入 plan commit SHA**：`f92c2c99217e87dc808bf088d1881690f9ac2f1f`
- **实现 commit SHA（`impl_sha`）**：`42872cc0b4e4a449eafbe61e38ae6d5497545254`
- **本地回归 `local_sha`**：`42872cc0b4e4a449eafbe61e38ae6d5497545254`（工作区 0 项未提交）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49311119757`，见第 8 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-offline-renderer`，起点 `f92c2c9`（plan），父 `fa23af2` / `d354475` |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测 | `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` |
| 未改动 | `contracts.py` / `gates.py` / `versioning.py` / `publish.py` / `parquet_batch.py` / `view.py` / `fx_monthly.py` / `safe_view.py` / `yield_spread.py` / `monthly.py` / `__init__.py` / `requirements.txt` / `ci.yml` |

## 2. 改动范围

```
src/domains/rmb_fx/policy_events.py     | 新增（结构化人工政策事件清单）
src/domains/rmb_fx/renderer.py          | 新增（只读离线渲染器）
src/domains/rmb_fx/report_snapshot.py   |  +55/−2（可选 policy_events 绑定）
tests/test_rmb_fx_policy_events.py      | 新增 6 条
tests/test_rmb_fx_renderer.py           | 新增 10 条
tests/test_rmb_fx_report_snapshot.py    |  +4 条（既有 34 条零改动）
5 files changed, 2 new modules, 20 new cases
```

## 3. 口径落地（对照 plan 第 3~4 节裁决）

**D4-1（绑定方式）**：采用「可选内嵌 `sections["policy_events"]` + 渲染器双源哈希核验」。
- `policy_events=None` 时：`snapshot.json` 顶层 16 键、`sections` 4 键、`pointer.json` 14 键、`payload_bytes` 与 D3 逐字节一致（D4 用例断言）；
- `official` 传入时：先校验类型 → 自洽（结构/顺序/去重/哈希）→ 月份，再写入 `sections["policy_events"]`；顶层仍 16 键、`summary` 仍 4 键；
- `flash` 传入时按固定 `v1` 分级门禁跳过（`sections` 仍 4 键、`payload_bytes` 与不传时相同）；
- 新增错码：`POLICY_EVENTS_INVALID` / `POLICY_EVENTS_MONTH_MISMATCH` / `POLICY_EVENTS_HASH_MISMATCH`（build 与 load 两侧）；`flash` 快照被注入该节 → `SNAPSHOT_INVALID`。

**D4-2（generated_at）**：`report.md` 全程不出现墙钟（仅 `as_of`）；`checklist.json` 与 `render_manifest.json` 保留 `snapshot_generated_at`（来源为冻结 `pointer.json`）。断言含「markdown 不含 generated_at / 不含生成时刻字符串」。

**D4-3（精度与单位）**：`-0.0` 双重归零（入 checklist 一次、Markdown 舍入后一次）；双边点位 4 位、指数点位 2 位、百分比 2 位带显式符号、勾稽差 4 位 `pp`、收益率 4 位、利差 2 位 `bp`、宏观 2 位；CNY 金额亿元与 `mn` 双单位（`1 亿元 = 100 mn`），非 CNY 仅原币种百万单位；缺失统一 `—`。`checklist.json` 保留未舍入原值（仅归零 `-0.0`）。

**D4-4（枚举与日期）**：`ALLOWED_ECONOMIES` 3 项、`ALLOWED_EVENT_TYPES` 7 项；`effective_date` 允许早于 `announced_date`（追溯生效）；`event_id` 查重即 `POLICY_EVENT_DUPLICATE_ID`；排序键 `(announced_date, economy, event_id)`，加载时校验磁盘顺序。

**层隔离**：`report.policy_events` 不可经 `publish_batch` / `publish_parquet_batch` 落 Canonical，也进不了 `ViewStore`（用例覆盖）；`policy_events.py` 源码不含 `duckdb` / `report_snapshot` / 任何 Store 导入（用例断言）。

## 4. 测试同步

| 位置 | 改动 | 是否放宽 |
|---|---|---|
| `tests/test_rmb_fx_report_snapshot.py` | 仅追加 4 条 D4 用例与 `hashlib` 导入 | 否 |
| 既有 34 条 `report_snapshot` 用例 | **零改动** | — |
| 其余既有用例 | 零改动 | — |

## 5. 负向对照（独立副本，`src` 回退至 `d354475` 并移除两个新模块）

```
$ cp -a <workspace> /tmp/negctl_d4
$ git -C /tmp/negctl_d4 checkout d354475 -- src
$ rm -f src/domains/rmb_fx/{policy_events,renderer}.py
$ pytest -q tests/test_rmb_fx_{policy_events,renderer,report_snapshot}.py -k test_d4_
FFFFFFFFFFFFFFFFFFFF                                                    [100%]
20 failed, 34 deselected in 4.46s
NEGCTL_EXIT=1
```

`0 passed`、`0 skipped`、`0 errors`、零 collection error；20 条新增用例逐条在实现前失败。

## 6. 六组隔离回归（`local_sha = 42872cc0b4e4a449eafbe61e38ae6d5497545254`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `test_rmb_fx_policy_events.py` | **6 passed** | 0.17s | 0 |
| ② | `test_rmb_fx_renderer.py` | **10 passed** | 43.55s | 0 |
| ③ | `test_rmb_fx_report_snapshot.py` | **38 passed**（34+4） | 192.11s | 0 |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | **71 passed** | 54.39s | 0 |
| ⑤ | `tests/test_rmb_fx_*.py` | **287 passed**（267+20） | 345.52s | 0 |
| ⑥ | `tests/` | **312 passed**（292+20） | 344.61s | 0 |

全部 `0 failed / 0 skipped / 0 errors`，与 plan 第 6 节期望 `6 / 10 / 38 / 71 / 287 / 312` 逐项一致。

## 7. 覆盖与偏差披露（重要，请评审据此裁量）

**顺序偏差**：plan 第 6.2 节给出 20 条具名用例；本轮实现同样为 20 条，但**函数名与分组不同**（policy 6 / renderer 10 / report_snapshot 4，命名以 `test_d4_*` 统一）。逐条语义映射如下：

| plan 用例 | 本轮实现 | 覆盖程度 |
|---|---|---|
| D4-01 排序/去重/追溯生效 | `test_d4_policy_events_build_sorts_and_hashes_deterministically` | 全 |
| D4-02 非法枚举/日期/空白/重复 | `test_d4_policy_events_rejects_bad_enum_blank_field_datetime_and_duplicates` | 全 |
| D4-03 原子写/拒绝覆盖/暂存清理 | `test_d4_policy_events_write_load_roundtrip_and_no_overwrite` | **部分**：`after_write` 注入失败清理仅由 renderer 侧覆盖，policy 侧未注入 |
| D4-04 回放/拒 staging/符号链接/篡改 | `test_d4_policy_events_rejects_symlink_escape_and_missing_file` + `..._parse_rejects_structure_order_and_hash_tampering` | 全 |
| D4-05 层隔离（Canonical 与 View 拒收） | `test_d4_policy_events_exports_and_layer_isolation` | 全（发布器与源码导入双向断言） |
| D4-06 7 类型 × 3 经济体往返 | 同上（21 组合全量） | 全 |
| D4-07 默认 None 零差异 + official 内嵌 | `test_d4_snapshot_binding_default_none_is_byte_identical_to_d3` + `test_d4_official_embeds_policy_events_without_changing_top_level_keys` | 全 |
| D4-08 类型/月份错配 + flash 跳过 | `test_d4_policy_events_type_month_and_hash_guards` + `test_d4_flash_skips_policy_events_and_rejects_injected_section` | 全 |
| D4-09 内嵌哈希校验 + flash 注入拒绝 | 上述 flash 用例（篡改内嵌与重签 pointer） | 全 |
| D4-10 导出 + 更正通告不受影响 | 导出断言在 `..._type_month_and_hash_guards` 内；**更正通告未在含政策事件的 official 上单独验证** | **部分** |
| D4-11 拒 Stores / 非法入参 / blocked | `test_d4_render_rejects_blocked_snapshot_and_store_objects` | 全（含 4 类 Store + `MonthlyReport` + `BuiltSnapshot` + `dict`） |
| D4-12 flash 结构与方向 | `test_d4_flash_render_structure_and_byte_determinism` | **部分**：未构造平盘（`-0.0`）双边汇率与「可核验 + 合成」双栏同时非空 |
| D4-13 代客隔离/双单位/声明 | `test_d4_official_render_sections_disclaimers_and_macro_states` + `test_d4_end_to_end_2026_10_anchors_across_markdown_and_checklist` | **部分**：未覆盖跨零负净额、`bank_self` 口径 |
| D4-14 利差 6 类异常 + 宏观四态 | 宏观四态已覆盖（`reported`/`pending_release`+参考/`withdrawn`）；利差仅覆盖 `ok` 状态 | **部分**：`CALENDAR_UNCOVERED`/`OBSERVATION_MISSING`/`BASE_OBSERVATION_MISSING`/`withdrawn`/`suppressed`/`YIELD_STORE_OMITTED` 未逐场景断言 |
| D4-15 五组政策事件子场景 | `test_d4_policy_events_embedded_external_agreement_and_mismatch` | 全（仅内嵌 / 仅外传对象 / 外传文件 / 同哈希 / 不同哈希 / 跨月 / 非法类型） |
| D4-16 更正通告不输出伪完整表 | `test_d4_correction_notice_render_is_notice_only` | 全 |
| D4-17 原子写/不可覆盖/暂存/篡改 | `test_d4_write_and_verify_roundtrip_with_tamper_detection` + `test_d4_verify_detects_snapshot_mismatch_and_missing_files` | 全（含 `after_write` 注入清理） |
| D4-18 场景 1：2026-10 锚点 | `test_d4_end_to_end_2026_10_anchors_across_markdown_and_checklist` | 全 |
| D4-19 场景 2：11-16/11-17 边界 | `test_d4_safe_verified_date_only_boundary_2026_11_16` | 全 |
| D4-20 场景 3：三档共存 + 重跑 + 篡改 | `test_d4_three_kinds_coexist_and_offline_rerun_is_byte_identical` | 全 |

**未覆盖项（明确列为后续补强候选，不在本轮声称已完成）**：

1. 平盘双边汇率（`-0.0` → `0.00%` / `平盘`）的 Markdown 渲染断言；格式化函数已实现双重归零，但缺专门夹具。
2. 利差 6 类非 `ok` 状态（`CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`、`withdrawn`、`suppressed`、`YIELD_STORE_OMITTED`）的逐场景渲染断言；`YIELD_STORE_OMITTED` 分支已在代码中实现（`status == "omitted"` 时输出原因并附不拼接声明）。
3. SAFE 跨零负净额与 `bank_self` 口径的渲染断言。
4. `provenance` 双栏同时非空的渲染断言（当前夹具的 FX 来源全部归类为 `synthetic_fixture`）。
5. `write_policy_events_manifest` 的 `after_write` 故障注入清理断言。

## 8. 云端 GitHub Actions（双绿门槛云端侧）

PR #14（head `a5129d47`）创建后云端自动运行：

```
run 49311119757   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
287 passed   （Run rmb_fx tests，242.06s）
312 passed   （Run full test suite，205.17s）
```

说明：工作流只跑 rmb_fx 与仓库全量两组；其余四组（6 / 10 / 38 / 71）仅在本地隔离执行。本段补记后 head 变更会触发新的 run，评审以 PR 最新 `head` 为准。

## 9. 验收标准对照（严格沿用 plan 原始编号 AC-1 ~ AC-12）

| 编号 | 验收项 | 结论 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁止触碰边界 | PASS | 第 2 节 diffstat；10 个禁改文件零改动 |
| AC-2 | 负向对照有效且零 collection error | PASS | 第 5 节 `20 failed` / `NEGCTL_EXIT=1` / `0 errors` |
| AC-3 | `policy_events.py` 契约、门禁、层隔离与原子回放 | PASS（含部分项，见第 7 节 D4-03） | policy 6 条 |
| AC-4 | `report_snapshot.py` 可选绑定与零回归 | PASS | D4-07/08/09；既有 34 条零改动 |
| AC-5 | `renderer.py` 只读与 Fail-Closed 红线 | PASS | D4-11（Store/MonthlyReport/BuiltSnapshot/dict 全拒、blocked 拒出稿） |
| AC-6 | 三档渲染契约、精度单位与合规声明 | PASS（渲染契约与声明全覆盖；精度子项见第 7 节未覆盖 1–4） | D4-12~16、D4-18 |
| AC-7 | 确定性、原子落盘与防篡改校验 | PASS | D4-17、D4-20（三次重跑逐字节一致） |
| AC-8 | 2026-10 Phase 1a 三大端到端合成验收 | PASS | D4-18 / D4-19 / D4-20 |
| AC-9 | 六组隔离测试与计数精确达标 | PASS | 第 6 节 `6 / 10 / 38 / 71 / 287 / 312` |
| AC-10 | 双绿评审门槛 | 本地 PASS；云端见第 8 节 | 第 6 节 |
| AC-11 | 合并策略保留 merge commit | 待合并时执行（本轮不合并） | — |
| AC-12 | 报告编号与脱敏规范 | PASS | 本节 AC-1~AC-12；`hermes <hermes@local>`；私网 IP/私有路径/邮箱/凭据扫描为空 |

## 10. 未运行项与阻塞项

- 未运行：D5 后续任务、真实 CFETS 数据接入、生产镜像与部署、任何对外发送。
- 未合并 PR、未开 round-02。
- 阻塞项：无。
- 提示：第 7 节未覆盖的 5 项建议在 D5 或 round-02 补齐；若评审认为其中任一属阻断级，请在 `review.md` 明确，我按裁决补测后再请复审。

## 11. 评审后勘误与建议登记（append-only，不修改上文）

### 11.1 勘误（报告 §2 diffstat 笔误）

评审 U-5 指出 §2 的改动统计不准确。以 `git show --stat --format= 42872cc0` 实测为准：

```
src/domains/rmb_fx/policy_events.py    |  474 +++
src/domains/rmb_fx/renderer.py         | 1049 +++
src/domains/rmb_fx/report_snapshot.py  |   88 ++-
tests/test_rmb_fx_policy_events.py     |  289 +++
tests/test_rmb_fx_renderer.py          |  638 +++
tests/test_rmb_fx_report_snapshot.py   |  145 +++
6 files changed, 2679 insertions(+), 4 deletions(-)
```

原文 §2 写的 `+55/−2`、`5 files changed` 有误（应为 `+88/−4`、6 文件）；原文保持原样，以本节为准。

### 11.2 评审建议（Suggestion，无 Must-Fix，交 D5 收口）

- **S-1 / U-1**：`renderer.py` 利差区块用 `STATUS_READY("ready")` 与 `sections["yield_spread"]["status"]("ok")` 比较，导致正常态多渲染一段空的「利差状态与原因」块。不涉数值，判建议；修复点 L466 改比较 `"ok"`。
- **S-2 / U-2**：`time_basis` 列放在表 1.2（指数，其值恒 `None`）而非表 1.1（双边，实际有 `16:30 CST closing` 等值）。不涉数值，判建议。
- **S-3 / U-3、U-4**：仅外传政策事件时 `checklist["metrics"]` 缺 `policy_events` 统计；`verify_rendered_report` 阶段 6 未把 `snapshot_generated_at` 纳入源快照联检。均为加固项，判建议。
- **S-4**：补齐本报告 §7 披露的 5 项断言，并补「含政策事件 `official` 上的 `correction_notice` 回归用例」与「`VERIFIED_DATE_ONLY` 真实发布门禁用例」。评审探针已实证 5 项行为均正确（平盘无 `-0.00%`、利差 6 类非 `ok` 状态、`bank_self` 对照与跨零负净额双单位、双栏溯源、policy 侧 `after_write` 清理），因此判建议而非阻断。

### 11.3 本轮不做的理由

按「PASS 后不偷改代码」的既有纪律，上述 4 条建议不在本 PR 内改动，统一登记为 D5 收口项；如需在合并前处理，请明确指示。
