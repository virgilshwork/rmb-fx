# Round-01 实施计划：修复 FX 人民币升幅方向口径与 CFETS 勾稽差值留痕（Task D1）

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-appreciation-formula` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 所属阶段 | `Task D1`（总体推进顺序：`D1 → D2 → D3 → D4 → D5`，本轮仅实施 `D1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `f240e98611cf22c0f411746daaf9e2498cba6470`（短 SHA：`f240e986`） |
| 任务分支与 PR 目标 | `fix/rmb-fx-appreciation-formula` → `main` |
| 规划输入 HEAD | `17a4d78f8818b293c6053bf82b8bb95a7b2c58b8`（短 SHA：`17a4d78`，含 `request.md`） |
| 规划方 / 执行方 | `agy` / `Hermes` |
| 规划产物 | `.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/plan.md` |
| 执行方产物 | `.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md` |
| 允许修改路径 | `src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_report_snapshot.py`、`.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md` |
| 裁决边界 | 仅用于离线代码与合成夹具测试，不构成生产变更授权 |

**既有基线计数（必须沿用，不得破坏既有 247 条测试）**：

| 测试范围 | 基线计数 |
|---|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 26 条 |
| `tests/test_rmb_fx_report_snapshot.py` | 12 条 |
| `tests/test_rmb_fx_*.py` | 222 passed |
| `tests/` 全量 | 247 passed |

---

## 2. 现状基线核对

以下事实全部核对自 HEAD `17a4d78` 源码与测试文件实际行号：

### 2.1 `src/domains/rmb_fx/fx_monthly.py`

1. **错误码常量（L35–L43）**：
   - `CODE_CALENDAR_UNCOVERED = "CALENDAR_UNCOVERED"`（L35）
   - `CODE_OBSERVATION_MISSING = "OBSERVATION_MISSING"`（L36）
   - `CODE_FX_BASIS_MISMATCH = "FX_BASIS_MISMATCH"`（L37）
   - `CODE_BASE_OBSERVATION_MISSING = "BASE_OBSERVATION_MISSING"`（L38）
   - `CODE_OBSERVATION_WITHDRAWN = "OBSERVATION_WITHDRAWN"`（L39）
   - `CODE_OBSERVATION_SUPPRESSED = "OBSERVATION_SUPPRESSED"`（L40）
   - `CODE_BASE_VALUE_ZERO = "BASE_VALUE_ZERO"`（L41）
   - `CODE_FLASH_BLOCKED = "FLASH_BLOCKED"`（L42）
   - `CODE_BASE_MONTH_INVALID = "BASE_MONTH_INVALID"`（L43）
   - 当前无 `CODE_CURRENT_VALUE_ZERO` 及公式字符串常量。
2. **`RULES` 序列登记口径（L89–L114）**：
   - `USDCNY`（`"fx.usd_cny"`，L90–L97）：`instrument_kind="bilateral_rate"`、`calendar_version="cal-cny-2026"`、`time_basis="16:30 CST closing"`。
   - `USDCNH`（`"fx.usd_cnh"`，L98–L105）：`instrument_kind="bilateral_rate"`、`calendar_version="cal-cnh-2026"`、`time_basis="17:00 HKT closing"`。
   - `CFETS`（`"cfets.rmb_index"`，L106–L113）：`instrument_kind="index_level"`、`calendar_version="cal-cfets-2026"`、`time_basis=None`。
3. **`_validate_series_basis`（L663–L688）与 `check_fx_comparable`（L691–L718）**：
   - `_validate_series_basis` 校验 `bilateral_rate` 的 `quote_direction` 必为 `"cny_per_usd"` 或 `"usd_per_cny"`（L672）且 `time_basis == rule.time_basis`（L677）；`index_level` 的 `quote_direction` 与 `time_basis` 必为 `None`（L683）。
   - `check_fx_comparable` 校验基期与当期 `series_id`、`instrument_kind`、`calendar_version`、`time_basis` 及双边 `quote_direction` 一致（不自动倒数）。
4. **`FxStore.compute_mom`（L495–L594）**：
   - L513–L528：初始化顶层 `result` 字典（14 个初始键：`series_id`、`report_month`、`base_month`、`as_of`、`instrument_kind`、`calendar_version`、`time_basis`、`self_mom_pct`、`self_mom_source`、`official_mom_pct`、`official_mom_source`、`mom_status`、`blocker_code`、`blocker_detail`）。
   - L530–L542：调用 `self.get` 获取 `base` 与 `current`；若抛非 `AS_OF_NAIVE` / `UNKNOWN_SERIES` 的 `ViewError` 且 `strict=False`，写入 `blocker_code`/`blocker_detail`/`base_state=None`/`current_state=None` 后提前返回 `result`。
   - L544–L550：写入 `base_state`、`current_state`、`base_value`、`current_value`、`quote_direction`。
   - L552–L555：当期为 `value` 且 `instrument_kind == "index_level"` 且 `official_mom_pct is not None` 时，写入 `result["official_mom_pct"]` 与 `result["official_mom_source"] = "official:cfets.announcement"`。
   - L559–L581：阻断校验链依次为 `base missing`（L559）→ `current missing`（L562）→ `withdrawn`（L565）→ `suppressed`（L568）→ `check_fx_comparable`（L573）→ 非有限值 `not (math.isfinite(base["value"]) and math.isfinite(current["value"]))`（L577）→ 基期零值 `base["value"] == 0.0`（L579，报 `CODE_BASE_VALUE_ZERO`）。**当前缺失当期零值 `current["value"] == 0.0` 除零校验**。
   - L589–L593：计算并写入：
     - **`self_mom_pct` 现网计算表达式（L591）**：`(current["value"] - base["value"]) / base["value"] * 100.0`（注：`request.md` 第 1 节行 15 约略记为 L583，实际在 HEAD `17a4d78` 位于 **L591**）。
     - `self_mom_source`（L592）：`"computed:fx.price_month_end"`。
5. **`FxStore.flash_report`（L596–L653）**：
   - L642–L652：`report["conclusion"][sid]` 既有 **6 个字段**：
     1. `level`（L644）
     2. `level_source`（L645）
     3. `self_mom_pct`（L646）
     4. `self_mom_source`（L647）
     5. `official_mom_pct`（L648）
     6. `official_mom_source`（L649）
6. **模块 `__all__`（L721–L725）**：共 17 个导出符号，尚未包含 `CODE_CURRENT_VALUE_ZERO`、`FORMULA_CNY_PER_USD`、`FORMULA_USD_PER_CNY`。

### 2.2 `src/domains/rmb_fx/report_snapshot.py`

1. **`DEFAULT_FX_SERIES`（L51）**：`(USDCNY, USDCNH, CFETS)`。
2. **`_collect_fx`（L288–L321）**：直接消费 `fx_store.flash_report(..., raise_on_block=False)`，透传 `blockers` 中的 `code`/`detail`；因此 `compute_mom` 新增的 `CODE_CURRENT_VALUE_ZERO` 会自动上浮为 `section="fx"` 的快照阻断，无需改动 `_collect_fx`。
3. **`_build_summary` 的 `fx` 分支（L460–L475）**：每个 `fx_summary[sid]` 既有 **9 个字段**：
   1. `level`（L466）
   2. `level_source`（L467）
   3. `self_mom_pct`（L468）
   4. `self_mom_source`（L469）
   5. `official_mom_pct`（L470）
   6. `official_mom_source`（L471）
   7. `instrument_kind`（L472）
   8. `quote_direction`（L473）
   9. `time_basis`（L474）
