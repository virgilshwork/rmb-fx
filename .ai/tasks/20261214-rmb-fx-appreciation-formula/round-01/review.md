# Round-01 评审意见：修复 FX 人民币升幅方向口径与 CFETS 勾稽差值留痕（Task D1）

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261214-rmb-fx-appreciation-formula` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 评审方 | `agy` |
| 仓库 / PR | `virgilshwork/rmb-fx` / PR #11（`fix/rmb-fx-appreciation-formula` → `main`，`state=open`，`draft=False`） |
| `base_sha` | `f240e98611cf22c0f411746daaf9e2498cba6470` |
| `plan_sha` | `9b244d2a78186c3103a260bd3370a6d6a8aaadb1` |
| 被评审 `impl_sha` | `b2147a7d6aeb8c1413c45ae0512d1308fc275462` |
| `report_sha`（初版 / 回填） | `07225219b8a65f7961e398d02099120db1daca40` / `520736a736cbd64f094840b9a79ad7b6abe81879` |
| PR head SHA | `520736a736cbd64f094840b9a79ad7b6abe81879` |
| 评审时间 | `2026-12-14T04:21:53Z` |

---

## 1. Git 变更范围与代码逐段核验

### 1.1 范围核对命令与真实输出

```text
$ git diff f240e986..HEAD --name-only
.ai/tasks/20261214-rmb-fx-appreciation-formula/request.md
.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/plan.md
.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md
src/domains/rmb_fx/fx_monthly.py
src/domains/rmb_fx/report_snapshot.py
tests/test_rmb_fx_fx_monthly.py
tests/test_rmb_fx_report_snapshot.py

