"""服务绑定地址安全检查"""

from __future__ import annotations

import ipaddress


_LOOPBACK_NAMES = {"localhost"}


def is_loopback_host(host: str) -> bool:
    """判断主机名或 IP 地址是否为本机回环地址

    Args:
        host: 待检查的绑定地址

    Returns:
        布尔结果
    """
    value = (host or "").strip().strip("[]").lower()
    if not value:
        return False
    if value in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def assert_safe_bind(host: str, allow_insecure: bool) -> None:
    """校验非回环地址绑定是否获得显式放行

    Args:
        host: 绑定地址
        allow_insecure: 是否放行不安全网络绑定

    Raises:
        RuntimeError: 未放行非回环地址绑定
    """
    if is_loopback_host(host) or allow_insecure:
        return
    raise RuntimeError(
        f"Refusing to bind to non-loopback host {host!r}. "
        "The demo build keeps a default admin password and has no TLS. "
        "Set ALLOW_INSECURE_DEPLOYMENT=true only for an isolated demo network."
    )
