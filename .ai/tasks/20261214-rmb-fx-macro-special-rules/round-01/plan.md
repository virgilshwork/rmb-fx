# Round-01 实施计划：宏观特例规则（`E` 频两段选版 / 1–2 月合并期 / 同比百分点与上期参考 / `macro.series` 登记）+ D2 复审 S-1/S-2 收口（Task D3）

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-macro-special-rules` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 所属阶段 | `Task D3`（总体推进顺序：`D1 → D2 → D3 → D4 → D5`，本轮实施 `D3` 并收口 D2 复审 S-1 / S-2） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `22318ffaeea14267fcdf1331fbb09bed655e0317`（短 SHA：`22318ff`） |
| 任务分支与 PR 目标 | `feat/rmb-fx-macro-special-rules` → `main` |
| 规划输入 HEAD | `784afa4cce25fc729cd256af87fe9aa3d196e4d1`（短 SHA：`784afa4`，含 `request.md`） |
| 规划方 / 执行方 | `agy` / `Hermes` |
| 规划产物 | `.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/plan.md` |
| 执行方产物 | `.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/report.md` |
| 允许修改路径 | `src/domains/rmb_fx/monthly.py`、`src/domains/rmb_fx/gates.py`、`src/domains/rmb_fx/publish.py`、`src/domains/rmb_fx/parquet_batch.py`、`src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_monthly.py`、`tests/test_rmb_fx_report_snapshot.py`、`tests/test_rmb_fx_parquet.py`、`.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/report.md` |
| 禁止修改路径 | `src/domains/rmb_fx/contracts.py`、`src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/safe_view.py`、`src/domains/rmb_fx/yield_spread.py`、`src/domains/rmb_fx/view.py`、`src/domains/rmb_fx/__init__.py`、`requirements.txt`、`.github/workflows/ci.yml`、`.ai/tasks/20261214-rmb-fx-macro-special-rules/request.md` |
| 裁决边界 | 仅用于离线代码与合成夹具测试，不构成生产变更授权 |

**既有基线计数（必须沿用，四组自洽，严禁放宽任何门禁或删减既有测试覆盖面）**：

| 测试范围 | 基线计数 | 说明 |
|---|---:|---|
| `tests/test_rmb_fx_fx_monthly.py` | 34 条 | 本轮零改动 |
| `tests/test_rmb_fx_report_snapshot.py` | 30 条 | 含 `RS-01`~`RS-12`（12）、`D1`（3）、`D2`（15） |
| `tests/test_rmb_fx_*.py` | 248 passed | 含 `test_rmb_fx_monthly.py` 13 条、`test_rmb_fx_parquet.py` 9 条 |
| `tests/` 全量 | 273 passed | 248 条 `rmb_fx` + 25 条非 `rmb_fx` |

---

## 2. 现状基线核对

以下事实全部核对自 HEAD `784afa4` 实际源码与测试文件行号，逐条证实 `request.md` §1 五项缺口真实存在：

### 2.1 缺口 1：政策利率 `E` 频无阶梯两段式选版入口

- `src/domains/rmb_fx/contracts.py` L44–L50 已声明 `Frequency.E = "E"`（注释 `E=生效日阶梯（政策利率等）`）。
- `src/domains/rmb_fx/monthly.py` L92–L180：`MonthlyReport` 仅实现 `window()`（L98–L99）与 `get()`（L101–L180），`__all__`（L183–L195）仅导出 11 项，不存在 `get_step_rate` 或 `StepRateValue`。
- `src/domains/rmb_fx/monthly.py` L108–L117 的 SQL 固定匹配整月区间且使用 `DOUBLE` 浮点 epoch 比较：
  ```python
  108:         cur = self._store.conn.execute(
  109:             """
  110:             SELECT o.release_id, o.status, o.value, r.available_at_iso, r.available_at_epoch
  111:             FROM obs o JOIN release r USING (release_id)
  112:             WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ?
  113:               AND r.available_at_epoch <= ?
  114:             ORDER BY r.available_at_epoch DESC, o.release_id DESC
  115:             """,
  116:             [series_id, window.period_start, window.period_end, cutoff.timestamp()],
  117:         )
  ```
  上述查询既无法筛选 `period_start == period_end <= window.period_end` 的 `E` 频阶梯行，也无「第一段按生效日选版并剔除 `withdrawn` → 第二段取 `period_start` 最大者并保留 `suppressed` 不回退」两段式逻辑，且缺乏 Python 侧带时区微秒精确比较 `available <= cutoff`。

### 2.2 缺口 2：无 1–2 月合并期显式读取入口与 2 月隔离专项测试

- `src/domains/rmb_fx/monthly.py` L92–L180：不存在 `get_jan_feb_combined` 方法及 `CombinedPeriodValue` 返回结构；现有 `get()` 仅查询单月 `[window.period_start, window.period_end]`（2 月即 `[02-01, 02-28/29]`），无法按 `[01-01, 02-28/29]` 显式读取合并期并标注 `"1–2 月"`。
- `tests/test_rmb_fx_monthly.py` L1–L282（共 13 条用例）仅构造 `SEP`/`OCT` 单月观测（L20–L21），缺少验证「既有 2 月单月 `get()` 绝不误读 `[01-01, 02-28/29]` 合并期行」的平年/闰年边界用例。

### 2.3 缺口 3：无同比百分点变动与上期参考逻辑，且 `report_snapshot.py` 槽位处于占位状态

- `src/domains/rmb_fx/monthly.py` L92–L180：不存在 `compute_pp_change` 与 `get_with_prior_reference`。
- `src/domains/rmb_fx/report_snapshot.py` L612–L672：`_collect_macro()` 在 L624 仅调用 `mv = report.get(sid, curr_start, as_of=cutoff)`，未产出 `display_status` 或 `prior_reference`。
- `src/domains/rmb_fx/report_snapshot.py` L745–L760：`_build_summary()` 硬编码将两个槽位置为 `None`：
  ```python
  750:         for sid, item in (macro.get("items") or {}).items():
  751:             macro_summary[sid] = {
  752:                 "value": item.get("value"),
  753:                 "state": item.get("state"),
  754:                 "release_id": item.get("release_id"),
  755:                 "available_at": item.get("available_at"),
  756:                 "selection_basis": item.get("selection_basis"),
  757:                 # D3 预留槽位：本轮恒为 None，严禁提前填充。
  758:                 "display_status": None,
  759:                 "prior_reference": None,
  760:             }
  ```

### 2.4 缺口 4：`macro.series` 未登记 `SCHEMAS` / `ROW_GATES`，缺少行级门禁

- `src/domains/rmb_fx/contracts.py` L296–L331 已定义 12 列 `MacroSeries`（`object_name = "macro.series"`，L399 登记为 `Layer.CANONICAL`），且 `Frequency`（L44–L50）、`Measure`（L53–L61）、`Unit`（L64–L71）、`SeasonalAdjustment`（L74–L78）枚举已完整定义。
- `src/domains/rmb_fx/gates.py` L17–L31 未导入 `MacroSeries` 及上述四枚举；L272–L282 仅有 `check_macro_observation_row`，无 `check_macro_series_row`；`__all__`（L340–L357）无导出。
- `src/domains/rmb_fx/publish.py` L47–L53：`ROW_GATES` 仅含 5 个对象（无 `"macro.series"`）：
  ```python
  47: ROW_GATES: Mapping[str, Callable[[Any], Any]] = {
  48:     "safe.crossborder_monthly": check_safe_crossborder_row,
  49:     "safe.fx_conversion_monthly": check_safe_conversion_row,
  50:     "fx.price_month_end": check_fx_price_row,
  51:     "ref.trading_calendar": check_calendar_row,
  52:     "macro.observation": check_macro_observation_row,
  53: }
  ```
- `src/domains/rmb_fx/parquet_batch.py` L51–L139：`SCHEMAS` 仅含 6 个对象（`core.release`、`macro.observation`、`safe.crossborder_monthly`、`safe.fx_conversion_monthly`、`fx.price_month_end`、`ref.trading_calendar`），无 `"macro.series"`；调用 `publish_parquet_batch` 或 `read_manifest` 处理 `macro.series` 均在 L301–L302 / L630–L631 被 `UNSUPPORTED_OBJECT` 拒绝。

### 2.5 缺口 5：D2 复审遗留 S-1 / S-2 具体位置（附行号核对勘误）

- **S-1**（`src/domains/rmb_fx/report_snapshot.py` L565–L609，核心缺陷在 **L588–L596**）：
  ```python
  565:     non_finite_fields: list[str] = []
  566:     for res in (spread_res, change_res):
  567:         for field, value in list(res.items()):
  568:             if isinstance(value, float) and not math.isfinite(value):
  569:                 res[field] = None
  570:                 non_finite_fields.append(field)
  ...
  588:     if (non_finite_fields
  589:             and spread_res.get("spread_status") == "ok"
  590:             and change_res.get("change_status") == "ok"):
  591:         blockers.append(_blocker(
  592:             "yield_spread", key, "OBSERVATION_INVALID",
  ```
  当 `spread_res` 为 `spread_status == "ok"` 且含非有限浮点（`NaN`/`Inf`），同时 `change_res` 为 `change_status == "blocked"` 且 `blocker_code == "BASE_OBSERVATION_MISSING"`（在 `official` 下属 `advisory`）时：L566–L570 将非有限字段清洗为 `None`，L588–L590 因 `change_status != "ok"` 跳过追加 `OBSERVATION_INVALID`，L597–L602 将 `BASE_OBSERVATION_MISSING` 路由至 `advisories`，导致 `blockers == []`、整份快照误判 `ready`。
- **S-2**（`src/domains/rmb_fx/report_snapshot.py` **L920–L921**；勘误注：`request.md` §1 L23 与 §2.5 L66 约略记为 L921–922，实际在 HEAD `784afa4` 位于 **L920–L921**）：
  ```python
  914:     fx_list, specs, macro_list = _validate_specs(
  915:         fx_series, safe_specs, macro_series, macro_store,
  916:         validate_safe=need_safe,
  917:         validate_macro=need_macro,
  918:         require_customer_conversion=policy.require_customer_conversion,
  919:     )
  920:     if not need_macro:
  921:         macro_list = ()
  ```
  `_validate_specs()` 已在 L826–L827 依据 `validate_macro=need_macro` 清空 `macro_series` 并返回 `macro_list == ()`，L920–L921 为纯冗余死代码。

---

## 3. 待决项定稿（D3-1 ~ D3-4）

以下四项为最终终局裁决，执行方须严格照此实现：

### D3-1：受 D3 影响的既有断言清单与最小同步方案

对全仓 `tests/` 全部 273 条用例逐行检索 `display_status`、`prior_reference`、`macro`、`SCHEMAS`、`ROW_GATES`、`UNSUPPORTED_OBJECT` 后确认：**受 D3 槽位激活影响的既有断言仅有 1 处（同一用例的 2 行）**，其余 272 条既有测试零受影响。

| 文件与行号 | 用例名 | 现断言（D2 占位） | 同步后断言（D3 激活） | 为何不放宽门禁 |
|---|---|---|---|---|
| `tests/test_rmb_fx_report_snapshot.py` L1211–L1213 | `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none`（保留原函数名以维持既有节点 ID 与覆检连续性） | `for sid in series:`<br>`  assert macro[sid]["display_status"] is None, sid`<br>`  assert macro[sid]["prior_reference"] is None, sid` | 拆分为四序列精确断言：<br>1. `cn_cpi_yoy`（当月 `0.40`）：`display_status == "reported"`、`prior_reference is None`；<br>2. `cn_pmi`（仅 9 月 `49.5`，10 月缺）：`display_status == "pending_release"`、`prior_reference == {"period_month": "2026-09-01", "value": 49.5, "release_id": "macro-a", "available_at": "2026-10-31T18:00:00+08:00", "is_current_month": False, "excluded_from_attribution": True, "label": "非本月值"}`；<br>3. `cn_m2_yoy`（当月 `withdrawn`）：`display_status == "withdrawn"`、`prior_reference is None`；<br>4. `cn_ppi_yoy`（当月 `suppressed`）：`display_status == "suppressed"`、`prior_reference is None`。 | D2 原断言仅锁定临时占位 `None`；同步后从「占位 `None`」升级为「四态展示枚举精确匹配 + `prior_reference` 7 键全等校验 + 撤回/屏蔽严禁回填 `prior_reference is None`」，且 L1209–L1210（三序列 `value is None`）与 L1222（`49.5 not in [macro[sid]["value"] ...]`）原封保留，覆盖面更严格而非放宽。 |

**其余既有宏观相关用例状态确认（均零改动仍通过）**：
- `RS-01`（L295–L352）：`cn_cpi_yoy` 当月有值，`display_status` 变为 `"reported"`、`prior_reference` 保持 `None`，断言 `value == pytest.approx(0.40)` 零受影响；
- `RS-05`（L469–L547）：`withdrawn` / `suppressed` / `missing`（无上月值）的 `display_status` 分别变为 `"withdrawn"` / `"suppressed"` / `"pending_release"`，`prior_reference` 均为 `None`，既有 `value is None` 与 `advisories` 断言零受影响；
- `RS-09`（L645–L662）：离线回放断言 `loaded.summary == built.summary` 与 `loaded.payload == built.payload`，零受影响；
- `D2-09`（L1293–L1310）：`cn_pmi` 9 月有值、10 月缺，激活 `prior_reference` 后不含墙钟时间，跨 `generated_at` 仍逐字节确定，零受影响；
- `D2-14`（L1632–L1647）：注入 `nan`/`inf`/`-inf` 仍触发 `MACRO_OBSERVATION_INVALID` 阻断与 `summary is None`，零受影响。

### D3-2：`StepRateValue` / `CombinedPeriodValue`（及同家族返回对象）结构与 `MonthlyValue` 边界

- **硬边界**：**严禁修改**既有 `MonthlyValue` dataclass 定义（`monthly.py` L69–L89）及 `MonthlyReport.get(self, series_id: str, month: date, *, as_of: datetime | None = None) -> MonthlyValue` 的函数签名、选版语义与 `to_json()` 8 键返回格式。
- **最终裁决**：在 `src/domains/rmb_fx/monthly.py` 新增四个只读 `@dataclass(frozen=True)` 返回类型（均带 `to_json()` 并导出至 `__all__`）：

1. **`StepRateValue`**（`get_step_rate` 返回类型）：
   - 字段清单（9 字段）：
     - `series_id: str`
     - `month: date`（归一化为报告月月初 `window.month`）
     - `as_of: datetime`
     - `state: str`（取值域：`STATE_VALUE` / `STATE_SUPPRESSED` / `STATE_MISSING`）
     - `value: float | None`
     - `effective_date: date | None`（选中的最新生效日 `period_start == period_end`；`STATE_MISSING` 时为 `None`）
     - `release_id: str | None`
     - `available_at: datetime | None`
     - `source: str`
   - `to_json()` 返回 9 键字典：
     ```python
     {
         "series_id": self.series_id,
         "month": self.month.isoformat(),
         "as_of": self.as_of.isoformat(),
         "state": self.state,
         "value": self.value,
         "effective_date": self.effective_date.isoformat() if self.effective_date else None,
         "release_id": self.release_id,
         "available_at": self.available_at.isoformat() if self.available_at else None,
         "selection_basis": self.source,
     }
     ```

2. **`CombinedPeriodValue`**（`get_jan_feb_combined` 返回类型）：
   - 字段清单（12 字段）：
     - `series_id: str`
     - `month: date`（归一化为 `date(year, 2, 1)`）
     - `period_start: date`（`date(year, 1, 1)`）
     - `period_end: date`（平年 `date(year, 2, 28)` / 闰年 `date(year, 2, 29)`）
     - `as_of: datetime`
     - `state: str`（取值域：`STATE_VALUE` / `STATE_WITHDRAWN` / `STATE_SUPPRESSED` / `STATE_MISSING`）
     - `value: float | None`
     - `release_id: str | None`
     - `available_at: datetime | None`
     - `source: str`
     - `period_label: str = COMBINED_PERIOD_LABEL`（常量 `"1–2 月"`，短破折号 U+2013）
     - `is_combined_period: bool = True`
   - `to_json()` 返回 12 键字典：
     ```python
     {
         "series_id": self.series_id,
         "month": self.month.isoformat(),
         "period_start": self.period_start.isoformat(),
         "period_end": self.period_end.isoformat(),
         "period_label": self.period_label,
         "is_combined_period": self.is_combined_period,
         "as_of": self.as_of.isoformat(),
         "state": self.state,
         "value": self.value,
         "release_id": self.release_id,
         "available_at": self.available_at.isoformat() if self.available_at else None,
         "selection_basis": self.source,
     }
     ```

3. **`PpChangeValue`**（`compute_pp_change` 返回类型，详述见 §4.3）与 **`MacroWithPriorValue`**（`get_with_prior_reference` 返回类型，详述见 §4.4）同样采用只读 `@dataclass(frozen=True)` + `to_json()`，与 `MonthlyValue` 风格完全一致、互不耦合。

### D3-3：上期 `AVAILABLE_AT_AMBIGUOUS` 的抛出时机与错误码

- **最终裁决**：
  - 当 `get_with_prior_reference()` 因当月为 `STATE_MISSING` 且 `max_lookback_months >= 1` 进入上期回看循环时，对每个回看月份 `prev_month`（`k = 1..max_lookback_months`）在同一 `cutoff` 下调用 `self.get(series_id, prev_month, as_of=cutoff)`；
  - 一旦某回看月份抛出 **`MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)`**，**立即向上抛出，绝不捕获、绝不静默跳过继续查更早月份**；
  - 若当月本身已为 `STATE_VALUE` / `STATE_WITHDRAWN` / `STATE_SUPPRESSED`，或 `max_lookback_months == 0`，则**不执行回看**，不会读取上期；
  - 若 `k = 1` 已命中合法有限的 `STATE_VALUE`，回看立即终止，不会读取 `k = 2`；
  - 若上期命中 `STATE_VALUE` 但底层数值为非有限浮点（`NaN`/`Inf`），同样立即抛出 **`MonthlyError("OBSERVATION_INVALID", ...)`**，绝不把损坏数值写入 `prior_reference`；
  - 在 `report_snapshot._collect_macro()` 中捕获上述 `MonthlyError` 后，因 `AVAILABLE_AT_AMBIGUOUS` 与 `OBSERVATION_INVALID` 均不在 `_MACRO_ADVISORY_CODES` 内，经 `classify_domain_issue` 强制进入 `blockers`，使整份 `official` 快照 `blocked`（遵守规范 §5「报告选用输入无未解决版本冲突」）。

### D3-4：`ViewStore` 边界保持方式

- **最终裁决**：**不修改 `src/domains/rmb_fx/view.py`**；保持 `VIEW_OBJECT = "macro.observation"`（L30）与 `_load_one`（L203–L210）的单职责隔离不变，不把 `macro.series` 载入 `ViewStore`。
- `macro.series` 通过 `parquet_batch.py` 的 `publish_parquet_batch` / `read_manifest` / `load_batch` / `read_rows` / `read_macro_series` 完成元数据批次发布与回读；将已发布的 `macro.series` 批次传入 `ViewStore.load()` 时，继续精确抛出 `ViewError("VIEW_SCOPE_UNSUPPORTED", ...)`（在 `D3-19` 中显式断言）。

---

## 4. 设计

### 4.1 `MonthlyReport.get_step_rate` 精确算法（`src/domains/rmb_fx/monthly.py`）

**签名**：
```python
def get_step_rate(
    self,
    series_id: str,
    month: date,
    *,
    as_of: datetime | None = None,
) -> StepRateValue:
```

**步骤（逐条确定，零歧义）**：

1. **窗口与截面校验**：
   - `window = month_window(month)`（`window.month = date(y, m, 1)`，`window.period_end` 为月末日，`window.cutoff` 为月末 `23:59:59.999999+08:00`）。
   - `cutoff = window.cutoff if as_of is None else as_of`。
   - `if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None: raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")`。
2. **候选行提取（整月区间行彻底排除）**：
   - 执行 SQL：
     ```sql
     SELECT o.period_start, o.period_end, o.release_id, o.status, o.value, r.available_at_iso
     FROM obs o JOIN release r USING (release_id)
     WHERE o.series_id = ?
       AND o.period_start = o.period_end
       AND o.period_start <= ?
     ```
     参数 `[series_id, window.period_end]`。
   - **整月区间行排除**：`o.period_start = o.period_end` 条件保证任何整月区间行（如 `[2026-10-01, 2026-10-31]`）与合并期行（如 `[2026-01-01, 2026-02-28]`）绝不进入候选集；`o.period_start <= window.period_end` 排除次月及之后才生效的节点。
   - **Python 侧带时区微秒精确过滤**：对每行解析 `available_at = datetime.fromisoformat(row["available_at_iso"])`，严格执行 `if available_at <= cutoff:` 保留可见行（规避 DuckDB `DOUBLE` epoch 在微秒 `.999999` 处的浮点舍入误差）。
3. **第一段（按生效日分组选版 + 同刻多载荷冲突检测 + 撤回剔除）**：
   - **分组键**：`(series_id, row["period_start"], row["period_end"])`（因已锁定 `series_id` 且 `period_start == period_end`，每组唯一对应一个生效日 `eff_date = row["period_start"]`）。
   - 按 `eff_date` 升序遍历所有非空组：
     - 取组内最新可见时刻 `latest = max(r["_available_at"] for r in group)`；
     - 收集所有并列行 `tied = [r for r in group if r["_available_at"] == latest]`（Python 带时区 `datetime` 相等比较自动识别等价跨时区时刻，如 `+08:00` 与 `UTC`）；
     - **同 `available_at` 多载荷判定**：构造业务载荷集合 `payloads = {(r["status"], _canonical_float(r["value"])) for r in tied}`（其中 `_canonical_float(v)` 将 `None` 归一为 `("none",)`、`NaN` 归一为 `("nan",)`、其余实数归一为 `("value", float(v))`；载荷不含 `release_id`，同刻同载荷不算歧义）。若 `len(payloads) > 1`，立即抛出：
       `MonthlyError("AVAILABLE_AT_AMBIGUOUS", f"{series_id} {eff_date.isoformat()}: 最新可见时点 {latest.isoformat()} 有多个不同载荷（{sorted(r['release_id'] for r in tied)}），不能靠选版顺序决定")`；
     - 确定性取组内胜出行：`winner = max(tied, key=lambda r: r["release_id"])`；
     - **撤回剔除**：若 `winner["status"] == "withdrawn"`，将**整个生效日节点剔除**（绝不复活该生效日更早版本的 `reported` 值）；其余状态（`"reported"` / `"suppressed"` / 未知状态）保留至 `surviving` 列表。
4. **第二段（取月末前最新生效记录）**：
   - **无剩余节点**（`not surviving`）：返回
     `StepRateValue(series_id=series_id, month=window.month, as_of=cutoff, state=STATE_MISSING, value=None, effective_date=None, release_id=None, available_at=None, source="no visible step-rate node at cutoff; no backfill")`。
   - **存在剩余节点**：取 `latest_node = max(surviving, key=lambda r: r["period_start"])`（因第一段保证 `period_start <= window.period_end` 且每个生效日唯一，最大 `period_start` 唯一确定）：
     - 若 `latest_node["status"] == "suppressed"`：**保留 `STATE_SUPPRESSED`，绝不回退到更早生效日**，返回 `StepRateValue(..., state=STATE_SUPPRESSED, value=None, effective_date=latest_node["period_start"], release_id=latest_node["release_id"], available_at=latest_node["_available_at"], source="latest effective step-rate node suppressed; no fallback to earlier effective date")`；
     - 若 `latest_node["status"] == "reported"`：校验 `val = latest_node["value"]` 满足 `_is_finite_real(val)`（`isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)`）；不满足抛 `MonthlyError("OBSERVATION_INVALID", ...)`；满足则返回 `StepRateValue(..., state=STATE_VALUE, value=float(val), effective_date=latest_node["period_start"], release_id=latest_node["release_id"], available_at=latest_node["_available_at"], source="two-stage step-rate selection (effective_date <= month_end, available_at <= cutoff)")`；
     - 其余未知 `status`：抛 `MonthlyError("OBSERVATION_INVALID", ...)`。

### 4.2 `MonthlyReport.get_jan_feb_combined` 精确算法与 2 月隔离（`src/domains/rmb_fx/monthly.py`）

**签名**：
```python
COMBINED_PERIOD_LABEL = "1–2 月"

def get_jan_feb_combined(
    self,
    series_id: str,
    month: date,
    *,
    as_of: datetime | None = None,
) -> CombinedPeriodValue:
```

**精确匹配与规则**：
1. **月份强校验（最先快速失败）**：
   - `if not isinstance(month, date) or isinstance(month, datetime) or month.month != 2:` → 抛 **`MonthlyError("INVALID_COMBINED_MONTH", f"1–2 月合并期仅接受 2 月入参，收到 {month!r}")`**。
2. **平年 / 闰年自动匹配**：
   - `window = month_window(month)` → `window.month == date(month.year, 2, 1)`，平年 `window.period_end == date(month.year, 2, 28)`（如 `2026-02-28`），闰年 `window.period_end == date(month.year, 2, 29)`（如 `2024-02-29`）。
   - `combined_start = date(window.month.year, 1, 1)`，`combined_end = window.period_end`。
   - `cutoff = window.cutoff if as_of is None else as_of`；无时区抛 `MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")`。
3. **查询与选版**：
   - SQL 精确匹配 `WHERE o.series_id = ? AND o.period_start = ? AND o.period_end = ?`（绑定 `[series_id, combined_start, combined_end]`），**绝不**匹配 1 月单月行 `[01-01, 01-31]` 或 2 月单月行 `[02-01, 02-28/29]`。
   - Python 侧带时区微秒精确过滤 `available_at <= cutoff`。
   - 若无可见行 → 返回 `CombinedPeriodValue(..., state=STATE_MISSING, value=None, release_id=None, available_at=None, period_start=combined_start, period_end=combined_end, period_label=COMBINED_PERIOD_LABEL, is_combined_period=True, source="no visible jan-feb combined release at cutoff; no fallback to single-month")`。
   - 最新 `available_at` 上按 `_canonical_float` 检查多载荷冲突，不一致抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)`。
   - 三态与数值校验：
     - `withdrawn` → `STATE_WITHDRAWN`、`value=None`（不复活旧值）；
     - `suppressed` → `STATE_SUPPRESSED`、`value=None`（与 missing 分离）；
     - `reported` → 校验 `_is_finite_real(value)`（否则抛 `MonthlyError("OBSERVATION_INVALID", ...)`），返回 `STATE_VALUE`、`value=float(value)`；
     - 未知状态 → 抛 `MonthlyError("OBSERVATION_INVALID", ...)`。
   - 全部四种结果态均显式携带 `period_label="1–2 月"`、`is_combined_period=True`、`period_start`、`period_end`。
4. **2 月单月位隔离**：
   - 既有 `MonthlyReport.get(series_id, date(year, 2, 1))` 在 `monthly.py` L103/L112 仅精确查询 `period_start = date(year, 2, 1)` 且 `period_end = date(year, 2, 28/29)`，与 `[year-01-01, year-02-28/29]` 严格不相交；通过 `D3-06` 在平年/闰年双场景固化回归守卫。

### 4.3 `MonthlyReport.compute_pp_change` 精确设计（`src/domains/rmb_fx/monthly.py`）

**返回数据结构与签名**：
```python
UNIT_PP = "pp"

