# Task D12 验收报告

## 1. 基线与 CI 锚点

- 任务分支：`feat/rmb-fx-d12-nyfed-effr-upper`（PR #31）
- 基线：`main` @ `ceb5832e0a0dc67afa5d4d139344e00553fc5204`
- `impl_sha`：`81d0df3bf6e552bb7a181a9d8a797b2bfecb04f4`
- `run_impl`：`50509318646`（completed / success）
- Step 2 未修改代码、测试、规范或 `requirements.txt`；相对于 `impl_sha` 仅新增本任务交接目录的 3 份文档。

## 2. 冻结核验环境与全量测试

测试在含 `xlrd` 的冻结候选镜像内执行，条件为 `--network none`、仓库只读挂载、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`。

- `pytest tests/test_rmb_fx_spec_traceability.py -q`：**12 passed**，`suggest_appendix_updates == []`
- 本轮定向回归组合：**85 passed**
- `pytest tests/test_rmb_fx_*.py -q`：**482 passed**，`EXIT=0`
- `pytest tests/ -q`：**507 passed**，`EXIT=0`
- 改动文件 `check_redaction == []`；测试无 `@pytest.fixture`；`real_origin_calibration` 保持 10 个测试函数。

## 3. 仓外真实 2026-11 official 实盘结果

- 运行方式：真实官网只读抓取 + 离线校准 + 离线出刊，显式启用 `--allow-derived-calendar-for-trial`；真实归档与渲染正文均仅留在仓外。
- 总结果：`status=PASS`、`exit_code=0`、`verified_inputs_ok=true`、`verified_render_ok=true`、`advisories=[]`。
- `nyfed_fed_upper`：从纽约联储官网下载成功，解析出 **492 条** EFFR 有效观测；离线校准通过。
- 渲染月报 §4.2「政策利率阶梯（E 频，按生效日）」同时呈现 `us_fed_funds_upper`、`cn_lpr_1y`、`cn_lpr_5y`。
- 同期 §2 SAFE 涉外收付款 `.xls` 与 §4.1 中美 10Y 利差（`yield_mode=enabled`、`yield_calendar_mode=derived_trial`、输出 `bp`）均保持正常产出。
- `cfets_usd_cny` 仍为 `FETCH_UNVERIFIED_SOURCE`，未使用 9:15 中间价冒充 16:30 收盘价。
- 脱敏摘要：`snapshot_manifest_sha256=4f11297b39c252304d3a34a3c9b862ffc9a0f33e388a83239796e17a45072e31`，`render_sha256=f7b143f7bf948941835c1c5597c835622e83c258a3052a3aba087a5012d31b99`，`markdown_sha256=82b5fa3d9fda6d3b5b218189ff61f240b972c378c67cf86375cc14bc9bdf7364`。

## 4. 边界披露

- 未触碰生产目录、未重建生产镜像、未启用宿主机定时任务、未向公仓提交真实官网原件或受限月报正文。
- 规范附录 A 已同步 `parse_nyfed_effr_json` 行号；核心模块仅改动授权的 `macro_adapter.py`。
- CI 自指限制：本报告提交自身的 `run_report` 将在推送后由 GitHub Checks 实时核验，不再追加提交；最终 `report_sha` 以该提交为准。
