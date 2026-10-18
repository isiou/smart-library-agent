"""Agent 执行入口。

构建并运行 LangGraph ReAct 智能体（`langchain.agents.create_agent`）：对话模型 +
工具 + SQLite checkpointer + SQLAlchemy 长期记忆 store。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage

from app.prompts import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE
from app.prompts.persona import DEFAULT_PERSONA, PERSONAS, build_persona_block, get_persona
from app.services.checkpoint_service import CheckpointService
from app.services.lifecycle_service import build_lifecycle_block, stage_for_user
from app.services.llm_factory import LLMService, build_chat_model
from app.services.memory_store import LibraryMemoryStore, get_user_profile_text
from app.tools.registry import ToolRegistry


logger = logging.getLogger(__name__)

# 需要携带读者画像的提问。普通检索类问题（查书、FAQ、规章）不注入，以保持提示精简、
# 工具参数抽取稳定。
_PERSONALIZATION_KEYWORDS = (
    "推荐",
    "想看",
    "随便",
    "介绍几本",
    "有什么书",
    "帮我找",
    "适合我",
    "借什么",
    "推荐一下",
    "推荐几本",
    "最近看什么",
    "有什么推荐",
    "读什么",
    "找本书",
    "推荐本",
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
    """只从流式分片里取出**回答**文本。

    DeepSeek 的思考内容放在 `additional_kwargs["reasoning_content"]`，绝不能进入
    用户可见的回答；`output_version` 不同时 `content` 也可能是内容块列表，所以只挑
    文本块，类型标为思考的一律忽略。
    """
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
    """从流式分片里取出**思考内容**（与回答分开）。

    DeepSeek 的思考走 `additional_kwargs["reasoning_content"]`；开了 `output_version`
    的客户端则可能把它放进 `content` 的 `reasoning` / `thinking` 内容块。两条都认，
    否则换个 provider 或版本就静默不显示思考过程。
    """
    kwargs = getattr(chunk, "additional_kwargs", None)
    if isinstance(kwargs, dict):
        reasoning = kwargs.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            return reasoning

    content = getattr(chunk, "content", None)
    if isinstance(content, list):
        parts = [
            block.get("text") or ""
            for block in content
            if isinstance(block, dict) and block.get("type") in ("reasoning", "thinking")
        ]
        return "".join(parts)
    return ""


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


class AgentService:
    """进程级 Agent 运行器。懒初始化，并发安全。"""

    _agent = None
    # 每个人格一张编译好的图，共享模型/工具/checkpointer/store。
    # 人格决定**身份与语气**，属于系统提示词，不必每轮重新向模型解释；编译三张小图
    # 远比每个请求重建一张便宜。
    # 缓存键是 `(人格, 是否深度思考)` —— 思考模式只能在编译期决定，见 `_get_agent`。
    _agents: dict[tuple[str, bool], object] = {}
    _store: LibraryMemoryStore | None = None
    # 可以在 import 时构造：Python 3.10 起 asyncio 原语在**首次使用**时才绑定事件
    # 循环，不在构造时绑定。
    _init_lock = asyncio.Lock()

    @classmethod
    async def _get_agent(cls, persona_key: str | None = None, thinking: bool = False):
        """返回（必要时编译）``persona_key`` + 思考模式对应的智能体。

        思考模式**必须在编译期决定**：`thinking` 是通过 `extra_body` 传给
        `ChatDeepSeek` 的构造参数，运行期改不了。所以「深度思考」开关会命中另一张
        编译好的图，缓存键必须带上它。
        """
        key = (persona_key or DEFAULT_PERSONA).strip().lower() or DEFAULT_PERSONA
        if key not in PERSONAS:
            key = DEFAULT_PERSONA
        cache_key = (key, bool(thinking))

        cached = cls._agents.get(cache_key)
        if cached is not None:
            return cached

        async with cls._init_lock:
            cached = cls._agents.get(cache_key)
            if cached is not None:
                return cached

            if cls._store is None:
                cls._store = LibraryMemoryStore()

            model = build_chat_model(thinking=True) if thinking else LLMService.get_instance().llm
            agent = create_agent(
                model=model,
                tools=ToolRegistry.get_all(),
                # 人格块前置：冲突时基础提示词的接地与引用规则仍然优先。
                system_prompt=build_persona_block(get_persona(key))
                + "\n"
                + CHAT_SYSTEM_PROMPT
                + TOOL_GUIDANCE,
                checkpointer=await CheckpointService.get_saver(),
                store=cls._store,
            )
            cls._agents[cache_key] = agent
            if cls._agent is None:
                cls._agent = agent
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
        attachment: dict | None = None,
    ) -> AsyncIterator[dict]:
        """执行智能体并流式产出规范化事件。

        Args:
            messages: 对话历史，形如 ``[{"role": ..., "content": ...}]``。
            user: 用户 ORM 对象（可选，用于个性化）。
            session_id: LangGraph 的 ``thread_id``，由调用方（`routers/chat.py`
                的 ``_checkpoint_thread_id``）按主体命名空间化后传入：
                ``guest:<sid>``（游客）或 ``user:<user_id>:<sid>``（登录用户）。
                它不是前端提交的会话 UUID —— 直接拿裸会话 id 当 thread_id
                会让游客用同一个 id 读到别人的对话状态。
            keep_context: 为 True 时传入完整历史，否则只传最后一轮。
            persona: 虚拟馆员人格 key（Tier 1.4）。
            use_reader_profile: 推荐类提问是否注入已登录读者画像；与对话历史无关。
            deep_think: 本轮启用 provider 的思考模式（命中另一张编译好的图）。
            web_search: 本轮允许联网搜索，注入一段授权提示。
            attachment: ``{"name": ..., "text": ...}``，本轮随问题一起注入的附件正文。

        产出 ``{"type": ..., "data": {...}}`` 字典，事件类型有 ``metadata``、
        ``token``、``tool_call``、``tool_result``、``error``、``done``。
        """
        if not messages:
            yield {"type": "done", "data": {}}
            return

        agent = await cls._get_agent(persona, thinking=deep_think)

        lc_messages: list = []
        if keep_context:
            for m in messages[:-1]:
                if m["role"] == "user":
                    lc_messages.append(HumanMessage(content=m["content"]))
                elif m["role"] == "assistant":
                    lc_messages.append(AIMessage(content=m["content"]))

        content = messages[-1]["content"]

        # 前置到当前轮次的上下文层。
        #
        # 生命周期块**每一轮**都注入（读者画像只对推荐类提问注入）：大一新生的服务
        # 重点与毕业班确实不同，普通提问同样适用。
        context_parts: list[str] = []

        # 附件正文放在最前面：它是用户这一轮真正想让你读的材料，
        # 排在生命周期块与画像之前，避免长上下文把它挤到后面。
        if attachment and attachment.get("text"):
            context_parts.append(
                f"[用户上传的文件：{attachment.get('name') or '附件'}]\n{attachment['text']}"
            )

        # 联网搜索是**逐轮授权**：默认提示词不允许模型主动联网，
        # 打开开关时才注入这段授权，并明确要求标注来源。
        if web_search:
            context_parts.append(
                "[本轮允许联网搜索]\n"
                "用户已为本轮开启联网搜索。馆藏目录、规章与特藏之外的信息"
                "（如活动详情、外部资料、最新动态）可以使用联网搜索与网页抓取工具补充，"
                "并在回答里标明信息来源。"
            )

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

        # `[用户当前问题]` 与 `_build_user_context` 产出的 `[读者画像 — 用于个性化推荐]`
        # 都是**字面标记**，`app/prompts/chat_prompt.py` 会逐字匹配它们 —— 两处必须
        # 同步修改，否则模型看不到画像、静默退回普通推荐。
        if context_parts:
            content = "\n\n".join(context_parts) + f"\n\n[用户当前问题]\n{content}"

        lc_messages.append(HumanMessage(content=content))

        yield {"type": "metadata", "data": {"status": "processing"}}

        full_response = ""
        # 思考内容与它的耗时。**跨轮次累计**：开工具时一次回答会有多次模型调用，
        # 每次都有各自的思考，用户看到的是「这一次回答的思考过程」。
        full_reasoning = ""
        reasoning_started_at: float | None = None
        reasoning_seconds: int | None = None
        # 每次模型调用先缓冲，等它的 end 事件说明有没有请求工具。工具调用轮次里可能
        # 夹带过程性文字，绝不能与最终答案拼接。
        model_text_buffers: dict[str, list[str]] = {}
        try:
            async with asyncio.timeout(120):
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
                        result_str = str(output.content) if hasattr(output, "content") else str(output)
                        yield {
                            "type": "tool_result",
                            "data": {"tool": event.get("name", ""), "content": result_str},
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
                        model_text_buffers[event.get("run_id", "")] = []

                    elif kind == "on_chat_model_stream":
                        chunk = event.get("data", {}).get("chunk")
                        # 思考内容**立即**下发，不进缓冲区：它本来就是要实时看到的
                        # （「思考中…」），而且中间轮次的思考同样属于这一次回答的
                        # 思考过程 —— 与回答文本的「只保留最终轮次」规则不同。
                        reasoning = _extract_reasoning(chunk)
                        if reasoning:
                            if reasoning_started_at is None:
                                reasoning_started_at = time.monotonic()
                            full_reasoning += reasoning
                            yield {"type": "reasoning", "data": {"text": reasoning}}

                        token = _extract_text(chunk)
                        if token:
                            run_id = event.get("run_id", "")
                            model_text_buffers.setdefault(run_id, []).append(token)

                    elif kind == "on_chat_model_end":
                        run_id = event.get("run_id", "")
                        buffered_tokens = model_text_buffers.pop(run_id, [])
                        if not _has_tool_calls(event.get("data", {}).get("output")):
                            # 第一个回答 token 出现的时刻就是「思考结束」的时刻 ——
                            # 这正是用户感知到的思考时长（DeepSeek 的「用时 N 秒」同义）。
                            if reasoning_started_at is not None and reasoning_seconds is None:
                                reasoning_seconds = max(1, round(time.monotonic() - reasoning_started_at))
                            for token in buffered_tokens:
                                full_response += token
                                yield {"type": "token", "data": {"text": token}}

        except Exception as e:  # 把 provider/网络故障暴露给客户端
            logger.exception("Agent stream failed for session %s", session_id)
            yield {"type": "error", "data": {"detail": str(e) or repr(e)}}
        else:
            # `reasoning` 与 `reasoning_seconds` 随终止帧回去，供调用方落库；
            # 前端不用它算时长（自己按帧计时更准），落库后刷新才显示得出耗时。
            yield {
                "type": "done",
                "data": {"reasoning": full_reasoning, "reasoning_seconds": reasoning_seconds},
            }

    @classmethod
    async def _build_user_context(cls, user) -> str:
        """只为个性化提问构建精简的读者画像。

        返回的段落以 `[读者画像 — 用于个性化推荐]` 开头，这是**字面标记**，
        `app/prompts/chat_prompt.py` 按原样匹配它和 `[用户当前问题]` —— 两处必须同步改。
        """
        if user is None:
            return ""

        parts: list[str] = [f"当前读者: {user.full_name}（{user.role}）"]
        if user.department:
            parts.append(f"院系: {user.department}")
        if user.major:
            parts.append(f"专业: {user.major}")

        interests = (user.preferences or {}).get("interests", [])
        if interests:
            parts.append(f"兴趣: {', '.join(interests)}")

        if user.id:
            memory_text = await get_user_profile_text(user.id)
            if memory_text:
                parts.append("\n[阅读历史与偏好]")
                parts.append(memory_text)

        parts.append(
            "\n请根据以上读者画像，进行个性化图书推荐。"
            "推荐时说明推荐理由（与读者专业/偏好/借阅历史的关联），而非简单罗列。"
        )
        return "[读者画像 — 用于个性化推荐]\n" + "\n".join(parts)

    @classmethod
    async def get_state(cls, session_id: str) -> dict | None:
        """返回某会话当前的 LangGraph 状态。"""
        await cls.initialize()
        state = await cls._agent.aget_state({"configurable": {"thread_id": session_id}})
        return state.values if state else None

    @classmethod
    async def clear_session_state(cls, session_id: str) -> None:
        """删除某会话持久化的对话状态。"""
        await cls.initialize()
        try:
            await CheckpointService.delete_thread(session_id)
        except Exception:
            logger.warning("Failed to clear checkpoint for thread %s", session_id)

    @classmethod
    async def shutdown(cls) -> None:
        """释放智能体与 checkpointer（应用关闭时调用）。"""
        cls._agent = None
        cls._store = None
        await CheckpointService.reset()
