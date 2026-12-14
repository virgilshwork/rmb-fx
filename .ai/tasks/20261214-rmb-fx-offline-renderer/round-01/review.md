# Round-01 评审意见：结构化人工政策事件清单、离线月报渲染器与 2026-10 Phase 1a 端到端验收（Task D4）

- **任务 ID**：`20261214-rmb-fx-offline-renderer`
- **轮次**：`round-01`（`max_rounds=1`）
- **评审方**：`agy`（实现方：`Hermes`）
- **仓库 / 分支 / PR**：`virgilshwork/rmb-fx` / `feat/rmb-fx-offline-renderer` / PR #14（目标 `main`）
- **基准 `base_sha`**：`d354475a3141725ecb41cee31d251c56148f7473`（`d354475`）
- **输入计划 `plan_sha`**：`f92c2c99217e87dc808bf088d1881690f9ac2f1f`（`f92c2c9`，701 行，AC-1~AC-12，第 6.2 节 20 条具名用例）
- **被评审实现 `impl_sha`**：`42872cc0b4e4a449eafbe61e38ae6d5497545254`（`42872cc0`）
- **PR 最新 `pr_head_sha`**：`1766be8c350ab5694a8aa2e2e0ebfe14472b8e07`（`1766be8c`；含报告提交 `a5129d47` 与云端 CI 回填 `1766be8c`）
- **评审本地 `local_sha`**：`1766be8c350ab5694a8aa2e2e0ebfe14472b8e07`（工作区干净；`42872cc0..1766be8c` 仅改动 `report.md`，源码与测试与 `42872cc0` 逐字节一致）
- **评审时间**：`2026-12-14T15:12:00Z`
- **评审本地环境**：隔离容器内直跑（`/.dockerenv` 存在、无嵌套 `docker` 命令、无生产数据挂载，`PYTHONDONTWRITEBYTECODE=1`），实测 `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2`

---

## 1. 范围与 Git 核对（独立复现）

复现命令与真实输出：

```text
$ git rev-parse HEAD
1766be8c350ab5694a8aa2e2e0ebfe14472b8e07

$ git show --stat 42872cc0b4e4a449eafbe61e38ae6d5497545254
 src/domains/rmb_fx/policy_events.py   |  474 +++++++++++++++
 src/domains/rmb_fx/renderer.py        | 1049 +++++++++++++++++++++++++++++++++
 src/domains/rmb_fx/report_snapshot.py |   88 ++-
 tests/test_rmb_fx_policy_events.py    |  289 +++++++++
 tests/test_rmb_fx_renderer.py         |  638 ++++++++++++++++++++
 tests/test_rmb_fx_report_snapshot.py  |  145 +++++
 6 files changed, 2679 insertions(+), 4 deletions(-)

$ git diff d354475..HEAD --name-only
.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/plan.md
.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/report.md
.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/request.md
src/domains/rmb_fx/policy_events.py
src/domains/rmb_fx/renderer.py
src/domains/rmb_fx/report_snapshot.py
tests/test_rmb_fx_policy_events.py
tests/test_rmb_fx_renderer.py
tests/test_rmb_fx_report_snapshot.py

$ git diff 42872cc0..HEAD --name-only
.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/report.md
```

核验结论：
- 仅改动允许范围内的 3 个源码文件（`policy_events.py` / `renderer.py` / `report_snapshot.py`）、3 个测试文件及 `.ai/tasks/20261214-rmb-fx-offline-renderer/round-01/` 下 3 份文档。
- 10 个禁改业务模块（`contracts.py`、`gates.py`、`versioning.py`、`publish.py`、`parquet_batch.py`、`view.py`、`fx_monthly.py`、`safe_view.py`、`yield_spread.py`、`monthly.py`）以及 `__init__.py`、`requirements.txt`、`.github/workflows/ci.yml` 全部零改动（`git diff d354475..HEAD --name-only -- <forbidden>` 输出为空）。
- `tests/test_rmb_fx_report_snapshot.py` 在 `d354475..HEAD` 之间无任何 `-` 删除/修改行（仅追加 `hashlib` 导入与 4 条 `test_d4_*` 用例），既有 34 条用例零改动、零放宽断言。

---

## 2. AC-1 ~ AC-12 逐项核验结论

