# Round-01 复审评审意见：`report.snapshot` 分级发布门禁（Task D2）

- **评审阶段**：`round-01 复审`（上轮裁决 `REVISE` 后复核）
- **任务 ID**：`20261214-rmb-fx-tiered-release-gates`
- **评审方**：`agy`　**实现方**：`Hermes`
- **仓库 / 分支 / PR**：`virgilshwork/rmb-fx` / `feat/rmb-fx-tiered-release-gates` / PR #12（目标 `main`）
- **基准 `base_sha`**：`11505ea772a140401a9ba65b497df1443cf74ea9`（`11505ea`）
- **被评审实现 `impl_sha`**：`180d39c575b150588619ece807265bc2c2683b0f`（`180d39c`）
- **PR 最新 `pr_head_sha`**：`df0986761d3cb82886a04f271857d92676c37fb4`（`df098676`）
- **复审本地工作区 `local_sha`**：`df0986761d3cb82886a04f271857d92676c37fb4`（`180d39c..df098676` 仅含 `report.md` 文档更新，代码与测试与 `180d39c` 逐字节一致）
- **复审环境**：`Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. 修复提交 `180d39c` 逐行核对与范围检查

复现命令与真实输出：

```text
$ git show --name-status 180d39c575b150588619ece807265bc2c2683b0f
M	src/domains/rmb_fx/report_snapshot.py
M	tests/test_rmb_fx_report_snapshot.py

$ git show --stat 180d39c575b150588619ece807265bc2c2683b0f
 src/domains/rmb_fx/report_snapshot.py | 17 +++++++-
 tests/test_rmb_fx_report_snapshot.py  | 77 ++++++++++++++++++++++++++++++-----
 2 files changed, 83 insertions(+), 11 deletions(-)

$ git show --name-status df0986761d3cb82886a04f271857d92676c37fb4
M	.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/report.md

