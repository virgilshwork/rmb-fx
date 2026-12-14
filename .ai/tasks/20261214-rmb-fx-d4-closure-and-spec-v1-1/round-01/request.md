# 规划请求：D4 复审 4 项收口（renderer 修复与测试补强）+ 落地统一实施规范 v1.1（Task D5）

- **任务 ID**：`20261214-rmb-fx-d4-closure-and-spec-v1-1`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `15cbccb4d673e80cd15190d0fd43fe1428ce2c56`（PR #14 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-d4-closure-and-spec-v1-1` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 6 / `test_rmb_fx_renderer.py` 10 / `test_rmb_fx_report_snapshot.py` 38 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_*.py` 287 / 全量 `tests/` 312
- **路线与授权边界**：按既定顺序 `D1 → D2 → D3 → D4 → D5` 执行。本任务收口 D4 复审登记的 4 项改进，并落地唯一权威规范 `docs/spec/unified_spec_v1_1.md`。**严禁**在本任务中修改任何 Canonical 表结构、迁移金额列物理类型（继续锁定现网 `DOUBLE`）、改动历史产物或触碰生产目录/镜像；本任务**不构成**生产变更或上线授权。

---

## 1. 背景与任务结构

D4（PR #14）已一次 `PASS` 合入 `main`，实现了 `policy_events.py`、`renderer.py` 与 2026-10 Phase 1a 端到端验收；评审在 `review.md` §6–§7 登记了 4 条非阻断收口项（`U-1`、`U-2`、`U-3/U-4`、`S-4`），其中 `U-1` 会在正常 `official` 刊物中肉眼可见地多印一段空区块。同时，按路线图需在仓库落地统一实施规范 v1.1，将现网已完成的 Phase 1a 机制与历史四份规范的冲突裁决固化为仓库内唯一 SSOT。

本任务拆分为两块紧密耦合、均零侵入核心契约层的交付物：
- **Part A（优先收口）**：修复 `src/domains/rmb_fx/renderer.py` 的 U-1 / U-2 / U-3 / U-4，并按 S-4 补齐缺失测试断言与回归用例。
- **Part B（规范收官）**：新增 `docs/spec/unified_spec_v1_1.md`，与 Part A 收口后的代码实现逐项一致，固化 `DOUBLE` 物理类型、固定 `v1` 分级门禁表及 7 项历史规范冲突裁决。

---

## 2. Part A：D4 复审 4 项收口（`renderer.py` + 测试补强）