4. **确定性序列化（L206–L233）**：`_normalize_json_value` 递归规整键值、拒绝非有限浮点（`CODE_SNAPSHOT_NON_FINITE`）、将 `-0.0` 归零为 `0.0`；`canonical_json_bytes` 以 `sort_keys=True, separators=(",", ":"), allow_nan=False` 输出 UTF-8 字节流供 SHA-256 计算。

### 2.3 `src/domains/rmb_fx/contracts.py`

- `QuoteDirection`（L89–L93）：`USD_PER_CNY = "usd_per_cny"`（L92）、`CNY_PER_USD = "cny_per_usd"`（L93）。
- `InstrumentKind`（L96–L100）：`BILATERAL_RATE = "bilateral_rate"`（L99）、`INDEX_LEVEL = "index_level"`（L100）。

### 2.4 既有 247 条测试断言兼容性核查（dict 全等 vs 键子集）

逐文件审计全部既有测试对 `compute_mom`、`flash_report`、`report_snapshot` 的断言方式：

| 文件与用例 | 断言形态 | 受新增字段影响评估 |
|---|---|---|
| `tests/test_rmb_fx_fx_monthly.py`（L595–L615、L628–L643、L664–L722、L784–L807、L832–L840、L865–L900） | 全部为**单键/键子集断言**（如 `cny["self_mom_pct"] == ...`、`flash["conclusion"][USDCNY]["self_mom_pct"] == ...`），无 `compute_mom` 或 `conclusion` 的 dict 全等断言 | 保留 `self_mom_pct` 原义与公式，不改删既有键 → **零破坏** |
| `tests/test_rmb_fx_fx_monthly.py`（L814–L818、L906） | 对 `fx_monthly.__all__` 使用成员包含断言（`assert name in mod.__all__`） | 仅向 `__all__` 追加新常量 → **零破坏** |
| `tests/test_rmb_fx_report_snapshot.py` `RS-01`（L298–L302、L325–L342） | 对 `summary["fx"][USDCNY]` 与 `summary["fx"][CFETS]` 使用**键子集断言**（`level`、`self_mom_pct`、`instrument_kind`、`official_mom_pct`），对 `mod.__all__` 使用成员包含断言 | 保留全部既有 9 键及原值 → **零破坏** |
| `tests/test_rmb_fx_report_snapshot.py` `RS-02`（L348–L368） | 比较同一代码版本跨 `generated_at` 与跨加载顺序的 `manifest_sha256` 相等性，无硬编码历史哈希常量 | 新增字段值完全确定性 → **零破坏** |
| `tests/test_rmb_fx_report_snapshot.py` `RS-09`（L628–L630） | **dict 全等断言**（`loaded.payload == built.payload`、`loaded.summary == built.summary`），但比较的是同次运行落盘与离线回放结果 | 新增 3 字段均为 JSON 原生类型（有限 `float` / `str` / `None`），JSON 往返逐键保真 → **零破坏** |
| 其余 209 条测试（`test_rmb_fx_*.py` 其他 184 条 + 非 `rmb_fx` 25 条） | 不消费 `compute_mom` / `flash_report` / `summary["fx"]` 返回字典 | **零破坏** |

**结论**：严格保留 `self_mom_pct` 原计算式 `(current["value"] - base["value"]) / base["value"] * 100.0` 且不改删既有键名，即可确保既有 **247 条测试全部原样通过，零修改、零放宽**。

---

## 3. 口径裁决

对 `request.md` 边界细节逐条给出唯一终局裁决，执行方须严格照此实现：

