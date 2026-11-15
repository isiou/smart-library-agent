# DeepSeek API 迁移 Phase 4 实现计划：服务端联网工具时间线与 signature 回传

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 服务端联网工具（deepseek_web_search/deepseek_read_url）的搜索过程进入过程时间线，`web_search_call` item（含 signature）落库并在多轮历史中原样回传。

**Architecture:** 探针证实 LangChain 原生双向映射 `web_search_call`：流式 `.done` 事件聚合为 AIMessage content 块（含完整 signature），回放时含该块的 AIMessage 自动转成正确的 input item 顺序。因此**零补丁**：agent_service 从分片/输出中识别块 → 时间线事件与落库；回放把存库 item 拼回 AIMessage content。chat_messages 新 JSON 列 `server_tool_items`；前端 toolMeta 与 store 适配终态 tool_call。

**Tech Stack:** FastAPI、LangChain create_agent、SQLAlchemy 迁移、Vue 3、pytest（离线 fake agent）。

**Spec:** `docs/specs/2026-11-15-deepseek-api-migration-design.md`（§6，附录 C 承接）

## Global Constraints

- Python 一律 `backend/.venv/Scripts/python.exe`；聚焦 `-n 0`。
- **零补丁**：不改 reasoning.py、不改 chat_model.py 载荷逻辑（原生映射已证实，探针见规格 §6 更新）。
- signature 只存库与回传上游，绝不下发前端、不进 SSE、不进日志。
- 时间线只显示确定性摘要（搜索词/URL/pattern），绝不渲染工具原始返回。
- 回放 item 总数上限 20，超出丢弃最旧；`index` 键存库前剥掉。
- 加列走 `_run_migrations`（get_column_names 形态）；计数经 check_docs --fix。
- 注释中文、单反引号；前端处理器单语句；测试离线。
- 提交风格 `feat-261115-…`；Task 4 跑全量守卫。
- 承接附录 C.1/C.2 文档修正（DEPLOY:748 与规格 §10 的 120 秒措辞、backend/README:786 前置条件、AGENTS 路由计数描述、§5.6 双轨限定、**init** docstring、Files 计费句）。

---

### Task 1: 捕获、落库与迁移

**Files:**

- Modify: `backend/app/database/models.py`（ChatMessage.server_tool_items）
- Modify: `backend/app/database/session.py`（迁移）
- Modify: `backend/app/services/agent_service.py`（捕获 + done 携带）
- Modify: `backend/app/routers/chat.py`（done 读取 + 落库）
- Test: `backend/tests/test_server_web_tools.py`（新建）

**Interfaces:**

- Consumes: `app/services/deepseek/blocks.content_blocks`；既有 done 事件与 _settle_turn 落库路径。
- Produces: done 事件 `data["server_tool_items"]: list[dict]`（剥 index、按 id 去重）；`ChatMessage.server_tool_items` JSON 列。Task 2/3 依赖。

- [ ] **Step 1: 写失败测试**

新建 `backend/tests/test_server_web_tools.py`（沿用 test_chat_streaming.py 的 fake agent 形态，先读它）：

```python
"""服务端联网工具：捕获、落库、时间线与多轮回传。"""

import pytest


def _search_item(item_id="srvtoolu_s_1", kind="search", status="completed"):
    return {
        "type": "web_search_call",
        "id": item_id,
        "status": status,
        "kind": kind,
        "action": {"type": "search", "queries": ["厦门大学 图书馆"]},
        "index": 0,
    }


class TestCapture:
    @pytest.mark.asyncio
    async def test_done_carries_items_without_index(self, monkeypatch):
        # 用 fake agent 在 on_chat_model_end 输出含 web_search_call 块的 AIMessage，
        # 断言 done 事件 data["server_tool_items"] 含该 item 且无 "index" 键。
        ...

    @pytest.mark.asyncio
    async def test_duplicate_ids_captured_once(self, monkeypatch):
        # 两个 model run 输出同 id item：done 只含一条。
        ...
```

实现者须把骨架补成可运行用例：读 `tests/test_chat_streaming.py` 的 `_install_fake_agent`/事件脚本形态，构造 `on_chat_model_end` 事件携带 `AIMessage(content=[_search_item(), {"type":"text","text":"回答","index":1}])`，驱动 `AgentService.run_stream` 收集 done。

另加迁移契约用例（仿 test_attachments.py 源码断言形态）：

