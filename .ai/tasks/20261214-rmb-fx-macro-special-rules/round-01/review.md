# Round-01 评审意见：宏观特例规则（`E` 频两段选版 / 1–2 月合并期 / 同比百分点与上期参考 / `macro.series` 契约）+ D2 复审 S-1/S-2 收口（Task D3）

- **任务 ID**：`20261214-rmb-fx-macro-special-rules`
- **轮次**：`round-01`
- **评审方**：`agy`（实现方：`Hermes`）
- **仓库 / 分支 / PR**：`virgilshwork/rmb-fx` / `feat/rmb-fx-macro-special-rules` / PR #13（目标 `main`）
- **基准 `base_sha`**：`22318ffaeea14267fcdf1331fbb09bed655e0317`（`22318ff`）
- **输入计划 `plan_sha`**：`1c2ebbf115c0ebeda1c5256dcb6c3c1c24b961bb`（`1c2ebbf`，782 行，AC-1~AC-11）
- **被评审实现 `impl_sha`**：`f7f6715e4c1fc7bb452933ed800e25bc2a1c561c`（`f7f6715`）
- **PR 最新 `pr_head_sha`**：`2befafa0b2f01a9c7ced940ab89f0f89e50868ec`（`2befafa0`；含报告提交 `89eb53cd` 与云端 CI 回填 `2befafa0`）
- **评审本地 `local_sha`**：`2befafa0b2f01a9c7ced940ab89f0f89e50868ec`（工作区干净；`f7f6715..2befafa0` 仅改 `report.md`，代码与测试与 `f7f6715` 逐字节一致）
- **评审时间**：`2026-12-14T09:02:00Z`
- **评审本地环境**：`Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. 范围与 Git 核对（独立复现）

复现命令与真实输出：

```text
$ git rev-parse HEAD
2befafa0b2f01a9c7ced940ab89f0f89e50868ec

$ git show --stat f7f6715e4c1fc7bb452933ed800e25bc2a1c561c
 src/domains/rmb_fx/gates.py           |  21 ++
 src/domains/rmb_fx/monthly.py         | 513 ++++++++++++++++++++++++++++++++++
 src/domains/rmb_fx/parquet_batch.py   |  49 ++++
 src/domains/rmb_fx/publish.py         |   2 +
 src/domains/rmb_fx/report_snapshot.py |  55 ++--
 tests/test_rmb_fx_monthly.py          | 504 +++++++++++++++++++++++++++++++++
 tests/test_rmb_fx_parquet.py          | 182 ++++++++++++
 tests/test_rmb_fx_report_snapshot.py  | 171 +++++++++++-
 8 files changed, 1472 insertions(+), 25 deletions(-)

$ git diff 22318ff..HEAD --name-only
.ai/tasks/20261214-rmb-fx-macro-special-rules/request.md
.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/plan.md
.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/report.md
src/domains/rmb_fx/gates.py
src/domains/rmb_fx/monthly.py
src/domains/rmb_fx/parquet_batch.py
src/domains/rmb_fx/publish.py
src/domains/rmb_fx/report_snapshot.py
tests/test_rmb_fx_monthly.py
tests/test_rmb_fx_parquet.py
tests/test_rmb_fx_report_snapshot.py

$ git diff f7f6715e4c1fc7bb452933ed800e25bc2a1c561c..HEAD --name-only
.ai/tasks/20261214-rmb-fx-macro-special-rules/round-01/report.md
```

核验结论：
- 仅改动 `plan.md` 允许的 8 个源码/测试文件 + `.ai/tasks/20261214-rmb-fx-macro-special-rules/` 下的 3 个文档。
- `contracts.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`view.py`、`__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` 全部零改动。
- `git diff 22318ff..HEAD -- src/domains/rmb_fx/monthly.py | grep '^-'` 仅输出文件头 `--- a/src/domains/rmb_fx/monthly.py`，证实既有 `MonthlyValue` 与 `MonthlyReport.get()` 一行未删改。
- `git diff 22318ff..HEAD -- tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py | grep '^-'` 仅输出文件头，零删改既有测试；`tests/test_rmb_fx_report_snapshot.py` 仅对 `test_d2_official_ready_when_macro_pending_withdrawn_or_suppressed_with_d3_slots_none`（原 L1211–L1213）按 D3-1 将 2 行占位 `None` 断言替换为四态精确断言（含 7 键 `prior_reference` 校验），原函数名与 `value is None` / `49.5 not in [...]` 断言完整保留，零放宽。

