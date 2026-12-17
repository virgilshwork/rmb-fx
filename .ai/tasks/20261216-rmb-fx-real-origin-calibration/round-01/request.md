# 规划请求：真实原件实盘校准（离线归档验证与最小通用解析修复，Task D8）

- **任务 ID**：`20261216-rmb-fx-real-origin-calibration`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `a1ec01c1f4fda71feaeb42cfdc9486182b556066`（PR #22 Task D7b 合并提交）
- **任务分支与 PR 目标**：`feat/rmb-fx-real-origin-calibration` → `main`
- **起点测试基线（实际部署环境已运行并合并）**：`policy_events` 7 / `renderer` 24 / `report_snapshot` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `spec_traceability` 12 / `fx_adapter` 19 / `safe_adapter` 19 / `macro_adapter` 18 / `onoffshore_adapter` 16 / `safe_monthly` 20 / `workspace_views` 12 / `test_rmb_fx_13m_replay` 14 / `test_rmb_fx_*.py` 418 / 全量 `tests/` 443（规范 `docs/spec/unified_spec_v1_1.md` 共 661 行，附录 A 367 行：模块路径 20 / 对象与字段 32 / 枚举与常量 43 / 错码 220 / 公式与门禁 52，`suggest_appendix_updates == []`）
- **阶段与精确授权边界**：本任务为 **D8 离线真实原件实盘校准**。全部校准仅针对用户侧预先提供到**仓库之外受控只读输入目录**的真实原始归档，在纯离线隔离环境中执行。
  - **严禁**：任何外网抓取、HTTP 请求、重试或定时调度；
  - **严禁**：写入生产数据目录或生产 Canonical 目录；
  - **严禁**：重建或修改 Docker 镜像、修改 `requirements.txt` 或 `.github/workflows/ci.yml`；
  - **严禁**：修改报告层、视图层、Canonical 契约/门禁/发布层及 `RELEASE_GATE_TABLE_V1` 固定门禁条件；
  - **严禁**：将任何真实私有原件、未脱敏业务明细、凭据或个人/宿主机目录路径提交至本公有仓库；
  - **明确不构成授权**：本任务**不构成** D9（外网采集与生产落地）或 D10（定时调度）授权；
  - **前置条件**：真实原件及其输入清单与哈希须在任务执行前由用户侧提供到仓外受控只读目录；本请求不假定真实原件已存在于当前工作区。

---

## 1. 背景、仓库现状核实与目标拆分

### 1.1 当前仓库现状实核（基于 `main @ a1ec01c1`）