### a. `rmb_appreciation_pct` 在 `compute_mom` 返回体中的层级
- **最终值**：三个新增字段 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp` 全部置于 `compute_mom()` 返回字典的**顶层**，与 `self_mom_pct`、`self_mom_source`、`official_mom_pct`、`official_mom_source` 平级，且在 `result` 字典初始化阶段（L513–L528）即预置为 `None`。
- **依据**：`compute_mom()` 返回体为扁平结构，预置顶层键可保证所有退出路径（含 `self.get()` 抛出 `ViewError` 后的提前返回路径 L533–L542、各类阻断返回路径 L583–L587、以及成功路径 L589–L594）均拥有一致的键集合，调用方与 `flash_report()` 可直接以 `res["..."]` 读取。

### b. `cny_per_usd` 与 `usd_per_cny` 的公式字符串定名
- **最终值**：定义为模块常量并导出至 `__all__`：
  - `FORMULA_CNY_PER_USD = "base / current - 1"`（对应 `instrument_kind == "bilateral_rate"` 且 `quote_direction == "cny_per_usd"`）
  - `FORMULA_USD_PER_CNY = "current / base - 1"`（对应 `instrument_kind == "bilateral_rate"` 且 `quote_direction == "usd_per_cny"`）
  - 对应 `rmb_appreciation_pct` 数值一律采用**百分数标度**（即比率乘以 `100.0`），与 `self_mom_pct`、`official_mom_pct` 单位完全一致（例如 `+0.7519` 表示 `+0.7519%`）。
- **依据**：逐字锁定 `request.md` §2.2 指定字面量，禁止在字符串中追加 `* 100`、`* 100.0` 或中文字样，防止下游精确字符串匹配漂移。

### c. `current == 0.0` 阻断适用范围与除零校验顺序
- **最终值**：**按各自公式的除数显式校验**——
  1. `base["value"] == 0.0` → 阻断 `CODE_BASE_VALUE_ZERO`（`"BASE_VALUE_ZERO"`）：对**所有** `instrument_kind`（`bilateral_rate` 与 `index_level`）与**两种** `quote_direction`（`cny_per_usd` 与 `usd_per_cny`）统一生效（沿用现网 L579–L581），因为 `self_mom_pct` 及 `usd_per_cny` 升幅均以 `base["value"]` 为分母。
  2. `current["value"] == 0.0` → 阻断 `CODE_CURRENT_VALUE_ZERO`（`"CURRENT_VALUE_ZERO"`）：**仅在 `instrument_kind == "bilateral_rate"` 且 `current["quote_direction"] == "cny_per_usd"` 时生效**，因为仅该分支以 `current["value"]` 为分母（`base / current - 1`）。`usd_per_cny`（分母为 `base`）与 `index_level`（分母为 `base`）不以 `current` 为分母，不因 `current == 0.0` 触发 `CODE_CURRENT_VALUE_ZERO`。
  3. **校验优先级**：`非有限值校验（CODE_FX_BASIS_MISMATCH）` → `base["value"] == 0.0（CODE_BASE_VALUE_ZERO）` → `cny_per_usd 且 current["value"] == 0.0（CODE_CURRENT_VALUE_ZERO）`。当 `cny_per_usd` 的 `base` 与 `current` 同时为 `0.0` 时，固定报 `CODE_BASE_VALUE_ZERO`。Python 中 `-0.0 == 0.0` 为 `True`，上述等值判断同时拦截 `+0.0` 与 `-0.0`。
  4. 当 `cny_per_usd` 触发 `CODE_CURRENT_VALUE_ZERO` 时，整条 `compute_mom` 遵循 Fail-Closed：`mom_status = "blocked"`，`self_mom_pct`、`self_mom_source`、`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp` 全部保持 `None`；若 `strict=True`，抛出 `ViewError(CODE_CURRENT_VALUE_ZERO, detail)`。
- **依据**：核对现网 L579–L581 后确认 `base == 0.0` 已覆盖 `usd_per_cny` 与 `index_level` 的全部除数；仅对 `cny_per_usd` 增加 `current == 0.0` 校验既精确匹配 `request.md` §2.2，也避免误伤非除数场景。

### d. `index_level` 与阻断态下新增字段取值
- **最终值**：
  - 当 `instrument_kind == "index_level"`（CFETS）时，无论 `mom_status` 为 `"ok"` 还是 `"blocked"`：`rmb_appreciation_pct = None`、`rmb_appreciation_formula = None`（绝不把篮子指数环比标成双边人民币升幅）。
  - 当处于**任意阻断态**（`mom_status == "blocked"`）时：`rmb_appreciation_pct = None`、`rmb_appreciation_formula = None`、`mom_reconciliation_diff_pp = None`（即使 CFETS 在基期缺失时保留 `official_mom_pct`，因 `self_mom_pct is None`，`mom_reconciliation_diff_pp` 仍必须为 `None`）。
- **依据**：严格落实 `request.md` §2.2–§2.3 与 Fail-Closed 门禁。

### e. `mom_reconciliation_diff_pp` 的符号方向与生效条件
- **最终值**：
  - **符号方向**：固定为 `self_mom_pct - official_mom_pct`（单位：百分点 `pp`；正值表示自算环比高于官方环比，负值表示自算环比低于官方环比）。
  - **生效条件**（四项必须同时满足）：
    1. `mom_status == "ok"`；
    2. `rule.instrument_kind == "index_level"`；
    3. `self_mom_pct is not None` 且 `official_mom_pct is not None`；
    4. `math.isfinite(self_mom_pct)` 且 `math.isfinite(official_mom_pct)`。
  - **其余一切情况**（双边汇率、CFETS 无 `official_mom_pct`、任意阻断态、非有限值）：固定为 `None`。
  - **不阻断原则**：`mom_reconciliation_diff_pp` 仅作核对留痕，无论绝对值多大，绝不设置阈值阻断，不改变 `mom_status` 或生成任何 `blocker`。
- **依据**：严格落实 `request.md` §1.2 与 §2.3。

### f. `flash_report` `conclusion` 与 `report_snapshot` `summary` 字段名一致性
- **最终值**：**三处落点字段名完全一致，零别名、零重命名**——
  - `FxStore.compute_mom(...)` 顶层字典：`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`；
  - `FxStore.flash_report(...)["conclusion"][sid]`：`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`；
  - `report_snapshot._build_summary(...)["fx"][sid]`：`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`。
  - 消费主口径约定（供 D2–D5 下游遵循，不改变既有字段值）：双边汇率以 `rmb_appreciation_pct` 表达人民币升贬值，`self_mom_pct` 维持原始报价变动率向后兼容；CFETS 以 `official_mom_pct` 为正文主口径，`self_mom_pct` 与 `mom_reconciliation_diff_pp` 作为勾稽留痕。
- **依据**：满足 `request.md` §2.4 端到端透出要求，确保计算层、Flash 层与冻结报告层字段契约零歧义。

### 附：锚点数值精确裁决（勘误说明）
经实算验证权威公式 `(base / current - 1.0) * 100.0`：
- `6.70 → 6.65`：`rmb_appreciation_pct = (6.70 / 6.65 - 1.0) * 100.0 = +0.7518796992481258%`（四舍五入两位小数为 `+0.75%`，与《统一实施规范》v1.0 §4 及 `request.md` §1.1 一致）；同组输入既有 `self_mom_pct = (6.65 - 6.70) / 6.70 * 100.0 = -0.7462686567164152%`（约 `-0.7463%`）。
- **勘误裁定**：`request.md` §3 行 42 文字“+0.7463%”系误用了 `|(current - base) / base|`（`0.05 / 6.70`）的绝对值，而同句括号内已明确锁定权威精确表达式 `pytest.approx((6.70/6.65 - 1)*100)`（实值约 `+0.7519%`）。本计划裁定：实现公式与测试断言一律以 `(base / current - 1.0) * 100.0` 即 `pytest.approx((6.70 / 6.65 - 1.0) * 100.0)` 为唯一准绳，同时显式断言既有 `self_mom_pct == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)`，严禁将 `rmb_appreciation_pct` 错实现为 `-(current - base) / base * 100.0`。
- `7.00 → 7.07`：`rmb_appreciation_pct = (7.00 / 7.07 - 1.0) * 100.0 = -0.990099009900991%`（约 `-0.9901%`），精确断言 `pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`；既有 `self_mom_pct = (7.07 - 7.00) / 7.00 * 100.0 = +1.0%`。

---

## 4. 设计

### 4.1 新增常量、错误码与 `__all__` 增补

**`src/domains/rmb_fx/fx_monthly.py`**：
1. 在错误码常量区（L43 `CODE_BASE_MONTH_INVALID` 之后）新增：
   ```python
   CODE_CURRENT_VALUE_ZERO = "CURRENT_VALUE_ZERO"
   ```
2. 在常量区新增公式字符串常量：
   ```python
   FORMULA_CNY_PER_USD = "base / current - 1"
   FORMULA_USD_PER_CNY = "current / base - 1"
   ```
3. 在模块末尾 `__all__`（L721–L725）按字母序增补上述 3 个符号（原有 17 项全部保留，增补后共 20 项）：
   ```python
   __all__ = [
       "CFETS", "CODE_BASE_MONTH_INVALID", "CODE_BASE_OBSERVATION_MISSING",
       "CODE_BASE_VALUE_ZERO", "CODE_CALENDAR_UNCOVERED", "CODE_CURRENT_VALUE_ZERO",
       "CODE_FLASH_BLOCKED", "CODE_FX_BASIS_MISMATCH", "CODE_OBSERVATION_MISSING",
       "CODE_OBSERVATION_SUPPRESSED", "CODE_OBSERVATION_WITHDRAWN",
       "FORMULA_CNY_PER_USD", "FORMULA_USD_PER_CNY",
       "FxStore", "RULES", "SeriesRule", "USDCNH", "USDCNY",
       "check_fx_comparable", "classify_provenance",
   ]
   ```

**`src/domains/rmb_fx/report_snapshot.py`**：
- 不新增模块级错误码常量或公开 API，`__all__`（L163–L179）保持完全不变。

### 4.2 `compute_mom` 返回体字段增量清单

既有 19 个字段（含 `self_mom_pct`、计算式及全部既有键）保持零改动；顶层增量 3 个字段如下：

| 字段名 | 类型 | `bilateral_rate` + `cny_per_usd`（`ok`） | `bilateral_rate` + `usd_per_cny`（`ok`） | `index_level` / CFETS（`ok`） | 任意阻断态（`blocked`） | 与既有 `self_mom_pct` 的关系 |
|---|---|---|---|---|---|---|
| `rmb_appreciation_pct` | `float \| None` | `(base["value"] / current["value"] - 1.0) * 100.0` | `(current["value"] / base["value"] - 1.0) * 100.0` | `None` | `None` | 独立新增字段，不替代也不改写 `self_mom_pct`；`cny_per_usd` 下符号相反且分母为 `current`；`usd_per_cny` 下同向等值 |
| `rmb_appreciation_formula` | `str \| None` | `"base / current - 1"`（`FORMULA_CNY_PER_USD`） | `"current / base - 1"`（`FORMULA_USD_PER_CNY`） | `None` | `None` | 显式记录 `rmb_appreciation_pct` 所用数学公式，与 `self_mom_pct` 固定公式 `(current - base) / base` 清晰区分 |
| `mom_reconciliation_diff_pp` | `float \| None` | `None` | `None` | 当 `official_mom_pct` 非空且有限时为 `self_mom_pct - official_mom_pct`，否则 `None` | `None` | 仅对指数记录自算 `self_mom_pct` 减官方 `official_mom_pct` 的百分点差值，供核对留痕，不阻断 |

### 4.3 `compute_mom` 计算与阻断精确伪代码

```python
# 1. 初始化顶层返回字典（L513-L528 增补 3 个初始为 None 的键）
result: dict[str, Any] = {
    "series_id": series_id,
    "report_month": curr_start.isoformat(),
    "base_month": base_start.isoformat(),
    "as_of": cutoff.isoformat(),
    "instrument_kind": rule.instrument_kind,
    "calendar_version": rule.calendar_version,
    "time_basis": rule.time_basis,
    "self_mom_pct": None,
    "self_mom_source": None,
    "official_mom_pct": None,
    "official_mom_source": None,
    "rmb_appreciation_pct": None,
    "rmb_appreciation_formula": None,
    "mom_reconciliation_diff_pp": None,
    "mom_status": "blocked",
    "blocker_code": None,
    "blocker_detail": None,
}

