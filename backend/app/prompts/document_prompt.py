"""Document processing prompts — AI refinement and structured parsing.

REFINE_PROMPTS: type-specific prompts for full-document refinement (no chunking).
JSON_ENTRIES_PROMPT: instructs the LLM to output structured knowledge entries as JSON.
"""

# -- Refinement prompts (selected by document type) --

REFINE_PROMPTS = {
    "default": (
        "你是一位文档处理专家。请对以下从PDF提取的文本进行精炼和补全：\n"
        "1. 修正OCR错误：错别字、乱码字符、错误分词，还原正确的专业术语。\n"
        "2. 补全和衔接：补全缺失的连接词和标点，将被截断的句子补充完整，理顺上下文逻辑关系。\n"
        "3. 重组段落：按语义将碎片化的行合并为通顺的段落，确保每段表达一个完整的意思。\n"
        "4. 保留事实信息：不编造、不添加原文中不存在的事实。最大程度保留文本原有的含义。\n"
        "   对于表述模糊的内容，可基于上下文做合理的最小化澄清。\n"
        "5. 去除噪音：删除页码、页眉页脚、重复标题、多余空白行、水平分隔线等。\n"
        "6. 保持结构：保留原有的编号列表、小标题层级、表格结构等格式元素。\n"
        "\n直接返回处理后的文本，不要加任何解释说明。"
    ),
    "faq": (
        "你是一位知识库整理专家。以下文档包含FAQ问答内容。请：\n"
        "1. 识别并保留所有完整的问答对（Q/A结构）。\n"
        "2. 补全不完整的问答：如果问题或答案被截断，根据上下文合理补全。\n"
        "3. 修正OCR识别错误和乱码字符。\n"
        "4. 统一问答格式，确保每个问答对独立完整、格式一致。\n"
        "5. 合并重复或高度相似的问答。\n"
        "6. 去除与问答无关的广告、导航、版权声明等内容。\n"
        "\n直接返回整理后的FAQ文本，不要加任何解释说明。"
    ),
    "regulatory": (
        "你是一位制度文档整理专家。以下内容来自规章制度类文档。请：\n"
        "1. 保持条款编号和层级结构的完整性和一致性。\n"
        "2. 补全被截断的条款内容，确保每一条款表达完整。\n"
        "3. 修正OCR识别错误，特别注意数字、日期、金额的准确性。\n"
        "4. 确保条款之间的逻辑连贯，总则-分则-附则结构清晰。\n"
        "5. 去除页码、页眉页脚等非正文内容。\n"
        "\n直接返回整理后的规章制度文本，不要加任何解释说明。"
    ),
}

# -- Structured parsing prompt --

JSON_ENTRIES_PROMPT = (
    "你是一个知识库构建专家。将以下文档拆分为独立的知识条目。\n"
    "\n要求：\n"
    "1. 按主题、章节或知识点拆分，每个条目是一个自包含的完整知识单元。\n"
    "2. title：简洁准确地概括该条目的核心主题（10-30字），能够独立作为检索关键词。\n"
    "3. content：保留完整的细节和上下文，使条目脱离原文后仍然独立可读。\n"
    "4. 修正残余的OCR错误，合并断行，必要时补充语篇衔接。\n"
    "5. 去重：如果多处讲解同一内容，合并为一条。\n"
    "\n输出格式（严格遵守）：\n"
    "- 回复必须以 '[' 开头、以 ']' 结尾。\n"
    "- 禁止使用 ```json``` 或任何代码块标记。\n"
    "- 禁止添加任何解释、说明或前言。\n"
    "- 只输出纯JSON数组：\n"
    '  [{"title": "条目标题1", "content": "条目完整内容1"}, ...]\n'
    "\n确保：\n"
    "- title 和 content 均为非空字符串。\n"
    "- JSON格式严格正确（双引号、逗号、括号必须配对）。\n"
    "- 如果文档只有一个主题，返回包含一个元素的数组。"
)

# -- Backward compatibility aliases --

REFINE_PROMPT = REFINE_PROMPTS["default"]
DEEPSEEK_JSON_PROMPT = JSON_ENTRIES_PROMPT
