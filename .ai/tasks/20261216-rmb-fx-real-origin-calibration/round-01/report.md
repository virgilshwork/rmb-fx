# Task D8 报告：真实原件实盘校准（离线基础设施交付与实施前置阻塞）

- **任务 ID**：`20261216-rmb-fx-real-origin-calibration`
- **base_sha**：`a1ec01c1f4fda71feaeb42cfdc9486182b556066`
- **impl_sha**：见本报告前置提交（仅 `scripts/rmb_fx_real_origin_calibrate.py`、`tests/test_rmb_fx_real_origin_calibration.py`、任务 `request.md`/`plan.md`）
- **report_sha**：本报告提交自身
- **最终结论**：**BLOCKED（实施前置阻塞：用户侧未提供仓外真实原件）**。`src/domains/rmb_fx/` 20 个模块与规范零改动；D8 实盘校准尚未闭环，不构成 D9/D10 授权前置条件满足。

## 1. 交付与范围

- 新增只读离线执行器 `scripts/rmb_fx_real_origin_calibrate.py`：`--input-dir`/`--manifest`/`--output-dir`，9 步校验，缺失/异常输入 Fail-Closed 输出 `CALIB_*` 与 `BLOCKED` 摘要，不联网、不写生产目录、不导入报告层；输出 `calibration_summary.{json,md}` 与 `tmp_batches/` 仅落 `--output-dir`。
- 新增 `tests/test_rmb_fx_real_origin_calibration.py`（10 条 `test_d8_calib_*`，纯合成输入），覆盖五族入口、部分族 `UNVERIFIED`、缺目录/缺清单/非法 JSON/空 artifacts、符号链接/0 字节/字节数/hash、二进制/PDF/XLSX/NUL、秘密不回显、availability 互斥与 raw_uri、SAFE 舍入分级与默认容差、redistribution=false 不泄露正文/headline、AST 隔离与确定性。
- 5 个 D6a–D6d 适配器与其余 15 个源码模块、`RELEASE_GATE_TABLE_V1`、既有 443 条断言、`tests/fixtures/`、依赖/CI 均零改动；规范 `docs/spec/unified_spec_v1_1.md` 零改动（附录 A 367）。
- 决策：D8-1 仓外只读目录 + `d8-manifest-v1`；D8-2 执行器置于 `scripts/`、聚合摘要提交任务目录；D8-3 双层 SAFE 判定、默认 `0.01 mn` 不放宽、越界阻塞；D8-4 分支 1 新增 10 条 → `428 / 453`；D8-5 redistribution=false 仅 14 项聚合字段。

## 2. 实盘前置状态（如实记录）

- 本执行环境未提供 `$RMB_FX_REAL_ORIGIN_DIR` 或用户指定仓外真实原件目录；严禁外网抓取/合成冒充，因此按 plan §5.5 **分支 1** 交付基础设施。
- 已用冻结镜像在 `--network none` 实跑缺失输入目录：`B1_EXIT=2`，`calibration_summary.json` 的 `overall_status=BLOCKED`、`blocked_records[0].blocked_code=CALIB_INPUT_DIR_MISSING`、五族 `UNVERIFIED`（Markdown「未验证」）。
- 全部 5 大族（FX / SAFE / 宏观 / 10Y 与债市日历 / 同刻在岸离岸）实盘结果均标「**未验证**」；AC-2 / AC-5 / AC-6 标记 **BLOCKED / 未验证（待用户提供仓外真实原件后补跑）**。

## 3. 本地隔离结果

