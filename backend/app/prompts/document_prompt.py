"""文档处理提示词：AI 整理与结构化解析，正文在同目录 `document/` 的 .md 文件中。"""

from app.prompts.loader import load_prompt


# 活动整理：一次调用同时重排正文并抽取字段
ACTIVITY_REFINE_PROMPT = load_prompt("document", "activity_refine.md")

# 整理提示词（按文档类型选择）
REFINE_PROMPTS = {
    "default": load_prompt("document", "refine_default.md"),
    "faq": load_prompt("document", "refine_faq.md"),
    "regulatory": load_prompt("document", "refine_regulatory.md"),
}

# 结构化解析提示词
JSON_ENTRIES_PROMPT = load_prompt("document", "json_entries.md")
