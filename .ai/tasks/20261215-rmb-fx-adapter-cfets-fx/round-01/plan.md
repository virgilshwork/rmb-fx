# 实现计划：Phase 1b 离线适配器公共底座 + CFETS/FX 离线解析适配器 + D5.1 复审 3 项收口（Task D6a）

---

## 1. 任务元信息与基线

| 字段 | 取值 |
|---|---|
| 任务 ID | `20261215-rmb-fx-adapter-cfets-fx`（Task D6a，Phase 1b 首任务） |
| 轮次 | `round-01`（`max_rounds=1`） |
| 仓库 | `virgilshwork/rmb-fx` |
| 基准分支与 `base_sha` | `main` @ `e46871ebfacbd72b926a740d5bdd125d1603f69c`（短 SHA `e46871eb`，PR #16 合并提交） |
| 任务分支与 PR 目标 | `feat/rmb-fx-adapter-cfets-fx` → `main` |
| Plan 生成时间 | `2026-12-15T12:44:54Z`（本规划阶段 `date -u` 实测） |
| 规划方 / 执行方 | `agy`（仅产出本计划，不改源码/测试/规范）/ `Hermes`（按本计划实施） |
| 冻结隔离镜像 | `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`（规划阶段未在本机调用 `docker` 实跑，镜像内版本留待执行方按 §10 现场实测并回填，当前标为「未验证」） |

### 1.1 规划阶段实测仓库基线（可复现核验）

本规划阶段在基准工作区执行只读命令实测如下（所有涉及源码行号均来自只读实读）：

1. `git rev-parse HEAD` → `e46871ebfacbd72b926a740d5bdd125d1603f69c`；`git status -sb` → `## main...origin/main`（仅未跟踪 `.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/`）。
2. `ls -1 src/domains/rmb_fx/*.py` → 精确 14 个 Python 模块（`__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py`）。
3. `ls -1 tests/test_*.py | wc -l` → 精确 **26** 个既有测试文件（其中 `test_rmb_fx_*.py` 20 个、非 `rmb_fx` 6 个）。除本轮允许收口修改的 `tests/test_rmb_fx_spec_traceability.py` 外，其余 **25 个既有测试文件**均严禁改动（注：`request.md` L129 写作「22 个既有测试文件」系早期计数笔误，本计划按仓库实测锁定全部其余 25 个既有测试文件零改动）。
4. `python3 -m pytest --collect-only -q -p no:cacheprovider tests/test_rmb_fx_*.py` → `311 tests collected`；`python3 -m pytest --collect-only -q -p no:cacheprovider tests/` → `336 tests collected`（非 `rmb_fx` 用例固定 25 条）。
5. 规范基线实测（调用 `tests.test_rmb_fx_spec_traceability.parse_appendix_rows` 读取 `docs/spec/unified_spec_v1_1.md`）：全文 **542** 行，附录 A 共 **279** 条数据行，零格式错误；分类精确为：`模块路径 14`、`对象与字段 22`、`枚举与常量 26`、`错码 195`（其中 `CODE_*` 87 + 非 `CODE_*` 108）、`公式与门禁 22`。

---

## 2. `task_summary` 与 Scope 声明

### 2.1 `task_summary`

本任务为 Phase 1b 首任务（Task D6a），在零改动 Phase 1a 既有 14 个核心模块与零外网抓取的前提下，协同完成三块离线能力：

1. **Part A（公共底座）**：新增纯标准库 + 既有契约实现的 `src/domains/rmb_fx/adapter_base.py`，确立所有 Phase 1b 离线解析适配器（D6a/D6b/D6c/D6d）共用的受控异常 `AdapterError`、13 个 `CODE_ADAPTER_*` 错码、原始归档防篡改读取（`RawArtifact` + `read_raw_artifact`）、三种 `AvailabilityBasis` 发布时点构造（`build_release_from_artifact`）与无状态同文件重抓去重判定（`compute_content_signature` + `dedup_decision`）。
2. **Part B（CFETS/FX 离线归档适配器）**：新增 `src/domains/rmb_fx/fx_adapter.py`，提供 CFETS 人民币汇率指数月末公告（HTML/纯文本/JSON）、双边汇率月末收盘归档（CSV/JSON）与交易日历归档（CSV/JSON）的纯离线解析，并经既有 `gates` 与 `parquet_batch.publish_parquet_batch` 依次原子发布 `core.release`、`ref.trading_calendar`、`fx.price_month_end` 批次；同时在新增纯离线测试 `tests/test_rmb_fx_fx_adapter.py` 中首次打通 **`verifiable_source` 归类下的真实结构 `flash v1` 速览 6 步端到端闭环**（核对 2026-10 CFETS `103.77 / +0.55%` 锚点及逐字节确定性）。
3. **Part C（D5.1 复审 3 项收口 + 规范 v1.1 同步）**：在 `tests/test_rmb_fx_spec_traceability.py` 收口 D5.1 复审 `S-1` / `S-2` / `S-3` 建议并补强对应自测断言（仍保持 12 条用例），同步更新 `docs/spec/unified_spec_v1_1.md` §2、§8 与附录 A（14→16 模块、195→208 错码、279→307 条目），使规范追踪 CI 全绿。

### 2.2 Scope 声明（允许 / 禁止路径）

**允许改动路径（仅此 6 处）**：
1. 新增：`src/domains/rmb_fx/adapter_base.py`
2. 新增：`src/domains/rmb_fx/fx_adapter.py`
3. 新增：`tests/test_rmb_fx_fx_adapter.py`
4. 收口修改：`tests/test_rmb_fx_spec_traceability.py`（仅收口 D5.1 复审 S-1 / S-2 / S-3 及对应自测断言，保持 12 条 `test_d5_1_*` 用例）
5. 同步更新：`docs/spec/unified_spec_v1_1.md`（仅同步 §2 模块映射/依赖、§8 Phase 1b 离线适配器进展与附录 A 新增 28 行；不改既有 Phase 1a 业务口径）
6. 交接目录：`.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/round-01/`（仅新增 `report.md` 及后续评审产物；禁止修改 `request.md` 与本 `plan.md`）

**禁止触碰路径（硬约束）**：
- **既有 14 个 `src/domains/rmb_fx/` 模块全部零改动**：`__init__.py`、`contracts.py`、`fx_monthly.py`、`gates.py`、`monthly.py`、`parquet_batch.py`、`policy_events.py`、`publish.py`、`renderer.py`、`report_snapshot.py`、`safe_view.py`、`versioning.py`、`view.py`、`yield_spread.py` 及 `src/` 其余目录严禁任何修改。
- **既有测试文件零改动**：除 `tests/test_rmb_fx_spec_traceability.py` 外，其余全部既有测试文件（仓库实测 25 个，含 `request.md` 所指全部既有单测）及 `tests/fixtures/` 全部零改动、零删改行、零放宽断言。
- **治理与环境文件零改动**：`requirements.txt`、`.github/workflows/ci.yml`、`Dockerfile`、`docker-compose.yml`、历史 `.ai/tasks/` 归档目录、生产数据目录与 Docker 镜像严禁触碰；严禁新增任何第三方依赖；严禁任何外网 HTTP/Socket 请求。

---

## 3. 三项待决项定稿（D6a-1 / D6a-2 / D6a-3）

### 3.1 D6a-1：同文件重抓去重接口与 `content_signature` 计算口径

遵循规范 §5「相同文件重抓去重」原则，在 `src/domains/rmb_fx/adapter_base.py` 提供**无状态纯函数**组合（不引入本地 SQLite/状态文件，不修改入参映射）：

1. **判定结果常量**：
   - `DEDUP_NEW = "new"`
   - `DEDUP_DUPLICATE = "deduplicated"`
   - `ALLOWED_DEDUP_DECISIONS: tuple[str, ...] = (DEDUP_NEW, DEDUP_DUPLICATE)`

2. **载荷签名函数 `compute_content_signature(records: Sequence[Any]) -> str`**：
   - **入参约束**：`records` 必须为非空 `Sequence`（拒绝 `str`/`bytes`/空序列/非序列），且每个元素必须具备 `object_name` 字符串属性与可调用的 `logical_key()`、`content_signature()` 方法（完全复用 `contracts.py` 既有契约定义）；违反任一条件抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`。
   - **规范化规则**：
     - 对每条记录构造规范三元组字典：`{"object_name": obj.object_name, "logical_key": _norm(obj.logical_key()), "content_signature": _norm(obj.content_signature())}`；
     - `_norm(x)` 递归规则：`None`/`bool`/`int`/`str` 原样保留；`float` 先检查 `math.isfinite(x)`（非有限抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`）并将 `-0.0` 归零为 `0.0`；`Enum` 取 `.value`；`date`/`datetime` 取 `.isoformat()`；`tuple`/`list` 转为 `list`；其他不可序列化类型抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
     - 按每条记录的紧凑规范 JSON 字符串排序（消除解析遍历顺序偶然性，保证确定性）；
     - 将排序后的列表以 `json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")` 序列化后取 `hashlib.sha256(...).hexdigest()`，返回 64 位小写 hex 字符串。
   - **核心语义**：因 `contracts.py` 各类 `logical_key()` 与 `content_signature()`（见 `contracts.py:200-212`、`contracts.py:165-169` 等）天然**排除** `release_id`、`fetched_at`、`source_locator` 等纯抓取/溯源字段，同一原始归档文件在重抓并分配新 `release_id` 时，只要业务解析载荷一致，产出的 `content_signature` 严格逐位相同；一旦解析口径变化或字段被改写，签名立即改变。