@dataclass(frozen=True)
class PpChangeValue:
    series_id: str
    month: date
    base_month: date
    as_of: datetime
    cutoff_source: str
    unit: str
    status: str                  # "ok" | "blocked"
    base_state: str
    current_state: str
    base_value: float | None
    current_value: float | None
    pp_change: float | None
    base_release_id: str | None
    current_release_id: str | None
    blocker_code: str | None
    blocker_detail: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "base_month": self.base_month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "cutoff_source": self.cutoff_source,
            "unit": self.unit,
            "status": self.status,
            "base_state": self.base_state,
            "current_state": self.current_state,
            "base_value": self.base_value,
            "current_value": self.current_value,
            "pp_change": self.pp_change,
            "base_release_id": self.base_release_id,
            "current_release_id": self.current_release_id,
            "blocker_code": self.blocker_code,
            "blocker_detail": self.blocker_detail,
        }

def compute_pp_change(
    self,
    series_id: str,
    month: date,
    *,
    base_month: date | None = None,
    as_of: datetime | None = None,
    strict: bool = False,
) -> PpChangeValue:
```

**公式、单位、快速失败顺序与阻断码**：
1. **快速失败顺序（不受 `strict` 影响，均抛 `MonthlyError`）**：
   - 第 1 步：`curr_window = month_window(month)`，`curr_start = curr_window.period_start`；若 `base_month is not None`，`base_start = month_window(base_month).period_start`，否则 `base_start = (curr_start - timedelta(days=1)).replace(day=1)`。
   - 第 2 步：`if base_start >= curr_start: raise MonthlyError("BASE_MONTH_INVALID", f"基期月份 {base_start.isoformat()} 必须早于报告月份 {curr_start.isoformat()}")`。
   - 第 3 步：统一截面 `cutoff = curr_window.cutoff if as_of is None else as_of`，`cutoff_source = "month_window default" if as_of is None else "explicit as_of"`；`if cutoff.tzinfo is None or cutoff.tzinfo.utcoffset(cutoff) is None: raise MonthlyError("AS_OF_NAIVE", "显式 as_of 必须带时区")`。
2. **同截面取值**：
   - `base = self.get(series_id, base_start, as_of=cutoff)`
   - `current = self.get(series_id, curr_start, as_of=cutoff)`
   - 任一期若遇同 `available_at` 多载荷冲突，`MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)` 直接向上抛出。
3. **阻断判定（先基期、后当期；绝不补零、绝不借值）**：
   - 基期非可用：
     - `base.state == STATE_MISSING` → `blocker_code = "BASE_OBSERVATION_MISSING"`
     - `base.state == STATE_WITHDRAWN` → `blocker_code = "OBSERVATION_WITHDRAWN"`
     - `base.state == STATE_SUPPRESSED` → `blocker_code = "OBSERVATION_SUPPRESSED"`
     - `base.state == STATE_VALUE` 且 `not _is_finite_real(base.value)` → `blocker_code = "OBSERVATION_INVALID"`
   - 否则若当期非可用：
     - `current.state == STATE_MISSING` → `blocker_code = "OBSERVATION_MISSING"`
     - `current.state == STATE_WITHDRAWN` → `blocker_code = "OBSERVATION_WITHDRAWN"`
     - `current.state == STATE_SUPPRESSED` → `blocker_code = "OBSERVATION_SUPPRESSED"`
     - `current.state == STATE_VALUE` 且 `not _is_finite_real(current.value)` → `blocker_code = "OBSERVATION_INVALID"`
   - 否则计算 `diff = float(current.value) - float(base.value)`：
     - 若 `not math.isfinite(diff)` → `blocker_code = "OBSERVATION_INVALID"`；
     - 否则归一化 `diff = 0.0 if diff == 0.0 else diff`（消除 `-0.0`），返回 `status="ok"`、`unit="pp"`、`pp_change=diff`、`blocker_code=None`、`blocker_detail=None`。
   - 若命中任一 `blocker_code`：
     - `strict=True` → `raise MonthlyError(blocker_code, blocker_detail)`；
     - `strict=False` → 返回 `PpChangeValue(..., status="blocked", pp_change=None, base_value=_finite_or_none(base.value), current_value=_finite_or_none(current.value), blocker_code=blocker_code, blocker_detail=blocker_detail)`。

### 4.4 `MonthlyReport.get_with_prior_reference` 精确设计（`src/domains/rmb_fx/monthly.py`）

**常量、返回结构与签名**：
```python
DISPLAY_REPORTED = "reported"
DISPLAY_PENDING_RELEASE = "pending_release"
DISPLAY_WITHDRAWN = "withdrawn"
DISPLAY_SUPPRESSED = "suppressed"
DISPLAY_INVALID = "invalid"
PRIOR_REFERENCE_LABEL = "非本月值"