```python
def test_migration_covers_server_tool_items():
    import pathlib

    from app.database import session as session_module

    source = pathlib.Path(session_module.__file__).read_text(encoding="utf-8")
    assert "chat_messages ADD COLUMN server_tool_items" in source
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py -n 0`
Expected: FAIL。

- [ ] **Step 3: 模型与迁移**

`models.py` ChatMessage 在 `cards` 列后追加：

```python
    # 服务端联网工具的原始 item（含 signature）：多轮原样回传上游，绝不下发前端。
    server_tool_items = Column(JSON)
```

`session.py` `_run_migrations` chat_messages 段追加：

```python
    if "server_tool_items" not in messages_cols:
        await conn.execute(text("ALTER TABLE chat_messages ADD COLUMN server_tool_items JSON"))
```

- [ ] **Step 4: 捕获与落库**

`agent_service.py` run_stream：

1. 回合级变量（与 full_reasoning 等同处初始化）：

```python
        server_items: list[dict] = []
        server_item_ids: set[str] = set()
```

2. `on_chat_model_end` 分支（拒答/工具判定之前）追加：

```python
                        for block in content_blocks(output):
                            if block.get("type") != "web_search_call":
                                continue
                            item_id = block.get("id")
                            if not item_id or item_id in server_item_ids:
                                continue
                            server_item_ids.add(item_id)
                            server_items.append({k: v for k, v in block.items() if k != "index"})
```

（`content_blocks` 从 `app.services.deepseek` 导入，先核对现有导入。）

3. run_stream 末尾的 done 事件 data 追加 `"server_tool_items": server_items`（定位现有 yield done 处）。

`routers/chat.py`：

1. generate() 内与 reasoning_seconds 同处初始化 `server_tool_items: list[dict] = []`；done 分支读取 `server_tool_items = data.get("server_tool_items") or []`。
2. `_settle_turn` 的助手 ChatMessage 构造追加 `server_tool_items=server_tool_items or None`（核对闭包捕获方式与 reasoning_seconds 一致）。
3. **不改 MessageResponse**：item 不出 API。

- [ ] **Step 5: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py tests/test_chat_streaming.py -n 0`
Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/app/database/models.py backend/app/database/session.py backend/app/services/agent_service.py backend/app/routers/chat.py backend/tests/test_server_web_tools.py
git commit -m "feat-261115-服务端联网工具 item 捕获与落库"
```

---

### Task 2: 时间线事件与前端适配

**Files:**

- Modify: `backend/app/services/agent_service.py`（摘要助手 + 流式 tool_call）
- Modify: `backend/app/routers/chat.py`（tool_call 终态支持）
- Modify: `frontend/src/stores/chat.js`（onToolCall 尊重终态）
- Modify: `frontend/src/utils/toolMeta.js`（`SERVER_TOOL_META` 两个条目）
- Test: `backend/tests/test_server_web_tools.py`（追加）

**Interfaces:**

- Consumes: Task 1 的块识别；既有 tool_call/process_steps 机制。
- Produces: `_server_tool_step(item) -> {"tool","status","summary"}`；tool_call 事件可带终态 status/summary；`SERVER_TOOL_META` 含 deepseek_web_search/deepseek_read_url。

- [ ] **Step 1: 写失败测试**

`tests/test_server_web_tools.py` 追加：

```python
class TestTimeline:
    def test_summary_search(self):
        from app.services.agent_service import _server_tool_step

        step = _server_tool_step(_search_item())
        assert step == {
            "tool": "deepseek_web_search",
            "status": "done",
            "summary": "搜索：厦门大学 图书馆",
        }

    def test_summary_read_link(self):
        from app.services.agent_service import _server_tool_step

        item = {
            "type": "web_search_call",
            "id": "srvtoolu_rl_1",
            "status": "completed",
            "kind": "read_link",
            "action": {"type": "read_link", "url": "https://example.com/a"},
        }
        step = _server_tool_step(item)
        assert step["tool"] == "deepseek_read_url"
        assert step["summary"] == "阅读链接：https://example.com/a"

    def test_summary_open_page_and_find(self):
        from app.services.agent_service import _server_tool_step

        opened = _server_tool_step(
            {"kind": "deep_search", "status": "completed", "action": {"type": "open_page", "url": "https://x"}}
        )
        assert opened["summary"] == "打开网页：https://x"
        found = _server_tool_step(
            {"kind": "deep_search", "status": "completed", "action": {"type": "find_in_page", "url": "https://x", "pattern": "330"}}
        )
        assert found["summary"] == "页内查找：330"

    def test_failed_status(self):
        from app.services.agent_service import _server_tool_step

        assert _server_tool_step(_search_item(status="failed"))["status"] == "failed"

    @pytest.mark.asyncio
    async def test_stream_emits_terminal_tool_call(self, monkeypatch):
        # fake agent 的 on_chat_model_stream 分片 content 含 web_search_call 块：
        # 断言收到 tool_call 事件，status=done、summary 非空、tool 名正确。
        ...
```

