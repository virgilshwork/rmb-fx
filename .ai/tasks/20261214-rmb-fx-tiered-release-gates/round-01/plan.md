# Round-01 实施计划：`report.snapshot` 分级发布门禁（`flash` / `official` / `correction_notice`）+ D1 遗留小加固（Task D2）

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-tiered-release-gates` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 所属阶段 | `Task D2`（总体推进顺序：`D1 → D2 → D3 → D4 → D5`，本轮实施 `D2` 并收口 D1 评审两项非阻塞小加固） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `11505ea772a140401a9ba65b497df1443cf74ea9`（短 SHA：`11505ea`） |
| 任务分支与 PR 目标 | `feat/rmb-fx-tiered-release-gates` → `main` |
| 规划输入 HEAD | `69e1054661336e754ef23a4845d916df55036c74`（短 SHA：`69e1054`，含 `request.md`） |
| 规划方 / 执行方 | `agy` / `Hermes` |
| 规划产物 | `.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/plan.md` |
| 执行方产物 | `.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/report.md` |
| 允许修改路径 | `src/domains/rmb_fx/report_snapshot.py`、`src/domains/rmb_fx/fx_monthly.py`（仅 L623 有限性纵深防御）、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_fx_monthly.py`（仅补强断言 + CFETS 非有限纵深防御用例）、`.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/report.md` |
| 裁决边界 | 仅用于离线代码与合成夹具测试，不构成生产变更授权 |

**既有基线计数（必须沿用，不得放宽任何门禁，不得删减既有测试覆盖面）**：

| 测试范围 | 基线计数 |
|---|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 33 条 |
| `tests/test_rmb_fx_report_snapshot.py` | 15 条（`RS-01`~`RS-12` 12 条 + `D1-08`~`D1-10` 3 条） |
| `tests/test_rmb_fx_*.py` | 232 passed |
| `tests/` 全量 | 257 passed |

---

## 2. 现状基线核对

以下事实全部核对自 HEAD `69e1054` 源码与测试文件实际行号，逐条证实 `request.md` §1 五处偏差真实存在：

### 2.1 偏差 1：无法单独冻结 `flash` 速览

- `src/domains/rmb_fx/report_snapshot.py` L586–L604：`build_report_snapshot()` 将 `safe_store: SafeStore`（L593）与 `yield_store: YieldSpreadStore`（L594）声明为无默认值的必填参数，调用方无法传 `None` 或省略。
- L571–L572：`_validate_specs()` 强制校验 `if not specs: raise ViewError(CODE_SPEC_INVALID, "safe_specs 不能为空")`，不区分 `report_kind`。
- L646–L662：总装阶段无条件调用 `_collect_fx`、`_collect_safe`、`_collect_yield`、`_collect_macro`，并经 `stores: list[object] = [fx_store, safe_store, yield_store]`（L657）与 `blockers = _sort_blockers(fx_blockers + safe_blockers + yield_blockers + macro_blockers)`（L662）将四域阻断一律合入顶层 `blockers`。
- L86、L633–L635、L762–L763、L847–L850：`report_kind` 仅校验正则 `_REPORT_KIND_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")`，未收敛为固定分级白名单，允许 `"rmb_fx_monthly"` 等任意自由字符串绕过分级门禁。

### 2.2 偏差 2：`DEFAULT_SAFE_SPECS` 缺少代客结售汇

- `src/domains/rmb_fx/report_snapshot.py` L107–L112：
  ```python
  DEFAULT_SAFE_SPECS: tuple[SafeMetricSpec, ...] = (
      SafeMetricSpec(key="fx_conversion_all_cny", object_name=CONVERSION,
                     item="total", scope="all", currency="CNY"),
      SafeMetricSpec(key="crossborder_customer_cny", object_name=CROSSBORDER,
                     item="total", scope="customer", currency="CNY"),
  )
  ```
  仅含全口径结售汇（`CONVERSION, scope="all"`）与代客涉外收付款（`CROSSBORDER, scope="customer"`），缺失代客结售汇（`CONVERSION, scope="customer"`）；且 `_validate_specs()`（L556–L572）未在 `official` 下强制要求包含 `CONVERSION / scope="customer"`。
- 核对上游契约与视图支持：
  - `src/domains/rmb_fx/contracts.py` L81–L86：`Scope.CUSTOMER = "customer"`、`Scope.BANK_SELF = "bank_self"`、`Scope.ALL = "all"`；
  - `src/domains/rmb_fx/safe_view.py` L28–L37：`CROSSBORDER = "safe.crossborder_monthly"`、`CONVERSION = "safe.fx_conversion_monthly"`、`SAFE_OBJECTS = (CROSSBORDER, CONVERSION)`，阻断码为 `SAFE_OBSERVATION_MISSING`、`SAFE_OBSERVATION_WITHDRAWN`、`SAFE_OBSERVATION_SUPPRESSED`、`SAFE_PAIR_INCOMPLETE`、`SAFE_BASE_OBSERVATION_MISSING`、`SAFE_BASE_MONTH_INVALID`（L234 另有 `SAFE_AVAILABLE_AT_AMBIGUOUS`）；L253–L327 `monthly_net()` 与 `compute_net_change()` 均按 `(object_name, month, *, item, scope, currency, as_of, strict)` 独立取值，已原生支持 `CONVERSION` + `scope="customer"`。

### 2.3 偏差 3：10Y 利差与宏观缺数错误阻断 `official`

- `src/domains/rmb_fx/report_snapshot.py` L378–L415：`_collect_yield()` 调用 `yield_store.monthly_spread(..., strict=False)` 与 `yield_store.compute_spread_change(..., strict=False)`，只要 `spread_status != "ok"` 或 `change_status != "ok"` 即一律调用 `_blocker("yield_spread", "cn_us_10y", ...)` 写入 `yield_blockers`；随后在 L662–L664 进入顶层 `blockers`，直接导致 `snapshot_status = "blocked"`、`ready_for_render = False`、`summary = None`。
  - 核对 `src/domains/rmb_fx/yield_spread.py` L42–L51、L296–L620：`monthly_spread()` 与 `compute_spread_change()` 均在 `strict=False` 时返回 `spread_status`/`change_status`（`"ok"` 或 `"blocked"`）、`blocker_code`、`blocker_detail`：
    - `CALENDAR_UNCOVERED`（L307、L319、L351 → L489）：任一侧日历无行、覆盖不连续或无共同应有交易日；
    - `OBSERVATION_MISSING`（L384 → L509）：共同观测日已确定但 CN10Y 或 US10Y 截至 `as_of` 无可见报价（不借前一交易日）；基期缺失在 `compute_spread_change`（L594–L595）映射为 `BASE_OBSERVATION_MISSING`；
    - `YIELD_SPREAD_AMBIGUOUS`（L392 → L497/L504）：共同观测日最新可见时点存在多个不同载荷；
    - 其余码：`OBSERVATION_WITHDRAWN`（L71）、`OBSERVATION_SUPPRESSED`（L72）、`OBSERVATION_INVALID`（L410/L417，未知状态或非有限浮点）。
