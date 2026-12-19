# RMB-FX 月报生产调度部署手册（Task D10）

> 本手册与 `deploy/systemd/` 模板仅交付代码、配置模板与操作步骤；执行人须在变更窗口自行完成占位符替换、启用与回滚。不要在生产目录存放真实原始数据或凭据。

## 1. 宿主机目录规划与权限边界

- `<REPO_DIR>`：只读代码检出目录；调度器只执行仓库内脚本，不向仓库写入状态。
- `<WORK_ROOT>`：独立可写运行根，建议置于仓外专用数据盘，例如 `<WORK_ROOT>/{archives,runs,state,locks,logs,alerts}`。
- `<WORK_ROOT>` 不得位于 `<REPO_DIR>` 内部，也不得指向 `/data/canonical`、`/data/raw` 或其子目录；运行器会以 `SCHED_WORK_ROOT_FORBIDDEN` 拒绝。
- 官方归档原件只读消费；`archives/` 可按月保留，`runs/<kind>/<YYYY-MM>/vN/` 为不可变发布目录，禁止手工覆写历史版本。
- 运行账号 `<SERVICE_USER>` 仅授予 `<WORK_ROOT>` 写权限和 `<REPO_DIR>` 读权限；原始官网文件不得进入业务 canonical 目录。
- 手工提供的日历、政策事件与可选源文件建议放在只读目录，通过 CLI 参数或占位符传入。

## 2. systemd 模板替换与启用/停用/状态

复制模板到宿主机 systemd 目录前，先将 `<REPO_DIR>`、`<WORK_ROOT>`、`<SERVICE_USER>`、`<FX_CALENDAR_CSV>` 全部替换为实际值：

```sh
systemctl daemon-reload
systemctl enable --now rmb-fx-flash.timer rmb-fx-official.timer
systemctl list-timers 'rmb-fx-*'
systemctl status rmb-fx-flash.service rmb-fx-official.service
journalctl -u rmb-fx-flash.service -u rmb-fx-official.service -n 100 --no-pager
```

停用与回滚：

```sh
systemctl disable --now rmb-fx-flash.timer rmb-fx-official.timer
```

- flash 定时：每月 2 日 09:30（Asia/Shanghai）出上月速览；official 定时：每月 18 日 09:30 出上月正式版（等待 SAFE 月中公布）。
- 两个 timer 均配置 `Persistent=true` 与 `RandomizedDelaySec=10m`。
- 修改模板后必须重新执行 `systemctl daemon-reload`；禁止直接编辑已生成的 `runs/` 目录。

## 3. 首次试跑、日志与告警检查

1. 离线演练（不联网）：指定既存归档目录，输出落在独立 `<WORK_ROOT>`：

```sh
python3 <REPO_DIR>/scripts/rmb_fx_schedule_runner.py \
  --work-root <WORK_ROOT> --existing-archive <ARCHIVE_DIR> \
  --report-month <YYYY-MM> --report-kind official --allow-derived-calendar-for-trial
```

2. 真网试跑：省略 `--existing-archive`，由运行器子进程调用既有官方抓取器，归档写入 `<WORK_ROOT>/archives/<YYYY-MM>/<run_id>/`。

3. 检查结果：

```sh
tail -n 20 <WORK_ROOT>/logs/run_log.jsonl
cat <WORK_ROOT>/state/official-<YYYY-MM>.json
cat <WORK_ROOT>/alerts/latest_alert.json
ls -l <WORK_ROOT>/runs/official/<YYYY-MM>/v1/
```

- `run_log.jsonl` 每行一个脱敏 JSON，状态为 `PASS`、`SKIPPED_IDEMPOTENT` 或 `ERROR`。
- 失败时查看 `alerts/latest_alert.json` 中的 `code`；告警与日志不包含原始异常堆栈或宿主机私有绝对路径。

## 4. 幂等跳过与官方数据修订自动升版

- 运行器读取 `<WORK_ROOT>/state/<kind>-<YYYY-MM>.json`，并以归档清单中 `(artifact_id, family, raw_sha256)` 排序后的规范 JSON SHA-256 作为稳定指纹。
- 同一指纹、上版 `build_summary.json` 存在且未传 `--force-new-version` 时，返回 `SKIPPED_IDEMPOTENT`、退出码 0，不创建新版本目录。
- 官方数据修订导致任何原件哈希变化，或显式 `--force-new-version` 时，分配 `vN+1` 的独立目录；若目标目录已存在则 `SCHED_VERSION_DIR_EXISTS` 拒绝覆写。
- 仅当构建摘要 `status=PASS`、`verified_inputs_ok=true`、`verified_render_ok=true` 时，状态文件通过临时文件 + 原子替换推进；失败不推进版本。

## 5. 年度维护与可选源

- 每年更新官方交易日历文件 `<FX_CALENDAR_CSV>`（如 `cal-cfets-YYYY`），使来源分级从试刊占位回到可核验口径；在未取得官方可核验日历前，仅试运行环境可显式使用 `--allow-derived-calendar-for-trial`。
- 手工增补双边汇率 CSV/JSON 时，保持字段规范并加入归档 `manifest.json`；其中 `family` 使用 `fx_bilateral`，由编排器自动纳入 §1.1。
- 手工增补中债 10Y 日频归档时，`family` 使用 `yield_daily`，并提供可核验的 `yield_calendar` 或 `--yield-calendar`；中美两侧齐全才会启用利差。
- 政策事件清单仅允许 `official` 绑定：提供 `--policy-events`（文件或目录），清单月份必须匹配报告月份且 `manifest_sha256` 自洽；`flash` 传入会直接阻断。
- 不使用占位数据冒充可核验来源；任何缺失源在快照中沿用冻结门禁披露或阻断。

## 6. 常见故障码与安全回滚

- `SCHED_LOCK_BUSY`：同 `kind + YYYY-MM` 已有运行中进程；等待其结束，不要手工删除锁文件。
- `SCHED_VERSION_DIR_EXISTS`：目标版本目录已存在；检查状态文件或改用新版本流程，禁止覆盖历史。
- `SCHED_FETCH_FAILED`：子进程未产出 `manifest.json`；检查官方站点状态、白名单目标与网络。
- `FETCH_BLOCKED_OR_CHALLENGE`：官网拦截或挑战页；保持 Fail-Closed，禁止绕过反爬。
- `BUILD_FX_CALENDAR_MISSING`：未提供 `--fx-calendar` 且未显式允许试刊派生日历；补官方日历或仅在试跑中启用开关。
- `SCHED_WORK_ROOT_FORBIDDEN`：工作根位于仓库或受保护目录；改到独立仓外目录。
- 其他构建阻断（如 `BUILD_SAFE_MISSING`、`YIELD_STORE_OMITTED` 披露）以 `build_summary.json` 和告警码为准。
- 安全回滚：先 `systemctl disable --now` 停 timer，保留全部 `runs/` 历史快照与 `state/`；不要修改已发布目录，如需重新出刊由运行器递增新版本。
- 本运行器只读消费归档并通过子进程调用既有脚本，不直接联网；如出现异常，优先隔离 `<WORK_ROOT>`、保留日志，再按上述故障码排查。
