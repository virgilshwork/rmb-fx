# rmb_fx Phase 1a 隔离验收签收报告

**项目**：finance-data / rmb_fx（人民币汇率月末值）
**轮次**：T1 日历覆盖门禁 · T2 选版顺序与口径校验 · T3 基期/环比/Flash 与来源分级
**提交**：`1137b85`（父 `dbb95eb`，分支 `feat/rmb-fx-parquet-batches`）
**执行**：Hermes @ <LAN_HOST>（隔离 clone `<HOME>`）
**方案方**：Gemini 4 Hydrogen @ Antigravity（经 `S:\tasks\` 共享目录交接）
**测试环境**：冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`，`--network none` + 源码只读挂载
**日期**：2026-12-11

---

## 一、结论

三块验收目标全部闭环，**193 条 rmb_fx 测试全绿（0 failed / 0 skipped）**，方案方复核后签收（`feedback.md` 哈希 `9eb4d78f…`），选择 A：收尾，不再发起新任务。

本轮全程遵守边界：**未改生产目录、未重建镜像、未接 `reports.py`/调度、未挂生产数据、未部署**。

---

## 二、交付范围与实测结果

### T1 日历覆盖门禁
- `expected_observation()` 由 `min..max` 改为**区间合并**（`next_start <= cur_end + 1d`），同月断档即 `CALENDAR_UNCOVERED`
- `OBSERVATION_MISSING` 与 `CALENDAR_UNCOVERED` 严格分离，缺报价不回填前一交易日、不借另一市场
- 取证：`pytest_full.txt`（182 passed）、`pytest_negative_control.txt`（4 failed / 9 passed）

### T2 候选筛选顺序与序列口径
- `get()` 改为**先定观测日、再按时点选版**；同刻载荷比较扩为 7 个业务字段（含 `instrument_kind`）
- 行级门禁：`index_level` 不得携带 `time_basis`（`FX_KIND_CONFLICT`）
- 视图层 `_validate_series_basis` + `check_fx_comparable`（`FX_BASIS_MISMATCH`），不倒数、不改写原值
- 取证：`pytest_full.txt`（187 passed）、`pytest_negative_control.txt`（4 failed / 29 passed）

### T3 基期 / 环比 / Flash / 来源分级
- `compute_mom()`：自算环比 `computed:fx.price_month_end` 与官方 `official:cfets.announcement` **分字段分来源**
- 阻断优先级：基期缺 → 当期缺 → 撤回 → 屏蔽 → 口径/方向 → 非有限 → 基期 0；一律不补零、不借值
- `flash_report()`：任一依赖序列被阻断即整份结论阻断，`conclusion` 为 `None`，`raise_on_block` 抛 `FLASH_BLOCKED`
- `provenance_table()`：合成夹具 vs 可核对来源两栏分列
- 取证：`pytest_full_after_fix.txt`（193 passed）、`pytest_negative_control.txt`（4 failed / 17 passed）

---

## 三、测试计数（终态）

| 测试文件 | 通过数 |
|---|---|
| test_rmb_fx_batch1_fixes.py | 11 |
| test_rmb_fx_contracts.py | 6 |
| test_rmb_fx_fx_monthly.py | 23 |
| test_rmb_fx_gates.py | 18 |
| test_rmb_fx_gates_strict.py | 16 |
| test_rmb_fx_monthly.py | 13 |
| test_rmb_fx_parquet.py | 9 |
| test_rmb_fx_parquet_contract.py | 12 |
| test_rmb_fx_parquet_coverage.py | 20 |
| test_rmb_fx_parquet_replay.py | 14 |
| test_rmb_fx_publish.py | 11 |
| test_rmb_fx_safe_monthly.py | 10 |
| test_rmb_fx_selection.py | 6 |
| test_rmb_fx_versioning.py | 8 |
| test_rmb_fx_view.py | 16 |
| **合计** | **193** |

演进：`182`（T1 后）→ `187`（T2 后）→ `191`（T3 后）→ **`193`**（复审补修后）。

---

## 四、负向对照（每轮必做，证明新用例能真正抓到缺陷）

| 轮次 | 基线 | 结果 | 命中缺陷 |
|---|---|---|---|
| T1 | `dbb95eb` 源码 + T1 用例 | 4 failed / 9 passed | min..max 放行断档；缺 `require_observation`；缺 `error_code` |
| T2 | T1 源码 + T2 用例 | 4 failed / 29 passed | 选版顺序被更晚噪音掩盖；缺 `check_fx_comparable`；指数行未拒 `time_basis` |
| T3 | T2 源码 + T3 用例 | 4 failed / 17 passed | 缺 `compute_mom`/`provenance_table`/`flash_report`（AttributeError） |
| 复审补修 | 补修前源码 + 新增 2 条 | 2 failed / 21 deselected | `provenance_table` 重抛致 `flash_report` 崩溃；`__all__` 缺导出 |

