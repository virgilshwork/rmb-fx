# Task D12 — 纽约联储公开 JSON 官方源接入（补齐 `us_fed_funds_upper`）

- **任务 ID**：`20261220-rmb-fx-nyfed-effr-upper`
- **基线分支**：`main`（PR #30 合并后最新 commit）
- **开发分支**：`feat/rmb-fx-d12-nyfed-effr-upper`
- **授权范围**：
  - 用户已明确授权将 **`markets.newyorkfed.org`** 加入只读白名单（仅 HTTPS GET，免凭据，严禁绕过反爬、严禁引入新第三方依赖）；
  - **零新增依赖**：`requirements.txt` 保持不变，纯 Python 标准库 `json` 解析；
  - 仍**不触碰**生产目录（`/data/canonical`、`/data/raw`）、不重建生产镜像、不启用宿主机 systemd/cron、不向公开仓库提交真实官网原始文件或受限月报正文。

---

## 一、背景与目标

FRED `DFEDTARU` 端点偶发 HTTP 403 限流，导致 `official` 月报 §4.2「政策利率阶梯（E 频，按生效日）」缺失美国政策利率 `us_fed_funds_upper`。
纽约联储公开 Markets Data API 提供免费、稳定、免认证的官方 EFFR JSON 接口，逐工作日返回 FOMC 联邦基金目标利率区间上限（`targetRateTo`）与生效日期（`effectiveDate`）。

本任务目标：
1. 新增 `nyfed_fed_upper` 白名单抓取目标与 `parse_nyfed_effr_json` 离线解析器；
2. 接入离线校准器与月报编排器，并将调度器 `official` 默认目标由 `fred_fed_upper` 切换为 `nyfed_fed_upper`（保留 `fred_fed_upper` 目标向后兼容，不删除）；
3. 在仓外完成真实 `2026-11` `official` 演练，验证 §4.2 稳定呈现 `us_fed_funds_upper`、`cn_lpr_1y`、`cn_lpr_5y` 三条政策利率阶梯。

---

## 二、精确改造清单

### 1. `src/domains/rmb_fx/macro_adapter.py`
新增纯离线解析函数 `parse_nyfed_effr_json`，并加入 `__all__`：

```python
def parse_nyfed_effr_json(
    artifact: RawArtifact,
    *,
    release_id: str,
    series_id: str = "us_fed_funds_upper",
) -> tuple[MacroObservation, ...]:
```

严格门禁要求（与 `parse_cfets_lpr_json` 对齐）：
- `media_type` 必须属于 `_JSON_MEDIA`，否则抛 `CODE_ADAPTER_FORMAT_UNSUPPORTED`；
- `series_id = _require_text(series_id, "series_id")`，`release_id = _require_text(release_id, "release_id")`；
- 严格 JSON 解析：`json.loads(artifact.content_bytes.decode("utf-8-sig"), parse_constant=_reject_constant)`，拒绝 `NaN`/`Infinity` 并抛 `CODE_ADAPTER_PARSE_FAILED`；
- 顶层必须为 `Mapping` 且 `payload.get("refRates")` 为 `list`，否则抛 `CODE_ADAPTER_PARSE_FAILED`；
- 逐条校验 `idx, item in enumerate(payload["refRates"])`：
  - `item` 非 `Mapping` 抛 `CODE_ADAPTER_PARSE_FAILED`；
  - 若 `item.get("type")` 存在且不为 `None`：非字符串抛 `CODE_ADAPTER_PARSE_FAILED`，`strip().upper() != "EFFR"` 则跳过（防止混入 OBFR/SOFR）；
  - `obs = _parse_iso_date(item.get("effectiveDate"), "effectiveDate")`（非法日期如 `2026-02-30` 抛 `CODE_ADAPTER_VALUE_INVALID`）；
  - 读取 `raw = item.get("targetRateTo")`：为 `None` 或空白字符串跳过；为 `bool` 或含 `%` 字符串抛 `CODE_ADAPTER_VALUE_INVALID`；用 `_parse_finite_float(raw, "targetRateTo")` 转浮点数；
  - 同一 `effectiveDate` 重复出现抛 `CODE_ADAPTER_DUPLICATE_RECORD`；
  - 构造 `MacroObservation(series_id=series_id, period_start=obs, period_end=obs, release_id=release_id, status=ObservationStatus.REPORTED, source_locator=f"json:refRates[{idx}]", value=value, observation_date=obs)`，并通过 `check_macro_observation_row(row)`（`GateError` 映射为 `CODE_ADAPTER_VALUE_INVALID`）；
- 无任何有效行抛 `CODE_ADAPTER_PARSE_FAILED`；按 `business_key()` 排序返回 `tuple(rows)`。

### 2. `scripts/rmb_fx_official_fetch.py`
- `ALLOWED_HOSTS` 新增 `"markets.newyorkfed.org"`；
- `_target_specs(year, now)` 新增 `"nyfed_fed_upper"`（保留既有 `"fred_fed_upper"` 不删）：
  - `url`：`f"https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={year - 1}-01-01&endDate={year}-12-31"`
  - `file`：`f"macro/nyfed_effr_{year}.json"`
  - `family`：`"macro_observation"`
  - `media_type`：`"application/json"`
  - `parser_format`：`"nyfed_effr_json"`
  - `period_start`：`f"{year - 1}-01-01"`，`period_end`：`f"{year}-12-31"`
  - `source_authority`：`"NYFed"`
  - `source_vintage`：`"NY Fed Effective Federal Funds Rate (EFFR) Target Range Upper Limit"`
  - `source_timezone`：`"America/New_York"`
  - `redistribution_allowed`：`True`
  - `artifact_prefix`：`"official-nyfed-fed-upper"`
  - `series_id`：`"us_fed_funds_upper"`，`frequency`：`"E"`
  - `series_rows`：登记 `us_fed_funds_upper`（`economy="US"`, `theme="policy_rate"`, `frequency="E"`, `measure="level"`, `unit="pct"`, `seasonal_adjustment="NSA"`, `provider="NYFed"`, `source_series_code="EFFR_TARGET_TO"`, `label_zh="美联储联邦基金利率上限"`, `definition="Federal Funds Target Range Upper Limit"`, `tenor=""`）。