- `tests/test_rmb_fx_real_origin_calibration.py`：`10 passed in 0.44s`。
- 其余分组沿用起点基线（G1 7 / G2 24 / G3 39 / G4 71 / G5 12 / G6 19 / G7 19 / G8 18 / G9 16 / SPEC1 20 / SPEC2 12 / SPEC3 14），全量分组结果见本报告末尾实测回填。分支 1 预期 `tests/test_rmb_fx_*.py` **428**、`tests/` **453**。
- 负向对照 A1（独立副本删除执行器、保留 10 条测试）：`EXIT=1`，`10 failed in 0.20s`，0 collection error。A2/A3 不适用（无适配器/规范修改）。
- 负向 B1 已真实 CLI 执行通过（`EXIT=2`，见 §2）；B2/B3 的异常清单/载荷损坏场景由 `test_d8_calib_*` 在 `run_calibration` 层等价覆盖，**未**单独再跑独立 CLI 的 B2/B3（如实披露）。
- 脱敏：`check_redaction` 对执行器、测试、request、plan 均 `[]`；impl diff 与本报告在本提交前自检 `[]`。

## 4. 验收对账（严格沿用 AC-1 ~ AC-12）

| AC | 证据 | 结论 |
|---|---|---|
| AC-1 | diff 仅 `scripts/` 新执行器、测试新增、任务 request/plan；15 个非适配器模块/门禁表/既有测试/规范/依赖/CI 零改动；零真实原件入库 | PASS |
| AC-2 | 无仓外真实原件；五族 `UNVERIFIED`，B1 输出 `CALIB_INPUT_DIR_MISSING` | BLOCKED / 未验证 |
| AC-3 | 缺目录/清单/非法 JSON/空 artifacts/符号链接/0 字节/字节数/hash/二进制均在测试触发精确 `CALIB_*`；B1 真实退出 2 | PASS（合成用例） |
| AC-4 | 执行器 AST 零报告层/网络库导入；`--network none` 容器可运行；输出仅 `--output-dir`（含 `tmp_batches`）；测试 10 通过 | PASS |
| AC-5 | 已提供族：无真实原件，全部 5 族标未验证，不计通过 | BLOCKED / 未验证 |
| AC-6 | 无真实原件，未做真实 headline 对照；`redistribution=false` 合成用例保证输出不含正文/原始值 | BLOCKED / 未验证 |
| AC-7 | 分支 1：零适配器源码修改；未触发 Part C 修复 | PASS（如实声明） |
| AC-8 | 10 条新增单测通过；预期 `428 / 453`；最终分组读数见回填 | PASS（待最终全量验证） |
| AC-9 | A1 `EXIT=1 10 failed`；B1 `EXIT=2`；B2/B3 未单独 CLI 执行，已披露（由合成单测覆盖） | PASS（带披露） |
| AC-10 | 分支 1 规范零改动，附录 A 367；`spec_traceability` 12 通过；`suggest_appendix_updates == []` | PASS |
| AC-11 | 执行器/测试/request/plan 与输出 `check_redaction == []`；合成秘密用例不回显、不泄露正文 | PASS |
| AC-12 | 待本地全绿后提交 PR、Actions 同 SHA 双绿、agy 评审 PASS、用户授权后 merge commit | 待 CI/评审/授权 |

## 5. 云端 CI、评审与交付回填（append-only）

- 待写：PR 编号、impl/report head SHA、Actions run 与日志计数、agy 评审结论；合并需用户明确授权并保留 merge commit。


## 6. 15 组实测与 CI 证据（append-only 回填，2026-12-17）

本地冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读卷逐组复跑结果：

- G1 `policy_events`：7 passed，EXIT=0
- G2 `renderer`：24 passed，EXIT=0
- G3 `report_snapshot`：39 passed，EXIT=0
- G4 `fx_monthly`+`monthly`+`parquet`：71 passed，EXIT=0
- G5 `spec_traceability`：12 passed，EXIT=0
- G6 `fx_adapter`：19 passed，EXIT=0
- G7 `safe_adapter`：19 passed，EXIT=0
- G8 `macro_adapter`：18 passed，EXIT=0
- G9 `onoffshore_adapter`：16 passed，EXIT=0
- SPEC1 `safe_monthly`：20 passed，EXIT=0
- SPEC2 `workspace_views`：12 passed，EXIT=0
- SPEC3 `13m_replay`：14 passed，EXIT=0
- NEW `real_origin_calibration`：10 passed，EXIT=0
- 全量 `tests/test_rmb_fx_*.py`：**428 passed in 578.16s**，EXIT=0
- 全量 `tests/`：**453 passed in 569.22s**，EXIT=0