3. **去重判定函数 `dedup_decision(existing: Mapping[str, str], raw_sha256: str, content_signature: str) -> str`**：
   - **入参校验**：
     - `existing` 必须为 `Mapping`（只读读取，不原地写入）；
     - `raw_sha256` 必须为 64 位小写 hex（`^[0-9a-f]{64}$`），否则抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
     - `content_signature` 必须为非空字符串（推荐传入 `compute_content_signature(...)` 的 64 位小写 hex），否则抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
     - 若 `raw_sha256 in existing`，要求 `existing[raw_sha256]` 为非空字符串，否则抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`。
   - **三分支返回值与异常映射**：
     - `raw_sha256 not in existing` → 返回 `"new"`（`DEDUP_NEW`），表示首次见到的原始文件，允许入库并由调用方登记索引；
     - `raw_sha256 in existing` 且 `existing[raw_sha256] == content_signature` → 返回 `"deduplicated"`（`DEDUP_DUPLICATE`），表示同文件同载荷重抓，幂等跳过；
     - `raw_sha256 in existing` 且 `existing[raw_sha256] != content_signature` → **抛出 `AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, ...)`**（相同 `raw_sha256` 产出不同业务载荷，Fail-Closed 阻断，绝不静默覆盖）。

### 3.2 D6a-2：CFETS 公告 `report_month` 可选推断与显式交叉校验

- 签名中 `report_month: date | None = None` 为可选关键字参数：
  - **缺省推断（`report_month is None`）**：从公告解析出合法 `observed_date` 后，自动归整为当月 1 日 `resolved_month = date(observed_date.year, observed_date.month, 1)`，满足 `FxPriceMonthEnd.report_month` 始终为 `YYYY-MM-01`（与 `fx_monthly.py:368` 按 `window.period_start` 精确查询一致）。
  - **显式传入（`report_month is not None`）**：
    1. 强校验 `isinstance(report_month, date) and not isinstance(report_month, datetime)` 且 `report_month.day == 1`，不满足抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
    2. 强校验 `observed_date.year == report_month.year and observed_date.month == report_month.month`，否则抛 `AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, ...)`。
  - **JSON 内嵌月份交叉校验**：若结构化 JSON 归档记录内同时包含 `report_month` 字段，必须合法为 `YYYY-MM-01`（否则 `CODE_ADAPTER_VALUE_INVALID`），且必须同时等于 `date(observed_date.year, observed_date.month, 1)` 及显式传入的 `report_month`（若有），任一冲突抛 `AdapterError(CODE_ADAPTER_DATE_OUT_OF_MONTH, ...)`。

### 3.3 D6a-3：离线归档样例存放方式

- **定稿**：所有离线归档样例（CFETS 中英文 HTML/纯文本/JSON 公告、双边汇率 CSV/JSON、交易日历 CSV/JSON 及全部负向故障样例）均在 `tests/test_rmb_fx_fx_adapter.py` 内通过 `pytest` `tmp_path` 夹具现场生成，**不向仓库提交静态二进制或外部抓取归档文件**。
- **口径标注纪律**：端到端测试中，2026-10 CFETS 指数锚点（`2026-10-30`、`103.77`、上涨 `+0.55%`）对应公开月度公告格式；2026-09 基期与双边汇率样本须在代码注释中明确标明为「归档格式验证样本（用于离线校验 `verifiable_source` 归类与 `flash v1` 闭环）」，使用公开合规来源 URL（`https://www.chinamoney.com.cn/...`）、逻辑 `archive://...` URI 与非占位日历 `basis`（不含 `example`/`fixture`/`synthetic` 字样）。

---

## 4. Part A 接口契约：`src/domains/rmb_fx/adapter_base.py`

仅依赖 Python 标准库（`dataclasses`、`datetime`、`enum`、`hashlib`、`json`、`math`、`pathlib`、`re`、`typing`、`zoneinfo`）与既有域模块（`src/domains/rmb_fx/contracts.py`、`src/domains/rmb_fx/gates.py`）。

### 4.1 异常与 13 个受控错码常量

```python
class AdapterError(Exception):
    """离线适配器受控错误。code 为稳定机器可读错码，供上游与测试断言。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
```

> **AST 追踪关键约束**：
> 1. `AdapterError` **不得**定义类属性 `code = "..."`，以免触发 `CLASS_ATTR` 误扫描；
> 2. 以下 13 个 `CODE_ADAPTER_*` 常量全部在 `adapter_base.py` 顶层定义；`adapter_base.py` 与 `fx_adapter.py` 内所有 `raise AdapterError(...)` 调用**一律传入常量标识符**（如 `raise AdapterError(CODE_ADAPTER_RAW_MISSING, ...)`），**严禁**在 `fx_adapter.py` 书写裸字符串错码字面量（如 `AdapterError("ADAPTER_...", ...)` 或 `ValueError("SOME_CODE")`），确保 `scan_error_codes_ast` 在 `adapter_base.py` 精确检出 13 条、在 `fx_adapter.py` 检出 0 条重复错码。

| 分类 | 常量名 | 错码值 | 触发边界 |
|---|---|---|---|
| 原始件（5） | `CODE_ADAPTER_RAW_MISSING` | `"ADAPTER_RAW_MISSING"` | 文件不存在、为目录、`archive_root` 缺失/非目录或读 I/O 失败 |
| 原始件 | `CODE_ADAPTER_RAW_EMPTY` | `"ADAPTER_RAW_EMPTY"` | 文件长度为 0 字节 |
| 原始件 | `CODE_ADAPTER_RAW_HASH_MISMATCH` | `"ADAPTER_RAW_HASH_MISMATCH"` | 实算 SHA-256 与合法 `expected_raw_sha256` 不一致 |
| 原始件 | `CODE_ADAPTER_SYMLINK_ESCAPE` | `"ADAPTER_SYMLINK_ESCAPE"` | 提供 `archive_root` 时，目标路径经 `resolve` 或 `..` 穿越逃出根目录，或符号链接解析循环/失败 |
| 原始件 | `CODE_ADAPTER_RAW_URI_INVALID` | `"ADAPTER_RAW_URI_INVALID"` | `raw_uri` 为空、含空白/控制字符、缺少合法 scheme、含 `..` 穿越或含本地宿主机私有绝对路径 |
| 解析与契约（8） | `CODE_ADAPTER_PARSE_FAILED` | `"ADAPTER_PARSE_FAILED"` | UTF-8 解码失败、JSON/CSV/HTML 结构损坏、空记录集、CFETS 公告缺观测日/缺点位/非零环比缺方向词 |
| 解析与契约 | `CODE_ADAPTER_FORMAT_UNSUPPORTED` | `"ADAPTER_FORMAT_UNSUPPORTED"` | `artifact.media_type` 不在对应解析器支持的白名单内 |
| 解析与契约 | `CODE_ADAPTER_AMBIGUOUS_RECORD` | `"ADAPTER_AMBIGUOUS_RECORD"` | 同文件同哈希异载荷（去重冲突）、CFETS 公告内多个互相冲突点位/环比/观测日、JSON 多条冲突记录 |
| 解析与契约 | `CODE_ADAPTER_VALUE_INVALID` | `"ADAPTER_VALUE_INVALID"` | 非有限数（`NaN`/`Inf`）、`bool` 冒充数值、价格/指数 `<= 0`、非法日期/布尔/状态值、非 `reported` 行携带数值、非月初 `report_month`、非法 `batch_prefix`/空输入、去重入参非法 |
| 解析与契约 | `CODE_ADAPTER_DATE_OUT_OF_MONTH` | `"ADAPTER_DATE_OUT_OF_MONTH"` | `observed_date` 未落入目标 `report_month` 自然月，或记录内 `report_month` 与入参/观测日所属月冲突 |
| 解析与契约 | `CODE_ADAPTER_BASIS_MISMATCH` | `"ADAPTER_BASIS_MISMATCH"` | 未知/错域 `series_id`、双边 `time_basis` 与 `fx_monthly.RULES` 不一致、双边带 `official_mom_pct`、指数带 `quote_direction`/`time_basis`、`require_verifiable=True` 命中占位日历 `basis` |
| 解析与契约 | `CODE_ADAPTER_RELEASE_INVALID` | `"ADAPTER_RELEASE_INVALID"` | `build_release_from_artifact` 任一必填元数据缺失、无时区、未知 IANA 时区、`VERIFIED_DATE_ONLY` 传 `datetime` 或混传 `published_at`、`gates.check_release` 抛出任意 `GateError`、`publish_fx_archive_batches` 传入无时区 `published_at` |
| 解析与契约 | `CODE_ADAPTER_DUPLICATE_RECORD` | `"ADAPTER_DUPLICATE_RECORD"` | 同一归档内重复 `(series_id, report_month)`（双边）或重复 `(calendar_version, series_id, calendar_date)`（日历） |

### 4.2 `RawArtifact` 与 `read_raw_artifact`

```python
@dataclass(frozen=True)
class RawArtifact:
    raw_uri: str
    raw_sha256: str      # 64 位小写 hex
    byte_size: int
    content_bytes: bytes
    media_type: str      # 归一化小写（去首尾空白）


def read_raw_artifact(
    path: str | Path,
    *,
    raw_uri: str,
    media_type: str,
    expected_raw_sha256: str | None = None,
    archive_root: str | Path | None = None,
) -> RawArtifact:
```