严格沿用 `plan.md` 第 9 节原始编号（不合并、不重排）：

| 编号 | 验收项 | 结论 | 独立核验依据 |
|---|---|---|---|
| **AC-1** | 路径范围与禁止触碰边界 | **PASS** | 第 1 节 `git diff d354475..HEAD --name-only` 仅含允许路径；10 个禁改模块 + `__init__.py` + `requirements.txt` + `.github/workflows/ci.yml` 全部零改动；`test_rmb_fx_report_snapshot.py` 既有 34 条零删除/修改行。 |
| **AC-2** | 负向对照有效且零 collection error | **PASS** | 独立复制至 `/tmp/negctl14`、`git checkout d354475 -- src` 并删除 `policy_events.py` 与 `renderer.py` 后跑三测试文件 `-k test_d4_`，实测 **`20 failed, 34 deselected in 4.41s`**、`NEGCTL_EXIT=1`（`0 passed / 0 skipped / 0 errors`）。详见第 4.2 节。 |
| **AC-3** | `policy_events.py` 契约、门禁、层隔离与原子落盘回放 | **PASS** | 逐行审查源码（474 行）+ 探针 5a & 5d-5 实证：只读 `PolicyEvent`（7 字段）/`PolicyEventsManifest`（5 字段、`layer is Layer.REPORT`）；3 经济体 × 7 事件类型受控枚举固化导出；同刻/乱序按 `(announced_date, economy, event_id)` 确定性排序、重复 `event_id` 抛 `POLICY_EVENT_DUPLICATE_ID`；`datetime`（含 JSON 含 `T` 串）均被拒；单字段任意改动均触发 `POLICY_EVENTS_HASH_MISMATCH`；原子落盘拒覆盖、`after_write` 异常彻底清理 `.staging-*`；回读拒 `.staging-*` 与目录/文件符号链接外逃；`PolicyEventsManifest` 与 `PolicyEvent` 传入 `publish_batch` 及 `publish_parquet_batch`（原对象或伪装 `macro.observation`）全部被 `PublishError` 拒收。 |
| **AC-4** | `report_snapshot.py` 可选绑定与零回归 | **PASS** | 探针 5b 实证：以同一合成夹具对照 `d354475` 源码执行 `policy_events=None`，`flash` 与 `official` 的 `payload_bytes` 与 `manifest_sha256` 逐字节完全一致；`official` 绑定后顶层仍 16 键、`sections` 5 键、`pointer.json` 14 键、`summary` 4 键；跨月/非 Manifest/伪造哈希分别在 build/load 精准触发 `POLICY_EVENTS_MONTH_MISMATCH` / `POLICY_EVENTS_INVALID` / `POLICY_EVENTS_HASH_MISMATCH`；`flash` 注入 `sections.policy_events` 后 `load_report_snapshot` 抛 `SNAPSHOT_INVALID`；含政策事件 `official` 上生成 `correction_notice` 保持 15 键且原快照零改动。 |
| **AC-5** | `renderer.py` 只读与 Fail-Closed 红线 | **PASS** | 探针 5c 与源码审查实证：传入 `FxStore`/`SafeStore`/`YieldSpreadStore`/`ViewStore`/`MonthlyReport`/`BuiltSnapshot`/`ReportSnapshot`/`dict`/`int` 一律抛 `RENDER_INVALID_INPUT`；`blocked` 快照（目录与内存 `LoadedSnapshot`）一律抛 `RENDER_BLOCKED_SNAPSHOT`；源码零导入 Store、`duckdb`、`datetime.now`、`time.time`；双源政策事件哈希一致放行、异哈希抛 `POLICY_EVENTS_MISMATCH`、无清单不阻断 `official`。 |
| **AC-6** | 三档渲染契约、精度单位与合规声明 | **PASS** | 探针 5c/5d/5e + 边缘探针实证：`flash` 双边升/贬/平盘（含 `-0.0` 归零无 `-0.00%`）与 CFETS 官方环比/勾稽差值、双栏 `provenance` 均正确；`official` 代客（3.1）与全口径/`bank_self`（3.2）严格分离、CNY 亿元与 `mn` 双单位及跨零负净额与非 CNY 原币种单位均正确、含 `SAFE_NON_ESTIMATION_DISCLAIMER`；利差 6 类非 `ok` 状态（`omitted`/`calendar_uncovered`/`observation_missing`/`base_observation_missing`/`withdrawn`/`suppressed`）全部精确披露且基期缺失不隐藏当期有效利差、附 `YIELD_NO_STITCH_DISCLAIMER`；宏观 4 态（含 `suppressed` 与 `pending_release` + `prior_reference`）精确渲染；`correction_notice` 无 1–4 节数据表；Markdown 无 `generated_at`/墙钟，`checklist.json` 保留 `snapshot_generated_at` 与未舍入有限浮点。*（注：发现 2 处不影响数值正确性的展示层小瑕疵，列于第 6 节未披露偏差并判 Suggestion。）* |
| **AC-7** | 确定性、原子落盘与防篡改校验 | **PASS** | 探针 5c 与边缘探针实证：销毁内存 Store 后对同一冻结 `snapshot_dir` 渲染 3 次，`markdown_bytes`/`checklist_bytes`/`render_sha256` 逐字节一致；原子写三文件、拒覆盖（`RENDER_ALREADY_EXISTS`）、`after_write` 清理 `.staging-*`；`verify_rendered_report` 精准拦截 `.staging-*`（`RENDER_NOT_COMMITTED`）、符号链接目录/文件外逃（`SYMLINK_ESCAPE`）、缺文件（`RENDER_FILE_MISSING`）、篡改 `report.md`/`checklist.json`/`render_manifest.json`（`RENDER_HASH_MISMATCH` / `RENDER_MANIFEST_INVALID`）、篡改 `snapshot.json`（`RENDER_SNAPSHOT_LOAD_FAILED`）及跨快照失配（`RENDER_SNAPSHOT_MISMATCH`）。 |
| **AC-8** | 2026-10 Phase 1a 三大端到端合成验收 | **PASS** | `tests/test_rmb_fx_renderer.py`（10 passed）与独立探针 5e 均跑通：2026-10 锚点（CFETS `103.77`/`+0.55%`、全口径净结汇 `369,700.00 mn`、涉外净收 `517,000.00 mn`、代客与全口径分离、CPI 已公布 + `cn_tsf_stock_yoy` 待公布附 9 月 `prior_reference`）；真实 `AvailabilityBasis.VERIFIED_DATE_ONLY`（`published_date=2026-11-16` → `available_at=2026-11-17T00:00:00+08:00`）11-16 阻断/11-17 放行边界；三档共存互不覆盖、销毁 Store 后重跑逐字节一致。 |
| **AC-9** | 六组隔离测试与计数精确达标 | **PASS** | 评审方独立执行全部 6 组 pytest，全部退出码 `0`、`0 failed / 0 skipped / 0 errors`，实测计数 **`6 / 10 / 38 / 71 / 287 / 312`**，与 `plan.md` 第 6.1 节逐项精确一致。详见第 3 节与第 4.1 节。 |
| **AC-10** | 双绿评审门槛 | **PASS** | 本地 6 组全绿（`1766be8c`，与 `42872cc0` 代码等价）；GitHub 公共 API 实测 PR #14 最新 head `1766be8c350ab5694a8aa2e2e0ebfe14472b8e07` 触发 `run 49312904603`（`event=pull_request`），`status=completed`、`conclusion=success`、`test` job `10/10` 步骤 `success`（无令牌拉 Actions 日志返回 HTTP 403，日志正文版本与计数如实标注“未验证”）。详见第 3 节。 |
| **AC-11** | 合并策略保留 merge commit | **PASS（待合并执行）** | 本轮不合并 PR，交项目负责人合并时保留 merge commit、禁止 squash merge。 |
| **AC-12** | 交付报告与脱敏规范 | **PASS** | `report.md` 第 9 节严格沿用 `AC-1`~`AC-12` 原始编号；5 个提交作者均为本地标识（`hermes <hermes@local>` / `agy <agy@local>`）；正则扫描 `report.md` 与 `git diff d354475..HEAD` 的私网 IP、私有路径、个人邮箱、凭据令牌结果全部为空。 |