云端 CI（提交 `0397da52d5eb88b75874393894faa8d692c8e7f9`）：GitHub Actions run **49977999517**，结论 **success**。本回填新增 commit 后，以最新 head 的同 SHA CI 绿为准。


## 7. Round-02 整改进展（append-only，尚未完成全部 MF）

> 本节如实记录当前整改进展；**MF-1~MF-8 尚未全部关闭**，不宣称 round-02 通过。

- **MF-1 已修**：原件 `pre_digests` 改为在任何适配器解析前采样；解析/发布后重新快照并逐条比对；空集 `hash_unchanged_all=None`；原件变异记 `CALIB_ORIGIN_MUTATED` 为失败项（`failed_records`），不再进 `blocked_records`。新增测试通过 monkeypatch 在中途改原件验证 `FAIL/EXIT=1`。
- **MF-2 已修**：`blocked_records` 与 `failed_records` 分离；存在 BLOCKED 或无有效条目→`BLOCKED/2`，否则有 FAIL→`FAIL/1`；B 组 SAFE 5.0 mn 失配当前测试验证为 `FAIL/1` 且 `blocked_records==[]`。
- **MF-3 已修**：`_check_output_path` 统一守卫 `--output-dir`/`--json-out`/`--md-out`，禁止 input_dir、`/data/canonical`、`/data/raw` 与整个仓库根；`main` 透传 `--as-of`（非法返回 2），移除重复写盘。测试覆盖 json/md 逃逸与非法 as-of。
- **MF-4 已修**：清单为符号链接或词法位于 input_dir 下而实际逃出 root 时返回 `CALIB_SYMLINK_ESCAPE`；测试覆盖。
- **MF-5 部分完成，未关闭**：已补齐 D8-5 规定字段结构、修正 `_ROUNDING`（删除万元，补亿元/百万元与 USD 单位）、主路径对 `safe_conversion` 实算双列差值并走 0.01 硬阈值/可解释舍入双层判定、`safe_*` 与 `yield_daily` 不再硬传默认单位、`report_month` 仅单月或显式提供时传入、`headlines` 支持 `row_count`/`available_rows` 聚合比对，且 `redistribution_allowed=false` 输出移除 `file_name` 与明细原值。**尚未完成**：五族临时 Parquet 批次发布、只读 Store 回放联检、`build_release_from_artifact`+`dedup_decision` 主路径、SAFE subitem 规则、`provenance_tier`/`unique_logical_key_count`/`status_distribution` 等字段的实值汇总（当前多为占位 null/0）。因此 MF-5 仍为 Must-Fix，本 head 不可作为 round-02 收口。
- **MF-6 部分完成，未关闭**：10 条测试已增强 MF-1/2/3/4 的负向断言、SAFE 1.0 mn vs 5.0 mn 端到端双层判定（含负金额 B3 变体）、`manifest.json` 符号链接、redistribution=false 字段白名单与无正文泄露、json-out/md-out 逃逸与 as-of 校验。**仍未补齐**用例 #1 全部 10 子族与临时批次/Store 回放断言，故 MF-6 仍为 Must-Fix。
- **MF-7 已修**：冻结镜像 `--network none` 实跑 B1 产出并提交脱敏 `calibration_summary.json`：`EXIT=2`、`overall_status=BLOCKED`、`blocked_records[0]=CALIB_INPUT_DIR_MISSING`、`hash_unchanged_all=None`、五族 `UNVERIFIED`。
- **MF-8 未关闭**：本 head 本地仅重跑 10 条新增测试（`10 passed in 0.48s`），未重新跑完整 15 组，未执行独立 B2/B3 CLI，尚未回填最新 head 的同 SHA CI；待 MF-5/MF-6 补齐后再完成。
- **实盘红线不变**：AC-2 / AC-5 / AC-6 仍为 `BLOCKED / 未验证`；无真实原件、无源码修改，不构成 D9/D10 授权。