- **严格校验顺序（Fail-Closed）**：
  1. **`raw_uri` 校验**：非 `str`、去空白后为空、含空白/换行、不匹配 `^[A-Za-z][A-Za-z0-9+.-]*://\S+$`、含 `/../` 或以 `/..` 结尾、命中宿主机私有绝对路径（Unix 私有目录前缀、Windows 用户目录与盘符路径、`workspace/agent-loop` 段；正则在源码内以字符类或拆分拼接构造，确保 `adapter_base.py` 自身通过 `check_redaction` 零命中）→ 抛 `AdapterError(CODE_ADAPTER_RAW_URI_INVALID, ...)`。
  2. **`media_type` 校验**：非 `str` 或去空白后为空 → 抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；合法则归一化为 `media_type.strip().lower()`。
  3. **`expected_raw_sha256` 形态校验**（当非 `None` 时）：非 `str` 或不匹配 `^[0-9a-f]{64}$` → 抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`。
  4. **`archive_root` 边界与符号链接外逃拦截**（当非 `None` 时，**先于存在性检查**以拦截悬空外逃软链）：
     - 若 `archive_root` 不存在或不是目录 → 抛 `AdapterError(CODE_ADAPTER_RAW_MISSING, ...)`；
     - 解析 `root_resolved = Path(archive_root).resolve(strict=True)`；
     - 对 `target = Path(path)` 计算 `resolved = target.resolve(strict=False)`（捕获 `OSError`/`RuntimeError` 映射 `CODE_ADAPTER_SYMLINK_ESCAPE`）；
     - 若 `not resolved.is_relative_to(root_resolved)`（或目标即为根目录本身），立即抛 `AdapterError(CODE_ADAPTER_SYMLINK_ESCAPE, ...)`。
  5. **文件读取与非空校验**：若 `not target.is_file()` 或 `read_bytes()` 遇 `OSError` → 抛 `AdapterError(CODE_ADAPTER_RAW_MISSING, ...)`；若 `len(content_bytes) == 0` → 抛 `AdapterError(CODE_ADAPTER_RAW_EMPTY, ...)`。
  6. **SHA-256 防篡改核验**：计算 `actual_sha = hashlib.sha256(content_bytes).hexdigest()`；若 `expected_raw_sha256 is not None and actual_sha != expected_raw_sha256` → 抛 `AdapterError(CODE_ADAPTER_RAW_HASH_MISMATCH, ...)`。
  7. 返回冻结 `RawArtifact`。

### 4.3 `build_release_from_artifact`

```python
def build_release_from_artifact(
    artifact: RawArtifact,
    *,
    release_id: str,
    source_url: str,
    source_vintage: str,
    source_timezone: str,
    availability_basis: AvailabilityBasis,
    fetched_at: datetime,
    published_at: datetime | None = None,
    published_date: date | None = None,
    first_seen_at: datetime | None = None,
) -> Release:
```

- **三种 `AvailabilityBasis` 的输入字段、时区/DST 处理与 `available_at` 推算**：

| `availability_basis` | 必填时点字段 | 禁止/校验规则 | `available_at` 推算规则 |
|---|---|---|---|
| `AvailabilityBasis.VERIFIED_TIMESTAMP` | `published_at: datetime`（带时区） | `published_at` 缺失或无时区 → `CODE_ADAPTER_RELEASE_INVALID`；若额外提供 `published_date` 须为纯 `date` 且非 `datetime` | `available_at = published_at` |
| `AvailabilityBasis.VERIFIED_DATE_ONLY` | `published_date: date`（纯 `date`，显式拒绝 `datetime`）+ 合法 IANA `source_timezone` | 缺失或为 `datetime` 或同时传非空 `published_at` → `CODE_ADAPTER_RELEASE_INVALID`；未知时区 → `CODE_ADAPTER_RELEASE_INVALID` | `tz = ZoneInfo(source_timezone)`；`available_at = datetime.combine(published_date + timedelta(days=1), time(0, 0), tzinfo=tz)`（与 `gates.py:108-110` 逐公式一致，由 Python `ZoneInfo` 自动按当日偏移处理夏令时切换） |
| `AvailabilityBasis.FIRST_SEEN` | `first_seen_at: datetime`（带时区） | `first_seen_at` 缺失、无时区或 `fetched_at < first_seen_at` → `CODE_ADAPTER_RELEASE_INVALID` | `available_at = first_seen_at` |

- **公共校验与门禁映射**：
  - `artifact` 须为 `RawArtifact` 且 `artifact.raw_sha256` 匹配 `^[0-9a-f]{64}$`、`artifact.raw_uri` 合法非空；
  - `release_id`、`source_url`、`source_vintage`、`source_timezone` 均须为非空字符串；
  - `availability_basis` 须为 `AvailabilityBasis` 实例（不隐式转字符串）；
  - `fetched_at` 须为带时区 `datetime`（`tzinfo is not None and tzinfo.utcoffset(fetched_at) is not None`）；
  - 构造 `Release(...)`（`contracts.py:111-126`）后**必须**调用既有 `gates.check_release(release)`（`gates.py:90-133`）；捕获任何 `GateError` 统一映射为 `AdapterError(CODE_ADAPTER_RELEASE_INVALID, f"{exc.code}: {exc.message}") from exc`。

### 4.4 去重函数

`compute_content_signature` 与 `dedup_decision` 签名、语义、返回值与异常映射按第 3.1 节 D6a-1 执行。

---

## 5. Part B 接口契约：`src/domains/rmb_fx/fx_adapter.py`

仅依赖 Python 标准库（`csv`、`dataclasses`、`datetime`、`html.parser`、`io`、`json`、`math`、`pathlib`、`re`、`typing`）与既有域模块（`adapter_base`、`contracts`、`gates`、`fx_monthly`、`publish`、`parquet_batch`）。严禁联网、严禁硬编码价格。

### 5.1 调用的既有函数与契约实测清单（`e46871eb` 实读核实）

| 既有模块 | 符号与真实签名 | 实测行号 | 在本任务中的调用角色 |
|---|---|---|---|
| `contracts.py` | `AvailabilityBasis`、`ObservationStatus`、`QuoteDirection`、`InstrumentKind` | `L30-35`, `L38-41`, `L89-93`, `L96-100` | 枚举构造与严格校验 |
| `contracts.py` | `Release`（12 字段）、`TradingCalendarEntry`（7 字段）、`FxPriceMonthEnd`（11 字段） | `L111-126`, `L148-157`, `L173-192` | 解析产出契约对象 |
| `gates.py` | `GateError(code: str, message: str)` | `L39-45` | 门禁异常捕获与受控映射 |
| `gates.py` | `check_release(release: Release) -> Release` | `L90-133` | `build_release_from_artifact` 必经复核 |
| `gates.py` | `check_calendar_row(row: TradingCalendarEntry) -> TradingCalendarEntry` | `L188-199` | `parse_trading_calendar_archive` 逐行复核 |
| `gates.py` | `check_fx_price_row(row: FxPriceMonthEnd) -> FxPriceMonthEnd` | `L205-237` | `parse_cfets_index_announcement` / `parse_fx_bilateral_archive` 逐行复核 |
| `fx_monthly.py` | `USDCNY`、`USDCNH`、`CFETS`、`_GENERIC_CAL_BASIS`、`RULES: dict[str, SeriesRule]` | `L29-31`, `L51`, `L94-119` | 序列白名单、`time_basis` 权威口径与占位 `basis` 集合 |
| `publish.py` | `BatchSpec(batch_id, dataset, object_name, schema_version, rows, published_at=None)`、`PublishError` | `L59-67`, `L38-44` | 批次入参封装与发布异常透传 |
| `parquet_batch.py` | `ParquetManifest`、`publish_parquet_batch(spec: BatchSpec, out_dir: str \| Path, release_batches: Sequence[str \| Path] \| None = None) -> ParquetManifest` | `L200-211`, `L310-440` | `publish_fx_archive_batches` 原子发布唯一入口 |
| `fx_monthly.py` | `FxStore.load(batches, ...)`、`FxStore.provenance_table(...)` | `L157-163`, `L450-498` | 端到端闭环加载与溯源分类核验 |
| `report_snapshot.py` | `build_report_snapshot(...)`、`write_report_snapshot(...)`、`verify_snapshot_inputs(...)` | `L875-894`, `L1117-1123`, `L1657-1660` | 端到端闭环 `flash v1` 快照总装、落盘与输入复验 |
| `renderer.py` | `render_report(...)`、`write_rendered_report(...)`、`verify_rendered_report(...)` | `L674-676`, `L831-833`, `L946-949` | 端到端闭环只读渲染、三文件落盘与防篡改联检 |

### 5.2 `parse_cfets_index_announcement`

```python
def parse_cfets_index_announcement(
    artifact: RawArtifact,
    *,
    release_id: str,
    report_month: date | None = None,
) -> FxPriceMonthEnd:
```

- **入参校验**：`artifact` 为 `RawArtifact`；`release_id` 为非空字符串（否则 `CODE_ADAPTER_VALUE_INVALID`）；`report_month` 按 D6a-2 校验。
- **支持 `media_type`**（取 `;` 前主类型小写）：
  - HTML：`text/html`、`application/xhtml+xml`
  - 纯文本：`text/plain`
  - JSON：`application/json`、`text/json`
  - 其余一律抛 `AdapterError(CODE_ADAPTER_FORMAT_UNSUPPORTED, ...)`。
- **HTML / 纯文本解析规则**：
  - UTF-8 严格解码（失败抛 `CODE_ADAPTER_PARSE_FAILED`）；
  - HTML 使用标准库 `html.parser.HTMLParser` 忽略 `<script>`/`<style>` 内容，将块级标签（`p`/`div`/`br`/`tr`/`li`/`h1`..`h6`/`section`/`article`）转为换行并保留行序；
  - **观测日提取**：
    - 英文：支持 `As of October 30, 2026` / `as of Oct. 30, 2026`（完整 12 月名与标准缩写）及 `on YYYY-MM-DD` / 独立 `YYYY-MM-DD`；
    - 中文：支持 `截至2026年10月30日` / `2026年10月30日`（容忍空白）；
    - 无效日历日期（如 `2026-02-30`）抛 `CODE_ADAPTER_VALUE_INVALID`；缺失观测日抛 `CODE_ADAPTER_PARSE_FAILED`；正文出现多个互不相同观测日且无法唯一确定 CFETS 观测日抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`（相同日期重复出现去重）。
  - **CFETS 点位提取（防 BIS/SDR 干扰）**：
    - 按行扫描，仅在含 `CFETS` 锚点的子句（以中英文句号/分号/换行切分）内匹配：
      - 英文：`CFETS\s+RMB\s+Index[^.;\n]*?(?:stood\s+at|was|at|reached)\s+([+-]?\d+(?:\.\d+)?)`（`re.IGNORECASE`）；
      - 中文：`CFETS\s*人民币汇率指数[^。；\n]*?(?:为|报|收于|达)\s*([+-]?\d+(?:\.\d+)?)`；
    - 无命中 → `CODE_ADAPTER_PARSE_FAILED`；多个命中且点位数值不等 → `CODE_ADAPTER_AMBIGUOUS_RECORD`；值非有限或 `<= 0` → `CODE_ADAPTER_VALUE_INVALID`；
    - `source_locator`：纯文本 `f"text:line={line_no}"`，HTML `f"html:text:line={line_no}"`（1-based 命中行号）。
  - **官方环比 `official_mom_pct` 提取与符号规则**（仅在 CFETS 所在子句提取，严禁串读 BIS/SDR）：
    - 中文正号（上涨/上升/升值/走高）：`(上涨|上升|升值|走高)\s*(\d+(?:\.\d+)?)\s*%` → `+abs(val)`；
    - 中文负号（下跌/下降/贬值/回落/走低）：`(下跌|下降|贬值|回落|走低)\s*(\d+(?:\.\d+)?)\s*%` → `-abs(val)`；
    - 中文零值（持平/不变）：`(持平|不变)` → `0.0`；
    - 英文正号：`(up|rose|increased|gained|appreciated)\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%` → `+abs(val)`；
    - 英文负号：`(down|fell|declined|decreased|dropped|depreciated)\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%` → `-abs(val)`；
    - 英文零值：`\b(unchanged|flat)\b` → `0.0`；
    - **Fail-Closed 方向缺失拦截**：若 CFETS 子句出现百分比数值（如 `较上月末 0.55%` 或 `0.55% from the end of the previous month`）且绝对值 `> 0` 但未命中上述任一方向词 → 抛 `AdapterError(CODE_ADAPTER_PARSE_FAILED, ...)`（绝不猜方向、绝不补 `0.0`）；若子句同时命中多个冲突环比值或冲突方向 → 抛 `AdapterError(CODE_ADAPTER_AMBIGUOUS_RECORD, ...)`；若子句完全未提及环比与 `%` → `official_mom_pct = None`；`-0.0` 归零为 `0.0`。
