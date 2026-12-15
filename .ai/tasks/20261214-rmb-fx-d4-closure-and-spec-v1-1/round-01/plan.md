# 实现计划：D4 复审 4 项收口（renderer 修复与测试补强）+ 落地统一实施规范 v1.1（Task D5）

---

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-d4-closure-and-spec-v1-1`（Task D5） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`（短 SHA `15cbccb`，PR #14 合并提交） |
| 任务分支与当前起点 | `feat/rmb-fx-d4-closure-and-spec-v1-1`（HEAD `dcdab3dbcdaf00624a1a1ef1257f9a08b3892ade`，短 SHA `dcdab3d`）→ `main` |
| 规划方 / 执行方 | `agy`（仅产出本计划，不改源码与测试）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（实测 `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`） |
| 授权边界 | 仅收口 `renderer.py` 4 项非阻断缺陷、补齐测试与落地规范文档；**禁止**修改任何 Canonical 表结构或迁移金额列物理类型（锁定 `DOUBLE`）、**禁止**改动历史产物或触碰生产目录/镜像；本任务**不构成**外部抓取或生产上线授权 |

### 1.1 D1 ~ D5 路线顺序

按既定顺序 `D1 → D2 → D3 → D4 → D5` 推进：

1. **D1**（PR #11，`11505ea`）：FX 双边汇率人民币升幅方向口径（`rmb_appreciation_pct`）+ CFETS 勾稽差值留痕（`mom_reconciliation_diff_pp`）。
2. **D2**（PR #12，`22318ff`）：`report.snapshot` 固定 `v1` 分级发布门禁（`flash` / `official` / `correction_notice`、`RELEASE_GATE_TABLE_V1`）与上游批次复验（`verify_snapshot_inputs`）。
3. **D3**（PR #13，`d354475`）：宏观特例规则（`E` 频两段式阶梯利率、1–2 月合并期隔离、`pp` 百分点变动、5 态 `display_status` 与 7 键 `prior_reference`）+ `macro.series` 12 列契约。
4. **D4**（PR #14，`15cbccb`）：`policy_events.py` 结构化人工政策事件清单、`report_snapshot.py` 可选内嵌绑定、`renderer.py` 只读离线渲染器与 2026-10 Phase 1a 三大端到端合成验收。
5. **D5（本任务）**：Part A 收口 D4 复审登记的 4 项 Suggestion（`U-1` / `U-2` / `U-3` / `U-4` + `S-4` 补测）；Part B 落地仓库唯一权威实施规范 `docs/spec/unified_spec_v1_1.md`。

### 1.2 D4 评审结论与报告勘误摘录

核自 `.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/review.md` 与 `report.md` §11：

- **评审裁决**：`Decision: PASS`（一次通过，AC-1 ~ AC-12 全部 `PASS`，`Must-Fix: 无`）。
- **4 条非阻断建议（Suggestions，统一交 D5 收口）**：
  - `S-1`（`U-1`）：`renderer.py` L466 误用 `STATUS_READY` 比较 `"ok"`，导致正常 `official` 月报 4.1 节多印空 `**利差状态与原因**\n\n- —`。
  - `S-2`（`U-2`）：`renderer.py` L305–L335 将 `time_basis` 错放于表 1.2（指数，恒 `None`）而省略于表 1.1（双边）。
  - `S-3`（`U-3` / `U-4`）：`_metrics_block` 在仅外传 `policy_events` 时漏填 `metrics["policy_events"]`；`verify_rendered_report` 阶段 6 未核对 `snapshot_generated_at`。
  - `S-4`：补齐 `report.md` §7 披露的 5 项未覆盖子场景（评审探针 5d-1 ~ 5d-5 已独立实证现网行为正确，仅缺回归断言）+ `VERIFIED_DATE_ONLY` 真实门禁边界用例（探针 5e 已实证）+ 含政策事件 `official` 上的 `correction_notice` 回归用例（探针 5b/5c 已实证）。
- **D4 `report.md` §11.1 勘误**：D4 实现提交 `42872cc0` 实测 diffstat 为 `6 files changed, 2679 insertions(+), 4 deletions(-)`（其中 `report_snapshot.py | +88/-4`），原报告 §2 笔误已以 append-only 勘误纠正。

### 1.3 起点测试基线计数（六条自洽）

| 组别 | 测试范围 | 基线通过数 |
|---|---|---:|
| ① | `tests/test_rmb_fx_policy_events.py` | 6 |
| ② | `tests/test_rmb_fx_renderer.py` | 10 |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 38 |
| ④ | 既有定向（`test_rmb_fx_fx_monthly.py` 34 + `test_rmb_fx_monthly.py` 24 + `test_rmb_fx_parquet.py` 13） | 71 |
| ⑤ | `tests/test_rmb_fx_*.py`（`rmb_fx` 全量） | 287 |
| ⑥ | `tests/`（仓库全量，含 25 条非 `rmb_fx` 用例） | 312 |

---

## 2. 现状基线核对

以下全部证据均基于对 `HEAD = dcdab3d`（源码与 `15cbccb` 逐字节一致）实读确认。

### 2.1 四项代码缺陷实证（`src/domains/rmb_fx/renderer.py`）

#### U-1：`_yield_lines` 正常态多印空「利差状态与原因」块

- **源码位置**：`src/domains/rmb_fx/renderer.py` L465–L476
  ```python
  465:     section_advisories = [a for a in advisories if a.get("section") == "yield_spread"]
  466:     if status != STATUS_READY or monthly.get("spread_status") != "ok" \
  467:             or change.get("change_status") != "ok":
  468:         lines.append("**利差状态与原因**")
  469:         lines.append("")
  470:         if section_advisories:
  471:             for entry in section_advisories:
  472:                 lines.append(f"- {_text(entry.get('code'))}：{_text(entry.get('detail'))}")
  473:         else:
  474:             lines.append(f"- {_DASH}")
  475:         lines.append("")
  476:     lines += [YIELD_NO_STITCH_DISCLAIMER, ""]
  ```
- **事实对照**：
  - `src/domains/rmb_fx/report_snapshot.py` L55 定义 `STATUS_READY = "ready"`（快照顶层状态）。
  - `src/domains/rmb_fx/report_snapshot.py` L586–L627 中 `_collect_yield()` 正常时写入 `section = {"status": "ok", ...}`，仅在有 `blockers` 时改为 `"blocked"`、有 `advisories` 时改为 `"advisory"`。
  - 因此正常 `official` 快照中 `status == "ok"`，`status != STATUS_READY`（`"ok" != "ready"`）恒为 `True`，且 `section_advisories == []`，必然落入 L473–L474 输出 `**利差状态与原因**\n\n- —`。
  - 另确认：`renderer.py` L36 导入的 `STATUS_READY` 在 L682（`if (loaded.snapshot_status != STATUS_READY ...)`）处仍被使用，修复 U-1 时**不得删除**该导入。

#### U-2：`_fx_tables` 中 `time_basis` 列位错放

- **源码位置**：`src/domains/rmb_fx/renderer.py` L304–L335
  ```python
  304:     if bilateral:
  305:         lines += ["| 序列 | 报价方向 | 基期点位 | 期末点位 | 原始报价变动率 | 人民币升贬值 | 方向 | 升贬值公式 |",
  306:                   "|---|---|---|---|---|---|---|---|"]
  ...
  322:     if index_level:
  323:         lines += ["| 序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值 | 时间基准 |",
  324:                   "|---|---|---|---|---|---|---|"]
  ...
  333:                 f"{_fmt(smry.get('mom_reconciliation_diff_pp'), 4, sign=True, suffix=' pp')} | "
  334:                 f"{_text(smry.get('time_basis'))} |")
  ```
- **事实对照**：
  - `src/domains/rmb_fx/contracts.py` L176–L179 与 `src/domains/rmb_fx/gates.py` L218–L236 强制规定：`bilateral_rate` 必须携带 `time_basis`，`index_level` 严禁携带 `time_basis`（恒为 `None`）。
  - `src/domains/rmb_fx/fx_monthly.py` L94–L119 定义：`RULES[USDCNY].time_basis == "16:30 CST closing"`、`RULES[USDCNH].time_basis == "17:00 HKT closing"`、`RULES[CFETS].time_basis is None`。
  - `src/domains/rmb_fx/report_snapshot.py` L719 已在 `summary["fx"][sid]["time_basis"]` 如实写入该字段。
  - 结果：表 1.1 遗漏了真实的双边取价口径，表 1.2 第 7 列恒渲染 `—`。

#### U-3：`_metrics_block` 漏记外传政策事件统计

- **源码位置**：`src/domains/rmb_fx/renderer.py` L197–L198、L284–L290、L722、L748、L753
  ```python
  197: def _metrics_block(payload: dict[str, Any], summary: dict[str, Any] | None) -> dict[str, Any]:
  198:     sections = payload.get("sections") or {}
  ...
  284:     policy_section = sections.get("policy_events")
  285:     if isinstance(policy_section, dict):
  286:         metrics["policy_events"] = {
  287:             "manifest_sha256": policy_section.get("manifest_sha256"),
  288:             "event_count": len(policy_section.get("events") or []),
  289:         }
  290:     return metrics
  ...
  722:         effective = embedded if embedded is not None else external
  ...
  748:         "policy_events_sha256": policy_sha,
  ...
  753:         "metrics": _metrics_block(payload, summary),
  ```
- **事实对照**：当 `official` 快照构建时未内嵌政策事件（`"policy_events" not in payload["sections"]`），仅在渲染时通过 `render_report(snapshot_dir, policy_events=ext)` 外传清单，`effective` 与 `policy_sha` 及正文 4.3 节均正确填充，但 `_metrics_block` 只读 `sections.get("policy_events")`，导致 `checklist["metrics"]` 缺少 `"policy_events"` 统计键。

#### U-4：`verify_rendered_report` 阶段 5/6 校验字段未完全闭合

- **源码位置**：`src/domains/rmb_fx/renderer.py` L974–L1000
  ```python
  974:     for field in ("report_month", "report_kind", "report_version", "as_of",
  975:                   "snapshot_generated_at", "rules_version",
  976:                   "snapshot_manifest_sha256", "markdown_sha256"):
  977:         if checklist.get(field) != manifest[field]:
  978:             raise RenderError(
  979:                 CODE_RENDER_MANIFEST_INVALID,
  980:                 f"checklist.{field}={checklist.get(field)!r} 与清单 {manifest[field]!r} 不一致")
  981:     if snapshot_dir is not None:
  ...
  989:         pairs = {
  990:             "snapshot_manifest_sha256": snapshot.manifest_sha256,
  991:             "report_month": snapshot.report_month.isoformat(),
  992:             "report_kind": snapshot.report_kind,
  993:             "report_version": snapshot.report_version,
  994:             "as_of": snapshot.as_of.isoformat(),
  995:         }
  996:         for field, expected in pairs.items():
  997:             if manifest[field] != expected:
  998:                 raise RenderError(
  999:                     CODE_RENDER_SNAPSHOT_MISMATCH,
  1000:                     f"{field} 与源快照不一致（清单 {manifest[field]!r} vs 快照 {expected!r}）")
  ```
