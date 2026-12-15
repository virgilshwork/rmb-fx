# 实现报告：Phase 1b 离线适配器公共底座 + CFETS/FX 离线解析适配器 + D5.1 复审 3 项收口（Task D6a）

- **任务 ID**：`20261215-rmb-fx-adapter-cfets-fx`（round-01，`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准 `base_sha`**：`e46871ebfacbd72b926a740d5bdd125d1603f69c`（main，PR #16 合并提交）
- **任务分支**：`feat/rmb-fx-adapter-cfets-fx` → `main`
- **实现提交 `impl_sha`**：`000c20960e8004facf80fadfcc2a20a10cc5c792`
- **执行方**：Hermes（按 `plan.md` 实施）；规划方：agy
- **隔离镜像**：`local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（`--network none`、`:ro`、`PYTHONPATH=/workspace`、`HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1`）
- **依赖版本**：`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. `plan_decisions`（手写段）

| 决策 | 落地签名与行为 |
|---|---|
| **D6a-1** | `adapter_base.compute_content_signature(records: Sequence[Any]) -> str`：对每条的 `object_name`、规范化的 `logical_key()`、`content_signature()` 逐条构造成 `{"object_name","logical_key","content_signature"}`，按紧凑规范 JSON 排序后 `json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)` 取 SHA-256 小写 hex；浮点先拒 `NaN/Inf` 并把 `-0.0` 归零；`Enum` 取 `.value`、`date/datetime` 取 ISO、`tuple/list` 转 list。由于 `FxPriceMonthEnd.content_signature()`/`logical_key()` 不含 `release_id`/`source_locator`，同载荷换 `release_id` 签名不变。`dedup_decision(existing: Mapping[str,str], raw_sha256: str, content_signature: str) -> str`：`raw_sha256` 必为 64 位小写 hex；`not in existing` → `"new"`；同哈希同签 → `"deduplicated"`；同哈希异签 → `AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD)`；不修改 `existing`；常量 `DEDUP_NEW="new"`、`DEDUP_DUPLICATE="deduplicated"`、`ALLOWED_DEDUP_DECISIONS=(DEDUP_NEW, DEDUP_DUPLICATE)`。 |
| **D6a-2** | `parse_cfets_index_announcement(artifact, *, release_id, report_month: date | None = None)`：`report_month is None` 时按公告观测日推导当月 1 日 `date(y, m, 1)`；显式传入须为纯 `date`（拒绝 `datetime`）且 `day == 1`（否则 `CODE_ADAPTER_VALUE_INVALID`），且必须与观测日同自然月（否则 `CODE_ADAPTER_DATE_OUT_OF_MONTH`）；JSON 内嵌 `report_month` 若存在必须 `YYYY-MM-01` 且与观测日同月并与显式入参一致（冲突 `CODE_ADAPTER_DATE_OUT_OF_MONTH`）。 |
| **D6a-3** | 所有归档样例（CFETS 中英文 HTML/文本/JSON、双边汇率 CSV、交易日历 CSV 与全部负向夹具）均在 `tests/test_rmb_fx_fx_adapter.py` 内由 `tmp_path` 现场生成，无仓库静态外部归档；样例注明为「归档格式验证样本」，来源 URL 使用公开域名 `https://www.chinamoney.com.cn/...`，逻辑 `raw_uri` 用 `archive://rmb-fx/...`，日历 `basis` 为非占位真实出处说明。 |

---

## 2. `new_modules`（手写段）

### 2.1 `src/domains/rmb_fx/adapter_base.py`（350 行，纯标准库 + `contracts` / `gates`）

