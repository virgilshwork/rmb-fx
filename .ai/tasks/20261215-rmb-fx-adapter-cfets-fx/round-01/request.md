# 规划请求：Phase 1b 离线适配器公共底座 + CFETS/FX 离线解析适配器 + D5.1 复审 3 项收口（Task D6a）

- **任务 ID**：`20261215-rmb-fx-adapter-cfets-fx`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `e46871ebfacbd72b926a740d5bdd125d1603f69c`（PR #16 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-adapter-cfets-fx` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 7 / `test_rmb_fx_renderer.py` 20 / `test_rmb_fx_report_snapshot.py` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_spec_traceability.py` 12 / `test_rmb_fx_*.py` 311 / 全量 `tests/` 336
- **阶段与授权边界**：本任务为 **Phase 1b 首任务（D6a）**，严格限定为**纯离线本地归档文件解析 → Canonical Parquet 批次发布 → `verifiable_source` 速览闭环验收**。**严禁**任何外网 HTTP/Socket 抓取、禁止触碰生产数据目录或 Docker 镜像、不新增第三方依赖，**不构成**线上抓取或生产变更授权。

---

## 1. 背景与目标拆分

Phase 1a 离线机制、统一实施规范 v1.1（`docs/spec/unified_spec_v1_1.md`）与规范追踪 CI（`tests/test_rmb_fx_spec_traceability.py`）已全部双绿收官。进入 Phase 1b，按 `CFETS/FX（D6a）→ SAFE（D6b）→ 宏观与 10Y 利差（D6c）→ 同刻价差（D6d）` 的顺序小步推进，本轮完成三块协同工作：

1. **Part A（公共底座）**：新增 `src/domains/rmb_fx/adapter_base.py`，确立所有离线解析适配器共用的原始归档校验、`raw_sha256` 溯源、`Release` 时点构造与同文件重抓去重基础能力（供 D6a/D6b/D6c/D6d 统一复用）。
2. **Part B（CFETS/FX 离线适配器）**：新增 `src/domains/rmb_fx/fx_adapter.py`，支持离线解析归档的 CFETS 月末指数公告（HTML/纯文本/结构化 JSON）、双边汇率收盘归档（CSV/JSON）与交易日历归档（CSV/JSON），经由既有 `contracts`/`gates`/`parquet_batch` 发布标准 Parquet 批次，并在纯离线测试中首次打通 **`verifiable_source` 归类下的真实结构 `flash v1` 速览端到端闭环**（核对 2026-10 CFETS `103.77 / +0.55%` 锚点）。
3. **Part C（D5.1 复审 3 项收口 + 规范同步）**：收口 D5.1 `review.md` 登记的 3 条非阻断建议（`S-1` Windows 路径正则双重转义、`S-2` 枚举与 `require_customer_conversion` 补齐、`S-3` 校验器抗脆弱细节），并同步更新 `docs/spec/unified_spec_v1_1.md`（正文模块映射与附录 A 新增模块/对象/错码），确保规范追踪 CI 全绿。

---

## 2. 核心设计要求

### 2.1 Part A：`src/domains/rmb_fx/adapter_base.py` — 离线适配器公共底座

仅使用 Python 标准库（`hashlib`, `pathlib`, `re`, `dataclasses`, `datetime`, `zoneinfo` 等）及既有域契约模块（`contracts.py`、`gates.py`、`parquet_batch.py`）：

