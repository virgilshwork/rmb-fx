# 规划请求：`report.snapshot` 分级发布门禁（`flash` / `official` / `correction_notice`）+ D1 遗留小加固（Task D2）

- **任务 ID**：`20261214-rmb-fx-tiered-release-gates`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `11505ea772a140401a9ba65b497df1443cf74ea9`
- **任务分支与 PR 目标**：`feat/rmb-fx-tiered-release-gates` → `main`
- **测试基线**：`tests/test_rmb_fx_fx_monthly.py` 33 / `tests/test_rmb_fx_report_snapshot.py` 15 / `tests/test_rmb_fx_*.py` 232 / `tests/` 257 passed
- **裁决边界**：仅用于离线代码与合成夹具测试，不构成生产变更授权；按 `D1 → D2 → D3 → D4 → D5` 顺序推进。

---

## 1. 背景与规范依据

对照《人民币汇率与外汇供求月报：统一实施规范》v1.0 §5–§6，现网 `src/domains/rmb_fx/report_snapshot.py` 存在 4 处门禁偏差，同时 D1 评审（PR #11）留有 2 项非阻塞小加固，一并在本轮收口：

1. **无法单独冻结 `flash` 速览**：规范 §5 规定 `flash v1+` 仅需 FX 三序列及月变动基准齐备；现网 `build_report_snapshot()` 强制要求 `safe_store`、`yield_store` 且 `safe_specs` 非空。
2. **默认 SAFE 规格缺少代客结售汇**：规范 §6 明确“正式月报还须实取代客结售汇，不以全口径锚点替代”；现网 `DEFAULT_SAFE_SPECS` 只有全口径结售汇与代客涉外收付款，漏了 `CONVERSION / scope="customer"`。
3. **宏观与 10Y 利差缺数错误阻断 `official`**：规范 §5 及负责人裁决明确 `official v1` 硬门禁为 **FX + SAFE（含代客结售汇）**；中美 10Y 利差与其余宏观指标为发刊可选（未公布标待公布，共同观测日缺报价或日历未覆盖分别标明原因，不阻断 `official` 发刊，但不得拼接跨日收益率、不得把旧值当本月值参与归因）。
4. **缺少 `correction_notice` 不可变更正机制**：核心数据撤回后不得原地修改已冻结快照，需追加独立 `report_kind = "correction_notice"` 指向受影响的 `(report_month, target_report_kind, target_report_version, target_manifest_sha256)`。
5. **D1 评审遗留两项小加固**：
   - `fx_monthly.py` L624 CFETS `official_mom_pct` 增加 `math.isfinite(...)` 纵深防御；
   - `test_rmb_fx_fx_monthly.py` `BASE_VALUE_ZERO` 补齐 `rmb_appreciation_formula is None` / `mom_reconciliation_diff_pp is None` 断言，`test_rmb_fx_report_snapshot.py` `D1-10` 补一组平盘输入 `7.00 → 7.00` 直接演练 `-0.0` 归零。

---

## 2. 核心目标与固定 `v1` 门禁表

**硬约束**：将以下规则写死为固定的 `v1` 门禁表，**不得**新增可在不同运行间改变发刊硬条件的动态开关。

### 2.1 分级发布门禁表（`report_kind`）

| `report_kind` | 硬必选域（缺/阻断即整份 `blocked`） | 发刊可选域（缺失不阻断，但须合规标明） | 特殊约束 |
|---|---|---|---|
| **`flash`** | **FX**（`USD/CNY`、`USD/CNH`、`CFETS` 及月变动基准） | `safe_store` / `yield_store` / `macro_store` 均允许为 `None`（不要求传、不参与阻断） | 速览与正式版独立目录、独立版本号；无 SAFE/利差/宏观时可直接冻结 `ready` 快照 |
| **`official`** | **FX + SAFE**（且 SAFE 必须包含 `CONVERSION / scope="customer"` 代客结售汇，禁止仅用全口径替代） | **中美 10Y 利差**（`yield_store` 可为 `None` 或当期不可用）；**宏观序列**（`macro_series` 可空，或当期未公布/撤回/屏蔽） | ① 未解决版本冲突（`AVAILABLE_AT_AMBIGUOUS` / `YIELD_SPREAD_AMBIGUOUS`）按规范 §5 仍须阻断 `official`；② 利差严格区分未公布/缺报价（`OBSERVATION_MISSING`）与日历未覆盖（`CALENDAR_UNCOVERED`），绝不跨日拼值；③ 宏观为 D3 预留 `display_status`（如 `pending_release`）与 `prior_reference`（`is_current_month=False`、`excluded_from_attribution=True`，本轮默认 `None`）槽位 |
| **`correction_notice`** | 目标已冻结快照引用（`target_report_month`、`target_report_kind`、`target_report_version`、`target_manifest_sha256`）+ `reason_code` + `reason_detail` + `affected_sections` | — | 不可变独立目录落盘，**绝不修改或覆盖**原已冻结快照；独立版本递增；回放时校验原快照未被改写 |

### 2.2 SAFE 默认规格补齐

- `DEFAULT_SAFE_SPECS` 升级为 3 条核心规格：
  1. `fx_conversion_customer_cny`（`CONVERSION`, `item="total"`, `scope="customer"`, `currency="CNY"` — **代客结售汇，正式月报硬必选**）
  2. `fx_conversion_all_cny`（`CONVERSION`, `item="total"`, `scope="all"`, `currency="CNY"` — 全口径锚点）
  3. `crossborder_customer_cny`（`CROSSBORDER`, `item="total"`, `scope="customer"`, `currency="CNY"` — 代客涉外收付款）