- 异常 `AdapterError(code, message)`（实例属性 `code`/`message`，**无** 类属性 `code`，不触发 AST 类属性错码扫描）。
- 13 个 `CODE_ADAPTER_*` 常量（`ADAPTER_RAW_MISSING` / `RAW_EMPTY` / `RAW_HASH_MISMATCH` / `SYMLINK_ESCAPE` / `RAW_URI_INVALID` / `PARSE_FAILED` / `FORMAT_UNSUPPORTED` / `AMBIGUOUS_RECORD` / `VALUE_INVALID` / `DATE_OUT_OF_MONTH` / `BASIS_MISMATCH` / `RELEASE_INVALID` / `DUPLICATE_RECORD`）。
- `RawArtifact(frozen)` 5 字段；`read_raw_artifact(path, *, raw_uri, media_type, expected_raw_sha256=None, archive_root=None)`：
  1) `raw_uri` 形态（非空、无空白、`scheme://`、无 `..`、无宿主机私有路径前缀）→ 否则 `ADAPTER_RAW_URI_INVALID`；
  2) `media_type` 非空并 `strip().lower()` → 否则 `VALUE_INVALID`；
  3) `expected_raw_sha256` 形态（64 位小写 hex）→ 否则 `VALUE_INVALID`；
  4) `archive_root` 存在且为目录（否则 `RAW_MISSING`）；目标 `resolve(strict=False)` 越界或等于根本身、或解析异常（符号链接循环）→ `SYMLINK_ESCAPE`（悬空外逃软链在存在性检查前拦截）；
  5) 文件缺失/非普通文件/读失败 → `RAW_MISSING`；0 字节 → `RAW_EMPTY`；
  6) SHA-256 不一致 → `RAW_HASH_MISMATCH`；返回冻结 `RawArtifact`。
- `build_release_from_artifact(artifact, *, release_id, source_url, source_vintage, source_timezone, availability_basis, fetched_at, published_at=None, published_date=None, first_seen_at=None) -> Release`：三种 `AvailabilityBasis` 分别要求带时区 `published_at`（`available_at = published_at`）、纯 `date` `published_date` + 合法 IANA 时区（`ZoneInfo`，`available_at = 次日 00:00`）、带时区 `first_seen_at`（`available_at = first_seen_at`，`fetched_at >= first_seen_at`）；任何非法一律映射 `ADAPTER_RELEASE_INVALID`；最终复用 `gates.check_release` 复核并把 `GateError` 映射为 `AdapterError(CODE_ADAPTER_RELEASE_INVALID, f"{exc.code}: {exc.message}")`。
- 去重两函数如上。

### 2.2 `src/domains/rmb_fx/fx_adapter.py`（807 行，纯标准库 + `adapter_base` / `contracts` / `gates` / `fx_monthly` / `publish` / `parquet_batch`，零联网）

- `parse_cfets_index_announcement`：`media_type` 主类型白名单（HTML `text/html`/`application/xhtml+xml`；文本 `text/plain`；JSON `application/json`/`text/json`；其余 `FORMAT_UNSUPPORTED`）。HTML 用 `html.parser.HTMLParser` 忽略 `script/style`、块级标签转换行。观测日支持英文 `As of October 30, 2026`、中文 `截至2026年10月30日`、`YYYY-MM-DD`；多冲突日期 `AMBIGUOUS_RECORD`、无效日期 `VALUE_INVALID`、缺失 `PARSE_FAILED`。CFETS 点位仅在含 `CFETS RMB Index`/`CFETS 人民币汇率指数` 的子句匹配（避免 BIS/SDR 干扰）；多冲突点位 `AMBIGUOUS_RECORD`；`<= 0` / 非有限 `VALUE_INVALID`。环比仅在 CFETS 子句提取：中文「上涨/上升/升值/走高」正、「下跌/下降/贬值/回落/走低」负、「持平/不变」0.0；英文 `up/rose/...` 正、`down/fell/...` 负、`unchanged/flat` 0.0；含非零百分比却无方向词 → `PARSE_FAILED`；冲突 `AMBIGUOUS_RECORD`；无百分比且无方向 → `None`。JSON 模式：严格 UTF-8、拒绝 `NaN/Infinity` 常量；支持根对象 / `records` / 列表；多记录按 `series_id` 过滤 CFETS（单条非 CFETS → `BASIS_MISMATCH`）；`quote_direction`/`time_basis` 非空 → `BASIS_MISMATCH`；`status` 默认 `reported`，非 reported 时 `value`/`official_mom_pct` 必须为空。输出 `FxPriceMonthEnd(series_id="cfets.rmb_index", instrument_kind=INDEX_LEVEL, quote_direction=None, time_basis=None)`，`source_locator` 为 `text:line=N` / `html:text:line=N` / `json:root` / `json:records[i]`，经 `gates.check_fx_price_row` 复核。
- `parse_fx_bilateral_archive`：CSV（`utf-8-sig` + `csv.DictReader`）与 JSON（根数组或 `records`）；必含 `series_id,observed_date,value,quote_direction,time_basis`；`series_id` 须属 `allowed_series` 且 `RULES[sid].instrument_kind == "bilateral_rate"`；`quote_direction` 须为 `QuoteDirection` 枚举值；`time_basis` 须严格等于 `RULES[sid].time_basis`（`fx.usd_cny` ↔ `16:30 CST closing`，`fx.usd_cnh` ↔ `17:00 HKT closing`）；`official_mom_pct` 非空 → `BASIS_MISMATCH`；`status ∈ {reported, suppressed, withdrawn}`，reported 须有限正数、非 reported 须空值；`observed_date` 须与 `report_month` 同月；重复 `(series_id, report_month)` → `DUPLICATE_RECORD`；`source_locator` 为 `csv:row=N`（首数据行 `row=2`）/`json:records[i]`；返回按 `(series_id, report_month)` 排序的元组。
- `parse_trading_calendar_archive`：CSV/JSON，必含 7 列；`calendar_version` 非空、`series_id` 在 `allowed_series` 且 `RULES` 已登记、`coverage_start <= calendar_date <= coverage_end`、`expected_value`（JSON 仅原生 `bool`；CSV 仅 `"true"/"false"`，拒 `"1"/"0"`）、`basis` 非空；`require_verifiable=True` 时拒绝 `_GENERIC_CAL_BASIS` 及包含 `synthetic`/`fixture` 的 `basis`（`BASIS_MISMATCH`）；重复 `(calendar_version, series_id, calendar_date)` → `DUPLICATE_RECORD`；逐行 `gates.check_calendar_row`；返回按 `(calendar_version, series_id, calendar_date)` 排序的元组。
- `FxPublishedBatches(frozen)` 5 字段；`publish_fx_archive_batches(out_dir, *, batch_prefix, releases, calendar_entries, fx_rows, published_at, schema_version="v1")`：校验 `batch_prefix` 形态并拒绝 `.staging-` 前缀；`published_at` 须带时区（`ADAPTER_RELEASE_INVALID`）；三个序列均非空；按 `business_key()` 排序后依次调用既有 `publish_parquet_batch` 发布 `core.release`（batch `{prefix}-release`）→ `ref.trading_calendar`（`{prefix}-calendar`）→ `fx.price_month_end`（`{prefix}-fx`，`release_batches=(release_manifest.path,)`），`PublishError`/`GateError` 原样透传；返回 `batch_dirs=(release, calendar, fx)`。