# 2. 获取 base / current（L530-L555 保持既有逻辑；self.get 抛 ViewError 提前返回时三新键已为 None）
# ... 既有 L530-L555 不变 ...

# 3. 阻断校验链（严格按顺序执行）
blocker = None
detail = None
if base["state"] == "missing":
    blocker, detail = CODE_BASE_OBSERVATION_MISSING, (
        f"{series_id} 基期 {base_start} 截至 as_of 无可见值（不补零、不借值）")
elif current["state"] == "missing":
    blocker, detail = CODE_OBSERVATION_MISSING, (
        f"{series_id} 当期 {curr_start} 截至 as_of 无可见值")
elif "withdrawn" in (base["state"], current["state"]):
    blocker, detail = CODE_OBSERVATION_WITHDRAWN, (
        f"{series_id} 基期/当期最新可见版本已撤回（不复活旧值）")
elif "suppressed" in (base["state"], current["state"]):
    blocker, detail = CODE_OBSERVATION_SUPPRESSED, (
        f"{series_id} 基期/当期被源端屏蔽")
else:
    try:
        check_fx_comparable(base, current)
    except ViewError as exc:
        blocker, detail = exc.code, exc.message
    else:
        # 顺序 A：非有限值校验（先于一切除零校验）
        if not (math.isfinite(base["value"]) and math.isfinite(current["value"])):
            blocker, detail = CODE_FX_BASIS_MISMATCH, "基期或当期数值非有限"
        # 顺序 B：基期除零校验（所有类型与方向共用，对应 self_mom_pct 与 usd_per_cny 分母）
        elif base["value"] == 0.0:
            blocker, detail = CODE_BASE_VALUE_ZERO, (
                f"{series_id} 基期 {base_start} 值为 0，不补零、不做除零")
        # 顺序 C：当期除零校验（仅 bilateral_rate + cny_per_usd，对应 base / current - 1 分母）
        elif (
            rule.instrument_kind == "bilateral_rate"
            and current["quote_direction"] == "cny_per_usd"
            and current["value"] == 0.0
        ):
            blocker, detail = CODE_CURRENT_VALUE_ZERO, (
                f"{series_id} 当期 {curr_start} 值为 0，禁止按 base / current - 1 除零")

if blocker:
    result["blocker_code"], result["blocker_detail"] = blocker, detail
    if strict:
        raise ViewError(blocker, detail)
    return result  # Fail-Closed：三新字段与 self_mom_pct 均为 None

# 4. 正常计算分支
# 4.1 保留向后兼容的原始报价/点位变动率（表达式零改动）
self_mom_pct = (current["value"] - base["value"]) / base["value"] * 100.0

rmb_appreciation_pct: float | None = None
rmb_appreciation_formula: str | None = None
mom_reconciliation_diff_pp: float | None = None

# 4.2 双边汇率人民币升幅（按 quote_direction 分支）
if rule.instrument_kind == "bilateral_rate":
    direction = current["quote_direction"]
    if direction == "cny_per_usd":
        rmb_appreciation_pct = (base["value"] / current["value"] - 1.0) * 100.0
        rmb_appreciation_formula = FORMULA_CNY_PER_USD
    elif direction == "usd_per_cny":
        rmb_appreciation_pct = (current["value"] / base["value"] - 1.0) * 100.0
        rmb_appreciation_formula = FORMULA_USD_PER_CNY
    else:
        # 防御性兜底（正常路径已被 _validate_series_basis 与 check_fx_comparable 拦截）
        blocker = CODE_FX_BASIS_MISMATCH
        detail = f"{series_id}: 双边汇率报价方向 {direction!r} 非法"
        result["blocker_code"], result["blocker_detail"] = blocker, detail
        if strict:
            raise ViewError(blocker, detail)
        return result
# 4.3 指数点位（CFETS）：不标双边人民币升幅，仅在双值非空有限时留痕勾稽差值（不做硬阻断）
elif rule.instrument_kind == "index_level":
    official_mom = result["official_mom_pct"]
    if official_mom is not None and math.isfinite(official_mom):
        mom_reconciliation_diff_pp = self_mom_pct - official_mom

result.update({
    "mom_status": "ok",
    "self_mom_pct": self_mom_pct,
    "self_mom_source": "computed:fx.price_month_end",
    "rmb_appreciation_pct": rmb_appreciation_pct,
    "rmb_appreciation_formula": rmb_appreciation_formula,
    "mom_reconciliation_diff_pp": mom_reconciliation_diff_pp,
})
return result
```

### 4.4 `flash_report` 透出点与 `conclusion` 字段增量

在 `src/domains/rmb_fx/fx_monthly.py` 的 `FxStore.flash_report()`（L642–L652）中，保持既有 6 个字段不变，追加透出 3 个字段（增补后共 9 个字段）：

```python
report["conclusion"] = {
    sid: {
        "level": res["current_value"],
        "level_source": "fx.price_month_end",
        "self_mom_pct": res["self_mom_pct"],
        "self_mom_source": res["self_mom_source"],
        "official_mom_pct": res["official_mom_pct"],
        "official_mom_source": res["official_mom_source"],
        "rmb_appreciation_pct": res["rmb_appreciation_pct"],
        "rmb_appreciation_formula": res["rmb_appreciation_formula"],
        "mom_reconciliation_diff_pp": res["mom_reconciliation_diff_pp"],
    }
    for sid, res in items.items()
}
```

- 阻断态行为不变：当任一序列触发 `CODE_CURRENT_VALUE_ZERO`（或任何既有阻断码）时，`report["flash_status"] == "blocked"`、`report["conclusion"] is None`、`report["blockers"]` 记录 `{"series_id": sid, "code": "CURRENT_VALUE_ZERO", "detail": ...}`；`raise_on_block=True` 抛 `ViewError(CODE_FLASH_BLOCKED, ...)`。

### 4.5 `report_snapshot._build_summary` `fx` 分支字段增量与确定性哈希说明

在 `src/domains/rmb_fx/report_snapshot.py` 的 `_build_summary()`（L463–L475）中，保持既有 9 个字段不变，从 `conv` 追加透出 3 个字段（增补后共 12 个字段）：

```python
for sid, conv in conclusion.items():
    item = items.get(sid) or {}
    fx_summary[sid] = {
        "level": conv.get("level"),
        "level_source": conv.get("level_source"),
        "self_mom_pct": conv.get("self_mom_pct"),
        "self_mom_source": conv.get("self_mom_source"),
        "official_mom_pct": conv.get("official_mom_pct"),
        "official_mom_source": conv.get("official_mom_source"),
        "rmb_appreciation_pct": conv.get("rmb_appreciation_pct"),
        "rmb_appreciation_formula": conv.get("rmb_appreciation_formula"),
        "mom_reconciliation_diff_pp": conv.get("mom_reconciliation_diff_pp"),
        "instrument_kind": item.get("instrument_kind"),
        "quote_direction": item.get("quote_direction"),
        "time_basis": item.get("time_basis"),
    }