- `src/domains/rmb_fx/report_snapshot.py` L418–L452：`_collect_macro()` 调用 `MonthlyReport(macro_store).get(sid, curr_start, as_of=cutoff)`，对 `MonthlyError`（`AVAILABLE_AT_AMBIGUOUS`）及 `STATE_MISSING` / `STATE_WITHDRAWN` / `STATE_SUPPRESSED`（经 `_MACRO_BLOCKER_CODES` L80–L84 映射）全部写入 `macro_blockers`，随后合入顶层 `blockers`（L662）阻断整份快照。
  - 核对 `src/domains/rmb_fx/monthly.py` L69–L90、L101–L180：`MonthlyReport.get()` 返回 `MonthlyValue(series_id, month, as_of, state, value, release_id, available_at, source)`，四态为 `value` / `missing` / `withdrawn` / `suppressed`；同刻多不同载荷抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)`（L141–L145）。
  - 核对 `src/domains/rmb_fx/view.py` L44–L86：`ViewError(code, message)`、`BatchRef(dataset, batch_id, manifest_sha256)`、`_manifest_sha(path)`（`hashlib.sha256((Path(path) / MANIFEST_NAME).read_bytes()).hexdigest()`）。
- `src/domains/rmb_fx/report_snapshot.py` L516–L523：`_build_summary()` 的 `macro_summary[sid]` 仅含 `value`、`release_id`、`available_at`、`selection_basis` 4 键，尚无 `display_status`、`prior_reference` 槽位；L670–L689 `payload` 仅 15 个顶层键，无 `advisories`。

### 2.4 偏差 4：无 `correction_notice` 入口且无 `verify_snapshot_inputs` 复验函数

- `src/domains/rmb_fx/report_snapshot.py` L163–L179：`__all__` 仅导出 `build_report_snapshot`、`write_report_snapshot`、`load_report_snapshot`、`verify_report_layer`、`canonical_json_bytes`，不存在 `build_correction_notice` 与 `verify_snapshot_inputs`。
- `write_report_snapshot`（L746–L820）已实现 `staging → 写 snapshot.json 并回读校验 SHA-256 → 写 pointer.json 并回读 → 原子 os.replace → 同版本拒绝覆盖（SNAPSHOT_ALREADY_EXISTS）`，目录布局为 `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>`（L772–L773），天然支持按 `report_kind` 分目录、独立版本递增。
- `load_report_snapshot`（L906–L1025）已实现 6 阶段防篡改离线回放：
  1. 阶段 1（L910–L918）：`.staging-*` 拒读（`SNAPSHOT_NOT_COMMITTED`）及路径解析防循环（`SYMLINK_ESCAPE`）；
  2. 阶段 2（L920–L930）：目录/文件符号链接外逃拦截（`SYMLINK_ESCAPE`）与 `pointer.json` 存在性校验（`POINTER_MISSING`）；
  3. 阶段 3（L932–L937）：`_parse_pointer` 校验 14 必填键、类型与格式（`POINTER_INVALID` / `SYMLINK_ESCAPE`）；
  4. 阶段 4（L939–L943）：`check_as_of_order`（`AS_OF_AFTER_GENERATED`）；
  5. 阶段 5（L945–L963）：`Layer.REPORT` 与 `object_name == "report.snapshot"` 核验（`LAYER_MISMATCH`），调用 `verify_report_layer` → `gates.check_object_layer`（`contracts.py` L366–L417、`gates.py` L328–L337）；
  6. 阶段 6（L965–L1014）：`snapshot.json` 存在性（`SNAPSHOT_FILE_MISSING`）、原始字节 SHA-256 与 `pointer["manifest_sha256"]` 核验（`SNAPSHOT_HASH_MISMATCH`）、载荷身份/`input_batches`/`blockers`/`summary` 自洽校验（`SNAPSHOT_INVALID`）。
  当前阶段 6 尚无 `advisories` 结构校验，也无 `correction_notice` 目标原快照零修改复验逻辑。

### 2.5 偏差 5：D1 评审遗留两项小加固现状

- **`src/domains/rmb_fx/fx_monthly.py` L621–L625**（勘误注：`request.md` §1 行 22 与 §2.4 行 53 约略记为 L624，实际在 HEAD `69e1054` 中 `if` 判断位于 **L623**，L624–L625 为赋值语句）：
  ```python
  621:         elif current["instrument_kind"] == "index_level":
  622:             # CFETS 不标双边人民币升幅；仅在同为 ok 时留痕勾稽差值，不做硬阻断
  623:             if result["official_mom_pct"] is not None:
  624:                 result["mom_reconciliation_diff_pp"] = (
  625:                     self_mom_pct - result["official_mom_pct"])
  ```
  缺少 `math.isfinite(result["official_mom_pct"])` 防御：若底层表中被写入 `NaN`/`Inf` 的 `official_mom_pct`，`mom_reconciliation_diff_pp` 会被写入非有限值而非保持 `None`。
- **`tests/test_rmb_fx_fx_monthly.py` L1071–L1079（`D1-03` `both_zero` 分支）**：
  ```python
  1077:     res_b = both_zero.compute_mom(USDCNY, OCT, strict=False)
  1078:     assert res_b["blocker_code"] == "BASE_VALUE_ZERO", "base 与 current 同为零时报基期零"
  1079:     assert res_b["rmb_appreciation_pct"] is None
  ```
  缺少 `rmb_appreciation_formula is None` 与 `mom_reconciliation_diff_pp is None` 断言，且全文件无 CFETS 非有限 `official_mom_pct` 的纵深防御用例。
- **`tests/test_rmb_fx_report_snapshot.py` 现状（15 条用例）**：
  - `safe_fixture()`（L153–L182）仅构造 2 条 SAFE（`CONVERSION/Scope.ALL` 与 `CROSSBORDER/Scope.CUSTOMER`），缺 `CONVERSION/Scope.CUSTOMER`；
  - `build()`（L270–L279）默认传 `report_kind="rmb_fx_monthly"`；
  - `RS-01`（L285–L343）断言的是 `summary` 子集字段、`inputs` 排序与格式、以及 `mod.__all__` 成员包含，**并未对 `payload.keys()` 做顶层键集合全等断言**；
  - `RS-02`（L348–L368）测确定性哈希，无硬编码历史哈希；`RS-10`（L640–L686）测 staging 与符号链接外逃拒读；
  - `RS-05`（L451–L520）当前仍按旧门禁将 10Y 利差缺数/日历断档与宏观 `missing`/`withdrawn`/`suppressed` 断言为 `blocked`；
  - `RS-07`（L563、L584）路径断言硬编码 `"rmb_fx_monthly"`；
  - `D1-10`（L890–L917）当前仅构造 `cny=(6.70, 6.65)`、`cnh=(7.00, 7.07)`、`cfets=(96.20, 97.35)`，未包含 `7.00 → 7.00` 平盘输入以直接演练 `-0.0` 归零路径。

---

## 3. 待决项定稿（D2-1 ~ D2-4）

以下四项为最终终局裁决，执行方须严格照此实现：

### D2-1：`report_kind` 白名单与既有 15 条用例最小同步改动

- **最终裁决**：
  1. 在 `src/domains/rmb_fx/report_snapshot.py` 定义固定枚举常量并导出至 `__all__`：
     ```python
     KIND_FLASH = "flash"
     KIND_OFFICIAL = "official"
     KIND_CORRECTION_NOTICE = "correction_notice"
     ALLOWED_REPORT_KINDS: tuple[str, ...] = (
         KIND_FLASH,
         KIND_OFFICIAL,
         KIND_CORRECTION_NOTICE,
     )
     ```
  2. 三处强制校验点与错误类型/错误码：
     - `build_report_snapshot()`：校验 `isinstance(report_kind, str) and report_kind in (KIND_FLASH, KIND_OFFICIAL)`。未知 kind（含 `""`、`"   "`、`"../x"`、`".staging-a"`、`"rmb_fx_monthly"`、`"draft"`）以及误传 `"correction_notice"` 均抛出 **`ViewError(CODE_REPORT_KIND_INVALID, ...)`**（`code == "REPORT_KIND_INVALID"`）。
     - `write_report_snapshot()`：校验 `isinstance(snap.report_kind, str) and snap.report_kind in ALLOWED_REPORT_KINDS`，不符抛出 **`ViewError(CODE_REPORT_KIND_INVALID, ...)`**。
     - `load_report_snapshot()` → `_parse_pointer()`：校验 `isinstance(kind, str) and kind in ALLOWED_REPORT_KINDS`，不符抛出 **`ViewError(CODE_POINTER_INVALID, ...)`**（与 `_parse_pointer` 其余字段契约保持一致）。
  3. 既有 15 条快照用例（全部位于 `tests/test_rmb_fx_report_snapshot.py`）的**最小同步改动清单**：

| 文件与位置 | 用例/辅助函数名 | 最小改动内容 | 为何不放宽门禁、不删减覆盖面 |
|---|---|---|---|
| `tests/test_rmb_fx_report_snapshot.py` L153–L182 | `safe_fixture()`（公共夹具） | 增补 `CONVERSION / Scope.CUSTOMER` 9 月（`settlement=1200000.0, sale=1250000.0`）与 10 月（`settlement=1450000.0, sale=1150000.0`）批次并随 `store.load` 加载 | 满足 `official` 新增的代客结售汇硬门禁，反而**收紧**了夹具与默认规格覆盖 |
| `tests/test_rmb_fx_report_snapshot.py` L270–L279 | `build()`（公共辅助） | 将默认参数 `report_kind="rmb_fx_monthly"` 改为 `report_kind="official"` | 对齐白名单 `ALLOWED_REPORT_KINDS`，原有全部 `RS-*` 与 `D1-*` 用例继续走最严格的 `official` 门禁 |
| `tests/test_rmb_fx_report_snapshot.py` L412–L441 | `RS-04` `test_safe_domain_blocker_blocks_snapshot_and_clear_summary` 第 3 子组 | 独立构造的 `SafeStore` 增补 `CONVERSION / Scope.CUSTOMER` 9/10 月正常批次 | 使第 3 子组精确隔离 `SAFE_AVAILABLE_AT_AMBIGUOUS` 阻断，不与缺失代客结售汇噪音混杂；原有三组阻断与 `strict=True` 断言零删减 |
| `tests/test_rmb_fx_report_snapshot.py` L451–L520 | `RS-05` `test_yield_spread_and_macro_blockers_block_snapshot_and_clear_summary` | ① 10Y 利差 `OBSERVATION_MISSING`、`CALENDAR_UNCOVERED` 与宏观 `withdrawn`/`suppressed`/`missing` 同步断言：`snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、对应码进入 `advisories` 且不输出跨日值/旧值；② 宏观 `AVAILABLE_AT_AMBIGUOUS` 保持 `snapshot_status == "blocked"`、`summary is None`、码在 `blockers`；③ 将 `strict=True` 抛 `SNAPSHOT_BLOCKED` 断言移至 `amb_macro` | 严格同步规范 §5 分级门禁口径：6 组夹具场景与 `strict=True` 阻断测试全部保留，未删减任何测试场景，且未放宽 `AVAILABLE_AT_AMBIGUOUS` 阻断 |
| `tests/test_rmb_fx_report_snapshot.py` L563、L584 | `RS-07` `test_atomic_write_layout_immutability_and_staging_cleanup_on_failure` | 目录路径期望段 `"rmb_fx_monthly"` 同步为 `"official"` | 仅同步 `report_kind` 目录名，原子落盘、同版本不可覆盖、staging 清理断言零变更 |
| `tests/test_rmb_fx_report_snapshot.py` L890–L917 | `D1-10` `test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields` | 保留原有全部断言，末尾追加一组 `7.00 → 7.00` 平盘输入演练 `-0.0` 归零与离线回放 | 按 `request.md` §2.4 增补断言，零删减既有覆盖 |

  - 其余 11 条既有快照用例（`RS-01`、`RS-02`、`RS-03`、`RS-06`、`RS-08`、`RS-09`、`RS-10`、`RS-11`、`RS-12`、`D1-08`、`D1-09`）正文**零改动**即完整通过。
  - `tests/test_rmb_fx_contracts.py`（L59）与 `tests/test_rmb_fx_gates.py`（L312）均已使用 `report_kind="official"`，零改动。
- **依据**：`report_snapshot.py` L58 已定义 `CODE_REPORT_KIND_INVALID` 并在 L635/L763 抛 `ViewError`；取消自由字符串白名单可彻底杜绝绕过门禁，同步 6 处旧测试可保持 100% 既有覆盖面。

### D2-2：`advisories` 的顶层结构、排序规则、与 `blockers` 互斥边界及对指针与哈希的影响

- **最终裁决**：
  1. **顶层结构**：在 `snapshot.json` 顶层新增键 `"advisories": list[dict[str, str]]`，每条元素结构与 `blockers` 完全同构（固定 4 个 `str` 键）：
     ```python
     {"section": section, "key": key, "code": code, "detail": detail}
     ```
     同步在 `BuiltSnapshot` 与 `LoadedSnapshot` dataclass 末尾新增默认空元组字段 `advisories: tuple[dict[str, str], ...] = ()`（向后兼容既有位置/关键字构造）。
  2. **确定性排序规则**：对 `advisories` 按四元组 `(item["section"], item["key"], item["code"], item["detail"])` 先去重再字典序升序排序（与 `blockers` 共用 `_sort_entries()`）。
  3. **与 `blockers` 的互斥边界**：
     - `snapshot_status = STATUS_READY if not blockers else STATUS_BLOCKED`、`ready_for_render = (snapshot_status == STATUS_READY)`：`advisories` **永不**触发 `blocked`、**永不**触发 `strict=True` 抛 `CODE_SNAPSHOT_BLOCKED`、**永不**清空 `summary`。
     - **码表零重叠**：同一 `(section, key, code)` 只能路由进 `blockers` 或 `advisories` 之一（完整枚举见 D2-4），绝不双写。
     - **共存合法**：当必选域触发阻断且可选域同时存在非阻断缺口时，`blockers` 非空（导致 `snapshot_status == "blocked"`、`summary is None`），`advisories` 仍如实保留供审计排障。
     - **`flash` 与 `correction_notice`**：`advisories` 恒为空列表 `[]`（`BuiltSnapshot.advisories == ()`）。
  4. **对 `pointer.json` 与 `manifest_sha256` 的影响**：
     - `advisories` 属于 `snapshot.json` 顶层载荷，**参与** `canonical_json_bytes(payload)` 与 `manifest_sha256` 哈希计算，因此 `load_report_snapshot()` 阶段 6 SHA-256 校验自动覆盖 `advisories` 防篡改，且跨 `generated_at` / 跨加载顺序保持逐字节确定性。
     - `pointer.json` 保持既有 14 键（`_POINTER_KEYS` L89–L93）不变，`ReportSnapshot`（`contracts.py` L366–L390）零改动。
- **依据**：保持 `pointer.json` 契约稳定（不改 `contracts.py`），同时让非阻断提示进入不可变哈希闭环，防止下游静默抹除或伪造可选域缺口说明。

### D2-3：`build_correction_notice` 的完整签名、前置校验与复用 `write/load` 方式

