# 对话富消息 Phase 1 实现计划：卡片通道与交互表单

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有 `cards` 通道上增加 `form` 卡片和 `ask_user` 工具，让模型能展示单选/多选问题，用户提交后自动组织成普通用户消息继续对话。

**Architecture:** 后端新增 `ask_user` 工具，用 Pydantic 校验表单并用 `return_direct=True` 结束本轮；`CardCollector.publish()` 发布 `form` 卡片，经现有 `cards` SSE 帧落库。前端新增 `ChoiceFormCard`，只在最后一条非流式助手消息上可操作，提交时调用现有 `sendMessage()`。

**Tech Stack:** FastAPI、LangChain `create_agent`/`@tool`、Pydantic、Vue 3、Pinia、现有 SSE `cards` 协议。

**Spec:** `docs/superpowers/specs/2026-11-08-chat-rich-messages-design.md`

> 本计划只覆盖规格中的 Phase 1（卡片通道与交互表单）。网页图片与 Mermaid 在完成本阶段后各自另立计划，避免把两个独立的安全与渲染子系统混在同一次实现里。

## Global Constraints

- 不新增数据库表或列；表单随 `chat_messages.cards` JSON 持久化。
- 不新增“等待用户输入”的 HTTP 端点；提交走现有 `POST /chat/messages`。
- 工具名、参数名、卡片字段必须与前端、提示词和测试一致。
- 表单只能由工具发布，模型不能直接拼接任意 HTML/JSON 到前端。
- 所有新增文案使用中文；代码注释遵守项目现有规范。
- 完成后必须运行 backend pytest、ruff、check_docs、frontend build/verify/format。

---

### Task 1: 通用卡片发布能力

**Files:**
- Modify: `backend/app/utils/context.py`（`CardCollector`）
- Test: `backend/tests/test_cards_collector.py`（新建）

**Interfaces:**
- Consumes: 现有 `CardCollector.add(kind, mode, items)` 与 `get_cards_collector()`。
- Produces: `CardCollector.publish(kind: str, mode: str, items: list[dict]) -> bool`；非书目卡片按 `(kind, mode)` 合并，单类最多一组；卡片总组数上限 6。

- [ ] **Step 1: 写失败测试**

```python
from app.utils.context import CardCollector


def test_publish_form_card_merges_and_limits():
    collector = CardCollector()
    assert collector.publish("form", "ask", [{"id": "f1", "title": "需求"}]) is True
    assert collector.publish("form", "ask", [{"id": "f2", "title": "重复"}]) is False
    cards = collector.items
    assert len(cards) == 1
    assert cards[0]["kind"] == "form"
    assert cards[0]["items"] == [{"id": "f1", "title": "需求"}]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_cards_collector.py`
Expected: FAIL，提示 `publish` 不存在。

- [ ] **Step 3: 实现通用发布**

在 `CardCollector` 中保留现有 `add()`，新增：

```python
def publish(self, kind: str, mode: str, items: list[dict]) -> bool:
    """发布非书目类卡片；同一 (kind, mode) 只保留第一组。"""
    if not items:
        return False
    if any(card["kind"] == kind and card["mode"] == mode for card in self._cards):
        return False
    if len(self._cards) >= 6:
        return False
    self._cards.append(
        {"kind": kind, "mode": mode, "items": [dict(item) for item in items]}
    )
    return True
```

将现有 `_MAX_CARDS` 用于书目时保持 4 组；通用总组数上限 6。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_cards_collector.py`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/app/utils/context.py backend/tests/test_cards_collector.py
git commit -m "feat-261108-支持通用对话卡片发布"
```

---

### Task 2: `ask_user` 工具与提示词注册

**Files:**
- Create: `backend/app/tools/ask_user.py`
- Modify: `backend/app/tools/registry.py`
- Modify: `backend/app/prompts/chat_prompt.py`（`TOOL_GUIDANCE` 与速查表）
- Modify: `frontend/src/utils/toolMeta.js`
- Test: `backend/tests/test_ask_user_tool.py`（新建）、`backend/tests/test_feedback_and_registry.py`（更新工具集合）

**Interfaces:**
- Consumes: `CardCollector.publish("form", "ask", ...)`、`get_cards_collector()`。
- Produces: `ask_user` 工具；卡片 schema：
  `{id, title, description, questions:[{id,label,type,required,options:[{value,label}]}], submit_label, submit_prefix}`。
  工具返回一行过程摘要；`return_direct=True`。

- [ ] **Step 1: 写失败测试**

```python
async def test_ask_user_publishes_validated_form():
    from app.tools.ask_user import ask_user
    from app.utils.context import CardCollector, current_cards

    collector = CardCollector()
    token = current_cards.set(collector)
    try:
        result = await ask_user.ainvoke(
            {
                "title": "图书馆建模需求",
                "description": "请选择使用场景与精度",
                "questions": [
                    {
                        "id": "scene",
                        "label": "使用场景",
                        "type": "single",
                        "required": True,
                        "options": [
                            {"value": "book", "label": "图书定位"},
                            {"value": "nav", "label": "室内导航"},
                        ],
                    }
                ],
                "submit_label": "提交建模需求",
                "submit_prefix": "请据此继续完善模型和定位数据。",
            }
        )
    finally:
        current_cards.reset(token)
    assert "展示" in result or "等待" in result
    card = collector.items[0]
    assert card["kind"] == "form"
    assert card["items"][0]["questions"][0]["id"] == "scene"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_ask_user_tool.py`
Expected: FAIL，导入失败。

- [ ] **Step 3: 实现工具**

