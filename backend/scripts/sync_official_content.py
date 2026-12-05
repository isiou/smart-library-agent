"""同步官网服务指南、读者规章与阅读活动档案，仅在 `ONLINE_DATA_MODE=on` 下运行"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys

from app.config import (
    OFFICIAL_CONTENT_MONTHS,
    ONLINE_DATA_ENABLED,
    ONLINE_DATA_MODE,
)


BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


from app.database.session import async_session, init_database  # noqa: E402
from app.services.official_content_service import sync_all  # noqa: E402


async def _run(months: int) -> None:
    """初始化数据库并执行同步，打印 JSON 结果"""
    await init_database()
    async with async_session() as session:
        result = await sync_all(session, months=months)
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))


def main() -> int:
    """解析参数并执行同步，off 模式拒绝运行

    Returns:
        整数结果
    """
    parser = argparse.ArgumentParser(description="Sync official library website content.")
    parser.add_argument("--months", type=int, default=OFFICIAL_CONTENT_MONTHS)
    args = parser.parse_args()
    if not ONLINE_DATA_ENABLED:
        print(
            f"[!!] ONLINE_DATA_MODE={ONLINE_DATA_MODE}; official content sync is disabled when ONLINE_DATA_MODE=off"
        )
        return 1
    asyncio.run(_run(max(1, min(args.months, 120))))
    print("[OK] official content sync finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