- **最终裁决**：
  1. **新增常量与完整函数签名**（均导出至 `__all__`）：
     ```python
     CORRECTION_REASON_CODES: tuple[str, ...] = (
         "DATA_WITHDRAWN",
         "DATA_REVISED",
         "CALENDAR_CORRECTED",
         "METHODOLOGY_CORRECTED",
         "ERRATA",
     )
     CORRECTION_AFFECTED_SECTIONS: tuple[str, ...] = (
         "fx",
         "safe",
         "yield_spread",
         "macro",
         "summary",
     )

     def build_correction_notice(
         *,
         target_snapshot_dir: str | Path,
         target_manifest_sha256: str,
         report_version: int,
         rules_version: str,
         reason_code: str,
         reason_detail: str,
         affected_sections: Sequence[str],
         as_of: datetime,
         generated_at: datetime | None = None,
     ) -> BuiltSnapshot:
     ```
  2. **前置校验（按顺序执行，全部抛显式 `ViewError`）**：
     - `as_of` 必须为带时区 `datetime`（否则 `CODE_AS_OF_NAIVE`）；`gen_at = datetime.now(TZ) if generated_at is None else generated_at`，经 `check_as_of_order(as_of, gen_at)` 校验（否则 `CODE_GENERATED_AT_NAIVE` / `CODE_AS_OF_AFTER_GENERATED`）。
     - `rules_version` 非空字符串（否则 `CODE_RULES_VERSION_INVALID`）；`report_version` 为正整数且非 `bool`（否则 `CODE_REPORT_VERSION_INVALID`）。
     - `reason_code` 必须在 `CORRECTION_REASON_CODES` 白名单内（否则 `CODE_CORRECTION_INVALID`）。
     - `reason_detail` 必须为非空字符串且去首尾空白非空（否则 `CODE_CORRECTION_INVALID`）。
     - `affected_sections` 必须为非空 `Sequence[str]`（拒绝裸 `str`），每项必须在 `CORRECTION_AFFECTED_SECTIONS` 内，去重后按字典序排序（`sorted(set(...))`）；为空或含非法项抛 `CODE_CORRECTION_INVALID`。
     - `target_manifest_sha256` 必须匹配 64 位小写 hex `_SHA256_RE`（否则 `CODE_CORRECTION_TARGET_MISMATCH`）。
     - 目标快照强校验：调用 `target = load_report_snapshot(target_snapshot_dir)` 执行完整 6 阶段离线校验（目录不存在、staging、symlink 外逃、pointer 损坏、原快照 SHA 篡改均直接抛出对应 `ViewError`）；随后依次校验：
       1. `target.snapshot.report_kind in (KIND_FLASH, KIND_OFFICIAL)` 且 `target.snapshot_status == STATUS_READY`（禁止对 `correction_notice` 或 `blocked` 快照签发更正通告，否则抛 `CODE_CORRECTION_TARGET_INVALID`）；
       2. `target.snapshot.manifest_sha256 == target_manifest_sha256`（否则抛 `CODE_CORRECTION_TARGET_MISMATCH`）；
       3. `as_of >= target.snapshot.as_of`（更正通告决策时点不得早于目标快照截面，否则抛 `CODE_CORRECTION_INVALID`）。
  3. **复用 `write_report_snapshot` / `load_report_snapshot` 方式**：
     - `build_correction_notice` 返回标准 `BuiltSnapshot`（`snapshot.report_kind = "correction_notice"`、`snapshot.report_month = target.snapshot.report_month`、`snapshot.inputs = ()`、`snapshot_status = STATUS_READY`、`ready_for_render = True`、`blockers = ()`、`advisories = ()`）。
     - `write_report_snapshot(notice, out_dir)` 无需特判即可自动原子落盘至 `<out_dir>/report.snapshot/correction_notice/<YYYY-MM>/v<report_version>/`，与原快照目录完全隔离，同版本不可覆盖，零修改原快照。
     - `load_report_snapshot(snapshot_dir, *, target_snapshot_dir: str | Path | None = None)` 完整执行既有 6 阶段校验，并在阶段 6 针对 `report_kind == "correction_notice"` 追加更正通告结构核验及原快照字节与 SHA-256 零修改复验（详述见第 4.6 节）。
- **依据**：复用既有原子落盘与 6 阶段回放机制，保证不可变审计链路零分叉；载荷中仅存逻辑坐标 `(target_report_month, target_report_kind, target_report_version, target_manifest_sha256)`，不写入任何本地绝对路径，确保跨环境确定性哈希与脱敏合规。

### D2-4：`blockers` vs `advisories` 完整枚举映射表（零遗漏、互斥）

下表逐码列出四域全部结果码的唯一归属；任何未列入 `advisories` 白名单的异常码按 Fail-Closed 原则一律归入 `blockers`：

| 域（`section`） | 结果码（`code`） | 产生条件 | `flash` 归属 | `official` 归属 |
|---|---|---|---|---|
| `fx` | `CALENDAR_UNCOVERED` | FX 任一序列当期或基期日历未覆盖 | `blockers` | `blockers` |
| `fx` | `OBSERVATION_MISSING` | FX 任一序列当期应有观测日无可见报价 | `blockers` | `blockers` |
| `fx` | `BASE_OBSERVATION_MISSING` | FX 任一序列基期应有观测日无可见报价 | `blockers` | `blockers` |
| `fx` | `OBSERVATION_WITHDRAWN` | FX 任一序列基期或当期最新可见版本已撤回 | `blockers` | `blockers` |
| `fx` | `OBSERVATION_SUPPRESSED` | FX 任一序列基期或当期被源端屏蔽 | `blockers` | `blockers` |
| `fx` | `FX_BASIS_MISMATCH` | FX 报价方向/取价口径/类型不匹配或基期/当期数值非有限 | `blockers` | `blockers` |
| `fx` | `BASE_VALUE_ZERO` | FX 基期数值为 `0.0`（防止除零） | `blockers` | `blockers` |
| `fx` | `CURRENT_VALUE_ZERO` | `bilateral_rate` + `cny_per_usd` 当期数值为 `0.0`（防止升幅除零） | `blockers` | `blockers` |
| `fx` | `FX_AVAILABLE_AT_AMBIGUOUS` | FX 同一 `available_at` 存在多个不同载荷 | `blockers` | `blockers` |
| `fx` | `FLASH_BLOCKED` | `flash_report` 状态非 `ready` 但无细项的兜底码 | `blockers` | `blockers` |
| `safe` | `SAFE_OBSERVATION_MISSING` | SAFE 任一规格当期无可见观测（含代客结售汇缺失） | 不采集（跳过） | `blockers` |
| `safe` | `SAFE_BASE_OBSERVATION_MISSING` | SAFE 任一规格基期无可见观测 | 不采集（跳过） | `blockers` |
| `safe` | `SAFE_OBSERVATION_WITHDRAWN` | SAFE 任一规格当期或基期最新可见版本已撤回 | 不采集（跳过） | `blockers` |
| `safe` | `SAFE_OBSERVATION_SUPPRESSED` | SAFE 任一规格当期或基期被源端屏蔽 | 不采集（跳过） | `blockers` |
| `safe` | `SAFE_PAIR_INCOMPLETE` | SAFE 双金额列单侧缺失或非有限 | 不采集（跳过） | `blockers` |
| `safe` | `SAFE_AVAILABLE_AT_AMBIGUOUS` | SAFE 同一 `available_at` 存在多个不同载荷 | 不采集（跳过） | `blockers` |
| `yield_spread` | `YIELD_SPREAD_AMBIGUOUS` | 中美 10Y 共同观测日同刻多不同载荷（未解决版本冲突，当期或基期） | 不采集（跳过） | **`blockers`** |
| `yield_spread` | `OBSERVATION_INVALID` | 中美 10Y 出现未知状态或非有限浮点（数据损坏，当期或基期） | 不采集（跳过） | **`blockers`** |
| `yield_spread` | `YIELD_STORE_OMITTED` | `official` 调用时 `yield_store is None` | 不采集（跳过） | **`advisories`** |
| `yield_spread` | `CALENDAR_UNCOVERED` | 中美 10Y 当期或基期日历未覆盖或无共同应有交易日 | 不采集（跳过） | **`advisories`** |
| `yield_spread` | `OBSERVATION_MISSING` | 中美 10Y 当期共同观测日缺可见报价（不跨日拼值） | 不采集（跳过） | **`advisories`** |
| `yield_spread` | `BASE_OBSERVATION_MISSING` | 中美 10Y 基期共同观测日缺可见报价（当期利差可用但变动不可算） | 不采集（跳过） | **`advisories`** |
| `yield_spread` | `OBSERVATION_WITHDRAWN` | 中美 10Y 当期或基期共同观测日最新可见版本已撤回 | 不采集（跳过） | **`advisories`** |
| `yield_spread` | `OBSERVATION_SUPPRESSED` | 中美 10Y 当期或基期共同观测日被源端屏蔽 | 不采集（跳过） | **`advisories`** |
| `macro` | `AVAILABLE_AT_AMBIGUOUS` | 宏观序列同一 `available_at` 存在多个不同载荷（未解决版本冲突） | 不采集（跳过） | **`blockers`** |
| `macro` | `MACRO_OBSERVATION_INVALID` | 宏观观测状态非法或数值非有限（数据损坏） | 不采集（跳过） | **`blockers`** |
| `macro` | `MACRO_OBSERVATION_MISSING` | 宏观当期截至 `as_of` 尚未公布（`pending_release`，不借用旧值） | 不采集（跳过） | **`advisories`** |
| `macro` | `MACRO_OBSERVATION_WITHDRAWN` | 宏观当期最新可见版本已撤回（`withdrawn`，不复活旧值） | 不采集（跳过） | **`advisories`** |
| `macro` | `MACRO_OBSERVATION_SUPPRESSED` | 宏观当期被源端屏蔽（`suppressed`，不补零） | 不采集（跳过） | **`advisories`** |

- **前置参数快速失败码（均在采集前直接抛 `ViewError`，不受 `strict` 影响，不产出 `BuiltSnapshot`）**：`REPORT_MONTH_INVALID`、`BASE_MONTH_INVALID`、`AS_OF_NAIVE`、`GENERATED_AT_NAIVE`、`AS_OF_AFTER_GENERATED`、`REPORT_KIND_INVALID`、`RULES_VERSION_INVALID`、`REPORT_VERSION_INVALID`、`SPEC_INVALID`、`SAFE_CUSTOMER_CONVERSION_REQUIRED`、`INPUT_BATCH_CONFLICT`、`CORRECTION_INVALID`、`CORRECTION_TARGET_INVALID`、`CORRECTION_TARGET_MISMATCH`。
- **依据**：严格落实《统一实施规范》v1.0 §5 与 `request.md` §2.1、D2-4：未解决版本冲突与数据损坏零容忍阻断，发刊可选域缺数/日历未覆盖/撤回/屏蔽走 `advisories` 透明披露且绝不拼值或借用旧值。

---

## 4. 设计

### 4.1 固定 `v1` 门禁表数据结构与判定函数

在 `src/domains/rmb_fx/report_snapshot.py` 中以只读不可变常量固化 `v1` 门禁表，**禁止**任何可在不同运行间改变发刊硬条件的动态开关参数：

```python
from types import MappingProxyType
from typing import Mapping

KIND_FLASH = "flash"
KIND_OFFICIAL = "official"
KIND_CORRECTION_NOTICE = "correction_notice"
ALLOWED_REPORT_KINDS: tuple[str, ...] = (
    KIND_FLASH,
    KIND_OFFICIAL,
    KIND_CORRECTION_NOTICE,
)

STATUS_ADVISORY = "advisory"
STATUS_SKIPPED = "skipped"
STATUS_OMITTED = "omitted"

_YIELD_ADVISORY_CODES: frozenset[str] = frozenset({
    "YIELD_STORE_OMITTED",
    "CALENDAR_UNCOVERED",
    "OBSERVATION_MISSING",
    "BASE_OBSERVATION_MISSING",
    "OBSERVATION_WITHDRAWN",
    "OBSERVATION_SUPPRESSED",
})

_MACRO_ADVISORY_CODES: frozenset[str] = frozenset({
    "MACRO_OBSERVATION_MISSING",
    "MACRO_OBSERVATION_WITHDRAWN",
    "MACRO_OBSERVATION_SUPPRESSED",
})

@dataclass(frozen=True)
class ReleaseGatePolicy:
    """固定 v1 分级发布门禁策略（冻结常量，禁止运行期覆写）。"""

    report_kind: str
    required_domains: tuple[str, ...]
    optional_domains: tuple[str, ...]
    require_customer_conversion: bool
    allow_build_snapshot: bool


RELEASE_GATE_TABLE_V1: Mapping[str, ReleaseGatePolicy] = MappingProxyType({
    KIND_FLASH: ReleaseGatePolicy(
        report_kind=KIND_FLASH,
        required_domains=("fx",),
        optional_domains=(),
        require_customer_conversion=False,
        allow_build_snapshot=True,
    ),
    KIND_OFFICIAL: ReleaseGatePolicy(
        report_kind=KIND_OFFICIAL,
        required_domains=("fx", "safe"),
        optional_domains=("yield_spread", "macro"),
        require_customer_conversion=True,
        allow_build_snapshot=True,
    ),
    KIND_CORRECTION_NOTICE: ReleaseGatePolicy(
        report_kind=KIND_CORRECTION_NOTICE,
        required_domains=(),
        optional_domains=(),
        require_customer_conversion=False,
        allow_build_snapshot=False,
    ),
})
```

判定函数签名与精确语义（均导出至 `__all__`）：