$ git diff --name-status 11505ea772a140401a9ba65b497df1443cf74ea9..HEAD
A	.ai/tasks/20261214-rmb-fx-tiered-release-gates/request.md
A	.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/plan.md
A	.ai/tasks/20261214-rmb-fx-tiered-release-gates/round-01/report.md
M	src/domains/rmb_fx/fx_monthly.py
M	src/domains/rmb_fx/report_snapshot.py
M	tests/test_rmb_fx_fx_monthly.py
M	tests/test_rmb_fx_report_snapshot.py
```

逐行审查要点：
1. **范围核对**：`180d39c` 仅改动 `src/domains/rmb_fx/report_snapshot.py` 与 `tests/test_rmb_fx_report_snapshot.py` 共 2 个文件（`tests/test_rmb_fx_fx_monthly.py` 未触碰，比要求范围更收窄）；`df098676` 仅补记 `report.md` 第 11 节，零代码/测试/依赖/工作流变更；全分支 `11505ea..HEAD` 严格落在 `plan.md` 允许路径内。
2. **MF-1 改动（`report_snapshot.py` L780、L826–827、L833、L917）**：`_validate_specs` 新增关键字参数 `validate_macro: bool = True`；`validate_macro=False` 时将 `macro_series` 清空为 `()` 并跳过「非空必须提供 `macro_store`」检查，与既有 `validate_safe` 对称；`build_report_snapshot` 传入 `validate_macro=need_macro`。默认值保持 `True`，不影响直接调用者与 `official` 路径。（注：L920–921 的 `if not need_macro: macro_list = ()` 已成无害冗余，可后续顺手清理。）
3. **建议项改动（`report_snapshot.py` L565–570、L588–596）**：`_collect_yield` 在清洗非有限浮点时记录 `non_finite_fields`，随后在 `non_finite_fields and spread_res.get("spread_status") == "ok" and change_res.get("change_status") == "ok"` 成立时向 `blockers` 追加 `("yield_spread", "cn_us_10y", "OBSERVATION_INVALID")`。该条件对双 `ok` 路径有效，但在单侧 `ok + 非有限` 且另一侧返回 `advisory` 阻断码时存在残余缝隙（详见第 3、6 节）。

---

## 2. MF-1 关闭结论与独立探针实证

- **结论**：**`CLOSED`**

复现命令（独立运行 `flash` 三组合 + 损坏 `macro_store` 隔离 + `official` 未放宽校验 + `flash` FX Fail-Closed）：

```text
$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
# 调用 build_report_snapshot 验证：
# 1) flash + macro_series=("cn_cpi_yoy",) / ("",) / ("cn_pmi","cn_cpi_yoy") + macro_store=None
# 2) official + macro_series=("cn_cpi_yoy",)/("",) + macro_store=None 或有效 macro_store
# 3) flash + sep_cfets=False (strict=False/True)
# 4) flash + 含 NaN 的损坏 macro_store + macro_series=("cn_cpi_yoy",)
# 5) official + macro_series=() + macro_store=None
PY
```

真实输出：

```text
=== PROBE 1: MF-1 flash + macro_series + macro_store=None ===
flash[single_valid]: status=ready ready=True blockers=() advisories=() macro_sec=skipped macro_sum=None datasets=['fx.price_month_end', 'ref.trading_calendar']
flash[empty_str]: status=ready ready=True blockers=() advisories=() macro_sec=skipped macro_sum=None datasets=['fx.price_month_end', 'ref.trading_calendar']
flash[multi_valid]: status=ready ready=True blockers=() advisories=() macro_sec=skipped macro_sum=None datasets=['fx.price_month_end', 'ref.trading_calendar']
=== PROBE 2: official macro_series validation NOT relaxed ===
official[nonempty_store_none]: ViewError(SPEC_INVALID, macro_series 非空时必须提供 macro_store)
official[empty_str_with_store]: ViewError(SPEC_INVALID, macro_series 含非法序列 '')
official[empty_str_store_none]: ViewError(SPEC_INVALID, macro_series 含非法序列 '')
=== PROBE 3: flash FX blocker still Fail-Closed ===
flash[fx_bad,strict=False]: status=blocked ready=False summary=None blockers=[('fx', 'cfets.rmb_index', 'BASE_OBSERVATION_MISSING')] advisories=()
flash[fx_bad,strict=True]: ViewError(SNAPSHOT_BLOCKED)
=== 附加回归探针 ===
flash[broken_macro_store+series]: status=ready blockers=() advisories=() macro_sec=skipped datasets=['fx.price_month_end', 'ref.trading_calendar']
official[empty_macro_series+store_none]: status=ready blockers=() advisories=() macro_sec=ok
```

核验结论：
- `flash` 三种 `macro_series` 组合（及同时传损坏 `macro_store`）均 `ready`、`macro` 节为 `skipped`、`summary["macro"] is None`、`input_batches` 仅含 `fx.price_month_end` 与 `ref.trading_calendar`；
- `official` 下 `macro_series` 非空而 `macro_store=None` 仍抛 `ViewError("SPEC_INVALID")`，空串 `""` 仍抛 `SPEC_INVALID`，`macro_series=()` + `macro_store=None` 仍正常 `ready`，未因修复 `flash` 而放宽 `official`；
- `flash` 遇到 FX 阻断（缺 9 月 CFETS）在 `strict=False/True` 下均严格 Fail-Closed，未引入回归。

---

## 3. 建议项落实核查与 5h(3) 探针实证

- **结论**：**主路径已落实（闭环上轮 5h(3) 场景）；保留 1 项非阻塞残余纵深缝隙（见 S-1）**。

复现命令与真实输出：

```text
=== PROBE 4: 5h(3) yield ok + NaN/Inf ===
5h3[both_ok_nonfinite]: status=blocked ready=False summary=None sec_status=blocked blockers=[('yield_spread', 'cn_us_10y', 'OBSERVATION_INVALID')] advisories=[] vals=(None, None, None) json_bytes=12239 json_ok=True

