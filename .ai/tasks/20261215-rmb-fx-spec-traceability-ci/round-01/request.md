# 规划请求：规范追踪自动化 CI 校验与附录 A 深度补齐（Task D5.1）

- **任务 ID**：`20261215-rmb-fx-spec-traceability-ci`
- **轮次**：`round-01`（`max_rounds=1`）
- **仓库**：`virgilshwork/rmb-fx`
- **基准分支与 `base_sha`**：`main` @ `7870c9e28f7c9436c20348ca3d4c3431f0783b51`（PR #15 合并提交）
- **任务分支与 PR 目标**：`test/rmb-fx-spec-traceability-ci` → `main`
- **起点测试基线**：`test_rmb_fx_policy_events.py` 7 / `test_rmb_fx_renderer.py` 20 / `test_rmb_fx_report_snapshot.py` 39 / 既有定向（`fx_monthly`+`monthly`+`parquet`）71 / `test_rmb_fx_*.py` 299 / 全量 `tests/` 324
- **范围与授权边界**：本任务为 Phase 1a 收官后的轻量治理加固，**仅新增规范追踪测试并微调 `docs/spec/unified_spec_v1_1.md` 附录 A**，对 `src/` 全量零改动；不触碰外部网络、生产目录、镜像或定时调度，不构成 Phase 1b 或生产变更授权。

---

## 1. 背景与收口依据

D5（PR #15）终审 `review.md` §5.2 留下 3 条非阻断建议（`S-1`、`S-2`、`S-3`，交接摘要中统称治理建议项），趁 Phase 1a 刚闭环、规范与 14 个模块零漂移的窗口一次收口并固化进 CI，防止后续 Phase 1b 改动代码时 `docs/spec/unified_spec_v1_1.md` 与源码失步：

1. **终审 S-1（附录 A 深度扫描补充项）**：补充 AST 深度扫描发现的 2 条 `parquet_batch.py` 经动态异常类形参 `raise_as(...)` 抛出的错码（`MANIFEST_MISSING`、`MANIFEST_TIMESTAMP_INVALID`）与 4 条 `monthly.py` `PpChangeValue.blocker_code` 字典映射阻断码（`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`），并将附录 A 中 `VERSION_ORDER_UNVERIFIED` 注释微调为「异常类属性 `code`」。
2. **终审 S-2（附录 A 细节行段/章节对齐）**：修齐 `docs/spec/unified_spec_v1_1.md` 附录 A 中 3 处轻微尾差：`checklist.json`（L304）补为完整字典起止行段、`render_manifest.json`（L305）行段补齐闭括号（`74-79`）、`def check_macro_series_row`（L424）归属章节由 `§7` 修正为 `§3.1`。（注：不回改已归档的 D5 `report.md` 历史记录。）
3. **终审 S-3（持续治理纳入 CI）**：新增规范追踪测试文件，以 Python 标准库 `ast` + 正则自动校验 `docs/spec/unified_spec_v1_1.md` 与 `src/domains/rmb_fx/` 的一致性并随现有 GitHub Actions 自动执行。

---

## 2. 核心目标与契约要求

### 2.1 `docs/spec/unified_spec_v1_1.md` 附录 A 精确补齐（仅收口 S-1 / S-2）
- 仅修改附录 A（及必要时正文引用计数同步，不改动任何已裁决业务口径与章节结构）：
  1. 补入 6 条错码行（行号以当前 `main@7870c9e2` 源码为准逐条核实）：
     - `parquet_batch.py`：`MANIFEST_MISSING`（`raise_as` 抛错）、`MANIFEST_TIMESTAMP_INVALID`（`raise_as` 抛错）；
     - `monthly.py`：`BASE_OBSERVATION_MISSING`、`OBSERVATION_MISSING`、`OBSERVATION_WITHDRAWN`、`OBSERVATION_SUPPRESSED`（`PpChangeValue.blocker_code` 字典映射）。
  2. 将 `VERSION_ORDER_UNVERIFIED` 注释从「字面量抛错」修正为「异常类属性 `code`」。
  3. 修正附录 A 3 处细节：`checklist.json` 补为实际字典构造起止行段、`render_manifest.json` 补齐闭括号行段、`def check_macro_series_row` 章节列改为 `§3.1`。
  4. 附录 A 总行数由 `273` 更新为 `279`（其中错码 `189 → 195`），若文档内存在附录计数说明须同步更新。

### 2.2 新增规范追踪测试（建议路径：`tests/test_rmb_fx_spec_traceability.py`）
使用 Python 标准库（`ast`、`re`、`pathlib`，不新增任何第三方依赖），实现可复用的纯函数校验逻辑与完整 pytest 用例（建议命名 `test_d5_1_*`），覆盖以下 6 类不变量：

1. **文档结构与路径存在性**：
   - `docs/spec/unified_spec_v1_1.md` 存在且 UTF-8 无异常；
   - 附录 A「模块路径」分类与 `src/domains/rmb_fx/*.py` 实际模块集合精确一致（新增或删除模块未同步规范即报错）。