路由级：fake agent 发终态 tool_call 后，断言落库消息的 process_steps 含 `{"type":"tool","call":{"tool":"deepseek_web_search","status":"done","summary":...}}`（沿用 test_chat_streaming 的 client 形态）。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py -n 0`
Expected: FAIL。

- [ ] **Step 3: 后端实现**

`agent_service.py` 模块级助手：

```python
def _server_tool_step(item: dict) -> dict:
    """把服务端联网工具 item 转成时间线步骤；摘要只含确定性检索词与链接。"""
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
    status = "done" if item.get("status") == "completed" else "failed"
    return {"tool": tool, "status": status, "summary": summary[:120]}
```

`on_chat_model_stream` 分支（思考提取之后、正文缓冲之前）追加：

```python
                        chunk_content = getattr(chunk, "content", None)
                        if isinstance(chunk_content, list):
                            for block in chunk_content:
                                if isinstance(block, dict) and block.get("type") == "web_search_call":
                                    yield {"type": "tool_call", "data": _server_tool_step(block)}
```

注意：web_search_call 块不带 tool_call_chunks，不会触发工具轮撤回（`_chunk_has_tool_calls` 只查 tool_call_chunks/tool_calls/invalid_tool_calls 与 tool_use/tool_call 块类型）——实现后跑 test_chat_streaming 确认无回归。

`routers/chat.py` tool_call 分支改为尊重终态：

```python
                elif etype == "tool_call":
                    status = data.get("status") or "running"
                    summary = data.get("summary") or ""
                    process_steps.append(
                        {"type": "tool", "call": {"tool": data.get("tool", ""), "status": status, "summary": summary}}
                    )
                    if status != "running":
                        tool_steps.append({"tool": data.get("tool", ""), "status": status, "summary": summary})
                    yield sse_event("tool_call", data)
```

- [ ] **Step 4: 前端适配**

`stores/chat.js` onToolCall：

```js
const entry = {
  tool: data.tool,
  args: data.args,
  status: data.status || 'running',
  summary: data.summary || '',
  callIndex: st.callIndex,
}
```

`utils/toolMeta.js` 新增独立表 `SERVER_TOOL_META`（图标名先核对 AppIcon 映射存在；放进 `TOOL_META` 会破坏“键与注册表一致”的守卫）：

```js
// 上游执行的联网工具（DEEPSEEK_WEB_SEARCH_MODE=server）：不在注册表里，单独一张表。
const SERVER_TOOL_META = new Map([
  ['deepseek_web_search', { icon: 'external-link', label: '联网搜索', progress: '正在搜索网络信息' }],
  ['deepseek_read_url', { icon: 'file-text', label: '阅读链接', progress: '正在阅读网页内容' }],
])
```

- [ ] **Step 5: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py tests/test_chat_streaming.py -n 0`
Run: `cd frontend && npm run verify && npm run build`
Expected: 全过。

- [ ] **Step 6: 提交**

```bash
git add backend/app/services/agent_service.py backend/app/routers/chat.py backend/tests/test_server_web_tools.py frontend/src/stores/chat.js frontend/src/utils/toolMeta.js
git commit -m "feat-261115-服务端搜索过程进入时间线"
```

---

### Task 3: 多轮 signature 回传

**Files:**

- Modify: `backend/app/routers/chat.py`（chat_history 携带 items）
- Modify: `backend/app/services/agent_service.py`（回放构造 + 20 条上限）
- Test: `backend/tests/test_server_web_tools.py`（追加）

**Interfaces:**

- Consumes: Task 1 落库的 server_tool_items；LangChain 原生块→input 映射（探针证实）。
- Produces: `_replay_messages(messages) -> list`（纯函数，含 items 的助手消息转 content 块列表，总数上限 20）。

- [ ] **Step 1: 写失败测试**