```python
def get_release_gate(report_kind: str) -> ReleaseGatePolicy:
    """查询固定 v1 门禁策略；未知或非字符串 report_kind 抛 ViewError(CODE_REPORT_KIND_INVALID)。"""

def classify_domain_issue(report_kind: str, section: str, code: str | None) -> str:
    """判定单条域问题归属：返回 'blocker' 或 'advisory'。
    - section 在 required_domains 中 → 恒返回 'blocker'；
    - section == 'yield_spread' 且在 optional_domains 且 code in _YIELD_ADVISORY_CODES → 'advisory'；
    - section == 'macro' 且在 optional_domains 且 code in _MACRO_ADVISORY_CODES → 'advisory'；
    - 其余一切情况（含歧义码、数据损坏码、未知码）→ 恒返回 'blocker'（Fail-Closed）。
    """
```

### 4.2 `build_report_snapshot` 参数兼容策略

将 `build_report_snapshot()` 中 `safe_store` 与 `yield_store` 调整为可选关键字参数（因全部为 keyword-only 参数，既有调用方零破坏）：

```python
def build_report_snapshot(
    *,
    report_month: date,
    report_kind: str,
    report_version: int,
    rules_version: str,
    fx_store: FxStore,
    safe_store: SafeStore | None = None,
    yield_store: YieldSpreadStore | None = None,
    macro_store: ViewStore | None = None,
    base_month: date | None = None,
    as_of: datetime | None = None,
    generated_at: datetime | None = None,
    fx_series: Sequence[str] = DEFAULT_FX_SERIES,
    safe_specs: Sequence[SafeMetricSpec] = DEFAULT_SAFE_SPECS,
    yield_spec: YieldSpreadSpec = DEFAULT_YIELD_SPEC,
    macro_series: Sequence[str] = (),
    strict: bool = False,
) -> BuiltSnapshot:
```

分路径类型收窄与前置断言：

1. **公共前置**：
   - `policy = get_release_gate(report_kind)`；若 `not policy.allow_build_snapshot`（即 `report_kind == "correction_notice"`），抛 `ViewError(CODE_REPORT_KIND_INVALID, "correction_notice 必须通过 build_correction_notice() 构建")`。
   - `if not isinstance(fx_store, FxStore): raise ViewError(CODE_SPEC_INVALID, "fx_store 必须为 FxStore 实例")`。
   - 非 `None` 时的类型守卫：
     - `if safe_store is not None and not isinstance(safe_store, SafeStore): raise ViewError(CODE_SPEC_INVALID, "safe_store 必须为 SafeStore 实例或 None")`；
     - `if yield_store is not None and not isinstance(yield_store, YieldSpreadStore): raise ViewError(CODE_SPEC_INVALID, "yield_store 必须为 YieldSpreadStore 实例或 None")`；
     - `if macro_store is not None and not isinstance(macro_store, ViewStore): raise ViewError(CODE_SPEC_INVALID, "macro_store 必须为 ViewStore 实例或 None")`。
2. **`flash` 路径（`policy.required_domains == ("fx",)`, `policy.optional_domains == ()`）**：
   - 仅校验 `fx_series`（非空且全部在 `fx_monthly.RULES` 内）；不校验 `safe_specs` 非空，不要求 `safe_store` / `yield_store` / `macro_store`。
   - 仅调用 `_collect_fx(fx_store, fx_list, curr_start, base_start, cutoff)`；即使调用方附带传入了非 `None` 的 `safe_store` / `yield_store` / `macro_store`，`flash` 路径也**不采集**三域、**不将**其纳入 `inputs`/`input_batches`（`stores = [fx_store]`）、**不产生**其 `blockers` 或 `advisories`。
   - 其余三区固定写入占位结构：
     - `safe_section = {"status": STATUS_SKIPPED, "metrics": {}}`
     - `yield_section = {"status": STATUS_SKIPPED, "spec": None, "monthly_spread": None, "spread_change": None}`
     - `macro_section = {"status": STATUS_SKIPPED, "series_ids": [], "items": {}}`
   - `advisories = []`；`ready` 时 `summary = {"fx": fx_summary, "safe": None, "yield_spread": None, "macro": None}`。
3. **`official` 路径（`policy.required_domains == ("fx", "safe")`, `policy.optional_domains == ("yield_spread", "macro")`）**：
   - **缺 SAFE 处理**：`if safe_store is None: raise ViewError(CODE_SPEC_INVALID, "official 必须提供 SafeStore 实例")`（前置快速失败，不受 `strict` 影响）。
   - `yield_store` 为 `None` 时：不阻断，生成 `yield_section = {"status": STATUS_OMITTED, "spec": None, "monthly_spread": None, "spread_change": None, "reason_code": CODE_YIELD_STORE_OMITTED, "reason_detail": f"official 未提供 yield_store，{curr_start.isoformat()} 中美 10Y 利差不取值"}`，并向 `advisories` 追加一条 `CODE_YIELD_STORE_OMITTED`；`stores` 不含 `yield_store`。
   - `yield_store` 非 `None` 时：调用 `_collect_yield(...)` 并将 `yield_store` 加入 `stores`。
   - `macro_series` 非空且 `macro_store is None` 时：抛 `ViewError(CODE_SPEC_INVALID, "macro_series 非空时必须提供 macro_store")`（维持 `RS-06` 门禁）；`macro_series` 非空且 `macro_store` 非 `None` 时调用 `_collect_macro(...)` 并将 `macro_store` 加入 `stores`；`macro_series` 为空时 `macro_section = {"status": "ok", "series_ids": [], "items": {}}`，`stores` 不含 `macro_store`。

### 4.3 `DEFAULT_SAFE_SPECS` 新三元组与 `official` 代客结售汇强制校验

将 `DEFAULT_SAFE_SPECS`（L107–L112）升级为确定性 3 元组：

```python
DEFAULT_SAFE_SPECS: tuple[SafeMetricSpec, ...] = (
    SafeMetricSpec(
        key="fx_conversion_customer_cny",
        object_name=CONVERSION,
        item="total",
        scope="customer",
        currency="CNY",
    ),
    SafeMetricSpec(
        key="fx_conversion_all_cny",
        object_name=CONVERSION,
        item="total",
        scope="all",
        currency="CNY",
    ),
    SafeMetricSpec(
        key="crossborder_customer_cny",
        object_name=CROSSBORDER,
        item="total",
        scope="customer",
        currency="CNY",
    ),
)
```

`official` 代客结售汇双重硬门禁：

1. **规格校验阶段（`_validate_specs`，先于一切查询，不受 `strict` 影响）**：
   - `specs` 为空 → 抛 `ViewError(CODE_SPEC_INVALID, "safe_specs 不能为空")`（保持 `RS-06` L549 既有契约）；
   - `policy.require_customer_conversion is True` 且 `not any(s.object_name == CONVERSION and s.scope == "customer" for s in specs)` → 抛 **`ViewError(CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED, "official 的 safe_specs 必须包含代客结售汇（safe.fx_conversion_monthly / scope='customer'），禁止仅用全口径替代")`**（新增常量 `CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED = "SAFE_CUSTOMER_CONVERSION_REQUIRED"`，导出至 `__all__`）。
2. **数据采集阶段（`_collect_safe`）**：
   - 若 `safe_specs` 包含 `fx_conversion_customer_cny`，但 `safe_store` 仅加载了全口径结售汇而缺代客结售汇观测，`safe_store.monthly_net` / `compute_net_change` 返回 `SAFE_OBSERVATION_MISSING` / `SAFE_BASE_OBSERVATION_MISSING`，因 `"safe"` 属 `official` 硬必选域，直接进入 `blockers` 导致整份快照 `blocked`（`summary = None`、`strict=True` 抛 `SNAPSHOT_BLOCKED`）。

### 4.4 `advisories` 采集点与 `detail` 文案格式

`detail` 文案必须由纯业务标识、ISO 日期与规范说明组成，**严禁包含私网 IP、本地绝对路径、主机名或凭据**。

1. **利差采集点（`_collect_yield` 返回 `(section, yield_blockers, yield_advisories)`）**：
   - 对 `spread_res`（`spread_status != "ok"`）与 `change_res`（`change_status != "ok"` 且 `spread_ok or change_res["blocker_code"] != spread_res["blocker_code"]`），逐条调用 `classify_domain_issue(report_kind, "yield_spread", code)`：
     - 返回 `"blocker"` → 写入 `yield_blockers`；
     - 返回 `"advisory"` → 写入 `yield_advisories`，其 `detail` 按固定模板构造：
       - `OBSERVATION_MISSING`：`f"yield_spread {curr_start.isoformat()} 共同观测日缺可见报价（{raw_detail}）；不跨日拼值"`
       - `BASE_OBSERVATION_MISSING`：`f"yield_spread 基期 {base_start.isoformat()} 共同观测日缺可见报价（{raw_detail}）；不跨日拼值"`
       - `CALENDAR_UNCOVERED`：`f"yield_spread {curr_start.isoformat()} 日历未覆盖或无共同交易日（{raw_detail}）；不跨日拼值"`
       - `OBSERVATION_WITHDRAWN`：`f"yield_spread {curr_start.isoformat()} 共同观测日最新可见版本已撤回（{raw_detail}）；不复活旧值"`
       - `OBSERVATION_SUPPRESSED`：`f"yield_spread {curr_start.isoformat()} 共同观测日被源端屏蔽（{raw_detail}）；不补零"`
       （经核对 `yield_spread.py` L308/L320/L352/L386/L406/L596/L599，`raw_detail` 仅含 `series_id`、`calendar_version`、ISO 日期与中文说明，不含任何路径或 IP。）
   - `section["status"]` 取值：`STATUS_BLOCKED`（若 `yield_blockers` 非空） / `STATUS_ADVISORY`（若 `yield_blockers` 为空且 `yield_advisories` 非空） / `"ok"`（两者均空）。
   - `yield_store is None`（`official` 路径）：`section["status"] = STATUS_OMITTED`，并写入 `advisories`：
     `code = CODE_YIELD_STORE_OMITTED`，`detail = f"official 未提供 yield_store，{curr_start.isoformat()} 中美 10Y 利差不取值"`。
   - `summary["yield_spread"]`（`official` 路径）：保留既有 13 个字段（`yield_store is None` 时全为 `None`），并增补 `"status": yield_section.get("status")`（`"ok"` / `"advisory"` / `"omitted"`）；当利差未就绪时 `spread_pct`、`spread_bp`、`spread_change_bp` 恒为 `None`，绝不跨日拼值。

2. **宏观采集点（`_collect_macro` 返回 `(section, macro_blockers, macro_advisories)`）**：
   - `MonthlyReport(macro_store).get(sid, curr_start, as_of=cutoff)` 抛 `MonthlyError`（如 `AVAILABLE_AT_AMBIGUOUS`）→ 经 `classify_domain_issue` 归入 `macro_blockers`（`items[sid]["state"] = "ambiguous"`）。
   - `mv.state == STATE_VALUE` 且数值非有限/非实数 → `code = CODE_MACRO_OBSERVATION_INVALID` → 归入 `macro_blockers`。
   - `mv.state in (STATE_MISSING, STATE_WITHDRAWN, STATE_SUPPRESSED)` → 映射 `code = _MACRO_BLOCKER_CODES[mv.state]`，经 `classify_domain_issue` 在 `official` 下归入 `macro_advisories`，其 `detail` 按固定模板构造：
     - `STATE_MISSING`（`MACRO_OBSERVATION_MISSING`）：`f"{sid} 在 {curr_start.isoformat()} 截至 as_of 尚未公布（pending_release），不取值不借用前月旧值"`
     - `STATE_WITHDRAWN`（`MACRO_OBSERVATION_WITHDRAWN`）：`f"{sid} 在 {curr_start.isoformat()} 最新可见版本已撤回（withdrawn），不取值不复活旧值"`
     - `STATE_SUPPRESSED`（`MACRO_OBSERVATION_SUPPRESSED`）：`f"{sid} 在 {curr_start.isoformat()} 被源端屏蔽（suppressed），不取值不补零"`
   - `section["status"]` 取值：`STATUS_BLOCKED`（若 `macro_blockers` 非空） / `STATUS_ADVISORY`（若 `macro_blockers` 为空且 `macro_advisories` 非空） / `"ok"`（两者均空）。

