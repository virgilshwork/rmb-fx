# Task D8b-1 报告：白名单官网只读下载器与 CFETS / US 10Y 首批真源实盘校准

## 1. 基线、提交与双绿锚点
- `base_sha`：`56cce8643860a9362451591a43b554f69450dea8`（main）。
- `impl_sha`：`94aac2c4434f84cc884e01f2237f161bc0379e8a`（首版下载器、解析适配器、单测与规范同步），云端 CI run **50235071714**，`completed / success`。
- `impl_sha_b`（最终代码/测试/规范）：`278fbf05250a9e05b8b0743d8bbedc3fe16abc0c`，云端 CI run **50243510925**，`completed / success`。
- 本提交相对 `impl_sha_b` 的 `git diff --name-only` 仅含 `.ai/tasks/20261218-rmb-fx-official-fetch-cfets-us10y/round-01/` 下的 `request.md`、`report.md`、`calibration_summary.json`，零源码、测试或规范 diff。
- 受 Git SHA 自指约束，本报告提交自身触发的 `run_report` 由 PR #24 Checks 在推送后实时核验，不再二次追加提交。
- 本报告对应唯一一次提交；最终 `report_sha` 与 `run_report` 由推送后的提交/CI 回执确认。

## 2. 交付内容
- 新增白名单只读下载器 `scripts/rmb_fx_official_fetch.py`（186 行，标准库 + 既有 `httpx`，零新增依赖）：仅 HTTPS，主机严格限 `home.treasury.gov` 与 `www.chinamoney.com.cn`；逐跳检查 3xx 重定向；输出目录拒绝仓库、`/data/canonical`、`/data/raw`；流式读取，单文件上限 20 MiB，`Content-Length` 预检；空响应、403/429、挑战页一律 Fail-Closed；生成 manifest 前执行脱敏检查；`main()` 捕获 `FetchError` 返回退出码 `2`。
- 新增 `tests/test_rmb_fx_official_fetch.py`：`httpx.MockTransport` 纯离线测试，覆盖白名单、越界重定向、目录守卫、403/挑战页、空响应/超限、CLI 守卫、1 月年份窗口、成功落盘与端到端校准。
- `src/domains/rmb_fx/macro_adapter.py`：新增 `parse_us_treasury_yield_curve_csv`（CSV media 门禁、表头空白规范化、重复表头阻断、`MM/DD/YYYY` 与 `YYYY-MM-DD` 日期、`N/A`/空单元格跳过且不填 0、重复日期阻断、`%`/非法值阻断、空结果阻断），并加入 `__all__`；未改动既有 `parse_yield_daily_archive` 语义。
- `src/domains/rmb_fx/fx_adapter.py`：在 `_cfets_from_json` 加入 CFETS 官方历史 JSON（`showDate` / `cfetsIndexRate`）最小映射；按 `report_month` 选取目标月最新观测；未指定月份跨多月、同月重复观测日均抛 `ADAPTER_AMBIGUOUS_RECORD`；目标月无记录抛 `ADAPTER_PARSE_FAILED`。
- `scripts/rmb_fx_real_origin_calibrate.py`：仅新增 `parser_format` 可选路由与族白名单校验（`yield_daily → us_treasury_wide_csv`、`fx_cfets → cfets_history_json`），保持离线/零网络库 AST 守卫。
- `docs/spec/unified_spec_v1_1.md`：同步 `macro_adapter.py` / `fx_adapter.py` 附录 A 行号锚点，增补 `parse_us_treasury_yield_curve_csv` 行，并在 §8.3 说明 D8b-1 授权边界。
- 新增 `tests/test_rmb_fx_macro_adapter.py`、`tests/test_rmb_fx_fx_adapter.py` 的 D8b-1 合成回归测试；`tests/test_rmb_fx_real_origin_calibration.py` 在既有 10 个测试函数内补充非法 `parser_format` 断言，测试函数总数保持 10。

