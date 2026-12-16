# 独立评审报告：Phase 1b 同刻在岸 / 离岸价差离线解析适配器 + `fx.price_intraday` Canonical 扩展 + D6c 复审收口（Task D6d）

## 1. 评审范围

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-onoffshore`（Task D6d，Phase 1b 第四任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 评审方 | `agy`（独立评审方） |
| 仓库 / PR | `virgilshwork/rmb-fx` / PR #20（`feat/rmb-fx-adapter-onoffshore` → `main`） |
| Base SHA（`main`） | `e34d9ed4c37fc564d2557cdeb83975d9206ca08b` |
| 实现提交 `impl_sha` | `96036281c0bccb16a7dc1d73c7f50efc9ab89997`（9 个实现/测试/规范文件） |
| 被评审 PR Head SHA | `ee0b902bf25af71aef2852277619ed01583d476e`（`ea2838bf` 新增任务文档，`ee0b902b` 回填 CI 证据） |
| 评审时间 | `2026-12-16T03:50:12Z` |
| 本地复核环境 | `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`（离线本地复核；未访问 GitHub API，云端 Actions run `49708658824` 标为「未验证」） |

---

## 2. 复核命令与真实输出摘要

### 2.1 分支切换、改动边界、网络导入与错码字面量扫描

```bash
git fetch -q origin && git checkout -q -B feat/rmb-fx-adapter-onoffshore origin/feat/rmb-fx-adapter-onoffshore
git rev-parse HEAD && git rev-parse e34d9ed4
git diff --name-only e34d9ed4..ee0b902b
git diff --name-only e34d9ed4..96036281
git diff --name-only 96036281..ee0b902b
git diff --name-only e34d9ed4..ee0b902b -- requirements.txt .github/workflows/ci.yml tests/fixtures/ \
  tests/test_rmb_fx_spec_traceability.py tests/test_rmb_fx_contracts.py tests/test_rmb_fx_report_snapshot.py \
  tests/test_rmb_fx_renderer.py tests/test_rmb_fx_fx_adapter.py src/domains/rmb_fx/__init__.py \
  src/domains/rmb_fx/adapter_base.py src/domains/rmb_fx/fx_adapter.py src/domains/rmb_fx/fx_monthly.py \
  src/domains/rmb_fx/macro_adapter.py src/domains/rmb_fx/monthly.py src/domains/rmb_fx/policy_events.py \
  src/domains/rmb_fx/renderer.py src/domains/rmb_fx/report_snapshot.py src/domains/rmb_fx/safe_adapter.py \
  src/domains/rmb_fx/safe_view.py src/domains/rmb_fx/versioning.py src/domains/rmb_fx/view.py src/domains/rmb_fx/yield_spread.py
grep -rnE "socket|urllib|requests|httpx|aiohttp|\bhttp\b" \
  src/domains/rmb_fx/onoffshore_adapter.py src/domains/rmb_fx/contracts.py \
  src/domains/rmb_fx/gates.py src/domains/rmb_fx/publish.py src/domains/rmb_fx/parquet_batch.py || echo "NO_NET_MATCH"