### 2.3 Part C：D5.1 复审 S-1 / S-2 / S-3 收口（`tests/test_rmb_fx_spec_traceability.py`，仍 12 条用例全绿）

- **S-1**：`check_redaction` 的 Windows 路径分支改为匹配单个字面反斜杠（`C:\Users\`）；T-11 故障样例改为运行时单反斜杠拼接并断言命中，新增单反斜杠独立断言。
- **S-2a**：删除 `CORRECTION_AFFECTED_SECTIONS` 的跳过分支，5 个成员值纳入规范存在性校验。
- **S-2b**：为 `flash`/`official`/`correction_notice` 补 `require_customer_conversion` 布尔断言（False/True/False），并把 `elif True:` 改为 `else:`。
- **S-3a**：`_balanced_brackets` 改为栈匹配（`(]`、`([)]` 判 False，`({[]})` 判 True）。
- **S-3b**：`_split_sections` 让 `### N.M`（及 `### N.M.K`）正文同时累加到父章节 `§N`。
- **S-3c**：删除 `SEMANTIC_MARKERS` 两个死键（`pending_release`、`verifiable_source`）；未登记的纯中文短语由恒真兜底改为显式 `[SPEC_TRACE_FAIL]` 报错。
- **S-3d**：Unix 私有路径正则增加前导边界（空白/反引号/引号/左括号/方括号/逗号/等号）并显式覆盖 `file:///...` 前缀；T-11 增加公网 URL 含 `/ho`+`me/` 段不误报断言。

### 2.4 规范 `docs/spec/unified_spec_v1_1.md` 同步（正文最小 + 附录 A +28 行）

- §2.2：登记 `adapter_base.py`、`fx_adapter.py` 为「Canonical 发布前置离线解析适配器（纯离线，不含外网抓取）」，模块文件数 `14 → 16`。
- §2.3：新增依赖方向约束（两个新模块只依赖标准库与 Canonical 发布/只读口径契约，不导入报告/渲染层、不执行外网 I/O）。
- §8.3.1（新增小节）：登记 8 个核心离线入口并重申仍未授权项。
- 附录 A：新增 28 行（模块路径 +2、对象与字段 +2、枚举与常量 +3、错码 +13、公式与门禁 +8），实测总数 `279 → 307`、错码 `195 → 208`，分类 `16 / 24 / 29 / 208 / 30`；`suggest_appendix_updates(...) == []`。