---

## 2. AC-1 ~ AC-11 逐项核验结论

严格沿用 `plan.md` 第 9 节原始编号（不合并、不重排）：

| 编号 | 验收项 | 结论 | 独立核验依据 |
|---|---|---|---|
| **AC-1** | 路径范围、契约隔离与既有覆盖保真 | **PASS** | `git diff 22318ff..HEAD --name-only` 仅含允许的 8 个文件 + `.ai` 文档；禁止文件零改动；探针 5g 实证 `MonthlyValue.to_json()` 仍 8 键、`MonthlyReport.get()` 签名未变、`snapshot.json` 顶层 16 键（`flash`/`official`）与 15 键（`correction_notice`）、`pointer.json` 14 键；探针 5e 实证 `ViewStore.load()` 拒载 `macro.series` 抛 `VIEW_SCOPE_UNSUPPORTED`；既有测试仅 D3-1 1 处升级为更严断言。 |
| **AC-2** | 负向对照有效 | **PASS** | 复制仓库至 `/tmp/negctl13`，回退 5 个 `src/` 文件至 `22318ff` 后执行 `pytest -q -p no:cacheprovider tests/ -k test_d3_`，实测 **`19 failed, 273 deselected in 20.18s`**、**`NEGCTL_EXIT=1`**（`0 passed / 0 skipped / 0 errors`）。 |
| **AC-3** | `E` 频政策利率阶梯两段式选版 | **PASS** | 逐行审查 `monthly.py` L364–L445 + 探针 5a 实证：3 个生效日含未来日 `11-01` 时取 `10-15`（含微秒边界 `23:59:59.999999+08:00` 并排除次日 `00:00:00`）；同日 `reported→withdrawn` 整点剔除并回退至 `09-10`（仅撤回节点返回 `STATE_MISSING`，绝不复活旧值）；最新日 `suppressed` 保留 `STATE_SUPPRESSED` 不回退；整月 `[10-01,10-31]` 与合并期 `[01-01,02-28]` 行被 `period_start = period_end` 彻底排除；同刻跨时区（`+08:00` vs `UTC`）不同载荷抛 `AVAILABLE_AT_AMBIGUOUS`、相同载荷放行；`StepRateValue.to_json()` 9 键。 |
| **AC-4** | 1–2 月合并期隔离与显式读取 | **PASS** | 逐行审查 `monthly.py` L450–L535 + 探针 5b 实证：平年 `[2026-01-01, 2026-02-28]` 与闰年 `[2024-01-01, 2024-02-29]` 精确匹配，携带 `period_label="1–2 月"`、`is_combined_period=True`、`to_json()` 12 键；非 2 月（1 月、3 月及 `datetime` 对象）报 `INVALID_COMBINED_MONTH`；仅存在合并期行时 `MonthlyReport.get(sid, Feb)` 平/闰年均返 `STATE_MISSING`（绝不误读）；合并期与 2 月单月行并存时互不串读（`4.4` vs `6.1`）。 |
| **AC-5** | 同比百分点变动 `compute_pp_change` | **PASS** | 逐行审查 `monthly.py` L540–L621 + 探针 5c 实证：`1.5→2.3` 得 `+0.8`、`unit="pp"`、`to_json()` 16 键；缺省 `as_of=None` 两期统一用当月 `cutoff`，9 月初值 `1.5`/修订 `1.7`/晚修订 `2.0` 中精确取修订 `1.7`；平盘 `2.0→2.0` 与 `0.0→-0.0` 均得 `+0.0` 且 JSON 不含 `-0.0`；基期缺/当期缺/撤回/屏蔽/NaN 依次给出精确阻断码且 `strict=True` 抛对应 `MonthlyError`；`base_month >= month` 抛 `BASE_MONTH_INVALID`、无时区抛 `AS_OF_NAIVE`。 |
| **AC-6** | `get_with_prior_reference` 与 `report_snapshot` 槽位激活 | **PASS** | 逐行审查 `monthly.py` L626–L681、`report_snapshot.py` L628–L655/L768–L774 + 探针 5d/5f 实证：`display_status` 5 态（`reported`/`pending_release`/`withdrawn`/`suppressed`/`invalid`）全覆盖；`max_lookback_months=0` 不回看、`=2` 跨年回看至 `2025-11-01`、`-1`/`True`/`1.5` 抛 `LOOKBACK_INVALID`；回看遇上期歧义即使 `k=2` 有效也立即抛 `AVAILABLE_AT_AMBIGUOUS`；上期 `NaN` 抛 `OBSERVATION_INVALID`；撤回/屏蔽恒 `prior_reference is None`；`official` 下 5 序列精确激活且 `ready`（4 条 advisories），`flash` 仍 `skipped` 且 `summary["macro"] is None`；跨 `generated_at` 逐字节确定。 |
| **AC-7** | `macro.series` 元数据批次契约与行级门禁 | **PASS** | 逐行审查 `gates.py` L345–L357、`publish.py` L54、`parquet_batch.py` L133–L148/L777–L801 + 探针 5e 实证：`SCHEMAS["macro.series"]["v1"]` 12 列全 `VARCHAR` 与 `MacroSeries` 字段集及顺序完全一致；不在 `REQUIRES_RELEASE`、已登记 `ROW_GATES`；无 `release_batches` 发布后经 `read_manifest`/`load_batch`（`releases == {}`）/`read_rows`/`read_macro_series` 往返全等（含 `tenor`/`source_series_code` 为 `None` 行）；空白字段/裸串枚举/重复主键被拒；对 `macro.observation` 调用 `read_macro_series` 抛 `OBJECT_MISMATCH`；`ViewStore` 拒载抛 `VIEW_SCOPE_UNSUPPORTED`。 |
| **AC-8** | D2 复审 S-1 回归与 S-2 死代码清理 | **PASS** | 探针 5f 与代码审查证实：S-1 两方向（`spread ok+NaN` + `change blocked(BASE_OBSERVATION_MISSING)`；`spread blocked(OBSERVATION_MISSING)` + `change ok+Inf`）及双 `ok` 非有限均使快照 `blocked`、`OBSERVATION_INVALID` 精确出现 1 次且不进 `advisories`、非有限字段清洗为 `None`；S-2 原 `if not need_macro: macro_list = ()` 死代码已从 `build_report_snapshot` 删除。详见第 5 节。 |
| **AC-9** | 离线三组测试与四组计数精确达标 | **PASS** | 评审方在本地实跑全部 6 条 pytest 命令，全部退出码 `0`、`0 failed / 0 skipped / 0 errors`，实测计数精确为 `34 / 24 / 13 / 34 / 267 / 292`，与 `plan.md` 第 6 节完全一致。详见第 4.1 节。 |
| **AC-10** | 双绿评审门槛与合并策略 | **PASS** | 本地全部实跑通过；GitHub 公共 API 核对 PR #13 最新 head `2befafa0b2f01a9c7ced940ab89f0f89e50868ec` 触发 `run 49242333274`（`event=pull_request`），`status=completed`、`conclusion=success`、`test` job `10/10` 步骤 `success`（无令牌访问 Actions 日志返回 HTTP 403，日志正文实测版本与计数如实记为"未验证"）。合并策略待负责人保留 merge commit 执行。详见第 3 节。 |
| **AC-11** | 执行报告与脱敏规范 | **PASS** | `report.md` 第 9 节严格沿用 `AC-1`~`AC-11` 原始编号；正则扫描 `report.md` 与 `git diff 22318ff..HEAD` 的私网 IP、私有绝对路径、个人邮箱、凭据令牌结果全部为空；分支 5 个提交作者均为规范本地标识（`hermes` / `agy`）。 |