grep -rnE "['\"]ADAPTER_[A-Z_]+['\"]" src/domains/rmb_fx/onoffshore_adapter.py || echo "NO_LITERAL_CODE_ADAPTER"
```

真实输出：
- `HEAD` = `ee0b902bf25af71aef2852277619ed01583d476e`，`base` = `e34d9ed4c37fc564d2557cdeb83975d9206ca08b`；
- `e34d9ed4..96036281` 精确 9 个实现/测试/规范文件：`docs/spec/unified_spec_v1_1.md`、`src/domains/rmb_fx/{contracts,gates,onoffshore_adapter,parquet_batch,publish}.py`、`tests/test_rmb_fx_{macro,onoffshore,safe}_adapter.py`；
- `96036281..ee0b902b` 精确 3 个本轮任务文档：`.ai/tasks/20261215-rmb-fx-adapter-onoffshore/round-01/{plan,report,request}.md`；
- 禁改边界列表 `git diff --name-only` 输出为空（`FORBIDDEN_EMPTY_OK`）；网络导入扫描 `NO_NET_MATCH`；`onoffshore_adapter.py` 错码字面量扫描 `NO_LITERAL_CODE_ADAPTER`；
- `git log --format="%H %an <%ae> %s" e34d9ed4..ee0b902b` 确认三笔提交作者均为 `hermes <hermes@local>`。

### 2.2 测试实跑与用例收集计数

```bash
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -v -p no:cacheprovider tests/test_rmb_fx_onoffshore_adapter.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_adapter.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_macro_adapter.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider \
  tests/test_rmb_fx_fx_adapter.py tests/test_rmb_fx_contracts.py tests/test_rmb_fx_gates.py \
  tests/test_rmb_fx_gates_strict.py tests/test_rmb_fx_publish.py tests/test_rmb_fx_parquet.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider \
  tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest --collect-only -q -p no:cacheprovider tests/test_rmb_fx_*.py | tail -n 2
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest --collect-only -q -p no:cacheprovider tests/ | tail -n 2
```

真实输出：
- `tests/test_rmb_fx_onoffshore_adapter.py`：**`14 passed in 5.16s`**（14 条 `test_d6d_*` 全部 PASSED）
- `tests/test_rmb_fx_spec_traceability.py`：**`12 passed in 0.79s`**（零改动）
- `tests/test_rmb_fx_safe_adapter.py`：**`19 passed in 7.05s`**（既有 18 + 新增 `test_d6d_s1_*` 1）
- `tests/test_rmb_fx_macro_adapter.py`：**`18 passed in 26.86s`**（既有 16 + 新增 `test_d6d_s2_*` 2）
- 既有核心与 FX 适配器回归（`fx_adapter` + `contracts` + `gates` + `gates_strict` + `publish` + `parquet`）：**`83 passed in 4.19s`**
- `policy_events` + 既有定向基线（`fx_monthly` + `monthly` + `parquet`）：**`78 passed in 54.19s`**
- 收集计数：`tests/test_rmb_fx_*.py` → **`381 tests collected`**；`tests/` → **`406 tests collected`**

### 2.3 负向对照 A / B / C / D 独立复现（隔离 `mktemp -d` 副本并清理）

```bash
TMP_BASE=$(mktemp -d /tmp/review_d6d_neg.XXXXXX); trap 'rm -rf "$TMP_BASE"' EXIT
# A: 删 onoffshore_adapter.py -> pytest tests/test_rmb_fx_onoffshore_adapter.py
# B: checkout e34d9ed4 publish.py parquet_batch.py -> pytest tests/test_rmb_fx_onoffshore_adapter.py
# C: checkout e34d9ed4 docs/spec/unified_spec_v1_1.md -> pytest tests/test_rmb_fx_spec_traceability.py
# D: 删 onoffshore_adapter.py + checkout e34d9ed4 4 个核心文件 -> 跑既有 3 适配器测试(D1) + 新测试(D2)
```

真实输出：
- **A**：`13 failed, 1 passed in 0.69s`，`NEGCTL_A_EXIT=1`（0 collection error，唯一通过 `test_d6d_intraday_contract_and_gate_validation`）
- **B**：`8 failed, 6 passed in 1.00s`，`NEGCTL_B_EXIT=1`（T-07~T-14 精确失败）
- **C**：`2 failed, 10 passed in 0.87s`，`NEGCTL_C_EXIT=1`（精准失败 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`、`test_d5_1_appendix_a_symbol_and_range_hits`）
- **D1**（`fx_adapter` + `safe_adapter` + `macro_adapter`）：`56 passed in 35.57s`，`NEGCTL_D1_EXIT=0`
- **D2**（`onoffshore_adapter`）：`14 failed in 0.73s`，`NEGCTL_D2_EXIT=1`

与 `report.md` §3 记录的 A `13+1`、B `8+6`、C `2+10`、D `56+14` **完全一致**。

