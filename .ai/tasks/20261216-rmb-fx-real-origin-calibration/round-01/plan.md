# 实现计划：真实原件实盘校准（离线归档验证与最小通用解析修复，Task D8）

---

## 1. 任务元信息与基线实核

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261216-rmb-fx-real-origin-calibration`（Task D8） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `a1ec01c1f4fda71feaeb42cfdc9486182b556066`（短 SHA `a1ec01c1`，PR #22 Task D7b 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-real-origin-calibration` → `main` |
| Plan 生成时间 | `2026-12-16T22:17:09Z`（规划阶段 `date -u +"%Y-%m-%dT%H:%M:%SZ"` 实测） |
| 规划方 / 执行方 | `agy`（仅产出本 `plan.md`，不改源码/测试/规范/request）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑；镜像内依赖版本待执行方现场实测回填，参考 D7b 实测为 python `3.12.16` / duckdb `1.5.5` / pytest `8.4.2`） |
| 真实原件前置状态 | **当前工作区与仓库内不存在任何真实原始归档**；本计划绝不假定真实文件已存在或可下载，执行启动须先检查用户侧仓外只读目录（见 §5.5 实施前置阻塞裁决） |

### 1.1 规划阶段实测仓库基线（只读直读与 AST 核实）

以下事实全部于 `main @ a1ec01c1f4fda71feaeb42cfdc9486182b556066` 实测确认：

1. **源码与依赖规模**：
   - `src/domains/rmb_fx/*.py`：**20** 个（15 个冻结核心/视图/报告模块 + 5 个 D6a–D6d 离线适配器）；仓库根目录当前**无** `scripts/` 或 `tools/` 目录。
   - `requirements.txt`：`fastmcp==3.4.4`、`httpx>=0.27,<1.0`、`pytest>=8.0,<9.0`、`duckdb==1.5.5`（无任何 Excel/PDF/二进制解析第三方库）。
   - `tests/fixtures/rmb_fx/`：仅含 3 份合成 JSON（`cpi_vintages.json`、`releases.json`、`safe_202610.json`），无真实原件。
2. **起点测试基线（AST 静态统计并与 D7b 合并报告复核，运行态须在冻结镜像内实跑）**：
   - `test_rmb_fx_policy_events.py`：**7**
   - `test_rmb_fx_renderer.py`：**24**
   - `test_rmb_fx_report_snapshot.py`：**39**
   - 既有定向（`test_rmb_fx_fx_monthly.py` 34 + `test_rmb_fx_monthly.py` 24 + `test_rmb_fx_parquet.py` 13）：**71**
   - `test_rmb_fx_spec_traceability.py`：**12**
   - `test_rmb_fx_fx_adapter.py`：**19**
   - `test_rmb_fx_safe_adapter.py`：**19**
   - `test_rmb_fx_macro_adapter.py`：**18**
   - `test_rmb_fx_onoffshore_adapter.py`：**16**
   - `test_rmb_fx_safe_monthly.py`：**20**
   - `test_rmb_fx_workspace_views.py`：**12**
   - `test_rmb_fx_13m_replay.py`：**14**
   - `tests/test_rmb_fx_*.py`：**418**
   - `tests/` 全量：**443**
3. **规范与附录 A 基线（实跑 `tests.test_rmb_fx_spec_traceability` 纯标准库校验函数）**：
   - `docs/spec/unified_spec_v1_1.md`：**661** 行；
   - 附录 A：**367** 行，`errs == []`，`suggest_appendix_updates(...) == []`；
   - 分类计数：`模块路径 20 / 对象与字段 32 / 枚举与常量 43 / 错码 220 / 公式与门禁 52`；
   - AST 错码总数：**220**（其中 `adapter_base.py` 14、`fx_adapter.py` 0、`safe_adapter.py` 0、`macro_adapter.py` 0、`onoffshore_adapter.py` 0）；
   - `check_redaction(request.md)`：**`[]`**（0 命中）。
