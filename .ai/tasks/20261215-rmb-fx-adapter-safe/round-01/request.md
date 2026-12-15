# 规划请求：Phase 1b SAFE 离线解析适配器（双表 + 单位换算 + 分项/口径硬勾稽）+ D6a 复审收口（Task D6b）

- **任务 ID**：`20261215-rmb-fx-adapter-safe`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `65b03a28cfc6b98795f968e9f07876cad3e8f061`（PR #17 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-adapter-safe` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 7 / `test_rmb_fx_renderer.py` 20 / `test_rmb_fx_report_snapshot.py` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_spec_traceability.py` 12 / `test_rmb_fx_fx_adapter.py` 16 / `test_rmb_fx_*.py` 327 / 全量 `tests/` 352
- **阶段与授权边界**：本任务为 **Phase 1b 第二任务（D6b）**，严格限定为**纯离线本地归档文件解析 → Canonical Parquet 批次发布 → 首个 `verifiable_source` 归类 `official v1` 正式月报端到端验收**。**严禁**外网抓取、禁止触碰生产数据目录或镜像、不新增第三方依赖，**不构成**线上抓取或生产变更授权。

---

## 1. 背景与目标拆分

D6a（PR #17）已落地离线适配器底座 `adapter_base.py` 与 `fx_adapter.py`，跑通了首个全 `verifiable_source` 的 `flash v1` 速览闭环。本轮按 `CFETS/FX（D6a）→ SAFE（D6b）→ 宏观与 10Y 利差（D6c）→ 同刻价差（D6d）` 路线推进，完成三块工作：

1. **Part A（SAFE 离线解析适配器）**：平铺新增 `src/domains/rmb_fx/safe_adapter.py`，复用 `adapter_base.py` 解析 SAFE 涉外收付款（`safe.crossborder_monthly`）与银行结售汇（`safe.fx_conversion_monthly`）离线 CSV/JSON 归档，完成受控单位换算（统一百万 `mn` + 留痕 `original_unit`/`conversion_basis`）、分项总分硬勾稽与「代客 + 银行自身 = 全口径」硬勾稽，并经既有 `publish_parquet_batch` 发布标准 Parquet 批次。
2. **Part B（首个全真源结构 `official v1` 端到端闭环）**：新增 `tests/test_rmb_fx_safe_adapter.py`，串联 `fx_adapter` + `safe_adapter` + `FxStore` + `SafeStore` + `build_report_snapshot(report_kind="official")` + `renderer`，在纯离线 `tmp_path` 归档样本上打通 2026-10 三大锚点、代客/银行自身/全口径分离与 `VERIFIED_DATE_ONLY`（11-16 阻断 / 11-17 放行）完整正式月报闭环。
3. **Part C（D6a 复审前两条 Suggestion 收口 + 规范同步）**：收口 D6a `review.md` 建议 1 与建议 2，并同步更新 `docs/spec/unified_spec_v1_1.md`（正文模块映射与附录 A 行号/错码），确保 `tests/test_rmb_fx_spec_traceability.py` 全绿。

---

## 2. 核心设计要求

### 2.1 Part A：`src/domains/rmb_fx/safe_adapter.py` — SAFE 离线归档适配器

仅使用 Python 标准库（`csv`, `json`, `math`, `dataclasses`, `datetime`, `types`, `pathlib` 等）及既有 `adapter_base.py`、`contracts.py`、`gates.py`、`parquet_batch.py`；严禁任何网络 I/O。

1. **新增受控错码（归入 `adapter_base.py` 顶层常量并导出）**：
   - `CODE_ADAPTER_RECONCILIATION_MISMATCH = "ADAPTER_RECONCILIATION_MISMATCH"`（用于分项总分或三口径加总硬勾稽不通过；其余错误继续复用 `adapter_base.py` 既有 13 个 `CODE_ADAPTER_*` 常量）。
2. **受控单位换算与留痕（`SAFE_UNIT_FACTORS` 只读 `MappingProxyType`）**：
   - 统一换算至百万单位（`cny_mn` / `usd_mn`），并在每条 Canonical 记录中强制写入非空 `original_unit` 与 `conversion_basis`：
     - 人民币亿元（如 `"亿元"` / `"yi_cny"`）：`currency="CNY"`, `factor=100.0`（例：`18162` 亿元 → `1816200.0` mn）；
     - 美元亿美元（如 `"亿美元"` / `"yi_usd"`）：`currency="USD"`, `factor=100.0`；
     - 人民币百万元（如 `"百万元"` / `"cny_mn"`）：`currency="CNY"`, `factor=1.0`；
     - 美元百万美元（如 `"百万美元"` / `"usd_mn"`）：`currency="USD"`, `factor=1.0`。
   - **Fail-Closed 门禁**：
     - 未登记单位或原始单位币种与行内 `currency` 列冲突 → 抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；
     - 换算前/后出现非有限浮点、`bool`、不可解析文本或**负数发生额**（SAFE 收入/支出、结汇/售汇原始双金额列须 `>= 0`）→ 抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；`-0.0` 归零为 `0.0`。
