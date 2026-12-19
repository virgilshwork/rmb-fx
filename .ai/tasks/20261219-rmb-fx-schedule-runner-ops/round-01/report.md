# Task D10 报告：幂等调度运行器、systemd 模板与运维手册（选项 A）

## 1. 基线与提交锚点
- `base_sha`：`39ba79bd40450d98cba7d705934b59f0335bd94b`（PR #28 合并提交）。
- `impl_sha`：`e269ab0934f14c124f43a99331682927f7f3fb95`（Step 1），CI run **50473695481**：`completed / success`。
- `impl_sha_b`（最终代码/测试/模板/规范）：`261b09d4e0d765beb437ae90f0ab4ae9f3f9f362`（Step 1b），CI run **50475996439**：`completed / success`。
- 本提交相对 `impl_sha_b` 的 `git diff --name-only` 仅含 `.ai/tasks/20261219-rmb-fx-schedule-runner-ops/round-01/` 下 3 份文档（`request.md`、`report.md`、`rehearsal_run_log.jsonl`），零源码/测试/模板/规范 diff；受 Git SHA 自指约束，本报告提交自身的 `run_report` 由 PR #29 Checks 实时核验，不再二次追加。

## 2. 交付物
- `scripts/rmb_fx_schedule_runner.py`（285 行，纯标准库）：工作根安全守卫、自包含脱敏扫描、Asia/Shanghai 自动上月、非阻塞排他文件锁、抓取/构建子进程编排、归档稳定内容指纹、幂等跳过、版本自动递增与防覆写、告警/日志/原子状态。
- `deploy/systemd/` 4 个模板：flash 每月 2 日 09:30、official 每月 18 日 09:30（Asia/Shanghai），均 `Persistent=true`、`RandomizedDelaySec=10m`；使用 `<REPO_DIR>`、`<WORK_ROOT>`、`<SERVICE_USER>`、`<FX_CALENDAR_CSV>` 占位符，并显式设置 `Environment=PYTHONPATH=<REPO_DIR>`。
- `docs/ops/d10_production_runbook.md`：目录权限与隔离、模板替换与启停、首次试跑与日志/告警、幂等与修订升版、年度日历和可选源维护、故障码与安全回滚。
- `tests/test_rmb_fx_schedule_runner.py`：9 条纯离线用例（无 `@pytest.fixture`），覆盖 AST/脱敏、工作根与跨年月份、v1 成功、同指纹跳过、归档修订升版、锁冲突、失败脱敏、无 `PYTHONPATH` 非仓库 cwd、强制升版保留 v1。
- 规范 `docs/spec/unified_spec_v1_1.md` 仅 §8.3 增补一行 D10 进展；附录 A 与 20 个核心模块及既有脚本零改动。

### Step 1b 精修
- 子进程统一注入前置 `<REPO>` 的 `PYTHONPATH`，并显式 `cwd=<REPO>`，修复真实 systemd 无 `PYTHONPATH` 时无法导入 `src` 的问题；两个 service 模板同步增加 `Environment=PYTHONPATH=<REPO_DIR>`。
- 锁释放改用 `locked` 标志；`_atomic_write` 临时文件加入 PID 防并发竞争；`main()` 增加兜底异常返回脱敏 `SCHED_INTERNAL_ERROR`。
- 定向测试：`test_rmb_fx_schedule_runner.py` + `test_rmb_fx_spec_traceability.py` 共 **21 passed**（规范追溯 12 passed）。

## 3. 仓外真实官网三连演练（`--network none` + `:ro`，`2026-10 official`）
- 归档稳定指纹：`d5a228c0b06c9ba6e82688dd8050b69a005b7414206cdf80167aa7d1805da6a8`。
- 第 1 次：`PASS`、`exit_code=0`、`v1`；`snapshot_manifest_sha256=b4acf9043c749f581138bcc415d6c7860c5c4e824790d83885ac1255e4c1310c`，`render_sha256=72192ad60f291566f23ecf0c25b102c2728a923aa488d7e4f033e6552d5c966e`。
- 第 2 次：`SKIPPED_IDEMPOTENT`、`exit_code=0`、`v1`，未创建 `v2`。
- 第 3 次（`--force-new-version`）：`PASS`、`exit_code=0`、`v2`；`snapshot_manifest_sha256=26a0e9942f3d589a8ce7593370ae033332a90c1617d112f3e1997076c568bdf2`，`render_sha256=e84c8d8b345df6885a0fc09c5e5e4edb4e6ffaba6ae83b82dda4ac8fd92a49e1`。
- `v1` 目录全量文件哈希在升版前后完全一致；状态推进 `latest_version=2`、`published_versions=[1,2]`；运行日志 3 行，日志与状态均 `check_redaction == []`。
- 真实归档原件只读消费、零改动；真实渲染正文仅留仓外；未触碰任何生产目录、未安装/启用 systemd timer、未重建镜像或配置调度。

## 4. 冻结镜像全量实测（`impl_sha_b`）
- `tests/test_rmb_fx_*.py`：**474 passed in 685.90s**，`EXIT=0`。
- `tests/`：**499 passed in 676.63s**，`EXIT=0`。
- 全部在冻结镜像内以 `--network none`、仓库 `:ro` 运行；全部新增文档与演练日志 `check_redaction == []`。
