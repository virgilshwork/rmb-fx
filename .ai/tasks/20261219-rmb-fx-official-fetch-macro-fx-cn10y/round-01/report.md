# Task D8b-3 报告：FRED 宏观 + CFETS LPR / 中债 10Y 真源接入与 D8b 阶段收口

## 1. 基线、提交与双绿锚点
- `base_sha`：`4a5a6b6f302e426082c00cd7fc97fc0bb8d400e5`（PR #25 合并提交）。
- `impl_sha`：`a3eff26908b3c1c14b688e642d71c31126e38f5d`（Step 1），GitHub Actions run **50348109914**，`completed / success`。
- `impl_sha_b`（最终代码/测试/规范）：`319e390b8c3a8562f7a367e7b61ed4e706cc441c`，GitHub Actions run **50425571231**，`completed / success`。
- 本提交相对 `impl_sha_b` 的 `git diff --name-only` 仅含 `.ai/tasks/20261219-rmb-fx-official-fetch-macro-fx-cn10y/round-01/` 下 `request.md`、`report.md`、`calibration_summary.json`，零源码、测试或规范 diff。
- 受 Git SHA 自指约束，本报告提交自身的 `run_report` 由 PR #26 Checks 在推送后实时核验，不再二次追加提交。

## 2. 交付内容与精修
- `scripts/rmb_fx_official_fetch.py`：白名单新增 `fred.stlouisfed.org` 与 `yield.chinabond.com.cn`；新增 `fred_fed_upper`、`fred_us_cpi`、`cfets_lpr`、`cfets_usd_cny`、`cn10y` 目标；抓取到宏观目标时自动生成仓外 `macro/series_d8b3.csv` 序列目录（标准库 `csv.DictWriter`、`lineterminator="\n"`、按 `series_id` 去重）；无合格直源的目标如实返回 `FETCH_UNVERIFIED_SOURCE`。
- `src/domains/rmb_fx/macro_adapter.py`：新增 `parse_fred_macro_csv`（CSV media 门禁、UTF-8-SIG、重复表头/日期阻断、`"."` 跳过、M/E 频期间构造、经 `check_macro_observation_row` 复核）与 `parse_cfets_lpr_json`（严格 JSON 解析拒绝 `NaN`/`Infinity`、重复观测日阻断、`source_locator="json:records[<N>]"`、`cn_lpr_1y` / `cn_lpr_5y` E 频观测）；导出 `__all__` 并同步规范附录 A 行号与 §8.3。
- `scripts/rmb_fx_real_origin_calibrate.py`：仅对 `macro_observation` 的显式 `fred_macro_csv` / `cfets_lpr_json` 路由；FRED 强制校验 `series_id` 与非空频率、允许 M/E；保持零网络库导入与零报告层导入 AST 守卫不变；未触碰 `fx_adapter.py`。
- 单测补齐：FRED M/E 解析及非 CSV 门禁、LPR 严格 JSON / 非 JSON 门禁 / 重复日期 / 空结果、端到端 `MockTransport` 抓取 → 自动序列目录 → 校准回放，以及 FRED 缺 `series_id`/非法 `frequency` 的 `CALIB_MANIFEST_INVALID` 断言；保持 `tests/test_rmb_fx_real_origin_calibration.py` 严格 10 个测试函数。

## 3. D8b-3 真源实盘结果（脱敏）
| 目标 | 大小 | 行数 | 状态 | 备注 |
|---|---|---|---|---|
| `fred_us_cpi` | 17,801 B | 958 | PASS | `us_cpi_index` M 频；成功只读抓取 |
| `cfets_lpr` | 1,142 B | 22 | PASS | `cn_lpr_1y`/`cn_lpr_5y` E 频；`redistribution_allowed=false`，零原文值泄露 |
| `macro_series` | 434 B | 3 条序列 | PASS | 仅由本轮实际成功的 CPI + LPR 目标派生 |

- 总体：`overall_status == "PASS"`、`exit_code == 0`、`hash_unchanged_all == true`。
- 回放：`replay["macro"] == {"status": "PASS", "queries_executed": 980, "workspace_rows": 980}`；`calibration_summary.json` 与 `.md` 均已通过 `check_redaction == []`，`cfets_lpr` 原始值未出现在摘要中。
- 诚实记录本轮未通过/受限项：
  - `fred_fed_upper`：本轮复跑遇 FRED HTTP 403，按 Fail-Closed 记 `FETCH_BLOCKED_OR_CHALLENGE`（首次 Step 1 曾抓到 6,577 行；本次正式摘要以最终复跑为准，未绕过）；
  - `cfets_usd_cny`：未确认官方 16:30 CST 收盘价公开 JSON/表直源，严守口径未用 9:15 中间价冒充，记 `FETCH_UNVERIFIED_SOURCE`；
  - `cn10y`：中债登收益率曲线页面为交互式 HTML/POST 树，无标准 CSV/JSON/XLSX 公开直源，记 `FETCH_UNVERIFIED_SOURCE`。

## 4. D8b 全阶段（D8b-1 ~ D8b-3）五族实盘总收口分档表
### 已真源实盘打通
- `fx_cfets`（D8b-1）：CFETS 官方历史 JSON，1 行，PASS。
- `yield.us_10y`（D8b-1）：US Treasury 2026 Daily Par Yield Curve CSV，241 行，PASS。
- `safe_conversion`（D8b-2）：SAFE 银行结售汇 `.xlsx`，1218 行，`PASS_WITH_EXPLAINED_ROUNDING`，含 `replay.safe PASS` 与 405/406 双层舍入验证。
- `macro_observation` / `macro_series`（D8b-3）：`fred_us_cpi` 958 行 + `cfets_lpr` 22 行 + 3 条序列，含 `replay.macro PASS`（980/980）。

### 公开免费官网渠道受限 / 未验证（不阻断 official v1 主线，待授权或另案商业源）
- `safe_crossborder`：官网时间序列仍为旧 `.xls`，Fail-Closed（`FETCH_UNSUPPORTED_LEGACY_XLS`），未验证。
- `cfets_usd_cny`：官方 16:30 CST 收盘价直源未确认，未使用 9:15 中间价，`FETCH_UNVERIFIED_SOURCE`。
- 离岸 `fx.usd_cnh`、`yield.cn_10y`、官方交易日历、`onoffshore_quote`（商用日内同刻报价）：未验证 / 待授权或商业源。
- `fred_fed_upper`：本轮临时 HTTP 403 限流（首次曾成功 6577 行）。

以上未验证项均不构成 D9 生产采集、D10 定时调度、生产目录写入或凭据变更授权。

## 5. 冻结镜像全量实测（`impl_sha_b`）
- `pytest tests/test_rmb_fx_spec_traceability.py -q`：**12 passed**，`suggest_appendix_updates == []`。
- `pytest tests/test_rmb_fx_official_fetch.py tests/test_rmb_fx_macro_adapter.py tests/test_rmb_fx_real_origin_calibration.py tests/test_rmb_fx_spec_traceability.py -q`：**57 passed**。
- `pytest tests/test_rmb_fx_*.py -q`：**452 passed in 662.32s**，`EXIT=0`。
- `pytest tests/ -q`：**477 passed in 652.59s**，`EXIT=0`。
- 均在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 内以 `--network none`、仓库只读挂载运行；既有 472 条断言零破坏。