- **结构化 JSON 解析规则**：
  - 严格 `json.loads`（拒绝非法 JSON；先以 `parse_constant` 显式拦截 `NaN`/`Infinity`/`-Infinity` 抛 `CODE_ADAPTER_VALUE_INVALID`）；
  - 支持顶层单 `dict`（`source_locator="json:root"`）、`{"records": [...]}` 或顶层 `list`（`source_locator=f"json:records[{idx}]"`）；
  - 若多条记录且存在 `series_id` 字段，仅筛选 `series_id == "cfets.rmb_index"`（若单条记录的 `series_id` 非 `"cfets.rmb_index"` 抛 `CODE_ADAPTER_BASIS_MISMATCH`）；筛选结果 0 条抛 `CODE_ADAPTER_PARSE_FAILED`，`> 1` 条抛 `CODE_ADAPTER_AMBIGUOUS_RECORD`；
  - 字段校验：若携带非空 `quote_direction` 或 `time_basis` 抛 `CODE_ADAPTER_BASIS_MISMATCH`；`observed_date` 必填 ISO `YYYY-MM-DD`；`status` 默认 `"reported"`，值域 `{reported, suppressed, withdrawn}`；`reported` 时 `value` 必填有限正数（拒 `bool`/`<=0`/`NaN`/`Inf`）、`official_mom_pct` 可为 `None` 或有限实数（拒 `bool`）；`suppressed`/`withdrawn` 时 `value` 与 `official_mom_pct` 必为 `None`。
- **输出与门禁**：固定 `series_id="cfets.rmb_index"`、`instrument_kind=InstrumentKind.INDEX_LEVEL`、`quote_direction=None`、`time_basis=None`，并经 `gates.check_fx_price_row(row)` 校验通过（捕获 `GateError` 映射 `CODE_ADAPTER_VALUE_INVALID`）。

### 5.3 `parse_fx_bilateral_archive`

```python
def parse_fx_bilateral_archive(
    artifact: RawArtifact,
    *,
    release_id: str,
    report_month: date | None = None,
    allowed_series: Sequence[str] = (USDCNY, USDCNH),
) -> tuple[FxPriceMonthEnd, ...]:
```

- **支持 `media_type`**：CSV（`text/csv`、`application/csv`，`utf-8-sig` + `csv.DictReader`）与 JSON（`application/json`、`text/json`，顶层 `list` 或 `{"records": [...]}`）；其余抛 `CODE_ADAPTER_FORMAT_UNSUPPORTED`。
- **列名/字段契约**：
  - 必含：`series_id`、`observed_date`、`value`、`quote_direction`、`time_basis`；
  - 可选：`report_month`（缺省时优先取函数入参 `report_month`，均缺时按 `observed_date` 当月 1 日推导）、`status`（默认 `"reported"`）、`official_mom_pct`（若出现必须为空/None）。
- **逐行校验规则**：
  - 0 条数据行 → `CODE_ADAPTER_PARSE_FAILED`；
  - `series_id` 须在 `allowed_series` 且 `RULES[series_id].instrument_kind == "bilateral_rate"`（否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - `quote_direction` 须为合法 `QuoteDirection` 枚举值（`cny_per_usd` / `usd_per_cny`，否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - `time_basis` 须与 `fx_monthly.RULES[series_id].time_basis` **严格一致**（`fx.usd_cny` → `"16:30 CST closing"`，`fx.usd_cnh` → `"17:00 HKT closing"`；否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - `official_mom_pct` 非空/`None` → `CODE_ADAPTER_BASIS_MISMATCH`；
  - `status` 值域 `{reported, suppressed, withdrawn}`（否则 `CODE_ADAPTER_VALUE_INVALID`）：`reported` 要求有限正数 `value > 0`（拒 `bool`/`NaN`/`Inf`/`<=0`）；`suppressed`/`withdrawn` 要求 `value` 为 `None` 或 CSV 空串（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `observed_date` 须落入该行 `report_month` 自然月，且若传入函数级 `report_month`（须为月初 `day == 1`）则该行 `report_month` 必等于入参（否则 `CODE_ADAPTER_DATE_OUT_OF_MONTH`）；
  - 同归档内重复 `(series_id, report_month)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  - `source_locator`：CSV `f"csv:row={row_num}"`（数据首行 `row=2`）；JSON `f"json:records[{idx}]"`；
  - 逐行调用 `gates.check_fx_price_row(row)`（`gates.py:205-237`），返回按 `(series_id, report_month)` 排序的 `tuple[FxPriceMonthEnd, ...]`。

### 5.4 `parse_trading_calendar_archive`

```python
def parse_trading_calendar_archive(
    artifact: RawArtifact,
    *,
    require_verifiable: bool = False,
    allowed_series: Sequence[str] = (USDCNY, USDCNH, CFETS),
) -> tuple[TradingCalendarEntry, ...]:
```

- **支持 `media_type`**：CSV（`text/csv`、`application/csv`）与 JSON（`application/json`、`text/json`，顶层 `list` 或 `{"records": [...]}`）；其余抛 `CODE_ADAPTER_FORMAT_UNSUPPORTED`。
- **必含 7 列/字段**：`calendar_version`、`series_id`、`calendar_date`、`expected_value`、`basis`、`coverage_start`、`coverage_end`（缺列或 0 行 → `CODE_ADAPTER_PARSE_FAILED`）。
- **逐行校验规则**：
  - `calendar_version` 非空字符串（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `series_id` 须在 `allowed_series` 且在 `fx_monthly.RULES` 已登记（否则 `CODE_ADAPTER_BASIS_MISMATCH`）；
  - `calendar_date`、`coverage_start`、`coverage_end` 均为合法 ISO `YYYY-MM-DD` 且满足 `coverage_start <= calendar_date <= coverage_end`（否则 `CODE_ADAPTER_VALUE_INVALID`）；
  - `expected_value`：JSON 仅接受原生 `bool`；CSV 仅接受 `"true"` / `"false"`（忽略大小写与首尾空白，拒绝 `"1"`/`"0"`/`""`），非法抛 `CODE_ADAPTER_VALUE_INVALID`；
  - `basis` 非空字符串（空抛 `CODE_ADAPTER_VALUE_INVALID`）；当 `require_verifiable=True` 时，若 `basis.strip().lower() in fx_monthly._GENERIC_CAL_BASIS` 或含 `"synthetic"` / `"fixture"` 子串（与 `fx_monthly.classify_provenance` `L62-64` 严格一致），抛 `AdapterError(CODE_ADAPTER_BASIS_MISMATCH, ...)`；
  - 同归档重复 `(calendar_version, series_id, calendar_date)` → `CODE_ADAPTER_DUPLICATE_RECORD`；
  - 逐行调用 `gates.check_calendar_row(entry)`（`gates.py:188-199`），返回按 `(calendar_version, series_id, calendar_date)` 排序的 `tuple[TradingCalendarEntry, ...]`。

### 5.5 `FxPublishedBatches` 与 `publish_fx_archive_batches`

```python
@dataclass(frozen=True)
class FxPublishedBatches:
    release_manifest: ParquetManifest
    calendar_manifest: ParquetManifest
    fx_manifest: ParquetManifest
    batch_dirs: tuple[Path, ...]   # 固定顺序 (release.path, calendar.path, fx.path)
    out_dir: Path


def publish_fx_archive_batches(
    out_dir: str | Path,
    *,
    batch_prefix: str,
    releases: Sequence[Release],
    calendar_entries: Sequence[TradingCalendarEntry],
    fx_rows: Sequence[FxPriceMonthEnd],
    published_at: datetime,
    schema_version: str = "v1",
) -> FxPublishedBatches:
```

- **前置校验**：
  - `batch_prefix` 必须匹配 `^[A-Za-z0-9][A-Za-z0-9._-]*$` 且不以 `.staging-` 开头（禁止 `/`、`\`、`..`），否则抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`；
  - `published_at` 必须为带时区 `datetime`，否则抛 `AdapterError(CODE_ADAPTER_RELEASE_INVALID, ...)`；
  - `releases`、`calendar_entries`、`fx_rows` 均不得为空，否则抛 `AdapterError(CODE_ADAPTER_VALUE_INVALID, ...)`。
- **固定发布顺序与确定性目录布局**（完全复用 `parquet_batch.publish_parquet_batch`，不新增任何自定义存储格式）：
  1. `core.release`：`dataset="core.release"`、`batch_id=f"{batch_prefix}-release"` → `{out_dir}/core.release/{batch_prefix}-release/{manifest.json,rows.parquet}`（按 `business_key()` 排序后入批）；
  2. `ref.trading_calendar`：`dataset="ref.trading_calendar"`、`batch_id=f"{batch_prefix}-calendar"` → `{out_dir}/ref.trading_calendar/{batch_prefix}-calendar/{manifest.json,rows.parquet}`（按 `business_key()` 排序后入批）；
  3. `fx.price_month_end`：`dataset="fx.price_month_end"`、`batch_id=f"{batch_prefix}-fx"`、`release_batches=(release_manifest.path,)` → `{out_dir}/fx.price_month_end/{batch_prefix}-fx/{manifest.json,rows.parquet}`（按 `business_key()` 排序后入批）。
- **既有异常策略**：上游 `publish_parquet_batch` 抛出的 `PublishError`（如 `BATCH_EXISTS`、`RELEASE_COVERAGE_MISSING`）与 `GateError` 均直接原样透传，不吞错、不绕过任何既有门禁。

---

## 6. Part C：D5.1 复审 S-1/S-2/S-3 收口与 `docs/spec/unified_spec_v1_1.md` 同步清单

### 6.1 `tests/test_rmb_fx_spec_traceability.py` 精确改法（保持 12 条 `test_d5_1_*` 用例）