3. **双表离线解析器（支持 CSV 与 JSON 归档）**：
   - **`parse_safe_crossborder_archive(artifact, *, release_id, default_original_unit=None) -> tuple[SafeCrossborderMonthly, ...]`**：
     - 逐条校验必填键（`period_month`、`item`、`currency`、`scope`、`income`、`expenditure`；可选 `status` 默认 `reported`、`original_unit` 缺省取 `default_original_unit`）；
     - `period_month` 支持 `YYYY-MM` 或 `YYYY-MM-01`（非月初日期如 `2026-10-15` 拒绝报 `CODE_ADAPTER_DATE_OUT_OF_MONTH`）；
     - CSV 解析采用 `enumerate(reader, start=2)` 保证含空行时 `source_locator="csv:row=N"` 严格对齐物理行号；JSON 记为 `json:records[i]`；
     - 双金额列状态一致性：`reported` 须双列非空非负有限实数；`suppressed`/`withdrawn` 须双列均为空（单边缺失或带值一律报 `CODE_ADAPTER_VALUE_INVALID`）；
     - 重复逻辑键 `(period_month, item, currency, scope)` 报 `CODE_ADAPTER_DUPLICATE_RECORD`；
     - 逐行经 `gates.check_safe_crossborder_row(row)` 复核；**Canonical 仅存原始双金额列，绝不落盘净额**。
   - **`parse_safe_conversion_archive(artifact, *, release_id, default_original_unit=None) -> tuple[SafeFxConversionMonthly, ...]`**：
     - 逐条校验必填键（`period_month`、`item`、`scope`、`currency`、`settlement`、`sale`；可选 `status`、`original_unit`）；
     - `scope` 严格映射至 `contracts.Scope`（`customer` / `bank_self` / `all`），未知口径报 `CODE_ADAPTER_BASIS_MISMATCH`；
     - 重复逻辑键 `(period_month, item, scope, currency)` 报 `CODE_ADAPTER_DUPLICATE_RECORD`；
     - 逐行经 `gates.check_safe_conversion_row(row)` 复核。
