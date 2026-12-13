# 规划请求：`report.snapshot` 月报快照总装、冻结落盘与离线回放（任务 A）

- **任务 ID**：`20261213-rmb-fx-report-snapshot`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `e82e3fa0740483fa42f9bf47e24a75b59606074f`
- **任务分支与 PR 目标**：`feat/rmb-fx-report-snapshot` → `main`
- **预期流程**：`agy` 规划（`plan.md`）→ `Hermes` 实现（`report.md`）→ `agy` 评审（`review.md`）→ 负责人保留 merge commit 合并

---

## 1. 背景与已有基线

- 四大 Canonical 隔离消费域已全部在 `main` 闭环并通过双绿测试（`rmb_fx` 210 passed / 全量 235 passed）：
  1. **FX 域**：`FxStore`（`fx_monthly.py`）— `flash_report()` + `provenance_table()` + `registry`
  2. **SAFE 域**：`SafeStore`（`safe_view.py`）— `monthly_net()` + `compute_net_change()` + `registry`
  3. **中美 10Y 利差域**：`YieldSpreadStore`（`yield_spread.py`）— `monthly_spread()` + `compute_spread_change()` + `registry`
  4. **宏观域**：`ViewStore` / `MonthlyReport`（`view.py` / `monthly.py`）— `get()` + `registry`
- `contracts.py` 已定义报告层契约 `ReportSnapshot`（`layer = Layer.REPORT`、`object_name = "report.snapshot"`），`gates.py` 已提供 `check_as_of_order(as_of, generated_at)` 与 `check_object_layer(obj, Layer.REPORT)`。
- 当前缺少将四大域在同一报告月与同一 `as_of` 下总装、冻结落盘并支持未来 `reports.py` 只读回放的报告层模块。

---

## 2. 目标与核心业务要求

新增独立报告层模块 `src/domains/rmb_fx/report_snapshot.py`（严格遵守所有权边界：只消费已加载的隔离视图，不扫目录、不自动发现批次、不回写 Canonical、不联网、不接渲染器），实现以下四项能力：

### 2.1 月报快照总装（`build_report_snapshot(...)`）
- **参数快速失败校验（不受 `strict` 影响）**：
  - `report_month` 归一化为自然月月初；若显式传入 `base_month`，归一化后必须满足 `base_start < curr_start`（否则 `BASE_MONTH_INVALID`）。
  - `as_of`（缺省 `month_window(report_month).cutoff`）与 `generated_at` 均须带时区且满足 `as_of <= generated_at`（复用 `gates.check_as_of_order` 语义，违规快速失败）。
  - `report_kind`、`rules_version` 须非空字符串；`report_version` 须为正整数（`>= 1`，拒绝 `bool`）。
- **同截面总装四大域**：在同一 `cutoff` 与同一 `(report_month, base_month)` 下采集：
  - **FX**：`fx_store.flash_report(fx_series, report_month, base_month=base_start, as_of=cutoff, raise_on_block=False)`（默认 `[USDCNY, USDCNH, CFETS]`，含来源分级 `provenance`）。
  - **SAFE**：按显式指标规格列表（默认覆盖两大核心指标：银行全口径结售汇与银行代客涉外收付）分别调用 `safe_store.monthly_net(...)` 与 `safe_store.compute_net_change(...)`。
  - **中美 10Y 利差**：调用 `yield_store.monthly_spread(...)` 与 `yield_store.compute_spread_change(...)`。
  - **宏观（按传入列表）**：对 `macro_series` 中的每个 `series_id` 调用 `MonthlyReport(macro_store).get(series_id, report_month, as_of=cutoff)`（`macro_series` 为空时不触发阻断；非空时任一序列 `missing`/`withdrawn`/`suppressed` 均触发阻断）。
- **输入批次清单溯源**：
  - 汇总所有参与总装的 store 的 `.registry`（`BatchRef`），去重并按确定性顺序排序，同时写入载荷的 `input_batches` 与契约对象 `ReportSnapshot.inputs`。
- **总阻断门禁（Fail-Closed）**：
  - 汇总所有区块的阻断项到顶层 `blockers`（每条含 `section`、`key`、`code`、`detail`）。
  - 任一必选区块非 `ok` / `ready` / `value` → `snapshot_status = "blocked"`、`ready_for_render = False`、`summary = None`（绝不输出残缺结论或替代值）；`strict=True` 时抛显式错误；`strict=False` 返回完整阻断载荷供排障。
  - 全部通过 → `snapshot_status = "ready"`、`ready_for_render = True`、`blockers = []`，产出面向下游渲染的结构化 `summary`（FX 水平与自算/官方环比、SAFE 净额与净额变动、中美 10Y 利差 bp 与变动 bp、宏观取值）。

