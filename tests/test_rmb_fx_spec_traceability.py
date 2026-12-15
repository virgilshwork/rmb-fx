"""规范追踪自动化校验（Task D5.1）。

以纯标准库（ast / re / pathlib / tokenize / importlib）校验
``docs/spec/unified_spec_v1_1.md`` 附录 A 与 ``src/domains/rmb_fx/`` 源码的一致性，
使规范在 Phase 1b 改动代码时不会静默失步。

本文件同时被 CI 的 ``tests/test_rmb_fx_*.py`` 与 ``tests/`` 两个步骤覆盖。
"""
from __future__ import annotations

import ast
import enum
import importlib
import re
import tokenize
from collections import Counter
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from types import MappingProxyType

try:  # pytest 仅在测试运行期需要
    import pytest
except Exception:  # pragma: no cover - 允许纯函数离线导入
    pytest = None

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = REPO_ROOT / "docs" / "spec" / "unified_spec_v1_1.md"
SRC_DIR = REPO_ROOT / "src" / "domains" / "rmb_fx"

CATEGORIES = ("模块路径", "对象与字段", "枚举与常量", "错码", "公式与门禁")
REF_RE = re.compile(r"^(src/domains/rmb_fx/[A-Za-z0-9_]+\.py):(\d+)(?:-(\d+))?$")
UPPER_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")
CODE_TOKEN_RE = re.compile(r"`([A-Z][A-Z0-9_]{2,})`")

#: 语义/公式短语条目（start 行为 def 或表达式）的稳定代码标记规则。
SEMANTIC_MARKERS = {
    "mom_reconciliation_diff_pp = self_mom_pct - official_mom_pct": ("self_mom_pct", "official_mom_pct"),
    "SAFE 净额与金额变动（跨零用金额变动而非百分比）": ("SAFE",),
    "(CN - US) * 100": ("spread_bp",),
    "pp_change = current - base": ("pp_change",),
    "E 频政策利率阶梯两段式月末选版": ("get_step_rate",),
    'period_label="1–2 月"': ("period_label",),
}


@dataclass(frozen=True)
class AppendixRow:
    line_no: int
    category: str
    chapter: str
    item: str
    norm_value: str
    ref_raw: str
    rel_path: str
    module: str
    start_line: int
    end_line: int


def _strip_ticks(text: str) -> str:
    return text.strip().strip("`").strip()


def load_spec_text(spec_path: Path) -> str:
    """严格读取规范文件（UTF-8）；缺失或解码失败直接抛错。"""
    path = Path(spec_path)
    if not path.is_file():
        raise FileNotFoundError(f"spec not found: {path}")
    return path.read_text(encoding="utf-8")


def _appendix_start_line(lines: list[str]) -> int | None:
    for idx, line in enumerate(lines):
        if line.startswith("## 附录 A"):
            return idx
    return None


def parse_appendix_rows(spec_text: str) -> tuple[list[AppendixRow], list[str]]:
    """解析附录 A 表格，返回 (rows, format_errors)。"""
    lines = spec_text.splitlines()
    start = _appendix_start_line(lines)
    errors: list[str] = []
    if start is None:
        return [], ["附录 A 标题缺失（未找到以 '## 附录 A' 开头的行）"]
    rows: list[AppendixRow] = []
    for idx in range(start, len(lines)):
        raw = lines[idx]
        if not raw.startswith("|"):
            continue
        cells = [c.strip() for c in raw.strip().strip("|").split("|")]
        if len(cells) != 5:
            errors.append(f"line {idx + 1}: 表格列数应为 5，实际 {len(cells)}")
            continue
        if cells[0] == "类别":
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        category, chapter, item, norm_value, ref = cells
        if category not in CATEGORIES:
            errors.append(f"line {idx + 1}: 未知类别 {category!r}")
            continue
        if not chapter.startswith("§"):
            errors.append(f"line {idx + 1}: 章节列须以 '§' 开头，实际 {chapter!r}")
        ref_raw = _strip_ticks(ref)
        match = REF_RE.match(ref_raw)
        if not match:
            errors.append(f"line {idx + 1}: 出处格式非法 {ref!r}（期望 src/domains/rmb_fx/<mod>.py:<start>[-<end>]）")
            continue
        rel_path, start_raw, end_raw = match.group(1), match.group(2), match.group(3)
        start_line = int(start_raw)
        end_line = int(end_raw) if end_raw else start_line
        rows.append(
            AppendixRow(
                line_no=idx + 1,
                category=category,
                chapter=chapter,
                item=item,
                norm_value=norm_value,
                ref_raw=ref_raw,
                rel_path=rel_path,
                module=Path(rel_path).name,
                start_line=start_line,
                end_line=end_line,
            )
        )
    return rows, errors


