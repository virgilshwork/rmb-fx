# 规划请求：结构化人工政策事件清单、离线月报渲染器与 2026-10 Phase 1a 端到端验收（Task D4）

- **任务 ID**：`20261214-rmb-fx-offline-renderer`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `d354475a3141725ecb41cee31d251c56148f7473`（PR #13 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-offline-renderer` → `main`
- **起点测试基线**：`test_rmb_fx_fx_monthly.py` 34 / `test_rmb_fx_monthly.py` 24 / `test_rmb_fx_parquet.py` 13 / `test_rmb_fx_report_snapshot.py` 34 / `test_rmb_fx_*.py` 267 / 全量 `tests/` 292
- **上一轮复审遗留**：无（D3 `review.md` `Must-Fix: 无`、`Suggestions: 无`）
- **路线与授权边界**：按既有裁决 `D1 → D2 → D3 → D4 → D5` 执行。本任务仅含离线业务代码与纯合成夹具验收，**不构成**任何生产目录变更、镜像重建或对外发布授权；不接入外部网络抓取，不修改生产基线。

---

## 1. 背景与规范依据

D1–D3 已补齐 FX 人民币升贬值口径与 CFETS 勾稽差值、`report.snapshot` 固定 `v1` 分级门禁（`flash` / `official` / `correction_notice`）、上游批次复验及宏观特例规则。对照《人民币汇率与外汇供求月报：统一实施规范》v1.0（§1、§2、§3.3、§4、§5、§6、§7）与宏观扩展版（§1–§4），Phase 1a 收官还缺最后三块拼图：

1. **结构化人工政策事件清单**（规范 §2、§3.3）：政策事件首期以结构化人工清单冻结（经济体、事件类型、公告日、生效日、摘要、原始来源），**绝不塞入数值观测表**，并作为冻结输入纳入报告核对与回放。
2. **只读离线月报与核对清单渲染器**（规范 §1、§3.3、§4、§5、§7）：`renderer.py` 只能消费已冻结的 `report.snapshot`（及对应冻结政策事件清单），**彻底不联网、不重选版、不写 Canonical、不修改源快照**；支持 `flash` / `official` / `correction_notice` 三档离线渲染并输出逐字节确定的 Markdown 报告与结构化核对清单。
3. **2026-10 Phase 1a 端到端合成验收**（规范 §6）：在纯离线合成夹具上跑通从批次发布 → `as_of` 截面冻结 → 上游批次复验 → 离线渲染 → 离线防篡改校验的全链路，逐条核对 2026-10 首期三大锚点、代客结售汇隔离、SAFE `verified_date_only` 11-16/11-17 边界、缺数/非本月值披露与离线重跑逐字节一致。

---

## 2. 核心目标与契约要求

### 2.1 `src/domains/rmb_fx/policy_events.py` — 结构化人工政策事件清单

1. **事件与清单数据契约（只读 `dataclass(frozen=True)`）**：
   - `PolicyEvent` 字段：
     - `event_id: str`（清单内唯一非空标识，禁止首尾空白）
     - `economy: str`（受控枚举：`CN` / `US` / `GLOBAL`）
     - `event_type: str`（受控枚举，建议 `policy_rate` / `rrr` / `fx_policy` / `fiscal` / `trade` / `forward_guidance` / `other`，由 `plan.md` 固化常量并导出）
     - `announced_date: date`（必填纯 `date`，拒收 `datetime`）
     - `effective_date: date | None`（可选纯 `date`，拒收 `datetime`）
     - `summary: str`（必填非空文本）
     - `raw_source: str`（必填非空来源说明/公告标识，不含凭据）
   - `PolicyEventsManifest` 字段：
     - `schema_version: str = "v1"`
     - `object_name: str = "report.policy_events"`
     - `report_month: date`（自然月月初，纯 `date`）
     - `events: tuple[PolicyEvent, ...]`（允许为空；构建时按 `(announced_date, economy, event_id)` 确定性排序）
     - `manifest_sha256: str`（64 位小写 hex，基于确定性 JSON 字节计算，不含墙钟时刻）
2. **门禁与离线落盘/回放**：
   - `build_policy_events_manifest(report_month, events)`：校验枚举、非空文本、日期类型、去重 `event_id`（重复直接报错），输出带 `manifest_sha256` 的不可变清单。
   - `write_policy_events_manifest(manifest, out_dir)`：暂存 `.staging-*` → 回读校验 `manifest_sha256` → 原子 `os.replace`；同路径已存在拒绝覆盖。
   - `load_policy_events_manifest(manifest_dir_or_file)`：拒读 `.staging-*`、拒符号链接外逃、校验 schema 与全部字段、重算 `manifest_sha256` 防篡改。
   - **层隔离**：明确属于报告层人工输入，绝不进入 `macro.observation` 或任何 Canonical 表。

