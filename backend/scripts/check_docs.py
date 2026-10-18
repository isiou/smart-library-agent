"""文档计数一致性检查。

**为什么需要这个脚本**：这些数字在开发中反复漂移 —— 加一个端点、一张表、一个测试模块，
文档里的「86 个端点 / 24 张表 / 347 个测试」就悄悄错了。人工同步靠不住，交给它拦。

检查的是**可计算的事实**（从代码里数出来的），不是措辞。

## 三条自我约束（都是踩过的坑）

1. **每个指标允许多个正则。** 同一个数字在不同文档里的写法不同
   （`# 376 个离线测试` / `376 个测试，全部离线`），只写一个正则会漏掉大半 ——
   早期版本因此**从未检查过测试数**。
2. **替换必须验证真的发生了。** 早期版本用 `if 某关键词 in text` 当守卫，
   条件为真但 `str.replace` 因前缀不符（ruff 会去掉冗余的 `f`）而空转，
   于是打印「已补」却什么都没改。所以 `--selftest` 会验证每个指标都真的有正则命中。
3. **正则必须容忍 Markdown 粗体。** `（**100 个**端点）` 把数字和单位切开，
   早期版本的正则匹配不到，于是这个错误数字长期存活 —— 漏检的表现是
   「检查全部通过」，比误报危险得多。同理匹配不到 `表（19 张）` 这种后置量词写法。

用法::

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
#: 参与计数核对的文档。**列在这里的文档必须存在** —— 缺失即失败，
#: 否则删掉一份文档就等于悄悄缩小了检查面（TEST_PLAN.md 曾这样消失）。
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
    """从真正的唯一事实源里数出全部计数。"""
    sys.path.insert(0, str(BACKEND))

    from app.database.models import Base
    from app.main import app
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--collect-only"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    match = re.search(r"(\d+)\s+tests?\s+collected", collected)
    if not match:
        # 收集失败时**不能**退回 0：那会让每个文档里的测试数都「不一致」，
        # 而 `--fix` 会把它们全部改写成 0。宁可让检查自己报错。
        raise SystemExit(
            "pytest --collect-only produced no test count; fix collection before checking docs.\n"
            + collected[-2000:]
        )

    return {
        "tools": len(ToolRegistry.get_all()),
        "endpoints": len([r for r in app.routes if getattr(r, "path", "").startswith("/api/")]),
        "tables": len(Base.metadata.tables),
        "routers": len([p for p in (BACKEND / "app/routers").glob("*.py") if p.name != "__init__.py"]),
        "services": len([p for p in (BACKEND / "app/services").glob("*.py") if p.name != "__init__.py"]),
        "schemas": len([p for p in (BACKEND / "app/schemas").glob("*.py") if p.name != "__init__.py"]),
        "views": len(list((ROOT / "frontend/src/views").glob("*.vue"))),
        "api_modules": len(list((ROOT / "frontend/src/api").glob("*.js"))),
        "test_files": len(list((BACKEND / "tests").glob("test_*.py"))),
        "tests": int(match.group(1)),
    }


# 宽正则：每个指标覆盖文档里出现过的**所有**写法。
# 宁可宽一点偶尔误报，也不要窄到漏检 —— 漏检的表现是「检查全部通过」，
# 而文档里留着过时的数字。早期版本用了带 `**` 的窄正则，于是
# `注册 13 个工具`、`断言恰好 13 个工具`、`# 10 个页面` 这些**根本没被检查过**。
PATTERNS: dict[str, list[str]] = {
    "tools": [r"(\d+)\s*个\*{0,2}\s*工具"],
    "endpoints": [
        r"(\d+)\s*个\*{0,2}\s*端点",
        r"(\d+)\s*个 API\*{0,2}\s*端点",
        r"(\d+)\s*个 API\]",
    ],
    "tables": [r"(\d+)\s*张\*{0,2}\s*表", r"表（\s*(\d+)\s*张\s*）", r"(\d+)\s*张）"],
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
    """`start` 是否落在同一行的**行内代码**里（单反引号包裹）。"""
    line_start = text.rfind("\n", 0, start) + 1
    # 行内代码不跨行，所以只数本行匹配位置之前的反引号；奇数个说明在代码里。
    return text.count("`", line_start, start) % 2 == 1


def _matches(metric: str, text: str) -> list[re.Match]:
    """某个指标的全部命中，按捕获数字的 span 去重。

    两条规则：

    * 两个正则可能命中同一个数字（同一行里既有「90 个端点」又有「90 个 API 端点」），
      按捕获组的 span 去重，免得 `--fix` 重复计数、打乱偏移量。
    * **跳过行内代码里的数字。** `` `（**100 个**端点）` `` 这类是**引用示例**，
      不是计数声明 —— 本文件的说明文字里就有这种例子，不排除的话 `--fix`
      会把「举例说明规则」改写成真实计数，把规则本身解释坏。
      这也是 `（(\\d+) 项）` 那个兜底正则留下的同类教训。
      注意：Markdown 围栏里的 shell 注释（如 `# 615 个测试`）**仍然要检查** ——
      那是真的声明，所以只排除反引号，不排除代码块。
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
    m = measure()
    print("measured:")
    for key, value in m.items():
        print(f"  {key:12} {value:,}")

    failures: list[str] = []
    replaced = 0

    # 先整体校验文档存在性：静默跳过等于悄悄缩小检查面（删掉文档后什么都不会报）。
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
            # 早期版本用 re.search 只替换**第一个**匹配，第一个已正确时就 continue，
            # 后面的错误匹配永远修不到 —— 表现为「--fix 报 0 处修改但检查仍不通过」。
            for mm in reversed(wrong):
                text = text[: mm.start(1)] + expected + text[mm.end(1) :]
                replaced += 1
            # newline="" 保留原有行尾。用 path.write_text() 会在 Windows 上把每个
            # \n 翻译成 \r\n —— 早期版本因此每跑一次 --fix 就把 6 个文档全转成 CRLF，
            # 于是 ruff / git diff 把整个文件报成改动。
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
