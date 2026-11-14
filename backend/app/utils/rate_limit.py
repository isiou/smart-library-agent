"""对话与 AI 解读端点的内存滑动窗口限流：游客按 IP、登录用户按账号，超限返回 429 + `Retry-After`，内存计数以单进程为前提。"""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


logger = logging.getLogger(__name__)


# (窗口秒数, 窗口内最大请求数)
GUEST_LIMIT = (600, 20)
USER_LIMIT = (600, 60)
# AI 解读按成功请求计费且无法预知缓存命中，每次 POST 都记一次额度。
ANALYSIS_LIMIT = (600, 6)
# 管理端付费 AI 操作：单次请求可能触发多条模型调用，限制的是请求数。
ADMIN_AI_LIMIT = (600, 30)
# 登录：单 IP 与 IP + 用户名分开计数，后者用于阻止针对单个账号的慢速爆破。
LOGIN_IP_LIMIT = (600, 120)
LOGIN_ACCOUNT_LIMIT = (600, 10)
LOGIN_USER_LIMIT = (600, 20)
# 公开读接口（特藏图谱/语义、在线目录）的单 IP 配额；它们会触发数据库聚合或外部请求。
READ_LIMIT = (600, 120)

# identity -> 时间戳队列。单进程假设见模块 docstring。
_hits: dict[str, deque[float]] = defaultdict(deque)
# 上一次清理时间，避免每次请求都遍历全部键。
_last_sweep = 0.0
_SWEEP_INTERVAL = 300.0


def _sweep(now: float, window: float) -> None:
    """清理空桶与过期桶，避免长驻进程无限增长。"""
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
    """清空全部计数，供测试使用。"""
    _hits.clear()
    global _last_sweep
    _last_sweep = 0.0


def client_ip(request: Request) -> str:
    """返回审计用的客户端地址，与游客限流共用同一套可信代理解析。

    Args:
        request: 当前请求。
    """
    return _guest_ip(request)


def identity_for(request: Request, user) -> str:
    """登录用户按账号限流，游客按 IP 限流，不用客户端可随意更换的 `session_id`。

    Args:
        request: 当前请求。
        user: 登录用户，None 表示游客。
    """
    if user is not None:
        return f"user:{user.id}"
    host = _guest_ip(request)
    return f"ip:{host}"


def _guest_ip(request: Request) -> str:
    """解析游客 IP：仅当对端命中受信代理才读 `X-Forwarded-For`，从右往左取第一个非代理地址，遇无法解析的值回退对端地址。"""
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
    """记一次请求到配额桶，用尽窗口时抛 429；保持同步使读写计数不与其它请求交错。

    Args:
        request: 当前请求。
        user: 登录用户，None 表示游客。
        limit: (窗口秒数, 上限) 元组，不给时沿用对话额度。
        scope: 配额桶名，对话与 AI 解读等不同成本分开计数。
        identity: 自定义限流键，用于 IP + 账号这类组合键场景。

    Raises:
        HTTPException: 429，窗口配额用尽。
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
        # 只记 scope 与是否登录，不记 IP/账号等可识别信息。
        logger.warning(
            "rate limited scope=%s authed=%s retry_after=%ss",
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
    """返回给定主体在当前窗口里已用掉的额度，只读不记账。

    Args:
        request: 当前请求。
        user: 登录用户，None 表示游客。

    Returns:
        含 limit、used、window_seconds、remaining 的字典。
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