---

## 五、来源分级分栏（合成夹具 vs 可核对来源）

| 来源形态 | 归类 | 实情 |
|---|---|---|
| `official calendar` + `https://example/` + `file://fixture/` | 合成夹具 | 驱动全部测试的日历与 release 均为合成构造 |
| `CFETS 银行间交易日历公告（2026 年版）` + `chinamoney.com.cn` + `verified_timestamp` | 可核对来源 | **夹具伪造官方域名与时间戳格式**，仅验证分类逻辑 |
| 有可核对日历但无 release 的月份 | 合成夹具（保守） | 无可核对发布来源即不列入可核对栏 |
| 单行阻断（补修后） | 合成夹具（保守） | `state="blocked:CODE"`，不中断来源汇总 |

**明确声明**：本轮没有任何真实 CFETS / 外汇交易中心数据；`verifiable_source` 栏只证明"满足条件的元数据会被正确归类"，不构成数据来源可信的证明。真实数据接入属生产侧工作，未在本轮范围。

---

## 六、复审与补修

方案方复审提出 3 项，全部落地：

1. `provenance_table()` 对数据/口径类 `ViewError` 不再重抛（仅 `AS_OF_NAIVE`、`UNKNOWN_SERIES` raise），阻断行保守归合成栏，`flash_report` 不再崩溃
2. `__all__` 补入 `classify_provenance` 与 5 个 T3 常量（共 10 个导出项可断言）
3. `base_month` 非月初入参归一化为月初（`compute_mom` / `flash_report` 双向）

新增 2 条用例覆盖崩溃路径与导出/归一化，补修后 193 条全绿。

---

## 七、提交与边界

```
commit 1137b85  feat(rmb_fx): T1 日历覆盖门禁 + T2 选版顺序与口径校验 + T3 基期/环比/Flash 与来源分级
parent dbb95eb
4 files changed, 985 insertions(+), 42 deletions(-)
  src/domains/rmb_fx/fx_monthly.py   417 +++
  src/domains/rmb_fx/gates.py          4 +
  tests/test_rmb_fx_fx_monthly.py    587 +++
  tests/test_rmb_fx_gates_strict.py   19 +
git status -sb → ## feat/rmb-fx-parquet-batches  （干净）
```

未做：不 merge、不 push、不重建镜像、不碰 `<APP_CONFIG>`（44 个未跟踪文件保持原状）、不接 `reports.py` 或调度、不部署。

---

## 八、未覆盖 / 后续门禁（需另行授权，单列）

1. **生产基线重建 S1–S7**：候选镜像已冻结（0.3.0-rmbfx），生产仍跑 0.1.0，切换未启动
2. **D6**：候选 Python 3.12.16 vs 现网 3.12.14 —— 仅测试未暴露差异，未证明无影响
3. **D7**：healthcheck 只在 compose 定义，镜像内无 HEALTHCHECK
4. **`/data` 属主 100 vs 1000** 差异未收敛
5. **真实 CFETS / 中国货币网数据接入**：需生产侧抓取与原始件归档
6. **`reports.py` 与调度接入**：本轮明确排除，Flash 结论目前只能在隔离库产出
7. **`tests/test_research_package.py` 归属未定**：镜像内不存在，现网从未运行过
8. **D1**：CGM 无关项，不属本项目

---

## 九、证据索引

```
tasks/20261211-rmbfx-t1-001/  report.md · state.json · artifacts{5}
tasks/20261211-rmbfx-t2-001/  report.md · state.json · artifacts{6}
tasks/20261211-rmbfx-t3-001/  report.md · state.json · artifacts{12}
    pytest_full_after_fix.txt      193 passed
    pytest_fix_negative_control.txt 2 failed（补修前）
    file_counts_after_fix.txt       15 个文件分项计数
    commit.patch                    1207 行，1137b85 完整内容
    pytest_negative_control.txt     T3 轮 4 failed / 17 passed
审计日志（共享根之外，agent 不可改）：<AGENT_LOOP_SHARE>
```

---

*本报告由 Hermes 在隔离环境实测生成；所有通过数来自 pytest 原样输出，未做人工改写。方案方签收记录见 `tasks/20261211-rmbfx-t3-001/feedback.md`。*
