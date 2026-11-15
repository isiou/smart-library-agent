"""Agent 执行入口：构建并运行 LangGraph ReAct 智能体。"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage

from app.config import LLM_PROVIDER, LLM_TOTAL_TIMEOUT_SECONDS, MAX_HISTORY_CHARS
from app.prompts import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.context_blocks import (
    IMAGE_ATTACHMENT_HEADER,
    IMAGE_ATTACHMENT_NOTE,
    READER_HISTORY_HEADER,
    READER_LINE_DEPARTMENT,
    READER_LINE_IDENTITY,
    READER_LINE_INTERESTS,
    READER_LINE_MAJOR,
    READER_PROFILE_FOOTER,
    READER_PROFILE_HEADER,
    SERVER_WEB_SEARCH_NOTE,
    USER_QUESTION_MARKER,
    WEB_SEARCH_GRANT,
    attachment_block,
)
from app.prompts.persona import (
    DEFAULT_PERSONA,
    PERSONAS,
    build_persona_block,
    get_persona,
)
from app.services.checkpoint_service import CheckpointService
from app.services.deepseek import (
    LOCAL_WEB_TOOLS,
    REFUSAL_ANSWER,
    extract_citations,
    extract_refusal,
    safety_check_requires_thinking,
    server_web_tools_available,
)
from app.services.deepseek.blocks import content_blocks
from app.services.lifecycle_service import build_lifecycle_block, stage_for_user
from app.services.llm_factory import LLMService, build_chat_model
from app.services.memory_store import LibraryMemoryStore, get_user_profile_text
from app.tools.registry import ToolRegistry
from app.utils.context import get_sources_collector


logger = logging.getLogger(__name__)


def _trim_history(messages: list[dict], limit: int = MAX_HISTORY_CHARS) -> list[dict]:
    """从最早消息开始丢弃，保留最近的历史与至少一条消息。"""
    if limit <= 0:
        return []
    kept: list[dict] = []
    total = 0
    for message in reversed(messages):
        chars = len(str(message.get("content") or ""))
        if kept and total + chars > limit:
            break
        kept.append(message)
        total += chars
    kept.reverse()
    return kept


# 加密网页 blob 随轮次累积会撑大上下文，回传只在最近若干条工具调用内保持完整。
MAX_SERVER_TOOL_ITEMS = 20


def _replay_messages(messages: list[dict]) -> list:
    """把历史消息转成 LangChain 消息；服务端工具 item 拼回助手 content 块。

    item 只在 deepseek Provider 下回传：其它 Provider 的转换器不认这类内容块，
    整轮历史回放会直接失败，因此按纯文本回放并丢弃 item。
    item 总数超过上限时丢弃最旧，防止加密网页 blob 撑大上下文。

    Args:
        messages: 含 role/content 与可选 server_tool_items 的历史字典列表。
    """
    carry_items = LLM_PROVIDER == "deepseek"
    lc_messages: list = []
    for message in messages:
        if message["role"] == "user":
            lc_messages.append(HumanMessage(content=message["content"]))
        elif message["role"] == "assistant":
            items = (message.get("server_tool_items") or []) if carry_items else []
            if items:
                lc_messages.append(AIMessage(content=[*items, {"type": "text", "text": message["content"]}]))
            else:
                lc_messages.append(AIMessage(content=message["content"]))

    total = sum(
        1
        for msg in lc_messages
        if isinstance(msg.content, list)
        for block in msg.content
        if isinstance(block, dict) and block.get("type") == "web_search_call"
    )
    to_drop = total - MAX_SERVER_TOOL_ITEMS
    if to_drop > 0:
        logger.info("服务端工具 item 超过上限，丢弃最旧 %d 条", to_drop)
        for msg in lc_messages:
            if to_drop <= 0:
                break
            if not isinstance(msg.content, list):
                continue
            kept = []
            for block in msg.content:
                if to_drop > 0 and isinstance(block, dict) and block.get("type") == "web_search_call":
                    to_drop -= 1
                    continue
                kept.append(block)
            msg.content = kept
    return lc_messages


# 需要注入读者画像的提问；检索类问题不注入，保持提示精简与工具参数抽取稳定。
_PERSONALIZATION_KEYWORDS = (
    "推荐",
    "想看",
    "随便",
    "介绍几本",
    "有什么书",
    "帮我找",
    "适合我",
    "借什么",
    "最近看什么",
    "有什么推荐",
    "读什么",
    "找本书",
    "哪本好",
    "按我的",
    "根据我的",
    "结合我的",
    "适合我的",
)


def _is_personalization_query(content: str) -> bool:
    """判断提问是否与推荐或个人偏好有关。"""
    return any(kw in content for kw in _PERSONALIZATION_KEYWORDS)


def _extract_text(chunk: Any) -> str:
    """只从流式分片里取出回答文本，不含思考内容。"""
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


def _extract_reasoning(chunk: Any) -> str:
    """从流式分片里取出思考内容，与回答文本分开。"""
    kwargs = getattr(chunk, "additional_kwargs", None)
    if isinstance(kwargs, dict):
        reasoning = kwargs.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            return reasoning

    content = getattr(chunk, "content", None)
    if not isinstance(content, list):
        return ""

    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type in ("reasoning", "thinking"):
            direct = block.get("text")
            if isinstance(direct, str):
                parts.append(direct)
            for nest_key in ("content", "summary"):
                nested = block.get(nest_key)
                if not isinstance(nested, list):
                    continue
                parts.extend(
                    item.get("text") or ""
                    for item in nested
                    if isinstance(item, dict)
                    and item.get("type") in ("reasoning_text", "summary_text", "text")
                )
        elif block_type in ("reasoning_text", "summary_text"):
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


# 流式回答的短门控：首个正文分片后稍候再放行，避免工具轮的过程性文字进入答案。
_STREAM_GATE_SECONDS = 0.15


def _build_human_content(
    content: str, images: list[dict], files: list[dict] | None = None
) -> str | list[dict]:
    """把图片与远程文档拼成 Responses 兼容的原生内容块；都没有时保持纯字符串。"""
    files = files or []
    if not images and not files:
        return content
    blocks: list[dict] = [{"type": "text", "text": content}]
    for item in images:
        # 每张图前给出文件名，多图时模型才能把说明与具体图片对上。
        blocks.append({"type": "text", "text": f"[图片附件：{item.get('name') or '图片'}]"})
        encoded = base64.b64encode(item["data"]).decode("ascii")
        blocks.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{item['mime']};base64,{encoded}"},
            }
        )
    for item in files:
        # 每个远程文件前给出文件名，多文件时模型才能把说明与具体文件对上。
        blocks.append({"type": "text", "text": f"[文档附件：{item.get('name') or '文档'}]"})
        blocks.append({"type": "input_file", "file_id": item["file_id"]})
    return blocks


def _attachment_text_blocks(items: list[dict]) -> list[str]:
    """挑出需要注入本地抽取文本的附件正文块。

    已上传到 Files API 的文档由 input_file 块承载，再注入本地抽取文本会重复一份正文。

    Args:
        items: 本轮附件记录。
    """
    return [
        attachment_block(item.get("name"), item["text"])
        for item in items
        if item.get("text") and not item.get("file_id")
    ]


def _tool_output_text(output: Any) -> str:
    """从工具文本/多模态内容块中取文本，绝不让图片 base64 进入摘要。"""
    if isinstance(output, dict) and "content" in output:
        content = output["content"]
    else:
        content = getattr(output, "content", output)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") in ("text", "input_text"):
                text = block.get("text")
                if isinstance(text, str) and text:
                    parts.append(text)
        return "\n".join(parts)
    return str(content)


def _chunk_has_tool_calls(chunk: Any) -> bool:
    """判断流式分片是否已经携带工具调用信号。"""
    if not chunk:
        return False
    if (
        getattr(chunk, "tool_call_chunks", None)
        or getattr(chunk, "tool_calls", None)
        or getattr(chunk, "invalid_tool_calls", None)
    ):
        return True
    kwargs = getattr(chunk, "additional_kwargs", None)
    if isinstance(kwargs, dict) and (kwargs.get("tool_calls") or kwargs.get("function_call")):
        return True
    content = getattr(chunk, "content", None)
    if isinstance(content, list):
        return any(
            isinstance(block, dict) and block.get("type") in ("tool_use", "tool_call") for block in content
        )
    return False


def _has_tool_calls(output: Any) -> bool:
    """判断一次已完成的模型响应是不是中间的工具调用轮次。"""
    if output is None:
        return False
    if isinstance(output, dict):
        calls = output.get("tool_calls") or output.get("invalid_tool_calls")
        if calls:
            return True
        # 有些包装层把消息塞在 generation 信封里。
        for generation_group in output.get("generations") or []:
            for generation in generation_group:
                message = (
                    generation.get("message")
                    if isinstance(generation, dict)
                    else getattr(generation, "message", None)
                )
                if _has_tool_calls(message):
                    return True
        return False
    return bool(getattr(output, "tool_calls", None) or getattr(output, "invalid_tool_calls", None))


def _server_tool_step(item: dict) -> dict:
    """把服务端联网工具 item 转成时间线步骤；摘要只含确定性检索词与链接。

    Args:
        item: 流式分片里的 `web_search_call` 块，或落库后回传的同一份 item。
    """
    kind = item.get("kind") or ""
    action = item.get("action") or {}
    tool = "deepseek_read_url" if kind == "read_link" else "deepseek_web_search"
    action_type = action.get("type")
    if action_type == "search":
        queries = action.get("queries") or []
        summary = "搜索：" + "、".join(str(q) for q in queries[:3])
    elif action_type == "open_page":
        summary = "打开网页：" + str(action.get("url") or "")
    elif action_type == "find_in_page":
        summary = "页内查找：" + str(action.get("pattern") or "")
    elif action_type == "read_link":
        summary = "阅读链接：" + str(action.get("url") or "")
    else:
        summary = "联网检索"
    # 上游 completed 映射为本地工具的状态词 done；其余一律按失败收口，时间线不能一直转圈。
    status = "done" if item.get("status") == "completed" else "failed"
    return {"tool": tool, "status": status, "summary": summary[:120]}


def _publish_citations(output: Any) -> None:
    """把服务端联网工具返回的引用注解写进来源收集器。

    Args:
        output: 一次模型调用的输出消息。
    """
    collector = get_sources_collector()
    if collector is None:
        return
    sources = extract_citations(output)
    if sources:
        collector.add(sources)


def effective_thinking(thinking: bool, server_web: bool) -> bool:
    """判断这一轮是否必须处于思考模式。

    服务端约束（文档未写明，实测 400）：请求带客户端 function 工具时，
    `deepseek_web_search` / `deepseek_read_url` / `safety_check=high`
    只能与思考模式同时使用，`tool_choice=none` 也不能绕过。

    Args:
        thinking: 用户是否开启了深度思考。
        server_web: 是否由服务端执行联网工具。
    """
    return thinking or server_web or safety_check_requires_thinking()


class AgentService:
    """进程级 Agent 运行器。懒初始化，并发安全。"""

    # 每个 (人格, 是否思考, 是否服务端联网) 一张编译好的图，共享模型、工具与 store。
    _agents: dict[tuple[str, bool, bool], object] = {}
    _store: LibraryMemoryStore | None = None
    # 锁在 import 时构造即可：asyncio 原语首次使用才绑定事件循环，不加懒初始化守卫。
    _init_lock = asyncio.Lock()

    @classmethod
    async def _get_agent(
        cls,
        persona_key: str | None = None,
        thinking: bool = False,
        server_web: bool = False,
    ):
        """返回（必要时编译）人格、思考模式与联网实现对应的智能体。

        思考模式与服务端联网工具都只能在编译期决定，因此一并作为缓存键。

        Args:
            persona_key: 虚拟馆员人格 key。
            thinking: 是否启用深度思考。
            server_web: 是否由服务端执行联网工具。
        """
        key = (persona_key or DEFAULT_PERSONA).strip().lower() or DEFAULT_PERSONA
        if key not in PERSONAS:
            key = DEFAULT_PERSONA
        # 强制思考时用实际生效的思考状态做缓存键，避免与用户自选的同名人格共用错误的图。
        forced_thinking = effective_thinking(thinking, server_web)
        cache_key = (key, forced_thinking, bool(server_web))

        cached = cls._agents.get(cache_key)
        if cached is not None:
            return cached

        async with cls._init_lock:
            cached = cls._agents.get(cache_key)
            if cached is not None:
                return cached

            if cls._store is None:
                cls._store = LibraryMemoryStore()

            # 服务端联网工具与高等级审核会强制思考，只有该模式才单独建模型；其余沿用共享实例。
            model = (
                build_chat_model(thinking=forced_thinking, web_search=server_web)
                if forced_thinking
                else LLMService.get_instance().llm
            )
            system_prompt = build_persona_block(get_persona(key)) + "\n" + CHAT_SYSTEM_PROMPT + TOOL_GUIDANCE
            if server_web:
                # 本地联网工具已被摘掉，提示词要同步改口径，避免模型去调不存在的工具。
                system_prompt += SERVER_WEB_SEARCH_NOTE
            agent = create_agent(
                model=model,
                tools=ToolRegistry.get_all(exclude=LOCAL_WEB_TOOLS if server_web else ()),
                # 人格块前置：冲突时基础提示词的接地与引用规则仍然优先。
                system_prompt=system_prompt,
                checkpointer=await CheckpointService.get_saver(),
                store=cls._store,
            )
            cls._agents[cache_key] = agent
            return agent

    @classmethod
    async def initialize(cls) -> None:
        """构建默认智能体。幂等。"""
        await cls._get_agent(None)

    @classmethod
    async def run_stream(
        cls,
        messages: list[dict],
        user=None,
        session_id: str | None = None,
        keep_context: bool = False,
        persona: str | None = None,
        use_reader_profile: bool = True,
        deep_think: bool = False,
        web_search: bool = False,
        attachments: list[dict] | None = None,
    ) -> AsyncIterator[dict]:
        """执行智能体，流式产出 `{"type": ..., "data": {...}}` 事件。

        Args:
            messages: 对话历史，最后一条是当前提问。
            user: 当前登录用户，游客为 None。
            session_id: LangGraph thread_id，须按主体命名空间化（guest:<sid> / user:<id>:<sid>）。
            keep_context: 是否传入完整历史，否则只传最后一轮。
            persona: 虚拟馆员人格 key，决定编译哪张图。
            use_reader_profile: 推荐类提问是否注入读者画像。
            deep_think: 本轮是否启用思考模式。
            web_search: 本轮是否允许联网搜索。
            attachments: 本轮附件，文档带 text，图片带 data 与 mime。

        Yields:
            事件字典，类型含 metadata、token、reasoning、tool_call、tool_result、
            token_reset、reasoning_done、error 与 done。
        """
        if not messages:
            yield {"type": "done", "data": {}}
            return

        # 服务端联网模式下由模型自主检索，本地联网工具不再注册。
        server_web = web_search and server_web_tools_available()
        # 用户没开深度思考时，即使服务端约束强制思考，也不展示、不落库思考过程。
        emit_reasoning = deep_think
        agent = await cls._get_agent(persona, thinking=deep_think, server_web=server_web)

        lc_messages: list = []
        if keep_context:
            lc_messages.extend(_replay_messages(_trim_history(messages[:-1])))

        content = messages[-1]["content"]

        # 前置到当前轮次的上下文层；生命周期块每轮注入，读者画像只对推荐类提问注入。
        context_parts: list[str] = []

        # 附件放在最前面，避免长上下文把它挤到后面；图片与远程文档走原生内容块，这里只说明随附。
        attachment_list = attachments or []
        images = [item for item in attachment_list if item.get("kind") == "image" and item.get("data")]
        files = [item for item in attachment_list if item.get("file_id")]
        context_parts.extend(_attachment_text_blocks(attachment_list))
        if images:
            names = "、".join(item.get("name") or "图片" for item in images)
            context_parts.append(f"{IMAGE_ATTACHMENT_HEADER.format(names=names)}\n{IMAGE_ATTACHMENT_NOTE}")

        # 联网搜索逐轮授权，打开开关时才注入授权提示。
        if web_search:
            context_parts.append(WEB_SEARCH_GRANT)

        lifecycle_block = build_lifecycle_block(
            stage_for_user(user),
            department=getattr(user, "department", None),
            major=getattr(user, "major", None),
        )
        if lifecycle_block:
            context_parts.append(lifecycle_block)

        # 只对推荐类提问注入读者画像。
        if use_reader_profile and _is_personalization_query(content):
            user_context = await cls._build_user_context(user)
            if user_context:
                context_parts.append(user_context)

        # 问题与画像标记是字面标记，必须与提示词侧逐字一致，否则画像注入静默失效。
        if context_parts:
            content = "\n\n".join(context_parts) + f"\n\n{USER_QUESTION_MARKER}\n{content}"

        lc_messages.append(HumanMessage(content=_build_human_content(content, images, files)))

        yield {"type": "metadata", "data": {"status": "processing"}}

        # 累计可见文本长度，供 token_reset 撤回工具轮前缀。
        emitted_total = 0
        run_states: dict[str, dict] = {}
        full_reasoning = ""
        reasoning_total = 0.0
        reasoning_seen = False
        reasoning_seconds: int | None = None
        # 服务端联网工具的 item 按 id 去重；`index` 是流式聚合器的临时键，存库前剥掉。
        server_items: list[dict] = []
        server_item_ids: set[str] = set()

        def _new_run(run_id: str) -> dict:
            return run_states.setdefault(
                run_id,
                {
                    "buffer": [],
                    "is_tool": False,
                    "released": False,
                    "first_content_at": None,
                    "reasoning_started_at": None,
                    "reasoning_counted": False,
                    "emitted_chars": 0,
                },
            )

        def _finish_reasoning(run: dict) -> int | None:
            """结束当前 run 的思考计时，返回累计思考秒数。"""
            nonlocal reasoning_total, reasoning_seen
            started = run.get("reasoning_started_at")
            if started is None or run.get("reasoning_counted"):
                return None
            run["reasoning_counted"] = True
            reasoning_total += max(0.0, time.monotonic() - started)
            reasoning_seen = True
            return max(1, round(reasoning_total))

        def _mark_tool(run: dict) -> tuple[int, int]:
            """把 run 标记为工具轮，返回 (撤回字符数, 保留长度)。"""
            nonlocal emitted_total
            run["is_tool"] = True
            run["buffer"].clear()
            run["released"] = True
            removed = run.get("emitted_chars", 0)
            if removed:
                run["emitted_chars"] = 0
                emitted_total -= removed
            return removed, max(0, emitted_total)

        def _should_release(run: dict) -> bool:
            if run["released"] or run["is_tool"]:
                return False
            started = run["first_content_at"]
            return started is not None and time.monotonic() - started >= _STREAM_GATE_SECONDS

        try:
            # 0 表示不额外限制，超时与 LLM_TOTAL_TIMEOUT_SECONDS 同一份配置。
            async with asyncio.timeout(LLM_TOTAL_TIMEOUT_SECONDS or None):
                async for event in agent.astream_events(
                    {"messages": lc_messages},
                    config={"configurable": {"thread_id": session_id}},
                    version="v2",
                ):
                    kind = event.get("event", "")

                    if kind == "on_tool_start":
                        yield {
                            "type": "tool_call",
                            "data": {
                                "tool": event.get("name", ""),
                                "args": event.get("data", {}).get("input", {}),
                                "status": "running",
                            },
                        }

                    elif kind == "on_tool_end":
                        output = event.get("data", {}).get("output", "")
                        result_str = _tool_output_text(output)
                        yield {
                            "type": "tool_result",
                            "data": {
                                "tool": event.get("name", ""),
                                "content": result_str,
                            },
                        }

                    elif kind == "on_tool_error":
                        error_msg = str(event.get("data", {}).get("error", "Unknown tool error"))
                        yield {
                            "type": "tool_result",
                            "data": {
                                "tool": event.get("name", ""),
                                "content": f"Error: {error_msg}",
                            },
                        }

                    elif kind == "on_chat_model_start":
                        _new_run(event.get("run_id", ""))

                    elif kind == "on_chat_model_stream":
                        run_id = event.get("run_id", "")
                        run = _new_run(run_id)
                        chunk = event.get("data", {}).get("chunk")

                        # 先处理工具信号：同一分片里的正文绝不能先于工具判定下发。
                        if _chunk_has_tool_calls(chunk) and not run["is_tool"]:
                            removed, keep_chars = _mark_tool(run)
                            if removed:
                                yield {"type": "token_reset", "data": {"keep_chars": keep_chars}}
                            seconds = _finish_reasoning(run)
                            if seconds is not None:
                                reasoning_seconds = seconds
                                yield {"type": "reasoning_done", "data": {"seconds": seconds}}

                        # 思考内容立即下发，不进正文缓冲区。
                        # 服务端约束可能强制开启思考；用户没开就不展示、不落库思考过程。
                        reasoning = _extract_reasoning(chunk) if emit_reasoning else ""
                        if reasoning:
                            if run["reasoning_started_at"] is None or run["reasoning_counted"]:
                                run["reasoning_started_at"] = time.monotonic()
                                run["reasoning_counted"] = False
                            full_reasoning += reasoning
                            yield {"type": "reasoning", "data": {"text": reasoning}}

                        # 服务端联网工具由上游执行，只有 final 的 item 块，没有 tool_result 可等。
                        chunk_content = getattr(chunk, "content", None)
                        if isinstance(chunk_content, list):
                            for block in chunk_content:
                                if isinstance(block, dict) and block.get("type") == "web_search_call":
                                    yield {"type": "tool_call", "data": _server_tool_step(block)}

                        token = _extract_text(chunk)
                        if token and not run["is_tool"]:
                            now = time.monotonic()
                            if run["first_content_at"] is None:
                                run["first_content_at"] = now
                            if not run["reasoning_counted"]:
                                seconds = _finish_reasoning(run)
                                if seconds is not None:
                                    reasoning_seconds = seconds
                                    yield {"type": "reasoning_done", "data": {"seconds": seconds}}

                            if run["released"]:
                                run["emitted_chars"] += len(token)
                                emitted_total += len(token)
                                yield {"type": "token", "data": {"text": token}}
                            else:
                                run["buffer"].append(token)
                                if _should_release(run):
                                    run["released"] = True
                                    for piece in run["buffer"]:
                                        run["emitted_chars"] += len(piece)
                                        emitted_total += len(piece)
                                        yield {"type": "token", "data": {"text": piece}}
                                    run["buffer"].clear()

                    elif kind == "on_chat_model_end":
                        run_id = event.get("run_id", "")
                        run = _new_run(run_id)
                        output = event.get("data", {}).get("output")

                        # 服务端联网工具的结果以 url_citation 注解随回答返回，直接转成来源。
                        if server_web:
                            _publish_citations(output)

                        # 工具轮也要收集：item 在拒答与工具判定之前，否则首个检索轮次会漏。
                        for block in content_blocks(output):
                            if block.get("type") != "web_search_call":
                                continue
                            item_id = block.get("id")
                            if not item_id or item_id in server_item_ids:
                                continue
                            server_item_ids.add(item_id)
                            server_items.append({k: v for k, v in block.items() if k != "index"})

                        if extract_refusal(output) is not None:
                            # 拒答：已下发的正文必须撤回，换成固定文案；reasoning 保留。
                            if emitted_total:
                                emitted_total = 0
                                yield {"type": "token_reset", "data": {"keep_chars": 0}}
                            run["buffer"].clear()
                            run["released"] = True
                            run["emitted_chars"] = len(REFUSAL_ANSWER)
                            emitted_total = len(REFUSAL_ANSWER)
                            yield {"type": "token", "data": {"text": REFUSAL_ANSWER}}
                            seconds = _finish_reasoning(run)
                            if seconds is not None:
                                reasoning_seconds = seconds
                                yield {"type": "reasoning_done", "data": {"seconds": seconds}}
                            run_states.pop(run_id, None)
                            continue

                        if _has_tool_calls(output) or run["is_tool"]:
                            if not run["is_tool"]:
                                removed, keep_chars = _mark_tool(run)
                                if removed:
                                    yield {"type": "token_reset", "data": {"keep_chars": keep_chars}}
                            seconds = _finish_reasoning(run)
                            if seconds is not None:
                                reasoning_seconds = seconds
                                yield {"type": "reasoning_done", "data": {"seconds": seconds}}
                            run_states.pop(run_id, None)
                            continue

                        seconds = _finish_reasoning(run)
                        if seconds is not None:
                            reasoning_seconds = seconds
                            yield {"type": "reasoning_done", "data": {"seconds": seconds}}

                        if not run["released"]:
                            # 有些 provider 在 end 才给完整文本，或短回答没有任何流分片。
                            if not run["buffer"]:
                                fallback = _extract_text(output)
                                if fallback:
                                    run["buffer"].append(fallback)
                                    run["first_content_at"] = run["first_content_at"] or time.monotonic()
                            run["released"] = True
                            for piece in run["buffer"]:
                                run["emitted_chars"] += len(piece)
                                emitted_total += len(piece)
                                yield {"type": "token", "data": {"text": piece}}
                            run["buffer"].clear()
                        run_states.pop(run_id, None)

        except Exception:
            # 原始异常只进日志，避免向无需认证的客户端泄露上游主机名与内部细节。
            logger.exception("Agent stream failed for session %s", session_id)
            yield {"type": "error", "data": {"detail": "生成回答时出错，请稍后重试"}}
        else:
            # 思考内容与服务端累计秒数随 done 帧返回，供调用方落库。
            if reasoning_seen:
                reasoning_seconds = max(1, round(reasoning_total))
            yield {
                "type": "done",
                "data": {
                    "reasoning": full_reasoning,
                    "reasoning_seconds": reasoning_seconds,
                    "server_tool_items": server_items,
                },
            }

    @classmethod
    async def _build_user_context(cls, user) -> str:
        """只为个性化提问构建精简的读者画像。"""
        if user is None:
            return ""

        parts: list[str] = [READER_LINE_IDENTITY.format(name=user.full_name, role=user.role)]
        if user.department:
            parts.append(READER_LINE_DEPARTMENT.format(value=user.department))
        if user.major:
            parts.append(READER_LINE_MAJOR.format(value=user.major))

        interests = (user.preferences or {}).get("interests", [])
        if interests:
            parts.append(READER_LINE_INTERESTS.format(value=", ".join(interests)))

        if user.id:
            memory_text = await get_user_profile_text(user.id)
            if memory_text:
                parts.append(f"\n{READER_HISTORY_HEADER}")
                parts.append(memory_text)

        parts.append(f"\n{READER_PROFILE_FOOTER}")
        return f"{READER_PROFILE_HEADER}\n" + "\n".join(parts)

    @classmethod
    async def clear_session_state(cls, session_id: str) -> None:
        """删除某会话持久化的对话状态。"""
        try:
            await CheckpointService.delete_thread(session_id)
        except Exception:
            logger.warning("Failed to clear checkpoint for thread %s", session_id)

    @classmethod
    async def shutdown(cls) -> None:
        """释放智能体与 checkpointer（应用关闭时调用）。"""
        cls._agents.clear()
        cls._store = None
        await CheckpointService.reset()