---

## 3. 六组计数与双绿对账表（按 `.ai/policies/ci-gate.md` §3.2）

### 3.1 六组计数核对表（评审方本地实测 vs 计划基线）

| # | 测试集 | 计划期望 | 执行方自报 | 评审方实测 | 耗时 | 退出码 | 对账 |
|---|---|---:|---:|---:|---:|---:|---|
| ① | `tests/test_rmb_fx_policy_events.py` | 6 | 6 | **6 passed** | 0.17s | `0` | `MATCH` |
| ② | `tests/test_rmb_fx_renderer.py` | 10 | 10 | **10 passed** | 98.44s | `0` | `MATCH` |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 38 | 38 | **38 passed** | 498.15s | `0` | `MATCH` |
| ④ | `fx_monthly` + `monthly` + `parquet` | 71 | 71 | **71 passed** | 122.05s | `0` | `MATCH` |
| ⑤ | `tests/test_rmb_fx_*.py` | 287 | 287 | **287 passed** | 782.55s | `0` | `MATCH` |
| ⑥ | `tests/` | 312 | 312 | **312 passed** | 781.59s | `0` | `MATCH` |

（六组均为 `0 failed / 0 skipped / 0 errors`；注：评审方并行运行三路后台 pytest 任务，因此单组耗时高于串行执行，结果完全一致。）

