import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.services.llm_service import LLMService
from app.services.rag_service import RAGService
from app.tools.registry import ToolRegistry

async def classify_intent_node(state: dict) -> dict:
    messages = state.get("messages", [])
    if not messages:
        return {"intent": "chat", "next_action": "generate"}

    last_msg = messages[-1]
    content = last_msg.content if hasattr(last_msg, "content") else str(last_msg)

    llm = LLMService.get_instance()
    prompt = [
        {
            "role": "system",
            "content": (
                "你是一个意图分类器。分析用户输入，返回 JSON 格式：\n"
                '{"intent": "chat|rag|tool", "query": "改写后的搜索查询"}\n'
                "- chat: 普通对话、闲聊\n"
                "- rag: 需要从知识库检索信息（规章制度、FAQ、图书馆政策等）\n"
                "- tool: 需要查询具体数据（图书搜索、位置查询、图书推荐、规章查询）\n"
                "只返回JSON，不要其他内容。"
            ),
        },
        {"role": "user", "content": content},
    ]

    full_response = ""
    async for token in llm.stream_chat(prompt):
        full_response += token

    intent = "chat"
    try:
        result = json.loads(full_response.strip().removeprefix("```json").removesuffix("```").strip())
        intent = result.get("intent", "chat")
    except (json.JSONDecodeError, AttributeError):
        if any(
            kw in content for kw in ["找", "搜索", "位置", "哪里", "推荐", "规章", "规定", "规则", "借阅"]
        ):
            intent = "rag"

    if intent == "tool":
        return {"intent": intent, "next_action": "call_tools"}
    elif intent == "rag":
        return {"intent": intent, "next_action": "retrieve"}
    else:
        return {"intent": "chat", "next_action": "generate"}


async def retrieve_node(state: dict) -> dict:
    messages = state.get("messages", [])
    last_msg = messages[-1]
    query = last_msg.content if hasattr(last_msg, "content") else str(last_msg)

    result = RAGService.retrieve(query)
    return {"retrieved_docs": result.get("context", ""), "next_action": "generate"}


async def call_tools_node(state: dict) -> dict:
    messages = state.get("messages", [])
    last_msg = messages[-1]
    content = last_msg.content if hasattr(last_msg, "content") else str(last_msg)

    llm = LLMService.get_instance()
    tool_descriptions = []
    for t in ToolRegistry.get_all():
        tool_descriptions.append(f"- {t.name}: {t.description}")

    tool_prompt = [
        {
            "role": "system",
            "content": (
                "你是一个工具选择器。根据用户输入选择合适的工具，返回JSON：\n"
                '{"tool": "工具名", "args": {"参数名": "参数值"}}\n'
                "可用工具：\n" + "\n".join(tool_descriptions) + "\n"
                "只返回JSON，不要其他内容。"
            ),
        },
        {"role": "user", "content": content},
    ]

    full_response = ""
    async for token in llm.stream_chat(tool_prompt):
        full_response += token

    tool_name = ""
    args = {}
    try:
        cleaned = full_response.strip().removeprefix("```json").removesuffix("```").strip()
        result = json.loads(cleaned)
        tool_name = result.get("tool", "")
        args = result.get("args", {})
    except (json.JSONDecodeError, AttributeError):
        # fallback: simple keyword matching
        if "推荐" in content:
            tool_name = "recommend_books"
            args = {"preference": content}
        elif "位置" in content or "哪里" in content:
            tool_name = "get_book_location"
            args = {"title": content}
        elif "规章" in content or "规定" in content:
            tool_name = "query_regulations"
            args = {"query": content}
        else:
            tool_name = "search_books"
            args = {"query": content}

    tool = ToolRegistry.get_by_name(tool_name)
    if tool:
        try:
            result_text = tool.invoke(args)
            return {"tool_results": f"[工具: {tool_name}]\n{result_text}", "next_action": "generate"}
        except Exception as e:
            return {"tool_results": f"工具调用失败: {e!s}", "next_action": "generate"}

    return {"tool_results": "", "next_action": "generate"}


async def generate_node(state: dict) -> dict:
    llm = LLMService.get_instance()

    system_parts = [
        "你是一个智能图书馆管理员，帮助读者查找图书、了解规章制度、获取推荐。请用中文回答，保持专业和友善。"
    ]
    if state.get("retrieved_docs"):
        system_parts.append(f"参考资料：\n{state['retrieved_docs']}")
    if state.get("tool_results"):
        system_parts.append(f"工具查询结果：\n{state['tool_results']}")

    messages = state.get("messages", [])
    lc_messages = [SystemMessage(content="\n\n".join(system_parts))]
    for m in messages:
        if isinstance(m, HumanMessage | AIMessage):
            lc_messages.append(m)

    full_response = ""
    async for token in llm.stream_chat(
        [
            {
                "role": m.type
                if hasattr(m, "type")
                else "system"
                if isinstance(m, SystemMessage)
                else "user",
                "content": m.content,
            }
            for m in lc_messages
        ]
    ):
        full_response += token

    return {"messages": [*messages, AIMessage(content=full_response)], "next_action": "end"}