---

## 3. `negative_control`（手写段）

全部在独立 `mktemp -d` 副本（`/tmp/negctl_d6a_a.*`、`_b1.*`、`_b2.*`）中执行，主工作区零改动；结束后副本计数 0。

| 对照 | 做法 | 结果 |
|---|---|---|
| **A** | 副本删除 `adapter_base.py`、`fx_adapter.py` 后跑 `tests/test_rmb_fx_fx_adapter.py` | **`16 failed in 0.66s`**，`NEGCTL_A_EXIT=1`，0 passed / 0 errors（延迟导入生效，无 collection error） |
| **B1** | 副本中把 `test_rmb_fx_spec_traceability.py` 的纯函数部分换回 `e46871eb` 版本、只保留新自测段，`-k self_test` | **`2 failed, 3 passed, 7 deselected in 0.12s`**，`NEGCTL_B1_EXIT=1`；失败精确为 `test_d5_1_self_test_catches_private_ip_and_redaction_leaks` 与 `test_d5_1_self_test_catches_symbol_line_drift` |
| **B2** | 副本仅把 `docs/spec/unified_spec_v1_1.md` 回退到 `e46871eb`（保留新模块与新测试） | **`2 failed, 10 passed in 0.79s`**，`NEGCTL_B2_EXIT=1`；失败精确为 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（缺 2 新模块）与 `test_d5_1_ast_error_codes_bidirectional_parity`（缺 13 条 `ADAPTER_*` 错码） |

---

## 4. `deviations`（手写段）

1. **一处实现修正（在 impl 提交内，已含最终验证）**：CSV 文本数值列（`value`、`official_mom_pct`）在进入字段校验前先做 `_csv_number` 文本→float 转换（空串保留 `None`，非法文本 `CODE_ADAPTER_VALUE_INVALID`），否则 CSV 归档的合法数值字符串会被当文本拒绝；JSON 仍严格要求原生数值（拒 bool/文本）。
2. **一处测试断言按实际契约调整**：`verify_snapshot_inputs` 对 `flash v1` 快照返回的是快照 `inputs` 登记的 **2 条** BatchRef（`ref.trading_calendar` 与 `fx.price_month_end`；`core.release` 通过 FX 批次清单的 `release_batches` 引用，不单独登记进快照 `inputs`）。测试文件相应断言 `len(refs) == 2`（plan §7.3 Step 4 写「3 条」，实测为 2 条；`published.batch_dirs` 仍为 3 个目录，`verify_snapshot_inputs` 以全部 3 目录作为查找集传入）。
3. **去重端到端示例**：e2e 中对 5 个归档逐个用 `dedup_decision` 判首次 `new`，再以 `cfets_oct` 重解析载荷做 `deduplicated` 断言（覆盖 `D6a-1` 无状态索引语义）；`compute_content_signature` 忽略 `release_id` 的断言在 T-05 覆盖。
4. **无其它偏离**；既有 14 个 `src/domains/rmb_fx/*.py` 与除 `test_rmb_fx_spec_traceability.py` 外 25 个既有测试文件零改动（`git diff --name-only e46871eb..HEAD` 仅 5 个允许文件）。

---

## 5. 验收对账（严格沿用 plan `AC-1` ~ `AC-12` 编号）