### 4.5 宏观 D3 预留槽位（`display_status`、`prior_reference`）

- **确切位置**：`_build_summary()`（L516–L523）产出的 `summary["macro"][series_id]` 字典内，与既有 4 键平级（同时附带 `"state": item.get("state")` 反映 `mv.state`）：
  ```python
  macro_summary: dict[str, Any] = {}
  for sid, item in (macro.get("items") or {}).items():
      macro_summary[sid] = {
          "value": item.get("value"),
          "state": item.get("state"),
          "release_id": item.get("release_id"),
          "available_at": item.get("available_at"),
          "selection_basis": item.get("selection_basis"),
          # D3 预留槽位（本轮 D2 恒为 None，严禁填充）：
          # - display_status: D3 展示态（如 "pending_release"）
          # - prior_reference: D3 前期参考对象（含 is_current_month=False, excluded_from_attribution=True）
          "display_status": None,
          "prior_reference": None,
      }
  ```
- **硬约束**：本轮 D2 无论该序列为 `value`、`missing`、`withdrawn` 还是 `suppressed`，`summary["macro"][sid]["display_status"]` 与 `summary["macro"][sid]["prior_reference"]` **均恒为 `None`**，且测试 Matrix（`D2-08`）显式断言两字段均为 `None`，确保不提前混入 D3 逻辑。

### 4.6 `correction_notice` 载荷结构、`pointer`/`summary` 处理与原快照零修改回放校验

1. **`snapshot.json` 顶层键集合（精确 15 键）**：
   - **保留的 14 个公共键**（与 `flash`/`official` 完全一致）：
     `schema_version`（`"v1"`）、`object_name`（`"report.snapshot"`）、`report_month`（等于 `target_report_month` 的 `"YYYY-MM-01"`）、`report_kind`（`"correction_notice"`）、`report_version`（独立正整数版本）、`as_of`（ISO-8601 带时区）、`cutoff_source`（`"explicit as_of"`）、`rules_version`、`snapshot_status`（`"ready"`）、`ready_for_render`（`True`）、`input_batches`（`[]`）、`blockers`（`[]`）、`advisories`（`[]`）、`summary`（字典，结构与 `correction` 相同）。
   - **与普通快照的差异**：
     - 不含 `base_month`（更正通告不做两月环比计算）与 `sections`（不重算四域数据）；
     - 新增专用顶层键 `correction`（7 个必填字段）：
       ```python
       correction = {
           "target_report_month": target.snapshot.report_month.isoformat(),
           "target_report_kind": target.snapshot.report_kind,
           "target_report_version": target.snapshot.report_version,
           "target_manifest_sha256": target.snapshot.manifest_sha256,
           "reason_code": reason_code,
           "reason_detail": reason_detail.strip(),
           "affected_sections": sorted_sections,
       }
       ```
2. **`pointer.json` 与 `summary` 处理**：
   - `pointer.json` 继续使用既有 `_pointer_payload(built)` 14 键契约，`report_kind = "correction_notice"`、`inputs = []`、`snapshot_status = "ready"`、`ready_for_render = True`。
   - `payload["summary"] = dict(correction)`，确保满足 `load_report_snapshot()` 既有“就绪快照 `summary` 必须为字典且 `blockers` 为空”的不变量，并额外校验 `payload["summary"] == payload["correction"]`。
3. **回放校验原快照字节与 SHA-256 零修改的实现方式**：
   - 扩展 `load_report_snapshot` 签名（向后完全兼容）：
     ```python
     def load_report_snapshot(
         snapshot_dir: str | Path,
         *,
         target_snapshot_dir: str | Path | None = None,
     ) -> LoadedSnapshot:
     ```
   - 在阶段 6 中，当 `pointer["report_kind"] == KIND_CORRECTION_NOTICE` 时执行以下 4 步核验：
     1. 校验 `payload.get("correction")` 为字典且包含全部 7 必填键：`target_report_month`（有效月初且等于 `pointer["report_month"]`）、`target_report_kind`（属于 `(KIND_FLASH, KIND_OFFICIAL)`）、`target_report_version`（非 `bool` 正整数）、`target_manifest_sha256`（匹配 `_SHA256_RE`）、`reason_code`（属于 `CORRECTION_REASON_CODES`）、`reason_detail`（非空字符串）、`affected_sections`（非空且为已排序去重的合法节名列表）；校验 `payload.get("summary") == correction`；任一不符抛 `ViewError(CODE_SNAPSHOT_INVALID, ...)`。
     2. 定位目标快照目录 `resolved_target`：若调用方显式传 `target_snapshot_dir`，使用 `Path(target_snapshot_dir)`；否则按同根规范布局自动定位同级原快照目录：
        `resolved_dir.parent.parent.parent / correction["target_report_kind"] / correction["target_report_month"][:7] / f"v{correction['target_report_version']}"`。
     3. 调用 `target_loaded = load_report_snapshot(resolved_target)`（因 `target_report_kind` 仅允许 `"flash"` / `"official"`，不可能无限递归）：此调用对原快照执行完整 6 阶段防篡改校验，含重算原快照 `snapshot.json` 原始字节 SHA-256 并与原 `pointer.json` 核对（若原快照缺失或被改写 1 个字节，立即抛出 `POINTER_MISSING` / `SNAPSHOT_FILE_MISSING` / `SNAPSHOT_HASH_MISMATCH`）。
     4. 核对目标身份与 SHA-256 零漂移：
        - `target_loaded.snapshot.report_month.isoformat() == correction["target_report_month"]`
        - `target_loaded.snapshot.report_kind == correction["target_report_kind"]`
        - `target_loaded.snapshot.report_version == correction["target_report_version"]`
        - `target_loaded.snapshot.manifest_sha256 == correction["target_manifest_sha256"]`
        - `_sha256(target_loaded.snapshot_path.read_bytes()) == correction["target_manifest_sha256"]`
        任一不符即抛 `ViewError(CODE_CORRECTION_TARGET_MISMATCH, ...)`。

### 4.7 `verify_snapshot_inputs(loaded_or_snapshot, batch_dirs)` 设计

1. **函数签名（导出至 `__all__`）**：
   ```python
   def verify_snapshot_inputs(
       loaded_or_snapshot: LoadedSnapshot | BuiltSnapshot | ReportSnapshot,
       batch_dirs: Sequence[str | Path] | Mapping[tuple[str, str], str | Path],
   ) -> tuple[BatchRef, ...]:
   ```
2. **入参解析**：
   - `loaded_or_snapshot`：
     - `LoadedSnapshot`：取 `snap = loaded_or_snapshot.snapshot` 并校验 `verify_report_layer(snap)`；
     - `BuiltSnapshot`：取 `snap = loaded_or_snapshot.snapshot` 并校验 `verify_report_layer(snap)`；
     - `ReportSnapshot`：直接使用并校验 `verify_report_layer(snap)`；
     - 其余任何类型（含 Canonical 对象、裸 `dict`）→ 抛 `ViewError(CODE_SNAPSHOT_INVALID, "verify_snapshot_inputs 只接受 LoadedSnapshot / BuiltSnapshot / ReportSnapshot")`。
   - 解析 `snap.inputs` 中每条 `"<dataset>/<batch_id>@<manifest_sha256>"` 为 `BatchRef` 列表（校验单段非空与 64 位小写 hex，非法抛 `CODE_SNAPSHOT_INVALID`；重复 `(dataset, batch_id)` 抛 `CODE_INPUT_BATCH_CONFLICT`）；若 `snap.inputs` 为空元组（如 `correction_notice`），直接返回 `()`。
   - `batch_dirs`：
     - 拒绝单个 `str` / `Path`（抛 `CODE_INPUT_BATCH_INVALID`）；
     - 支持 `Mapping[tuple[str, str], str | Path]`（按 `(dataset, batch_id)` 精确映射）或 `Sequence[str | Path]`（显式批次目录集合，顺序无关，绝不扫描父目录自动发现）。
3. **清单哈希比对算法（先判清单哈希、再走全量批次完整性校验，确保错误码确定）**：
   - 在 `Sequence` 形态下，先逐目录读取 `manifest.json` 建索引（拒 `.staging-*`、缺清单、非法 JSON 或缺 `dataset`/`batch_id`，均抛 `CODE_INPUT_BATCH_INVALID`；同一 `(dataset, batch_id)` 对应多个不同清单哈希抛 `CODE_INPUT_BATCH_CONFLICT`）；
   - 按 `_ref_code(ref)` 升序逐条复验期望 `ref`：
     1. 找不到对应目录 → 抛 `ViewError(CODE_INPUT_BATCH_MISSING, f"缺少上游批次 {ref.dataset}/{ref.batch_id}")`；
     2. 校验目录本身及 `manifest.json` 非 `.staging-*` 且存在（否则抛 `CODE_INPUT_BATCH_INVALID`）；
     3. 若为 `Mapping` 形态，解析 `manifest.json` 核对 `dataset`/`batch_id` 与键一致（不符抛 `CODE_INPUT_BATCH_IDENTITY_MISMATCH`）；
     4. 用 `view._manifest_sha(dir_path)` 计算磁盘 `manifest.json` 的真实 SHA-256，与 `ref.manifest_sha256` 比对：不符立即抛 **`ViewError(CODE_INPUT_BATCH_HASH_MISMATCH, ...)`**；
     5. 调用 `parquet_batch.read_manifest(dir_path)` 执行全量批次完整性验证（`rows.parquet` 存在与防外逃、`data_sha256`、行数、列契约），捕获 `BatchReadError` 统一转为 **`ViewError(CODE_INPUT_BATCH_INVALID, ...)`**；再次确认 `manifest.dataset == ref.dataset and manifest.batch_id == ref.batch_id`（不符抛 `CODE_INPUT_BATCH_IDENTITY_MISMATCH`）。
   - 全部通过返回排序后的 `tuple[BatchRef, ...]`。
4. **新增错误码常量（全部导出至 `__all__`）**：
   - `CODE_INPUT_BATCH_MISSING = "INPUT_BATCH_MISSING"`
   - `CODE_INPUT_BATCH_HASH_MISMATCH = "INPUT_BATCH_HASH_MISMATCH"`
   - `CODE_INPUT_BATCH_IDENTITY_MISMATCH = "INPUT_BATCH_IDENTITY_MISMATCH"`
   - `CODE_INPUT_BATCH_INVALID = "INPUT_BATCH_INVALID"`
   - （复用既有 `CODE_INPUT_BATCH_CONFLICT = "INPUT_BATCH_CONFLICT"` 与 `CODE_SNAPSHOT_INVALID = "SNAPSHOT_INVALID"`。）

### 4.8 D1 两项小加固的精确 diff

1. **`src/domains/rmb_fx/fx_monthly.py`（L623 单行修改，`math` 已于 L15 导入）**：
   ```diff
   @@ -620,7 +620,7 @@ class FxStore:
                    result["rmb_appreciation_formula"] = FORMULA_USD_PER_CNY
            elif current["instrument_kind"] == "index_level":
                # CFETS 不标双边人民币升幅；仅在同为 ok 时留痕勾稽差值，不做硬阻断
   -            if result["official_mom_pct"] is not None:
   +            if result["official_mom_pct"] is not None and math.isfinite(result["official_mom_pct"]):
                    result["mom_reconciliation_diff_pp"] = (
                        self_mom_pct - result["official_mom_pct"])
            return result
   ```
2. **`tests/test_rmb_fx_fx_monthly.py`（L1077–L1080 `D1-03` `BASE_VALUE_ZERO` 补强断言）**：
   ```diff
   @@ -1076,6 +1076,8 @@ def test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants(tmp_path
        res_b = both_zero.compute_mom(USDCNY, OCT, strict=False)
        assert res_b["blocker_code"] == "BASE_VALUE_ZERO", "base 与 current 同为零时报基期零"
        assert res_b["rmb_appreciation_pct"] is None
   +    assert res_b["rmb_appreciation_formula"] is None
   +    assert res_b["mom_reconciliation_diff_pp"] is None
   ```
   （另在同文件末尾新增 `D2-01` 用例直接构造 CFETS `official_mom_pct = float("nan")` 与 `float("inf")` 验证 `mom_reconciliation_diff_pp is None`。）
