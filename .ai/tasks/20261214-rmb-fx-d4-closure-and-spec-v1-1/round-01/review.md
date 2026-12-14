# Round-01 终审报告：D4 复审 4 项收口 + 落地统一实施规范 v1.1（Task D5）

> **终审标记**：**FINAL REVIEW（round-01 第 3 次评审 / 终审；针对二轮 `REVISE` 修订提交 `347ee63f` 与 PR #15 最新 head `bd49c863` 的独立终审核验）**

## 评审元信息

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-d4-closure-and-spec-v1-1` |
| 轮次 | `round-01`（**终审**） |
| 评审方 | `agy` |
| 仓库与分支 | `virgilshwork/rmb-fx` / `feat/rmb-fx-d4-closure-and-spec-v1-1`（PR #15 → `main`） |
| 基准 `base_sha` | `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`（短 SHA `15cbccb`） |
| 被评审 `impl_sha` | `5b329600a18938dbcfb5ad685032f4ef374052b4`（短 SHA `5b329600`） |
| 二轮修订提交 | `347ee63fd926be472cf98a3c1ec48d3f499fd9ec`（短 SHA `347ee63f`） |
| PR head SHA | `bd49c8632186e08f28462015f7ea9c84673e268f`（短 SHA `bd49c863`） |
| 评审时间 | `2026-12-14T22:35:00Z` |

> **可信度与脱敏声明**：所有核验结论均附可复现命令与真实输出；GitHub 公共 API 无认证令牌，查询 PR #15 与 Actions run/jobs 均返回 HTTP `200`，查询 `/logs` 返回 HTTP `403`，故云端原始日志内容（依赖版本与精确测试计数）诚实标记为**未验证**。本报告不含任何私网地址、私有路径、邮箱或凭据。

---

## 1. 修订范围核验（`src/` 零改动实证）

```bash
$ git log -n 5 --oneline
bd49c86 (HEAD -> feat/rmb-fx-d4-closure-and-spec-v1-1, origin/feat/rmb-fx-d4-closure-and-spec-v1-1) docs(ai): round-01 review 复审（REVISE）for 20261214-rmb-fx-d4-closure-and-spec-v1-1
347ee63 fix(rmb_fx): 第二轮复审 M-2/N-1/N-2 修订（Task D5）
9bae661 docs(ai): 回填修订头云端 CI（run 49401291935 success）
443e673 docs(ai): round-01 review (REVISE) for 20261214-rmb-fx-d4-closure-and-spec-v1-1
179d791 fix(rmb_fx): 按复审 M-1~M-3 修订统一实施规范与报告（Task D5 修订）

$ git show --stat 347ee63f
 .../round-01/report.md                             | 22 ++++++++++++++++++----
 docs/spec/unified_spec_v1_1.md                     | 17 +++++++++--------
 2 files changed, 27 insertions(+), 12 deletions(-)

$ git show --stat bd49c863
 .../round-01/review.md                             | 395 +++++++++------------
 1 file changed, 170 insertions(+), 225 deletions(-)