### 3. `scripts/rmb_fx_real_origin_calibrate.py`
- `parser_format` 白名单新增 `"nyfed_effr_json"`；
- `macro_observation` 分支新增 `parser_format == "nyfed_effr_json"` 路由，调用 `ma.parse_nyfed_effr_json(art, release_id=rid, series_id=entry.get("series_id") or "us_fed_funds_upper")`；
- 保持绝对离线隔离（不导入任何网络库，不改静态检查）。

### 4. `scripts/rmb_fx_build_monthly_report.py`
- `macro_observation` 解析分支新增 `parser_format == "nyfed_effr_json"` 路由，调用 `ma.parse_nyfed_effr_json(art, release_id=rel.release_id, series_id=meta.get("series_id") or "us_fed_funds_upper")`。

### 5. `scripts/rmb_fx_schedule_runner.py`
- `_run_fetch` 中 `official` 档默认目标清单更新为：
  `"cfets,safe_conversion,safe_crossborder,cfets_lpr,nyfed_fed_upper,fred_us_cpi,us10y,cn10y"`。

### 6. `docs/spec/unified_spec_v1_1.md`
- §8.3 补充 Task D12 一句话进展（授权 `markets.newyorkfed.org` 与 `parse_nyfed_effr_json`）；
- 附录 A 补充 `parse_nyfed_effr_json` 并同步 `macro_adapter.py` 行号，确保 `pytest tests/test_rmb_fx_spec_traceability.py -q` `12 passed` 且 `suggest_appendix_updates == []`。

---

## 三、离线单测要求（禁止 `@pytest.fixture`）

1. `tests/test_rmb_fx_macro_adapter.py`：
   - 正向测试：`parse_nyfed_effr_json` 解析 `refRates`（跳过空白 `targetRateTo` 与非 `EFFR` 条目），断言 `series_id`、`period_start == period_end == observation_date`、`value`、`source_locator == "json:refRates[idx]"`；
   - 负向测试：非 JSON `ADAPTER_FORMAT_UNSUPPORTED`、非法 JSON / `NaN` / 缺 `refRates` / 空有效行 `ADAPTER_PARSE_FAILED`、`bool` / `%` / 非法日期 `2026-02-30` `ADAPTER_VALUE_INVALID`、重复日期 `ADAPTER_DUPLICATE_RECORD`。
2. `tests/test_rmb_fx_official_fetch.py`：
   - `httpx.MockTransport` 纯离线测试：`nyfed_fed_upper` 命中 `markets.newyorkfed.org`、写入 `macro/nyfed_effr_2026.json`、生成 `macro/series_d8b3.csv`（含 `us_fed_funds_upper`）与 `parser_format="nyfed_effr_json"` 的 `manifest.json`。
3. `tests/test_rmb_fx_real_origin_calibration.py`（**严格保持正好 10 个 `test_d8_calib_*` 函数**）：
   - 在现有用例中补一条 `nyfed_effr_json` 离线校准通过断言。
4. `tests/test_rmb_fx_monthly_report_pipeline.py`：
   - 新增离线端到端测试：喂入 `nyfed_effr_json` + `macro_series`，跑 `official` 月报，断言渲染的 `report.md` 包含 `us_fed_funds_upper` 且位于政策利率阶梯区。
5. `tests/test_rmb_fx_schedule_runner.py`：
   - 更新 `official` 目标断言，确认包含 `nyfed_fed_upper`（以及其余 7 项）。

---

## 四、两步推进节奏（先停在 Step 1 白盒预检点）

### Step 1（本轮执行）
1. 在 `feat/rmb-fx-d12-nyfed-effr-upper` 完成上述全部代码、规范与单测改动；
2. 跑定向测试全绿（含 `test_rmb_fx_spec_traceability.py` `12 passed`）且所有改动文件 `check_redaction == []`；
3. 在仓外临时目录执行一次真实 `nyfed_fed_upper` + 全量 `official` 抓取、离线校准与 `2026-11` `official` 月报构建（`--allow-derived-calendar-for-trial`），核实：
   - `nyfed_fed_upper` 官网直连成功、解析行数、离线校准 `PASS`；
   - 渲染出的 `2026-11` 月报 §4.2 已同时出现 `us_fed_funds_upper`、`cn_lpr_1y`、`cn_lpr_5y`；
   - 确认真实原始文件与渲染正文**绝不**进入仓库。
4. 创建 PR 并等待 `impl_sha` 的 GitHub Actions CI `completed / success`；
5. **暂停在预检点**（暂不写 `.ai/tasks/` 交接文档、暂不跑 10 分钟全量测试），回报 PR 编号、`impl_sha`、`run_impl`、定向测试数与仓外真实 `2026-11` 跑数摘要。

### Step 2（待白盒预检确认后再启动）
- 在含 `xlrd` 的冻结候选镜像内（`--network none` + `:ro`）跑完 `tests/test_rmb_fx_*.py` 与 `tests/` 全量回归；
- 单次提交 `.ai/tasks/20261220-rmb-fx-nyfed-effr-upper/round-01/` 3 份脱敏交接文档（`request.md`、`report.md`、`build_summary_official.json`）；
- 交本地 `agy` 独立只读终审并回报。