| 建议编号 | 实测目标位置 | 现状问题 | 具体改法与改后行为 |
|---|---|---|---|
| **S-1** | `check_redaction`（`L575`）与 `test_d5_1_self_test_catches_private_ip_and_redaction_leaks`（`T-11`，`L783`） | `L575` 原始字符串含 4 个反斜杠，仅匹配双反斜杠而漏检真实单反斜杠 Windows 用户路径；`L783` 同样写了 4 反斜杠掩盖缺陷 | 将 `L575` Windows 路径分支中的 4 反斜杠减为 2 反斜杠（如 `C:\\[U]sers\\`，在 raw string 中精确匹配单反斜杠且不自触旧扫描）；将 `L783` 样本改为 `"C:\\U" + "sers\\bob"`（运行时求值为单反斜杠路径），并验证必命中 `private_path` |
| **S-2a** | `check_enum_contracts`（`L520-521`） | 显式 `if name == "CORRECTION_AFFECTED_SECTIONS": continue` 跳过 5 个成员值校验 | 删除 `L520-521` 跳过分支，使 `fx`/`safe`/`yield_spread`/`macro`/`summary` 全部受检（实测 5 项均已存在于 `unified_spec_v1_1.md` L113） |
| **S-2b** | `check_enum_contracts`（`L541-561`） | 未校验 `RELEASE_GATE_TABLE_V1` 三档的 `require_customer_conversion` 字段；`L555` 存在冗余 `elif True:` | 为 `flash` 补断言 `require_customer_conversion is False`、为 `official` 补断言 `require_customer_conversion is True`、为 `correction_notice` 补断言 `require_customer_conversion is False`；将 `L555` 整理为 `else:` |
| **S-3a** | `_balanced_brackets`（`L277-294`） | 仅维护整型 `depth`，放过 `(]` / `{)` 错配括号 | 改为 `stack: list[str] = []` 栈匹配，闭括号必须与栈顶成对弹出且最终栈空；在 `T-12`（`L798-835`）补断言 `assert not _balanced_brackets("(]")` 与 `assert _balanced_brackets("({[]})")` |
| **S-3b** | `_split_sections`（`L297-310`） | `### N.M` 独立成键不写入父章节 `§N`，新增子节会导致声明 `§N` 的 `def` 条目误报 | 解析标题编号 `sec_id` 后，将当前行及后续正文同时追加到当前节 `§N.M` 与各祖先父节（如 `§N`）；在 `T-12` 补断言 `### 7.1` 下声明的符号可被 `§7` 命中 |
| **S-3c** | `SEMANTIC_MARKERS`（`L37-46`）与 `check_symbol_hits`（`L484-489`） | `"pending_release"`（`L44`）与 `"verifiable_source"`（`L45`）被 `L475` 标识符分支提前截获成死键；`L486` `or (first_line.strip(),)` 使未登记纯中文短语退化为恒真 | 删除 `L44-45` 两个死键；当 `markers` 为空元组时直接 `_fail(row, "未登记的纯中文语义条目，需在 SEMANTIC_MARKERS 显式配置稳定代码标记")`；在 `T-12` 补未登记纯中文短语必报错自测 |
| **S-3d** | `check_redaction`（`L575`）与 `T-11`（`L775-795`） | Unix 绝对路径段正则缺少前导边界，公网 URL 含对应段（如 `https://example.org/...`）会误报 | 将 `L575` `private_path` 正则整体收口为 `r"(?:^|(?<=[\s`'\"(\[,=]))/(?:home|Users|root|srv)/|file:///(?:home|Users|root|srv)/|C:\\[U]sers\\|" + "/work" + r"space/agent-loop"`（本规划阶段已用 Python 实测等价正则 `REGEX_CHECK_OK 7 4`）；在 `T-11` 补充公网 URL 含匹配路径段返回 `[]` 的零误报断言 |

### 6.2 `docs/spec/unified_spec_v1_1.md` 同步更新清单

#### (a) 正文最小同步（不改既有 Phase 1a 业务口径）

1. **§2.2（`L42-50`）**：在三层表格旁/补充行登记 `adapter_base.py` 与 `fx_adapter.py`（归属 Canonical 发布前置离线解析适配器，明确注明「纯离线读取本地归档文件并经既有 `gates`/`parquet_batch` 发布，不含外网抓取」）；将 `L50` `（14 个文件）` 更新为 `（16 个文件，含 Phase 1b 纯离线归档解析适配器 2 个）`。
2. **§2.3（`L63-67`）**：新增 1 条依赖方向约束：`adapter_base.py` 与 `fx_adapter.py` 只依赖标准库与 Canonical 发布/只读口径契约，不导入报告/渲染层，不执行任何外网 I/O。
3. **§8.3（`L248-255`）**：补充 `### 8.3.1 Phase 1b 离线解析适配器进展（Task D6a，纯离线）`，明确登记 `adapter_base.py` 与 `fx_adapter.py` 已落地的 8 个核心离线入口（`read_raw_artifact`、`build_release_from_artifact`、`compute_content_signature`、`dedup_decision`、`parse_cfets_index_announcement`、`parse_fx_bilateral_archive`、`parse_trading_calendar_archive`、`publish_fx_archive_batches`），使附录 A 中声明 `§8` 的 8 条 `def <fn>` 章节归属与正文 100% 一致；同时重申外网抓取、SAFE（D6b）、宏观/10Y 利差（D6c）、同刻价差（D6d）及生产写入/镜像/调度仍未获授权。

#### (b) 附录 A 新增行清单（共新增 **28** 行；`<line>`/`<start>-<end>` 须于编码后按实测源码行号填入）

| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处模板 |
|---|---|---|---|---|
| 模块路径 | §2 | `src/domains/rmb_fx/adapter_base.py` | 纯离线适配器公共底座：原始归档校验、SHA-256 防篡改、Release 时点构造与同文件重抓去重 | `src/domains/rmb_fx/adapter_base.py:1` |
| 模块路径 | §2 | `src/domains/rmb_fx/fx_adapter.py` | CFETS 指数公告、双边汇率收盘与交易日历纯离线归档解析及标准 Parquet 批次发布 | `src/domains/rmb_fx/fx_adapter.py:1` |
| 对象与字段 | §3 | `RawArtifact`（5 字段） | `raw_uri`、`raw_sha256`、`byte_size`、`content_bytes`、`media_type` | `src/domains/rmb_fx/adapter_base.py:<s-e>` |
| 对象与字段 | §3 | `FxPublishedBatches`（5 字段） | `release_manifest`、`calendar_manifest`、`fx_manifest`、`batch_dirs`、`out_dir` | `src/domains/rmb_fx/fx_adapter.py:<s-e>` |
| 枚举与常量 | §5 | `DEDUP_NEW` | `new`（同文件重抓去重：首次文件允许入库） | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 枚举与常量 | §5 | `DEDUP_DUPLICATE` | `deduplicated`（同文件重抓去重：同哈希同载荷幂等跳过） | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 枚举与常量 | §5 | `ALLOWED_DEDUP_DECISIONS` | `new`、`deduplicated` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RAW_MISSING` | `ADAPTER_RAW_MISSING` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RAW_EMPTY` | `ADAPTER_RAW_EMPTY` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RAW_HASH_MISMATCH` | `ADAPTER_RAW_HASH_MISMATCH` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_SYMLINK_ESCAPE` | `ADAPTER_SYMLINK_ESCAPE` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RAW_URI_INVALID` | `ADAPTER_RAW_URI_INVALID` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_PARSE_FAILED` | `ADAPTER_PARSE_FAILED` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_FORMAT_UNSUPPORTED` | `ADAPTER_FORMAT_UNSUPPORTED` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_AMBIGUOUS_RECORD` | `ADAPTER_AMBIGUOUS_RECORD` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_VALUE_INVALID` | `ADAPTER_VALUE_INVALID` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_DATE_OUT_OF_MONTH` | `ADAPTER_DATE_OUT_OF_MONTH` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_BASIS_MISMATCH` | `ADAPTER_BASIS_MISMATCH` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_RELEASE_INVALID` | `ADAPTER_RELEASE_INVALID` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 错码 | §7 | `CODE_ADAPTER_DUPLICATE_RECORD` | `ADAPTER_DUPLICATE_RECORD` | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def read_raw_artifact` | 离线原始归档读取：符号链接外逃拦截、非空、SHA-256 防篡改与私有路径 `raw_uri` 拒绝 | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def build_release_from_artifact` | 三种 `AvailabilityBasis` 时点推算（含 `ZoneInfo` DST）与 `gates.check_release` 复核 | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def compute_content_signature` | 契约对象规范化 JSON 的 SHA-256 载荷摘要（排除纯溯源字段） | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def dedup_decision` | 同文件重抓去重判定（`new`/`deduplicated`/同哈希异载荷阻断） | `src/domains/rmb_fx/adapter_base.py:<l>` |
| 公式与门禁 | §8 | `def parse_cfets_index_announcement` | CFETS 月末指数公告离线解析（HTML/文本/JSON、中英文方向与跨月 Fail-Closed） | `src/domains/rmb_fx/fx_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_fx_bilateral_archive` | 双边汇率月末收盘离线归档解析（CSV/JSON、强校验 `time_basis` 与状态一致性） | `src/domains/rmb_fx/fx_adapter.py:<l>` |
| 公式与门禁 | §8 | `def parse_trading_calendar_archive` | 交易日历离线归档解析（CSV/JSON、覆盖窗与 `require_verifiable` 占位拦截） | `src/domains/rmb_fx/fx_adapter.py:<l>` |
| 公式与门禁 | §8 | `def publish_fx_archive_batches` | 串联 `publish_parquet_batch` 依次原子发布 `core.release`、`ref.trading_calendar`、`fx.price_month_end` | `src/domains/rmb_fx/fx_adapter.py:<l>` |

#### (c) 附录 A 新增后各分类精确计数推算

| 类别 | `e46871eb` 基线 | 本任务新增 | 同步后精确总数 | 说明 |
|---|---:|---:|---:|---|
| `模块路径` | 14 | **+2** | **16** | 新增 `adapter_base.py`、`fx_adapter.py` |
| `对象与字段` | 22 | **+2** | **24** | 新增 `RawArtifact`、`FxPublishedBatches` |
| `枚举与常量` | 26 | **+3** | **29** | 新增 `DEDUP_NEW`、`DEDUP_DUPLICATE`、`ALLOWED_DEDUP_DECISIONS` |
| `错码` | 195 | **+13** | **208** | 新增 13 个 `CODE_ADAPTER_*`（`CODE_*` `87 → 100`，非 `CODE_*` 维持 `108`） |
| `公式与门禁` | 22 | **+8** | **30** | 新增 8 个核心 `def <fn>` 入口 |
| **合计** | **279** | **+28** | **307** | `16 + 24 + 29 + 208 + 30 = 307` |

---

## 7. 测试设计（`tests/test_rmb_fx_fx_adapter.py`）

### 7.1 结构与延迟导入硬约束

- **文件名**：`tests/test_rmb_fx_fx_adapter.py`（天然同时命中 CI `tests/test_rmb_fx_*.py` 与 `tests/` 两个步骤，零改动 `ci.yml`）。
- **延迟导入硬约束**：文件顶层**严禁** `import` 或 `from ... import` `adapter_base` 与 `fx_adapter`；必须提供轻量加载辅助函数（如 `_load_adapters()`，在各条 `test_d6a_*` 测试体内通过 `importlib.import_module("src.domains.rmb_fx.adapter_base")` / `importlib.import_module("src.domains.rmb_fx.fx_adapter")` 延迟导入），确保在负向对照 A 删除新模块时，pytest 收集阶段零 error、16 条用例逐条精准 `failed`。
- **脱敏硬约束**：测试内构造私有路径负向样例一律使用运行时字符串拼接（如 `"/h" + "ome/alice/raw.html"`、`"C:\\U" + "sers\\bob\\raw.html"`），禁止源码出现字面违规路径。

### 7.2 16 条 `test_d6a_*` 用例清单

