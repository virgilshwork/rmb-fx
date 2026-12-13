# Round-01 复审报告：中美 10Y 利差与双序列共同观测日门禁

## 元数据

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261213-rmb-fx-yield-spread` |
| 复审轮次 | `round-01`（复审，非新轮次） |
| 评审方 | `agy` |
| 仓库 / 分支 | `virgilshwork/rmb-fx` / `feat/rmb-fx-yield-spread`（PR #9 → `main`） |
| base_sha（40 位） | `d414be07dc7bf4319d3642d933a710ee84c8c828` |
| 被评审 `impl_sha`（40 位） | `6610ec5294d5167fb5f0b912feb61d7d450ef915`（初版 `60a21c8e2a4c5b40cbc183b044144e5344f00353`） |
| PR head SHA（40 位） | `af3f38a4a163f0173338df29e3520fdf1ad553e6` |
| 复审时间 | `2026-12-13T15:08:04Z` |

---

## 首轮裁决与必须修复项摘要（追溯记录）

- **首轮裁决**：`REVISE`（初版实现 `60a21c8`，AC-5 判 `FAIL`）。
- **首轮必须修复项（1 项）**：`YieldSpreadStore._merge()` 观测载荷比较存在两处叠加缺陷——未维护独立 `obs_payloads` 映射，直接用 `obs[key]` 的 `tuple(seen[5:9])` 切片比对（右移一位漏掉 `status` 并混入 `object_name`），且 `obs[key]` 存原始 `value` 而 `payload[2]` 存 `_canonical_float(value)`，形态不同永不相等；导致任意两个批次含相同观测键（即便载荷完全一致，或同批次重复传入 `store.load([o1, o1])`）必然误抛 `OBSERVATION_CONFLICT`，违反 `plan.md` §4.2 合并契约。
- **首轮建议改进项（4 项）**：① `YS-08` 补齐 `strict=True` 断言；② `CALENDAR_UNCOVERED` 的 `blocker_detail` 去掉重复错误码前缀；③ 延迟导入改用 `importlib` 以对齐 `ModuleNotFoundError` 措辞（首轮已确认不构成缺陷）；④ 负责人凭据抽查云端 Actions 原始日志正文。

---

## 1. 首轮必须修复项关闭结论

| 编号 | 项目 | 结论 | 独立核验依据 |
|---|---|---|---|
| MF-1 | `YieldSpreadStore._merge()` 观测载荷比较错误 | **CLOSED** | 经 `git show 6610ec5` 逐行核对与独立探针复跑确认关闭，见下。 |

**独立核验详情**：

1. **源码修订核验（`git show 6610ec5`）**：
   - `src/domains/rmb_fx/yield_spread.py` L223 新增独立映射 `obs_payloads: dict[tuple, tuple] = {}`；
   - L272-279 改为 `seen_payload = obs_payloads.get(key)` 比较规范化载荷 `payload = (str(row["status"]), row["source_locator"], _canonical_float(row.get("value")), row.get("observation_date"))`，不一致抛 `ViewError("OBSERVATION_CONFLICT", ...)`，否则写入 `obs_payloads[key] = payload`；已完全移除对 `obs[key]` 的 `seen[5:9]` 切片比较；
   - `cal` 分支（L242-263，以 `tuple(seen[3:7]) != payload` 比对，对应索引 `3..6` 存的就是规范化 `payload[0..3]`）与 `release` 分支（L228-241，独立 `signatures` 映射）均未被误改；独立探针另行验证 `cal` 同键同载荷去重（`cal == 1`）、`cal` 异载荷抛 `CALENDAR_CONFLICT`、`release` 异签名抛 `RELEASE_CONFLICT` 均正常；
   - `tests/test_rmb_fx_yield_spread.py` `YS-09`（L642-663）补齐同批次重复传入 `[obs_a, obs_a]` 与跨批次同键同载荷 `[obs_a, obs_a_copy]` 幂等去重断言（`load()` 返回 `1` 且 `count()["obs"] == 1`）。
2. **首轮探针 4 / 4c 及冲突未漏检复跑结果**：
   - **探针 4（跨批次同键同载荷 `store.load([o1, o2])`）**：返回 `1`，`count() == {'obs': 1, 'cal': 0, 'release': 1}`，不再抛 `OBSERVATION_CONFLICT`；
   - **探针 4c（同批次重复传入 `store.load([o1, o1])`）**：返回 `1`，`count() == {'obs': 1, 'cal': 0, 'release': 1}`，不再抛 `OBSERVATION_CONFLICT`；
   - **异载荷冲突探针（同键不同 `value`：`2.15` vs `2.16`）**：精确抛 `ViewError("OBSERVATION_CONFLICT")`；
   - **异状态冲突探针（同键不同 `status`：`reported` vs `withdrawn`）**：精确抛 `ViewError("OBSERVATION_CONFLICT")`，证实 `status` 已纳入比较且未因修复漏检冲突。

**首轮建议项落实核验**：
- `YS-08` `strict=True` 断言：**已落实**（`tests/test_rmb_fx_yield_spread.py` L554-564 覆盖 `OBSERVATION_WITHDRAWN`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`CALENDAR_UNCOVERED`）。
- `blocker_detail` 去重前缀：**已落实**（`src/domains/rmb_fx/yield_spread.py` L489 改用 `exc.message`；探针实测 `CALENDAR_UNCOVERED` 时 `blocker_detail == "yield.cn_10y/cal-cn-bond-2026 无任何日历行（版本缺失）"`，不再含重复错误码前缀）。
- 延迟导入改 `importlib`：执行方说明未采纳理由，首轮已裁定非缺陷，接受。

---

## 2. 验收标准逐项结论（AC-1 ~ AC-10）

| 编号 | 验收项 | 结论 | 复审说明 |
|---|---|---|---|
| AC-1 | 路径范围合规 | **PASS** | 复核 `git diff --name-only d414be0..HEAD` 仅含 `request.md`、`round-01/plan.md`、`round-01/report.md`、`src/domains/rmb_fx/yield_spread.py`、`tests/test_rmb_fx_yield_spread.py`；`6610ec5..af3f38a` 仅改 `round-01/report.md`；既有源码、既有测试、依赖与 CI 工作流零修改。 |
| AC-2 | D-1 / D-2 / D-3 落地一致 | **PASS** | 沿用首轮结论 + 抽样复核 `yield_spread.py` 常量与 `__all__`（L28-85）、三等式匹配（L364-367）与 `cn_10y - us_10y` 计算（L516-533）在 `6610ec5` 中未被破坏。 |
| AC-3 | 共同观测日门禁正确 | **PASS** | 沿用首轮结论 + 复核 `_month_coverage` / `common_observation_date` 未改动，且 `CALENDAR_UNCOVERED` 阻断的 `blocker_detail` 去重前缀已实测通过。 |
| AC-4 | 防错配与防回填有效 | **PASS** | 沿用首轮结论 + `YS-04` 随定向测试集复跑通过。 |
| AC-5 | 选版与异常防御完备 | **PASS** | **本轮由 `FAIL` 转 `PASS`**。`_merge()` 观测载荷比较修复已关闭（见第 1 节）；独立探针复核 `YS-05`/`YS-06` 全部语义成立：撤回不复活旧值（`OBSERVATION_WITHDRAWN`，`us_yield_pct=None`）、屏蔽（`OBSERVATION_SUPPRESSED`，`cn_yield_pct=None`）、`NaN`/`inf`/`-inf`/`None` 均阻断为 `OBSERVATION_INVALID` 且不补零、跨时区同刻同载荷（`+08:00` 与 `-04:00`）返回 `ok` 不算歧义、同刻异载荷阻断为 `YIELD_SPREAD_AMBIGUOUS` 且 `us_state="ambiguous"`。 |
| AC-6 | 两期利差变动与参数快败正确 | **PASS** | 沿用首轮结论 + 复核 `YS-08` 补齐 4 类阻断的 `strict=True` 断言，随定向测试集复跑通过。 |
| AC-7 | 负向对照有效 | **PASS** | 沿用首轮结论；执行方在修订后复测负向对照仍为 `9 failed` / 退出码 `1`，`ImportError` 与 `ModuleNotFoundError` 措辞差异首轮已判非缺陷。 |
| AC-8 | 三组测试精确全绿 | **PASS** | 评审方独立复跑三组测试精确命中 `9 passed` / `210 passed` / `235 passed`（另核既有 `safe_monthly` `15 passed`），全为 `0 failed / 0 skipped / 0 errors`、退出码 `0`（见第 4 节）。 |
| AC-9 | 双绿评审门槛 | **PASS** | 本地复跑与云端 PR #9 最新 head `af3f38a` 的 `CI / test`（`run 49125119569`，`10/10` 步骤成功）双绿且三项对账 `MATCH`（见第 3 节；公共 API 日志接口返回 403，日志正文未独立拉取）。 |
| AC-10 | 脱敏与合并规范 | **PASS** | 复核 `git log d414be0..HEAD` 实现与文档提交身份均为 `hermes <hermes@local>`；正则扫描 `yield_spread.py`、`test_rmb_fx_yield_spread.py`、`report.md` 均无私网 IP、私有绝对路径、个人邮箱或凭据；PR #9 当前 `state=open, draft=False, merged=False`，未合并。 |

---

## 3. 双绿对账证据表（遵循 `.ai/policies/ci-gate.md`）

| 字段 | 本地侧（评审方独立复跑 + 执行方隔离基线） | 云端 `GitHub Actions` 侧（公共 API 无令牌核验） |
|---|---|---|
| SHA | `af3f38a4a163f0173338df29e3520fdf1ad553e6`（`impl_sha = 6610ec5294d5167fb5f0b912feb61d7d450ef915`，区间仅改 `round-01/report.md`） | `af3f38a4a163f0173338df29e3520fdf1ad553e6`（PR #9 最新 `head.sha`） |
| 运行标识 | 评审方三组 `pytest -q -p no:cacheprovider`（均 exit `0`）；执行方隔离容器 `local_sha=6610ec5`（exit `0`） | `run 49125119569`，`event=pull_request`，`status=completed`，`conclusion=success` |
| 环境 | 评审方本地 Python 3.12.16 复跑；执行方冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、`:ro`、无生产数据挂载 | `ubuntu-latest`，`.github/workflows/ci.yml` 指定 `python-version: "3.12"` |
| 依赖版本 | 实测 `duckdb 1.5.5`、`pytest 8.4.2` | `requirements.txt` 锁定 `duckdb==1.5.5`、`pytest>=8.0,<9.0`；`Show resolved versions` 步骤 `success`（**日志正文未独立拉取**：无令牌访问 `/actions/jobs/151115001800/logs` 返回 `HTTP 403`） |
| 各测试集计数 | 定向 `9 passed`；`rmb_fx` `210 passed`；全量 `235 passed`（`0 failed / 0 skipped / 0 errors`） | `Run rmb_fx tests` `success`、`Run full test suite` `success`（**日志正文未独立拉取**：公共 API 返回 `HTTP 403`，未直接拉取到计数字面文本） |
| job 结论 | — | `test` job（`151115001800`）：`success (10/10)`（Set up job / Checkout / Set up Python / Install dependencies / Show resolved versions / Run rmb_fx tests / Run full test suite / Post Set up Python / Post Checkout / Complete job 全部 `success`） |

**三项对账结论**：
1. **SHA 一致性**：**MATCH**（`local_sha == ci_head_sha == pr_head_sha == af3f38a4a163f0173338df29e3520fdf1ad553e6`，且 `impl_sha 6610ec5..af3f38a` 仅变更 `.ai/tasks/20261213-rmb-fx-yield-spread/round-01/report.md`，符合 `ci-gate.md` §2.3 同代码快照口径）。
2. **依赖版本一致性**：**MATCH**（本地实测 `duckdb 1.5.5` / `pytest 8.4.2`，云端工作流按 `requirements.txt` 锁定 `duckdb==1.5.5` 与 `pytest>=8.0,<9.0` 且 `Show resolved versions` 步骤 `success`；因公共 API 403，日志正文未独立拉取）。
3. **计数一致性**：**MATCH**（本地独立实跑精确命中 `9 / 210 / 235 passed` 且 `0 failed / 0 skipped / 0 errors`，云端 `run 49125119569` 对应 `Run rmb_fx tests` 与 `Run full test suite` 均 `success`；因公共 API 403，日志正文未独立拉取，合并前负责人可按需带凭据抽查 `run 49125119569` 原始日志）。

---

## 4. 评审方实跑测试与探针输出摘要

环境核实：`python 3.12.16 duckdb 1.5.5 pytest 8.4.2`（分支 `feat/rmb-fx-yield-spread`，`HEAD af3f38a4a163f0173338df29e3520fdf1ad553e6`）。

| 命令 / 探针 | 结果 | 耗时 | exit |
|---|---|---|---|
| `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_yield_spread.py` | **9 passed** | 27.08s | 0 |
| `python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py` | **210 passed** | 91.02s | 0 |
| `python3 -m pytest -q -p no:cacheprovider tests/` | **235 passed** | 90.87s | 0 |
| 附：`python3 -m pytest -q -p no:cacheprovider tests/test_rmb_fx_safe_monthly.py` | **15 passed** | 9.67s | 0 |
| 探针 4 / 4c + 异值/异状态冲突 + `blocker_detail` + AC-5 全项 | **ALL_PROBES_OK** | — | 0 |
| `_merge()` `cal` 去重/冲突 + `release` 冲突探针 | **CAL_AND_RELEASE_PROBES_OK** | — | 0 |
| 脱敏正则扫描（源码 / 测试 / 报告） | **CLEAN**（0 命中） | — | 0 |

---

## 5. 问题清单

### 必须修复

无。首轮唯一必须修复项（`YieldSpreadStore._merge()` 观测载荷比较错误）已于 `6610ec5` 完整修复并验证关闭。

### 建议改进

1. **云端日志正文凭据抽查（非阻塞，负责人动作）**：因无令牌访问 GitHub Actions 日志接口返回 `HTTP 403`，`run 49125119569` 的日志正文未独立拉取；建议项目负责人在执行 merge commit 合入 `main` 前，带凭据抽查 `run 49125119569` 的 `Show resolved versions`、`Run rmb_fx tests`（`210 passed`）与 `Run full test suite`（`235 passed`）原始日志字面输出。
2. **报告元数据小瑕疵（非阻塞）**：`report.md` 顶部 CI 状态行仍指向初版 `run 49122736695`（第 7 节已说明评审以 PR 最新 head 为准），不影响技术正确性与双绿结论，无需为此再起提交。

---

Decision: PASS