```

**对 `snapshot.json` 确定性哈希的影响说明**：
1. **跨版本预期变化**：由于 `snapshot.json` 内的 `sections["fx"]["items"][sid]`、`sections["fx"]["conclusion"][sid]` 及 `summary["fx"][sid]` 均新增了 3 个确定性字段，D1 代码产出的 `payload_bytes` 与 `manifest_sha256` 必然不同于 D1 合入前版本产出的哈希值；这是载荷 schema 增量演化的正常结果，不破坏 `RS-02`（校验同代码版本跨次总装一致性）。
2. **同版本逐字节确定性不变量（必须保持）**：
   - 三个新字段取值均为确定性 JSON 原生类型（有限 `float` / 固定常量 `str` / `None`），无墙钟时间、无随机数、无无序容器依赖；
   - 序列化链路仍经过 `_normalize_json_value()`（`-0.0 → 0.0`、非有限浮点抛 `CODE_SNAPSHOT_NON_FINITE`）与 `canonical_json_bytes()`（`sort_keys=True, separators=(",", ":"), allow_nan=False`）；
   - 因此同一逻辑输入在不同 `generated_at`、不同 store 加载顺序下反复总装，生成的 `payload_bytes` 与 `manifest_sha256` 必须逐字节完全一致，且经 `write_report_snapshot` / `load_report_snapshot` 离线回放完全相等。

---

## 5. 实现步骤

执行方 `Hermes` 按以下顺序严格执行：

1. **步骤 1（核对输入工作区）**：确认处于 `fix/rmb-fx-appreciation-formula` 分支，基线含本 `plan.md`，工作区无未跟踪文件、未挂载生产目录。
2. **步骤 2（先写测试用于负向对照）**：
   - 在 `tests/test_rmb_fx_fx_monthly.py` 末尾追加 `D1-01` ~ `D1-07` 共 `7` 条 `test_d1_*` 用例；**禁止**在文件顶层导入新增常量（改在用例函数内 `from src.domains.rmb_fx import fx_monthly as mod`），保证未修源码前 pytest 可正常收集全部用例而非报 collection error。
   - 在 `tests/test_rmb_fx_report_snapshot.py` 末尾追加 `D1-08` ~ `D1-10` 共 `3` 条 `test_d1_*` 用例（复用 `_mod()` 延迟导入模式）。
   - 不改动两文件中既有的 26 条与 12 条测试。
3. **步骤 3（执行负向对照并留存原始证据）**：在未修改 `src/` 任何文件时运行第 7 节命令，确认精确产出 **`10 failed`、退出码 `1`**，记录原始输出。
4. **步骤 4（修改 `src/domains/rmb_fx/fx_monthly.py`）**：
   - 新增常量 `CODE_CURRENT_VALUE_ZERO`、`FORMULA_CNY_PER_USD`、`FORMULA_USD_PER_CNY` 并增补至 `__all__`；
   - 按第 4.3 节更新 `FxStore.compute_mom()`：预置 3 个顶层字段为 `None`、在 `CODE_BASE_VALUE_ZERO` 之后增加 `cny_per_usd` 专属的 `current["value"] == 0.0` → `CODE_CURRENT_VALUE_ZERO` 阻断、保留 `self_mom_pct` 原公式、按 `instrument_kind` / `quote_direction` 精确计算 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`；
   - 按第 4.4 节在 `FxStore.flash_report()["conclusion"][sid]` 透出 3 个字段；
   - 保持 `fx_monthly.py` 其余方法与函数不变。
5. **步骤 5（修改 `src/domains/rmb_fx/report_snapshot.py`）**：
   - 按第 4.5 节在 `_build_summary()` 的 `fx_summary[sid]` 中追加透出 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`；
   - 保持 `_collect_fx`、`_normalize_json_value`、`canonical_json_bytes`、`__all__` 与落盘/回放逻辑不变。
6. **步骤 6（执行三组隔离离线回归验证）**：按第 8 节命令记录 40 位 `local_sha`、镜像依赖版本，依次执行定向回归、域全量回归与仓库全量回归，确认全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors` 且计数精确匹配第 6 节。
7. **步骤 7（撰写执行报告与脱敏自检）**：将实现提交 SHA、`git diff --stat`、负向对照原始输出、依赖版本与三组回归原始输出写入 `.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md`，核对无私网 IP、私有绝对路径、个人邮箱或凭据；提交身份使用 `hermes <hermes@local>`。

---

## 6. 测试矩阵

### 6.1 数量与期望计数汇总（自洽核对）

本轮新增 **`N = 10`** 条纯合成离线用例，其中 `Nx = 7`（`tests/test_rmb_fx_fx_monthly.py`）、`Ny = 3`（`tests/test_rmb_fx_report_snapshot.py`），`Nx + Ny = 7 + 3 = 10 = N`：

| 测试集 | 基线数 | 新增数 | 期望通过数 | 退出码 |
|---|---:|---:|---:|---:|
| `tests/test_rmb_fx_fx_monthly.py` | 26 | `+7`（`Nx`） | **33 passed** | `0` |
| `tests/test_rmb_fx_report_snapshot.py` | 12 | `+3`（`Ny`） | **15 passed** | `0` |
| 定向合计（上述两文件） | 38 | `+10`（`N`） | **48 passed** | `0` |
| `tests/test_rmb_fx_*.py` | 222 | `+10`（`N`） | **232 passed** | `0` |
| `tests/` 全量 | 247 | `+10`（`N`） | **257 passed** | `0` |
| 负向对照（未修源码，`-k test_d1_`） | — | `10`（`N`） | **10 failed**（`0 passed`、`0 skipped`、`0 errors`） | `1` |

### 6.2 逐条用例清单（`D1-01` ~ `D1-10`）

全部用例在 `tmp_path` 下通过 `publish_parquet_batch` + `BatchSpec` 离线构造合成 Parquet 批次，CNY 统一使用 `16:30 CST closing`，CNH 统一使用 `17:00 HKT closing`：