def scan_error_codes_ast(src_dir: Path) -> dict[str, dict[str, list[tuple[str, int]]]]:
    """扫描 src_dir 下全部 5 类错码来源（+ blocker_code 字典映射）。

    返回 module -> code -> [(kind, lineno), ...]；kind 取值：
    CODE_CONST / ERROR_CALL / FAIL_HELPER / CLASS_ATTR / RAISE_AS / BLOCKER_CODE_MAP。
    """
    out: dict[str, dict[str, list[tuple[str, int]]]] = {}
    for path in sorted(Path(src_dir).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        per_mod: dict[str, list[tuple[str, int]]] = {}

        def _add(code: str, kind: str, lineno: int) -> None:
            per_mod.setdefault(code, []).append((kind, lineno))

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id.startswith("CODE_")
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and UPPER_SNAKE_RE.match(node.value.value)
            ):
                _add(node.value.value, "CODE_CONST", node.lineno)
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and len(stmt.targets) == 1
                        and isinstance(stmt.targets[0], ast.Name)
                        and stmt.targets[0].id == "code"
                        and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str)
                        and UPPER_SNAKE_RE.match(stmt.value.value)
                    ):
                        _add(stmt.value.value, "CLASS_ATTR", stmt.lineno)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and UPPER_SNAKE_RE.match(node.args[0].value)
            ):
                fname = node.func.id
                kind = {"raise_as": "RAISE_AS", "_fail": "FAIL_HELPER"}.get(fname)
                if kind is None and fname.endswith("Error"):
                    kind = "ERROR_CALL"
                if kind:
                    _add(node.args[0].value, kind, node.lineno)
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            for target in targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "blocker_code"
                    and getattr(node, "value", None) is not None
                ):
                    for sub in ast.walk(node.value):
                        if (
                            isinstance(sub, ast.Constant)
                            and isinstance(sub.value, str)
                            and UPPER_SNAKE_RE.match(sub.value)
                        ):
                            _add(sub.value, "BLOCKER_CODE_MAP", sub.lineno)
        if per_mod:
            out[path.name] = per_mod
    return out


def check_line_refs(spec_text: str, repo_root: Path, src_dir: Path) -> list[str]:
    """扫描全文 ``*.py:<start>[-<end>]`` 引用并校验存在性/行号范围/格式。"""
    errors: list[str] = []
    ref_re = re.compile(r"([A-Za-z0-9_./-]*[A-Za-z0-9_]\.py):(\d*)(?:-(\d*))?")
    for lineno, line in enumerate(spec_text.splitlines(), start=1):
        for match in ref_re.finditer(line):
            path_raw, s_raw, e_raw = match.group(1), match.group(2), match.group(3)
            if not s_raw:
                errors.append(f"line {lineno}: 行号缺失 {match.group(0)!r}")
                continue
            if path_raw.startswith("src/"):
                target = Path(repo_root) / path_raw
            else:
                target = Path(src_dir) / Path(path_raw).name
            if not target.is_file():
                errors.append(f"line {lineno}: 引用文件不存在 {path_raw}:{s_raw}")
                continue
            total = len(target.read_text(encoding="utf-8").splitlines())
            s = int(s_raw)
            e = int(e_raw) if e_raw else s
            if s < 1 or e < 1:
                errors.append(f"line {lineno}: 行号须 >= 1: {path_raw}:{s_raw}-{e_raw or s_raw}")
            elif s > e:
                errors.append(f"line {lineno}: 行段倒置 {path_raw}:{s}-{e}")
            elif e > total:
                errors.append(f"line {lineno}: 行号越界 {path_raw}:{s}-{e}（文件共 {total} 行）")
    return errors


def _code_of_row(row: AppendixRow) -> str | None:
    match = CODE_TOKEN_RE.search(row.norm_value)
    return match.group(1) if match else None


def check_duplicates(rows: list[AppendixRow]) -> list[str]:
    """附录 A 按 (类别, 模块, 条目名) 零重复；错码另按 (类别, 模块, 错码值) 零重复。"""
    errors: list[str] = []
    seen: dict[tuple[str, str, str], int] = {}
    flagged_rows: set[int] = set()
    for row in rows:
        key = (row.category, row.module, row.item)
        if key in seen:
            errors.append(
                f"[SPEC_TRACE_FAIL] {row.rel_path}:{row.start_line} | category={row.category} "
                f"| item={row.item} | reason=附录重复行（与 line {seen[key]} 相同） | suggested_line=NOT_FOUND"
            )
            flagged_rows.add(row.line_no)
        else:
            seen[key] = row.line_no
    seen2: dict[tuple[str, str, str], int] = {}
    for row in rows:
        if row.category != "错码":
            continue
        code = _code_of_row(row)
        if not code:
            continue
        key = (row.category, row.module, code)
        if key in seen2:
            if row.line_no not in flagged_rows:
                errors.append(
                    f"[SPEC_TRACE_FAIL] {row.rel_path}:{row.start_line} | category=错码 "
                    f"| item={row.item} | reason=错码 {code} 在模块 {row.module} 重复登记（与 line {seen2[key]} 相同） "
                    f"| suggested_line=NOT_FOUND"
                )
                flagged_rows.add(row.line_no)
        else:
            seen2[key] = row.line_no
    return errors


