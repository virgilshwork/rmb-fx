# Task D9b 请求：月报出刊编排器完全体插槽补齐

- 任务 ID：`20261219-rmb-fx-pipeline-slots-complete`
- 基线：main `4de3ddb57be4ea2d91344269496db8b19ffe6fe1`（PR #27 合并提交）
- 分支：`feat/rmb-fx-d9b-pipeline-slots` → main

## 目标与授权边界
仅扩展纯离线编排器 `scripts/rmb_fx_build_monthly_report.py`，接线既有冻结能力，补齐双边汇率、10Y 利差、政策事件、多序列交易日历四类插槽；不改 20 个核心模块、既有脚本/依赖/CI/附录 A，不写生产目录或定时任务，不提交真实数据和真实试刊正文入公仓。

## 交付要求
1. `fx_bilateral`：读取全部 bilateral 归档并合并进 FX 批次/release；放开 FX 日历为全部 `RULES` 序列，优先 `--fx-calendar`、其次归档 `fx_calendar`，均强制 `require_verifiable=True`；仅试刊开关下按实际序列分别派生日历；`fx_series` 仅纳入实际有数据的序列并按标准顺序排列。
2. `yield_store`：新增 `--yield-calendar` 与归档 `yield_calendar`；解析 `yield_daily`（含 `us_treasury_wide_csv` 路由）；仅中美双边 10Y 与可核验债市日历同时具备时发布并启用，否则安全降级 omitted 并保留 `YIELD_STORE_OMITTED`。
3. `--policy-events`：`flash` 直接阻断；`official` 走既有冻结清单校验并传入快照，摘要记录哈希与条数；月份/哈希异常 Fail-Closed。
4. 纯离线端到端单测：满血 official（双边汇率、CFETS、SAFE、10Y 利差、宏观、政策事件，且全部来源为 `verifiable_source`）、单侧 10Y 降级、政策事件月份/哈希/flash 负向、双边汇率缺基期阻断；禁用 `@pytest.fixture`。
5. 仓外真实 2026-10 official 兼容复跑零退化；脚本 ≤460 行；全部改动文件 `check_redaction == []`。

## 验收标准
- AC-1：四类插槽按上述优先级、Fail-Closed 与安全降级规则工作。
- AC-2：定向测试与规范追溯全绿，规范附录 A 不变。
- AC-3：满血 official 渲染包含五大章节且无合成夹具警告。
- AC-4：真实官网复跑 `exit_code=0`、`yield_mode=omitted`、`policy_events_count=0`、输入验真与渲染验真均 true。
- AC-5：不构成 D10 生产或调度授权。