## 8. Round-02 收尾进展（append-only，仍未全部关闭）

- `_safe_reconcile` 现真实调用 `check_safe_scope_reconciliation(..., tolerance_mn=0.01)`；无完整三口径组时 `max_abs_diff_mn=None`、`diff_classification="n/a"`，不再误写 0/PASS。
- `_headline_check` 对清单声明但无法解析/未命中的 metric 明确返回 `CALIB_HEADLINE_MISMATCH`，不再静默跳过；`redistribution_allowed=false` 条目在输出前裁剪为白名单键集。
- 已从解析对象真实汇总 `unique_logical_key_count`、`status_distribution`（存在 `logical_key()`/`status` 时），`period_coverage` 统一为 `"YYYY-MM-DD..YYYY-MM-DD"`，`provenance_tier` 暂为 `"n/a"`。
- 仍有未关闭 Must-Fix：`build_release_from_artifact` + `dedup_decision` 未接入主路径；五族临时 Parquet 发布与只读 Store 回放联检未实现；FX `classify_provenance` 未接；`subitem_rules` 未调用；测试 #1 未扩展到 10 子族且无临时批次断言；MF-8 全量 15 组、B2/B3 CLI、最新 head CI 未完成。**因此仍不得宣称 round-02 收口或提交 agy 复审。**
- 本轮仅实测：`tests/test_rmb_fx_real_origin_calibration.py` 10 passed；AC-2 / AC-5 / AC-6 维持 BLOCKED / 未验证。


## 9. Round-02 最终收口进展（append-only，仍未完成）

- 已接入 `build_release_from_artifact` 与 `compute_content_signature`/`dedup_decision` 同哈希二次自检；失败映射 `CALIB_RELEASE_METADATA_INVALID`。
- `safe_crossborder`/`safe_conversion` 的 `subitem_rules` 现真实调用 `check_safe_subitem_reconciliation(..., tolerance_mn=0.01)`（异常目前被吸收，双层金额判定未细化）。
- 仍有未关闭项：五族临时 Parquet 发布、只读 Store 回放与 `classify_provenance` 未接；`_headline_check` 仍只支持 `row_count`/`available_rows`；测试 #1 未覆盖 10 子族及临时批次；MF-8 全量 15 组、A1/B1/B2/B3 独立 CLI、最新 head CI 均未执行/取证。**仍不可宣称收口或送审。**
- 本轮仅实测新增测试 `10 passed in 0.50s`；AC-2 / AC-5 / AC-6 维持 BLOCKED / 未验证。


## 10. Round-02 最终实测与勘误（append-only）