- **事实对照**：
  - 阶段 6（L989–L995）未包含 `"snapshot_generated_at"`。因 `generated_at` 仅存于 `pointer.json` 而不存于 `snapshot.json`（`report_snapshot.py` L8–L9、L1107），不被 `snapshot_manifest_sha256` 覆盖，故同步篡改 `render_manifest.json` 与 `checklist.json` 中的 `snapshot_generated_at` 并重算 `checklist_sha256`、`render_sha256` 后，即便带 `snapshot_dir` 联检也能逃逸。
  - 阶段 5（L974–L976）核对 `checklist` 与 `render_manifest` 共享元信息时仅覆盖 8 项，遗漏两者共有的 `"policy_events_sha256"`（`checklist` L748 与 `render_manifest` L768 均有该键）。

### 2.2 受 U-2 影响的既有断言逐行核对

经全量扫描 `tests/test_rmb_fx_renderer.py`（10 条）、`tests/test_rmb_fx_policy_events.py`（6 条）与 `tests/test_rmb_fx_report_snapshot.py`（38 条），所有与 FX Markdown 表格相关的既有断言逐行核对如下：

| 文件 | 行号 | 用例名 | 现断言 | 改后断言 | 是否受 U-2 影响及为何不放宽 |
|---|---|---|---|---|---|
| `tests/test_rmb_fx_renderer.py` | L175 | `test_d4_flash_render_structure_and_byte_determinism` | `assert "### 1.1 双边汇率（主口径：人民币升贬值幅度）" in rendered.markdown` | **保持原样（零修改）** | 节标题不变，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L176 | `test_d4_flash_render_structure_and_byte_determinism` | `assert "### 1.2 人民币汇率指数（主口径：官方公告环比）" in rendered.markdown` | **保持原样（零修改）** | 节标题不变，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L177 | `test_d4_flash_render_structure_and_byte_determinism` | `assert f"\| {USDCNY} \|" in rendered.markdown` | **保持原样（零修改）** | 首列仍为 `\| fx.usd_cny \|`，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L178 | `test_d4_flash_render_structure_and_byte_determinism` | `assert "-0.98%" in rendered.markdown and "贬值" in rendered.markdown` | **保持原样（零修改）** | 单元格内容不变，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L179 | `test_d4_flash_render_structure_and_byte_determinism` | `assert "+0.55%" in rendered.markdown` | **保持原样（零修改）** | 单元格内容不变，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L180 | `test_d4_flash_render_structure_and_byte_determinism` | ``assert "`base / current - 1`" in rendered.markdown`` | **保持原样（零修改）** | 公式列内容不变，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L317 | `test_d4_correction_notice_render_is_notice_only` | `assert f"\| {USDCNY} \|" not in md` | **保持原样（零修改）** | 更正通告无 FX 表，不受影响，不放宽 |
| `tests/test_rmb_fx_renderer.py` | L474–L478 | `test_d4_end_to_end_2026_10_anchors_across_markdown_and_checklist` | 断言 `103.20`、`103.77`、`+0.55%`、`f"{diff:+.4f} pp"` 在 `md` 中 | **保持原样（零修改）** | 指数点位/环比/勾稽差值列均保留，不受影响，不放宽 |

**核对结论**：全仓库 `tests/` 下不存在对旧表头（`时间基准` / 8 列表 1.1 / 7 列表 1.2）的字符串断言，**受 U-2 影响的既有断言为 0 条**。本任务严格禁止修改或删除任何既有 D1 ~ D4 测试用例，所有表头与列内容校验均通过新增 `test_d5_*` 断言落地。

---

## 3. 待决项定稿（D5-1、D5-2）

### 3.1 D5-1：表 1.2 人民币汇率指数表列结构

- **唯一裁决**：
  - **表 1.2（人民币汇率指数）**定为 **6 列**，彻底移除恒为 `—` 的 `时间基准` 列，不新增空占位列或重复说明列：
    ```markdown
    | 序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值 |
    |---|---|---|---|---|---|
    ```
  - **表 1.1（双边汇率）**由 8 列扩展为 **9 列**，在 `报价方向` 之后、`基期点位` 之前新增 `取价口径` 列：
    ```markdown
    | 序列 | 报价方向 | 取价口径 | 基期点位 | 期末点位 | 原始报价变动率 | 人民币升贬值 | 方向 | 升贬值公式 |
    |---|---|---|---|---|---|---|---|---|
    ```
- **理由**：
  1. `contracts.py` L176–L179 与 `gates.py` L218–L236 明文规定 `index_level` 禁止携带 `time_basis`，`fx_monthly.py` L117 固定 `CFETS.time_basis = None`，表 1.2 保留该列只会恒印 `—`；表 1.2 下方（`renderer.py` L335）已有独立口径说明行，无需在每行重复说明列。
  2. `bilateral_rate` 强制要求 `time_basis`（`16:30 CST closing` / `17:00 HKT closing`），将其紧邻 `报价方向` 展示，形成「身份与口径（序列/报价方向/取价口径）→ 原始点位（基期/期末）→ 派生结果（原始报价变动率/人民币升贬值/方向/公式）」的清晰列序。
  3. 零改动数值逻辑，零改动 `checklist.json`，零破坏既有 10 条 renderer 用例。

### 3.2 D5-2：`verify_rendered_report` 阶段 5 与阶段 6 字段闭合

- **唯一裁决**：
  1. **阶段 6（源快照联检，`renderer.py` L989–L995）**：`pairs` 从 5 项扩为 **6 项**，精确补入 `"snapshot_generated_at": snapshot.generated_at.isoformat()`；失配继续抛 `RenderError(CODE_RENDER_SNAPSHOT_MISMATCH, ...)`。阶段 6 **不加入** `policy_events_sha256`。
  2. **阶段 5（`checklist.json` 与 `render_manifest.json` 双文件自洽核对，`renderer.py` L974–L976）**：核对字段元组从 8 项扩为 **9 项**，精确补入 `"policy_events_sha256"`；失配继续抛 `RenderError(CODE_RENDER_MANIFEST_INVALID, ...)`。
- **理由**：
  1. `snapshot.generated_at` 仅存于 `pointer.json` 而不在 `snapshot.json` 中，不被 `snapshot_manifest_sha256` 覆盖，必须显式进入阶段 6 联检，才能堵住同步伪造 `checklist.json` + `render_manifest.json` 中 `snapshot_generated_at` 的缺口。
  2. 阶段 6 不加入 `policy_events_sha256` 是因为 `official` 快照合法支持「不内嵌政策事件、仅渲染时外传 `policy_events=ext`」路径；该路径下源快照无 `sections["policy_events"]` 而 `render_manifest["policy_events_sha256"]` 非空，若在阶段 6 强行比对源快照会误拒合法产物。
  3. 阶段 5 核对的是同一次渲染产出的 `checklist.json` 与 `render_manifest.json` 两份文件之间的元信息自洽，两者在 `renderer.py` L748 与 L768 均写入相同的 `policy_events_sha256`（含 `None` 或 64 位小写 hex）；补入后双文件共享的全部 9 个核心元信息/哈希字段实现 100% 闭合。

---

## 4. Part A 精确改动设计（仅修改 `src/domains/rmb_fx/renderer.py`）

### 4.1 U-1：`_yield_lines` 正常态状态判定修复

- **改动行号**：`src/domains/rmb_fx/renderer.py` L466
- **改前代码**：
  ```python
  if status != STATUS_READY or monthly.get("spread_status") != "ok" \
          or change.get("change_status") != "ok":
  ```
- **改后代码**：
  ```python
  if status != "ok" or monthly.get("spread_status") != "ok" \
          or change.get("change_status") != "ok":
  ```
- **正常态禁出字符串**（`status == "ok"` 且 `monthly.get("spread_status") == "ok"` 且 `change.get("change_status") == "ok"` 时）：
  - 4.1 节中**不得出现** `**利差状态与原因**`；
  - 4.1 节中**不得出现**独立空项行 `- —`；
  - 仍须正常输出 4.1 节标题、共同观测日、中债 10Y / 美债 10Y、当期利差（`bp` + `input_unit` + `spread_formula`）、较基期变动及 `YIELD_NO_STITCH_DISCLAIMER`（L476）。
- **6 类非 `ok` 状态逐项保留输出契约**：

| # | 非 `ok` 场景 | `sections["yield_spread"]` 状态组合 | 4.1 节必出内容 |
|---|---|---|---|
| 1 | `YIELD_STORE_OMITTED` | `status == "omitted"`（走 L442–L446 提前返回） | `本期未提供利差输入：YIELD_STORE_OMITTED（...）。` + `YIELD_NO_STITCH_DISCLAIMER` |
| 2 | `CALENDAR_UNCOVERED` | `status == "advisory"`、`spread_status == "blocked"`、`change_status == "blocked"` | `- 当期利差：—（当期不可用）`、`- 较基期变动：—（CALENDAR_UNCOVERED）`、`**利差状态与原因**`、`- CALENDAR_UNCOVERED：...`、`YIELD_NO_STITCH_DISCLAIMER` |
| 3 | `OBSERVATION_MISSING` | `status == "advisory"`、`spread_status == "blocked"`、`change_status == "blocked"` | `- 当期利差：—（当期不可用）`、`- 较基期变动：—（OBSERVATION_MISSING）`、`**利差状态与原因**`、`- OBSERVATION_MISSING：...`、`YIELD_NO_STITCH_DISCLAIMER` |
| 4 | `BASE_OBSERVATION_MISSING` | `status == "advisory"`、`spread_status == "ok"`、`change_status == "blocked"` | **完整保留当期数值**：共同观测日、中债 10Y、美债 10Y、当期利差 `bp`；变动行 `- 较基期变动：—（BASE_OBSERVATION_MISSING）`；`**利差状态与原因**`、`- BASE_OBSERVATION_MISSING：...`、`YIELD_NO_STITCH_DISCLAIMER` |
| 5 | `OBSERVATION_WITHDRAWN` | 当期撤回：`spread_status == "blocked"`；基期撤回：`spread_status == "ok"`；`status == "advisory"`、`change_status == "blocked"` | 当期撤回输出 `—（当期不可用）`（基期撤回保留当期有效利差）；变动行 `- 较基期变动：—（OBSERVATION_WITHDRAWN）`；`**利差状态与原因**`、`- OBSERVATION_WITHDRAWN：...`、`YIELD_NO_STITCH_DISCLAIMER` |
| 6 | `OBSERVATION_SUPPRESSED` | 当期屏蔽：`spread_status == "blocked"`；基期屏蔽：`spread_status == "ok"`；`status == "advisory"`、`change_status == "blocked"` | 当期屏蔽输出 `—（当期不可用）`（基期屏蔽保留当期有效利差）；变动行 `- 较基期变动：—（OBSERVATION_SUPPRESSED）`；`**利差状态与原因**`、`- OBSERVATION_SUPPRESSED：...`、`YIELD_NO_STITCH_DISCLAIMER` |

- **`BASE_OBSERVATION_MISSING` 保留当期数值的源码依据行号**：
  - `src/domains/rmb_fx/yield_spread.py` L568–L611：`compute_spread_change` 分别调用当期与基期 `monthly_spread`，基期缺数仅把 `spread_change_bp` 置 `None` 并标 `blocker_code = "BASE_OBSERVATION_MISSING"`，不清空 `current["spread_bp"]`。
  - `src/domains/rmb_fx/report_snapshot.py` L586–L627、L751–L768：`_collect_yield` 将 `section["status"]` 设为 `"advisory"`，但 `_build_summary` 仍将 `spread_res` 中的 `common_observation_date`、`cn_yield_pct`、`us_yield_pct`、`spread_pct`、`spread_bp` 原样写入 `summary["yield_spread"]`，仅 `spread_change_bp` 为 `None`。
  - `src/domains/rmb_fx/renderer.py` L447–L463：当期展示判断 `if smry is not None and smry.get("spread_bp") is not None:` 与变动展示判断 `if smry is not None and smry.get("spread_change_bp") is not None:` 相互解耦；L466 改为 `status != "ok"` 后，因 `status == "advisory" != "ok"` 且 `change.get("change_status") == "blocked" != "ok"`，原因块与声明继续完整输出。