@dataclass(frozen=True)
class MacroWithPriorValue:
    series_id: str
    month: date
    as_of: datetime
    state: str
    value: float | None
    release_id: str | None
    available_at: datetime | None
    source: str
    display_status: str
    prior_reference: dict[str, Any] | None

    def to_json(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "month": self.month.isoformat(),
            "as_of": self.as_of.isoformat(),
            "state": self.state,
            "value": self.value,
            "release_id": self.release_id,
            "available_at": self.available_at.isoformat() if self.available_at else None,
            "selection_basis": self.source,
            "display_status": self.display_status,
            "prior_reference": dict(self.prior_reference) if self.prior_reference is not None else None,
        }

def get_with_prior_reference(
    self,
    series_id: str,
    month: date,
    *,
    as_of: datetime | None = None,
    max_lookback_months: int = 1,
) -> MacroWithPriorValue:
```

**参数与状态语义**：
1. **`max_lookback_months` 精确校验**：
   - `if isinstance(max_lookback_months, bool) or not isinstance(max_lookback_months, int) or max_lookback_months < 0:` → 立即抛 **`MonthlyError("LOOKBACK_INVALID", f"max_lookback_months 必须为非负整数（收到 {max_lookback_months!r}）")`**。
   - **`max_lookback_months == 0`**：合法；当月为 `STATE_MISSING` 时仍标 `display_status = "pending_release"`，但跳过回看循环、`prior_reference = None`。
   - **`max_lookback_months >= 1`**（默认 `1`）：仅在当月为 `STATE_MISSING` 时，按自然月倒推 `k = 1, 2, ..., max_lookback_months`（辅助函数 `_shift_month(first: date, delta_months: int) -> date` 精确处理跨年，如 `2026-01-01` 减 1 个月得 `2025-12-01`），在**同一 `cutoff`** 下依次调用 `self.get(series_id, prev_month, as_of=cutoff)`。
2. **`display_status` 完整取值域（5 态）与 `prior_reference` 规则**：
   - `current.state == STATE_VALUE` 且 `_is_finite_real(current.value)` → `display_status = "reported"`、`prior_reference = None`；
   - `current.state == STATE_VALUE` 且 `not _is_finite_real(current.value)` → `display_status = "invalid"`、`prior_reference = None`（保留原始 `current.value` 供 `_collect_macro` 识别损坏并触发 `CODE_MACRO_OBSERVATION_INVALID`）；
   - `current.state == STATE_WITHDRAWN` → `display_status = "withdrawn"`、**`prior_reference = None`**（不回看）；
   - `current.state == STATE_SUPPRESSED` → `display_status = "suppressed"`、**`prior_reference = None`**（不回看）；
   - `current.state == STATE_MISSING` → `display_status = "pending_release"`；在回看循环中：
     - 任一回看月抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS", ...)` → 直接向上抛出（D3-3）；
     - 命中首个 `prior.state == STATE_VALUE`：若 `not _is_finite_real(prior.value)`，立即抛 `MonthlyError("OBSERVATION_INVALID", ...)`；否则构造 7 键 `prior_reference` 并立刻终止循环：
       ```python
       {
           "period_month": prior.month.isoformat(),
           "value": float(prior.value),
           "release_id": prior.release_id,
           "available_at": prior.available_at.isoformat() if prior.available_at else None,
           "is_current_month": False,
           "excluded_from_attribution": True,
           "label": PRIOR_REFERENCE_LABEL,  # "非本月值"
       }
       ```
     - 若回看窗口内全部为 `missing`/`withdrawn`/`suppressed` → `prior_reference = None`。

