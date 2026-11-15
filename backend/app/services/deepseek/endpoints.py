"""DeepSeek 官方端点与认证：所有出站请求共用这一处定义。

对话走 `POST {base}/responses`，简单文本生成走 `POST {base}/chat/completions`；
搜索与抓取分别在 `POST {base}/v1/tools/search` 与 `POST {base}/v1/tools/fetch`；
模型列表是 `GET {base}/models`。`base_url` 的官方取值是 https://api.deepseek.com，
不带 `/v1`。
"""

from __future__ import annotations


DEFAULT_BASE_URL = "https://api.deepseek.com"

RESPONSES_PATH = "/responses"
CHAT_COMPLETIONS_PATH = "/chat/completions"
MODELS_PATH = "/models"
TOOLS_PREFIX = "/v1/tools"


def api_base(base: str) -> str:
    """规范化 `base_url`：去掉尾部斜杠，空值回落到官方地址。

    Args:
        base: 配置里的基址，可能带尾斜杠或为空。
    """
    value = (base or "").strip().rstrip("/")
    return value or DEFAULT_BASE_URL


def api_url(base: str, path: str) -> str:
    """把 `base_url` 与端点路径拼成完整地址。

    Args:
        base: 配置里的基址。
        path: 以 `/` 开头的端点路径。
    """
    return f"{api_base(base)}{path}"


def tools_endpoint(base: str, name: str) -> str:
    """拼接 Search / Fetch 端点，容忍基址末尾误带 `/v1`。

    Args:
        base: 配置里的基址。
        name: `search` 或 `fetch`。
    """
    root = api_base(base)
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return f"{root}{TOOLS_PREFIX}/{name}"


def auth_headers(api_key: str) -> dict[str, str]:
    """DeepSeek 全部接口共用的认证头。

    Args:
        api_key: DeepSeek 的 API Key。
    """
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
