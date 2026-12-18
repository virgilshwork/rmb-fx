# Task D8b-1 请求：白名单官网只读下载器 + CFETS 与 US 10Y 首批真源实盘校准

- 任务 ID：`20261218-rmb-fx-official-fetch-cfets-us10y`
- 基线：main `56cce8643860a9362451591a43b554f69450dea8`
- 分支：`feat/rmb-fx-d8b1-cfets-us10y-real-origin` → main

## 授权边界
用户已明确授权对公开官方域名白名单（`home.treasury.gov`、`www.chinamoney.com.cn`）执行只读 HTTP GET 下载；产物仅落仓外只读归档目录，不提交真源原始字节入仓；不构成生产目录写入、凭据变更或 D9/D10 授权。

## 交付目标
1. 新增 `scripts/rmb_fx_official_fetch.py`：HTTPS + 双域白名单、重定向守卫、输出目录守卫、流式大小上限、反爬 Fail-Closed、自动生成 `d8-manifest-v1`。
2. 对 US Treasury 2026 Daily Par Yield Curve CSV 与 CFETS 官方历史 JSON 做只读抓取，并在 `--network none` + `:ro` 冻结镜像内完成真实原件校准。
3. US Treasury 宽表 10Y CSV 解析（`macro_adapter.py`）与 CFETS 官方历史 JSON 最小字段映射（`fx_adapter.py`）；只做真实原件触发的最小通用兼容。
4. 补齐离线单测、回归测试与规范附录 A 同步；保持既有测试断言零破坏。
5. 真源原件字节与逐行明细不入仓；仅提交脱敏聚合摘要与报告。

## 验收标准
- AC-1：下载器实现严格 HTTPS + 双域白名单 + 重定向/输出目录守卫 + 反爬 Fail-Closed + `d8-manifest-v1`，离线单测全过。
- AC-2：校准执行器保持零网络库导入、零报告层导入、只读不改原件，静态隔离守卫测试全过。
- AC-3：冻结镜像内使用仓外真实下载原件完成 US 10Y 与 CFETS 实盘校准，`hash_unchanged_all == True`，脱敏摘要 `check_redaction == []`。
- AC-4：适配器改动同步附录 A，`test_rmb_fx_spec_traceability.py` 12 passed、`suggest_appendix_updates == []`，既有断言零破坏、零新增依赖。
- AC-5：报告如实披露实盘结果与未实盘边界，双绿同 SHA 证据齐全。