=== PROBE 5: edge case spread_status=ok+NaN while change_status=blocked(BASE_OBSERVATION_MISSING advisory) ===
5h3_edge[spread_ok_nan+change_advisory]: status=ready ready=True sec_status=advisory blockers=[] advisories=[('yield_spread', 'cn_us_10y', 'BASE_OBSERVATION_MISSING')] summary_yield={'common_observation_date': '2026-10-30', 'base_common_observation_date': '2026-09-30', 'cn_yield_pct': 2.45, 'us_yield_pct': 2.3, 'spread_pct': None, 'spread_bp': None, 'base_spread_bp': None, 'spread_change_bp': None, 'unit': 'bp', 'input_unit': 'pct', 'spread_formula': 'cn_10y - us_10y', 'spread_source': 'computed:macro.observation', 'change_source': None, 'status': 'advisory'}
```

分析：
1. 上轮 5h(3) 探针（伪造 `monthly_spread`/`compute_spread_change` 返回 `ok` + `NaN`/`Inf`）现已按要求输出 `blocked`、`ready_for_render=False`、`summary=None`、`OBSERVATION_INVALID` 仅进 `blockers` 且不进 `advisories`、载荷三数值均为 `None`、且 `payload_bytes`（12239 字节）可正常 JSON 反序列化。
2. 额外探针（Probe 5）揭示的残余纵深缝隙：当伪造 `monthly_spread` 返回 `spread_status="ok"` + `NaN` 且 `compute_spread_change` 返回 `change_status="blocked"` + `BASE_OBSERVATION_MISSING`（`official` 下的 `advisory` 码）时，因 `report_snapshot.py:588–590` 同时要求 `spread_status == "ok" and change_status == "ok"`，导致未追加 `OBSERVATION_INVALID`，快照仍落为 `ready` 且 `spread_pct/spread_bp` 被静默置 `None`。
3. **非阻塞定级依据**：逐行核对 `src/domains/rmb_fx/yield_spread.py` L415–424，真实 `YieldSpreadStore._select_side()` 对非有限值强制返回 `blocker_code="OBSERVATION_INVALID"`（`spread_status="blocked"`），真实存储路径不会在 `spread_status="ok"` 时产出 `NaN`/`Inf`（即使基期同时缺失，真实路径也由 `spread_res` 直接产出 `OBSERVATION_INVALID` 进 `blockers`）。因此 Probe 5 仅存在于“上游被篡改/破坏契约且恰逢另一侧为 advisory”的纵深边界，不违反 AC-6，记为非阻塞建议项 `S-1`。

---

## 4. AC-1 ~ AC-11 复核结论（相对上轮的变化）

严格沿用 `plan.md` 原始编号，仅记录相对上轮的变化（无变化项注明“较上轮无变化，维持 PASS”）：

| 编号 | 复核结论 | 相对上轮的变化 |
|---|---|---|
| AC-1 | PASS | 修复提交 `180d39c` 仅改 2 个允许文件，未放宽既有门禁；`advisories`/`blockers` 互斥边界保持完整。 |
| AC-2 | PASS | 负向对照随 2 条新增回归用例由 `14 failed` 增至 **`16 failed`**、退出码 `1`，已独立重跑复核。 |
| AC-3 | PASS | **由上轮 REVISE/待修（MF-1）转为 PASS**：`flash` 传入非空/非法 `macro_series` 且 `macro_store=None`（及损坏 `macro_store`）均 `ready` 且仅录 FX 批次，FX 阻断仍 Fail-Closed。 |
| AC-4 | PASS | 较上轮无变化，维持 PASS。 |
| AC-5 | PASS | 较上轮无变化，维持 PASS（`advisories` 路径与 D3 槽位未被 `180d39c` 破坏）。 |
| AC-6 | PASS | 证据加强：双 `ok` 含非有限浮点旁路已收口为 `blocked` + `OBSERVATION_INVALID`；宏观非有限用例扩展至 `nan / inf / -inf` 三值。 |
| AC-7 | PASS | 较上轮无变化，维持 PASS。 |
| AC-8 | PASS | 较上轮无变化，维持 PASS。 |
| AC-9 | PASS | 较上轮无变化，维持 PASS。 |
| AC-10 | PASS | 本地四组实跑计数更新为 **`34 / 30 / 248 / 273 passed`**（较 plan 基线 +2 为本轮 2 条评审回归）；云端 PR #12 head `df098676` 的 `CI / test`（`run 49227717300`）10/10 步骤 `success`（日志正文 403 未验证，见第 5 节）。 |
| AC-11 | PASS | `report.md` 补记第 11 节，保留 AC-1~AC-11 原编号；`180d39c`/`df098676` 提交身份均为 `hermes <hermes@local>`；脱敏扫描通过（仅测试断言黑名单字面量，无真实敏感路径/私网 IP/个人邮箱/凭据）。 |

---

## 5. 三组测试、负向对照与 CI 核验结果

### 5.1 本地实跑（`HEAD = df0986761d3cb82886a04f271857d92676c37fb4`）

| 组别 | 可复现命令 | 真实输出 | 退出码 |
|---|---|---|---|
| 定向 ①a | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py` | `34 passed in 37.55s` | `0` |
| 定向 ①b | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py` | `30 passed in 400.56s (0:06:40)` | `0` |
| 域全量 ② | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py` | `248 passed in 491.34s (0:08:11)` | `0` |
| 仓库全量 ③ | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/` | `273 passed in 486.07s (0:08:06)` | `0` |

### 5.2 独立负向对照（回退 `report_snapshot.py` 与 `fx_monthly.py` 至 `11505ea`）

复现命令（在临时导出副本中执行，不修改当前工作区）：

```text
$ TMPDIR=$(mktemp -d) && git archive HEAD | tar -x -C "$TMPDIR" \
  && git show 11505ea772a140401a9ba65b497df1443cf74ea9:src/domains/rmb_fx/report_snapshot.py > "$TMPDIR/src/domains/rmb_fx/report_snapshot.py" \
  && git show 11505ea772a140401a9ba65b497df1443cf74ea9:src/domains/rmb_fx/fx_monthly.py > "$TMPDIR/src/domains/rmb_fx/fx_monthly.py" \
  && (cd "$TMPDIR" && PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_report_snapshot.py -k test_d2_); echo "NEGCTL_EXIT=$?"
