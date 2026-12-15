# 实现报告：Phase 1b SAFE 离线解析适配器（双表 + 单位换算 + 分项/口径硬勾稽）+ D6a 复审收口（Task D6b）

- **任务 ID**：`20261215-rmb-fx-adapter-safe`（round-01，`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准 `base_sha`**：`65b03a28cfc6b98795f968e9f07876cad3e8f061`（main，PR #17 合并提交）
- **任务分支**：`feat/rmb-fx-adapter-safe` → `main`
- **实现提交 `impl_sha`**：`b2ab1b58baa268c6fdf65e7318ebfe4a39f21dd3`
- **执行方**：Hermes（按 `plan.md` 实施）；规划方：agy
- **隔离镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`）
- **依赖版本**：`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. `plan_decisions`（手写段）

| 决策 | 落地签名与行为 |
|---|---|
| **D6b-1** | `SAFE_UNIT_FACTORS: Mapping[str, tuple[str, float, str]] = MappingProxyType({...})`（`safe_adapter.py:56`），4 组共 14 个别名：`亿元`/`人民币亿元`/`yi_cny`/`100_mn_cny` → `("CNY", 100.0, "1 亿元 = 100 百万 CNY")`；`亿美元`/`yi_usd`/`100_mn_usd` → `("USD", 100.0, "1 亿美元 = 100 百万 USD")`；`百万元`/`人民币百万元`/`cny_mn`/`million cny` → `("CNY", 1.0, "1 百万元 = 1 百万 CNY")`；`百万美元`/`usd_mn`/`million usd` → `("USD", 1.0, "1 百万美元 = 1 百万 USD")`。查表键 `_normalize_unit_key`：首尾去空白 + 内部连续空白折叠为单空格 + 小写；未登记/空/非字符串 → `BASIS_MISMATCH`；`currency` 去空白大写后与 `expected_currency` 不一致 → `BASIS_MISMATCH`，空/非字符串 → `VALUE_INVALID`；金额拒 `bool`/`None`/空串/文本/NaN/Inf/负数/溢出 → `VALUE_INVALID`，`-0.0 → 0.0`；留痕字段落 `original_unit.strip()` 与稳定 `conversion_basis` 模板。 |
| **D6b-2** | `require_complete=True` 时缺分项/缺口径统一复用 `CODE_ADAPTER_RECONCILIATION_MISMATCH`；错误详情强制含分组键、`missing=[...]`、`non_reported=[...]`（子项表按 `(period_month, scope, currency)`，三口径表按 `(period_month, item, currency)`）。入参非法/混表/容差非法仍 `VALUE_INVALID`，同组重复项/口径 `DUPLICATE_RECORD`。 |
| **D6b-3** | `ALLOWED_CROSSBORDER_SCOPES: frozenset[str] = frozenset({"customer", "bank_self", "all"})`（`safe_adapter.py:73`，源出 `Scope` 枚举）；`scope` 非字符串或去空白为空 → `VALUE_INVALID`，不在集合内 → `BASIS_MISMATCH`；落盘时 `SafeCrossborderMonthly.scope` 存归一化小写字符串，`SafeFxConversionMonthly.scope` 存 `Scope(scope_norm)` 枚举。 |

---

## 2. `new_modules`（手写段）

### 2.1 `src/domains/rmb_fx/adapter_base.py`（最小变更）

- 文档 `13 个 CODE_ADAPTER_*` → `14 个`；删除未用 `import dataclasses`（`-1` 行）；紧邻 `CODE_ADAPTER_DUPLICATE_RECORD` 后新增 `CODE_ADAPTER_RECONCILIATION_MISMATCH = "ADAPTER_RECONCILIATION_MISMATCH"`（`+1` 行）并导出 `__all__`。
- 既有 13 个 `CODE_ADAPTER_*` 由 `L33-45` 整体上移至 `L32-44`，新常量位于 `L45`；`DEDUP_*`（48/49/50）、`RawArtifact`（82-89）、4 个既有 `def`（108/170/274/306）净位移 0（已用 AST 实算并更新附录 A）。

### 2.2 `src/domains/rmb_fx/safe_adapter.py`（700 行，纯标准库 + 既有域契约，零联网）

- **受控常量**：`SAFE_UNIT_FACTORS`（`MappingProxyType`，`L56`）、`ALLOWED_CROSSBORDER_SCOPES`（`L73`）。
- **`safe_amount_to_mn(amount, *, original_unit, currency) -> tuple[float, str, str]`**（`L108`）：见 §1 D6b-1；内部 `_lookup_unit` / `_normalize_currency` 保证单位-币种强绑定。
- **公共基元**：CSV `utf-8-sig` + `csv.DictReader`，物理行号用 `reader.line_num`（`DictReader` 内部会跳过纯空行，`enumerate` 无法对齐，见 deviations），跳过全空行不递减行号，表头缺失/重复列名 → `PARSE_FAILED`；JSON 严格拒 `NaN/Infinity`，逐条校验必填键（非仅首条），记录非对象/0 条/非法 JSON → `PARSE_FAILED`；不支持 media → `FORMAT_UNSUPPORTED`；`period_month` 支持 `YYYY-MM` 与 `YYYY-MM-01`，`day != 1` 合法日期 → `DATE_OUT_OF_MONTH`，其余非法 → `VALUE_INVALID`。
- **`parse_safe_crossborder_archive(artifact, *, release_id, default_original_unit=None) -> tuple[SafeCrossborderMonthly, ...]`**（`L319`）：必填键 `period_month,item,currency,scope,income,expenditure`；可选 `status` 缺省 `reported`、`original_unit` 缺省回退 `default_original_unit`（仍缺 → `BASIS_MISMATCH`）；`reported` 双列必须非空并各自换算；`suppressed`/`withdrawn` 双列必须均为空且仍须通过单位-币种校验并落 `original_unit`/`conversion_basis`；重复 `(period_month, item, ccy, scope)` → `DUPLICATE_RECORD`；构造 11 字段行（**忽略归档任何 `net` 列，绝不落盘净额**）→ `gates.check_safe_crossborder_row` 复核（`GateError` → `VALUE_INVALID`）；按 `business_key()` 排序返回。
- **`parse_safe_conversion_archive(artifact, *, release_id, default_original_unit=None) -> tuple[SafeFxConversionMonthly, ...]`**（`L389`）：必填键 `period_month,item,scope,currency,settlement,sale`；`scope` 严格映射 `Scope`（未知 → `BASIS_MISMATCH`）；双列 `settlement`/`sale`；重复 `(period_month, item, ccy, scope.value)` → `DUPLICATE_RECORD`；经 `gates.check_safe_conversion_row` 复核。
- **`check_safe_subitem_reconciliation(rows, *, parent_item="total", child_items, tolerance_mn=0.01, require_complete=False) -> None`**（`L486`）：同表断言（禁止双表混传）；`child_items` 非空/无重复/不含 `parent_item`；按 `(period_month, scope, currency)` 分组（同组重复 `item` → `DUPLICATE_RECORD`）；组内 `parent` 与全部 children 齐备且全 `reported` → 两列各自 `abs(sum(children) - parent) <= tolerance_mn`，超差 `RECONCILIATION_MISMATCH`（消息含 group/col/sum/parent/diff/tolerance）；缺项或非 `reported`：默认跳过、`require_complete=True` 抛 `RECONCILIATION_MISMATCH` 并带 `missing=` / `non_reported=`。
- **`check_safe_scope_reconciliation(conversion_rows, *, tolerance_mn=0.01, require_complete=False) -> None`**（`L557`）：仅接受 `SafeFxConversionMonthly`；按 `(period_month, item, currency)` 分组（重复 scope → `DUPLICATE_RECORD`）；`Scope.CUSTOMER + Scope.BANK_SELF == Scope.ALL` 双列硬校验；缺口径/非 `reported` 默认跳过、`require_complete=True` 阻断并带缺失口径。
- **`PublishedSafeBatches`（frozen，5 字段，`L613-620`）与 `publish_safe_archive_batches(out_dir, *, batch_prefix, releases, crossborder_rows=(), conversion_rows=(), published_at, schema_version="v1") -> PublishedSafeBatches`**（`L623`）：与 `fx_adapter.publish_fx_archive_batches` 同源前置校验（`batch_prefix` 形态拒 `.staging-`、带时区 `published_at`、`releases` 非空、双表序列不得同时为空）；依次发布 `core.release`（`{prefix}-release`）→ 非空 `safe.crossborder_monthly`（`{prefix}-crossborder`，`release_batches=(release_manifest.path,)`）→ 非空 `safe.fx_conversion_monthly`（`{prefix}-conversion`，同引用）；`batch_dirs` 仅含实际发布批次；`PublishError`/`GateError` 原样透传。错码全部使用 `adapter_base` 导入常量，AST 扫描 `safe_adapter.py` **0** 条重复错码。

### 2.3 Part C：D6a 复审建议 1 与建议 2 收口

- **建议 1（`tests/test_rmb_fx_fx_adapter.py`）**：`_archive_world` 补返回 `fx_sep`/`fx_oct`；`_run_closed_loop` 删除未用 `related`，改为按 5 个归档各自的真实解析记录（`parsed_by_file`）计算签名、断言首次全 `DEDUP_NEW` 且 5 个归档签名互异，再以 `release_id="d6a-cfets-2026-10-refetch"` 重解析 `cfets_oct.html`，断言签名不变且 `dedup_decision` 返回 `DEDUP_DUPLICATE`；T-15 收紧为 `assert "-0.98%" in markdown`（删除 `or "0.98%"`）。
- **建议 2（`fx_adapter.py`）**：删未用 `PurePath`；`_read_tabular` CSV 分支改用 `reader.line_num` 取物理行号（空行不偏移）；`parse_fx_bilateral_archive` 改为逐条记录先校验 `_BILATERAL_COLUMNS` 再做 `_csv_number` 转换，`parse_trading_calendar_archive` 逐条记录校验 `_CALENDAR_COLUMNS`（任何后续记录缺键 → `PARSE_FAILED`）；`_parse_cfets_text` 对 `hits` 全部同点位命中子句逐一 `_parse_percent_block` 并做环比一致性合并（数值去重后发现冲突 → `AMBIGUOUS_RECORD`；无环比子句不填补；`-0.0 → 0.0`）。
- **新增 3 条回归**（`tests/test_rmb_fx_fx_adapter.py` 末尾，前缀 `test_d6b_s2_`）：`test_d6b_s2_csv_blank_line_preserves_physical_row_locator`（纯换行与纯逗号空行两种 → `csv:row=2` 与 `csv:row=4`）、`test_d6b_s2_json_subsequent_record_missing_required_key_parse_failed`（双边/日历 JSON 第二记录缺键均 `PARSE_FAILED`）、`test_d6b_s2_cfets_multi_clause_same_level_mom_reconciliation`（冲突→`AMBIGUOUS_RECORD`；首句无环比次句 0.55% → 采纳；两句同 0.55% → 合并通过）。既有 16 条零放宽。

### 2.4 规范 `docs/spec/unified_spec_v1_1.md` 同步

- §2.2 适配器清单加 `safe_adapter.py`，文件数 `16 → 17`（含 3 个纯离线适配器）；§2.3 依赖方向约束加 `safe_adapter.py`；§8.3.1 标题扩为 `Task D6a–D6b`，登记 6 个新入口与 `CODE_ADAPTER_RECONCILIATION_MISMATCH`，未授权清单去掉 D6b。
- 附录 A：新增 11 行（模块 +1、对象 `PublishedSafeBatches` +1、常量 +2、错码 +1、公式与门禁 +6）；同步因源码位移的既有行：`adapter_base.py` 13 个 `CODE_ADAPTER_*` `33-45 → 32-44`，`fx_adapter.py` 5 条（472 / 563 / 673 / 736-743 / 746）。AST 实算后写入，实测总数 **318**（模块 17 / 对象 25 / 枚举与常量 31 / 错码 209 / 公式与门禁 36），`suggest_appendix_updates(...) == []`。

---

## 3. `negative_control`（手写段）

全部在独立 `mktemp -d` 副本（`/tmp/negctl_d6b_{a,b,c}.*`）执行，主工作区零改动；结束后副本计数 0，三组 `EXIT=1`、零 collection error。

| 对照 | 做法 | 结果 |
|---|---|---|
| **A** | 删 `safe_adapter.py` 且 `adapter_base.py` 回退 `65b03a28`，跑 `tests/test_rmb_fx_safe_adapter.py` | **`15 failed in 0.86s`**，`NEGCTL_A_EXIT=1`（延迟导入生效，无 error） |
| **B** | `fx_adapter.py` 回退 `65b03a28`，跑 `tests/test_rmb_fx_fx_adapter.py` | **`3 failed, 16 passed in 2.44s`**，`NEGCTL_B_EXIT=1`；`-k d6b_s2_` → **`3 failed, 16 deselected in 0.39s`**，`NEGCTL_B_K_EXIT=1` |
| **C** | `docs/spec/unified_spec_v1_1.md` 回退 `65b03a28`，跑 `tests/test_rmb_fx_spec_traceability.py` | **`3 failed, 9 passed in 0.86s`**，`NEGCTL_C_EXIT=1`（模块路径精确一致、附录行号/符号命中、AST 错码双向对账三条护栏均报警） |

---

## 4. `deviations`（手写段）

1. **CSV 物理行号实现方式**：实际使用 `csv.DictReader.line_num`（而非 `enumerate(reader, start=2)`）。原因：`DictReader.__next__` 会自行跳过纯换行空行，`enumerate` 得到的计数不是物理行号；`line_num` 反映底层 reader 已读物理行数，两种空行（纯换行 / 纯逗号）均得 `csv:row=2` 与 `csv:row=4`，与 plan 期望结果一致（对照 B 中旧实现回退后该回归用例精准 failed）。
2. **排序断言按 `business_key()` 实际字典序**：`parse_safe_conversion_archive` 返回按 `(period_month,item,scope_str,currency,release_id)` 排序，故 `all < bank_self < customer`（测试断言顺序为 `[ALL, BANK_SELF, CUSTOMER]`），未改契约排序规则。
3. **`_expect` 错码检查**：负向断言统一用 `exc.code == "ADAPTER_..."` 字符串（`safe_adapter` 本身未重复定义错码常量，全部从 `adapter_base` 导入；AST 扫描 0 条）。
4. **阻断快照落盘**：对照截面 2026-11-16T18:00+08:00 的 `official v1` 阻断态用 `write_report_snapshot(..., allow_blocked=True)` 落盘后再验证 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`（符合既有 API 语义）。
5. **无其它偏离**：既有 14 个 Phase 1a 模块、其余 26 个既有测试（含 `test_rmb_fx_spec_traceability.py`）、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml` 零改动（见 AC-1 证据）。

---

## 5. 验收对账（严格沿用 plan `AC-1` ~ `AC-13` 编号）

| AC | 验收项 | 状态 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁改边界 | PASS | `git diff --name-only 65b03a28..HEAD` 仅 `docs/spec/unified_spec_v1_1.md`、`src/domains/rmb_fx/{adapter_base,fx_adapter,safe_adapter}.py`、`tests/test_rmb_fx_{fx_adapter,safe_adapter}.py`；14 个 Phase 1a 核心模块 diff `0`；其余 26 个既有测试（含 `test_rmb_fx_spec_traceability.py`）与 `tests/fixtures/` diff `0`；`requirements.txt`/`ci.yml`/历史 `.ai/tasks/` diff `0`；新模块无网络库导入（`socket`/`urllib`/`requests` 零命中） |
| AC-2 | D6b-1 / D6b-2 / D6b-3 落地 | PASS | `SAFE_UNIT_FACTORS` 14 别名 + 稳定模板 + 币种强校验（T-01/T-02）；`require_complete=True` 复用 `RECONCILIATION_MISMATCH` 且消息含 `missing=`/`non_reported=`（T-09/T-10）；`ALLOWED_CROSSBORDER_SCOPES == frozenset({"customer","bank_self","all"})`，空值 `VALUE_INVALID`、自由文本 `BASIS_MISMATCH`（T-05） |
| AC-3 | `adapter_base.py` 最小变更与单位换算完备性 | PASS | 新增并导出 `CODE_ADAPTER_RECONCILIATION_MISMATCH`、删未用 `import dataclasses`；`SAFE_UNIT_FACTORS` 为 `MappingProxyType`（写入 `TypeError`）；`safe_amount_to_mn` 覆盖 14 别名、`-0.0→0.0`、溢出/NaN/负数/bool/文本拒收；`scan_error_codes_ast(safe_adapter.py)` = 0 条 |
| AC-4 | 双表解析与 Fail-Closed 边界 | PASS | T-03 ~ T-07：CSV/JSON 往返、物理行号（含空行）、JSON 逐条必填键、`YYYY-MM`/`YYYY-MM-01` 与非月初 `DATE_OUT_OF_MONTH`、状态一致性、重复 `(period_month,item,currency,scope)` `DUPLICATE_RECORD`、逐行 `check_safe_*_row`、11 字段不含 `net`/`net_mn` 字段（`net_mn()` 仅派生） |
| AC-5 | 分项总分与三口径硬勾稽 | PASS | T-08 ~ T-10：双表 4 分项与 `total` 一致/容差 0.01 通过；超差 `RECONCILIATION_MISMATCH`；不完整或含 `suppressed`/`withdrawn` 默认跳过、`require_complete=True` 阻断并带缺失/非 reported 项；`customer + bank_self == all` 双列硬校验；混表/tolerance/bad child_items `VALUE_INVALID` |
| AC-6 | 标准 Parquet 批次发布封装 | PASS | T-12：双表 3 目录（`-release`/`-crossborder`/`-conversion`）、观测批次 `release_batches` 引用同根 `core.release`、`SafeStore.load` 回读；单表 2 目录且另一 manifest `None`；双空/非法 prefix `VALUE_INVALID`；naive `published_at` `RELEASE_INVALID`；重复前缀透传 `PublishError("BATCH_EXISTS")` |
| AC-7 | Part C 建议 1/2 收口 | PASS | `tests/test_rmb_fx_fx_adapter.py` 19 passed（含 3 条新 `test_d6b_s2_*`），既有 16 条零放宽；`fx_adapter.py` 4 处改法全部落地；对照 B 证明 3 条回归精准失败 |
| AC-8 | 首个全真源 `official v1` 两截面闭环与确定性 | PASS | T-13：截面 2026-11-16T18:00+08:00 下 `flash` ready 且 `verifiable_source == 6`、`synthetic_fixture == []`，`official` blocked 且 blockers 含 `SAFE_OBSERVATION_MISSING`，`write(allow_blocked=True)` 后 `render_report` 抛 `RENDER_BLOCKED_SNAPSHOT`；截面 2026-11-17T00:00+08:00 下 `official` ready。T-14：write→`verify_snapshot_inputs` 返回 **4** 条 BatchRef（`fx.price_month_end`/`ref.trading_calendar`/`safe.crossborder_monthly`/`safe.fx_conversion_monthly`）→render→write→`verify_rendered_report` 全过；Markdown 含 `103.77`、`+0.55%`、`-0.98%`、`+3,697.00 亿元`、`+5,170.00 亿元`、`3.1 银行代客结售汇（主体）` 与 `3.2 全口径与银行自身结售汇（对照，不得替代代客口径）` 严格分离（3.1 仅 `fx_conversion_customer_cny`，3.2 含 `all`/`bank_self`）、含「涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金。」、无合成夹具警示。T-15：两次独立离线重跑 `snapshot_dir` 与 `render_dir` 全部文件逐字节一致，`manifest_sha256`/`markdown_bytes`/`render_sha256` 相等 |
| AC-9 | 负向对照 A/B/C 精准生效 | PASS | 见 §3：`15 failed`（A）/`3 failed, 16 passed` 且 `-k d6b_s2_` 为 `3 failed, 16 deselected`（B）/`3 failed, 9 passed`（C）；三组 `EXIT=1`，0 collection error，副本残留 0 |
| AC-10 | 本地隔离九组全绿与精确计数 | PASS | 1) `7 passed in 0.17s`；2) `20 passed in 88.51s`；3) `39 passed in 194.19s`；4) `71 passed in 54.71s`；5) `12 passed in 0.78s`；6) `19 passed in 2.28s`；7) `15 passed in 6.09s`；8) `345 passed in 404.49s`；9) `370 passed in 402.13s`（全部 EXIT=0、0 skipped、0 errors） |
| AC-11 | 规范 v1.1 同步与追踪 CI 全绿 | PASS | `TOTAL 318 {'模块路径': 17, '对象与字段': 25, '枚举与常量': 31, '错码': 209, '公式与门禁': 36}`；`tests/test_rmb_fx_spec_traceability.py` 零改动 `12 passed in 0.78s`；`suggest_appendix_updates == []` |
| AC-12 | 全量脱敏红线零命中 | PASS | `check_redaction` 对 `unified_spec_v1_1.md`、`adapter_base.py`、`fx_adapter.py`、`safe_adapter.py`、`tests/test_rmb_fx_fx_adapter.py`、`tests/test_rmb_fx_safe_adapter.py` 均为 0 命中；本轮 `report.md` 亦经扫描 0 命中（见 §6 待回填） |
| AC-13 | 双绿 CI 门槛、交付拆分与合并纪律 | PENDING（本地已绿） | 本地隔离九组全绿（本报告 §5）；`impl_sha b2ab1b58` 与后续 report 提交分离；GitHub Actions 同 SHA 双绿与报告 append-only 回填待推送后执行；合并保留 merge commit |

### 5.1 待回填

- AC-13：推送分支与 PR、确认 GitHub Actions 同 SHA success 后 append-only 回填（CI 计数 + 本地九组对照）。

---

## 6. 附：九组隔离测试原始输出（`impl_sha b2ab1b58`）

```
G1: 7 passed in 0.17s
G2: 20 passed in 88.51s (0:01:28)
G3: 39 passed in 194.19s (0:03:14)
G4: 71 passed in 54.71s
G5: 12 passed in 0.78s
G6: 19 passed in 2.28s
G7: 15 passed in 6.09s
G8: 345 passed in 404.49s (0:06:44)
G9: 370 passed in 402.13s (0:06:42)
```

---

## 7. 勘误与补充（append-only）

### 7.1 AC-13 云端双绿回填

PR #18（head `daef1073eb70bd80dda0d230652f17dd1e93377a`）：

```
run 49580316172   event=pull_request   conclusion=success   job test 10/10 success
step 6 Run rmb_fx tests      → 345 passed in 244.10s
step 7 Run full test suite   → 370 passed in 246.02s
```

云端计数与本地隔离第八、九组（`345 / 370`）一致，AC-13 闭合。