def _balanced_brackets(segment: str) -> bool:
    """用 tokenize 做 OP 括号栈匹配（注释/字符串内括号不参与，且校验配型）。"""
    stack: list[str] = []
    closing = {")": "(", "]": "[", "}": "{"}
    try:
        for tok in tokenize.generate_tokens(StringIO(segment).readline):
            if tok.type != tokenize.OP:
                continue
            if tok.string in ("(", "[", "{"):
                stack.append(tok.string)
            elif tok.string in closing:
                if not stack or stack.pop() != closing[tok.string]:
                    return False
    except (tokenize.TokenError, IndentationError):
        return False
    return not stack


def _split_sections(spec_text: str) -> dict[str, str]:
    """按 Markdown 标题把规范正文切成 §章节 文本；``### N.M`` 子节同时归入父章节 ``§N``。"""
    body = spec_text.split("## 附录 A")[0]
    sections: dict[str, list[str]] = {}
    stack: list[str] = []
    for line in body.splitlines():
        match = re.match(r"^#{2,3}\s+(\d+(?:\.\d+)*)\.?\s", line)
        if match:
            parts = match.group(1).split(".")
            stack = ["§" + ".".join(parts[:i]) for i in range(1, len(parts) + 1)]
            for key in stack:
                sections.setdefault(key, []).append(line)
        elif stack:
            for key in stack:
                sections.setdefault(key, []).append(line)
    return {key: "\n".join(value) for key, value in sections.items()}


def _function_body(lines: list[str], start_line: int) -> str:
    """若 start_line 为 def 行则返回该函数全文，否则返回该行。"""
    src = "\n".join(lines)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return lines[start_line - 1] if 0 < start_line <= len(lines) else ""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == start_line:
            return "\n".join(lines[node.lineno - 1 : node.end_lineno])
    return lines[start_line - 1] if 0 < start_line <= len(lines) else ""


def _fields_of_norm(norm_value: str) -> list[str]:
    cleaned = re.sub(r"（[^（）]*(?:不含|见该)[^（）]*）", "", norm_value)
    tokens = re.findall(r"`([^`]+)`", cleaned)
    out = []
    for token in tokens:
        field = token.split(":")[0].strip()
        if field:
            out.append(field)
    return out


