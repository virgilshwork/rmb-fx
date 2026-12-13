# Round-01 执行报告：`report.snapshot` 月报快照总装、冻结落盘与离线回放

- **任务 ID**：`20261213-rmb-fx-report-snapshot`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **任务分支**：`feat/rmb-fx-report-snapshot`（PR 目标 `main`）
- **规划方**：`agy`　**执行方**：`Hermes`
- **base_sha**：`e82e3fa0740483fa42f9bf47e24a75b59606074f`
- **输入 plan commit SHA**：`48b7c6ddb7afc7e6025c02bc18c3b1f896a8b66c`
- **实现 commit SHA（`impl_sha`）**：`6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd`
- **本地回归 `local_sha`**：`6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd`（工作区 0 项未提交时执行）
- **报告 commit SHA（`report_sha`）**：本文件所在提交
- **CI 状态**：本地隔离绿 + 云端 `CI / test` 绿（`run 49130417291`，见第 7 节）

---

## 1. 输入基线与隔离核对

| 检查项 | 结果 |
|---|---|
| 分支 / HEAD | `feat/rmb-fx-report-snapshot`，起点 `48b7c6d`（plan 提交，父 `e82e3fa`） |
| 隔离 | 独立 checkout，未挂载生产 `data/`、`warehouse/` |
| 运行开关 | `--network none`，源码只读挂载 `:ro`，`HOME=/tmp` |
| 冻结镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` |
| 镜像实测版本 | `duckdb 1.5.5`、`pytest 8.4.2` |

## 2. 改动范围

```
src/domains/rmb_fx/report_snapshot.py   | 1022 ++++++++++++++++++++++
tests/test_rmb_fx_report_snapshot.py    |  798 ++++++++++++++++++
2 files changed, 1820 insertions(+)
```

`git diff --name-only e82e3fa..HEAD` 仅命中 `.ai/tasks/20261213-rmb-fx-report-snapshot/{request.md,round-01/plan.md}` 与本报告 + 上述两文件。既有源码、既有 235 条测试、`requirements.txt`、`.github/workflows/ci.yml` 零修改；`safe_monthly` 15 / `yield_spread` 9 未受影响。

## 3. 待决项落地（对照 plan 第 3 节）

- **D-1**：`inputs` 固定 `"{dataset}/{batch_id}@{manifest_sha256}"`，按三元组去重、同 `(dataset,batch_id)` 哈希冲突抛 `INPUT_BATCH_CONFLICT`，再按编码字符串字典序排序；`snapshot.json["input_batches"]` 保留结构化同序列表，回放阶段会反解并核验两者一致。
- **D-2**：落盘路径 `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<ver>/{pointer.json,snapshot.json}`；同版本（含符号链接）抛 `SNAPSHOT_ALREADY_EXISTS`；路径含 `.staging-*` 段抛 `SNAPSHOT_NOT_COMMITTED`。
- **D-3**：全部显式异常统一为 `ViewError`；`GateError(NAIVE_DATETIME)` 映射为 `GENERATED_AT_NAIVE`，`AS_OF_AFTER_GENERATED` / `LAYER_MISMATCH` / `NOT_A_CONTRACT_OBJECT` 原样透传，不泄漏裸 `GateError` / `MonthlyError`。
- **D-4**：`allow_blocked` 默认 `False` 抛 `SNAPSHOT_BLOCKED`；显式 `True` 允许审计落盘，`pointer.json` 与 `snapshot.json` 均保持 `blocked` / `ready_for_render=False` / `summary=None`。

## 4. 负向对照（模块未创建，最终版测试文件）

```
$ pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py
FFFFFFFFFFFF                                                             [100%]
12 failed in 0.62s
EXIT=1
12 × ModuleNotFoundError: No module named 'src.domains.rmb_fx.report_snapshot'
```

按 plan 第 7 节字面达标：12 failed、退出码 1、全部为 `ModuleNotFoundError`（用例改用 `importlib.import_module` 延迟导入，不再出现上一轮的 `ImportError` 措辞差异）。

## 5. 三组隔离回归（`local_sha = 6ae1d241e7a4b579bb16ed3edb3f168c9598bbfd`）

| # | 范围 | 结果 | 耗时 | exit |
|---|---|---|---|---|
| ① | `tests/test_rmb_fx_report_snapshot.py` | **12 passed** | 54.60s | 0 |
| ② | `tests/test_rmb_fx_*.py` | **222 passed** | 132.53s | 0 |
| ③ | `tests/` | **247 passed** | 133.02s | 0 |

`0 failed / 0 skipped / 0 errors`，与 plan 第 6 节自洽表 `12 / 222 / 247` 逐项一致。

## 6. 用例覆盖（ROS-01 ~ RS-12）

| 编号 | 覆盖点 | 结果 |
|---|---|---|
| RS-01 | 四域全绿 → `ready`；FX 水平/自算环比/官方环比/来源分级、SAFE 净额与净额变动、10Y 利差 15bp 与 +35bp、宏观取值；`Layer.REPORT`、`manifest_uri`、`inputs` 编码与排序、`input_batches` 对齐、`__all__` 全量常量 | PASS |
| RS-02 | 不同 `generated_at`、反转 store 加载顺序、`macro_series=()` 三次总装哈希逐字节一致；载荷不含 `generated_at`；`-0.0` 归一为 `0.0`；空宏观 → `summary["macro"] == {}` | PASS |
| RS-03 | FX 缺 9 月 CFETS 基期 → 整份 `blocked`、`summary=None`、`sections.fx.conclusion is None`、阻断码 `BASE_OBSERVATION_MISSING`；`strict=True` 抛 `SNAPSHOT_BLOCKED` | PASS |
| RS-04 | SAFE 当期撤回（不复活旧值）/ 基期缺失 / 同刻不同载荷（`SAFE_AVAILABLE_AT_AMBIGUOUS`）三组均整份 blocked | PASS |
| RS-05 | 利差缺共同观测日报价 `OBSERVATION_MISSING`、日历断档 `CALENDAR_UNCOVERED`；宏观 missing / withdrawn / suppressed / 同刻歧义 `AVAILABLE_AT_AMBIGUOUS` 全部阻断 | PASS |
| RS-06 | 13 类非法参数在 `strict=False` 下全部立即失败并命中精确错误码 | PASS |
| RS-07 | 落盘路径精确、同版本拒覆盖且原字节不变、v2 独立成功、`after_write` 故障后无 v3 目录与 `.staging-*` 残留、v1/v2 完好 | PASS |
| RS-08 | 阻断快照默认拒落盘（且不创建目录）；`allow_blocked=True` 落盘后回放仍为 blocked/`summary=None`/blockers 非空 | PASS |
| RS-09 | 删除全部 Parquet 夹具目录后离线回放，`snapshot`/`payload`/`summary`/`inputs` 与总装结果完全相等 | PASS |
| RS-10 | `.staging-*` 拒读；目录符号链接、`snapshot.json` 外链、`pointer.json` 外链、`manifest_uri` 路径穿越 均抛 `SYMLINK_ESCAPE` | PASS |
| RS-11 | 篡改 `snapshot.json` 单字节 → `SNAPSHOT_HASH_MISMATCH`；删除 → `SNAPSHOT_FILE_MISSING`；删除 pointer → `POINTER_MISSING` | PASS |
| RS-12 | pointer 损坏/缺键/`report_version=true`/非 64 hex/无时区 → `POINTER_INVALID`；`as_of>generated_at` → `AS_OF_AFTER_GENERATED`；`layer=canonical` 与 Canonical 对象核验 → `LAYER_MISMATCH`；pointer 版本漂移（哈希仍匹配）→ `SNAPSHOT_INVALID` | PASS |

## 7. 云端 `GitHub Actions`（双绿门槛云端侧）

PR #10（head `e7a6252e`）创建后云端自动运行：

```
run 49130417291   event=pull_request   conclusion=success   test job 10/10 步骤成功
```

runner 原始日志实测：

```
duckdb 1.5.5 pytest 8.4.2
222 passed   （Run rmb_fx tests）
247 passed   （Run full test suite）
```

说明：工作流只跑 rmb_fx 与仓库全量两组，定向的 12 计数只在本地执行（第 5 节）。本段补记后分支 head 变更会触发新的 run；评审以 PR 最新 `head` 的 `CI / test` 结论为准。

## 8. 实现过程备注（供评审参考）

1. 夹具层三处修正，均在**提交前**完成，不涉及生产代码：CNH 取价口径必须是 `17:00 HKT closing`（与 CNY 的 `16:30 CST closing` 不同，违反会触发 `FX_BASIS_MISMATCH`）；`withdrawn` 状态的 SAFE 行双侧金额必须为空（门禁 `INCONSISTENT_PAIR`）；跨时区「同一瞬时」夹具需用 `tzinfo=` 关键字传时区。
2. 确定性关键实现：`generated_at` 不写入 `snapshot.json`（只进 `pointer.json`），因此同一数据与同一 `as_of` 在不同墙钟时刻反复总装得到逐字节相同载荷；`blockers` 与 `provenance` 两栏显式排序；`-0.0` 归一为 `0.0`；`json.dumps(..., allow_nan=False)` 遇 NaN/Inf 直接抛 `SNAPSHOT_NON_FINITE`。
3. 落盘原子性：暂存目录建在目标版本的同一父目录下（同挂载点），`os.replace` 保证原子改名；`after_write` 注入故障后 `shutil.rmtree` 清理暂存，既有版本不受影响。
4. 回放六阶段严格按 plan 4.8 顺序执行，`manifest_uri` 先判路径穿越（`SYMLINK_ESCAPE`）再判必须等于 `snapshot.json`（`POINTER_INVALID`），两类错误码不混用。

## 9. 验收标准对照

| 编号 | 验收项 | 结论 |
|---|---|---|
| AC-1 | 路径范围合规 | PASS（仅 2 个新文件 + `.ai/` 交接文档） |
| AC-2 | D-1 ~ D-4 精确落地 | PASS（见第 3 节） |
| AC-3 | 参数快速失败完备 | PASS（RS-06） |
| AC-4 | 四域全绿总装与摘要完整 | PASS（RS-01/RS-02） |
| AC-5 | Fail-Closed 阻断门禁有效 | PASS（RS-03/RS-04/RS-05） |
| AC-6 | 确定性哈希复现 | PASS（RS-02） |
| AC-7 | 原子落盘与不可变性 | PASS（RS-07/RS-08） |
| AC-8 | 离线回放 6 阶段防篡改 | PASS（RS-09/RS-10/RS-11/RS-12） |
| AC-9 | 负向对照有效 | PASS（12 failed / exit 1 / ModuleNotFoundError） |
| AC-10 | 三组本地隔离测试全绿 | PASS（12 / 222 / 247，含版本与 40 位 `local_sha`） |
| AC-11 | 双绿评审门槛 | 本地侧已绿；云端侧见第 7 节，评审以 PR 最新 `head` 为准 |
| AC-12 | 脱敏与合并规范 | PASS（提交身份 `hermes <hermes@local>`；无私网 IP / 私有路径 / 个人邮箱 / 凭据；未合并 PR） |

## 10. 未运行项与阻塞项

- 未运行：`reports.py` 接线、PDF/HTML 渲染、生产数据装载、镜像重建、部署（均为非目标）。
- 未开启 `round-02`；未合并 PR。
- 阻塞项：无。
