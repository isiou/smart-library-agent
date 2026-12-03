# 提示词目录

所有发给模型的系统提示、任务提示、人格与上下文块都集中在这里。代码只负责加载与拼装，
不在这里之外维护第二份正文。

## 目录

```
prompts/
├── chat/                         对话系统提示与跨工具路由
│   ├── system.md
│   └── tool_guidance.md
├── document/                     PDF / 公众号文章整理
│   ├── activity_refine.md
│   ├── json_entries.md
│   ├── refine_default.md
│   ├── refine_faq.md
│   └── refine_regulatory.md
├── special/                      特藏三元组与虚拟策展
│   ├── curation_system.md
│   └── triple_system.md
├── analysis/                     AI 解读
│   ├── system.md
│   ├── space.md
│   └── reader.md
├── news/                         最新消息审核
│   └── review.md
├── promotion/                    阅读推广
│   ├── system.md
│   ├── review.md
│   ├── recommendation.md
│   └── activity.md
└── personas/                     虚拟馆员人格
    ├── _block.md                 人格块骨架（共享）
    ├── _voice_examples.md        语气示例包装（共享）
    ├── jiashu.md
    ├── nanyang.md
    └── xiaojia.md
```

## 约定

- **长正文一律放 .md**，由 `loader.load_prompt(*parts)` 读取；文件缺失直接抛错，不降级。
- **短模板可以留在 .py**（会话标题、上下文标记等），但不要内联整段系统提示。
- 占位符统一 `{{NAME}}`，由 `loader.render(template, **values)` 字面替换；
  不要用 `str.format` 或 f-string 承载含 JSON 示例的正文。
- `personas/` 下以 `_` 开头的文件是共享模板，不会被当成人格加载。
- 新增文件后在对应 `*_prompt.py` 中加载并导出常量；`prompts/__init__.py` 只导出跨模块使用的名字。
- 提示词是模型载荷，可以使用 Markdown；不要套用代码注释的“禁 Markdown 装饰”规则。
- 改提示词属于行为变更：先跑 `tests/test_prompts.py`，再做 golden 问题集的真实模型 A/B。