| 编号 | 文件与测试函数名 | 夹具要点 | 断言要点 | 期望结果 |
|---|---|---|---|---|
| `D1-01` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_cny_per_usd_appreciation_and_depreciation_anchors` | 构造两组 `QuoteDirection.CNY_PER_USD` 两月数据：(a) `USDCNY`（`16:30 CST closing`）升值锚点 `6.70 → 6.65` 与 `USDCNH`（`17:00 HKT closing`）升值锚点 `6.70 → 6.65`；(b) `USDCNY` 贬值锚点 `7.00 → 7.07`。 | (a) `USDCNY` 与 `USDCNH` 均 `mom_status == "ok"`、`rmb_appreciation_pct == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)`（约 `+0.7519%`，严格 `> 0`）、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`、既有 `self_mom_pct == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)`（约 `-0.7463%`）；(b) `USDCNY` `rmb_appreciation_pct == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`（约 `-0.9901%`，严格 `< 0`）、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`、既有 `self_mom_pct == pytest.approx(1.0)`。 | PASS |
| `D1-02` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_usd_per_cny_same_direction_formula_and_economic_equivalence` | 构造 `QuoteDirection.USD_PER_CNY` 两月数据：(a) `USDCNY`（`16:30 CST closing`）升值组 `1.0 / 6.70 → 1.0 / 6.65`；(b) `USDCNH`（`17:00 HKT closing`）贬值组 `1.0 / 7.00 → 1.0 / 7.07`。 | (a) `mom_status == "ok"`、`rmb_appreciation_pct == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)`、`rmb_appreciation_pct == pytest.approx(res["self_mom_pct"])`、`rmb_appreciation_formula == "current / base - 1"`、`mom_reconciliation_diff_pp is None`；(b) `mom_status == "ok"`、`rmb_appreciation_pct == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`、`rmb_appreciation_pct == pytest.approx(res["self_mom_pct"])`、`rmb_appreciation_formula == "current / base - 1"`、`mom_reconciliation_diff_pp is None`。 | PASS |
| `D1-03` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants` | (a) `USDCNY`（`cny_per_usd`）9 月 `7.00` → 10 月 `0.0`；(b) `USDCNY`（`cny_per_usd`）9 月 `0.0` → 10 月 `0.0`（检验 `BASE_VALUE_ZERO` 优先级）；(c) `USDCNH`（`usd_per_cny`）9 月 `0.14` → 10 月 `0.0`（验证非除数不误报 `CURRENT_VALUE_ZERO`）；(d) 函数内导入 `fx_monthly` 核对导出。 | (a) `strict=False`：`mom_status == "blocked"`、`blocker_code == "CURRENT_VALUE_ZERO"`、`self_mom_pct is None`、`self_mom_source is None`、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp is None`；`strict=True` 抛 `ViewError` 且 `code == "CURRENT_VALUE_ZERO"`；`flash_report` 为 `blocked`、`conclusion is None`、`blockers[0]["code"] == "CURRENT_VALUE_ZERO"`；(b) `blocker_code == "BASE_VALUE_ZERO"` 且三新字段全 `None`；(c) `mom_status == "ok"`、`rmb_appreciation_pct == pytest.approx(-100.0)`、`rmb_appreciation_formula == "current / base - 1"`；(d) `CODE_CURRENT_VALUE_ZERO == "CURRENT_VALUE_ZERO"`、`FORMULA_CNY_PER_USD == "base / current - 1"`、`FORMULA_USD_PER_CNY == "current / base - 1"` 均在 `mod.__all__` 中。 | PASS |
| `D1-04` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_cfets_index_no_bilateral_appreciation_and_reconciliation_diff_no_block` | 构造四组 `CFETS`（`index_level`）两月数据：(a) `103.20 → 103.77`，`official_mom_pct=0.55`；(b) 正大差值 `100.00 → 105.00`（`+5.0%`），`official_mom_pct=0.10`（差值 `+4.90 pp`）；(c) 负大差值 `100.00 → 99.00`（`-1.0%`），`official_mom_pct=0.50`（差值 `-1.50 pp`）；(d) `103.20 → 103.77`，`official_mom_pct=None`。 | (a)(b)(c) 全部 `mom_status == "ok"`、`blocker_code is None`（大差值不做硬阻断）、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp == pytest.approx(res["self_mom_pct"] - res["official_mom_pct"])`（精确验证正负符号方向 `self - official`）；(d) `mom_status == "ok"`、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp is None`。 | PASS |
| `D1-05` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_blocked_states_keep_new_fields_none` | 构造 7 种阻断场景：(a) `CALENDAR_UNCOVERED`（触发 `self.get` 抛异常提前返回分支）；(b) `BASE_OBSERVATION_MISSING`（`CFETS` 当期有 `official_mom_pct=0.55` 但缺 9 月基期）；(c) `OBSERVATION_MISSING`（缺当期）；(d) `OBSERVATION_WITHDRAWN`；(e) `OBSERVATION_SUPPRESSED`；(f) `BASE_VALUE_ZERO`；(g) `FX_BASIS_MISMATCH`（基期与当期跨报价方向）。 | 全部 7 种阻断结果均满足 `mom_status == "blocked"`，顶层必须包含三个新键且全部为 `None`（`res["rmb_appreciation_pct"] is None`、`res["rmb_appreciation_formula"] is None`、`res["mom_reconciliation_diff_pp"] is None`）；场景 (b) 虽保留 `official_mom_pct == 0.55`，但 `mom_reconciliation_diff_pp` 仍为 `None`。 | PASS |
| `D1-06` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_flash_report_conclusion_exposes_appreciation_and_reconciliation_fields` | 构造三序列齐备两月数据：`USDCNY`（`16:30 CST closing`，`6.70 → 6.65`）、`USDCNH`（`17:00 HKT closing`，`7.00 → 7.07`）、`CFETS`（`103.20 → 103.77`，`official_mom_pct=0.55`）。 | `flash["flash_status"] == "ready"`；`conclusion[USDCNY]` 含 `rmb_appreciation_pct == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)`、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None` 且保留既有 `self_mom_pct`；`conclusion[USDCNH]` 含 `rmb_appreciation_pct == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`；`conclusion[CFETS]` 含 `official_mom_pct == 0.55`、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp == pytest.approx((103.77 - 103.20) / 103.20 * 100.0 - 0.55)`；三个新字段与 `flash["items"][sid]` 逐项相等。 | PASS |
| `D1-07` | `tests/test_rmb_fx_fx_monthly.py` :: `test_d1_non_finite_value_blocked_before_zero_check` | 正常加载 `USDCNY`（`cny_per_usd`）9 月与 10 月批次后，经 `store.conn.execute("UPDATE fx_obs SET value = ... WHERE ...")` 分别制造：(a) `base=0.0, current=Infinity`；(b) `base=NaN, current=0.0`。 | 两组均先命中非有限值校验：`mom_status == "blocked"`、`blocker_code == "FX_BASIS_MISMATCH"`（不落入 `BASE_VALUE_ZERO` 或 `CURRENT_VALUE_ZERO`），且 `self_mom_pct`、`rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp` 全部为 `None`。 | PASS |
| `D1-08` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d1_snapshot_summary_fx_exposes_appreciation_and_cfets_reconciliation` | 构造四域全绿快照，其中 FX 域含 `USDCNY`（`16:30 CST closing`，`6.70 → 6.65`）、`USDCNH`（`17:00 HKT closing`，`7.00 → 7.07`）、`CFETS`（`96.20 → 97.35`，`official_mom_pct=0.55`）；SAFE、利差、宏观复用既有夹具。 | `built.snapshot_status == "ready"`、`built.ready_for_render is True`；`summary["fx"][USDCNY]` 精确包含 `rmb_appreciation_pct == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)`、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None` 与原值 `self_mom_pct`；`summary["fx"][USDCNH]` 精确包含 `rmb_appreciation_pct == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`；`summary["fx"][CFETS]` 保持 `official_mom_pct == pytest.approx(0.55)`、`rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`、`mom_reconciliation_diff_pp == pytest.approx((97.35 - 96.20) / 96.20 * 100.0 - 0.55)`；三字段与 `payload["sections"]["fx"]["conclusion"][sid]` 完全一致。 | PASS |
| `D1-09` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d1_snapshot_current_value_zero_blocks_snapshot_fail_closed` | 构造 `USDCNY`（`cny_per_usd`）9 月 `7.05` → 10 月 `0.0`，其余序列（`USDCNH`、`CFETS`）及 SAFE、利差均全绿。 | `strict=False`：`built.snapshot_status == "blocked"`、`built.ready_for_render is False`、`built.summary is None`、`built.payload["sections"]["fx"]["conclusion"] is None`、`("fx", "fx.usd_cny", "CURRENT_VALUE_ZERO")` 存在于 `built.blockers`，且 `built.payload["sections"]["fx"]["items"][USDCNY]` 三新字段全 `None`；`strict=True` 抛 `ViewError` 且 `exc.value.code == "SNAPSHOT_BLOCKED"`。 | PASS |
| `D1-10` | `tests/test_rmb_fx_report_snapshot.py` :: `test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields` | 构造含 `USDCNY`（`6.70 → 6.65`）、`USDCNH`（`7.00 → 7.07`）、`CFETS`（`96.20 → 97.35`，`official_mom_pct=0.55`）及平盘组（`7.00 → 7.00`）的全绿快照；以不同 `generated_at`（显式两时刻 + 省略）与独立重建 store 重复总装，随后落盘、删除源目录并离线回放。 | 多次总装的 `manifest_sha256` 与 `payload_bytes` 逐字节完全一致；`payload_bytes` 包含 `b"rmb_appreciation_pct"`、`b"rmb_appreciation_formula"`、`b"mom_reconciliation_diff_pp"` 且不含 `b"-0.0"` 与 `b"generated_at"`；删除源目录后 `load_report_snapshot` 离线回放成功，`loaded.summary == built.summary`、`loaded.payload == built.payload`，且回放后 `loaded.summary["fx"][USDCNY]["rmb_appreciation_pct"]` 与 `loaded.summary["fx"][CFETS]["mom_reconciliation_diff_pp"]` 数值精确一致。 | PASS |

