# Task D8b-2 报告：Python 标准库零依赖 `.xlsx` 解析 + SAFE 真源实盘校准

## 1. 基线、提交与双绿锚点
- `base_sha`：`49f0ca74a8b23bc73cd3a61963ff06eaa8188bf1`（PR #24 合并提交）。
- `impl_sha`：`698cce26db906b0c01f981f79f20ebd598d7895f`（Step 1：SAFE 下载目标、零依赖 XLSX 解析、受控校准路由与定向单测），GitHub Actions run **50322282856**，`completed / success`。
- `impl_sha_b`（最终代码/测试/规范）：`39495a3c67c9577817a0e5c811c6c2613a3f8a6d`，GitHub Actions run **50326914516**，`completed / success`。该提交 message 标题误写为 `Task D8b-3`，实际归属仍为 **Task D8b-2**（D8b-2 Step 1b 精修）。
- 本提交相对 `impl_sha_b` 的 `git diff --name-only` 仅含 `.ai/tasks/20261218-rmb-fx-official-fetch-safe/round-01/` 下 `request.md`、`report.md`、`calibration_summary.json`，零源码、测试或规范 diff。
- 受 Git SHA 自指约束，本报告提交自身的 `run_report` 由 PR #25 Checks 在推送后实时核验，不再二次追加提交。

## 2. 交付内容与 D8b-1 Suggestion 收口
- 下载器 `scripts/rmb_fx_official_fetch.py` 增加 `www.safe.gov.cn` 白名单及 `safe_conversion`、`safe_crossborder` 目标；从官方统计栏目页仅提取同域名 `.xlsx` 链接（最多一跳）；检测到旧版 `.xls` 立即 `FETCH_UNSUPPORTED_LEGACY_XLS`；流式 20 MiB 截断、空体/403/429/挑战页 Fail-Closed 保持。
- **S-1**：内置自包含 `scan_sensitive_text`，覆盖私网 IP、私有路径、邮箱、令牌、Bearer/私钥、废弃路径；移除对测试模块脱敏导入的运行时依赖与 3 关键词静默降级。
- **S-2**：按目标预期内容类型拦截 `text/html` 响应，并新增正文嗅探：非 HTML 目标若返回 `Content-Type: text/plain` 但正文为 `<html`/`<!doctype html`，命中挑战词则 `FETCH_BLOCKED_OR_CHALLENGE`，否则 `FETCH_UNEXPECTED_CONTENT_TYPE`。
- **S-3**：`--year` 限定 `2000..2100`；输出目录规范化并拦截仓库、`/data/canonical`、`/data/raw`；落盘前与 manifest 写入前均做路径逃逸/符号链接守卫。
- `src/domains/rmb_fx/safe_adapter.py` 新增标准库 `zipfile` + `xml.etree.ElementTree` 的 `.xlsx` 解析：
  - `parse_safe_conversion_xlsx`：解析 SAFE 银行结售汇月度时间序列（CNY/USD 两表），输出 `item=total` 的 `customer` / `bank_self` / `all` 三口径；
  - `parse_safe_crossborder_xlsx`：支持涉外收付款月度宽表收入/支出行配对及中文序号去除；
  - ZIP 安全门禁：条目数 ≤ 200、解压总字节 ≤ 50 MiB，流式读取按实际字节截断，不轻信 ZIP 头 `file_size`；拒绝绝对路径/`..` 路径穿越、损坏 ZIP、`DOCTYPE`/`ENTITY` 载荷；
  - 仅落原始双金额列，保留 `original_unit`、`conversion_basis`、`source_locator="xlsx:<sheet>:row=<N>"`；既有 CSV/JSON 解析函数与 `tolerance_mn=0.01` 默认阈值未改动。