4. **实读既有适配器测试发现的硬性不变量（规划期特别披露）**：
   - `tests/test_rmb_fx_fx_adapter.py:386-387` 断言 `"截至2026年10月30日，CFETS人民币汇率指数为103.77，上涨0.55%。另一份2026年11月30日公告为104.00。"` **必须**抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`（第二句不含 `CFETS人民币汇率指数`，当前依赖 `_extract_observed_date` 检出两日期阻断）；因此任何 CFETS 多日期消歧修复**严禁**粗暴忽略正文内其他公告日期。
   - `tests/test_rmb_fx_macro_adapter.py:396-398` 与 `tests/test_rmb_fx_onoffshore_adapter.py:283` 分别断言 `"2.15%"` 与 `"7.12%"` **必须**抛 `CODE_ADAPTER_VALUE_INVALID`；因此 `_parse_finite_float` 与 `_parse_positive_price` **严禁**放开 `%` 清洗。
   - `tests/test_rmb_fx_safe_adapter.py:131` 明确拒绝 `("万元", "元", "eur_mn", "billion usd")`；`tests/test_rmb_fx_safe_adapter.py:373-378` 明确断言默认 `tolerance_mn=0.01`（`diff=0.01` 通过、`diff=0.02` 抛 `CODE_ADAPTER_RECONCILIATION_MISMATCH`）；`tests/test_rmb_fx_macro_adapter.py:297,376` 明确拒绝 `("bp", "bps", "decimal", "ratio", "亿元")`；`tests/test_rmb_fx_onoffshore_adapter.py:259` 明确拒绝 `("bp", "pips", "pct", "万元")`。以上全部为既有 443 条冻结断言红线，任何最小修复均**绝不得触犯**。
   - `src/domains/rmb_fx/fx_monthly.py:54-79` 的 `classify_provenance` 仅在 `availability_basis in ("verified_timestamp", "verified_date_only")` 且非占位时返回 `"verifiable_source"`，若真实归档使用 `first_seen` 则按现行冻结代码返回 `"synthetic_fixture"`（须如实记账，不得改动冻结模块 `fx_monthly.py`）。

---

## 2. 范围、边界与非目标

### 2.1 允许改动路径（严格对齐 `request.md §4.1`）

1. **离线只读校准执行器（按 D8-2 定稿）**：新增 `scripts/rmb_fx_real_origin_calibrate.py`（纯标准库 + 既有仓库只读/适配器模块，零新增依赖、零网络 I/O、零导入报告层）。
2. **新增纯合成单测**：新增 `tests/test_rmb_fx_real_origin_calibration.py`（10 条 `test_d8_calib_*` 离线合成单测，零真实原件）。
3. **按需最小通用修复（仅当真实原件实盘触发，分支 2）**：仅限 5 个 D6a–D6d 适配器源码——
   - `src/domains/rmb_fx/adapter_base.py`
   - `src/domains/rmb_fx/fx_adapter.py`
   - `src/domains/rmb_fx/safe_adapter.py`
   - `src/domains/rmb_fx/macro_adapter.py`
   - `src/domains/rmb_fx/onoffshore_adapter.py`
   及对应 `tests/test_rmb_fx_{fx,safe,macro,onoffshore}_adapter.py` 文件末尾追加纯合成回归测试（仅真实触发项，既有断言零改动）。
4. **条件规范同步**：`docs/spec/unified_spec_v1_1.md`（**仅**分支 2 改动了 5 个适配器之一导致附录 A 行号位移或需记 §8.3 进展时更新；分支 1 零适配器改动时保持零改动）。
5. **本轮交接目录**：`.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/`（执行方新增 `report.md` 与经 D8-2 核准的脱敏摘要 `calibration_summary.json`，严禁回改 `request.md` 与 `plan.md`）。

### 2.2 严格禁止触碰（硬约束）

- **15 个非适配器源码模块零改动**：`src/domains/rmb_fx/` 下的 `__init__.py`、`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`workspace_views.py`、`report_snapshot.py`、`renderer.py`。
- **门禁与既有测试零改动**：`RELEASE_GATE_TABLE_V1`、`tests/test_rmb_fx_spec_traceability.py`、`tests/fixtures/` 及全部既有 **443 条**测试断言（尤其不触碰基线 `tests/test_rmb_fx_report_snapshot.py`）。
- **基建与历史归档零改动**：`requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档目录。
- **生产、外网与机密禁区**：严禁任何外网请求/抓取/下载/重试/调度；严禁写生产目录或生产 Canonical 目录；严禁提交任何真实原始归档字节、未脱敏原始行明细、凭据或宿主机私有绝对路径；本任务不构成 D9/D10 授权。

---

## 3. 决策定稿（D8-1 ~ D8-5 唯一裁决）

### 3.1 D8-1：真实输入目录 / 清单 Schema 与 `BLOCKED` 精确记录规范

- **唯一裁决**：
  1. **输入目录与清单传入约定**：
     - 仓外只读目录由 CLI 参数 `--input-dir <DIR>` 传入；省略时回退读取环境变量 `RMB_FX_REAL_ORIGIN_DIR`（两者均缺或目录不存在/不可读 → 整轮 `BLOCKED: CALIB_INPUT_DIR_MISSING`）。**任何源码、测试或文档中严禁写死宿主机私有绝对路径**。
     - 清单文件由 `--manifest <FILE>` 传入；省略时回退环境变量 `RMB_FX_REAL_ORIGIN_MANIFEST`，再缺省取 `<input-dir>/manifest.json`。
  2. **清单格式**：唯一采用 **UTF-8 JSON**（拒绝 CSV 清单与非有限 JSON 常量 `NaN`/`Infinity`）。顶层必填字段：
     - `schema_version`：`str`，固定 `"d8-manifest-v1"`；
     - `generated_at`：`str`，带显式时区偏移的 ISO-8601 时间戳；
     - `operator`：`str`，脱敏操作标识（非空，禁止个人邮箱）；
     - `artifacts`：`list[dict]`，非空列表（空列表 `[]` → 整轮 `BLOCKED: CALIB_MANIFEST_EMPTY`）。
  3. **`artifacts[]` 必填字段与校验规则**：
     - `artifact_id`（`str`，匿名唯一 ID，匹配 `^[a-z0-9][a-z0-9._-]{1,63}$`，同清单内零重复）；
     - `family`（`str`，严格 10 选 1：`fx_cfets` / `fx_bilateral` / `fx_calendar` / `safe_crossborder` / `safe_conversion` / `macro_series` / `macro_observation` / `yield_daily` / `yield_calendar` / `onoffshore_quote`）；
     - `file_name`（`str`，相对 `input_dir` 的安全路径，禁止绝对路径、禁止 `..`、禁止首尾或内部空白、禁止符号链接逃逸出 `input_dir.resolve()`）；
     - `media_type`（`str`，仅允许适配器支持的文本/结构化 MIME：`text/html`、`application/xhtml+xml`、`text/plain`、`text/csv`、`application/csv`、`application/json`、`text/json`，允许带 `; charset=...` 参数；遇 `.pdf`/`.xlsx`/`.xls`/`.docx`/`.zip`/二进制 MIME 或文件头命中 `%PDF-` / `PK\x03\x04` / `\xd0\xcf\x11\xe0` 或含 NUL `\x00` 字节 → 单文件 `BLOCKED: CALIB_UNSUPPORTED_BINARY_FORMAT`）；
     - `byte_size`（原生 `int`，非 `bool`，严格 `> 0`；文件实测 0 字节 → `CALIB_RAW_EMPTY`；与实测不等 → `CALIB_BYTE_SIZE_MISMATCH`）；
     - `raw_sha256`（`str`，64 位小写 hex `^[0-9a-f]{64}$`；与实测不等 → `CALIB_RAW_HASH_MISMATCH`）；
     - `source_authority`（`str`，非空脱敏机构名，如 `"CFETS"` / `"SAFE"` / `"NBS"` / `"PBoC"` / `"ChinaBond"` / `"US_Treasury"`）；
     - `source_url`（`str`，非空脱敏公开来源 URL，不得含占位标记且须通过脱敏检查）；
     - `source_vintage`（`str`，非空版本说明）；
     - `source_timezone`（`str`，合法 IANA 时区，经 `zoneinfo.ZoneInfo` 验证）；
     - `availability_basis`（`str`，严格枚举 `"verified_timestamp"` / `"verified_date_only"` / `"first_seen"`）及**互斥时点字段**（与 `adapter_base.py:208-231` 严格一致）：
       - `verified_timestamp` → 必填带偏移 `published_at`，可选 `published_date`（`YYYY-MM-DD`），**禁止** `first_seen_at`；
       - `verified_date_only` → 必填 `published_date`（`YYYY-MM-DD`），**严禁** `published_at` 与 `first_seen_at`；
       - `first_seen` → 必填带偏移 `first_seen_at` 且 `fetched_at >= first_seen_at`，**禁止** `published_at`；
     - `fetched_at`（`str`，带显式时区偏移的 ISO-8601 接收时刻）；
     - `period_start`、`period_end`（`str`，`YYYY-MM-DD` 且 `period_start <= period_end`）；
     - `redistribution_allowed`（严格原生 JSON `bool`，拒绝字符串）。
  4. **脱敏逻辑 `raw_uri` 构造与 `_validate_raw_uri` 约束**：
     - 统一构造 `f"file://real-origin/{family}/{posix_rel_file_name}"`（`posix_rel_file_name` 为 POSIX 相对路径且无空白/`..`），满足 `adapter_base._validate_raw_uri`（`adapter_base.py:92-105`：合法 `scheme://`、无空白、无 `..`、无 `_PRIVATE_URI_MARKERS`），且不触发 `fx_monthly.py:74` 的 `file://fixture/` 合成判定。
  5. **疑似秘密与隐私前置扫描**：
     - 清单原始文本与元数据字段经独立脱敏规则（覆盖 `check_redaction` 全部 5 类规则——私网 IPv4、宿主机私有路径前缀、非 `@local` 邮箱、凭据令牌、废弃旧路径——外加 `Authorization: Bearer` 与 `PRIVATE KEY` 块检测）扫描；任一命中立即判 `BLOCKED: CALIB_SECRET_OR_PII_DETECTED`，**仅记录命中类别与字段名，绝不回显命中原文**。
  6. **`BLOCKED` 与「未验证」标准记录格式**：
     - 每个阻塞事件固定输出结构化记录：`{"status": "BLOCKED", "blocked_code": "<CALIB_*>", "scope": "run|artifact", "artifact_id": "<id|null>", "family": "<family|null>", "reason_summary": "<脱敏简述>", "pre_sha256": "<hex|null>", "post_sha256": "<hex|null>", "hash_unchanged": "<bool|null>"}`；
     - 未提供真实原件的族/子族固定记录 `status = "UNVERIFIED"`（Markdown 与 `report.md` 呈现「**未验证**」），严禁算作 `PASS`。

### 3.2 D8-2：校准执行器路径与脱敏产物提交策略

- **唯一裁决**：
  1. **执行器路径**：提交独立离线工具脚本 **`scripts/rmb_fx_real_origin_calibrate.py`**（**不**放 `src/domains/rmb_fx/`，**不**做任务临时脚本）。
     - *裁决依据（实核源码）*：`request.md §4.2` 冻结 `src/domains/rmb_fx/__init__.py` 等全部 15 个非适配器模块，且 `tests/test_rmb_fx_spec_traceability.py:628-630` 要求 `docs/spec/unified_spec_v1_1.md` 附录 A「模块路径」与 `src/domains/rmb_fx/*.py` 双向精确一致并全量扫描该目录 AST 错码。将执行器落于 `scripts/rmb_fx_real_origin_calibrate.py` 既实现版本化可复现与单测直接导入，又保持 `src/domains/rmb_fx/` 20 模块与 `__init__.py` 零污染、不引入无关 `CALIB_*` 错码至领域包，零第三方依赖、零导入报告层、零联网。
  2. **脱敏结果提交策略**：
     - 执行器运行期全部中间产物（临时 Parquet 批次、DuckDB 内存视图）仅落在 `--output-dir` 独立临时目录；
     - 最终聚合脱敏结果同时以两种形式落入 `.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/`：
       1. 内嵌脱敏校准矩阵、差异三级清单与 `BLOCKED`/「未验证」结论于 `report.md`；
       2. 提交同目录脱敏 JSON 摘要 `calibration_summary.json`（经 `check_redaction` 返回 `[]`，零原文、零明细行、零宿主机路径）。

### 3.3 D8-3：允许修复边界、通过阈值与失败处置原则