### 3.2 GitHub 公共 API 独立取证（PR #14 最新 head）

复现命令与真实输出：

```text
$ python3 -c "... GET https://api.github.com/repos/virgilshwork/rmb-fx/pulls/14 ..."
PR status: 200 num: 14 state: open draft: False head: 1766be8c350ab5694a8aa2e2e0ebfe14472b8e07 base: d354475a3141725ecb41cee31d251c56148f7473

$ python3 -c "... GET https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs?head_sha=1766be8c350ab5694a8aa2e2e0ebfe14472b8e07 ..."
Runs status: 200 total_count: 1
Run: 49312904603 CI pull_request completed success 1766be8c350ab5694a8aa2e2e0ebfe14472b8e07 https://github.com/virgilshwork/rmb-fx/actions/runs/49312904603

$ python3 -c "... GET https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49312904603/jobs ..."
Job: 151734971038 test completed success steps: 10
Steps: [('Set up job', 'success'), ('Checkout', 'success'), ('Set up Python', 'success'),
        ('Install dependencies', 'success'), ('Show resolved versions', 'success'),
        ('Run rmb_fx tests', 'success'), ('Run full test suite', 'success'),
        ('Post Set up Python', 'success'), ('Post Checkout', 'success'), ('Complete job', 'success')]

$ python3 -c "... GET https://api.github.com/repos/virgilshwork/rmb-fx/actions/runs/49312904603/logs ..."
Logs HTTP: 403
```

### 3.3 双绿必填证据表

| 字段 | 本地隔离侧（评审方实测） | 云端 `GitHub Actions` 侧 |
|---|---|---|
| SHA | `1766be8c350ab5694a8aa2e2e0ebfe14472b8e07`（`42872cc0..1766be8c` 仅改动 `report.md`，代码等价 `42872cc0b4e4a449eafbe61e38ae6d5497545254`） | `1766be8c350ab5694a8aa2e2e0ebfe14472b8e07` |
| 运行标识 | 6 条 `pytest -q -p no:cacheprovider`，全部退出码 `0` | `run 49312904603`，`event=pull_request` |
| 环境 | 评审隔离容器内执行（`/.dockerenv` 存在、无嵌套 `docker` CLI、无生产数据挂载，`PYTHONDONTWRITEBYTECODE=1`；容器外 `--network none` / `:ro` 启动参数在容器内不可自省，已标注） | GitHub Actions runner（具体镜像/Python 版本因无令牌拉日志 HTTP 403 未验证） |
| 依赖版本 | `Python 3.12.16`、`duckdb 1.5.5`、`pytest 8.4.2` | **未验证**（公共 API 下载日志返回 HTTP 403） |
| 各测试集计数 | `policy_events` 6 / `renderer` 10 / `report_snapshot` 38 / 既有定向 71 / `test_rmb_fx_*.py` 287 / `tests/` 312（均 `0 failed / 0 skipped / 0 errors`） | **未验证**（公共 API 下载日志返回 HTTP 403；`Run rmb_fx tests` 与 `Run full test suite` 两步结论均为 `success`） |
| job 结论 | — | `test`（`151734971038`）`success (10/10)` |