### 4.2 U-2：`_fx_tables` 列位修正

- **改动行号**：`src/domains/rmb_fx/renderer.py` L304–L336
- **表 1.1（双边汇率）**：
  - 新增列名：`取价口径`（第 3 列，位于 `报价方向` 与 `基期点位` 之间）；
  - 取值来源：`_text(smry.get('time_basis'))`（读取 `summary["fx"][sid]["time_basis"]`，溯源 `report_snapshot.py` L719 → `fx_monthly.py` L525）；
  - 缺失渲染：由 `_text()`（`renderer.py` L190–L194）统一将 `None` 或空白串渲染为 `—`。
  - 精确改后代码（替换 L304–L318）：
    ```python
    if bilateral:
        lines += ["| 序列 | 报价方向 | 取价口径 | 基期点位 | 期末点位 | 原始报价变动率 | 人民币升贬值 | 方向 | 升贬值公式 |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for sid in bilateral:
            item = items.get(sid) or {}
            smry = fx_summary.get(sid) or {}
            lines.append(
                f"| {sid} | {_text(smry.get('quote_direction'))} | "
                f"{_text(smry.get('time_basis'))} | "
                f"{_fmt(item.get('base_value'), 4)} | {_fmt(item.get('current_value'), 4)} | "
                f"{_fmt(smry.get('self_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('rmb_appreciation_pct'), 2, sign=True, suffix='%')} | "
                f"{_direction(smry.get('rmb_appreciation_pct'))} | "
                f"`{_text(smry.get('rmb_appreciation_formula'))}` |")
        lines += ["", "原始报价变动率 `self_mom_pct` 仅供核对；人民币升贬值以 "
                      "`rmb_appreciation_pct` 为准（升值为正）。", ""]
    ```
- **表 1.2（人民币汇率指数，按 D5-1 定稿 6 列）**：
  - 精确改后代码（替换 L322–L335）：
    ```python
    if index_level:
        lines += ["| 序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值 |",
                  "|---|---|---|---|---|---|"]
        for sid in index_level:
            item = items.get(sid) or {}
            smry = fx_summary.get(sid) or {}
            lines.append(
                f"| {sid} | {_fmt(item.get('base_value'), 2)} | "
                f"{_fmt(item.get('current_value'), 2)} | "
                f"{_fmt(smry.get('official_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('self_mom_pct'), 2, sign=True, suffix='%')} | "
                f"{_fmt(smry.get('mom_reconciliation_diff_pp'), 4, sign=True, suffix=' pp')} |")
        lines += ["", "指数环比不代表双边人民币升贬值幅度；勾稽差值仅作核对留痕，不设阈值阻断。", ""]
    ```
- **对既有表头断言的影响**：0 条既有断言受影响（见第 2.2 节逐行核对表）；不改变任何数值计算或 `checklist.json` 字段键集。

### 4.3 U-3：`_metrics_block` 支持外传与内嵌双路径政策事件统计

- **改动行号**：`src/domains/rmb_fx/renderer.py` L197、L284–L290、L753
- **签名修改**：新增仅关键字可选参数 `policy_manifest: PolicyEventsManifest | None = None`（默认值 `None`，保持内部辅助函数向后兼容）：
  ```python
  def _metrics_block(
      payload: dict[str, Any],
      summary: dict[str, Any] | None,
      *,
      policy_manifest: PolicyEventsManifest | None = None,
  ) -> dict[str, Any]:
  ```
- **函数体修改（替换 L284–L290）**：
  ```python
      if policy_manifest is not None:
          metrics["policy_events"] = {
              "manifest_sha256": policy_manifest.manifest_sha256,
              "event_count": len(policy_manifest.events),
          }
      else:
          policy_section = sections.get("policy_events")
          if isinstance(policy_section, dict):
              metrics["policy_events"] = {
                  "manifest_sha256": policy_section.get("manifest_sha256"),
                  "event_count": len(policy_section.get("events") or []),
              }
      return metrics
  ```
- **调用处修改（L753）**：
  ```python
      "metrics": _metrics_block(payload, summary, policy_manifest=effective),
  ```
- **全路径行为核对**：
  1. `official` 内嵌政策事件（不传或传同哈希外传）：`effective is embedded` → 填充 `metrics["policy_events"] = {"manifest_sha256": effective.manifest_sha256, "event_count": len(effective.events)}`。
  2. `official` 未内嵌 + 外传政策事件（对象或磁盘目录/文件）：`effective is external` → 同样填充 `metrics["policy_events"] = {"manifest_sha256": effective.manifest_sha256, "event_count": len(effective.events)}`（含 0 条空清单场景 `event_count == 0`）。
  3. `official` 无政策事件 / `flash` / `correction_notice`：`effective is None` 且 `sections` 无 `"policy_events"` → `metrics` 不含 `"policy_events"` 键，行为与 `15cbccb` 完全一致。

### 4.4 U-4：`verify_rendered_report` 阶段 5 与阶段 6 加固

- **改动行号**：`src/domains/rmb_fx/renderer.py` L974–L980（阶段 5）、L989–L1000（阶段 6）
- **阶段 5 精确代码（L974–L980）**：
  ```python
      for field in ("report_month", "report_kind", "report_version", "as_of",
                    "snapshot_generated_at", "rules_version",
                    "snapshot_manifest_sha256", "policy_events_sha256",
                    "markdown_sha256"):
          if checklist.get(field) != manifest[field]:
              raise RenderError(
                  CODE_RENDER_MANIFEST_INVALID,
                  f"checklist.{field}={checklist.get(field)!r} 与清单 {manifest[field]!r} 不一致")
  ```
- **阶段 6 精确代码（L989–L1000）**：
  ```python
          pairs = {
              "snapshot_manifest_sha256": snapshot.manifest_sha256,
              "report_month": snapshot.report_month.isoformat(),
              "report_kind": snapshot.report_kind,
              "report_version": snapshot.report_version,
              "as_of": snapshot.as_of.isoformat(),
              "snapshot_generated_at": snapshot.generated_at.isoformat(),
          }
          for field, expected in pairs.items():
              if manifest[field] != expected:
                  raise RenderError(
                      CODE_RENDER_SNAPSHOT_MISMATCH,
                      f"{field} 与源快照不一致（清单 {manifest[field]!r} vs 快照 {expected!r}）")
  ```
- **错码归类不变**：
  - 阶段 5 `checklist` 与 `render_manifest` 任一字段失配 → `CODE_RENDER_MANIFEST_INVALID`（`"RENDER_MANIFEST_INVALID"`）；
  - 阶段 6 `render_manifest` 与源快照任一字段失配 → `CODE_RENDER_SNAPSHOT_MISMATCH`（`"RENDER_SNAPSHOT_MISMATCH"`）；
  - `renderer.py` 的 `__all__`（L1015–L1049）保持 100% 不变，不增删公开符号与错码。

### 4.5 兼容性核对

- **既有 10 条 `test_rmb_fx_renderer.py` 用例**：全部 10 条（`test_d4_flash_render_structure_and_byte_determinism` ~ `test_d4_three_kinds_coexist_and_offline_rerun_is_byte_identical`）**零修改直接成立**（0 条需同步、0 条放宽）。
- **既有 6 条 `policy_events` 与 38 条 `report_snapshot` 用例**：**零修改直接成立**。
- **`checklist.json` 与 `render_manifest.json` 键集**：
  - `checklist.json` 顶层保持精确 16 键（L738–L755），无键增删；
  - `render_manifest.json` 顶层保持精确 13 键（L74–L79），无键增删；
  - `checklist["metrics"]` 中 `fx` / `safe` / `yield_spread` / `macro` 键集与数值完全不变；仅修复「未内嵌+外传政策事件」路径下原本漏掉的 `metrics["policy_events"]` 键。

---

## 5. Part B 规范文档设计（`docs/spec/unified_spec_v1_1.md`）

新增 `docs/spec/unified_spec_v1_1.md` 作为本仓库唯一权威实施规范（SSOT），所有内容必须逐项核对 Part A 修复后的仓库现网代码。

### 5.1 8 章主体目录与逐章必覆盖清单

文档采用 8 章主体 + 1 份附录核对表结构：

1. **第 1 章：文档定位、版本与治理边界**
   - 声明本规范版本 `v1.1` 为仓库内唯一 SSOT，替代此前分散的基础版、宏观扩展版、DuckDB 表设计草案与 v1.0 基线；旧文档/旧 DDL 仅作历史参考。
   - 明确 Phase 1a（离线契约、门禁、隔离视图、冻结快照、离线渲染与 2026-10 合成验收）已收官，**不代表外部数据源抓取或生产链路已授权上线**；生产数据目录、生产镜像切换与定时调度均须负责人另行书面授权。
   - 注明本文档对应代码基线（Task D5 Part A 收口后的 `src/domains/rmb_fx/`）及变更治理流程（遵循 `.ai/policies/ci-gate.md` 双绿门槛与 merge commit 纪律）。

2. **第 2 章：数据所有权、代码路径与物理链路**
   - 统一代码根路径为 `src/domains/rmb_fx/`。
   - 明确三层物理分离、单向依赖 DAG 与全部 13 个源码模块映射（含 `__init__.py` 聚合导出边界）：
     - **Canonical 发布层**（唯一写入方）：`contracts.py`、`gates.py`、`publish.py`（JSONL 候选与 `ROW_GATES` 6 对象行级门禁）、`parquet_batch.py`（正式 Parquet 批次：`SCHEMAS` 7 对象 v1 列契约、`REQUIRES_RELEASE` 4 观测对象、`.staging-*` → 回读行数与 SHA-256 校验 → `_atomic_replace` 原子提交、唯一读入口 `manifest.json`、拒读未提交暂存目录）。
     - **只读分析 / 选版层**（只读已发布批次，不回写 Canonical）：`versioning.py`（共享选版内核）、`view.py`（`ViewStore` 仅接受 `macro.observation`）、`fx_monthly.py`（`FxStore` 接受 `fx.price_month_end` + `ref.trading_calendar`）、`safe_view.py`（`SafeStore` 接受两张 SAFE 表）、`yield_spread.py`（`YieldSpreadStore` 接受 `macro.observation` + `ref.trading_calendar`）、`monthly.py`（`MonthlyReport` 消费 `ViewStore`）。
     - **独立报告与离线渲染层**（只消费冻结快照与冻结人工政策事件清单；不联网、不重选版、不写 Canonical、不修改源快照）：`policy_events.py`、`report_snapshot.py`、`renderer.py`。
   - 明确 4 组落盘物理路径格式：
     - Canonical Parquet 批次：`<out_dir>/<dataset>/<batch_id>/{rows.parquet, manifest.json}`（`parquet_batch.py` L45–L46, L384）；
     - 冻结报告快照：`<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>/{snapshot.json, pointer.json}`（`report_snapshot.py` L51–L52, L1143–L1144）；
     - 冻结人工政策事件清单：`<out_dir>/report.policy_events/<YYYY-MM>/policy_events.json`（`policy_events.py` L24, L362–L364）；
     - 离线渲染产物：`<out_dir>/report.render/<report_kind>/<YYYY-MM>/v<report_version>/{report.md, checklist.json, render_manifest.json}`（`renderer.py` L45–L47, L814–L817）。