1. **异常与受控错码**：
   - 定义 `AdapterError(Exception)`（含 `.code` 与 `.message`）及 `CODE_ADAPTER_*` 常量（全部遵循 `UPPER_SNAKE` 规范并登记进 `unified_spec_v1_1.md` 附录 A）：
     - 原始件相关：`CODE_ADAPTER_RAW_MISSING`、`CODE_ADAPTER_RAW_EMPTY`、`CODE_ADAPTER_RAW_HASH_MISMATCH`、`CODE_ADAPTER_SYMLINK_ESCAPE`、`CODE_ADAPTER_RAW_URI_INVALID`；
     - 解析与契约相关：`CODE_ADAPTER_PARSE_FAILED`、`CODE_ADAPTER_FORMAT_UNSUPPORTED`、`CODE_ADAPTER_AMBIGUOUS_RECORD`、`CODE_ADAPTER_VALUE_INVALID`、`CODE_ADAPTER_DATE_OUT_OF_MONTH`、`CODE_ADAPTER_BASIS_MISMATCH`、`CODE_ADAPTER_RELEASE_INVALID`、`CODE_ADAPTER_DUPLICATE_RECORD`。
2. **原始归档文件读取与防篡改 (`RawArtifact` + `read_raw_artifact`)**：
   - `RawArtifact`（`frozen=True`）：`raw_uri: str`、`raw_sha256: str`（64 位小写 hex）、`byte_size: int`、`content_bytes: bytes`、`media_type: str`；
   - `read_raw_artifact(path, *, raw_uri, media_type, expected_raw_sha256=None, archive_root=None) -> RawArtifact`：
     - 若提供 `archive_root`，拦截符号链接外逃出根目录（`CODE_ADAPTER_SYMLINK_ESCAPE`）；
     - 拒绝文件缺失（`CODE_ADAPTER_RAW_MISSING`）、0 字节空文件（`CODE_ADAPTER_RAW_EMPTY`）；
     - 校验 `raw_uri` 非空且不得含本地私有绝对路径（`/home/`、`/Users/`、`C:\Users\` 等，防止把宿主机路径写进 Canonical）；
     - 若提供 `expected_raw_sha256`，实算 SHA-256 不一致即阻断（`CODE_ADAPTER_RAW_HASH_MISMATCH`）。
3. **发布元数据构造 (`build_release_from_artifact`)**：
   - 根据 `AvailabilityBasis` 精确推算 `available_at` 并通过 `gates.check_release(release)` 校验：
     - `VERIFIED_TIMESTAMP`：要求带时区 `published_at`，`available_at = published_at`；
     - `VERIFIED_DATE_ONLY`：要求纯 `date` `published_date` + 合法 IANA `source_timezone`（经 `ZoneInfo` 正确处理夏令时），自动换算源站次日 `00:00:00`；
     - `FIRST_SEEN`：要求带时区 `first_seen_at`，`available_at = first_seen_at`；
   - 任何违反 `gates.check_release`（如无时区、未知时区、非标准时间、伪造 `available_at`）统一映射为 `AdapterError(CODE_ADAPTER_RELEASE_INVALID, ...)`。
4. **同文件重抓去重辅助 (`deduplicate_by_raw_sha256` / 明确签名由 `plan.md` 定稿)**：
   - 依据规范 §5「相同文件重抓去重」原则：对同一逻辑源、相同 `raw_sha256` 且载荷一致的重复解析输入提供确定性去重判定（相同哈希但产出载荷不同一律报 `CODE_ADAPTER_AMBIGUOUS_RECORD` 阻断，绝不静默覆盖）。

### 2.2 Part B：`src/domains/rmb_fx/fx_adapter.py` — CFETS / FX 离线归档适配器

严格面向 `fx.price_month_end` 与 `ref.trading_calendar`，**严禁联网**、**严禁写死硬编码价格**：

1. **CFETS 人民币汇率指数月末公告解析 (`parse_cfets_index_announcement`)**：
   - 输入：`RawArtifact` + `release_id: str` + 目标 `report_month: date`（可选或由公告日期推导并交叉校验）；
   - 支持两种离线归档形态：
     - **公告正文（HTML / 纯文本，使用标准库 `html.parser` 去标签）**：兼容中国货币网 `bmkidxrud` 中英文月度公告常见表述（例如英文 `"As of October 30, 2026, the CFETS RMB Index stood at 103.77, up 0.55% from the end of the previous month"` / `"down 0.xx%"` / `"unchanged"`，及中文 `"截至2026年10月30日，CFETS人民币汇率指数为103.77，较上月末上涨/升值/下跌/贬值 0.55%"` / `"持平"`）；
     - **结构化归档 JSON**（如归档的接口响应 / 整理表，含 `observed_date`、`value`、`official_mom_pct`、可选 `status`）。
   - 输出：`FxPriceMonthEnd`（`series_id="cfets.rmb_index"`、`instrument_kind=InstrumentKind.INDEX_LEVEL`、`quote_direction=None`、`time_basis=None`、`official_mom_pct` 带正确正负号、`source_locator` 精确指明来源定位如 `text:line=1` / `html:text:line=2` / `json:records[0]`），并经 `gates.check_fx_price_row()` 校验通过。
   - **Fail-Closed 边界**：
     - 公告中缺失指数点位、缺失观测日、观测日不在 `report_month` 当月、同一公告出现多个互相冲突的 CFETS 指数点位、非零环比缺失涨跌方向词、指数值 `<= 0` 或非有限（`NaN`/`Inf`），一律抛明确 `AdapterError`；绝不静默补 `0.0` 或猜方向。
2. **双边汇率月末收盘归档解析 (`parse_fx_bilateral_archive`)**：
   - 支持 CSV 与 JSON 离线归档，覆盖 `fx.usd_cny`（`quote_direction=QuoteDirection.CNY_PER_USD`, `time_basis="16:30 CST closing"`）与 `fx.usd_cnh`（`quote_direction=QuoteDirection.CNY_PER_USD`, `time_basis="17:00 HKT closing"`）；
   - 强校验 `time_basis` 必须与 `fx_monthly.RULES[series_id].time_basis` 严格一致（防止把 17:00 HKT 混写进 `fx.usd_cny`，不一致报 `CODE_ADAPTER_BASIS_MISMATCH`）；
   - 强校验 `observed_date` 落入 `report_month`、无重复 `(series_id, report_month)` 行（重复报 `CODE_ADAPTER_DUPLICATE_RECORD`）、`official_mom_pct` 必为 `None`；
   - 支持解析显式 `suppressed` / `withdrawn` 状态行（此时 `value` 必须为空，符合 Canonical 状态-数值一致性门禁）；每行记录精确 `source_locator`（如 `csv:row=2` / `json:records[0]`）。
3. **交易日历归档解析 (`parse_trading_calendar_archive`)**：
   - 支持 CSV 与 JSON 离线归档，产出经校验的 `tuple[TradingCalendarEntry, ...]`；
   - 校验 `calendar_version` 非空、`series_id` 属于已登记 FX 序列、`coverage_start <= calendar_date <= coverage_end`、无重复 `(calendar_version, series_id, calendar_date)`；
   - 校验 `basis` 为非空真实出处说明（若调用方启用 `require_verifiable=True`，拒绝 `fx_monthly._GENERIC_CAL_BASIS` 及 `synthetic`/`fixture` 占位词）。
4. **标准 Parquet 批次发布封装 (`publish_fx_archive_batches`)**：
   - 串联解析结果，调用既有 `publish_parquet_batch(...)` 依次原子发布 `core.release`、`ref.trading_calendar`、`fx.price_month_end` 批次并返回各批次 `Manifest` 与目录路径；
   - 不绕过任何既有 `parquet_batch` / `gates` 校验，不新增独立存储格式。

### 2.3 Part C：D5.1 复审 3 项收口 + 规范 v1.1 同步

1. **收口 D5.1 复审 3 条建议（`tests/test_rmb_fx_spec_traceability.py`）**：
   - **S-1（Windows 路径正则双重转义）**：修复 `check_redaction` 中 Windows 用户路径正则（由匹配双反斜杠修正为匹配真实单反斜杠 `C:\Users\`），同步修正 `T-11` 自测样例并验证单反斜杠路径必被检出；
   - **S-2（枚举与门禁契约补齐）**：移除 `check_enum_contracts` 中跳过 `CORRECTION_AFFECTED_SECTIONS` 成员值的分支，并为 `RELEASE_GATE_TABLE_V1` 补充 `require_customer_conversion` 布尔断言（`flash` 为 `False`、`official` 为 `True`、`correction_notice` 为 `False`）；
   - **S-3（校验器抗脆弱打磨）**：
     - `_balanced_brackets` 改为栈匹配（精确校验 `()` / `[]` / `{}` 配型）；
     - `_split_sections` 将 `### N.M` 子节正文同时累加到父章节 `§N`（避免新增子节导致 `§N` 误报）；
     - 清理 `SEMANTIC_MARKERS` 中 2 个死键（`verifiable_source`、`pending_release`），并将未知纯中文短语回退改为显式报错而非恒真；
     - Unix 绝对路径段正则增加前导空白/标点边界（排除 `https://...` 等公网 URL 中的路径段误报），并补对应自测断言。