---

## 7. 负向对照程序

**执行时机**：在 `tests/test_rmb_fx_fx_monthly.py`（新增 `D1-01`~`D1-07`）与 `tests/test_rmb_fx_report_snapshot.py`（新增 `D1-08`~`D1-10`）编写完成、且 `src/domains/rmb_fx/fx_monthly.py` 与 `src/domains/rmb_fx/report_snapshot.py` **均尚未修改**时执行。

**确切命令**：

```bash
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d1_"
```

**期望输出与判定标准**：
- 退出码必须精确为 **`1`**（严禁为 `0`，也严禁为 collection error 对应的 `2`）；
- pytest 汇总行必须精确为 **`10 failed`**（`0 passed`、`0 skipped`、`0 errors`）。
- **未修源码时逐条必然失败的原因**：
  - `D1-01`、`D1-02`、`D1-04`、`D1-05`、`D1-07`：现网 `compute_mom()` 返回字典不含 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`，触发 `KeyError: 'rmb_appreciation_pct'`；
  - `D1-03`：现网 `compute_mom()` 对 `cny_per_usd` 的 `current == 0.0` 不阻断（返回 `mom_status == "ok"`），且 `fx_monthly` 未定义 `CODE_CURRENT_VALUE_ZERO`，触发断言失败或 `AttributeError`；
  - `D1-06`：现网 `flash_report()["conclusion"][sid]` 仅含 6 键，触发 `KeyError: 'rmb_appreciation_pct'`；
  - `D1-08`：现网 `report_snapshot._build_summary()["fx"][sid]` 仅含 9 键，触发 `KeyError: 'rmb_appreciation_pct'`；
  - `D1-09`：现网未阻断 `current == 0.0`，`built.snapshot_status` 返回 `"ready"` 而非 `"blocked"`，触发断言失败；
  - `D1-10`：现网 `payload_bytes` 不含 `b"rmb_appreciation_pct"`，触发断言失败。
- 若任一条用例在未修源码前通过，或因顶层导入新常量导致收集报错（退出码 `2`），负向对照判无效，必须修正测试导入方式后重跑。

---

## 8. 验证命令

所有本地隔离验证均须在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`HOME=/tmp`、不挂载生产数据目录的容器中执行，并预先记录完整 40 位 SHA 与镜像内 Python / 依赖版本：

```bash
# 0. 记录当前代码快照 40 位 SHA 与镜像依赖版本（必填）
git rev-parse HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. 第 1 组 pytest：定向回归（分别核对 33 passed 与 15 passed，合计 48 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py && pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 2. 第 2 组 pytest：rmb_fx 全量回归（期望：232 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 3. 第 3 组 pytest：仓库全量回归（期望：257 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"
```

---

## 9. 验收标准（AC-1 ~ AC-12）

- **AC-1（路径范围与向后兼容）**：`git diff --name-only f240e986..HEAD` 仅包含 `.ai/tasks/20261214-rmb-fx-appreciation-formula/request.md`、`round-01/plan.md`、`round-01/report.md`、`src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_fx_monthly.py` 与 `tests/test_rmb_fx_report_snapshot.py`；既有 247 条测试零修改、零破坏；`compute_mom` 中 `self_mom_pct` 的原计算式 `(current["value"] - base["value"]) / base["value"] * 100.0` 与既有语义零改动。
- **AC-2（双边 `cny_per_usd` 升值锚点 `6.70 → 6.65`）**：在 `USDCNY`（`16:30 CST closing`）与 `USDCNH`（`17:00 HKT closing`）下，`rmb_appreciation_pct == pytest.approx((6.70 / 6.65 - 1.0) * 100.0)`（约 `+0.7519%`，两位小数 `+0.75%`，严格为正；同步确认既有 `self_mom_pct == pytest.approx((6.65 - 6.70) / 6.70 * 100.0)` 约 `-0.7463%`）、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`。
- **AC-3（双边 `cny_per_usd` 贬值锚点 `7.00 → 7.07`）**：`rmb_appreciation_pct == pytest.approx((7.00 / 7.07 - 1.0) * 100.0)`（约 `-0.9901%`，严格为负）、`rmb_appreciation_formula == "base / current - 1"`、`mom_reconciliation_diff_pp is None`、既有 `self_mom_pct == pytest.approx(1.0)`。
- **AC-4（反向报价 `usd_per_cny` 同向计算）**：`QuoteDirection.USD_PER_CNY` 下 `rmb_appreciation_pct == pytest.approx((current / base - 1.0) * 100.0)`、`rmb_appreciation_formula == "current / base - 1"`、`mom_reconciliation_diff_pp is None`；且 `1.0 / 6.70 → 1.0 / 6.65` 与 `cny_per_usd` 的 `6.70 → 6.65` 产出同一升幅，`1.0 / 7.00 → 1.0 / 7.07` 与 `7.00 → 7.07` 产出同一贬幅。
- **AC-5（`current == 0.0` 除零阻断与常量导出）**：`bilateral_rate` + `cny_per_usd` 且 `current["value"] == 0.0` 时，`compute_mom` 阻断并返回 `blocker_code == "CURRENT_VALUE_ZERO"`（`strict=True` 抛 `ViewError("CURRENT_VALUE_ZERO", ...)`）、三新字段与 `self_mom_pct` 全 `None`；`base == 0.0` 优先报 `BASE_VALUE_ZERO`；非有限值优先报 `FX_BASIS_MISMATCH`；`CODE_CURRENT_VALUE_ZERO`、`FORMULA_CNY_PER_USD`、`FORMULA_USD_PER_CNY` 均已导出至 `fx_monthly.__all__`。
- **AC-6（CFETS 指数口径与勾稽差值不阻断）**：`instrument_kind == "index_level"` 时，无论正常或阻断均有 `rmb_appreciation_pct is None`、`rmb_appreciation_formula is None`；正常态且 `official_mom_pct` 非空有限时 `mom_reconciliation_diff_pp == pytest.approx(self_mom_pct - official_mom_pct)`，正负大差值均保持 `mom_status == "ok"` 不阻断；`official_mom_pct` 为空或阻断态时 `mom_reconciliation_diff_pp is None`。
- **AC-7（所有阻断态三新字段均为 `None`）**：覆盖 `CALENDAR_UNCOVERED`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`、`BASE_VALUE_ZERO`、`CURRENT_VALUE_ZERO`、`FX_BASIS_MISMATCH`（含非有限值），阻断返回体均包含三个新键且全部为 `None`。
- **AC-8（`flash_report` 与 `report_snapshot` 一致透出）**：`flash_report()["conclusion"][sid]` 与 `report_snapshot._build_summary()["fx"][sid]` 均完整透出 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp`，字段名与数值三层完全一致；双边以 `rmb_appreciation_pct` 表达升贬值，CFETS 保持 `official_mom_pct` 为正文主口径；`current == 0.0` 在 `report_snapshot` 中触发 Fail-Closed（`snapshot_status == "blocked"`、`summary is None`、`blockers` 含 `("fx", "fx.usd_cny", "CURRENT_VALUE_ZERO")`）。
- **AC-9（`snapshot.json` 确定性哈希与离线回放）**：含新字段的同一逻辑输入在不同 `generated_at` 与独立重建 store 下产出的 `payload_bytes` 与 `manifest_sha256` 逐字节完全一致，不含 `"-0.0"` 与 `"generated_at"`；删除源目录后 `load_report_snapshot` 离线回放结果与 `built` 完全相等。
- **AC-10（负向对照有效）**：未修源码前执行第 7 节命令精确得到 **`10 failed`**（`0 passed`、`0 skipped`、`0 errors`）、退出码 **`1`**。
- **AC-11（本地隔离三组测试全绿与双绿门槛）**：执行第 8 节命令精确得到 `test_rmb_fx_fx_monthly.py` **33 passed**、`test_rmb_fx_report_snapshot.py` **15 passed**、`tests/test_rmb_fx_*.py` **232 passed**、`tests/` **257 passed**（全部退出码 `0`、`0 failed`、`0 skipped`、`0 errors`），并记录 40 位 `local_sha` 与依赖版本。评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-12（脱敏与合并规范）**：提交身份为 `hermes <hermes@local>`；代码、测试与报告无私网 IP、私有绝对路径、个人邮箱或凭据；合并至 `main` 保留 merge commit（禁止 squash merge）。

