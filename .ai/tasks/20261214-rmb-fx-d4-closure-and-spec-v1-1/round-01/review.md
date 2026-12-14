# Round-01 独立复审报告：D4 复审 4 项收口 + 落地统一实施规范 v1.1（Task D5）

> **复审标记**：**RE-REVIEW（round-01 第 2 次评审 / 针对首轮 `REVISE` 修订稿的独立复审）**

## 评审元信息

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-d4-closure-and-spec-v1-1` |
| 轮次 | `round-01`（**复审**） |
| 评审方 | `agy` |
| 仓库与分支 | `virgilshwork/rmb-fx` / `feat/rmb-fx-d4-closure-and-spec-v1-1`（PR #15 → `main`） |
| 基准 `base_sha` | `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`（短 SHA `15cbccb`） |
| 首轮被评审 `impl_sha` | `5b329600a18938dbcfb5ad685032f4ef374052b4`（短 SHA `5b329600`，首轮 PR head `c93522e0`） |
| 本轮被评审修订 `impl_sha` | `179d791a313855c89c3c18330361e8e1ab98da26`（短 SHA `179d791a`） |
| 首轮 `review.md` 提交 | `443e673263cfd5c4908f61eb7e2959172f390674`（短 SHA `443e6732`；注：本支线提交顺序为 `c93522e0` → `179d791a` 修订 → `443e6732` 首轮评审入库 → `9bae6612` CI 回填） |
| PR head SHA | `9bae6612d593fb5b5282f0d37d883eaf10529e2c`（短 SHA `9bae6612`） |
| 评审时间 | `2026-12-14T22:16:00Z` |

> **可信度与脱敏声明**：所有「读了 / 跑了」均附可复现命令与真实输出；GitHub 公共 API 无认证令牌，查询 PR #15 与 Actions run/jobs 成功，拉取 `/logs` 返回 HTTP `403`，故云端原始日志内依赖版本与精确测试计数诚实标记为**未验证**。

---

## 1. 首轮结论摘要与修订范围核验

首轮评审（`review.md`，提交 `443e6732`，裁决 `REVISE`）确认 Part A（`src/domains/rmb_fx/renderer.py` 四项修复 U-1 ~ U-4 与 12 条 `test_d5_*` 补测）经六组隔离测试、独立负向对照与四组自建探针验证**零缺陷、无需改代码**；但 Part B 唯一权威规范 `docs/spec/unified_spec_v1_1.md` 存在 3 项会误导 Phase 1b 实现的源码事实错误/遗漏（M-1 ~ M-3）及 `report.md` §4 统计失实，并附 5 项 Suggestion（S-1 ~ S-5）。本轮独立复审核验 `c93522e0..HEAD`（含 `179d791a`、`443e6732`、`9bae6612`）与 `443e6732..HEAD` 全部改动，确认 **`src/` 零变更**，仅改动规范文档、`report.md` 与 `tests/test_rmb_fx_policy_events.py` 删除 1 行恒真断言；但独立深核发现 **M-2 仍未完全关闭（`VERSION_ORDER_UNVERIFIED` 仍缺失于附录 A，§8.1 S-4 依据依然悬空）**，且本轮修订**新引入 1 处规范正文 JSON 路径事实错误（§4.2 L141）与 5 处附录 A 行号截断/重复缺陷（L530–L534）**。

### 1.1 Git 修订范围与 `src/` 零变更实证

```bash
$ git log -n 6 --oneline
9bae661 (HEAD -> feat/rmb-fx-d4-closure-and-spec-v1-1, origin/feat/rmb-fx-d4-closure-and-spec-v1-1) docs(ai): 回填修订头云端 CI（run 49401291935 success）
443e673 docs(ai): round-01 review (REVISE) for 20261214-rmb-fx-d4-closure-and-spec-v1-1
179d791 fix(rmb_fx): 按复审 M-1~M-3 修订统一实施规范与报告（Task D5 修订）
c93522e docs(ai): 回填 round-01 云端 CI 结果（PR #15）
52b936f docs(ai): round-01 report for 20261214-rmb-fx-d4-closure-and-spec-v1-1
5b32960 feat(rmb_fx): D4 复审 4 项收口 + 落地统一实施规范 v1.1（Task D5）

