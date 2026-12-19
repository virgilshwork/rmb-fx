# Task D9b 报告：月报出刊编排器完全体插槽补齐

## 1. 基线与提交锚点
- `base_sha`：`4de3ddb57be4ea2d91344269496db8b19ffe6fe1`（PR #27 合并提交）。
- `impl_sha`（最终代码/测试/规范）：`0015607a94f50935915976eb0c32349d756e8545`，CI run **50465448268**：`completed / success`。
- 本提交相对 `impl_sha` 的 `git diff --name-only` 仅含 `.ai/tasks/20261219-rmb-fx-pipeline-slots-complete/round-01/` 下 3 份文档，零源码、测试、规范 diff；受 Git SHA 自指约束，本报告提交自身的 `run_report` 由 PR #28 Checks 推送后实时核验，不再二次追加提交。

## 2. 四大插槽交付
- **`fx_bilateral`**：解析全部 `family=fx_bilateral` 归档（CSV/JSON），合并观测行与 release 至 FX 批次；`fx_series` 按 `("fx.usd_cny", "fx.usd_cnh", "cfets.rmb_index")` 仅纳入实际存在数据的序列。`--fx-calendar` 放开到 `RULES` 全部序列并保持 `require_verifiable=True`，同时兼容归档内 `fx_calendar`；仅试刊开关下按实际序列分别派生带 placeholder 的日历并如实归为 `synthetic_fixture`。
- **`yield_store`**：新增 `--yield-calendar` 与归档 `yield_calendar`，解析 `yield_daily`（含 `us_treasury_wide_csv` 专用路由）。仅当中美双侧 10Y 与可核验债市日历同时具备时发布 `batches/yield`、装载只读 `YieldSpreadStore` 并传入快照，摘要记 `yield_mode=enabled`；缺任一侧或日历时安全降级 `omitted`，保持 `YIELD_STORE_OMITTED` 披露且不阻断 official。
- **`--policy-events`**：`flash` 档位直接阻断为 `POLICY_EVENTS_NOT_ALLOWED_FOR_FLASH`；`official` 通过 `load_policy_events_manifest` 自动防 staging/符号链接逃逸与结构、哈希校验，月份不匹配阻断为 `POLICY_EVENTS_MONTH_MISMATCH`，哈希篡改阻断为 `POLICY_EVENTS_HASH_MISMATCH`；摘要记录 `policy_events_sha256` 与 `policy_events_count`，并作为冻结清单传入快照与渲染。
- **离线满血验证**：新增 4 条无 `@pytest.fixture` 纯离线端到端用例（测试文件共 13 条）：满血 official 覆盖双边汇率、CFETS 指数、SAFE 代客结售汇、中美 10Y 利差、宏观 CPI 与 LPR 阶梯、冻结政策事件表，`advisories=[]`、§5.2 为 `verifiable_source` 且无合成夹具警告；另覆盖单侧 10Y 降级、政策事件月份/哈希/flash 负向、双边汇率缺基期阻断。

## 3. 仓外真实官网 2026-10 `official` 兼容复跑（脱敏）
- 使用 `impl_sha` 编排器在冻结隔离镜像（`--network none`、仓库与归档 `:ro`）复跑 `--report-month 2026-10 --report-kind official --allow-derived-calendar-for-trial`。
- 结果：`exit_code=0`、`snapshot_status=ready`、`verified_inputs_ok=true`、`verified_render_ok=true`、`fx_calendar_mode=derived_trial`、`yield_mode=omitted`、`policy_events_sha256=null`、`policy_events_count=0`、`advisories=["YIELD_STORE_OMITTED"]`。
- `snapshot_manifest_sha256`：`b8f3b2c7bdd5b0b06ac776acc99f02dbbd45844e782cb8470629ea14c5dda829`
- `render_sha256`：`ab4b392394a0723aa0f9abc63e4877640a273aab777ae9c628656cd68d0f5e90`
- `markdown_sha256`：`e169ad490298e51c6a25047cf525f3d6c44a77bdd0d86ddd7e91ca54d45c9471`
- `checklist_sha256`：`c2e5f0472abf27bcf560ffe4802d74569ed7bd3e57a00093d60153af7e0165b2`
- 输入原件目录只读消费、零改动；真实试刊正文仅留仓外供本地审阅，不提交入公仓；本轮不构成 D10 生产目录、镜像或定时调度授权。

## 4. 冻结镜像全量实测（`impl_sha`）
- `test_rmb_fx_spec_traceability.py`：**12 passed**，`suggest_appendix_updates == []`。
- `test_rmb_fx_monthly_report_pipeline.py`：**13 passed**。
- `tests/test_rmb_fx_*.py`：**465 passed in 667.41s**，`EXIT=0`。
- `tests/`：**490 passed in 672.21s**，`EXIT=0`。
- 全部在冻结镜像内以 `--network none`、仓库 `:ro` 运行；全部新增文档 `check_redaction == []`；编排器 412 行（≤460）。