### 4.5 `report_snapshot.py` 槽位激活的精确改动点

1. **`_collect_macro()`（`src/domains/rmb_fx/report_snapshot.py` L612–L672）**：
   - L624：`mv = report.get(sid, curr_start, as_of=cutoff)` 改为：
     `mv = report.get_with_prior_reference(sid, curr_start, as_of=cutoff, max_lookback_months=1)`
   - L625–L638（`except MonthlyError as exc:`）：
     - `err_state = "ambiguous" if exc.code == "AVAILABLE_AT_AMBIGUOUS" else "invalid"`
     - `items[sid]` 增补 `"display_status": err_state`、`"prior_reference": None`；
     - `classify_domain_issue(report_kind, "macro", exc.code)` 将 `AVAILABLE_AT_AMBIGUOUS` / `OBSERVATION_INVALID` 全部路由进 `blockers`，整份 `official` 快照 `blocked`、`summary = None`。
   - L639–L642：
     - `entry = mv.to_json()`（自动含 `display_status` 与 `prior_reference`）；
     - `entry.setdefault("state", mv.state)`；
     - `entry["value"] = _finite_or_none(entry.get("value"))`；
     - 若 `isinstance(entry.get("prior_reference"), dict)`，对其 `"value"` 同样调用 `_finite_or_none` 做纵深兜底；
     - L643–L660 的 `STATE_MISSING`/`STATE_WITHDRAWN`/`STATE_SUPPRESSED` → `advisories` 与 `STATE_VALUE` 非有限 → `CODE_MACRO_OBSERVATION_INVALID` → `blockers` 逻辑保持不变。
2. **`_build_summary()`（`src/domains/rmb_fx/report_snapshot.py` L745–L760）**：
   - `if macro.get("status") == STATUS_SKIPPED: macro_summary = None` 保持不变（`flash` 路径下 `sections["macro"]["status"] == "skipped"`、`summary["macro"] is None`）；
   - 将 L757–L760 占位硬编码改为透传：
     ```python
     "display_status": item.get("display_status"),
     "prior_reference": item.get("prior_reference"),
     ```
3. **`flash` 与 `official` 行为对照**：
   - `flash`：`RELEASE_GATE_TABLE_V1["flash"].optional_domains == ()` → `need_macro == False` → 不调用 `_collect_macro`，`sections["macro"] = {"status": "skipped", "series_ids": [], "items": {}}`，`summary["macro"] = None`，`advisories = ()`，`input_batches` 不含宏观批次；
   - `official` 当月缺数：仍走 `advisories`（`MACRO_OBSERVATION_MISSING`）、`snapshot_status == "ready"`、`ready_for_render is True`、`blockers == ()`；`summary["macro"][sid]["value"] is None`、`display_status == "pending_release"`、上月有可见值时 `prior_reference` 带 `is_current_month=False` 与 `excluded_from_attribution=True`；撤回/屏蔽时 `display_status` 为 `"withdrawn"`/`"suppressed"` 且 `prior_reference is None`。

### 4.6 `macro.series` 12 列契约、行级门禁与 Parquet 往返设计

#### 12 列清单（逐列精确对齐 `contracts.MacroSeries` L297–L312）

