"""部署边界检查：默认口令与无 TLS 只允许本机/内网演示。"""

from __future__ import annotations

import ipaddress


_LOOPBACK_NAMES = {"localhost"}


def is_loopback_host(host: str) -> bool:
    """判断绑定地址是否只对本机可见。"""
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

    默认管理员口令与无 TLS 仅适用于本机/内网演示。这个检查不是 TLS 替代品，
    只是把「把演示配置直接暴露到公网」变成需要明确确认的动作。
    """
    if is_loopback_host(host) or allow_insecure:
        return
    raise RuntimeError(
        f"Refusing to bind to non-loopback host {host!r}. "
        "The demo build keeps a default admin password and has no TLS. "
        "Set ALLOW_INSECURE_DEPLOYMENT=true only for an isolated demo network."
    )