- `scripts/rmb_fx_real_origin_calibrate.py` 仅对 `safe_conversion`+`safe_conversion_xlsx` 或 `safe_crossborder`+`safe_crossborder_xlsx` 且 OOXML media_type 的条目放行受控 `.xlsx`；非 SAFE `.xlsx` 仍命中 `CALIB_UNSUPPORTED_BINARY_FORMAT`；离线/零网络库/零报告层 AST 守卫不变。
- `docs/spec/unified_spec_v1_1.md` 同步附录 A 新增函数与全部 `safe_adapter.py` 行号，补充 §8.3 D8b-2 进展并收口 S-6 表述衔接。
- 单测全部在 `tmp_path` 纯内存动态构造 `.xlsx`，未提交二进制夹具；`tests/test_rmb_fx_real_origin_calibration.py` 保持严格 10 个测试函数。

## 3. SAFE 真源实盘结果（脱敏）
真原件仅保存于仓外只读归档目录；仓内仅提交脱敏聚合摘要 `calibration_summary.json`。

| 来源/目标 | 实盘情况 | 结果 |
|---|---|---|
| 银行结售汇 `safe_conversion` | 官方最新 `.xlsx` 成功只读获取，冻结镜像内校准 | `PASS_WITH_EXPLAINED_ROUNDING`；**1218 行**；`checked_groups=406`、`hard_pass_groups=405`；`max_abs_diff_mn≈1.0`（官方 `0.01 亿元` 舍入尾差，按 D8-3 解释，未放宽 `tolerance_mn=0.01` 硬阈值）；`replay["safe"]={"status":"PASS","tables_checked":1}`；`hash_unchanged_all=true` |
| 银行代客涉外收付款 `safe_crossborder` | 官方时间序列最新文件当前为旧版二进制 `.xls` | Fail-Closed：`FETCH_UNSUPPORTED_LEGACY_XLS`；未绕过、未伪造，实盘状态如实标 **未验证** |

- 校准总体：`overall_status == "PASS"`、`exit_code == 0`、`hash_unchanged_all == true`。
- `safe_conversion` 条目 `redistribution_allowed=false`，摘要 JSON/MD 不包含 `18162`、`14500` 等原文数值，均通过 `check_redaction == []`。
- 其他未实盘项（中国宏观、中债 10Y、官方交易日历、同刻在岸/离岸）保持 **未验证**；本轮不构成 D9 生产采集、D10 定时调度、生产目录或凭据变更授权。

## 4. 冻结镜像全量实测（`impl_sha_b`）
- `pytest tests/test_rmb_fx_spec_traceability.py -q`：**12 passed**，`suggest_appendix_updates == []`。
- `pytest tests/test_rmb_fx_official_fetch.py tests/test_rmb_fx_safe_adapter.py tests/test_rmb_fx_real_origin_calibration.py tests/test_rmb_fx_spec_traceability.py -q`：**55 passed**。
- `pytest tests/test_rmb_fx_*.py -q`：**447 passed in 662.96s**，`EXIT=0`。
- `pytest tests/ -q`：**472 passed in 655.93s**，`EXIT=0`。
- 以上均在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210` 内以 `--network none`、仓库只读挂载运行；既有 463 条断言零破坏。

## 5. AC-1 ~ AC-5 验收对照
- **AC-1（通过）**：SAFE 白名单、单跳栏目页链接提取、新旧格式 Fail-Closed、`Content-Type` 与正文嗅探、年份与目录守卫生效；`test_rmb_fx_official_fetch.py` 通过。
- **AC-2（通过）**：零依赖 `.xlsx` 解析正常解析与 ZIP 路径穿越/条目数/实际字节/损坏包/负金额/口径勾稽测试通过；仅落原始双金额列。
- **AC-3（通过）**：受控 SAFE `.xlsx` 路由生效，非 SAFE `.xlsx` 仍被阻断；既有 10 条校准测试与离线隔离守卫通过。
- **AC-4（通过）**：规范附录 A 行号同步，`test_rmb_fx_spec_traceability.py` 12 passed、`suggest_appendix_updates == []`；全部改动文件 `check_redaction == []`。
- **AC-5（通过）**：SAFE 银行结售汇真实 `.xlsx` 校准通过且涉外收付款 `.xls` 如实 Fail-Closed / 未验证；其余未实盘项保持未验证；无 D9/D10 授权声明。