def check_symbol_hits(
    spec_text: str,
    rows: list[AppendixRow],
    src_dir: Path,
    ast_codes: dict[str, dict[str, list[tuple[str, int]]]] | None = None,
) -> list[str]:
    """按 D5.1-2 口径逐行校验附录 A 符号/字段/错码/章节命中。"""
    errors: list[str] = []
    cache: dict[str, list[str]] = {}
    sections = _split_sections(spec_text)
    body_text = spec_text.split("## 附录 A")[0]

    def _lines(rel_path: str) -> list[str] | None:
        if rel_path not in cache:
            path = Path(src_dir) / Path(rel_path).name
            if not path.is_file():
                return None
            cache[rel_path] = path.read_text(encoding="utf-8").splitlines()
        return cache[rel_path]

    def _fail(row: AppendixRow, reason: str, suggested: str = "NOT_FOUND") -> None:
        errors.append(
            f"[SPEC_TRACE_FAIL] {row.rel_path}:{row.start_line}-{row.end_line} | category={row.category} "
            f"| item={row.item} | reason={reason} | suggested_line={suggested}"
        )

    for row in rows:
        lines = _lines(row.rel_path)
        if lines is None:
            _fail(row, "源码文件不存在")
            continue
        total = len(lines)
        if row.start_line < 1 or row.end_line < row.start_line or row.end_line > total:
            _fail(row, f"声明行段越界（文件共 {total} 行）")
            continue
        seg_lines = lines[row.start_line - 1 : row.end_line]
        segment = "\n".join(seg_lines)
        first_line = lines[row.start_line - 1]

        if row.category == "模块路径":
            if row.start_line != 1 or row.end_line != 1:
                _fail(row, "模块路径行段须为 1-1")
            if Path(row.rel_path).name not in row.item:
                _fail(row, "标识名路径与出处文件不一致")
            if not first_line.strip():
                _fail(row, "文件第 1 行为空")
            continue

        if row.category == "错码":
            code = _code_of_row(row)
            if not code:
                _fail(row, "规范口径值中未找到反引号错码名")
                continue
            if f'"{code}"' not in segment and f"'{code}'" not in segment:
                hint = "NOT_FOUND"
                for idx, line in enumerate(lines, start=1):
                    if f'"{code}"' in line or f"'{code}'" in line:
                        hint = str(idx)
                        break
                _fail(row, f"声明行段内未出现错码字符串 {code!r}", hint)
                continue
            item_name = _strip_ticks(row.item)
            if item_name.startswith("CODE_") and not re.search(rf"\b{re.escape(item_name)}\b", segment):
                _fail(row, f"声明行段内未出现常量名 {item_name}")
                continue
            if ast_codes is not None:
                kinds = {k for k, _ in ast_codes.get(row.module, {}).get(code, [])}
                if kinds and kinds == {"CLASS_ATTR"} and ("类属性" not in row.norm_value and "`code`" not in row.norm_value):
                    _fail(row, "该错码仅通过异常类属性 code 定义，规范口径值须标注类属性语义")
            continue

        if row.category == "枚举与常量":
            match = re.search(r"`([A-Za-z_][A-Za-z0-9_]*)`", row.item)
            if not match:
                _fail(row, "标识名中未找到反引号符号名")
                continue
            symbol = match.group(1)
            if not re.search(rf"\b{re.escape(symbol)}\b", segment):
                hint = "NOT_FOUND"
                for idx, line in enumerate(lines, start=1):
                    if re.search(rf"\b{re.escape(symbol)}\b", line):
                        hint = str(idx)
                        break
                _fail(row, f"声明行段内未命中符号 {symbol}", hint)
                continue
            if row.start_line < row.end_line and not _balanced_brackets(segment):
                _fail(row, "多行行段括号未配平")
            continue

        if row.category == "对象与字段":
            anchor_ok = False
            name_match = re.match(r"`([^`]+)`", row.item)
            name = name_match.group(1) if name_match else row.item
            if "SCHEMAS[" in name:
                quoted = re.findall(r'"([^"]+)"', name)
                anchor_ok = bool(quoted) and f'"{quoted[0]}"' in first_line
            elif re.search(rf"\bclass\s+{re.escape(name)}\b", first_line):
                anchor_ok = True
            elif re.search(rf"\b{re.escape(name.split('（')[0].split(' ')[0])}\b", first_line):
                anchor_ok = True
            elif "=" in first_line and ("{" in first_line or "(" in first_line):
                anchor_ok = True
            if not anchor_ok:
                _fail(row, f"start 行未命中对象锚点 {name}")
                continue
            if not _balanced_brackets(segment):
                _fail(row, "行段括号未闭合")
                continue
            missing_fields = [f for f in _fields_of_norm(row.norm_value) if f not in segment]
            if missing_fields:
                _fail(row, f"行段内缺少字段/键: {', '.join(missing_fields[:6])}")
            continue

        if row.category == "公式与门禁":
            item = row.item.strip()
            if _strip_ticks(item).startswith("def "):
                fn = _strip_ticks(item)[4:].strip().split()[0]
                if not re.search(rf"\bdef\s+{re.escape(fn)}\b", first_line):
                    hint = "NOT_FOUND"
                    for idx, line in enumerate(lines, start=1):
                        if re.search(rf"\bdef\s+{re.escape(fn)}\b", line):
                            hint = str(idx)
                            break
                    _fail(row, f"start 行不是 def {fn}", hint)
                    continue
                if fn in body_text:
                    chapter_text = sections.get(row.chapter, "")
                    if fn not in chapter_text:
                        _fail(row, f"章节归属不符：正文中 {fn} 不在 {row.chapter}")
                    continue
                continue
            dotted = re.match(r"`?([A-Za-z_]\w*)\.([a-z_]\w*)", item)
            if dotted:
                method = dotted.group(2)
                if not re.search(rf"\bdef\s+{re.escape(method)}\b", segment):
                    _fail(row, f"行段内未命中方法 def {method}")
                continue
            ident = item.strip("`")
            if re.match(r"^[A-Za-z_]\w*$", ident):
                if re.search(rf"\b{re.escape(ident)}\b", segment):
                    continue
                body = _function_body(lines, row.start_line)
                if re.search(rf"\b{re.escape(ident)}\b", body):
                    continue
                _fail(row, f"行段内未命中标识符 {ident}")
                continue
            # 语义/公式短语
            markers = SEMANTIC_MARKERS.get(item) or SEMANTIC_MARKERS.get(item.strip("`").strip())
            if markers is None:
                _fail(row, "未登记的纯中文语义条目，需在 SEMANTIC_MARKERS 显式配置稳定代码标记")
                continue
            body = _function_body(lines, row.start_line) if first_line.lstrip().startswith("def ") else segment
            if not all(m in body for m in markers):
                _fail(row, f"语义条目未命中稳定标记 {list(markers)}")
            continue

        _fail(row, f"未覆盖的类别 {row.category}")

    return errors


