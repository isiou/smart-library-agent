"""应用包：在子模块导入前清理 `NO_PROXY` 中 httpx 无法解析的 IPv6 字面量。"""

import os


def normalize_no_proxy(raw: str) -> str:
    """去掉 `NO_PROXY` 里带冒号的项（IPv6 字面量与其 CIDR 写法）。

    Args:
        raw: 原始 `NO_PROXY` 值，逗号分隔。
    """
    return ",".join(item.strip() for item in raw.split(",") if item.strip() and ":" not in item)


def apply_no_proxy_normalization() -> None:
    """就地规范 `NO_PROXY` 与 `no_proxy` 两个写法，幂等。"""
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw or ":" not in raw:
            continue
        normalized = normalize_no_proxy(raw)
        if normalized != raw:
            os.environ[name] = normalized


apply_no_proxy_normalization()
