"""基于内存滑动窗口的接口限流器"""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


logger = logging.getLogger(__name__)


# 限流配额元组（时间窗口秒数, 窗口内最大请求数）
GUEST_LIMIT = (600, 20)
USER_LIMIT = (600, 60)
ANALYSIS_LIMIT = (600, 6)
ADMIN_AI_LIMIT = (600, 30)
LOGIN_IP_LIMIT = (600, 120)
LOGIN_ACCOUNT_LIMIT = (600, 10)
LOGIN_USER_LIMIT = (600, 20)
READ_LIMIT = (600, 120)

# 主体请求时间戳滑动队列及周期清理游标
_hits: dict[str, deque[float]] = defaultdict(deque)
_last_sweep = 0.0
_SWEEP_INTERVAL = 300.0


def _sweep(now: float, window: float) -> None:
    """清理过期时间戳与空闲限流桶"""
    global _last_sweep
    if now - _last_sweep < _SWEEP_INTERVAL:
        return
    _last_sweep = now
    for key in list(_hits):
        bucket = _hits[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if not bucket:
            _hits.pop(key, None)


def reset() -> None:
    """重置全部内存限流计数"""
    _hits.clear()
    global _last_sweep
    _last_sweep = 0.0


def client_ip(request: Request) -> str:
    """解析请求客户端 IP 地址

    Args:
        request: 当前 HTTP 请求

    Returns:
        文本结果
    """
    return _guest_ip(request)


def identity_for(request: Request, user) -> str:
    """生成限流主体标识（登录用户按 user_id，游客按 IP）

    Args:
        request: 当前 HTTP 请求
        user: 登录用户或 None

    Returns:
        文本结果
    """
    if user is not None:
        return f"user:{user.id}"
    host = _guest_ip(request)
    return f"ip:{host}"


def _guest_ip(request: Request) -> str:
    """仅在直连对端命中受信代理时从 X-Forwarded-For 解析真实客户端 IP"""
    from app.config import TRUSTED_PROXY_NETWORKS

    peer = request.client.host if request.client else "unknown"
    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return peer

    if not any(peer_ip in network for network in TRUSTED_PROXY_NETWORKS):
        return str(peer_ip)

    forwarded = request.headers.get("x-forwarded-for", "")
    chain = [value.strip() for value in forwarded.split(",") if value.strip()]
    for value in reversed(chain):
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return str(peer_ip)
        if not any(address in network for network in TRUSTED_PROXY_NETWORKS):
            return str(address)
    return str(peer_ip)


def check(
    request: Request,
    user,
    *,
    limit=None,
    scope: str = "chat",
    identity: str | None = None,
) -> None:
    """校验并记录单次请求配额，超限时抛出 429

    Args:
        request: 当前 HTTP 请求
        user: 登录用户或 None
        limit: 配额元组 (窗口秒数, 上限)
        scope: 限流作用域标识
        identity: 自定义限流主体键

    Raises:
        HTTPException: 超出配额上限时抛出 429
    """
    window, cap = limit or (GUEST_LIMIT if user is None else USER_LIMIT)
    now = time.monotonic()
    subject = identity or identity_for(request, user)
    key = subject if scope == "chat" else f"{scope}:{subject}"

    _sweep(now, max(GUEST_LIMIT[0], USER_LIMIT[0], ANALYSIS_LIMIT[0]))

    bucket = _hits[key]
    while bucket and now - bucket[0] > window:
        bucket.popleft()

    if len(bucket) >= cap:
        retry_after = max(1, int(window - (now - bucket[0])) + 1)
        action = "登录尝试" if scope.startswith("login") else "请求"
        # 仅记录脱敏限流摘要
        logger.warning(
            "触发限流 scope=%s authed=%s retry_after=%ss",
            scope,
            user is not None,
            retry_after,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(f"{action}过于频繁：{window // 60} 分钟内最多 {cap} 次，请 {retry_after} 秒后再试。"),
            headers={"Retry-After": str(retry_after)},
        )

    bucket.append(now)


def current_usage(request: Request, user) -> dict:
    """查询主体在当前窗口内的只读配额使用情况

    Args:
        request: 当前 HTTP 请求
        user: 登录用户或 None

    Returns:
        包含 limit、used、window_seconds 与 remaining 的字典
    """
    window, limit = GUEST_LIMIT if user is None else USER_LIMIT
    now = time.monotonic()
    bucket = _hits[identity_for(request, user)]
    used = sum(1 for t in bucket if now - t <= window)
    return {
        "limit": limit,
        "used": used,
        "window_seconds": window,
        "remaining": max(limit - used, 0),
    }