$ git diff b2147a7..HEAD --name-only
.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md
```

- `git show --stat b2147a7`：`src/domains/rmb_fx/fx_monthly.py | 41 ++++-`、`src/domains/rmb_fx/report_snapshot.py | 3 +`、`tests/test_rmb_fx_fx_monthly.py | 331 +++...`、`tests/test_rmb_fx_report_snapshot.py | 119 +++...`（`4 files changed, 492 insertions(+), 2 deletions(-)`）。
- `git show --stat 0722521 520736a`：两笔提交均仅改动 `.ai/tasks/20261214-rmb-fx-appreciation-formula/round-01/report.md`（分别为 `+120` 与 `+16/-2`）。
- `requirements.txt`、`.github/workflows/ci.yml` 及其他业务模块零改动。
- 核对测试 diff（`git show b2147a7 -- tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py | grep -E '^(diff --git|@@|\-|\+def test_)'`）：既有测试零删除、零修改，仅在两文件末尾追加 `7 + 3 = 10` 条 `test_d1_*` 用例，函数名与 `plan.md` §6.2 完全一致。

### 1.2 源码逐段核对（`git show b2147a7 -- src/domains/rmb_fx/fx_monthly.py src/domains/rmb_fx/report_snapshot.py`）

1. **常量与导出**（`fx_monthly.py` L42–L46、L756–L762）：新增 `CODE_CURRENT_VALUE_ZERO = "CURRENT_VALUE_ZERO"`、`FORMULA_CNY_PER_USD = "base / current - 1"`、`FORMULA_USD_PER_CNY = "current / base - 1"` 并全部增补至 `__all__`（17 → 20 项）。
2. **`compute_mom` 顶层初始化**（`fx_monthly.py` L530–L532）：在 `result` 字典初始化阶段即置 `"rmb_appreciation_pct": None`、`"rmb_appreciation_formula": None`、`"mom_reconciliation_diff_pp": None`，保证 `self.get()` 抛异常提前返回、常规阻断返回、正常返回三条路径键集合完全一致。
3. **阻断顺序与除零校验**（`fx_monthly.py` L585–L595）：校验链严格保持 `not (math.isfinite(base["value"]) and math.isfinite(current["value"]))`（`CODE_FX_BASIS_MISMATCH`）→ `base["value"] == 0.0`（`CODE_BASE_VALUE_ZERO`）→ `current["instrument_kind"] == "bilateral_rate" and current.get("quote_direction") == "cny_per_usd" and current.get("value") == 0.0`（`CODE_CURRENT_VALUE_ZERO`），并在计算任何指标前统一 Fail-Closed 返回。
4. **计算公式与向后兼容**（`fx_monthly.py` L603–L626）：
   - `self_mom_pct = (current["value"] - base["value"]) / base["value"] * 100.0` 与实现前完全一致；
   - `bilateral_rate` + `cny_per_usd`：`result["rmb_appreciation_pct"] = (base["value"] / current["value"] - 1.0) * 100.0`，`result["rmb_appreciation_formula"] = FORMULA_CNY_PER_USD`；
   - `bilateral_rate` + `usd_per_cny`：`result["rmb_appreciation_pct"] = (current["value"] / base["value"] - 1.0) * 100.0`，`result["rmb_appreciation_formula"] = FORMULA_USD_PER_CNY`；
   - `index_level`：两个升幅字段保持 `None`；当 `result["official_mom_pct"] is not None` 时写入 `result["mom_reconciliation_diff_pp"] = self_mom_pct - result["official_mom_pct"]`，不设阈值、不阻断。
5. **`flash_report` 与 `report_snapshot` 透出**（`fx_monthly.py` L682–L684；`report_snapshot.py` L475–L477）：两处均以完全一致的字段名 `rmb_appreciation_pct`、`rmb_appreciation_formula`、`mom_reconciliation_diff_pp` 原样透出，既有字段全部保留。

---

## 2. AC 逐项核验结论（对照 `plan.md` §9 AC-1 ~ AC-12）

| 编号 | 验收项 | 结论 | 独立验证证据 |
|---|---|---|---|
| AC-1 | 路径范围与向后兼容 | **PASS** | `git diff f240e986..HEAD --name-only` 仅命中允许的 4 个代码/测试文件与 3 个 `.ai/` 文档；测试 diff 零修改既有 247 条测试；`self_mom_pct` 原式零改动；独立探针 `PROBE_G` 将同一合成批次同时喂给 `HEAD` 与 `b2147a7^`，`USDCNY`/`USDCNH`/`CFETS` 三序列 `self_mom_pct` 逐位完全相等。 |
| AC-2 | 双边 `cny_per_usd` 升值锚点 `6.70 → 6.65` | **PASS** | 源码 L613–L616；`test_d1_cny_per_usd_appreciation_and_depreciation_anchors` 通过；独立探针 `PROBE_A` 实测 `rmb=0.751880%`（精确 `approx((6.70/6.65-1)*100)`，`> 0`）、`self=-0.746269%`（`< 0`）、`formula='base / current - 1'`、`diff=None`。 |
| AC-3 | 双边 `cny_per_usd` 贬值锚点 `7.00 → 7.07` | **PASS** | 源码 L613–L616；`test_d1_cny_per_usd_appreciation_and_depreciation_anchors` 通过；独立探针 `PROBE_B` 实测 `rmb=-0.990099%`（精确 `approx((7.00/7.07-1)*100)`）、`self=1.000000%`、`formula='base / current - 1'`、`diff=None`。 |
| AC-4 | 反向报价 `usd_per_cny` 同向计算 | **PASS** | 源码 L617–L620；`test_d1_usd_per_cny_same_direction_formula_and_economic_equivalence` 通过；独立探针 `PROBE_C` 输入 `1/6.70 → 1/6.65` 实测 `rmb=0.751880%`、`formula='current / base - 1'`，且 `rmb == approx(self_mom_pct)`、`diff=None`。 |
| AC-5 | `current == 0.0` 除零阻断与常量导出 | **PASS** | 源码 L42–L46、L585–L595、L756–L762；`test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants` 与 `test_d1_non_finite_value_blocked_before_zero_check` 通过；独立探针 `PROBE_D` 实测：`usd_per_cny` 当期 `0.0` 不阻断得 `-100.0`；`cny_per_usd` 当期 `0.0` 阻断 `CURRENT_VALUE_ZERO`（`strict=True` 抛 `ViewError("CURRENT_VALUE_ZERO")`）；基期与当期同为 `0.0` 优先报 `BASE_VALUE_ZERO`。 |
| AC-6 | CFETS 指数口径与勾稽差值不阻断 | **PASS** | 源码 L621–L625；`test_d1_cfets_index_no_bilateral_appreciation_and_reconciliation_diff_no_block` 通过；独立探针 `PROBE_E` 实测 `101.00→102.50` 配 `official=0.25` 得 `diff=1.235149pp`、`mom_status='ok'`、`blocker_code=None`、两升幅字段均为 `None`；`official=None` 时 `diff=None`。 |
| AC-7 | 所有阻断态三新字段均为 `None` | **PASS** | 源码 L530–L532、L597–L601；`test_d1_blocked_states_keep_new_fields_none`、`test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants`、`test_d1_non_finite_value_blocked_before_zero_check` 覆盖全部 8 类阻断码，阻断路径均在写入三字段前返回，三键均保持初始化的 `None`。 |
| AC-8 | `flash_report` 与 `report_snapshot` 一致透出及 Fail-Closed | **PASS** | `fx_monthly.py` L682–L684、`report_snapshot.py` L475–L477；`D1-06`/`D1-08`/`D1-09` 通过；独立探针 `PROBE_F` 实测三序列 `flash_report.conclusion`、`report_snapshot.summary["fx"]` 与 `items` 三字段逐项相等，快照 `ready`。 |
| AC-9 | `snapshot.json` 确定性哈希与离线回放 | **PASS** | `test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields`（`D1-10`）通过；独立探针 `PROBE_F` 确认 `payload_bytes`（13603 bytes）含 `b"rmb_appreciation_pct"`、`b"rmb_appreciation_formula"`、`b"mom_reconciliation_diff_pp"` 且不含 `b"generated_at"`。 |
| AC-10 | 负向对照有效（10 failed / exit 1） | **PASS** | 评审在 `/tmp/negctl11` 副本回退 `src/domains/rmb_fx/fx_monthly.py` 与 `src/domains/rmb_fx/report_snapshot.py` 至 `b2147a7^` 后独立复现：`10 failed, 38 deselected in 18.68s`，`NEGCTL_EXIT=1`。 |
| AC-11 | 本地回归计数与双绿门槛 | **PASS** | 本地实跑精确产出 `33 / 15 / 232 / 257 passed`（全 `exit=0`）；PR #11 最新 head `520736a` 触发云端 `run 49210000795`（`completed / success`，`test` job `10/10`）。日志正文因无令牌 403 未独立拉取，详见第 3 节对账表。 |
| AC-12 | 脱敏与合并规范 | **PASS** | `git log --format="%H %an <%ae> %ad %s" f240e986..HEAD` 确认实现与报告提交作者均为 `hermes <hermes@local>`；对 `git diff f240e986..HEAD` 扫描私网 IP、私有绝对路径、个人邮箱与凭据正则返回 `NO_SENSITIVE_MATCH`；PR #11 保持 `open` 未合并（后续合并须保留 merge commit）。 |

---

## 3. 双绿对账证据表（依据 `.ai/policies/ci-gate.md` §3.2）

| 字段 | 本地隔离侧（评审独立实测） | 云端 `GitHub Actions` 侧（公共 API 实测） |
|---|---|---|
| SHA | `520736a736cbd64f094840b9a79ad7b6abe81879`（与执行方 `local_sha = b2147a7d6aeb8c1413c45ae0512d1308fc275462` 之间 `git diff b2147a7..520736a --name-only` 仅含 `report.md`，代码/测试/依赖/CI 零变更，符合 `ci-gate.md` §2.3） | `520736a736cbd64f094840b9a79ad7b6abe81879`（PR #11 最新 `head_sha`；前序 `07225219b8a65f7961e398d02099120db1daca40` 亦对应绿灯 `run 49209552430`） |
| 运行标识 | `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py`（`exit=0`）；`... tests/test_rmb_fx_report_snapshot.py`（`exit=0`）；`... tests/test_rmb_fx_*.py`（`exit=0`）；`... tests/`（`exit=0`） | `run_id=49210000795`，`event=pull_request`，`status=completed`，`conclusion=success`（`2026-12-14T04:07:11Z` → `04:11:34Z`） |
| 环境 | 评审离线工作区（`python 3.12.16`，未改动工作区，无生产数据挂载；注：本评审容器内未另起嵌套 Docker，执行方冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 记录见 `report.md` §1） | `ubuntu-latest`（`runner: GitHub Actions 1000000167`），`.github/workflows/ci.yml` 指定 `python-version: "3.12"` |
| 依赖版本 | 实测 `python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` | `Show resolved versions` 步骤状态 `completed / success`；**日志正文未独立拉取**（无令牌访问 `/actions/runs/49210000795/logs` 与 `/actions/jobs/151387238334/logs` 均返回 HTTP `403`）。`requirements.txt` 锁定 `duckdb==1.5.5`、`pytest>=8.0,<9.0`；`report.md` §7 对同代码快照 `run 49209552430` 申报 `duckdb 1.5.5 / pytest 8.4.2` |
| 各测试集计数 | `test_rmb_fx_fx_monthly.py`: `33 passed`；`test_rmb_fx_report_snapshot.py`: `15 passed`；`tests/test_rmb_fx_*.py`: `232 passed`；`tests/`: `257 passed`（均 `0 failed / 0 skipped / 0 errors`） | `Run rmb_fx tests` 与 `Run full test suite` 两步均 `completed / success`；**日志正文未独立拉取**（HTTP `403`，逐项数字未独立验证；`report.md` §7 对同代码快照 `run 49209552430` 申报 `232 passed / 257 passed`） |
| job 结论 | — | `job 151387238334`（`test`）：`success (10/10)`（含 `Set up job`、`Checkout`、`Set up Python`、`Install dependencies`、`Show resolved versions`、`Run rmb_fx tests`、`Run full test suite`、`Post Set up Python`、`Post Checkout`、`Complete job`） |

**三项对账结论**：
1. **SHA 一致性**：`MATCH`（评审本地实跑 HEAD `520736a7` == 云端 `run 49210000795` `head_sha` `520736a7` == PR #11 `head_sha` `520736a7`；且 `b2147a7..520736a` 仅含 `report.md`）。
2. **依赖版本一致性**：`MATCH`（受限说明：本地实测 `duckdb 1.5.5 / pytest 8.4.2`，云端 `requirements.txt` 与 `ci.yml` 零改动且步骤 5 `Show resolved versions` 为 `success`，但 Actions 日志接口返回 HTTP `403`，**日志正文未独立拉取**，该项逐字版本串以配置锁定 + 步骤成功 + `report.md` 同代码快照申报间接印证）。
3. **计数一致性**：`MATCH`（受限说明：本地实测 `232 passed` / `257 passed` 与 `plan.md` §6 完全一致，云端步骤 6/7 `Run rmb_fx tests` 与 `Run full test suite` 均为 `success`，但 Actions 日志接口返回 HTTP `403`，**日志正文未独立拉取**，合并前负责人可凭令牌抽核 `run 49210000795` 日志正文）。

---

## 4. 评审实跑测试、负向对照与自写探针输出摘要

### 4.1 依赖版本与四组回归测试（在 HEAD `520736a` 实跑）

```text
$ python3 -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"
python 3.12.16 duckdb 1.5.5 pytest 8.4.2