三项对账结论：
1. **SHA 一致性**：**`MATCH`**（`local_sha == ci_head_sha == pr_head_sha == 1766be8c350ab5694a8aa2e2e0ebfe14472b8e07`，且 `42872cc0..1766be8c` 仅改 `report.md`）。
2. **依赖版本一致性**：**`未验证`**（无令牌拉 Actions 日志返回 HTTP 403，无法独立读取 `Show resolved versions` 日志正文；非 `MISMATCH`）。
3. **计数一致性**：**`未验证`**（无令牌拉 Actions 日志返回 HTTP 403，无法独立读取日志测试计数；非 `MISMATCH`，且 `Run rmb_fx tests` 与 `Run full test suite` 均为 `success`）。

---

## 4. 实跑测试、独立负向对照与自写探针摘要

### 4.1 本地环境与六组实跑原始输出

```text
$ python3 -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"
python 3.12.16 duckdb 1.5.5 pytest 8.4.2

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py
6 passed in 0.17s  (EXIT=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py
10 passed in 98.44s (0:01:38)  (EXIT=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py
71 passed in 122.05s (0:02:02)  (EXIT=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py
38 passed in 498.15s (0:08:18)  (EXIT=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py
287 passed in 782.55s (0:13:02)  (EXIT=0)

$ PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/
312 passed in 781.59s (0:13:01)  (EXIT=0)
```

### 4.2 独立负向对照（`/tmp/negctl14`，未修改工作区）

```text
$ rm -rf /tmp/negctl14 && cp -a . /tmp/negctl14 && cd /tmp/negctl14 \
  && git checkout d354475 -- src \
  && rm -f src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/renderer.py \
  && PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider \
       tests/test_rmb_fx_policy_events.py tests/test_rmb_fx_renderer.py \
       tests/test_rmb_fx_report_snapshot.py -k test_d4_; echo "NEGCTL_EXIT=$?"
FFFFFFFFFFFFFFFFFFFF                                                     [100%]
...
20 failed, 34 deselected in 4.41s
NEGCTL_EXIT=1
```

结论：20 条 `test_d4_*` 精准失败（`0 passed / 0 skipped / 0 errors`），无 collection error，执行完已清理 `/tmp/negctl14`，主工作区未动。

### 4.3 自写独立探针输出摘要（自造纯合成夹具，不导入执行方测试夹具）

