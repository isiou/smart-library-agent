"""部署边界检查：默认口令与无 TLS 只允许本机/内网演示。"""

from __future__ import annotations

import ipaddress


_LOOPBACK_NAMES = {"localhost"}


def is_loopback_host(host: str) -> bool:
    """判断绑定地址是否只对本机可见。

    Args:
        host: 待判断的绑定地址。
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
    """非 loopback 绑定必须显式放行，否则拒绝启动。

    Args:
        host: 绑定地址。
        allow_insecure: 是否显式放行不安全部署。

    Raises:
        RuntimeError: 非 loopback 绑定且未显式放行。
    """
    if is_loopback_host(host) or allow_insecure:
        return
    raise RuntimeError(
        f"Refusing to bind to non-loopback host {host!r}. "
        "The demo build keeps a default admin password and has no TLS. "
        "Set ALLOW_INSECURE_DEPLOYMENT=true only for an isolated demo network."
    )