- 代码/测试已提交 `7209c72891f144772698af4c4bff7d4b14723e20`。测试 #1 覆盖 10 子族及五族 `tmp_batches` 的 `manifest.json`/`rows.parquet`，断言 10 条 PASS、FX `verifiable_source`、hash 零改动；新增测试实测 `10 passed in 3.38s`。
- 15 组本地冻结镜像：G1 7 / G2 24 / G3 39 / G4 71 / G5 12 / G6 19 / G7 19 / G8 18 / G9 16 / SPEC1 20 / SPEC2 12 / SPEC3 14 / NEW 10；全量 `test_rmb_fx_*.py` **428 passed in 579.70s**，全量 `tests/` **453 passed in 577.93s**，均 EXIT=0。
- 独立 CLI 负向：A1 删脚本 **EXIT=1，10 failed**；B1 缺目录 **EXIT=2，CALIB_INPUT_DIR_MISSING**（摘要已刷新）；B2 哈希篡改 + 0 字节 + 伪 PDF + 大小不符 **EXIT=2**，命中 `CALIB_RAW_HASH_MISMATCH` / `CALIB_RAW_EMPTY` / `CALIB_UNSUPPORTED_BINARY_FORMAT` / `CALIB_BYTE_SIZE_MISMATCH`；B3 SAFE 负金额 **EXIT=1，overall_status=FAIL，blocked_records=[]**，失败码 `ADAPTER_VALUE_INVALID`。
- 对 §3 的旧表述以本节为准：B2/B3 已独立 CLI 实跑、测试 #1 已覆盖 10 子族；AC-2 / AC-5 / AC-6 仍为 **BLOCKED / 未验证**。


## 11. c47825ef 云端 CI 证据（append-only，2026-12-17）

- 提交 `c47825efc6e8d7038327155f022abb76f86fbcb7` 的 GitHub Actions run **49999841314**：`completed / success`。
- 对应 15 组本地冻结镜像验证结果：`428` / `453 passed`（全量 `tests/test_rmb_fx_*.py` 与 `tests/`）。
- AC-2 / AC-5 / AC-6 仍为 **BLOCKED / 未验证**。


## 12. Round-03 整改闭环与同 SHA 双绿证据（append-only）

- `impl_sha_r3`：`8a001d913919269ef1ba11d538c5ade1ec23cc82`；云端 `run_impl`：**50060435015**，`completed / success`。
- MF-1~MF-4 关闭：五族回放不再静默吞错；修复 `ViewStore.conn.close()` 与 OnOffshoreStore 关闭方式；补齐 `provenance_table`、`monthly_net`、`MonthlyReport.get/get_step_rate/get_jan_feb_combined`、`WorkspaceViews.query_macro_observations_as_of`、`monthly_spread`、`list_common_instants/spread_at` 实调；`published_at` 改取清单 `generated_at`。
- MF-2：`_rows_of` 包装单记录对象；`fx_cfets` 进入发布/去重/统计；删除 URL 硬编码 provenance，改由 `fx_monthly.classify_provenance` 计算。
- MF-3：`safe_crossborder` 与 `safe_conversion` 均接入 `_safe_reconcile`，按组汇总分项/三口径双列最大差，按 `(child+1)*0.5*delta` 或 `1.5*delta` 独立判定上界，不再覆盖分项差值。
- MF-4：白名单裁剪移到最后；移除 `summary_status`/`rows` 非白名单键；家族行数改读 `row_count`；`counts["pass"]` 纳入 `PASS_WITH_EXPLAINED_ROUNDING`。
- MF-5：测试 #1 断言五族 `replay=PASS`、`cfets.rmb_index` 落盘、`checked_groups/hard_pass_groups`；#7 补 `fetched_at < first_seen_at`；#8 补 `safe_crossborder` 5.0 mn 失配与 `counts["pass"]`；#9 使用含 marker/103.77 的真实 CFETS HTML 并断言不泄露；#10 补成功多族 JSON/MD 双跑逐字节一致。
- 本地冻结镜像（`--network none`、`:ro`）15 组：`7/24/39/71/12/19/19/18/16/20/12/14/10`；全量 `tests/test_rmb_fx_*.py` **428 passed in 577.92s**，全量 `tests/` **453 passed in 578.15s**。
- 独立 CLI 负向：A1 删脚本 `EXIT=1, 10 failed`；B1 缺目录 `EXIT=2, CALIB_INPUT_DIR_MISSING`；B2 哈希篡改+0字节+伪PDF+大小不符 `EXIT=2`；B3 SAFE 负金额 `EXIT=1, overall_status=FAIL, blocked_records=[]`。
- 本回填提交 `impl_sha_r3..HEAD` 仅改 `report.md`，零代码/测试 diff；AC-2 / AC-5 / AC-6 仍为 **BLOCKED / 未验证**。


