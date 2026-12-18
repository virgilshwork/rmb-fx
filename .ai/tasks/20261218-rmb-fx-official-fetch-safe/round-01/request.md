# Task D8b-2 请求：Python 标准库零依赖 `.xlsx` 解析 + SAFE 银行结售汇/涉外收付款真源实盘校准

- 任务 ID：`20261218-rmb-fx-official-fetch-safe`
- 基线：main `49f0ca74a8b23bc73cd3a61963ff06eaa8188bf1`（PR #24 合并提交）
- 分支：`feat/rmb-fx-d8b2-safe-real-origin` → main

## 授权边界
沿用已授权的公开官网白名单只读 HTTP GET，本轮仅扩展白名单至 `www.safe.gov.cn`；下载原件仅落仓外目录，不提交真实 `.xlsx`、HTML 或逐行明细入仓；不构成生产目录写入、凭据变更或 D9/D10 授权。

## 交付目标
1. 扩展 `scripts/rmb_fx_official_fetch.py`：加入 `www.safe.gov.cn`，新增银行结售汇与银行代客涉外收付款两个只读目标；仅从官方统计栏目页提取同域名 `.xlsx` 链接，最多一跳；旧版 `.xls`、403/429、挑战页或不可达一律 Fail-Closed；同步收口 D8b-1 S-1/S-2/S-3。
2. 在 `src/domains/rmb_fx/safe_adapter.py` 仅用 Python 标准库 `zipfile` + `xml.etree.ElementTree` 新增 `parse_safe_conversion_xlsx` 与 `parse_safe_crossborder_xlsx`，带 ZIP 炸弹/路径穿越/损坏包门禁，仅落原始双金额列并保留 `original_unit`、`conversion_basis`、`source_locator` 与三口径。
3. 在 `scripts/rmb_fx_real_origin_calibrate.py` 仅对 SAFE 指定 family/parser_format/OOXML media_type 放行受控 `.xlsx` 路由；非 SAFE `.xlsx` 仍命中二进制阻断；保持离线/零网络库/零报告层导入守卫。
4. 同步规范附录 A 与 §8.3；新增纯内存合成 `.xlsx` 单测，不提交二进制夹具，不改变既有 463 条断言与测试函数数。
5. 使用官网真实 SAFE 原件在冻结镜像内完成离线校准，如实记录 `PASS` / `PASS_WITH_EXPLAINED_ROUNDING` / `FAIL`、行数、硬勾稽、最大尾差、`replay["safe"]` 与哈希零改动。

## 验收标准
- AC-1：下载器白名单、单跳发现、`Content-Type`/正文嗅探、旧版 `.xls` Fail-Closed 与目录/年份守卫生效。
- AC-2：零依赖 `.xlsx` 解析通过 ZIP 安全门禁、正常解析与边界测试，仅输出原始双金额列。
- AC-3：校准器受控路由生效，非 SAFE `.xlsx` 仍被阻断，离线隔离守卫不变。
- AC-4：规范附录 A 同步，`test_rmb_fx_spec_traceability.py` 12 passed、`suggest_appendix_updates == []`。
- AC-5：真源 SAFE 银行结售汇实盘校准通过、涉外收付款 `.xls` 如实 Fail-Closed / 未验证；其余未实盘族保持未验证；无 D9/D10 授权。
