"""核对文档里的计数声明是否与代码实测一致，支持 --fix 改写与 --selftest 自检"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys


BACKEND = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
# 参与计数核对的文档，缺失即失败，不允许静默缩小检查面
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
    """从代码里数出全部计数"""
    sys.path.insert(0, str(BACKEND))

    from app.cli.support import child_env
    from app.database.models import Base
    from app.main import app
    from app.tools.registry import ToolRegistry

    ToolRegistry.initialize_defaults()

    # pytest 收集输出必须显式按 UTF-8 解码，默认代码页会出错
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
        # 收集失败必须报错，不能退回 0，否则 --fix 会把文档里的测试数全改成 0
        raise SystemExit(
            "pytest --collect-only produced no test count; fix collection before checking docs.\n"
            + collected[-2000:]
        )

    # 端点数从 OpenAPI 展开后的路径清单统计，它是对外契约的事实源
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
        "routers": len(
            [
                p
                for p in (BACKEND / "app/routers").glob("*.py")
                if p.name != "__init__.py"
            ]
        ),
        "services": len(
            [
                p
                for p in (BACKEND / "app/services").glob("*.py")
                if p.name != "__init__.py"
            ]
        ),
        "schemas": len(
            [
                p
                for p in (BACKEND / "app/schemas").glob("*.py")
                if p.name != "__init__.py"
            ]
        ),
        "views": len(list((ROOT / "frontend/src/views").glob("*.vue"))),
        "api_modules": len(list((ROOT / "frontend/src/api").glob("*.js"))),
        "test_files": len(list((BACKEND / "tests").glob("test_*.py"))),
        "tests": int(match.group(1)),
    }


PATTERNS: dict[str, list[str]] = {
    "tools": [r"(\d+)\s*个\*{0,2}\s*工具"],
    "endpoints": [
        r"(\d+)\s*个\*{0,2}\s*端点",
        r"(\d+)\s*个 API\*{0,2}\s*端点",
        r"(\d+)\s*个 API\]",
    ],
    "tables": [r"(\d+)\s*张\*{0,2}\s*表", r"表（\s*(\d+)\s*张\s*）"],
    # routers 目录的树注释写成「N 个模块，M 个端点」，只在后接端点计数时才算路由模块数
    "routers": [
        r"(\d+)\s*个\*{0,2}\s*路由模块",
        r"(\d+)\s*个\*{0,2}\s*模块(?=\s*[，,、]\s*\d+\s*个端点)",
        r"(\d+)\s*个 router\*{0,2}",
    ],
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
    """`start` 是否落在同一行的行内代码里（单反引号包裹）"""
    line_start = text.rfind("\n", 0, start) + 1
    # 行内代码不跨行，所以只数本行匹配位置之前的反引号；奇数个说明在代码里
    return text.count("`", line_start, start) % 2 == 1


def _matches(metric: str, text: str) -> list[re.Match]:
    """返回指标在文本里的全部命中，按捕获数字位置去重并跳过行内代码"""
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
    """逐文档核对每个指标的计数声明

    Args:
        fix: 为真时把不一致的数字改写成实测值

    Returns:
        失败信息列表与实际修改处数"""
    m = measure()
    print("measured:")
    for key, value in m.items():
        print(f"  {key:12} {value:,}")

    failures: list[str] = []
    replaced = 0

    # 文档存在性先整体校验，避免静默缩小检查面或同一缺失被重复报告
    missing_docs = [rel for rel in DOCS if not (ROOT / rel).exists()]
    failures.extend(
        f"{rel}: listed in DOCS but the file does not exist" for rel in missing_docs
    )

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
                    failures.append(
                        f"{rel}: {metric} documented {mm.group(1)}, actual {expected}"
                    )
                continue

            # 从后往前替换，避免改写打乱前面匹配的偏移量
            for mm in reversed(wrong):
                text = text[: mm.start(1)] + expected + text[mm.end(1) :]
                replaced += 1
            # newline="" 保留原有行尾，避免 Windows 下把 LF 转成 CRLF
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
    """自检每个指标在文档里都有正则命中"""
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
    """解析参数并执行核对、修复或自检"""
    parser = argparse.ArgumentParser(
        description="Check documented counts against the code."
    )
    parser.add_argument(
        "--fix", action="store_true", help="rewrite the numbers in the docs"
    )
    parser.add_argument(
        "--selftest", action="store_true", help="show which patterns match what"
    )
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