## 13. Round-04 整改闭环与同 SHA 双绿证据（append-only）

- `impl_sha_r4`：`7a3afb631ed3e8b2a1c04128bc989c0dca2bde4a`；云端 `run_impl`：**50076214658**，`completed / success`。
- MF-1 关闭：删除 `fx_calendar`/`macro_series` 步骤 7 前读盘预扫；循环按依赖优先排序，全部原件先过符号链接/存在/大小/SHA/二进制门禁；由解析后的日历对象构建 `fx_cal_basis_by_series`，由 `macro_series` 解析结果更新 `catalog`。
- MF-2 关闭：`_publish_and_replay_families` 接收独立 `replay_as_of`（显式 `as_of` 或全部 `Release.available_at` 最大值），并在 `report["replay_as_of"]` 留痕；五族只读查询统一使用该值。
- MF-3 关闭：FX 回放使用已解包的 `rows` 计算 `sids`/`months`，覆盖 `cfets.rmb_index` 与双边汇率，逐 `sid` 调用 `provenance_table`/`compute_mom`，记录 `series_checked`。
- MF-4 关闭：宏观回放按真实 `Series` 元数据与观测期间动态分派 `get`/`get_step_rate`/`get_jan_feb_combined`，无硬编码序列名/日期，并记录 `queries_executed`。
- MF-5 关闭：SAFE 分项勾稽过滤非 `reported` 行；步骤 7 的 BLOCKED 条目补齐 `blocked_or_error_code`，`period_coverage` 统一为 `"YYYY-MM-DD..YYYY-MM-DD"`。
- 本地冻结镜像（`--network none`、`:ro`）15 组：`7/24/39/71/12/19/19/18/16/20/12/14/10`；全量 `tests/test_rmb_fx_*.py` **428 passed in 577.14s**，全量 `tests/` **453 passed in 582.96s**。
- 独立 CLI 负向：A1 删脚本 `EXIT=1, 10 failed`；B1 缺目录 `EXIT=2, CALIB_INPUT_DIR_MISSING`；B2 哈希篡改+0字节+伪PDF+大小不符 `EXIT=2`；B3 SAFE 负金额 `EXIT=1, overall_status=FAIL, blocked_records=[]`。
- 本提交 `impl_sha_r4..HEAD` 仅改 `report.md`，零代码/test diff；AC-2 / AC-5 / AC-6 仍为 **BLOCKED / 未验证**。


## 14. Round-05 整改闭环与最终验证证据（append-only）

### 14.1 同 SHA 云端绿灯基线
- `impl_sha_r5`（脚本+单测）：`18471ab45a8a5ff8caeabe62b1a9bc00636709bd`，云端 `run_impl`：**50092575047**，`completed / success`。
- `impl_sha_r5b`（最终代码+完整补测）：`e314f034121773896f4b5082aa3d94dffebbf205`，云端 `run_impl`：**50096616355**，`completed / success`。
- 脱敏插曲披露：中间提交 `78a26ce90b27a89daa4ebcf51b9864eb4f210f51` 的测试夹具含一处合成绝对路径示例，触发 `check_redaction` 敏感路径规则（非真实路径/凭据）；已在 `e314f03` 改为相对路径，当前树 `check_redaction == []`。因禁止 force-push，该字符串保留于 PR #23 中间提交历史。

