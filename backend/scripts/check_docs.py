"""核对文档里的计数声明是否与代码一致。

端点、表、测试模块这些数字会随开发漂移，人工同步靠不住，这个脚本负责拦住它们。
检查的是从代码里数出来的事实，不是措辞。

五条自我约束：

1) 正则必须容忍粗体与后置量词。文档里把数字和单位用格式记号切开、把「张」写在数字
   之后都是正常写法，匹配不到就是漏检，而漏检的表现是「检查全部通过」，比误报危险。
   同理每个指标允许多个正则，覆盖同一个数字在文档里的所有写法。
   回归绊线：早期版本的正则带不上这些变体，测试数因此从未被检查过。
2) 收集失败必须报错，不能退回 0。否则每个文档里的测试数都「不一致」，
   `--fix` 会把它们全部改写成 0。
3) 列在 `DOCS` 里的文档必须存在。静默跳过等于悄悄缩小检查面。
4) 不写兜底性质的宽正则。要覆盖「粗体 + 后置量词」就得带锚点（如 `表（`），
   不能匹配任意「（N 张）」。
   回归绊线：一个匹配任意「（N 项）」的正则命中过一句关于功能核对项数的括号说明，
   于是把测试数写进了那句无关的句子里。
5) 行内代码（单反引号）里的数字要跳过，那是引用示例而不是计数声明。

替换必须验证真的发生了：条件为真而 `str.replace` 因前缀不符空转时，脚本会打印「已补」
却什么都没改。`--selftest` 因此断言每个指标都真的有正则命中。

用法（三个模式都从 `backend` 目录跑）：
    .venv/Scripts/python.exe scripts/check_docs.py             # 只报告，不一致则退出码 1
    .venv/Scripts/python.exe scripts/check_docs.py --fix       # 改文档里的数字
    .venv/Scripts/python.exe scripts/check_docs.py --selftest  # 验证正则仍能命中文档

只输出 ASCII：本机控制台是 GBK，中文会变乱码。
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys


BACKEND = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
#: 参与计数核对的文档。列在这里的文档必须存在，缺失即失败，
#: 否则删掉一份文档就等于悄悄缩小了检查面。
DOCS = [
    "README.md",
    "AGENTS.md",
    "DEPLOY.md",
    "DESIGN.md",
    "backend/README.md",
    "frontend/README.md",
    "backend/.env.example",
]


def measure() -> dict[str, int]:
    """从代码里数出全部计数，文档中的这些数字以此为准。"""
    sys.path.insert(0, str(BACKEND))

    from app.cli.support import child_env
    from app.database.models import Base
    from app.main import app
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    # pytest --collect-only 会打印中文收集项，必须显式按 UTF-8 解码，默认代码页会出错；
    # env 复用 `support.child_env()`，与其它子进程一致，不在这里各写一套编码。
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--collect-only"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=child_env(),
        check=False,
    ).stdout
    match = re.search(r"(\d+)\s+tests?\s+collected", collected)
    if not match:
        # 收集失败时不能退回 0：那会让每个文档里的测试数都「不一致」，
        # 而 `--fix` 会把它们全部改写成 0。宁可让检查自己报错。
        raise SystemExit(
            "pytest --collect-only produced no test count; fix collection before checking docs.\n"
            + collected[-2000:]
        )

    # FastAPI 0.162 起 app.routes 保存的是惰性 _IncludedRouter，不再能逐个取 path；
    # OpenAPI 是框架自己展开后的端点清单，也是对外契约的事实源。
    openapi_paths = app.openapi()["paths"]
    http_methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}

    return {
        "tools": len(ToolRegistry.get_all()),
        "endpoints": sum(
            1
            for path, operations in openapi_paths.items()
            if path.startswith("/api/")
            for method in operations
            if method in http_methods
        ),
        "tables": len(Base.metadata.tables),
        "routers": len([p for p in (BACKEND / "app/routers").glob("*.py") if p.name != "__init__.py"]),
        "services": len([p for p in (BACKEND / "app/services").glob("*.py") if p.name != "__init__.py"]),
        "schemas": len([p for p in (BACKEND / "app/schemas").glob("*.py") if p.name != "__init__.py"]),
        "views": len(list((ROOT / "frontend/src/views").glob("*.vue"))),
        "api_modules": len(list((ROOT / "frontend/src/api").glob("*.js"))),
        "test_files": len(list((BACKEND / "tests").glob("test_*.py"))),
        "tests": int(match.group(1)),
    }


# 每个指标覆盖文档里出现过的所有写法。宁可宽一点偶尔误报，也不要窄到漏检 ——
# 漏检的表现是「检查全部通过」，而文档里留着过时的数字。
# 回归绊线：正则收紧到只认裸数字时，`注册 N 个工具`、`断言恰好 N 个工具`、`# N 个页面`
# 这类写法会匹配不到，而检查依旧全绿。
PATTERNS: dict[str, list[str]] = {
    "tools": [r"(\d+)\s*个\*{0,2}\s*工具"],
    "endpoints": [
        r"(\d+)\s*个\*{0,2}\s*端点",
        r"(\d+)\s*个 API\*{0,2}\s*端点",
        r"(\d+)\s*个 API\]",
    ],
    "tables": [r"(\d+)\s*张\*{0,2}\s*表", r"表（\s*(\d+)\s*张\s*）"],
    "routers": [r"(\d+)\s*个\*{0,2}\s*路由模块", r"(\d+)\s*个 router\*{0,2}"],
    "services": [r"(\d+)\s*个\*{0,2}\s*服务模块", r"(\d+)\s*个\*{0,2}\s*服务\b"],
    "schemas": [r"(\d+)\s*个\*{0,2}\s*Pydantic"],
    "views": [r"(\d+)\s*个\*{0,2}\s*页面"],
    "api_modules": [r"(\d+)\s*个\*{0,2}\s*API 模块"],
    "test_files": [r"(\d+)\s*个\*{0,2}\s*离线 pytest 模块"],
    "tests": [
        r"(\d+)\s*个\*{0,2}\s*离线测试",
        r"(\d+)\s*个\*{0,2}\s*测试",
        r"(\d+)\s*项\*{0,2}\s*自动化测试通过",
    ],
}


def _in_inline_code(text: str, start: int) -> bool:
    """`start` 是否落在同一行的行内代码里（单反引号包裹）。"""
    line_start = text.rfind("\n", 0, start) + 1
    # 行内代码不跨行，所以只数本行匹配位置之前的反引号；奇数个说明在代码里。
    return text.count("`", line_start, start) % 2 == 1


def _matches(metric: str, text: str) -> list[re.Match]:
    """某个指标在 `text` 里的全部命中，按捕获数字的位置去重。

    两个正则可能命中同一个数字（同一行里既有「N 个端点」又有「N 个 API 端点」），
    按捕获组的 span 去重，免得 `--fix` 重复计数、打乱偏移量。

    行内代码里的数字要跳过：那是引用示例而不是计数声明，本文件的说明文字里就有这种例子。
    这也是 `（N 项）` 那个兜底正则留下的同类教训。
    Markdown 围栏里的 shell 注释仍然要检查，那是真的声明 ——
    所以只排除反引号，不排除代码块。
    """
    out: list[re.Match] = []
    for pattern in PATTERNS[metric]:
        out.extend(re.finditer(pattern, text))
    seen: set[tuple[int, int]] = set()
    unique: list[re.Match] = []
    for mm in sorted(out, key=lambda x: x.start(1)):
        key = (mm.start(1), mm.end(1))
        if key in seen:
            continue
        seen.add(key)
        if _in_inline_code(text, mm.start(1)):
            continue
        unique.append(mm)
    return unique


def check(fix: bool) -> tuple[list[str], int]:
    """逐文档核对每个指标；`fix` 为真时把不一致的数字改成实测值。"""
    m = measure()
    print("measured:")
    for key, value in m.items():
        print(f"  {key:12} {value:,}")

    failures: list[str] = []
    replaced = 0

    # 文档存在性先整体校验：静默跳过等于悄悄缩小检查面。
    # 放在指标循环外，避免同一份缺失文档被每个指标各报一次。
    missing_docs = [rel for rel in DOCS if not (ROOT / rel).exists()]
    failures.extend(f"{rel}: listed in DOCS but the file does not exist" for rel in missing_docs)

    for metric in PATTERNS:
        expected = str(m[metric])
        found_any = False

        for rel in DOCS:
            path = ROOT / rel
            if not path.exists():
                continue
            with open(path, encoding="utf-8", newline="") as fh:
                text = fh.read()
            matches = _matches(metric, text)
            if not matches:
                continue
            found_any = True

            wrong = [mm for mm in matches if mm.group(1) != expected]
            if not wrong:
                continue

            if not fix:
                for mm in wrong:
                    failures.append(f"{rel}: {metric} documented {mm.group(1)}, actual {expected}")
                continue

            # 从后往前替换：前面的偏移量不会被改写打乱。
            # 回归绊线：只替换第一个匹配时，第一个数字已正确就会 continue，
            # 后面的错误数字永远修不到，表现为 `--fix` 报 0 处修改而检查仍不通过。
            for mm in reversed(wrong):
                text = text[: mm.start(1)] + expected + text[mm.end(1) :]
                replaced += 1
            # newline="" 保留原有行尾：path.write_text() 在 Windows 上会把每个
            # \n 翻译成 \r\n，一次 `--fix` 就能把全部文档转成 CRLF，
            # 于是 ruff 与 git diff 把整个文件报成改动。
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            print(f"  FIXED {rel}: {metric} -> {expected} ({len(wrong)} 处)")

        if not found_any:
            failures.append(
                f"{metric}: no documented value matched any pattern -- "
                f"the check would silently pass. Patterns: {PATTERNS[metric]}"
            )

    return failures, replaced


def selftest() -> int:
    """每个指标都必须真的在文档里有代表，否则这个检查就是在说谎。"""
    m = measure()
    problems = 0
    for metric in PATTERNS:
        values = []
        for rel in DOCS:
            path = ROOT / rel
            if not path.exists():
                problems += 1
                print(f"  MISSING DOC {rel} (listed in DOCS)")
                continue
            for mm in _matches(metric, path.read_text(encoding="utf-8")):
                values.append(f"{rel}={mm.group(1)}")
        if not values:
            problems += 1
        print(
            f"  {'OK ' if values else 'MISSING'} {metric:12} actual={m[metric]:<6} doc: {sorted(set(values))}"
        )
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check documented counts against the code.")
    parser.add_argument("--fix", action="store_true", help="rewrite the numbers in the docs")
    parser.add_argument("--selftest", action="store_true", help="show which patterns match what")
    args = parser.parse_args()

    if args.selftest:
        code = selftest()
        print()
        print("selftest:", "FAIL (a metric is unrepresented)" if code else "ok")
        return code

    failures, replaced = check(fix=args.fix)
    if failures:
        print()
        print("FAILURES:")
        for f in failures:
            print(f"  {f}")
        print()
        print("Run with --fix to update, then re-run the test suite.")
        return 1

    print()
    if replaced:
        print(f"updated {replaced} value(s)")
    print("all documented counts match the code")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
