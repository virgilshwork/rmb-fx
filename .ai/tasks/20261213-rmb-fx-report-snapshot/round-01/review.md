# Round-01 独立评审结论：`report.snapshot` 月报快照总装、冻结落盘与离线回放

## 评审表头

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261213-rmb-fx-report-snapshot` |
| 轮次 | `round-01`（`max_rounds=1`） |
| 评审方 | `agy` |
| 被评审 `impl_sha` | `6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd` |
| PR head SHA | `ead2775d9a61ff584ec85aacb8790ddfb61292db`（PR #10，`feat/rmb-fx-report-snapshot` → `main`） |
| 基线 `base_sha` / `plan_sha` | `e82e3fa0740483fa42f9bf47e24a75b59606074f` / `48b7c6ddb7afc7e6025c02bc18c3b1f896a8b66c` |
| 评审时间 | `2026-12-13T16:09:36Z`（`2026-12-14 00:09:36 +08:00`） |

---

## 1. Git 核对与范围审计

独立执行以下命令核对提交链路与改动边界：

```text
$ git rev-parse HEAD
ead2775d9a61ff584ec85aacb8790ddfb61292db

$ git diff e82e3fa..HEAD --name-only
.ai/tasks/20261213-rmb-fx-report-snapshot/request.md
.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/plan.md
.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md
src/domains/rmb_fx/report_snapshot.py
tests/test_rmb_fx_report_snapshot.py

