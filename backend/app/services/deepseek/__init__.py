"""DeepSeek API 接入层：端点、认证、思考模式、服务端联网工具、文件与流式补丁。

对外再导出部分子模块的公共符号；具体协议细节按职责拆到各子模块：

- `endpoints`：base_url 规范化与官方端点路径，出站请求不再各写一份地址
- `chat_model`：在 `ChatOpenAI` 之上补齐 Responses API 的 DeepSeek 扩展参数
- `reasoning`：把 `response.reasoning_text.delta` 接进 LangChain 流式块
- `safety`：内容安全审核参数与拒答文本
- `blocks`：消息内容块的读取工具
- `server_web_tools`：服务端联网工具的声明与引用提取
- `files`：Files API 上传与删除（附件 deepseek 轨）
- `ocr`：OCR 按页识别（知识库 PDF 导入）
"""

from app.services.deepseek.chat_model import DeepSeekChatOpenAI
from app.services.deepseek.endpoints import (
    CHAT_COMPLETIONS_PATH,
    DEFAULT_BASE_URL,
    MODELS_PATH,
    RESPONSES_PATH,
    api_base,
    api_url,
    auth_headers,
    tools_endpoint,
)
from app.services.deepseek.reasoning import install_reasoning_text_stream
from app.services.deepseek.safety import (
    REFUSAL_ANSWER,
    extract_refusal,
    safety_check_requires_thinking,
)
from app.services.deepseek.server_web_tools import (
    LOCAL_WEB_TOOLS,
    READ_URL_TOOL,
    SERVER_WEB_TOOLS,
    WEB_SEARCH_TOOL,
    extract_citations,
    server_web_tools_available,
)


__all__ = [
    "CHAT_COMPLETIONS_PATH",
    "DEFAULT_BASE_URL",
    "LOCAL_WEB_TOOLS",
    "MODELS_PATH",
    "READ_URL_TOOL",
    "REFUSAL_ANSWER",
    "RESPONSES_PATH",
    "SERVER_WEB_TOOLS",
    "WEB_SEARCH_TOOL",
    "DeepSeekChatOpenAI",
    "api_base",
    "api_url",
    "auth_headers",
    "extract_citations",
    "extract_refusal",
    "install_reasoning_text_stream",
    "safety_check_requires_thinking",
    "server_web_tools_available",
    "tools_endpoint",
]