- **唯一裁决**：
  1. **适配器最小通用修复白名单（仅真实原件触发时实施，绝不预改，绝不破坏既有 443 条冻结断言）**：
     - **编码 / BOM**：HTML/TXT/JSON 解码允许升级为 `utf-8-sig`；若真实中文公告/SAFE CSV 确为 GB18030 且经非二进制校验，仅允许在 `fx_adapter`/`safe_adapter` 增加受控 `gb18030` 回退（仍拒 NUL 与非法字节）。
     - **CFETS 多日期消歧**（`fx_adapter.py:192-261`）：仅允许在 `_TextExtractor` 跳过 `<header>`/`<footer>`/`<nav>` 铬区文本，并在 `_extract_observed_date` 过滤带显式非观测日标签的日期（如 `发布时间`/`发布日期`/`Published`/`Updated`/`Copyright` 及 `较YYYY年M月D日`/`compared with <date>`）；正文若仍存在多个无标签/冲突公告日期，**必须继续抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`**（严格守住 `test_rmb_fx_fx_adapter.py:387`）。
     - **千分位逗号清洗**：仅允许在 `safe_adapter.py:124-131`（`safe_amount_to_mn`）、`macro_adapter.py:223-230`（`_parse_finite_float`）、`fx_adapter.py:546-554`（`_csv_number`）对**严格三位分组正则** `^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$` 清洗逗号（畸形逗号仍抛 `CODE_ADAPTER_VALUE_INVALID`）；**严禁在 `_parse_finite_float` 或 `_parse_positive_price` 放开 `%` 清洗**（严格守住 `test_rmb_fx_macro_adapter.py:396` 与 `test_rmb_fx_onoffshore_adapter.py:283`）。
     - **表头 / 单位别名**：仅允许补充与既有枚举 1:1 恒等且**不在**既有冻结单测拒绝集（SAFE 禁 `万元`/`元`/`eur_mn`/`billion usd`；宏观/10Y 禁 `bp`/`bps`/`decimal`/`ratio`/`亿元`；同刻报价禁 `bp`/`pips`/`pct`/`万元`）内的官方标准别名；严禁任何静默数量级换算。
  2. **SAFE `tolerance_mn=0.01` 与可解释舍入尾差量化判定**：
     - **严禁放宽** `check_safe_subitem_reconciliation`（`safe_adapter.py:506`）与 `check_safe_scope_reconciliation`（`safe_adapter.py:580`）的默认 `tolerance_mn=0.01`（守住 `test_rmb_fx_safe_adapter.py:373-378`）。
     - 校准执行器实施**双层判定**：
       - **硬勾稽层**：以默认 `tolerance_mn=0.01` 直接调用适配器勾稽函数，如实记录是否通过与 `max_abs_diff_mn`；
       - **可解释舍入尾差诊断层**：设原件公布最小单位步长换算为 `mn` 后为 $\delta$（如 `亿元` 保留 2 位小数 $\delta = 1.0\text{ mn}$、`亿元` 整数 $\delta = 100.0\text{ mn}$、`百万元` 保留 2 位小数 $\delta = 0.01\text{ mn}$），$k$ 个加项 + 1 个总计项（三口径 $k=2$，分项 $k=|\text{child\_items}|$）的理论上界 $\Delta_{\text{round}} = (k+1) \times 0.5\delta$。
         - `max_abs_diff_mn <= 0.01` → **`PASS`**；
         - `0.01 < max_abs_diff_mn <= Delta_round` → 差异归入一级「可解释舍入尾差」，硬勾稽如实记「超 0.01 mn 硬阈值（可解释舍入尾差）」，条目状态记 **`PASS_WITH_EXPLAINED_ROUNDING`**，定量披露 `max_abs_diff_mn` 与 $\Delta_{\text{round}}$；
         - `max_abs_diff_mn > Delta_round` 或缺项错口径 → **`FAIL`**，严禁强行判 `PASS`。
  3. **越界与失败处置**：凡需改冻结 15 模块、`RELEASE_GATE_TABLE_V1`、契约/门禁/报告层或新增第三方依赖的问题，一律不改源码，登记为「三级·越界阻塞项」，对应条目保持 `FAIL` 或 `BLOCKED`。

### 3.4 D8-4：无源码修改 vs 有源码修改两分支测试计数与放置规则

- **唯一裁决**：
  - **禁止凑数**，全部新增测试统一以 `test_d8_*` 命名：
  - **分支 1（无适配器源码修改：实盘零缺陷，或因真实原件未提供导致实盘阶段 `BLOCKED`）**：
    - 5 个适配器与既有 4 个 `test_rmb_fx_*_adapter.py` 全部零改动；
    - 仅新增 `tests/test_rmb_fx_real_origin_calibration.py` 共 **10 条** `test_d8_calib_*` 执行器离线合成单测；
    - 精确计数：`tests/test_rmb_fx_*.py` = **428**（`418 + 10`），全量 `tests/` = **453**（`443 + 10`）。
  - **分支 2（有适配器源码最小通用修复：仅实盘真实原件触发）**：
    - 保留 `tests/test_rmb_fx_real_origin_calibration.py` 的 **10 条** `test_d8_calib_*`；
    - 每项真实触发的适配器修复，在**对应** `tests/test_rmb_fx_{fx,safe,macro,onoffshore}_adapter.py` 文件末尾追加 `1–2` 条纯合成回归测试（命名 `test_d8_fix_<adapter>_<defect>`；若为 `adapter_base.py` 通用修复则追加至 `tests/test_rmb_fx_fx_adapter.py` 末尾，既有断言零改动）；记实际触发新增回归条数为 $K \ge 1$；
    - 精确计数：`tests/test_rmb_fx_*.py` = **`428 + K`**（`418 + 10 + K`），全量 `tests/` = **`453 + K`**（`443 + 10 + K`）。

### 3.5 D8-5：`redistribution_allowed=false` 材料的最小证据字段与留痕规则

- **唯一裁决**：
  1. **只读内存消费红线**：仅在容器 `:ro` 卷内读取字节，严禁向 stdout/stderr、`calibration_summary.json`、`calibration_summary.md`、`report.md`、测试文件或仓库内任何路径写入原件正文片段、原始行明细或解析后的逐行业务数据。
  2. **最小证据字段白名单（仅允许以下 14 项脱敏聚合字段入表/入 JSON）**：
     1. `artifact_id`（匿名 ID）
     2. `family`（10 子族枚举）
     3. `redistribution_allowed`（`false`）
     4. `byte_size`（字节数）
     5. `raw_sha256`（64 位小写 hex）
     6. `hash_unchanged`（`true`/`false`，前后 SHA-256 与字节数均一致）
     7. `period_coverage`（`"YYYY-MM-DD..YYYY-MM-DD"`）
     8. `availability_basis` 与 `provenance_tier`（`verifiable_source` / `synthetic_fixture` / `n/a`）
     9. `status`（`PASS` / `PASS_WITH_EXPLAINED_ROUNDING` / `FAIL` / `BLOCKED`）
     10. `blocked_or_error_code`（`null` 或受控 `CALIB_*`/`ADAPTER_*` 错码，禁止拼入原件正文片段）
     11. `row_count` 与 `unique_logical_key_count`
     12. `status_distribution`（`{"reported": int, "withdrawn": int, "suppressed": int, "missing": int}`）
     13. `reconciliation_summary`（`{"checked_groups": int, "hard_pass_groups": int, "max_abs_diff_mn": float | null, "diff_classification": str}`）
     14. `headline_check_summary`（`{"checked_count": int, "matched_count": int, "max_abs_diff": float | null, "all_matched": bool}`；当 `redistribution_allowed=false` 时**严禁**输出每条 headline 的 `expected_value`/`actual_value` 原值明细，仅输出脱敏聚合通过数与最大绝对差值量级）。

---

## 4. Part A 精确设计（`scripts/rmb_fx_real_origin_calibrate.py`）

### 4.1 依赖边界与离线/只读自检

- **允许导入**：仅 Python 标准库、`duckdb`（已冻结于 `requirements.txt`）、`src.domains.rmb_fx` 的契约/适配器/只读层模块（`contracts`、`adapter_base`、`fx_adapter`、`safe_adapter`、`macro_adapter`、`onoffshore_adapter`、`fx_monthly`、`safe_view`、`monthly`、`yield_spread`、`view.ViewStore` 仅用 `load`/`conn` 绝不调用 `select_as_of`、`workspace_views`、`versioning`）。
- **硬禁止导入与调用（代码内自检 + 单测 AST 断言双重守卫）**：
  - 严禁导入报告层：`src.domains.rmb_fx.report_snapshot`、`src.domains.rmb_fx.renderer`、`src.domains.rmb_fx.policy_events`；
  - 严禁导入网络库：`httpx`、`urllib.request`、`http.client`、`socket`、`requests`、`aiohttp`；
  - 严禁调用已废弃的 `ViewStore.select_as_of`；
  - 输出目录安全守卫：解析 `output_dir.resolve()`，拒绝指向 `input_dir` 及其子目录、拒绝指向 `/data/canonical` 或 `/data/raw`、拒绝指向仓库 `src/` 或 `tests/` 目录。

### 4.2 CLI 与公开函数签名

```python
CALIB_SCHEMA_VERSION = "d8-manifest-v1"
ALLOWED_FAMILIES: tuple[str, ...] = (
    "fx_cfets", "fx_bilateral", "fx_calendar",
    "safe_crossborder", "safe_conversion",
    "macro_series", "macro_observation",
    "yield_daily", "yield_calendar",
    "onoffshore_quote",
)
FIVE_FAMILY_GROUPS: dict[str, tuple[str, ...]] = {
    "fx": ("fx_cfets", "fx_bilateral", "fx_calendar"),
    "safe": ("safe_crossborder", "safe_conversion"),
    "macro": ("macro_series", "macro_observation"),
    "yield": ("yield_daily", "yield_calendar"),
    "onoffshore": ("onoffshore_quote",),
}