### 2.4 规范附录 A、AST 错码、行号与脱敏自检

```bash
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 -c '... parse_appendix_rows / scan_error_codes_ast / suggest_appendix_updates / check_redaction ...'
```

真实输出：
- `ROWS: 345 ERRS: []`
- `COUNTS: {'模块路径': 19, '枚举与常量': 40, '对象与字段': 30, '错码': 209, '公式与门禁': 47}`
- `AST_TOTAL: 209`（`adapter_base.py: 14`, `gates.py: 26`, `publish.py: 6`, `parquet_batch.py: 27`, `onoffshore_adapter.py: 0`）
- `SUGG_LEN: 0 []`
- `APPENDIX_ERRCODE_CHECK`: `publish.py: mismatches=0`, `parquet_batch.py: mismatches=0`, `gates.py: mismatches=0`
- 关键位移与新增行号逐一命中：`gates.py:342`（`"LAYER_MISMATCH"`）、`gates.py:346`（`def check_macro_series_row`）、`gates.py:361`（`def check_fx_intraday_row`）、`contracts.py:412`（`PHASE1B_OBJECT_LAYERS`）、`contracts.py:418-448`（`class FxPriceIntraday`）、`parquet_batch.py:160-173`（`SCHEMAS["fx.price_intraday"]["v1"]`）、`parquet_batch.py:194-202`（`REQUIRES_RELEASE`）、`parquet_batch.py:512`（`return root / dataset / batch_id`）；新增 17 行起止行号与源码逐行一致。
- `REDACTION_HITS: {}`（12 个涉及文件与 `git diff e34d9ed4..ee0b902b` 全部零命中）。

---

## 3. 八项逐项评审结论