4. **分项总分硬勾稽 & 三口径加总硬勾稽（严格遵守“仅口径一致且分项完整时硬校验”）**：
   - **`check_safe_subitem_reconciliation(rows, *, parent_item="total", child_items, tolerance_mn=0.01, require_complete=False)`**：
     - 按 `(period_month, scope, currency)` 分组，支持 `SafeCrossborderMonthly` 与 `SafeFxConversionMonthly`（同一调用不混表）；
     - 当某组内 `parent_item` 与全部 `child_items` 齐备且均为 `reported` 时，硬校验双列各自 `abs(sum(children) - parent) <= tolerance_mn`，超差抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)`；
     - 当分项不完整或存在非 `reported` 行时：默认跳过该组不误报；若 `require_complete=True` 则明确报错（由 `plan.md` 固化错码）。
   - **`check_safe_scope_reconciliation(conversion_rows, *, tolerance_mn=0.01, require_complete=False)`**：
     - 按 `(period_month, item, currency)` 分组；当 `Scope.CUSTOMER`、`Scope.BANK_SELF`、`Scope.ALL` 三者齐备且均为 `reported` 时，硬校验 `customer + bank_self == all`（结汇、售汇双列均在容差内一致），超差抛 `AdapterError(CODE_ADAPTER_RECONCILIATION_MISMATCH, ...)`；
     - 不完整时默认跳过，若 `require_complete=True` 明确报错。
5. **标准 Parquet 批次发布封装（`PublishedSafeBatches` + `publish_safe_archive_batches`）**：
   - 支持同时发布双表或仅发布单表（但 `crossborder_rows` 与 `conversion_rows` 不得同时为空，否则抛 `CODE_ADAPTER_VALUE_INVALID`）；
   - 复用与 `fx_adapter.publish_fx_archive_batches` 一致的 `batch_prefix` / 带时区 `published_at` 校验；
   - 按 `business_key()` 排序后依次调用既有 `publish_parquet_batch(...)` 发布 `core.release` → `safe.crossborder_monthly`（若非空）→ `safe.fx_conversion_monthly`（若非空），`PublishError` 原样透传。

### 2.2 Part B：端到端离线验收（`tests/test_rmb_fx_safe_adapter.py`）

全部用例命名 `test_d6b_*`、模块顶层仅导入标准库与 `pytest`（业务模块延迟导入以保证负向对照零 collection error），所有归档样本经 `tmp_path` 现场生成：
1. **双表 CSV/JSON 解析与单位换算边界**：
   - 验证 `亿元` → `cny_mn`（`×100`）、`亿美元` → `usd_mn`（`×100`）、原生 `cny_mn`/`usd_mn`（`×1`），校验 `original_unit` 与 `conversion_basis` 留痕；
   - 验证 CSV 中间含空行时 `csv:row=N` 严格对齐物理行号、JSON 后续记录缺键报 `CODE_ADAPTER_PARSE_FAILED`；
   - 验证非法单位/币种冲突（`BASIS_MISMATCH`）、未知 `scope`（`BASIS_MISMATCH`）、非月初日期（`DATE_OUT_OF_MONTH`）、负数/非有限/单边缺失/`withdrawn` 带值（`VALUE_INVALID`）、重复逻辑键（`DUPLICATE_RECORD`）。
2. **分项总分与三口径硬勾稽边界**：
   - 分项齐备且一致通过；分项总分超容差触发 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；分项不完整时默认不误报、`require_complete=True` 明确拦截；
   - `customer + bank_self == all` 一致通过、任一列超容差触发 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；
   - 同文件重抓经 `compute_content_signature` + `dedup_decision` 验证 `DEDUP_NEW` / `DEDUP_DUPLICATE` / 同哈希异载荷阻断。
3. **首个全真源结构 `official v1` 正式月报端到端闭环**：
   - 串联 `fx_adapter` + `safe_adapter` 发布 2026-09（基期）+ 2026-10（当期）批次：
     - CFETS `103.77 / +0.55%`；
     - SAFE 全口径结售汇原始单位 `亿元`：`18,162 / 14,465`（净结汇 `3,697` 亿元 / `369,700.00 mn`），并配自洽的代客 + 银行自身通过 `check_safe_scope_reconciliation`；
     - SAFE 代客涉外收付款原始单位 `亿元`：`51,330 / 46,160`（净收款 `5,170` 亿元 / `517,000.00 mn`），并配货物/服务/直接投资/证券投资分项通过 `check_safe_subitem_reconciliation`；
   - 使用真实 `AvailabilityBasis.VERIFIED_DATE_ONLY`（`published_date=2026-11-16`、`source_timezone="Asia/Shanghai"`）经 `build_release_from_artifact` 换算 `available_at=2026-11-17T00:00:00+08:00`：
     - 截面 `2026-11-16T18:00:00+08:00`：`flash v1` 就绪且 6/6 `verifiable_source`，`official v1` 阻断；
     - 截面 `2026-11-17T00:00:00+08:00`：`official v1` 就绪，经 `write_report_snapshot` → `verify_snapshot_inputs` → `render_report` → `write_rendered_report` → `verify_rendered_report` 全过；
     - 断言 `official v1` Markdown 含 `3,697.00 亿元`、`5,170.00 亿元`、代客主体（3.1）与全口径/银行自身对照（3.2）严格分离、禁止估算未结汇资金声明、零合成夹具警示、且离线重跑逐字节一致。

### 2.3 Part C：D6a 复审前两条 Suggestion 收口 + 规范 v1.1 同步

1. **`tests/test_rmb_fx_fx_adapter.py`（D6a 建议 1）**：
   - 删除 `_run_closed_loop` 未用变量 `related`，改为按各归档实际解析记录分别计算去重签名并以不同 `release_id` 重解析 `cfets_oct.html` 触发 `DEDUP_DUPLICATE`；
   - 将 T-15 的 `assert "-0.98%" in markdown or "0.98%" in markdown` 收紧为 `assert "-0.98%" in markdown`。
2. **`src/domains/rmb_fx/adapter_base.py` 与 `src/domains/rmb_fx/fx_adapter.py`（D6a 建议 2）**：
   - 删除 `adapter_base.py` 未用 `import dataclasses` 与 `fx_adapter.py` 未用 `PurePath`；
   - `fx_adapter.py` `_read_tabular` 改为 `enumerate(reader, start=2)` 使含空行 CSV 物理行号精确对齐；
   - `parse_fx_bilateral_archive` 与 `parse_trading_calendar_archive` 改为逐条检查 JSON 必填键（缺键统一报 `CODE_ADAPTER_PARSE_FAILED`）；
   - `_parse_cfets_text` 对多条同点位命中子句做环比一致性合并校验（矛盾报 `CODE_ADAPTER_AMBIGUOUS_RECORD`），并补对应精简回归测试。
3. **同步 `docs/spec/unified_spec_v1_1.md`**：
   - 正文 §2.2 / §2.3 / §8.3 补充 `safe_adapter.py`（模块数 `16 → 17`）；
   - 附录 A 登记 `safe_adapter.py`、新增错码 `CODE_ADAPTER_RECONCILIATION_MISMATCH`、新增对象/入口函数，并同步因 Part C 修改导致的 `adapter_base.py` / `fx_adapter.py` 行号，确保 `tests/test_rmb_fx_spec_traceability.py` 全绿且 `suggest_appendix_updates(...) == []`。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D6b-1（`SAFE_UNIT_FACTORS` 允许的原始单位别名集）**：明确受控别名（如 `亿元` / `yi_cny` / `100_mn_cny`、`亿美元` / `yi_usd` / `100_mn_usd`、`百万元` / `cny_mn`、`百万美元` / `usd_mn`）与大小写/空白归一化策略，严格保持未登记单位 Fail-Closed。
- **D6b-2（`require_complete=True` 缺分项/缺口径时的错码）**：建议缺必要分项或三口径不齐时复用 `CODE_ADAPTER_RECONCILIATION_MISMATCH`（在错误详情中写明缺失项），避免无谓膨胀错码表；请 `agy` 核定。
- **D6b-3（`safe.crossborder_monthly` 的 `scope` 校验边界）**：`contracts.py` 中 `SafeCrossborderMonthly.scope` 为非空 `str`（常见 `customer` / `all`），建议 `safe_adapter.py` 要求非空受控值（如 `{"customer", "bank_self", "all"}`）以与 `Scope` 对齐，不放行任意自由文本口径；请 `agy` 确认。

---

## 4. 允许改动范围与非目标

### 允许改动路径
- 新增：`src/domains/rmb_fx/safe_adapter.py`
- 最小修改：`src/domains/rmb_fx/adapter_base.py`（仅新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH` 与删除未用 `import dataclasses`）
- 最小修改：`src/domains/rmb_fx/fx_adapter.py`（仅收口 D6a 建议 2：删未用 `PurePath`、CSV 物理行号、JSON 逐条必填键、多子句环比一致性）
- 新增：`tests/test_rmb_fx_safe_adapter.py`
- 最小修改：`tests/test_rmb_fx_fx_adapter.py`（仅收口 D6a 建议 1 + 针对建议 2 的精简回归断言，禁止放宽既有 16 条）
- 同步更新：`docs/spec/unified_spec_v1_1.md`（正文模块映射、Phase 1b 进展与附录 A 对齐）
- 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-safe/`

### 明确非目标（禁止触碰）
- **禁止修改既有 14 个 Phase 1a 核心模块**（`contracts.py`, `gates.py`, `versioning.py`, `publish.py`, `parquet_batch.py`, `view.py`, `fx_monthly.py`, `safe_view.py`, `yield_spread.py`, `monthly.py`, `policy_events.py`, `report_snapshot.py`, `renderer.py`, `__init__.py` 全部零改动）。
- 禁止修改 `tests/` 下除 `test_rmb_fx_fx_adapter.py` 外的既有 26 个测试文件（含 `test_rmb_fx_spec_traceability.py` 零改动）。
- 禁止回改历史 `.ai/tasks/` 下任何已合并归档文档（含 D6a `report.md`）。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`、生产目录与 Docker 镜像；不含宏观/利差适配器（留 D6c）、同刻价差（留 D6d）与外网抓取。