```

真实输出摘要：

```text
FFFFFFFFFFFFFFFF                                                         [100%]
...
16 failed, 48 deselected in 94.77s (0:01:34)
NEGCTL_EXIT=1
```

### 5.3 GitHub 公共 API 核对 PR #12 与双绿对账表

复现命令与真实输出：

```text
$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/pulls/12"
-> pr: 12 state: open head_sha: df0986761d3cb82886a04f271857d92676c37fb4 base: main

$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs?head_sha=df0986761d3cb82886a04f271857d92676c37fb4"
-> runs: [(49227717300, 'CI', 'pull_request', 'completed', 'success', 'df098676')]

$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49227717300/jobs"
-> jobs: [(151443980411, 'test', 'completed', 'success', [('Set up job', 'success'), ('Checkout', 'success'), ('Set up Python', 'success'), ('Install dependencies', 'success'), ('Show resolved versions', 'success'), ('Run rmb_fx tests', 'success'), ('Run full test suite', 'success'), ('Post Set up Python', 'success'), ('Post Checkout', 'success'), ('Complete job', 'success')])]

$ curl -sS -o /dev/null -w "logs_http_status=%{http_code}\n" -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49227717300/logs"
-> logs_http_status=403
```

双绿证据对照表（按 `.ai/policies/ci-gate.md` §3.2）：

| 字段 | 本地复审侧 | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `df0986761d3cb82886a04f271857d92676c37fb4`（代码等价 `180d39c575b150588619ece807265bc2c2683b0f`） | `df0986761d3cb82886a04f271857d92676c37fb4` |
| 运行标识 | 四组 `pytest -q -p no:cacheprovider`，均退出码 `0` | `run 49227717300`，`event=pull_request` |
| 环境 | 本地工作区（无生产数据挂载，`PYTHONDONTWRITEBYTECODE=1`） | GitHub Actions runner（具体镜像/Python 版本因日志 403 未验证） |
| 依赖版本 | `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` | **未验证**（公共 API 下载日志返回 HTTP 403） |
| 各测试集计数 | `fx_monthly` 34、`report_snapshot` 30、`test_rmb_fx_*.py` 248、`tests/` 273（均 0 failed / 0 skipped / 0 errors） | **未验证**（公共 API 下载日志返回 HTTP 403；`Run rmb_fx tests` 与 `Run full test suite` 步骤状态均为 `success`） |
| job 结论 | — | `test` (`151443980411`) `success (10/10)` |

对账结论：
1. **SHA 一致性**：`MATCH`（`local_sha == ci_head_sha == pr_head_sha == df0986761d3cb82886a04f271857d92676c37fb4`，且 `180d39c..df098676` 仅含 `report.md`）
2. **依赖版本一致性**：`未验证（云端日志 HTTP 403）`
3. **计数一致性**：`未验证（云端日志 HTTP 403；云端 Run rmb_fx tests / Run full test suite 两步均 success）`

---

## 6. 新增回归用例独立评价

为验证新增两条回归用例确实能捕获目标缺陷，评审方在临时副本中将 `src/domains/rmb_fx/report_snapshot.py` 回退至修复前提交 `6a0ad436b424c7a3397922ccf7181dca309a42cf` 后单独运行两条用例：

```text
$ TMPDIR=$(mktemp -d) && git archive HEAD | tar -x -C "$TMPDIR" \
  && git show 6a0ad436b424c7a3397922ccf7181dca309a42cf:src/domains/rmb_fx/report_snapshot.py > "$TMPDIR/src/domains/rmb_fx/report_snapshot.py" \
  && (cd "$TMPDIR" && PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py -k "test_d2_flash_ignores_macro_series_and_macro_store or test_d2_official_blocks_when_yield_ok_payload_contains_non_finite"); echo "PRE_FIX_6a0ad43_EXIT=$?"