| 序号 | 列名 | `contracts.MacroSeries` 注解 | `SCHEMAS["macro.series"]["v1"]` SQL 类型 | 可空性 | `check_macro_series_row` 校验规则 |
|---:|---|---|---|---|---|
| 1 | `series_id` | `str` | `VARCHAR` | 非空 | `_require_text(row.series_id, "series_id")` → 失败抛 `GateError("FIELD_INVALID")` |
| 2 | `label_zh` | `str` | `VARCHAR` | 非空 | `_require_text(row.label_zh, "label_zh")` → `FIELD_INVALID` |
| 3 | `economy` | `str` | `VARCHAR` | 非空 | `_require_text(row.economy, "economy")` → `FIELD_INVALID` |
| 4 | `theme` | `str` | `VARCHAR` | 非空 | `_require_text(row.theme, "theme")` → `FIELD_INVALID` |
| 5 | `frequency` | `Frequency` | `VARCHAR` | 非空 | `check_enum(row.frequency, Frequency, "frequency")`（允许 `D`/`M`/`Q`/`E`）→ `ENUM_INVALID` |
| 6 | `measure` | `Measure` | `VARCHAR` | 非空 | `check_enum(row.measure, Measure, "measure")`（允许 `level`/`yoy_pct`/`ytd_yoy_pct`/`mom_pct`/`yield_pct`/`balance`）→ `ENUM_INVALID` |
| 7 | `unit` | `Unit` | `VARCHAR` | 非空 | `check_enum(row.unit, Unit, "unit")`（允许 `pct`/`index_pt`/`usd_mn`/`cny_mn`/`bp`）→ `ENUM_INVALID` |
| 8 | `seasonal_adjustment` | `SeasonalAdjustment` | `VARCHAR` | 非空 | `check_enum(row.seasonal_adjustment, SeasonalAdjustment, "seasonal_adjustment")`（允许 `SA`/`NSA`/`NA`/`UNKNOWN`）→ `ENUM_INVALID` |
| 9 | `provider` | `str` | `VARCHAR` | 非空 | `_require_text(row.provider, "provider")` → `FIELD_INVALID` |
| 10 | `definition` | `str` | `VARCHAR` | 非空 | `_require_text(row.definition, "definition")` → `FIELD_INVALID` |
| 11 | `tenor` | `str \| None = None` | `VARCHAR` | 可空 | 非 `None` 时执行 `_require_text(row.tenor, "tenor")`（拒绝 `""`/纯空白/非 `str`）→ `FIELD_INVALID` |
| 12 | `source_series_code` | `str \| None = None` | `VARCHAR` | 可空 | 非 `None` 时执行 `_require_text(row.source_series_code, "source_series_code")` → `FIELD_INVALID` |

- **数值字段范围核对**：经逐行核对 `src/domains/rmb_fx/contracts.py` L297–L312，`MacroSeries` 全部 12 列均为文本或文本枚举（6 个必填 `str` + 4 个必填枚举 + 2 个可选 `str | None`），**不含任何数值列**，故无数值范围校验项，亦不得臆造多余字段。
- **文件落点**：
  1. `src/domains/rmb_fx/gates.py`：导入 `Frequency`、`MacroSeries`、`Measure`、`SeasonalAdjustment`、`Unit`；新增 `check_macro_series_row(row: MacroSeries) -> MacroSeries` 并加入 `__all__`。
  2. `src/domains/rmb_fx/publish.py`：导入 `check_macro_series_row`；`ROW_GATES` 新增 `"macro.series": check_macro_series_row`。
  3. `src/domains/rmb_fx/parquet_batch.py`：
     - 导入 `Frequency`、`MacroSeries`、`Measure`、`SeasonalAdjustment`、`Unit`；
     - `SCHEMAS` 新增 `"macro.series": {"v1": {...}}`（上述 12 列，按精确字段顺序，全为 `"VARCHAR"`）；
     - 新增类型化回读函数 `read_macro_series(batch_dir: str | Path) -> list[MacroSeries]`（仿 L746–L766 `read_macro_observations`，对象不符抛 `BatchReadError("OBJECT_MISMATCH", ...)`）并导出至 `__all__`。
- **明确不进 `REQUIRES_RELEASE` 及其理由**：
  - `REQUIRES_RELEASE`（`parquet_batch.py` L159–L166）保持原有 4 个含 `release_id` 的观测对象不变，**`macro.series` 严禁加入 `REQUIRES_RELEASE`**；
  - 理由：`MacroSeries` 与 `TradingCalendarEntry`（`ref.trading_calendar`）同属无 `release_id` 列的静态/参考元数据对象，若列入 `REQUIRES_RELEASE` 将导致 `_require_release_coverage` 与 `load_releases` 无 `release_id` 可覆盖而必然失败；且符合规范 §2 与 `request.md` §2.4 要求。
- **完整往返测试构造（对齐 `ref.trading_calendar` 路径）**：
  - 构造覆盖 `Frequency.E`/`M`、`Measure.YTD_YOY_PCT`/`BALANCE`/`LEVEL`、`Unit.BP`/`PCT`、`SeasonalAdjustment.NA`/`NSA` 及可选字段有值/为 `None` 的多条 `MacroSeries`；
  - 不传 `release_batches` 直接调用 `publish_parquet_batch(BatchSpec(batch_id=..., dataset="macro.series", object_name="macro.series", schema_version="v1", rows=..., published_at=...), out)`；
  - 依次经 `read_manifest`（验证 `release_batches == ()`、12 列契约）、`load_batch`（验证 `loaded.releases == {}`、`loaded.object_name == "macro.series"`）、`read_rows`、`read_macro_series` 回读并断言与输入 `MacroSeries` 列表逐项相等；同时覆盖非法枚举/空字段拒发、列删改/类型篡改拒读及 `ViewStore` 拒载边界。

### 4.7 D2 复审 S-1 精确改法与 S-2 删除（`src/domains/rmb_fx/report_snapshot.py`）

1. **S-1 精确改法（`_collect_yield` L565–L609）**：
   - 将原混合循环拆为两侧独立记录 `spread_non_finite` 与 `change_non_finite`，对两侧所有非有限浮点均清洗为 `None`；
   - **先执行** `candidates` 分类循环（将各 `code` 按 `classify_domain_issue` 路由到 `advisories` 或 `blockers`）；
   - **再执行**按各自是否处于 `"ok"` 状态独立触发非有限阻断，并与 `blockers` 已有 `OBSERVATION_INVALID` 去重：
     ```python
     spread_non_finite: list[str] = []
     for field, value in list(spread_res.items()):
         if isinstance(value, float) and not math.isfinite(value):
             spread_res[field] = None
             spread_non_finite.append(field)
     change_non_finite: list[str] = []
     for field, value in list(change_res.items()):
         if isinstance(value, float) and not math.isfinite(value):
             change_res[field] = None
             change_non_finite.append(field)
     ...
     for code, detail in candidates:
         if classify_domain_issue(report_kind, "yield_spread", code) == "advisory":
             advisories.append(_blocker(
                 "yield_spread", key, code,
                 _advisory_detail_yield(code, detail, curr_start, base_start),
             ))
         else:
             blockers.append(_blocker("yield_spread", key, code, detail))
     ok_non_finite: list[str] = []
     if spread_res.get("spread_status") == "ok":
         ok_non_finite.extend(spread_non_finite)
     if change_res.get("change_status") == "ok":
         ok_non_finite.extend(change_non_finite)
     if ok_non_finite and not any(b["code"] == "OBSERVATION_INVALID" for b in blockers):
         blockers.append(_blocker(
             "yield_spread", key, "OBSERVATION_INVALID",
             "yield_spread 结果含非有限浮点（"
             + ", ".join(sorted(set(ok_non_finite)))
             + "），按数据损坏阻断，不静默置空",
         ))
     ```
2. **S-2 精确删除（`build_report_snapshot` L920–L921）**：
   ```diff
        fx_list, specs, macro_list = _validate_specs(
            fx_series, safe_specs, macro_series, macro_store,
            validate_safe=need_safe,
            validate_macro=need_macro,
            require_customer_conversion=policy.require_customer_conversion,
        )
   -    if not need_macro:
   -        macro_list = ()
   ```

### 4.8 兼容性影响清单

- **既有 248 条 `rmb_fx` 测试（与 25 条非 `rmb_fx` 测试）逐项评估**：
  - 247 条 `rmb_fx` 测试 + 25 条非 `rmb_fx` 测试：**100% 零改动直接成立**（核对确认 `test_rmb_fx_parquet_contract.py` L136 使用 `"safe.unknown_table"`、`test_rmb_fx_publish.py` L136 使用 `"report.snapshot"` 测试 `UNSUPPORTED_OBJECT`，均不与新登记的 `"macro.series"` 冲突）；
  - 仅 1 条（`tests/test_rmb_fx_report_snapshot.py` L1211–L1213 `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none`）按 D3-1 同步 2 行 D2 占位断言后成立，覆盖面更严、零放宽。
- **`snapshot.json` 与 `pointer.json` 顶层键集合零变化**：
  - `flash` / `official` `snapshot.json` 顶层键保持精确 **16 键**（`schema_version`, `object_name`, `report_month`, `base_month`, `report_kind`, `report_version`, `as_of`, `cutoff_source`, `rules_version`, `snapshot_status`, `ready_for_render`, `input_batches`, `blockers`, `advisories`, `sections`, `summary`）；
  - `correction_notice` `snapshot.json` 顶层键保持精确 **15 键**；
  - `pointer.json` 顶层键保持精确 **14 键**；
  - D3 **只填充** `sections["macro"]["items"][sid]` 与 `summary["macro"][sid]` 内部既有槽位 `display_status` / `prior_reference` 的语义值，不改变顶层键数，也不改变 `summary["macro"][sid]` 既有 7 键结构；`D2-13`（`test_d2_snapshot_top_level_keys_and_all_new_exports`）零改动通过。

---

## 5. 实现步骤

执行方 `Hermes` 按以下顺序严格执行，每步核对验证点：

1. **步骤 1（核对输入工作区）**：
   - 确认位于 `feat/rmb-fx-macro-special-rules` 分支、工作区干净、基线包含本 `plan.md`、未挂载任何生产数据目录。
   - 验证点：`git status --short` 为空，`git rev-parse HEAD` 包含本 `plan.md`。
2. **步骤 2（先写入 19 条新增用例用于负向对照，暂不改 `src/` 也不改既有测试）**：
   - 在 `tests/test_rmb_fx_monthly.py` 末尾追加 `D3-01` ~ `D3-11`（11 条 `test_d3_*`），新增符号（如 `StepRateValue`、`CombinedPeriodValue` 等）经模块属性在用例体内访问，保证未改源码前可 0 collection error 收集；
   - 在 `tests/test_rmb_fx_report_snapshot.py` 末尾追加 `D3-12` ~ `D3-15`（4 条 `test_d3_*`），复用 `_mod()` 延迟导入，**暂不修改** L1211–L1213 既有 D2 断言；
   - 在 `tests/test_rmb_fx_parquet.py` 末尾追加 `D3-16` ~ `D3-19`（4 条 `test_d3_*`），新增符号（`check_macro_series_row`、`read_macro_series`）在用例体内经模块属性访问。
   - 验证点：`pytest --collect-only -q -k test_d3_` 精确收集 19 条用例且 0 collection error。