$ git diff --stat 443e6732..HEAD
 .ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/report.md | 10 +++++++++-
 1 file changed, 9 insertions(+), 1 deletion(-)

$ git diff --stat c93522e0..HEAD
 .ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/report.md |  42 +++-
 .ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/round-01/review.md | 280 +++++++++++++++++++++
 docs/spec/unified_spec_v1_1.md                                        | 158 ++++++++++--
 tests/test_rmb_fx_policy_events.py                                    |   1 -
 4 files changed, 457 insertions(+), 24 deletions(-)

$ git diff --stat c93522e0..HEAD -- src/
（无输出，src/ 零变更）
```

> 注：实际首轮 `review.md` 提交 SHA 为 `443e6732`（而非 `443e6738`），且修订提交 `179d791a` 位于 `443e6732` 之前、首轮 PR head `c93522e0` 之后；故以 `c93522e0..HEAD` 核验全部实质修订，以 `443e6732..HEAD` 核验 CI 回填。`c93522e0..HEAD` 新增行脱敏扫描（私网 IP / 私有路径 / 个人邮箱 / 凭据令牌）全部 0 命中。

### 1.2 首轮 Must-Fix（M-1 ~ M-3）关闭状态表

| 编号 | 首轮问题摘要 | 复审状态 | 独立核验证据 |
|---|---|---|---|
| **M-1** | `versioning.py` 错划进 Canonical 写入层且职责描述错；`__init__.py` 错写成「仅暴露包路径」 | **CLOSED** | 实读 `docs/spec/unified_spec_v1_1.md` §2.2 L46–L47：`versioning.py` 已从 Canonical 发布层移至只读分析 / 选版层，描述为「共享选版内核（纯内存实现，不做任何持久化读写）」；附录 A L275 同步为「共享选版内核：纯内存实现，不做任何持久化读写」，与 `src/domains/rmb_fx/versioning.py:1` 逐字吻合；附录 A L264 改为「聚合导出公开符号（纯 re-export，无业务逻辑）」，与 `src/domains/rmb_fx/__init__.py:11-113`（`__all__` 导出 46 个符号、无业务逻辑）吻合。 |
| **M-2** | §5.2 遗漏 `view.py:286-310` 仍含 `ROW_NUMBER` 历史方法警示；§8.1 S-4 指向附录 A 不存在条目 | **未关闭** | ① §5.2 L161 已补「历史遗留陷阱」段，明示 `src/domains/rmb_fx/view.py:286-310` 的 `ViewStore.select_as_of()` 现网仍保留 `ROW_NUMBER() OVER (... ORDER BY r.available_at_epoch DESC, o.release_id DESC)`、属历史底层辅助方法、严禁正式月报/快照链路调用（已到位）；② 附录 A 已补 `AVAILABLE_AT_AMBIGUOUS`（L468，`monthly.py:320`）与 `ViewStore.select_as_of`（L535，`view.py:286-310`）；③ **但 §8.1 S-4 L233 依据明确指向「附录 A 错码 `AVAILABLE_AT_AMBIGUOUS`（`monthly.py`）、`VERSION_ORDER_UNVERIFIED`（`versioning.py`）与 `ViewStore.select_as_of`（`view.py:286-310`）」，独立脚本全表检索附录 A 实测：`VERSION_ORDER_UNVERIFIED` 仍为 0 行（缺失）！** 实读 `src/domains/rmb_fx/versioning.py:23-26,126`，其为异常类属性 `VersionOrderUnverified.code = "VERSION_ORDER_UNVERIFIED"`，未被仅匹配 `XError("...")` 的提取脚本扫入，导致 §8.1 S-4 悬空引用未消除，且 `report.md` §11 L172 自称已指向具体行与事实不符。 |
| **M-3** | 附录 A 错码仅覆盖 6/12 模块，漏 6 核心模块 73 错码；`report.md` §4 自称 12 模块全量失实 | **CLOSED（附 2 处全量漏提注记）** | 独立 Python 脚本核验附录 A 共 **272 行**（模块路径 **14** / 对象与字段 **22** / 枚举与常量 **27** / 错码 **187** / 公式与门禁 **22**），与 `report.md` §4 统计完全一致；错码已覆盖全部 **12 个模块**（详见下方实测分布），全部 279 处全文 `file:line` 0 越界，187 条错码 0 条未在该行命中。但 AST 全量比对发现「全量」仍有 2 处非 `XError("...")` 形式漏提：`versioning.py:26` 的 `VERSION_ORDER_UNVERIFIED`（直接导致 M-2 未关闭）与 `parquet_batch.py:519` 的 `_fail("RELEASE_REF_NOT_SAME_ROOT", ...)`；另 `report.md` §4 L71 称「6 个模块字符串字面量抛错 100 条」实为 9 个模块（详见第 5 节）。 |

**独立脚本实测附录 A 12 模块错码分布（共 187 条 = 87 条 `CODE_*` + 100 条字面量抛错）**：

```text
Total Appendix A rows: 272
  模块路径: 14 | 对象与字段: 22 | 枚举与常量: 27 | 错码: 187 | 公式与门禁: 22