```python
def _captured(item: dict) -> dict:
    """落库与 done 携带的形态：剥掉 `index`。"""
    return {key: value for key, value in item.items() if key != "index"}


class TestReplay:
    def test_replay_builds_content_blocks(self, monkeypatch):
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        # 测试进程默认按 ollama 回放，回传用例显式切到 deepseek。
        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        item = _captured(_search_item())
        item["kind"] = "read_link"
        item["action"] = {"type": "read_link", "url": "https://x"}
        item["signature"] = "sig-abc"
        messages = [
            {"role": "user", "content": "总结这个链接"},
            {"role": "assistant", "content": "回答", "server_tool_items": [item]},
            {"role": "user", "content": "再引用一句"},
        ]
        lc = _replay_messages(messages)
        assert lc[1].content[0]["signature"] == "sig-abc"
        assert lc[1].content[-1] == {"type": "text", "text": "回答"}

    def test_replay_caps_items_at_twenty(self, monkeypatch):
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        items = [
            {"type": "web_search_call", "id": f"s{i}", "status": "completed", "kind": "search", "action": {"type": "search", "queries": [f"q{i}"]}}
            for i in range(25)
        ]
        messages = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a", "server_tool_items": items},
        ]
        lc = _replay_messages(messages)
        blocks = [b for b in lc[1].content if b.get("type") == "web_search_call"]
        assert len(blocks) == 20
        assert blocks[0]["id"] == "s5"  # 丢弃最旧 5 条

    def test_replay_without_items_keeps_plain_string(self):
        # 纯文本分支与 Provider 无关，保持测试进程默认的 ollama 即可。
        from app.services.agent_service import _replay_messages

        lc = _replay_messages([{"role": "assistant", "content": "纯文本回答"}])
        assert lc[0].content == "纯文本回答"

    def test_replay_drops_items_for_non_deepseek_provider(self, monkeypatch):
        from app.services import agent_service

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "ollama")
        messages = [
            {"role": "user", "content": "查一下"},
            {"role": "assistant", "content": "回答", "server_tool_items": [_captured(_search_item())]},
        ]
        lc = agent_service._replay_messages(messages)
        # 回归绊线：ChatOllama 遇到 web_search_call 块会抛 ValueError，整轮历史回放失败。
        assert lc[1].content == "回答"

    def test_replay_logs_dropped_items_over_limit(self, monkeypatch, caplog):
        from app.services import agent_service
        from app.services.agent_service import _replay_messages

        monkeypatch.setattr(agent_service, "LLM_PROVIDER", "deepseek")
        items = [
            {"type": "web_search_call", "id": f"s{i}", "status": "completed", "kind": "search", "action": {"type": "search", "queries": [f"q{i}"]}}
            for i in range(25)
        ]
        messages = [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a", "server_tool_items": items},
        ]
        with caplog.at_level(logging.INFO, logger="app.services.agent_service"):
            _replay_messages(messages)

        dropped = [record for record in caplog.records if "丢弃最旧" in record.getMessage()]
        assert dropped, caplog.text
        assert "5" in dropped[0].getMessage()

    @pytest.mark.asyncio
    async def test_payload_carries_signature_before_assistant(self):
        # 载荷级：DeepSeekChatOpenAI + mock_httpx，ainvoke _replay_messages 的产物，
        # 断言出站 input 中 web_search_call item 在 assistant message 之前且 signature 保留。
        ...
```

前两条回传用例必须显式把 `agent_service.LLM_PROVIDER` 切到 `deepseek`：测试环境默认 `ollama`，
门控生效后 item 会被整段丢弃，断言只会看到纯文本。`_captured()` 只剥 `index`，与 Task 1 的
落库形态一致；后两条新增用例依赖模块顶部的 `import logging`（Task 1 骨架补成可运行用例时一并加上）。
载荷级用例参考 test_deepseek_api_alignment.py 的 input_file 载荷测试形态（Task P3 已建）。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py -k Replay -n 0`
Expected: FAIL。

- [ ] **Step 3: 实现回放**

`agent_service.py` 纯函数（替换 run_stream 内现有回放循环）。`_replay_messages` 读取模块级
`LLM_PROVIDER`（`from app.config import LLM_PROVIDER`）并用模块级 `logger`，两者在
`agent_service.py` 已存在；测试经 `monkeypatch.setattr(agent_service, "LLM_PROVIDER", …)` 切换 Provider。

```python
MAX_SERVER_TOOL_ITEMS = 20