$ git diff 6ae1d24..HEAD --name-only
.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md
```

`git show --stat 6ae1d24 e7a6252 ead2775` 摘录：
- `6ae1d24`（`hermes <hermes@local>`）：新增 `src/domains/rmb_fx/report_snapshot.py`（`+1022`）与 `tests/test_rmb_fx_report_snapshot.py`（`+798`），共 `2 files changed, 1820 insertions(+)`。
- `e7a6252`（`hermes <hermes@local>`）：新增 `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md`（`+115`）。
- `ead2775`（`hermes <hermes@local>`）：仅回填 `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/report.md`（`+16 / -2`）。

确认 `contracts.py`、`gates.py`、`view.py`、`monthly.py`、`safe_view.py`、`fx_monthly.py`、`yield_spread.py`、`requirements.txt`、`.github/workflows/ci.yml` 及既有 235 条测试**零修改**。`impl_sha..pr_head_sha` 区间仅改动 `.ai/` 下的 `report.md`，符合 `.ai/policies/ci-gate.md` §2.3。

---

## 2. AC-1 ~ AC-12 逐项核验结论

| 编号 | 验收项 | 结论 | 独立核验依据（命令、输出与源码/diff 摘录） |
|---|---|---|---|
| **AC-1** | 路径范围合规 | **PASS** | `git diff e82e3fa..HEAD --name-only` 仅含 5 个允许路径；`git show --stat 6ae1d24 e7a6252 ead2775` 核实既有源码/测试/依赖/工作流零修改。 |
| **AC-2** | 待决项 D-1 ~ D-4 精确落地 | **PASS** | 源码核读 `src/domains/rmb_fx/report_snapshot.py`：D-1 `_collect_input_batches`（L244-L269）编码 `"{dataset}/{batch_id}@{manifest_sha256}"`、冲突抛 `INPUT_BATCH_CONFLICT`、字典序排序并与 `input_batches` 一致；D-2 路径 `<out_dir>/report.snapshot/<kind>/<YYYY-MM>/v<ver>`（L769-L775）与 `SNAPSHOT_ALREADY_EXISTS`/`SNAPSHOT_NOT_COMMITTED`；D-3 统一 `ViewError` 且 `_map_gate`（L193-L195）将 `NAIVE_DATETIME` 映射为 `GENERATED_AT_NAIVE`；D-4 `allow_blocked=False` 默认抛 `SNAPSHOT_BLOCKED`（L763-L767）。探针 5a/5c/5d/5e 及 `RS-01/07/08` 实测通过。 |
| **AC-3** | 参数快速失败完备 | **PASS** | 源码 `build_report_snapshot`（L603-L641）与 `_validate_specs`（L537-L580）覆盖 `report_month`/`base_month`/`as_of`/`generated_at`/`as_of > generated_at`/`report_kind`/`rules_version`/`report_version`/`fx_series`/`safe_specs`/`macro_series` 快速失败且不受 `strict` 影响；`RS-06` 与探针 5e（`AS_OF_AFTER_GENERATED`）实测通过。 |
| **AC-4** | 四大域全绿总装与摘要完整 | **PASS** | 源码 `_collect_fx`/`_collect_safe`/`_collect_yield`/`_collect_macro`/`_build_summary`（L288-L525）精确对齐 plan §4.2-4.3；`RS-01`（四域全绿含 `macro_series=("cn_cpi_yoy",)`）与 `RS-02`（`macro_series=()` + `macro_store=None` → `summary["macro"] == {}`）及探针 5a 实测通过。 |
| **AC-5** | Fail-Closed 阻断门禁有效 | **PASS** | 源码 L659-L665、L703-L707 确认任一域阻断即 `snapshot_status="blocked"`、`ready_for_render=False`、`summary=None`、`strict=True` 抛 `SNAPSHOT_BLOCKED`；`RS-03/04/05` 覆盖 FX/SAFE/利差/宏观各类阻断；独立探针 5f（SAFE 10 月撤回叠加早先 10 月已报行）确证不复活旧值、整份 `blocked` 且 `summary is None`。 |
| **AC-6** | 确定性哈希复现 | **PASS** | 源码 `_normalize_json_value`/`canonical_json_bytes`（L206-L233）归零 `-0.0`、拒 `NaN/±Inf`（`SNAPSHOT_NON_FINITE`）、`payload` 不含 `generated_at`、`blockers` 与 `provenance` 显式排序、`registry` 去重排序。独立探针 5a（不同 `generated_at` 含 `None` + 反转三 store 加载顺序）实测 `payload_bytes`（12265 字节）与 `manifest_sha256` 逐字节一致，且 `b"generated_at" not in payload_bytes`。 |
| **AC-7** | 原子落盘与不可变性 | **PASS** | 源码 `write_report_snapshot`（L743-L817）经 `.staging-<uuid>` 写入 → 回读校验 SHA-256 → `os.replace`，异常分支 `except BaseException` 清理暂存目录；`RS-07/08` 与独立探针 5c（同版本二次写抛 `SNAPSHOT_ALREADY_EXISTS` 且 `snapshot.json`/`pointer.json` 原字节不变）、探针 5d（阻断默认拒写且不建目录）实测通过。 |
| **AC-8** | 离线回放 6 阶段防篡改校验 | **PASS** | 源码 `load_report_snapshot`（L903-L1022）严格按 6 阶段执行；`RS-09/10/11/12` 实测通过；独立探针 5b（篡改 `snapshot.json` 单字节 → `SNAPSHOT_HASH_MISMATCH`）、5d（`allow_blocked=True` 落盘后回放维持 `blocked`/`summary=None`/blockers 非空）、5e（`verify_report_layer(FxPriceMonthEnd(...))` → `LAYER_MISMATCH`）实测通过。 |
| **AC-9** | 负向对照有效 | **PASS** | 在独立临时副本目录删除 `src/domains/rmb_fx/report_snapshot.py` 后运行 `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py`，实测 **`12 failed in 0.20s`**、退出码 **`1`**，12 条失败原因均为 `ModuleNotFoundError: No module named 'src.domains.rmb_fx.report_snapshot'`，严格满足 plan §7。 |
| **AC-10** | 三组本地隔离测试全绿 | **PASS** | 评审实跑（`python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`）：定向 `12 passed`（53.54s，exit 0）、`test_rmb_fx_*.py` `222 passed`（130.96s，exit 0）、`tests/` 全量 `247 passed`（130.34s，exit 0），全部 `0 failed / 0 skipped / 0 errors`。 |
| **AC-11** | 双绿评审门槛 | **PASS** | 遵循 `.ai/policies/ci-gate.md`：本地隔离侧（`impl_sha` 与 `HEAD` 均已验证）全绿，云端 PR #10 最新 `head_sha`（`ead2775d...`）对应 `run 49130811922`（`event=pull_request`）`status=completed`、`conclusion=success`、`test` job `10/10` 步骤成功；三项对账见第 3 节。 |
| **AC-12** | 脱敏与合并规范 | **PASS** | `git log e82e3fa..HEAD` 提交身份均为 `hermes <hermes@local>`（plan 为 `agy <agy@local>`）；正则扫描新增源码、测试与 `report.md` 无私网 IP、无私有绝对路径、无个人邮箱、无凭据（全部 `CLEAN`）；PR #10 当前 `state=open`、`draft=False`、`merged=False`（未合并）。 |

---

## 3. 双绿对账证据表（`ci-gate.md` §3.2）

> 注：通过 GitHub 公共 API（无令牌）独立核验 PR #10（`head_sha = ead2775d9a61ff584ec85aacb8790ddfb61292db`）及其 Actions run / job / step 结论；调用 `/actions/jobs/151133207596/logs` 返回 `HTTP 403 Forbidden`，因此**日志正文未独立拉取**。下方云端版本与计数参照同代码快照的 `.github/workflows/ci.yml` 步骤通过状态（10/10）及 `report.md` 第 7 节所引前序同代码 run `49130417291` 实测值标注。

| 字段 | 本地隔离侧 | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd`（`report.md` 隔离镜像 `local_sha`）；`ead2775d9a61ff584ec85aacb8790ddfb61292db`（`agy` 评审复跑 `HEAD`，`6ae1d24..ead2775` 仅改 `report.md`） | `ead2775d9a61ff584ec85aacb8790ddfb61292db`（PR #10 最新 `head_sha`；前序报告提交 `e7a6252e1c86af91f337ab068ac4430ec43ecd89` 对应 `run 49130417291` 亦为 `success`） |
| 运行标识 | `python3 -m pytest -q -p no:cacheprovider` 三组命令，退出码均为 `0` | `run_id = 49130811922`，触发事件 `pull_request`，`job_id = 151133207596` |
| 环境 | 冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、`:ro`、无生产数据挂载（`agy` 复跑环境：Linux + Python `3.12.16`，`PYTHONDONTWRITEBYTECODE=1`） | `ubuntu-latest`，Python `3.12`（`.github/workflows/ci.yml`） |
| 依赖版本 | 实测 `duckdb 1.5.5`、`pytest 8.4.2` | `Show resolved versions` 步骤 `completed/success`（日志正文未独立拉取；同 `requirements.txt` 下 `report.md` 记为 `duckdb 1.5.5`、`pytest 8.4.2`） |
| 各测试集计数 | 定向 `12 passed`；`tests/test_rmb_fx_*.py` `222 passed`；`tests/` `247 passed`（均 `0 failed / 0 skipped / 0 errors`） | `Run rmb_fx tests` 与 `Run full test suite` 步骤均 `completed/success`（日志正文未独立拉取；`report.md` 记前序同代码 `run 49130417291` 为 `222 passed` / `247 passed`） |
| job 结论 | — | `test` job：`success (10/10)`（`Set up job` / `Checkout` / `Set up Python` / `Install dependencies` / `Show resolved versions` / `Run rmb_fx tests` / `Run full test suite` / `Post Set up Python` / `Post Checkout` / `Complete job` 全绿） |