def scan_sensitive_text(text: str) -> list[str]: ...
def detect_unsupported_binary(path: Path, media_type: str, sample_bytes: bytes) -> str | None: ...
def build_sanitized_raw_uri(family: str, rel_file_name: str) -> str: ...
def load_and_validate_manifest(input_dir: Path, manifest_path: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]: ...
def snapshot_file_digests(input_dir: Path, entries: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, str]]: ...
def assert_origins_unchanged(
    pre: Mapping[str, tuple[int, str]],
    post: Mapping[str, tuple[int, str]],
) -> dict[str, bool]: ...
def run_calibration(
    input_dir: Path | None,
    *,
    manifest_path: Path | None = None,
    output_dir: Path,
    as_of: datetime | None = None,
) -> dict[str, Any]: ...
def render_summary_markdown(report: Mapping[str, Any]) -> str: ...
def main(argv: Sequence[str] | None = None) -> int: ...
```

- **CLI 参数**：
  - `--input-dir PATH`（可选；缺省读 `RMB_FX_REAL_ORIGIN_DIR`）
  - `--manifest PATH`（可选；缺省读 `RMB_FX_REAL_ORIGIN_MANIFEST`，再缺省 `<input-dir>/manifest.json`）
  - `--output-dir PATH`（必填；临时 Parquet 批次写入 `<output-dir>/tmp_batches/`，脱敏摘要默认写入 `<output-dir>/calibration_summary.json` 与 `<output-dir>/calibration_summary.md`）
  - `--as-of ISO8601`（可选，带显式时区偏移；缺省取全部有效 `Release.available_at` 最大值）
  - `--json-out PATH` / `--md-out PATH`（可选，覆盖默认摘要落盘文件名，仍须受输出目录守卫约束）
- **CLI 退出码**：
  - `0`：全部已提供原件为 `PASS` / `PASS_WITH_EXPLAINED_ROUNDING`，0 `FAIL`、0 `BLOCKED`，且已校验原件数 $\ge 1$；
  - `2`：发生整轮或任意文件级 `BLOCKED`（含缺输入目录、缺清单、清单非法/空、缺文件、篡改、0 字节、符号链接逃逸、不支持二进制、疑似秘密）；
  - `1`：前置校验无 `BLOCKED`，但存在至少 1 个 `FAIL`（解析失败、勾稽超可解释尾差、headline 失败、后置哈希变化等）。

### 4.3 严格 9 步校验顺序

1. **边界自检**：校验 `output_dir` 不与 `input_dir` / 生产目录 / 仓库源码重叠；创建 `output_dir` 与 `output_dir / "tmp_batches"`。
2. **输入目录检查**：`input_dir is None` 或非可读目录 → 立即返回整轮 `BLOCKED`（`CALIB_INPUT_DIR_MISSING`），全部 5 大族标 `UNVERIFIED`。
3. **清单文件存在性与读取**：检查 `manifest_path` 存在、防符号链接逃逸（若位于 `input_dir` 内）、非空、严格 UTF-8 JSON 解析（`parse_constant` 拒绝 `NaN`/`Infinity`）→ 失败即整轮 `BLOCKED`（`CALIB_MANIFEST_MISSING` / `CALIB_MANIFEST_INVALID`）。
4. **清单脱敏/疑似秘密扫描**：调用 `scan_sensitive_text(manifest_raw_text)`（与 `check_redaction` 5 类正则 + `Bearer`/私钥块等价；敏感正则采用字符类/分段构造确保脚本自身通过 `check_redaction == []`）→ 命中即整轮 `BLOCKED`（`CALIB_SECRET_OR_PII_DETECTED`）。
5. **清单顶层 Schema 校验**：校验 `schema_version == "d8-manifest-v1"`、带偏移 `generated_at`、非空脱敏 `operator`、`artifacts` 为非空列表 → 失败即整轮 `BLOCKED`（`CALIB_MANIFEST_INVALID` / `CALIB_MANIFEST_EMPTY`）。
6. **逐条目元数据校验**：校验 15 项必填字段、类型、`artifact_id` 唯一性、`family` 枚举、`redistribution_allowed` 原生 `bool`、`source_timezone`（`ZoneInfo`）、`availability_basis` 与三类时点互斥、`period_start <= period_end`、以及 `build_sanitized_raw_uri` 通过 `adapter_base._validate_raw_uri` → 单条失败标该条 `BLOCKED`（`CALIB_MANIFEST_INVALID` / `CALIB_RAW_URI_INVALID` / `CALIB_RELEASE_METADATA_INVALID`）。
7. **逐条目物理安全与前哈希快照**：防符号链接逃逸（`archive_root=input_dir`）→ 存在且为常规文件 → 非 0 字节 → 实测 `byte_size == entry["byte_size"]` → 实测 `raw_sha256 == entry["raw_sha256"]` → `detect_unsupported_binary` 检查（MIME / 扩展名 / 魔数 / NUL）→ 记录 `pre_digests[artifact_id] = (byte_size, actual_sha)`。
8. **逐族真实解析、临时批次发布与只读回放校验**：仅对通过第 6–7 步的条目，按 §5 逐族调用真实 `adapter_base` + D6a–D6d 解析与只读 Store 勾稽（全部临时批次仅写入 `output_dir / "tmp_batches"`），捕获所有 `AdapterError`/`GateError`/`ViewError` 并映射脱敏记录（不回显原文行）。
9. **原件后哈希零改动断言与确定性脱敏输出**：对全部已快照原件重新计算 `post_digests`，逐条断言 `pre == post`（任一失配判 `FAIL: CALIB_ORIGIN_MUTATED`）；按稳定顺序（`family_groups` 固定 5 族序、`artifacts` 按 `(family, artifact_id)` 升序、`blocked_records` 按 `(scope, family or "", artifact_id or "", blocked_code)` 升序）序列化 JSON（`sort_keys=True, ensure_ascii=False, allow_nan=False`）与 Markdown；落盘前用 `scan_sensitive_text` 二次复检输出文本确保 `[]`。

### 4.4 BLOCKED / 失败状态码完整清单

全部 `CALIB_*` 状态码定义在 **`scripts/rmb_fx_real_origin_calibrate.py` 顶层**（不进入 `src/domains/rmb_fx/`，因此**不影响** `scan_error_codes_ast(SRC_DIR)` 的 220 个领域错码与附录 A，且不含任何 `check_redaction` 敏感模式）：

| 状态码 | 归属状态 | 触发条件 | 对应复用 `adapter_base` 错码 |
|---|---|---|---|
| `CALIB_INPUT_DIR_MISSING` | `BLOCKED`（run） | 未提供 `--input-dir`/`RMB_FX_REAL_ORIGIN_DIR` 或目录不存在/不可读 | — |
| `CALIB_MANIFEST_MISSING` | `BLOCKED`（run） | 清单文件不存在或不可读 | — |
| `CALIB_MANIFEST_INVALID` | `BLOCKED`（run/artifact） | JSON 损坏、含 NaN/Inf、`schema_version` 不符、必填字段缺失或类型非法（含 `redistribution_allowed` 非原生 bool） | — |
| `CALIB_MANIFEST_EMPTY` | `BLOCKED`（run） | `artifacts` 为空数组 `[]` | — |
| `CALIB_SECRET_OR_PII_DETECTED` | `BLOCKED`（run/artifact） | 清单或元数据命中私网 IP/宿主机私有路径/个人邮箱/凭据令牌/私钥/废弃路径 | — |
| `CALIB_SYMLINK_ESCAPE` | `BLOCKED`（artifact） | `file_name` 含 `..` 或符号链接指向 `input_dir` 之外 | `CODE_ADAPTER_SYMLINK_ESCAPE` |
| `CALIB_RAW_MISSING` | `BLOCKED`（artifact） | 清单登记原件不存在或非文件 | `CODE_ADAPTER_RAW_MISSING` |
| `CALIB_RAW_EMPTY` | `BLOCKED`（artifact） | 原件实测 0 字节 | `CODE_ADAPTER_RAW_EMPTY` |
| `CALIB_BYTE_SIZE_MISMATCH` | `BLOCKED`（artifact） | 原件实测字节数与清单 `byte_size` 不一致 | — |
| `CALIB_RAW_HASH_MISMATCH` | `BLOCKED`（artifact） | 原件实测 SHA-256 与清单 `raw_sha256` 不一致 | `CODE_ADAPTER_RAW_HASH_MISMATCH` |
| `CALIB_RAW_URI_INVALID` | `BLOCKED`（artifact） | 派生脱敏逻辑 URI 未通过 `adapter_base._validate_raw_uri` | `CODE_ADAPTER_RAW_URI_INVALID` |
| `CALIB_UNSUPPORTED_BINARY_FORMAT` | `BLOCKED`（artifact） | 原件为 `.pdf`/`.xlsx`/`.xls`/`.docx`/`.zip`、非文本 MIME、命中二进制魔数或含 NUL 字节 | 补充于 `CODE_ADAPTER_FORMAT_UNSUPPORTED` |
| `CALIB_RELEASE_METADATA_INVALID` | `BLOCKED`（artifact） | `availability_basis` 时点互斥失败、`source_timezone` 非法或 `build_release_from_artifact` 拒绝 | `CODE_ADAPTER_RELEASE_INVALID` |
| `CALIB_ORIGIN_MUTATED` | `FAIL`（artifact） | 校准前后原件 `byte_size` 或 `raw_sha256` 发生任何变化 | — |

### 4.5 离线只读可运行容器命令

```bash
REAL_ORIGIN_DIR="<USER_PROVIDED_READONLY_DIR>"
CALIB_OUT_DIR="$(mktemp -d)"
set +e
docker run --rm --network none \
  -v "$PWD":/workspace:ro \
  -v "$REAL_ORIGIN_DIR":/real-origin:ro \
  -v "$CALIB_OUT_DIR":/calib-out:rw \
  -w /workspace \
  -e HOME=/tmp \
  -e PYTHONPATH=/workspace \
  -e PYTHONDONTWRITEBYTECODE=1 \
  local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  python3 scripts/rmb_fx_real_origin_calibrate.py \
    --input-dir /real-origin \
    --output-dir /calib-out