def _replay_messages(messages: list[dict]) -> list:
    """把历史消息转成 LangChain 消息；服务端工具 item 拼回助手 content 块。

    只在 deepseek provider 下拼回：ChatOllama 等转换器不认该内容块会整轮失败。
    item 总数超过上限时丢弃最旧并记 info，防止加密网页 blob 撑大上下文。

    Args:
        messages: 含 role/content 与可选 server_tool_items 的历史字典列表。
    """
    carry_items = LLM_PROVIDER == "deepseek"
    lc_messages: list = []
    for m in messages:
        if m["role"] == "user":
            lc_messages.append(HumanMessage(content=m["content"]))
        elif m["role"] == "assistant":
            items = (m.get("server_tool_items") or []) if carry_items else []
            if items:
                lc_messages.append(AIMessage(content=[*items, {"type": "text", "text": m["content"]}]))
            else:
                lc_messages.append(AIMessage(content=m["content"]))
    total = sum(
        1
        for msg in lc_messages
        if isinstance(msg.content, list)
        for b in msg.content
        if isinstance(b, dict) and b.get("type") == "web_search_call"
    )
    if total > MAX_SERVER_TOOL_ITEMS:
        to_drop = total - MAX_SERVER_TOOL_ITEMS
        logger.info("服务端工具 item 超过上限，丢弃最旧 %d 条", to_drop)
        for msg in lc_messages:
            if to_drop <= 0:
                break
            if not isinstance(msg.content, list):
                continue
            kept = []
            for b in msg.content:
                if to_drop > 0 and isinstance(b, dict) and b.get("type") == "web_search_call":
                    to_drop -= 1
                    continue
                kept.append(b)
            msg.content = kept
    return lc_messages
```

run_stream 回放段改为：

```python
        if keep_context:
            lc_messages.extend(_replay_messages(_trim_history(messages[:-1])))
```

`routers/chat.py` 历史构造（约 568 行）改为：

```python
        chat_history = [
            {
                "role": m.role,
                "content": m.content,
                **({"server_tool_items": m.server_tool_items} if m.server_tool_items else {}),
            }
            for m in history
        ]
```

- [ ] **Step 4: 运行确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_server_web_tools.py tests/test_chat_streaming.py -n 0`
Expected: PASS。再全量 pytest -q。

- [ ] **Step 5: 提交**

```bash
git add backend/app/routers/chat.py backend/app/services/agent_service.py backend/tests/test_server_web_tools.py
git commit -m "feat-261115-服务端联网工具多轮 signature 回传"
```

---

### Task 4: P4 文档同步与全量守卫

**Files:**

- Modify: `AGENTS.md`（§5.4/§6.3 服务端工具时间线与回传契约、路由计数描述、§5.6 双轨限定）
- Modify: `docs/specs/2026-11-15-deepseek-api-migration-design.md`（§6.2 更新：原生双向映射，同轮边界已消除；§10 风险 120 秒措辞）
- Modify: `DEPLOY.md`（748 行 120 秒措辞）、`backend/README.md`（786 行前置条件、server_tool_items 列）
- Modify: `backend/app/services/deepseek/__init__.py`（docstring 收窄）

**Interfaces:**

- Consumes: Task 1–3 全部改动。
- Produces: 文档与代码一致，`python start.py --check` 全绿。

- [ ] **Step 1: 同步文档**

AGENTS.md：§5.4 或 §6.3 追加服务端联网工具契约——web_search_call 块经 LangChain 原生双向映射（零补丁，升级 langchain-openai 必跑 test_server_web_tools 载荷用例）；时间线摘要只含搜索词/URL/pattern；signature 只存库回传不下发；回放上限 20 条；tool_call 终态事件机制。修正路由计数描述（“N 个路由模块”也命中）、§5.6“文档走抽取文本”加双轨限定。规格 §6.2 更新：探针证实原生映射同时覆盖同轮与跨轮，删除“同轮 item 不重注入”的已知边界；§10 风险条目 120 秒改“上游解析预算 120 秒，客户端 180 秒”。DEPLOY:748 同步。backend/README:786 补“会话存在性校验之后”；消息表补 server_tool_items。**init** docstring 改“部分子模块”并补 OCR。Files 计费句收窄“按解析页数计费”。

- [ ] **Step 2: 格式化与全量守卫**

Run: `cd frontend && npx prettier --config .prettierrc --write ../AGENTS.md ../DEPLOY.md ../backend/README.md ../docs/specs/2026-11-15-deepseek-api-migration-design.md`
Run: `python start.py --check`
Expected: 全绿。

- [ ] **Step 3: 提交**

```bash
git add AGENTS.md DEPLOY.md backend/README.md backend/app/services/deepseek/__init__.py docs/specs/2026-11-15-deepseek-api-migration-design.md README.md
git commit -m "docs-261115-同步服务端联网工具契约与遗留文档修正"
```