1. **纯合成验证现状**：Phase 1a（D1–D5）与 Phase 1b 离线开发（D6a–D6d 五个离线适配器 + D7a–D7b 只读视图与 13 月回放）已全部完成并入 `main`。核实现有测试套件可见：`tests/fixtures/rmb_fx/` 仅包含 3 份合成 JSON 夹具（`cpi_vintages.json`、`releases.json`、`safe_202610.json`，其中 `safe_202610.json` 仍使用历史字段 `currency="all"`、`scope="non_bank_private"`），而 `tests/test_rmb_fx_{fx,safe,macro,onoffshore}_adapter.py` 与 `tests/test_rmb_fx_13m_replay.py` 全部在 `tmp_path` / `tmp_path_factory` 现场生成合成样本。**尚无任何真实原始归档经过实盘解析与勾稽校准**。
2. **既有适配器能力与潜在真实格式边界（实读源码核实）**：
   - **零第三方解析依赖**：`requirements.txt` 仅含 `fastmcp==3.4.4`、`httpx>=0.27,<1.0`、`pytest>=8.0,<9.0`、`duckdb==1.5.5`，无第三方 Excel/PDF 库；现有 D6a–D6d 适配器均基于 Python 标准库，仅接受文本/HTML/CSV/JSON。若用户侧提供的真实原件含非标准库可直接解析的二进制格式，本轮**不得**增装依赖或重建镜像，须按既定受控错码或阻塞记录处理。
   - **`adapter_base.py`**：提供 `read_raw_artifact`（校验 `raw_uri`、`media_type`、`expected_raw_sha256`、`archive_root` 符号链接防逃逸、非空与 SHA-256）、`build_release_from_artifact`（三类 `AvailabilityBasis` + `gates.check_release`）、`compute_content_signature` 与 `dedup_decision`；`_validate_raw_uri` 拒绝无 `scheme://`、含空白/`..` 或含宿主机私有路径前缀的 `raw_uri`。
   - **`fx_adapter.py`**：`parse_cfets_index_announcement` 仅支持 UTF-8 解码的 HTML/TXT/JSON，且当前 `_extract_observed_date` 扫描全文全部日期并在出现超过 1 个不同日期时抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`（真实公告页面常含发布日、上月参考日或页脚日期，属重点实盘核查项）；双边汇率与日历归档接受 CSV/JSON，并与 `fx_monthly.py` 冻结规则绑定（`fx.usd_cny` / `16:30 CST closing` / `cal-cny-2026`、`fx.usd_cnh` / `17:00 HKT closing` / `cal-cnh-2026`、`cfets.rmb_index` / `cal-cfets-2026`）。
   - **`safe_adapter.py`**：`parse_safe_crossborder_archive` / `parse_safe_conversion_archive` 接受 CSV/JSON；`safe_amount_to_mn` 仅接受 `SAFE_UNIT_FACTORS` 已登记单位且当前不清洗千分位逗号；`check_safe_subitem_reconciliation` 与 `check_safe_scope_reconciliation` 默认容差 `tolerance_mn=0.01`（真实以亿元保留两位小数发布的统计表可能存在可解释的舍入尾差，须定量辨识）。
   - **`macro_adapter.py`**：`parse_macro_series_archive` / `parse_macro_observation_archive` / `parse_yield_daily_archive` / `parse_yield_calendar_archive` 接受 CSV/JSON；`_parse_finite_float` 拒绝 `%` 与 `,`；10Y 收益率冻结代码 SSOT 为 `yield.cn_10y` / `yield.us_10y`（配套 `cal-cn-bond-2026` / `cal-us-tsy-2026`），强制日频三等式并仅接受 `YIELD_PCT_UNIT_ALIASES`（`pct`/`%`/`percent`/`percentage`），禁止对 `bp` 或小数静默换算。
   - **`onoffshore_adapter.py`**：`parse_onoffshore_quote_archive` 解析单侧 `fx.price_intraday`（10 字段，不落派生价差，不接入报告层），校验显式偏移 `quote_timestamp` 与 IANA `quote_timezone` 一致（含 DST）并归一 `sampled_at_utc`；`compute_onoffshore_spread` 与 `OnOffshoreSpreadStore` 执行严格同刻 `usd_cnh - usd_cny`（`pips`）派生及同 `available_at` 异载荷 Fail-Closed、撤回/屏蔽不复活。

### 1.2 任务目标拆分

D8 **只做真实原件校准与必要的最小通用解析器修复，不新增产品功能、不改变业务口径**：

1. **Part A（校准输入清单与只读离线执行器）**：建立可复现、只读、离线的真实原件校准入口与输入清单校验门槛，确保原件前后哈希零改动、异常/缺失即 `BLOCKED`（绝不以合成样本冒充实盘）、全程脱敏不回显私有原件内容。
2. **Part B（五大族逐族实盘验收）**：在用户侧实际提供的真实原始归档（CFETS 公告/双边汇率/交易日历、SAFE 涉外收付款/银行结售汇、宏观序列与观测、中美 10Y 收益率与债市日历、同刻在岸/离岸报价）上逐族验证解析、物理/分项/三口径勾稽、单位/期间/状态机（`reported`/`withdrawn`/`suppressed`/`missing`）、同刻异载荷 Fail-Closed 与撤回不复活，并对照原件 headline 与解析值；未提供族明确标「未验证」。
3. **Part C（最小通用修复边界与交付）**：仅对 D6a–D6d 适配器做确有必要且通用的真实格式修复，每项修复配套纯合成回归测试；严格冻结其余 15 个核心/视图/报告模块与 443 条既有断言；交付脱敏校准矩阵、缺陷与差异清单、修复前后对比、按需同步规范（保持 `suggest_appendix_updates == []`）与可审计 `report.md`。

---

## 2. 核心设计要求

### 2.1 Part A：校准输入清单与只读离线执行器

1. **仓外只读输入与前置清单**：
   - 真实原始归档由用户侧提供到**仓库之外的受控只读输入目录**（容器执行时以 `:ro` 只读挂载；路径通过 CLI 参数或受控环境变量传入，代码/文档中严禁写死宿主机私有绝对路径）。
   - 任务开始前须提供对应输入清单，逐文件至少包含以下元数据：
     - `family`（所属数据族：`fx` / `safe` / `macro` / `yield` / `onoffshore` 或其子族）；
     - `file_name`（相对输入根目录的文件名，禁止 `..` 与符号链接逃逸）；
     - `byte_size`（精确字节数）；
     - `raw_sha256`（64 位小写 hex 校验和）；
     - 来源元数据（权威发布机构/脱敏来源标识、`source_url` 脱敏记录或来源说明、`availability_basis` 及对应时点字段）；
     - 期间覆盖（所覆盖的月份或起止日期范围）；
     - `source_timezone`（合法 IANA 时区，如 `Asia/Shanghai`、`America/New_York`）；
     - 接收/获取时间（带显式时区偏移的 ISO-8601 时间戳，如 `fetched_at` / `first_seen_at`）；
     - `redistribution_allowed`（显式布尔标记 `true` / `false`，标明原件是否允许再分发）。
   - 传给 `adapter_base.read_raw_artifact` 的 `raw_uri` 须使用脱敏逻辑 URI（如 `file://real-origin/<family>/<file_name>`），严格满足 `_validate_raw_uri` 约束（含合法 `scheme://`、不含 `..` 与宿主机私有绝对路径）。