CALIB_RC=$?
echo "CALIB_EXIT=$CALIB_RC"
```

---

## 5. Part B 五大族逐族实盘校准方案与前置阻塞裁决

### 5.1 通用校验项（全部已提供族必检）

1. **读取与发布元数据**：`adapter_base.read_raw_artifact(..., raw_uri=..., media_type=..., expected_raw_sha256=..., archive_root=input_dir)` + `adapter_base.build_release_from_artifact(...)` + `compute_content_signature` + `dedup_decision`（二次自检同哈希同载荷返回 `DEDUP_DUPLICATE`）。
2. **行数、主键与期间覆盖**：统计解析总行数、唯一逻辑键数、实测最小/最大日期与清单 `period_start..period_end` 对照；断言全部行 `source_locator` 非空且具物理行/索引格式（`csv:row=` / `json:records[` / `text:line=` / `html:text:line=`）。
3. **状态分布**：统计 `reported` / `withdrawn` / `suppressed` / `missing`；确认非 `reported` 行 `value`（或双金额列）恒为 `None`，绝不以 `0` 填充。
4. **单位与口径追溯**：核验白名单零静默换算及 `original_unit`/`conversion_basis` 完整。
5. **版本红线**：若真实原件含多版本/修订/撤回则实盘验证同刻异载荷 Fail-Closed 与撤回不复活；若真实原件仅单版，在报告中如实标注「真实原件仅单版（多版本/撤回红线由既有 443 条合成回归守卫）」。
6. **Headline 对照**：若清单条目附 `headlines`，将解析值或临时只读 Store 派生值与官方摘要对比；`redistribution_allowed=false` 时严格遵循 D8-5 仅输出聚合通过数与 `max_abs_diff` 量级。

### 5.2 分族真实 API 与专项验收矩阵

| 族 | 子族 (`family`) | 调用的真实解析 / 发布 / 只读 API（实读源码出处） | 必检字段、等式与专项断言 |
|---|---|---|---|
| **族 1：FX** | `fx_cfets`、`fx_bilateral`、`fx_calendar` | `fx_adapter.parse_cfets_index_announcement` (`L472`)、`parse_fx_bilateral_archive` (`L563`)、`parse_trading_calendar_archive(..., require_verifiable=True)` (`L673`)、`publish_fx_archive_batches` (`L746`)；只读回放 `fx_monthly.FxStore.load` (`L157`) / `compute_mom` (`L500`) / `provenance_table` (`L447`) / `classify_provenance` (`L54`) | CFETS：`observed_date`、`value > 0`、`official_mom_pct`（正/负/持平=0.0）、`quote_direction is None`、`time_basis is None`；双边：`fx.usd_cny`（`16:30 CST closing` / `cal-cny-2026`）、`fx.usd_cnh`（`17:00 HKT closing` / `cal-cnh-2026`）；日历：`require_verifiable=True` 且覆盖观测月；若提供连续 ≥2 月则在临时 `FxStore` 计算 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct`（留痕带符号、不设硬阈值）与 `classify_provenance` 分档（如使用 `first_seen` 如实记录按现行代码归 `synthetic_fixture`） |
| **族 2：SAFE** | `safe_crossborder`、`safe_conversion` | `safe_adapter.parse_safe_crossborder_archive` (`L322`)、`parse_safe_conversion_archive` (`L392`)、`check_safe_scope_reconciliation(..., tolerance_mn=0.01)` (`L577`)、`check_safe_subitem_reconciliation(..., tolerance_mn=0.01)` (`L501`)、`publish_safe_archive_batches` (`L650`)；只读回放 `safe_view.SafeStore.load` (`L73`) / `monthly_net` (`L253`) / `rolling_net_3m` (`L406`) | 仅落原始双金额列（`income_mn`/`expenditure_mn`、`settlement_mn`/`sale_mn`），无派生净额；`original_unit`/`conversion_basis` 可追溯；银行结售汇逐月核验三口径硬勾稽 `customer + bank_self == all`（双列）与分项 `sum(children) == parent`（当清单提供 `subitem_rules`），按 D8-3 双层判定记录默认 `0.01 mn` 硬通过率、`max_abs_diff_mn` 与是否属可解释舍入尾差；核验 `scope="customer"` 与 `scope="all"` 分离、无「净收款减净结汇」派生；若连续 ≥3 月在临时 `SafeStore` 验证 `rolling_net_3m` |
| **族 3：宏观** | `macro_series`、`macro_observation` | `macro_adapter.parse_macro_series_archive` (`L274`)、`parse_macro_observation_archive(..., series_catalog=...)` (`L369`)、`publish_macro_archive_batches` (`L610`)；只读回放 `view.ViewStore.load` (`L124`, **禁调用 `select_as_of`**) + `monthly.MonthlyReport`（`get` `L279`、`get_step_rate` `L364`、`get_jan_feb_combined` `L450`、`get_with_prior_reference` `L626`）与 `workspace_views.WorkspaceViews.build_macro_observations` (`L395`) / `query_macro_observations_as_of` (`L571`) | `macro.series` 12 列必填与四枚举合法；`macro.observation` 严格对齐 `series_catalog` 频度期间形状（`M` 整月、`Q` 整季、`D` 三等式、`E` `period_start == period_end`）及 `MACRO_UNIT_ALIASES` 零静默换算；若含 `[YYYY-01-01, YYYY-02-28/29]` 合并累计期，经 `MonthlyReport.get_jan_feb_combined` 与 `MonthlyReport.get(..., date(Y,2,1))` 验证零串读；若含 `E` 频政策利率，经 `get_step_rate` 验证两段式阶梯、撤回不复活与屏蔽不回退 |
| **族 4：10Y / 债市日历** | `yield_daily`、`yield_calendar` | `macro_adapter.parse_yield_daily_archive(..., allowed_series=DEFAULT_YIELD_SERIES)` (`L466`)、`parse_yield_calendar_archive(..., require_verifiable=True, allowed_series=DEFAULT_YIELD_SERIES)` (`L543`)、`publish_macro_archive_batches` (`L610`)；只读回放 `yield_spread.YieldSpreadStore.load` (`L139`) / `common_observation_date` (`L324`) / `monthly_spread` (`L432`) / `compute_spread_change` (`L539`) | 序列与日历对齐冻结 SSOT：`yield.cn_10y` / `yield.us_10y` 与 `cal-cn-bond-2026` / `cal-us-tsy-2026`；强制日频三等式 `period_start == period_end == observation_date`（拒月均行）；单位仅接受 `YIELD_PCT_UNIT_ALIASES`（严禁 `bp`/小数静默换算）；在临时 `YieldSpreadStore` 验证仅共同观测日派生 `spread_bp = (CN - US) * 100`（绝不跨日拼值） |
| **族 5：同刻在岸/离岸** | `onoffshore_quote` | `onoffshore_adapter.parse_onoffshore_quote_archive` (`L260`)、`publish_onoffshore_archive_batches` (`L360`)、`compute_onoffshore_spread` (`L451`)、`OnOffshoreSpreadStore`（`load` `L599`、`list_common_instants` `L673`、`spread_at` `L697`、`spreads_in_window` `L710`） | 仅落单侧 10 字段 `fx.price_intraday`（不落派生价差）；显式偏移 `quote_timestamp` 与 IANA `quote_timezone` 一致（含 DST）并准确归一 `sampled_at_utc`；`compute_onoffshore_spread` 与 `OnOffshoreSpreadStore` 强制 `onshore.sampled_at_utc == offshore.sampled_at_utc`、`cny_per_usd`、`usd_cnh - usd_cny`（`pips`），错刻拒绝派生；验证同 `available_at` 异载荷抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`、撤回/屏蔽不复活；确认绝不接入报告层 |

### 5.3 差异三级分类规则

1. **一级·可解释差异**：官方公布小数位舍入尾差（如 SAFE `0.01 mn < diff <= Delta_round`）、CFETS 点位重算与官方公告环比的正常留痕尾差、官方口径说明/修订差——定量记账、**不放宽适配器默认硬阈值**。
2. **二级·适配器最小通用缺陷**：仅限 5 个 D6a–D6d 适配器可解、不改业务口径且不触犯既有 443 条断言的通用格式问题（UTF-8 BOM、CFETS 铬区/显式标签多日期、标准千分位逗号、不冲突的恒等单位别名等）——进入 Part C 修复评估并配合成回归测试。
3. **三级·越界阻塞项**：需修改冻结 15 模块、`RELEASE_GATE_TABLE_V1`、契约/门禁/报告层，或需新增第三方解析依赖（如二进制 `.xlsx`/`.pdf`），或与既有 443 条冻结断言冲突的问题（如数值带 `%`）——**严禁越界修改**，登记为阻塞项待另案立项。

### 5.4 未提供族「未验证」与整轮 `BLOCKED` 判定边界

- **部分提供（1–4 族有真实原件，其余未提供）**：已提供族逐项实盘校验；未提供族在 `family_summary` 中固定记 `UNVERIFIED`（「**未验证**」），不计入通过数，若已提供族均无 `BLOCKED`/`FAIL` 则执行器退出码为 `0`，但 `report.md` 结论须明确写为「部分族实盘校准完成，未提供族仍未验证」。
- **全部未提供或前置条件不满足（无输入目录 / 缺清单 / 空 `artifacts` / 任意条目 `BLOCKED`）**：执行器退出码 **`2`**，整体记 **`BLOCKED`**；所有未校验族标「**未验证**」。

### 5.5 核心裁决：真实原件未提供时的本轮执行与交付边界（实施前置阻塞）

- **唯一裁决**：鉴于真实原件当前**不在仓库内**，且本轮严禁外网抓取/下载或用合成样本冒充实盘：
  1. 执行方启动实施时，**先核查**用户侧是否已在运行环境提供受控只读真实原件目录（`$RMB_FX_REAL_ORIGIN_DIR` 或用户指定路径）。
  2. **若已提供**：完整执行 Part A + Part B（已提供族实盘、未提供族标「未验证」）+ Part C（仅对真实触发缺陷做最小修复并补合成回归）。
  3. **若未提供（实施前置阻塞）**：**无需空转阻塞整个代码交付，也不得编造任何真实数据**；按 **D8-4 分支 1（零适配器源码修改）**先交付可复用、可审计的 D8 离线校准基础设施并如实以 `BLOCKED` 记账：
     - 交付 `scripts/rmb_fx_real_origin_calibrate.py`（Part A 只读离线执行器）；
     - 交付 `tests/test_rmb_fx_real_origin_calibration.py`（10 条 `test_d8_calib_*` 离线合成单测，计数 `428 / 453`）；
     - 在 `--network none` 冻结镜像内对缺失输入目录实跑一次执行器，捕获真实 `EXIT=2` 与 `CALIB_INPUT_DIR_MISSING` 产出脱敏 `calibration_summary.json`；
     - `src/domains/rmb_fx/` 全部 20 模块与 `docs/spec/unified_spec_v1_1.md` **零改动**；
     - 在 `report.md` 中**如实声明**：
       - 本轮实盘校准状态为 **`BLOCKED（实施前置阻塞：用户侧未提供仓外真实原件）`**；
       - 全部 5 大族（FX / SAFE / 宏观 / 10Y 与债市日历 / 同刻在岸离岸）均标注「**未验证**」；
       - AC-2（真实原件前后哈希）、AC-5（逐族实盘验收）、AC-6（真实原件 headline 对照与实盘差异分级）如实标注 **`BLOCKED / 未验证（待用户提供仓外真实原件后补跑）`**；
       - 明确声明 **D8 实盘校准尚未闭环，不构成 D9/D10 授权前置条件满足**。

---

## 6. Part C 最小通用修复边界与合成测试设计

### 6.1 允许改动的 5 个适配器函数边界（仅分支 2 真实触发时启用）

| 适配器模块 | 允许改动的具体函数 / 常量与现行行号 | 允许的最小通用修复 | 不可触碰的既有冻结红线 |
|---|---|---|---|
| `adapter_base.py` | 仅辅助校验（`read_raw_artifact` `L108-161`） | 保持 14 个 `CODE_ADAPTER_*` 错码与 `_validate_raw_uri` 约束不变，不改语义、不新增错码 | 14 错码精确不变；`_validate_raw_uri` 拒绝私有路径与 `..` |
| `fx_adapter.py` | `_decode_utf8` (`L109-113`)、`_TextExtractor` (`L192-219`)、`_extract_observed_date` (`L234-261`)、`_csv_number` (`L542-554`) | HTML/TXT/JSON 升 `utf-8-sig`（真实中文编码时受控 `gb18030` 回退）；跳过 HTML `<header>`/`<footer>`/`<nav>` 与显式非观测日标签日期；严格三位分组千分位逗号清洗 | `test_rmb_fx_fx_adapter.py:387` 双正文公告日期仍抛 `CODE_ADAPTER_AMBIGUOUS_RECORD` |
| `safe_adapter.py` | `safe_amount_to_mn` (`L108-146`)、`_decode_utf8` (`L204-208`)、`SAFE_UNIT_FACTORS` (`L56-71`) | 严格三位分组千分位逗号清洗；JSON 升 `utf-8-sig`（及受控 `gb18030` 回退）；仅允许补充不与拒绝集冲突的官方恒等单位别名 | **严禁修改 `tolerance_mn=0.01`**（`L506,L580`）；严禁加入 `万元`/`元`/`eur_mn`/`billion usd`（`test_rmb_fx_safe_adapter.py:131,373-378`） |
| `macro_adapter.py` | `_decode` (`L135-139`)、`_parse_finite_float` (`L220-240`)、`YIELD_PCT_UNIT_ALIASES` (`L61-66`)、`MACRO_UNIT_ALIASES` (`L68-82`) | JSON 升 `utf-8-sig`；严格三位分组千分位逗号清洗；仅允许补充不与拒绝集冲突的恒等单位别名；10Y 序列外部代码映射在清单/归档层处理，保持 `DEFAULT_YIELD_SERIES = ("yield.cn_10y", "yield.us_10y")` 不变 | **严禁放开 `%` 清洗**（`test_rmb_fx_macro_adapter.py:396`）；严禁加入 `bp`/`bps`/`decimal`/`ratio`/`亿元`（`L297,376`） |
| `onoffshore_adapter.py` | `_decode` (`L95-99`)、`ONOFFSHORE_QUOTE_UNIT_ALIASES` (`L61-65`) | JSON 升 `utf-8-sig`；仅允许补充不与拒绝集冲突的恒等即期汇率单位别名 | **严禁放开 `%`**（`test_rmb_fx_onoffshore_adapter.py:283`）；严禁加入 `bp`/`pips`/`pct`/`万元`（`L259`）；绝不接入报告层 |

### 6.2 分支 2 合成回归测试放置与命名规范

- 仅当某项真实缺陷触发上述最小修复时，在对应 `tests/test_rmb_fx_{fx,safe,macro,onoffshore}_adapter.py` 文件末尾追加 `1–2` 条纯合成回归测试（命名 `test_d8_fix_<adapter>_<defect>`，如 `test_d8_fix_fx_cfets_header_footer_publish_date_disambiguation`、`test_d8_fix_safe_thousands_comma_and_malformed_comma_rejected`、`test_d8_fix_macro_thousands_comma_keeps_pct_rejected`、`test_d8_fix_utf8_bom_json_html_decoding`）。
- 每条回归测试必须：① 仅用脱敏合成构造字节（严禁真实原件）；② 正向断言修复后解析通过且数值精确；③ 负向断言非法变体（如双正文公告日、畸形逗号 `"1,2"`、`2.15%`、超 `0.01 mn` 硬阈值）仍按既有错码 Fail-Closed；④ 在负向对照 A 回退源码至 `a1ec01c1` 时 100% 精准失败。

### 6.3 校准执行器自身离线单测（`tests/test_rmb_fx_real_origin_calibration.py`，10 条 `test_d8_calib_*`）

本文件顶层**延迟导入** `scripts/rmb_fx_real_origin_calibrate.py`（通过内部辅助 `_calib()`），确保在负向对照 A 删除脚本时 **0 collection error**；且禁用 `@pytest.fixture` 语法糖（若需 fixture 使用 `pytest.fixture(...)(fn)`，规避 diff 行首触发 `check_redaction` 邮箱误报）：

| # | 用例名 | 覆盖场景与精确断言 |
|---:|---|---|
| 1 | `test_d8_calib_all_five_families_synthetic_end_to_end_and_hash_unchanged` | 在 `tmp_path` 构造覆盖全部 5 大族（10 子族）的合成只读输入与 `manifest.json`（含 SAFE 三口径、宏观 M/E/1–2 月合并期、10Y 日频与债市日历、同刻在岸离岸报价、CFETS 公告及 `headlines`）→ 调 `run_calibration` → `overall_status == "PASS"`、5 族全部 `PASS`、全部条目 `hash_unchanged is True`、临时批次仅在 `output_dir/tmp_batches`、`input_dir` 文件列表与 SHA 零改动、输出 JSON 与 Markdown 经 `check_redaction` 返回 `[]` |
| 2 | `test_d8_calib_partial_families_marks_missing_groups_unverified` | 仅提供 FX + SAFE 两族合成归档 → `macro`/`yield`/`onoffshore` 三族固定标 `"UNVERIFIED"`（Markdown 显示「未验证」），不计入通过数 |
| 3 | `test_d8_calib_missing_dir_missing_manifest_empty_artifacts_blocked` | 分别传入不存在 `input_dir`、缺 `manifest.json`、非法 JSON/NaN、`artifacts: []` → `overall_status == "BLOCKED"`，精准命中 `CALIB_INPUT_DIR_MISSING` / `CALIB_MANIFEST_MISSING` / `CALIB_MANIFEST_INVALID` / `CALIB_MANIFEST_EMPTY`，CLI 退出码 `2` |
| 4 | `test_d8_calib_symlink_escape_zero_byte_size_and_hash_mismatch_blocked` | 分别构造指向 `input_dir` 外文件的符号链接、0 字节文件、字节数不符、SHA-256 不符、缺原件 → 逐条 `BLOCKED` 精准命中 `CALIB_SYMLINK_ESCAPE` / `CALIB_RAW_EMPTY` / `CALIB_BYTE_SIZE_MISMATCH` / `CALIB_RAW_HASH_MISMATCH` / `CALIB_RAW_MISSING`，CLI 退出码 `2` |
| 5 | `test_d8_calib_unsupported_binary_pdf_xlsx_and_nul_bytes_blocked` | 构造 `.pdf`（`%PDF-1.7`）、`.xlsx`（`PK\x03\x04`）与含 `\x00` 字节文件 → 绝不强解码、逐条 `BLOCKED: CALIB_UNSUPPORTED_BINARY_FORMAT`，CLI 退出码 `2` |
| 6 | `test_d8_calib_secret_and_private_path_in_manifest_blocked_without_echo` | 运行时分段拼接构造含私网 IP / 宿主机路径 / 令牌前缀的清单 → `BLOCKED: CALIB_SECRET_OR_PII_DETECTED`，且输出 JSON 与 Markdown **不回显**注入的秘密字符串、`check_redaction` 为 `[]` |
| 7 | `test_d8_calib_availability_basis_mutual_exclusion_and_sanitized_raw_uri` | 验证 `verified_timestamp` / `verified_date_only` / `first_seen` 三类合法组合与非法互斥（如 `verified_date_only` 混传 `published_at`、`first_seen` 中 `fetched_at < first_seen_at`、非法 `source_timezone`、`redistribution_allowed="false"` 字符串）→ 非法一律 `BLOCKED`；合法 `raw_uri` 形如 `file://real-origin/<family>/<file>` 通过 `_validate_raw_uri` |
| 8 | `test_d8_calib_safe_explained_rounding_vs_hard_fail_without_relaxing_adapter` | 构造两组 SAFE 三口径合成样本：组 A 以 `亿元`（2 位小数）公布产生 `diff = 1.0 mn`（`0.01 < 1.0 <= 1.5`）→ 适配器默认 `0.01` 硬校验仍抛错、执行器不改默认值并记 `PASS_WITH_EXPLAINED_ROUNDING` 且披露差值；组 B 产生 `diff = 5.0 mn > 1.5` → 判定 `FAIL`、CLI 退出码 `1` |
| 9 | `test_d8_calib_redistribution_false_minimal_evidence_zero_content_leak` | 构造 `redistribution_allowed=false` 归档（含独特标记文本与具体 headline 数值）→ 输出 JSON 与 Markdown 严格仅含 D8-5 14 项脱敏聚合字段，绝不出现原件正文标记文本或具体 `expected_value`/`actual_value` 原值明细 |
| 10 | `test_d8_calib_static_isolation_guards_and_output_dir_safety` | AST 静态检查 `scripts/rmb_fx_real_origin_calibrate.py`：零导入 `report_snapshot`/`renderer`/`policy_events`、零导入网络库（`httpx`/`urllib.request`/`socket`/`requests`）、零调用 `select_as_of`；验证 `output_dir` 指向 `input_dir` 内时拒绝写入；验证重复运行输出 JSON 确定性（同输入同字节） |

---

## 7. 测试计数预期、负向对照与规范同步条件

### 7.1 最终预期测试计数（按 D8-4 两分支精确对账）

| 分组 | 测试目标 | 起点基线 | 分支 1（零适配器修改） | 分支 2（真实触发 $K \ge 1$ 项修复） |
|---|---|---:|---:|---:|
| G1 | `tests/test_rmb_fx_policy_events.py` | 7 | 7 | 7 |
| G2 | `tests/test_rmb_fx_renderer.py` | 24 | 24 | 24 |
| G3 | `tests/test_rmb_fx_report_snapshot.py` | 39 | 39 | 39 |
| G4 | `test_rmb_fx_fx_monthly.py` + `monthly.py` + `parquet.py` | 71 | 71 | 71 |
| G5 | `tests/test_rmb_fx_spec_traceability.py` | 12 | 12 | 12 |
| G6 | `tests/test_rmb_fx_fx_adapter.py` | 19 | 19 | `19 + K_fx` |
| G7 | `tests/test_rmb_fx_safe_adapter.py` | 19 | 19 | `19 + K_safe` |
| G8 | `tests/test_rmb_fx_macro_adapter.py` | 18 | 18 | `18 + K_macro` |
| G9 | `tests/test_rmb_fx_onoffshore_adapter.py` | 16 | 16 | `16 + K_onoff` |
| SPEC1 | `tests/test_rmb_fx_safe_monthly.py` | 20 | 20 | 20 |
| SPEC2 | `tests/test_rmb_fx_workspace_views.py` | 12 | 12 | 12 |
| SPEC3 | `tests/test_rmb_fx_13m_replay.py` | 14 | 14 | 14 |
| **NEW** | `tests/test_rmb_fx_real_origin_calibration.py` | 0 | **10** | **10** |
| **G10** | `tests/test_rmb_fx_*.py` | 418 | **428** | **`428 + K`** |
| **G11** | `tests/` 全量 | 443 | **453** | **`453 + K`** |

（其中 $K = K_{\text{fx}} + K_{\text{safe}} + K_{\text{macro}} + K_{\text{onoff}}$，仅计真实原件触发修复对应的合成回归用例。）

### 7.2 负向对照 A & B（独立临时目录、显式 `$?`、禁止管道掩盖）

#### 负向对照 A（回退本轮代码至 `a1ec01c1`）

- **A1（必跑：回退校准执行器）**：复制当前实现快照到 `NEG_A1=$(mktemp -d)`，删除 `$NEG_A1/scripts/rmb_fx_real_origin_calibrate.py`，保留 `tests/test_rmb_fx_real_origin_calibration.py`；只读挂载进冻结镜像执行：
  ```bash
  set +e
  docker run --rm --network none \
    -v "$NEG_A1":/workspace:ro -w /workspace \
    -e HOME=/tmp -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 \
    local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
    pytest -q -p no:cacheprovider tests/test_rmb_fx_real_origin_calibration.py
  NEG_A1_RC=$?
  echo "NEG_A1_EXIT=$NEG_A1_RC"
  ```
  - **精确预期**：**`NEG_A1_EXIT=1`**，**`0 collection error`**，**`10 failed, 0 passed`**（全部 10 条 `test_d8_calib_*` 精准失败）。
- **A2（仅分支 2 必跑：回退本轮修改的适配器源码至 `a1ec01c1`）**：在独立副本 `NEG_A2=$(mktemp -d)` 中仅将修改过的 `src/domains/rmb_fx/*_adapter.py` / `adapter_base.py` 还原至 `a1ec01c1`，保留全部测试，执行：
  ```bash
  set +e
  docker run --rm --network none \
    -v "$NEG_A2":/workspace:ro -w /workspace \
    -e HOME=/tmp -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 \
    local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
    pytest -q -p no:cacheprovider -k test_d8_fix_ tests/test_rmb_fx_fx_adapter.py tests/test_rmb_fx_safe_adapter.py tests/test_rmb_fx_macro_adapter.py tests/test_rmb_fx_onoffshore_adapter.py
  NEG_A2_RC=$?
  echo "NEG_A2_EXIT=$NEG_A2_RC"
  ```
  - **精确预期**：**`NEG_A2_EXIT=1`**，**`0 collection error`**，**`$K failed, 0 passed`**。若分支 2 同步更新了 `docs/spec/unified_spec_v1_1.md` 行号，另建 `NEG_A3` 仅回退规范至 `a1ec01c1` 运行 `tests/test_rmb_fx_spec_traceability.py`，预期 **`NEG_A3_EXIT=1`**（精准失败 `test_d5_1_appendix_a_symbol_and_range_hits`）。

#### 负向对照 B（异常输入 / `BLOCKED` / 无原件分支真实 CLI 验证）

在冻结镜像 `--network none` 中分别执行（每条独立捕获 `$?`，不接管道）：

1. **B1（无真实原件 / 输入目录不存在）**：
   ```bash
   OUT_B1="$(mktemp -d)"
   set +e
   docker run --rm --network none \
     -v "$PWD":/workspace:ro -v "$OUT_B1":/calib-out:rw -w /workspace \
     -e HOME=/tmp -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 \
     local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
     python3 scripts/rmb_fx_real_origin_calibrate.py \
       --input-dir /nonexistent-real-origin \
       --output-dir /calib-out
   NEG_B1_RC=$?
   echo "NEG_B1_EXIT=$NEG_B1_RC"
   ```
   - **精确预期**：**`NEG_B1_EXIT=2`**；`$OUT_B1/calibration_summary.json` 中 `overall_status == "BLOCKED"`、`blocked_records[0]["blocked_code"] == "CALIB_INPUT_DIR_MISSING"`、5 大族全为 `"UNVERIFIED"`。
2. **B2（异常清单：哈希篡改 + 0 字节 + 伪 PDF 二进制）**：在独立临时输入目录 `IN_B2=$(mktemp -d)`（以 `:ro` 挂载）放入上述 3 类异常条目并运行执行器 → 预期 **`NEG_B2_EXIT=2`**，精确命中 `CALIB_RAW_HASH_MISMATCH` / `CALIB_RAW_EMPTY` / `CALIB_UNSUPPORTED_BINARY_FORMAT`。
3. **B3（载荷损坏触发适配器受控错码）**：在独立临时输入目录 `IN_B3=$(mktemp -d)`（以 `:ro` 挂载）放入哈希合法但业务字段非法（如 SAFE 负金额或 10Y 单位 `bp`）的归档 → 预期 **`NEG_B3_EXIT=1`**，`overall_status == "FAIL"`，输出精准记录 `ADAPTER_VALUE_INVALID` / `ADAPTER_BASIS_MISMATCH` 且零未捕获 traceback。

### 7.3 规范同步条件与附录 A 行号预期

- **分支 1（零适配器源码修改）**：`docs/spec/unified_spec_v1_1.md` **零改动**；附录 A 精确维持 **367 行**（`模块路径 20 / 对象与字段 32 / 枚举与常量 43 / 错码 220 / 公式与门禁 52`），`tests/test_rmb_fx_spec_traceability.py` 12/12 全绿且 `suggest_appendix_updates(...) == []`。
- **分支 2（有适配器源码最小通用修复）**：不新增 `src/domains/rmb_fx/` 模块、不新增错码常量（AST 错码仍为 **220**）；须同步更新 `docs/spec/unified_spec_v1_1.md` §8.3.x 登记 D8 实盘校准进展，并核对以下受改动适配器的既有附录 A 锚点是否下移（仅同步实际发生位移的模块）：
  - `adapter_base.py`（共 23 行：模块 1 / 对象 `RawArtifact:82-89` / 常量 `48-50` / 14 错码 `32-45` / 4 函数 `108, 170, 274, 306`）
  - `fx_adapter.py`（共 6 行：模块 1 / 对象 `FxPublishedBatches:736-743` / 4 函数 `472, 563, 673, 746`）
  - `safe_adapter.py`（共 10 行：模块 1 / 对象 `PublishedSafeBatches:640-647` / 2 常量 `56, 73` / 6 函数 `108, 322, 392, 501, 577, 650`）
  - `macro_adapter.py`（共 10 行：模块 1 / 对象 `PublishedMacroBatches:595-603` / 3 常量 `59, 61, 68` / 5 函数 `274, 369, 466, 543, 610`）
  - `onoffshore_adapter.py`（共 13 行：模块 1 / 2 对象 `347-353, 406-424` / 5 常量 `57, 60, 61, 66, 67` / 5 函数方法 `260, 360, 451, 697-708, 710-718`）
  - 更新后附录 A 总行数仍维持 **367**（若无新增公开常量/函数）且必须通过 `tests/test_rmb_fx_spec_traceability.py` 12/12 全绿与 `suggest_appendix_updates(SPEC_PATH, SRC_DIR) == []`。

---

## 8. 验收标准（严格沿用 AC-1 ~ AC-12）与交付治理

以下编号严格沿用 `request.md §5`，供 `report.md` 原样对账，不得重排或删改；**评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）**。

| AC 编号 | 验收项 | 精确 PASS / BLOCKED 判据 |
|---|---|---|
| **AC-1** | 授权边界与允许范围 | `git diff --name-only a1ec01c1..impl_sha` 仅落在 §2.1 允许路径；15 个冻结非适配器模块、`RELEASE_GATE_TABLE_V1`、`tests/test_rmb_fx_spec_traceability.py`、`tests/fixtures/`、既有 443 条断言、依赖/镜像/CI、历史 `.ai/tasks/` 与生产目录零改动；零真实原件入库 |
| **AC-2** | 仓外只读输入与原件哈希零改动 | 若用户侧已提供真实原件：全部原件位于仓外 `:ro` 目录并附合规 `manifest.json`，校准前后逐文件 SHA-256 与字节数 100% 一致；若未提供真实原件：如实标 **`BLOCKED / 未验证`** |
| **AC-3** | 异常输入 Fail-Closed `BLOCKED` | 缺目录/缺清单/空清单/缺原件/0 字节/字节数不符/SHA-256 不符/符号链接逃逸/不支持二进制/疑似秘密均输出精确 `CALIB_*` 阻塞码与退出码 `2`，绝不用合成样本冒充实盘 |
| **AC-4** | 离线校准执行器边界合规 | `scripts/rmb_fx_real_origin_calibrate.py` 在 `--network none` 冻结镜像可复现运行；零新增第三方依赖；AST 与运行期双重守卫不导入报告层、不导入网络库、不调用 `ViewStore.select_as_of`；临时产物仅落 `--output-dir` |
| **AC-5** | 逐族实盘验收与未提供族标注 | 全部已提供族完成 §5.1–§5.2 实盘解析、行数/期间、状态分布、单位可追溯、版本红线与专项勾稽；**未提供族明确标「未验证」且不计通过**（若全未提供则全部 5 族标「未验证」并记前置 `BLOCKED`） |
| **AC-6** | Headline 对照与差异分级 | 全部已提供族完成脱敏 headline 对照并按 §5.3 三级分类记账；未提供族明确标「未验证」 |
| **AC-7** | 最小通用修复与合成回归测试 | 分支 1 如实声明零适配器源码修改；分支 2 仅改 5 适配器内通用格式问题、不改业务口径与默认硬阈值、每项配 `test_d8_fix_*` 合成回归与修复前后对比 |
| **AC-8** | 既有测试零回归与计数精确对账 | 起点 `7/24/39/71/12/19/19/18/16/20/12/14/418/443` 全部零跳过零放宽通过；按 D8-4 精确对账至 `428 / 453`（分支 1）或 `428+K / 453+K`（分支 2） |
| **AC-9** | 负向对照独立验证 | 独立临时目录实跑 A1（`EXIT=1`, `10 failed, 0 passed, 0 errors`）、分支 2 时加跑 A2/A3、以及 B1（`EXIT=2`）/B2（`EXIT=2`）/B3（`EXIT=1`），均显式记录真实 `$?`、禁止管道掩盖 |
| **AC-10** | 条件规范同步与追踪全绿 | 分支 1 规范零改动；分支 2 同步正文 §8.3 与附录 A 位移行号；两侧均须 `tests/test_rmb_fx_spec_traceability.py` 12/12 全绿且 `suggest_appendix_updates(...) == []` |
| **AC-11** | 公开仓库脱敏零命中 | `check_redaction` 扫描全部新增/修改文件、`git diff a1ec01c1..HEAD`、`request.md`、`plan.md`、`report.md`、`calibration_summary.json` 全部返回 `[]`；对 `redistribution_allowed=false` 材料零正文与原始明细回显 |
| **AC-12** | 双绿门槛、诚实汇报与合并治理 | 本地隔离（冻结镜像、`--network none`、`:ro`）与 GitHub Actions 同 SHA 双绿；`impl_sha` 与 `report_sha` 提交拆分，作者 `hermes <hermes@local>`；`report.md` 严格沿用 AC-1..AC-12 且 CI 回填仅文末 append-only；经 `agy` 独立评审 `PASS` 与用户明确授权后以 **merge commit** 合入 `main`（禁 squash） |

### 8.1 交付与验证执行清单

1. **本地冻结镜像全量隔离验证**（每组单命令超时预算：快速专项 ≥ 300s，`renderer`/`report_snapshot` ≥ 420s，`test_rmb_fx_*.py` 与 `tests/` 全量 ≥ 900s）：
   ```bash
   docker run --rm --network none \
     -v "$PWD":/workspace:ro \
     -w /workspace \
     -e HOME=/tmp \
     -e PYTHONPATH=/workspace \
     -e PYTHONDONTWRITEBYTECODE=1 \
     local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
     pytest -q -p no:cacheprovider <target_tests>
   ```
   必跑顺序：`test_rmb_fx_spec_traceability.py` → `test_rmb_fx_real_origin_calibration.py` → 其余快速专项 → `renderer` / `report_snapshot` / 71 定向 → `tests/test_rmb_fx_*.py` → `tests/` 全量，同时打印 `python3 --version`、`duckdb.__version__`、`pytest.__version__`、`git rev-parse HEAD`、`suggest_appendix_updates(...)` 与 `check_redaction(...)` 实测结果。
2. **两段提交 + append-only 回填**：
   - **提交 1（`impl_sha`）**：含 `scripts/rmb_fx_real_origin_calibrate.py`、`tests/test_rmb_fx_real_origin_calibration.py`、分支 2 按需修改的适配器/回归测试/规范、以及 `.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/{request.md,plan.md,calibration_summary.json}`；在该 SHA 上跑完本地全量隔离测试与负向对照 A/B。
   - **提交 2（`report_sha`）**：仅新增 `.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/report.md`（确认 `impl_sha..report_sha` 之间非 `.ai/` 文件零改动）；推送分支 `feat/rmb-fx-real-origin-calibration` 并提 PR 至 `main` 触发 GitHub Actions。
   - **提交 3（CI 回填，append-only）**：Actions 跑绿后仅在 `report.md` 文末 append-only 追加云端实测证据，严禁原地修改正文与 AC 表；如触发新 CI 须待最新 `pr_head_sha` 同样跑绿。
3. **`report.md` 诚实汇报清单（无真实原件时必标「未验证」）**：
   - 明确记录是否检测到用户侧仓外真实原件；未提供时逐项写明 FX / SAFE / 宏观 / 10Y 与债市日历 / 同刻在岸离岸五大族为「**未验证**」，整轮实盘校准状态为 `BLOCKED（前置阻塞）`，绝不把合成执行器单测包装成实盘通过；
   - 如实说明本轮为分支 1（零适配器源码修改）还是分支 2（实盘触发修复）；
   - 合并至 `main` 须经 `agy` 独立评审 `PASS` 与用户明确授权，采用 **merge commit**（严禁 squash merge）。
