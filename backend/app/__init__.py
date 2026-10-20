"""应用包：初始化时只做一件环境卫生的事。

把 `NO_PROXY` / `no_proxy` 里 httpx 解析不了的 IPv6 字面量去掉。放在这里而不是
`app.config`，是因为 `app.*` 的任何子模块都必须先经过包初始化——而
`langchain_ollama` 与 `huggingface_hub` 都在 import 阶段读取这两个变量并固化下来，
晚一步规范就已经失效。

回归绊线：`NO_PROXY=localhost,127.0.0.1,[::1]`（Windows 上很常见）会让 `ollama`
客户端构造时抛 `httpx.InvalidURL: Invalid port: ':1]'`，报错没有一个字指向代理
设置，应用连导入都完不成。

这里只能用标准库：`start.py` 要在虚拟环境还没建好时 import `app.cli.support`，
而 `app.config` 会拉进 `python-dotenv`。
"""

import os


def normalize_no_proxy(raw: str) -> str:
    """去掉 `NO_PROXY` 里带冒号的项（IPv6 字面量与其 CIDR 写法）。

    代理例外按主机名匹配，IPv6 字面量在这张表里没有可用语义；去掉它们不改变
    任何实际的直连行为。其余项原样保留，顺序不变。
    """
    return ",".join(item.strip() for item in raw.split(",") if item.strip() and ":" not in item)


def apply_no_proxy_normalization() -> None:
    """就地规范两个大小写写法。幂等：规范过的值里没有冒号，第二次调用什么都不做。"""
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw or ":" not in raw:
            continue
        normalized = normalize_no_proxy(raw)
        if normalized != raw:
            os.environ[name] = normalized


apply_no_proxy_normalization()