$ python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py
.................................                                        [100%]
33 passed in 27.46s
EXIT_FX=0

$ python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py
...............                                                          [100%]
15 passed in 66.49s (0:01:06)
EXIT_RS=0

$ python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py
........................................................................ [ 31%]
........................................................................ [ 62%]
........................................................................ [ 93%]
................                                                         [100%]
232 passed in 154.10s (0:02:34)
EXIT_RMB=0

$ python3 -m pytest -q -p no:cacheprovider tests/
........................................................................ [ 28%]
........................................................................ [ 56%]
........................................................................ [ 84%]
.........................................                                [100%]
257 passed in 152.16s (0:02:32)
EXIT_ALL=0
```

### 4.2 独立负向对照（在 `/tmp/negctl11` 副本执行，未触碰工作区）

命令：复制仓库到 `/tmp/negctl11`，执行 `git checkout b2147a7^ -- src/domains/rmb_fx/fx_monthly.py src/domains/rmb_fx/report_snapshot.py`（核验副本导入 `fx_monthly` 时 `hasattr(m, 'CODE_CURRENT_VALUE_ZERO') == False`），运行 `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d1_`：

```text
FFFFFFFFFF                                                               [100%]
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_cny_per_usd_appreciation_and_depreciation_anchors
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_usd_per_cny_same_direction_formula_and_economic_equivalence
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_current_value_zero_blocks_cny_per_usd_and_exports_constants
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_cfets_index_no_bilateral_appreciation_and_reconciliation_diff_no_block
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_blocked_states_keep_new_fields_none
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_flash_report_conclusion_exposes_appreciation_and_reconciliation_fields
FAILED tests/test_rmb_fx_fx_monthly.py::test_d1_non_finite_value_blocked_before_zero_check
FAILED tests/test_rmb_fx_report_snapshot.py::test_d1_snapshot_summary_fx_exposes_appreciation_and_cfets_reconciliation
FAILED tests/test_rmb_fx_report_snapshot.py::test_d1_snapshot_current_value_zero_blocks_snapshot_fail_closed
FAILED tests/test_rmb_fx_report_snapshot.py::test_d1_snapshot_deterministic_hash_and_offline_replay_with_new_fx_fields
10 failed, 38 deselected in 18.68s
NEGCTL_EXIT=1
```

（验证结束后已删除 `/tmp/negctl11`。）

### 4.3 独立自写探针输出（不依赖 `tests/` 模块，自建合成 Parquet 批次）

```text
PROBE_A PASS: rmb=0.751880%, self=-0.746269%, formula='base / current - 1'
PROBE_B PASS: rmb=-0.990099%, self=1.000000%
PROBE_C PASS: rmb=0.751880%, formula='current / base - 1'
PROBE_D PASS: usd_per_cny_zero=(ok,-100.0), cny_per_usd_zero=CURRENT_VALUE_ZERO, both_zero=BASE_VALUE_ZERO
PROBE_E PASS: cfets_with_official_diff=1.235149pp (no block), cfets_no_official_diff=None
PROBE_F PASS: snapshot_status=ready, sha256=774535ca8fd8884b..., payload_bytes=13603
PROBE_G PASS: bit-exact self_mom_pct match vs b2147a7^ -> {'fx.usd_cny': -0.7462686567164152, 'fx.usd_cnh': 1.000000000000004, 'cfets.rmb_index': 1.4851485148514851}
```

### 4.4 GitHub 公共 API 核验输出（无令牌）

```text
pr: 11 state: open draft: False head_sha: 520736a736cbd64f094840b9a79ad7b6abe81879 base: main f240e98611cf22c0f411746daaf9e2498cba6470
runs_for_520736a: 1
49210000795 CI pull_request completed success 520736a736cbd64f094840b9a79ad7b6abe81879 2026-12-14T04:07:11Z 2026-12-14T04:11:34Z
job: 151387238334 test completed success runner: GitHub Actions 1000000167 labels: ['ubuntu-latest'] steps: 10 passed: 10
run_logs_http=403
job_logs_http=403
```

---

## 5. 对「`request.md` §3 锚点 `+0.7463%` 与公式 `+0.7519%` 冲突」的独立裁定

核对 `request.md` 第 13 行（§1.1）与第 42 行（§3）：
- §1.1 规定直接标价法（`cny_per_usd`）人民币升幅为「上月末报价 ÷ 本月末报价 − 1」，示例 `6.70 → 6.65` 对应 `+0.75%`；
- §3 第 42 行正文写「`6.70 → 6.65` 对应 `+0.7463%`（精确 `pytest.approx((6.70/6.65 - 1)*100)`）」，正文数字与同句括号公式存在冲突。

独立实算：
- 规范公式 `(6.70 / 6.65 - 1.0) * 100.0 = +0.7518796992481258%`（约 `+0.7519%`，保留两位小数 `+0.75%`，与 §1.1 一致）；
- 既有原始报价变动率 `(6.65 - 6.70) / 6.70 * 100.0 = -0.7462686567164152%`（约 `-0.7463%`）。

**评审独立裁定**：`request.md` §3 正文 `+0.7463%` 确系误取 `|(current - base) / base|`（即把既有 `self_mom_pct` 的相反数当作人民币升幅），权威口径唯一应为 `(base / current - 1.0) * 100.0`（`+0.7519%`）。经源码核对与 `PROBE_A` 验证，实现 `b2147a7` 与测试断言均严格采用 `(base / current - 1.0) * 100.0`（实测 `+0.751880%`，与错误值 `+0.7463%` 偏差超过 `0.0055 pp`），同时保留 `self_mom_pct = -0.746269%`（两者符号相反），**未踩坑，裁定完全正确**。

---

## 6. 问题清单

### 必须修复
无。

### 建议改进（非阻断）
1. **CFETS `official_mom_pct` 有限性防御性检查**（`src/domains/rmb_fx/fx_monthly.py` L623）：当前写法为 `if result["official_mom_pct"] is not None:`；虽然常规入库已由 `src/domains/rmb_fx/gates.py` L205 `check_amount` 拦截非有限值，后续迭代可补齐 `and math.isfinite(result["official_mom_pct"])` 以与 `plan.md` §4.3 保持纵深防御一致。
2. **测试细节补强**（非阻断）：
   - `tests/test_rmb_fx_fx_monthly.py` L1079 对 `BASE_VALUE_ZERO` 仅显式断言了 `rmb_appreciation_pct is None`，可顺带断言 `rmb_appreciation_formula is None` 与 `mom_reconciliation_diff_pp is None`（评审探针 `PROBE_D` 已验证三键均为 `None`）；
   - `tests/test_rmb_fx_report_snapshot.py` `D1-10` 可补一组平盘输入（如 `7.00 → 7.00`）以直接演练 `-0.0` 归零路径（`_normalize_json_value` 既有逻辑已覆盖）。
3. **报告编号对齐**：`report.md` §9 将 `plan.md` §9 的 `AC-1 ~ AC-12` 合并编号为 `AC-1 ~ AC-11`，建议后续轮次严格沿用 `plan.md` 原始 AC 编号；另因本评审环境无 GitHub 令牌导致 `run 49210000795` 日志正文未独立拉取，项目负责人合并前（保留 merge commit）可快速抽核 step 5/6/7 原始日志。

---

Decision: PASS