### 2.2 确定性序列化与 `ReportSnapshot` 契约绑定
- 冻结快照内容以确定性 UTF-8 JSON 序列化（`sort_keys=True, ensure_ascii=False, separators=(",", ":")`），计算 64 位小写 hex `manifest_sha256`。
- 构造 `contracts.ReportSnapshot` 指针对象并通过 `gates.check_object_layer(snapshot, Layer.REPORT)` 核验，确保报告层对象不得混入 Canonical 层。

### 2.3 原子冻结落盘（`write_report_snapshot(...)`）
- 报告层目录与 Canonical 事实表目录完全分离，按不可变版本路径落盘（含暂存目录 `.staging-*` → 写 `snapshot.json` 与 `pointer.json` → 校验回读 SHA-256 → 原子改名）。
- 同 `(report_kind, report_month, report_version)` 目录已存在时**拒绝覆盖**（append-only 不可变）；默认仅允许写入 `ready` 快照（可通过显式 `allow_blocked=True` 落盘阻断快照用于审计）。
- 落盘失败时清理暂存目录，不影响既有已冻结版本。

### 2.4 离线只读回放与防篡改校验（`load_report_snapshot(...)`）
- 面向未来 `reports.py` 的唯一读取入口：
  - 拒绝 `.staging-*` 未提交目录；
  - 拒绝目录内符号链接外逃（校验 `resolve()` 落在实际快照目录内）；
  - 校验 `pointer.json` 结构、字段类型、`as_of <= generated_at` 与 `Layer.REPORT` 归属；
  - 重算 `snapshot.json` 的 SHA-256 并与 `pointer.manifest_sha256` 比对，任一字节被篡改即拒读（`SNAPSHOT_HASH_MISMATCH`）；
  - 还原并返回经校验的 `ReportSnapshot` 指针与冻结载荷，确认同一输入反复总装得到的 `manifest_sha256` 完全一致。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的待决项（附建议默认值）

| 编号 | 待决项 | 建议默认值 |
|---|---|---|
| D-1 | `ReportSnapshot.inputs` 元素编码格式 | 固定 `"{dataset}/{batch_id}@{manifest_sha256}"`，去重后按字典序排序；同时在 `snapshot.json` 保留结构化 `input_batches` 列表 |
| D-2 | 落盘目录布局与不可变冲突码 | `<out_dir>/report.snapshot/<report_kind>/<YYYY-MM>/v<report_version>/{pointer.json, snapshot.json}`；同版本已存在抛 `SNAPSHOT_ALREADY_EXISTS`；`.staging-*` 拒读抛 `SNAPSHOT_NOT_COMMITTED` |
| D-3 | 模块异常类型 | 统一复用 `src.domains.rmb_fx.view.ViewError(code, message)`（将 `GateError` 映射或透传清晰错误码），与 `SafeStore` / `FxStore` / `YieldSpreadStore` 一致 |
| D-4 | `blocked` 快照落盘默认策略 | `write_report_snapshot(..., allow_blocked: bool = False)` 默认拒绝落盘阻断快照（`SNAPSHOT_BLOCKED`）；显式传 `allow_blocked=True` 时允许落盘供审计，且 `pointer.json` 与 `snapshot.json` 均保持 `ready_for_render = False`、`summary = None` |

---

## 4. 范围、非目标与验收门槛

- **允许改动路径**：仅新增 `src/domains/rmb_fx/report_snapshot.py`、`tests/test_rmb_fx_report_snapshot.py` 及本轮 `.ai/tasks/20261213-rmb-fx-report-snapshot/round-01/` 交接文档。
- **非目标**：不修改 `contracts.py`、`gates.py`、`parquet_batch.py`、`view.py`、`monthly.py`、`safe_view.py`、`fx_monthly.py`、`yield_spread.py`、`requirements.txt`、`.github/workflows/ci.yml` 及既有 235 条测试；不接 `reports.py` / PDF / HTML 渲染；不挂载生产数据、不重建镜像、不部署。
- **验收要点**：
  - 全程使用合成夹具在 `tmp_path` 离线可测，含负向对照（未创建源码前新增用例全部失败，退出码 `1`）；
  - 覆盖：四大域全绿总装出 `ready` 快照与完整 `summary`、同一输入确定性哈希复现、任一域（FX / SAFE / 利差 / 宏观）阻断导致整份快照 `blocked` 且 `summary=None`、`as_of > generated_at` / 无时区 / 非法 `base_month` / 非法 `report_version` 快速失败、原子落盘与同版本拒覆盖、`.staging-*` 拒读、符号链接外逃拒绝、篡改 `snapshot.json` 触发 `SNAPSHOT_HASH_MISMATCH`、`allow_blocked` 双路径、`Layer.REPORT` 核验；
  - 评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿），合并保留 merge commit。