3. **第 3 章：逻辑对象与持久化契约总表**
   - 逐一列出 **7 个 Canonical 对象**（`contracts.py` `OBJECT_LAYERS` L393–L402 + `parquet_batch.py` `SCHEMAS` L56–L160 + `REQUIRES_RELEASE` L180–L187）：
     1. `core.release`（`Release`，12 列，含 `first_seen_at`，时刻列以带偏移 ISO-8601 `VARCHAR` 存储，`published_date` 为 `DATE`；不在 `REQUIRES_RELEASE`）
     2. `ref.trading_calendar`（`TradingCalendarEntry`，7 列，含 `expected_value BOOLEAN`、`coverage_start`/`coverage_end`；不在 `REQUIRES_RELEASE`）
     3. `fx.price_month_end`（`FxPriceMonthEnd`，11 列，含 `instrument_kind`、`quote_direction`、`time_basis`、`official_mom_pct`；在 `REQUIRES_RELEASE`）
     4. `safe.crossborder_monthly`（`SafeCrossborderMonthly`，11 列，只存 `income_mn`/`expenditure_mn` 原始双金额列，净额下游派生；在 `REQUIRES_RELEASE`）
     5. `safe.fx_conversion_monthly`（`SafeFxConversionMonthly`，11 列，只存 `settlement_mn`/`sale_mn` 原始双金额列，强制 `Scope` 枚举；在 `REQUIRES_RELEASE`）
     6. `macro.series`（`MacroSeries`，**12 列全 `VARCHAR`**，且**不在 `REQUIRES_RELEASE`**）
     7. `macro.observation`（`MacroObservation`，8 列，含 `period_start`/`period_end`/`observation_date`/`value DOUBLE`；在 `REQUIRES_RELEASE`）
   - 逐一列出 **3 个报告层对象**（全部属 `Layer.REPORT`，绝不进 Canonical 发布入口）：
     1. `report.snapshot`（`ReportSnapshot`，主键 `(report_month, report_kind, report_version)`；`flash`/`official` `snapshot.json` 16 键、`sections` 4 键或绑定政策事件时 5 键、`summary` 4 键、`pointer.json` 14 键；`correction_notice` `snapshot.json` 15 键、无 `base_month`/`sections`、含 7 键 `correction` 且 `summary == correction`）
     2. `report.policy_events`（`PolicyEvent` 7 字段、`PolicyEventsManifest` 5 键；`ALLOWED_ECONOMIES = ("CN", "US", "GLOBAL")`、`ALLOWED_EVENT_TYPES` 7 项；按 `(announced_date, economy, event_id)` 升序，绝不进 `macro.observation` 或任何数值表）
     3. `report.render`（三文件原子落盘：`report.md`、`checklist.json` 16 键、`render_manifest.json` 13 键、6 阶段离线防篡改校验含 D5 阶段 5 `policy_events_sha256` 与阶段 6 `snapshot_generated_at` 联检）
   - 完整列出全部枚举：`Layer`、`AvailabilityBasis`（精确值 `verified_timestamp` / `verified_date_only` / `first_seen`）、`ObservationStatus`、`Frequency`（`D`/`M`/`Q`/`E`）、`Measure`（含 `ytd_yoy_pct`/`balance`）、`Unit`（含 `bp`）、`SeasonalAdjustment`、`Scope`、`QuoteDirection`、`InstrumentKind`、`ALLOWED_REPORT_KINDS`、`CORRECTION_REASON_CODES`、`CORRECTION_AFFECTED_SECTIONS`、`ALLOWED_ECONOMIES`、`ALLOWED_EVENT_TYPES`；并逐对象列出 `business_key()`、`logical_key()`、`content_signature()` 与 SAFE 双金额列规则。

4. **第 4 章：物理数值类型、精度与核对口径（固化裁决）**
   - 固化 v1.1 全链路 Parquet/DuckDB 物理数值类型为 **`DOUBLE`**（`parquet_batch.py` L84, L95–L96, L110–L111, L125, L130），配合两道有限性门禁（入库 `gates.check_amount` 拒 `NaN`/`Inf`/`bool`，出稿 `report_snapshot.canonical_json_bytes` 与 `renderer._finite` 拒非有限浮点）及双重 `-0.0` 归零（`report_snapshot._normalize_json_value` L358 + `renderer._zero`/`_fmt` L141–L166）。
   - 金额入库统一百万单位（`cny_mn` / `usd_mn`）；Markdown 展示舍入规则全表（双边点位 4 位、指数点位 2 位、百分比 2 位带显式符号、勾稽差值 4 位 `pp`、收益率 4 位 `%`、利差与变动 2 位 `bp`、宏观 2 位、CNY 亿元=`mn/100` 与 `mn` 双单位、非 CNY 原币种 `mn`、缺失统一 `—`、`report.md` 不输出墙钟 `generated_at`；含 D5 U-1 与 U-2 收口后的表 1.1 9 列 / 表 1.2 6 列精确表头）。
   - `checklist.json` 保留原始有限浮点（仅归零 `-0.0`）与 `snapshot_generated_at` 供机器核对。
   - 明文固化后续演进边界：「若后续财务/监管对账确需金额逐位一致，另案立项评估金额列定点迁移（含精度、舍入、历史批次兼容与回放验收）；**v1.1 不迁移表结构与历史产物**。」

5. **第 5 章：时点、选版与宏观特例规则**
   - 三类 `availability_basis`（精确枚举值 `verified_timestamp` / `verified_date_only` / `first_seen`；其中 `verified_date_only` 按 IANA `source_timezone` 换算为 `published_date + 1 天 00:00:00`；`first_seen` 作为首次发现兜底强制 `first_seen_at` 非空且 `fetched_at >= first_seen_at`），全链路强制 `available_at <= as_of <= generated_at`（`gates.check_as_of_order`）。
   - 撤回不复活、屏蔽不补零、缺失不借值；严禁按 `release_id` 字典序静默择真（明文废弃旧 DDL 的 `QUALIFY ROW_NUMBER() ... ORDER BY available_at DESC, release_id DESC` 写法；正式选版遇同刻异载荷一律抛错阻断；如实注明 `view.py` L286–L310 的 `ViewStore.select_as_of()` 为历史底层辅助方法、不被正式月报/快照链路调用）。
   - `E` 频政策利率两段式选版（`monthly.py` L364–L445）：先按生效日（`period_start == period_end <= month_end`）在 `available_at <= cutoff` 候选中各自选版并整节点剔除 `withdrawn`，再取最大生效日节点，且若最新生效节点为 `suppressed` 则保留 `suppressed` 不回退更早生效日。
   - 1–2 月合并期隔离与显式读取（`monthly.py` L450–L535）：单月 `get()` 仅精确匹配自然月起止，合并期行（`01-01 ~ 02-28/29`）绝不混入 2 月单月位；仅通过 `get_jan_feb_combined()`（仅接受 2 月入参）显式读取，输出 `period_label = "1–2 月"`、`is_combined_period = True`。
   - 宏观 `display_status` 五态（`reported` / `pending_release` / `withdrawn` / `suppressed` / `invalid`）与 `prior_reference` 规则（`monthly.py` L626–L681）：仅 `pending_release` 附带 7 键 `prior_reference`（`period_month`, `value`, `release_id`, `available_at`, `is_current_month=False`, `excluded_from_attribution=True`, `label="非本月值"`），绝不覆盖当月值。