3. **步骤 3（执行负向对照并留存原始证据）**：
   - 在 `src/` 零修改状态下执行第 7 节负向对照命令。
   - 验证点：精确产出 **`19 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**；完整保存输出供 `report.md` 引用。
4. **步骤 4（实现 `src/` 变更）**：
   - **4a**：更新 `src/domains/rmb_fx/monthly.py`（新增 `StepRateValue`、`CombinedPeriodValue`、`PpChangeValue`、`MacroWithPriorValue`、展示态与单位常量、`_canonical_float`/`_is_finite_real`/`_shift_month` 辅助函数，及 `MonthlyReport.get_step_rate` / `get_jan_feb_combined` / `compute_pp_change` / `get_with_prior_reference` 并更新 `__all__`；严禁改动 `MonthlyValue` 与 `get()`）；
   - **4b**：更新 `src/domains/rmb_fx/gates.py`（新增 `check_macro_series_row` 并导出）、`src/domains/rmb_fx/publish.py`（`ROW_GATES` 登记 `"macro.series"`）、`src/domains/rmb_fx/parquet_batch.py`（`SCHEMAS` 注册 `"macro.series": {"v1": ...}`、新增 `read_macro_series` 并导出，`REQUIRES_RELEASE` 保持不变）；
   - **4c**：更新 `src/domains/rmb_fx/report_snapshot.py`（`_collect_macro` 切换至 `get_with_prior_reference`、`_build_summary` 激活 `display_status`/`prior_reference` 槽位、`_collect_yield` 实施 S-1 重构、删除 L920–L921 S-2 死代码）。
   - 验证点：执行 `-k test_d3_` 全部 **`19 passed`**。
5. **步骤 5（按 D3-1 最小同步既有 D2 占位断言）**：
   - 仅同步 `tests/test_rmb_fx_report_snapshot.py` L1211–L1213 为 D3-1 定稿的四序列精确断言。
   - 验证点：`git diff --name-only 22318ff..HEAD` 严格落在允许路径内，禁止修改路径全部零 diff。
6. **步骤 6（执行隔离离线三组全量验证）**：
   - 按第 8 节记录 40 位 `local_sha` 与镜像 Python/`duckdb`/`pytest` 版本，依次运行三组 pytest。
   - 验证点：定向（`fx_monthly` **34**、`monthly` **24**、`report_snapshot` **34**、`parquet` **13**）、`rmb_fx` 全量 **267 passed**、`tests/` 全量 **292 passed**，全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`。
7. **步骤 7（撰写执行报告与脱敏自检）**：
   - 产出 `.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/report.md`，记录实现提交 SHA、`git diff --stat`、负向对照原始输出、依赖版本、三组测试原始输出及严格沿用 `AC-1` ~ `AC-11` 原始编号的验收对照表；确认无私网 IP、私有绝对路径、个人邮箱或凭据。

---

## 6. 测试矩阵

### 6.1 新增数量与四组自洽计数汇总

本轮新增 **`N = 19`** 条纯合成离线用例：
- `X = 11`（`tests/test_rmb_fx_monthly.py`）
- `Y = 4`（`tests/test_rmb_fx_report_snapshot.py`）
- `Z = 4`（`tests/test_rmb_fx_parquet.py`）
- 校验：`X + Y + Z = 11 + 4 + 4 = 19 = N`。

| 测试集 | 基线数 | 新增数 | 期望通过数 | 退出码 |
|---|---:|---:|---:|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 34 | `+0` | **34 passed** | `0` |
| `tests/test_rmb_fx_monthly.py` | 13 | `+11`（`X`） | **24 passed** | `0` |
| `tests/test_rmb_fx_report_snapshot.py` | 30 | `+4`（`Y`） | **34 passed** | `0` |
| `tests/test_rmb_fx_parquet.py` | 9 | `+4`（`Z`） | **13 passed** | `0` |
| `tests/test_rmb_fx_*.py` | 248 | `+19`（`N`） | **267 passed** | `0` |
| `tests/` 全量 | 273 | `+19`（`N`） | **292 passed** | `0` |
| 负向对照（未修源码，`-k test_d3_`） | — | `19`（`N`） | **19 failed**（`0 passed`、`0 skipped`、`0 errors`） | `1` |

### 6.2 逐条用例清单（`D3-01` ~ `D3-19`）

