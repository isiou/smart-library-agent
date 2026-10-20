"""会话标题生成。

标题由模型根据用户的第一句话概括，而不是截取这句话的前若干字符 ——
后者会把「帮我找几本关于闽南文化的书，最好是地方文献」变成一串没有信息量的前缀，
侧栏里一屏看下去全是「帮我找几本关于闽南文化的书，最……」。

设计约束：

  - 只处理已登录用户的第一个回合。游客会话不落库，没有标题可存。
  - 与回答并发跑，在回合结束前入库。生成一次约 0.5–1.5 秒，串在回答之前会
    直接抬高首字延迟；并发跑则通常被回答本身的时间覆盖掉。
  - 失败一律退回 `fallback_title()`。标题永不为空 —— 侧栏里一条没有标题的
    会话比一条粗糙的标题更难用。
  - 只输出标题本身：模型偶尔会带上引号、《》、`标题：` 前缀或结尾句号，都要清掉。
"""

from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.services.llm_factory import LLMService


logger = logging.getLogger(__name__)

# 标题字数上限（按字符计，中文标题 12–16 字在侧栏里刚好一行放得下）。
TITLE_MAX_CHARS = 16

# 等待标题任务落地的上限（秒）。
# 它和回答并发执行，所以走到回合末尾时通常已经完成；这个上限只是兜底，
# 避免一个卡住的请求把整个回合拖住 —— 超时就退回 `fallback_title()`。
TITLE_WAIT_SECONDS = 1.5

# 传给模型的用户文本上限：标题只需要开场白，不需要整段长文。
_SOURCE_MAX_CHARS = 500

_SYSTEM_PROMPT = (
    "你是会话标题生成器，为用户与图书馆助手的这段对话起一个标题。\n"
    f"要求：不超过 {TITLE_MAX_CHARS} 个汉字；概括用户想做什么（如「闽南地方文献检索」"
    "「借阅规则咨询」「推荐科幻小说」）；不要引号、书名号、句号或任何解释；只输出标题本身。"
)

# 需要剥掉的前缀：模型有时会把提示词里的字段名一起写出来。
_PREFIX_RE = re.compile(r"^\s*(?:标题|会话标题|title)\s*[:：]\s*", re.IGNORECASE)
# 需要剥掉的包裹字符（成对时剥一次）。
_WRAPPERS = (
    ("《", "》"),
    ("「", "」"),
    ("『", "』"),
    ('"', '"'),
    ("'", "'"),
    ("`", "`"),
)
# 结尾的标点：标题不需要。
_TRAILING_PUNCT = "。．.，,；;：:！!？?、~～ \t"
# 两端都要剥掉的字符 = 结尾标点 + 包裹字符。
# 包裹字符也放进来，是为了处理不成对的退化输出（只有 `《` 或只有左引号）。
# 正常标题不会以未配对的括号开头或结尾，所以两端剥离是安全的。
_TRIM_CHARS = _TRAILING_PUNCT + "《》「」『』\"'`"


def clean_title(raw: str) -> str:
    """把模型输出整理成一个可直接入库的标题。

    清掉字段名前缀、包裹引号/书名号、换行与结尾标点，并按 `TITLE_MAX_CHARS` 截断。
    清理后为空说明模型没给出可用内容，返回空串由调用方决定退路。
    """
    text = (raw or "").replace("\r", " ").replace("\n", " ").strip()
    text = _PREFIX_RE.sub("", text)
    # 只剥一层：模型偶尔会写《「标题」》。
    for left, right in _WRAPPERS:
        if text.startswith(left) and text.endswith(right) and len(text) > len(left) + len(right):
            text = text[len(left) : -len(right)].strip()
            break
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(_TRIM_CHARS)
    return text[:TITLE_MAX_CHARS].strip()


def fallback_title(first_message: str) -> str:
    """模型不可用时的退路：取首句前 50 个字符。

    保证标题永不为空，且不依赖任何模型可用性 —— 没配 `DEEPSEEK_API_KEY` 的机器
    （例如离线跑数据脚本）走的就是这一条。
    """
    return re.sub(r"\s+", " ", (first_message or "").strip())[:50]


def _extract_text(message: object) -> str:
    """从 `AIMessage` 里取纯文本。

    `content` 可能是字符串，也可能是分块列表（部分 Provider 会把思考块一起返回），
    所以逐块挑出 `type` 为 text/缺省的片段，其余丢弃。
    """
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return ""


async def generate_session_title(first_message: str) -> str:
    """调用对话模型生成会话标题；任何失败都返回空串（由调用方退回 `fallback_title`）。

    这里刻意不抛异常：标题是装饰性信息，不该让它把一次正常的对话变成失败。
    """
    source = re.sub(r"\s+", " ", (first_message or "").strip())[:_SOURCE_MAX_CHARS]
    if not source:
        return ""

    try:
        response = await LLMService.get_instance().llm.ainvoke(
            [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=source)]
        )
    except Exception:
        logger.warning("会话标题生成失败，改用首句截断", exc_info=True)
        return ""

    return clean_title(_extract_text(response))


__all__ = [
    "TITLE_MAX_CHARS",
    "TITLE_WAIT_SECONDS",
    "clean_title",
    "fallback_title",
    "generate_session_title",
]