6. **第 6 章：指标变换、方向公式与单位表**
   - 双边汇率（`fx.usd_cny`、`fx.usd_cnh`）：人民币升贬值主口径 `rmb_appreciation_pct`（`cny_per_usd` 为 `(base / current - 1) * 100`，公式字面量 `"base / current - 1"`，拦截 `base == 0` / `current == 0`；`usd_per_cny` 为 `(current / base - 1) * 100`，公式字面量 `"current / base - 1"`），保留 `self_mom_pct = (current - base) / base * 100` 作原始报价变动率核对；不自动倒数，跨方向/跨口径抛 `FX_BASIS_MISMATCH`。
   - `CFETS` 指数（`cfets.rmb_index`）：主口径 `official_mom_pct`（`rmb_appreciation_pct = None`，不得标成双边升贬值）；`self_mom_pct` 与 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` 仅留痕核对、无硬阈值阻断。
   - SAFE 净额：`净收款 = income_mn - expenditure_mn`（`net_crossborder_mn`）、`净结汇 = settlement_mn - sale_mn`（`net_conversion_mn`），两期变动 `net_change_mn = current_net_mn - base_net_mn`（跨零一律金额差值不做百分比），明文附合规声明「涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金」。
   - 中美 10Y 利差：仅在双序列日历全月覆盖且同日 `expected_value=True` 的当月最后共同观测日、严格三等式 `period_start == period_end == observation_date == common_date` 下计算 `spread_bp = (cn_10y - us_10y) * 100`（`bp`），两期变动 `spread_change_bp = current_spread_bp - base_spread_bp`，不跨日拼值、不借旧值；`BASE_OBSERVATION_MISSING` 保留当期有效利差。
   - 同比类宏观指标两期变动：`pp_change = current - base`（单位 `pp`，不做百分比）。

7. **第 7 章：固定 `v1` 分级发布门禁机器契约表（`RELEASE_GATE_TABLE_V1`）与错码总表**
   - 逐字还原 `RELEASE_GATE_TABLE_V1`（`MappingProxyType` 不可变冻结表），明文禁止运行期动态开关修改发刊硬条件。
   - 详述三档门禁：
     - `flash`：必选 `("fx",)`，可选 `()`，`require_customer_conversion=False`，`allow_build_snapshot=True`；`safe`/`yield_spread`/`macro` 置 `skipped`，`policy_events` 跳过。
     - `official`：必选 `("fx", "safe")` 且强制含 `CONVERSION / scope="customer"`（否则抛 `SAFE_CUSTOMER_CONVERSION_REQUIRED`），可选 `("yield_spread", "macro")`，`allow_build_snapshot=True`；可选域中仅白名单 `_YIELD_ADVISORY_CODES`（6 码）与 `_MACRO_ADVISORY_CODES`（3 码）入 `advisories` 不阻断，凡未列入白名单者（含 `YIELD_SPREAD_AMBIGUOUS`、`AVAILABLE_AT_AMBIGUOUS`、`OBSERVATION_INVALID`、`MACRO_OBSERVATION_INVALID` 等）一律 Fail-Closed 进 `blockers`。
     - `correction_notice`：`allow_build_snapshot=False`（须经 `build_correction_notice()` 构建），独立不可变版本目录指向目标 `ready` 的 `flash`/`official` 快照，绝不原地修改原快照，渲染时绝不伪造 1–4 节数据表。
   - 汇总各模块全部核心错码表（覆盖 `gates` / `publish` / `parquet_batch` / `versioning` / `view` / `fx_monthly` / `safe_view` / `yield_spread` / `monthly` / `policy_events` / `report_snapshot` / `renderer`）。

8. **第 8 章：v1.0 → v1.1 历史冲突裁决记录（S-1..S-7）与 Phase 1a / 1b 里程碑边界**
   - 完整收录 S-1 ~ S-7 七项裁决表（逐字遵循第 5.4 节）。
   - 列出 Phase 1a 已交付验收清单（D1 ~ D5 逐项成果与产物路径）与 Phase 1b 后续边界（真源解析适配器、同刻在岸/离岸价差、13 个月回填与总分勾稽、`finance-workspace` DuckDB 只读视图、生产目录/镜像/定时调度单独审批）。

### 5.2 源码出处核对表规范（核心交付质量点）

`docs/spec/unified_spec_v1_1.md` 必须在第 8 章之后附「**附录 A：源码事实核对表（Code Truth Traceability Matrix）**」，作为审阅与一致性自检的机器/人工可核验索引：

- **强制 5 列 Markdown 表格格式**：
  ```markdown
  | 类别 | 对应章节 | 标识名（字段 / 枚举 / 错码 / 公式 / 路径） | 规范口径值 | 源码出处（file:line） |
  |---|---|---|---|---|
  ```
- **类别固定 5 枚举**：`模块路径`、`对象与字段`、`枚举与常量`、`错码`、`公式与门禁`。
- **源码出处格式**：仓库相对路径 + 精确行号或行段，例如 `src/domains/rmb_fx/contracts.py:30-35`、`src/domains/rmb_fx/renderer.py:466`；严禁写绝对路径或模糊“见某文件”。
- **最小条目数要求**：总计 **≥ 80 条**，且同时满足以下分类下限：
  1. `模块路径`：≥ 13 条（覆盖 `src/domains/rmb_fx/` 下全部 13 个 Python 文件）；
  2. `对象与字段`：≥ 12 条（覆盖 7 Canonical 对象 + `SCHEMAS`/`REQUIRES_RELEASE` + 3 Report 对象含 `snapshot.json` 16/15 键、`pointer.json` 14 键、`checklist.json` 16 键、`render_manifest.json` 13 键）；
  3. `枚举与常量`：≥ 15 条（`Layer`、`AvailabilityBasis`、`ObservationStatus`、`Frequency`、`Measure`、`Unit`、`SeasonalAdjustment`、`Scope`、`QuoteDirection`、`InstrumentKind`、`ALLOWED_REPORT_KINDS`、`CORRECTION_REASON_CODES`、`CORRECTION_AFFECTED_SECTIONS`、`ALLOWED_ECONOMIES`、`ALLOWED_EVENT_TYPES`）；
  4. `错码`：≥ 28 条（覆盖全部 12 个含错码模块的代表性错码与 `report_snapshot.py` / `renderer.py` / `policy_events.py` 全量错码清单行段）；
  5. `公式与门禁`：≥ 12 条（双边 `cny_per_usd` / `usd_per_cny` / `self_mom_pct`、CFETS 勾稽差值、SAFE 净额与双单位换算、利差共同观测日公式与单位、宏观 `pp_change`、`E` 频两段式、1–2 月合并期、`prior_reference` 7 键、`RELEASE_GATE_TABLE_V1`）。

### 5.3 文档明确禁止事项

在 `docs/spec/unified_spec_v1_1.md` 撰写与自检时严格执行以下 5 条红线：

1. **禁止出现旧目录前缀**：全文（含正文、代码块、S-7 表格与附录）**零次出现** `finance-data/domains/rmb_fx/`（S-7 描述冲突点时统一写作「历史草案中的旧域目录前缀（已废弃）」，以确保关键字扫描精确归零）。
2. **禁止把 `ROW_NUMBER` 择真写成现行做法**：不得将 `QUALIFY ROW_NUMBER() ... ORDER BY available_at DESC, release_id DESC` 写成现行推荐或生效选版做法；仅在明文声明「已废弃」语境下提及，并如实说明现行正式选版均为同刻异载荷 Fail-Closed 阻断（`view.py` L286–L310 仅作历史底层辅助查询、不被正式月报/快照链路调用）。
3. **禁止声称 Phase 1a 已授权生产**：不得出现「已授权生产上线」「可接入生产抓取」「可直接切生产镜像」等表述；必须明文声明 Phase 1a 仅完成离线机制与合成验收，生产接入另需负责人审批。
4. **禁止承诺或执行金额列类型迁移**：明文锁定 v1.1 物理类型为 `DOUBLE`，严禁要求在本版迁移至 `DECIMAL`/`NUMERIC` 或改写 Parquet Schema/历史产物。
5. **禁止脱敏违规与杜撰**：零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌；不得出现源码中不存在的字段名、枚举值（特别注意：`AvailabilityBasis` 实际枚举值为 `"first_seen"` 而非 `"first_seen_fallback"`，文档必须准确写出 `"first_seen"` 并注明其首次发现兜底语义）。

### 5.4 S-1 ~ S-7 七项历史冲突裁决逐条定稿文字

以下 7 条须原意完整写入 `docs/spec/unified_spec_v1_1.md` 第 8 章：

- **S-1（`macro.series` 枚举集合与元数据契约）**
  - **冲突点**：早期宏观扩展草案对 `frequency`、`measure`、`unit` 的枚举定义不完整（缺少 `E` 频阶梯、`ytd_yoy_pct`/`balance`、`bp`），且未明确 `macro.series` 是否受 `core.release` 覆盖约束。
  - **唯一裁决**：固定 `Frequency ∈ {'D','M','Q','E'}`、`Measure ∈ {'level','yoy_pct','ytd_yoy_pct','mom_pct','yield_pct','balance'}`、`Unit ∈ {'pct','index_pt','usd_mn','cny_mn','bp'}`、`SeasonalAdjustment ∈ {'SA','NSA','NA','UNKNOWN'}`；`macro.series` 固化为 12 列全 `VARCHAR` 且不在 `REQUIRES_RELEASE` 中。
  - **依据源码位置**：`src/domains/rmb_fx/contracts.py:44-79,296-331`、`src/domains/rmb_fx/gates.py:345-357`、`src/domains/rmb_fx/parquet_batch.py:133-148,180-187`。

- **S-2（`report.snapshot` 主键与报告层物理归属）**
  - **冲突点**：旧版草案未将 `report_kind` 纳入主键，且未将报告产物与 Canonical 事实表从发布入口和物理目录彻底隔离。
  - **唯一裁决**：`report.snapshot` 严格归属 `Layer.REPORT`，主键固化为 `(report_month, report_kind, report_version)`，与同属报告层的 `report.policy_events`、`report.render` 一律与 Canonical 物理目录分离，并被 `publish_batch` / `publish_parquet_batch` 拒绝写入。
  - **依据源码位置**：`src/domains/rmb_fx/contracts.py:23-27,365-409`、`src/domains/rmb_fx/gates.py:333-342`、`src/domains/rmb_fx/report_snapshot.py:49-53,1143-1144`、`src/domains/rmb_fx/policy_events.py:22,82,108,362-364`、`src/domains/rmb_fx/renderer.py:43,814-817`。

- **S-3（`core.release` 与 `first_seen_at` 分离）**
  - **冲突点**：早期设计仅以 `fetched_at` 作为无官方发布时刻时的兜底可见时间，导致重抓历史文件时把 `available_at` 推迟、破坏历史 `as_of` 回放一致性。
  - **唯一裁决**：`core.release` 显式单列 `first_seen_at` 与 `fetched_at`；三类 `AvailabilityBasis` 为 `verified_timestamp`、`verified_date_only`（按标准 IANA 时区换算为 `published_date` 次日 00:00）、`first_seen`（强制 `first_seen_at` 非空、`available_at == first_seen_at` 且 `fetched_at >= first_seen_at`）；时刻类列在 Parquet 中按带时区偏移 ISO-8601 `VARCHAR` 持久化。
  - **依据源码位置**：`src/domains/rmb_fx/contracts.py:30-35,110-144`、`src/domains/rmb_fx/gates.py:90-133`、`src/domains/rmb_fx/parquet_batch.py:57-74,845-859`。

- **S-4（废弃 `ROW_NUMBER()` 字典序静默择真 SQL）**
  - **冲突点**：历史 DuckDB DDL 草案采用 `QUALIFY ROW_NUMBER() ... ORDER BY available_at DESC, release_id DESC` 在同一 `available_at` 上按 `release_id` 字典序静默择真，会掩盖同刻多版本载荷冲突。
  - **唯一裁决**：明文废弃按 `release_id` 字典序静默择真的 SQL 写法；全链路正式选版遇同一逻辑键、同一 `available_at` 存在多个不同内容签名/载荷的版本一律 Fail-Closed 阻断（`VERSION_ORDER_UNVERIFIED` / `FX_AVAILABLE_AT_AMBIGUOUS` / `SAFE_AVAILABLE_AT_AMBIGUOUS` / `YIELD_SPREAD_AMBIGUOUS` / `AVAILABLE_AT_AMBIGUOUS`），仅载荷完全一致时确定性去重（并如实注明 `view.py:286-310` 的 `ViewStore.select_as_of()` 为历史底层辅助方法、不被正式月报/快照链路调用）。
  - **依据源码位置**：`src/domains/rmb_fx/versioning.py:23-35,120-128`、`src/domains/rmb_fx/fx_monthly.py:387-400`、`src/domains/rmb_fx/safe_view.py:229-237`、`src/domains/rmb_fx/yield_spread.py:389-397`、`src/domains/rmb_fx/monthly.py:285-324,395-405,497-507`、`src/domains/rmb_fx/view.py:286-310`。

- **S-5（SAFE 原始双金额列与宏观元数据/观测拆表）**
  - **冲突点**：早期草案曾讨论在 Canonical 层直接落净额列，或将宏观元数据与观测值合并为单宽表。
  - **唯一裁决**：`safe.crossborder_monthly` 与 `safe.fx_conversion_monthly` 在 Canonical 层只存原始双金额列（`income_mn`/`expenditure_mn`、`settlement_mn`/`sale_mn`），强制 `reported` 双侧同时有效、`withdrawn`/`suppressed` 双侧同空，净额一律由下游 `SafeStore` 派生；宏观拆分为 `macro.series`（12 列元数据）与 `macro.observation`（8 列观测）两张独立表。
  - **依据源码位置**：`src/domains/rmb_fx/contracts.py:215-363`、`src/domains/rmb_fx/gates.py:159-182,249-287,345-357`、`src/domains/rmb_fx/parquet_batch.py:76-117,133-148,180-187`、`src/domains/rmb_fx/safe_view.py:253-314`。

- **S-6（CFETS 官方公告环比为主口径、勾稽差值仅留痕）**
  - **冲突点**：早期讨论存在以双边升贬公式或自算点位环比取代 CFETS 官方环比，或对勾稽偏差设硬阻断阈值的分歧。
  - **唯一裁决**：`cfets.rmb_index` 属 `index_level`，严禁携带 `quote_direction` 与 `time_basis`，`rmb_appreciation_pct` 恒为 `None`；正文主口径采用 `official_mom_pct`（`official:cfets.announcement`），`self_mom_pct` 与 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` 仅留痕核对、不设未经样本验证的硬阈值阻断。
  - **依据源码位置**：`src/domains/rmb_fx/contracts.py:96-100,172-193`、`src/domains/rmb_fx/gates.py:218-226`、`src/domains/rmb_fx/fx_monthly.py:111-118,560-563,621-625`、`src/domains/rmb_fx/renderer.py:321-335`。