2. **同步更新 `docs/spec/unified_spec_v1_1.md`**：
   - 在正文模块映射（§2）及 Phase 1b 状态说明（§8）登记 `adapter_base.py` 与 `fx_adapter.py`（明示为纯离线归档解析适配器，不含外网抓取）；
   - 在附录 A 完整登记 2 个新模块、核心对象/函数入口与全部新增 `CODE_ADAPTER_*` 错码，使 `tests/test_rmb_fx_spec_traceability.py` 全量通过。

---

## 3. 端到端离线验收场景（`tests/test_rmb_fx_fx_adapter.py`）

新增纯离线测试文件 `tests/test_rmb_fx_fx_adapter.py`（全部用例命名 `test_d6a_*`，纯 `tmp_path` 或脱敏归档样例，零外网调用），必须覆盖：
1. **CFETS 中英文 HTML / 纯文本 / JSON 公告解析与 Fail-Closed 边界**：
   - 解析 2026-10 锚点公告（`2026-10-30`、`103.77`、上涨 `+0.55%`），验证 `official_mom_pct == 0.55`、`quote_direction is None`、`time_basis is None`、`source_locator` 非空；
   - 覆盖下跌（负号）、持平（`0.0`）、观测日跨月报错、缺方向词报错、多冲突值报错、非有限/非正值报错、篡改 `expected_raw_sha256` 报错、符号链接外逃报错、私有路径 `raw_uri` 拒绝。