---

## 3. 双绿对账证据表（按 `.ai/policies/ci-gate.md` §3.2）

GitHub 公共 API 复现命令与真实输出：

```text
$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/pulls/13"
-> PR: 13 state: open draft: False head: 2befafa0b2f01a9c7ced940ab89f0f89e50868ec base: 22318ffaeea14267fcdf1331fbb09bed655e0317

$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs?head_sha=2befafa0b2f01a9c7ced940ab89f0f89e50868ec"
-> total_count: 1
-> 49242333274 CI pull_request completed success 2befafa0b2f01a9c7ced940ab89f0f89e50868ec https://github.com/virgilshwork/rmb-fx/actions/runs/49242333274

$ curl -sS -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49242333274/jobs"
-> 151491636877 test completed success steps: 10
   [('Set up job', 'success'), ('Checkout', 'success'), ('Set up Python', 'success'),
    ('Install dependencies', 'success'), ('Show resolved versions', 'success'),
    ('Run rmb_fx tests', 'success'), ('Run full test suite', 'success'),
    ('Post Set up Python', 'success'), ('Post Checkout', 'success'), ('Complete job', 'success')]

$ curl -sS -o /dev/null -w "logs_http_status=%{http_code}\n" -H "Accept: application/vnd.github+json" "https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49242333274/logs"
-> logs_http_status=403
```