| 编号 | 文件与测试函数名 | 夹具要点 | 断言要点 | 对应 AC |
|---|---|---|---|---|
| `D3-01` | `tests/test_rmb_fx_monthly.py` :: `test_d3_step_rate_month_end_latest_effective_and_same_date_revision` | 发布 `E` 频政策利率阶梯行：`09-15`（`1.80`）、`10-10` 初值（`1.70`，`available_at=10-10`）与修订（`1.65`，`available_at=10-20`）、`10-10` 晚于月末的修订（`1.60`，`available_at=11-01T00:00:00+08:00`）、`11-02` 次月生效行（`1.50`，`available_at=10-25`）；另测微秒边界 `23:59:59.999999+08:00` | `get_step_rate(sid, OCT)` 返回 `StepRateValue`：`state == STATE_VALUE`、`value == 1.65`、`effective_date == date(2026, 10, 10)`、不取 `11-02` 行也不取截止后修订；`as_of=11-01T00:00:00+08:00` 才见 `1.60`；微秒边界包含生效；`to_json()` 含完整 9 键 | `AC-3` |
| `D3-02` | `tests/test_rmb_fx_monthly.py` :: `test_d3_step_rate_withdrawn_drops_node_without_resurrection_and_falls_back` | (a) `09-15`（`1.80`）+ `10-10` 先 `reported 1.70` 后同日 `withdrawn`；(b) 仅 `10-10` 先 `reported` 后 `withdrawn`；(c) 空序列 | (a) 整点剔除 `10-10`（绝不复活 `1.70`），回退取 `09-15` 得 `value == 1.80`、`effective_date == date(2026, 9, 15)`；(b)(c) 均返回 `STATE_MISSING`、`value is None`、`effective_date is None`、`release_id is None` | `AC-3` |
| `D3-03` | `tests/test_rmb_fx_monthly.py` :: `test_d3_step_rate_suppressed_preserved_without_fallback_and_excludes_monthly_rows` | (a) `09-15`（`1.80`）+ `10-10` 为 `suppressed`；(b) 仅写入整月区间行 `[2026-10-01, 2026-10-31]`（`9.99`），与 `09-15` 阶梯行并存 | (a) 必须返回 `STATE_SUPPRESSED`、`value is None`、`effective_date == date(2026, 10, 10)`，绝不回退到 `09-15`；(b) 整月区间行被彻底排除，返回 `09-15` 的 `1.80`（无阶梯行时返回 `STATE_MISSING`） | `AC-3` |
| `D3-04` | `tests/test_rmb_fx_monthly.py` :: `test_d3_step_rate_ambiguous_and_naive_as_of_errors` | (a) `10-10` 同一 `available_at`（`+08:00` 与等价 `UTC`）两条不同载荷；(b) 同刻相同载荷两 release；(c) 无时区 `as_of`；(d) 注入 `NaN` 的 `reported` 阶梯行 | (a) 抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS")` 且消息含两 `release_id`；(b) 正常返回 `STATE_VALUE`；(c) 抛 `MonthlyError("AS_OF_NAIVE")`；(d) 抛 `MonthlyError("OBSERVATION_INVALID")` | `AC-3` |
| `D3-05` | `tests/test_rmb_fx_monthly.py` :: `test_d3_jan_feb_combined_common_and_leap_year_and_non_feb_rejected` | 发布平年 `[2026-01-01, 2026-02-28]`（`5.2`）与闰年 `[2024-01-01, 2024-02-29]`（`7.0`）合并期观测，并覆盖 `withdrawn`/`suppressed`/`missing`/`AVAILABLE_AT_AMBIGUOUS`/`AS_OF_NAIVE`；以 `2026-01-01`、`2026-03-01` 调用 | 平/闰年均返回 `CombinedPeriodValue`：`state == STATE_VALUE`、`period_label == "1–2 月"`、`is_combined_period is True`、精确匹配 `02-28`/`02-29`、`to_json()` 含 12 键；三态与冲突正确；非 2 月抛 `MonthlyError("INVALID_COMBINED_MONTH")` | `AC-4` |
| `D3-06` | `tests/test_rmb_fx_monthly.py` :: `test_d3_feb_single_month_get_never_reads_jan_feb_combined_row` | 平年 `2026` 与闰年 `2024`：(a) 仅入库 `[01-01, 02-28/29]` 合并期行；(b) 同库并存 `[01-01, 02-28/29]`（`5.2`）与 `[02-01, 02-28/29]`（`4.1`） | (a) 既有 `report.get(sid, date(year, 2, 1))` 返回 `STATE_MISSING`、`value is None`（绝不误读合并期），`get_jan_feb_combined` 返回 `5.2`；(b) `get()` 只返 `4.1`、`get_jan_feb_combined()` 只返 `5.2` | `AC-4` |
| `D3-07` | `tests/test_rmb_fx_monthly.py` :: `test_d3_compute_pp_change_formula_same_cutoff_and_fast_fail` | 9 月初值 `1.5`（`09-25` 可见）、9 月修订 `1.6`（`10-15` 可见）与 9 月晚修订 `1.9`（`11-05` 可见），10 月 `2.3`（`10-20` 可见）；另测平盘 `2.0 → 2.0` 与显式 `as_of=10-01` | 显式 `as_of=10-01` 前仅见 9 月 `1.5`；缺省 `as_of=None` 两期统一收敛至 10 月末 `cutoff`（见 9 月 `1.6` 不见 `1.9`）；单独 `1.5 → 2.3` 得 `pp_change == pytest.approx(0.8)`、`unit == "pp"`、`status == "ok"`；平盘无 `-0.0`；`base_month >= month` 抛 `BASE_MONTH_INVALID`、无时区抛 `AS_OF_NAIVE` | `AC-5` |
| `D3-08` | `tests/test_rmb_fx_monthly.py` :: `test_d3_compute_pp_change_blocks_on_missing_withdrawn_suppressed_invalid_and_ambiguous` | 分别构造基期缺失、当期缺失、撤回、屏蔽、DuckDB 注入 `NaN`/`Inf` 及同刻多载荷冲突 6 类场景 | `strict=False` 均返回 `status == "blocked"`、`pp_change is None` 且精确给出 `BASE_OBSERVATION_MISSING` / `OBSERVATION_MISSING` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED` / `OBSERVATION_INVALID`；`strict=True` 抛对应 `MonthlyError`；同刻冲突直接抛 `AVAILABLE_AT_AMBIGUOUS` | `AC-5` |
| `D3-09` | `tests/test_rmb_fx_monthly.py` :: `test_d3_get_with_prior_reference_reported_pending_withdrawn_suppressed` | 同 `cutoff` 下构造 5 序列：当月有值、当月缺但上月有值、当月缺且上月亦缺、当月 `withdrawn`（上月有值）、当月 `suppressed`（上月有值） | `display_status` 依次为 `"reported"` / `"pending_release"` / `"pending_release"` / `"withdrawn"` / `"suppressed"`；仅第 2 序列返回 7 键 `prior_reference`（含 `is_current_month=False`、`excluded_from_attribution=True`、`label="非本月值"`）；其余 4 序列（含撤回/屏蔽）`prior_reference is None` | `AC-6` |
| `D3-10` | `tests/test_rmb_fx_monthly.py` :: `test_d3_get_with_prior_reference_lookback_semantics_and_ambiguous_prior_raises` | (a) `max_lookback_months=0`（上月有值及上月冲突两子组）；(b) `max_lookback_months=2` 跨年 `2026-01` 回看 `2025-11`；(c) 负数/`bool`/浮点 `max_lookback_months`；(d) 当月缺且上月 `AVAILABLE_AT_AMBIGUOUS`；(e) 当月缺且上月注入 `NaN` | (a) 均返 `"pending_release"` 且 `prior_reference is None`（不查上期）；(b) 准确回看至 `2025-11-01`；(c) 抛 `MonthlyError("LOOKBACK_INVALID")`；(d) 抛 `MonthlyError("AVAILABLE_AT_AMBIGUOUS")`（D3-3）；(e) 抛 `MonthlyError("OBSERVATION_INVALID")` | `AC-6` |
| `D3-11` | `tests/test_rmb_fx_monthly.py` :: `test_d3_monthly_exports_and_existing_get_contract_preserved` | 检查 `monthly.__all__` 导出清单与既有 `MonthlyReport.get()` 返回实例 | 既有 11 项与新增类型/常量全部在 `monthly.__all__` 中；`get()` 返回类型仍为 `MonthlyValue`、`to_json()` 保持 8 键无漂移 | `AC-1`, `AC-3`, `AC-4` |
| `D3-12` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d3_official_activates_macro_display_status_and_prior_reference_without_blocking` | 完整 FX+SAFE+利差 + 5 序列宏观（`reported` / 缺当月有上月 / 双月缺 / `withdrawn`+有上月 / `suppressed`+有上月），构建 `official`（两次不同 `generated_at` + 落盘回放）及同 store 下构建 `flash` | `official` `ready`、`blockers == ()`、4 条 `advisories`；5 序列 `display_status` 精确对应；仅缺当月有上月序列填 `prior_reference`（`is_current_month=False`、`excluded_from_attribution=True`、`label="非本月值"`）且其 `value is None`；撤回/屏蔽 `prior_reference is None`；哈希确定且离线回放一致；`flash` 仍 `skipped`、`summary["macro"] is None` | `AC-6` |
| `D3-13` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d3_official_blocks_when_macro_prior_reference_is_ambiguous` | 10 月 `cn_pmi` 缺失，但 9 月在同 `cutoff` 下存在两条同 `available_at` 不同载荷 | `official` `strict=False` 返回 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`、`("macro", "cn_pmi", "AVAILABLE_AT_AMBIGUOUS")` 在 `blockers` 且不在 `advisories`；`strict=True` 抛 `ViewError("SNAPSHOT_BLOCKED")` | `AC-6` |
| `D3-14` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d3_s1_yield_spread_ok_non_finite_with_base_missing_advisory_must_block` | (a) monkeypatch `monthly_spread` 返回 `ok`+`NaN`，`compute_spread_change` 返回 `blocked`+`BASE_OBSERVATION_MISSING`；(b) 对称：`monthly_spread` 返回 `blocked`+`OBSERVATION_MISSING`，`compute_spread_change` 返回 `ok`+`Inf` | 两组均 `snapshot_status == "blocked"`、`ready_for_render is False`、`summary is None`、`("yield_spread", "cn_us_10y", "OBSERVATION_INVALID")` 在 `blockers` 精确出现 1 次且不在 `advisories`；非有限字段已清洗为 `None` 且 `payload_bytes` 可 JSON 解析 | `AC-8` |
| `D3-15` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d3_s2_redundant_need_macro_dead_code_removed` | 通过 `inspect.getsource(mod.build_report_snapshot)` 检查源码，同时运行 `flash` + `macro_series=("cn_cpi_yoy",)` + `macro_store=None` | 源码中不存在 `if not need_macro:` 冗余分支；`flash` 行为仍返回 `ready`、`sections["macro"]["status"] == "skipped"`、`summary["macro"] is None` | `AC-8` |
| `D3-16` | `tests/test_rmb_fx_parquet.py` :: `test_d3_macro_series_parquet_round_trip_without_release_and_contract_alignment` | 构造 3 条 `MacroSeries`（覆盖 `Frequency.E`/`M`、`Measure.YTD_YOY_PCT`/`BALANCE`/`LEVEL`、`Unit.BP`/`PCT`、`SeasonalAdjustment.NA`/`NSA`，含可选列有值与 `None`），无 `release_batches` 发布 Parquet 与 JSONL 批次 | `SCHEMAS["macro.series"]["v1"]` 12 列与 `MacroSeries` 一一对齐、`"macro.series" not in REQUIRES_RELEASE`、`"macro.series" in ROW_GATES`；`read_manifest`/`load_batch`（`releases == {}`）/`read_rows`/`read_macro_series` 往返全等；`publish_batch` 成功 | `AC-7` |
| `D3-17` | `tests/test_rmb_fx_parquet.py` :: `test_d3_macro_series_gate_rejects_illegal_enums_and_blank_fields` | 逐项构造：6 必填文本为空/空白、2 可选文本为空串/空白、4 枚举为裸字符串或非法值、重复 `series_id` | 文本非法抛 `GateError("FIELD_INVALID")`、枚举非法抛 `GateError("ENUM_INVALID")`、重复主键抛 `GateError("DUPLICATE_BUSINESS_KEY")`；失败后不留任何批次目录、`manifest.json` 或 `.staging-*` | `AC-7` |
| `D3-18` | `tests/test_rmb_fx_parquet.py` :: `test_d3_macro_series_schema_tampering_rejected_on_read` | 发布合法 `macro.series` 批次后分别：(a) 删去 `source_series_code` 列并重写哈希；(b) 将 `tenor` 改写为 `DOUBLE` 并重写哈希；(c) 对 `macro.observation` 批次调用 `read_macro_series` | 分别精确抛 `BatchReadError("SCHEMA_COLUMN_MISMATCH")`、`BatchReadError("SCHEMA_TYPE_MISMATCH")`、`BatchReadError("OBJECT_MISMATCH")` | `AC-7` |
| `D3-19` | `tests/test_rmb_fx_parquet.py` :: `test_d3_view_store_keeps_single_responsibility_rejecting_macro_series` | 发布合法 `macro.series` Parquet 批次后传入 `ViewStore().load([man.path])` | 抛 `ViewError("VIEW_SCOPE_UNSUPPORTED")`，且 `store.count() == {"obs": 0, "release": 0}`，证明 `ViewStore` 保持单职责隔离 | `AC-1`, `AC-7` |

---

## 7. 负向对照程序

**执行时机**：步骤 2 完成（`D3-01` ~ `D3-19` 已写入三个测试文件，既有 248 条 `rmb_fx` 测试与全部 `src/` 文件零修改）后立即执行。

**确切命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_monthly.py tests/test_rmb_fx_report_snapshot.py tests/test_rmb_fx_parquet.py -k test_d3_"
```

**期望输出与判定标准**：
- 退出码必须精确为 **`1`**（严禁为 `0`，严禁为 collection error 对应的 `2`）；
- pytest 汇总行必须精确为 **`19 failed`**（`0 passed`、`0 skipped`、`0 errors`）。
- **未改源码时各条必然失败原因**：
  - `D3-01` ~ `D3-04`：现网 `MonthlyReport` 无 `get_step_rate`（`AttributeError`）；
  - `D3-05`、`D3-06`：现网 `MonthlyReport` 无 `get_jan_feb_combined`（`AttributeError`）；
  - `D3-07`、`D3-08`：现网 `MonthlyReport` 无 `compute_pp_change`（`AttributeError`）；
  - `D3-09`、`D3-10`：现网 `MonthlyReport` 无 `get_with_prior_reference`（`AttributeError`）；
  - `D3-11`：现网 `monthly.__all__` 不含 `StepRateValue` 等新增导出（`AssertionError`）；
  - `D3-12`：现网 `report_snapshot.py` L758–L759 硬编码 `display_status = None`、`prior_reference = None`（`AssertionError`）；
  - `D3-13`：现网 `_collect_macro` 仅调用 `report.get()` 不回看上期，误返 `ready` 而非 `blocked`（`AssertionError`）；
  - `D3-14`：现网 `_collect_yield` L588–L590 要求双侧同时 `ok` 才报 `OBSERVATION_INVALID`，单侧 `ok + NaN` 遇 `BASE_OBSERVATION_MISSING` 时误返 `ready`（`AssertionError`）；
  - `D3-15`：现网 `build_report_snapshot` L920–L921 仍含 `if not need_macro: macro_list = ()` 死代码（`AssertionError`）；
  - `D3-16`、`D3-18`、`D3-19`：现网 `parquet_batch.SCHEMAS` 与 `publish.ROW_GATES` 未登记 `"macro.series"`，发布直接抛 `PublishError("UNSUPPORTED_OBJECT")`；
  - `D3-17`：现网 `gates.py` 无 `check_macro_series_row`（`AttributeError`）。

---

## 8. 验证命令

所有本地隔离验证均须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`HOME=/tmp`、不挂载任何生产数据目录的容器中执行，并预先记录完整 40 位 SHA 与镜像内版本：

```bash
# 0. 记录当前代码快照 40 位 SHA 与镜像 Python/依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组 pytest：定向回归（期望：fx_monthly 34 passed、monthly 24 passed、report_snapshot 34 passed、parquet 13 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_parquet.py"

