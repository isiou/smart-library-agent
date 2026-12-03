"""检查第一方 Python 注释与 docstring 是否符合 AGENTS.md §10.2 的 Google 风格约定。

设计目标
- 静态可重复：不导入项目代码、不触碰数据库，纯 AST 与词法扫描，CI 与本地均可运行。
- 与 check_docs.py 保持一致：默认只报告违规（退出码 1），不修改任何文件。
- 自证零代码改动：批量改注释后用 --fingerprint-* 比对「剥掉 docstring 的 AST 指纹」，
  指纹不变即证明改动只触及注释、未动代码语义（对应 AGENTS.md §10.2）。

检查项（任一命中即视为违规，退出码 1）
- 每个第一方模块都应有模块 docstring；
- docstring 与注释使用中文（英文 docstring 视为违规，路径、URL、枚举等字面量例外）；
- Google 段名全英文（Args: / Returns: / Raises:），不写中文段名；
- Args: 列出的参数名必须是函数签名的子集，防止文档与签名漂移；
- 非 @tool 的 docstring 与注释不出现 Markdown 装饰（粗体、链接、标题、表格、rst 双反引号、有序列表）；
- 不使用横幅式分隔注释；
- 不写会过期的历史叙事（例如描述某次过去事故如何发生、某早期实现为何被替换）；
- 不出现过期淘汰的术语（例如旧有产品名、数据库缩写）。

许可的例外
- @tool 修饰函数的 docstring 是模型载荷，整段豁免；
- 回归说明标记允许出现在测试与守卫脚本（tests/ 与 scripts/ 目录）中，
  但业务模块（app/）里不得使用，应改写进 AGENTS.md 的 [绊线] 条目；
- ChromaDB 是向量库产品名，属专有名词，不计入数据库缩写违规。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import pathlib
import re
import tokenize

BACKEND = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent

#: 不参与扫描的目录（依赖、构建产物、数据、第三方）。
SKIP_DIRS = {
    ".venv",
    "node_modules",
    "__pycache__",
    ".git",
    "data",
    "dist",
    ".pytest_cache",
    ".ruff_cache",
    ".workbuddy",
    "deliverables",
    "docs",
    "LibData",
    "resources",
}


# 规则常量

#: 英文 docstring 的判定阈值（过短或纯标识符/路径不报）。
ENGLISH_MIN_LEN = 16
#: 英文 docstring 中允许出现的非中文片段，命中其一即视为「非叙述性」，放过。
ENGLISH_OK = re.compile(
    r"https?://|noqa|type:|pragma|isort|pylint|fmt:|encoding|shebang|--|/|\\|\.py|\.json|\.md"
)
#: 行内注释里纯枚举 / 路径式英文（如 `# book / article / search`）不报。
COMMENT_ENUM = re.compile(r"^[A-Za-z_][\w./\- ]*[/|][\w./\- ]*$")

#: 历史叙事词（回归说明行在守卫脚本中整体豁免，见下方处理）。
#: 「此前缀」指 this prefix，非「先前」之意，正则已用 (?!缀) 排除。
HISTORY = re.compile(r"曾经|此前(?!缀)|已废弃|旧版|原来的|历史上|已经出过")
#: 回归绊线标记（仅测试/守卫脚本允许）。
REGRESSION = re.compile(r"回归绊线")
#: 过期淘汰术语（ChromaDB 为专有名词，单独豁免）。
TERM = re.compile(
    r"馆藏管理智能体|馆藏洞察|馆藏盘点|空间维度|官网资讯|(?<!去)重排序|(?<![\\w-])DB(?![\\w-])"
)
#: 中文 Google 段名（应改用英文 Args:/Returns:/Raises:）。
CN_SECTION = re.compile(r"(参数|返回|抛出)[：:]")
#: 横幅分隔注释。
BANNER = re.compile(r"^#\s*[-=*#]{3,}")

#: Markdown 装饰（在 docstring 文本里检测，先剥掉行内代码反引号避免误报）。
#: 注意：普通 `#` 注释自身以 `# ` 开头，不能当作标题；标题检测只作用于 docstring 内部。
MD_BOLD = re.compile(r"\*\*[^*\n]+\*\*")
MD_LINK = re.compile(r"\[[^\]]+\]\([^)]+\)")
MD_HEADING = re.compile(r"^\s*#{1,6}\s")
#: 表格要求以 `|` 起止，避免把 `# a | b` 这类普通注释误判。
MD_TABLE = re.compile(r"^\s*\|.*\|\s*$")
MD_RST = re.compile(r"(?<!`)``(?!`)")
MD_ORDERED = re.compile(r"^\s*1\.\s")

#: FastAPI 依赖注入等「自解释」参数，不要求写 Args:。
DEP_INJECT = {
    "session",
    "current_user",
    "_admin",
    "_current_user",
    "request",
    "background_tasks",
    "response",
    "db",
    "_user",
    "admin",
    "user",
}


def first_party(path: pathlib.Path) -> bool:
    """是否第一方源码：不在 SKIP_DIRS，且不在以 . 开头的隐藏目录里。"""
    return not any(
        part in SKIP_DIRS or (part.startswith(".") and part != ".")
        for part in path.parts
    )


def strip_inline_code(text: str) -> str:
    """剥掉行内代码反引号，避免 `**x**` 被当成粗体、`[a](b)` 被当成链接。"""
    return re.sub(r"`[^`]*`", "", text)


def iter_py_files() -> list[pathlib.Path]:
    return sorted(p for p in ROOT.rglob("*.py") if first_party(p))


def is_guard_file(path: pathlib.Path) -> bool:
    """测试 / 守卫脚本允许 `回归绊线：` 标记。"""
    parts = set(path.parts)
    name = path.name
    return (
        "tests" in parts
        or "scripts" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or name.startswith("verify_")
        or name.startswith("check_")
    )


# 单文件检查


def check_file(path: pathlib.Path, failures: list[str]) -> None:
    rel = path.relative_to(ROOT).as_posix()

    try:
        src = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        failures.append(f"{path}: 读取失败: {exc}")
        return
    check_source(rel, src, failures)


def check_source(rel: str, src: str, failures: list[str]) -> None:
    """对源码文本执行全部规则检查；与磁盘解耦，便于自检注入合成样本。"""
    try:
        tree = ast.parse(src)
    except Exception as exc:
        failures.append(f"{rel}: 解析失败: {exc}")
        return

    # 1) 模块 docstring 缺失
    mod_doc = ast.get_docstring(tree, clean=False)
    if mod_doc is None:
        failures.append(f"{rel}: 模块缺少模块 docstring")

    # 收集 @tool 文档串的源码行区间，后续跳过（模型载荷豁免）
    tool_spans: list[tuple[int, int]] = []

    # 2) 函数 / 类 docstring 与签名一致性
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        deco = [
            getattr((d.func if isinstance(d, ast.Call) else d), "id", None)
            or getattr((d.func if isinstance(d, ast.Call) else d), "attr", None)
            or ""
            for d in node.decorator_list
        ]
        is_tool = any("tool" in (x or "") for x in deco)
        doc = ast.get_docstring(node, clean=False)
        if not doc or not isinstance(node.body[0], ast.Expr):
            continue
        body0 = node.body[0]
        if is_tool:
            tool_spans.append((body0.lineno, body0.end_lineno))
            continue

        _check_docstring(
            rel,
            doc,
            body0.lineno,
            failures,
            is_function=isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)),
        )

        # Args: 参数名 ⊆ 签名
        if "Args:" in doc and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _check_args_params(rel, node, doc, body0.lineno, failures)

    # 3) 模块 docstring 本身
    if mod_doc:
        _check_docstring(rel, mod_doc, 1, failures, is_function=False)

    # 4) 注释 token
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except Exception:
        tokens = []
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        lineno = tok.start[0]
        if any(a <= lineno <= b for a, b in tool_spans):
            continue
        _check_comment(rel, tok.string, lineno, failures)


def _check_docstring(
    rel: str, doc: str, base: int, failures: list[str], is_function: bool
) -> None:
    guard = is_guard_file(pathlib.Path(rel))
    for offset, line in enumerate(doc.splitlines()):
        lineno = base + offset
        text = strip_inline_code(line).strip()
        # 守卫脚本里的「回归绊线：」行整体豁免历史叙事检查（但术语检查仍保留）。
        regression_ok = bool(REGRESSION.search(line)) and guard

        # 中文段名
        if CN_SECTION.search(text):
            failures.append(
                f"{rel}:{lineno}: 中文 Google 段名（应写 Args:/Returns:/Raises:）：{text[:60]}"
            )

        # Markdown 装饰（docstring 内部才检测标题）
        _check_markdown(rel, text, lineno, failures, in_comment=False, raw_line=line)

        # 历史叙事（回归绊线行豁免）
        if not regression_ok and HISTORY.search(text):
            failures.append(f"{rel}:{lineno}: 历史叙事（会过期的故事）：{text[:60]}")

        # 过期淘汰术语
        if TERM.search(text):
            _flag_term(rel, text, lineno, failures)

        # 英文 docstring（无中文、超阈值、且非纯路径/标识/URL）
        if (
            not re.search(r"[一-鿿]", line)
            and len(line) > ENGLISH_MIN_LEN
            and not ENGLISH_OK.search(line)
        ):
            failures.append(
                f"{rel}:{lineno}: docstring 使用英文（应使用中文）：{text[:60]}"
            )


def _check_args_params(
    rel: str, node: ast.AST, doc: str, base: int, failures: list[str]
) -> None:
    args = node.args
    sig = [
        a.arg
        for a in list(getattr(args, "posonlyargs", [])) + list(args.args)
        if a.arg not in ("self", "cls")
    ]
    sig += [a.arg for a in args.kwonlyargs]
    if args.vararg:
        sig.append(args.vararg.arg)
    if args.kwarg:
        sig.append(args.kwarg.arg)

    # 仅取 Args: 段到下一个 Google 段之间的内容
    section = doc.split("Args:", 1)[1]
    section = re.split(
        r"\n\s*(?:Returns:|Raises:|Yields:|Note:|Example:)", section, maxsplit=1
    )[0]
    named = {
        name.lstrip("*") for name in re.findall(r"^\s+(\*{0,2}\w+)\s*:", section, re.M)
    }
    extra = sorted(named - set(sig))
    if extra:
        failures.append(
            f"{rel}:{base}: Args: 列出签名中不存在的参数: {extra}（签名: {sig}）"
        )


def _check_comment(rel: str, raw: str, lineno: int, failures: list[str]) -> None:
    text = strip_inline_code(raw).strip()
    guard = is_guard_file(pathlib.Path(rel))
    # 守卫脚本里的「回归绊线：」行整体豁免历史叙事检查。
    regression_ok = bool(REGRESSION.search(raw)) and guard

    # 横幅（# ---- / // ---- 之类装饰分隔）
    if BANNER.match(text):
        failures.append(
            f"{rel}:{lineno}: 横幅分隔注释（应使用纯文本段名）：{text[:60]}"
        )

    # Markdown 装饰：注释里的 `# ` 是定界符，不检测标题；表格要求以 `|` 起止。
    _check_markdown(rel, text, lineno, failures, in_comment=True, raw_line=raw)

    # 回归绊线标记：仅测试/守卫脚本允许；且该行豁免历史叙事检查。
    if REGRESSION.search(raw) and not guard:
        failures.append(
            f"{rel}:{lineno}: 回归绊线标记出现在非测试/守卫模块（应改写到 AGENTS.md 的 [绊线] 条目）"
        )

    # 其他历史叙事
    if not regression_ok and HISTORY.search(text):
        failures.append(f"{rel}:{lineno}: 历史叙事（会过期的故事）：{text[:60]}")

    # 过期淘汰术语
    if TERM.search(text):
        _flag_term(rel, text, lineno, failures)


def _flag_term(rel: str, text: str, lineno: int, failures: list[str]) -> None:
    # ChromaDB 是产品名，豁免
    if "ChromaDB" in text:
        return
    m = TERM.search(text)
    if m:
        failures.append(
            f"{rel}:{lineno}: 已废弃术语「{m.group(0)}」（应使用现行术语）：{text[:60]}"
        )


def _check_markdown(
    rel: str,
    text: str,
    lineno: int,
    failures: list[str],
    in_comment: bool,
    raw_line: str = "",
) -> None:
    if MD_BOLD.search(text):
        failures.append(
            f"{rel}:{lineno}: {'注释' if in_comment else 'docstring'} 含 Markdown 粗体（**）：{text[:60]}"
        )
    if MD_LINK.search(text):
        failures.append(
            f"{rel}:{lineno}: {'注释' if in_comment else 'docstring'} 含 Markdown 链接（[..](..)）：{text[:60]}"
        )
    # 标题仅在 docstring 内检测；普通 `#` 注释的 `# ` 是定界符，不算标题。
    if not in_comment and MD_HEADING.match(text):
        failures.append(f"{rel}:{lineno}: docstring 含 Markdown 标题（#）：{text[:60]}")
    if MD_TABLE.search(text):
        failures.append(
            f"{rel}:{lineno}: {'注释' if in_comment else 'docstring'} 含 Markdown 表格（|）：{text[:60]}"
        )
    # rst 双反引号必须在原始行（带反引号）上检测：恰好 2 个反引号的 run，
    # 单反引号行内代码与三反引号围栏不报警。strip_inline_code 会删掉反引号，故用 raw_line。
    if raw_line and MD_RST.search(raw_line):
        failures.append(
            f"{rel}:{lineno}: {'注释' if in_comment else 'docstring'} 含 rst 双反引号（``）：{raw_line.strip()[:60]}"
        )
    if MD_ORDERED.match(text):
        failures.append(
            f"{rel}:{lineno}: {'注释' if in_comment else 'docstring'} 含有序列表（1.）：{text[:60]}"
        )


# AST 指纹（自证零代码改动）


def fingerprint(src: str) -> str:
    """剥掉所有 docstring 后的 AST 指纹；注释不在 AST 内，天然不参与。"""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if (
            isinstance(
                node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            )
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            node.body.pop(0)
            if not node.body:
                node.body = [ast.Pass()]
    return hashlib.sha256(ast.dump(tree, include_attributes=False).encode()).hexdigest()


def build_fingerprints() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in iter_py_files():
        try:
            out[path.relative_to(ROOT).as_posix()] = fingerprint(
                path.read_text(encoding="utf-8", errors="replace")
            )
        except Exception as exc:
            out[path.relative_to(ROOT).as_posix()] = f"ERR:{exc}"
    return out


# 自检


def selftest() -> int:
    """用合成样本逐一验证每条规则确实会报错，避免规则静默失效。

    每条规则给定一个必触发样本，断言检查器产生了对应片段的失败；
    同时给定一个反例（守卫文件里的回归绊线行）断言其不报错。
    """
    # (规则名, 相对路径(决定是否为守卫文件), 源码, 期望在失败信息里出现的片段)
    samples = [
        (
            "模块docstring缺失",
            "backend/app/x.py",
            "def f():\n    pass\n",
            "模块缺少模块 docstring",
        ),
        (
            "中文段名",
            "backend/app/x.py",
            '"""\n参数：xxx\n"""\ndef f():\n    pass\n',
            "中文 Google 段名",
        ),
        (
            "Args参数漂移",
            "backend/app/x.py",
            'def f(a):\n    """\n    Args:\n        b: 不在签名里\n    """\n    return a\n',
            "不存在的参数",
        ),
        (
            "Markdown粗体",
            "backend/app/x.py",
            '"""**加粗**"""\ndef f():\n    pass\n',
            "粗体",
        ),
        (
            "Markdown链接",
            "backend/app/x.py",
            '"""[文字](http://x)"""\ndef f():\n    pass\n',
            "链接",
        ),
        (
            "Markdown标题",
            "backend/app/x.py",
            '"""\n# 标题\n"""\ndef f():\n    pass\n',
            "标题",
        ),
        (
            "Markdown表格",
            "backend/app/x.py",
            '"""\n| a | b |\n"""\ndef f():\n    pass\n',
            "表格",
        ),
        (
            "rst双反引号",
            "backend/app/x.py",
            '"""``code``"""\ndef f():\n    pass\n',
            "双反引号",
        ),
        (
            "有序列表",
            "backend/app/x.py",
            '"""\n1. 第一步\n"""\ndef f():\n    pass\n',
            "有序列表",
        ),
        ("横幅分隔", "backend/app/x.py", "# ----------\ndef f():\n    pass\n", "横幅"),
        (
            "历史叙事",
            "backend/app/x.py",
            "# 曾经出过事故\ndef f():\n    pass\n",
            "历史叙事",
        ),
        (
            "回归绊线越界",
            "backend/app/x.py",
            "# 回归绊线：曾经按旧逻辑\n@tool\ndef f():\n    pass\n",
            "回归绊线标记出现在非测试",
        ),
        (
            "废弃术语DB",
            "backend/app/x.py",
            "# 写入 DB\n@tool\ndef f():\n    pass\n",
            "已废弃术语",
        ),
        (
            "英文docstring",
            "backend/app/x.py",
            '"""This function does something important."""\ndef f():\n    pass\n',
            "docstring 使用英文",
        ),
    ]
    # 反例：守卫文件里的回归绊线行（含曾经）不应报错
    negative = (
        "backend/tests/x.py",
        "# 回归绊线：曾经只按旧逻辑判断，导致一条结论被静默丢弃\ndef f():\n    pass\n",
    )

    problems = 0
    for name, rel, src, expect in samples:
        fails: list[str] = []
        check_source(rel, src, fails)
        hit = any(expect in f for f in fails)
        status = "OK " if hit else "FAIL"
        if not hit:
            problems += 1
        print(f"  {status} {name:14s} 期望片段={expect!r} 实际命中={hit}")

    neg: list[str] = []
    check_source(negative[0], negative[1], neg)
    neg_ok = not any(("回归绊线标记出现" in f) or ("历史叙事" in f) for f in neg)
    print(
        f"  {'OK ' if neg_ok else 'FAIL'} {'回归绊线反例':14s} 守卫文件内不报历史叙事/越界 = {neg_ok}"
    )
    if not neg_ok:
        problems += 1
        for f in neg:
            print("     误报:", f)

    print(
        f"\n自检: {'全部规则可触发' if problems == 0 else f'{problems} 条规则未触发'}"
    )
    return 1 if problems else 0