必填证据表：

| 字段 | 本地隔离侧（评审方实测） | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `2befafa0b2f01a9c7ced940ab89f0f89e50868ec`（`f7f6715..2befafa0` 仅含 `report.md`，代码等价 `f7f6715e4c1fc7bb452933ed800e25bc2a1c561c`） | `2befafa0b2f01a9c7ced940ab89f0f89e50868ec` |
| 运行标识 | 6 条 `pytest -q -p no:cacheprovider`，全部退出码 `0` | `run 49242333274`，`event=pull_request` |
| 环境 | 评审隔离工作区（无生产数据挂载，`PYTHONDONTWRITEBYTECODE=1`） | GitHub Actions runner（具体镜像/Python 版本因无令牌拉日志 HTTP 403 未验证） |
| 依赖版本 | `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` | **未验证**（公共 API 下载日志返回 HTTP 403） |
| 各测试集计数 | `fx_monthly` 34 / `monthly` 24 / `parquet` 13 / `report_snapshot` 34 / `test_rmb_fx_*.py` 267 / `tests/` 292（均 `0 failed / 0 skipped / 0 errors`） | **未验证**（公共 API 下载日志返回 HTTP 403；`Run rmb_fx tests` 与 `Run full test suite` 步骤结论均为 `success`） |
| job 结论 | — | `test`（`151491636877`）`success (10/10)` |

三项对账结论：
1. **SHA 一致性**：**`MATCH`**（`local_sha == ci_head_sha == pr_head_sha == 2befafa0b2f01a9c7ced940ab89f0f89e50868ec`，且 `f7f6715..2befafa0` 仅改 `report.md`）。
2. **依赖版本一致性**：**`未验证`**（无令牌访问 Actions 日志返回 HTTP 403，无法独立读取 `Show resolved versions` 日志正文；非 `MISMATCH`）。
3. **计数一致性**：**`未验证`**（无令牌访问 Actions 日志返回 HTTP 403，无法独立读取日志测试计数；非 `MISMATCH`，且云端 `Run rmb_fx tests` 与 `Run full test suite` 两步均为 `success`）。

---

## 4. 实跑测试、独立负向对照与自写探针摘要

### 4.1 本地实跑（`HEAD = 2befafa0b2f01a9c7ced940ab89f0f89e50868ec`）

环境版本复现命令与输出：

```text
$ python3 -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"
python 3.12.16 duckdb 1.5.5 pytest 8.4.2
```

测试执行结果：

| 组别 | 可复现命令 | 真实输出 | 退出码 |
|---|---|---|---|
| 定向 ①a | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py` | `34 passed in 30.04s` | `0` |
| 定向 ①b | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_monthly.py` | `24 passed in 23.66s` | `0` |
| 定向 ①c | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_parquet.py` | `13 passed in 1.94s` | `0` |
| 定向 ①d | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py` | `34 passed in 179.29s (0:02:59)` | `0` |
| 域全量 ② | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py` | `267 passed in 287.26s (0:04:47)` | `0` |
| 仓库全量 ③ | `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/` | `292 passed in 287.94s (0:04:47)` | `0` |

### 4.2 独立负向对照（`/tmp/negctl13`，未修改主工作区）

复现命令与真实输出摘要：

```text
$ rm -rf /tmp/negctl13 && cp -a . /tmp/negctl13 && cd /tmp/negctl13 \
  && git checkout 22318ff -- src/domains/rmb_fx/monthly.py src/domains/rmb_fx/gates.py \
       src/domains/rmb_fx/publish.py src/domains/rmb_fx/parquet_batch.py src/domains/rmb_fx/report_snapshot.py \
  && PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/ -k test_d3_; echo "NEGCTL_EXIT=$?"