### 2.2 `src/domains/rmb_fx/report_snapshot.py` — 政策事件清单可选绑定（向后兼容）

1. `build_report_snapshot(...)` 新增可选关键字参数 `policy_events: PolicyEventsManifest | None = None`（默认 `None`）：
   - 当 `policy_events is None` 时，**输出载荷键集合、顺序与哈希与 D3 逐字节完全一致**（`snapshot.json` 顶层维持 16 键，既有 34 条测试零回归）。
   - 当 `report_kind == "official"` 且传入 `policy_events` 时：校验类型与 `policy_events.report_month == curr_start`（不匹配报明确错码），将规范化后的事件清单及 `manifest_sha256` 嵌入 `payload["sections"]["policy_events"]`（不改变 `snapshot.json` 顶层 16 键结构），使快照 `manifest_sha256` 密码学锁定人工政策事件版本；`load_report_snapshot()` 在存在该节时同步校核内嵌 `manifest_sha256`。
   - 当 `report_kind == "flash"` 且传入 `policy_events` 时，按固定 `v1` 分级门禁跳过（与 `macro` 一致，不阻断也不写入数值结论）。
   - （若 `agy` 在 D4-1 中更倾向外置校验模式，须说明理由并在 `plan.md` 锁定唯一方案。）

### 2.3 `src/domains/rmb_fx/renderer.py` — 离线月报与核对清单渲染器

1. **只读与 Fail-Closed 红线**：
   - 入口 `render_report(snapshot_or_dir, *, policy_events=None, target_snapshot_dir=None) -> RenderedReport` 仅接受 `LoadedSnapshot` 或已冻结快照目录 `str | Path`（内部只调用 `load_report_snapshot()`）。
   - **严禁**接受 `FxStore` / `SafeStore` / `YieldSpreadStore` / `ViewStore` / `MonthlyReport`；**严禁**联网、重选版、扫父目录或写回 `snapshot_dir` / Canonical 目录。
   - 若 `snapshot_status != "ready"`、`ready_for_render is False` 或 `summary is None`，一律抛 `RenderError(CODE_RENDER_BLOCKED_SNAPSHOT, ...)` 拒绝出稿。
   - 若快照内嵌 `policy_events` 且调用方同时外传 `policy_events`，必须核对二者 `manifest_sha256` 完全一致，不一致即报 `CODE_POLICY_EVENTS_MISMATCH`。
2. **三档 `report_kind` 渲染规则**：
   - **`flash`（汇率月度速览）**：
     - 头部元信息：`report_month`（`YYYY-MM`）、`report_kind`、`v{report_version}`、`as_of`、`rules_version`、`snapshot_manifest_sha256`。
     - 汇率结果表：
       - 双边汇率（`USD/CNY`、`USD/CNH`）主展示 **人民币升贬值幅度 `rmb_appreciation_pct`**（注明升/贬/平盘及对应公式），另列原始报价变动率 `self_mom_pct` 供核对；
       - `CFETS` 正文主口径展示 **官方公告环比 `official_mom_pct`**，另列月末点位、点位重算值 `self_mom_pct` 与勾稽差值 `mom_reconciliation_diff_pp`（不标成双边人民币升幅，不硬阻断）。
     - 溯源披露：分开列示 `verifiable_source` 与 `synthetic_fixture`（存在合成夹具时显式标注）。
     - 核对清单节：汇总 `snapshot_manifest_sha256`、`inputs` 批次与 `advisories`。
   - **`official`（人民币汇率与外汇供求正式月报）**：
     - **一、汇率结果**：口径同 `flash`。
     - **二、跨境资金流（SAFE 涉外收付款）**：展示各配置项的收入、支出、净额 `net_mn`、上期净额 `base_net_mn`、金额变动 `net_change_mn`（显式标明单位及跨零使用金额变化）。
     - **三、实际换汇（SAFE 结售汇）**：显式将 **代客结售汇 (`scope="customer"`)** 作为主体单独呈现，将 **全口径 (`scope="all"`)** / 银行自身另列对照（绝不以全口径替代代客）；并包含固定合规声明「**涉外收付款含人民币，不得用净收款减净结汇估算未结汇资金**」。
     - **四、宏观基本面与中美 10Y 利差**：
       - 利差 `status == "ok"` 时展示共同观测日、中/美 10Y 收益率、利差（`bp`）及较基期共同观测日变动（`bp`）；
       - 利差 `status in ("advisory", "omitted")` 时按 `advisories` 准确呈现原因（区分日历未覆盖 `CALENDAR_UNCOVERED`、共同观测日缺报价 `OBSERVATION_MISSING` / `BASE_OBSERVATION_MISSING`、已撤回、被屏蔽、未提供 `YIELD_STORE_OMITTED`），明示“不跨日拼值、不借旧值”；
       - 宏观指标按 `display_status` 精确渲染：`reported` 展示当期值与发布版本；`pending_release` 标「**待公布**」（若有 `prior_reference`，显式注明统计期、`非本月值` 与 `不参与当月归因`）；`withdrawn` 标「**已撤回**（不复活旧值）」；`suppressed` 标「**源端屏蔽**（不补零）」；
       - 政策事件小节：逐条展示已冻结的人工政策事件（经济体、事件类型、公告日、生效日、摘要、原始来源），无事件时显式注明。
     - **五、合规声明与核对清单**：列出 `advisories`、溯源分类（`verifiable_source` / `synthetic_fixture`）、完整 `inputs` 批次清单、快照哈希与“本产物为离线草稿/核对件，不做自动因果归因，不代表自动对外发送”。
   - **`correction_notice`（不可变更正通告）**：
     - 醒目渲染受影响目标 `(target_report_month, target_report_kind, target_report_version, target_manifest_sha256)`、`reason_code`、`reason_detail`、`affected_sections` 及本通告自身元数据；
     - 显式声明「独立不可变通告，未原地修改原冻结快照，不构成新的完整月报」，**不得**输出伪完整的 1–4 节数据表。