2. **双边汇率与交易日历解析边界**：
   - `fx.usd_cny` / `fx.usd_cnh` CSV 与 JSON 往返解析；
   - 错配 `time_basis` 触发 `CODE_ADAPTER_BASIS_MISMATCH`；
   - `suppressed` / `withdrawn` 行正确解析且非空值被拒；
   - 交易日历解析与 `require_verifiable=True` 拒收占位 `basis`。
3. **同文件重抓去重**：
   - 相同 `raw_sha256` 同载荷重抓触发幂等去重；相同 `raw_sha256` 异载荷触发阻断。
4. **首个 `verifiable_source` 归类 `flash v1` 端到端闭环**：
   - 使用归档文件样本（2026-09 基期 + 2026-10 当期，CFETS 为 `103.77 / +0.55%` 锚点，双边汇率样例清晰标注为归档格式验证样本，使用真实域名 `https://www.chinamoney.com.cn/...`、逻辑 `archive://...` 与非占位日历 `basis`）经 `fx_adapter` 发布 Parquet 批次 → `FxStore` → `build_report_snapshot(report_kind="flash")` → `write_report_snapshot` → `verify_snapshot_inputs` → `render_report` → `write_rendered_report` → `verify_rendered_report`；
   - 断言：**全部 6 条 `(series_id, month)` 均落入 `provenance["verifiable_source"]`、`synthetic_fixture == []`**；渲染后的 `flash v1` Markdown **不含**合成夹具警示，准确呈现 CFETS `103.77`、`+0.55%` 与勾稽差值、双边 `rmb_appreciation_pct` 与 `time_basis`，且多次离线重跑逐字节一致。