**三项对账结论**：
1. **SHA 一致性**：`MATCH`（`impl_sha 6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd` 至 `pr_head_sha ead2775d9a61ff584ec85aacb8790ddfb61292db` 仅改动 `.ai/.../report.md`，零代码/测试/依赖/工作流变更；且评审方在 `ead2775d...` 上复跑全绿，满足 `local_sha == ci_head_sha == pr_head_sha` 与 `ci-gate.md` §2.3）。
2. **依赖版本一致性**：`MATCH`（本地实测 `duckdb 1.5.5` / `pytest 8.4.2`，云端 `run 49130811922` `Show resolved versions` 步骤 `success`；受无令牌 API 403 限制，日志正文未独立拉取，结合 `requirements.txt` 零变更与 `run 49130417291` 基线对账一致）。
3. **计数一致性**：`MATCH`（本地与评审复跑均精确为 `12 / 222 / 247 passed`、`0 failed / 0 skipped / 0 errors`，云端 `run 49130811922` 两组测试步骤均 `success`；受无令牌 API 403 限制，日志正文未独立拉取）。

---

## 4. 评审方实跑测试、负向对照与独立探针摘要

### 4.1 三组 pytest 实跑结果（`python 3.12.16` / `duckdb 1.5.5` / `pytest 8.4.2`）

```text
$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py
12 passed in 53.54s   (EXIT=0)

$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py
222 passed in 130.96s (EXIT=0)

$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests/
247 passed in 130.34s (EXIT=0)
```

### 4.2 独立复现负向对照

复制仓库至临时副本目录，仅删除副本内 `src/domains/rmb_fx/report_snapshot.py`（未修改当前工作区），执行定向测试后清理副本：