OOB / bad format refs: 0 | Error code string NOT on referenced line: 0

模块              附录A总计  CODE_*  字面量  源码AST全量  缺失错码
fx_monthly.py         21      10      11        21      []
gates.py              26       0      26        26      []
monthly.py             6       0       6         6      []
parquet_batch.py      24       0      24        25      ['RELEASE_REF_NOT_SAME_ROOT'] (L519 _fail)
policy_events.py      11      11       0        11      []
publish.py             6       0       6         6      []
renderer.py           13      13       0        13      []
report_snapshot.py    37      37       0        37      []
safe_view.py          15       6       9        15      []
versioning.py          4       0       4         5      ['VERSION_ORDER_UNVERIFIED'] (L26 class attr)
view.py                7       0       7         7      []
yield_spread.py       17      10       7        17      []
合计                 187      87     100       189      2 条（见 M-2 / N-1~N-2）
```

---

## 2. S-1 ~ S-5 处置与新增内容特别裁量核对

| 编号 | 处置状态 | 独立核对结论与源码实证 |
|---|---|---|
| **S-1** | **部分完成，但新引入事实错误与行号缺陷** | ① **§2.2.1 四组路径模板**（L56–L59）：逐一核对源码 `parquet_batch.py:497`（`root / dataset / batch_id`）、`report_snapshot.py:1143-1144`（`out_dir/report.snapshot/{report_kind}/{YYYY-MM}/v{N}`）、`policy_events.py:362-364`（`out_dir/report.policy_events/{YYYY-MM}/policy_events.json`）、`renderer.py:826-828`（`out_dir/report.render/{report_kind}/{YYYY-MM}/v{N}`），**4 组模板全部吻合**。<br>② **§4.2 表 1.1 / 1.2 表头与无墙钟约束**（L139–L142）：表 1.1（9 列：`序列 \| 报价方向 \| 取价口径 \| 基期点位 \| 期末点位 \| 原始报价变动率 \| 人民币升贬值 \| 方向 \| 升贬值公式`）与表 1.2（6 列：`序列 \| 基期点位 \| 期末点位 \| 官方公告环比 \| 点位重算环比 \| 勾稽差值`）与 `renderer.py:316,335` 逐字吻合；无墙钟约束属实。**但新增 L141 出现事实错误（N-1）**：写称「`取价口径` 读 `sections["fx"]["summary"][series]["time_basis"]`」，而源码 `sections["fx"]`（`fx_monthly.py:656-666`）**根本无 `summary` 键**，`renderer.py:307,320-323` 实际读取顶层 **`summary["fx"][series]["time_basis"]`**（由 `report_snapshot.py:707-719` 从 `sections["fx"]["items"][series]["time_basis"]` 汇总）。<br>③ **§3.2 / §3.3 键集与枚举**：AST 实测 `snapshot.json` 16 键（`report_snapshot.py:1041-1059`）、`correction_notice` 15 键（`report_snapshot.py:1595-1611`）、`pointer.json` 14 键（`report_snapshot.py:99-103`）、`policy_events` 5 键（`policy_events.py:112-118`）、`checklist.json` 16 键（`renderer.py:749-766`）、`render_manifest.json` 13 键（`renderer.py:74-79`）、`CORRECTION_AFFECTED_SECTIONS` 5 值（`fx`/`safe`/`yield_spread`/`macro`/`summary`），**正文键数与成员全对**。<br>④ **但附录 A 新增 L530–L534 出现 4 处截断/错位行号与 1 处重复行（N-2）**，且附录 A 未补 `correction_notice` 15 键行（详见第 3 节与第 5 节）。 |
| **S-2** | **部分完成** | ① L412 `mom_reconciliation_diff_pp` 已修正为 `fx_monthly.py:625`（实为 `self_mom_pct - result["official_mom_pct"]` 实际计算行，吻合；建议 `624-625` 涵盖赋值左值）；<br>② L421–L429 `def` 行章节已由 `§6` 批量改为 `§7`（其中 L424 `def check_macro_series_row` 在正文位于 §3.1 L85，归 `§3` 更贴切）；<br>③ **未完成项**：L304 `checklist.json` 仍为单行 `renderer.py:749`（未改 `749-766`），与 `report.md` §11 L175「`checklist.json` 等改起止行段」自述不符；L305 `render_manifest.json` 为 `74-78`（闭括号在 L79）。 |
| **S-3** | **CLOSED** | `git diff c93522e0..HEAD -- tests/` 实证已精准删除 `tests/test_rmb_fx_policy_events.py:304` 恒真断言 `assert list(staging.glob(".staging-*")) == [] or True`，保留其后 2 条真实断言（`policy_events.json` 存在与 `.staging-` 前缀检查）。 |
| **S-4** | **按建议留待后续** | `report.md` §11 L177 如实声明需另开任务新增 `tests/test_spec_traceability.py`（本轮路径范围外）；本次修订中新增行号截断、重复行与正则漏提 `VersionOrderUnverified` 进一步印证该自动化校验的必要性。 |
| **S-5** | **部分闭环** | `report.md` §11.2 已回填修订头 `443e6732` 的云端 `run 49401291935`（`pull_request`，`success`）（注：§11 表 L178 写「见 §8 补记」实为 §11.2）；但未附新 head 云端原始日志中的 `Show resolved versions` / `299 passed` / `324 passed` 摘要，评审方无令牌查 `/logs` 返回 HTTP `403`，仍记**未验证**。 |

---

## 3. 新增抽检 25 条结果表（覆盖五类 + 新加 6 个字面量错码模块每模块 ≥1 条）

以下 25 条均由独立 Python 脚本实读对应 `src/domains/rmb_fx/*.py` 精确行号核对：

| # | 文档行 | 类别 | 标识名 | 引用 `file:line` | 实读源码核对结果 | 判定 |
|---:|---:|---|---|---|---|---|
| 1 | L264 | 模块路径 | `src/domains/rmb_fx/__init__.py` | `__init__.py:1` | 描述「聚合导出公开符号（纯 re-export，无业务逻辑）」，实读 L11–L113 导出 46 符号且无业务逻辑 | **对** |
| 2 | L275 | 模块路径 | `src/domains/rmb_fx/versioning.py` | `versioning.py:1` | 与源码 L1 docstring「共享选版内核：纯内存实现，不做任何持久化读写」逐字吻合 | **对** |
| 3 | L276 | 模块路径 | `src/domains/rmb_fx/view.py` | `view.py:1` | 与源码 `ViewStore`（已发布批次 → 内存 DuckDB）职责吻合 | **对** |
| 4 | L304 | 对象与字段 | `checklist.json`（16 键） | `renderer.py:749` | 16 键与 L749–L766 逐一吻合；但仅标首行 `749`，未如 `report.md` §11 所称改为起止行段 `749-766` | **半对（单行未改段）** |
| 5 | L530 | 对象与字段 | `snapshot.json`（flash / official）16 顶层键 | `report_snapshot.py:1041-1057` | 16 键名全对；**但行段 `1041-1057` 截断了第 16 个键 `"summary"`（位于 L1058）与闭括号（L1059）** | **错（行段截断，N-2）** |
| 6 | L531 | 对象与字段 | `pointer.json` 14 键 | `report_snapshot.py:99-106` | `_POINTER_KEYS` 14 键实位于 **L99–L103**；L105–L106 是无关章节注释 `# 固定 v1 分级发布门禁` | **错（行段越位，N-2）** |
| 7 | L533 | 对象与字段 | `PolicyEvent`（7 字段） | `policy_events.py:71-73` | 7 字段名全对；**但 L71–L73 仅含 `class PolicyEvent:` + docstring + 空行，0 个字段在内（7 字段在 L74–L80）** | **错（行段不含字段，N-2）** |
| 8 | L534 | 对象与字段 | `PolicyEventsManifest`（5 字段） | `policy_events.py:99-103` | 5 字段名全对；**但 L99–L103 仅含前 2 字段，截断 `manifest_sha256`（L104）、`schema_version`（L105）、`object_name`（L106）** | **错（行段截断，N-2）** |
| 9 | L308 | 枚举与常量 | `CORRECTION_AFFECTED_SECTIONS` | `report_snapshot.py:137` | L137 为该常量定义首行，但**与 L532 重复列两次** | **错（重复行，N-2）** |
| 10 | L311 | 枚举与常量 | `RELEASE_GATE_TABLE_V1` | `report_snapshot.py:174` | `RELEASE_GATE_TABLE_V1: Mapping[str, ReleaseGatePolicy] = MappingProxyType({` 精确吻合 | **对** |
| 11 | L532 | 枚举与常量 | `CORRECTION_AFFECTED_SECTIONS` | `report_snapshot.py:137-142` | 5 值与 L138–L142 吻合，但**与 L308 重复**且闭括号在 L143 | **错（重复行，N-2）** |
| 12 | L355 | 错码 | `CODE_RENDER_SNAPSHOT_MISMATCH` | `renderer.py:72` | `CODE_RENDER_SNAPSHOT_MISMATCH = "RENDER_SNAPSHOT_MISMATCH"` 精确吻合 | **对** |
| 13 | L448 | 错码（新模块） | `AVAILABLE_AT_MISMATCH` | `gates.py:101` | 源码 L101 精确含 `"AVAILABLE_AT_MISMATCH",` | **对** |
| 14 | L460 | 错码（新模块） | `FX_KIND_CONFLICT` | `gates.py:221` | 源码 L221 精确含 `"FX_KIND_CONFLICT",` | **对** |
| 15 | L468 | 错码（新模块） | `AVAILABLE_AT_AMBIGUOUS` | `monthly.py:320` | 源码 L320 精确含 `"AVAILABLE_AT_AMBIGUOUS",` | **对** |
| 16 | L470 | 错码（新模块） | `INVALID_COMBINED_MONTH` | `monthly.py:456` | 源码 L456 精确含 `"INVALID_COMBINED_MONTH",` | **对** |
| 17 | L483 | 错码（新模块） | `RELEASE_COVERAGE_MISSING` | `parquet_batch.py:571` | 源码 L571 精确含 `"RELEASE_COVERAGE_MISSING",` | **对** |
| 18 | L501 | 错码（新模块） | `BATCH_EXISTS` | `publish.py:139` | 源码 L139 精确含 `raise PublishError("BATCH_EXISTS", ...)` | **对** |
| 19 | L515 | 错码（新模块） | `AMBIGUOUS_LOGICAL_KEY` | `versioning.py:167` | 源码 L167 精确含 `"AMBIGUOUS_LOGICAL_KEY",` | **对** |
| 20 | L520 | 错码（新模块） | `VIEW_SCOPE_UNSUPPORTED` | `view.py:207` | 源码 L207 精确含 `"VIEW_SCOPE_UNSUPPORTED",` | **对** |
| 21 | L412 | 公式与门禁 | `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` | `fx_monthly.py:625` | 源码 L624–L625 为实际计算行，已由旧版 L532 修正 | **对** |
| 22 | L421 | 公式与门禁 | `def classify_domain_issue` | `report_snapshot.py:206` | 函数定义与 `§7` 章节均吻合 | **对** |
| 23 | L424 | 公式与门禁 | `def check_macro_series_row` | `gates.py:345` | 函数定义 L345 吻合；对应章节标 `§7`，实位于正文 §3.1 L85（宜改 `§3`） | **半对（章节微偏）** |
| 24 | L427 | 公式与门禁 | `def verify_rendered_report` | `renderer.py:946` | 函数定义 L946 与 `§7` 章节均吻合 | **对** |
| 25 | L535 | 公式与门禁 | `ViewStore.select_as_of`（历史底层辅助方法） | `view.py:286-310` | L286–L310 精确涵盖完整方法体及 `ROW_NUMBER() ... ORDER BY r.available_at_epoch DESC, o.release_id DESC`，对应 `§5` 吻合 | **对** |

抽检统计（25 条）：**17 条完全正确、2 条轻微瑕疵（#4、#23）、6 条新增行号错误/重复行（#5、#6、#7、#8、#9/#11）**；此外 6 个新提取字面量错码模块抽检 8 条 **8/8 精确命中**。

---

## 4. 复跑测试与 PR #15 云端 CI 对账

### 4.1 本地实跑测试（HEAD `9bae6612`，环境 `Python 3.12.16` / `duckdb 1.5.5` / `pytest 8.4.2`）

```bash
$ python3 -c "import sys, duckdb, pytest; print('Python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"
Python 3.12.16 duckdb 1.5.5 pytest 8.4.2

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py
7 passed in 0.15s    (exit=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py
20 passed in 88.47s (0:01:28)    (exit=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py
299 passed in 432.26s (0:07:12)    (exit=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/
324 passed in 433.18s (0:07:13)    (exit=0)
```

| 测试集 | 期望数 | 本地复审实测（`9bae6612`） | 耗时 | 退出码 | 对账 |
|---|---:|---|---:|---:|---|
| `tests/test_rmb_fx_policy_events.py` | 7 | `7 passed`（0 failed / 0 skipped / 0 errors） | 0.15s | 0 | `MATCH` |
| `tests/test_rmb_fx_renderer.py` | 20 | `20 passed`（0 failed / 0 skipped / 0 errors） | 88.47s | 0 | `MATCH` |
| `tests/test_rmb_fx_*.py` | 299 | `299 passed`（0 failed / 0 skipped / 0 errors） | 432.26s | 0 | `MATCH` |
| `tests/` | 324 | `324 passed`（0 failed / 0 skipped / 0 errors） | 433.18s | 0 | `MATCH` |

结论：Part A 源码（`src/` 零改动）与全仓 324 条测试 **100% 通过，零回归**。

### 4.2 PR #15 最新 head 云端 CI 独立核对（GitHub 公共 API）

```text
GET /repos/virgilshwork/rmb-fx/pulls/15 -> HTTP 200
  state=open, draft=False, base=main, head.sha=9bae6612d593fb5b5282f0d37d883eaf10529e2c

GET /repos/virgilshwork/rmb-fx/actions/runs/49403916429 -> HTTP 200
  head_sha=9bae6612d593fb5b5282f0d37d883eaf10529e2c, event=pull_request, status=completed, conclusion=success
  job 152060837733 (test): completed / success, steps 10/10 (含 Show resolved versions / Run rmb_fx tests / Run full test suite 全 success)
  /logs -> HTTP 403（无认证令牌，云端原始日志内依赖版本与精确测试计数标记为「未验证」）

GET /repos/virgilshwork/rmb-fx/actions/runs/49401291935 -> HTTP 200
  head_sha=443e673263cfd5c4908f61eb7e2959172f390674, event=pull_request, status=completed, conclusion=success
  job 152051520681 (test): completed / success, steps 10/10；/logs -> HTTP 403（未验证）
```

对账结论：**SHA 一致性 `MATCH`**（`local_sha == ci_head_sha == pr_head_sha == 9bae6612d593fb5b5282f0d37d883eaf10529e2c`，且 `run 49403916429` 为 `pull_request / success` `10/10`）；云端原始日志依赖版本与 `299/324` 计数因 `/logs` HTTP `403` 为**未验证**。

---

## 5. 问题清单（必须修复 / 建议改进）

> **裁量说明**：Part A 代码与测试依然**零缺陷、零回归、无需改动**；但本轮修订仍遗留首轮 Must-Fix **M-2** 未闭环，并在新增规范正文与附录行中引入了 2 项新的源码事实/行号错误（N-1、N-2）。以下仅改 `docs/spec/unified_spec_v1_1.md` 与 `report.md` 约十余行即可彻底闭环，无任何代码风险。

### 5.1 必须修复（Must-Fix，阻断合并）

- **M-2（首轮未关闭：附录 A 仍缺失 `VERSION_ORDER_UNVERIFIED`，§8.1 S-4 依据依然悬空）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` §8.1 S-4 L233、附录 A L512–L515（`versioning.py` 段）。
  - **事实**：§8.1 S-4 L233 依据指向「附录 A 错码……`VERSION_ORDER_UNVERIFIED`（`versioning.py`）」，但附录 A 中并无 `VERSION_ORDER_UNVERIFIED` 行（仅含 4 条 `SelectionError` 字面量错码），漏掉了 `src/domains/rmb_fx/versioning.py:26` 的 `VersionOrderUnverified.code = "VERSION_ORDER_UNVERIFIED"`（于 L126 抛出）。同时 AST 全量比对显示 `src/domains/rmb_fx/parquet_batch.py:519` 的 `_fail("RELEASE_REF_NOT_SAME_ROOT", ...)` 亦被正则漏提。
  - **修复要求**：在附录 A「错码」类别补齐 `VERSION_ORDER_UNVERIFIED`（`src/domains/rmb_fx/versioning.py:26`）以闭合 §8.1 S-4 引用，并一并补齐 `RELEASE_REF_NOT_SAME_ROOT`（`src/domains/rmb_fx/parquet_batch.py:519`）使「12 模块全量错码」名副其实。

- **N-1（本轮修订新引入：§4.2 L141 `取价口径` 读取路径与源码事实相悖）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` §4.2 L141。
  - **事实**：规范写称「`取价口径` 读 `sections["fx"]["summary"][series]["time_basis"]`」，但源码 `sections["fx"]`（`fx_monthly.py:656-666`）**根本不存在 `summary` 键**；`renderer.py:307,320-323` 实际读取的是快照顶层 **`summary["fx"][series]["time_basis"]`**（由 `report_snapshot.py:707-719` 从 `sections["fx"]["items"][series]["time_basis"]` 汇总）。下游按 SSOT 路径取值会直接 `KeyError` / 取空。
  - **修复要求**：将 §4.2 L141 修正为 `` `summary["fx"][series]["time_basis"]`（源于 `sections["fx"]["items"][series]["time_basis"]`） ``。

- **N-2（本轮修订新引入：附录 A L530–L534 四处行段截断/错位与 `CORRECTION_AFFECTED_SECTIONS` 重复行）**
  - **位置**：`docs/spec/unified_spec_v1_1.md` 附录 A L308、L530–L534；`report.md` §4 / §11 统计数字。
  - **事实**：本轮新增 5 行中 4 行行号与声明对象严重错位、1 行与既有行重复：
    1. L533 `PolicyEvent`（7 字段）标 `policy_events.py:71-73`（仅含类声明与 docstring，**0 个字段在内**，7 字段在 `74-80`）→ 须改为 `policy_events.py:71-80`；
    2. L534 `PolicyEventsManifest`（5 字段）标 `policy_events.py:99-103`（截断后 3 个字段 `manifest_sha256` / `schema_version` / `object_name`）→ 须改为 `policy_events.py:99-106`；
    3. L530 `snapshot.json`（16 顶层键）标 `report_snapshot.py:1041-1057`（截断第 16 键 `"summary"` L1058 与闭括号 L1059）→ 须改为 `report_snapshot.py:1041-1059`；
    4. L531 `pointer.json`（14 键）标 `report_snapshot.py:99-106`（`_POINTER_KEYS` 止于 L103，L105–L106 为无关注释）→ 须改为 `report_snapshot.py:99-103`；
    5. L308 与 L532 重复列出 `CORRECTION_AFFECTED_SECTIONS`（且 L532 `137-142` 缺闭括号 L143）→ 须合并为单行 `report_snapshot.py:137-143`。
  - **修复要求**：修正上述 5 处附录行段与去重，并同步更新 `report.md` §4 与 §11 中的实际总行数与五类计数。

### 5.2 建议改进（Suggestion，非阻断，建议修订时顺手收口）

- **S-1'（附录 A 细节收口）**：L304 `checklist.json` 由 `renderer.py:749` 改为起止行段 `renderer.py:749-766`（与 `report.md` §11 S-2 自述一致）；L305 `render_manifest.json` 改为 `renderer.py:74-79`；附录 A 补齐 `correction_notice`（15 键，`report_snapshot.py:1595-1611`）；L424 `def check_macro_series_row` 对应章节由 `§7` 改为 `§3`。
- **S-2'（`report.md` 陈旧/笔误数字对齐）**：§4 L63「正文 412 行」（实测 `docs/spec/unified_spec_v1_1.md` 现为 535 行）、§4 L71「6 个模块字符串字面量抛错 100 条」（实为 9 个模块：6 个非 `CODE_*` 模块 73 条 + `fx_monthly` 11 / `safe_view` 9 / `yield_spread` 7）、§4 L80 残留初版 `SPEC_CHECK_OK refs=167`、§11 L178「见 §8 补记」（实为 §11.2），建议一并同步。
- **S-3'（后续治理保留）**：沿用首轮 S-4（后续另开小任务新增 `tests/test_spec_traceability.py` 自动校验附录 A 行号/标识符/重复行/红线词）与 S-5（有令牌环境留存最新 head 云端 `Show resolved versions` 与 `299/324` 原始日志摘要）。

---

## 6. 复审最终裁决

Part A 代码与全仓 324 条测试及 PR #15 最新 head `9bae6612` 云端 CI（`run 49403916429`）均已通过、零回归；M-1 与 S-3 已扎实关闭，M-3 已覆盖全部 12 模块。但首轮 Must-Fix **M-2** 因附录 A 仍缺 `VERSION_ORDER_UNVERIFIED` 而导致 §8.1 S-4 依据继续悬空，且本轮修订在 SSOT 中新引入了 §4.2 L141 不存在的 JSON 路径（**N-1**）与附录 A 新增 5 行的行段截断/重复问题（**N-2**）。请仅针对 M-2、N-1、N-2 修订 `docs/spec/unified_spec_v1_1.md` 与 `report.md`（并顺手收口 S-1'、S-2'），零代码改动，推送并待新 head CI 跑绿后即可快速复审放行。

Decision: REVISE