->
FFFFFFFFFFFFFFFFFFF                                                      [100%]
...
19 failed, 273 deselected in 20.18s
NEGCTL_EXIT=1
```

全部 19 条 `test_d3_*` 在实现前精准失败（无 collection error，无跳过），证明新增测试具备有效缺陷捕获能力。

### 4.3 自写独立探针输出摘要（自造合成夹具，覆盖 5a–5g）

通过独立 Python 探针脚本（`PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY' ... PY`）在临时目录构造全新批次与存储并逐项断言，真实输出如下：

```text
PROBE 5a PASS: latest=1.48@2026-10-15(r4), wd_fb=1.75@2026-09-10, wd_only=missing, sup=suppressed@2026-10-20, non_step=missing, tz_amb=RAISED, tz_same=1.5
PROBE 5b PASS: common=6.1(2026-02-28), leap=7.3(2024-02-29), non_feb=INVALID_COMBINED_MONTH, feb_get_isolated=(missing,missing), coexist=(single=4.4,comb=6.1)
PROBE 5c PASS: 1.5->2.3=+0.8pp, same_cutoff_base=1.7(r_rev), flat=0.0(no -0.0), blockers={'s_bmiss': 'BASE_OBSERVATION_MISSING', 's_cmiss': 'OBSERVATION_MISSING', 's_wdr': 'OBSERVATION_WITHDRAWN', 's_sup': 'OBSERVATION_SUPPRESSED', 's_nan': 'OBSERVATION_INVALID'}
PROBE 5d PASS: 5-states=['reported', 'pending_release', 'withdrawn', 'suppressed', 'invalid'], lb0=None, lb2_cross_year=2025-11-01, amb=RAISED, nan=RAISED
PROBE 5e PASS: cols=12 exact, not_in_REQUIRES_RELEASE, in_ROW_GATES, roundtrip=EQUAL, gates=OK, obj_mismatch=OK, ViewStore=VIEW_SCOPE_UNSUPPORTED
PROBE 5f PASS: 5-series=OK, flash_skipped=OK, s1_dirA=blocked(inv=1), s1_dirB=blocked(inv=1), s1_both=blocked(inv=1), s2_removed=True, deterministic_sha=76b7b5d97c72
PROBE 5g PASS: top_keys=(off=16, fl=16, cn=15, ptr=14), mv_keys=8, get_sig=(self, series_id: 'str', month: 'date', *, as_of: 'datetime | None' = None) -> 'MonthlyValue'
```

脱敏自检复现输出：

```text
private_ip: report=[], diff_count=0
home_or_users_path: report=[], diff_count=0
email: report=[], diff_count=0
token: report=[], diff_count=0
```

---

## 5. 上一轮（D2 复审）S-1 / S-2 关闭结论

- **S-1（`_collect_yield` 单侧 `ok + 非有限浮点` 与 `advisory` 混杂时的纵深绕过）**：**`CLOSED`**
  - 源码核对（`src/domains/rmb_fx/report_snapshot.py`）：已拆分为 `spread_non_finite` 与 `change_non_finite` 独立收集并清洗为 `None`；将非有限阻断判定后置至 `candidates` 分类循环之后，按 `spread_res.get("spread_status") == "ok"` 与 `change_res.get("change_status") == "ok"` 独立汇总 `ok_non_finite`，并与 `blockers` 中已有 `OBSERVATION_INVALID` 去重。
  - 探针 5f 实证：方向 A（当期 `ok+NaN` + 基期 `BASE_OBSERVATION_MISSING`）、方向 B（当期 `OBSERVATION_MISSING` + 基期 `ok+Inf`）与双 `ok` 非有限三组均输出 `snapshot_status == "blocked"`、`OBSERVATION_INVALID` 在 `blockers` 中精确出现 1 次且不进入 `advisories`，非有限字段已清洗为 `None`。
- **S-2（`build_report_snapshot` 中冗余 `if not need_macro: macro_list = ()` 死代码）**：**`CLOSED`**
  - 源码与 `inspect.getsource(rsmod.build_report_snapshot)` 实证已彻底删除，且 `flash` 传入 `macro_series` 时仍经 `_validate_specs(..., validate_macro=need_macro)` 正常返回 `skipped` 与 `summary["macro"] is None`。

---

## 6. 问题清单

### 必须修复项（Must-Fix）
- **无**

### 建议改进项（Suggestions）
- **无**

---

Decision: PASS