### 2.1 U-1（最高优先级）：消除正常 `official` 月报多印空「利差状态与原因」块
- **现状缺陷**：`src/domains/rmb_fx/renderer.py` L466（`_yield_lines`）将 `sections["yield_spread"]["status"]` 与 `STATUS_READY`（`"ready"`）比较，而 `report_snapshot.py` 在利差正常时写入 `"status": "ok"`，导致 `"ok" != "ready"` 恒为 `True`，所有正常 `official` 月报 4.1 节均多渲染一段无意义的 `**利差状态与原因**\n\n- —`。
- **修复要求**：
  - 将 L466 条件 `status != STATUS_READY` 改为 `status != "ok"`；
  - 正常 `official`（`status == "ok"` 且 `spread_status == "ok"` 且 `change_status == "ok"`）不得输出 `**利差状态与原因**` 与 `- —`；
  - 6 类非 `ok` 状态（`omitted` / `CALENDAR_UNCOVERED` / `OBSERVATION_MISSING` / `BASE_OBSERVATION_MISSING` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED`）仍完整输出原因与 `YIELD_NO_STITCH_DISCLAIMER`，且 `BASE_OBSERVATION_MISSING` 继续保留当期有效利差数值。

### 2.2 U-2：修正 FX 表格 `time_basis` 列位错放
- **现状缺陷**：`src/domains/rmb_fx/renderer.py` L305–L335（`_fx_tables`）中，表 1.1（双边汇率）省略了 `time_basis`（如 `16:30 CST closing` / `17:00 HKT closing`），表 1.2（CFETS 指数）却设了 `时间基准` 列读取 `smry.get("time_basis")`——而按 `contracts.py` 与 `fx_monthly.py` 规则，指数 `time_basis` 恒为 `None`，导致表 1.2 该列恒印 `—`、表 1.1 应展示的取价口径缺失。
- **修复要求**：
  - 将 `取价口径`（读取 `smry.get("time_basis")`）移入表 1.1（双边汇率）；
  - 从表 1.2（汇率指数）移除恒为 `—` 的 `时间基准` 列（保留有实质信息的列，不保留空占位列）；
  - 不改变任何数值计算或 `checklist.json` 字段。

### 2.3 U-3 & U-4：外传政策事件指标统计与渲染防篡改联检加固
- **U-3（`renderer.py` L198、L285–L290 `_metrics_block`）**：
  - 现状：`_metrics_block` 仅读 `sections.get("policy_events")`，当 `official` 快照未内嵌政策事件、仅通过 `render_report(..., policy_events=ext)` 外传清单时，`checklist["policy_events_sha256"]` 与正文 4.3 正确，但 `checklist["metrics"]` 漏掉 `"policy_events"` 统计。
  - 修复：将 `render_report` 解析后的有效 `effective: PolicyEventsManifest | None` 传入 `_metrics_block`；只要 `effective is not None`（无论内嵌还是外传），均填充 `metrics["policy_events"] = {"manifest_sha256": effective.manifest_sha256, "event_count": len(effective.events)}`（当 `effective is None` 时行为不变）。
- **U-4（`renderer.py` L989–L995 `verify_rendered_report` 阶段 6）**：
  - 现状：阶段 6 `pairs` 联检源快照时仅核对 5 项，遗漏 `pointer.json` 独有的 `snapshot_generated_at`（该字段不在 `snapshot.json` 内，不被 `snapshot_manifest_sha256` 覆盖）。
  - 修复：在阶段 6 `pairs` 中加入 `"snapshot_generated_at": snapshot.generated_at.isoformat()`，若与源快照不一致则抛 `CODE_RENDER_SNAPSHOT_MISMATCH`；并顺手在清单与 `checklist` 自洽校验中核对 `policy_events_sha256`（由 `plan.md` D5-2 确认）。

### 2.4 S-4：补齐缺失测试断言与回归用例
在 `tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_policy_events.py`、`tests/test_rmb_fx_report_snapshot.py` 补齐以下具名测试（建议命名 `test_d5_*`，便于负向对照，不删改既有断言；若因 U-2 表头列位调整需同步 D4 某条表头字符串断言，须在 `report.md` 逐行披露且不得放宽实质校验）：
1. **U-1 回归**：正常 `official` 渲染输出明确断言不含 `**利差状态与原因**` 与多余 `- —`；
2. **U-2 回归**：`flash` / `official` 表 1.1 包含双边 `time_basis`（`16:30 CST closing` / `17:00 HKT closing`），表 1.2 不再出现恒 `—` 的 `时间基准` 列；
3. **U-3 回归**：未内嵌政策事件的 `official` 快照通过外传 `policy_events` 渲染后，`checklist["metrics"]["policy_events"]` 准确包含 `manifest_sha256` 与 `event_count`；
4. **U-4 回归**：篡改 `render_manifest.json`（及同步重算 `render_sha256`）中的 `snapshot_generated_at` 后，`verify_rendered_report(..., snapshot_dir=...)` 精准抛 `CODE_RENDER_SNAPSHOT_MISMATCH`；
5. **D4 §7 5 项未覆盖子场景全补齐**：
   - 平盘双边汇率（`-0.0` → `0.00%` / `平盘`，全文无 `-0.00%`，`checklist_bytes` 无 `-0.0`）；
   - 利差全部 6 类非 `ok` 状态（`YIELD_STORE_OMITTED`、`CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`（保当期有效利差）、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`）；
   - SAFE 跨零负净额与 `bank_self` 口径（严格落 3.2 对照节不混入 3.1 代客主体，负净额/负变动双单位准确，非 CNY 不做亿元折算）；
   - `provenance` 可核验与合成双栏同时非空（严格分栏且顶部保留合成警示）；
   - `write_policy_events_manifest` 的 `after_write` 故障注入清理（异常后 `.staging-*` 彻底清除且最终目录不存在）；
6. **`AvailabilityBasis.VERIFIED_DATE_ONLY` 真实门禁回归**：2026-10 端到端 11-16/11-17 边界用例改用（或新增独立用例使用）真实的 `AvailabilityBasis.VERIFIED_DATE_ONLY` + `published_date=2026-11-16` + `source_timezone="Asia/Shanghai"`，经真实门禁换算 `available_at=2026-11-17T00:00:00+08:00` 验收 11-16 18:00 阻断与 11-17 00:00 放行；
7. **含政策事件 `official` 快照上的 `correction_notice` 回归**：在已绑定政策事件的 `official v1` 上生成并渲染 `correction_notice v1`，验证 15 键、无 1–4 节数据表、原 `official` 快照及内嵌政策事件字节零改动。

---

## 3. Part B：落地统一实施规范 v1.1（`docs/spec/unified_spec_v1_1.md`）