3. **确定性产物与原子落盘 / 离线防篡改校验**：
   - `RenderedReport`（`frozen=True`）包含：`markdown: str`、`markdown_bytes: bytes`、`markdown_sha256: str`、`checklist: dict[str, Any]`、`checklist_bytes: bytes`、`checklist_sha256: str`、`render_sha256: str` 及快照标识元数据。
   - **确定性**：渲染正文 `markdown` 不得含任何墙钟当前时间；同一冻结 `snapshot_dir` 反复离线渲染得到逐字节一致的 `markdown_bytes`、`checklist_bytes` 与 `render_sha256`。
   - `write_rendered_report(rendered, out_dir)`：原子落盘至独立渲染输出目录（如 `out_dir / "report.render" / report_kind / YYYY-MM / v{N}`，含 `report.md`、`checklist.json`、`render_manifest.json`）；暂存 `.staging-*` → 回读校验哈希 → 原子 `os.replace`；同版本拒绝覆盖（`CODE_RENDER_ALREADY_EXISTS`）。
   - `verify_rendered_report(render_dir, *, snapshot_dir=None)`：拒读 `.staging-*`、拒符号链接外逃、校验三文件完整与 SHA-256 一致；传入 `snapshot_dir` 时额外核对 `snapshot_manifest_sha256` 与冻结快照一致。

### 2.4 2026-10 Phase 1a 端到端合成验收（`tests/test_rmb_fx_renderer.py`）

在纯离线 `tmp_path` 合成夹具中端到端跑通以下完整验收链（所有非锚点合成数值须在 provenance 中明标 `synthetic_fixture`，不得冒充真实官方发布）：
1. **2026-10 首期样本 + 2026-09 基期**：
   - CFETS 月末 `103.77`、官方公告环比 `+0.55%`（配 2026-09 基期点位以验证 `self_mom_pct` 与 `mom_reconciliation_diff_pp` 留痕）；
   - `USD/CNY`、`USD/CNH` 验证 `rmb_appreciation_pct` 升贬值方向在 Markdown 与 checklist 中准确呈现；
   - 银行全口径净结汇 `18,162 − 14,465 = 3,697` 亿元（`1816200.0 − 1446500.0 = 369700.0` mn）；
   - 银行代客涉外净收款 `51,330 − 46,160 = 5,170` 亿元（`5133000.0 − 4616000.0 = 517000.0` mn）；
   - 独立配置 **银行代客结售汇 (`CONVERSION / scope="customer"`)**，确认渲染正文中代客与全口径严格分离且包含禁止估算未结汇资金声明；
   - 宏观首期序列：CPI、社融存量同比（覆盖已公布 + 待公布附带 9 月 `prior_reference` 标「非本月值」）、中美 10Y 利差（覆盖正常共同观测日复算 + 缺报价/日历未覆盖的 advisory 区分披露）；
   - 冻结人工政策事件清单（含 CN/US 示例事件）并在正式月报中渲染。