## 3. 真源实盘校准结果（脱敏）
真源原始字节仅保存于仓外只读归档目录，未将原始 CSV/JSON 字节或逐行明细提交入仓；仓内 `calibration_summary.json` 为脱敏聚合摘要。

| 来源 | 原件 | 大小 | 校准条目 | 行数 | 状态 | hash_unchanged |
|---|---|---|---|---|---|---|
| `home.treasury.gov` | US Treasury 2026 Daily Par Yield Curve CSV | 19,631 B | `official-us10y-2026` / `yield_daily` | 241 | PASS | true |
| `www.chinamoney.com.cn` | CFETS RMB Index official history JSON（`report_month=2026-11`） | 11,986 B | `official-cfets-rmbidx-2026` / `fx_cfets` | 1 | PASS | true |

- 冻结镜像（`--network none`、仓库 `:ro`）实跑 `scripts/rmb_fx_real_origin_calibrate.py`：`overall_status == "PASS"`、`exit_code == 0`、`hash_unchanged_all == true`、`counts = {provided: 2, pass: 2, fail: 0, blocked: 0, failed: 0, unverified: 3}`。
- CFETS 条目 `redistribution_allowed=false`，摘要中不含 `105.30` 等原文值；`calibration_summary.json` 与 `calibration_summary.md` 均通过 `check_redaction == []`。
- 诚实边界：
  - 本次未下载官方交易日历，故 `replay == {}`；FX 与 10Y 的只读 Store 回放未在真源日历下运行。
  - CFETS 条目采用 `availability_basis="first_seen"` 且无真实日历，按既有 `classify_provenance` 规则如实记为 `synthetic_fixture`。
  - 其余未实盘项（SAFE 涉外收付款/结售汇、中国宏观序列与观测、中债 10Y、官方交易日历、同刻在岸/离岸报价）保持**未验证**，`safe` / `macro` / `onoffshore` 家族为 `UNVERIFIED`；待 D8b-2 / D8b-3 推进。
  - 本次真源校准不构成 D9 生产采集、D10 定时调度或任何生产目录/凭据变更授权。

## 4. 冻结镜像全量测试实测（`impl_sha_b`）
- `pytest tests/test_rmb_fx_spec_traceability.py -q`：**12 passed in 0.92s**；`suggest_appendix_updates == []`。
- `pytest tests/test_rmb_fx_official_fetch.py tests/test_rmb_fx_macro_adapter.py tests/test_rmb_fx_fx_adapter.py tests/test_rmb_fx_real_origin_calibration.py -q`：**57 passed in 35.65s**。
- `pytest tests/test_rmb_fx_*.py -q`：**438 passed in 666.52s**，`EXIT=0`。
- `pytest tests/ -q`：**463 passed in 660.16s**，`EXIT=0`。
- 以上全部在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 内以 `--network none`、仓库只读挂载运行；既有断言零破坏。

## 5. AC-1 ~ AC-5 验收对照
- **AC-1（通过）**：下载器严格 HTTPS + 双域白名单 + 重定向/输出目录守卫 + 流式与 `Content-Length` 上限 + 反爬 Fail-Closed + `d8-manifest-v1` 自动生成；`test_rmb_fx_official_fetch.py` 全过。
- **AC-2（通过）**：校准执行器无网络库导入、无报告层导入、原件只读；静态隔离守卫与既有 10 条校准测试全过（总测试集 463 passed）。
- **AC-3（通过，边界如上）**：冻结镜像内使用仓外真实原件完成 US 10Y 与 CFETS 校准，`hash_unchanged_all == True`，脱敏摘要 `check_redaction == []` 后入仓。
- **AC-4（通过）**：适配器改动已同步规范附录 A；`test_rmb_fx_spec_traceability.py` 12 passed、`suggest_appendix_updates == []`；既有断言零破坏、零新增第三方依赖。
- **AC-5（通过）**：本报告如实披露真源实盘结果、未下载日历与回放为空、CFETS provenance 边界及其余未验证项；同 SHA 本地冻结镜像与云端 CI 双绿记录齐全。
