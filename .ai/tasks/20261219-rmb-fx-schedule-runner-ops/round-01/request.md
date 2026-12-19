# Task D10 请求：生产级幂等调度运行器、systemd 模板与运维手册（选项 A）

- 任务 ID：`20261219-rmb-fx-schedule-runner-ops`
- 基线：main `39ba79bd40450d98cba7d705934b59f0335bd94b`
- 分支：`feat/rmb-fx-d10-schedule-runner-ops`

## 目标与授权边界
仅交付纯标准库幂等调度运行器、脱敏 systemd 模板、部署运维手册与离线单测，并在仓外目录演练；不触碰生产目录、不安装或启用 systemd timer、不重建镜像、不提交真实数据或私有路径/凭据。

## 交付要求
1. `scripts/rmb_fx_schedule_runner.py`（≤320 行，零网络库）：工作根安全守卫、自包含脱敏扫描、Asia/Shanghai 自动上月、非阻塞文件锁、阶段 1 抓取/阶段 2 构建子进程、归档内容指纹、幂等跳过、自动版本递增且拒绝覆写、失败告警与原子状态更新。
2. `deploy/systemd/` 4 个模板：flash 每月 2 日 09:30、official 每月 18 日 09:30（Asia/Shanghai），`Persistent=true`、`RandomizedDelaySec=10m`，统一占位符与 `Environment=PYTHONPATH=<REPO_DIR>`。
3. `docs/ops/d10_production_runbook.md`：目录权限、模板启用/停用、首次试跑、日志告警、幂等与升版、年度日历维护、故障码与安全回滚。
4. 纯离线单测（无 `@pytest.fixture`）：AST/脱敏、工作根与跨年月份、v1 成功、同指纹跳过、修订或强制升版、锁冲突、构建失败、无 `PYTHONPATH` 非仓库工作目录、强制升版保留 v1。
5. 仓外真实官网 `2026-10 official` 三连演练：`v1 PASS` → `SKIPPED_IDEMPOTENT` → `--force-new-version` 的 `v2 PASS`，`v1` 字节哈希不变；日志与状态脱敏。

## 验收标准
- AC-1：运行器在真实 systemd 环境（无 `PYTHONPATH`、非仓库 cwd）仍能通过子进程完成出刊。
- AC-2：幂等跳过、指纹修订或强制升版、版本目录防覆写、锁冲突、失败不推进状态均符合 Fail-Closed。
- AC-3：所有改动文件与演练日志/状态 `check_redaction == []`。
- AC-4：不构成任何生产目录、镜像或定时任务变更。
