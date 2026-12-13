# 复审意见：20261211-rmbfx-t3-001（小修 + 回归后隔离提交）

整体复审确认 T1 + T2 + T3 业务链条与硬约束（不碰生产、不重建镜像、不接 `reports.py`、不混入 D6/D7）全部合规；在逐行检查 `artifacts/t3_changes.patch` 后发现 2 处细节缺陷及 1 处入参归一化遗漏，请按以下要求补修、重跑全量回归，通过后仅在隔离 clone 内执行阶段性 `git commit` 并覆盖更新 `report.md`。

## 需补修项（仅改 `src/domains/rmb_fx/fx_monthly.py`）

1. **修复 `FxStore.provenance_table()` 对非 `CALENDAR_UNCOVERED` 的 `ViewError` 直接重抛导致 `flash_report` 崩溃的问题**
   - 位置：`src/domains/rmb_fx/fx_monthly.py` → `FxStore.provenance_table()`（原 `t3_changes.patch` 第 274–281 行 `except ViewError as exc: if exc.code != CODE_CALENDAR_UNCOVERED: raise`）。
   - 要求：
     - 仅对参数/配置错误 `AS_OF_NAIVE`、`UNKNOWN_SERIES` 继续直接 `raise`；
     - 对数据/口径阻断类 `ViewError`（如 `CODE_CALENDAR_UNCOVERED`、`CODE_FX_BASIS_MISMATCH`、`FX_AVAILABLE_AT_AMBIGUOUS`、`CODE_OBSERVATION_MISSING`）：不再重抛中断，而是记录 `state = "uncovered"`（若为 `CALENDAR_UNCOVERED`）或 `f"blocked:{exc.code}"`（同时可保留 `release_id=None`、`meta=None`），保守归入 `"synthetic_fixture"` 栏。
     - 目的：保证在单行存在 `FX_BASIS_MISMATCH`（例如错配 `time_basis`）或 `FX_AVAILABLE_AT_AMBIGUOUS` 时，`flash_report(..., raise_on_block=False)` 能完整返回 `{"flash_status": "blocked", "conclusion": None, "blockers": [...], "provenance": ...}`，而不是在生成 `provenance` 时抛异常崩溃。

2. **补齐 `fx_monthly.__all__` 导出清单**
   - 位置：`src/domains/rmb_fx/fx_monthly.py` 末尾 `__all__`。
   - 要求：补入 `classify_provenance` 以及 5 个 T3 新增错误码常量：`CODE_BASE_OBSERVATION_MISSING`、`CODE_OBSERVATION_WITHDRAWN`、`CODE_OBSERVATION_SUPPRESSED`、`CODE_BASE_VALUE_ZERO`、`CODE_FLASH_BLOCKED`。

3. **顺带修复 `base_month` 非月初日期入参归一化**
   - 位置：`src/domains/rmb_fx/fx_monthly.py` → `FxStore.compute_mom()` 与 `FxStore.flash_report()`。
   - 要求：若调用方显式传入非月初的 `base_month`（如 `date(2026, 9, 20)`），统一通过 `month_window(base_month).period_start` 归一化为月初（如 `2026-09-01`），避免返回结构中的 `"base_month"` 出现非月初日期。

## 需补充测试（`tests/test_rmb_fx_fx_monthly.py`，不放宽既有 21 条用例）

1. **`test_flash_report_blocks_cleanly_on_single_row_basis_mismatch_and_ambiguous`**：
   - 构造场景 (a)：`USDCNY` 10 月行携带 `"17:00 HKT closing"`（触发 `FX_BASIS_MISMATCH`），调用 `store.flash_report([USDCNY], OCT, as_of=at)` **不抛异常**，断言 `flash_status == "blocked"`、`conclusion is None`、`blockers[0]["code"] == "FX_BASIS_MISMATCH"`，且 `provenance["synthetic_fixture"]` 完整返回；`raise_on_block=True` 抛 `FLASH_BLOCKED`。
   - 构造场景 (b)：`USDCNY` 10 月出现同刻冲突候选（触发 `FX_AVAILABLE_AT_AMBIGUOUS`），调用 `store.flash_report([USDCNY], OCT, as_of=at)` 同样正常返回 `flash_status == "blocked"`、`conclusion is None`、`blockers[0]["code"] == "FX_AVAILABLE_AT_AMBIGUOUS"`。
2. **`test_exports_and_non_first_day_base_month_normalized`**：
   - 断言 `fx_monthly.__all__` 包含 `classify_provenance` 及全部 8 个 `CODE_*` 常量；
   - 断言 `store.compute_mom(USDCNY, date(2026, 10, 15), base_month=date(2026, 9, 20), as_of=at)` 返回 `report_month == "2026-10-01"`、`base_month == "2026-09-01"` 且 `mom_status == "ok"`。

## 回归、负向对照与隔离提交要求

1. **先做负向对照**：确认上述新增 2 条用例在补修前确实失败（`provenance_table` 重抛 `FX_BASIS_MISMATCH`/`FX_AVAILABLE_AT_AMBIGUOUS` 致 `flash_report` 崩溃；`__all__` 缺导出）。
2. **全量回归**：应用补修后在冻结容器内（`-e PYTHONPATH=/workspace`）运行：
   `pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py`
   要求 15 个文件（原有 191 条 + 本次新增 2 条 = 193 条）全部通过（0 failed、0 skipped），并输出分文件计数。
3. **隔离提交（仅在确认上述测试全绿后执行）**：
   - 仅在隔离 clone `<HOME>` 当前分支 `feat/rmb-fx-parquet-batches` 上，先核对 `git status` 仅包含 `src/domains/rmb_fx/fx_monthly.py`、`src/domains/rmb_fx/gates.py`、`tests/test_rmb_fx_fx_monthly.py`、`tests/test_rmb_fx_gates_strict.py` 4 个文件；
   - `git add` 这 4 个文件并 `git commit`（不修改生产目录 `<APP_CONFIG>`、不 merge、不 push、不重建镜像、不接 `reports.py`）。
4. **回写 `report.md`**：记录补修内容、负向对照输出、193 条全量回归与分文件计数、保留来源分级分栏表，以及隔离 clone 新生成的 commit SHA 与 `git status -sb` 输出。