新增 `backend/app/tools/ask_user.py`：用 Pydantic 限制标题 60 字、说明 300 字、问题 1–3 个、每问 2–6 个选项、选项 label 60 字；`@tool(return_direct=True, args_schema=AskUserInput)`。校验后生成 `uuid4().hex[:12]`，调用 `collector.publish("form", "ask", [card])`，没有收集器时返回“当前无法展示表单”。不把用户输入以外的任意 HTML 写入卡片。

- [ ] **Step 4: 注册三处**

- `registry.py`：导入 `ask_user` 并加入注册元组。
- `chat_prompt.py`：在 `TOOL_GUIDANCE` 正文与「场景 → 工具速查」增加“需求方向不明确且需要用户在有限选项中决定 → `ask_user`；调用后本轮结束”。
- `toolMeta.js`：增加 `ask_user: { icon: 'message-circle', label: '确认需求选项', progress: '正在整理需要确认的选项' }`。
- `tests/test_feedback_and_registry.py`：工具名集合加入 `ask_user`。

- [ ] **Step 5: 运行工具与注册测试**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q tests/test_ask_user_tool.py tests/test_feedback_and_registry.py tests/test_prompts.py`
Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/app/tools/ask_user.py backend/app/tools/registry.py backend/app/prompts/chat_prompt.py backend/tests/test_ask_user_tool.py backend/tests/test_feedback_and_registry.py frontend/src/utils/toolMeta.js
git commit -m "feat-261108-增加对话需求确认表单工具"
```

---

### Task 3: 前端表单卡片

**Files:**
- Create: `frontend/src/components/chat/ChoiceFormCard.vue`
- Modify: `frontend/src/components/chat/ChatBubble.vue`
- Modify: `frontend/src/components/chat/MessageList.vue`
- Modify: `frontend/src/components/chat/ChatBubble.vue` 的卡片分发
- Test: `frontend/scripts/verify_components_render.mjs`（新增 SSR 用例）

**Interfaces:**
- Consumes: `cards` 中的 `{kind:'form', items:[FormCard]}`。
- Produces: `ChoiceFormCard` props `{card, active}`，事件 `submit(message: string)`；`ChatBubble` 的 `:form-active` 由 `MessageList` 传入。

- [ ] **Step 1: 写失败 SSR/模板绑定检查**

先在 `verify_components_render.mjs` 增加 `ChoiceFormCard` 渲染用例，断言 `library-form`、第一个问题、提交按钮存在；并更新 `ChatBubble` 用例传入一张 form 卡片。运行 `npm run verify` 应因组件不存在失败。

- [ ] **Step 2: 实现 ChoiceFormCard**

组件使用 `fieldset/legend`、原生 radio/checkbox。必填校验；提交时按以下格式组织消息：

```js
const answerText = card.questions
  .map((question) => {
    const selected = selectedLabels(question)
    return `${question.label}：${selected.join('、')}`
  })
  .join('；')
const message = `${card.title}：${answerText}。${card.submit_prefix || ''}`.trim()
emit('submit', message)
```

`active=false` 时禁用控件并显示“这条表单已提交或会话已继续”。错误用 `role="alert"`。

- [ ] **Step 3: 接入 ChatBubble / MessageList**

- `ChatBubble` 增加 `formActive` prop，筛选 `kind === 'form'` 的卡片并渲染；`submit` 时调用 `useChatStore().sendMessage(message)`，失败显示行内错误，成功后本地标记 submitted。
- `MessageList` 给最后一条消息传 `:form-active="idx === visibleMessages.length - 1 && !isStreaming"`；流式气泡始终 `false`。
- 当前轮 `cards` 在 `done` 前到达，表单出现后本轮已结束；发送按钮的现有重入锁继续生效。

- [ ] **Step 4: 运行前端检查**

Run:
- `cd frontend && npm run build`
- `npm run verify`
- `npm run format:check`

- [ ] **Step 5: 提交**

```bash
git add frontend/src/components/chat/ChoiceFormCard.vue frontend/src/components/chat/ChatBubble.vue frontend/src/components/chat/MessageList.vue frontend/scripts/verify_components_render.mjs
git commit -m "feat-261108-增加对话交互表单卡片"
```

---

### Task 4: 端到端行为与文档

**Files:**
- Modify: `backend/README.md`（SSE/工具说明，如涉及）
- Test: `backend/tests/test_chat_streaming.py`（如现有流式测试适合扩展）
- Manual: 浏览器走查

- [ ] **Step 1: 验证 `return_direct` 收口**

用真实 DeepSeek 发起一个需要歧义确认的请求，确认：`tool_result` 后有 `cards`、`done`；数据库 `chat_messages.cards` 有表单；没有 `[响应中断]`；刷新后表单仍在；点击提交后下一轮消息可见且表单禁用。

- [ ] **Step 2: 覆盖失败路径**

模拟工具无收集器、表单字段超限、`sendMessage` 失败，确认返回可读提示且表单可重试。

- [ ] **Step 3: 更新文档**

在 `backend/README.md` 的工具/SSE 说明中记录 `ask_user`、`form` 卡片和 `return_direct` 收口语义；在 `frontend/README.md` 记录表单卡片与“只有最新消息可操作”。

- [ ] **Step 4: 全量验证**

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m ruff check
.venv/Scripts/python.exe -m ruff format --check
.venv/Scripts/python.exe scripts/check_docs.py

cd ../frontend
npm run build
npm run verify
npm run format:check
```

- [ ] **Step 5: 提交**

```bash
git add backend/README.md frontend/README.md
git commit -m "docs-261108-记录对话表单契约"
```