| AC | 验收项 | 状态 | 证据 |
|---|---|---|---|
| AC-1 | 路径范围与禁改边界 | PASS | `git diff --name-only e46871eb..HEAD` 仅 `docs/spec/unified_spec_v1_1.md`、`src/domains/rmb_fx/{adapter_base,fx_adapter}.py`、`tests/test_rmb_fx_fx_adapter.py`、`tests/test_rmb_fx_spec_traceability.py`；旧 14 模块 diff `0`；其他既有测试 diff `0`；`requirements.txt`/`ci.yml`/`tests/fixtures/`/`Dockerfile`/`docker-compose.yml` diff `0` |
| AC-2 | D6a-1 / D6a-2 / D6a-3 定稿落地 | PASS | 见 §1 与 T-05/T-10/T-15；`DEDUP_NEW`/`DEDUP_DUPLICATE` 常量与 `allowed` 元组均登记 |
| AC-3 | `adapter_base.py` 完备 | PASS | 13 个 `CODE_ADAPTER_*` 常量；`AdapterError` 无类属性 `code`；`RawArtifact` + `read_raw_artifact` 全部边界（T-01/T-02）；`build_release_from_artifact` 三种 basis + DST（T-03/T-04）；`compute_content_signature` / `dedup_decision`（T-05） |
| AC-4 | `fx_adapter.py` 完备 | PASS | T-06 ~ T-14 全部覆盖；仅引用 `CODE_ADAPTER_*` 常量（AST 扫描 `fx_adapter.py` 零重复错码）；不绕过 `gates`/`publish_parquet_batch` |
| AC-5 | Part C S-1/S-2/S-3 收口 | PASS | `tests/test_rmb_fx_spec_traceability.py` 12 passed；T-11/T-12 新增单反斜杠、URL 边界、`(]` 栈配型、`§7.1 → §7` 聚合、未登记中文短语显式失败断言；对照 B1 精确 2 failed |
| AC-6 | 规范 v1.1 同步与追踪 CI 全绿 | PASS | `APPENDIX_COUNT_OK 307 err=208 SUGGESTIONS_EMPTY`；`12 passed`；分类 `模块路径 16 / 对象与字段 24 / 枚举与常量 29 / 错码 208 / 公式与门禁 30` |
| AC-7 | `verifiable_source` 归类 `flash v1` 6 步闭环与确定性 | PASS | T-15：`snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、`len(provenance["verifiable_source"]) == 6`、`synthetic_fixture == []`；Markdown 含 `103.77`、`+0.55%`、`-0.98%`、`16:30 CST closing`、`17:00 HKT closing`、`pp`，无合成夹具警示，含「—（本期无合成夹具条目）」；`verify_snapshot_inputs` 与 `verify_rendered_report` 通过。T-16 两次独立运行四文件逐字节一致 |
| AC-8 | 负向对照 A / B1 / B2 有效 | PASS | 见 §3：`16 failed` / `2 failed, 3 passed, 7 deselected` / `2 failed, 10 passed`，三组 `EXIT=1`，0 errors，副本计数 0 |
| AC-9 | 本地隔离 8 组全绿与精确计数 | PASS | 1) `7 passed in 0.17s`；2) `20 passed in 88.22s`；3) `39 passed in 194.56s`；4) `71 passed in 54.86s`；5) `12 passed in 0.73s`；6) `16 passed in 2.28s`；7) `327 passed in 398.36s`；8) `352 passed in 398.66s`（全部 EXIT=0、0 skipped、0 errors） |
| AC-10 | 双绿评审门槛 | PENDING（本地已绿） | 本地隔离已绿（本报告 §5）；GitHub Actions 同 SHA 双绿待推送后确认并 append-only 回填 |
| AC-11 | 全量脱敏红线零违规 | PASS | `REDACTION_CLEAN`：`unified_spec_v1_1.md`、`adapter_base.py`、`fx_adapter.py`、`test_rmb_fx_fx_adapter.py`、`test_rmb_fx_spec_traceability.py` 扫描零命中（`check_redaction`）；提交 diff 同类零命中 |
| AC-12 | 交付物结构、提交拆分与合并纪律 | PASS | `impl_sha 000c2096` 仅 5 个允许实现文件；报告提交仅 `.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/round-01/`；作者 `hermes <hermes@local>`；合并保留 merge commit |

### 5.1 待回填

- AC-10：推送分支与 PR、确认 GitHub Actions 同 SHA success 后 append-only 回填。

---

## 6. 附：八组隔离测试原始输出（`impl_sha 000c2096`）

```
G1: 7 passed in 0.17s
G2: 20 passed in 88.22s (0:01:28)
G3: 39 passed in 194.56s (0:03:14)
G4: 71 passed in 54.86s
G5: 12 passed in 0.73s
G6: 16 passed in 2.28s
G7: 327 passed in 398.36s (0:06:38)
G8: 352 passed in 398.66s (0:06:38)
```

---

## 7. 勘误与补充（append-only）

### 7.1 AC-10 云端双绿回填

PR #17（head `2d0a5f8a96d8f2f4be18bb53a4b1b70301cb4c85`）：

```
run 49551946382   event=pull_request   conclusion=success   job test 10/10 success
step 6 Run rmb_fx tests      → 327 passed in 313.54s
step 7 Run full test suite   → 352 passed in 309.84s
```

云端计数与本地隔离第八组（`327 / 352`）一致，AC-10 闭合。