```text
PROBE 5a PASS
  sorted_ids: ['cn-a', 'cn-z', 'gl-1', 'us-b']
  sha_mutations_caught: 8   # 单事件 7 个字段 + report_month 逐一改动均抛 POLICY_EVENTS_HASH_MISMATCH
  canonical_rejections:
    publish_batch         × (Manifest, Event) × (report.policy_events, macro.observation) -> UNSUPPORTED_OBJECT / OBJECT_MISMATCH
    publish_parquet_batch × (Manifest, Event) × (report.policy_events, macro.observation) -> UNSUPPORTED_OBJECT / OBJECT_MISMATCH

PROBE 5b PASS
  d354475_byte_eq=(flash:fddfcde84f5d, official:5c6f3aa9fa8d)  # 对照 git show d354475 源码逐字节一致
  bound_keys=(top=16, sec=5, ptr=14, sum=4), cn_on_bound=15_keys_orig_unchanged
  guards=ALL_OK (build: MONTH_MISMATCH/INVALID/HASH_MISMATCH; load: MONTH_MISMATCH, flash->SNAPSHOT_INVALID)

PROBE 5c PASS
  invalid_input=9_rejected (4 Stores + MonthlyReport + BuiltSnapshot + ReportSnapshot + dict + int -> RENDER_INVALID_INPUT)
  blocked=2_rejected (dir + LoadedSnapshot -> RENDER_BLOCKED_SNAPSHOT)
  3x_byte_eq=True, no_wallclock=True, ptr_gen_at_eq=True
  tamper=(md:RENDER_HASH_MISMATCH, chk:RENDER_HASH_MISMATCH, man_inv:RENDER_MANIFEST_INVALID,
          man_hash:RENDER_HASH_MISMATCH, snap:RENDER_SNAPSHOT_LOAD_FAILED/RENDER_SNAPSHOT_LOAD_FAILED)
  stg=RENDER_NOT_COMMITTED, cn_no_tables=True

PROBE 5d (第 7 节 5 项未覆盖子场景全通过，详见第 5 节)
  [5d-1] flat(-0.0) -> | fx.usd_cny | cny_per_usd | 7.1000 | 7.1000 | 0.00% | 0.00% | 平盘 | `base / current - 1` | (无 -0.00%, checklist 无 -0.0)
  [5d-2] yield 6 类非 ok 状态全通过（omitted / CALENDAR_UNCOVERED / OBSERVATION_MISSING / BASE_OBSERVATION_MISSING 保当期 / OBSERVATION_WITHDRAWN / OBSERVATION_SUPPRESSED）；另在 ok 态发现 _yield_lines L466 多出空“利差状态与原因”块（见第 6 节 U-1）
  [5d-3] bank_self 落 3.2 对照节，跨零负净额渲染 `-1,500.00 亿元 (-150,000.00 mn)`、变动 `-2,500.00 亿元 (-250,000.00 mn)`；USD 渲染 `-500.00 USD mn`（不做亿元折算）
  [5d-4] provenance 双栏同时非空（verifiable=1, synthetic=5）严格分栏且顶部保留合成警示
  [5d-5] policy_events after_write 注入异常：staging_seen=True, leftovers=[], target_exists=False

PROBE 5e PASS
  anchors=VERIFIED (CFETS 103.77/+0.55%, 全口径 369700 mn, 涉外净收 517000 mn, 代客/全口径分离, cn_tsf_stock_yoy 8.00 非本月值)
  verified_date_only_1116_1117=VERIFIED (AvailabilityBasis.VERIFIED_DATE_ONLY + published_date=2026-11-16 -> 11-16 18:00 blocked / 11-17 00:00 ready)
  3_tiers_coexist_rerun_eq={'flash': '8b3bcce724', 'official': '371bbf42ff', 'correction_notice': 'c016abbf54'}

EDGE PROBE PASS
  NO_PE md has 0条: True
  SUPPRESSED md: | cn_sup_series | **源端屏蔽**（不补零） | —（**源端屏蔽**（不补零）） | m-sup | ... | — |
  EXT_ONLY: md=True, checklist.policy_events_sha256=True, checklist.metrics has policy_events=False (记入第 6 节 U-3)
  verify: sym_dir=SYMLINK_ESCAPE, chk_field_mismatch=RENDER_MANIFEST_INVALID
```

脱敏扫描复现输出：

```text
sanitize private_ip: report=[], diff_count=0
sanitize private_path: report=[], diff_count=0
sanitize email: report=[], diff_count=0
sanitize token: report=[], diff_count=0
```

---

## 5. `report.md` 第 7 节 5 项未覆盖子场景逐项裁决表

裁决原则：严格以“**该分支若渲染/运行错误会不会让 `official` 月报对外发错数**”为判据；独立探针已证明行为正确、仅缺测试断言的判 **Suggestion**，行为有错的判 **Must-Fix**。