3. **`tests/test_rmb_fx_report_snapshot.py`（L914–L917 `D1-10` 末尾追加平盘 `7.00 → 7.00` 子组）**：
   ```diff
        assert loaded.summary["fx"][CFETS]["mom_reconciliation_diff_pp"] == pytest.approx(
            (97.35 - 96.20) / 96.20 * 100.0 - 0.55)
   +
   +    flat_world = world(
   +        tmp_path / "flat",
   +        fx=_d1_fx_store(tmp_path / "flat", cny=(7.00, 7.00), cnh=(7.00, 7.00), tag="flat"),
   +    )
   +    flat_built = build(mod, flat_world, generated_at=datetime(2026, 11, 1, 9, 0, tzinfo=TZ8))
   +    assert flat_built.snapshot_status == "ready"
   +    assert b"-0.0" not in flat_built.payload_bytes
   +    assert flat_built.summary["fx"][USDCNY]["rmb_appreciation_pct"] == 0.0
   +    assert math.copysign(1.0, flat_built.summary["fx"][USDCNY]["rmb_appreciation_pct"]) == 1.0
   +    assert flat_built.summary["fx"][USDCNY]["self_mom_pct"] == 0.0
   +    flat_written = mod.write_report_snapshot(flat_built, tmp_path / "flat-reports")
   +    assert b"-0.0" not in flat_written.snapshot_path.read_bytes()
   +    flat_loaded = mod.load_report_snapshot(flat_written.snapshot_dir)
   +    assert flat_loaded.summary["fx"][USDCNY]["rmb_appreciation_pct"] == 0.0
   ```

### 4.9 兼容性影响清单与 `snapshot.json` 顶层键变化

#### 既有 15 条快照测试逐条影响评估

| 编号 | 测试函数名 | 改动后是否成立 | 同步需求 |
|---|---|---|---|
| `RS-01` | `test_build_ready_snapshot_all_four_domains_and_complete_summary` | 成立 | 仅依赖 `safe_fixture()` 与 `build()` 公共同步，正文零改动 |
| `RS-02` | `test_build_deterministic_manifest_sha256_across_rebuilds_registry_order_and_generated_at` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-03` | `test_fx_domain_blocker_blocks_snapshot_and_clears_summary` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-04` | `test_safe_domain_blocker_blocks_snapshot_and_clears_summary` | 成立 | 第 3 子组独立 `SafeStore` 补代客结售汇正常批次以隔离歧义码 |
| `RS-05` | `test_yield_spread_and_macro_blockers_block_snapshot_and_clear_summary` | 同步后成立 | 按 D2-1/D2-4 将利差缺数/断档及宏观 `missing`/`withdrawn`/`suppressed` 同步为 `ready`+`advisories`，`AVAILABLE_AT_AMBIGUOUS` 与 `strict=True` 保持 `blocked` |
| `RS-06` | `test_parameter_fast_fail_validation_unaffected_by_strict` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-07` | `test_atomic_write_layout_immutability_and_staging_cleanup_on_failure` | 成立 | L563、L584 路径段 `"rmb_fx_monthly"` 改为 `"official"` |
| `RS-08` | `test_write_blocked_snapshot_default_rejected_and_allow_blocked_audit_path` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-09` | `test_load_report_snapshot_offline_replay_and_pointer_equality` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-10` | `test_load_rejects_staging_dir_and_symlink_escape` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-11` | `test_load_rejects_tampered_snapshot_json_hash_mismatch` | 成立 | 仅依赖公共同步，正文零改动 |
| `RS-12` | `test_load_rejects_invalid_pointer_as_of_order_and_layer_mismatch` | 成立 | 仅依赖公共同步，正文零改动 |
| `D1-08` | `test_d1_snapshot_summary_fx_exposes_appreciation_and_cfets_reconciliation` | 成立 | 仅依赖公共同步，正文零改动 |
| `D1-09` | `test_d1_snapshot_current_value_zero_blocks_snapshot_fail_closed` | 成立 | 仅依赖公共同步，正文零改动 |
| `D1-10` | `test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields` | 成立 | 依赖公共同步，并按第 4.8 节追加 `7.00 → 7.00` 平盘子组 |

#### `snapshot.json` 顶层键集合精确变化

- **改动前（D1 HEAD `69e1054`，15 个顶层键）**：
  `schema_version`, `object_name`, `report_month`, `base_month`, `report_kind`, `report_version`, `as_of`, `cutoff_source`, `rules_version`, `snapshot_status`, `ready_for_render`, `input_batches`, `blockers`, `sections`, `summary`。
- **改动后 · 常规快照（`flash` / `official`，16 个顶层键，+1 `advisories`）**：
  `schema_version`, `object_name`, `report_month`, `base_month`, `report_kind`, `report_version`, `as_of`, `cutoff_source`, `rules_version`, `snapshot_status`, `ready_for_render`, `input_batches`, `blockers`, **`advisories`**, `sections`, `summary`。
- **改动后 · 更正通告（`correction_notice`，15 个顶层键，14 公共键 + 1 `correction`）**：
  `schema_version`, `object_name`, `report_month`, `report_kind`, `report_version`, `as_of`, `cutoff_source`, `rules_version`, `snapshot_status`, `ready_for_render`, `input_batches`, `blockers`, `advisories`, `summary`, **`correction`**。
- **`pointer.json` 顶层键**：保持 **14 个顶层键**不变。

#### `report_snapshot.__all__` 新增导出清单（24 项，原有导出全部保留）

`KIND_FLASH`、`KIND_OFFICIAL`、`KIND_CORRECTION_NOTICE`、`ALLOWED_REPORT_KINDS`、`STATUS_ADVISORY`、`STATUS_SKIPPED`、`STATUS_OMITTED`、`ReleaseGatePolicy`、`RELEASE_GATE_TABLE_V1`、`get_release_gate`、`classify_domain_issue`、`CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED`、`CODE_YIELD_STORE_OMITTED`、`CODE_CORRECTION_INVALID`、`CODE_CORRECTION_TARGET_INVALID`、`CODE_CORRECTION_TARGET_MISMATCH`、`CODE_INPUT_BATCH_MISSING`、`CODE_INPUT_BATCH_HASH_MISMATCH`、`CODE_INPUT_BATCH_IDENTITY_MISMATCH`、`CODE_INPUT_BATCH_INVALID`、`CORRECTION_REASON_CODES`、`CORRECTION_AFFECTED_SECTIONS`、`build_correction_notice`、`verify_snapshot_inputs`。

---

## 5. 实现步骤

执行方 `Hermes` 按以下顺序严格执行，每步完成后核对对应验证点：

1. **步骤 1（核对输入工作区）**：
   - 确认处于 `feat/rmb-fx-tiered-release-gates` 分支，基线含本 `plan.md`，工作区无未跟踪文件、未挂载生产目录。
   - 验证点：`git status --short` 干净，`git rev-parse HEAD` 含本 `plan.md`。
2. **步骤 2（先写新增测试用于负向对照，暂不改 `src/` 也不改既有测试）**：
   - 在 `tests/test_rmb_fx_fx_monthly.py` 末尾追加 `D2-01`（`test_d2_cfets_non_finite_official_mom_pct_keeps_reconciliation_diff_none`）。
   - 在 `tests/test_rmb_fx_report_snapshot.py` 末尾追加 `D2-02` ~ `D2-14` 共 `13` 条 `test_d2_*` 用例（复用 `_mod()` 延迟导入，使用独立的 `_d2_safe_fixture` 构造 3 规格 SAFE，不修改既有 15 条用例或既有 `safe_fixture`/`build`）。
   - 验证点：`pytest --collect-only -q -k test_d2_` 精确收集到 14 条用例且 0 collection error。
3. **步骤 3（执行负向对照并留存原始证据）**：
   - 在 `src/` 零修改状态下执行第 7 节负向对照命令。
   - 验证点：精确产出 **`14 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**；保存完整原始输出供 `report.md` 引用。
4. **步骤 4（修改源码：`fx_monthly.py` 与 `report_snapshot.py`）**：
   - 按第 4.8 节修改 `src/domains/rmb_fx/fx_monthly.py` L623 单行增加 `and math.isfinite(result["official_mom_pct"])`，其余行零改动。
   - 按第 3 节与第 4.1–4.7 节更新 `src/domains/rmb_fx/report_snapshot.py`：
     - 新增常量、白名单、`RELEASE_GATE_TABLE_V1`、`get_release_gate`、`classify_domain_issue`、`DEFAULT_SAFE_SPECS` 三元组及全部新增 `__all__` 导出；
     - 更新 `BuiltSnapshot` / `LoadedSnapshot` 增加 `advisories: tuple[dict[str, str], ...] = ()`；
     - 更新 `_validate_specs`、`_collect_yield`、`_collect_macro`、`_build_summary`（含 `summary["macro"][sid]` D3 预留槽位 `display_status=None`、`prior_reference=None`）与 `build_report_snapshot`（`safe_store`/`yield_store` 可选、`flash` 独立路径、`official` 硬/可选分流）；
     - 新增 `build_correction_notice` 与 `verify_snapshot_inputs`；
     - 更新 `write_report_snapshot`（白名单校验）与 `load_report_snapshot`（`_parse_pointer` 白名单、`advisories` 校验、`correction_notice` 结构与原快照零修改复验）。
   - 验证点：运行 `-k test_d2_` 全部 `14 passed`。
5. **步骤 5（同步既有快照测试与补强 D1 断言）**：
   - 按第 3 节 D2-1 最小同步清单更新 `tests/test_rmb_fx_report_snapshot.py`（`safe_fixture`、`build`、`RS-04` 第 3 子组、`RS-05`、`RS-07`）并按第 4.8 节补强 `D1-10` 平盘子组。
   - 按第 4.8 节补强 `tests/test_rmb_fx_fx_monthly.py` `D1-03` `BASE_VALUE_ZERO` 两行断言。
   - 验证点：`git diff --name-only 11505ea..HEAD` 严格落在允许路径内。
6. **步骤 6（执行三组隔离离线回归验证）**：
   - 按第 8 节记录 40 位 `local_sha` 与镜像 Python/`duckdb`/`pytest` 版本，依次运行三组 pytest。
   - 验证点：定向 `34 passed` + `28 passed`（合计 `62 passed`）、`rmb_fx` 全量 `246 passed`、`tests/` 全量 `271 passed`，全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`。
7. **步骤 7（撰写执行报告与脱敏自检）**：
   - 将实现提交 SHA、`git diff --stat`、负向对照原始输出、依赖版本、三组回归原始输出及严格沿用 `AC-1` ~ `AC-11` 原始编号的验收对照表写入 `.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/report.md`；核对无私网 IP、私有绝对路径、个人邮箱或凭据；提交身份使用 `hermes <hermes@local>`。

---

## 6. 测试矩阵

### 6.1 数量与期望计数汇总（四组计数自洽核对）

本轮新增 **`N = 14`** 条纯合成离线用例，其中 `X = 1`（`tests/test_rmb_fx_fx_monthly.py`）、`Y = 13`（`tests/test_rmb_fx_report_snapshot.py`），`X + Y = 1 + 13 = 14 = N`：

| 测试集 | 基线数 | 新增数 | 期望通过数 | 退出码 |
|---|---:|---:|---:|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 33 | `+1`（`X`） | **34 passed** | `0` |
| `tests/test_rmb_fx_report_snapshot.py` | 15 | `+13`（`Y`） | **28 passed** | `0` |
| 定向合计（上述两文件） | 48 | `+14`（`N`） | **62 passed** | `0` |
| `tests/test_rmb_fx_*.py` | 232 | `+14`（`N`） | **246 passed** | `0` |
| `tests/` 全量 | 257 | `+14`（`N`） | **271 passed** | `0` |
| 负向对照（未修源码，`-k test_d2_`） | — | `14`（`N`） | **14 failed**（`0 passed`、`0 skipped`、`0 errors`） | `1` |

