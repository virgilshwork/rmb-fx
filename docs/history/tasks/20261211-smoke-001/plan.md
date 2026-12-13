# 冒烟任务 20261211-smoke-001

目标：验证 plan → 执行 → report → 回读 的闭环与权限隔离。

## P1 写一个产物文件
命令：`echo hello-agent-loop > artifacts/p1.txt`
期望：文件存在且内容为 hello-agent-loop

## P2 记录执行时刻
命令：`date -Iseconds` 写入 artifacts/p2.txt
期望：ISO-8601 且带时区偏移

## P3 计算 P1 产物哈希
命令：`sha256sum artifacts/p1.txt`
期望：64 位十六进制，写入 artifacts/p3.sha256

## 验收
P1..P3 三项均产出文件且内容符合期望；report.md 记录每项实际输出。

## 禁区
不碰 <APP_CONFIG> docker 容器、任何生产目录。

## 失败处理
任一步失败即停，写 blocked 并保留已生成产物，不回滚（本任务无副作用）。

## 依赖
仅本机 shell 与 coreutils；无需凭据、无需网络。