def check_enum_contracts(spec_text: str, rows: list[AppendixRow]) -> list[str]:
    """核对 contracts 枚举、报告层常量与 RELEASE_GATE_TABLE_V1 契约一致性。"""
    errors: list[str] = []
    contracts = importlib.import_module("src.domains.rmb_fx.contracts")
    report_snapshot = importlib.import_module("src.domains.rmb_fx.report_snapshot")
    policy_events = importlib.import_module("src.domains.rmb_fx.policy_events")

    enum_count = 0
    for name, obj in vars(contracts).items():
        if isinstance(obj, type) and issubclass(obj, enum.Enum) and obj.__module__ == contracts.__name__:
            enum_count += 1
            if name not in spec_text:
                errors.append(f"枚举 {name} 未在规范中登记")
            for member in obj:
                if str(member.value) not in spec_text:
                    errors.append(f"枚举 {name} 成员值 {member.value!r} 未在规范中登记")
    if enum_count == 0:
        errors.append("contracts.py 未发现任何 Enum（导入异常）")

    for name in ("ALLOWED_REPORT_KINDS", "CORRECTION_REASON_CODES", "CORRECTION_AFFECTED_SECTIONS"):
        obj = getattr(report_snapshot, name)
        if name not in spec_text:
            errors.append(f"常量 {name} 未在规范中登记")
        for value in obj:
            if value not in spec_text:
                errors.append(f"常量 {name} 取值 {value!r} 未在规范中登记")
    for name in ("ALLOWED_ECONOMIES", "ALLOWED_EVENT_TYPES"):
        obj = getattr(policy_events, name)
        if name not in spec_text:
            errors.append(f"常量 {name} 未在规范中登记")
        for value in obj:
            if value not in spec_text:
                errors.append(f"常量 {name} 取值 {value!r} 未在规范中登记")

    table = report_snapshot.RELEASE_GATE_TABLE_V1
    if not isinstance(table, MappingProxyType):
        errors.append("RELEASE_GATE_TABLE_V1 不是 MappingProxyType")
    if set(table) != set(report_snapshot.ALLOWED_REPORT_KINDS):
        errors.append("RELEASE_GATE_TABLE_V1 键集与 ALLOWED_REPORT_KINDS 不一致")
    for key in ("MappingProxyType", "RELEASE_GATE_TABLE_V1"):
        if key not in spec_text:
            errors.append(f"规范未记载 {key}")
    flash = table.get("flash")
    if flash is None:
        errors.append("RELEASE_GATE_TABLE_V1 缺少 flash 档")
    else:
        if tuple(flash.required_domains) != ("fx",):
            errors.append(f"flash required_domains 应为 ('fx',)，实际 {flash.required_domains!r}")
        if tuple(flash.optional_domains) != ():
            errors.append(f"flash optional_domains 应为 ()，实际 {flash.optional_domains!r}")
        if not flash.allow_build_snapshot:
            errors.append("flash 应允许 build_snapshot")
        if flash.require_customer_conversion is not False:
            errors.append("flash require_customer_conversion 必须为 False")
    official = table.get("official")
    if official is not None:
        if "fx" not in official.required_domains or "safe" not in official.required_domains:
            errors.append("official required_domains 须同时包含 fx 与 safe")
        if official.require_customer_conversion is not True:
            errors.append("official require_customer_conversion 必须为 True")
    else:
        errors.append("RELEASE_GATE_TABLE_V1 缺少 official 档")
    correction = table.get("correction_notice")
    if correction is None:
        errors.append("RELEASE_GATE_TABLE_V1 缺少 correction_notice 档")
    else:
        if correction.allow_build_snapshot:
            errors.append("correction_notice 必须 allow_build_snapshot=False")
        if correction.require_customer_conversion is not False:
            errors.append("correction_notice require_customer_conversion 必须为 False")
    for kind in ("flash", "official", "correction_notice"):
        if f"`{kind}`" not in spec_text and f"**`{kind}`**" not in spec_text:
            errors.append(f"规范 §7 未记载 report_kind {kind}")
    if rows and not any(r.category == "枚举与常量" for r in rows):
        errors.append("附录 A 缺少 枚举与常量 行")
    return errors