---

## 4. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D6a-1（同文件重抓去重的接口形态）**：建议在 `adapter_base.py` 提供纯函数/轻量注册表判定（输入已有 `(raw_sha256, content_signature)` 索引与新解析结果，返回 `"new" | "deduplicated"` 或在哈希同而载荷异时抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`），不引入本地数据库状态文件；请 `agy` 核定签名。
- **D6a-2（CFETS 公告日期/月份推断规则）**：当公告正文已含观测日（如 `2026-10-30`）时，允许 `report_month` 可选（缺省按观测日所属自然月月初推导）；若显式传入 `report_month` 则强校验 `observed_date` 落在该月内，不一致抛 `CODE_ADAPTER_DATE_OUT_OF_MONTH`。
- **D6a-3（离线归档样例存放方式）**：建议直接在 `tests/test_rmb_fx_fx_adapter.py` 内通过 `tmp_path` 生成标准化归档样本文件（不污染仓库大体积二进制，也便于脱敏核查）；请 `agy` 确认。

---

## 5. 允许改动范围与非目标

### 允许改动路径
- 新增：`src/domains/rmb_fx/adapter_base.py`
- 新增：`src/domains/rmb_fx/fx_adapter.py`
- 新增：`tests/test_rmb_fx_fx_adapter.py`
- 收口修改：`tests/test_rmb_fx_spec_traceability.py`（仅收口 D5.1 复审 S-1 / S-2 / S-3 及对应自测断言）
- 同步更新：`docs/spec/unified_spec_v1_1.md`（仅同步新增 2 个模块的正文映射、Phase 1b 说明与附录 A 登记，不改既有 Phase 1a 业务口径）
- 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/`

### 明确非目标（禁止触碰）
- **禁止修改既有 14 个 `src/domains/rmb_fx/` 核心模块**（`contracts.py`, `gates.py`, `versioning.py`, `publish.py`, `parquet_batch.py`, `view.py`, `fx_monthly.py`, `safe_view.py`, `yield_spread.py`, `monthly.py`, `policy_events.py`, `report_snapshot.py`, `renderer.py`, `__init__.py` 全部零改动）。
- 禁止修改 `tests/` 下除 `test_rmb_fx_spec_traceability.py` 外的既有 22 个测试文件。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档文档、生产目录与 Docker 镜像。
- 本轮不含 SAFE（留 D6b）、宏观/10Y 利差（留 D6c）、同刻在岸/离岸价差（留 D6d）与外网在线抓取。

---

## 6. 验收与治理要求

1. **负向对照**：
   - 将 `tests/test_rmb_fx_spec_traceability.py` 与新增 `src/domains/rmb_fx/{adapter_base,fx_adapter}.py` 回退至 `e46871ebfacbd72b926a740d5bdd125d1603f69c` 状态验证：新 `test_d6a_*` 在缺失新模块时精准失败（`NEGCTL_EXIT=1`，避免顶层无保护 import 导致 collection error，或在测试体内延迟导入以确保逐条精准 failed）；且回退 `test_rmb_fx_spec_traceability.py` 的 S-1/S-2/S-3 修复后对应新增自测精准失败。
2. **规范追踪 CI 全绿**：`tests/test_rmb_fx_spec_traceability.py` 必须零错误通过（证明 16 个模块、全部新增 `CODE_ADAPTER_*` 错码与附录 A 精确对齐）。
3. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
4. **测试计数与零回归**：既有 `7 / 20 / 39 / 71 / 12 / 311 / 336` 全部通过并精确叠加新增用例，零跳过、零放宽既有断言。
5. **交付规范**：
   - `report.md` 验收表严格沿用 `plan.md` 原始 AC 编号，不合并、不重排；
   - 所有提交与文档严格脱敏（零私网 IP、零私有路径、零个人邮箱、零凭据令牌），作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。
