# Task D9 请求：离线一键月报出刊编排器 + 首期真实官网数据试刊

- 任务 ID：`20261219-rmb-fx-monthly-report-pipeline`（Task D9）
- 基线：main `746b1fa5ed2c53ecb248c71e52ceefec19251c21`（PR #26 合并提交）
- 分支：`feat/rmb-fx-d9-monthly-report-pipeline` → main

## 目标与授权边界
开发纯离线一键月报出刊编排器，使用仓外真实官网原件完成 `flash` / `official` 首次试刊验收。全部快照、批次与渲染成品仅落独立仓外 `--out-dir`；不写入生产目录、不改镜像或定时任务（D10）、不提交真实原始数据或真实试刊 Markdown 入公仓；`src/domains/rmb_fx/` 20 个核心模块、既有脚本、依赖与 CI 零改动。

## 交付要求
1. 新增 `scripts/rmb_fx_build_monthly_report.py`（≤350 行）：6 步离线出刊流水线（归档哈希校验 → Canonical 临时批次 → 只读 Store → 快照总装冻结 → 输入哈希全链验真 → 渲染与成品验真）；禁止导入网络库、禁止调用 `select_as_of`；输出目录安全守卫；缺少 `--fx-calendar` 且未显式开启试刊开关时 Fail-Closed 为 `BUILD_FX_CALENDAR_MISSING`；试刊派生日历 basis 必须显式含 `placeholder`。
2. 新增纯离线单测 `tests/test_rmb_fx_monthly_report_pipeline.py`（无 `@pytest.fixture`）：AST 隔离、输出目录守卫、缺日历阻断、`flash` / `official` 端到端、缺 SAFE 阻断、脱敏与异常零泄露。
3. `official` 试刊使用真实 CFETS 指数、SAFE 结售汇（代客与全口径）、FRED US CPI、CFETS LPR（E 频阶梯）；无中债 10Y 时 `yield_store=None` 并如实披露 `YIELD_STORE_OMITTED`。
4. 仓外真实官网原件抓取并完成 `flash`、`official` 两次试刊；交付中仅提交脱敏 `build_summary_flash.json` 与 `build_summary_official.json`。

## 验收标准
- AC-1：源码与单测满足离线/AST/路径/日历 Fail-Closed 守卫，脚本 `check_redaction == []`。
- AC-2：定向测试全绿，规范追溯 12 passed 且 `suggest_appendix_updates == []`。
- AC-3：真实 `flash` / `official` 均 `exit_code=0`、`snapshot_status=ready`、`verified_inputs_ok=true`、`verified_render_ok=true`。
- AC-4：真实试刊启用 `derived_trial` 时来源分级如实为 `synthetic_fixture`，绝不冒充 `verifiable_source`。
- AC-5：不构成 D10 生产目录、镜像变更或定时调度授权。