2. **离线、只读、可复现执行方式**：
   - 校准执行器在 `--network none` 隔离环境中纯离线运行，只读消费仓外输入目录；
   - 校准过程中产生的临时产物（如用于只读视图/选版回放的临时 Parquet 批次、过程日志、本地核对中间文件）**仅写入独立临时输出目录**，**不要求且严禁写入生产目录或生产 Canonical 目录**，且对仓库工作区零污染。
3. **原件零改动与 Fail-Closed `BLOCKED` 红线**：
   - 执行校准前、后分别对全部输入原件计算 SHA-256 与字节数，严格断言**原件哈希零改动**；
   - 凡遇以下任一情况，立即判定该文件或整轮为 **`BLOCKED`** 并如实记录阻塞码与原因，**严禁用合成样本冒充实盘或跳过校验**：
     - 仓外输入目录不存在、不可读或清单缺失/结构非法；
     - 清单登记原件缺失、`byte_size` 不符、`raw_sha256` 不符、0 字节或发生符号链接外逃；
     - 输入清单或日志/输入元数据中检出疑似秘密、凭据、令牌或私有路径泄漏。
4. **内容保密与脱敏约束**：
   - 严禁在 stdout/stderr 持久日志、提交文件、`report.md` 或任何 PR 内容中回显、摘录或提交真实原件正文、未脱敏原始行明细、凭据或个人目录；
   - 若因核查 `redistribution_allowed=false` 材料需比对 headline，仅记录脱敏后的聚合指标、校验结论与误差量级（具体留痕格式见待决项 D8-5）。
5. **校准执行器的允许路径与依赖边界**：
   - 若实现需要新增离线校准脚本/工具模块（具体落点由 `plan.md` D8-2 定稿），须严格遵守：
     - 仅使用 Python 标准库及仓库既有适配器/只读层模块（如需通过只读 Store 做回放核验可使用既有冻结 `duckdb`），**零新增第三方依赖**；
     - **严禁 import 报告层**（`report_snapshot.py`、`renderer.py`、`policy_events.py`）；
     - **严禁任何网络 I/O**（不得导入 `httpx` / `urllib.request` / 外连 `socket`）；
     - 严禁调用已废弃的 `ViewStore.select_as_of()` 字典序择真方法。

### 2.2 Part B：五大族逐族实盘验收

