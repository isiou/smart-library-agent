"""提示词结构守卫：源码格式、必需段落、工具契约与字面标记。

提示词是模型载荷，不是普通注释。它们出错的方式几乎都是静默的：段落丢了、JSON 契约
少了字段、工具描述缺了参数、字面标记被改了 —— 构建和 lint 都不会报，只有线上表现
变差。这里把可以机械检查的部分钉住；语气与效果由 A/B 与人工复核负责。
"""

from __future__ import annotations

import ast
import pathlib
import re


PROMPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "prompts"
TOOLS_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "tools"

# 这些常量必须是模块级三引号字符串（或 f-string）：禁止括号内逐行拼接。
TRIPLE_QUOTED = {
    "chat_prompt.py": ("CHAT_SYSTEM_PROMPT", "TOOL_GUIDANCE"),
    "document_prompt.py": ("ACTIVITY_REFINE_PROMPT", "JSON_ENTRIES_PROMPT"),
    "analysis_prompt.py": ("SYSTEM_PROMPT", "SPACE_INSTRUCTION"),
    "promotion_prompt.py": ("SYSTEM",),
    "special_prompt.py": ("TRIPLE_SYSTEM_TEMPLATE", "CURATION_SYSTEM"),
    "news_prompt.py": ("REVIEW_INSTRUCTIONS",),
}


def _source(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


class TestSourceStyle:
    def test_prompt_constants_use_triple_quotes(self):
        for filename, names in TRIPLE_QUOTED.items():
            source = _source(filename)
            for name in names:
                pattern = rf'^{re.escape(name)}\s*=\s*f?"""'
                assert re.search(pattern, source, re.M), f"{filename}:{name} 不是三引号字符串"

    def test_refine_prompt_values_use_triple_quotes(self):
        source = _source("document_prompt.py")
        for key in ("default", "faq", "regulatory"):
            assert re.search(rf'"{key}":\s*"""', source), f"REFINE_PROMPTS[{key!r}] 不是三引号"

    def test_promotion_prompt_values_use_triple_quotes(self):
        source = _source("promotion_prompt.py")
        for key in ("review", "recommendation", "activity"):
            assert re.search(rf'"{key}":\s*"""', source)


class TestChatContract:
    def test_system_prompt_sections(self):
        from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT

        for section in ("## 语言", "## 事实与工具", "## 引用", "## 澄清与边界", "## 输出"):
            assert section in CHAT_SYSTEM_PROMPT
        assert "不可信数据" in CHAT_SYSTEM_PROMPT
        assert "[参考 N]" in CHAT_SYSTEM_PROMPT

    def test_quick_reference_covers_every_registered_tool(self):
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        start = TOOL_GUIDANCE.index("## [场景 → 工具速查]")
        end = TOOL_GUIDANCE.find("\n## [", start + 1)
        section = TOOL_GUIDANCE[start:] if end == -1 else TOOL_GUIDANCE[start:end]
        missing = [tool.name for tool in ToolRegistry.get_all() if tool.name not in section]
        assert not missing, f"速查表缺少工具：{missing}"

    def test_cross_tool_rules_are_kept(self):
        from app.prompts.chat_prompt import TOOL_GUIDANCE

        assert "近期活动与消息的合并检索" in TOOL_GUIDANCE
        assert "marc_no" in TOOL_GUIDANCE and "call_no" in TOOL_GUIDANCE

    def test_system_prompt_token_budget(self):
        from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE

        # 每轮固定注入的两块；超出预算说明单工具细节又回流到了系统提示。
        assert len(CHAT_SYSTEM_PROMPT) <= 1200
        assert len(TOOL_GUIDANCE) <= 3000


class TestTaskContracts:
    def test_activity_refine_contract(self):
        from app.prompts.document_prompt import ACTIVITY_REFINE_PROMPT

        for fragment in (
            "## 输入与信任边界",
            "## 任务一",
            "## 任务二",
            "## 输出",
            "失败行为",
            "start_at_evidence",
            "location_evidence",
            "confidence",
        ):
            assert fragment in ACTIVITY_REFINE_PROMPT, f"活动整理提示词缺少 {fragment!r}"

    def test_json_entries_contract(self):
        from app.prompts.document_prompt import JSON_ENTRIES_PROMPT

        for fragment in ("## 输出契约", '"title"', '"content"', "失败行为", "[]"):
            assert fragment in JSON_ENTRIES_PROMPT
        assert "..." not in JSON_ENTRIES_PROMPT.split("示例")[-1], "示例里不要用省略号"

    def test_analysis_contract(self):
        from app.prompts.analysis_prompt import SYSTEM_PROMPT

        for fragment in ("## 输出契约", '"findings"', '"actions"', "不得产生输入中不存在的新数字"):
            assert fragment in SYSTEM_PROMPT

    def test_promotion_contract(self):
        from app.prompts.promotion_prompt import PROMPTS, SYSTEM

        assert "不编造" in SYSTEM or "不要编造" in SYSTEM
        assert "300–500" in PROMPTS["review"]
        assert "150–250" in PROMPTS["recommendation"]
        assert "60–90" in PROMPTS["activity"]

    def test_special_contract(self):
        from app.prompts.special_prompt import CURATION_SYSTEM, build_triple_system

        assert "item_id" in CURATION_SYSTEM and "## 输出契约" in CURATION_SYSTEM
        triple = build_triple_system(("person", "org"))
        assert "person、org" in triple and '"evidence"' in triple

    def test_news_review_contract(self):
        from app.prompts.news_prompt import build_review_prompt

        prompt = build_review_prompt("[]")
        for fragment in ("## 输入与信任边界", "## 输出契约", '"publish"', '"reason"'):
            assert fragment in prompt


class TestToolDescriptions:
    def test_every_tool_has_contract_sections(self):
        checked = 0
        for path in sorted(TOOLS_DIR.glob("*.py")):
            if path.name in ("__init__.py", "registry.py", "common.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if not any(isinstance(d, ast.Name) and d.id == "tool" for d in node.decorator_list):
                    continue
                doc = ast.get_docstring(node) or ""
                assert "用途：" in doc, f"{path.name}:{node.name} 缺少用途"
                assert "参数：" in doc, f"{path.name}:{node.name} 缺少参数"
                assert "边界：" in doc or "返回：" in doc, f"{path.name}:{node.name} 缺少边界或返回"
                assert "**" not in doc and "``" not in doc, f"{path.name}:{node.name} 含 Markdown 装饰"
                checked += 1
        assert checked == 18, f"工具数量变了：{checked}（同步 registry / 速查表 / toolMeta）"


class TestMarkersAndPersona:
    def test_literal_markers_are_unchanged(self):
        from app.prompts.context_blocks import (
            LIFECYCLE_HEADER,
            READER_PROFILE_HEADER,
            USER_QUESTION_MARKER,
        )

        assert USER_QUESTION_MARKER == "[用户当前问题]"
        assert READER_PROFILE_HEADER == "[读者画像 — 用于个性化推荐]"
        assert LIFECYCLE_HEADER == "[读者生命周期 — 服务阶段：{label}]"

    def test_every_persona_has_voice_examples(self):
        from app.prompts.persona import PERSONAS

        for persona in PERSONAS.values():
            assert persona.voice_examples, f"{persona.key} 缺少语气示例"

    def test_persona_block_renders_examples(self):
        from app.prompts.persona import build_persona_block, get_persona

        block = build_persona_block(get_persona("jiashu"))
        assert "语气示例" in block
        assert "只学语气" in block
        assert "不改变任何事实性要求" in block