| # | 评审项 | 结论 | 核验依据 |
|---|---|---|---|
| 1 | 边界与禁改 | **PASS** | `git diff --name-only e34d9ed4..ee0b902b` 仅 9 个实现/测试/规范文件 + 3 个本轮任务文档；`impl_sha` 与 `report_sha` 严格分离；既有 4 个适配器、其余 10 个核心/视图/报告模块、`test_rmb_fx_spec_traceability.py`/`test_rmb_fx_fx_adapter.py`/其余既有测试、`tests/fixtures/`、`requirements.txt`、`.github/workflows/ci.yml` 及历史 `.ai/tasks/` 全部零改动；`onoffshore_adapter.py` 无网络库导入、零 `CODE_ADAPTER_*` 裸字面量；`RELEASE_GATE_TABLE_V1` 维持冻结 `MappingProxyType` 且报告层零改动；全量脱敏零命中。 |
| 2 | 契约与门禁 | **PASS** | `FxPriceIntraday` 精确 10 字段顺序与 `SCHEMAS["fx.price_intraday"]["v1"]` 10 列一致；`OBJECT_LAYERS`（8）与 `CANONICAL_OBJECTS`（7）基线未变、`PHASE1B_OBJECT_LAYERS` 单独登记；`object_layer` 与 `check_object_layer` 合并查两表；`check_fx_intraday_row` 覆盖非空文本、可选非空 `venue`、IANA 时区、aware UTC 偏移 0、`quote_timestamp == sampled_at_utc`、偏移一致性、枚举、状态-值一致及 `reported` 正数全部拒绝分支；`REQUIRES_RELEASE` 与 `ROW_GATES["fx.price_intraday"]` 绑定无误。 |
| 3 | 解析 / 时区语义 | **PASS** | `parse_onoffshore_quote_archive` 强制显式偏移 ISO-8601 且校验 `quote_ts.utcoffset() == quote_ts.astimezone(tz).utcoffset()` 归一 UTC；`+08:00` 与 `Z` 同瞬时等价归一；无时区与未知时区（`Mars/Olympus`/`CST`）抛 `VALUE_INVALID`；偏移矛盾及冗余 `sampled_at_utc` 非 UTC/不等抛 `BASIS_MISMATCH`；单位仅接受恒等白名单 `{"cny_per_usd","rate","spot_rate"}`、拒 `bp`/`pips`/`pct`/`万元`；派生列（`spread_*`）全部忽略；异时区同瞬时重复键抛 `DUPLICATE_RECORD`；CSV 空行不偏移物理行号、JSON 严格 `parse_constant`。 |
| 4 | 纯函数与只读视图 | **PASS** | `compute_onoffshore_spread` 产出 16 字段 `OnOffshoreSpread`、`+65.00 / -80.00 / 0.0 pips`（`0.0` 正号）、固定公式 `usd_cnh - usd_cny`；拒绝 1 秒/30 分钟/跨日/跨月/方向错/传错序列（`BASIS_MISMATCH`）及 `withdrawn`/`suppressed`/`NaN`/`Inf`/负/零/naive（`VALUE_INVALID`）；`OnOffshoreSpreadStore.load` 失败不污染旧状态与 `registry`，完整校验 `BatchRef` 哈希/身份/数据集及跨批 `release_id`/业务键载荷冲突（`AMBIGUOUS_RECORD`）；`as_of` 选版准确演进（10-30 09:00 → v1 `+65.0`；13:00 → v2 `+40.0`；10-31 09:00 最新 `withdrawn` → `VALUE_INVALID` 不复活）；同 `available_at` 异载荷 `AMBIGUOUS_RECORD`、同载荷 `+10.0` 不冲突；`list_common_instants` 仅列两侧共同可见瞬时。 |
| 5 | e2e 端到端与确定性 | **PASS** | 复跑 `test_d6d_e2e_2026_10_reuters_cfets_simultaneous_spread_archive_to_store` 与 `test_d6d_e2e_determinism_and_report_layer_zero_interference` 均通过：2026-10 8 行归档经解析→去重→发布→视图精准输出 3 个共同瞬时（`+65.0 / -80.0 / 0.0`）、排除 10-30 16:30 vs 17:00 错位对；双独立目录重跑 `rows.parquet` 与 `manifest.json` 逐字节一致、`OnOffshoreSpread` 逐值一致。 |
| 6 | 测试与负向对照 | **PASS** | `tests/test_rmb_fx_onoffshore_adapter.py` 实跑 `14 passed`；独立隔离副本复现 A（`13 failed, 1 passed`）、B（`8 failed, 6 passed`）、C（`2 failed, 10 passed`）、D（D1 `56 passed` + D2 `14 failed`），退出码分别为 `1/1/1/0/1`，与 `report.md` §3 数值完全一致，无不符项。 |
| 7 | 规范同步 | **PASS** | `tests/test_rmb_fx_spec_traceability.py` 零改动 `12 passed`；附录 A 精确 `345` 行（模块 `19` / 对象 `30` / 枚举与常量 `40` / 错码 `209` / 公式与门禁 `47`）、`ERRS []`、`SUGG 0`；抽查全部新 17 行与位移行号（`check_macro_series_row` 345→346、`parquet_batch.py:194-202`、`:512` 及 `publish.py`/`parquet_batch.py`/`gates.py` 全部错码行）与源码 AST 100% 吻合。 |
| 8 | 报告诚实性与 Part C | **PASS** | Part C 3 条实已落地：① D6c 历史报告零改动、勘误记入 §2.5、`test_rmb_fx_safe_adapter.py` 新增 `test_d6d_s1_safe_section_has_top_level_status_and_fx_uses_flash_status`（19 passed，既有 18 条零放宽）；② `test_rmb_fx_macro_adapter.py` `_build_world` 全部宏/收益率序列与观测改走 CSV 归档解析入口（无残留直接构造），`yield_mode="withdrawn"` 升级为 `yield-oct`(reported) + `yield-oct-wd`(withdrawn) 双版本不复活，新增 2 条 `test_d6d_s2_*`（18 passed，既有 16 条零放宽）；③ Suggestion 3 无需动作。关键偏差（A 组 `13+1`、负向对照管道掩盖 `$?`）均如实披露。`report.md` 存在若干非阻塞措辞/编号笔误，列入 Suggestion。 |