---

## 5. 验收与治理要求

1. **负向对照**：
   - 对照 A（移除 `safe_adapter.py` 并回退 `adapter_base.py` 至 `65b03a28`）：`tests/test_rmb_fx_safe_adapter.py` 全部 `test_d6b_*` 精准失败（`NEGCTL_EXIT=1`，零 collection error、零跳过）；
   - 对照 B（回退 `fx_adapter.py` 至 `65b03a28`）：针对 D6a 建议 2 的新增回归用例精准失败；
   - 对照 C（回退 `docs/spec/unified_spec_v1_1.md` 至 `65b03a28`）：`tests/test_rmb_fx_spec_traceability.py` 精准失败（证明新模块/新错码/行号更新受 CI 护栏保护）。
2. **规范追踪 CI 全绿**：`tests/test_rmb_fx_spec_traceability.py` 零错误通过且 `suggest_appendix_updates(...) == []`。
3. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
4. **测试计数与零回归**：既有 `7 / 20 / 39 / 71 / 12 / 16 / 327 / 352` 全部通过并精确叠加新增用例，零跳过、零放宽既有断言。
5. **交付与脱敏纪律**：
   - `report.md` 验收表严格沿用 `plan.md` 原始 AC 编号，不合并、不重排；
   - **所有实现文件、`impl_diff` 以及本轮新产出的 `report.md` / `plan.md` / `request.md` 均须通过 `check_redaction` 零命中自检**（示例路径须转写，不出现连续私有路径前缀），作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。