- **S-7（统一代码路径前缀与 `DOUBLE` 物理数值类型）**
  - **冲突点**：历史草案中存在已废弃的旧域目录前缀，且曾讨论将金额列迁移为定点 `DECIMAL`/`NUMERIC` 类型。
  - **唯一裁决**：统一代码根路径为 `src/domains/rmb_fx/`（彻底淘汰历史旧域目录前缀）；v1.1 锁定现网全链路 Parquet/DuckDB 物理数值类型为 `DOUBLE`，辅以入库/出稿双道 `math.isfinite` 校验与 `-0.0` 归零，金额统一百万单位（`cny_mn`/`usd_mn`），v1.1 不迁移表结构与历史产物；若后续财务/监管对账确需逐位一致，另案立项评估定点迁移。
  - **依据源码位置**：`src/domains/rmb_fx/parquet_batch.py:84,95-96,110-111,125,130`、`src/domains/rmb_fx/gates.py:71-84`、`src/domains/rmb_fx/report_snapshot.py:355-358`、`src/domains/rmb_fx/renderer.py:141-176`。

---

## 6. 实现步骤（顺序化、含验证点与回滚点）

执行方 `Hermes` 严格按以下 6 步顺序实施（严禁跳步或修改禁改文件）：

| 步骤 | 执行内容 | 验证点 | 回滚点 |
|---|---|---|---|
| **Step 1** | 确认工作区基于 `feat/rmb-fx-d4-closure-and-spec-v1-1`、清理状态并记录 `git rev-parse HEAD`；禁止触碰 12 个禁改业务模块、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` | `git status --short` 为空；`git merge-base HEAD 15cbccb` 等于 `15cbccb4d673e80cd15190d0fd43fe1428ce2c56` | 无需回滚 |
| **Step 2** | 按第 4 节精确修改 `src/domains/rmb_fx/renderer.py` 的 U-1（L466）、U-2（L304–L335）、U-3（L197、L284–L290、L753）、U-4（L974–L980、L989–L1000） | 隔离容器内先跑既有 `tests/test_rmb_fx_renderer.py`，确认既有 10 条用例零修改 `10 passed` | `git checkout -- src/domains/rmb_fx/renderer.py` |
| **Step 3** | 按第 7 节测试矩阵，在 3 个测试文件末尾追加 12 条 `test_d5_*` 用例（`policy_events` +1、`renderer` +10、`report_snapshot` +1），不修改任何既有 D1 ~ D4 用例与断言 | 隔离容器内跑 3 个测试文件，确认 `7 / 20 / 39 passed`（零失败、零跳过） | `git checkout -- tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_renderer.py tests/test_rmb_fx_report_snapshot.py` |
| **Step 4** | 按第 8 节在独立临时副本执行负向对照（回退 `src/domains/rmb_fx/renderer.py` 至 `15cbccb`） | `-k test_d5_u` 精确 `5 failed, 15 deselected`（`NEGCTL_EXIT=1`）；`-k test_d5_` 精确 `5 failed, 7 passed, 54 deselected`（`NEGCTL_EXIT=1`）；零 collection error；完成后清理临时副本 | 临时副本操作，主工作区零污染 |
| **Step 5** | 按第 5 节编写 `docs/spec/unified_spec_v1_1.md`（8 章主体 + 附录 A ≥ 80 条 `file:line` 核对表），并运行第 9.2 节文档自检与关键字/脱敏扫描命令 | 8 章与附录 A 完整；核对表 ≥ 80 条且逐条 `file:line` 有效；关键字扫描（旧路径、私网 IP、私有路径、个人邮箱、凭据）全部 0 命中 | `rm -f docs/spec/unified_spec_v1_1.md` |
| **Step 6** | 提交实现 commit（`impl_sha`），在冻结镜像 + `--network none` + `:ro` + `HOME=/tmp` 下执行第 9.1 节全部六组回归，撰写 `report.md`（严格沿用 `AC-1` ~ `AC-11` 原始编号），推送分支创建面向 `main` 的 PR 并取得云端 `GitHub Actions` 同 SHA 绿灯 | 六组本地隔离计数精确 `7 / 20 / 39 / 71 / 299 / 324 passed`；`git diff --name-only 15cbccb..HEAD` 仅含允许路径；云端 CI 绿灯 | 未合并关闭 PR 或分支重置至 `dcdab3d`；已合并通过新 PR `git revert -m 1 <merge_sha>` |

---

## 7. 测试矩阵（`test_d5_*` 用例清单与六组期望计数）

### 7.1 新增 12 条 `test_d5_*` 用例清单

全部新增用例仅追加在对应测试文件末尾，函数体内通过现有延迟导入助手（`_mod()` / `_pe()` / `_rs_mod()`）导入被测模块，不修改任何既有 `test_d4_*` 或更早用例。

| 编号 | 文件 | 用例名 | 夹具要点 | 核心断言要点 | 对应 AC | 负向对照（回退 `renderer.py` 至 `15cbccb`） |
|---|---|---|---|---|---|---|
| D5-01 | `tests/test_rmb_fx_renderer.py` | `test_d5_u1_yield_ok_omits_empty_status_block` | 复用 `official_snapshot(tmp_path)`（利差 `ok` 正常态） | `assert "**利差状态与原因**" not in md`；4.1 节（`### 4.1` 至 `### 4.2` 之间）不含 `\n- —`；仍含 `+15.00 bp`、`+35.00 bp` 与 `YIELD_NO_STITCH_DISCLAIMER` | AC-2, AC-3 | **FAIL**（U-1 未修） |
| D5-02 | `tests/test_rmb_fx_renderer.py` | `test_d5_u2_fx_tables_move_time_basis_to_bilateral_and_drop_index_col` | 复用 `flash_snapshot(tmp_path)` 与 `official_snapshot(tmp_path)` | 两档均断言：表 1.1 精确 9 列表头 `\| 序列 \| 报价方向 \| 取价口径 \| 基期点位 \| 期末点位 \| 原始报价变动率 \| 人民币升贬值 \| 方向 \| 升贬值公式 \|`、`fx.usd_cny` 行含 `16:30 CST closing`、`fx.usd_cnh` 行含 `17:00 HKT closing`；表 1.2 精确 6 列表头 `\| 序列 \| 基期点位 \| 期末点位 \| 官方公告环比 \| 点位重算环比 \| 勾稽差值 \|`，不含 `时间基准`，`cfets.rmb_index` 行共 6 列且末尾不再有 `\| — \|` | AC-2, AC-4 | **FAIL**（U-2 未修） |
| D5-03 | `tests/test_rmb_fx_renderer.py` | `test_d5_u3_external_policy_events_populates_checklist_metrics` | 构建 `official_snapshot(tmp_path, with_policy=False)`（不内嵌政策事件），分别不传、外传内存 `PolicyEventsManifest`、外传磁盘清单目录及 0 条空清单渲染 | (1) 外传内存对象与磁盘目录后：`checklist["policy_events_sha256"] == manifest.manifest_sha256`、`checklist["metrics"]["policy_events"] == {"manifest_sha256": manifest.manifest_sha256, "event_count": 2}`；(2) 外传 0 条空清单后：`event_count == 0`；(3) 不传政策事件时：`"policy_events" not in checklist["metrics"]` 且 `policy_events_sha256 is None` | AC-2, AC-5 | **FAIL**（U-3 未修） |
| D5-04 | `tests/test_rmb_fx_renderer.py` | `test_d5_u4_verify_rejects_tampered_snapshot_generated_at` | 渲染并落盘 `official_snapshot`，修改 `checklist.json` 与 `render_manifest.json` 的 `snapshot_generated_at`（延后 1 小时），并同步重算 `checklist_sha256` 与 `render_sha256` | (1) 不传 `snapshot_dir` 时双文件内部哈希自洽；(2) 传入 `snapshot_dir=...` 调用 `verify_rendered_report` 精准抛 `RenderError` 且 `code == "RENDER_SNAPSHOT_MISMATCH"`，消息含 `snapshot_generated_at` | AC-2, AC-6 | **FAIL**（U-4 阶段 6 未修） |
| D5-05 | `tests/test_rmb_fx_renderer.py` | `test_d5_u4_verify_rejects_checklist_policy_events_sha_mismatch` | 渲染并落盘含政策事件的 `official_snapshot`，篡改 `checklist.json` 中的 `policy_events_sha256`（改为 `None` 或全 `"0"*64`），再重算 `render_manifest.json` 的 `checklist_sha256` 与 `render_sha256`（保持 `manifest["policy_events_sha256"]` 原值） | 调用 `verify_rendered_report(render_dir)`（无需传 `snapshot_dir`）精准抛 `RenderError` 且 `code == "RENDER_MANIFEST_INVALID"`，消息含 `policy_events_sha256` | AC-2, AC-6 | **FAIL**（U-4 阶段 5 未修） |
| D5-06 | `tests/test_rmb_fx_renderer.py` | `test_d5_s4_flat_bilateral_rate_eliminates_negative_zero` | 构造 FX 夹具：`USDCNY` 基期=期末=`7.1000`（平盘 `0.0`），`USDCNH` 基期=`7.1000`、期末=`7.100001`（极小负升幅约 `-0.000014%`，舍入后易出 `-0.00%`）；并直接验证 `_zero(-0.0)` / `_direction(-0.0)` / `_fmt(-0.0, ...)` | `USDCNY` 行含 `0.00%` 与 `平盘`；全文 `"-0.00%" not in md`；`b"-0.0" not in rendered.checklist_bytes`；`math.copysign(1.0, mod._zero(-0.0)) > 0` 且 `mod._direction(-0.0) == "平盘"` | AC-7 | PASS（D4 已实现，补断言） |
| D5-07 | `tests/test_rmb_fx_renderer.py` | `test_d5_s4_yield_all_six_non_ok_states_and_base_missing_preserves_current` | 依次构造 6 类非 `ok` 利差 `official` 快照：`yield_store=None`（`YIELD_STORE_OMITTED`）、日历缺口（`CALENDAR_UNCOVERED`）、缺当期美债（`OBSERVATION_MISSING`）、缺基期美债但当期正常（`BASE_OBSERVATION_MISSING`）、当期美债撤回（`OBSERVATION_WITHDRAWN`）、当期美债屏蔽（`OBSERVATION_SUPPRESSED`） | 6 场景快照均 `ready`、渲染成功且含 `YIELD_NO_STITCH_DISCLAIMER`；`omitted` 含 `YIELD_STORE_OMITTED`；其余 5 类均含 `**利差状态与原因**` 与各自原因码；`BASE_OBSERVATION_MISSING` 保留当期 `2.4500%`、`2.3000%`、`+15.00 bp` 且变动标 `—（BASE_OBSERVATION_MISSING）`、`checklist["metrics"]["yield_spread"]["spread_bp"] == pytest.approx(15.0)` 且 `spread_change_bp is None` | AC-3, AC-7 | PASS（D4 已实现，补断言） |
| D5-08 | `tests/test_rmb_fx_renderer.py` | `test_d5_s4_safe_negative_net_bank_self_and_non_cny_units` | 构造 `official` 快照含 3 条 `safe_specs`：`fx_conversion_customer_cny`（代客必选）、`fx_conversion_bank_self_cny`（上期净额 `+100,000 mn` → 当期 `-150,000 mn`，变动 `-250,000 mn`）、`fx_conversion_all_usd`（上期 `+200 mn` → 当期 `-500 mn`，变动 `-700 mn`） | `fx_conversion_bank_self_cny` 与 `fx_conversion_all_usd` 严格落 3.2 对照节、绝不出现在 3.1 代客主体节；CNY 负净额渲染 `-1,500.00 亿元 (-150,000.00 mn)`、变动 `-2,500.00 亿元 (-250,000.00 mn)`；USD 行渲染 `-500.00 USD mn` 与 `-700.00 USD mn` 且该行不含 `亿元`；含 `SAFE_NON_ESTIMATION_DISCLAIMER` | AC-7 | PASS（D4 已实现，补断言） |
| D5-09 | `tests/test_rmb_fx_renderer.py` | `test_d5_s4_provenance_dual_columns_both_non_empty` | 构造 `flash` 快照：`USDCNY` 10 月采用真实非占位日历口径（`"CFETS 2026 银行间外汇市场交易日历公告"`）+ `VERIFIED_TIMESTAMP` + 非占位 `source_url`（`"https://www.chinamoney.com.cn/chinese/mkdatapfx/"`）+ 非 fixture `raw_uri` + 64 位 `raw_sha256`；其余条目保留合成夹具 | 顶部仍含 `⚠ 本期含合成夹具来源数据（synthetic_fixture）`；可核验栏含真实 `source_url` 且不含 `本期无可核验来源条目`；合成栏含 `file://fixture/` 且不含 `本期无合成夹具条目`；两栏严格分列无串栏 | AC-7 | PASS（D4 已实现，补断言） |
| D5-10 | `tests/test_rmb_fx_renderer.py` | `test_d5_s4_verified_date_only_real_gate_boundary_2026_11_16` | 2026-10 SAFE 10 月批次显式使用 `AvailabilityBasis.VERIFIED_DATE_ONLY`、`published_date=date(2026, 11, 16)`、`published_at=None`、`source_timezone="Asia/Shanghai"`、`available_at=datetime(2026, 11, 17, 0, 0, tzinfo=TZ8)`，经真实 `publish_parquet_batch` / `gates.check_release` 入库（并反向断言 `available_at=2026-11-16T00:00:00+08:00` 被 `GateError("AVAILABLE_AT_MISMATCH")` 拦截） | (1) `as_of=2026-11-16T18:00:00+08:00`：`official` 阻断（`SAFE_OBSERVATION_MISSING` → 渲染抛 `RENDER_BLOCKED_SNAPSHOT`），`flash` 放行渲染；(2) `as_of=2026-11-17T00:00:00+08:00`：`official` 就绪，端到端渲染、落盘并经 `verify_rendered_report(..., snapshot_dir=...)` 通过 | AC-7 | PASS（D4 已实现，补断言） |
| D5-11 | `tests/test_rmb_fx_policy_events.py` | `test_d5_s4_policy_events_after_write_failure_cleans_staging` | 构造有效 `PolicyEventsManifest`，向 `write_policy_events_manifest(..., after_write=boom)` 注入在读取 `staging` 后抛 `RuntimeError` 的钩子 | 断言钩子收到真实存在的 `.staging-*` 目录且内含 `policy_events.json`；异常抛出后 `list(tmp_path.rglob(".staging-*")) == []` 且 `tmp_path / "report.policy_events" / "2026-10"` 不存在 | AC-7 | PASS（D4 已实现，补断言） |
| D5-12 | `tests/test_rmb_fx_report_snapshot.py` | `test_d5_s4_correction_notice_on_policy_bound_official_preserves_original_and_renders` | 构建并落盘绑定 `_policy_manifest()` 的 `official v1` 快照，记录其 `snapshot.json` 与 `pointer.json` 原始字节，再在其上构建、落盘、回放并离线渲染 `correction_notice v1` | 通告载荷精确 15 键、无 `base_month`/`sections`、`summary == correction`；原 `official` 的 `snapshot.json`（含内嵌 `sections["policy_events"]`）与 `pointer.json` 逐字节零改动；离线渲染通告不含 `## 一、汇率结果` / `## 二、跨境资金流` / `\| fx.usd_cny \|` 且 `policy_events_sha256 is None` | AC-7 | PASS（D4 已实现，补断言） |