---

## 4. Must-Fix 列表

无。

---

## 5. Suggestion 列表

1. **`report.md` 若干表述与文档口径笔误（非代码缺陷，无需回改已交付内容，后续任务请注意）**：
   - §2.2 称 `parquet_batch.py`「文档字符串 4 处列举同步为 5 项」，实测 `git diff` 仅增 15 行（`SCHEMAS` + `REQUIRES_RELEASE`），`parquet_batch.py:193` 注释仍为 `# 这四类对象是"观测"`；另 §2.2 将 `publish.py`/`parquet_batch.py` 的位移错码误写为「L6 起 `CODE_PUBLISH_*` 常量」，实为 `PublishError`/`BatchReadError` 字面量抛错（`publish.py` 自 `L91` 起）；
   - §4 第 3 条称 `gates.py` 中 `LAYER_MISMATCH`「仍在 341，其余行号不变」，实测 `gates.py:342` 为 `"LAYER_MISMATCH"`（341→342，且 `NOT_A_CONTRACT_OBJECT` 337→338；规范附录 A 已正确更新为 `:342` 与 `:338`）；
   - §2.1 称「受控常量（6 项，入 `__all__`）」，实际 `onoffshore_adapter.__all__` 含 5 项常量（第 6 项 `PHASE1B_OBJECT_LAYERS` 在 `contracts.py`）；
   - §5 AC-6 误写为「`MacroSeries` 样例解析后 `DEDUP_NEW → DEDUP_DUPLICATE`」（实测 T-06 为 `FxPriceIntraday`）；
   - §5 验收对账表改用了自定义 `AC-1 ~ AC-14`（对应 T-01~T-14），未严格沿用 `plan.md` §10 的 `AC-1 ~ AC-13`（导致 `plan.md` AC-12 脱敏未单列，评审方已独立验证 `REDACTION_HITS: {}`），且提交 `ee0b902b` 原地改写了第 107 行 AC-14 单元格（虽同时在文末追加了 §5.2，但严格 append-only 应仅文末追加）。
2. **`gates.check_fx_intraday_row`（`gates.py:377`）夏令时回拨偏移校验建议与适配器对齐**：当前 `gates.py:377` 按 `plan.md` 写成 `quote_ts.utcoffset() != tz.utcoffset(quote_ts)`；本评审实测 `America/New_York` 回拨重叠时段 `2026-11-01T01:30:00-05:00` 时，`onoffshore_adapter.py:286`（`quote_ts.astimezone(tz).utcoffset()`）正确通过，但 `gates.py:377` 因按 wall-clock 默认 `fold=0` 算出 `-04:00` 而误拒合法 EST 时间戳。对当前无 DST 的 `Asia/Shanghai`/`Asia/Hong_Kong`/`UTC` 无影响，后续可将 `gates.py:377` 统一改为 `quote_ts.astimezone(tz).utcoffset()`。
3. **`OnOffshoreSpreadStore.load`（`onoffshore_adapter.py:639-648`）可消除二次 `load_batch` 并强化原子交换**：`L644` 在已赋值 `self._rows`/`self._releases` 后又为每个路径再次调用 `load_batch(path)` 仅取 `manifest.batch_id`；建议在首次循环中直接收集 `new_registry` 列表，待全部批次校验完成后再一次性替换 `self._rows`/`self._releases`/`self._registry`，既减少一半 Parquet 读盘开销又避免极端文件系统波动下的半更新状态。
4. **`parquet_batch.py:193` 注释同步**：后续改动该文件时顺手将 `# 这四类对象是"观测"` 更新为「这五类对象」。
5. **云端 CI 日志复核说明**：本次评审在无外网环境下执行，未通过 GitHub API 拉取 PR #20 run `49708658824` 的实时状态与日志，云端计数标为「未验证」（本地采集数 `381 / 406` 与核心/新增测试实跑全部通过）。

---

## 6. 结论

Decision: PASS