| # | 用例名 | 覆盖范围与核心断言要点 |
|---|---|---|
| 1 | `test_d6a_read_raw_artifact_happy_path_and_hash_verify` | 读取 `tmp_path` 文件；断言 `raw_sha256` 64 位小写 hex、`byte_size`、`content_bytes`、`media_type` 归一化及 `expected_raw_sha256` 一致通过 |
| 2 | `test_d6a_read_raw_artifact_fail_closed_boundaries` | 断言缺失文件→`ADAPTER_RAW_MISSING`、0 字节→`ADAPTER_RAW_EMPTY`、篡改哈希→`ADAPTER_RAW_HASH_MISMATCH`、符号链接逃逸 `archive_root`（含悬空软链）→`ADAPTER_SYMLINK_ESCAPE`、私有路径 `raw_uri`→`ADAPTER_RAW_URI_INVALID` |
| 3 | `test_d6a_build_release_three_availability_bases_and_dst` | 覆盖 `VERIFIED_TIMESTAMP`、`VERIFIED_DATE_ONLY`（含 `Asia/Shanghai` 与 `America/New_York` 跨 DST 切换日前后次日 `00:00:00` 偏移核验）、`FIRST_SEEN`；断言均过 `gates.check_release` 且 `available_at` 精确相等 |
| 4 | `test_d6a_build_release_invalid_inputs_mapped_to_adapter_error` | 断言无时区时间、未知 IANA 时区、`VERIFIED_DATE_ONLY` 误传 `datetime` 或混传 `published_at`、`FIRST_SEEN` `fetched_at < first_seen_at`、空字段均映射为 `AdapterError(CODE_ADAPTER_RELEASE_INVALID)` |
| 5 | `test_d6a_dedup_decision_idempotent_and_conflict_blocked` | 断言 `compute_content_signature` 忽略 `release_id`/`source_locator`、对业务值变化敏感；`dedup_decision` 新哈希返回 `"new"`、同哈希同载荷返回 `"deduplicated"`、同哈希异载荷抛 `ADAPTER_AMBIGUOUS_RECORD` 且不修改 `existing` |
| 6 | `test_d6a_cfets_parse_english_html_and_text_anchor_2026_10` | 英文 HTML 与纯文本公告（含 2026-10 锚点 `2026-10-30` / `103.77` / `up 0.55%` 且同段含 BIS/SDR 干扰句），断言 `official_mom_pct == 0.55`、`quote_direction is None`、`time_basis is None`、`source_locator` 命中 `html:text:line=N` / `text:line=N` 并过 `gates.check_fx_price_row` |
| 7 | `test_d6a_cfets_parse_chinese_directions_up_down_flat` | 中文「上涨/升值」（`+`）、「下跌/贬值」（`-`）、「持平」（`0.0`，无 `-0.0`）与英文 `down`（`-`）/`unchanged`（`0.0`），断言符号与数值精确正确 |
| 8 | `test_d6a_cfets_parse_structured_json_reported_and_non_reported` | JSON 单对象（`json:root`）与 `records` 列表（`json:records[i]`），覆盖 `reported`、`suppressed`/`withdrawn`（`value=None, official_mom_pct=None`）；不支持 `media_type` 抛 `ADAPTER_FORMAT_UNSUPPORTED` |
| 9 | `test_d6a_cfets_parse_fail_closed_date_direction_conflict_and_value` | 断言缺失点位/缺失观测日/非零环比缺方向词→`ADAPTER_PARSE_FAILED`；多冲突 CFETS 点位/多冲突观测日→`ADAPTER_AMBIGUOUS_RECORD`；值 `<= 0` 或 `NaN`/`Inf`→`ADAPTER_VALUE_INVALID`；JSON 带 `quote_direction`/`time_basis`→`ADAPTER_BASIS_MISMATCH` |
| 10 | `test_d6a_cfets_parse_report_month_inference_vs_explicit_check` | 专测 D6a-2：`report_month=None` 自动推导月初；显式匹配月份通过；显式跨月→`ADAPTER_DATE_OUT_OF_MONTH`；非月初 `day != 1`→`ADAPTER_VALUE_INVALID`；JSON 内嵌 `report_month` 冲突→`ADAPTER_DATE_OUT_OF_MONTH` |
| 11 | `test_d6a_bilateral_archive_csv_and_json_roundtrip` | `fx.usd_cny`（`16:30 CST closing`）与 `fx.usd_cnh`（`17:00 HKT closing`）CSV/JSON 往返解析，断言字段一致、`official_mom_pct is None`、`source_locator` 为 `csv:row=2..`/`json:records[0..]` |
| 12 | `test_d6a_bilateral_archive_fail_closed_basis_status_and_duplicates` | 断言 `time_basis` 错配→`ADAPTER_BASIS_MISMATCH`、带非空 `official_mom_pct`→`ADAPTER_BASIS_MISMATCH`、`suppressed`/`withdrawn` 空值通过但非空值→`ADAPTER_VALUE_INVALID`、跨月→`ADAPTER_DATE_OUT_OF_MONTH`、重复 `(series_id, report_month)`→`ADAPTER_DUPLICATE_RECORD` |
| 13 | `test_d6a_trading_calendar_archive_csv_json_and_verifiable_guard` | CSV/JSON 解析 3 序列交易日历；断言 `require_verifiable=True` 拒绝 `_GENERIC_CAL_BASIS` 与 `synthetic`/`fixture` 占位词（`ADAPTER_BASIS_MISMATCH`）；重复键→`ADAPTER_DUPLICATE_RECORD`；越界日期或非法布尔→`ADAPTER_VALUE_INVALID` |
| 14 | `test_d6a_publish_fx_archive_batches_order_and_determinism` | 断言 `core.release → ref.trading_calendar → fx.price_month_end` 顺序原子发布、目录名与 `manifest.json` 正确引用同根 `release_batches`、非法 `batch_prefix`/空列表/naive `published_at` 抛 `AdapterError`、重复发布同前缀透传 `PublishError("BATCH_EXISTS", ...)` |
| 15 | `test_d6a_e2e_verifiable_source_flash_v1_closed_loop` | 完整 6 步端到端离线闭环（详见第 7.3 节），验证首个全量 `verifiable_source` 归类 `flash v1` 闭环 |
| 16 | `test_d6a_e2e_verifiable_source_flash_v1_byte_for_byte_determinism` | 两独立 `tmp_path` 以相同输入与固定时点重跑完整闭环，断言 `snapshot.json`、`report.md`、`checklist.json`、`render_manifest.json` 逐字节一致、四哈希完全相等 |

### 7.3 6 步端到端闭环步骤清单与断言（`test_d6a_e2e_verifiable_source_flash_v1_closed_loop`）

1. **Step 1（离线归档生成、读取、去重与解析）**：在 `tmp_path / "archives"` 生成 2026-09 基期与 2026-10 当期归档（CFETS 2026-10 锚点 `2026-10-30 / 103.77 / +0.55%`；2026-09 基期与双边汇率样本注释标明为归档格式验证样本；公开合规 `https://www.chinamoney.com.cn/...`、逻辑 `archive://...` 与非占位日历 `basis`），依次调用 `read_raw_artifact` → `build_release_from_artifact` → `parse_cfets_index_announcement` / `parse_fx_bilateral_archive` / `parse_trading_calendar_archive(require_verifiable=True)`，并用 `compute_content_signature` + `dedup_decision` 断言首次全为 `"new"`、原文件同载荷重跑返回 `"deduplicated"`。
2. **Step 2（标准 Parquet 批次原子发布）**：调用 `publish_fx_archive_batches(...)` 发布 3 个 Canonical 批次，断言 `len(published.batch_dirs) == 3`、`manifest.json` 与 `rows.parquet` 均存在且 `fx_manifest.release_batches` 含同根 `core.release` 清单哈希。
3. **Step 3（`FxStore` 加载与 `flash v1` 快照构建）**：`FxStore().load(published.batch_dirs)` → `build_report_snapshot(report_month=date(2026, 10, 1), base_month=date(2026, 9, 1), report_kind="flash", report_version=1, rules_version="v1.1", fx_store=store, as_of=..., generated_at=...)`；断言 `snapshot_status == "ready"`、`ready_for_render is True`、`blockers == []`、**`len(provenance["verifiable_source"]) == 6` 且 `provenance["synthetic_fixture"] == []`**。
4. **Step 4（快照原子落盘与上游批次复验）**：`write_report_snapshot(built, report_root)` → `verify_snapshot_inputs(written_snap.snapshot, published.batch_dirs)`；断言返回 3 条上游 `BatchRef` 且与磁盘清单哈希完全一致。
5. **Step 5（只读离线渲染与三文件落盘）**：`render_report(written_snap.snapshot_dir)` → `write_rendered_report(rendered, report_root)`；断言 `report.md` **不含**合成夹具警示（含 `"—（本期无合成夹具条目）"`），准确呈现 CFETS `103.77`、`+0.55%`、点位重算环比与勾稽差值 `pp`，以及双边 `rmb_appreciation_pct`、`16:30 CST closing`、`17:00 HKT closing`。
6. **Step 6（渲染产物防篡改联检）**：`verify_rendered_report(written_render.render_dir, snapshot_dir=written_snap.snapshot_dir)`；断言三文件哈希、`render_sha256`、9 项元信息与源快照联检全部通过。

### 7.4 全量测试计数推算

| 组别 | 测试范围 | `e46871eb` 基线 | 本任务新增 | 期望通过数 |
|---|---|---:|---:|---:|
| ① | `tests/test_rmb_fx_policy_events.py` | 7 | +0 | **7** |
| ② | `tests/test_rmb_fx_renderer.py` | 20 | +0 | **20** |
| ③ | `tests/test_rmb_fx_report_snapshot.py` | 39 | +0 | **39** |
| ④ | 既有定向（`fx_monthly` 34 + `monthly` 24 + `parquet` 13） | 71 | +0 | **71** |
| ⑤ | `tests/test_rmb_fx_spec_traceability.py`（S-1/S-2/S-3 收口） | 12 | +0 | **12** |
| ⑥ | **新增**：`tests/test_rmb_fx_fx_adapter.py` | 0 | **+16** | **16** |
| ⑦ | `tests/test_rmb_fx_*.py`（CI Step 6） | 311 | **+16** | **327** |
| ⑧ | `tests/` 全量（CI Step 7，含 25 条非 `rmb_fx` 用例） | 336 | **+16** | **352** |

自洽校验：`311 + 16 = 327`；`336 + 16 = 352`；`352 - 327 = 25`。

---

## 8. 负向对照方案（隔离副本执行，零主工作区污染）

所有负向对照**严禁**在主工作区修改文件，必须在 `/tmp/negctl_d6a_*` 独立副本与冻结隔离镜像中执行并在结束后立即清理：

### 8.1 对照 A：移除新适配器模块至 `base_sha` 状态 → `test_d6a_*` 逐条精准 `failed`（零 collection error）

```bash
rm -rf /tmp/negctl_d6a_a && cp -a <ISOLATED_CHECKOUT> /tmp/negctl_d6a_a
rm -f /tmp/negctl_d6a_a/src/domains/rmb_fx/adapter_base.py \
      /tmp/negctl_d6a_a/src/domains/rmb_fx/fx_adapter.py

docker run --rm --network none -v /tmp/negctl_d6a_a:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py"; echo "NEGCTL_A_EXIT=$?"

rm -rf /tmp/negctl_d6a_a
```

