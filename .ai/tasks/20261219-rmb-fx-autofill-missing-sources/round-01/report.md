# Task D11 验收报告

## 1. 基线与 CI 锚点

- 任务分支：`feat/rmb-fx-d11-autofill-missing-sources`（PR #30）
- `impl_sha_c`：`7988f20008dcc9efee092e58a2bd1fa855516b02`
- `run_impl_c`：`50492064398`（completed / success）
- 本轮 Step 2 未修改任何代码、测试、规范或 `requirements.txt`；相对于 `impl_sha_c`，仅新增本任务交接目录的 3 份文档。

## 2. 冻结候选镜像与全量测试

- 基于 `requirements.txt` 新增的 `xlrd>=2.0,<3.0`，在原有冻结镜像之上构建独立候选镜像标签，未覆盖生产镜像；镜像内 `xlrd` 可导入。
- 测试在 `--network none`、仓库只读挂载、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1` 下运行。
- 实测结果：
  - `pytest tests/test_rmb_fx_spec_traceability.py -q`：**12 passed**，`suggest_appendix_updates == []`
  - 定向回归组合：**108 passed**（64.00s）
  - `pytest tests/test_rmb_fx_*.py -q`：**479 passed**（617.00s）
  - `pytest tests/ -q`：**504 passed**（613.61s）
- 测试文件无 `@pytest.fixture`；`real_origin_calibration` 保持 10 个 `test_d8_calib_*` 函数；全部改动文件 `check_redaction == []`。

## 3. 仓外真实 2026-11 official 实盘结果

- 运行方式：真实官网只读抓取 + 离线校准 + 离线出刊，显式启用 `--allow-derived-calendar-for-trial`；所有真实归档与渲染正文仅留在仓外。
- 总体：`exit_code=0`、`status=PASS`、`snapshot_status=ready`、`verified_inputs_ok=true`、`verified_render_ok=true`、`advisories=[]`。
- SAFE 涉外收付款 `.xls`：官网下载成功，`xlrd` 解析出 **406 条**月度双边记录（人民币/美元、代客口径），离线校准通过，渲染月报 §2 已呈现银行代客涉外收付款表格。
- 中债 10Y HTML：下载并解析成功（**239 个**日频观测点）；美债 10Y CSV 解析成功。渲染月报 §4.1 已从 `YIELD_STORE_OMITTED` 升级为实算中美 10Y 利差并输出 `bp`；`yield_mode=enabled`、`yield_calendar_mode=derived_trial`。利差仅在同一真实共同观测日计算，不跨日拼值。
- `fred_fed_upper`：本轮未落盘可用归档，未计为成功，也未取得成功率/行数结论；报告中的缺失按既有门禁如实披露。
- `cfets_usd_cny`：16:30 CST 公开、免反爬、可核验直源未确认，未接入，仍保持 `FETCH_UNVERIFIED_SOURCE`；绝未使用 9:15 中间价冒充 16:30 收盘价。
- 脱敏摘要（`build_summary_official.json` 同源）：
  - `snapshot_manifest_sha256`：`09da3be2dc9b42be7c900748e766570c031742411de3ed7377bf198e430c4ea8`
  - `render_sha256`：`7675675d1b11e68d40a0c4affd675e82a7016f87875d6fc44b0ad7eb1a2a2557`
  - `markdown_sha256`：`fc04c4cbf3c9fea1aeb1283fb21358308d4907a1f4802e15ec0b158d6edb7580`
  - `checklist_sha256`：`89d95cd69c84e356bc5cc90fe4d18db24b6bcc3de7f68205bc36fb9e4f0a0a76`

## 4. 边界披露

- 未触碰生产目录、未启用宿主机 systemd/cron、未重建生产镜像、未提交真实官网原件或受限月报正文。
- 规范附录 A 已同步新增函数与行号；核心冻结模块除允许的 `safe_adapter.py`、`macro_adapter.py` 外零改动。
- CI 自指限制：本报告提交自身的 `run_report` 将在推送后由 GitHub Checks 实时核验，不再追加提交；`report_sha` 以该最终提交为准。
