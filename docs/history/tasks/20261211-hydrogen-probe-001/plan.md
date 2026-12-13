# 20261211-hydrogen-probe-001

目标：验证 Hydrogen 在 SMB 挂载点上的写入与原子改名能力

## P1 列目录
命令：`dir S:\tasks`（或 `ls`）
期望：输出任务目录名称列表

## P2 记录时刻
命令：`date -Iseconds`
期望：输出当前时间（ISO-8601 带时区偏移），形如 2026-12-11T22:05:00+08:00

## 验收
两个文件/输出都存在，且 plan.md 存在时目录里没有 plan.md.tmp 残留

## 禁区
不写 report.md、state.json、artifacts/

## 失败处理
任一步失败即停止，不做替代尝试

## 依赖
仅本地文件系统写入权限