在仓库新增 `docs/spec/unified_spec_v1_1.md` 作为项目唯一权威实施规范（SSOT），必须**严格以仓库现网代码为真相核验每一处字段名、枚举、路径、错码与公式**（不凭空杜撰字段，不留与代码矛盾的旧口径），必须完整覆盖以下 8 个章节：

1. **文档定位、版本与治理边界**：
   - 版本 `v1.1`，替代此前分散的基础版、宏观扩展版、DuckDB 表设计草案与 v1.0 基线；旧文档/旧 DDL 仅作历史参考。
   - 明确 Phase 1a（离线机制与 2026-10 合成验收）已收官，**不代表外部数据源抓取或生产链路已授权上线**；生产目录、镜像切换与定时调度仍需负责人另行单独授权。
2. **数据所有权、代码路径与物理链路**：
   - 统一代码路径为 `src/domains/rmb_fx/`（彻底淘汰旧文档 `finance-data/domains/rmb_fx/` 写法）。
   - 明确三层物理分离与对应模块映射：
     - **Canonical 发布层**：`contracts.py`、`gates.py`、`publish.py`、`parquet_batch.py`（唯一写入方，原子批次清单与 SHA-256 校验，不读取未提交暂存目录）；
     - **只读分析/选版层**：`versioning.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`（严格只读已发布批次，不回写 Canonical）；
     - **独立报告与离线渲染层**：`policy_events.py`、`report_snapshot.py`、`renderer.py`（只消费冻结快照与冻结人工事件清单，不联网、不重选版、不写 Canonical、不修改源快照）。
3. **逻辑对象与持久化契约总表**：
   - 逐一列出 Canonical 7 对象（`core.release` 含 `first_seen_at`、`ref.trading_calendar`、`fx.price_month_end`、`safe.crossborder_monthly`、`safe.fx_conversion_monthly`、`macro.series` 12 列 `VARCHAR` 且不在 `REQUIRES_RELEASE`、`macro.observation`）与报告层 3 对象（`report.snapshot` 主键 `(report_month, report_kind, report_version)` + `Layer.REPORT`、`report.policy_events` 绝不进数值表、`report.render` 三文件原子落盘与 13 键清单）。
   - 明确 `macro.series` 完整枚举（`frequency ∈ {'D','M','Q','E'}`，`measure` 含 `ytd_yoy_pct`/`balance`，`unit` 含 `bp`）与 SAFE 双金额列规则（Canonical 只存原始双金额列，净额下游派生）。
4. **物理数值类型、精度与核对口径（固化裁决）**：
   - 明确 v1.1 采用当前 Parquet/DuckDB 全链路的 **`DOUBLE`** 物理类型，配合入库与出稿双道 `math.isfinite` 校验及 `-0.0` 归零；
   - 明确金额入库统一百万单位（`cny_mn` / `usd_mn`）、Markdown 展示舍入规则（含 CNY 亿元 + `mn` 双单位、非 CNY 原币种 `mn`）与 `checklist.json` 保留原始有限浮点供机器核对；
   - 明确“若后续财务/监管对账确需金额逐位一致，另案立项评估金额列定点迁移（含精度、舍入、历史批次兼容与回放验收）；**v1.1 不迁移表结构与历史产物**”。
5. **时点、选版与宏观特例规则**：
   - 三类 `availability_basis`（`verified_timestamp` / `verified_date_only` 按标准 IANA 时区换算次日零点 / `first_seen_fallback`），`available_at <= as_of <= generated_at`；
   - 撤回不复活、禁止 ID 字典序择真（明文废弃旧 DDL 中 `QUALIFY ROW_NUMBER() ... ORDER BY available_at DESC, release_id DESC` 的静默择真写法，同刻异载荷一律阻断）；
   - `E` 频政策利率两段式选版（同生效日先选版并整点剔除 `withdrawn`，再取月末前最新生效节点且 `suppressed` 保留不回退）；
   - 1–2 月合并期隔离（绝不进入 2 月单月位）与显式读取（`period_label="1–2 月"`）；
   - 宏观 `display_status` 五态与 `prior_reference` 规则（仅 `pending_release` 可附带 7 键 `prior_reference`，强制标 `is_current_month=False`、`excluded_from_attribution=True`、`非本月值`）。
6. **指标变换、方向公式与单位表**：
   - 双边汇率（`USD/CNY`、`USD/CNH`）：人民币升贬值主口径 `rmb_appreciation_pct`（`cny_per_usd` 为 `base / current - 1`，`usd_per_cny` 为 `current / base - 1`，拦截 `current == 0`），保留 `self_mom_pct` 作为原始报价变动率兼容字段；
   - `CFETS` 指数：正文主口径 `official_mom_pct`（`rmb_appreciation_pct = None`，不得标成双边人民币升幅）；`self_mom_pct` 与 `mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct` 仅留痕核对、无未经样本验证的硬阈值；
   - SAFE 净额：`净收款 = 收入 − 支出`、`净结汇 = 结汇 − 售汇`，跨零用金额变动，禁止用净收款减净结汇估算未结汇资金；
   - 中美 10Y 利差：共同观测日 `(CN − US) × 100`（`bp`），不跨日拼值；
   - 同比类宏观变化：`pp_change = current − base`（`pp`）。