$ git diff --stat 5b329600..HEAD -- src/
（无输出，src/ 零改动）
```

核验结论：`347ee63f` 仅改动 `docs/spec/unified_spec_v1_1.md` 与 `report.md` 两个文档文件，`bd49c863` 仅更新二轮 `review.md`，**`src/` 全程零改动**；Part A 经首轮六组隔离测试、负向对照、四组探针及二轮全仓 324 条复跑验证零缺陷、零回归，无需重跑。

---

## 2. 二轮问题关闭状态表（M-2 补 / N-1 / N-2）

| 编号 | 二轮问题摘要 | 终审状态 | 独立核验证据 |
|---|---|---|---|
| **M-2 补** | 附录 A 缺失 `VERSION_ORDER_UNVERIFIED`（`versioning.py:26`）导致 §8.1 S-4 引用悬空；另漏 `RELEASE_REF_NOT_SAME_ROOT`（`parquet_batch.py:519`） | **CLOSED** | ① 实读 `docs/spec/unified_spec_v1_1.md` 附录 A L530–L531：已补齐 `RELEASE_REF_NOT_SAME_ROOT`（`src/domains/rmb_fx/parquet_batch.py:519`）与 `VERSION_ORDER_UNVERIFIED`（`src/domains/rmb_fx/versioning.py:26`）。<br>② 实读源码验证：`src/domains/rmb_fx/versioning.py:23-26` 为 `class VersionOrderUnverified(Exception)` 下 `code = "VERSION_ORDER_UNVERIFIED"`；`src/domains/rmb_fx/parquet_batch.py:518-521` 为 `_fail("RELEASE_REF_NOT_SAME_ROOT", ...)`，逐行吻合；§8.1 S-4 L233 引用已彻底闭合。<br>③ 独立 AST 全量扫描 12 模块：按 `CODE_*` / `*Error("X")` / `_fail("X")` / 类属性 `code = "X"` 四种形式比对为 **189 / 189（0 遗漏）**；更深一层「全量 `raise` 调用 + 全量 `UPPER_SNAKE` 字符串字面量」扫描发现 `parquet_batch.py` 有 2 条经动态参数 `raise raise_as(...)` 抛出的错码（`MANIFEST_MISSING` L586、`MANIFEST_TIMESTAMP_INVALID` L627/L630）及 `monthly.py:569-583` 有 4 条字典映射 `blocker_code`（见第 3 节与第 5 节，均不构成规范事实错误或悬空引用，定性为非阻断 Suggestion）。 |
| **N-1** | §4.2 L141 `取价口径` 错写为不存在的 `sections["fx"]["summary"][series]["time_basis"]` | **CLOSED** | ① 实读 `docs/spec/unified_spec_v1_1.md` §4.2 L141：已修正为 `` `取价口径` 读快照顶层 `summary["fx"][series]["time_basis"]`（由 `sections["fx"]["items"][series]["time_basis"]` 汇总而来，`report_snapshot.py:707-719`） ``。<br>② 实读 `src/domains/rmb_fx/report_snapshot.py:703-723,786-789,1036-1059`：`_build_summary()` 从 `fx.get("items")` 提取 `item.get("time_basis")` 写入 `fx_summary[sid]["time_basis"]`（L719），返回 `{"fx": fx_summary, ...}`（L786-789），赋值给顶层 `payload["summary"]`（L1058）。<br>③ 实读 `src/domains/rmb_fx/renderer.py:307,320-323`：`_fx_tables()` 从顶层 `summary.get("fx")` 取 `smry.get('time_basis')`，与规范完全一致。 |
| **N-2** | 附录 A 5 处行段截断/错位与 `CORRECTION_AFFECTED_SECTIONS` 重复行 | **CLOSED** | 逐项实读 `docs/spec/unified_spec_v1_1.md` 附录 A 与对应源码块核验：<br>1. `snapshot.json`（L532）：`report_snapshot.py:1041-1059` — 源码 L1041 `payload: dict[str, Any] = {` 至 L1058 `"summary": summary,` 与 L1059 `}`，16 顶层键与闭括号精确吻合；<br>2. `pointer.json`（L533）：`report_snapshot.py:99-103` — 源码 L99 `_POINTER_KEYS = (` 至 L102 `ready_for_render` 与 L103 `)`，14 键与闭括号精确吻合；<br>3. `CORRECTION_AFFECTED_SECTIONS`（L308）：原 L532 重复行已删除，合并为单行 `report_snapshot.py:137-143`（覆盖 5 个成员与 L143 闭括号），零重复；<br>4. `PolicyEvent`（L534）：附录 A 实际写入 `policy_events.py:71-83`（实读 L71 `class PolicyEvent:` → L74–L80 完整 7 字段 → L82–L83 类属性 `layer`/`object_name`，止于 L85 `def to_dict` 之前，**包含全部 7 字段且无截断/无越位**；仅 `report.md` §11.3 L199 文字记作 `71-80`，属非阻断微差）；<br>5. `PolicyEventsManifest`（L535）：附录 A 实际写入 `policy_events.py:99-109`（实读 L99 `class PolicyEventsManifest:` → L102–L106 完整 5 字段 → L108–L109 类属性 `layer`/`object_name_static`，止于 L111 `def to_dict` 之前，**包含全部 5 字段且无截断/无越位**；仅 `report.md` §11.3 L199 文字记作 `99-106`，属非阻断微差）。 |

---

## 3. 全量自查输出摘要

### 3.1 附录统计、行号越界、重复行、错码命中与脱敏自查

使用独立 Python AST/正则脚本对 `docs/spec/unified_spec_v1_1.md`（共 536 行）与 `src/domains/rmb_fx/` 全部 14 个模块执行全量核验，真实输出如下：

```text
Spec total lines: 536
Appendix A rows: 273
  模块路径: 14
  对象与字段: 22
  枚举与常量: 26
  错码: 189
  公式与门禁: 22