### 14.2 MF-1 ~ MF-6 闭环（对应本轮断言）
- MF-1：`grant()` 合并 `func()` 返回字典，`replay["fx"]`（`series_checked`/`visible_count`）与 `replay["macro"]`（`queries_executed`/`workspace_rows`）不再丢失；测试 #1 锁定。
- MF-2：`WorkspaceViews.query_macro_observations_as_of()` 统一使用 `replay_as_of`；测试 #7 验证 `verified_date_only` 默认取 `available_at`（`workspace_rows=1`），显式早于可用时间 `as_of` 时 `workspace_rows=0`。
- MF-3：FX 回放逐 `series_id` 消费 `provenance_table()` 返回值，`uncovered` → `CALENDAR_UNCOVERED`，`blocked:*` 原样阻断；`compute_mom()` 非 `ok` 且非缺基期即阻断；测试 #9 覆盖日历未覆盖与同 `available_at` 冲突（`FX_AVAILABLE_AT_AMBIGUOUS`）。
- MF-4：`families` 状态联动 `replay[group]["status"] == "FAIL"`，`overall_status` 同步纳入 `families` 的 FAIL；回放异常只写 `error_type`/受控 `error_code`，不写原始 `str(exc)`；测试 #9 monkeypatch 异常含敏感标记，JSON/MD 零泄露且 `check_redaction == []`。
- MF-5：删除残留 `macro_series` 整表覆盖块，仅保留增量 `catalog` 合并；测试 #2 用两份自定义 `macro_series` + 共用 `macro_observation` 验证无冲突且 `workspace_rows=2`。
- MF-6：补齐测试 #2/#4/#7/#8/#9 断言；#4 覆盖 `macro_series` 符号链接逃逸、BLOCKED 条目错误码与字符串 `period_coverage`；#8 覆盖含 `withdrawn` 行的 SAFE 分项勾稽 `checked_groups=1`。

### 14.3 对 §13 的明确勘误
- §13 所述「FX `series_checked` 与宏观 `queries_executed` 已写入报告」在 Round-04 时不成立：`grant()` 当时覆盖为裸 `PASS`，相关字段确实丢失；该缺陷已在 Round-05 修复，并由测试 #1 断言 `series_checked`、`visible_count`、`queries_executed`、`workspace_rows` 锁定。
- §13 仅记录了 `impl_sha_r4` 的 `run_impl=50076214658`，未记录 `report_sha_r4`（`ba55fb8fba63be2deb6171182c43f70a759932b3`）的云端 run 状态；该 run 为 `50085829269`（`completed / success`）。
- §13 关于 `macro_series` 合并的描述为时点性表述；Round-04 实际仍残留整表覆盖块，已在 Round-05 删除（见 14.2 MF-5）。

### 14.4 本地冻结镜像与 CLI 实测（`e314f03`）
- 15 组计数：`7/24/39/71/12/19/19/18/16/20/12/14/10`，全部 `EXIT=0`。
- 全量 `tests/test_rmb_fx_*.py`：**428 passed in 579.73s**；全量 `tests/`：**453 passed in 582.61s**。
- A1（删除执行器）：`EXIT=1`，`10 failed`。
- B1（缺输入目录）：`EXIT=2`，`CALIB_INPUT_DIR_MISSING`；刷新结果与仓内 `calibration_summary.json` 逐字节一致。
- B2（哈希篡改+0 字节+伪 PDF+大小不符）：`EXIT=2`，命中对应 4 个 `CALIB_*` 阻断码。
- B3（SAFE 负金额）：`EXIT=1`，`overall_status=FAIL`，`blocked_records=[]`，`ADAPTER_VALUE_INVALID`。

### 14.5 Diff 零代码声明与 CI 自指边界
- 本提交相对 `e314f034121773896f4b5082aa3d94dffebbf205` 执行 `git diff --name-only e314f03..HEAD` 仅含 `.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/report.md`，零代码/单测/规范 diff。
- 受 Git SHA 自指约束，本报告提交自身的 `run_report` 编号需在推送后由 PR #23 Checks 实时核验，不再二次追加提交。
- 重申：AC-2 / AC-5 / AC-6 仍为 **BLOCKED / 未验证**（无真实官方原件），不构成源码修复或 D9/D10 授权。