- **期望输出**：精确 **`16 failed`**（`0 passed, 0 skipped, 0 errors`），退出码 **`NEGCTL_A_EXIT=1`**，**零 collection error**（验证延迟导入生效，16 条 `test_d6a_*` 均真实依赖新模块）。

### 8.2 对照 B：回退 `test_rmb_fx_spec_traceability.py` 的 S-1/S-2/S-3 修复与规范同步 → 对应自测与门禁精准失败

```bash
# B1：在独立副本中，将 test_rmb_fx_spec_traceability.py 的纯函数部分回退至 base_sha e46871eb，
#     同时保留本轮 S-1/S-2/S-3 增强后的自测用例段，验证旧实现无法通过新自测
rm -rf /tmp/negctl_d6a_b1 && cp -a <ISOLATED_CHECKOUT> /tmp/negctl_d6a_b1
python3 -c '
import subprocess
from pathlib import Path
old_src = subprocess.check_output(
    ["git", "-C", "/tmp/negctl_d6a_b1", "show", "e46871ebfacbd72b926a740d5bdd125d1603f69c:tests/test_rmb_fx_spec_traceability.py"],
    text=True,
)
new_src = Path("/tmp/negctl_d6a_b1/tests/test_rmb_fx_spec_traceability.py").read_text(encoding="utf-8")
marker = "# pytest 用例（T-01 ~ T-12）"
assert marker in old_src and marker in new_src
merged = old_src.split(marker, 1)[0] + marker + new_src.split(marker, 1)[1]
Path("/tmp/negctl_d6a_b1/tests/test_rmb_fx_spec_traceability.py").write_text(merged, encoding="utf-8")
'
docker run --rm --network none -v /tmp/negctl_d6a_b1:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py -k self_test"; echo "NEGCTL_B1_EXIT=$?"
rm -rf /tmp/negctl_d6a_b1

# B2：在独立副本中仅将 docs/spec/unified_spec_v1_1.md 回退至 e46871eb（保留新模块与追踪测试），
#     验证规范追踪门禁对新增 2 模块与 13 条 CODE_ADAPTER_* 错码真实生效
rm -rf /tmp/negctl_d6a_b2 && cp -a <ISOLATED_CHECKOUT> /tmp/negctl_d6a_b2
git -C /tmp/negctl_d6a_b2 checkout e46871ebfacbd72b926a740d5bdd125d1603f69c -- docs/spec/unified_spec_v1_1.md
docker run --rm --network none -v /tmp/negctl_d6a_b2:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"; echo "NEGCTL_B2_EXIT=$?"
rm -rf /tmp/negctl_d6a_b2
```

- **期望输出**：
  - **B1**：精确 **`2 failed, 3 passed, 7 deselected`**（`NEGCTL_B1_EXIT=1`，`0 errors`），精准失败于 `test_d5_1_self_test_catches_private_ip_and_redaction_leaks`（`T-11`，捕获 S-1 单反斜杠漏检与 S-3 URL 路径误报）及 `test_d5_1_self_test_catches_symbol_line_drift`（`T-12`，捕获 S-3 错配括号、父章节聚合与纯中文恒真兜底）。
  - **B2**：精确 **`2 failed, 10 passed`**（`NEGCTL_B2_EXIT=1`，`0 errors`），精准失败于 `test_d5_1_spec_exists_utf8_and_module_paths_exact_match`（捕获缺失 `adapter_base.py`/`fx_adapter.py`）及 `test_d5_1_ast_error_codes_bidirectional_parity`（捕获缺失 13 条 `CODE_ADAPTER_*` 错码）。

---

## 9. 验收标准（AC-1 ~ AC-12）

`report.md` 必须严格逐条沿用 `AC-1` ~ `AC-12` 原始编号，**严禁合并、删减或重排**，每条须附真实可复现命令与输出证据：

- **AC-1（路径范围与禁改边界）**：`git diff --name-only e46871eb..HEAD` 仅含允许 6 处路径（且 `request.md` 与 `plan.md` 零改动）；既有 14 个 `src/domains/rmb_fx/*.py` 模块零改动；除 `tests/test_rmb_fx_spec_traceability.py` 外其余全部既有测试文件（实测 25 个）与 `tests/fixtures/` 零改动；`requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/` 零改动；无新增第三方依赖、无外网请求。
- **AC-2（三项决策 D6a-1 / D6a-2 / D6a-3 定稿落地）**：`compute_content_signature` + `dedup_decision` 无状态去重（`new`/`deduplicated`/同哈希异载荷抛 `ADAPTER_AMBIGUOUS_RECORD`）、CFETS `report_month` 可选推断与显式交叉校验（跨月抛 `ADAPTER_DATE_OUT_OF_MONTH`）、归档样例全在 `tmp_path` 动态生成（仓库无静态外部归档污染）。
- **AC-3（Part A 公共底座 `adapter_base.py` 完备性）**：`AdapterError`、13 个 `CODE_ADAPTER_*` 常量、`DEDUP_*` 常量、`RawArtifact`、`read_raw_artifact`（含符号链接外逃、空/缺文件、SHA-256 防篡改、私有路径 `raw_uri` 拒绝）、`build_release_from_artifact`（三种 `AvailabilityBasis` + `ZoneInfo` DST 处理 + `gates.check_release` 复核与统一映射）、`compute_content_signature`、`dedup_decision` 完整实现，仅用标准库与既有契约。
- **AC-4（Part B CFETS/FX 离线适配器 `fx_adapter.py` 完备性）**：`parse_cfets_index_announcement`（HTML/文本/JSON、中英文方向词符号规则、防 BIS/SDR 误抓、Fail-Closed 边界）、`parse_fx_bilateral_archive`（CSV/JSON、严格对齐 `RULES[sid].time_basis`、`official_mom_pct` 必为 `None`、`suppressed`/`withdrawn` 一致性）、`parse_trading_calendar_archive`（CSV/JSON、`require_verifiable=True` 拒占位 `basis`）、`publish_fx_archive_batches`（串联 `publish_parquet_batch` 按 `core.release → ref.trading_calendar → fx.price_month_end` 原子发布并返回 `FxPublishedBatches`）完整实现，且仅引用 `CODE_ADAPTER_*` 常量、不绕过既有门禁。
- **AC-5（Part C D5.1 复审 S-1 / S-2 / S-3 收口）**：`tests/test_rmb_fx_spec_traceability.py` 完成 S-1（单反斜杠 Windows 路径正则与 `T-11`）、S-2（恢复 `CORRECTION_AFFECTED_SECTIONS` 校验与 `RELEASE_GATE_TABLE_V1` 三档 `require_customer_conversion` 断言）、S-3（栈匹配 `_balanced_brackets`、父章节聚合 `_split_sections`、清理 2 死键与禁纯中文恒真兜底、Unix 路径前导边界排 URL 误报与自测断言），保持 12 条用例全绿。
- **AC-6（Part C 统一规范 v1.1 同步与追踪 CI 全绿）**：`docs/spec/unified_spec_v1_1.md` 同步更新 §2、§8 与附录 A（总行 `279 → 307`，精确分类：`模块路径 16 / 对象与字段 24 / 枚举与常量 29 / 错码 208 / 公式与门禁 30`），不改既有 Phase 1a 业务口径；`tests/test_rmb_fx_spec_traceability.py` 精确 `12 passed` 且 `suggest_appendix_updates` 返回 `[]`。
- **AC-7（首个 `verifiable_source` 归类 `flash v1` 6 步端到端闭环与确定性）**：`tests/test_rmb_fx_fx_adapter.py` 16 条 `test_d6a_*`（延迟导入）全绿；6 条 `(series_id, month)` 全部落入 `provenance["verifiable_source"]`、`synthetic_fixture == []`，`flash v1` Markdown 不含合成夹具警示，准确呈现 CFETS 2026-10 锚点 `103.77 / +0.55%` 与勾稽差值、双边 `rmb_appreciation_pct` 与 `time_basis`，`verify_snapshot_inputs` 与 `verify_rendered_report` 全通过，且两次独立运行四文件逐字节一致。
- **AC-8（负向对照 A 与 B 有效且零 collection error）**：在独立 `/tmp/negctl_d6a_*` 副本执行：对照 A 精确 `16 failed`（`NEGCTL_A_EXIT=1`, 0 errors）；对照 B1 精确 `2 failed, 3 passed, 7 deselected`（`NEGCTL_B1_EXIT=1`, 0 errors）；对照 B2 精确 `2 failed, 10 passed`（`NEGCTL_B2_EXIT=1`, 0 errors）；临时副本全部清理，主工作区零污染。
- **AC-9（本地隔离 8 组测试全绿与精确计数）**：在冻结镜像、`--network none`、`:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp` 下全组退出码 `0`、`0 failed / 0 skipped / 0 errors`，精确计数：`policy_events` **7** / `renderer` **20** / `report_snapshot` **39** / 既有定向 **71** / `test_rmb_fx_spec_traceability.py` **12** / 新增 `test_rmb_fx_fx_adapter.py` **16** / `test_rmb_fx_*.py` **327** / `tests/` 全量 **352**。
- **AC-10（双绿评审门槛）**：评审裁决遵循 `.ai/policies/ci-gate.md` 的双绿门槛（本地隔离 + GitHub Actions 同 SHA 双绿）。
- **AC-11（全量脱敏红线零违规）**：新增 2 个源码模块、新增测试文件、修订后的追踪测试、`unified_spec_v1_1.md`、`report.md` 及全部提交 diff 经 `check_redaction` 扫描零命中（零私网 IP、零私有绝对路径、零个人邮箱、零凭据令牌、零废弃旧路径）。
- **AC-12（交付物结构、提交拆分与合并纪律）**：实现提交（`impl_sha`）与报告提交（`report_sha`）分离（`impl_sha..report_sha` 仅改动 `.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/`）；`report.md` 严格沿用 `AC-1` ~ `AC-12` 原始编号并含手写四段（`plan_decisions` / `new_modules` / `negative_control` / `deviations`），后续勘误严格遵守 append-only 纪律；作者统一为 `hermes <hermes@local>`；合并至 `main` 保留 **merge commit**（禁止 squash merge）。

---

## 10. 本地验证命令与期望输出

全部命令在冻结镜像 `local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210`、`--network none`、只读挂载 `:ro`、`PYTHONPATH=/workspace`、`PYTHONDONTWRITEBYTECODE=1`、`HOME=/tmp`（不挂载生产数据目录）下针对 `impl_sha` 执行：