| # | 未覆盖子场景（`report.md` §7） | 裁决 | 判定理由 | 独立探针实证 |
|---|---|---|---|---|
| 1 | 平盘双边汇率（`-0.0` → `0.00%` / `平盘`，不出现 `-0.00%`） | **Suggestion** | **行为正确、仅缺断言，判 Suggestion。** `_zero()` 与 `_fmt()` 双重归零有效，`_direction()` 对 `-0.0` 返回 `"平盘"`，不会导致 `official` 月报出现 `-0.00%` 或方向错误。 | 探针 5d-1：对 `fx.usd_cny` 注入 `rmb_appreciation_pct=-0.0` 与 `self_mom_pct=-0.0`，实测 Markdown 输出 `\| 0.00% \| 0.00% \| 平盘 \|`，全文无 `-0.00%`，`checklist_bytes` 无 `-0.0`；极小负值 `-0.00001408%` 同样消除 `-0.00%`。 |
| 2 | 利差非 `ok` 状态（`YIELD_STORE_OMITTED`、`CALENDAR_UNCOVERED`、`OBSERVATION_MISSING`、`BASE_OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`） | **Suggestion** | **行为正确、仅缺断言，判 Suggestion。** 全部 6 类非 `ok` 场景均不跨日拼值、不借旧值、不补零，且 `BASE_OBSERVATION_MISSING` 保留并准确呈现当期有效利差（`+15.00 bp`）仅将变动置 `—`，不会对外发错数。 | 探针 5d-2：6 场景实测 `omitted` 输出原因与声明；`CALENDAR_UNCOVERED` / `OBSERVATION_MISSING` / `OBSERVATION_WITHDRAWN` / `OBSERVATION_SUPPRESSED` 当期与变动均渲染 `—` 并逐码列出原因与 `YIELD_NO_STITCH_DISCLAIMER`；`BASE_OBSERVATION_MISSING` 完整输出当期 `2.4500% / 2.3000% / +15.00 bp` 并标变动 `—（BASE_OBSERVATION_MISSING）`。 |
| 3 | SAFE 跨零负净额与 `bank_self` 口径 | **Suggestion** | **行为正确、仅缺断言，判 Suggestion。** `bank_self` 严格落入 3.2 对照节不混入 3.1 代客主体，负净额及跨零负变动均带显式负号并正确执行 `亿元 = mn / 100` 双单位换算（非 CNY 不做亿元折算），不会发错数或混淆口径。 | 探针 5d-3：`fx_conversion_bank_self_cny`（上期 `+100,000 mn` → 当期 `-150,000 mn`，变动 `-250,000 mn`）严格落 3.2 对照表，渲染 `-1,500.00 亿元 (-150,000.00 mn)` 与 `-2,500.00 亿元 (-250,000.00 mn)`；额外验证 `USD` 渲染 `-500.00 USD mn`。 |
| 4 | `provenance` 可核验与合成双栏同时非空 | **Suggestion** | **行为正确、仅缺断言，判 Suggestion。** 两栏严格分列，顶部在存在合成条目时仍保留合成夹具警示，不会误导数据来源归属或发错数。 | 探针 5d-4：构造 `verifiable_source=1`（真实 `chinamoney` URL + 真实日历口径）且 `synthetic_fixture=5`，实测渲染同时展示两栏及顶部 `⚠` 警示，URL 与 `raw_uri` 分列无串栏。 |
| 5 | `write_policy_events_manifest` 的 `after_write` 故障注入清理 | **Suggestion** | **行为正确、仅缺断言，判 Suggestion。** 写盘异常路径在 `except BaseException` 中 `shutil.rmtree(staging, ignore_errors=True)` 正确清理暂存目录且不落最终目录，不会残留半成品或污染月报。 | 探针 5d-5：注入 `after_write` 抛 `RuntimeError`，确认钩子收到真实 `.staging-*` 目录，异常后 `leftovers == []` 且 `report.policy_events/2026-10` 不存在。 |

---

## 6. 未披露偏差（`plan.md` 与实现/`report.md` 之间未在 `report.md` §7 披露的差异）

经逐行比对 `plan.md` 与 `42872cc0` 源码/测试及 `report.md`，发现以下 5 处未披露偏差（经评估均**不会导致 `official` 月报对外发错数**，均判 **Suggestion**，列于第 7 节供 D5 顺手收口）：

1. **U-1（代码小缺陷）：`renderer.py` L466 `_yield_lines` 误用 `STATUS_READY`（`"ready"`）与 `sections["yield_spread"]["status"]`（`"ok"`）比较**
   - 现状：`if status != STATUS_READY or monthly.get("spread_status") != "ok" or change.get("change_status") != "ok":`。
   - 实际后果：`report_snapshot.py` L587 在利差正常时写入 `"status": "ok"` 而非 `"ready"`，导致 `"ok" != "ready"` 恒为 `True`，所有正常 `official` 月报的 4.1 节均会多渲染一段空块 `**利差状态与原因**\n\n- —`（探针 5d-2 `mode=ok` 实证）。
   - 评估：不改变任何数值、单位、声明或 `checklist.json`，属展示冗余文案缺陷，**Suggestion**。最小修复点：`src/domains/rmb_fx/renderer.py` L466 将 `status != STATUS_READY` 改为 `status != "ok"`。
