"""CI 用的文档一致性检查。

**为什么需要这个脚本**：这些数字在开发中反复漂移 —— 加一个端点、一张表、一个测试模块，
文档里的「86 个端点 / 24 张表 / 347 个测试」就悄悄错了。人工同步靠不住，让 CI 来拦。

检查的是**可计算的事实**（从代码里数出来的），不是措辞。

## 两条自我约束（都是踩过的坑）

1. **每个指标允许多个正则。** 同一个数字在不同文档里的写法不同
   （`# 376 个离线测试` / `376 个测试，全部离线` / `376 项自动化测试通过`），
   只写一个正则会漏掉大半 —— 早期版本因此**从未检查过测试数**。
2. **替换必须验证真的发生了。** 早期版本用 `if 某关键词 in text` 当守卫，
   条件为真但 `str.replace` 因前缀不符（ruff 会去掉冗余的 `f`）而空转，
   于是打印「已补」却什么都没改。一个防漂移的工具自己犯了它要防的错，
   所以现在每次替换都断言原文与新文不同，且 `--selftest` 会验证每个指标都真的有正则命中。

用法::

    .venv/Scripts/python.exe scripts/check_docs.py             # 只报告（CI 用）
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
DOCS = [
    "README.md",
    "AGENTS.md",
    "DEPLOY.md",
    "TEST_PLAN.md",
    "backend/README.md",
    "backend/DEPLOY_GUIDE.md",
]


def measure() -> dict[str, int]:
    """Count everything from the real source of truth."""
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

    return {
        "tools": len(ToolRegistry.get_all()),
        "endpoints": len([r for r in app.routes if getattr(r, "path", "").startswith("/api/")]),
        "tables": len(Base.metadata.tables),
        "views": len(list((ROOT / "frontend/src/views").glob("*.vue"))),
        "api_modules": len(list((ROOT / "frontend/src/api").glob("*.js"))),
        "test_files": len(list((BACKEND / "tests").glob("test_*.py"))),
        "tests": int(match.group(1)) if match else 0,
    }


# 宽正则：每个指标覆盖文档里出现过的**所有**写法。
# 宁可宽一点偶尔误报，也不要窄到漏检 —— 漏检的表现是「检查全部通过」，
# 而文档里留着过时的数字。早期版本用了带 `**` 的窄正则，于是
# `注册 13 个工具`、`断言恰好 13 个工具`、`# 10 个页面` 这些**根本没被检查过**。
PATTERNS: dict[str, list[str]] = {
    "tools": [r"(\d+) 个工具"],
    "endpoints": [r"(\d+) 个端点", r"(\d+) 个 API 端点", r"(\d+) 个 API\]"],
    "tables": [r"(\d+) 张表"],
    "views": [r"(\d+) 个页面"],
    "api_modules": [r"(\d+) 个 API 模块"],
    "test_files": [r"(\d+) 个离线 pytest 模块", r"(\d+) 个模块）"],
    "tests": [
        r"(\d+) 个离线测试",
        r"(\d+) 个测试",
        r"(\d+) 项自动化测试通过",
        r"（(\d+) 项）",
    ],
}


def _matches(metric: str, text: str) -> list[re.Match]:
    """Every match for a metric, deduplicated by the captured number's span.

    Two patterns can hit the same number (e.g. a line containing both
    "90 个端点" and "90 个 API 端点"); dedup keeps the fix loop from
    double-counting or corrupting offsets.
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
        unique.append(mm)
    return unique


def check(fix: bool) -> tuple[list[str], int]:
    m = measure()
    print("measured:")
    for key, value in m.items():
        print(f"  {key:12} {value:,}")

    failures: list[str] = []
    replaced = 0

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
    """Every metric must be represented in the docs, or the check lies."""
    m = measure()
    problems = 0
    for metric in PATTERNS:
        values = []
        for rel in DOCS:
            path = ROOT / rel
            if not path.exists():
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
