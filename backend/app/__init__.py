"""应用包初始化：清理 NO_PROXY 中无法解析的 IPv6 项"""

import os


def normalize_no_proxy(raw: str) -> str:
    """移除 NO_PROXY 中含冒号的项

    Args:
        raw: 逗号分隔的原始 NO_PROXY 值

    Returns:
        文本结果
    """
    return ",".join(item.strip() for item in raw.split(",") if item.strip() and ":" not in item)


def apply_no_proxy_normalization() -> None:
    """幂等规范化 NO_PROXY 与 no_proxy 环境变量"""
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw or ":" not in raw:
            continue
        normalized = normalize_no_proxy(raw)
        if normalized != raw:
            os.environ[name] = normalized


apply_no_proxy_normalization()