def check_redaction(text: str) -> list[str]:
    """脱敏红线扫描：私网 IPv4 / 私有绝对路径 / 个人邮箱 / 凭据令牌 / 废弃旧路径。"""
    hits: list[str] = []
    patterns = [
        ("private_ip", re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")),
        ("private_path", re.compile(r"(?:^|(?<=[\s`'\"(\[,=]))/(?:home|Users|root|srv)/|file:///(?:home|Users|root|srv)/|C:\\Users\\|" + "/work" + r"space/agent-loop")),
        ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
        ("token", re.compile(r"\bghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|\bsk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}")),
        ("legacy_path", re.compile("finance-" + r"data/domains/rmb_fx/")),
    ]
    for kind, rx in patterns:
        for match in rx.finditer(text):
            if kind == "email" and match.group(0).endswith("@local"):
                continue
            hits.append(f"{kind}: {match.group(0)}")
    return hits


def suggest_appendix_updates(spec_path: Path, src_dir: Path) -> list[str]:
    """只读汇总全部待同步条目（行段漂移、重复、缺失/多余错码 Markdown 草稿行）。"""
    spec_text = load_spec_text(spec_path)
    rows, errors = parse_appendix_rows(spec_text)
    suggestions: list[str] = list(errors)
    suggestions.extend(check_line_refs(spec_text, Path(spec_path).resolve().parents[2], Path(src_dir)))
    suggestions.extend(check_duplicates(rows))
    ast_codes = scan_error_codes_ast(src_dir)
    suggestions.extend(check_symbol_hits(spec_text, rows, src_dir, ast_codes))
    appendix_codes = set()
    for row in rows:
        if row.category == "错码":
            code = _code_of_row(row)
            if code:
                appendix_codes.add((row.module, code))
    ast_set = {(mod, code) for mod, codes in ast_codes.items() for code in codes}
    for mod, code in sorted(ast_set - appendix_codes):
        kind, lineno = ast_codes[mod][code][0]
        suggestions.append(
            f"新增错码草稿行: | 错码 | §7 | `{code}` | `{code}`（{kind}） | `src/domains/rmb_fx/{mod}:{lineno}` |"
        )
    for mod, code in sorted(appendix_codes - ast_set):
        suggestions.append(f"悬空错码（源码未检出）: {mod}::{code}")
    return suggestions


# --------------------------------------------------------------------------- #
# pytest 用例（T-01 ~ T-12）
# --------------------------------------------------------------------------- #

def test_d5_1_spec_exists_utf8_and_module_paths_exact_match() -> None:
    text = load_spec_text(SPEC_PATH)
    for heading in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8.", "## 附录 A"):
        assert heading in text, f"缺少章节 {heading}"
    rows, errors = parse_appendix_rows(text)
    assert errors == []
    mod_rows = {Path(r.module).name for r in rows if r.category == "模块路径"}
    src_mods = {p.name for p in SRC_DIR.glob("*.py")}
    assert mod_rows == src_mods, f"模块路径不一致: 规范多余={mod_rows - src_mods}, 缺失={src_mods - mod_rows}"


def test_d5_1_all_line_refs_valid_and_in_bounds() -> None:
    text = load_spec_text(SPEC_PATH)
    errors = check_line_refs(text, REPO_ROOT, SRC_DIR)
    assert errors == [], "\n".join(errors)


def test_d5_1_appendix_a_no_duplicate_entries() -> None:
    rows, errors = parse_appendix_rows(load_spec_text(SPEC_PATH))
    assert errors == []
    dup = check_duplicates(rows)
    assert dup == [], "\n".join(dup)


def test_d5_1_appendix_a_symbol_and_range_hits() -> None:
    text = load_spec_text(SPEC_PATH)
    rows, errors = parse_appendix_rows(text)
    assert errors == []
    ast_codes = scan_error_codes_ast(SRC_DIR)
    fails = check_symbol_hits(text, rows, SRC_DIR, ast_codes)
    assert fails == [], "\n".join(fails[:20])


def test_d5_1_ast_error_codes_bidirectional_parity() -> None:
    rows, _ = parse_appendix_rows(load_spec_text(SPEC_PATH))
    ast_codes = scan_error_codes_ast(SRC_DIR)
    appendix = set()
    for row in rows:
        if row.category == "错码":
            code = _code_of_row(row)
            assert code, f"无法解析错码行: {row}"
            appendix.add((row.module, code))
    scanned = {(mod, code) for mod, codes in ast_codes.items() for code in codes}
    missing = sorted(scanned - appendix)
    extra = sorted(appendix - scanned)
    details = []
    for mod, code in missing:
        kind, lineno = ast_codes[mod][code][0]
        details.append(f"missing: {mod}::{code} ({kind} @ line {lineno})")
    for mod, code in extra:
        details.append(f"extra: {mod}::{code}")
    assert not details, "\n".join(details)


def test_d5_1_enums_and_release_gate_table_match_spec() -> None:
    text = load_spec_text(SPEC_PATH)
    rows, errors = parse_appendix_rows(text)
    assert errors == []
    errors = check_enum_contracts(text, rows)
    assert errors == [], "\n".join(errors)


def test_d5_1_spec_redaction_and_forbidden_terms_clean() -> None:
    hits = check_redaction(load_spec_text(SPEC_PATH))
    assert hits == [], "\n".join(hits)


def test_d5_1_self_test_catches_line_out_of_bounds(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "domains" / "rmb_fx"
    mod_dir.mkdir(parents=True)
    (mod_dir / "mock_mod.py").write_text("\n".join(["value = 1"] * 5) + "\n", encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_text(
        "| a | b |\n"
        "`mock_mod.py:1-99` `mock_mod.py:6` `mock_mod.py:4-2` `ghost.py:1`\n",
        encoding="utf-8",
    )
    errors = check_line_refs(spec.read_text(encoding="utf-8"), tmp_path, mod_dir)
    assert len(errors) == 4, errors
    joined = "\n".join(errors)
    assert "mock_mod.py:1-99" in joined
    assert "mock_mod.py:6" in joined
    assert "mock_mod.py:4-2" in joined
    assert "ghost.py" in joined


def test_d5_1_self_test_catches_duplicate_appendix_rows() -> None:
    text = (
        "# 规范\n\n## 附录 A\n\n"
        "| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处（file:line） |\n"
        "|---|---|---|---|---|\n"
        "| 错码 | §7 | `DEMO_ERR` | `DEMO_ERR`（字面量抛错） | `src/domains/rmb_fx/mock_mod.py:1` |\n"
        "| 错码 | §7 | `DEMO_ERR` | `DEMO_ERR`（字面量抛错） | `src/domains/rmb_fx/mock_mod.py:1` |\n"
        "| 错码 | §7 | `CODE_DUP` | `DUP`（字面量抛错） | `src/domains/rmb_fx/mock_mod.py:2` |\n"
        "| 错码 | §7 | `DUP` | `DUP`（字面量抛错） | `src/domains/rmb_fx/mock_mod.py:2` |\n"
    )
    rows, errors = parse_appendix_rows(text)
    assert errors == []
    dup = check_duplicates(rows)
    assert len(dup) == 2, dup
    joined = "\n".join(dup)
    assert "DEMO_ERR" in joined and "DUP" in joined


def test_d5_1_self_test_catches_unregistered_source_error_code(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "domains" / "rmb_fx"
    mod_dir.mkdir(parents=True)
    (mod_dir / "mock_err.py").write_text(
        "\n".join(
            [
                'CODE_NEW_CONST = "NEW_CONST_ERR"',
                'def _fail(msg):',
                '    raise RuntimeError(msg)',
                'def _raise_as():',
                '    raise DemoError("NEW_RAISE_ERR", "msg")',
                'def _helper():',
                '    _fail("NEW_FAIL_ERR")',
                'class CustomExc(Exception):',
                '    code = "NEW_ATTR_ERR"',
                'def _dynamic():',
                '    raise raise_as("NEW_DYNAMIC_ERR", "msg")',
                'def _blk():',
                '    blocker_code = {1: "NEW_MAP_ERR"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    scanned = scan_error_codes_ast(mod_dir)
    found = {(mod, code) for mod, codes in scanned.items() for code in codes}
    expected = {
        ("mock_err.py", "NEW_CONST_ERR"),
        ("mock_err.py", "NEW_RAISE_ERR"),
        ("mock_err.py", "NEW_FAIL_ERR"),
        ("mock_err.py", "NEW_ATTR_ERR"),
        ("mock_err.py", "NEW_DYNAMIC_ERR"),
        ("mock_err.py", "NEW_MAP_ERR"),
    }
    assert found == expected, found
    spec_text = (
        "## 附录 A\n\n"
        "| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处（file:line） |\n"
        "|---|---|---|---|---|\n"
        "| 错码 | §7 | `GHOST_EXTRA_ERR` | `GHOST_EXTRA_ERR`（字面量抛错） | `src/domains/rmb_fx/mock_err.py:1` |\n"
    )
    rows, _ = parse_appendix_rows(spec_text)
    appendix = {(r.module, _code_of_row(r)) for r in rows if r.category == "错码"}
    missing = found - appendix
    extra = appendix - found
    assert len(missing) == 6, missing
    assert len(extra) == 1, extra
    line_of = {code: scanned["mock_err.py"][code][0][1] for _, code in found}
    assert line_of["NEW_CONST_ERR"] == 1
    assert line_of["NEW_RAISE_ERR"] == 5
    assert line_of["NEW_MAP_ERR"] == 13


def test_d5_1_self_test_catches_private_ip_and_redaction_leaks() -> None:
    bad = " ".join(
        [
            "10." + "20.30.40",
            "192." + "168.1.99",
            "172." + "16.0.5",
            "/h" + "ome/alice/proj",
            "/U" + "sers/bob/repo",
            "C:\\U" + "sers\\bob",
            "alice" + "@example.com",
            "gh" + "p_" + "A" * 36,
            "sk-" + "a1b2c3d4e5f6g7h8i9",
            "finance-data/" + "domains/rmb_fx/",
        ]
    )
    hits = check_redaction(bad)
    assert len(hits) >= 10, hits
    kinds = {h.split(":")[0] for h in hits}
    assert {"private_ip", "private_path", "email", "token", "legacy_path"} <= kinds, kinds
    clean = "本地标识 hermes@local 与公开来源 https://www.chinamoney.com.cn/ 均为合规内容。"
    assert check_redaction(clean) == []
    url_with_segment = "https://www.chinamoney.com.cn" + "/ho" + "me/index.html"
    assert check_redaction(url_with_segment) == []
    assert any(h.startswith("private_path") for h in check_redaction("C:" + "\\" + "U" + "sers" + "\\" + "bob"))


def test_d5_1_self_test_catches_symbol_line_drift(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "domains" / "rmb_fx"
    mod_dir.mkdir(parents=True)
    (mod_dir / "mock_mod.py").write_text(
        "\n".join(
            [
                "",
                "def dummy():",
                "    pass",
                '    raise DemoError("DRIFT_ERR", "x")',
                "",
                'obj = {',
                '    "a": 1,',
                '    "b": 2,',
                "}",
                "def demo_gate(): pass",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    spec_text = (
        "# 规范\n\n### 3.1 小节\n\ndemo_gate 说明\n\n## 附录 A\n\n"
        "| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处（file:line） |\n"
        "|---|---|---|---|---|\n"
        "| 错码 | §7 | `DRIFT_ERR` | `DRIFT_ERR`（字面量抛错） | `src/domains/rmb_fx/mock_mod.py:1` |\n"
        "| 对象与字段 | §3 | `obj`（2 字段） | `a`、`b` | `src/domains/rmb_fx/mock_mod.py:6-7` |\n"
        "| 公式与门禁 | §7 | `def demo_gate` | 门禁示例 | `src/domains/rmb_fx/mock_mod.py:10` |\n"
    )
    rows, errors = parse_appendix_rows(spec_text)
    assert errors == []
    fails = check_symbol_hits(spec_text, rows, mod_dir)
    assert len(fails) == 3, fails
    joined = "\n".join(fails)
    assert joined.count("[SPEC_TRACE_FAIL]") == 3
    assert "suggested_line=4" in joined
    assert "obj" in joined
    assert "demo_gate" in joined and "§7" in joined

    # S-3a：栈配型（(] 等错配必须为 False）
    assert not _balanced_brackets("(]")
    assert not _balanced_brackets("([)]")
    assert _balanced_brackets("({[]})")

    # S-3b：### N.M 子节正文归入父章节 §N
    sections = _split_sections("## 7. 固定门禁\n\n### 7.1 子节\n\ndemo_gate 说明\n")
    assert "demo_gate" in sections["§7"] and "demo_gate" in sections["§7.1"]

    # S-3c：未登记的纯中文语义短语必须显式报错（不再恒真）
    mock_dir = tmp_path / "src" / "domains" / "rmb_fx"
    mock_dir.mkdir(parents=True, exist_ok=True)
    (mock_dir / "mock_mod.py").write_text("x = 1\n", encoding="utf-8")
    phrase_spec = (
        "## 附录 A\n\n"
        "| 类别 | 对应章节 | 标识名 | 规范口径值 | 源码出处（file:line） |\n"
        "|---|---|---|---|---|\n"
        "| 公式与门禁 | §7 | 纯中文未登记短语 | 说明 | `src/domains/rmb_fx/mock_mod.py:1` |\n"
    )
    phrase_rows, phrase_errors = parse_appendix_rows(phrase_spec)
    assert phrase_errors == []
    phrase_fails = check_symbol_hits(phrase_spec, phrase_rows, mock_dir)
    assert len(phrase_fails) == 1 and "未登记的纯中文语义条目" in phrase_fails[0], phrase_fails