按用户侧**实际提供的族**逐项执行实盘校准。**未提供真实原件的族（或子族）必须明确标注「未验证」**，不得计入通过，也不得以合成归档顶替。

#### 通用验收维度（全部已提供族必检）
1. **解析与受控错码**：解析成功，或遇到真实异常原件时抛出 `adapter_base` 既定 `AdapterError` 受控错码（无未捕获异常、无静默降级或丢行）。
2. **行数与期间覆盖**：核对解析总行数、唯一逻辑键数、期间起止覆盖范围与清单声明一致，核实每行 `source_locator` 具备物理行/记录可追溯性。
3. **状态分布核对**：统计 `reported` / `withdrawn` / `suppressed` / `missing` 分布，确认非 `reported` 行不携带数值、缺失不以 `0` 填充。
4. **单位换算与口径可追溯**：确认 `original_unit`、`conversion_basis`、单位枚举/别名白名单与原始口径一致，零静默换算。
5. **版本红线验证**：校验同刻异载荷 Fail-Closed（`AVAILABLE_AT_AMBIGUOUS` / `VERSION_ORDER_UNVERIFIED` / `CODE_ADAPTER_AMBIGUOUS_RECORD`）与撤回不复活语义；若真实原件包含多版本/修订/撤回则实盘验证，若真实原件仅有单版则如实标注「真实原件未含多版本/撤回样本（仅单版实盘验证，多版本红线由合成回归守卫）」。
6. **原件 headline vs 解析值对照**：将原件官方摘要/总计/关键公布值与解析产出（或临时只读 Store 派生值）逐项对照，输出脱敏核对结论。
7. **差异分级判定**：严格区分两类差异：
   - **可解释差异**：公布精度导致的四舍五入尾差（例如以「亿元」两位小数公布时单次四舍五入可能带来最高 `0.01 亿元 = 1 mn` 级别差值）或官方修订/统计口径说明差异——须定量记录差值与成因，**不得**为迁就尾差私自放宽适配器默认硬阈值；
   - **真实缺陷**：编码失败、表头/单位别名缺失、网页多日期误判、方向词漏匹配、期间边界误判、漏行/串行等——纳入缺陷清单并在 Part C 边界内评估最小通用修复或记录阻塞。

#### 分族专项验收点
1. **族 1：FX 族（`fx_adapter.py`，对照 `fx_monthly.py`）**：
   - **CFETS 公告**（`parse_cfets_index_announcement`）：准确提取 `observed_date`、指数点位 `value`、官方公告环比 `official_mom_pct`（正/负方向词与持平归零），确认 `quote_direction=None`、`time_basis=None`；结合临时只读回放核对点位重算环比与官方公告环比的留痕差值（`self - official`，保留符号、不设硬阈值）。
   - **双边汇率**（`parse_fx_bilateral_archive`）：`fx.usd_cny`（`16:30 CST closing`）与 `fx.usd_cnh`（`17:00 HKT closing`）的 `quote_direction`、`time_basis`、正数点位与月末观测日校验。
   - **交易日历**（`parse_trading_calendar_archive`）：`cal-cny-2026` / `cal-cnh-2026` / `cal-cfets-2026` 通过 `require_verifiable=True` 校验，覆盖窗包含全部观测月；核验 `fx_monthly.classify_provenance` 溯源分档符合预期（可核验来源归 `verifiable_source`，若使用 `first_seen` 则如实记录当前代码规则下的归档结果）。
2. **族 2：SAFE 族（`safe_adapter.py`，对照 `safe_view.py`）**：
   - **涉外收付款**（`parse_safe_crossborder_archive`）与 **银行结售汇**（`parse_safe_conversion_archive`）：仅落原始双金额列（`income_mn`/`expenditure_mn`、`settlement_mn`/`sale_mn`），不落派生净额；单位换算与 `original_unit`/`conversion_basis` 完整可追溯；
   - **三口径硬勾稽**（`check_safe_scope_reconciliation`）：对银行结售汇逐月核验 `customer + bank_self == all`（结汇与售汇双列），如实报告默认 `tolerance_mn=0.01` 下的通过率与最大绝对差值；
   - **分项总分勾稽**（`check_safe_subitem_reconciliation`）：对提供分项明细的真实报表逐月核验 `sum(children) == parent`，区分舍入尾差与分项遗漏/错行；
   - **口径隔离与 headline 对照**：确认代客（`scope="customer"`）与全口径（`scope="all"`）分离、无「净收款减净结汇」派生，并与原件总计/净额 headline 对照。
