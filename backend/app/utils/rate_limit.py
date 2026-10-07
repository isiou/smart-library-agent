"""对话端点的内存滑动窗口限流。

`POST /chat/messages` 对游客开放是刻意的产品设计，但每条消息都会真实调用
DeepSeek 并计费，所以必须限流。

## 设计选择

* **内存滑动窗口，不引入依赖。** 本项目明确单进程运行（见 DEPLOY.md：SQLite 单写者 +
  嵌入式 ChromaDB，多 worker 会互相争用），所以进程内计数是准确的。换多进程时要改成
  Redis 之类的共享存储 —— 这一点写在下面的注释里，避免以后有人直接加 worker。
* **游客按 IP，登录用户按账号。** 游客的 `session_id` 由客户端自带、可以随手换，
  拿它当限流键等于没限流。登录用户按账号，这样同一个人换 IP 也照样受限。
* **只限昂贵的端点。** 只挂在 `/chat/messages` 上；列表、删除这类不花钱的操作不限。
* **429 + Retry-After**，让客户端知道等多久，而不是一个笼统的 500。
"""

from __future__ import annotations

import ipaddress
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


# (窗口秒数, 窗口内最大请求数)
GUEST_LIMIT = (600, 20)  # 游客：10 分钟 20 条
USER_LIMIT = (600, 60)  # 登录用户：10 分钟 60 条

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


def identity_for(request: Request, user) -> str:
    """登录用户按账号限流，游客按 IP 限流。

    游客不能用 ``session_id`` 限流：它由客户端自带、可以随手更换，等于没限流。
    """
    if user is not None:
        return f"user:{user.id}"
    host = _guest_ip(request)
    return f"ip:{host}"


def _guest_ip(request: Request) -> str:
    """解析游客 IP，且不轻信可伪造的转发头。

    只有对端地址命中 ``TRUSTED_PROXY_IPS``（解析为 ``TRUSTED_PROXY_NETWORKS``）时
    才看 ``X-Forwarded-For``。链从右往左走，取第一个不属于受信代理的地址 ——
    代理是追加写，右侧的地址最近可信。

    不能直接用 ``request.client.host``：放在反向代理后面时它是代理地址，于是所有
    游客共用一个桶，配额变成全站配额。链里出现无法解析的值时回退到对端地址，
    失败时收紧而不是放宽。``TRUSTED_PROXY_IPS`` 留空即完全忽略转发头。
    """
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


def check(request: Request, user) -> None:
    """调用方用尽窗口时抛 429。

    故意保持同步：读计数与写计数之间没有 ``await``，检查不会与同一事件循环上的
    其他请求交错。
    """
    window, limit = GUEST_LIMIT if user is None else USER_LIMIT
    now = time.monotonic()
    key = identity_for(request, user)

    _sweep(now, float(window))

    bucket = _hits[key]
    while bucket and now - bucket[0] > window:
        bucket.popleft()

    if len(bucket) >= limit:
        retry_after = max(1, int(window - (now - bucket[0])) + 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"请求过于频繁：{window // 60} 分钟内最多 {limit} 条消息，"
                f"请 {retry_after} 秒后再试。登录后可获得更高额度。"
            ),
            headers={"Retry-After": str(retry_after)},
        )

    bucket.append(now)


def current_usage(request: Request, user) -> dict:
    """已用掉的窗口额度，暴露给客户端用于自我限速。"""
    window, limit = GUEST_LIMIT if user is None else USER_LIMIT
    now = time.monotonic()
    bucket = _hits[identity_for(request, user)]
    used = sum(1 for t in bucket if now - t <= window)
    return {"limit": limit, "used": used, "window_seconds": window, "remaining": max(limit - used, 0)}