```text
FFFFFFFFFFFF                                                             [100%]
12 × ModuleNotFoundError: No module named 'src.domains.rmb_fx.report_snapshot'
12 failed in 0.20s
NEGCTL_EXIT=1
```

### 4.3 独立探针结果（自写脚本 5a ~ 5f + 补充项）

| 探针 | 验证内容 | 实测结果 |
|---|---|---|
| **5a（确定性）** | 同夹具以不同 `generated_at`（显式时刻 vs `None`）及反转三 store 批次加载顺序反复总装；校验 `snapshot.json` 不含 `generated_at`、`-0.0` 归零、`NaN/±Inf` 拒收 | `PASS`：`sha256=3eb51317604c69c709e11ab37e40b264a97a2048812f41a2135ea05ff074673f`，`bytes=12265` 逐字节一致，`rev_order_match=True`，`generated_at_in_snapshot=False`，`NaN/±Inf` 抛 `SNAPSHOT_NON_FINITE` |
| **5b（篡改）** | 落盘后篡改 `snapshot.json` 末尾 1 字节再调用 `load_report_snapshot` | `PASS`：抛出 `ViewError("SNAPSHOT_HASH_MISMATCH")` |
| **5c（不可变）** | 同版本二次调用 `write_report_snapshot` | `PASS`：抛出 `ViewError("SNAPSHOT_ALREADY_EXISTS")`，原 `snapshot.json` 与 `pointer.json` 字节流均未改变 |
| **5d（阻断快照落盘）** | 阻断快照默认落盘与 `allow_blocked=True` 落盘后离线回放 | `PASS`：默认落盘抛 `ViewError("SNAPSHOT_BLOCKED")` 且未创建输出目录；`allow_blocked=True` 落盘后 `load_report_snapshot` 得到 `snapshot_status="blocked"`、`ready_for_render=False`、`summary=None`、`blockers` 非空（1 条） |
| **5e（Layer 与时序门禁）** | `verify_report_layer(FxPriceMonthEnd(...))` 与 `as_of > generated_at` | `PASS`：分别抛出 `ViewError("LAYER_MISMATCH")` 与 `ViewError("AS_OF_AFTER_GENERATED")` |
| **5f（真实阻断反例）** | SAFE 10 月结售汇先有已报行再被更晚 `release` 撤回（`WITHDRAWN`） | `PASS`：未复活旧值，整份 `snapshot_status="blocked"`、`summary=None`，命中 `section="safe"` / `code="SAFE_OBSERVATION_WITHDRAWN"` |
| **补充探针** | `verify_report_layer({"not": "contract"})` 与跨 store 同 `(dataset, batch_id)` 不同哈希 | `PASS`：分别抛出 `ViewError("NOT_A_CONTRACT_OBJECT")` 与 `ViewError("INPUT_BATCH_CONFLICT")` |

---

## 5. 问题清单

### 必须修复

无。

### 建议改进（非阻断，可留待后续迭代）

1. **`tests/test_rmb_fx_report_snapshot.py` `RS-02`（L357-L364）**：注释注明「反转加载顺序的独立 store 复现同一哈希」，但调用 `fx_fixture`/`safe_fixture`/`yield_fixture` 仍按原顺序加载批次；建议显式传入反转后的批次列表调用 `store.load(list(reversed(...)))` 以使测试代码与注释完全对应（本次评审已由独立探针 5a 补测通过）。
2. **`src/domains/rmb_fx/report_snapshot.py` `_assert_inside`（L892-L900）**：当快照目录内 `pointer.json` 或 `snapshot.json` 本身构成符号链接循环时，`path.resolve()` 会抛裸 `RuntimeError`；建议像阶段 1（L910-L913）一样捕获 `(OSError, RuntimeError)` 并统一映射为 `ViewError(CODE_SYMLINK_ESCAPE, ...)`。
3. **`src/domains/rmb_fx/report_snapshot.py` 阶段 6 与写入校验细节**：`load_report_snapshot` L985 比对 `payload.get("report_version") != expected` 在 Python 中会将 `True == 1` 判等，建议额外校验 `type(payload.get("report_version")) is int`；`write_report_snapshot` L759 校验 `snap.report_kind` 建议同步检查 `snap.report_kind == snap.report_kind.strip()`（防御正则 `$` 匹配尾随换行）。

---

Decision: PASS
