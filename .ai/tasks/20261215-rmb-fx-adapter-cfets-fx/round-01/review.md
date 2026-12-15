# 评审报告：Phase 1b 离线适配器公共底座 + CFETS/FX 离线解析适配器 + D5.1 复审 3 项收口（Task D6a）

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-cfets-fx`（Task D6a，Phase 1b 首任务） |
| 轮次 | `round-01` |
| 评审方 | `agy` |
| 被评审 `impl_sha` | `000c20960e8004facf80fadfcc2a20a10cc5c792` |
| PR head SHA | `dca8484e444f3b9f8ab1deec17ca721d84c10739`（PR #17，`feat/rmb-fx-adapter-cfets-fx` → `main`） |
| 评审时间 | `2026-12-15T14:06:10Z` |

---

## 一、独立核验结果表（8 项）

| # | 核验项 | 状态 | 复现命令与真实输出摘要 |
|---|---|---|---|
| 1 | 范围与禁改边界 | **PASS** | `git diff --name-only e46871eb..HEAD` 输出 8 个文件（均落于允许 6 处路径：`docs/spec/unified_spec_v1_1.md`、`src/domains/rmb_fx/{adapter_base,fx_adapter}.py`、`tests/test_rmb_fx_fx_adapter.py`、`tests/test_rmb_fx_spec_traceability.py` 及 `.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/round-01/{plan,report,request}.md`）；`git log --stat -- .ai/tasks/20261215-rmb-fx-adapter-cfets-fx/round-01/{request,plan}.md` 仅在 `2d0a5f8a` 首次入库、`dca8484e` 仅追加 `report.md`（未篡改 `request.md`/`plan.md`）；既有 14 个 `src/domains/rmb_fx/*.py`、其余 25 个既有测试、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml`、`Dockerfile`、`docker-compose.yml` diff 均为空；`grep -rn "socket\|urllib\|requests\|http" src/domains/rmb_fx/adapter_base.py src/domains/rmb_fx/fx_adapter.py` → `NO_NET_MATCH`（零命中，纯标准库 + 既有域契约）。 |
| 2 | D6a-1 / D6a-2 / D6a-3 落地核查 | **PASS** | 源码通读核实：① **D6a-1**：`adapter_base.py:48-50` 定义 `DEDUP_NEW="new"`、`DEDUP_DUPLICATE="deduplicated"`、`ALLOWED_DEDUP_DECISIONS`；`compute_content_signature`（L274-303）规范化 `object_name`/`logical_key()`/`content_signature()` 并排除 `release_id`/`source_locator`；`dedup_decision`（L306-324）按 `new` / `deduplicated` / 冲突抛 `CODE_ADAPTER_AMBIGUOUS_RECORD` 三分支判定且只读不改 `existing`。② **D6a-2**：`parse_cfets_index_announcement`（L461-478）与 `_validate_report_month_arg`/`_resolve_month`（L140-159）支持缺省按观测日推导月初、显式传入拒 `datetime` 与 `day != 1`（`VALUE_INVALID`）、跨月及 JSON 内嵌月份冲突（L421-431）均抛 `CODE_ADAPTER_DATE_OUT_OF_MONTH`。③ **D6a-3**：`tests/test_rmb_fx_fx_adapter.py` 所有归档样本均经 `tmp_path` 现场生成，仓库无静态外部归档或大文件。 |
| 3 | Part A 契约（`adapter_base.py`） | **PASS** | 源码实读 + AST 核验：`AdapterError`（L53-59）仅实例属性 `self.code`/`self.message`，无类属性 `code`，`scan_error_codes_ast` 在 `adapter_base.py` 精确检出 13 条 `CODE_CONST`（L33-45）、`fx_adapter.py` 检出 0 条；`read_raw_artifact`（L108-161）严格按 7 步执行（`raw_uri` 形态/穿越/私有路径拦截 → `media_type` 判空并 `strip().lower()` → `expected_raw_sha256` 64 位 hex 校验 → `archive_root` 存在性及 `resolve(strict=False)` 符号链接外逃含悬空外链拦截 → 文件存在/非空 → SHA-256 核验 → 返回冻结 `RawArtifact`）；`build_release_from_artifact`（L170-253）覆盖 `VERIFIED_TIMESTAMP` / `VERIFIED_DATE_ONLY`（`ZoneInfo` 次日 00:00，T-03 实测 `America/New_York` 夏 `-04:00`/冬 `-05:00`）/ `FIRST_SEEN`，末尾调用 `gates.check_release` 并将 `GateError` 统一映射为 `CODE_ADAPTER_RELEASE_INVALID`；去重规范化（含 `-0.0 -> 0.0`、拒非有限浮点）与入参只读均完整落地。 |
| 4 | Part B 契约（`fx_adapter.py`） | **PASS** | 源码实读核验：① CFETS（L234-478）：HTML（`HTMLParser` 去 `script`/`style` 并块级换行）/纯文本/JSON 三形态；中英文方向词（上涨/上升/升值/走高、下跌/下降/贬值/回落/走低、持平/不变 + `up`/`down`/`unchanged`/`flat` 等）符号正确；按子句仅在含 `CFETS` 锚点处提取点位与环比防 BIS/SDR 误抓；缺观测日/缺点位/非零无方向（`PARSE_FAILED`）、多点位或日期或环比冲突（`AMBIGUOUS_RECORD`）、跨月（`DATE_OUT_OF_MONTH`）、`<=0`/NaN/Inf/bool（`VALUE_INVALID`）、错带 `quote_direction`/`time_basis`（`BASIS_MISMATCH`）均 Fail-Closed。② 双边（L546-634）：CSV/JSON 支持；强校验 `time_basis == RULES[sid].time_basis`、`official_mom_pct` 必空（否则 `BASIS_MISMATCH`）；`suppressed`/`withdrawn` 仅允许空值（带值报 `VALUE_INVALID`）；重复 `(series_id, report_month)` 报 `DUPLICATE_RECORD`；逐行过 `check_fx_price_row`。③ 日历（L655-710）：CSV/JSON 7 列强校验；`require_verifiable=True` 拒 `_GENERIC_CAL_BASIS` 及 `synthetic`/`fixture`（`BASIS_MISMATCH`）；`expected_value` CSV 仅认 `true`/`false`、JSON 仅认原生 `bool`；逐行过 `check_calendar_row`。④ 发布（L716-798）：校验 `batch_prefix`（拒路径穿越与 `.staging-`）、带时区 `published_at`（`RELEASE_INVALID`）、三序列非空（`VALUE_INVALID`）；按 `business_key()` 排序依次调用 `publish_parquet_batch` 发布 `core.release` → `ref.trading_calendar` → `fx.price_month_end`（传 `release_batches=(release_manifest.path,)`），`PublishError` 原样透传。 |
| 5 | Part C 收口与规范同步 | **PASS** | `git show 000c2096 -- tests/test_rmb_fx_spec_traceability.py docs/spec/unified_spec_v1_1.md` 逐行核实：① **S-1**：`check_redaction` L579 修正 Windows 用户目录正则为单反斜杠匹配，T-11（L787/L802）改为单反斜杠运行时拼接样例并断言必命中；② **S-2**：删除 `CORRECTION_AFFECTED_SECTIONS` 跳过分支（原 L520-521），为 `RELEASE_GATE_TABLE_V1` 三档补齐 `require_customer_conversion` 断言（`False`/`True`/`False`）并改 `elif True:` 为 `else:`；③ **S-3**：`_balanced_brackets` 改栈配型、`_split_sections` 父章节聚合、删 `SEMANTIC_MARKERS` 两死键（`pending_release`/`verifiable_source`）并将未登记纯中文短语改显式 `_fail`、Unix 私有路径正则增前导边界与 `file:///` 分支并在 T-11 验公网 URL 不误报、T-12 补齐三项自测。④ 规范 `unified_spec_v1_1.md` 同步 §2.2（14→16 文件）、§2.3（依赖方向）、§8.3.1（8 个离线入口与未授权边界）及附录 A（+28 行至 307 条，分类 `16/24/29/208/30`）。 |
| 6 | 独立实跑、附录抽查、脱敏与负向对照 | **PASS** | 在本机 Python 3.12.16 / pytest 8.4.2 环境实跑复现：① `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py` → **`16 passed in 2.21s`**；② `pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py` → **`12 passed in 0.68s`**；③ 附录核验：`parse_appendix_rows` 共 **307** 行（`PARSE_ERRS: []`），分类 `{'模块路径': 16, '对象与字段': 24, '枚举与常量': 29, '错码': 208, '公式与门禁': 30}`，`suggest_appendix_updates(...) == []`；④ 全量核查新增 28 条附录 A 行号（2 模块 `1`、2 对象 `82-89`/`717-724`、3 常量 `48-50`、13 错码 `33-45`、8 函数 `108/170/274/306` 与 `461/546/655/727`），**28/28 与源码完全一致**且 13 错码均在声明行段；⑤ 脱敏扫描：`check_redaction` 对 5 个新增/修改实现文件及 `impl_diff` 均为 **`[]`**（零命中）；⑥ 独立 `/tmp/review_negctl_*` 临时副本负向对照（主工作区零改动，跑完残留目录数 `0`）：对照 A 删两新模块 → **`16 failed in 0.63s`**（`NEGCTL_A_EXIT=1`，零 collection error）；对照 B1 回退纯函数 → **`2 failed, 3 passed, 7 deselected in 0.12s`**（`NEGCTL_B1_EXIT=1`）；对照 B2 回退规范 → **`2 failed, 10 passed in 0.73s`**（`NEGCTL_B2_EXIT=1`）；⑦ 核查 report §4 偏离项 #2：实读 `fx_monthly.py:226-229` 与 `report_snapshot.py:1657-1686`，`FxStore._load_one` 仅接收 `fx.price_month_end` 与 `ref.trading_calendar`（`core.release` 经 `fx_manifest.release_batches` 间接加载），故 `snapshot.inputs` 与 `verify_snapshot_inputs` 真实返回 **2 条** `BatchRef`（`plan.md` §7.3 Step 4 写作 3 条系规划笔误），不构成 Must-Fix，如实记录即可。 |
| 7 | GitHub Actions CI 状态 | **PASS（日志计数未验证）** | 通过 GitHub 公共 API 实查 `https://api.github.com/repos/virgilshwork/rmb-fx/pulls/17` 与 `.../actions/runs?head_sha=...`：① PR #17 `draft=false`、`mergeable=true`、`mergeable_state=clean`、`head.sha=dca8484e444f3b9f8ab1deec17ca721d84c10739`、`changed_files=8`；② head `dca8484e` 对应 run `49554840690`（`event=pull_request`、`status=completed`、`conclusion=success`），job `test`（`id=152578494471`）10/10 步骤 `success`（含 step 6 `Run rmb_fx tests`、step 7 `Run full test suite`）；另核 `2d0a5f8a` run `49551946382` 亦为 `conclusion=success`（10/10 `success`）；③ 请求 `.../actions/jobs/{id}/logs` 返回 `HTTP 403 Forbidden`（无令牌），故 Actions 日志内两步具体通过数（`327 / 352`）**未验证**（注：本机 `pytest --collect-only` 实测 `tests/test_rmb_fx_*.py` 为 `327 tests collected`、`tests/` 为 `352 tests collected`）。 |
| 8 | 测试质量裁量 | **PASS** | 通读 `tests/test_rmb_fx_fx_adapter.py` 全部 16 条 `test_d6a_*`：① 模块顶层仅导入标准库与 `pytest`，`_mod()` 经 `importlib.import_module` 延迟导入（对照 A 实证无 collection error、16 条全精准 failed）；② 无空壳或恒真断言，覆盖正常流与全部 13 类错码及 `PublishError` 透传；③ e2e 闭环（T-15）断言 `snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、`len(provenance["verifiable_source"]) == 6`、`synthetic_fixture == []`、`len(refs) == 2`、Markdown 含 `103.77`/`+0.55%`/`16:30 CST closing`/`17:00 HKT closing`/`pp`/`—（本期无合成夹具条目）` 且不含合成夹具警示与无可核验条目提示、`verify_rendered_report` 通过；确定性测试（T-16）对 `snapshot_dir` 与 `render_dir` 全部落盘文件（4+ 文件）及 `markdown_bytes`/`render_sha256`/`manifest_sha256` 做逐字节等价断言，强度充分（局部去重示例与微弱断言见下节 Suggestion）。 |

---

## 二、问题清单

### 必须修复（Must-Fix）

无。

### 建议改进（Suggestion）

1. **`tests/test_rmb_fx_fx_adapter.py`（`_run_closed_loop` L681-692 与 T-15 L791）**：
   - L684 `related = [r for r in world["fx_rows"] if r.report_month]` 为未使用局部变量，且循环中对 5 个归档文件均统一用 `[world["cfets_oct"]]` 计算签名；虽然 T-05 已完整覆盖去重契约，建议后续改为按各归档实际解析产物分别签名，并以不同 `release_id` 重解析 `cfets_oct.html` 触发 `DEDUP_DUPLICATE`。
   - L791 `assert "-0.98%" in markdown or "0.98%" in markdown` 可收紧为直接断言 `"-0.98%" in markdown`（基期 `7.05` → 当期 `7.12` 对应人民币贬值 `-0.98%`）。
2. **`src/domains/rmb_fx/fx_adapter.py` 与 `adapter_base.py` 边界微调**：
   - `_read_tabular`（`fx_adapter.py:500-511`）跳过空白行后按 `idx + 2` 编号 `csv:row=N`，若 CSV 中间含空行会导致定位行号与物理行号偏移；改为 `enumerate(reader, start=2)` 可严格对齐物理行号。
   - `parse_fx_bilateral_archive`（L565-567）与 `parse_trading_calendar_archive`（L666-668）仅检查 `records[0]` 的必填列名；JSON 归档若后续记录缺键将落入逐字段错码而非 `CODE_ADAPTER_PARSE_FAILED`，可改为逐条检查必填键。
   - `_parse_cfets_text`（L338-340）若同一公告出现多条相同点位的 CFETS 子句，当前仅从 `hits[0]` 提取环比；后续可对所有命中子句的环比做一致性合并校验，避免遗漏跨子句环比冲突。
   - 清理两处未使用导入：`adapter_base.py:14` 的 `import dataclasses`、`fx_adapter.py:17` 的 `PurePath`。
3. **交接报告文档脱敏卫生（`report.md` L49）**：
   - 5 个实现文件与 `impl_diff` 经 `check_redaction` 均为零命中，但对 `report.md` 本身运行 `check_redaction` 在 L49 命中 1 条 `private_path`（系说明 S-1 正则规则时直接书写了 Windows 用户目录通用前缀示例，非真实宿主机路径泄露）；建议后续交接文档也采用转写/字符类写法，使 `.ai/tasks/` 文档同样满足 `check_redaction` 零命中。

---

Decision: PASS