```bash
# 0. 记录 40 位 impl_sha、改动路径清单与容器依赖版本
git rev-parse HEAD
git diff --name-only e46871ebfacbd72b926a740d5bdd125d1603f69c..HEAD
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "import sys, duckdb, pytest; print('python', sys.version.split()[0], 'duckdb', duckdb.__version__, 'pytest', pytest.__version__)"

# 1. policy_events（期望：7 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_policy_events.py"

# 2. renderer（期望：20 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_renderer.py"

# 3. report_snapshot（期望：39 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_report_snapshot.py"

# 4. 既有定向基线（期望：71 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_monthly.py tests/test_rmb_fx_monthly.py tests/test_rmb_fx_parquet.py"

# 5. 规范追踪测试单文件（期望：12 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_spec_traceability.py"

# 6. 新增 CFETS/FX 适配器测试单文件（期望：16 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_fx_adapter.py"

# 7. rmb_fx 全量回归（对应 CI Run rmb_fx tests；期望：327 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/test_rmb_fx_*.py"

# 8. 仓库全量回归（对应 CI Run full test suite；期望：352 passed，退出码 0）
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint sh local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 \
  -c "pytest -q -p no:cacheprovider tests/"

# 9. 禁改边界零改动检查（输出必须全部为空或仅标注允许项）
git diff --name-only e46871ebfacbd72b926a740d5bdd125d1603f69c..HEAD -- \
  requirements.txt .github/workflows/ci.yml tests/fixtures/ \
  src/domains/rmb_fx/__init__.py src/domains/rmb_fx/contracts.py src/domains/rmb_fx/fx_monthly.py \
  src/domains/rmb_fx/gates.py src/domains/rmb_fx/monthly.py src/domains/rmb_fx/parquet_batch.py \
  src/domains/rmb_fx/policy_events.py src/domains/rmb_fx/publish.py src/domains/rmb_fx/renderer.py \
  src/domains/rmb_fx/report_snapshot.py src/domains/rmb_fx/safe_view.py src/domains/rmb_fx/versioning.py \
  src/domains/rmb_fx/view.py src/domains/rmb_fx/yield_spread.py
git diff --name-only e46871ebfacbd72b926a740d5bdd125d1603f69c..HEAD -- tests/ \
  | grep -Ev '^tests/(test_rmb_fx_fx_adapter|test_rmb_fx_spec_traceability)\.py$' || echo "ONLY_ALLOWED_TEST_FILES"

# 10. 附录 A 分类计数核验 + suggest_appendix_updates 为空 + 全改动文件脱敏扫描
docker run --rm --network none -v <ISOLATED_CHECKOUT>:/workspace:ro -w /workspace \
  -e PYTHONPATH=/workspace -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --entrypoint python3 local/finance-data-mcp:0.3.0-rmbfx-candidate-20261210 -c '
from collections import Counter
from pathlib import Path
from tests.test_rmb_fx_spec_traceability import (
    check_redaction, load_spec_text, parse_appendix_rows, suggest_appendix_updates,
)

spec_path = Path("docs/spec/unified_spec_v1_1.md")
rows, errs = parse_appendix_rows(load_spec_text(spec_path))
assert not errs, errs
counts = Counter(r.category for r in rows)
expected = {"模块路径": 16, "对象与字段": 24, "枚举与常量": 29, "错码": 208, "公式与门禁": 30}
assert len(rows) == 307 and dict(counts) == expected, (len(rows), dict(counts))
suggestions = suggest_appendix_updates(spec_path, Path("src/domains/rmb_fx"))
assert suggestions == [], suggestions
print("APPENDIX_COUNT_OK 307 err=208 SUGGESTIONS_EMPTY")
for target in (
    spec_path,
    Path("src/domains/rmb_fx/adapter_base.py"),
    Path("src/domains/rmb_fx/fx_adapter.py"),
    Path("tests/test_rmb_fx_fx_adapter.py"),
    Path("tests/test_rmb_fx_spec_traceability.py"),
):
    hits = check_redaction(target.read_text(encoding="utf-8"))
    assert not hits, f"{target}: {hits}"
print("REDACTION_CLEAN")
'
```

---

## 11. 交付与提交规范

### 11.1 提交拆分与 PR 流程

1. **实现提交（`impl_sha`）**：仅包含 5 个允许实现文件：`src/domains/rmb_fx/adapter_base.py`、`src/domains/rmb_fx/fx_adapter.py`、`tests/test_rmb_fx_fx_adapter.py`、`tests/test_rmb_fx_spec_traceability.py`、`docs/spec/unified_spec_v1_1.md`（建议提交信息：`feat(rmb_fx): add offline adapter base, CFETS/FX archive adapter and close D5.1 review items (Task D6a)`）。所有第 8 节负向对照与第 10 节隔离测试均针对 `impl_sha` 执行并记录完整 40 位 SHA。
2. **报告提交（`report_sha`）**：在 `impl_sha` 之上单独提交 `.ai/tasks/20261215-rmb-fx-adapter-cfets-fx/round-01/` 交接产物（含 `report.md`，不改动 `request.md` 与 `plan.md`；建议提交信息：`docs(ai): round-01 implementation report for 20261215-rmb-fx-adapter-cfets-fx`）。须确保 `git diff --name-only impl_sha..report_sha` 仅含该任务目录文件，符合 `.ai/policies/ci-gate.md` §2.3。
3. **PR 与合并纪律**：推送 `feat/rmb-fx-adapter-cfets-fx` 并创建面向 `main` 的 PR；待 GitHub Actions `CI / test` 在最新 `pr_head_sha` 双步骤跑绿（`327 passed` / `352 passed`）后交 `agy` 独立评审；合并至 `main` 时**保留 merge commit**（禁止 squash merge；若 PR 为 draft，须经 GraphQL `markPullRequestReadyForReview` 转 ready 再由负责人合并）。

### 11.2 `report.md` 必备手写四段与 Append-Only 勘误原则

`report.md` 除元信息、完整 40 位 SHA、隔离测试原始输出与 `AC-1` ~ `AC-12` 验收对账表外，必须包含以下 4 个手写具名段落（不可省略或合并）：
1. **`plan_decisions`**：逐条确认 D6a-1（`compute_content_signature` + `dedup_decision`）、D6a-2（CFETS `report_month` 推断与校验）、D6a-3（`tmp_path` 归档样例）的最终落地签名与行为；
2. **`new_modules`**：概述 `adapter_base.py` 与 `fx_adapter.py` 的导出接口、13 条 `CODE_ADAPTER_*` 错码、与既有 `gates`/`parquet_batch` 的衔接点、D5.1 S-1/S-2/S-3 收口结果及附录 A `279 → 307`（错码 `195 → 208`）实测计数；
3. **`negative_control`**：记录对照 A、B1、B2 在 `/tmp/negctl_d6a_*` 的真实命令、退出码、精准失败用例清单与清理确认；
4. **`deviations`**：如实披露实施过程中与本计划的任何偏离或边界微调（无偏离时明确写「无偏离」）。

**Append-Only 勘误纪律**：`report.md` 发布后如需回填云端 `run_id` 或勘正笔误，一律在文末追加新勘误小节（如 `## 勘误与补充（append-only）`），**严禁回改或删除已发布的既有段落**。

### 11.3 提交作者与脱敏红线

- **提交作者**：统一使用 `hermes <hermes@local>`。
- **脱敏红线**：所有代码、测试、规范、报告与提交信息严禁出现私网 IP、私有绝对路径、个人邮箱、凭据令牌或历史废弃旧路径；测试与正则中的私有路径样本均通过拆分拼接或正则字符类构造，确保全仓与 diff 零命中。

---

## 12. 明确不做与风险防控

### 12.1 明确不做（Non-Goals）

- **绝不修改既有 14 个 `src/domains/rmb_fx/` 模块**：若实施中发现任何需求看似必须改动既有 14 个核心模块方可实现，**立即停机、不予改动**，并在 `deviations` 中标明「不建议做」及纯适配器侧替代方案（例如：利用 `BatchSpec` + 既有 `publish_parquet_batch` 串联发布，绝不修改 `parquet_batch.py` 或 `gates.py`；利用 `importlib` 直接导入新模块，绝不修改 `__init__.py`）；
- 不修改除 `tests/test_rmb_fx_spec_traceability.py` 外的既有 25 个测试文件与 `tests/fixtures/`；
- 不修改 `requirements.txt`、`.github/workflows/ci.yml`、历史 `.ai/tasks/`、Docker 镜像与生产数据目录；
- 不实现任何外网 HTTP/Socket 抓取、重试或调度；
- 本轮不含 SAFE 适配器（留 D6b）、宏观/10Y 利差适配器（留 D6c）、同刻在岸/离岸价差（留 D6d）。

### 12.2 风险与防控清单

1. **AST 错码在 `fx_adapter.py` 重复计数导致追踪测试失败**：防控——13 个 `CODE_ADAPTER_*` 仅在 `adapter_base.py` 顶层定义，`fx_adapter.py` 仅导入并传递常量名，严禁写裸字符串错码字面量。
2. **源码/测试自身触发 `check_redaction` 误报**：防控——`adapter_base.py` 私有路径拦截正则与测试负向样本均使用字符类或运行时字符串拼接，执行第 10 节第 10 项全量脱敏扫描确保 0 命中。
3. **CFETS 公告同时包含 BIS/SDR 篮子指数导致误抓点位或环比**：防控——仅在命中 `CFETS` 锚点的独立子句内匹配点位与环比，多冲突值一律报 `CODE_ADAPTER_AMBIGUOUS_RECORD`。
4. **测试文件顶层 import 新模块导致负向对照 A 出现 collection error**：防控——强制延迟导入，确保缺失新模块时 16 条 `test_d6a_*` 逐条精准 `failed`（`0 errors`）。
5. **`datetime` 为 `date` 子类导致的类型误判**：防控——在 `build_release_from_artifact`（`VERIFIED_DATE_ONLY`）与 `report_month` 校验中显式拒绝 `isinstance(x, datetime)`。
6. **夏令时切换日 `VERIFIED_DATE_ONLY` 偏移与 `gates.check_release` 漂移**：防控——严格沿用 `datetime.combine(published_date + timedelta(days=1), time(0, 0), tzinfo=ZoneInfo(source_timezone))`，并经 `gates.check_release` 二次核验，同时在 `test_d6a_build_release_three_availability_bases_and_dst` 覆盖 `America/New_York` 跨 DST 日历测试。
7. **附录 A 行号手工估算漂移**：防控——完成代码定稿后读取实测行号写入附录 A，并运行 `suggest_appendix_updates(...) == []` 与 `pytest tests/test_rmb_fx_spec_traceability.py` 双重校验。
8. **负向对照污染主工作区**：防控——全部在 `/tmp/negctl_d6a_{a,b1,b2}` 独立副本执行并在命令末尾立即 `rm -rf` 清理。