### 7.2 新增数与六组期望计数（完全自洽）

| 组别 | 测试集 | 基线 | 新增（`test_d5_*`） | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py` | 6 | +1（D5-11） | **7** |
| ② | `tests/test_rmb_fx_renderer.py` | 10 | +10（D5-01 ~ D5-10） | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 38 | +1（D5-12） | **39** |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_*.py`（`rmb_fx` 全量） | 287 | +12 | **299** |
| ⑥ | `tests/`（仓库全量，含 25 条非 `rmb_fx` 用例） | 312 | +12 | **324** |

自洽校验：`1 + 10 + 1 = 12`；`287 + 12 = 299`；`312 + 12 = 324`；`324 - 299 = 25`（非 `rmb_fx` 用例数不变）。

---

## 8. 负向对照程序

### 8.1 Part A（`renderer.py`）确切负向对照命令与期望输出

在独立临时副本（严禁污染主工作区）将 `src/domains/rmb_fx/renderer.py` 回退至 `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`，于冻结隔离容器执行以下两组命令：

```bash
# 0. 准备独立临时副本并仅回退 renderer.py 至 base_sha 15cbccb
rm -rf /tmp/negctl_d5 && cp -a <ISOLATED_CHECKOUT> /tmp/negctl_d5
git -C /tmp/negctl_d5 checkout 15cbccb4d673e80cd15190d0fd43fe1428ce2c56 -- src/domains/rmb_fx/renderer.py

# A. 聚焦 U-1 ~ U-4 回归用例负向对照（期望：5 failed, 15 deselected，NEGCTL_U_EXIT=1）
docker run --rm --network none -v /tmp/negctl_d5:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py -k test_d5_u"; echo "NEGCTL_U_EXIT=$?"

# B. 全量 test_d5_* 负向对照（期望：5 failed, 7 passed, 54 deselected，NEGCTL_EXIT=1）
docker run --rm --network none -v /tmp/negctl_d5:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_renderer.py tests/test_rmb_fx_report_snapshot.py -k test_d5_"; echo "NEGCTL_EXIT=$?"

# 清理临时副本
rm -rf /tmp/negctl_d5
```

- **期望结果判定**：
  - 命令 A（`-k test_d5_u`）：精确输出 **`5 failed, 15 deselected`**（`0 passed / 0 skipped / 0 errors`），退出码 **`NEGCTL_U_EXIT=1`**；
  - 命令 B（`-k test_d5_`）：精确输出 **`5 failed, 7 passed, 54 deselected`**（`0 skipped / 0 errors`），退出码 **`NEGCTL_EXIT=1`**。
  - **为什么 5 条必败、7 条通过**：
    - 5 条 `test_d5_u*`（D5-01 ~ D5-05）直接针对 `15cbccb` 中真实存在的 U-1 / U-2 / U-3 / U-4 阶段 6 / U-4 阶段 5 缺陷，回退 `renderer.py` 后必然逐条失败；
    - 7 条 `test_d5_s4_*`（D5-06 ~ D5-12）属于 S-4 补测，验证的是 D4（`15cbccb`）已正确实现、且本任务禁改的其余 12 个模块与既有分支行为（D4 `review.md` §5 探针 5b/5d/5e 已实证），故在 `15cbccb` 上通过属客观真实结果。
  - **为何零 collection error（退出码非 2）**：
    1. 三个测试文件顶层不直接导入 `renderer` / `policy_events` / `report_snapshot` 新增符号，全部通过函数体内 `importlib.import_module` 延迟导入；
    2. Task D5 Part A 不在 `renderer.py` 增删任何公开函数、类名或 `__all__` 符号，回退至 `15cbccb` 时模块接口形状 100% 兼容。

### 8.2 Part B（`docs/spec/unified_spec_v1_1.md`）验证方式说明

`docs/spec/unified_spec_v1_1.md` 为纯 Markdown 规范文档，无法通过回退代码跑 pytest 进行负向对照；其验收采用**三道可复现非测试校验**：

1. **源码出处核对表校验（附录 A）**：核对表 ≥ 80 条、覆盖 5 类枚举，且逐条 `file:line` 在仓库源码中真实存在、行号与标识符名精确匹配（通过第 9.2 节脚本自动校验文件路径与行号越界，并人工抽查口径值）；
2. **人工逐章对照源码比对**：评审方 `agy` 对照 `contracts.py`、`gates.py`、`parquet_batch.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`report_snapshot.py`、`renderer.py` 逐章核查 8 章主体与 S-1 ~ S-7 裁决文字，确认零口径矛盾；
3. **关键字与脱敏扫描**：执行第 9.2 节确定性正则扫描命令，验证禁用旧路径（`finance-data/domains/rmb_fx/`）0 命中、禁用生产上线宣称 0 命中、私网 IP / 私有绝对路径 / 个人邮箱 / 凭据令牌全部 0 命中。

---

## 9. 验证命令

### 9.1 本地隔离六组 pytest 与版本/SHA 取证命令

全部在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的容器中执行：

```bash
# 0. 记录当前代码快照 40 位 SHA、变更范围与镜像 Python/依赖版本（必填）
git rev-parse HEAD
git diff --name-only 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组：policy_events（期望：7 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py"

# 2. 第 2 组：renderer（期望：20 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py"

# 3. 第 3 组：report_snapshot（期望：39 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 4. 第 4 组：既有定向基线（期望：fx_monthly 34 + monthly 24 + parquet 13 = 71 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py"

# 5. 第 5 组：rmb_fx 全量回归（期望：299 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 6. 第 6 组：仓库全量回归（期望：324 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

### 9.2 文档一致性、禁改边界与脱敏自检命令