->
FF                                                                       [100%]
FAILED tests/test_rmb_fx_report_snapshot.py::test_d2_flash_ignores_macro_series_and_macro_store
  (ViewError: SPEC_INVALID: macro_series 非空时必须提供 macro_store)
FAILED tests/test_rmb_fx_report_snapshot.py::test_d2_official_blocks_when_yield_ok_payload_contains_non_finite
  (AssertionError: assert 'ready' == 'blocked')
2 failed, 28 deselected in 16.39s
PRE_FIX_6a0ad43_EXIT=1
```

逐条评价：
1. **`test_d2_flash_ignores_macro_series_and_macro_store`**：
   - **捕获能力**：强。在 `6a0ad43` 上精准命中 MF-1（`SPEC_INVALID`），断言覆盖 `snapshot_status`、`blockers`/`advisories`、`macro.status=="skipped"`、`_inputs_datasets` 仅含 FX 两数据集与 `summary["macro"] is None`。
   - **潜在缝隙**：未在同用例内附带 `official` 反向断言（`macro_series` 非空且 `macro_store=None` 必须仍抛 `SPEC_INVALID`）与 `flash` 传损坏 `macro_store` 的场景。虽已由既有 `RS` 用例与本轮探针覆盖，建议后续补一行反向守卫断言防退化。
2. **`test_d2_official_blocks_when_yield_ok_payload_contains_non_finite`**：
   - **捕获能力**：对主路径强。在 `6a0ad43` 上精准命中 `assert 'ready' == 'blocked'`，且断言了 `OBSERVATION_INVALID` 只进 `blockers`、三数值清洗为 `None` 与 `payload_bytes` 可序列化。
   - **存在“测试通过但残余缝隙仍在”的边界**：用例同时将 `monthly_spread` 与 `compute_spread_change` 都桩成 `"ok"`，未测试“一侧 `ok` 含非有限浮点 + 另一侧 `blocked` 为 `advisory` 码（如 `BASE_OBSERVATION_MISSING`）”的组合，因此未能暴露 Probe 5 的单侧 `advisory` 绕过缝隙。
3. **宏观非有限三值扩展（`test_d2_official_yield_withdrawn_suppressed_base_missing_advisory_and_invalid_blocks`）**：将单 `nan` 扩展为 `nan / inf / -inf` 并显式断言 `items["cn_cpi_yoy"]["value"] is None`，无明显缝隙。

---

## 7. 问题清单

### 必须修复项（Must-Fix）
- **无**（上轮 `MF-1` 已关闭）。

### 非阻塞建议项（Suggestions，可纳入 D3 或后续维护顺手收口）
- **S-1（纵深防御残余缝隙）**：`src/domains/rmb_fx/report_snapshot.py` L588–596 仅在 `spread_status == "ok" and change_status == "ok"` 同时满足时对 `non_finite_fields` 追加 `OBSERVATION_INVALID`。建议改为在 `candidates` 分类完成后判断：`if non_finite_fields and not any(b["code"] == "OBSERVATION_INVALID" for b in blockers):`（或按 `spread_res`/`change_res` 各自是否 `status == "ok"` 独立触发），并补一条「当期 `ok + NaN` + 基期 `BASE_OBSERVATION_MISSING`」回归断言。
- **S-2（死代码清理）**：`src/domains/rmb_fx/report_snapshot.py` L920–921 的 `if not need_macro: macro_list = ()` 在 `_validate_specs(..., validate_macro=need_macro)` 已清空 `macro_series` 后冗余，可顺手移除。

---

Decision: PASS