Appendix A bad_fmt: 0, oob: 0, err_not_found: 0
Duplicate (cat, mod, name): []
Error codes split: CODE_*=87, non-CODE_*=102, total=189
Refs: full_path=274, short_only=7, combined=281, oob=0
Desensitize [347ee63f]: {}
Desensitize [spec]: {}
Desensitize [report]: {}
```

**统计对账（附录 A 实测 vs `report.md` §4 L67–L72）**：

| 指标 | 附录 A 实测 | `report.md` §4 | 对账 |
|---|---:|---:|---|
| 附录 A 总行数 | **273** | 273 | `MATCH` |
| 模块路径 | **14** | 14 | `MATCH` |
| 对象与字段 | **22** | 22 | `MATCH` |
| 枚举与常量 | **26** | 26 | `MATCH` |
| 错码 | **189**（`CODE_*` 87 + 非 `CODE_*` 102） | 189（`CODE_*` 87 + 字面量/辅助/类属性 102） | `MATCH` |
| 公式与门禁 | **22** | 22 | `MATCH` |
| 全文 `src/.../*.py:line` 引用 | **274**（含 7 处短文件名引用共 281 处，0 越界） | §9 AC-8 / §11.3：`refs=274` | `MATCH` |

### 3.2 独立 AST 全量错码扫描（12 个含错码模块）

按 `CODE_*` 常量、`*Error("X")`、`_fail("X")` 与类属性 `code = "X"` 四种形式扫描 14 个 `.py` 文件，并与附录 A 189 条逐模块比对：

```text
Module                  AppA   AST  Missing in AppA  Extra in AppA
fx_monthly.py             21    21  []               []
gates.py                  26    26  []               []
monthly.py                 6     6  []               []
parquet_batch.py          25    25  []               []
policy_events.py          11    11  []               []
publish.py                 6     6  []               []
renderer.py               13    13  []               []
report_snapshot.py        37    37  []               []
safe_view.py              15    15  []               []
versioning.py              5     5  []               []
view.py                    7     7  []               []
yield_spread.py           17    17  []               []
TOTAL                    189   189  0                0
```

**深度补充扫描（遍历全部 `raise` 语句与全部 `^[A-Z][A-Z0-9_]{2,}$` 字面量）实测额外发现**：

```text
MISSING RAISE (动态异常类形参 raise_as):
  parquet_batch.py:586      raise raise_as("MANIFEST_MISSING", ...)
  parquet_batch.py:627,630  raise raise_as("MANIFEST_TIMESTAMP_INVALID", ...)

非抛错型字典映射 blocker_code (PpChangeValue):
  monthly.py:569            "BASE_OBSERVATION_MISSING"
  monthly.py:570,582        "OBSERVATION_WITHDRAWN"
  monthly.py:571,583        "OBSERVATION_SUPPRESSED"
  monthly.py:581            "OBSERVATION_MISSING"
```

裁量判断：上述 2 条 `parquet_batch.py` 动态 `raise_as(...)` 错码（占全部抛错码 2/191）与 4 条 `monthly.py` 字典映射状态码（其码名均已收录于附录 A 其他模块）不涉及任何规范正文错误或悬空引用，不误导 Phase 1b 实现，**不构成 Must-Fix**，列入第 5.2 节 Suggestion。

---

## 4. PR #15 最新 head 云端 CI 对账

通过 GitHub 公共 API 独立核对 PR #15 与最新 head `bd49c863` 的云端 Actions run：

```text
GET /repos/virgilshwork/rmb-fx/pulls/15 -> HTTP 200
  state=open, draft=False, base=main, head.sha=bd49c8632186e08f28462015f7ea9c84673e268f

GET /repos/virgilshwork/rmb-fx/actions/runs/49407805495 -> HTTP 200
  head_sha=bd49c8632186e08f28462015f7ea9c84673e268f
  event=pull_request, status=completed, conclusion=success
  created_at=2026-12-14T22:22:25Z -> updated_at=2026-12-14T22:33:57Z

GET /repos/virgilshwork/rmb-fx/actions/runs/49407805495/jobs -> HTTP 200
  job 152074616164 (test): completed / success, steps 10/10
    5. Show resolved versions: completed / success
    6. Run rmb_fx tests: completed / success
    7. Run full test suite: completed / success

GET /repos/virgilshwork/rmb-fx/actions/runs/49407805495/logs -> HTTP 403（无认证令牌，云端原始日志标记为「未验证」）
```

对账结论：**SHA 一致性 `MATCH`**（`pr_head_sha == ci_head_sha == bd49c8632186e08f28462015f7ea9c84673e268f`，且 `run 49407805495` `pull_request` `10/10` 全部 `success`）；因无认证令牌访问 `/logs` 返回 HTTP `403`，云端原始日志中的依赖版本与 `299 / 324` 精确输出记为**未验证**。

---

## 5. 问题清单

### 5.1 必须修复（Must-Fix，阻断合并）

无

### 5.2 建议改进（Suggestion，非阻断，留待后续清理）

- **S-1（附录 A 深度扫描补充项）**：后续更新规范或建设自动化校验时，顺手补充 `parquet_batch.py` 经 `raise_as(...)` 抛出的 2 条错码（`MANIFEST_MISSING` L586、`MANIFEST_TIMESTAMP_INVALID` L627/L630）以及 `monthly.py:569-583` `PpChangeValue.blocker_code` 字典映射的 4 条阻断码（`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`），并将附录 A L531 `VERSION_ORDER_UNVERIFIED` 注释由「字面量抛错」微调为「异常类属性 `code`」。
- **S-2（文档细节对齐）**：`report.md` §11.3 L199 将 `PolicyEvent` / `PolicyEventsManifest` 记为 `71-80` / `99-106`，而 `docs/spec/unified_spec_v1_1.md` 附录 A L534–L535 实为包含同类 `layer`/`object_name*` 类属性在内的 `71-83` / `99-109`（两者均涵盖全部字段且无越界，后续可统一口径）；另 `report.md` §4 L63 仍写「正文 412 行」（全文实为 536 行）、L80 残留初版 `SPEC_CHECK_OK refs=167`、附录 A L304 `checklist.json` 仍为单行 `renderer.py:749`、L305 `render_manifest.json` 止于 `74-78`（闭括号 L79）、L424 `def check_macro_series_row` 标 `§7`（正文位于 §3.1），均可在后续小修中顺手收口。
- **S-3（持续治理）**：沿用前两轮建议，后续另开小任务新增 `tests/test_spec_traceability.py`，以 AST 自动校验附录 A 行号越界、重复行、错码全量（含 `CODE_*` / `*Error` / `_fail` / `raise_as` / `code = "..."`）与红线词，从根源消除规范漂移。

---

## 6. 终审裁决

Part A 代码（`src/` 零改动）与全仓 324 条测试保持零缺陷零回归；二轮遗留的 3 项 Must-Fix（**M-2 补**、**N-1**、**N-2**）已全部实质性闭环；附录 A 273 行（14 / 22 / 26 / 189 / 22）与 `report.md` §4 完全一致、281 处行号引用 0 越界、189 条错码逐条命中、脱敏扫描 0 命中；PR #15 最新 head `bd49c863` 云端 CI（`run 49407805495`）`10/10` 全部 `success`。无任何阻断合并的 Must-Fix，予以放行。

Decision: PASS