2. **行号引用格式与零越界**：
   - 全文所有 `src/domains/rmb_fx/<mod>.py:<start>` 与 `<start>-<end>` 引用：目标文件必须存在、`1 <= start <= end <= 文件总行数`、无非法格式。
3. **附录 A 零重复与符号/错码命中**：
   - 附录 A 按 `(类别, 模块, 条目名)` 零重复；
   - 附录 A 所列对象/类/函数/枚举/常量/错码在对应模块声明的行段内确实命中（防引用飘移指向空行或无关代码）。
4. **AST 全量错码对账（核心防漂移门禁）**：
   - 使用 AST 扫描 `src/domains/rmb_fx/*.py` 全部 5 类错码定义与使用形式：
     1. 顶层 `CODE_*` 常量赋值；
     2. `*Error("UPPER_SNAKE", ...)` 抛错字面量；
     3. `_fail("UPPER_SNAKE", ...)` 辅助抛错字面量；
     4. 异常类属性 `code = "UPPER_SNAKE"`；
     5. 动态形参 `raise_as("UPPER_SNAKE", ...)` 抛错及 `monthly.py` `PpChangeValue` 状态码字典映射（可通用化扫描或明确白名单规则，不硬编码绕过）。
   - 断言 AST 提取集合与附录 A「错码」集合**双向一致（缺失为 0、悬空多余为 0）**。
5. **关键枚举与门禁契约一致性**：
   - 通过导入现网模块核对 `RELEASE_GATE_TABLE_V1`、`ALLOWED_REPORT_KINDS`、`ALLOWED_ECONOMIES`、`ALLOWED_EVENT_TYPES` 及 `contracts.py` 核心枚举成员均在 `unified_spec_v1_1.md` 中准确记载、无未登记成员。
6. **脱敏红线扫描 + 校验器自身负向单测**：
   - 扫描 `docs/spec/unified_spec_v1_1.md` 确认零私网 IP、零私有绝对路径（`/home/`、`/Users/`、`C:\Users\` 等）、零个人邮箱、零凭据令牌；
   - 使用 `tmp_path` 合成故障夹具验证校验函数本身能精准捕获：行号越界、附录重复行、源码新增未登记错码、文档泄漏私网 IP（确保校验逻辑不是空壳）。

---

## 3. 待 `agy` 在 `plan.md` 中定稿的轻量决策

- **D5.1-1（测试文件命名）**：建议命名为 `tests/test_rmb_fx_spec_traceability.py`，使其同时被 `.github/workflows/ci.yml` 的 `Run rmb_fx tests`（`tests/test_rmb_fx_*.py`）和 `Run full test suite`（`tests/`）两个步骤覆盖，无需改动 `ci.yml`；若 `agy` 坚持与终审 S-3 字面一致使用 `tests/test_spec_traceability.py`（仅在 `Run full test suite` 运行），请在 `plan.md` 明确写定并锁定对应测试计数。
- **D5.1-2（行号精确匹配 vs 抗脆弱策略）**：确认附录 A 符号/错码行段命中的判定口径（例如要求声明的 `start-end` 行段内包含对应符号/字面量，明确报错提示应指明具体模块、条目与实际行号，方便后续 Phase 1b 改动代码时一键同步附录）。

---

## 4. 允许改动范围与非目标

### 允许改动路径
- 新增：`tests/test_rmb_fx_spec_traceability.py`（按 D5.1-1 定稿）
- 最小改动：`docs/spec/unified_spec_v1_1.md`（仅收口终审 S-1 与 S-2）
- 交接目录：`.ai/tasks/20261215-rmb-fx-spec-traceability-ci/`

### 明确非目标（禁止触碰）
- 禁止修改 `src/` 下任意文件（14 个模块零改动）。
- 禁止修改既有 `tests/` 下任意测试文件（既有 299 / 324 条用例零改动）。
- 禁止修改历史 `.ai/tasks/20261214-*` 下的已归档报告与评审文档。
- 禁止修改 `requirements.txt`、`.github/workflows/ci.yml`、生产目录与镜像。

---

## 5. 验收与治理要求

1. **负向对照**：将 `docs/spec/unified_spec_v1_1.md` 回退至 `7870c9e28f7c9436c20348ca3d4c3431f0783b51` 后运行新测试文件，须因 S-1 缺失的 6 条错码与 S-2 细节差精准失败（`NEGCTL_EXIT=1`，零 collection error、零跳过）；同时校验器自身的合成篡改单测须全数通过。
2. **双绿评审门槛**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
3. **测试计数与执行耗时**：新测试文件纯静态/AST 校验、运行耗时应控制在数秒内；既有 `299 / 324` 全部通过并精确叠加新增用例计数，零跳过、零失败。
4. **交付规范**：
   - `report.md` 验收表严格沿用 `plan.md` 原始 AC 编号，不合并、不重排；
   - 所有提交与文档严格脱敏，作者使用规范本地标识；
   - 合并至 `main` 时保留 **merge commit**（禁止 squash merge）。