2. **U-2（表格列错位）：`renderer.py` L305–L335 `_fx_tables` 将 `time_basis` 置于表 1.2（指数）而非表 1.1（双边）**
   - 现状：表 1.1（双边汇率）省略 `取价口径`（`time_basis`）列；表 1.2（CFETS 指数）却列了 `时间基准` 读取 `smry.get("time_basis")`，而按 `contracts.py` L178 与 `fx_monthly.py` L91 规定，指数的 `time_basis` 恒为 `None`，因此表 1.2 该列恒渲染 `—`，而双边的 `16:30 CST closing` / `17:00 HKT closing` 未展示。
   - 评估：不影响任何数值、升贬值公式或 `checklist.json`，属展示列位错放，**Suggestion**。最小修复点：将 `time_basis` 列从表 1.2 移至表 1.1，表 1.2 改为说明列。
3. **U-3（`checklist["metrics"]` 外传政策事件统计遗漏）：`renderer.py` L284–L289 `_metrics_block`**
   - 现状：当 `official` 快照未内嵌 `policy_events`、仅通过 `render_report(..., policy_events=ext)` 外传清单时，`checklist["policy_events_sha256"]`、`render_manifest.json` 及 Markdown 4.3 均正确记录，但 `checklist["metrics"]` 未包含 `"policy_events"` 键（因 `_metrics_block` 仅读 `sections.get("policy_events")`）。
   - 评估：哈希与正文均正确，不导致发错数，**Suggestion**。
4. **U-4（`verify_rendered_report` 阶段 6 联检未含 `snapshot_generated_at`）：`renderer.py` L989–L995**
   - 现状：阶段 6 `pairs` 核对 5 项（`snapshot_manifest_sha256`, `report_month`, `report_kind`, `report_version`, `as_of`），未将 `pointer.json` 独有的 `snapshot_generated_at` 纳入与源快照的交叉比对（`rules_version` 已由 `snapshot_manifest_sha256` 间接收口）。
   - 评估：不影响主防篡改链路，**Suggestion**。
5. **U-5（轻量文案/夹具/报告统计偏差）**
   - `_policy_lines`（L539）输出 6 列（符合 `request.md` §2.3 L80，较 `plan.md` §4.3 L366 少 `event_id` 列）；`_safe_block`（L415）省略 `item` 列并将 `SAFE_NON_ESTIMATION_DISCLAIMER` 置于 3.1 节末（而非 3.2 节末）；
   - `tests/test_rmb_fx_renderer.py` 锚点夹具用 `cn_pmi` 替代 `cn_tsf_stock_yoy`，且 `test_d4_safe_verified_date_only_boundary_2026_11_16` 通过 `VERIFIED_TIMESTAMP` 手设 `11-17T00:00` 而非直接走 `AvailabilityBasis.VERIFIED_DATE_ONLY`（评审探针 5e 已用真实 `VERIFIED_DATE_ONLY` 独立验证通过）；
   - `report.md` §2 写 `report_snapshot.py | +55/−2` 与 `5 files changed`，实际 `git show --stat 42872cc0` 为 `report_snapshot.py | +84/−4` 与 `6 files changed`。

---

## 7. 问题清单

### 必须修复项（Must-Fix）
- **无**

### 建议改进项（Suggestions，建议在 D5 收口）
1. **S-1（U-1 修复）**：`src/domains/rmb_fx/renderer.py` L466 将 `if status != STATUS_READY` 改为 `if status != "ok"`，消除利差正常态的多余空 `**利差状态与原因**` 块。
2. **S-2（U-2 修复）**：`src/domains/rmb_fx/renderer.py` L305–L335 将 `time_basis` 列从表 1.2（CFETS 指数）移回表 1.1（双边汇率）。
3. **S-3（U-3/U-4 加固）**：`_metrics_block` 在仅外传 `policy_events` 时同步填充 `metrics["policy_events"]`；`verify_rendered_report` 阶段 6 `pairs` 补充 `snapshot_generated_at` 核对。
4. **S-4（补齐 `report.md` §7 披露的 5 项测试断言 + D4-10 含政策事件 `official` 上更正通告断言）**：补充平盘 `-0.0`、利差 6 类非 `ok` 状态、SAFE 负净额与 `bank_self`、`provenance` 双栏同时非空、`write_policy_events_manifest` 的 `after_write` 注入清理、`VERIFIED_DATE_ONLY` 真实发布门禁以及含政策事件 `official` 上的 `correction_notice` 回归用例。

---

Decision: PASS