7. **固定 `v1` 分级发布门禁机器契约表（`RELEASE_GATE_TABLE_V1`）**：
   - 明文禁止运行期动态开关修改发刊硬条件；
   - `flash`（仅必选 `fx`）、`official`（必选 `fx` + `safe` 含 `CONVERSION / scope="customer"` 代客结售汇；`yield_spread` 与 `macro` 缺数/未公布/日历未覆盖/撤回/屏蔽入 `advisories` 披露不阻断，未解决版本冲突与非有限数据损坏仍阻断）、`correction_notice`（独立不可变目录指向受影响目标快照，不原地修改原快照，不伪造完整月报）。
8. **v1.0 → v1.1 历史冲突裁决记录（S-1..S-7）与 Phase 1a / 1b 里程碑边界**：
   - 列表归档 7 项冲突的唯一裁决结果（S-1 `macro.series` 枚举、S-2 `report.snapshot` 主键与层归属、S-3 `core.release` 与 `first_seen_at`、S-4 废弃 `ROW_NUMBER()` 字典序择真 SQL、S-5 SAFE 双列与宏观拆表、S-6 CFETS 官方环比主口径与勾稽留痕、S-7 路径前缀 `src/domains/rmb_fx/` 与 `DOUBLE` 物理类型）；
   - 明确 Phase 1a 已交付验收清单（D1–D5）与 Phase 1b 后续边界（真源解析适配器、同刻在岸/离岸价差、13 个月回填与总分勾稽、`finance-workspace` DuckDB 只读视图、生产运维审批）。

---

## 4. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D5-1（表 1.2 指数表列结构）**：将 `time_basis` 移至表 1.1 后，表 1.2 建议定为 6 列（`序列 | 基期点位 | 期末点位 | 官方公告环比 | 点位重算环比 | 勾稽差值`），不再保留恒 `—` 列；请 `agy` 在 `plan.md` 确认。
- **D5-2（`verify_rendered_report` 联检字段）**：阶段 6 `pairs` 补充 `snapshot_generated_at`；同时确认阶段 5 `checklist` 与 `render_manifest` 核对字段是否顺带补入 `policy_events_sha256`（建议补入，实现双文件全量元信息闭合）。

---

## 5. 允许改动范围与非目标

### 允许改动路径
- 修改：`src/domains/rmb_fx/renderer.py`（仅 U-1 / U-2 / U-3 / U-4 最小改动）
- 新增：`docs/spec/unified_spec_v1_1.md`
- 补测：`tests/test_rmb_fx_renderer.py`、`tests/test_rmb_fx_policy_events.py`、`tests/test_rmb_fx_report_snapshot.py`（优先新增 `test_d5_*` 用例；若 U-2 表头变更影响既有单条表头断言，仅做精确同步并在 `report.md` 披露）
- 交接目录：`.ai/tasks/20261214-rmb-fx-d4-closure-and-spec-v1-1/`

### 明确非目标（禁止触碰）
- 禁止修改 `contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`report_snapshot.py`、`__init__.py`。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`。
- 禁止迁移金额列类型、修改 Parquet schema、触碰生产目录或 Docker 镜像。

---

## 6. 验收与治理要求

1. **负向对照**：将 `src/domains/rmb_fx/renderer.py` 回退至 `15cbccb4d673e80cd15190d0fd43fe1428ce2c56` 后，针对 U-1 / U-2 / U-3 / U-4 的回归用例须精准失败（`NEGCTL_EXIT=1`，零 collection error、零跳过）。
2. **文档与代码一致性自检**：`docs/spec/unified_spec_v1_1.md` 中引用的所有模块路径、对象名、枚举值、错码与 `RELEASE_GATE_TABLE_V1` 均须对照仓库源码核实准确，且文档内零私网 IP、零私有绝对路径、零个人邮箱或凭据令牌。
3. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
4. **测试计数与零回归**：既有 `6 / 10 / 38 / 71 / 287 / 312` 全部通过且新增用例精确计入，零跳过、零放宽断言。
5. **交付规范**：
   - `report.md` 验收表严格沿用 `plan.md` 原始 AC 编号，不合并、不重排；
   - 所有提交与文档严格脱敏，作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。