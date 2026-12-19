# Task D9 报告：离线一键月报出刊编排器 + 首期真实官网数据试刊

## 1. 基线与提交锚点
- `base_sha`：`746b1fa5ed2c53ecb248c71e52ceefec19251c21`（PR #26 合并提交）。
- `impl_sha`：`56eee1bb47cb4a94979f61d888e9a5b030ee231d`（Step 1），CI run **50446453436**：`completed / success`。
- `impl_sha_b`（最终代码/测试/规范）：`bb2dde81ef2bf74386d88f2e883c1c395c4a6bf8`（Step 1b），CI run **50449963252**：`completed / success`。
- 本提交相对 `impl_sha_b` 的 `git diff --name-only` 仅含 `.ai/tasks/20261219-rmb-fx-monthly-report-pipeline/round-01/` 下 4 份文档，零源码、测试、规范 diff；受 Git SHA 自指约束，本报告提交自身的 `run_report` 由 PR #27 Checks 推送后实时核验，不再二次追加提交。

## 2. 交付内容
- 新增 `scripts/rmb_fx_build_monthly_report.py`（350 行）：纯离线 6 步出刊编排器（归档清单/哈希校验 → FX/SAFE/Macro 临时批次 → 只读 Store 装载 → 快照总装冻结 → 输入哈希全链验真 → 渲染与成品验真）。
- 安全与口径守卫：禁止网络库导入与 `select_as_of`；输出目录拒绝仓库根目录、归档目录、`/data/canonical`、`/data/raw`；`manifest.json` 与归档文件符号链接逃逸阻断；输出目录安全返回退出码 2 且不泄露堆栈；缺 `--fx-calendar` 且未显式开启 `--allow-derived-calendar-for-trial` 时返回 `BUILD_FX_CALENDAR_MISSING`；试刊派生日历 basis 显式含 `derived-trial-placeholder-fixture (non-official)`，来源分级为 `synthetic_fixture`；自包含 `scan_sensitive_text` 覆盖私网 IP、分段私有路径、非 `@local` 邮箱、token、旧路径、Bearer、PRIVATE KEY；Release 构造复用 `build_release_from_artifact` 支持 `verified_timestamp` / `verified_date_only` / `first_seen`。
- 新增 `tests/test_rmb_fx_monthly_report_pipeline.py`（9 条纯离线、无 `@pytest.fixture`）：AST 隔离、输出目录守卫、缺日历阻断、`flash` 端到端、`official` 端到端与合成来源披露、official 缺 SAFE 阻断、异常零泄露、提供可核验日历与 `verifiable_source` 正向测试、manifest 符号链接逃逸。
- 规范 `docs/spec/unified_spec_v1_1.md` 仅 §8.3 增补 D9 离线编排器进展一行；附录 A 与 20 个核心模块均零改动。

## 3. 首次真实官网数据试刊（脱敏，仓外）
- 真实官网归档（仓外）：CFETS 历史 JSON + SAFE 银行结售汇 `.xlsx` + CFETS LPR JSON + FRED US CPI CSV + `macro/series_d8b3.csv`；输入原件目录前后 SHA-256 一致、零改动。
- 两份试刊均使用 `--allow-derived-calendar-for-trial`，`report_month=2026-10-01`、`base_month=2026-09-01`，`snapshot_status=ready`、`exit_code=0`、`verified_inputs_ok=true`、`verified_render_ok=true`、`fx_calendar_mode=derived_trial`：

| 字段 | flash | official |
|---|---|---|
| `snapshot_manifest_sha256` | `a1d62d1401c4c0618355a569b8bf5bdd07b3438d8b0fe05f5d5e99d40c9fb760` | `66fbf43ef1437e8b88dcadd6bcc144acc04f8516fe020d3ea9df76c7d3e2129d` |
| `render_sha256` | `812546c5193c3c22fd4b87e2e7708d09d3da3d5b1a837f7eaa34466de92887f5` | `6d816a539cc9ef4e347f5c82720d6e106190f4dbd41f65b7f44d008e8d56d7cc` |
| `markdown_sha256` | `04aa3611c1bb6878739d094606b3e3199dd6ee1bee43d8114633b0fa75e1f419` | `6cb241346f8e2fdd62dbd8ea11a0b7c4e34bed488c860503800c00ab5a7123a9` |
| `checklist_sha256` | `0bc142d575454654a6182bfdd9ca0d74272363c3a867926fc7424b6c15eec661` | `f0e5d3391e38cf3975353dd81f7cbd60d7d8895ff5a09f0b2ce19f4db3745744` |
| `advisories` | `[]` | `["YIELD_STORE_OMITTED"]` |
| `verified_inputs_ok` / `verified_render_ok` | `true / true` | `true / true` |

### 诚实边界披露
- 本次试刊启用 `--allow-derived-calendar-for-trial`（公开渠道无官方机读交易日历接口）；派生日历 basis 带 placeholder/fixture 标记，来源分级如实为 `synthetic_fixture`，未冒充 `verifiable_source`。
- 双边 16:30 收盘价、SAFE 涉外收付款（官方仅旧 `.xls`）与中债 10Y 仍为未接入项。`official` 试刊实际使用 `fx_series=("cfets.rmb_index",)`、`safe_specs=(fx_conversion_customer_cny, fx_conversion_all_cny)`、`yield_store=None`（如实进入 `advisories: YIELD_STORE_OMITTED`），宏观使用真实 `us_cpi_index`（M 频）与 `cn_lpr_1y` / `cn_lpr_5y`（E 频政策利率阶梯）；完全遵循 `RELEASE_GATE_TABLE_V1` 零放宽门禁。
- 真实试刊 Markdown 正文含 CFETS/SAFE 受限原始值，仅存放于仓外目录供本地审阅，未提交入公开仓库；仓库内仅提交脱敏摘要与任务文档。
- 本轮不构成 D10 生产目录持久化、镜像重建或定时调度授权。

## 4. 冻结镜像全量实测（`impl_sha_b`）
- `test_rmb_fx_spec_traceability.py`：**12 passed**，`suggest_appendix_updates == []`。
- `test_rmb_fx_monthly_report_pipeline.py`：**9 passed**。
- `tests/test_rmb_fx_*.py`：**461 passed in 656.58s**，`EXIT=0`。
- `tests/`：**486 passed in 661.13s**，`EXIT=0`。
- 均在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 内以 `--network none`、仓库 `:ro` 运行；全部新增文档 `check_redaction == []`。