---

## 10. 风险、回滚、非目标与「不建议做的事」

### 10.1 主要风险与缓解措施

1. **误把 `rmb_appreciation_pct` 实现为 `-(current - base) / base * 100.0`**：受 `request.md` 行 42 文字“+0.7463%”误导而写错分母，将违背《统一实施规范》v1.0 §4（`base / current - 1`）并导致大波动时偏差放大。**缓解**：第 3 节已做明确勘误裁决，第 4.3 节给出精确公式，`D1-01`、`D1-02`、`D1-06`、`D1-08` 均以 `pytest.approx((6.70 / 6.65 - 1.0) * 100.0)` 精确锁定。
2. **误改 `self_mom_pct` 原公式导致既有测试大面积回归失败**：`test_rmb_fx_fx_monthly.py` L597/L611/L870 与 `test_rmb_fx_report_snapshot.py` RS-01 L300 均直接断言既有 `self_mom_pct`。**缓解**：明令保持 `self_mom_pct` 原公式与语义零改动，通过独立新增字段承载人民币升幅。
3. **测试文件顶层导入新增常量导致负向对照报 collection error（退出码 2）**：未修源码时 `ImportError` 会阻断 pytest 收集用例，使负向对照无法产出 `10 failed`、退出码 `1`。**缓解**：第 5 节与第 7 节强制要求常量导出测试使用函数内延迟导入。
4. **`cny_per_usd` 当期为零时绕过 Fail-Closed 输出残缺 `self_mom_pct`**：若先写入 `self_mom_pct` 再校验 `current == 0.0`，将产生“状态 blocked 但部分计算字段非空”的脏载荷。**缓解**：第 4.3 节将 `CODE_CURRENT_VALUE_ZERO` 放在统一 `blocker` 链中、先于一切计算返回。
5. **未来在下游对 `snapshot.json` 硬编码历史 `manifest_sha256`**：本轮新增 3 个字段会改变 `snapshot.json` 字节流。**缓解**：`RS-02` 与 `D1-10` 校验同版本跨次总装的逐字节复现与离线回放一致，不硬编码历史哈希。

### 10.2 回滚方案

- **合并前**：关闭 PR 或在分支 `fix/rmb-fx-appreciation-formula` 丢弃改动，`main` 零影响。
- **合并后**：通过新 PR 执行标准 `git revert -m 1 <merge_commit_sha>` 整体撤销 `fx_monthly.py`、`report_snapshot.py` 及对应新增测试；因不涉及 Canonical 表结构、依赖或 CI 工作流变更，回滚无级联风险。严禁 `git reset --hard` 或 force-push 改写 `main` 历史。

### 10.3 非目标

- 不修改 `contracts.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`publish.py`、`view.py`、`safe_view.py`、`yield_spread.py` 及其他业务模块；
- 不修改 `requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/ci.yml`；
- 不在本轮实现 D2–D5 任务（如报告渲染层文案、CFETS 样本阈值标定或生产数据接入）；
- 不修改既有 247 条测试、不挂载生产数据目录、不联网、不重建镜像、不修改 `request.md` 或本 `plan.md`。

### 10.4 不建议做的事

1. **禁止修改 `self_mom_pct` 的定义或计算式**：任何将 `self_mom_pct` 改为反向公式的做法都会破坏向后兼容性与既有基线测试。
2. **禁止为 `mom_reconciliation_diff_pp` 擅自设定固定阈值硬阻断**：在尚未取得足够可核对真实样本标定前，硬阻断会造成 CFETS 误杀，违背规范 §4 与 `request.md` §2.3。
3. **禁止在 `compute_mom` 对 `quote_direction` 不一致的两期自动取倒数**：仍须由 `check_fx_comparable` 严格阻断 `FX_BASIS_MISMATCH`。
4. **禁止把 CFETS 指数环比写入 `rmb_appreciation_pct` 或填写公式字符串**：指数点位不是双边汇率，两字段必须恒为 `None`。
5. **禁止对 `rmb_appreciation_pct` 或 `mom_reconciliation_diff_pp` 做隐式四舍五入（如 `round(..., 2)`）**：计算层与快照层必须保留完整双精度浮点，格式化舍入留给下游展示层处理。