```bash
# A. 禁改文件零改动检查（输出必须为空）
git diff --name-only 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD -- \
  src/domains/rmb_fx/contracts.py src/domains/rmb_fx/gates.py \
  src/domains/rmb_fx/versioning.py src/domains/rmb_fx/publish.py \
  src/domains/rmb_fx/parquet_batch.py src/domains/rmb_fx/view.py \
  src/domains/rmb_fx/fx_monthly.py src/domains/rmb_fx/safe_view.py \
  src/domains/rmb_fx/yield_spread.py src/domains/rmb_fx/monthly.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/report_snapshot.py \
  src/domains/rmb_fx/__init__.py requirements.txt .github/workflows/ci.yml

# B. 既有测试零删除/修改行检查（仅允许追加 test_d5_*，`-` 删除行数必须为 0）
git diff 15cbccb4d673e80cd15190d0fd43fe1428ce2c56..HEAD -- \
  tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_renderer.py \
  tests/test_rmb_fx_report_snapshot.py | grep -E '^-[^-]' || echo "ZERO_DELETED_TEST_LINES"

# C. 规范文档结构、附录核对表条数与 file:line 存在性 + 禁止词/脱敏扫描（须输出 SPEC_CHECK_OK）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c '
import re
from pathlib import Path

doc = Path("docs/spec/unified_spec_v1_1.md")
assert doc.is_file(), "MISSING docs/spec/unified_spec_v1_1.md"
text = doc.read_text(encoding="utf-8")

# 1. 禁止旧目录前缀
assert "finance-data/domains/rmb_fx/" not in text, "FORBIDDEN legacy path found"

# 2. 禁止歧义词与脱敏违规（私网 IP / 私有绝对路径 / 个人邮箱 / 凭据令牌）
for label, pat in [
    ("private_ip", r"\b(?:10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)\b"),
    ("private_path", "(?:" + "/h" + "ome/[A-Za-z0-9_.-]+|" + "/U" + "sers/[A-Za-z0-9_.-]+|" + "/r" + "oot/|" + "/s" + "rv/|" + "/work" + "space/agent-loop)"),
    ("personal_email", r"[A-Za-z0-9._%+-]+@(?!local\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    ("secret_token", r"\b(?:" + "gh" + "p_|" + "github_" + "pat_|sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})\b"),
]:
    hits = re.findall(pat, text)
    assert not hits, f"SANITIZE FAIL {label}: {hits}"

# 3. 核对附录 A 核对表条数 >= 80 且所有 file:line 真实存在不越界
refs = re.findall(r"(src/domains/rmb_fx/[a-z_]+\.py):(\d+)(?:-(\d+))?", text)
assert len(refs) >= 80, f"TRACEABILITY_ROWS_TOO_FEW: {len(refs)}"
line_counts = {}
for rel, start_s, end_s in refs:
    p = Path(rel)
    assert p.is_file(), f"MISSING_SOURCE_FILE: {rel}"
    if rel not in line_counts:
        line_counts[rel] = len(p.read_text(encoding="utf-8").splitlines())
    start, end = int(start_s), int(end_s or start_s)
    assert 1 <= start <= end <= line_counts[rel], f"LINE_OUT_OF_RANGE: {rel}:{start}-{end} (max {line_counts[rel]})"

# 4. 关键规范项必须出现
for kw in ("RELEASE_GATE_TABLE_V1", "DOUBLE", "first_seen", "verified_date_only",
           "verified_timestamp", "S-1", "S-2", "S-3", "S-4", "S-5", "S-6", "S-7"):
    assert kw in text, f"MISSING_KEYWORD: {kw}"

print(f"SPEC_CHECK_OK refs={len(refs)}")
'
```

---

## 10. 验收标准（AC-1 ~ AC-11）

以下编号由 `report.md` 逐条原样沿用，严禁合并、删减或重排（完整覆盖 `request.md` §6 全部 5 条要求）：

- **AC-1（路径范围与禁止触碰边界）**：`git diff --name-only 15cbccb..HEAD` 仅包含允许路径（`src/domains/rmb_fx/renderer.py`、`docs/spec/unified_spec_v1_1.md`、`tests/test_rmb_fx_policy_events.py`、`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_report_snapshot.py` 及 `.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/` 下交接文档）；12 个禁改业务模块（`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`report_snapshot.py`）与 `__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` 全部零改动；不引入第三方依赖，不迁移金额列类型或 Parquet schema；3 个测试文件既有 D1 ~ D4 用例零删除、零修改行、零放宽断言。
- **AC-2（负向对照有效且零 collection error）**：按第 8.1 节将 `src/domains/rmb_fx/renderer.py` 回退至 `15cbccb4d673e80cd15190d0fd43fe1428ce2c56` 后，执行 `-k test_d5_u` 精确产出 **`5 failed, 15 deselected`**（`0 passed / 0 skipped / 0 errors`，`NEGCTL_U_EXIT=1`），执行全量 `-k test_d5_` 精确产出 **`5 failed, 7 passed, 54 deselected`**（`0 skipped / 0 errors`，`NEGCTL_EXIT=1`），零 collection error（对应 `request.md` §6.1）。
- **AC-3（U-1 修复与利差全态保持）**：`renderer.py` L466 将 `status != STATUS_READY` 改为 `status != "ok"`；正常 `official` 月报 4.1 节不含 `**利差状态与原因**` 与多余 `- —`；6 类非 `ok` 状态（`YIELD_STORE_OMITTED`、`CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`）仍完整输出原因与 `YIELD_NO_STITCH_DISCLAIMER`，且 `BASE_OBSERVATION_MISSING` 保留当期有效利差数值。
- **AC-4（U-2 修复与 D5-1 表结构落地）**：表 1.1（双边汇率）为 9 列且含 `取价口径` 列（读取 `summary["fx"][sid]["time_basis"]`，缺失渲染 `—`，实测呈现 `16:30 CST closing` / `17:00 HKT closing`）；表 1.2（人民币汇率指数）为 6 列（`序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值`），不再出现恒 `—` 的 `时间基准` 列；数值计算与 `checklist.json` 字段键集零变化。
- **AC-5（U-3 修复：外传与内嵌双路径统计闭合）**：`_metrics_block` 接收 `effective: PolicyEventsManifest | None` 后，无论 `official` 政策事件来自快照内嵌还是 `render_report(..., policy_events=ext)` 外传（含 0 条空清单），`checklist["metrics"]["policy_events"]` 均精确填充 `{"manifest_sha256": ..., "event_count": ...}`；`effective is None` 时 `metrics` 不含 `"policy_events"` 键，行为不变。
- **AC-6（U-4 与 D5-2 防篡改联检闭合）**：`verify_rendered_report` 阶段 6 `pairs` 纳入 `"snapshot_generated_at": snapshot.generated_at.isoformat()`，篡改 `snapshot_generated_at`（即便同步重算 `checklist_sha256` / `render_sha256`）在带 `snapshot_dir` 联检时精准抛 `RENDER_SNAPSHOT_MISMATCH`；阶段 5 双文件核对纳入 `"policy_events_sha256"`，单侧篡改 `checklist.policy_events_sha256` 精准抛 `RENDER_MANIFEST_INVALID`。
- **AC-7（S-4 缺失测试断言与回归用例全补齐）**：D5-06 ~ D5-12（平盘 `-0.0` 归零无 `-0.00%`、利差 6 类非 `ok` 状态、SAFE 跨零负净额/`bank_self` 对照/非 CNY 单位、`provenance` 双栏同时非空、`write_policy_events_manifest` 的 `after_write` 清理、`AvailabilityBasis.VERIFIED_DATE_ONLY` 真实发布门禁 11-16/11-17 边界、含政策事件 `official` 上生成并渲染 `correction_notice` 保持 15 键且原快照零改动）全部实现并通过。
- **AC-8（Part B 规范文档完整、源码核对一致与脱敏合规）**：新增 `docs/spec/unified_spec_v1_1.md` 完整覆盖第 5.1 节 8 章主体、S-1 ~ S-7 历史冲突裁决与附录 A 源码出处核对表（≥ 80 条、5 类全覆盖、全部 `file:line` 有效且与代码逐项一致）；严格遵守第 5.3 节全部禁止事项（零旧目录 `finance-data/domains/rmb_fx/`、不把 `ROW_NUMBER` 择真写成现行做法、不声称 Phase 1a 已授权生产、不迁移金额列类型）；第 9.2 节扫描命令输出 `SPEC_CHECK_OK`，零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌（对应 `request.md` §6.2）。
- **AC-9（六组隔离测试全绿与精确计数）**：在冻结镜像、`--network none`、`:ro`、`HOME=/tmp` 下六组全部通过，退出码 `0`、`0 failed / 0 skipped / 0 errors`，计数精确达标：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / `rmb_fx` 全量 **299** / `tests/` 全量 **324**（对应 `request.md` §6.4）。
- **AC-10（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）（对应 `request.md` §6.3）。
- **AC-11（交付规范、脱敏与合并策略）**：`report.md` 验收表严格逐条沿用本计划 `AC-1` ~ `AC-11` 原始编号，不合并、不重排；所有提交作者使用规范本地标识，全部提交与交接文档零私网 IP、零私有绝对路径、零个人邮箱、零凭据；合并至 `main` 时保留 **merge commit**（禁止 squash merge）（对应 `request.md` §6.5）。

---

## 11. 风险、回滚、非目标与「不建议做的事」

### 11.1 主要风险与防控

1. **误删 `renderer.py` L36 `STATUS_READY` 导入导致 `render_report` 崩溃**：L466 改比较 `"ok"` 后，L682 仍依赖 `STATUS_READY` 判定快照顶层状态。防控：仅修改 L466 单行条件，保留 L36 导入不动。
2. **阶段 6 误加 `policy_events_sha256` 破坏外传政策事件场景**：`official` 快照合法支持不内嵌政策事件而仅渲染时外传。防控：严格按 D5-2 裁决，仅在阶段 5 双文件核对加入 `policy_events_sha256`，阶段 6 仅补入 `snapshot_generated_at`。
3. **规范文档口径与源码漂移（如 `first_seen` vs `first_seen_fallback`、`view.py` 底层方法误述）**：凭记忆写规范易引入与源码不符的枚举名或行号。防控：每项条款必须写入附录 A 核对表并通过第 9.2 节脚本自动检验文件与行号范围。
4. **文档在 S-7 冲突说明中字面抄录旧目录路径导致关键字扫描误报**：在 `docs/spec/unified_spec_v1_1.md` 中直接写出 `finance-data/domains/rmb_fx/` 会违反禁止项。防控：文档正文与 S-7 统一表述为「历史草案中的旧域目录前缀（已废弃）」，确保全文 0 次出现旧路径字符串。
5. **负向对照误在主工作区执行或残留临时目录**：直接在工作区 `git checkout` 会覆盖未提交改动。防控：强制在 `/tmp/negctl_d5` 独立副本执行并在结束后立即 `rm -rf /tmp/negctl_d5`。

### 11.2 回滚方案

- **未合并 PR**：关闭 PR 或在 `feat/rmb-fx-d4-closure-and-spec-v1-1` 分支重置至 `dcdab3dbcdaf00624a1a1ef1257f9a08b3892ade`（或 `base_sha` `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`），`main` 零影响。
- **已合并 PR**：通过新 PR 执行标准 `git revert -m 1 <merge_commit_sha>`，严禁 `git reset --hard` 或 force-push 改写 `main` 历史（遵循 `.ai/policies/ci-gate.md` §8.3）。

### 11.3 明确非目标

- 禁止修改 12 个禁改业务模块（`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`report_snapshot.py`）与 `__init__.py`、`requirements.txt`、`.github/workflows/ci.yml`；
- 不新增第三方依赖，不重构 `view.py` L286–L310 历史方法；
- 不迁移金额列物理类型、不改 Parquet schema、不改历史产物；
- 不接入外部数据源抓取、不触碰生产数据目录或 Docker 镜像、不启用定时调度或自动对外发送。

### 11.4 不建议做的事

1. **不得借 U-1/U-2/U-3/U-4 修复之机重构 `renderer.py` 其他正常逻辑或改动 `__all__`**：保持最小精准 diff，避免引入非预期渲染漂移。
2. **不得修改或放宽任何既有 D1 ~ D4 测试用例与断言**：经第 2.2 节核证，0 条既有断言受本次改动影响，既有 6 / 10 / 38 / 71 / 287 / 312 条用例必须零改动全绿。
3. **不得在 `docs/spec/unified_spec_v1_1.md` 中跳过源码实读、凭印象编造字段名/错码/行号**：所有条目须在附录 A 给出精确 `file:line` 并经脚本检验。
4. **不得把 `test_d5_s4_*` 与 `test_d5_u*` 混写进同一测试函数以“强行制造 12/12 负向失败”**：U-1 ~ U-4 回归与 S-4 补测语义不同，如实区分 `5 failed`（U-1 ~ U-4 5 条）与 `7 passed`（S-4 7 条）才是诚实可审的负向对照。
5. **不得修改 `request.md` 或历史任务的 `report.md` / `review.md`**，亦不得以 squash merge 合并 PR。