### 6.2 逐条用例清单（`D2-01` ~ `D2-14`）

| 编号 | 文件与测试函数名 | 夹具要点 | 断言要点 | 对应 AC |
|---|---|---|---|---|
| `D2-01` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d2_cfets_non_finite_official_mom_pct_keeps_reconciliation_diff_none` | 加载 CFETS 9 月 `103.20` 与 10 月 `103.77`（`official_mom_pct=0.55`），再通过 DuckDB `UPDATE fx_obs SET official_mom_pct = ?` 分别注入 `float("nan")` 与 `float("inf")` | 两组均 `mom_status == "ok"`、`self_mom_pct == pytest.approx((103.77 - 103.20) / 103.20 * 100.0)`、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp is None` | `AC-9` |
| `D2-02` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_report_kind_whitelist_and_fixed_v1_gate_table` | 检查 `ALLOWED_REPORT_KINDS` 与 `RELEASE_GATE_TABLE_V1`；以 `"rmb_fx_monthly"`、`"draft"`、`"correction_notice"` 调用 `build_report_snapshot`；构造篡改 `report_kind="rmb_fx_monthly"` 的 `pointer.json` 尝试回放 | `ALLOWED_REPORT_KINDS == ("flash", "official", "correction_notice")`；`RELEASE_GATE_TABLE_V1` 修改抛 `TypeError`；三类非法/错入口 kind 均抛 `ViewError("REPORT_KIND_INVALID")`；篡改 pointer 回放抛 `ViewError("POINTER_INVALID")` | `AC-1`, `AC-3` |
| `D2-03` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_flash_ready_without_safe_yield_macro_and_offline_replay` | 仅提供合格 `fx_fixture`，省略 `safe_store`/`yield_store`/`macro_store` 构建 `flash` v1 并落盘，删除 FX 源目录后离线回放；同 `out` 再落盘同月 `official` v1 | `flash` `snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、`advisories == ()`、`summary["safe"] is None`、`summary["yield_spread"] is None`、`summary["macro"] is None`、`sections["safe"]["status"] == "skipped"`；落盘目录为 `report.snapshot/flash/2026-10/v1` 与 `official/2026-10/v1` 互不冲突；离线回放 `loaded.payload == built.payload` | `AC-3` |
| `D2-04` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_flash_blocks_on_fx_failure_and_ignores_broken_optional_stores` | (a) `fx_fixture(sep_cfets=False)` 无 SAFE/利差构建 `flash`；(b) 合格 FX 同时传入撤回的 `safe_store` 与缺报价的 `yield_store` 构建 `flash` | (a) `snapshot_status == "blocked"`、`summary is None`、`("fx", CFETS, "BASE_OBSERVATION_MISSING")` 在 `blockers`、`strict=True` 抛 `SNAPSHOT_BLOCKED`；(b) `snapshot_status == "ready"`、`blockers == ()`、`advisories == ()`，且 `inputs` 仅含 FX 批次 | `AC-3` |
| `D2-05` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_default_safe_specs_three_tuple_and_official_rejects_missing_customer_conversion` | 校验 `DEFAULT_SAFE_SPECS`；(a) `official` 传 `safe_store=None`；(b) `official` 仅传全口径结售汇 + 代客涉外收付款 2 元组 `safe_specs`（`strict=False` 与 `strict=True`） | `len(DEFAULT_SAFE_SPECS) == 3` 且含 `fx_conversion_customer_cny`（`CONVERSION/customer/CNY`）；(a) 抛 `ViewError("SPEC_INVALID")`；(b) 两种 `strict` 均抛 `ViewError("SAFE_CUSTOMER_CONVERSION_REQUIRED")` | `AC-4` |
| `D2-06` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_official_blocks_when_safe_store_lacks_customer_conversion_data` | `SafeStore` 仅加载全口径结售汇与代客涉外收付款（无代客结售汇行），使用默认 `DEFAULT_SAFE_SPECS` 构建 `official` | `strict=False` 时 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`、`("safe", "fx_conversion_customer_cny", "SAFE_OBSERVATION_MISSING")` 在 `blockers`；`strict=True` 与默认 `write_report_snapshot` 均抛 `ViewError("SNAPSHOT_BLOCKED")` | `AC-4` |
| `D2-07` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_official_ready_when_yield_observation_missing_or_calendar_uncovered_or_omitted` | FX + 3 规格 SAFE 全绿，三组利差：(a) 10-30 缺 US 报价但 10-29 有报价（`OBSERVATION_MISSING`，验证不跨日拼值）；(b) 10 月 CN10Y 日历断档（`CALENDAR_UNCOVERED`）；(c) `yield_store=None`（`YIELD_STORE_OMITTED`） | 三组均 `snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、`strict=True` 不抛错、`summary["yield_spread"]["spread_bp"] is None`、`summary["yield_spread"]["spread_pct"] is None`；`advisories` 分别精确含对应码、`sections["yield_spread"]["status"]` 为 `"advisory"`/`"advisory"`/`"omitted"`、`detail` 不含绝对路径；落盘回放一致 | `AC-5` |
| `D2-08` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none` | FX + 3 规格 SAFE + 利差全绿；宏观含 `cn_cpi_yoy`（10 月 `0.40`）、`cn_pmi`（仅 9 月 `49.5`，10 月未公布）、`cn_m2_yoy`（10 月 `withdrawn`）、`cn_ppi_yoy`（10 月 `suppressed`） | `snapshot_status == "ready"`、`blockers == ()`、`sections["macro"]["status"] == "advisory"`；`cn_cpi_yoy` 为 `0.40`，其余三序列 `value is None`（绝不借用 9 月 `49.5`）；**全部 4 序列** `display_status is None` 且 `prior_reference is None`；`advisories` 精确含 `MACRO_OBSERVATION_MISSING`（detail 含 `pending_release`）、`MACRO_OBSERVATION_WITHDRAWN`、`MACRO_OBSERVATION_SUPPRESSED` 且确定性排序、无绝对路径 | `AC-5` |
| `D2-09` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_official_blocks_on_yield_and_macro_ambiguous_and_advisories_deterministic` | (a) CN10Y 同刻双载荷（`YIELD_SPREAD_AMBIGUOUS`）；(b) 宏观同刻双载荷（`AVAILABLE_AT_AMBIGUOUS`）；(c) 利差+宏观双缺口在不同 `generated_at` 下总装两次 | (a)(b) 均 `snapshot_status == "blocked"`、`summary is None`、冲突码进 `blockers` 且不进 `advisories`、`strict=True` 抛 `SNAPSHOT_BLOCKED`；(c) 两次 `manifest_sha256` 与 `payload_bytes` 逐字节相等，`advisories` 严格按四元组升序，`pointer.json` 维持 14 键不含 `advisories` | `AC-5`, `AC-6` |
| `D2-10` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_correction_notice_build_write_replay_and_original_immutability` | 落盘 `official` v1 并记录原始字节与 SHA-256；调用 `build_correction_notice`（含乱序重复 `affected_sections=["summary", "safe", "safe"]`）落盘 v1 与 v2，再离线回放 v1 | `report_kind == "correction_notice"`、`snapshot_status == "ready"`、`blockers == ()`、`advisories == ()`、`affected_sections == ["safe", "summary"]`、`payload["summary"] == payload["correction"]`；目录为 `report.snapshot/correction_notice/2026-10/v1` 与 `v2`；**原快照 `snapshot.json` 与 `pointer.json` 字节与 SHA-256 零修改**；`load_report_snapshot` 回放全等；同版本复写抛 `SNAPSHOT_ALREADY_EXISTS` | `AC-7` |
| `D2-11` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_correction_notice_rejects_invalid_args_and_detects_tampered_original_on_replay` | 逐项测前置拒收（不存在目标、错误 SHA、目标为 `blocked` 或 `correction_notice`、非法 `reason_code`/空 `reason_detail`/空或非法 `affected_sections`/早于目标的 `as_of`）；正常落盘后篡改原快照副本 `snapshot.json` 1 字节再回放 `correction_notice` | 前置逐项精确抛 `POINTER_MISSING` / `CORRECTION_TARGET_MISMATCH` / `CORRECTION_TARGET_INVALID` / `CORRECTION_INVALID`；篡改原快照后回放 `correction_notice` 抛 `ViewError`（`SNAPSHOT_HASH_MISMATCH` 或 `CORRECTION_TARGET_MISMATCH`） | `AC-7` |
| `D2-12` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_verify_snapshot_inputs_passes_and_rejects_missing_or_tampered_batches` | 构造并落盘 `official` 快照，记录全部上游批次目录；以 `LoadedSnapshot`/`BuiltSnapshot`/`ReportSnapshot` × `Sequence`/`Mapping` 正向调用；随后测缺批次、篡改 `manifest.json` 1 空格字节、篡改 `rows.parquet`、传入 `.staging-*`、传入裸 `dict` | 正向全通过并返回与 `snapshot.inputs` 匹配的排序 `tuple[BatchRef, ...]`；四类破坏与非法入参分别精确抛 `INPUT_BATCH_MISSING`、`INPUT_BATCH_HASH_MISMATCH`、`INPUT_BATCH_INVALID`、`INPUT_BATCH_INVALID`、`SNAPSHOT_INVALID` | `AC-8` |
| `D2-13` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_snapshot_top_level_keys_and_all_new_exports` | 分别构建 `flash`、`official`、`correction_notice` 快照，核对顶层键集合与 `report_snapshot.__all__` | `flash`/`official` 顶层精确 16 键（含 `advisories`）；`correction_notice` 顶层精确 15 键（14 公共键 + `correction`）；24 个新增公开常量/类/函数全部在 `mod.__all__` 中 | `AC-1`, `AC-3`, `AC-7`, `AC-8` |
| `D2-14` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d2_official_yield_withdrawn_suppressed_base_missing_advisory_and_invalid_blocks` | FX + 3 规格 SAFE 全绿：(a) 利差基期缺失当期正常（`BASE_OBSERVATION_MISSING`）；(b) 利差当期 `withdrawn`/`suppressed`；(c) 利差 `NaN`（`OBSERVATION_INVALID`）与宏观 `NaN`（`MACRO_OBSERVATION_INVALID`） | (a) `ready`、`spread_bp == pytest.approx(15.0)`、`spread_change_bp is None`、`advisories` 含 `BASE_OBSERVATION_MISSING`；(b) 均 `ready`、`spread_bp is None`、`advisories` 含对应码；(c) 均 `blocked`、`summary is None`、对应损坏码进 `blockers` 且不进 `advisories` | `AC-5`, `AC-6` |

---

## 7. 负向对照程序

**执行时机**：在步骤 2 完成（`D2-01` ~ `D2-14` 已写入两测试文件），且 `src/domains/rmb_fx/fx_monthly.py` 与 `src/domains/rmb_fx/report_snapshot.py` **尚未做任何修改**时执行。