# 2. 第 2 组 pytest：rmb_fx 全量回归（期望：267 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 第 3 组 pytest：仓库全量回归（期望：292 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-11）

以下编号将由 `report.md` 逐条原样引用，严禁合并或重排：

- **AC-1（路径范围、契约隔离与既有覆盖保真）**：`git diff --name-only 22318ff..HEAD` 仅包含允许路径（`monthly.py`、`gates.py`、`publish.py`、`parquet_batch.py`、`report_snapshot.py`、`test_rmb_fx_monthly.py`、`test_rmb_fx_report_snapshot.py`、`test_rmb_fx_parquet.py` 及 `.ai/tasks/20261214-rmb-fx-macro-special-rules/` 文档）；`contracts.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`view.py`、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` 零改动；`MonthlyValue` 与 `MonthlyReport.get()` 签名/格式不变；`snapshot.json`（16/15 键）与 `pointer.json`（14 键）顶层键不变；`ViewStore` 保持仅消费 `macro.observation` 的单职责隔离（拒载 `macro.series` 抛 `VIEW_SCOPE_UNSUPPORTED`）；既有 248 条 `rmb_fx` 测试仅对 `tests/test_rmb_fx_report_snapshot.py` L1211–L1213 按 D3-1 同步，零放宽门禁、零删减覆盖面。
- **AC-2（负向对照有效）**：未改 `src/` 前执行第 7 节命令，精确产出 **`19 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**。
- **AC-3（`E` 频政策利率阶梯两段式选版）**：`MonthlyReport.get_step_rate()` 通过全部场景验证：正常月末取 `<= period_end` 最新生效日、同生效日修订与 `cutoff` 微秒边界、最新生效日 `withdrawn` 整点剔除（不复活同日旧值并回退至上一有效生效日）、无剩余节点返 `STATE_MISSING`、最新生效日 `suppressed` 保留状态不回退更早生效日、整月区间行不混入、`AVAILABLE_AT_AMBIGUOUS` 与 `AS_OF_NAIVE` 及 `OBSERVATION_INVALID` 精确报错。
- **AC-4（1–2 月合并期隔离与显式读取）**：`MonthlyReport.get_jan_feb_combined()` 正确适配平年（`02-28`）与闰年（`02-29`）并显式携带 `period_label="1–2 月"`、`is_combined_period=True`、`period_start`/`period_end` 及三态/冲突校验；非 2 月调用抛 `MonthlyError("INVALID_COMBINED_MONTH")`；既有 2 月单月 `MonthlyReport.get(sid, date(year, 2, 1))` 在平年与闰年下均绝不误读 `[01-01, 02-28/29]` 合并期行。
- **AC-5（同比百分点变动 `compute_pp_change`）**：验证 `1.5 → 2.3 = +0.8 pp`（`unit == "pp"`）；缺省 `as_of=None` 两期统一收敛至当月 `month_window(month).cutoff`；`base_start >= curr_start` 快速失败抛 `BASE_MONTH_INVALID`；无时区抛 `AS_OF_NAIVE`；任一期缺失/撤回/屏蔽/非有限均阻断（不补零不借值），同刻多载荷抛 `AVAILABLE_AT_AMBIGUOUS`。
- **AC-6（`get_with_prior_reference` 与 `report_snapshot` 槽位激活）**：`get_with_prior_reference()` 正确处理 `display_status` 5 态、`max_lookback_months`（`0` 不回看、负/非整数抛 `LOOKBACK_INVALID`、`>=1` 同 `cutoff` 回看）与上期 `AVAILABLE_AT_AMBIGUOUS` 立即抛出（D3-3）；`report_snapshot` 在 `official` 下激活 `display_status` 与 `prior_reference`：当月未公布且上月有值时 `official` 仍 `ready`（`advisories` 含 `MACRO_OBSERVATION_MISSING`）、`value is None`、`display_status == "pending_release"`、`prior_reference` 带 `is_current_month=False`、`excluded_from_attribution=True`、`label="非本月值"`；撤回/屏蔽时（即使上月有值）`prior_reference is None`；上期冲突时 `official` 阻断；`flash` 仍保持 `skipped`、`summary["macro"] is None`。
- **AC-7（`macro.series` 元数据批次契约与行级门禁）**：`gates.check_macro_series_row` 完成必填非空、可选非空白、四枚举合法校验（含 `Frequency.E`、`Measure.YTD_YOY_PCT`/`BALANCE`、`Unit.BP`）；`publish.ROW_GATES` 与 `parquet_batch.SCHEMAS["macro.series"]["v1"]`（12 列精确对齐 `MacroSeries`）登记完毕且不进 `REQUIRES_RELEASE`；Parquet 发布/回读往返、列篡改拒读及非法枚举/空字段拒发测试全部通过。
- **AC-8（D2 复审 S-1 回归与 S-2 死代码清理）**：「利差当期 `ok + NaN` + 基期 `BASE_OBSERVATION_MISSING`」与对称场景均使整份快照 `blocked` 且 `blockers` 精确含 1 条 `OBSERVATION_INVALID`（不进 `advisories`、非有限值清洗为 `None`）；`report_snapshot.py` 原 L920–L921 冗余死代码 `if not need_macro: macro_list = ()` 已移除。
- **AC-9（离线三组测试与四组计数精确达标）**：在冻结镜像、`--network none`、`:ro`、`HOME=/tmp` 下全部通过，退出码 `0`、`0 failed`、`0 skipped`、`0 errors`，计数精确为：`fx_monthly` **34** / `monthly` **24** / `report_snapshot` **34** / `parquet` **13** / `rmb_fx` 全量 **267** / `tests/` 全量 **292**。
- **AC-10（双绿评审门槛与合并策略）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。
- **AC-11（执行报告与脱敏规范）**：`report.md` 的验收对照表严格逐条沿用本计划 `AC-1` ~ `AC-11` 原始编号，不得合并或重排；文档与提交不含私网 IP、私有绝对路径、个人邮箱或凭据。

---

## 10. 风险、回滚、非目标与「不建议做的事」

### 10.1 主要风险与防控

1. **DuckDB `DOUBLE` 时间戳微秒舍入风险**：`release.available_at_epoch` 为 64 位浮点，月末 `23:59:59.999999+08:00` 可能与次月零点在浮点比较中发生边界漂移。防控：`get_step_rate` 与 `get_jan_feb_combined` 在 Python 侧对 `available_at_iso` 解析为带时区 `datetime` 后执行微秒精确比较 `available_at <= cutoff`。
2. **负向对照触发 collection error（退出码 `2`）风险**：若在测试文件顶层直接 `from ... import StepRateValue` / `check_macro_series_row` / `read_macro_series`，未改 `src/` 时会在收集阶段崩溃而非运行期 `19 failed`。防控：新符号均通过模块属性在测试函数体内延迟访问。
3. **上期参考误污染当月值或掩盖撤回/屏蔽**：防控：`prior_reference` 仅作为独立嵌套对象输出且强标 `is_current_month=False`、`excluded_from_attribution=True`、`label="非本月值"`，当月 `value` 保持 `None`；`withdrawn` / `suppressed` 路径恒不回看、`prior_reference is None`。
4. **单侧非有限浮点与 advisory 混杂导致静默漏报**：防控：按 §4.7 将判定后置至 `candidates` 分类之后，按 `spread_res`/`change_res` 各自 `status == "ok"` 独立触发并去重。

### 10.2 回滚方案

- **未合并 PR**：直接关闭 PR 或在 `feat/rmb-fx-macro-special-rules` 分支重置至 `22318ff`，`main` 零影响。
- **已合并 PR**：通过新 PR 对合并提交执行标准 `git revert -m 1 <merge_commit_sha>`，禁止 `git reset --hard` 或 force-push 改写 `main` 历史（严格遵循 `.ai/policies/ci-gate.md` §8.3）。

### 10.3 明确非目标

- 不修改 `contracts.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`view.py`、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml`；
- 不实现 D4 离线渲染器、HTML/PDF 模板或人工政策事件清单；
- 不引入新第三方依赖，不改容器镜像，不触碰生产数据目录或联网源。

### 10.4 不建议做的事

1. **不要改动 `MonthlyValue` 或 `MonthlyReport.get()` 签名与返回键**：`get()` 是既有月报契约基石，强行在 `MonthlyValue` 上叠加 `effective_date` / `is_combined_period` / `prior_reference` 会污染所有既有调用方与快照单月语义。
2. **不要把 `macro.series` 塞进 `ViewStore` 或 `REQUIRES_RELEASE`**：`ViewStore` 只消费带 `release_id` 的 `macro.observation`，混入无 `release_id` 的静态元数据表会破坏单职责边界与引用覆盖不变量。
3. **不要在 `get_with_prior_reference` 遇到上期 `AVAILABLE_AT_AMBIGUOUS` 时静默跳过继续查更早月份**：静默吞掉版本冲突违反规范 §5，且可能用更旧无冲突月份掩盖数据完整性故障。
4. **不要在 `get_step_rate` 遇到最新生效日 `suppressed` 时回退到上一生效日**：`suppressed` 代表源端显式屏蔽最新政策节点，回退旧利率属于虚假报价，必须保留 `STATE_SUPPRESSED`。
5. **不要为省事在 `tests/test_rmb_fx_report_snapshot.py` L1211–L1213 删除断言或改为 `in (None, ...)`**：必须同步为精确激活态断言，保持门禁零放宽。
