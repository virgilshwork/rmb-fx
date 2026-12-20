# Task D13 验收报告

## 1. 基线与 CI 锚点

- 任务分支：`feat/rmb-fx-d13-html-report-renderer`（PR #32）
- 基线：`main` @ `3ea0706752934d16a055d0e17fb18578782c5bd1`
- `impl_sha_c`：`c8ddad4ad34631cff417762f9cee85991f623bfb`
- `run_impl_c`：`50578720103`（completed / success）
- `fix_sha`：`be8f5d853411284022ce136e2638157aed4bedf2`（agy 复核后修复敏感扫描与符号链接门禁）
- Step 2 取证后按 agy 复核意见追加修复提交 `fix_sha`；交接文档同步记录整改。

## 2. 全量实测

在含 `xlrd` 的冻结候选镜像内执行（`--network none`、仓库只读挂载、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`）：

- `tests/test_rmb_fx_spec_traceability.py`：**12 passed**，`suggest_appendix_updates == []`
- 定向组合（HTML 渲染器、编排器、调度器、规范追溯）：**47 passed**
- `tests/test_rmb_fx_*.py`：**492 passed**，`EXIT=0`
- `tests/`：**517 passed**，`EXIT=0`
- `src/domains/rmb_fx/` 与 `requirements.txt` 零改动

## 3. 仓外只读快照渲染核验（2026-11 生产快照）

- 输出到仓外临时文件，不写生产目录、不提交 HTML 入仓；`status=PASS`
- `html_sha256=db73c5dc7cbcdba5df82ad87c34a916175cd852d56a94bfd5f34e4bfd790309d`
- `snapshot_manifest_sha256=befa0c3b1bd27e78ae1584f21bd6f1f2073b6e700432aaaedd4d671fcaa129fa`
- 实际正文呈现：CFETS 环比 **+1.47%**、SAFE **主体**标签与 **5,968.85** 亿元、中美 10Y 利差 **-334.60 bp**、美国 CPI **337.20** 与 **已公布**、三条政策利率、**7** 个输入批次
- 零外部 `<script src="http...">` / `<link href="http...">` 引用；产物 `check_redaction == []`

## 4. 边界与 CI 自指限制

- 只读呈现，不修改 20 个核心模块、不重算金融公式；渲染器仅调用 `load_report_snapshot` 读取已验真快照。
- 未触碰 `/data/canonical`、`/data/raw` 或生产目录；未提交真实快照、原始数据或 HTML 成品。
- 本报告提交自身的 `run_report` 由推送后的 GitHub Checks 实时核验；不再追加提交，最终 `report_sha` 以该文档提交为准。

## 5. 本地 agy 复核整改

首轮 agy 只读终审 FAIL（Must-Fix 2）：敏感扫描正则漏报 GitHub PAT、误报公网 URL/home 路径、私网 IP 缺段；以及提前 `.resolve()` 绕过快照符号链接/暂存目录拒读门禁。已按 `rmb_fx_build_monthly_report.py` 同口径修复 `_scan_unsafe`（并覆盖 HTML 标签/URI/Windows 路径边界），原始未解析路径传入 `load_report_snapshot`，并补充正反边界与符号链接拒读单测（47 passed）；修复后全量回归 `tests/test_rmb_fx_*.py` 492 passed、`tests/` 517 passed。