**确切命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d2_"
```

**期望输出与判定标准**：
- 退出码必须精确为 **`1`**（严禁为 `0`，也严禁为 collection error 对应的 `2`）；
- pytest 汇总行必须精确为 **`14 failed`**（`0 passed`、`0 skipped`、`0 errors`）。
- **未修源码时逐条必然失败的原因**：
  - `D2-01`：现网 `fx_monthly.py` L623 未校验 `math.isfinite`，`self_mom_pct - float("nan")` 产出 `nan` 而非 `None`，断言失败；
  - `D2-02`、`D2-13`：现网 `report_snapshot.py` 无 `ALLOWED_REPORT_KINDS`、`RELEASE_GATE_TABLE_V1` 等导出，且 `payload` 仅 15 键；
  - `D2-03`、`D2-04`：现网 `build_report_snapshot` 将 `safe_store`/`yield_store` 设为必填，触发 `TypeError`；
  - `D2-05`：现网 `DEFAULT_SAFE_SPECS` 仅 2 条且无 `CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED`；
  - `D2-06`：现网 `DEFAULT_SAFE_SPECS` 不查代客结售汇，缺代客结售汇数据时误返 `ready` 而非 `blocked`；
  - `D2-07`、`D2-08`、`D2-14`：现网将 10Y 利差缺数/日历断档/基期缺数/撤回/屏蔽与宏观缺数/撤回/屏蔽一律归入 `blockers`，返回 `blocked` 而非 `ready`；
  - `D2-09`：现网 `BuiltSnapshot` 无 `.advisories` 属性且无可选域 `advisories` 分流；
  - `D2-10`、`D2-11`：现网无 `build_correction_notice`（触发 `AttributeError`）；
  - `D2-12`：现网无 `verify_snapshot_inputs`（触发 `AttributeError`）。

---

## 8. 验证命令

所有本地隔离验证均须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的容器中执行，并预先记录完整 40 位 SHA 与镜像内 Python / 依赖版本：

```bash
# 0. 记录当前代码快照 40 位 SHA 与镜像依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组 pytest：定向回归（期望：34 passed 与 28 passed，合计 62 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 2. 第 2 组 pytest：rmb_fx 全量回归（期望：246 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 第 3 组 pytest：仓库全量回归（期望：271 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-11）

以下编号将由 `report.md` 逐条原样引用，严禁合并或重排：

- **AC-1（路径范围、固定门禁白名单与既有覆盖保真）**：`git diff --name-only 11505ea..HEAD` 仅包含允许路径（`src/domains/rmb_fx/report_snapshot.py`、`src/domains/rmb_fx/fx_monthly.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_fx_monthly.py` 及 `.ai/tasks/20261214-rmb-fx-tiered-release-gates/` 文档）；`report_kind` 收敛为不可变白名单 `("flash", "official", "correction_notice")`，`RELEASE_GATE_TABLE_V1` 冻结且无任何运行期门禁开关；既有 15 条快照测试仅按第 3 节 D2-1 清单做最小同步，无放宽门禁、无删减测试覆盖面，其余 242 条测试零改动、零破坏。
- **AC-2（负向对照有效）**：未修源码前执行第 7 节命令，精确产出 **`14 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**。
- **AC-3（`flash` 独立冻结、落盘与离线回放）**：无 `safe_store`/`yield_store`/`macro_store` 的合格 `flash` 可正常构建、冻结落盘至 `report.snapshot/flash/<YYYY-MM>/v<n>` 并离线回放，`snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`、`advisories == ()`、`summary["safe"] is None`、`summary["yield_spread"] is None`、`summary["macro"] is None`；与同月 `official` 目录与版本号完全独立；FX 任一阻断仍使 `flash` Fail-Closed。
- **AC-4（`DEFAULT_SAFE_SPECS` 三元组与 `official` 代客结售汇硬门禁）**：`DEFAULT_SAFE_SPECS` 升级为 3 条规格（含 `fx_conversion_customer_cny`、`fx_conversion_all_cny`、`crossborder_customer_cny`）；`official` 省略 `safe_store` 抛 `ViewError("SPEC_INVALID")`；`safe_specs` 缺少 `CONVERSION / scope="customer"`（含仅传全口径）在 `strict=False/True` 下均快速失败抛 `ViewError("SAFE_CUSTOMER_CONVERSION_REQUIRED")`；`safe_store` 缺代客结售汇数据时整份快照 `blocked` 且 `blockers` 含 `("safe", "fx_conversion_customer_cny", "SAFE_OBSERVATION_MISSING")`。
- **AC-5（`official` 10Y 利差与宏观缺口走 `advisories` + D3 预留槽位）**：FX 与 3 规格 SAFE 全绿时，仅缺 10Y 利差（覆盖 `OBSERVATION_MISSING`、`CALENDAR_UNCOVERED`、`YIELD_STORE_OMITTED`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`）或仅宏观处于 `missing`（`pending_release`）/`withdrawn`/`suppressed` 的 `official` 均冻结为 `ready`（`ready_for_render is True`、`blockers == ()`），`advisories` 按确定性键序与对应 `section` 清晰标明真实原因且 `detail` 不含绝对路径或私网 IP，绝不拼跨日收益率、绝不把旧值当本月值；`summary["macro"][sid]` 包含 `display_status` 与 `prior_reference` 两槽位且本轮恒为 `None`。
- **AC-6（`official` 未解决版本冲突与硬必选域阻断严格 Fail-Closed）**：`official` 遇到 `YIELD_SPREAD_AMBIGUOUS`、`AVAILABLE_AT_AMBIGUOUS`、`OBSERVATION_INVALID`、`MACRO_OBSERVATION_INVALID` 或 FX / SAFE 任一阻断码时，均进 `blockers`（绝不进 `advisories`），`snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`，`strict=True` 抛 `ViewError("SNAPSHOT_BLOCKED")`。
- **AC-7（`correction_notice` 不可变独立落盘、回放与原快照零修改）**：`build_correction_notice(...)` 校验目标快照存在且 `manifest_sha256` 匹配、`reason_code` 白名单、`affected_sections` 合法并去重排序；复用 `write_report_snapshot` / `load_report_snapshot` 原子落盘至 `report.snapshot/correction_notice/<YYYY-MM>/v<n>` 并支持独立版本递增；落盘与回放核验原冻结快照 `snapshot.json` 与 `pointer.json` 字节及 SHA-256 零修改；篡改原快照后回放 `correction_notice` 立即拒读。
- **AC-8（`verify_snapshot_inputs()` 上游批次复验）**：`verify_snapshot_inputs(loaded_or_snapshot, batch_dirs)` 正向通过（覆盖 3 种快照入参 × 2 种目录入参）；缺批次抛 `INPUT_BATCH_MISSING`，篡改 `manifest.json` 抛 `INPUT_BATCH_HASH_MISMATCH`，篡改 `rows.parquet` 或传入 `.staging-*` 抛 `INPUT_BATCH_INVALID`。
- **AC-9（D1 两项小加固全部实测通过）**：`fx_monthly.py` L623 增加 `math.isfinite(result["official_mom_pct"])`，CFETS 非有限 `NaN`/`Inf` 官方环比不污染 `mom_reconciliation_diff_pp`（`is None`）；`test_rmb_fx_fx_monthly.py` `D1-03` `BASE_VALUE_ZERO` 补齐 `rmb_appreciation_formula is None` 与 `mom_reconciliation_diff_pp is None` 断言；`test_rmb_fx_report_snapshot.py` `D1-10` 补 `7.00 → 7.00` 平盘组直接演练 `-0.0` 归零与离线回放。
- **AC-10（本地隔离三组测试全绿与双绿评审门槛）**：执行第 8 节命令精确通过 `test_rmb_fx_fx_monthly.py` **34 passed**、`test_rmb_fx_report_snapshot.py` **28 passed**（定向合计 **62 passed**）、`tests/test_rmb_fx_*.py` **246 passed**、`tests/` **271 passed**（全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`），并记录 40 位 `local_sha` 与依赖版本。评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。
- **AC-11（执行报告编号与脱敏规范）**：`report.md` 的验收对照表严格逐条沿用本计划 `AC-1` ~ `AC-11` 原始编号，不得自行合并或重排；提交身份为 `hermes <hermes@local>`；代码、测试与报告无私网 IP、私有绝对路径、个人邮箱或凭据。

---

## 10. 风险、回滚、非目标与「不建议做的事」

### 10.1 主要风险与缓解措施

1. **误将未解决版本冲突或损坏观测降级为 `advisories`**：若按“整个可选域全部降级”粗暴实现，会把 `YIELD_SPREAD_AMBIGUOUS`、`AVAILABLE_AT_AMBIGUOUS`、`OBSERVATION_INVALID`、`MACRO_OBSERVATION_INVALID` 漏进 `advisories` 导致带冲突发刊。**缓解**：通过显式白名单 `_YIELD_ADVISORY_CODES` / `_MACRO_ADVISORY_CODES` + `classify_domain_issue` 兜底返 `"blocker"`，并由 `D2-09`、`D2-14` 显式验证。
2. **仅改 `DEFAULT_SAFE_SPECS` 而未在 `_validate_specs` 校验代客结售汇**：调用方自定义 2 元组 `safe_specs` 即可用全口径结售汇绕过代客结售汇门禁。**缓解**：在 `_validate_specs` 实施规格级快速失败（`CODE_SAFE_CUSTOMER_CONVERSION_REQUIRED`），并在 `_collect_safe` 实施数据级阻断，由 `D2-05`、`D2-06` 双重锁死。
3. **`correction_notice` 载荷写入绝对路径导致哈希不可复现与隐私泄露**：若把 `target_snapshot_dir` 写入 `snapshot.json`，会同时破坏跨目录确定性哈希与脱敏红线。**缓解**：载荷仅记录逻辑四元组 `(target_report_month, target_report_kind, target_report_version, target_manifest_sha256)`，回放时由同根相对布局自动推导或由可选 `target_snapshot_dir` 参数显式指定。
4. **`verify_snapshot_inputs` 校验顺序不当导致篡改 `manifest.json` 错误码漂移**：若先调用 `read_manifest` 再算清单哈希，篡改 `manifest.json` 内 `data_sha256` 会被先报 `DATA_SHA_MISMATCH` 而非 `INPUT_BATCH_HASH_MISMATCH`。**缓解**：第 4.7 节明确先核对 `manifest.json` SHA-256，再调用 `read_manifest` 核验 `rows.parquet` 完整性。
5. **在负向对照前误同步既有测试或顶层导入新增符号**：会导致 pytest 退出码变为 `2`（collection error）或破坏负向对照纯净性。**缓解**：第 5 节明确步骤 2 仅追加延迟导入的 `test_d2_*` 用例，步骤 3 跑完负向对照后才进入步骤 4/5。

### 10.2 回滚方案

- **合并前**：关闭 PR 或在分支 `feat/rmb-fx-tiered-release-gates` 丢弃改动，`main` 零影响。
- **合并后**：通过新 PR 执行标准 `git revert -m 1 <merge_commit_sha>` 整体撤销本轮对 `report_snapshot.py`、`fx_monthly.py` 及两测试文件的改动；因未触碰 Canonical 表契约、依赖或 CI 工作流，回滚无级联影响。严禁 `git reset --hard` 或 force-push 改写 `main` 历史。

### 10.3 非目标

- 不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`publish.py`、`view.py`、`monthly.py`、`safe_view.py`、`yield_spread.py`；
- 不修改 `requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/ci.yml`；
- 不在本轮实现 D3 的政策利率 `E` 频两段选版或 1–2 月合并期取值（仅在 `summary["macro"][sid]` 预留 `display_status=None`、`prior_reference=None` 槽位）；
- 不接渲染器、不碰生产数据与镜像、不修改 `request.md` 或本 `plan.md`。

### 10.4 不建议做的事

1. **禁止添加运行期动态门禁开关**（如 `allow_missing_safe=True`、`skip_customer_conversion=True`、`treat_yield_as_blocker=True`）：所有分级门禁规则必须固化在不可变 `RELEASE_GATE_TABLE_V1` 中。
2. **禁止在 `correction_notice` 中原地覆盖、重命名或修改原已冻结快照目录内的任何文件**：更正必须以独立 `report_kind="correction_notice"` 版本目录追加留痕。
3. **禁止在 `verify_snapshot_inputs()` 中扫描父目录自动发现批次**：必须只消费调用方显式传入的 `batch_dirs`，保持与 `ViewStore`/`FxStore`/`SafeStore`/`YieldSpreadStore` 相同的显式批次原则。
4. **禁止在 `official` 10Y 利差缺失时跨日拼接收益率，或在宏观未公布时把前月旧值填入 `summary["macro"][sid]["value"]`**：两者必须保持 `None`，原因通过 `advisories` 与 `sections` 透明标明。
5. **禁止为让既有测试直接通过而把 `"rmb_fx_monthly"` 留在 `ALLOWED_REPORT_KINDS` 白名单中**：自由字符串会破坏分级门禁闭环，必须按第 3 节 D2-1 清单同步旧测试。
