# Task D8b-3 请求：FRED 宏观 + CFETS LPR/在岸双边汇率 + 中债 10Y 真源接入与 D8b 阶段收口

- 任务 ID：`20261219-rmb-fx-official-fetch-macro-fx-cn10y`
- 基线：main `4a5a6b6f302e426082c00cd7fc97fc0bb8d400e5`（PR #25 合并提交）
- 分支：`feat/rmb-fx-d8b3-macro-fx-cn10y-real-origin` → main

## 授权边界
在既有白名单（`home.treasury.gov`、`www.chinamoney.com.cn`、`www.safe.gov.cn`）基础上，授权新增 `fred.stlouisfed.org` 与 `yield.chinabond.com.cn` 的公开只读 HTTP GET 下载；原件仅落仓外目录，严禁入仓；不构成生产目录写入、凭据变更或 D9/D10 授权。

## 交付目标
1. 下载器新增 5 个目标：`fred_fed_upper`、`fred_us_cpi`、`cfets_lpr`、`cfets_usd_cny`（仅接真实 16:30 CST 收盘直源，严禁用 9:15 中间价冒充）、`cn10y`（仅接标准 CSV/JSON/XLSX，遇反爬/登录/旧 `.xls` Fail-Closed）；遇阻如实记 `FETCH_*` / `UNVERIFIED`。
2. 宏观目标抓取时自动生成仓外 `macro/series_d8b3.csv` 序列目录，支持离线校准器回放 `MonthlyReport` 与 `WorkspaceViews.query_macro_observations_as_of`。
3. `macro_adapter.py` 新增 `parse_fred_macro_csv`、`parse_cfets_lpr_json`；严格 CSV/JSON 门禁、UTF-8-SIG、重复日期/非有限值/空结果阻断；同步规范附录 A 与 §8.3。
4. 校准器仅对显式 `macro_observation` `parser_format` 增加 `fred_macro_csv` / `cfets_lpr_json` 受控路由，保持零网络库导入、零报告层导入 AST 守卫不变。
5. 在 `--network none` + `:ro` 冻结镜像内对真实 SAFE/FRED/LPR 原件完成离线校准并记录行数、`hash_unchanged_all`、`replay["macro"]`、`redistribution_allowed=false` 零原文值泄露及未验证项。
6. 交接收尾：列出 D8b-1~D8b-3 五族实盘分档，重申 D9/D10 未授权。

## 验收标准
- AC-1：白名单与 5 个新目标生效，`cfets_usd_cny`/`cn10y` 无合格直源时 Fail-Closed，不冒充。
- AC-2：FRED/LPR 解析器与边界测试、规范追溯 `12 passed`、`suggest_appendix_updates == []`。
- AC-3：受控宏观解析路由与离线守卫通过；非合法 `media_type`/`NaN`/缺 `series_id`/非法 `frequency` 被阻断。
- AC-4：真实宏观原件离线回放 `replay["macro"].status == "PASS"` 且 `queries_executed > 0`、`workspace_rows > 0`；`calibration_summary.json` 脱敏、`cfets_lpr` 无原文值泄露。
- AC-5：报告如实披露 FRED 临时 403、16:30 收盘与中债 10Y 未验证等边界，不构成 D9/D10 授权。