- 在 `report_kind == "official"` 下，校验 `safe_specs` 必须包含至少一条 `object_name == CONVERSION` 且 `scope == "customer"` 的规格；缺失时拒绝通过（不以全口径代替代客）。

### 2.3 上游输入批次复验

- 新增离线校验辅助函数 `verify_snapshot_inputs(loaded_or_snapshot, batch_dirs)`：逐条核对快照 `inputs`（`dataset/batch_id@manifest_sha256`）与磁盘实际批次目录清单哈希一致，缺失或篡改即抛显式 `ViewError`。

### 2.4 并入 D1 两项小加固

1. **`src/domains/rmb_fx/fx_monthly.py`（L624）**：
   - 将 `if result["official_mom_pct"] is not None:` 改为：
     `if result["official_mom_pct"] is not None and math.isfinite(result["official_mom_pct"]):`
2. **测试断言补强**：
   - `tests/test_rmb_fx_fx_monthly.py`：`BASE_VALUE_ZERO` 分支补齐 `rmb_appreciation_formula is None` 与 `mom_reconciliation_diff_pp is None` 断言，并补一条直接构造非有限 `official_mom_pct`（`NaN`）验证 `mom_reconciliation_diff_pp is None` 的纵深防御断言；
   - `tests/test_rmb_fx_report_snapshot.py`：`D1-10`（`test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields`）补一组平盘输入 `7.00 → 7.00` 直接演练 `-0.0` 归零路径。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的待决项（附建议默认值）

| 编号 | 待决项 | 建议默认值 |
|---|---|---|
| D2-1 | `report_kind` 允许集合与既有 15 条快照测试的兼容性 | 将 `report_kind` 收敛为固定枚举白名单 `("flash", "official", "correction_notice")`（禁止任意自由字符串绕过分级门禁）；对既有 `test_rmb_fx_report_snapshot.py` 中旧 `report_kind` 或仅含 2 条 SAFE 夹具的用例，在 `plan.md` 中明确最小同步改动（不放宽任何门禁，也不删减既有测试覆盖面） |
| D2-2 | 可选域非阻断提示的顶层结构 | 在 `snapshot.json` 顶层新增确定性排序列表 `advisories: list[dict[str, str]]`（结构同 `blockers`：`{section, key, code, detail}`），用于记录 `official` 下 10Y 利差缺口（区分 `OBSERVATION_MISSING` / `CALENDAR_UNCOVERED` 等）与宏观 `pending_release` / `withdrawn` / `suppressed`；`blockers` 严格仅放导致 `snapshot_status="blocked"` 的致命阻断项 |
| D2-3 | `correction_notice` 构建入口 | 新增独立函数 `build_correction_notice(...)`，产出的 `BuiltSnapshot` 复用既有 `write_report_snapshot` / `load_report_snapshot` 原子落盘与 6 阶段防篡改回放链路 |
| D2-4 | `official` 下宏观/利差“未解决版本冲突”的处理 | 按规范 §5“报告选用输入无未解决版本冲突”，`official` 遇到 `AVAILABLE_AT_AMBIGUOUS` 或 `YIELD_SPREAD_AMBIGUOUS` 时**进 `blockers` 阻断发刊**；仅缺数/未公布/日历未覆盖/撤回/屏蔽走 `advisories` 不阻断且显式标明原因 |

---

## 4. 范围、非目标与验收门槛

- **允许改动路径**：
  - `src/domains/rmb_fx/report_snapshot.py`
  - `src/domains/rmb_fx/fx_monthly.py`（仅 L624 有限性纵深防御）
  - `tests/test_rmb_fx_report_snapshot.py`
  - `tests/test_rmb_fx_fx_monthly.py`（仅补强断言 + CFETS 非有限纵深防御用例）
  - `.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/` 交接文档
- **非目标**：不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`view.py`、`monthly.py`、`safe_view.py`、`yield_spread.py`、`requirements.txt`、`.github/workflows/ci.yml`；不实现 D3 的政策利率 `E` 频两段选版或 1–2 月合并期取值（仅预留结构槽位）；不接渲染器、不碰生产数据与镜像。
- **验收要点**：
  1. 含负向对照（未修源码前新增用例失败，退出码 `1`）；
  2. **无 SAFE / 利差 / 宏观的合格 `flash`** 能正常构建、冻结落盘并离线回放（`snapshot_status == "ready"`、`ready_for_render is True`）；
  3. **缺代客结售汇（或仅提供全口径结售汇）的 `official`** 必须被阻断/拒绝；
  4. **仅缺 10Y 利差的 `official`**（分别测 `OBSERVATION_MISSING` 与 `CALENDAR_UNCOVERED`）及 **仅宏观未公布的 `official`** 仍可冻结为 `ready`，且 `advisories` 与对应 `section` 清晰标明各自真实原因，不拼跨日收益率、不把旧值当本月值；
  5. **`official` 遇到未解决版本冲突**（`YIELD_SPREAD_AMBIGUOUS` / `AVAILABLE_AT_AMBIGUOUS`）或 FX / SAFE 任一阻断时，仍严格 Fail-Closed 阻断；
  6. **`correction_notice`** 正确指向已冻结原快照并独立落盘与回放，核验原快照文件字节与 SHA-256 零修改；
  7. **`verify_snapshot_inputs()`** 正向通过，篡改上游批次清单即拒；
  8. **D1 两项小加固**全部实测通过（CFETS `NaN` 官方值不污染 `mom_reconciliation_diff_pp`、`BASE_VALUE_ZERO` 三字段 `None`、`7.00 → 7.00` 平盘 `-0.0` 归零）；
  9. 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。
  10. 执行报告规范：report.md 的验收对照表必须严格逐条沿用 plan.md 原始 AC 编号，不得自行合并或重排编号。