3. **族 3：宏观序列与观测族（`macro_adapter.py`，对照 `monthly.py`）**：
   - `parse_macro_series_archive`：校验 12 列元数据必填文本与四类枚举（`Frequency`/`Measure`/`Unit`/`SeasonalAdjustment`）；
   - `parse_macro_observation_archive`：在传入 `series_catalog` 下逐条验证频度期间形状（`M` 整月、`Q` 整季、`D` 三等式、`E` 生效日 `period_start == period_end`）及 `MACRO_UNIT_ALIASES` 零静默换算；
   - **1–2 月合并期**：验证 `[YYYY-01-01, YYYY-02-28/29]` 合并累计期解析准确，并通过只读 `MonthlyReport` 确认与 2 月单月位零串读；
   - **`E` 频政策利率阶梯**：验证生效日节点解析准确，配合只读 `MonthlyReport.get_step_rate` 核验两段式阶梯语义、撤回整点剔除不复活与屏蔽不回退；
   - 核对状态分布与原件 headline。
4. **族 4：中美 10Y 收益率与债市日历族（`macro_adapter.py`，对照 `yield_spread.py`）**：
   - 序列与日历版本对齐仓库冻结 SSOT：`yield.cn_10y` / `yield.us_10y` 与 `cal-cn-bond-2026` / `cal-us-tsy-2026`；
   - `parse_yield_daily_archive`：验证日频严格**三等式**（`period_start == period_end == observation_date`），拒绝月均行或非日频记录；验证单位仅接受 `YIELD_PCT_UNIT_ALIASES`（严禁 `bp` 或小数静默换算）；
   - `parse_yield_calendar_archive`：验证 `require_verifiable=True` 及观测期间日历覆盖；在临时只读 `YieldSpreadStore` 上核对共同观测日筛选、`spread_bp = (CN - US) * 100`（不跨日拼值）与原件 headline 对照。
5. **族 5：同刻在岸/离岸报价族（`onoffshore_adapter.py`）**：
   - `parse_onoffshore_quote_archive`：验证仅落单侧 `fx.price_intraday`（10 字段，不落派生价差），显式偏移 `quote_timestamp` 与 IANA `quote_timezone` 一致（含夏令时校验）并准确归一 `sampled_at_utc`；
   - `compute_onoffshore_spread` & `OnOffshoreSpreadStore`：验证严格同刻（`onshore.sampled_at_utc == offshore.sampled_at_utc`）、`cny_per_usd`、公式 `usd_cnh - usd_cny`（`pips`），错刻拒绝派生；验证同 `available_at` 异载荷 Fail-Closed（`CODE_ADAPTER_AMBIGUOUS_RECORD`）与 `withdrawn`/`suppressed` 不复活旧值；
   - 确认 `fx.price_intraday` 保持冻结边界、绝不接入报告层。

### 2.3 Part C：修复边界、回归测试与交付

1. **最小通用修复边界**：
   - 仅允许对以下 5 个 D6a–D6d 离线适配器源码做**针对真实原件通用格式问题的最小修复**：
     - `src/domains/rmb_fx/adapter_base.py`
     - `src/domains/rmb_fx/fx_adapter.py`
     - `src/domains/rmb_fx/safe_adapter.py`
     - `src/domains/rmb_fx/macro_adapter.py`
     - `src/domains/rmb_fx/onoffshore_adapter.py`
   - 禁止针对单个文件名/单月数值硬编码特判，禁止改动业务口径、单位定义、门禁硬条件或错误码既有语义。
   - **每个源码修复必须配套纯合成回归测试**：用脱敏构造的合成样本精准复现该真实格式变体并验证修复前后行为，**严禁将任何真实原件字节或业务明细提交进仓库**。