# 入口


def main() -> int:
    parser = argparse.ArgumentParser(
        description="检查 Python 注释与 docstring 的 Google 风格一致性。"
    )
    parser.add_argument(
        "--selftest", action="store_true", help="验证扫描管线可用并打印各规则命中统计"
    )
    parser.add_argument(
        "--fingerprint-out",
        metavar="PATH",
        help="写出「剥 docstring 的 AST 指纹」基线 JSON",
    )
    parser.add_argument(
        "--fingerprint-check",
        metavar="PATH",
        help="比对当前代码与该基线，指纹变化即报错（证明有代码语义改动）",
    )
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    if args.fingerprint_out:
        data = build_fingerprints()
        pathlib.Path(args.fingerprint_out).write_text(
            json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8"
        )
        print(f"已写出 {len(data)} 个文件的 AST 指纹 -> {args.fingerprint_out}")
        return 0

    if args.fingerprint_check:
        baseline = json.loads(
            pathlib.Path(args.fingerprint_check).read_text(encoding="utf-8")
        )
        current = build_fingerprints()
        changed = []
        for rel, h in baseline.items():
            if current.get(rel) != h and not str(h).startswith("ERR"):
                changed.append(rel)
        # 反向：当前新增的文件若有内容也应提示（首次基线之后才可能出现）
        for rel in current:
            if rel not in baseline:
                changed.append(f"{rel} (新文件未入基线)")
        if changed:
            print(
                "FAIL: 以下文件 AST 指纹变化，说明本次改动动了代码语义（不只是注释）："
            )
            for c in changed:
                print(f"  {c}")
            return 1
        print(
            "OK: 所有文件 AST 指纹与基线一致 —— 本次改动仅涉及注释/docstring，代码语义未变。"
        )
        return 0

    failures: list[str] = []
    for path in iter_py_files():
        check_file(path, failures)

    if failures:
        print("FAIL: 发现", len(failures), "处注释风格违规：")
        for f in failures:
            print(f"  {f}")
        print(
            "\n按 AGENTS.md §10.2 修正后重跑。需要批量核对「仅改注释未改代码」时，用 --fingerprint-*。"
        )
        return 1

    print("OK: 所有第一方 Python 注释符合 AGENTS.md §10.2 的 Google 风格约定。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