2. **SAFE `verified_date_only` 2026-11-16 时点边界端到端**：
   - `published_date = 2026-11-16`（`Asia/Shanghai`、`verified_date_only` → `available_at = 2026-11-17T00:00:00+08:00`）；
   - `as_of = 2026-11-16T18:00:00+08:00`：`flash v1` 冻结 `ready` 并渲染成功；`official v1` 被阻断 `blocked`，渲染器拒出稿（`RENDER_BLOCKED_SNAPSHOT`）；
   - `as_of = 2026-11-17T00:00:00+08:00`：`official v1` 冻结 `ready`、通过 `verify_snapshot_inputs()`、渲染成功并通过 `verify_rendered_report()`。
3. **三档并存 + 离线重跑确定性 + 防篡改**：
   - 同一 2026-10 月份先后生成 `flash v1`、`official v1`、`correction_notice v1`（指向 `official v1`），目录独立、互不覆盖、原快照零修改；
   - 销毁内存 Store 后仅从冻结 `snapshot_dir` 重复渲染，断言 `markdown_bytes`、`checklist_bytes`、`render_sha256` 逐字节一致；
   - 篡改 `report.md` 或 `checklist.json` 或 `snapshot.json` 均触发精确错误码。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的设计决策

- **D4-1（政策事件清单与 `report.snapshot` 绑定方式）**：建议采用“可选嵌入 `sections["policy_events"]`（默认 `None` 零改动既有 16 键结构），同时渲染器支持核验外传清单与内嵌哈希一致”，请 `agy` 核定错码与校验细节。
- **D4-2（`checklist.json` 与 `markdown` 对 `generated_at` 的处理）**：建议 `markdown` 严格不输出 `generated_at`（只输出 `as_of`），`checklist.json` 保留 `snapshot_generated_at`（来自 `pointer.json`）以便完整审计；确保对同一冻结目录多次渲染两文件均逐字节一致。
- **D4-3（数值展示格式与精度保留）**：建议 Markdown 表格展示采用固定可读格式（如百分比保留 2 位或 4 位、金额同时标 `mn` 与折算亿元或统一 `mn`），而 `checklist.json` 保留未舍入原始有限浮点值（与 `snapshot.json` 一致，含 `-0.0` 归零），便于机器对账。请 `agy` 在 `plan.md` 固化展示精度与单位规则。
- **D4-4（`policy_events` 受控 `event_type` 枚举与日期顺序规则）**：确认 `event_type` 枚举集合，以及 `effective_date` 是否允许早于 `announced_date`（追溯生效场景）。

---

## 4. 允许改动范围与非目标

### 允许改动路径
- 新增：`src/domains/rmb_fx/policy_events.py`
- 新增：`src/domains/rmb_fx/renderer.py`
- 最小改动：`src/domains/rmb_fx/report_snapshot.py`（仅新增可选 `policy_events` 绑定与回放校验，默认 `None` 时行为零变化）
- 新增：`tests/test_rmb_fx_policy_events.py`
- 新增：`tests/test_rmb_fx_renderer.py`
- 按需追加：`tests/test_rmb_fx_report_snapshot.py`（仅追加政策事件绑定用例，禁止修改/删减既有 34 条）
- 本任务交接目录：`.ai/tasks/20261214-rmb-fx-offline-renderer/`

### 明确非目标（禁止触碰）
- 禁止修改 `contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`__init__.py`。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`（不新增第三方依赖，仅使用 Python 标准库与既有依赖）。
- 本轮不将 `E` 频阶梯利率或 1–2 月合并期强行接入 `report_snapshot.py`（留待 Phase 1b 接真源五主线指标时统一配置）。
- 不接入外网抓取、不修改生产数据目录或 Docker 镜像。

---

## 5. 验收与治理要求

1. **负向对照**：新建测试（建议命名 `test_d4_*`）在回退本任务 `src/` 改动至 `d354475a3141725ecb41cee31d251c56148f7473` 后须精准失败（`exit=1`，零 collection error、零跳过）。
2. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
3. **测试计数与零回归**：既有 267 条 `rmb_fx` 与 292 条全量测试必须全部通过，零跳过、零放宽既有断言。
4. **交付规范**：
   - `report.md` 验收表严格沿用 `plan.md` 原始 AC 编号，不合并、不重排；
   - 所有提交与交接文档严格脱敏（零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌，作者使用规范本地标识）；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。