2. **严格冻结模块与越界阻塞原则**：
   - **严禁修改以下全部 15 个非适配器源码模块**：`__init__.py`、`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`workspace_views.py`、`report_snapshot.py`、`renderer.py`。
   - **严禁修改 `RELEASE_GATE_TABLE_V1` 与既有 443 条测试断言**（含 `tests/test_rmb_fx_spec_traceability.py`、`tests/fixtures/`）。
   - 若实盘校准暴露出必须改动契约、门禁、选版/视图层、报告层或新增第三方依赖方能解决的问题，**一律禁止越界修改**，仅在缺陷清单中登记为**阻塞项 / 待另案立项**。
3. **交付物清单**：
   - **脱敏校准矩阵**：逐族、逐文件汇总（`family`、匿名 `artifact_id`、`byte_size`、`raw_sha256`、期间、状态 `PASS`/`FAIL`/`BLOCKED`/`未验证`、行数、状态分布、勾稽统计、溯源档位、前后哈希零改动核验），零真实原文/明细回显；
   - **缺陷与差异清单**：按「可解释舍入/口径差异」「适配器最小通用缺陷」「需契约/门禁/报告层改动的越界阻塞项」三类分列；
   - **修复前后对比**：逐项给出修复前错码/失败现象、最小通用修复摘要、修复后校准结果及对应新增合成回归用例名（若零源码修改亦须如实写明）；
   - **条件规范同步**：仅当本轮改动了源码公开符号/常量/行号（或 `plan.md` 明确要求登记 §8.3 阶段进展）时同步更新 `docs/spec/unified_spec_v1_1.md`，且须保持 `tests/test_rmb_fx_spec_traceability.py` 12/12 全绿与 `suggest_appendix_updates(...) == []`；
   - **交接报告 `report.md`**：落于 `.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/report.md`，严格沿用 `plan.md` 原始 AC 编号对账，CI 回填仅在文末 append-only，全部文档与 diff 通过 `check_redaction` 零命中；
   - **合并方式**：经 `agy` 独立评审 `PASS` 与用户明确授权后，以 **merge commit** 合入 `main`（严禁 squash merge）。

---

## 3. 待 `plan.md` 定稿的轻量决策（D8-1 ~ D8-5）

请 `plan.md` 在不展开过度实现细节的前提下，就以下五项作出清晰定稿（若发现仓库现状与本请求表述存在任何出入，以仓库实际代码为准并在 `plan.md` 显式披露）：

- **D8-1（真实输入目录 / 清单 Schema 与 `BLOCKED` 记录规范）**：定稿仓外只读输入目录的传入约定（如 CLI 参数或环境变量名，不写死宿主机路径）、输入清单文件格式（JSON/CSV 字段表、必填项、`availability_basis` 时点元数据与 `redistribution_allowed` 布尔约定），以及遇输入目录/清单/原件缺失、哈希不符、疑似秘密或不支持的二进制格式时，校准执行器与 `report.md` 的标准 `BLOCKED` / 「未验证」记录口径。
- **D8-2（校准执行器路径与是否提交聚合脱敏结果）**：定稿离线校准执行器的落点（如独立工具脚本 `scripts/...` vs `src/domains/rmb_fx/...` 只读模块 vs 仅任务临时脚本；若落入 `src/domains/rmb_fx/` 则须纳入 `docs/spec/unified_spec_v1_1.md` 附录 A 并保证 `spec_traceability` 12/12 全绿、不导入报告层、不联网），以及聚合脱敏校准矩阵是仅内嵌于 `report.md` 还是同步产出脱敏摘要文件置于本轮 `.ai/tasks/.../round-01/` 目录。
- **D8-3（允许修复范围、通过阈值与失败处置原则）**：定稿 5 个适配器允许实施的最小通用格式修复边界（例如 UTF-8 BOM/中文编码兼容、CFETS 公告页多日期上下文消歧、千分位逗号清洗、已核实标准单位/表头别名等），明确 SAFE 分项/三口径勾稽中「可解释舍入尾差」的量化判定阈值与适配器默认 `tolerance_mn=0.01` 的关系（不私自放宽默认硬阈值），以及当实盘发现无法在适配器层解决或验证失败的问题时，仅记录缺陷/阻塞、不强行判 `PASS` 的裁决标准。
- **D8-4（无源码修改 vs 有源码修改时的测试计数与新增合成测试口径）**：定稿两种执行分支下的测试计数与负向对照口径：① 若实盘校准触发适配器修复，明确新增纯合成回归测试的放置文件（追加至对应 `tests/test_rmb_fx_*_adapter.py` 或新增 `tests/test_rmb_fx_real_origin_calibration.py`）与在 `418 / 443` 基线之上的精确叠加计数方式；② 若真实原件全部通过（或因输入 `BLOCKED`）而**未修改**任何业务源码，明确保持 `418 / 443` 基线计数（或仅叠加校准执行器自身离线单测），严禁为凑数虚增无意义用例，并确定对应的负向对照验证方式。
- **D8-5（`redistribution_allowed=false` 材料的只读读取与证据留痕方式）**：定稿对不可再分发真实原件的读取与取证规则——在不回显原文、不摘录原始行明细、不落盘明文副本、不暴露敏感业务明细的前提下，明确允许写入脱敏校准矩阵与 `report.md` 的最小证据字段集合（如 `family`、匿名 `artifact_id`、`byte_size`、`raw_sha256`、覆盖期间、行数与状态统计、解析/勾稽判定与差值量级、原件前后哈希一致结果、以及 headline 对照的通过/差值结论）。

---

## 4. 允许改动范围与明确非目标

### 4.1 允许改动路径
- **按需最小通用修复（仅当真实原件暴露通用解析缺陷时）**：
  - `src/domains/rmb_fx/adapter_base.py`
  - `src/domains/rmb_fx/fx_adapter.py`
  - `src/domains/rmb_fx/safe_adapter.py`
  - `src/domains/rmb_fx/macro_adapter.py`
  - `src/domains/rmb_fx/onoffshore_adapter.py`
- **校准执行器（路径由 `plan.md` D8-2 定稿，须离线、只读、零新增依赖、不导入报告层）**；
- **纯合成回归测试（仅追加或新增，绝不提交真实原件）**：对应 `tests/test_rmb_fx_*_adapter.py` 文件末尾追加（不改动既有断言）和/或新增 `tests/test_rmb_fx_real_origin_calibration.py`；
- **条件规范同步**：`docs/spec/unified_spec_v1_1.md`（仅当源码符号/行号变化或 `plan.md` 要求更新 §8.3 时）；
- **本轮交接目录**：`.ai/tasks/20261216-rmb-fx-real-origin-calibration/round-01/`（规划方写 `plan.md`，执行方写 `report.md` 及经 D8-2 核准的脱敏汇总，禁止回改已定稿文档）。

### 4.2 明确非目标（严格禁止触碰）
- **全部 15 个非适配器源码模块零改动**：`src/domains/rmb_fx/` 下的 `__init__.py`、`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`、`policy_events.py`、`workspace_views.py`、`report_snapshot.py`、`renderer.py`；
- **门禁与既有测试零改动**：`RELEASE_GATE_TABLE_V1`、`tests/test_rmb_fx_spec_traceability.py`、`tests/fixtures/` 及全部既有 **443 条**测试断言（尤其注意未改动的基线 `tests/test_rmb_fx_report_snapshot.py` 不得触碰）；
- **基建与历史归档零改动**：`requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 归档目录；
- **生产与外网禁区**：禁止任何外网请求/爬虫/重试/调度、禁止写生产目录或生产 Canonical、禁止提交任何真实私有原件或未脱敏数据到仓库。

---

## 5. 验收标准（AC-1 ~ AC-12）与治理要求

以下编号供 `plan.md` 与 `report.md` 严格沿用，不得重排或删改：

| AC 编号 | 验收项 | 核心核验要求 |
|---|---|---|
| **AC-1** | 授权边界与允许范围 | `git diff --name-only a1ec01c1..HEAD` 严格落在允许改动范围；15 个非适配器模块、`RELEASE_GATE_TABLE_V1`、依赖/镜像/CI、历史 `.ai/tasks/` 及生产目录零改动；无任何真实原件入库 |
| **AC-2** | 仓外只读输入与原件哈希零改动 | 真实原件由用户侧提供于仓外受控只读目录并附完整前置清单；校准前后逐文件 SHA-256 与字节数实测完全一致（零改动） |
| **AC-3** | 异常输入 Fail-Closed `BLOCKED` | 缺目录/缺清单/缺原件/哈希不符/字节数不符/符号链接外逃/检出疑似秘密时，明确输出 `BLOCKED` 原因，绝不用合成样本冒充实盘 |
| **AC-4** | 离线校准执行器边界合规 | 校准执行在 `--network none` 隔离环境可复现运行；零新增第三方依赖；不导入报告层；临时输出仅落独立临时目录，不写生产目录或生产 Canonical |
| **AC-5** | 逐族实盘验收与未提供族标注 | 全部已提供族完成解析、行数/期间覆盖、状态分布、单位可追溯、版本红线及分族专项校验（含 SAFE 三口径/分项勾稽、宏观 1–2 月与 E 频、10Y 三等式与日历、同刻价差与 Fail-Closed）；**未提供族明确标「未验证」，不得算通过** |
| **AC-6** | Headline 对照与差异分级 | 全部已提供族完成原件 headline vs 解析值脱敏对照；缺陷与差异清单严格区分「可解释舍入/口径差异」「适配器通用缺陷」「需契约/门禁/报告层改动的越界阻塞项」 |
| **AC-7** | 最小通用修复与合成回归测试 | 若有源码修复，仅限 5 个 D6a–D6d 适配器且为通用格式修复（不改业务口径）；每个修复均有对应纯合成回归测试且修复前后对比清晰；若无修复须如实声明 |
| **AC-8** | 既有测试零回归与计数精确对账 | 起点基线 `7 / 24 / 39 / 71 / 12 / 19 / 19 / 18 / 16 / 20 / 12 / 14 / 418 / 443` 全绿零跳过零放宽，并按 D8-4 口径精确对账新增测试计数 |
| **AC-9** | 负向对照独立验证 | 在独立临时目录执行负向对照（回退本轮源码修改及/或规范变更至 `a1ec01c1`，以及异常输入触发 `BLOCKED`/受控错码对照），显式捕获真实 `$?`（禁止管道掩盖），0 collection error 且精准失败 |
| **AC-10** | 条件规范同步与追踪全绿 | 若源码符号/行号或阶段记录有变更，`docs/spec/unified_spec_v1_1.md` 正文与附录 A 同步更新；`tests/test_rmb_fx_spec_traceability.py` 12/12 全绿且 `suggest_appendix_updates(...) == []` |
| **AC-11** | 公开仓库脱敏零命中 | `check_redaction` 扫描本轮 `request.md` / `plan.md` / `report.md`、`impl_diff` 及全部新增/修改文件均为 `[]`；对 `redistribution_allowed=false` 材料零正文/明细回显 |
| **AC-12** | 双绿门槛、诚实汇报与合并治理 | 严格遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；`report.md` 严格沿用 AC-1..AC-12、CI 回填仅文末 append-only；经 `agy` 独立评审 `PASS` 并获用户明确授权后，以 **merge commit** 合并至 `main`（禁 squash） |

### 关键治理铁律
1. **实事求是铁律**：只汇报真实做到、真实跑过的结果；未提供真实原件或未覆盖的场景一律明确标注「**未验证**」，**严禁编造真实原件可用性、下载方式、URL、凭据、数值或测试输出**。
2. **双绿与负向对照纪律**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）；负向对照须在独立临时目录执行并显式记录真实 `$?`（禁止管道掩盖退出码）。
3. **脱敏与公开仓库纪律**：全部新增/修改文件、`impl_diff` 以及本轮 `request.md` / `plan.md` / `report.md` 均须通过 `check_redaction` 零命中自检，作者使用规范本地标识。
4. **交付与合并纪律**：`report.md` 验收对账表必须严格沿用本轮原始 AC 编号，后续 CI/评审回填严格在文末 append-only（禁止原地改写正文表格）；合并至 `main` 须经 `agy` 独立评审 `PASS` 与用户明确授权，并保留 **merge commit**（禁止 squash merge）。
